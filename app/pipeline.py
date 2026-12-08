"""Turn the app's choices into an ordered list of gpt-image-2 jobs (the airbudd_plays_with_dolls chain).

Chain per run:  headshot -> [upscale] -> [hair restyle] -> per look: full body -> [place + prop] -> [pose sheet]
                plus one [expression sheet] off the hair/base image.
Each job's output is a later job's --image, so the face, hair and outfit carry forward.
Skimpy looks end their chain (order rule): they get the full-body step only.
"""
import hashlib
import json
import shutil
import os
import random
import re
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass, field

# cross-platform image generator wrapper (Windows/macOS/Linux): Codex CLI, Google Antigravity CLI (`agy`), or Nano Banana 3 (Gemini API)
GEN = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "imagegen.py")]
BACKENDS = {
    "codex": "Codex (gpt-image-2)",
    "google": "Google (Antigravity / agy)",
    "nanobanana": "Nano Banana 3 (Gemini API)",
}
# Nano Banana output size (imagegen.py --image-size); Codex and Google pick their own. SlopCannon shrinks references to 2048 px on the long side.
IMAGE_SIZES = {
    "1K": "1K draft (~$0.034)",
    "2K": "2K (~$0.05, what SlopCannon uses)",
    "4K": "4K (~$0.11, SlopCannon shrinks it to 2K)",
}
DEFAULT_IMAGE_SIZE = "2K"
STEP_ASPECT = {
    "upscale": "1:1",
    "complexion": "1:1",
    "hair": "1:1",
    "fullbody": "2:3",
    "place": "16:9",
    "poses": "4:3",
    "expressions": "4:3",
}
# prep-step cache on the HDD next to the characters (hard links, so it costs no space): same inputs + same prompt = reuse
CACHE = os.path.join(os.path.realpath(os.path.expanduser("~/Documents/characters")), ".casting_couch_cache")
CACHE_STEPS = {"upscale", "complexion", "hair"}
PREP_STEPS = ("upscale", "complexion", "hair")


@dataclass
class Body:
    height: int         # inches, or cm when metric
    weight: int         # lb, or kg when metric
    build: str          # "" = derive from height/weight
    metric: bool = False

    def bmi(self):
        if self.metric:
            return self.weight / (self.height / 100) ** 2
        return 703 * self.weight / (self.height * self.height)

    def words(self, man):
        build = self.build or derive_build(self.bmi(), man)
        if self.metric:
            return f"about {self.height} cm tall and about {self.weight} kg, {build} build"
        ft, inch = divmod(self.height, 12)
        return f"about {ft}'{inch}\" tall and about {self.weight} lb, {build} build"


def derive_build(bmi, man):
    if bmi < 18.5:
        return "very slim"
    if bmi < 22:
        return "slim"
    if bmi < 25:
        return "athletic" if man else "average, toned"
    if bmi < 29:
        return "stocky" if man else "curvy"
    if bmi < 34:
        return "heavyset" if man else "full-figured, plus-size"
    return "big and heavy" if man else "plus-size"


# mood -> how it reads on the face and body ({she}/{her} filled in per character)
MOODS = {
    "Thrilled to be here": "beaming and delighted, thrilled to be here",
    "Happy": "relaxed and happy, an easy natural smile",
    "Content / calm": "calm and content, a soft closed-mouth smile at most",
    "Neutral / deadpan": "neutral and deadpan, no smile, unreadable",
    "Bored": "bored out of {her} mind, heavy-lidded eyes, slouching, no smile",
    "Awkward / embarrassed": "awkward and embarrassed, a tight forced smile, wishing nobody would look at {her}",
    "Bewildered": "bewildered and confused, brow furrowed, mouth slightly open, no idea why {she} is here",
    "Suspicious": "suspicious and wary, narrowed eyes, side-eyeing the people around {her}",
    "Sad": "sad and downcast, glassy eyes, mouth turned down, no smile",
    "Scared": "scared and nervous, wide eyes, tense shoulders, ready to bolt",
    "Annoyed": "annoyed and impatient, eyes rolling, tight lips, no smile",
    "Enraged": "enraged, a furious glare, clenched jaw, flared nostrils",
    "Smug": "smug, a self-satisfied smirk, chin up",
    "Mischievous": "mischievous, a sly grin, clearly up to something",
}
RANDOM_MOOD = "Random mood per look"

# complexion change: fictional and cartoon characters only (never a real person; build() refuses)
COMPLEXIONS = {
    "Yellowbone": "a light-skinned Black {who}: light golden-beige skin with warm yellow undertones",
    "Redbone": "a light-to-medium-skinned Black {who}: warm light-brown skin with reddish, copper undertones",
    "Caramel": "a Black {who} with medium caramel-brown skin and warm golden undertones",
    "Brown-skinned": "a Black {who} with rich medium-brown skin",
    "Dark-skinned": "a Black {who} with deep dark-brown skin and cool undertones",
}
INTENSITY = {1: "barely there, very subtle", 2: "mild", 3: "clear", 4: "strong", 5: "extreme, over the top"}


@dataclass
class Shot:
    look: object        # library.Look
    film: str
    place: object = None  # library.Place
    prop: str = ""
    mood: str = "Content / calm"
    intensity: int = 3
    fb_path: str = ""      # continuing: reuse this full-body image instead of making one
    place_path: str = ""   # continuing: reuse this place image too


@dataclass
class Job:
    step: str           # upscale | hair | fullbody | place | poses | expressions
    label: str
    prompt: str
    images: list        # paths; a path may not exist yet if an earlier job makes it
    output: str
    done: bool = False
    ok: bool = None
    meta: dict = field(default_factory=dict)   # look/film/body/full-body path, so a later run can continue from it


@dataclass
class Plan:
    name: str
    headshot: str
    out_dir: str
    man: bool
    kind: str           # "real" | "fictional" | "cartoon"
    body: Body
    hair: object = None     # library.Hair or None (keep current hair)
    hair_color: str = ""
    shots: list = field(default_factory=list)
    upscale: bool = True
    do_place: bool = True
    do_poses: bool = True
    do_expressions: bool = False
    mood: str = "Content / calm"   # a MOODS key or RANDOM_MOOD
    intensity: int = 3
    complexion: str = ""    # a COMPLEXIONS key, or "" to keep the headshot's
    backend: str = "codex"  # a BACKENDS key: "codex" | "google" | "nanobanana"
    image_size: str = DEFAULT_IMAGE_SIZE  # an IMAGE_SIZES key; only Nano Banana uses it
    start: dict = None      # continue from an existing image: {"step", "path", "meta"}
    jobs: list = field(default_factory=list)


def slug(s, n=40):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:n].strip("_")


def pick_shots(looks_with_film, count, places, rng=random, mood="Content / calm", intensity=3):
    """looks_with_film: [(film_title, Look)]; places: candidate library.Place list (may be empty)."""
    looks = list(looks_with_film)
    rng.shuffle(looks)
    looks = looks[:count]
    pool = []
    shots = []
    for film, look in looks:
        place = prop = None
        if places:
            if not pool:
                pool = list(places)
                rng.shuffle(pool)
            place = pool.pop()
            prop = rng.choice(place.props) if place.props else "a phone"
        m = rng.choice(list(MOODS)) if mood == RANDOM_MOOD else mood
        shots.append(Shot(look, film, place, prop or "", m, intensity))
    return shots


def build(plan: Plan):
    sub = "his" if plan.man else "her"
    who = "man" if plan.man else "woman"
    she = "he" if plan.man else "she"
    body = plan.body.words(plan.man)
    face = (f"same face as the reference: keep {sub} face shape exactly, same eyes, nose, lips, skin tone and any "
            f"makeup or marks; do not idealize, smooth or slim the face")
    jobs = []
    base = plan.headshot
    start = plan.start or {}
    sstep = start.get("step", "")
    if sstep:
        base = start["path"]   # the chosen image already carries the face; nothing earlier is redone
    if not sstep and (plan.upscale or plan.kind == "cartoon"):
        if plan.kind == "cartoon":
            p = (f"Realistic photo version of the cartoon character in the reference: a real {who} with real skin and hair, "
                 f"keeping {sub} signature features, colors and hairstyle recognizable. Head-and-shoulders portrait, "
                 f"soft studio light, plain backdrop, high resolution. No text.")
        else:
            p = (f"Clean, sharp, high-resolution version of this exact photo of the {who}: {face}. Same hair, same "
                 f"expression, natural skin texture, soft even light, plain backdrop, head-and-shoulders. No text.")
        out = os.path.join(plan.out_dir, "00_upscale.png")
        jobs.append(Job("upscale", "Upscale" if plan.kind != "cartoon" else "Make realistic", p, [base], out))
        base = out
    face_ref = [plan.headshot] if plan.kind != "cartoon" and not sstep else []
    hair_words = ""
    def do_complexion():
        nonlocal base, face_ref, face
        if plan.complexion:
            if plan.kind == "real":
                raise ValueError("Complexion changes are for fictional and cartoon characters only, never a real person.")
            tone = COMPLEXIONS[plan.complexion].format(who=who)
            p = (f"Same character as the reference, now {tone}. Keep {sub} face shape, features, expression, hair and "
                 f"clothing as close to the reference as possible; change the skin tone evenly on face, neck and hands, "
                 f"natural realistic skin texture. Head-and-shoulders portrait, plain light-grey backdrop, soft even light. No text.")
            out = os.path.join(plan.out_dir, "01_complexion.png")
            jobs.append(Job("complexion", f"Complexion: {plan.complexion}", p, [base], out))
            base = out
            face_ref = []  # the original headshot would pull the old skin tone back in
            face = face.replace("skin tone", "skin tone (exactly as in the first image)")
    def do_hair():
        nonlocal base, hair_words
        if plan.hair:
            color = f" Hair color: {plan.hair_color}." if plan.hair_color else ""
            p = (f"Restyle only {sub} hair to: {plan.hair.text}{color} Keep {sub} face exactly the same ({face}). "
                 f"Head-and-shoulders portrait, plain light-grey backdrop, soft even light. No text.")
            out = os.path.join(plan.out_dir, "01_hair.png")
            jobs.append(Job("hair", f"Hair: {plan.hair.name}", p, [base] + face_ref, out))
            base = out
            hair_words = f"the SAME hairstyle as the first image ({plan.hair.text.rstrip('.')})"
        else:
            color = f", colored {plan.hair_color}" if plan.hair_color else ""
            hair_words = f"the same hair as the first image{color}"
    # box braids etc. first, then the skin tone: the filter reads a complexion change on a face that already has
    # Black hair as a styling edit (AirBudd's working theory, 2026-11-22)
    if sstep in ("fullbody", "place"):
        hair_words = "the same hair as the first image"   # prep is already baked into the chosen image
    elif sstep:   # continuing from a prep image: redo the prep steps after it with the current settings
        if sstep == "hair":
            plan.hair = None   # it already has the hair; only a complexion change can follow
        if sstep == "complexion":
            plan.complexion = ""
        if plan.hair and plan.hair.black_hair:
            do_hair()
            do_complexion()
        else:
            do_complexion()
            do_hair()
    elif plan.hair and plan.hair.black_hair:
        do_hair()
        do_complexion()
    else:
        do_complexion()
        do_hair()
    for i, s in enumerate(plan.shots, 1):
        tag = f"{i:02d}_{slug(s.look.name)}"
        mood = MOODS.get(s.mood, MOODS["Content / calm"]).format(she=she, her=plan.man and "him" or "her")
        feel = f"Expression and body language: {mood} (intensity {s.intensity}/5: {INTENSITY[s.intensity]})."
        fb = s.fb_path or os.path.join(plan.out_dir, f"{tag}.png")
        meta = {"look": s.look.name, "who": s.look.who, "text": s.look.text, "men": s.look.men, "skimpy": s.look.skimpy,
                "film": s.film, "fb": fb, "body": [plan.body.height, plan.body.weight, plan.body.build, plan.body.metric],
                "man": plan.man, "kind": plan.kind, "name": plan.name}
        p = (f"Full-body realistic photo of the exact {who} from the reference images: {face}, and {hair_words}. "
             f"Body: {body}. Outfit: {s.look.text} (Take only the clothes and accessories from that outfit: ignore any hair or setting it mentions; keep "
             f"the hair described above and the plain backdrop.) {feel} Standing, whole figure in frame, plain light-grey studio "
             f"backdrop, soft even light, tall portrait. No text.")
        if not s.fb_path:
            jobs.append(Job("fullbody", f"{s.look.name} ({s.film}) [{s.mood} {s.intensity}/5]", p, [base] + face_ref, fb,
                            meta=dict(meta)))
        last = fb
        if s.fb_path:   # new files from a continued run land in this run's folder
            tag = os.path.join(plan.out_dir, os.path.basename(fb)[:-4])
        else:
            tag = fb[:-4]
        if s.look.skimpy:
            continue  # order rule: a skimpy outfit ends its chain
        if s.place:
            meta.update(place=s.place.location, prop=s.prop)
        if s.place_path:
            last = s.place_path
        elif plan.do_place and s.place:
            pl = f"{tag}_{slug(s.place.location, 24)}.png"
            p = (f"Same {who} as the first image: {face}, the same hair and exactly the same outfit as in the first image, "
                 f"same height and body ({body}). Setting: {s.place.location}. {she.capitalize()} is holding {s.prop} in one "
                 f"hand. {feel} Candid realistic photo, natural light for the place, ordinary people around going about "
                 f"their day at normal scale. Camera at chest height, 50 mm, no wide-angle distortion. 16:9, no readable text.")
            jobs.append(Job("place", f"{s.look.name} @ {s.place.location}", p, [fb] + face_ref, pl, meta=dict(meta)))
            last = pl
        if plan.do_poses:
            if s.place_path:
                where = f"in the same place as in the first image{f' ({s.place.location})' if s.place else ''}"
            else:
                where = f"in the same place: {s.place.location}" if (plan.do_place and s.place) else "on the same plain backdrop"
            prop = s.prop or "a phone"
            p = (f"Pose sheet: a 4x3 grid of 12 candid photos of the same {who} from the first image, {face}, same hair, "
                 f"exactly the same outfit, same height and body proportions in every panel ({body}), {where}. "
                 f"{prop[0].upper() + prop[1:]} in one hand in every panel. {feel} Keep that mood in every panel, "
                 f"varying how it shows a little from panel to panel. 12 varied poses: walking toward the camera, reacting "
                 f"to something off-camera, side profile, looking over the shoulder, sitting, leaning on something, pointing, "
                 f"using the prop, close-up portrait, full-body wide shot, a hand gesture that fits the mood, candid "
                 f"mid-conversation. Thin white gutters, realistic photos, no text.")
            out = os.path.join(plan.out_dir, os.path.basename(last)[:-4] + "_poses.png")
            jobs.append(Job("poses", f"Poses: {s.look.name}", p, [last] + face_ref, out, meta=dict(meta)))
        if plan.do_expressions:  # off this look's full-body shot, so the outfit is the right one
            p = (f"Expression sheet: a 4x3 grid of head-and-shoulders close-ups of the same {who} from the first image, "
                 f"{face}, same hair and makeup, wearing exactly the same outfit as in the first image (its neckline, "
                 f"collar, jewelry and any hat visible at the shoulders), plain light-grey backdrop. One emotion per panel: "
                 f"neutral, happy, laughing, sad, crying, angry, disgusted, surprised, scared, skeptical, bored, smug. "
                 f"Thin white gutters, realistic photos, no text.")
            jobs.append(Job("expressions", f"Expressions: {s.look.name}", p, [fb] + face_ref,
                            os.path.join(plan.out_dir, os.path.basename(fb)[:-4] + "_expressions.png"), meta=dict(meta)))
    for j in jobs:
        if j.step in PREP_STEPS:
            j.meta = {"man": plan.man, "kind": plan.kind, "name": plan.name}
    plan.jobs = jobs
    return jobs


def save_plan(plan: Plan):
    os.makedirs(plan.out_dir, exist_ok=True)
    with open(os.path.join(plan.out_dir, "prompts.json"), "w", encoding="utf-8") as f:
        json.dump({"name": plan.name, "backend": plan.backend, "image_size": plan.image_size, "headshot": plan.headshot,
                   "body": plan.body.words(plan.man),
                   "hair": plan.hair.name if plan.hair else None, "kind": plan.kind,
                   "started_from": (plan.start or {}).get("path"),
                   "jobs": [{"step": j.step, "label": j.label, "prompt": j.prompt, "images": j.images,
                             "output": j.output, "meta": j.meta} for j in plan.jobs]}, f, indent=1, ensure_ascii=False)


def load_run(folder):
    """prompts.json of an earlier run -> list of Job (only the ones whose image exists)"""
    d = json.load(open(os.path.join(folder, "prompts.json"), encoding="utf-8"))
    out = []
    body = parse_body(d.get("body", ""))
    fbs = {}
    for j in d.get("jobs", []):
        meta = dict(j.get("meta") or {})
        meta.setdefault("kind", d.get("kind", ""))
        meta.setdefault("name", d.get("name", ""))
        meta.setdefault("man", " man " in f" {j['prompt'][:120]} ")
        if j["step"] not in PREP_STEPS and "look" not in meta:   # runs made before job meta existed
            m = re.match(r"^(?:Poses: |Expressions: )?(.+?)(?: \((.+)\)(?: \[.*\])?)?(?: @ (.+))?$", j["label"])
            look, film, place = (m.group(1), m.group(2) or "", m.group(3) or "") if m else (j["label"], "", "")
            if j["step"] == "fullbody":
                fbs[look] = (j["output"], film)
            fb, film2 = fbs.get(look, (j["images"][0] if j["images"] else "", film))
            prop = re.search(r"holding (.+?) in one hand", j["prompt"])
            meta.update(look=look, film=film or film2, fb=fb, text="", who="", men=meta["man"], skimpy=False)
            if body:
                meta["body"] = body
            if place:
                meta.update(place=place, prop=prop.group(1) if prop else "")
        if os.path.exists(j["output"]):
            out.append(Job(j["step"], j["label"], j["prompt"], j["images"], j["output"], True, True, meta))
    return d, out


def parse_body(s):
    """'about 5'4" tall and about 145 lb, average, toned build' -> [height, weight, build, metric]"""
    m = re.match(r"about (\d+)'(\d+)\" tall and about (\d+) lb, (.+) build", s)
    if m:
        return [int(m.group(1)) * 12 + int(m.group(2)), int(m.group(3)), m.group(4), False]
    m = re.match(r"about (\d+) cm tall and about (\d+) kg, (.+) build", s)
    if m:
        return [int(m.group(1)), int(m.group(2)), m.group(3), True]
    return None


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _link(src, dst):
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _cache_lookup(job, backend="codex", image_size=DEFAULT_IMAGE_SIZE):
    """(cached path or None, key). An image that is already an upscale result is never upscaled again."""
    os.makedirs(CACHE, exist_ok=True)
    if job.step == "upscale":
        done = os.path.join(CACHE, "upscaled.txt")
        if os.path.exists(done) and _sha(job.images[0]) in open(done).read().split():
            return job.images[0], None
    # Keep Codex cache keys backward-compatible; namespace other backends so Codex and Google prep images never collide,
    # and Nano Banana's by size so a 1K draft is never reused for a 2K run.
    prefix = "" if backend == "codex" else f"{backend}\0" + (f"{image_size}\0" if backend == "nanobanana" else "")
    h = hashlib.sha256((prefix + job.step + "\0" + job.prompt).encode())
    for i in job.images:
        h.update(_sha(i).encode())
    key = h.hexdigest()
    c = os.path.join(CACHE, key + ".png")
    return (c if os.path.exists(c) else None), key


def _cache_store(job, key):
    if key:
        _link(job.output, os.path.join(CACHE, key + ".png"))
    if job.step == "upscale":
        with open(os.path.join(CACHE, "upscaled.txt"), "a") as f:
            f.write(_sha(job.output) + "\n")


def run_job(job: Job, stop_check=lambda: False, backend="codex", image_size=DEFAULT_IMAGE_SIZE):
    """Runs imagegen.py for one job. Returns (ok, message). Never overwrites (skips if the output exists)."""
    if os.path.exists(job.output) and os.path.getsize(job.output) > 0:
        return True, "exists, skipped"
    missing = [i for i in job.images if not os.path.exists(i)]
    if missing:
        return False, f"input missing: {os.path.basename(missing[0])}"
    key = None
    if job.step in CACHE_STEPS:
        hit, key = _cache_lookup(job, backend=backend, image_size=image_size)
        if hit:
            os.makedirs(os.path.dirname(job.output), exist_ok=True)
            _link(hit, job.output)
            return True, "already upscaled, reused" if key is None else "cached, reused"
    cmd = GEN + ["--backend", backend, "--prompt", job.prompt, "--output", job.output]
    if backend == "nanobanana":
        cmd += ["--image-size", image_size]
    aspect = STEP_ASPECT.get(job.step, "")
    if aspect:
        cmd += ["--aspect", aspect]
    for i in job.images:
        cmd += ["--image", i]
    t = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    ok = r.returncode == 0 and os.path.exists(job.output)
    if ok and job.step in CACHE_STEPS:
        try:
            _cache_store(job, key)
        except OSError:
            pass
    tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
    return ok, f"{time.time() - t:.0f}s" + ("" if ok else f" (exit {r.returncode}: {tail[0][:160]})")
