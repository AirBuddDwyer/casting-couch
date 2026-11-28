#!/usr/bin/env python3
"""Cross-platform image generator for The Casting Couch:
  - codex  (default): local Codex CLI's built-in image_generation tool (`gpt-image-2`, user's Codex login, no API key)
  - google:           local Antigravity CLI (`agy`) delegating to its built-in `image-generator` subagent (no API key)

    python imagegen.py --prompt "..." [--output out.png] [--image ref.png ...] [--backend codex|google] [--aspect 2:3]

Never overwrites; exits non-zero if the backend finishes without making the file; prints the saved path.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys


def _find_exe(names, extra_dirs):
    for name in names:
        exe = shutil.which(name)
        if exe:
            return exe
    for d in extra_dirs:
        if not d:
            continue
        for name in names:
            p = os.path.join(d, name)
            if os.path.exists(p):
                return p
    return None


def find_codex():
    # npm global installs that are not on PATH for GUI apps (macOS Finder launches, Windows shortcuts)
    return _find_exe(
        ("codex", "codex.cmd"),
        (
            os.path.expanduser("~/.npm-global/bin"),
            "/opt/homebrew/bin",
            "/usr/local/bin",
            os.path.join(os.environ.get("APPDATA", ""), "npm"),
        ),
    )


def find_agy():
    return _find_exe(
        ("agy", "agy.exe", "agy.cmd"),
        (
            os.path.expanduser("~/.local/share/mise/shims"),
            os.path.expanduser("~/.local/share/mise/installs/antigravity-cli/latest"),
            os.path.expanduser("~/.local/bin"),
            "/opt/homebrew/bin",
            "/usr/local/bin",
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "antigravity-cli"),
            os.path.join(os.environ.get("APPDATA", ""), "npm"),
        ),
    )


def _run_codex(out, prompt, images):
    codex = find_codex()
    if not codex:
        print("Codex CLI not found: install it (npm install -g @openai/codex) and run `codex login` once", file=sys.stderr)
        return 127
    d = os.path.dirname(out)
    cmd = [codex, "exec", "--skip-git-repo-check", "-s", "workspace-write", "-C", d]
    for r in images:
        cmd += ["-i", r]
    cmd.append("-")   # read the instructions from stdin
    ref = ", using the attached image(s) as reference" if images else ""
    text = (f"Use your image generation tool to create exactly one image from the prompt below{ref}. "
            f"Save it as a PNG at this exact path: {out} . Do not create any other files. "
            f"When done, reply with only the path.\n\nPROMPT:\n{prompt}")
    r = subprocess.run(cmd, input=text, text=True, encoding="utf-8", stdout=sys.stderr, stderr=sys.stderr)
    if not (os.path.exists(out) and os.path.getsize(out) > 0):
        print(f"codex finished (exit {r.returncode}) but {out} was not created", file=sys.stderr)
        return 1
    return 0


def _ensure_png(src, dst):
    if os.path.abspath(src) == os.path.abspath(dst):
        return
    try:
        from PIL import Image
        with Image.open(src) as im:
            im.save(dst, format="PNG")
            return
    except Exception:
        pass
    shutil.copy2(src, dst)


def _run_google(out, prompt, images, aspect=""):
    agy = find_agy()
    if not agy:
        print("Antigravity CLI (`agy`) not found on PATH; install and authenticate `agy` first", file=sys.stderr)
        return 127
    dirs = []
    for p in [out] + list(images):
        dp = os.path.dirname(p)
        if dp and dp not in dirs:
            dirs.append(dp)
    cmd = [
        agy,
        "--dangerously-skip-permissions",
        "--model", "gemini-3.8-flash-low",
        "--disable-slash-commands",
    ]
    for dp in dirs:
        cmd += ["--add-dir", dp]
    aspect_clause = f" ({aspect} aspect ratio)" if aspect else ""
    if images:
        refs = "\n".join(f"{i}. {p}" for i, p in enumerate(images, 1))
        ref_clause = f" using these reference image(s) in order:\n{refs}\n\n"
    else:
        ref_clause = ". "
    text = (
        f"Use your image-generator subagent to generate exactly one image{aspect_clause} from the prompt below"
        f"{ref_clause}"
        f"Once image-generator replies with the saved file path, save or convert that image to PNG at this exact path: {out} . "
        f"Do not create any other files in {os.path.dirname(out)}. When done, reply with only the final path.\n\n"
        f"PROMPT:\n{prompt}"
    )
    cmd += ["-p", text]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.stderr:
        sys.stderr.write(r.stderr)
    # Fallback: if agy returned the artifact image path instead of copying it to `out`, copy/convert it here.
    if not (os.path.exists(out) and os.path.getsize(out) > 0):
        candidates = re.findall(r"(/[^\s\"'<>]+\.(?:png|jpe?g|webp))", r.stdout or "", flags=re.IGNORECASE)
        for cand in reversed(candidates):
            if os.path.exists(cand) and os.path.getsize(cand) > 0 and os.path.abspath(cand) != os.path.abspath(out):
                _ensure_png(cand, out)
                break
    if not (os.path.exists(out) and os.path.getsize(out) > 0):
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
        print(f"agy finished (exit {r.returncode}) but {out} was not created ({tail[0][:160]})", file=sys.stderr)
        return 1
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="generate an image with Codex or Google (Antigravity CLI)")
    ap.add_argument("--prompt", "-p", required=True)
    ap.add_argument("--output", "-o", default="output.png")
    ap.add_argument("--image", "-i", action="append", default=[])
    ap.add_argument("--backend", "-b", choices=("codex", "google"), default="codex")
    ap.add_argument("--aspect", default="")
    a = ap.parse_args(argv)

    out = os.path.abspath(os.path.expanduser(a.output))
    d = os.path.dirname(out)
    os.makedirs(d, exist_ok=True)
    if os.path.exists(out):
        print(f"refusing to overwrite {out}", file=sys.stderr)
        return 1
    images = [os.path.abspath(os.path.expanduser(r)) for r in a.image]
    rc = _run_google(out, a.prompt, images, a.aspect) if a.backend == "google" else _run_codex(out, a.prompt, images)
    if rc != 0:
        return rc
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
