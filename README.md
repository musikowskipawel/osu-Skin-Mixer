# osu! Skin Mixer

A desktop mixer for osu! skins. Point it at a folder of skins, pick which skin
provides each gameplay element, randomize the rest, and build a clean
gameplay-only skin in one click.

![osu! Skin Mixer](docs/screenshots/main.png)

## Features

### Live preview

Every change is previewed immediately on a 1280×512 black canvas:

- hit circle, hit circle overlay and numbers
- slider body, ticks, reverse arrow, slider ball and follow circle
- approach circle, cursor, cursor trail and followpoints
- hit results, score counter, combo counter and `score-x`
- per-combo-colour cycling and slider colour overrides

Hit results and number graphics use their animation frames, honour
`@2x` assets and `AnimationFramerate` from `skin.ini`. Elements keep fixed
footprints while animating, so nothing wiggles.

![Preview](docs/screenshots/preview.png)

### Mix every element independently

Each gameplay category has its own source selector, a reroll button and a lock:

| Category | Notes |
|---|---|
| Approach circle | |
| Default numbers | `default-0` … `default-9` |
| Cursor | cursor, trail, middle |
| Hit circle | includes `sliderstartcircle` when present |
| Hit circle overlay | includes `sliderstartcircleoverlay` |
| Hit results | `hit0`, `hit50`, `hit100`, `hit100k` including animations |
| Followpoints | all numbered frames |
| Reverse arrow | |
| Score numbers | digits, `score-comma/dot/percent/x` |
| Combo numbers | optional **Ignore** toggle falls back to score numbers |
| Slider score point | |
| Spinner | every spinner part |
| Slider ball | `sliderb` / animation frames |
| Slider follow circle | |
| Hitsounds | normal, clap, whistle and finish, auditionable in-app |
| skin.ini | optional full-file source |

`Randomize all` rerolls every unlocked row; per-row ↻ rerolls only that
category. Locks and the combo **Ignore** choice survive randomization.
When the window is short, selectors paginate into tabs; mouse wheel switches
tabs or scrolls the list depending on pointer position.

![Selectors](docs/screenshots/selectors.png)

### Skin-aware file handling

- Custom `ScorePrefix`, `ComboPrefix` and `HitCirclePrefix` values are read
  from `[Fonts]` (including folder prefixes such as `Assets/numbers`).
- Prefixed files are copied under canonical names, and the prefix overrides are
  stripped from the generated `skin.ini`, so osu! picks them up correctly.
- `@2x` files are preferred and converted to their logical size.
- Animation frames are collected regardless of starting index or gaps.
- Case-insensitive filenames (`.PNG`, `@2X`) are handled.

### Automatic blanking

`star2`, `hit300`, `hit300g`, `hit300k` and `sliderendcircle` are always
replaced with the supplied `1x1blank.png`, so hit judgements and the slider end
stay hidden. Optional blanking removes followpoints, cursor trail or the slider
follow circle. `score-x` is always emitted, using the source graphic when
present or a 1×1 blank otherwise.

### Colour and cursor overrides

- Override combo colours with the system colour picker.
- Set `SliderBorder` and `SliderTrackOverride`.
- Force `CursorExpand` on or off.
- Force `AllowSliderBallTint` on or off.
- Recolour the cursor with a live hue control (0–360°). The cursor, trail and
  middle graphics are recoloured to the chosen hue (with a saturation floor so
  white/grey cursors also change), and the preview updates as the hue moves.
- Override cursor trail opacity (0–100%); the trail alpha is baked into the
  exported graphics and reflected in the preview.

All overrides apply to both the preview and the exported skin/`.osk`.

![Overrides](docs/screenshots/overrides.png)

### Export

`Create skin` writes a new folder into the configured Skins directory.
`Create .osk` packages the same build as an `.osk` archive. Only gameplay
elements plus `skin.ini` are emitted, with generated names such as
`Frost Veil` that avoid collisions with existing folders.

## Quick start

Requirements: Windows, Python 3.10+, Pillow, Tkinter.

```
pip install pillow
python skin_mixer.py
```

Or double-click `Skin Mixer.bat`.

1. Set **Skin Repo** to the folder containing your skins (for example
   `D:\osu!\Skins`).
2. Set **Skins folder** to where generated skins should go.
3. Pick a source per element, or press **Randomize all**.
4. Press **Create skin** or **Create .osk**.

## How it works

The mixer scans each skin folder, matches files per category (including
prefixed and animated assets), and copies the selected sources into a staging
folder. Every build receives the blanked files, an optional `score-x`, the
chosen `skin.ini`, and colour/cursor overrides. The staging folder is renamed
into place only after a successful copy, so failed builds never leave partial
skins behind.

The preview uses `default4preview/` as a fallback for elements the selected
sources do not provide, and is a gameplay mockup rather than a pixel-exact osu!
renderer.

## Notes

- `settings.json` stores local paths and is git-ignored, as is `temp/`.
- Tested with Python 3.15 and Pillow 13 on Windows.
