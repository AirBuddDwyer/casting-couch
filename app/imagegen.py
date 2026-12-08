#!/usr/bin/env python3
"""Cross-platform image generator for The Casting Couch:
  - codex      (default): local Codex CLI's built-in image_generation tool (`gpt-image-2`, user's Codex login, no API key)
  - google:               local Antigravity CLI (`agy`) delegating to its built-in `image-generator` subagent (no API key)
  - nanobanana:           Google Gemini REST API (`gemini-nano-banana-3`, uses GEMINI_API_KEY or ~/.config/gemini/api_key)

    python imagegen.py --prompt "..." [--output out.png] [--image ref.png ...] [--backend codex|google|nanobanana] [--aspect 2:3]

Never overwrites; exits non-zero if the backend finishes without making the file; prints the saved path.
"""
import argparse
import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request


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


def find_gemini_key():
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = (os.environ.get(var) or "").strip()
        if val:
            return val
    for p in (
        os.path.expanduser("~/.config/gemini/api_key"),
        os.path.join(os.environ.get("APPDATA", ""), "gemini", "api_key"),
    ):
        if p and os.path.isfile(p):
            try:
                raw = open(p, encoding="utf-8").read().strip()
                if "=" in raw and not raw.startswith("AIza"):
                    raw = raw.split("=", 1)[1].strip()
                raw = raw.strip("\"'")
                if raw:
                    return raw
            except OSError:
                pass
    return ""


def _mime_for(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    return mimetypes.guess_type(path)[0] or "image/png"


def _run_nanobanana(out, prompt, images, aspect="", model="", image_size="2K"):
    key = find_gemini_key()
    if not key:
        print("Gemini API key not found: set GEMINI_API_KEY or save your key in ~/.config/gemini/api_key", file=sys.stderr)
        return 127
    model = (model or os.environ.get("GEMINI_IMAGE_MODEL") or "gemini-nano-banana-3").strip()
    if model.startswith("models/"):
        model = model[len("models/"):]
    parts = []
    for p in images:
        if not os.path.isfile(p):
            print(f"reference image missing: {p}", file=sys.stderr)
            return 1
        with open(p, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        parts.append({"inlineData": {"mimeType": _mime_for(p), "data": b64}})
    parts.append({"text": prompt})
    img_cfg = {"imageSize": image_size or "2K"}
    if aspect:
        img_cfg["aspectRatio"] = aspect
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": img_cfg,
        },
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:  # Google's image guide asks for >= 300 s
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        try:
            msg = json.loads(err_body).get("error", {}).get("message") or err_body[:240]
        except Exception:
            msg = err_body[:240]
        print(f"Nano Banana API HTTP {e.code}: {msg}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Nano Banana API error: {e}", file=sys.stderr)
        return 1

    img_bytes = None
    img_mime = ""
    texts = []
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            inl = part.get("inlineData") or part.get("inline_data")
            if inl and inl.get("data") and img_bytes is None:
                img_bytes = base64.b64decode(inl["data"])
                img_mime = (inl.get("mimeType") or inl.get("mime_type") or "").lower()
            elif part.get("text"):
                texts.append(part["text"].strip())
    if not img_bytes:
        reason = ""
        cands = data.get("candidates") or []
        if cands:
            reason = cands[0].get("finishReason") or ""
        fb = data.get("promptFeedback") or {}
        if fb.get("blockReason"):
            reason = f"{reason} blockReason={fb['blockReason']}".strip()
        extra = " | ".join(texts)[:160]
        print(f"Nano Banana returned no image ({reason or 'empty'}{': ' + extra if extra else ''})", file=sys.stderr)
        return 1

    if img_mime == "image/png" or img_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        with open(out, "wb") as f:
            f.write(img_bytes)
    else:
        ext = ".jpg" if "jpeg" in img_mime or "jpg" in img_mime else ".webp" if "webp" in img_mime else ".bin"
        fd, tmp = tempfile.mkstemp(prefix="nb3_", suffix=ext, dir=os.path.dirname(out))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(img_bytes)
            _ensure_png(tmp, out)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    if not (os.path.exists(out) and os.path.getsize(out) > 0):
        print(f"Nano Banana wrote empty output at {out}", file=sys.stderr)
        return 1
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="generate an image with Codex, Google (Antigravity CLI), or Nano Banana 3 (Gemini API)")
    ap.add_argument("--prompt", "-p", required=True)
    ap.add_argument("--output", "-o", default="output.png")
    ap.add_argument("--image", "-i", action="append", default=[])
    ap.add_argument("--backend", "-b", choices=("codex", "google", "nanobanana"), default="codex")
    ap.add_argument("--aspect", default="")
    ap.add_argument("--model", default="", help="Gemini model id for nanobanana backend (default: gemini-nano-banana-3)")
    ap.add_argument("--image-size", default="2K", help="Gemini imageSize for nanobanana backend (1K, 2K, 4K)")
    a = ap.parse_args(argv)

    out = os.path.abspath(os.path.expanduser(a.output))
    d = os.path.dirname(out)
    os.makedirs(d, exist_ok=True)
    if os.path.exists(out):
        print(f"refusing to overwrite {out}", file=sys.stderr)
        return 1
    images = [os.path.abspath(os.path.expanduser(r)) for r in a.image]
    if a.backend == "google":
        rc = _run_google(out, a.prompt, images, a.aspect)
    elif a.backend == "nanobanana":
        rc = _run_nanobanana(out, a.prompt, images, a.aspect, model=a.model, image_size=a.image_size)
    else:
        rc = _run_codex(out, a.prompt, images)
    if rc != 0:
        return rc
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
