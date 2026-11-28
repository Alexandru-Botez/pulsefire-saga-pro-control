"""
What the app last wrote to the mouse, so Apply live / Save to mouse can be disabled when they
would change nothing.

The live DPI settings can be read back from the mouse, but its onboard memory cannot (reads
ignore the slot), and the lighting effect cannot be read back at all. So the app remembers what
it wrote, per area ("dpi_saved", "lighting_live", "lighting_saved"), in
%APPDATA%\\PulsefireSagaProControl\\mouse_memory.json. Values are plain JSON data; two values
are the same when their fingerprints are.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

from .lighting import config_dir

FILE_NAME = "mouse_memory.json"


def fingerprint(value: Any) -> str:
    """Canonical text of a JSON-able value (tuples and lists compare equal)."""
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


class MouseMemory:
    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or os.path.join(config_dir(), FILE_NAME)
        self._areas: Dict[str, Any] = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("areas"), dict):
                self._areas = dict(data["areas"])
        except (OSError, ValueError):
            self._areas = {}

    def get(self, area: str) -> Any:
        """What was last written to that area (None if unknown)."""
        return self._areas.get(area)

    def matches(self, area: str, value: Any) -> bool:
        return area in self._areas and fingerprint(self._areas[area]) == fingerprint(value)

    def set(self, area: str, value: Any) -> None:
        value = json.loads(fingerprint(value))          # plain JSON data, as it will be read back
        if area in self._areas and fingerprint(self._areas[area]) == fingerprint(value):
            return
        self._areas[area] = value
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "areas": self._areas}, f, indent=2)
            os.replace(tmp, self.path)
        except OSError:
            pass          # only costs an enabled button after the next start
