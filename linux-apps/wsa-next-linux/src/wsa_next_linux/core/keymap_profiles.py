"""Keymapper preset profiles (WASD/FPS, MOBA, Custom) mapping keys -> normalized touch coords."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..config import default_config_dir
from ..protocols import KM_MAX_COORD, TouchContact


@dataclass
class KeyBinding:
    key: str
    slot: int
    x: float  # normalized 0.0..1.0
    y: float  # normalized 0.0..1.0
    label: str = ""

    def to_contact(self, *, down: bool) -> TouchContact:
        return TouchContact(
            slot=self.slot,
            down=down,
            x=int(round(max(0.0, min(1.0, self.x)) * KM_MAX_COORD)),
            y=int(round(max(0.0, min(1.0, self.y)) * KM_MAX_COORD)),
        )


@dataclass
class KeymapProfile:
    name: str
    description: str
    mouse_capture: bool = False
    sensitivity: float = 1.0
    bindings: list[KeyBinding] = field(default_factory=list)


BUILTIN_PROFILES: dict[str, KeymapProfile] = {
    "fps-wasd": KeymapProfile(
        name="fps-wasd",
        description="FPS / Shooter preset (WASD movement, Space jump, R reload, mouse look)",
        mouse_capture=True,
        sensitivity=1.0,
        bindings=[
            KeyBinding("w", 0, 0.16, 0.62, "Forward"),
            KeyBinding("s", 0, 0.16, 0.86, "Backward"),
            KeyBinding("a", 0, 0.08, 0.74, "Strafe Left"),
            KeyBinding("d", 0, 0.24, 0.74, "Strafe Right"),
            KeyBinding("space", 1, 0.90, 0.78, "Jump"),
            KeyBinding("c", 2, 0.82, 0.86, "Crouch"),
            KeyBinding("r", 3, 0.78, 0.70, "Reload"),
            KeyBinding("f", 4, 0.70, 0.60, "Interact"),
            KeyBinding("e", 5, 0.88, 0.56, "Aim / ADS"),
        ],
    ),
    "moba-touch": KeymapProfile(
        name="moba-touch",
        description="MOBA preset (WASD virtual stick, Q/W/E/R skill buttons)",
        mouse_capture=False,
        sensitivity=1.0,
        bindings=[
            KeyBinding("q", 1, 0.72, 0.80, "Skill 1"),
            KeyBinding("e", 2, 0.79, 0.66, "Skill 2"),
            KeyBinding("r", 3, 0.88, 0.56, "Ultimate"),
            KeyBinding("f", 4, 0.64, 0.86, "Spell"),
            KeyBinding("space", 5, 0.89, 0.80, "Basic Attack"),
        ],
    ),
    "gamepad-basic": KeymapProfile(
        name="gamepad-basic",
        description="Basic virtual controller overlay for arcade & platformer games",
        mouse_capture=False,
        sensitivity=1.0,
        bindings=[
            KeyBinding("up", 0, 0.15, 0.65, "Up"),
            KeyBinding("down", 0, 0.15, 0.85, "Down"),
            KeyBinding("left", 0, 0.08, 0.75, "Left"),
            KeyBinding("right", 0, 0.22, 0.75, "Right"),
            KeyBinding("z", 1, 0.82, 0.78, "Action A"),
            KeyBinding("x", 2, 0.90, 0.70, "Action B"),
        ],
    ),
}


def profiles_dir() -> Path:
    return default_config_dir() / "keymaps"


def list_profiles() -> list[KeymapProfile]:
    out = list(BUILTIN_PROFILES.values())
    pdir = profiles_dir()
    if pdir.is_dir():
        for file in sorted(pdir.glob("*.json")):
            try:
                out.append(load_profile(file))
            except Exception:
                continue
    return out


def save_profile(profile: KeymapProfile, path: Path | None = None) -> Path:
    target = path or (profiles_dir() / f"{profile.name}.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(asdict(profile), indent=2) + "\n", encoding="utf-8")
    return target


def load_profile(name_or_path: str | Path) -> KeymapProfile:
    if isinstance(name_or_path, str) and name_or_path in BUILTIN_PROFILES:
        return BUILTIN_PROFILES[name_or_path]
    path = Path(name_or_path)
    if not path.is_file():
        path = profiles_dir() / f"{name_or_path}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    bindings = [KeyBinding(**b) for b in data.get("bindings", [])]
    return KeymapProfile(
        name=str(data["name"]),
        description=str(data.get("description", "")),
        mouse_capture=bool(data.get("mouse_capture", False)),
        sensitivity=float(data.get("sensitivity", 1.0)),
        bindings=bindings,
    )
