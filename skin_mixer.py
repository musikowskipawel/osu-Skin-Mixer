#!/usr/bin/env python3
"""osu! skin mixer.

Point it at your osu! skins folder, pick one source skin per gameplay element
(or hit Randomize), and it builds a new gameplay-only skin.
"""

from __future__ import annotations

import json
import os
import queue
import random
import re
import shutil
import tempfile
import threading
import tkinter as tk
import zipfile
from dataclasses import dataclass
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

from PIL import Image

import preview
import sounds

APP_TITLE = "osu! Skin Mixer"
BLANK_FILE = "1x1blank.png"

DARK_BG = "#1c1c21"
DARK_FIELD = "#26262d"
DARK_BUTTON = "#33333c"
DARK_HOVER = "#3f3f4a"
DARK_FG = "#dcdce4"
DARK_BORDER = "#3a3a44"
DARK_ACCENT = "#4f8cff"
STATE_PATH = Path(__file__).resolve().parent / "settings.json"
TEMP_ROOT = Path(__file__).resolve().parent / "temp"
SKIN_AUTHOR = "skin randomizer"

# Always written into the new skin as a 1x1 transparent image, regardless of
# what the selected source skins contain (source versions are ignored).
BLANK_TARGETS = (
    "star2.png",
    "hit300.png",
    "hit300g.png",
    "hit300k.png",
    "sliderendcircle.png",
)

# Optional per-build suppressions: category key -> 1x1 file written instead.
BLANK_OVERRIDES = {
    "followpoints": "followpoint.png",
    "cursortrail": "cursortrail.png",
    "sliderfollowcircle": "sliderfollowcircle.png",
}
CURSOR_TRAIL_FILES = ("cursortrail.png", "cursormiddle.png")


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    patterns: tuple[str, ...]  # fullmatch on lower-cased file name
    recursive: bool = False    # hitsounds may live in sub-folders


CATEGORIES = (
    Category("approachcircle", "Approach circle", (r"approachcircle(?:@2x)?\.png",)),
    Category("default", "Default numbers (0-9)", (r"default-[0-9](?:@2x)?\.png",)),
    Category(
        "cursor",
        "Cursor (cursor, trail, middle)",
        (r"cursor(?:@2x)?\.png", r"cursortrail(?:@2x)?\.png", r"cursormiddle(?:@2x)?\.png"),
    ),
    Category("hitcircle", "Hit circle", (r"hitcircle(?:@2x)?\.png",)),
    Category("hitcircleoverlay", "Hit circle overlay", (r"hitcircleoverlay(?:@2x)?\.png",)),
    Category(
        "hitresults",
        "Hit results (hit0/50/100/100k)",
        (
            r"hit(?:0|50|100|100k)(?:-[0-9]+)?(?:@2x)?\.png",
        ),
    ),
    Category("followpoints", "Followpoints", (r"followpoint(?:-[0-9]+)?(?:@2x)?\.png",)),
    Category("reversearrow", "Reverse arrow", (r"reversearrow(?:@2x)?\.png",)),
    Category(
        "score",
        "Score numbers (0-9, comma/dot/percent/x)",
        (r"score-[0-9](?:@2x)?\.png", r"score-(?:comma|dot|percent|x)(?:@2x)?\.png"),
    ),
    Category("combonumbers", "Combo numbers (combo-0...9)", (r"combo-[0-9]+(?:@2x)?\.png",)),
    Category("sliderscorepoint", "Slider score point", (r"sliderscorepoint(?:@2x)?\.png",)),
    Category("spinner", "Spinner (all parts)", (r"spinner-[a-z0-9\-]+(?:@2x)?\.png",)),
    Category("sliderb", "Slider ball (sliderb)", (r"sliderb[0-9]*(?:@2x)?\.png",)),
    Category(
        "sliderfollowcircle",
        "Slider follow circle",
        (r"sliderfollowcircle(?:-?[0-9]+)?(?:@2x)?\.png",),
    ),
    Category("hitsounds", "Hitsounds", (r".+\.(?:wav|ogg|mp3)",), recursive=True),
    Category("skinini", "skin.ini (full file)", (r"skin\.ini",)),
)

_COMPILED = {
    cat.key: tuple(re.compile(p) for p in cat.patterns) for cat in CATEGORIES
}
_COMBINED = {
    cat.key: re.compile("|".join(f"(?:{p})" for p in cat.patterns))
    for cat in CATEGORIES
}
HITSOUND_EXTS = (".wav", ".ogg", ".mp3")

# Number categories may point at custom folders via skin.ini prefixes:
# (ini key, canonical name in the new skin, number-suffix pattern)
NUMBER_CATEGORIES = {
    "default": ("HitCirclePrefix", "default", r"[0-9]"),
    "combonumbers": ("ComboPrefix", "combo", r"[0-9]+"),
    "score": ("ScorePrefix", "score", r"[0-9]|comma|dot|percent|x"),
}

NAME_FIRST = (
    "Amber", "Astral", "Azure", "Bloom", "Crimson", "Crystal", "Dusk", "Ember",
    "Frost", "Glacial", "Hollow", "Iron", "Ivory", "Lunar", "Midnight", "Neon",
    "Nova", "Onyx", "Phantom", "Quiet", "Sakura", "Solar", "Static", "Velvet",
    "Violet", "Void", "Wild", "Silent", "Rust", "Zen",
    "Abyssal", "Aerial", "Alabaster", "Alpine", "Ancient", "Arctic", "Ashen",
    "Autumn", "Bittersweet", "Blazing", "Bleak", "Blizzard", "Brave", "Bronze",
    "Calm", "Candid", "Cerulean", "Charcoal", "Chrome", "Cinder", "Citrine",
    "Cobalt", "Copper", "Coral", "Cosmic", "Cotton", "Cozy", "Cyan", "Dainty",
    "Dawn", "Deep", "Desert", "Diamond", "Dim", "Dusty", "Electric", "Emerald",
    "Empty", "Ethereal", "Fading", "Feather", "Fern", "Fierce", "Firefly",
    "Floral", "Foggy", "Forgotten", "Fragile", "Frozen", "Gentle", "Ghost",
    "Gilded", "Golden", "Granite", "Hazy", "Hidden", "Honey", "Icy", "Indigo",
    "Infinite", "Jade", "Lazy", "Lilac", "Lotus", "Lucky", "Magenta",
    "Magnetic", "Marble", "Meadow", "Mellow", "Mercury", "Merlot", "Meteor",
    "Milky", "Misty", "Muted", "Night", "Obsidian", "Ocean", "Opal", "Orange",
    "Paper", "Pastel", "Pearl", "Pine", "Platinum", "Polar", "Porcelain",
    "Prism", "Rainy", "Rapid", "Raven", "Restless", "Rose", "Royal", "Ruby",
    "Sacred", "Saffron", "Sapphire", "Scarlet", "Secret", "Shadow", "Silver",
    "Smoke", "Snow", "Soft", "Spectral", "Stormy", "Sunlit", "Tangerine",
    "Tender", "Thorn", "Thunder", "Topaz", "Tropical", "Twilight", "Umber",
)
NAME_SECOND = (
    "Aurora", "Bloom", "Core", "Drift", "Echo", "Edge", "Flare", "Grid",
    "Halo", "Lane", "Mirage", "Mist", "Pulse", "Rain", "Rush", "Shard",
    "Signal", "Spark", "Tide", "Trace", "Veil", "Wave", "Whisper", "Wisp",
    "Zenith", "Chord", "Frame", "Glow", "Nova", "Current",
    "Aegis", "Anchor", "Arc", "Aria", "Arrow", "Ash", "Atlas", "Aura",
    "Basin", "Beacon", "Bell", "Blade", "Blaze", "Breeze", "Brick", "Bridge",
    "Brook", "Candle", "Canvas", "Cascade", "Cavern", "Chime", "Circle",
    "Claw", "Cloud", "Coast", "Comet", "Compass", "Creek", "Crest", "Crown",
    "Cypher", "Dawn", "Delta", "Dew", "Dune", "Dust", "Ember", "Estuary",
    "Fable", "Fang", "Field", "Flame", "Fleck", "Flicker", "Flint", "Flock",
    "Fog", "Forge", "Fragment", "Gale", "Garden", "Gate", "Gem", "Glacier",
    "Glass", "Gleam", "Glimmer", "Glint", "Grove", "Guard", "Gust", "Harbor",
    "Haze", "Heart", "Hedge", "Horizon", "Hush", "Ink", "Isle", "Ivy",
    "Jewel", "Journey", "Kite", "Lattice", "Leaf", "Ledge", "Lilt", "Loom",
    "Lumen", "Marrow", "Marsh", "Mask", "Maze", "Mirror", "Moon", "Moss",
    "Motion", "Nectar", "Nest", "North", "Oak", "Oath", "Orbit", "Path",
    "Peak", "Petal", "Plume", "Prism", "Portal", "Quarry", "Quill", "Reef",
    "Ridge", "Ripple", "River", "Rune", "Sail", "Sand", "Scar", "Season",
    "Shade", "Shell", "Shore", "Sky", "Slate", "Slope", "Song", "Star",
    "Steel", "Stone", "Storm", "Strand", "Stream", "Summit", "Swan", "Throne",
    "Trail", "Vale", "Vapor", "Verse", "Vine", "Vista", "Ward", "Willow",
    "Wind", "Wing", "Yard", "Zephyr",
)


# --------------------------------------------------------------------------- #
# Persistence
# --------------------------------------------------------------------------- #

def load_state() -> dict[str, str]:
    try:
        data = json.loads(STATE_PATH.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        key: value
        for key in ("skin_repo", "skins_folder")
        if isinstance(value := data.get(key), str) and value
    }


def save_state(skin_repo: str, skins_folder: str) -> None:
    try:
        STATE_PATH.write_text(
            json.dumps({"skin_repo": skin_repo, "skins_folder": skins_folder}, indent=2),
            "utf-8",
        )
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# Core logic
# --------------------------------------------------------------------------- #

def matching_files(skin_dir: Path, cat: Category) -> list[Path]:
    """Files in one skin belonging to a category (base + @2x, all frames)."""
    patterns = _COMPILED[cat.key]
    found: list[Path] = []
    entries = skin_dir.rglob("*") if cat.recursive else skin_dir.iterdir()
    for path in entries:
        if not path.is_file():
            continue
        name = path.name.lower()
        if any(p.fullmatch(name) for p in patterns):
            found.append(path)
    return sorted(found)


def read_ini_text(ini_path: Path) -> str:
    """Decode skin.ini whatever the source encoding (UTF-16, UTF-8, ANSI)."""
    try:
        raw = ini_path.read_bytes()
    except OSError:
        return ""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def write_ini_text(ini_path: Path, text: str) -> None:
    """Write plain UTF-8 without BOM (osu! reads this fine)."""
    ini_path.write_text(text, encoding="utf-8", newline="")


def read_ini_general(skin_dir: Path) -> dict[str, str]:
    """[General]/[Fonts] key/value pairs (lower-cased keys) from skin.ini."""
    try:
        text = read_ini_text(skin_dir / "skin.ini")
    except OSError:
        return {}
    values: dict[str, str] = {}
    section: str | None = None
    for line in text.splitlines():
        match = _SECTION_RE.match(line)
        if match:
            section = match.group(1).strip().lower()
            continue
        if section in ("general", "fonts") and ":" in line:
            key, _, value = line.partition(":")
            values[key.strip().lower()] = value.strip().split("//", 1)[0].strip()
    return values


def prefixed_number_files(
    skin_dir: Path, prefix: str, canonical: str, suffix_re: str
) -> list[tuple[Path, str]]:
    """Resolve `<prefix>-<n>.png` files into canonical root names.

    e.g. prefix "Assets/default/default" -> (…/Assets/default/default-3.png,
    "default-3.png"). Returns (source, output-relative name) pairs.
    """
    parts = [p for p in prefix.replace("\\", "/").strip().strip("/").split("/") if p]
    if not parts:
        return []
    stem = parts[-1].lower()
    folder = skin_dir.joinpath(*parts[:-1]) if len(parts) > 1 else skin_dir
    try:
        folder.resolve().relative_to(skin_dir.resolve())
    except ValueError:
        return []
    if not folder.is_dir():
        return []

    pattern = re.compile(rf"^{re.escape(stem)}-({suffix_re})(@2x)?\.png$")
    pairs: list[tuple[Path, str]] = []
    for path in sorted(folder.iterdir()):
        if not path.is_file():
            continue
        match = pattern.fullmatch(path.name.lower())
        if match:
            suffix, hdpi = match.group(1), match.group(2) or ""
            pairs.append((path, f"{canonical}-{suffix}{hdpi}.png"))
    return pairs


_SLIDERB_FRAME_RE = re.compile(r"sliderb[0-9]+(?:@2x)?\.png")


def _is_sliderb_frame(target_rel: str) -> bool:
    return _SLIDERB_FRAME_RE.fullmatch(target_rel.lower()) is not None


def category_files(
    skin_dir: Path, cat: Category, general: dict[str, str] | None = None
) -> list[tuple[Path, str]]:
    """(source file, output-relative name) pairs for one category."""
    info = NUMBER_CATEGORIES.get(cat.key)
    if info:
        if general is None:
            general = read_ini_general(skin_dir)
        ini_key, canonical, suffix_re = info
        prefix = general.get(ini_key.lower(), "")
        normalized = prefix.replace("\\", "/").strip().strip("/").lower()
        if normalized and normalized != canonical:
            pairs = prefixed_number_files(skin_dir, prefix, canonical, suffix_re)
            if pairs:
                return pairs
    pairs = [
        (path, path.relative_to(skin_dir).as_posix())
        for path in matching_files(skin_dir, cat)
    ]
    if cat.key == "sliderb" and any(_is_sliderb_frame(rel) for _, rel in pairs):
        # osu! uses sliderb0, sliderb1, ... and ignores sliderb.png when
        # an animation exists, so only carry the animation.
        pairs = [(src, rel) for src, rel in pairs if _is_sliderb_frame(rel)]
    return pairs


def scan_skins(
    base: Path, progress: "Callable[[int, int, str], None] | None" = None
) -> tuple[list[str], dict[str, list[str]]]:
    """Return skin names and, per category, the skins that can provide it.

    Lists each skin folder once (plus one recursive walk for hitsounds) instead
    of rescanning it per category. `progress(index, total, skin_name)` is called
    once per skin.
    """
    skins = sorted(
        d.name for d in base.iterdir()
        if d.is_dir() and not d.name.startswith(".")
    )
    availability = {cat.key: [] for cat in CATEGORIES}
    root_categories = [cat for cat in CATEGORIES if cat.key != "hitsounds"]
    total = len(skins)

    for index, name in enumerate(skins, 1):
        if progress is not None:
            progress(index, total, name)
        skin_dir = base / name
        try:
            root_names = [
                entry.name.lower() for entry in skin_dir.iterdir() if entry.is_file()
            ]
        except OSError:
            continue

        matched = {cat.key: False for cat in root_categories}
        for lower_name in root_names:
            for cat in root_categories:
                if not matched[cat.key] and _COMBINED[cat.key].fullmatch(lower_name):
                    matched[cat.key] = True
            if all(matched.values()):
                break

        general: dict[str, str] | None = None
        for cat in root_categories:
            present = matched[cat.key]
            info = NUMBER_CATEGORIES.get(cat.key)
            if not present and info:
                if general is None:
                    general = read_ini_general(skin_dir)
                prefix = general.get(info[0].lower(), "")
                normalized = prefix.replace("\\", "/").strip().strip("/").lower()
                if normalized and normalized != info[1]:
                    present = bool(
                        prefixed_number_files(skin_dir, prefix, info[1], info[2])
                    )
            if present:
                availability[cat.key].append(name)

        has_hitsounds = any(name.endswith(HITSOUND_EXTS) for name in root_names)
        if not has_hitsounds:
            try:  # rarer: hitsounds only inside sub-folders (e.g. Samples/)
                has_hitsounds = any(
                    entry.name.lower().endswith(HITSOUND_EXTS)
                    for entry in skin_dir.rglob("*")
                    if entry.is_file()
                )
            except OSError:
                has_hitsounds = False
        if has_hitsounds:
            availability["hitsounds"].append(name)

    return skins, availability


def apply_colour_overrides(ini_path: Path, colours: dict) -> None:
    """Write combo / slider colours into an existing skin.ini."""
    text = preview.read_ini_text(ini_path)
    lines = text.splitlines(keepends=True)
    eol = "\r\n" if "\r\n" in text else "\n"
    remove = set()
    if "combo" in colours:
        remove |= {f"combo{i}" for i in range(1, 65)}
    if "sliderborder" in colours:
        remove.add("sliderborder")
    if "slidertrack" in colours:
        remove.add("slidertrackoverride")

    kept: list[str] = []
    section = ""
    section_end = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if section == "colours" and section_end is None:
                section_end = len(kept)
            section = stripped[1:-1].strip().lower()
            kept.append(line)
            continue
        key = stripped.split(":", 1)[0].strip().lower() if ":" in stripped else ""
        if key in remove:
            continue
        kept.append(line)
    if section == "colours" and section_end is None:
        section_end = len(kept)

    new_lines: list[str] = []
    for index, colour in enumerate(colours.get("combo", []), 1):
        new_lines.append(f"Combo{index}: {colour[0]},{colour[1]},{colour[2]}{eol}")
    if "sliderborder" in colours:
        c = colours["sliderborder"]
        new_lines.append(f"SliderBorder: {c[0]},{c[1]},{c[2]}{eol}")
    if "slidertrack" in colours:
        c = colours["slidertrack"]
        new_lines.append(f"SliderTrackOverride: {c[0]},{c[1]},{c[2]}{eol}")

    if new_lines:
        if section_end is None:
            if kept and not kept[-1].endswith(("\n", "\r")):
                kept[-1] += eol
            kept.append(f"[Colours]{eol}")
            kept.extend(new_lines)
        else:
            kept[section_end:section_end] = new_lines
    text = "".join(kept)
    if "cursorexpand" in colours:
        text = _set_ini_key(
            text, "CursorExpand", "1" if colours["cursorexpand"] else "0"
        )
    if "allowsliderballtint" in colours:
        text = _set_ini_key(
            text,
            "AllowSliderBallTint",
            "1" if colours["allowsliderballtint"] else "0",
        )
    preview.write_ini_text(ini_path, text)


def shift_hue_image(image: Image.Image, degrees: int) -> Image.Image:
    """Recolour an RGBA image to the target hue, keeping alpha and brightness.

    A saturation floor makes white/grey cursors pick up the chosen hue too.
    """
    if degrees % 360 == 0:
        return image
    hue_value = round((degrees % 360) / 360 * 256) % 256
    alpha = image.getchannel("A")
    _, saturation, value = image.convert("HSV").split()
    saturation = saturation.point(lambda pixel: max(pixel, 150))
    hue = Image.new("L", image.size, hue_value)
    rgb = Image.merge("HSV", (hue, saturation, value)).convert("RGB")
    return Image.merge("RGBA", (*rgb.split(), alpha))


def sanitize_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip()
    return name.rstrip(". ")


def random_name(existing: set[str]) -> str:
    existing = {n.lower() for n in existing}
    for _ in range(1000):
        candidate = f"{random.choice(NAME_FIRST)} {random.choice(NAME_SECOND)}"
        if candidate.lower() not in existing:
            return candidate
    return f"{candidate} {random.randint(2, 9999)}"


_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]")


def _set_ini_key(text: str, key: str, value: str) -> str:
    """Set `key: value` inside [General], keeping the rest of the file intact."""
    lines = text.splitlines(keepends=True)
    key_re = re.compile(rf"^\s*{key}\s*:", re.IGNORECASE)
    section: str | None = None
    general_index: int | None = None

    for i, line in enumerate(lines):
        match = _SECTION_RE.match(line)
        if match:
            section = match.group(1).strip().lower()
            if section == "general" and general_index is None:
                general_index = i
            continue
        if section == "general" and key_re.match(line):
            eol = line[len(line.rstrip("\r\n")):]
            lines[i] = f"{key}: {value}{eol}"
            return "".join(lines)

    eol = "\r\n" if "\r\n" in text else "\n"
    entry = f"{key}: {value}{eol}"
    if general_index is not None:
        lines.insert(general_index + 1, entry)
        return "".join(lines)

    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += eol
    lines.append(f"[General]{eol}")
    lines.append(entry)
    return "".join(lines)


def set_ini_metadata(ini_path: Path, name: str, author: str) -> None:
    """Write Name/Author into skin.ini (creating a minimal file if needed)."""
    text = read_ini_text(ini_path)
    for key, value in (("Name", name), ("Author", author)):
        text = _set_ini_key(text, key, value)
    write_ini_text(ini_path, text)


# These settings reference files/folders that are not part of the mixed skin,
# or break animated elements mixed in from other skins.
STRIPPED_INI_KEYS = (
    "hitcircleprefix",
    "comboprefix",
    "scoreprefix",
    "animationframerate",
)


def strip_ini_overrides(ini_path: Path) -> bool:
    """Drop prefix/Framerate keys and the entire [Fonts] section from skin.ini."""
    text = read_ini_text(ini_path)

    kept: list[str] = []
    section: str | None = None
    for line in text.splitlines(keepends=True):
        match = _SECTION_RE.match(line)
        if match:
            section = match.group(1).strip().lower()
            if section != "fonts":
                kept.append(line)
            continue
        if section == "fonts":
            continue
        key = line.partition(":")[0].strip().lower() if ":" in line else ""
        if key in STRIPPED_INI_KEYS:
            continue
        kept.append(line)

    new_text = "".join(kept)
    if new_text == text:
        return False
    write_ini_text(ini_path, new_text)
    return True


def _is_cursor_trail(target_rel: str) -> bool:
    return target_rel.split("@")[0] in CURSOR_TRAIL_FILES


def build_skin(
    base: Path,
    dest: Path,
    selections: dict[str, str],
    blank_png: Path,
    skin_name: str,
    blanks: frozenset[str] = frozenset(),
    colours: dict | None = None,
) -> tuple[list[str], int]:
    """Create `dest` from `base/<skin>` sources. Returns (log lines, file count).

    `blanks` holds optional suppression keys (see BLANK_OVERRIDES).
    """
    if dest.exists():
        raise FileExistsError(f"'{dest.name}' already exists.")

    staging = dest.parent / f".{dest.name}.mixer-tmp"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()

    lines: list[str] = []
    total = 0
    try:
        for cat in CATEGORIES:
            source_name = selections.get(cat.key)
            if not source_name:
                continue
            if cat.key in blanks and cat.key in ("followpoints", "sliderfollowcircle"):
                lines.append(f"{cat.label}: suppressed (1x1 blank)")
                continue
            source_dir = base / source_name
            pairs = category_files(source_dir, cat)
            if cat.key == "cursor" and "cursortrail" in blanks:
                pairs = [(src, rel) for src, rel in pairs if not _is_cursor_trail(rel)]
                if not pairs:
                    lines.append(f"{cat.label}: suppressed (no cursor.png)")
                    continue
            if not pairs:
                lines.append(f"{cat.label}: skipped (none in {source_name})")
                continue
            for src, target_rel in pairs:
                out = staging / target_rel
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, out)
            total += len(pairs)
            note = ""
            if cat.key in NUMBER_CATEGORIES and any(
                src.parent != source_dir for src, _ in pairs
            ):
                note = " (renamed from custom prefix)"
            lines.append(
                f"{cat.label}: {len(pairs)} file(s) from {source_name}{note}"
            )

        hue = colours.get("cursorhue") if colours else None
        if hue:
            for path in staging.glob("cursor*.png"):
                image = Image.open(path).convert("RGBA")
                shift_hue_image(image, int(hue)).save(path)

        trail_opacity = colours.get("trailopacity") if colours else None
        if trail_opacity is not None and trail_opacity < 100:
            factor = max(0, min(100, int(trail_opacity))) / 100
            for path in staging.glob("cursortrail*.png"):
                image = Image.open(path).convert("RGBA")
                alpha = image.getchannel("A").point(
                    lambda pixel: round(pixel * factor)
                )
                image.putalpha(alpha)
                image.save(path)

        for target in BLANK_TARGETS:
            shutil.copy2(blank_png, staging / target)
        total += len(BLANK_TARGETS)
        lines.append(f"Blanked 1x1: {', '.join(BLANK_TARGETS)}")

        if not (staging / "score-x.png").exists():
            shutil.copy2(blank_png, staging / "score-x.png")
            total += 1
            lines.append("score-x: 1x1 blank (not provided by the source)")

        override_files = [BLANK_OVERRIDES[key] for key in BLANK_OVERRIDES if key in blanks]
        for target in override_files:
            shutil.copy2(blank_png, staging / target)
        if override_files:
            total += len(override_files)
            lines.append(f"Blanked 1x1 (toggles): {', '.join(override_files)}")

        ini = staging / "skin.ini"
        if not ini.exists():
            ini.write_text("", encoding="utf-8")
            total += 1
            lines.append("skin.ini: created (no source selected)")
        if strip_ini_overrides(ini):
            lines.append("skin.ini: removed prefix/Fonts/AnimationFramerate overrides")
        if colours:
            apply_colour_overrides(ini, colours)
            lines.append("skin.ini: custom colours applied")
        set_ini_metadata(ini, skin_name, SKIN_AUTHOR)
        lines.append(f"skin.ini: Name={skin_name}, Author={SKIN_AUTHOR}")

        staging.rename(dest)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return lines, total


def zip_skin(skin_dir: Path, osk_path: Path) -> None:
    """Write the skin's files at zip root (no wrapping folder) to `osk_path`."""
    with zipfile.ZipFile(osk_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(skin_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(skin_dir).as_posix())


# --------------------------------------------------------------------------- #
# GUI
# --------------------------------------------------------------------------- #

def apply_dark_theme(root: tk.Tk) -> None:
    root.configure(bg=DARK_BG)
    root.option_add("*TCombobox*Listbox.background", DARK_FIELD)
    root.option_add("*TCombobox*Listbox.foreground", DARK_FG)
    root.option_add("*TCombobox*Listbox.selectBackground", DARK_ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(
        ".",
        background=DARK_BG,
        foreground=DARK_FG,
        fieldbackground=DARK_FIELD,
        bordercolor=DARK_BORDER,
        lightcolor=DARK_BORDER,
        darkcolor=DARK_BORDER,
        troughcolor=DARK_FIELD,
    )
    style.configure("TFrame", background=DARK_BG)
    style.configure("TLabel", background=DARK_BG, foreground=DARK_FG)
    style.configure(
        "TButton",
        background=DARK_BUTTON,
        foreground=DARK_FG,
        bordercolor=DARK_BORDER,
    )
    style.map(
        "TButton",
        background=[("disabled", DARK_BG), ("active", DARK_HOVER)],
        foreground=[("disabled", "#6f6f7a")],
    )
    style.configure("TCheckbutton", background=DARK_BG, foreground=DARK_FG)
    style.map("TCheckbutton", background=[("active", DARK_BG)])
    style.configure(
        "TEntry",
        fieldbackground=DARK_FIELD,
        foreground=DARK_FG,
        insertcolor=DARK_FG,
        bordercolor=DARK_BORDER,
    )
    style.map("TEntry", fieldbackground=[("readonly", DARK_FIELD)])
    style.configure(
        "TCombobox",
        fieldbackground=DARK_FIELD,
        background=DARK_BUTTON,
        foreground=DARK_FG,
        arrowcolor=DARK_FG,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", DARK_FIELD), ("disabled", DARK_BG)],
        foreground=[("readonly", DARK_FG)],
    )
    style.configure(
        "TScrollbar",
        background=DARK_BUTTON,
        troughcolor=DARK_BG,
        arrowcolor=DARK_FG,
        bordercolor=DARK_BORDER,
    )
    style.map("TScrollbar", background=[("active", DARK_HOVER)])
    style.configure(
        "TProgressbar",
        background=DARK_ACCENT,
        troughcolor=DARK_FIELD,
        bordercolor=DARK_BORDER,
        lightcolor=DARK_ACCENT,
        darkcolor=DARK_ACCENT,
    )


class MixerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        apply_dark_theme(root)
        self.repo: Path | None = None
        self.availability: dict[str, list[str]] = {c.key: [] for c in CATEGORIES}
        self.combos: dict[str, ttk.Combobox] = {}

        root.title(APP_TITLE)
        root.geometry("1860x860")
        root.minsize(1500, 780)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        self.repo_var = tk.StringVar()
        self.skins_var = tk.StringVar()
        self.name_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready.")
        self.no_followpoints = tk.BooleanVar()
        self.no_cursortrail = tk.BooleanVar()
        self.no_sliderfollow = tk.BooleanVar()
        self.selectors = {c.key: tk.StringVar() for c in CATEGORIES}
        self.locks = {c.key: tk.BooleanVar(value=False) for c in CATEGORIES}
        self.ignore_combo_numbers = tk.BooleanVar(value=False)
        self.hitsound_on_randomize = tk.BooleanVar(value=True)
        self._hitsound_jobs: list[str] = []
        self._pending_hitsound_play = False
        self.override_combo = tk.BooleanVar(value=False)
        self.override_border = tk.BooleanVar(value=False)
        self.override_track = tk.BooleanVar(value=False)
        self.override_cursorexpand = tk.BooleanVar(value=False)
        self.cursorexpand_value = tk.BooleanVar(value=True)
        self.override_balltint = tk.BooleanVar(value=False)
        self.balltint_value = tk.BooleanVar(value=True)
        self.override_cursorhue = tk.BooleanVar(value=False)
        self.cursor_hue = tk.DoubleVar(value=0.0)
        self.override_trailopacity = tk.BooleanVar(value=False)
        self.trail_opacity = tk.DoubleVar(value=100.0)
        self.combo_colours: list[tuple[int, int, int]] = []
        self.border_colour: tuple[int, int, int] = (255, 255, 255)
        self.track_colour: tuple[int, int, int] = (0, 0, 0)

        self.scanning = False
        self.scan_queue: queue.Queue = queue.Queue()
        self._scan_token = 0
        self._scan_silent = True
        self._randomize_when_done = False
        self.scan_buttons: list[ttk.Button] = []
        self.preview_panel: preview.PreviewPanel | None = None
        self._preview_dir: Path | None = None
        self._preview_job: str | None = None

        self._build_folder_bar()

        content = ttk.Frame(self.root)
        content.grid(row=1, column=0, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.rowconfigure(0, weight=1)

        left = ttk.Frame(content)
        left.grid(row=0, column=0, sticky="nsew")
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)

        self._build_category_panel(left)
        self._build_bottom_bar(left)

        right = ttk.Frame(content)
        right.grid(row=0, column=1, sticky="n", padx=(0, 10), pady=(4, 0))
        self.preview_panel = preview.PreviewPanel(right)
        self.preview_panel.grid(row=0, column=0, sticky="n")
        self._build_colour_panel(right)
        self.root.protocol("WM_DELETE_WINDOW", self._close_app)

        saved = load_state()
        repo = saved.get("skin_repo") or saved.get("skins_folder") or ""
        skins = saved.get("skins_folder") or repo
        if not repo:
            default = self._default_skins_dir()
            if default:
                repo = skins = str(default)
        self.repo_var.set(repo)
        self.skins_var.set(skins)

        if repo and Path(repo).is_dir():
            self.rescan(silent=True, randomize_after=True)
        elif repo:
            self.log(f"Saved Skin Repo is gone: {repo}")
        else:
            self.log(
                "Pick a Skin Repo (all your skins) and a Skins folder (where new "
                "skins are written), e.g. C:\\Users\\you\\AppData\\Local\\osu!\\Skins"
            )

        self.name_var.set(self._fresh_name())
        self.queue_preview(300)

    # -- colours ------------------------------------------------------------ #

    @staticmethod
    def _hex(colour: tuple[int, int, int]) -> str:
        return "#%02x%02x%02x" % colour

    @staticmethod
    def _style_swatch(button: tk.Button, colour: tuple[int, int, int]) -> None:
        luminance = 0.299 * colour[0] + 0.587 * colour[1] + 0.114 * colour[2]
        button.configure(
            bg=MixerApp._hex(colour),
            fg="#000000" if luminance > 140 else "#ffffff",
            text=MixerApp._hex(colour),
        )

    def _build_colour_panel(self, parent: tk.Misc) -> None:
        panel = ttk.Frame(parent, padding=(8, 6))
        panel.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.colour_panel = panel

        left = ttk.Frame(panel)
        left.grid(row=0, column=0, sticky="nw")
        ttk.Separator(panel, orient="vertical").grid(
            row=0, column=1, sticky="ns", padx=18
        )
        right = ttk.Frame(panel)
        right.grid(row=0, column=2, sticky="nw")

        top = ttk.Frame(left)
        top.pack(fill="x")
        ttk.Checkbutton(
            top,
            text="Override combo colors",
            variable=self.override_combo,
            command=self._combo_override_toggled,
        ).pack(side="left")
        ttk.Button(top, text="Add color", command=self._add_combo_colour).pack(
            side="left", padx=(8, 0)
        )

        self.combo_rows = ttk.Frame(left)
        self.combo_rows.pack(fill="x", pady=(4, 6))

        ttk.Separator(left, orient="horizontal").pack(fill="x", pady=(0, 6))

        border_row = ttk.Frame(left)
        border_row.pack(fill="x", pady=2)
        ttk.Checkbutton(
            border_row,
            text="SliderBorder",
            variable=self.override_border,
            command=self.queue_preview,
        ).pack(side="left")
        self.border_swatch = tk.Button(border_row, width=7, relief="flat")
        self.border_swatch.configure(command=self._pick_border)
        self.border_swatch.pack(side="left", padx=(8, 0))
        self.border_label = ttk.Label(border_row, text=self._hex(self.border_colour))
        self.border_label.pack(side="left", padx=(6, 0))

        track_row = ttk.Frame(left)
        track_row.pack(fill="x", pady=2)
        ttk.Checkbutton(
            track_row,
            text="SliderTrackOverride",
            variable=self.override_track,
            command=self.queue_preview,
        ).pack(side="left")
        self.track_swatch = tk.Button(track_row, width=7, relief="flat")
        self.track_swatch.configure(command=self._pick_track)
        self.track_swatch.pack(side="left", padx=(8, 0))
        self.track_label = ttk.Label(track_row, text=self._hex(self.track_colour))
        self.track_label.pack(side="left", padx=(6, 0))

        ball_row = ttk.Frame(left)
        ball_row.pack(fill="x", pady=(8, 2))
        ttk.Checkbutton(
            ball_row,
            text="Override ball tint",
            variable=self.override_balltint,
            command=self.queue_preview,
        ).pack(side="left")
        ttk.Checkbutton(
            ball_row,
            text="Allow",
            variable=self.balltint_value,
            command=self._balltint_toggled,
        ).pack(side="left", padx=(8, 0))

        ttk.Label(right, text="Cursor overrides").pack(anchor="w", pady=(0, 4))

        expand_row = ttk.Frame(right)
        expand_row.pack(fill="x", pady=2)
        ttk.Checkbutton(
            expand_row,
            text="Override CursorExpand",
            variable=self.override_cursorexpand,
            command=self.queue_preview,
        ).pack(side="left")
        ttk.Checkbutton(
            expand_row,
            text="Expand",
            variable=self.cursorexpand_value,
            command=self._cursorexpand_toggled,
        ).pack(side="left", padx=(8, 0))

        hue_row = ttk.Frame(right)
        hue_row.pack(fill="x", pady=2)
        ttk.Checkbutton(
            hue_row,
            text="Override cursor hue",
            variable=self.override_cursorhue,
            command=self.queue_preview,
        ).pack(side="left")
        ttk.Scale(
            hue_row,
            from_=0,
            to=360,
            variable=self.cursor_hue,
            command=self._cursor_hue_changed,
            length=100,
        ).pack(side="left", padx=(8, 0))
        self.cursor_hue_label = ttk.Label(hue_row, text="0°", width=4)
        self.cursor_hue_label.pack(side="left", padx=(4, 0))

        trail_row = ttk.Frame(right)
        trail_row.pack(fill="x", pady=(8, 2))
        ttk.Checkbutton(
            trail_row,
            text="Override cursortrail opacity",
            variable=self.override_trailopacity,
            command=self.queue_preview,
        ).pack(side="left")
        ttk.Scale(
            trail_row,
            from_=0,
            to=100,
            variable=self.trail_opacity,
            command=self._trail_opacity_changed,
            length=100,
        ).pack(side="left", padx=(8, 0))
        self.trail_opacity_label = ttk.Label(trail_row, text="100%", width=5)
        self.trail_opacity_label.pack(side="left", padx=(4, 0))

        self._refresh_colour_widgets()

    def _refresh_colour_widgets(self) -> None:
        for child in self.combo_rows.winfo_children():
            child.destroy()
        for index, colour in enumerate(self.combo_colours):
            row = ttk.Frame(self.combo_rows)
            row.pack(fill="x", pady=1)
            swatch = tk.Button(row, width=7, relief="flat")
            swatch.configure(command=lambda i=index: self._pick_combo(i))
            self._style_swatch(swatch, colour)
            swatch.pack(side="left")
            ttk.Button(
                row,
                text="✕",
                width=2,
                command=lambda i=index: self._remove_combo(i),
            ).pack(side="left", padx=(6, 0))
        self._style_swatch(self.border_swatch, self.border_colour)
        self._style_swatch(self.track_swatch, self.track_colour)
        self.border_label.configure(text=self._hex(self.border_colour))
        self.track_label.configure(text=self._hex(self.track_colour))

    def _combo_override_toggled(self) -> None:
        if self.override_combo.get() and not self.combo_colours:
            self.combo_colours[:] = [
                (255, 66, 66),
                (66, 160, 255),
                (255, 200, 66),
            ]
            self._refresh_colour_widgets()
        self.queue_preview()

    def _cursorexpand_toggled(self) -> None:
        self.override_cursorexpand.set(True)
        self.queue_preview()

    def _balltint_toggled(self) -> None:
        self.override_balltint.set(True)
        self.queue_preview()

    def _cursor_hue_changed(self, value: str) -> None:
        degrees = round(float(value))
        self.cursor_hue.set(degrees)
        self.cursor_hue_label.configure(text=f"{degrees}°")
        self.override_cursorhue.set(True)
        self.queue_preview()

    def _trail_opacity_changed(self, value: str) -> None:
        percent = round(float(value))
        self.trail_opacity.set(percent)
        self.trail_opacity_label.configure(text=f"{percent}%")
        self.override_trailopacity.set(True)
        self.queue_preview()

    def _add_combo_colour(self) -> None:
        self.override_combo.set(True)
        self.combo_colours.append((255, 255, 255))
        self._refresh_colour_widgets()
        self.queue_preview()

    def _remove_combo(self, index: int) -> None:
        if 0 <= index < len(self.combo_colours):
            del self.combo_colours[index]
            self._refresh_colour_widgets()
            self.queue_preview()

    def _pick_combo(self, index: int) -> None:
        result = colorchooser.askcolor(
            color=self._hex(self.combo_colours[index])
        )
        if result and result[0]:
            self.combo_colours[index] = tuple(int(v) for v in result[0])
            self._refresh_colour_widgets()
            self.queue_preview()

    def _pick_border(self) -> None:
        result = colorchooser.askcolor(color=self._hex(self.border_colour))
        if result and result[0]:
            self.border_colour = tuple(int(v) for v in result[0])
            self._refresh_colour_widgets()
            self.queue_preview()

    def _pick_track(self) -> None:
        result = colorchooser.askcolor(color=self._hex(self.track_colour))
        if result and result[0]:
            self.track_colour = tuple(int(v) for v in result[0])
            self._refresh_colour_widgets()
            self.queue_preview()

    def _colour_overrides(self) -> dict:
        values: dict = {}
        if self.override_combo.get() and self.combo_colours:
            values["combo"] = list(self.combo_colours)
        if self.override_border.get():
            values["sliderborder"] = self.border_colour
        if self.override_track.get():
            values["slidertrack"] = self.track_colour
        if self.override_cursorexpand.get():
            values["cursorexpand"] = self.cursorexpand_value.get()
        if self.override_balltint.get():
            values["allowsliderballtint"] = self.balltint_value.get()
        if self.override_cursorhue.get():
            values["cursorhue"] = int(round(self.cursor_hue.get()))
        if self.override_trailopacity.get():
            values["trailopacity"] = int(round(self.trail_opacity.get()))
        return values

    # -- preview ------------------------------------------------------------ #

    def _close_app(self) -> None:
        if self._preview_job is not None:
            self.root.after_cancel(self._preview_job)
            self._preview_job = None
        for job in self._hitsound_jobs:
            self.root.after_cancel(job)
        self._hitsound_jobs.clear()
        if self.preview_panel is not None:
            self.preview_panel.close()
        if self._preview_dir is not None:
            shutil.rmtree(self._preview_dir, ignore_errors=True)
            self._preview_dir = None
        self.root.destroy()

    def queue_preview(self, delay: int = 250) -> None:
        if self.preview_panel is None:
            return
        if self._preview_job is not None:
            self.root.after_cancel(self._preview_job)
        self._preview_job = self.root.after(delay, self._refresh_preview)

    def _refresh_preview(self) -> None:
        self._preview_job = None
        if self.preview_panel is None:
            return
        selections = self._selected_sources()
        TEMP_ROOT.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="preview-", dir=TEMP_ROOT))
        skin_dir = work / "skin"
        repo = self._read_repo(show_error=False)
        try:
            if repo is None:
                skin_dir.mkdir()
            else:
                blank = Path(__file__).resolve().parent / BLANK_FILE
                build_skin(
                    repo,
                    skin_dir,
                    selections,
                    blank,
                    "Preview",
                    self._blanks(),
                    self._colour_overrides(),
                )
        except OSError as exc:
            self.log(f"Preview build failed: {exc}")
            shutil.rmtree(work, ignore_errors=True)
            if self._pending_hitsound_play:
                self._pending_hitsound_play = False
                self._play_hitsound_set()
            return
        previous = self._preview_dir
        self._preview_dir = work
        self.preview_panel.show(skin_dir)
        if previous is not None:
            shutil.rmtree(previous, ignore_errors=True)
        if self._pending_hitsound_play:
            self._pending_hitsound_play = False
            self._play_hitsound_set()

    # -- layout ------------------------------------------------------------- #

    def _build_folder_bar(self) -> None:
        bar = ttk.Frame(self.root, padding=(10, 10, 10, 4))
        bar.grid(row=0, column=0, sticky="ew")
        bar.columnconfigure(1, weight=1)

        ttk.Label(bar, text="Skin Repo").grid(row=0, column=0, padx=(0, 8), pady=2, sticky="w")
        repo_entry = ttk.Entry(bar, textvariable=self.repo_var)
        repo_entry.grid(row=0, column=1, sticky="ew", pady=2)
        repo_entry.bind("<Return>", lambda _e: self.rescan())
        ttk.Button(bar, text="Browse...", command=self.browse_repo).grid(
            row=0, column=2, padx=(8, 0), pady=2
        )
        rescan_button = ttk.Button(bar, text="Rescan", command=self.rescan)
        rescan_button.grid(row=0, column=3, padx=(6, 0), pady=2)
        self.scan_buttons.append(rescan_button)

        ttk.Label(bar, text="Skins folder").grid(
            row=1, column=0, padx=(0, 8), pady=2, sticky="w"
        )
        skins_entry = ttk.Entry(bar, textvariable=self.skins_var)
        skins_entry.grid(row=1, column=1, sticky="ew", pady=2)
        skins_entry.bind("<Return>", lambda _e: self._save_state())
        ttk.Button(bar, text="Browse...", command=self.browse_skins).grid(
            row=1, column=2, padx=(8, 0), pady=2
        )
        ttk.Button(bar, text="Make the same", command=self.make_same).grid(
            row=1, column=3, padx=(6, 0), pady=2
        )

    def _build_category_panel(self, parent: tk.Misc) -> None:
        panel = ttk.Frame(parent, padding=(10, 8))
        panel.grid(row=0, column=0, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)

        header = ttk.Frame(panel)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="One source skin per element").grid(row=0, column=0, sticky="w")
        base_button = ttk.Button(
            header, text="Select base...", command=self.select_base
        )
        base_button.grid(row=0, column=1, padx=(0, 6))
        randomize_button = ttk.Button(
            header, text="Randomize all", command=self.randomize_all
        )
        randomize_button.grid(row=0, column=2)
        self.scan_buttons.extend([base_button, randomize_button])

        self.selector_host = ttk.Frame(panel)
        self.selector_host.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        self.selector_host.columnconfigure(0, weight=1)
        self.selector_host.rowconfigure(0, weight=1)

        self._selector_signature: tuple[int, int] | None = None
        self._resize_job: str | None = None
        self._row_height: float | None = None
        self._single_req: int | None = None
        self._tab_extra = 26
        self.root.bind("<Configure>", self._on_window_configure, add="+")
        self.root.after(60, self._rebuild_selectors)

    def _on_window_configure(self, event: tk.Event) -> None:
        if event.widget is not self.root:
            return
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(150, self._rebuild_selectors)

    def _clear_rows(self) -> None:
        for child in self.selector_host.winfo_children():
            child.destroy()
        self.combos.clear()

    def _rebuild_selectors(self) -> None:
        self._resize_job = None
        host = self.selector_host
        host.update_idletasks()
        height = host.winfo_height()
        if height <= 1:
            self.root.after(60, self._rebuild_selectors)
            return

        if self._single_req is None:
            self._clear_rows()
            frame = ttk.Frame(host)
            frame.grid(row=0, column=0, sticky="nsew")
            frame.columnconfigure(1, weight=1)
            self._populate_rows(frame, CATEGORIES)
            frame.update_idletasks()
            self._single_req = max(1, frame.winfo_reqheight())
            self._row_height = self._single_req / len(CATEGORIES)

        if self._single_req + 6 <= height:
            signature = (len(CATEGORIES), 1)
            if signature == self._selector_signature:
                current = host.winfo_children()
                if len(current) == 1 and current[0].winfo_class() == "TFrame":
                    return
            self._clear_rows()
            frame = ttk.Frame(host)
            frame.grid(row=0, column=0, sticky="nsew")
            frame.columnconfigure(1, weight=1)
            self._populate_rows(frame, CATEGORIES)
            self._wheel_target = None
            self._selector_signature = signature
            self._refresh_combo_values()
            return

        row_h = max(1.0, self._row_height)
        slots = max(1, int((height - self._tab_extra - 8) / row_h))
        pages = (len(CATEGORIES) + slots - 1) // slots
        signature = (slots, pages)
        if signature == self._selector_signature:
            return

        self._clear_rows()
        notebook = ttk.Notebook(host)
        notebook.bind(
            "<Enter>",
            lambda _e: notebook.bind_all("<MouseWheel>", self._wheel_tab),
        )
        notebook.bind("<Leave>", lambda _e: notebook.unbind_all("<MouseWheel>"))
        notebook.grid(row=0, column=0, sticky="nsew")
        self._wheel_target = notebook

        first_page: tk.Misc | None = None
        for page in range(pages):
            chunk = CATEGORIES[page * slots : (page + 1) * slots]
            frame = ttk.Frame(notebook, padding=(0, 4))
            notebook.add(frame, text=f"{page + 1}/{pages}")
            frame.columnconfigure(1, weight=1)
            self._populate_rows(frame, chunk)
            if first_page is None:
                first_page = frame
        self._selector_signature = signature

        if first_page is not None:
            notebook.update_idletasks()
            extra = notebook.winfo_reqheight() - first_page.winfo_reqheight()
            if extra > 0 and extra != self._tab_extra:
                self._tab_extra = extra
                self._selector_signature = None
                self.root.after(0, self._rebuild_selectors)
                return
        self._refresh_combo_values()

    def _populate_rows(self, parent: tk.Misc, categories) -> None:
        for row, cat in enumerate(categories):
            ttk.Label(parent, text=cat.label).grid(
                row=row, column=0, sticky="w", padx=(0, 12), pady=2
            )
            controls = ttk.Frame(parent)
            controls.grid(row=row, column=1, sticky="ew", pady=2)
            controls.columnconfigure(0, weight=1)
            combo = ttk.Combobox(
                controls,
                textvariable=self.selectors[cat.key],
                state="readonly",
                width=30,
            )
            combo.grid(row=0, column=0, sticky="ew")
            combo.bind("<<ComboboxSelected>>", lambda _e: self.queue_preview())
            self.combos[cat.key] = combo
            ttk.Button(
                controls,
                text="\u21bb",
                width=3,
                command=lambda key=cat.key: self.randomize_category(key),
            ).grid(row=0, column=1, padx=(6, 0))
            if cat.key == "combonumbers":
                ttk.Checkbutton(
                    controls,
                    text="Ignore",
                    variable=self.ignore_combo_numbers,
                    command=self.queue_preview,
                ).grid(row=0, column=2, padx=(6, 0))
            ttk.Checkbutton(
                controls,
                text="Lock",
                variable=self.locks[cat.key],
            ).grid(row=0, column=3, padx=(6, 0))

    def _wheel_tab(self, event: tk.Event) -> None:
        notebook = self._wheel_target
        if notebook is None:
            return
        tabs = notebook.tabs()
        if not tabs:
            return
        index = notebook.index("current")
        if event.delta > 0:
            index = (index - 1) % len(tabs)
        else:
            index = (index + 1) % len(tabs)
        notebook.select(tabs[index])

    def _combo_values(self, cat: Category) -> list[str]:
        return list(self.availability[cat.key])

    def _refresh_combo_values(self) -> None:
        for cat in CATEGORIES:
            combo = self.combos.get(cat.key)
            if combo is not None:
                combo.configure(values=self._combo_values(cat))

    def _build_bottom_bar(self, parent: tk.Misc) -> None:
        bottom = ttk.Frame(parent, padding=(10, 4, 10, 8))
        bottom.grid(row=1, column=0, sticky="nsew")
        bottom.columnconfigure(1, weight=1)
        bottom.rowconfigure(4, weight=1)

        toggles = ttk.Frame(bottom)
        toggles.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 4))
        for text, var in (
            ("No followpoints", self.no_followpoints),
            ("No cursortrail", self.no_cursortrail),
            ("No slider follow circle", self.no_sliderfollow),
            ("Play on randomize", self.hitsound_on_randomize),
        ):
            ttk.Checkbutton(
                toggles, text=text, variable=var, command=self.queue_preview
            ).pack(side="left", padx=(0, 14))

        hit_row = ttk.Frame(bottom)
        hit_row.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 4))
        ttk.Label(hit_row, text="Hitsound").pack(side="left", padx=(0, 8))
        for label, kind in (
            ("Normal", "hitnormal"),
            ("Clap", "hitclap"),
            ("Whistle", "hitwhistle"),
            ("Finish", "hitfinish"),
        ):
            button = ttk.Button(
                hit_row, text=label, command=lambda k=kind: self.play_hitsound(k)
            )
            button.pack(side="left", padx=(0, 6))
            self.scan_buttons.append(button)
        play_all = ttk.Button(hit_row, text="Play all", command=self.play_all_hitsounds)
        play_all.pack(side="left", padx=(8, 0))
        self.scan_buttons.append(play_all)

        ttk.Label(bottom, text="New skin name").grid(row=2, column=0, padx=(0, 8))
        ttk.Entry(bottom, textvariable=self.name_var).grid(row=2, column=1, sticky="ew")
        ttk.Button(bottom, text="New name", command=self._shuffle_name).grid(
            row=2, column=2, padx=(8, 0)
        )
        buttons = ttk.Frame(bottom)
        buttons.grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 0))
        for text, command in (
            ("Create skin", self.create),
            ("Create .osk", self.export_osk),
            ("Randomize + .osk", self.randomize_and_export),
        ):
            button = ttk.Button(buttons, text=text, command=command)
            button.pack(side="left", padx=(0, 6))
            self.scan_buttons.append(button)

        self.log_box = tk.Text(
            bottom,
            height=8,
            state="disabled",
            wrap="word",
            bg=DARK_FIELD,
            fg=DARK_FG,
            insertbackground=DARK_FG,
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
        )
        self.log_box.grid(row=4, column=0, columnspan=6, sticky="nsew", pady=(8, 0))

        status = ttk.Frame(bottom)
        status.grid(row=5, column=0, columnspan=6, sticky="ew", pady=(6, 0))
        status.columnconfigure(0, weight=1)
        ttk.Label(status, textvariable=self.status_var).grid(row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(status, mode="determinate", length=240)
        self.progress.grid(row=0, column=1, sticky="e")

    # -- state -------------------------------------------------------------- #

    @staticmethod
    def _default_skins_dir() -> Path | None:
        local = os.environ.get("LOCALAPPDATA")
        if local:
            candidate = Path(local) / "osu!" / "Skins"
            if candidate.is_dir():
                return candidate
        return None

    def _read_folder(
        self, var: tk.StringVar, label: str, show_error: bool = True
    ) -> Path | None:
        raw = var.get().strip()
        if not raw:
            if show_error:
                messagebox.showerror(APP_TITLE, f"Set the {label} first.")
            return None
        folder = Path(raw)
        if not folder.is_dir():
            if show_error:
                messagebox.showerror(APP_TITLE, f"{label} not found:\n{folder}")
            return None
        return folder

    def _read_repo(self, show_error: bool = True) -> Path | None:
        return self._read_folder(self.repo_var, "Skin Repo", show_error)

    def _read_skins(self, show_error: bool = True) -> Path | None:
        return self._read_folder(self.skins_var, "Skins folder", show_error)

    def _save_state(self) -> None:
        save_state(self.repo_var.get().strip(), self.skins_var.get().strip())

    def _fresh_name(self) -> str:
        existing: set[str] = set()
        raw_output = self.skins_var.get().strip()
        output = Path(raw_output) if raw_output else None
        for folder in (self.repo, output, TEMP_ROOT):
            if folder and folder.is_dir():
                existing |= {d.name for d in folder.iterdir() if d.is_dir()}
        return random_name(existing)

    # -- actions ------------------------------------------------------------ #

    def log(self, message: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", message + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def browse_repo(self) -> None:
        chosen = filedialog.askdirectory(title="Select a Skin Repo folder (all skins)")
        if chosen:
            self.repo_var.set(chosen)
            self.rescan()

    def browse_skins(self) -> None:
        chosen = filedialog.askdirectory(
            title="Select the Skins folder where new skins are written"
        )
        if chosen:
            self.skins_var.set(chosen)
            self._save_state()
            self.log(f"Skins folder: {chosen}")

    def make_same(self) -> None:
        repo = self.repo_var.get().strip()
        skins = self.skins_var.get().strip()
        if not repo and not skins:
            messagebox.showerror(APP_TITLE, "Set Skin Repo or Skins folder first.")
            return
        if not repo:
            self.repo_var.set(skins)
            self.log(f"Skin Repo set to the Skins folder: {skins}")
            self.rescan(silent=True)
        else:
            self.skins_var.set(repo)
            self.log(f"Skins folder set to the Skin Repo: {repo}")
            self._save_state()

    def rescan(self, silent: bool = False, randomize_after: bool = False) -> None:
        repo = self._read_repo(show_error=not silent)
        if repo is None:
            return
        if self.scanning:
            self.log("A scan is already running, please wait...")
            return

        self.scanning = True
        self._scan_silent = silent
        self._randomize_when_done = randomize_after
        self._scan_token += 1
        token = self._scan_token
        self.scan_queue = queue.Queue()

        self._set_scan_busy(True)
        self.progress.configure(mode="indeterminate", maximum=1, value=0)
        self.progress.start(12)
        self.status_var.set(f"Scanning skins in {repo}...")

        worker = threading.Thread(
            target=self._scan_worker,
            args=(repo, self.scan_queue),
            daemon=True,
        )
        worker.start()
        self.root.after(50, lambda: self._poll_scan(token))

    def _scan_worker(self, repo: Path, out: queue.Queue) -> None:
        try:
            skins, availability = scan_skins(
                repo,
                progress=lambda index, total, name: out.put(
                    ("tick", index, total, name)
                ),
            )
        except Exception as exc:  # noqa: BLE001 - report any scan failure
            out.put(("error", str(exc)))
            return
        out.put(("done", skins, availability))

    def _poll_scan(self, token: int) -> None:
        if token != self._scan_token:
            return
        while True:
            try:
                message = self.scan_queue.get_nowait()
            except queue.Empty:
                break
            kind = message[0]
            if kind == "tick":
                _, index, total, name = message
                if str(self.progress.cget("mode")) != "determinate":
                    self.progress.stop()
                    self.progress.configure(mode="determinate", maximum=max(total, 1))
                self.progress["value"] = index
                self.status_var.set(f'Scanning "{name}" ({index}/{total})')
            elif kind == "error":
                self._finish_scan(error=message[1])
                return
            elif kind == "done":
                self._finish_scan(skins=message[1], availability=message[2])
                return
        self.root.after(75, lambda: self._poll_scan(token))

    def _finish_scan(
        self,
        skins: list[str] | None = None,
        availability: dict[str, list[str]] | None = None,
        error: str | None = None,
    ) -> None:
        self.scanning = False
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self._set_scan_busy(False)
        randomize_after = self._randomize_when_done
        self._randomize_when_done = False

        if error is not None:
            self.status_var.set("Scan failed.")
            self.log(f"Scan failed: {error}")
            if not self._scan_silent:
                messagebox.showerror(APP_TITLE, f"Could not read folder:\n{error}")
            return

        skins = skins or []
        self.repo = self._read_repo(show_error=False)
        self.availability = availability or {cat.key: [] for cat in CATEGORIES}
        self._save_state()

        for cat in CATEGORIES:
            providers = self._combo_values(cat)
            combo = self.combos.get(cat.key)
            if combo is not None:
                combo.configure(values=providers)
            current = self.selectors[cat.key].get()
            if current not in providers:
                self.selectors[cat.key].set(providers[0] if providers else "")

        self.progress.configure(maximum=max(len(skins), 1), value=len(skins))
        self.status_var.set(f"Ready — {len(skins)} skins in repo")
        if not self._scan_silent:
            self.log(f"Found {len(skins)} skin(s) in Skin Repo {self.repo}")

        self.queue_preview()

        if not self.name_var.get().strip():
            self.name_var.set(self._fresh_name())

        if randomize_after and self.repo is not None and any(self.availability.values()):
            self.randomize_all(play_sounds=False)

    def _set_scan_busy(self, busy: bool) -> None:
        state = ["disabled"] if busy else ["!disabled"]
        for button in self.scan_buttons:
            button.state(state)

    def select_base(self) -> None:
        skins = sorted(
            {name for providers in self.availability.values() for name in providers}
        )
        if not skins:
            messagebox.showerror(APP_TITLE, "Scan the Skin Repo first.")
            return

        dialog = tk.Toplevel(self.root)
        dialog.title("Select base skin")
        dialog.transient(self.root)
        dialog.configure(bg=DARK_BG)
        dialog.resizable(False, False)

        body = ttk.Frame(dialog, padding=10)
        body.pack(fill="both", expand=True)
        listbox = tk.Listbox(
            body,
            height=18,
            width=60,
            bg=DARK_FIELD,
            fg=DARK_FG,
            selectbackground=DARK_ACCENT,
            selectforeground="#ffffff",
            activestyle="none",
            highlightthickness=0,
            borderwidth=0,
        )
        bar = ttk.Scrollbar(body, orient="vertical", command=listbox.yview)
        listbox.configure(yscrollcommand=bar.set)
        listbox.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        for name in skins:
            listbox.insert("end", name)
        listbox.selection_set(0)

        def apply() -> None:
            chosen = listbox.curselection()
            if chosen:
                self.apply_base(skins[chosen[0]])
            dialog.destroy()

        buttons = ttk.Frame(dialog, padding=(10, 0, 10, 10))
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Use as base", command=apply).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(
            side="right", padx=(0, 6)
        )
        listbox.bind("<Double-Button-1>", lambda _e: apply())
        dialog.grab_set()
        listbox.focus_set()
        dialog.wait_window()

    def apply_base(self, skin: str) -> None:
        for cat in CATEGORIES:
            if skin in self.availability[cat.key]:
                self.selectors[cat.key].set(skin)
        self.queue_preview()

    def play_hitsound(self, kind: str) -> None:
        source = self.selectors["hitsounds"].get()
        if not source:
            self.log("Select a hitsounds skin first.")
            return
        repo = self._read_repo(show_error=False)
        if repo is None:
            return
        self._play_sound(repo / source, kind)

    def _play_sound(self, skin_dir: Path, kind: str, announce: bool = True) -> None:
        path = sounds.find_sound(skin_dir, kind)
        if path is None:
            if announce:
                self.log(f"No {kind} sound in {skin_dir.name}")
            return
        error = sounds.play(path)
        if error:
            self.log(f"Hitsound preview: {error}")
        elif announce:
            self.log(f"Playing {path.name} ({skin_dir.name})")

    def _request_hitsound_play(self) -> None:
        if self.hitsound_on_randomize.get():
            self._pending_hitsound_play = True

    def play_all_hitsounds(self) -> None:
        source = self.selectors["hitsounds"].get()
        if not source:
            self.log("Select a hitsounds skin first.")
            return
        if self._read_repo(show_error=False) is None:
            return
        self._play_hitsound_set(force=True)

    def _play_hitsound_set(self, force: bool = False) -> None:
        for job in self._hitsound_jobs:
            self.root.after_cancel(job)
        self._hitsound_jobs.clear()
        if not force and not self.hitsound_on_randomize.get():
            return
        source = self.selectors["hitsounds"].get()
        repo = self._read_repo(show_error=False)
        if not source or repo is None:
            return
        skin_dir = repo / source
        for index, kind in enumerate(
            ("hitnormal", "hitclap", "hitwhistle", "hitfinish")
        ):
            self._hitsound_jobs.append(
                self.root.after(
                    index * 260,
                    lambda d=skin_dir, k=kind: self._play_sound(d, k, False),
                )
            )

    def randomize_category(self, key: str) -> None:
        if key == "combonumbers" and self.ignore_combo_numbers.get():
            return
        providers = self.availability.get(key, [])
        if not providers:
            return
        self.selectors[key].set(random.choice(providers))
        if key == "hitsounds":
            self._request_hitsound_play()
        self.queue_preview()

    def randomize_all(self, play_sounds: bool = True) -> None:
        if self._read_repo() is None:
            return
        for cat in CATEGORIES:
            providers = self.availability[cat.key]
            if cat.key == "combonumbers" and self.ignore_combo_numbers.get():
                continue
            if providers and not self.locks[cat.key].get():
                self.selectors[cat.key].set(random.choice(providers))
        self._shuffle_name()
        self.queue_preview()
        if play_sounds:
            self._request_hitsound_play()

    def _shuffle_name(self) -> None:
        self.name_var.set(self._fresh_name())

    def _prepare(self) -> tuple[Path, dict[str, str], Path] | None:
        repo = self._read_repo()
        if repo is None:
            return None
        selections = self._selected_sources()
        if not selections:
            messagebox.showerror(APP_TITLE, "No element sources selected.")
            return None
        blank = Path(__file__).resolve().parent / BLANK_FILE
        if not blank.is_file():
            messagebox.showerror(APP_TITLE, f"Missing {BLANK_FILE} next to skin_mixer.py.")
            return None
        return repo, selections, blank

    def _selected_sources(self) -> dict[str, str]:
        selections: dict[str, str] = {}
        for cat in CATEGORIES:
            if cat.key == "combonumbers" and self.ignore_combo_numbers.get():
                continue
            value = self.selectors[cat.key].get()
            if value:
                selections[cat.key] = value
        return selections

    def _current_name(self) -> str:
        name = sanitize_name(self.name_var.get()) or self._fresh_name()
        self.name_var.set(name)
        return name

    def _blanks(self) -> frozenset[str]:
        selected: set[str] = set()
        if self.no_followpoints.get():
            selected.add("followpoints")
        if self.no_cursortrail.get():
            selected.add("cursortrail")
        if self.no_sliderfollow.get():
            selected.add("sliderfollowcircle")
        return frozenset(selected)

    def create(self) -> None:
        prepared = self._prepare()
        if prepared is None:
            return
        repo, selections, blank = prepared
        output = self._read_skins()
        if output is None:
            return
        name = self._current_name()

        dest = output / name

        try:
            lines, total = build_skin(
                repo,
                dest,
                selections,
                blank,
                name,
                self._blanks(),
                self._colour_overrides(),
            )
        except FileExistsError:
            messagebox.showerror(
                APP_TITLE,
                f"'{name}' already exists in the Skins folder. "
                "Delete it or pick another name.",
            )
            return
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"Could not create skin:\n{exc}")
            return

        self._save_state()
        self.log("")
        self.log(f"== {name} ==")
        for line in lines:
            self.log(line)
        self.log(f"Created {total} file(s): {dest}")

        messagebox.showinfo(APP_TITLE, f"Skin created:\n{dest}")
        self.name_var.set(self._fresh_name())

    def export_osk(self) -> None:
        prepared = self._prepare()
        if prepared is None:
            return
        repo, selections, blank = prepared
        name = self._current_name()

        TEMP_ROOT.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="osk-", dir=TEMP_ROOT))
        skin_dir = work / name
        osk = work / f"{name}.osk"

        try:
            lines, total = build_skin(
                repo,
                skin_dir,
                selections,
                blank,
                name,
                self._blanks(),
                self._colour_overrides(),
            )
            zip_skin(skin_dir, osk)
        except OSError as exc:
            shutil.rmtree(work, ignore_errors=True)
            messagebox.showerror(APP_TITLE, f"Could not build the .osk:\n{exc}")
            return

        try:
            os.startfile(osk)
        except OSError as exc:
            shutil.rmtree(work, ignore_errors=True)
            messagebox.showerror(
                APP_TITLE, f"Could not open the .osk (is osu! installed?):\n{exc}"
            )
            return

        self.log("")
        self.log(f"== {name} ==")
        for line in lines:
            self.log(line)
        self.log(f"Built, packaged and opened {osk.name} ({total} file(s))")
        self.name_var.set(self._fresh_name())

        # osu! imports the file from the association call; wipe temp afterwards.
        self.root.after(20_000, lambda: shutil.rmtree(work, ignore_errors=True))

    def randomize_and_export(self) -> None:
        if self._read_repo() is None:
            return
        self.randomize_all()
        self.export_osk()


def main() -> None:
    root = tk.Tk()
    app = MixerApp(root)
    app.log("Ready.")
    root.mainloop()


if __name__ == "__main__":
    main()
