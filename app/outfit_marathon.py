#!/usr/bin/env python3
"""Overnight Casting Couch outfit marathon: run one character headshot through every outfit
in the Outfit Library (full-body wardrobe variations ONLY — no locations, no pose sheets,
no expression sheets).

Writes a standard Casting Couch `prompts.json` inside OUT_DIR so the folder can be opened
directly with "Load run…" in The Casting Couch app to continue any outfit into places/poses.

Usage:
    python3 outfit_marathon.py HEADSHOT OUT_DIR [options]
"""
import argparse
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import time

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)
import library as L  # noqa: E402
import pipeline as P  # noqa: E402

HOME = pathlib.Path.home()
STOP_REQUESTED = False

QUOTA_RE = re.compile(
    r"rate[ _-]?limit|usage[ _-]?limit|quota|too many requests|\b429\b|limit reached|"
    r"weekly limit|resets? (?:at|in)|out of (?:usage|credits|quota)",
    re.I,
)
FILTER_RE = re.compile(
    r"safety|content[ _-]?policy|policy|moderation|violat|cannot (?:generate|create|fulfill)|"
    r"can't (?:generate|create|fulfill)|refus|inappropriate|explicit|sexual|nsfw|nudity|underwear|lingerie",
    re.I,
)


def _handle_sig(signum, _frame):
    global STOP_REQUESTED
    STOP_REQUESTED = True


def ensure_codex_path():
    extra = [
        str(HOME / ".local/share/mise/command-wrappers/bin"),
        str(HOME / ".local/share/mise/shims"),
        str(HOME / ".local/share/mise/installs/codex/latest/bin"),
        str(HOME / ".local/bin"),
        str(HOME / ".npm-global/bin"),
    ]
    cur = os.environ.get("PATH", "").split(os.pathsep)
    merged = [p for p in extra if os.path.isdir(p) and p not in cur] + cur
    os.environ["PATH"] = os.pathsep.join(merged)


def codex_quota_info():
    """Return dict with primary/secondary {used_percent, window_minutes, resets_at} from newest Codex log."""
    sessions = HOME / ".codex/sessions"
    if not sessions.exists():
        return {}
    files = sorted(sessions.glob("*/*/*/*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:8]
    now = time.time()
    for f in files:
        rl = None
        try:
            for line in f.read_text(errors="replace").splitlines():
                if '"rate_limits"' in line:
                    try:
                        rl = json.loads(line)
                    except ValueError:
                        continue
        except OSError:
            continue
        if rl is None:
            continue
        stack = [rl]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if "primary" in x and "secondary" in x:
                    out = {}
                    for k in ("primary", "secondary"):
                        w = x.get(k)
                        if isinstance(w, dict):
                            resets = w.get("resets_at") or 0
                            used = 0.0 if (resets and now > resets) else float(w.get("used_percent") or 0.0)
                            out[k] = {
                                "used_percent": used,
                                "window_minutes": int(w.get("window_minutes") or 0),
                                "resets_at": int(resets),
                            }
                    return out
                stack.extend(x.values())
            elif isinstance(x, list):
                stack.extend(x)
    return {}


def is_weekly_exhausted(qinfo):
    now = time.time()
    for w in qinfo.values():
        if w.get("window_minutes", 0) >= 1440 and w.get("used_percent", 0.0) >= 99.0:
            resets = w.get("resets_at", 0)
            if not resets or resets > now + 300:
                return True, w
    return False, None


def collect_looks(man=False, black=True, include_skimpy=True, order="roundrobin", film_filter=""):
    films = L.load_outfits()
    per_film_normal = []
    per_film_skimpy = []
    for f in films:
        if film_filter and film_filter.lower() not in f.title.lower():
            continue
        norm = []
        sk = []
        for lk in f.looks:
            if lk.men != man:
                continue
            if lk.black_hair and not black:
                continue
            if lk.skimpy:
                if include_skimpy:
                    sk.append((f.title, lk))
            else:
                norm.append((f.title, lk))
        if norm:
            per_film_normal.append(norm)
        if sk:
            per_film_skimpy.append(sk)

    def interleave(groups):
        if order == "film":
            return [item for g in groups for item in g]
        res = []
        idx = 0
        while True:
            added = False
            for g in groups:
                if idx < len(g):
                    res.append(g[idx])
                    added = True
            if not added:
                break
            idx += 1
        return res

    return interleave(per_film_normal) + interleave(per_film_skimpy)


def build_or_load_plan(args, out_dir):
    prompts_path = os.path.join(out_dir, "prompts.json")
    if os.path.exists(prompts_path) and not args.rebuild_plan:
        data = json.load(open(prompts_path, encoding="utf-8"))
        jobs = [
            P.Job(
                j["step"],
                j["label"],
                j["prompt"],
                j["images"],
                j["output"],
                meta=j.get("meta") or {},
            )
            for j in data.get("jobs", [])
        ]
        return data, jobs

    headshot = os.path.abspath(os.path.expanduser(args.headshot))
    looks = collect_looks(
        man=args.man,
        black=args.black,
        include_skimpy=not args.no_skimpy,
        order=args.order,
        film_filter=args.film,
    )
    body = P.Body(args.height, args.weight, args.build, metric=False)
    shots = [P.Shot(lk, film, place=None, prop="", mood=args.mood, intensity=args.intensity) for film, lk in looks]
    plan = P.Plan(
        name=args.name,
        headshot=headshot,
        out_dir=out_dir,
        man=args.man,
        kind=args.kind,
        body=body,
        hair=None,
        hair_color="",
        shots=shots,
        upscale=False,
        do_place=False,
        do_poses=False,
        do_expressions=False,
        mood=args.mood,
        intensity=args.intensity,
        complexion="",
        backend=args.backend,
        image_size=args.image_size,
    )
    P.build(plan)

    # Give every job a unique 3-digit filename with film + look slug and deduplicate headshot reference.
    seen_names = set()
    for i, j in enumerate(plan.jobs, 1):
        film = j.meta.get("film", "")
        look = j.meta.get("look", j.label)
        base = f"{i:03d}_{P.slug(film, 22)}_{P.slug(look, 36)}"
        name = base
        k = 2
        while name in seen_names:
            name = f"{base}_v{k}"
            k += 1
        seen_names.add(name)
        j.output = os.path.join(out_dir, name + ".png")
        j.meta["fb"] = j.output
        j.images = list(dict.fromkeys(j.images))

    P.save_plan(plan)
    data = json.load(open(prompts_path, encoding="utf-8"))
    return data, plan.jobs


def make_contact_sheets(out_dir):
    imgs = sorted(
        f for f in os.listdir(out_dir)
        if f.endswith(".png") and len(f) >= 4 and f[:3].isdigit() and os.path.getsize(os.path.join(out_dir, f)) > 0
    )
    if not imgs:
        return 0
    sd = os.path.join(out_dir, "sheets")
    os.makedirs(sd, exist_ok=True)
    # Build 5x5 (25 per sheet) 2:3 contact sheets; only rebuild sheets that are missing or whose member list changed.
    manifest_path = os.path.join(sd, "_manifest.json")
    try:
        old_manifest = json.load(open(manifest_path, encoding="utf-8"))
    except Exception:
        old_manifest = {}
    new_manifest = {}
    for idx in range(0, len(imgs), 25):
        sheet_num = idx // 25 + 1
        chunk = imgs[idx:idx + 25]
        dst = os.path.join(sd, f"sheet_{sheet_num:02d}.jpg")
        key = f"sheet_{sheet_num:02d}.jpg"
        new_manifest[key] = chunk
        if old_manifest.get(key) == chunk and os.path.exists(dst):
            continue
        miff = dst + ".miff"
        args = []
        for fn in chunk:
            label = fn[:-4][:42]
            args += [
                "(",
                os.path.join(out_dir, fn),
                "-resize", "320x480^",
                "-gravity", "north",
                "-extent", "320x480",
                "-gravity", "south",
                "-background", "#000c",
                "-fill", "white",
                "-pointsize", "14",
                "-annotate", "+0+5", label,
                ")",
            ]
        with open(miff, "wb") as mf:
            r1 = subprocess.run(["magick", *args, "-set", "label", "", "miff:-"], stdout=mf, stderr=subprocess.DEVNULL)
        if r1.returncode == 0:
            subprocess.run(
                ["magick", "montage", miff, "-tile", "5x5", "-geometry", "+4+4", "-background", "#1a1a1a", "-quality", "86", dst],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        if os.path.exists(miff):
            os.remove(miff)
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(new_manifest, f, indent=1)
    return len(imgs)


def run_one(job, backend="codex", timeout_s=240, image_size=P.DEFAULT_IMAGE_SIZE):
    if os.path.exists(job.output) and os.path.getsize(job.output) > 0:
        return True, "exists", ""
    cmd = P.GEN + ["--backend", backend, "--prompt", job.prompt, "--output", job.output, "--aspect", "2:3"]
    if backend == "nanobanana":
        cmd += ["--image-size", image_size]
    for img in job.images:
        cmd += ["--image", img]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_s)
    except subprocess.TimeoutExpired:
        # Remove any partial zero-byte output
        if os.path.exists(job.output) and os.path.getsize(job.output) == 0:
            os.remove(job.output)
        return False, f"timeout ({timeout_s}s)", "timeout"
    elapsed = time.time() - t0
    ok = r.returncode == 0 and os.path.exists(job.output) and os.path.getsize(job.output) > 0
    combined = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()
    if ok:
        return True, f"{elapsed:.0f}s", ""
    tail = combined.splitlines()[-3:] if combined else [""]
    return False, f"{elapsed:.0f}s exit {r.returncode}: {' | '.join(tail)[:220]}", combined


def write_status(out_dir, payload):
    tmp = os.path.join(out_dir, "status.json.tmp")
    dst = os.path.join(out_dir, "status.json")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    os.replace(tmp, dst)


def main():
    ensure_codex_path()
    signal.signal(signal.SIGTERM, _handle_sig)
    signal.signal(signal.SIGINT, _handle_sig)

    ap = argparse.ArgumentParser(description="Run a character through every outfit in Casting Couch's Outfit Library.")
    ap.add_argument("headshot", help="Reference headshot image path")
    ap.add_argument("out_dir", help="Output run directory (Casting Couch compatible)")
    ap.add_argument("--name", default="character")
    ap.add_argument("--kind", default="fictional", choices=("real", "fictional", "cartoon"))
    ap.add_argument("--man", action="store_true")
    ap.add_argument("--black", action="store_true", default=False, help="Include [Black hair] styles")
    ap.add_argument("--no-skimpy", action="store_true", help="Exclude Skimpy outfits")
    ap.add_argument("--order", default="roundrobin", choices=("roundrobin", "film"))
    ap.add_argument("--film", default="", help="Only run films whose title contains this substring")
    ap.add_argument("--height", type=int, default=64, help="Height in inches (default 64 = 5'4\")")
    ap.add_argument("--weight", type=int, default=135, help="Weight in lb (default 135)")
    ap.add_argument("--build", default="", help="Build override (blank = derived from height/weight)")
    ap.add_argument("--mood", default="Happy")
    ap.add_argument("--intensity", type=int, default=3)
    ap.add_argument("--backend", default="codex", choices=("codex", "google", "nanobanana"))
    ap.add_argument("--image-size", default=P.DEFAULT_IMAGE_SIZE, choices=tuple(P.IMAGE_SIZES), help="Nano Banana image size (default 2K)")
    ap.add_argument("--limit", type=int, default=0, help="Stop after N newly generated images (0 = run all)")
    ap.add_argument("--sheet-every", type=int, default=25, help="Rebuild contact sheets every N new images")
    ap.add_argument("--timeout", type=int, default=240, help="Per-image timeout in seconds")
    ap.add_argument("--rebuild-plan", action="store_true", help="Rebuild prompts.json even if it exists")
    args = ap.parse_args()

    out_dir = os.path.abspath(os.path.expanduser(args.out_dir))
    os.makedirs(out_dir, exist_ok=True)
    log_path = os.path.join(out_dir, "run.log")
    skip_path = os.path.join(out_dir, "skipped.json")

    def log(line):
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        msg = f"[{ts}] {line}"
        print(msg, flush=True)
        with open(log_path, "a", encoding="utf-8") as lf:
            lf.write(msg + "\n")

    try:
        skipped = json.load(open(skip_path, encoding="utf-8"))
    except Exception:
        skipped = {}

    _, jobs = build_or_load_plan(args, out_dir)
    total = len(jobs)
    started_at = time.time()
    new_ok = 0
    consec_fails = 0
    state = "running"

    def save_skips():
        with open(skip_path, "w", encoding="utf-8") as sf:
            json.dump(skipped, sf, indent=2)

    def current_done():
        return sum(1 for j in jobs if os.path.exists(j.output) and os.path.getsize(j.output) > 0)

    def emit_status(last_file="", note=""):
        done = current_done()
        q = codex_quota_info()
        p_pct = q.get("primary", {}).get("used_percent")
        s_pct = q.get("secondary", {}).get("used_percent")
        elapsed = max(time.time() - started_at, 1.0)
        write_status(out_dir, {
            "state": state,
            "pid": os.getpid(),
            "out_dir": out_dir,
            "total": total,
            "done": done,
            "new_this_session": new_ok,
            "skipped_filter": len(skipped),
            "remaining": total - done - len(skipped),
            "codex_primary_pct": p_pct,
            "codex_secondary_pct": s_pct,
            "rate_per_hour": round(new_ok / (elapsed / 3600.0), 1) if new_ok else 0.0,
            "last_file": last_file,
            "note": note,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        })

    log(f"START outfit marathon: {args.name} | {total} outfits | already done: {current_done()} | skipped: {len(skipped)} | out={out_dir}")
    emit_status(note="starting")

    for idx, j in enumerate(jobs, 1):
        if STOP_REQUESTED:
            state = "stopped"
            log("STOP requested via signal; finishing cleanly.")
            break
        if args.limit and new_ok >= args.limit:
            state = "limit_reached"
            log(f"Reached --limit {args.limit}; stopping cleanly.")
            break

        bn = os.path.basename(j.output)
        if os.path.exists(j.output) and os.path.getsize(j.output) > 0:
            continue
        if bn in skipped:
            continue

        # Check weekly exhaustion before firing if using codex
        if args.backend == "codex":
            q = codex_quota_info()
            exhausted, w = is_weekly_exhausted(q)
            if exhausted:
                state = "quota_exhausted"
                log(f"Weekly Codex quota exhausted ({w}); stopping cleanly.")
                break

        ok, msg, raw = run_one(j, backend=args.backend, timeout_s=args.timeout, image_size=args.image_size)
        if not ok and not QUOTA_RE.search(raw) and not FILTER_RE.search(raw) and not STOP_REQUESTED:
            # One quick retry for transient glitches
            log(f"RETRY [{idx}/{total}] {bn} ({j.label}): {msg}")
            time.sleep(8)
            ok, msg, raw = run_one(j, backend=args.backend, timeout_s=args.timeout, image_size=args.image_size)

        if ok:
            new_ok += 1
            consec_fails = 0
            q = codex_quota_info()
            pct = q.get("primary", {}).get("used_percent")
            pct_s = f" | codex {pct:.0f}%" if pct is not None else ""
            log(f"OK    [{idx}/{total}] {bn} ({j.label}) — {msg}{pct_s}")
            emit_status(last_file=bn, note=f"ok ({msg})")
            if args.sheet_every and new_ok % args.sheet_every == 0:
                n_sh = make_contact_sheets(out_dir)
                log(f"SHEETS updated ({n_sh} images)")
            continue

        # Failure classification
        if QUOTA_RE.search(raw):
            q = codex_quota_info()
            exhausted, w = is_weekly_exhausted(q)
            if exhausted:
                state = "quota_exhausted"
                log(f"QUOTA EXHAUSTED [{idx}/{total}] {bn}: {msg} | {w}")
                break
            log(f"RATE LIMIT [{idx}/{total}] {bn}: {msg} — sleeping 15 min before retry")
            emit_status(last_file=bn, note="rate-limited, sleeping 15 min")
            for _ in range(90):
                if STOP_REQUESTED:
                    break
                time.sleep(10)
            if STOP_REQUESTED:
                state = "stopped"
                break
            # Retry once after cooldown
            ok2, msg2, raw2 = run_one(j, backend=args.backend, timeout_s=args.timeout, image_size=args.image_size)
            if ok2:
                new_ok += 1
                consec_fails = 0
                log(f"OK    [{idx}/{total}] {bn} (after cooldown) — {msg2}")
                emit_status(last_file=bn, note=f"ok after cooldown ({msg2})")
                continue
            if QUOTA_RE.search(raw2):
                state = "quota_exhausted"
                log(f"QUOTA STILL HIT after 15m cooldown on {bn}: {msg2} — stopping cleanly.")
                break
            consec_fails += 1
            log(f"FAIL  [{idx}/{total}] {bn} (after cooldown): {msg2}")
        elif FILTER_RE.search(raw):
            skipped[bn] = {"label": j.label, "reason": "filter", "detail": msg}
            save_skips()
            log(f"SKIP  [{idx}/{total}] {bn} ({j.label}) — filter refusal: {msg}")
            emit_status(last_file=bn, note="filter skipped")
            continue
        else:
            consec_fails += 1
            log(f"FAIL  [{idx}/{total}] {bn} ({j.label}) [consec={consec_fails}]: {msg}")
            emit_status(last_file=bn, note=f"fail #{consec_fails}: {msg[:80]}")
            if consec_fails >= 4:
                q = codex_quota_info()
                exhausted, w = is_weekly_exhausted(q)
                if exhausted:
                    state = "quota_exhausted"
                    log(f"Stopping after {consec_fails} consecutive fails — weekly quota exhausted ({w}).")
                    break
                log(f"{consec_fails} consecutive failures — sleeping 20 min before continuing.")
                emit_status(last_file=bn, note="cooldown 20 min after consecutive fails")
                for _ in range(120):
                    if STOP_REQUESTED:
                        break
                    time.sleep(10)
                consec_fails = 0

    if state == "running":
        state = "done"

    n_sheets = make_contact_sheets(out_dir)
    done_total = current_done()
    q = codex_quota_info()
    pct = q.get("primary", {}).get("used_percent")
    pct_s = f", Codex {pct:.0f}%" if pct is not None else ""
    summary = (
        f"FINISH state={state} | {done_total}/{total} outfits rendered (+{new_ok} this run, "
        f"{len(skipped)} filter-skipped, {n_sheets} on contact sheets{pct_s})"
    )
    log(summary)
    emit_status(note=summary)



if __name__ == "__main__":
    main()
