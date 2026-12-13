"""The Adapter interface. One harness = one adapter module.

Contract (also in references/adapters.md):

- `name` is a stable lowercase id; `label` is the display name.
- `roots()` returns the data folders this adapter reads on this machine. A
  missing folder means "not found", never an error.
- `collect(acc)` reads the harness's local logs read-only and calls
  `acc.add(SessionBatch)` once per session. Text is measured with
  textsignals and dropped; native IDs become `core.opaque()` keys.
- It returns an AdapterReport: what it read, what it could not read and why,
  and which numbers its logs cannot provide (for example "no token counts").
"""

from __future__ import annotations

import io
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set

from ..core import Accumulator, SkillLoad, SpawnCall, Window
from ..projects import ProjectLabeler
from ..textsignals import OriginRules

SKILL_PATH_RE = re.compile(r"skills/([A-Za-z0-9][A-Za-z0-9_.-]{0,80})/SKILL\.md")

# Commands that start another agent session, matched only where a command
# starts (line start, or after ; && || | $( or a backtick, past env assignments
# and wrappers such as timeout or nohup), so `rg 'codex exec'` is not a spawn.
# The target folder comes from --path/--cd/--cwd/-C. Extend with --spawn-pattern.
DEFAULT_SPAWN_PATTERNS = (
    r"happyherd\s+session\s+create\b",
    r"happyherd\s+session\s+side-chat\s+create\b",
    r"happy\s+session\s+create\b",
    r"codex\s+exec\b",
    r"claude\s+(?:-p|--print)\b",
    r"gemini\s+(?:-p|--prompt)\b",
    r"opencode\s+run\b",
)
_PATH_FLAG_RE = re.compile(r"(?:--path|--cd|--cwd|-C)(?:\s+|=)(\"[^\"]+\"|'[^']+'|\S+)")
_SEGMENT_SPLIT_RE = re.compile(r"(?:\|\||&&|;|\||\$\(|`|\n)")
_COMMAND_PREFIX = r"\s*(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*(?:(?:timeout\s+\S+|nohup|exec|env|sudo(?:\s+-\S+)*|command)\s+)*(?:\S*/)?"

_ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:)?(?:/[\w.@+-]+){2,}")
_ID_RE = re.compile(r"\b(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9a-fA-F]{16,})\b")


def scrub_error(text: str, limit: int = 200) -> str:
    """Error text safe for the numbers file: no paths, no IDs, one short line."""
    text = _ABS_PATH_RE.sub("<path>", text or "")
    text = _ID_RE.sub("<id>", text)
    return " ".join(text.split())[:limit]


_ZSTD = shutil.which("zstd")


def open_lines(path: str):
    """Text lines of a .jsonl file, or of a .jsonl.zst file through the zstd
    command (compressed backups), read without writing anything.

    zstd is started by absolute path with close_fds=False so Python uses
    posix_spawn rather than fork: forking a process that holds a year of
    numbers (about 1 GB) costs some 30 ms per file, spawning about 1 ms.
    Python opens its own files non-inheritable, so none reach zstd."""
    if path.endswith(".zst"):
        proc = subprocess.Popen([_ZSTD or "zstd", "-dcq", "--", path], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, close_fds=False)
        try:
            with io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace") as text:
                for line in text:
                    yield line
        finally:
            proc.stdout.close()   # a reader that stops early ends zstd with SIGPIPE
            proc.wait()
        return
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            yield line


def log_stem(path: str) -> str:
    """File name without .jsonl / .jsonl.zst."""
    name = os.path.basename(path)
    for ext in (".zst", ".jsonl"):
        if name.endswith(ext):
            name = name[: -len(ext)]
    return name


def safe_mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


@dataclass
class AdapterContext:
    window: Window
    labeler: ProjectLabeler
    origin: OriginRules
    home: str = field(default_factory=lambda: os.path.expanduser("~"))
    extra_roots: Dict[str, List[str]] = field(default_factory=dict)
    spawn_patterns: Iterable[str] = DEFAULT_SPAWN_PATTERNS
    known_skills: Set[str] = field(default_factory=set)
    progress: bool = False

    def __post_init__(self):
        self._spawn_res = [re.compile(_COMMAND_PREFIX + p) for p in self.spawn_patterns]

    def spawn_from_command(self, ts: float, command: str) -> Optional[SpawnCall]:
        if not command:
            return None
        for segment in _SEGMENT_SPLIT_RE.split(command):
            if any(rx.match(segment) for rx in self._spawn_res):
                path = None
                m = _PATH_FLAG_RE.search(segment)
                if m:
                    raw = m.group(1)
                    try:
                        raw = shlex.split(raw)[0]
                    except ValueError:
                        raw = raw.strip("'\"")
                    if raw.startswith("/"):
                        path = raw
                return SpawnCall(ts=ts, path=path)
        return None


@dataclass
class AdapterReport:
    name: str
    label: str
    status: str = "not_found"     # ok | not_found | counts_only | error
    sessions: int = 0
    files: int = 0
    unreadable: int = 0
    first_ts: Optional[float] = None
    last_ts: Optional[float] = None
    tiers: Dict[str, int] = field(default_factory=dict)
    provides: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def saw(self, ts: Optional[float]) -> None:
        if ts is None:
            return
        self.first_ts = ts if self.first_ts is None else min(self.first_ts, ts)
        self.last_ts = ts if self.last_ts is None else max(self.last_ts, ts)


@dataclass
class WorkUnit:
    """One parse job: all copies of one session, in canonical read order."""
    adapter: str
    items: List[tuple]             # (path, source label)
    order: tuple = ()


@dataclass
class UnitResult:
    """A pure parse result. Items carry stable keys; the parent drops keys
    an earlier unit already claimed, exactly as one sequential pass would."""
    batches: list = field(default_factory=list)
    files: int = 0
    unreadable: int = 0
    counters: Dict[str, int] = field(default_factory=dict)


class Adapter:
    name = "base"
    label = "Base"
    feeds: Optional[str] = None  # set when sessions count under another harness
    parallel = False             # True when plan() and parse_unit() are implemented

    def plan(self) -> List[WorkUnit]:  # pragma: no cover - interface
        """Work units in the order one sequential pass would read them."""
        raise NotImplementedError

    def parse_unit(self, unit: WorkUnit) -> UnitResult:  # pragma: no cover - interface
        """Parse one unit with no shared state (runs in a worker process)."""
        raise NotImplementedError

    def finish(self, report: "AdapterReport", counters: Dict[str, int]) -> None:
        """Turn summed unit counters into report notes."""
    provides: List[str] = []
    missing: List[str] = []

    def __init__(self, ctx: AdapterContext):
        self.ctx = ctx

    def default_roots(self) -> List[str]:
        return []

    def roots(self) -> List[str]:
        return [r for r, _rank, _label in self.ranked_roots()]

    def ranked_roots(self) -> List[tuple]:
        """(folder, rank, label): the harness's own stores first (rank 0, label
        "local"), then --source NAME=DIR folders in the order given (label =
        the folder's name). Copies of one session are read in rank order, so
        each extra folder adds only what the earlier ones lack."""
        roots = [(r, 0, "local") for r in self.default_roots()]
        for i, r in enumerate(self.ctx.extra_roots.get(self.name, []), start=1):
            roots.append((r, i, os.path.basename(os.path.normpath(os.path.expanduser(r))) or f"source-{i}"))
        seen, out = set(), []
        for r, rank, label in roots:
            real = os.path.realpath(os.path.expanduser(r))
            if real not in seen and os.path.exists(real):
                seen.add(real)
                out.append((real, rank, label))
        return out

    def new_report(self) -> AdapterReport:
        return AdapterReport(
            name=self.name, label=self.label, provides=list(self.provides), missing=list(self.missing)
        )

    def collect(self, acc: Accumulator) -> AdapterReport:  # pragma: no cover - interface
        raise NotImplementedError


def skill_loads_from_text(ts: float, text: str, trigger: str) -> List[SkillLoad]:
    return [SkillLoad(ts=ts, name=m.group(1), trigger=trigger) for m in SKILL_PATH_RE.finditer(text or "")]


def mentions_skill(prompt_text: Optional[str], skill: str) -> bool:
    """True when the user's own prompt named the skill ($name, /name or the name)."""
    if not prompt_text or not skill:
        return False
    return re.search(r"(?<![\w-])[$/]?" + re.escape(skill) + r"(?![\w-])", prompt_text) is not None


def normalize_model(model: Optional[str]) -> Optional[str]:
    if not model or model in ("<synthetic>", "synthetic"):
        return None
    m = model.strip()
    m = re.sub(r"\[[^\]]*\]$", "", m)                   # claude-opus-4-7[1m]
    m = re.sub(r"-\d{8}$", "", m)                       # dated snapshots
    m = m.split("/")[-1]                                # provider/model
    return m or None
