"""Named security profiles. Enforcement stays outside the language model."""

from __future__ import annotations

from typing import Any

from asnam.agent.permissions import DEFAULT_LEVELS, get_permissions, set_permissions
from asnam.computer.engine import computer_engine

PROFILES: dict[str, dict[str, Any]] = {
    "minimal": {
        "levels": {
            **DEFAULT_LEVELS,
            "internet": "ask",
            "downloads": "ask",
            "computer_observe": "ask",
        },
        "computer_mode": "observer",
    },
    "standard": {
        "levels": dict(DEFAULT_LEVELS),
        "computer_mode": "disabled",
    },
    "maximum": {
        "levels": {
            **{key: "deny" for key in DEFAULT_LEVELS},
            "filesystem": "allow_project",
        },
        "computer_mode": "disabled",
    },
    "custom": {
        "levels": None,
        "computer_mode": None,
    },
}


def current_profile() -> dict[str, Any]:
    permissions = get_permissions().to_dict()
    computer = computer_engine.load_policy()
    matched = "custom"
    for name, profile in PROFILES.items():
        if name == "custom" or profile["levels"] is None:
            continue
        if permissions.get("levels") == profile["levels"] and computer.get("mode") == profile["computer_mode"]:
            matched = name
            break
    return {"profile": matched, "available": list(PROFILES), "permissions": permissions, "computer": computer}


def apply_profile(name: str) -> dict[str, Any]:
    if name not in PROFILES:
        raise ValueError(f"Unknown security profile: {name}")
    if name == "custom":
        return current_profile()
    profile = PROFILES[name]
    set_permissions({"levels": profile["levels"]})
    computer_engine.save_policy({"mode": profile["computer_mode"]})
    return current_profile()
