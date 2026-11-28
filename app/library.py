"""Parse the airbudd_plays_with_dolls libraries (outfits, hairstyles, locations) into plain Python data.

The markdown files stay the source of truth; this only reads them, so editing a library updates the app on next launch.
"""
import os
import re
from dataclasses import dataclass, field

LIB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENTRY = re.compile(r"^- \*\*(.+?)\*\*\s*(?:\(([^)]*)\))?\s*:\s*(.+)$")
SKIMPY = "Skimpy: last step only (order rule)."
BLACK = "[Black hair]"


@dataclass
class Look:
    name: str
    who: str          # character + timestamp, e.g. "Cher, 0:03:00"
    text: str         # prompt-ready clothing description (tags stripped)
    men: bool = False
    skimpy: bool = False
    black_hair: bool = False


@dataclass
class Film:
    title: str
    file: str
    group: str        # index section, e.g. "'90s and '00s teen and high school"
    vibe: str
    eras: list        # decade buckets used by the time-period filter
    looks: list = field(default_factory=list)
    standard_sheets: bool = False   # mine.sh layout: 6 across, every 30 s, 8 rows
    sheets: str = ""  # the film file's "Sheets: `…`" text, if any (thumbs.py finds the contact sheets with it)


@dataclass
class Hair:
    name: str
    text: str
    section: str
    black_hair: bool = False


@dataclass
class Place:
    category: str
    location: str
    props: list


# films whose setting spans or misleads the year in their vibe line
ERA_OVERRIDE = {
    "Goodfellas": ["1900s-1950s", "1960s", "1970s"],
    "The Twilight Saga: Eclipse": ["2000s"],
    "Midsommar": ["2010s+"],
    "Hallmark Christmas": ["2010s+"],
    "Frasier": ["1990s", "2000s"],
    "Hustlers": ["2000s", "2010s+"],
    "Boogie Nights": ["1970s", "1980s"],
}

ERAS = ["Any", "Pre-1900 (period)", "1900s-1950s", "1960s", "1970s", "1980s", "1990s", "2000s", "2010s+"]


def era_of(group, vibe, title):
    for k, v in ERA_OVERRIDE.items():
        if title.startswith(k):
            return v
    return [_era1(group, vibe, title)]


def _era1(group, vibe, title):
    if group.lower().startswith("period"):
        return "Pre-1900 (period)" if not re.search(r"19[0-5]\ds", vibe) else "1900s-1950s"
    m = re.search(r"\b(1[789]\d\d|20[0-2]\d)", vibe) or re.search(r"\((\d{4})", title)
    if not m:
        return "Any"
    y = int(m.group(1))
    if y < 1900:
        return "Pre-1900 (period)"
    if y < 1960:
        return "1900s-1950s"
    if y >= 2010:
        return "2010s+"
    return f"{y // 10 * 10}s"


def _strip_tags(s):
    return s.replace(SKIMPY, "").replace(BLACK, "").strip().rstrip(".").strip() + "."


def load_outfits():
    d = os.path.join(LIB, "outfit_library")
    idx = open(os.path.join(d, "README.md"), encoding="utf-8").read()
    films, group = [], ""
    for line in idx.splitlines():
        if line.startswith("## "):
            group = line[3:].strip()
        m = re.match(r"^\| \[(.+?)\]\((.+?\.md)\) \| \d+/\d+ \| (.+?) \|$", line)
        if not m:
            continue
        title, fn, vibe = m.groups()
        f = Film(title, fn, group, vibe, era_of(group, vibe, title))
        men = False
        text = open(os.path.join(d, fn), encoding="utf-8").read()
        m2 = re.search(r"Sheets: `[^`]+`", text)
        f.sheets = m2.group(0) if m2 else ""
        f.standard_sheets = "sheet n covers 0:24" in text
        for l in text.splitlines():
            if l.startswith("Men's looks"):
                men = True
            e = ENTRY.match(l)
            if e:
                name, who, text = e.groups()
                f.looks.append(Look(name, who or "", _strip_tags(text), men, SKIMPY in text, BLACK in text))
        films.append(f)
    return films


def load_hair():
    out, section, sub = [], "", ""
    black_section = False
    for l in open(os.path.join(LIB, "hairstyle_library.md"), encoding="utf-8").read().splitlines():
        if l.startswith("## "):
            section, sub = l[3:].strip(), ""
            black_section = BLACK in section
        elif l.startswith("### "):
            sub = l[4:].strip()
        e = ENTRY.match(l)
        if e and section:
            name, who, text = e.groups()
            text = re.split(r"\s*\*Types:\*", text)[0]
            label = section.split(" — ")[0] + (f" / {sub}" if sub else "")
            out.append(Hair(name + (f" ({who})" if who else ""), _strip_tags(text), label,
                            black_section or BLACK in l))
    return out


def load_places():
    out, cat, cols = [], "", 0
    for l in open(os.path.join(LIB, "location_library.md"), encoding="utf-8").read().splitlines():
        if l.startswith("## "):
            cat = l[3:].strip()
            continue
        if not l.startswith("| ") or l.startswith("| ---") or l.startswith("| Location") or l.startswith("| Costume"):
            continue
        cells = [c.strip() for c in l.strip("|").split("|")]
        if len(cells) == 2:
            locs, props = [cells[0]], cells[1]
        elif len(cells) == 3:          # themed worlds: costume type | several locations | props -> one Place each
            locs, props = [f"{l.strip()} ({cells[0]})" for l in cells[1].split(",") if l.strip()], cells[2]
        else:
            continue
        for loc in locs:
            out.append(Place(cat, loc, [p.strip() for p in props.split(",") if p.strip()]))
    return out


if __name__ == "__main__":
    fs, hs, ps = load_outfits(), load_hair(), load_places()
    print(len(fs), "films", sum(len(f.looks) for f in fs), "looks;", len(hs), "hairstyles;", len(ps), "places")
    from collections import Counter
    print(Counter(e for f in fs for e in f.eras))
    print(sorted({p.category for p in ps}))
