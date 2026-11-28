# osu! Skin Mixer

Desktop skin mixer for osu! (Tkinter). Point it at a folder of skins, choose which
skin provides each gameplay element, randomize, and export a playable skin.

## Requirements

- Windows (tested), Python 3.10+
- Pillow (`pip install pillow`)
- Tkinter (bundled with the standard Windows Python installer)

## Run

```
python skin_mixer.py
```

or double-click `Skin Mixer.bat`.

## Features

- Per-element selectors: approach circle, default numbers, cursor, hit circle,
  hit circle overlay, hit results, followpoints, reverse arrow, score numbers,
  combo numbers, slider score point, spinner, slider ball, slider follow circle,
  hitsounds and skin.ini.
- Randomize all / per element, with lock to keep a choice and an Ignore option
  for combo numbers (falls back to score numbers).
- Live preview of the composed skin: circles, slider, cursor, followpoints,
  hit results, score, combo counter and `score-x`.
- 1x1 blanking of `star2`, `hit300`, `hit300g`, `hit300k` and `sliderendcircle`.
- Optional combo/slider colour overrides.
- Copies `@2x` assets and respects `ScorePrefix` / `ComboPrefix` /
  `HitCirclePrefix` from `[Fonts]`.

## Output

`Create skin` writes a new skin folder into the configured Skins folder;
`Create .osk` packages it as a `.osk` archive. Only gameplay elements (plus
`skin.ini`) are emitted.

## Notes

- `settings.json` (local paths) and `temp/` (preview scratch files) are ignored
  by git.
- The preview uses `default4preview/` as a fallback for elements a source skin
  does not provide.
