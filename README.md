# The Casting Couch (`airbudd_plays_with_dolls`)

AirBudd's desktop app and workflow for turning one headshot into a set of realistic character reference images: a full body, the
character out in the world holding something, a 12-pose contact sheet, and an expression sheet. The refs are what video models (SlopCannon,
etc.) need to keep a character on-model across many shots.

It started as a ChatGPT image workflow and now runs as a Claude Code skill on top of Codex's image generator.

## What it's for
- Making **character refs** for music videos and parody shorts: one consistent face across many outfits, places and poses.
- Turning **cartoon characters** into realistic versions (Peggy Hill, Sandy Cheeks and others have been done this way).
- Dressing a character up: movie outfits and hairstyles come from two libraries (see below).

## How it works
Each step's output image is the next step's input (`--image`), so the face and outfit carry forward.

| Step | What happens | Notes |
| --- | --- | --- |
| 1. Upscale | Make a clean, high-res version of the headshot | Skip if it's already ~1500 px+. For a cartoon, this step is the "make her realistic" pass. |
| 2. Full body | Extend to a full-body photo on a plain backdrop | This is where the outfit and body type are set. Name the outfit explicitly. |
| 3. Setting + prop | Put her in an everyday place holding one thing (see the [Location Library](location_library.md)) | Grocery store, Bed Bath & Beyond, Waffle House at 3 AM, Taco Bell late at night, a bowling alley... One hand-sized prop that fits: a coffee, a banana, a new iPhone, eggs, a remote. |
| 4. Pose sheet | A 4x3 grid of 12 candid poses, same face/outfit/place, prop in hand in every panel | Add "keep her face shape exactly as in the reference" or faces drift fuller. |

Look at every image before feeding it to the next step. If the face drifts, redo that step from a better source photo:
pick the photo that looks most like the person, not the prettiest one, and tell the model not to idealize, smooth or slim the face.

### Commands
Images come from the Codex CLI's built-in image tool through a small wrapper (no API key, uses the Codex plan):

```
gpt-image-2 --prompt "Full-body photo of the woman in the reference..." --image 01_upscale.png --output 02_fullbody.png
```

Steps are usually batched with a tiny shell script that reads a `name|location|prop` list and skips files that already exist.

## The Casting Couch (the app)
A desktop front end for the whole chain: `casting-couch [headshot.png]` (launcher in `~/.local/bin`, "The Casting Couch" in the app menu;
code in `app/`, PyQt6, no extra installs on Omarchy/Arch with `python-pyqt6`).

- **Character:** drop a headshot, name it (the folder under `~/Documents/characters/`), woman/man, and say who it is: a real
  adult who gave permission, a fictional person, or a cartoon (the first step then makes them realistic). Nothing runs until
  that's set. "Character is Black" unlocks the [Black hair] styles and looks; otherwise they're hidden.
- **Body:** height and weight ranges; one value is picked from each and written into every prompt, with a build word
  (picked, or worked out from height/weight).
- **Outfits:** time period -> movie (or any movie in that period) -> specific looks, or N random ones. Skimpy looks are off by
  default; when allowed they get the full-body step only (order rule).
- **Hair:** any group/style from the Hairstyle Library (or random from a group), plus an optional color; or keep current hair.
- **Places:** a category ("any grocery store", "any fast food place"...) or one specific place; each look goes somewhere
  different, with a prop from the library.
- **Steps & Generator:** upscale (auto-ticked under 1500 px), hair restyle, full body per look, place + prop, 12-pose sheet, expression sheet; selectable generator backend: **Codex (`gpt-image-2`)**, **Google (Antigravity / `agy`)** or **Nano Banana 3** (`gemini-nano-banana-3` through the Gemini API; paid, needs a key in `GEMINI_API_KEY` or `~/.config/gemini/api_key`).
- **Resolution** (Nano Banana 3 only): 1K draft (~$0.034), 2K (~$0.05, the default) or 4K (~$0.11). SlopCannon shrinks reference images to 2048 px on the long side, so 2K is the most it uses. Codex and Google pick their own size.
- **Preview prompts** shows the exact plan; **Generate** runs it one image at a time on the selected backend, shows each image as
  it lands, and stops after two failures in a row (usually a quota limit or filter refusal). Output goes to
  `~/Documents/characters/<name>/casting_couch_<date>_<time>/` with `prompts.json`; nothing is overwritten.

The app reads the three library files at launch, so edits to the libraries show up next time it opens.

### Windows and Mac
Same app, same libraries; images still go through your own Codex login (free, no API key).
1. Install **Python 3.10+** ([python.org](https://www.python.org/downloads/); on Windows tick "Add python.exe to PATH").
2. Install **Node.js**, then the Codex CLI and log in once: `npm install -g @openai/codex` then `codex login`.
3. Double-click **`Casting Couch (Windows).bat`** or **`Casting Couch (Mac).command`** in this folder. The first launch makes a
   private Python environment in `app/.venv` and installs PyQt6 (a minute or two); later launches open straight away.
   On a Mac the first time, right-click the `.command` file > Open (Gatekeeper blocks double-click on downloaded scripts).

Output goes to `Documents/characters/<name>/` in your home folder on every system. Outfit thumbnails need the contact
sheets in `~/dl/outfit_mining` (and `tesseract`); without them the Outfits list just has no pictures.
Image generation runs `app/imagegen.py`, a Python port of the Linux `gpt-image-2` wrapper (prompt sent on stdin).

## Rules
- **Real people only with permission.** A real person's photo goes through this only if she agreed, and only if she is an adult in the photos used.
- **Skimpy outfits end the chain.** Once an outfit gets skimpy (including beachwear), further edits trip the image guardrails. Do the setting, prop and pose steps while the outfit is modest; make the skimpier outfit the last step.
- **Some hairstyles belong to Black hair culture.** Afros, cornrows, box/micro/knotless braids, locs, Bantu knots, twist-outs and frohawks are tagged **[Black hair]** in the library and only go on Black characters. No "with extensions" workarounds.
- Fantasy and period costumes go to their own worlds (wizards in a wizard school, not a Waffle House); everyday looks go to mundane places.

## Outfit and hairstyle libraries
Two prompt-ready libraries are included in this repo:
- **[Outfit Library](outfit_library/README.md)**: 932 looks lifted from 61 films and TV shows, one file per film with an index grouped by vibe/era (Basic Instinct, Breathless, Chinatown, Moonstruck, Clue, Eyes Wide Shut, Phantom Thread, Casino, Goodfellas, Casino Royale, Clueless, Legally Blonde, Scream, Hustlers, Pulp Fiction, Mean Girls, the Twilight saga, 10 Things I Hate About You, Mulholland Drive, Hallmark Christmas movies, Frasier...), each written as clothing only, with the film and timestamp.
- **[Hairstyle Library](hairstyle_library.md)**: 149 hairstyles by hair type (straight, wavy, curly, coily), a verified film-history section, and looks pulled from ~20 films (Mulholland Drive, True Romance, Twin Peaks, Royal Tenenbaums, Viva Las Vegas, Basic Instinct...). Each entry says which hair types it works on.

To dress a character: "Restyle only her hair to: …, keep her face exactly the same", plus "Outfit: …" from the outfit library.
Describe outfits in words; never feed an actress's frame in as a reference (her face leaks in).

## Files here
| File | What it is |
| --- | --- |
| `README.md` | this page |
| `location_library.md` | where to send them: grocery stores, fast food, gas stations, big-box retail, fun spots, plus themed worlds for costumes, each with props |
| `outfit_library/` | the outfit prompts: `README.md` index (films by vibe/era, look counts), then one file per film/show with timestamps |
| `hairstyle_library.md` | the hairstyle prompts, by hair type and by film, with hair-type notes and the [Black hair] tags |
| `app/hair_audition.py` | CLI batch audition: render a character through every style in the Hairstyle Library with contact sheets (reusable prep cache) |
| `app/outfit_marathon.py` | CLI batch marathon: render a character through every full-body outfit in the Outfit Library with `prompts.json` (openable via "Load run…") and contact sheets |
| `SKILL.md` | the Claude Code skill. Copy the folder to `~/.claude/skills/airbudd_plays_with_dolls/` to install it; then say "airbudd_plays_with_dolls" in a session. |
