"""The Plugin interface: work outside the terminal (code hosts, mail, docs).

Contract (also in references/plugins.md):

- `name` is a stable id; `label` is the card title.
- `available()` returns (True, "") or (False, reason). A plugin whose tool is
  missing or not signed in is off, and the page says why.
- `collect(window)` reads only, through the tool's own CLI, and returns a
  PluginResult of named numbers, each with the query that produced it. It
  never stores message text, file names, addresses or IDs.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from ..core import Window

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_LONG_TOKEN_RE = re.compile(r"\b[A-Za-z0-9_\-]{32,}\b")


_PATH_RE = re.compile(r"(?:[A-Za-z]:)?(?:/[\w.@+-]+){2,}")


def scrub(text: str, limit: int = 240) -> str:
    """Error text safe to keep: no addresses, paths or long tokens, one short line."""
    text = _EMAIL_RE.sub("<address>", text or "")
    text = _PATH_RE.sub("<path>", text)
    text = _LONG_TOKEN_RE.sub("<id>", text)
    text = " ".join(text.split())
    return text[:limit]


@dataclass
class PluginResult:
    name: str
    label: str
    status: str = "off"            # ok | partial | off | error
    reason: str = ""
    metrics: Dict[str, Dict[str, object]] = field(default_factory=dict)
    monthly: Dict[str, List[int]] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    def put(self, key: str, label: str, value, how: str) -> None:
        self.metrics[key] = {"label": label, "value": value, "how": how}

    def to_json(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "status": self.status,
            "reason": self.reason,
            "metrics": self.metrics,
            "monthly": self.monthly,
            "notes": self.notes,
        }


class Plugin:
    name = "base"
    label = "Base"
    command = ""

    def __init__(self, options: Optional[dict] = None):
        self.options = options or {}

    def available(self) -> Tuple[bool, str]:
        if self.command and not shutil.which(self.command):
            return False, f"`{self.command}` is not installed"
        return True, ""

    def collect(self, window: Window) -> PluginResult:  # pragma: no cover - interface
        raise NotImplementedError

    def run_json(self, args: Sequence[str], timeout: int = 120):
        """Run the tool; return parsed JSON or raise RuntimeError(scrubbed)."""
        try:
            proc = subprocess.run(list(args), capture_output=True, text=True, timeout=timeout, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(scrub(str(exc)))
        if proc.returncode != 0:
            raise RuntimeError(scrub(proc.stderr or proc.stdout or f"exit {proc.returncode}"))
        try:
            return json.loads(proc.stdout or "null")
        except ValueError:
            raise RuntimeError("the tool did not return JSON")
