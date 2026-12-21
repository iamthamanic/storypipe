"""Series project loader. All series-specific data (canon, cast, voices, captions, director presets) lives here."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from . import presets
from .errors import StoryPipeError
from .util import inside, load_json, require_major

PROJECT_FILE = "storypipe.project.json"
SUPPORTED_PROJECT_MAJORS = {1}

DEFAULTS = {
    "format": {"width": 1080, "height": 1920, "animation_fps": 12, "delivery_fps": 24, "sample_rate": 48000,
               "preview_width": 540, "audio_channels": 2},
    "encode": {"crf": 18, "preset": "medium", "audio_bitrate": "192k"},
    "loudness": {"target_lufs": -16.0, "true_peak_db": -1.5, "lra": 11},
    "captions": {"font": None, "font_variation": None, "size": 74, "line_height": 1.12, "color": "#fff8e6",
                 "stroke": "#302c32", "stroke_width": 7, "max_lines": 2, "max_chars_per_line": 28,
                 "chunk_words": [2, 5], "standalone_words": [], "emphasis": {}, "hold_after_ms": 250},
    "timing": {"lead_in_ms": 0, "default_pause_ms": 120, "tail_black_ms": 0, "outro_hold_ms": 0},
    "director": {"actor_scale": 1.0, "cameras": {}, "transition_effects": {}, "listener_expression": {},
                 "prop_layout": {}, "blink": {"interval_frames": 40, "duration_frames": 1}, "default_camera": "wide"},
    "canon": {"required_first_lines": [], "required_last_line": None, "species_fangs": {}},
    "tools": {},
    "voice_providers": {},
    "voice_policy": {"allow_remote": False},
    "character_requirements": {"views": ["front", "three_quarter_left", "three_quarter_right", "profile_left", "profile_right", "back"],
                               "expressions": ["neutral", "blink"], "visemes": "XABCDEFGH"},
    "safe_area": {"caption_box": [110, 300, 870, 540], "critical_box": [90, 280, 890, 1248], "action_box": [90, 540, 890, 1248]},
}


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


@dataclass
class Project:
    root: Path
    data: dict
    snapshot: Path | None = None  # run inputs snapshot (replay/rerender): files are read from <snapshot>/files/<rel> first

    @classmethod
    def load(cls, root: Path | str | None, snapshot: Path | str | None = None) -> "Project":
        root = Path(root or ".").resolve()
        if root.is_file():
            root = root.parent
        snap = Path(snapshot).resolve() if snapshot else None
        p = root / PROJECT_FILE
        if snap and (snap / "files" / PROJECT_FILE).is_file():
            p = snap / "files" / PROJECT_FILE
        if not p.is_file():
            raise StoryPipeError("NO_PROJECT", f"{PROJECT_FILE} not found in {root} (use --project)")
        d = load_json(p)
        require_major(d, SUPPORTED_PROJECT_MAJORS, PROJECT_FILE)
        for k in ("name", "paths"):
            if k not in d:
                raise StoryPipeError("PROJECT_INVALID", f"{PROJECT_FILE}: missing '{k}'")
        merged = _merge(deepcopy(DEFAULTS), presets.resolve(d, _merge))
        presets.validate_effective(merged)
        return cls(root=root, data=merged, snapshot=snap)

    def path(self, key: str) -> Path:
        rel = self.data["paths"].get(key)
        if rel is None:
            raise StoryPipeError("PROJECT_INVALID", f"paths.{key} not configured")
        return inside(self.root, rel, f"paths.{key}")

    def file(self, rel: str, what="file") -> Path:
        p = inside(self.root, rel, what)
        if self.snapshot is not None:
            s = self.snapshot / "files" / p.relative_to(self.root)
            if s.is_file():
                return s
        return p

    def snap_dir(self, p: Path) -> Path:
        """Directory listing source: the snapshot copy of a project directory when replaying, else the directory."""
        if self.snapshot is not None:
            s = self.snapshot / "files" / Path(p).resolve().relative_to(self.root)
            if s.is_dir():
                return s
        return Path(p)

    def opt_path(self, key: str, default: str) -> Path:
        return inside(self.root, self.data["paths"].get(key, default), f"paths.{key}")

    @property
    def fmt(self):
        return self.data["format"]

    def tool(self, name: str) -> str | None:
        t = self.data["tools"].get(name)
        if t and not Path(t).is_absolute():
            t = str(self.root / t)
        return t
