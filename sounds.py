"""Hitsound lookup and playback for the preview."""

from __future__ import annotations

from pathlib import Path

SOUND_SETS = ("normal", "soft", "drum")
SOUND_EXTS = (".wav", ".ogg", ".mp3")

_player = None


def find_sound(skin_dir: Path, kind: str) -> Path | None:
    """Locate `<set>-<kind>` in the skin root, then in sub-folders."""
    skin_dir = Path(skin_dir)
    for set_name in SOUND_SETS:
        for ext in SOUND_EXTS:
            candidate = skin_dir / f"{set_name}-{kind}{ext}"
            if candidate.is_file():
                return candidate
    for set_name in SOUND_SETS:
        for ext in SOUND_EXTS:
            matches = sorted(skin_dir.rglob(f"{set_name}-{kind}{ext}"))
            if matches:
                return matches[0]
    return None


def play(path: Path) -> str | None:
    """Play a hitsound; returns an error message or None."""
    global _player
    try:
        import pyglet.media as media

        source = media.load(str(path), streaming=False)
        player = media.Player()
        player.queue(source)
        player.play()
        _player = player
        return None
    except Exception as exc:  # noqa: BLE001
        if Path(path).suffix.lower() == ".wav":
            try:
                import winsound

                winsound.PlaySound(
                    str(path), winsound.SND_FILENAME | winsound.SND_ASYNC
                )
                return None
            except Exception:  # noqa: BLE001
                pass
        return f"could not play {Path(path).name}: {exc}"
