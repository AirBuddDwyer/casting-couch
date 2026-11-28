---
name: airbudd_plays_with_dolls
description: Turn a headshot into realistic character refs (full body, retail setting, prop, pose sheet, expression sheet) with Codex gpt-image-2, usually women but men too. Use when the user says "airbudd_plays_with_dolls" (formerly "bad_bitchifier") or asks for a character ref / pose sheet from a headshot.
---

# airbudd_plays_with_dolls

Headshot -> realistic character refs. Works for both women and men; pick outfits from the Outfit Library (women's and men's looks included). Each step's output is the next step's `--image`. Run with `gpt-image-2 --prompt "…" --image <prev> --output <new>`.

**Gate:** a photo of a real woman only with her permission. Ask if unclear; don't generate without a yes.

Output: `~/Documents/characters/<name>/` (copy the headshot in). Look at every image before the next step.

1. **Upscale** the headshot. Skip if it's already large (~1500 px+). Cartoon character: make this step a realistic-photo version of her (real fur/skin, keep her signature features).
2. **Full body.** Keep her exact face and hair. Name the outfit: floral sundress, little black dress, or casual outfit with yoga pants. Dresses: shorter skirt, above the knee (not knee-length); for the little black dress you can ask for "a stylish, somewhat revealing number" (if later edits start getting refused, it went too far: see the order rule). Change body type here if asked. Give her a height in the prompt (e.g. "about 5'5\"") and reuse it in every later step. Plain backdrop.
3. **Setting + prop.** Everyday retail place: grocery store, Best Buy, mall food court, Barnes & Noble, Bed Bath & Beyond, Whataburger, Wawa (a gym works). She holds one fitting object, usually hand-sized: book, banana, phone, remote, pretzel, coffee (a pillow has worked).
4. **Pose sheet.** 4x3 grid, 12 varied candid poses, same face/outfit/place, an object in one hand in every panel. Add "keep her face shape exactly as in the reference" (faces drift fuller).
   - **Height/scale:** restate her height, "same height and body proportions in every panel", anchor her to fixed-size things (cart handle at her waist, shelf heights, door frames, other shoppers at normal scale), and "camera at chest height, 50 mm, no wide-angle distortion". Sitting/crouching panels: say how high her head sits against the shelves.
   - **Expressions:** write an expression into each panel so they don't all default to the same smile; the full emotional range lives in step 5.

5. **Expression sheet.** Faces only: 4x3 grid of head-and-shoulders close-ups, plain backdrop, same hair/makeup, one emotion per panel (neutral, happy, laughing, sad, crying, angry, disgusted, surprised, scared, skeptical, bored, smug). Keep her face shape exactly as in the reference.

**Order rule:** skimpy outfits (incl. beachwear) end the chain: any later edit trips the guardrails. Do setting/prop/poses while modest; make a skimpier outfit or the beach the last step.

**Outfits:** pick from the Outfit Library, one file per film. Read the index first (`outfit_library/README.md`, films grouped by vibe/era with look counts), then open only the 1-3 film files you need; never load the whole folder (900+ looks). Search across it with `grep -ri "<word>" outfit_library/`. Entries tagged Skimpy go last (order rule); [Black hair] entries only on Black characters.
