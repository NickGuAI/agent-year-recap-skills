"""Harness adapters. Add a harness: write one module with an Adapter subclass
(see base.py and references/adapters.md) and list it here. Native stores come
first; the session archive is last, so it only fills sessions no native store
still holds."""

from .agy import AgyAdapter
from .archive import ArchiveAdapter
from .claude_code import ClaudeCodeAdapter
from .claude_history import ClaudeHistoryAdapter
from .codex import CodexAdapter
from .dsh import DshAdapter
from .gemini import GeminiCliAdapter
from .grok import GrokAdapter
from .herd_runtime import HerdRuntimeAdapter
from .opencode import OpenCodeAdapter

ADAPTERS = [
    ClaudeCodeAdapter,
    CodexAdapter,
    GeminiCliAdapter,
    AgyAdapter,
    OpenCodeAdapter,
    DshAdapter,
    GrokAdapter,
    HerdRuntimeAdapter,
    ArchiveAdapter,
    ClaudeHistoryAdapter,  # after the archive: fills only sessions nothing else holds
]

LABELS = {cls.name: cls.label for cls in ADAPTERS}


def by_name(names=None):
    if not names:
        return list(ADAPTERS)
    wanted = {n.strip() for n in names if n.strip()}
    unknown = wanted - {cls.name for cls in ADAPTERS}
    if unknown:
        raise SystemExit("unknown harness adapter(s): " + ", ".join(sorted(unknown)))
    return [cls for cls in ADAPTERS if cls.name in wanted]
