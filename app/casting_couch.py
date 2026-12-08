#!/usr/bin/env python3
"""The Casting Couch: a front end for airbudd_plays_with_dolls.

Pick a headshot, body (height/weight ranges), time period + film, hairstyle and a kind of place; the app picks looks and
places from the libraries, builds the gpt-image-2 chain and runs it one image at a time (free Codex route).
Output: ~/Documents/characters/<name>/casting_couch_<date>_<time>/ (images + prompts.json). Never overwrites.
"""
import html
import json
import os
import random
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QSize, QSettings, QTimer  # noqa: E402
from PyQt6.QtGui import QPixmap, QIcon, QImageReader  # noqa: E402
from PyQt6.QtWidgets import (QApplication, QWidget, QMainWindow, QVBoxLayout, QHBoxLayout, QGridLayout,  # noqa: E402
                             QGroupBox, QLabel, QLineEdit, QComboBox, QSpinBox, QCheckBox, QRadioButton,
                             QButtonGroup, QPushButton, QSlider, QListWidget, QListWidgetItem, QPlainTextEdit, QTabWidget,
                             QFileDialog, QScrollArea, QSplitter, QMessageBox, QAbstractItemView, QMenu, QSizePolicy)

import library as L  # noqa: E402
import pipeline as P  # noqa: E402
import thumbs as T  # noqa: E402

CHAR_DIR = os.path.expanduser("~/Documents/characters")
CFG = os.path.expanduser("~/.config/airbudd/casting-couch")


def open_path(p):
    """open a file or folder with the system's default app (xdg-open / Finder / Explorer)"""
    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QDesktopServices
    QDesktopServices.openUrl(QUrl.fromLocalFile(p))
PRESETS = os.path.join(CFG, "presets")
LAST = os.path.join(CFG, "last_session.json")
HEIGHTS_IN = list(range(56, 81))    # 4'8" .. 6'8"
HEIGHTS_CM = list(range(142, 204))  # same span in cm
IN_CM, LB_KG = 2.54, 0.45359237
BUILDS = ["From height/weight", "petite", "slim", "athletic", "average", "curvy", "hourglass", "plus-size",
          "muscular", "stocky", "heavyset"]
NO_PLACE = "No place step (backdrop only)"
ANY_CAT = "Any category"


def ftin(h):
    return f"{h // 12}'{h % 12}\""


class Worker(QThread):
    progress = pyqtSignal(int, object, str)   # ok is None while running
    finished_all = pyqtSignal(str)

    def __init__(self, jobs, backend="codex", image_size=P.DEFAULT_IMAGE_SIZE):
        super().__init__()
        self.jobs, self.backend, self.image_size, self.stop = jobs, backend, image_size, False

    def run(self):
        fails = 0
        for i, j in enumerate(self.jobs):
            if self.stop:
                self.finished_all.emit("Stopped.")
                return
            self.progress.emit(i, None, "running")
            try:
                ok, msg = P.run_job(j, backend=self.backend, image_size=self.image_size)
            except Exception as e:  # never let a worker error take the window down
                ok, msg = False, f"error: {e}"
            j.done, j.ok = True, ok
            self.progress.emit(i, ok, msg)
            if msg.startswith("input missing"):
                continue  # an earlier image failed; skip what builds on it without counting it as a backend failure
            fails = 0 if ok else fails + 1
            if fails >= 2:
                self.finished_all.emit("Stopped after 2 failures in a row (limit hit, or a prompt tripped the filter).")
                return
        self.finished_all.emit("Done.")


class Headshot(QLabel):
    changed = pyqtSignal(str)

    def __init__(self):
        super().__init__("Drop or\nclick for\na headshot")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(92, 92)
        self.setStyleSheet("QLabel{border:2px dashed #888;border-radius:8px;}")
        self.setAcceptDrops(True)
        self.path = ""

    def mousePressEvent(self, e):
        f, _ = QFileDialog.getOpenFileName(self, "Headshot", CHAR_DIR, "Images (*.png *.jpg *.jpeg *.webp)")
        if f:
            self.set(f)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.set(e.mimeData().urls()[0].toLocalFile())

    def set(self, f):
        self.path = f
        self.setPixmap(QPixmap(f).scaled(88, 88, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
        self.changed.emit(f)


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("The Casting Couch — airbudd_plays_with_dolls")
        self.films, self.hair, self.places = L.load_outfits(), L.load_hair(), L.load_places()
        self.thumbs = T.Thumbs()
        dirs = T.sheet_dirs()
        self.film_dirs = {f.title: T.find_dir(f.title, f.sheets, dirs) for f in self.films}
        self.thumb_queue = []
        self.thumb_timer = QTimer(self)
        self.thumb_timer.timeout.connect(self.load_some_thumbs)
        self.worker, self.plan, self.start = None, None, None
        left = QWidget()
        grid = QGridLayout(left)
        grid.setContentsMargins(2, 2, 2, 2)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(2)
        colA = [self.preset_box(), self.character_box(), self.body_box(), self.hair_box(), self.steps_box()]
        colB = [self.outfit_box(), self.place_box(), self.mood_box()]
        for col, boxes in ((0, colA), (1, colB)):
            v = QVBoxLayout()
            v.setSpacing(2)
            for b in boxes:
                b.layout().setContentsMargins(4, 2, 4, 2)
                b.layout().setSpacing(2)
                v.addWidget(b)
            if col == 0:
                v.addStretch(1)
            grid.addLayout(v, 0, col)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        for c in left.findChildren(QComboBox):   # long movie/look names must not widen the panel
            c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            c.setMinimumContentsLength(5)
        for s in left.findChildren(QSpinBox):
            s.setMinimumWidth(64)
        self.looks.setMinimumWidth(110)
        self.looks.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.name.setMinimumWidth(70)
        self.hair_color.setPlaceholderText("optional color")
        scroll = QScrollArea()   # scrolls only if the window is made smaller than the settings
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        # results: a narrow strip of small thumbnails on the right
        self.results = QListWidget()
        self.results.setViewMode(QListWidget.ViewMode.IconMode)
        self.results.setIconSize(QSize(100, 100))
        self.results.setGridSize(QSize(106, 128))
        self.results.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.results.setMovement(QListWidget.Movement.Static)
        self.results.setFlow(QListWidget.Flow.LeftToRight)
        self.results.setWrapping(True)
        self.results.itemDoubleClicked.connect(lambda it: open_path(it.data(Qt.ItemDataRole.UserRole)))
        self.results.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.results.customContextMenuRequested.connect(self.result_menu)
        self.results.setToolTip("Double-click to open; right-click to continue from an image")
        self.results.setMinimumWidth(112)

        # prompts + log live in their own small window, opened with the Prompts button (and by Preview)
        self.log = QPlainTextEdit(readOnly=True)
        f = self.log.font()
        f.setPointSize(max(f.pointSize() - 1, 8))
        self.log.setFont(f)
        self.log.setPlaceholderText("Preview shows the plan and prompts here; the run log follows.")
        self.log_win = QWidget(self, Qt.WindowType.Window)
        self.log_win.setWindowTitle("The Casting Couch — prompts and log")
        lw = QVBoxLayout(self.log_win)
        lw.setContentsMargins(2, 2, 2, 2)
        lw.addWidget(self.log)
        self.log_win.resize(620, 480)

        split = QSplitter()
        split.addWidget(scroll)
        split.addWidget(self.results)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([790, 230])

        root = QWidget()
        rv = QVBoxLayout(root)
        rv.setContentsMargins(2, 2, 2, 2)
        rv.setSpacing(2)
        sb = QHBoxLayout()
        self.start_label = QLabel()
        self.start_label.setStyleSheet("QLabel{background:#3a3220;color:#f0d890;padding:2px 6px;border-radius:4px;}")
        self.start_clear = QPushButton("Clear")
        self.start_clear.setToolTip("Start from the headshot again")
        self.start_clear.clicked.connect(lambda: self.set_start(None))
        sb.addWidget(self.start_label, 1)
        sb.addWidget(self.start_clear)
        rv.addLayout(sb)
        rv.addWidget(split, 1)
        bar = QHBoxLayout()
        self.preview_btn = QPushButton("Preview")
        self.go_btn = QPushButton("Generate")
        self.stop_btn = QPushButton("Stop")
        self.prompts_btn = QPushButton("Prompts")
        self.open_btn = QPushButton("Folder")
        self.load_btn = QPushButton("Load run…")
        self.preview_btn.setToolTip("Show the plan and every prompt, without generating")
        self.stop_btn.setToolTip("Stop after the current image")
        self.prompts_btn.setToolTip("Show or hide the prompts and log window")
        self.open_btn.setToolTip("Open this run's folder")
        self.load_btn.setToolTip("Show an earlier casting_couch_… run, to continue from one of its images")
        self.load_btn.clicked.connect(self.load_run)
        self.prompts_btn.clicked.connect(lambda: self.log_win.setVisible(not self.log_win.isVisible()))
        self.stop_btn.setEnabled(False)
        self.open_btn.setEnabled(False)
        self.preview_btn.clicked.connect(self.preview)
        self.go_btn.clicked.connect(self.generate)
        self.stop_btn.clicked.connect(self.stop)
        self.open_btn.clicked.connect(lambda: self.plan and open_path(self.plan.out_dir))
        for b in (self.preview_btn, self.go_btn, self.stop_btn, self.prompts_btn, self.open_btn, self.load_btn):
            bar.addWidget(b)
        rv.addLayout(bar)
        self.status = QLabel("Pick a headshot to start. Select Codex, Google, or Nano Banana 3 under Steps.")
        self.status.setWordWrap(False)   # one line; the full story is in the log
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        rv.addWidget(self.status)
        self.setCentralWidget(root)
        self.resize(1024, 768)
        self.refresh_films()
        self.refresh_hair()
        self.refresh_places()
        self.set_start(None)
        self.restored = self.load_state_file(LAST)   # crash insurance: come back to the last settings
        self._last_saved = ""
        self.autosave = QTimer(self)
        self.autosave.timeout.connect(self.save_last)
        self.autosave.start(5000)

    # ---------- panels ----------
    def preset_box(self):
        g = QGroupBox("Preset")
        g.setToolTip("Settings also autosave every 5 s and come back after a crash")
        lay = QHBoxLayout(g)
        self.preset = QComboBox()
        self.preset.setMinimumWidth(90)
        load = QPushButton("Load")
        save = QPushButton("Save as…")
        load.clicked.connect(lambda: self.preset.currentData() and self.load_state_file(self.preset.currentData()))
        save.clicked.connect(self.save_preset)
        lay.addWidget(self.preset, 1)
        lay.addWidget(load)
        lay.addWidget(save)
        self.refresh_presets()
        return g

    def refresh_presets(self, select=None):
        self.preset.clear()
        os.makedirs(PRESETS, exist_ok=True)
        names = sorted(f[:-5] for f in os.listdir(PRESETS) if f.endswith(".json"))
        if not names:
            self.preset.addItem("(no presets yet)", None)
        for n in names:
            self.preset.addItem(n, os.path.join(PRESETS, n + ".json"))
        if select:
            self.preset.setCurrentText(select)

    def save_preset(self):
        from PyQt6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:", text=self.name.text().strip())
        name = re.sub(r"[^\w .'-]+", "_", name).strip() if ok else ""
        if not name:
            return
        path = os.path.join(PRESETS, name + ".json")
        if os.path.exists(path) and QMessageBox.question(self, "Save preset", f"Replace the preset \"{name}\"?") != \
                QMessageBox.StandardButton.Yes:
            return
        self.write_state(path)
        self.refresh_presets(select=name)
        self.status.setText(f"Saved preset \"{name}\".")

    def get_state(self):
        sel = [[it.data(Qt.ItemDataRole.UserRole)[0], it.data(Qt.ItemDataRole.UserRole)[1].name]
               for it in self.looks.selectedItems()]
        hs = self.hair_style.currentData()
        hair_group = hs.section if hasattr(hs, "section") else self.hair_sec.currentText()
        return {"headshot": self.shot.path, "name": self.name.text(), "man": self.sex.checkedId() == 1,
                "kind": self.kind.checkedId(), "black": self.black.isChecked(),
                "complexion": self.complexion.currentData() or "", "metric": self.metric,
                "height": [self.h_min.currentData(), self.h_max.currentData()],
                "weight": [self.w_min.value(), self.w_max.value()], "build": self.build.currentText(),
                "era": self.era.currentText(), "film": getattr(self.film.currentData(), "title", None),
                "other": self.other.isChecked(), "skimpy": self.skimpy.isChecked(), "looks": sel,
                "count": self.count.value(), "hair_group": hair_group,
                "hair_style": hs.name if hasattr(hs, "name") else hs, "hair_color": self.hair_color.text(),
                "place_kind": self.cat.currentText(), "place": self.loc.currentText(),
                "mood": self.mood.currentText(), "intensity": self.intensity.value(),
                "upscale": self.s_up.isChecked(), "poses": self.s_poses.isChecked(), "expressions": self.s_expr.isChecked(),
                "backend": self.backend.currentData() or "codex",
                "image_size": self.image_size.currentData() or P.DEFAULT_IMAGE_SIZE}

    def write_state(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.get_state(), f, indent=1, ensure_ascii=False)
        os.replace(tmp, path)   # atomic: a crash mid-save never leaves a broken file

    def save_last(self):
        try:
            s = json.dumps(self.get_state(), sort_keys=True)
            if s != self._last_saved:
                self.write_state(LAST)
                self._last_saved = s
        except (OSError, AttributeError, TypeError):
            pass

    def load_state_file(self, path):
        try:
            st = json.load(open(path, encoding="utf-8"))
        except (OSError, ValueError):
            return False
        def pick(combo, text):
            i = combo.findText(text) if text is not None else -1
            if i >= 0:
                combo.setCurrentIndex(i)
        self.units.button(1 if st.get("metric") else 0).setChecked(True)
        self.sex.button(1 if st.get("man") else 0).setChecked(True)
        if st.get("kind", -1) >= 0:
            self.kind.button(st["kind"]).setChecked(True)
        self.black.setChecked(bool(st.get("black")))
        i = self.complexion.findData(st.get("complexion", ""))
        if i >= 0 and self.complexion.isEnabled():
            self.complexion.setCurrentIndex(i)
        for c, v in zip((self.h_min, self.h_max), st.get("height", [])):
            j = c.findData(v)
            if j >= 0:
                c.setCurrentIndex(j)
        for s, v in zip((self.w_min, self.w_max), st.get("weight", [])):
            s.setValue(v)
        pick(self.build, st.get("build"))
        pick(self.era, st.get("era"))
        if st.get("film"):
            for j in range(self.film.count()):
                if getattr(self.film.itemData(j), "title", None) == st["film"]:
                    self.film.setCurrentIndex(j)
        self.other.setChecked(bool(st.get("other")))
        self.skimpy.setChecked(bool(st.get("skimpy")))
        want = {tuple(x) for x in st.get("looks", [])}
        for j in range(self.looks.count()):
            film, lk = self.looks.item(j).data(Qt.ItemDataRole.UserRole)
            self.looks.item(j).setSelected((film, lk.name) in want)
        self.count.setValue(st.get("count", self.count.value()))
        self.hair_search.setText("")
        pick(self.hair_sec, st.get("hair_group"))
        if st.get("hair_style") == "random":
            self.hair_style.setCurrentIndex(0)
        else:
            pick(self.hair_style, st.get("hair_style"))
        self.hair_color.setText(st.get("hair_color", ""))
        pick(self.cat, st.get("place_kind"))
        pick(self.loc, st.get("place"))
        pick(self.mood, st.get("mood"))
        self.intensity.setValue(st.get("intensity", 3))
        self.s_poses.setChecked(st.get("poses", True))
        self.s_expr.setChecked(st.get("expressions", False))
        bi = self.backend.findData(st.get("backend", "codex"))
        if bi >= 0:
            self.backend.setCurrentIndex(bi)
        si = self.image_size.findData(st.get("image_size", P.DEFAULT_IMAGE_SIZE))
        if si >= 0:
            self.image_size.setCurrentIndex(si)
        if st.get("headshot") and os.path.exists(st["headshot"]):
            self.name.setText("")
            self.shot.set(st["headshot"])   # also re-guesses upscale from the image size
        self.name.setText(st.get("name", self.name.text()))
        self.s_up.setChecked(st.get("upscale", self.s_up.isChecked()))
        if hasattr(self, "status"):
            self.status.setText(f"Loaded settings from {os.path.basename(path)}.")
        return True

    def closeEvent(self, e):
        self.save_last()
        self.log_win.close()
        super().closeEvent(e)

    def character_box(self):
        g = QGroupBox("Character")
        lay = QHBoxLayout(g)
        self.shot = Headshot()
        self.shot.changed.connect(self.on_headshot)
        lay.addWidget(self.shot)
        col = QVBoxLayout()
        self.name = QLineEdit(placeholderText="name (folder in ~/Documents/characters)")
        col.addWidget(self.name)
        self.sex = QButtonGroup(self)
        row = QHBoxLayout()
        for i, t in enumerate(("Woman", "Man")):
            r = QRadioButton(t)
            r.setChecked(i == 0)
            self.sex.addButton(r, i)
            row.addWidget(r)
        self.sex.idToggled.connect(lambda *_: (self.refresh_looks(), self.default_body()))
        col.addLayout(row)
        self.kind = QButtonGroup(self)
        row2 = QHBoxLayout()
        tips = ("A real person: only an adult who gave permission", "A fictional or AI-made person",
                "A cartoon character: the first step makes them realistic")
        for i, t in enumerate(("Real", "Fictional", "Cartoon")):
            r = QRadioButton(t)
            r.setToolTip(tips[i])
            self.kind.addButton(r, i)
            row2.addWidget(r)
        col.addLayout(row2)
        self.black = QCheckBox("Black")
        self.black.toggled.connect(lambda *_: (self.refresh_hair(), self.refresh_looks()))
        self.black.setToolTip("The character is Black: unlocks the [Black hair] styles and looks")
        row = QHBoxLayout()
        row.addWidget(self.black)
        self.complexion = QComboBox()
        self.complexion.addItem("Complexion: as in headshot", "")
        for k, v in P.COMPLEXIONS.items():
            self.complexion.addItem(k, k)
            self.complexion.setItemData(self.complexion.count() - 1, v.format(who="woman"), Qt.ItemDataRole.ToolTipRole)
        self.complexion.currentIndexChanged.connect(self.on_complexion)
        row.addWidget(self.complexion, 1)
        col.addLayout(row)
        self.kind.idToggled.connect(lambda *_: self.on_kind())
        lay.addLayout(col, 1)
        return g

    def body_box(self):
        g = QGroupBox("Body")
        g.setToolTip("One height and one weight are picked from these ranges and used in every image")
        lay = QGridLayout(g)
        self.h_min, self.h_max = QComboBox(), QComboBox()
        self.w_min, self.w_max = QSpinBox(), QSpinBox()
        self.build = QComboBox()
        self.build.addItems(BUILDS)
        lay.addWidget(QLabel("Height"), 0, 0)
        lay.addWidget(self.h_min, 0, 1)
        lay.addWidget(QLabel("to"), 0, 2)
        lay.addWidget(self.h_max, 0, 3)
        lay.addWidget(QLabel("Weight"), 1, 0)
        lay.addWidget(self.w_min, 1, 1)
        lay.addWidget(QLabel("to"), 1, 2)
        lay.addWidget(self.w_max, 1, 3)
        lay.addWidget(QLabel("Build"), 2, 0)
        lay.addWidget(self.build, 2, 1, 1, 3)
        self.metric = QSettings("airbudd", "casting-couch").value("metric", False, type=bool)
        lay.addWidget(QLabel("Units"), 3, 0)
        lay.addWidget(self.units_row(), 3, 1, 1, 3)
        self.set_units(self.metric, keep=False)
        self.default_body()
        return g

    def body_values(self):
        """current ranges as (cm, cm, kg, kg), whatever the units"""
        hs = [c.currentData() for c in (self.h_min, self.h_max)]
        ws = [s.value() for s in (self.w_min, self.w_max)]
        if self.metric:
            return hs[0], hs[1], ws[0], ws[1]
        return hs[0] * IN_CM, hs[1] * IN_CM, ws[0] * LB_KG, ws[1] * LB_KG

    def set_units(self, metric, keep=True):
        vals = self.body_values() if keep else None
        self.metric = metric
        heights = HEIGHTS_CM if metric else HEIGHTS_IN
        for c in (self.h_min, self.h_max):
            c.blockSignals(True)
            c.clear()
            for h in heights:
                c.addItem(f"{h} cm" if metric else ftin(h), h)
            c.blockSignals(False)
        for s in (self.w_min, self.w_max):
            s.setRange(35, 180) if metric else s.setRange(80, 400)
            s.setSingleStep(1 if metric else 5)
            s.setSuffix(" kg" if metric else " lb")
        if vals:
            self.set_body(*vals)

    def set_body(self, h_lo, h_hi, w_lo, w_hi):
        """takes cm/kg, shows them in the current units"""
        heights = HEIGHTS_CM if self.metric else HEIGHTS_IN
        for c, cm in ((self.h_min, h_lo), (self.h_max, h_hi)):
            v = cm if self.metric else cm / IN_CM
            c.setCurrentIndex(min(range(len(heights)), key=lambda i: abs(heights[i] - v)))
        for s, kg in ((self.w_min, w_lo), (self.w_max, w_hi)):
            s.setValue(round(kg) if self.metric else int(5 * round(kg / LB_KG / 5)))

    def default_body(self):
        man = self.sex.checkedId() == 1 if hasattr(self, "sex") else False
        lo, hi, wl, wh = (68, 73, 160, 200) if man else (63, 67, 115, 145)   # inches / lb
        self.set_body(lo * IN_CM, hi * IN_CM, wl * LB_KG, wh * LB_KG)

    def units_row(self):
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.units = QButtonGroup(self)
        for i, t in enumerate(("ft / lb", "cm / kg")):
            r = QRadioButton(t)
            r.setChecked(i == int(self.metric))
            self.units.addButton(r, i)
            lay.addWidget(r)
        lay.addStretch(1)
        self.units.idToggled.connect(self.on_units)
        return w

    def on_units(self, i, checked):
        if not checked:
            return
        self.set_units(i == 1)
        QSettings("airbudd", "casting-couch").setValue("metric", i == 1)

    def outfit_box(self):
        g = QGroupBox("Outfits")
        lay = QGridLayout(g)
        self.era = QComboBox()
        self.era.addItems(L.ERAS)
        self.era.currentIndexChanged.connect(self.refresh_films)
        self.film = QComboBox()
        self.film.currentIndexChanged.connect(self.refresh_looks)
        self.other = QCheckBox("+ other sex's looks")
        self.skimpy = QCheckBox("Allow Skimpy (full body only)")
        for c in (self.other, self.skimpy):
            c.toggled.connect(self.refresh_looks)
        self.looks = QListWidget()
        self.looks.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.looks.setMinimumHeight(80)
        self.looks.setIconSize(QSize(48, 27))   # outfit thumbnails from the contact sheets; hover for a bigger one
        self.looks.itemSelectionChanged.connect(self.update_count_hint)
        self.count = QSpinBox()
        self.count.setRange(1, 40)
        self.count.setValue(4)
        self.count_hint = QLabel()
        lay.addWidget(QLabel("Time period"), 0, 0)
        lay.addWidget(self.era, 0, 1)
        lay.addWidget(QLabel("Movie"), 1, 0)
        lay.addWidget(self.film, 1, 1)
        lay.addWidget(self.other, 2, 0, 1, 2)
        lay.addWidget(self.skimpy, 3, 0, 1, 2)
        lay.addWidget(self.looks, 4, 0, 1, 2)
        row = QHBoxLayout()
        row.addWidget(QLabel("Random looks:"))
        row.addWidget(self.count)
        row.addWidget(self.count_hint, 1)
        lay.addLayout(row, 5, 0, 1, 2)
        return g

    def hair_box(self):
        g = QGroupBox("Hair")
        lay = QGridLayout(g)
        self.hair_search = QLineEdit(placeholderText="search name, movie, or description…")
        self.hair_search.setClearButtonEnabled(True)
        self.hair_search.textChanged.connect(self.refresh_hair_styles)
        self.hair_sec = QComboBox()
        self.hair_sec.currentIndexChanged.connect(self.refresh_hair_styles)
        self.hair_style = QComboBox()
        self.hair_style.currentIndexChanged.connect(
            lambda *_: self.hair_style.setToolTip(getattr(self.hair_style.currentData(), "text", "")))
        self.hair_color = QLineEdit(placeholderText="optional color, e.g. jet black, copper red, honey blonde")
        lay.addWidget(QLabel("Search"), 0, 0)
        lay.addWidget(self.hair_search, 0, 1)
        lay.addWidget(QLabel("Group"), 1, 0)
        lay.addWidget(self.hair_sec, 1, 1)
        lay.addWidget(QLabel("Style"), 2, 0)
        lay.addWidget(self.hair_style, 2, 1)
        lay.addWidget(QLabel("Color"), 3, 0)
        lay.addWidget(self.hair_color, 3, 1)
        return g

    def place_box(self):
        g = QGroupBox("Place")
        g.setToolTip("Each look goes to a different place, with a prop from the Location Library")
        lay = QGridLayout(g)
        self.cat = QComboBox()
        self.cat.currentIndexChanged.connect(self.refresh_locations)
        self.loc = QComboBox()
        self.cat.setToolTip("Period and fantasy costumes usually go to Themed worlds; pick anything for the gag.")
        lay.addWidget(QLabel("Kind"), 0, 0)
        lay.addWidget(self.cat, 0, 1)
        lay.addWidget(QLabel("Place"), 1, 0)
        lay.addWidget(self.loc, 1, 1)
        return g

    def mood_box(self):
        g = QGroupBox("Mood")
        lay = QGridLayout(g)
        self.mood = QComboBox()
        self.mood.addItems(list(P.MOODS) + [P.RANDOM_MOOD])
        self.mood.setCurrentText("Content / calm")
        self.mood.currentTextChanged.connect(self.update_mood_hint)
        self.intensity = QSlider(Qt.Orientation.Horizontal)
        self.intensity.setRange(1, 5)
        self.intensity.setValue(3)
        self.intensity.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.intensity.setTickInterval(1)
        self.intensity.valueChanged.connect(self.update_mood_hint)
        self.mood_hint = QLabel()
        self.intensity.setFixedWidth(90)
        lay.addWidget(self.mood, 0, 0)
        lay.addWidget(self.intensity, 0, 1)
        lay.addWidget(self.mood_hint, 0, 2)
        self.update_mood_hint()
        return g

    def update_mood_hint(self, *_):
        n = self.intensity.value()
        m = self.mood.currentText()
        desc = "a different mood for each look" if m == P.RANDOM_MOOD else P.MOODS[m].format(she="she", her="her")
        self.mood_hint.setText(f"{n}/5")
        tip = f"{n}/5 ({P.INTENSITY[n]}): {desc}. Used in the full-body, place and pose images."
        for w in (self.mood, self.intensity, self.mood_hint):
            w.setToolTip(tip)

    def steps_box(self):
        g = QGroupBox("Steps")
        lay = QGridLayout(g)
        self.s_up = QCheckBox("Upscale")
        self.s_poses = QCheckBox("Poses")
        self.s_expr = QCheckBox("Expressions")
        self.s_poses.setChecked(True)
        lay.addWidget(self.s_up, 0, 0)
        lay.addWidget(self.s_poses, 0, 1)
        lay.addWidget(self.s_expr, 0, 2)
        self.s_poses.setToolTip("A 12-pose sheet per look")
        self.s_expr.setToolTip("A 12-emotion sheet per look, in that look's outfit")
        self.backend = QComboBox()
        for k, label in P.BACKENDS.items():
            self.backend.addItem(label, k)
        self.backend.setToolTip("Choose the image generator: Codex (gpt-image-2), Google (Antigravity / agy), or Nano Banana 3 (Gemini API, ~$0.05 per 2K image)")
        lay.addWidget(QLabel("Generator"), 1, 0)
        lay.addWidget(self.backend, 1, 1, 1, 2)
        self.image_size = QComboBox()
        for k, label in P.IMAGE_SIZES.items():
            self.image_size.addItem(label, k)
        self.image_size.setCurrentIndex(self.image_size.findData(P.DEFAULT_IMAGE_SIZE))
        self.image_size.setToolTip("Nano Banana image size. SlopCannon shrinks references to 2048 px, so 2K is the most it uses; "
                                   "1K is a cheaper draft. Codex and Google choose their own size.")
        lay.addWidget(QLabel("Resolution"), 2, 0)
        lay.addWidget(self.image_size, 2, 1, 1, 2)
        self.backend.currentIndexChanged.connect(
            lambda _=None: self.image_size.setEnabled(self.backend.currentData() == "nanobanana"))
        self.image_size.setEnabled(self.backend.currentData() == "nanobanana")
        return g

    # ---------- data refresh ----------
    def refresh_films(self):
        era = self.era.currentText()
        self.film.blockSignals(True)
        self.film.clear()
        fs = [f for f in self.films if era == "Any" or era in f.eras]
        self.film.addItem(f"Any movie in this period ({len(fs)})", None)
        for f in fs:
            w = sum(not lk.men for lk in f.looks)
            self.film.addItem(f"{f.title}  [{w}W/{len(f.looks) - w}M]", f)
            self.film.setItemData(self.film.count() - 1, f.vibe, Qt.ItemDataRole.ToolTipRole)
        self.film.blockSignals(False)
        self.refresh_looks()

    def candidate_films(self):
        f = self.film.currentData()
        if f:
            return [f]
        era = self.era.currentText()
        return [x for x in self.films if era == "Any" or era in x.eras]

    def look_ok(self, lk):
        man = self.sex.checkedId() == 1
        if lk.men != man and not self.other.isChecked():
            return False
        if lk.skimpy and not self.skimpy.isChecked():
            return False
        if lk.black_hair and not self.black.isChecked():
            return False
        return True

    def refresh_looks(self):
        if not hasattr(self, "looks"):
            return
        self.looks.clear()
        self.thumb_queue = []
        for f in self.candidate_films():
            for lk in f.looks:
                if not self.look_ok(lk):
                    continue
                it = QListWidgetItem(f"{lk.name}  —  {lk.who}" + ("" if self.film.currentData() else f"  [{f.title}]")
                                     + ("  (Skimpy)" if lk.skimpy else ""))
                it.setToolTip(lk.text)
                it.setData(Qt.ItemDataRole.UserRole, (f.title, lk))
                self.looks.addItem(it)
                self.thumb_queue.append((it, self.film_dirs.get(f.title), T.seconds(lk.who), lk, f.standard_sheets))
        self.update_count_hint()
        self.thumb_timer.start(0)

    def load_some_thumbs(self):
        """cut/load a few thumbnails per tick so the window never stalls (first use of a film reads its sheets once)"""
        for _ in range(12):
            if not self.thumb_queue:
                self.thumb_timer.stop()
                return
            it, d, secs, lk, std = self.thumb_queue.pop(0)
            try:
                path = self.thumbs.path(d, secs, std)
            except Exception:
                path = None
            if path:
                try:
                    it.setIcon(QIcon(path))
                    it.setToolTip(f"<img src='{path}' width='360'><br>{html.escape(lk.text)}"
                                  f"<br><i>frame from the film, for picking only (never sent to the image tool)</i>")
                except RuntimeError:   # the list was refreshed and this item is gone
                    pass

    def update_count_hint(self):
        n = len(self.looks.selectedItems())
        self.count.setEnabled(n == 0)
        self.count_hint.setText(f"using {n} selected" if n else
                                f"or pick from {self.looks.count()}")

    def refresh_hair(self):
        if not hasattr(self, "hair_sec"):
            return
        cur = self.hair_sec.currentText()
        self.hair_sec.blockSignals(True)
        self.hair_sec.clear()
        self.hair_sec.addItem("Keep current hair")
        self.hair_sec.addItem("All hairstyles")
        secs = []
        for h in self.hair:
            if (self.black.isChecked() or not h.black_hair) and h.section not in secs:
                secs.append(h.section)
        self.hair_sec.addItems(secs)
        i = self.hair_sec.findText(cur)
        self.hair_sec.setCurrentIndex(max(i, 0))
        self.hair_sec.blockSignals(False)
        self.refresh_hair_styles()

    def refresh_hair_styles(self):
        q = self.hair_search.text().strip().lower() if hasattr(self, "hair_search") else ""
        sec = self.hair_sec.currentText()
        self.hair_style.clear()
        if q:
            terms = q.split()
            matches = [h for h in self.hair
                       if (self.black.isChecked() or not h.black_hair)
                       and all(t in f"{h.name} {h.section} {h.text}".lower() for t in terms)]
            if not matches:
                self.hair_style.addItem("No matching styles", None)
                self.hair_style.setEnabled(False)
                return
            self.hair_style.setEnabled(True)
            for h in matches:
                short_sec = h.section.split(" / ")[-1]
                self.hair_style.addItem(f"{h.name}  [{short_sec}]", h)
                self.hair_style.setItemData(self.hair_style.count() - 1, h.text, Qt.ItemDataRole.ToolTipRole)
            return
        if sec == "Keep current hair":
            self.hair_style.setEnabled(False)
            return
        self.hair_style.setEnabled(True)
        self.hair_style.addItem("Random from this group", "random")
        for h in self.hair:
            if (sec == "All hairstyles" or h.section == sec) and (self.black.isChecked() or not h.black_hair):
                label = f"{h.name}  [{h.section.split(' / ')[-1]}]" if sec == "All hairstyles" else h.name
                self.hair_style.addItem(label, h)
                self.hair_style.setItemData(self.hair_style.count() - 1, h.text, Qt.ItemDataRole.ToolTipRole)

    def refresh_places(self):
        self.cat.clear()
        self.cat.addItem(ANY_CAT)
        for c in dict.fromkeys(p.category for p in self.places):
            self.cat.addItem(c)
        self.cat.addItem(NO_PLACE)
        self.refresh_locations()

    def refresh_locations(self):
        c = self.cat.currentText()
        self.loc.clear()
        if c == NO_PLACE:
            self.loc.setEnabled(False)
            return
        self.loc.setEnabled(True)
        self.loc.addItem("Any (a different one per look)", None)
        for p in self.places:
            if c == ANY_CAT or p.category == c:
                self.loc.addItem(p.location, p)

    def on_kind(self):
        real = self.kind.checkedId() == 0
        if real:
            self.complexion.setCurrentIndex(0)
        self.complexion.setEnabled(not real)
        self.complexion.setToolTip("Not available for a real person." if real else
                                   "Changes the character's skin tone first; every later image follows it.")

    def on_complexion(self):
        if self.complexion.currentData():
            self.black.setChecked(True)  # every option here makes the character Black

    def on_headshot(self, f):
        if not self.name.text():
            rel = os.path.relpath(os.path.abspath(f), CHAR_DIR)
            self.name.setText(rel.split(os.sep)[0] if not rel.startswith("..") and os.sep in rel
                              else os.path.splitext(os.path.basename(f))[0])
        sz = QImageReader(f).size()
        self.s_up.setChecked(min(sz.width(), sz.height()) < 1500)
        self.s_up.setText("Upscale")
        self.s_up.setToolTip(f"Upscale the headshot first (it is {sz.width()}x{sz.height()}; cached after the first time)")

    # ---------- plan / run ----------
    def make_plan(self):
        st = self.start
        meta = st["meta"] if st else {}
        if not self.shot.path and not st:
            raise ValueError("Pick a headshot first.")
        if self.kind.checkedId() < 0 and not meta.get("kind"):
            raise ValueError("Say who this is: a real adult who gave permission, a fictional person, or a cartoon.")
        name = meta.get("name") or self.name.text().strip() or "unnamed"
        # a continued run keeps the original run's real/fictional/cartoon answer (so nothing unlocks by continuing)
        kind = meta.get("kind") or ("real", "fictional", "cartoon")[self.kind.checkedId()]
        man = meta["man"] if "man" in meta else self.sex.checkedId() == 1
        h = sorted([self.h_min.currentData(), self.h_max.currentData()])
        w = sorted([self.w_min.value(), self.w_max.value()])
        step = 1 if self.metric else 5
        body = P.Body(random.randint(*h), random.randrange(w[0], w[1] + 1, step) if w[1] - w[0] >= step else w[0],
                      "" if self.build.currentIndex() == 0 else self.build.currentText(), self.metric)
        sel = [it.data(Qt.ItemDataRole.UserRole) for it in self.looks.selectedItems()]
        pool = sel or [self.looks.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.looks.count())]
        if not pool and not (st and st["step"] in ("fullbody", "place", "poses", "expressions")):
            raise ValueError("No looks match these filters.")
        count = len(sel) if sel else self.count.value()
        c = self.cat.currentText()
        if c == NO_PLACE:
            places = []
        elif self.loc.currentData():
            places = [self.loc.currentData()]
        else:
            places = [p for p in self.places if c == ANY_CAT or p.category == c]
        shots = P.pick_shots(pool, count, places, mood=self.mood.currentText(), intensity=self.intensity.value()) if pool else []
        # Continuing from a full-body/place image keeps its outfit, unless outfits are selected that differ from it:
        # then that image is only the face/hair base and new full-body shots are made in the selected outfits
        # (AirBudd 2026-11-23: a picked outfit was silently ignored on step 3).
        new_outfit = bool(sel) and st and st["step"] in ("fullbody", "place") and \
            meta.get("look") not in [lk.name for _, lk in sel]
        if new_outfit and meta.get("body"):
            body = P.Body(*meta["body"])   # same body, new clothes
        if st and st["step"] in ("fullbody", "place", "poses", "expressions") and not new_outfit:
            look = L.Look(meta["look"], meta.get("who", ""), meta.get("text", ""), meta.get("men", False),
                          meta.get("skimpy", False))
            if meta.get("body"):
                body = P.Body(*meta["body"])   # same body as the image being continued
            mood = shots[0].mood if shots else self.mood.currentText()
            if st["step"] == "fullbody":
                one = P.pick_shots([(meta["film"], look)], 1, places, mood=self.mood.currentText(),
                                   intensity=self.intensity.value())[0]
                one.fb_path = st["path"]
            else:   # from a place image: keep its place, redo the poses (and expression sheet) with new settings
                place = L.Place("", meta["place"], [meta.get("prop", "")]) if meta.get("place") else None
                one = P.Shot(look, meta["film"], place, meta.get("prop", ""), mood, self.intensity.value(),
                             fb_path=meta["fb"], place_path=st["path"])
            shots = [one]
        hair = None
        if self.hair_search.text().strip():
            hair = self.hair_style.currentData()
            if hair is None:
                raise ValueError("No hairstyle matches your search — clear Search or pick a style.")
        elif self.hair_sec.currentText() != "Keep current hair":
            hair = self.hair_style.currentData()
            if hair == "random":
                hair = random.choice([self.hair_style.itemData(i) for i in range(1, self.hair_style.count())])
        out = os.path.join(CHAR_DIR, name, time.strftime("casting_couch_%Y%m%d_%H%M%S"))
        if kind == "real" and self.complexion.currentData():
            raise ValueError("Complexion changes are for fictional and cartoon characters only, never a real person.")
        plan = P.Plan(name, self.shot.path or st["path"], out, man, kind, body, hair, self.hair_color.text().strip(),
                      shots, self.s_up.isChecked(), bool(places), self.s_poses.isChecked(), self.s_expr.isChecked(),
                      complexion=self.complexion.currentData() or "",
                      backend=self.backend.currentData() or "codex",
                      image_size=self.image_size.currentData() or P.DEFAULT_IMAGE_SIZE,
                      start={"step": st["step"], "path": st["path"], "meta": meta} if st else None)
        P.build(plan)
        return plan

    def show_plan(self, plan):
        lines = [f"Character: {plan.name} ({plan.kind}), body: {plan.body.words(plan.man)}",
                 f"Hair: {plan.hair.name if plan.hair else 'keep current'}" + (f", {plan.hair_color}" if plan.hair_color else ""),
                 f"Generator: {P.BACKENDS.get(plan.backend, plan.backend)}"
                 + (f", {plan.image_size}" if plan.backend == "nanobanana" else ""),
                 f"Output: {plan.out_dir}"]
        if plan.start:
            lines.append(f"Continuing from: {plan.start['path']} ({plan.start['step']}); nothing before it is redone")
        lines += [f"{len(plan.jobs)} images:", ""]
        for i, j in enumerate(plan.jobs, 1):
            lines += [f"[{i}] {j.step.upper()}: {j.label}", f"    -> {os.path.basename(j.output)}", f"    {j.prompt}", ""]
        self.log.setPlainText("\n".join(lines))

    def preview(self):
        try:
            self.plan = self.make_plan()
        except ValueError as e:
            QMessageBox.information(self, "The Casting Couch", str(e))
            return
        self.show_plan(self.plan)
        self.log_win.show()
        self.log_win.raise_()
        self.status.setText(f"Preview only: {len(self.plan.jobs)} images. Generate uses this exact plan "
                            f"(Preview again to reroll the random picks).")

    def generate(self):
        if not self.plan or any(j.done for j in self.plan.jobs) or not self.log.toPlainText():
            try:
                self.plan = self.make_plan()
            except ValueError as e:
                QMessageBox.information(self, "The Casting Couch", str(e))
                return
            self.show_plan(self.plan)
        self.plan.backend = self.backend.currentData() or "codex"
        self.plan.image_size = self.image_size.currentData() or P.DEFAULT_IMAGE_SIZE
        self.save_last()
        P.save_plan(self.plan)
        self.results.clear()
        self.worker = Worker(self.plan.jobs, self.plan.backend, self.plan.image_size)
        self.worker.progress.connect(self.on_progress)
        self.worker.finished_all.connect(self.on_done)
        self.go_btn.setEnabled(False)
        self.preview_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.open_btn.setEnabled(True)
        self.worker.start()

    def on_progress(self, i, ok, msg):
        j = self.plan.jobs[i]
        n = len(self.plan.jobs)
        if ok is None:
            self.status.setText(f"[{i + 1}/{n}] {j.step}: {j.label} …")
            return
        self.log.appendPlainText(f"{'OK  ' if ok else ('SKIP' if msg.startswith('input missing') else 'FAIL')} [{i + 1}/{n}] {os.path.basename(j.output)}  {msg}")
        if ok:
            self.add_result(j)

    def add_result(self, j):
        it = QListWidgetItem(QIcon(QPixmap(j.output).scaled(240, 240, Qt.AspectRatioMode.KeepAspectRatio,
                                                             Qt.TransformationMode.SmoothTransformation)),
                             f"{j.step}: {os.path.basename(j.output)}")
        it.setData(Qt.ItemDataRole.UserRole, j.output)
        it.setData(Qt.ItemDataRole.UserRole + 1, j)
        it.setToolTip(j.label)
        self.results.addItem(it)

    def result_menu(self, pos):
        it = self.results.itemAt(pos)
        if not it:
            return
        j = it.data(Qt.ItemDataRole.UserRole + 1)
        m = QMenu(self)
        nxt = {"upscale": "hair / complexion / outfits", "complexion": "hair / outfits", "hair": "complexion / outfits",
               "fullbody": "place, poses and expression sheet", "place": "poses and expression sheet",
               "poses": "the pose sheet (rerolled)", "expressions": "the expression sheet (rerolled)"}[j.step]
        a = m.addAction(f"Continue from here: redo {nxt} with the current settings")
        b = m.addAction("Open image")
        c = m.addAction("Show its prompt in the log")
        got = m.exec(self.results.mapToGlobal(pos))
        if got == a:
            if j.step in ("poses", "expressions"):   # reroll the sheet: continue from the image it was made from
                src = j.images[0]
                step = "place" if src != j.meta.get("fb") else "fullbody"
                if step == "place":
                    self.set_start({"step": "place", "path": src, "meta": j.meta})
                else:
                    self.set_start({"step": "fullbody", "path": j.meta["fb"], "meta": j.meta})
                if j.step == "expressions":
                    self.s_expr.setChecked(True)
            else:
                self.set_start({"step": j.step, "path": j.output, "meta": j.meta})
        elif got == b:
            open_path(j.output)
        elif got == c:
            self.log.appendPlainText(f"\n--- {j.label}\n{j.prompt}\n")
    
    def set_start(self, st):
        self.start = st
        self.plan = None
        if not st:
            self.start_label.setVisible(False)
            self.start_clear.setVisible(False)
            return
        what = {"upscale": "the upscaled headshot", "complexion": "the complexion image", "hair": "the hair image",
                "fullbody": f"the full-body shot of {st['meta'].get('look', '?')}",
                "place": f"{st['meta'].get('look', '?')} at {st['meta'].get('place', '?')}"}[st["step"]]
        self.start_label.setText(f"Continuing from {what}")
        self.start_label.setToolTip(f"{st['path']}\nSteps before it are kept; the rest use the current settings.")
        self.start_label.setVisible(True)
        self.start_clear.setVisible(True)

    def load_run(self):
        d = QFileDialog.getExistingDirectory(self, "A casting_couch_… folder", CHAR_DIR)
        if not d:
            return
        try:
            info, jobs = P.load_run(d)
        except (OSError, ValueError, KeyError) as e:
            QMessageBox.information(self, "The Casting Couch", f"Couldn't read {d}/prompts.json: {e}")
            return
        self.results.clear()
        for j in jobs:
            self.add_result(j)
        self.status.setText(f"Loaded {len(jobs)} images from {d}. Right-click one to continue from it.")

    def on_done(self, msg):
        ok = sum(1 for j in self.plan.jobs if j.ok)
        self.status.setText(f"{msg} {ok}/{len(self.plan.jobs)} images in {self.plan.out_dir}")
        self.log.appendPlainText(msg)
        self.go_btn.setEnabled(True)
        self.preview_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)

    def stop(self):
        if self.worker:
            self.worker.stop = True
            self.stop_btn.setEnabled(False)
            self.status.setText("Stopping after the current image…")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("casting-couch")
    app.setDesktopFileName("casting-couch")   # Wayland app id: Hyprland floats it at 1024x768
    m = Main()
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        m.shot.set(sys.argv[1])
    m.show()
    sys.exit(app.exec())
