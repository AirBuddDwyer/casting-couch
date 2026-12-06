#!/usr/bin/env python3
"""Hair audition: one head-and-shoulders image of a character per hairstyle in the Hairstyle Library, so the bad ones
can be cut before random combos use them. Uses the exact prompt the Casting Couch's hair step uses, so every image also
lands in the prep cache and later Casting Couch runs with that hairstyle reuse it for free.

    python3 hair_audition.py HEADSHOT OUT_DIR [--name character] [--man] [--kind fictional|cartoon|real] [--black]

[Black hair] styles are skipped unless --black (character is Black). Re-running skips images that exist.
Cut a style by moving its image into OUT_DIR/rejects/; keepers.txt is rewritten from what is left (contact sheets too).
"""
import argparse, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import library, pipeline as P


def sheets(out):
    imgs = sorted(f for f in os.listdir(out) if f.endswith(".png") and f[:3].isdigit())
    with open(os.path.join(out, "keepers.txt"), "w") as f:
        f.write("\n".join(imgs) + "\n")
    sd = os.path.join(out, "sheets"); os.makedirs(sd, exist_ok=True)
    for i in range(0, len(imgs), 20):
        dst = os.path.join(sd, f"sheet_{i // 20 + 1:02d}.jpg")
        args = []
        for f in imgs[i:i + 20]:
            args += ["(", os.path.join(out, f), "-resize", "360x360^", "-gravity", "center", "-extent", "360x360",
                     "-gravity", "south", "-background", "#000a", "-fill", "white", "-pointsize", "17",
                     "-splice", "0x0", "-annotate", "+0+6", f[:-4][:38], ")"]
        subprocess.run(["magick", *args, "-set", "label", "", "miff:-"], stdout=open(dst + ".miff", "wb"))
        subprocess.run(["magick", "montage", dst + ".miff", "-tile", "5x", "-geometry", "+4+4", "-background", "#222", dst])
        os.remove(dst + ".miff")
    return len(imgs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("headshot"); ap.add_argument("out")
    ap.add_argument("--name", default="character"); ap.add_argument("--man", action="store_true")
    ap.add_argument("--kind", default="fictional"); ap.add_argument("--black", action="store_true")
    ap.add_argument("--sheets-only", action="store_true")
    a = ap.parse_args()
    out = os.path.abspath(os.path.expanduser(a.out)); os.makedirs(os.path.join(out, "rejects"), exist_ok=True)
    if a.sheets_only:
        print(sheets(out), "keepers"); return
    rejected = {f[4:] for f in os.listdir(os.path.join(out, "rejects"))}
    hairs = [h for h in library.load_hair() if a.black or not h.black_hair]
    fails = 0
    for n, h in enumerate(hairs, 1):
        fn = f"{n:03d}_{P.slug(h.name, 50)}.png"
        if os.path.exists(os.path.join(out, fn)) or fn[4:] in rejected:
            continue
        plan = P.Plan(a.name, os.path.abspath(os.path.expanduser(a.headshot)), out, a.man, a.kind,
                      P.Body(64, 130, ""), hair=h, upscale=False, do_place=False, do_poses=False)
        job = [j for j in P.build(plan) if j.step == "hair"][0]
        job.output = os.path.join(out, fn)
        ok, msg = P.run_job(job)
        print(f"{'OK  ' if ok else 'FAIL'} {n}/{len(hairs)} {h.name}: {msg}", flush=True)
        if ok:
            fails = 0
            continue
        fails += 1
        if fails >= 2:   # usually Codex's window: wait it out and keep going
            print("two failures in a row, waiting 30 min", flush=True); time.sleep(1800); fails = 0
    print(sheets(out), "images; sheets in", os.path.join(out, "sheets"))


if __name__ == "__main__":
    main()
