#!/usr/bin/env python3
"""osu! skin preview — 512x512, black background, one hit circle.

Layers drawn bottom-to-top: hitcircle, default number, hitcircleoverlay.
Skin assets may be 1x or @2x; @2x images are halved to their logical size.
Element files are resolved as frame lists, so animation can be added later by
advancing the frame index and re-rendering.
"""

from __future__ import annotations

import math
import re
import time
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageTk

CANVAS_WIDTH = 1280
CANVAS_HEIGHT = 512
CIRCLE_FIELD = 512  # the circle is laid out in this square, anchored top-left
COMPOSITION_OFFSET_X = 40  # px; shifts the circle + slider right for the approach circle
DEFAULT_SKIN_DIR = Path(__file__).resolve().parent / "default4preview"
LAYER_NAMES = ("hitcircle", "default-5", "hitcircleoverlay")
LAYER_TINTS = {"hitcircle": "Combo1"}
HEAD_SCALE = 1.01  # base size for hitcircle / overlay / numbers

# Manual per-element tweaks.
# ELEMENT_SCALE_XY: extra (x, y) size multipliers applied on top of normal size.
# ELEMENT_OFFSETS: (x, y) pixel offsets from the element's normal anchor.
# Recognised names: hitcircle, hitcircleoverlay, default-5, default-1, default-2,
# approachcircle, sliderb, sliderfollowcircle, sliderscorepoint, reversearrow,
# cursor, cursormiddle, cursortrail, followpoint.
ELEMENT_SCALE_XY: dict[str, tuple[float, float]] = {
    "default-5": (0.85, 0.85),
    "hitcircle": (1.035, 1.035),
    "hitcircleoverlay": (1.035, 1.035),
}
ELEMENT_OFFSETS: dict[str, tuple[int, int]] = {
    # "default-5": (0, 0),
}

SLIDER_LENGTH = 340        # px from the head circle centre to the tail centre
SLIDER_BODY_RADIUS = 62    # px, static: independent of the skin's graphic sizes
SLIDER_BORDER_WIDTH = 8    # px, at 1x element scale
SLIDER_BALL_POSITION = 0.75  # sliderb position as a fraction of the path length
SLIDER_TICK_SPACING = 70    # px between sliderscorepoint ticks
SLIDER_ANIM_FPS = 60        # sliderb / sliderfollowcircle animation frame rate

APPROACH_START_SCALE = 3   # approach circle starts this much larger than final
APPROACH_DURATION = 0.7      # seconds for one approach animation loop
APPROACH_FADE_IN = 0.5      # seconds to fade the approach circle in
APPROACH_FRAME_MS = 16       # animation frame interval

CURSOR_ORBIT_CENTER = (900, 256)  # px, between the slider and the demo circles
CURSOR_ORBIT_RADIUS = 60
CURSOR_ORBIT_SECONDS = 2.5         # one lap of the orbit
CURSOR_SCALE = 1.0

DEFAULT_ANIMATION_FPS = 60  # fallback when skin.ini has no AnimationFramerate
HUD_HIT_ROW_HEIGHT = 30
HUD_SCORE_ROW_HEIGHT = 40
HUD_COMBO_ROW_HEIGHT = 50  # ~20% larger than the score row
HUD_HIT_MAX_WIDTH = 220
HUD_SCORE_MAX_WIDTH = 260
HUD_COMBO_MAX_WIDTH = 300
CURSOR_SPIN_SECONDS = 10.0   # osu legacy cursor: one revolution per 10 s
CURSOR_TRAIL_STEP = 0.02     # seconds between trail ghosts
CURSOR_TRAIL_FADE_SHORT = 0.3  # osu legacy: no cursormiddle -> 150 ms trail
CURSOR_TRAIL_FADE_LONG = 4    # osu legacy: cursormiddle present -> 500 ms

DEMO_CIRCLE_X = 1170             # two circles stacked on the right
DEMO_CIRCLE_Y = (120, 392)
DEMO_NUMBERS = ("default-1", "default-2")
FOLLOWPOINT_SPACING = 44
FOLLOWPOINT_APPEAR = 0.18        # seconds between successive followpoints
FOLLOWPOINT_FADE = 0.25
FOLLOWPOINT_LIFETIME = 3.0  # seconds each followpoint stays visible
FOLLOWPOINT_ROTATION = 90  # path from circle 1 to circle 2 is vertical

COMBO_CYCLE_SECONDS = 1.0  # combo colour changes every second

# Legacy osu! slider body: track colour darkened at the edges, lightened at the
# centre, drawn at 70% opacity (MmSliderRendererGL / LegacyDrawableSliderPath).
TRACK_OPACITY = 0.7
TRACK_OUTER_DARKEN = 0.1
TRACK_INNER_LIGHTEN = 0.5
SLIDER_END_FADE_RATIO = 1.0  # end fade length as a fraction of the track radius


def read_ini_text(ini_path: Path) -> str:
    """Decode skin.ini (UTF-16 with BOM, UTF-8 with/without BOM, or ANSI)."""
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
    """Write plain UTF-8 without BOM."""
    ini_path.write_text(text, encoding="utf-8", newline="")


def read_combo_colors(skin_dir: Path) -> dict[str, tuple[int, int, int]]:
    """[Colours] entries such as Combo1: 0,128,255."""
    text = read_ini_text(skin_dir / "skin.ini")
    colors: dict[str, tuple[int, int, int]] = {}
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        match = re.fullmatch(r"\[([^\]]+)\]", stripped)
        if match:
            section = match.group(1).strip().lower()
            continue
        if section != "colours" or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        value = value.split("//", 1)[0]  # strip trailing "// #RRGGBB" comments
        numbers = re.match(r"\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})", value)
        if numbers:
            colors[key.strip()] = tuple(min(255, int(n)) for n in numbers.groups())
    return colors


def read_font_prefixes(skin_dir: Path) -> dict[str, str]:
    """ScorePrefix / ComboPrefix / HitCirclePrefix from [Fonts] (or [General])."""
    text = read_ini_text(Path(skin_dir) / "skin.ini")
    values: dict[str, str] = {}
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            continue
        if section not in ("fonts", "general") or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        key = key.strip().lower()
        if key in ("scoreprefix", "comboprefix", "hitcircleprefix"):
            values[key] = value.split("//", 1)[0].strip()
    return values


def read_animation_fps(skin_dir: Path) -> int:
    """skin.ini [General] AnimationFramerate, clamped to a usable range."""
    text = read_ini_text(Path(skin_dir) / "skin.ini")
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            continue
        if section != "general" or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        if key.strip().lower() == "animationframerate":
            value = value.split("//", 1)[0].strip()
            try:
                fps = int(value)
            except ValueError:
                break
            if fps > 0:
                return max(1, min(120, fps))
            break
    return DEFAULT_ANIMATION_FPS


def read_ini_bool(skin_dir: Path, key: str, default: bool = False) -> bool:
    """Boolean [General] setting from skin.ini (1/true/yes/on)."""
    text = read_ini_text(Path(skin_dir) / "skin.ini")
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            continue
        if section != "general" or ":" not in stripped:
            continue
        name, _, value = stripped.partition(":")
        if name.strip().lower() == key.lower():
            value = value.split("//", 1)[0].strip().lower()
            return value in ("1", "true", "yes", "on")
    return default


def element_scale_xy(name: str, scale: float) -> tuple[float, float]:
    factors = ELEMENT_SCALE_XY.get(name)
    if factors is None and name.startswith("default-"):
        factors = ELEMENT_SCALE_XY.get("default-5", (1.0, 1.0))
    if factors is None:
        factors = (1.0, 1.0)
    return scale * factors[0], scale * factors[1]


def element_offset(name: str) -> tuple[int, int]:
    return ELEMENT_OFFSETS.get(name, (0, 0))


def scale_image_xy(image: Image.Image, sx: float, sy: float) -> Image.Image:
    if abs(sx - 1.0) < 1e-9 and abs(sy - 1.0) < 1e-9:
        return image
    return image.resize(
        (max(1, round(image.width * sx)), max(1, round(image.height * sy))),
        Image.LANCZOS,
    )


def tint(image: Image.Image, color: tuple[int, int, int]) -> Image.Image:
    """Multiply RGB by the combo color, keeping the alpha channel."""
    solid = Image.new("RGB", image.size, color)
    tinted = ImageChops.multiply(image.convert("RGB"), solid)
    return Image.merge("RGBA", (*tinted.split(), image.getchannel("A")))


class SkinAssets:
    """Resolves skin element files, including @2x variants and frame sets."""

    def __init__(self, skin_dir: Path, fallback_dir: Path | None = None) -> None:
        self.skin_dir = Path(skin_dir)
        self.fallback_dir = Path(fallback_dir) if fallback_dir else None
        self._file_cache: dict[Path, dict[str, Path]] = {}

    def _files(self, folder: Path) -> dict[str, Path]:
        if folder not in self._file_cache:
            found: dict[str, Path] = {}
            try:
                for entry in folder.iterdir():
                    if entry.is_file():
                        found[entry.name.lower()] = entry
            except OSError:
                pass
            self._file_cache[folder] = found
        return self._file_cache[folder]

    def _pick_in(self, folder: Path, name: str) -> Path | None:
        """@2x file if present (halved on load), else the 1x file."""
        files = self._files(folder)
        for suffix in ("@2x.png", ".png"):
            path = files.get(f"{name}{suffix}".lower())
            if path is not None:
                return path
        return None

    @staticmethod
    def _load(path: Path) -> Image.Image:
        image = Image.open(path).convert("RGBA")
        if path.stem.lower().endswith("@2x"):
            width, height = image.size
            image = image.resize(
                (max(1, width // 2), max(1, height // 2)), Image.LANCZOS
            )
        return image

    def _frames_from(
        self, folder: Path, stem: str, separator: str
    ) -> list[Image.Image]:
        prefix = f"{stem}{separator}".lower()
        indexed: dict[int, tuple[int, Path]] = {}
        for name, path in self._files(folder).items():
            if not name.startswith(prefix):
                continue
            rest = name[len(prefix):]
            priority = 0
            if rest.endswith("@2x.png"):
                rest = rest[:-len("@2x.png")]
                priority = 1
            elif rest.endswith(".png"):
                rest = rest[:-len(".png")]
            if rest.isdigit():
                index = int(rest)
                current = indexed.get(index)
                if current is None or priority > current[0]:
                    indexed[index] = (priority, path)
        if indexed:
            return [
                self._load(indexed[index][1]) for index in sorted(indexed)
            ]
        path = self._pick_in(folder, stem)
        return [self._load(path)] if path else []

    def frames(
        self, stem: str, separator: str = "-", use_fallback: bool = True
    ) -> list[Image.Image]:
        """Frames from the skin, falling back to the default preview skin."""
        frames = self._frames_from(self.skin_dir, stem, separator)
        if frames or not use_fallback or self.fallback_dir is None:
            return frames
        return self._frames_from(self.fallback_dir, stem, separator)

    def prefixed_number_frames(
        self, prefix: str, suffix: str, use_fallback: bool = True
    ) -> list[Image.Image]:
        """`<prefix>-<suffix>.png` (prefix may contain folders), @2x preferred."""
        parts = [
            part for part in prefix.replace("\\", "/").strip().strip("/").split("/")
            if part
        ]
        if not parts:
            return []
        stem = parts[-1].lower()
        folder = (
            self.skin_dir.joinpath(*parts[:-1]) if len(parts) > 1 else self.skin_dir
        )
        try:
            folder.resolve().relative_to(self.skin_dir.resolve())
        except ValueError:
            return []
        files = self._files(folder)
        for extension in ("@2x.png", ".png"):
            path = files.get(f"{stem}-{suffix}{extension}".lower())
            if path is not None:
                return [self._load(path)]
        if use_fallback and self.fallback_dir is not None:
            fallback = SkinAssets(self.fallback_dir)
            return fallback.prefixed_number_frames(prefix, suffix, use_fallback=False)
        return []


@dataclass
class Layer:
    name: str
    frames: list[Image.Image]

    def image(self, index: int = 0) -> Image.Image:
        return self.frames[index % len(self.frames)]


class SkinPreview:
    def __init__(
        self,
        skin_dir: Path,
        width: int = CANVAS_WIDTH,
        height: int = CANVAS_HEIGHT,
        field: int = CIRCLE_FIELD,
    ) -> None:
        fallback = DEFAULT_SKIN_DIR if DEFAULT_SKIN_DIR.is_dir() else None
        assets = SkinAssets(skin_dir, fallback)
        self.width = width
        self.height = height
        self.field = field
        self.center = (field // 2 + COMPOSITION_OFFSET_X, field // 2)
        self.colors = read_combo_colors(Path(skin_dir))
        if not self.colors and fallback is not None:
            self.colors = read_combo_colors(fallback)
        self.allow_ball_tint = read_ini_bool(
            Path(skin_dir), "AllowSliderBallTint", False
        )
        self.animation_fps = read_animation_fps(Path(skin_dir))
        self.layers: list[Layer] = []
        for name in LAYER_NAMES:
            frames = assets.frames(name)
            if frames:
                self.layers.append(Layer(name, frames))
        self.ball_frames = assets.frames("sliderb", separator="")
        self.tick_frames = assets.frames("sliderscorepoint")
        self.follow_frames = assets.frames("sliderfollowcircle")
        self.approach_frames = assets.frames("approachcircle")
        self.cursor_frames = assets.frames("cursor")
        self.cursor_middle_frames = assets.frames("cursormiddle", use_fallback=False)
        self.trail_frames = assets.frames("cursortrail")
        self.reverse_frames = assets.frames("reversearrow")
        self.followpoint_frames = assets.frames("followpoint")

        self.hitresult_sets = [
            assets.frames(name) for name in ("hit0", "hit50", "hit100", "hit100k")
        ]
        prefixes = read_font_prefixes(Path(skin_dir))

        def digit_sets(ini_key: str, canonical: str) -> list[list[Image.Image]]:
            prefix = prefixes.get(ini_key, "")
            normalized = prefix.replace("\\", "/").strip().strip("/").lower()
            if normalized and normalized != canonical:
                sets = [
                    assets.prefixed_number_frames(prefix, str(index))
                    for index in range(10)
                ]
                if any(sets):
                    return sets
            return [assets.frames(f"{canonical}-{index}") for index in range(10)]

        def score_suffix_frames(suffix: str) -> list[Image.Image]:
            prefix = prefixes.get("scoreprefix", "")
            normalized = prefix.replace("\\", "/").strip().strip("/").lower()
            if normalized and normalized != "score":
                frames = assets.prefixed_number_frames(prefix, suffix)
                if frames:
                    return frames
            return assets.frames(f"score-{suffix}")

        self.score_number_sets = digit_sets("scoreprefix", "score") + [
            score_suffix_frames(extra)
            for extra in ("comma", "dot", "percent", "x")
        ]
        self.score_x_frames = score_suffix_frames("x")
        self.combo_number_sets = digit_sets("comboprefix", "combo")
        self.default_number_sets = digit_sets("hitcircleprefix", "default")
        self._trim_cache: dict[int, Image.Image | None] = {}
        self._followpoint_scaled = [
            scale_image_xy(f, *element_scale_xy("followpoint", HEAD_SCALE))
            for f in self.followpoint_frames
        ]
        self.demo_numbers = [
            assets.frames(number) for number in DEMO_NUMBERS
        ]
        self.combo_keys = sorted(
            (key for key in self.colors if re.fullmatch(r"Combo\d+", key, re.I)),
            key=lambda key: int(key[5:]),
        )
        self._combo_slot = -1
        self._combo_color: tuple[int, int, int] | None = None
        self._scenes: dict[int, tuple[Image.Image, Image.Image]] = {}
        self._rotation_cache: dict[tuple[int, int], Image.Image] = {}
        self._ball_scaled = [
            scale_image_xy(f, *element_scale_xy("sliderb", HEAD_SCALE))
            for f in self.ball_frames
        ]
        self._follow_scaled = [
            scale_image_xy(f, *element_scale_xy("sliderfollowcircle", HEAD_SCALE))
            for f in self.follow_frames
        ]
        self._cursor_scaled = [
            scale_image_xy(f, *element_scale_xy("cursor", CURSOR_SCALE))
            for f in self.cursor_frames
        ]
        self._middle_scaled = [
            scale_image_xy(f, *element_scale_xy("cursormiddle", CURSOR_SCALE))
            for f in self.cursor_middle_frames
        ]
        self._trail_scaled = [
            scale_image_xy(f, *element_scale_xy("cursortrail", CURSOR_SCALE))
            for f in self.trail_frames
        ]

    def _active_combo(
        self, anim_time: float
    ) -> tuple[int, tuple[int, int, int] | None]:
        if not self.combo_keys:
            return -1, None
        slot = int(anim_time // COMBO_CYCLE_SECONDS) % len(self.combo_keys)
        return slot, self.colors[self.combo_keys[slot]]

    @staticmethod
    def _capsule_mask(
        size: tuple[int, int],
        start: tuple[int, int],
        end: tuple[int, int],
        radius: int,
        supersample: int = 4,
    ) -> Image.Image:
        """Anti-aliased mask of a thick line with round caps."""
        mask = Image.new("L", (size[0] * supersample, size[1] * supersample), 0)
        draw = ImageDraw.Draw(mask)
        first = (start[0] * supersample, start[1] * supersample)
        second = (end[0] * supersample, end[1] * supersample)
        scaled_radius = radius * supersample
        draw.line(
            [first, second], fill=255, width=max(1, round(scaled_radius * 2))
        )
        for x, y in (first, second):
            draw.ellipse(
                [x - scaled_radius, y - scaled_radius,
                 x + scaled_radius, y + scaled_radius],
                fill=255,
            )
        return mask.resize(size, Image.LANCZOS)

    def _draw_slider(self, canvas: Image.Image) -> None:
        radius = SLIDER_BODY_RADIUS
        center = self.center
        tail = (center[0] + SLIDER_LENGTH, center[1])

        combo = self._combo_color or (255, 255, 255)
        border_color = self.colors.get("SliderBorder", combo)
        track_color = self.colors.get("SliderTrackOverride", combo)

        track_radius = max(1, radius - SLIDER_BORDER_WIDTH)
        outer = self._capsule_mask(canvas.size, center, tail, radius)
        inner = self._capsule_mask(canvas.size, center, tail, track_radius)
        border_layer = Image.new("RGBA", canvas.size, (*border_color, 255))
        border_layer.putalpha(ImageChops.subtract(outer, inner))
        track_layer = self._gradient_track(
            canvas.size, center, radius, track_radius, track_color
        )
        track_layer.putalpha(
            ImageChops.multiply(track_layer.getchannel("A"), inner)
        )
        canvas.alpha_composite(border_layer)
        canvas.alpha_composite(track_layer)
        self._draw_ticks(canvas, center)
        self._draw_reverse_arrow(canvas, tail)

    @staticmethod
    def _scaled(image: Image.Image, scale: float) -> Image.Image:
        if scale == 1.0:
            return image
        return image.resize(
            (
                max(1, round(image.width * scale)),
                max(1, round(image.height * scale)),
            ),
            Image.LANCZOS,
        )

    @staticmethod
    def _ball_center(center: tuple[int, int]) -> tuple[int, int]:
        return (center[0] + round(SLIDER_LENGTH * SLIDER_BALL_POSITION), center[1])

    def _draw_ticks(self, canvas: Image.Image, center: tuple[int, int]) -> None:
        if not self.tick_frames:
            return
        tick = scale_image_xy(
            self.tick_frames[0], *element_scale_xy("sliderscorepoint", HEAD_SCALE)
        )
        dx, dy = element_offset("sliderscorepoint")
        x = center[0] + SLIDER_TICK_SPACING
        tail_x = center[0] + SLIDER_LENGTH
        while x < tail_x:
            canvas.alpha_composite(
                tick,
                (
                    round(x - tick.width / 2) + dx,
                    round(center[1] - tick.height / 2) + dy,
                ),
            )
            x += SLIDER_TICK_SPACING

    def _layer_scale(self, name: str) -> float:
        return HEAD_SCALE if (name in LAYER_NAMES or name.startswith("default-")) else 1.0

    def _draw_demo_circles(self, canvas: Image.Image) -> None:
        for index, y in enumerate(DEMO_CIRCLE_Y):
            for layer in self.layers:
                if layer.name.startswith("default-"):
                    continue
                image = scale_image_xy(
                    layer.image(0), *element_scale_xy(layer.name, self._layer_scale(layer.name))
                )
                tint_key = LAYER_TINTS.get(layer.name)
                color = None
                if tint_key:
                    color = (
                        self._combo_color
                        if tint_key.lower().startswith("combo")
                        else self.colors.get(tint_key)
                    )
                if color is not None:
                    image = tint(image, color)
                offset_x, offset_y = element_offset(layer.name)
                canvas.alpha_composite(
                    image,
                    (
                        round(DEMO_CIRCLE_X - image.width / 2) + offset_x,
                        round(y - image.height / 2) + offset_y,
                    ),
                )
            if index < len(self.demo_numbers) and self.demo_numbers[index]:
                number = DEMO_NUMBERS[index]
                image = scale_image_xy(
                    self.demo_numbers[index][0],
                    *element_scale_xy(number, self._layer_scale("default-5")),
                )
                offset_x, offset_y = element_offset(number)
                canvas.alpha_composite(
                    image,
                    (
                        round(DEMO_CIRCLE_X - image.width / 2) + offset_x,
                        round(y - image.height / 2) + offset_y,
                    ),
                )

    def _draw_followpoints(self, canvas: Image.Image, anim_time: float) -> None:
        if not self.followpoint_frames:
            return
        hitcircle = next((l for l in self.layers if l.name == "hitcircle"), None)
        if hitcircle is None:
            return
        radius = scale_image_xy(
            hitcircle.image(0),
            *element_scale_xy("hitcircle", self._layer_scale("hitcircle")),
        ).width / 2
        top, bottom = DEMO_CIRCLE_Y
        start = top + radius + 12
        end = bottom - radius - 12
        if end <= start:
            return
        count = max(1, int((end - start) // FOLLOWPOINT_SPACING) + 1)
        span = (count - 1) * FOLLOWPOINT_SPACING
        offset = start + ((end - start) - span) / 2
        cycle = FOLLOWPOINT_LIFETIME + (count - 1) * FOLLOWPOINT_APPEAR
        t = anim_time % cycle
        for index in range(count):
            age = t - index * FOLLOWPOINT_APPEAR
            if age <= 0:
                continue
            alpha = min(
                1.0,
                age / FOLLOWPOINT_FADE,
                (FOLLOWPOINT_LIFETIME - age) / FOLLOWPOINT_FADE,
            )
            if alpha <= 0:
                continue
            frame = self._followpoint_scaled[
                min(
                    len(self._followpoint_scaled) - 1,
                    int(age * SLIDER_ANIM_FPS),
                )
            ]
            ghost = self._with_alpha(
                self._rotated_cached(frame, FOLLOWPOINT_ROTATION), alpha
            )
            y = offset + index * FOLLOWPOINT_SPACING
            offset_x, offset_y = element_offset("followpoint")
            canvas.alpha_composite(
                ghost,
                (
                    round(DEMO_CIRCLE_X - ghost.width / 2) + offset_x,
                    round(y - ghost.height / 2) + offset_y,
                ),
            )

    def _draw_reverse_arrow(
        self, canvas: Image.Image, tail: tuple[int, int]
    ) -> None:
        if not self.reverse_frames:
            return
        arrow = scale_image_xy(
            self.reverse_frames[0], *element_scale_xy("reversearrow", HEAD_SCALE)
        )
        # A repeat at the end points back along the path (towards the head).
        arrow = self._rotated(arrow, 180.0)
        offset_x, offset_y = element_offset("reversearrow")
        canvas.alpha_composite(
            arrow,
            (
                round(tail[0] - arrow.width / 2) + offset_x,
                round(tail[1] - arrow.height / 2) + offset_y,
            ),
        )

    @staticmethod
    def _animated_frame(frames: list[Image.Image], anim_time: float) -> Image.Image:
        return frames[int(anim_time * SLIDER_ANIM_FPS) % len(frames)]

    @staticmethod
    def _rotated(image: Image.Image, angle: float) -> Image.Image:
        if abs(angle % 360) < 0.01:
            return image
        return image.rotate(-angle, resample=Image.BICUBIC, expand=True)

    def _rotated_cached(self, image: Image.Image, angle: float) -> Image.Image:
        bucket = int(round(angle)) % 360
        key = (id(image), bucket)
        cached = self._rotation_cache.get(key)
        if cached is None:
            cached = self._rotated(image, bucket)
            if len(self._rotation_cache) > 1440:
                self._rotation_cache.clear()
            self._rotation_cache[key] = cached
        return cached

    @staticmethod
    def _with_alpha(image: Image.Image, factor: float) -> Image.Image:
        if factor >= 1.0:
            return image
        faded = image.copy()
        faded.putalpha(image.getchannel("A").point(lambda value: round(value * factor)))
        return faded

    @staticmethod
    def _cursor_angle(anim_time: float) -> float:
        return (anim_time % CURSOR_SPIN_SECONDS) / CURSOR_SPIN_SECONDS * 360.0

    @staticmethod
    def _cursor_position(anim_time: float) -> tuple[float, float]:
        turn = (anim_time % CURSOR_ORBIT_SECONDS) / CURSOR_ORBIT_SECONDS
        angle = turn * 2 * math.pi
        return (
            CURSOR_ORBIT_CENTER[0] + CURSOR_ORBIT_RADIUS * math.cos(angle),
            CURSOR_ORBIT_CENTER[1] + CURSOR_ORBIT_RADIUS * math.sin(angle),
        )

    def _draw_cursor(self, canvas: Image.Image, anim_time: float) -> None:
        if not self.cursor_frames:
            return
        if self.trail_frames:
            trail = self._trail_scaled[0]
            fade = (
                CURSOR_TRAIL_FADE_LONG
                if self.cursor_middle_frames
                else CURSOR_TRAIL_FADE_SHORT
            )
            for step in range(round(fade / CURSOR_TRAIL_STEP), 0, -1):
                age = step * CURSOR_TRAIL_STEP
                x, y = self._cursor_position(anim_time - age)
                angle = self._cursor_angle(anim_time - age)
                ghost = self._with_alpha(
                    self._rotated_cached(trail, angle),
                    1.0 - age / fade,
                )
                offset_x, offset_y = element_offset("cursortrail")
                canvas.alpha_composite(
                    ghost,
                    (
                        round(x - ghost.width / 2) + offset_x,
                        round(y - ghost.height / 2) + offset_y,
                    ),
                )
        x, y = self._cursor_position(anim_time)
        cursor = self._cursor_scaled[
            int(anim_time * SLIDER_ANIM_FPS) % len(self._cursor_scaled)
        ]
        cursor = self._rotated_cached(cursor, self._cursor_angle(anim_time))
        offset_x, offset_y = element_offset("cursor")
        canvas.alpha_composite(
            cursor,
            (
                round(x - cursor.width / 2) + offset_x,
                round(y - cursor.height / 2) + offset_y,
            ),
        )
        if self._middle_scaled:
            middle = self._middle_scaled[
                int(anim_time * SLIDER_ANIM_FPS) % len(self._middle_scaled)
            ]
            offset_x, offset_y = element_offset("cursormiddle")
            canvas.alpha_composite(
                middle,
                (
                    round(x - middle.width / 2) + offset_x,
                    round(y - middle.height / 2) + offset_y,
                ),
            )

    def _draw_follow_circle(
        self, canvas: Image.Image, center: tuple[int, int], anim_time: float
    ) -> None:
        if not self.follow_frames:
            return
        follow = self._follow_scaled[
            int(anim_time * SLIDER_ANIM_FPS) % len(self._follow_scaled)
        ]
        x, y = self._ball_center(center)
        offset_x, offset_y = element_offset("sliderfollowcircle")
        canvas.alpha_composite(
            follow,
            (
                round(x - follow.width / 2) + offset_x,
                round(y - follow.height / 2) + offset_y,
            ),
        )

    def _draw_ball(
        self, canvas: Image.Image, center: tuple[int, int], anim_time: float
    ) -> None:
        if not self.ball_frames:
            return
        ball = self._ball_scaled[
            int(anim_time * SLIDER_ANIM_FPS) % len(self._ball_scaled)
        ]
        if self.allow_ball_tint and self._combo_color is not None:
            ball = tint(ball, self._combo_color)
        x, y = self._ball_center(center)
        offset_x, offset_y = element_offset("sliderb")
        canvas.alpha_composite(
            ball,
            (
                round(x - ball.width / 2) + offset_x,
                round(y - ball.height / 2) + offset_y,
            ),
        )

    @staticmethod
    def _lighten(color: tuple[int, int, int], amount: float) -> tuple[float, float, float]:
        """osu!'s legacy lighten(): friendlier to dark or strong colours."""
        amount *= 0.5
        return tuple(
            min(255.0, channel * (1 + 0.5 * amount) + 255 * amount)
            for channel in color
        )

    @staticmethod
    def _gradient_track(
        size: tuple[int, int],
        center: tuple[int, int],
        radius: int,
        track_radius: int,
        track_color: tuple[int, int, int],
    ) -> Image.Image:
        """Legacy slider body gradient: dark at the edges, light at the centre."""
        outer = tuple(
            round(channel * (1 - TRACK_OUTER_DARKEN)) for channel in track_color
        )
        inner = SkinPreview._lighten(track_color, TRACK_INNER_LIGHTEN)
        height = radius * 2
        alpha = round(255 * TRACK_OPACITY)

        strip = Image.new("RGBA", (1, height))
        pixels = strip.load()
        for row in range(height):
            distance = abs(row + 0.5 - height / 2)
            position = max(0.0, min(1.0, 1.0 - distance / track_radius))
            colour = tuple(
                round(start + (end - start) * position)
                for start, end in zip(outer, inner)
            )
            pixels[0, row] = (*colour, alpha)
        gradient = strip.resize((size[0], height), Image.NEAREST)
        flat = Image.new("RGBA", (size[0], height), (*outer, alpha))

        # The gradient fades into the flat body colour at both rounded ends
        # (the head end sits under the hit circle).
        fade_length = max(1, round(track_radius * SLIDER_END_FADE_RATIO))
        left_edge = center[0] - track_radius
        right_edge = center[0] + SLIDER_LENGTH + track_radius
        fade = Image.new("L", (size[0], 1), 255)
        fade_pixels = fade.load()
        for x in range(size[0]):
            if x <= left_edge or x >= right_edge:
                value = 0
            elif x < left_edge + fade_length:
                value = round(255 * (x - left_edge) / fade_length)
            elif x > right_edge - fade_length:
                value = round(255 * (right_edge - x) / fade_length)
            else:
                value = 255
            fade_pixels[x, 0] = value
        fade = fade.resize((size[0], height), Image.NEAREST)

        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        layer.paste(Image.composite(gradient, flat, fade), (0, center[1] - radius))
        return layer

    def _compose_heads(self, frame: int) -> Image.Image:
        heads = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        for layer in self.layers:
            image = layer.image(frame)
            image = scale_image_xy(
                image, *element_scale_xy(layer.name, self._layer_scale(layer.name))
            )
            tint_key = LAYER_TINTS.get(layer.name)
            color = None
            if tint_key:
                color = (
                    self._combo_color
                    if tint_key.lower().startswith("combo")
                    else self.colors.get(tint_key)
                )
            if color is not None:
                image = tint(image, color)
            offset_x, offset_y = element_offset(layer.name)
            position = (
                self.center[0] - image.width // 2 + offset_x,
                self.center[1] - image.height // 2 + offset_y,
            )
            heads.alpha_composite(image, position)
        return heads

    def render(
        self,
        frame: int = 0,
        approach_scale: float | None = None,
        approach_alpha: float = 1.0,
        anim_time: float = 0.0,
    ) -> Image.Image:
        slot, color = self._active_combo(anim_time)
        self._combo_slot = slot
        self._combo_color = color

        scene = self._scenes.get(slot)
        if scene is None:
            base = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 255))
            self._draw_slider(base)
            demo = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            self._draw_demo_circles(demo)
            scene = (base, demo, self._compose_heads(frame))
            self._scenes[slot] = scene
        base, demo, heads = scene

        canvas = base.copy()
        self._draw_followpoints(canvas, anim_time)
        canvas.alpha_composite(demo)
        self._draw_follow_circle(canvas, self.center, anim_time)
        self._draw_ball(canvas, self.center, anim_time)
        if approach_scale is not None and self.approach_frames:
            circle = scale_image_xy(
                self.approach_frames[0],
                *element_scale_xy("approachcircle", HEAD_SCALE * approach_scale),
            )
            if self._combo_color is not None:
                circle = tint(circle, self._combo_color)
            if approach_alpha < 1.0:
                alpha = circle.getchannel("A").point(
                    lambda value: round(value * approach_alpha)
                )
                circle.putalpha(alpha)
            offset_x, offset_y = element_offset("approachcircle")
            canvas.alpha_composite(
                circle,
                (
                    round(self.center[0] - circle.width / 2) + offset_x,
                    round(self.center[1] - circle.height / 2) + offset_y,
                ),
            )
        canvas.alpha_composite(heads)
        canvas.alpha_composite(self._compose_hud(anim_time))
        self._draw_cursor(canvas, anim_time)
        return canvas

    def _compose_hud(self, anim_time: float) -> Image.Image:
        """Hit results (top left), score (top right), combo (bottom left).

        Every element gets a fixed cell sized from its largest frame, so
        animated frames never shift the elements next to them.
        """
        hud = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        step = int(anim_time * self.animation_fps)

        def trim(frame: Image.Image) -> Image.Image | None:
            key = id(frame)
            if key not in self._trim_cache:
                box = frame.getbbox()
                self._trim_cache[key] = frame.crop(box) if box else None
            return self._trim_cache[key]

        def place_row(
            sets: list[list[Image.Image]],
            x: int,
            y: int,
            row_height: int,
            max_width: int,
            align_right: bool = False,
            spacing: int = 6,
        ) -> None:
            cells: list[tuple[list[Image.Image], float, int]] = []
            for frames in sets:
                trimmed = [t for t in (trim(f) for f in frames) if t is not None]
                if not trimmed:
                    continue
                widest = max(image.width for image in trimmed)
                tallest = max(image.height for image in trimmed)
                scale = min(row_height / tallest, max_width / widest)
                cell_width = max(1, round(widest * scale))
                cells.append((trimmed, scale, cell_width))
            if not cells:
                return
            if align_right:
                total = sum(cell_width for _, _, cell_width in cells)
                total += spacing * (len(cells) - 1)
                x -= total
            for frames, scale, cell_width in cells:
                image = scale_image_xy(
                    frames[step % len(frames)], scale, scale
                )
                hud.alpha_composite(
                    image,
                    (
                        x + (cell_width - image.width) // 2,
                        y + (row_height - image.height) // 2,
                    ),
                )
                x += cell_width + spacing

        place_row(
            self.hitresult_sets,
            18,
            16,
            HUD_HIT_ROW_HEIGHT,
            HUD_HIT_MAX_WIDTH,
        )
        score_sets = self.score_number_sets[:10]
        if not any(score_sets):
            score_sets = self.default_number_sets
        place_row(
            [score_sets[index] for index in (1, 2, 3, 4, 5)],
            self.width - 18,
            10,
            HUD_SCORE_ROW_HEIGHT,
            HUD_SCORE_MAX_WIDTH,
            align_right=True,
        )
        combo_sets = self.combo_number_sets
        if not any(combo_sets):
            combo_sets = score_sets
        place_row(
            [combo_sets[index] for index in (1, 2, 3)]
            + [self.score_x_frames],
            18,
            self.height - HUD_COMBO_ROW_HEIGHT - 22,
            HUD_COMBO_ROW_HEIGHT,
            HUD_COMBO_MAX_WIDTH,
        )
        return hud

class PreviewPanel(tk.Frame):
    """Embedded skin preview surface; call show(skin_dir) to swap skins."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, bg="black")
        self.canvas = tk.Canvas(
            self,
            width=CANVAS_WIDTH,
            height=CANVAS_HEIGHT,
            bg="black",
            highlightthickness=0,
            borderwidth=0,
        )
        self.canvas.pack()
        self.image_id = self.canvas.create_image(0, 0, anchor="nw")
        self.photo: ImageTk.PhotoImage | None = None
        self.preview: SkinPreview | None = None
        self._anim_token = 0
        self._anim_start = 0.0
        self._after_id: str | None = None

    def show(self, skin_dir: Path) -> None:
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None
        self.preview = SkinPreview(Path(skin_dir))
        self._anim_token += 1
        token = self._anim_token
        animated = bool(
            self.preview.approach_frames
            or len(self.preview.ball_frames) > 1
            or len(self.preview.follow_frames) > 1
        )
        if animated:
            self._anim_start = time.perf_counter()
            self._draw_frame(token)
        else:
            self.photo = ImageTk.PhotoImage(self.preview.render())
            self.canvas.itemconfigure(self.image_id, image=self.photo)

    def _draw_frame(self, token: int) -> None:
        if token != self._anim_token or self.preview is None:
            return
        total = time.perf_counter() - self._anim_start
        if self.preview.approach_frames:
            elapsed = total % APPROACH_DURATION
            progress = elapsed / APPROACH_DURATION
            scale = APPROACH_START_SCALE + (1.0 - APPROACH_START_SCALE) * progress
            alpha = min(1.0, elapsed / APPROACH_FADE_IN)
        else:
            scale = None
            alpha = 1.0
        self.photo = ImageTk.PhotoImage(
            self.preview.render(
                approach_scale=scale, approach_alpha=alpha, anim_time=total
            )
        )
        self.canvas.itemconfigure(self.image_id, image=self.photo)
        self._after_id = self.after(
            APPROACH_FRAME_MS, lambda: self._draw_frame(token)
        )

    def close(self) -> None:
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None
