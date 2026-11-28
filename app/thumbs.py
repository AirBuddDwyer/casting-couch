"""Small outfit thumbnails cut from the contact sheets in ~/dl/outfit_mining (display only: never sent to the image tool).

Each look's timestamp points at one tile of its film's contact sheets. Sheets come in two layouts (6 across every 30 s,
8 across every 45 s, row heights by aspect ratio), so the grid is worked out once per folder by reading the timestamps
burned into the left column with tesseract, and saved to grids.json.
"""
import glob
import json
import os
import re
import subprocess
import tempfile

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage

MINING = os.path.expanduser("~/dl/outfit_mining")
CACHE = os.path.join(os.path.realpath(os.path.expanduser("~/Documents/characters")), ".casting_couch_cache", "thumbs")
GRIDS = os.path.join(CACHE, "grids.json")
TIME = re.compile(r"\b(\d{1,2}):(\d\d):(\d\d)")


def seconds(who):
    m = TIME.search(who or "")
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) if m else None


def _norm(s):
    s = re.sub(r"\(\d{4}[^)]*\)|\b(19|20)\d\d\b|\b(the|and|a)\b", " ", s.lower().replace("&", " ").replace("_", " "))
    return re.sub(r"[^a-z0-9]", "", s)


def sheet_dirs():
    return sorted({os.path.dirname(p) for p in glob.glob(os.path.join(MINING, "**", "sheet_01.jpg"), recursive=True)})


def find_dir(film_title, film_file_text, dirs):
    m = re.search(r"Sheets: `([^`]+)`", film_file_text or "")
    if m:
        d = os.path.expanduser(m[1]).rstrip("/")
        if os.path.exists(os.path.join(d, "sheet_01.jpg")):
            return d
    t = _norm(film_title.split(" — ")[0])
    best = None
    for d in dirs:
        n = _norm(os.path.basename(d).replace("_", " "))
        if not n:
            continue
        if n == t:
            return d
        if (t.startswith(n) or n.startswith(t)) and min(len(n), len(t)) >= 4:
            diff = abs(len(n) - len(t))
            if best is None or diff < best[0]:
                best = (diff, d)
    return best[1] if best else None


def _ocr(im, x, y, w, h, scale=3):
    """timestamps found in a region of the sheet -> [(x, y, seconds)] in sheet pixels"""
    part = im.copy(x, y, w, h).scaled(w * scale, h * scale, Qt.AspectRatioMode.IgnoreAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        tmp = f.name
    part.save(tmp)
    try:
        out = subprocess.run(["tesseract", tmp, "-", "--psm", "11", "tsv"], capture_output=True, text=True,
                             timeout=90).stdout
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    finally:
        os.unlink(tmp)
    pts = []
    for line in out.splitlines()[1:]:
        c = line.split("\t")
        if len(c) >= 12:
            m = TIME.search(c[11])
            if m:
                pts.append((x + int(c[6]) / scale, y + int(c[7]) / scale, int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])))
    return pts


def _median(v):
    v = sorted(v)
    return v[len(v) // 2] if v else None


STANDARD = {"cols": 6, "interval": 30, "rows": 8}   # mine.sh layout ("sheet n covers 0:24 x (n-1) onward")


def detect_grid(d, standard=False):
    """-> {"cols", "interval", "tile_w", "tile_h", "rows", "sheet_secs"} or None.
    Older sheet layouts: read every timestamp on sheet 1, then keep the grid that predicts the most of them."""
    im = QImage(os.path.join(d, "sheet_01.jpg"))
    W, H = im.width(), im.height()
    if standard:
        g = dict(STANDARD)
    else:
        ocr_cache = os.path.join(CACHE, "ocr_" + _norm(os.path.basename(d)) + ".json")
        try:
            pts = json.load(open(ocr_cache))
        except (OSError, ValueError):
            pts = []
            for y in range(0, H, 800):   # in bands, so tesseract stays fast
                pts += _ocr(im, 0, y, W, min(820, H - y), scale=2)
            json.dump(pts, open(ocr_cache, "w"))
        best = None
        for cols in (6, 8):
            tw = W / cols
            for rows in range(4, 20):
                th = H / rows
                if not (1.15 <= tw / th <= 2.9):
                    continue
                for interval in (30, 45, 60):
                    # a label only agrees if it sits in the top-left corner of the tile it predicts
                    hit = sum(1 for x, y, s in pts if (int(y // th) * cols + int(x // tw)) * interval == s
                              and y % th < 0.2 * th and x % tw < 0.25 * tw)
                    if best is None or hit > best[0]:
                        best = (hit, {"cols": cols, "interval": interval, "rows": rows})
        if not best or best[0] < 1:
            return None
        g = best[1]
    g["tile_w"] = W / g["cols"]
    g["tile_h"] = H / g["rows"]
    g["sheet_secs"] = g["rows"] * g["cols"] * g["interval"]
    return g


class Thumbs:
    def __init__(self):
        os.makedirs(CACHE, exist_ok=True)
        try:
            self.grids = json.load(open(GRIDS))
        except (OSError, ValueError):
            self.grids = {}
        self._sheets = {}

    def grid(self, d, standard=False):
        if d not in self.grids:
            self.grids[d] = detect_grid(d, standard)
            tmp = GRIDS + ".tmp"
            json.dump(self.grids, open(tmp, "w"), indent=1)
            os.replace(tmp, GRIDS)
        return self.grids[d]

    def path(self, d, t, standard=False):
        """cached thumbnail path for time t (s) in folder d, cutting it on first use; None if not possible"""
        if not d or t is None:
            return None
        out = os.path.join(CACHE, f"{_norm(os.path.basename(d))}_{t}.jpg")
        if os.path.exists(out):
            return out
        g = self.grid(d, standard)
        if not g:
            return None
        n, rest = divmod(t, g["sheet_secs"])
        sheet = os.path.join(d, f"sheet_{n + 1:02d}.jpg")
        if not os.path.exists(sheet):
            return None
        idx = rest // g["interval"]
        r, c = divmod(idx, g["cols"])
        if sheet not in self._sheets:
            if len(self._sheets) > 6:
                self._sheets.clear()
            self._sheets[sheet] = QImage(sheet)
        im = self._sheets[sheet]
        y = int(r * g["tile_h"])
        if y >= im.height():
            return None
        tile = im.copy(int(c * g["tile_w"]), y, int(g["tile_w"]), int(g["tile_h"]))
        tile.scaledToWidth(240, Qt.TransformationMode.SmoothTransformation).save(out, quality=82)
        return out
