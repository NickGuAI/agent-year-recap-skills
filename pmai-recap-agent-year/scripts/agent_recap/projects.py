"""Project labels from working folders.

A project is the harness's own project when its log names one (HappyHerd
Project, Codex git remote); otherwise the repository the session ran in, read
from the folder's git remote when the folder still exists; otherwise the
folder's own name. Only the label (a repository or folder name) leaves this
module, never a path.
"""

from __future__ import annotations

import configparser
import os
import re
from pathlib import Path
from typing import Dict, Optional

_MONOREPO_PARENTS = ("apps", "packages", "services", "projects", "libs")
_HOME_RE = re.compile(r"^(?:/home/[^/]+|/Users/[^/]+|/root|[A-Za-z]:\\Users\\[^\\]+)/?$")
_REMOTE_RE = re.compile(r"[:/]([^/:]+?)(?:\.git)?/*$")
# Folder names that are IDs (a session's UUID, a 16+ digit hex key) would put a
# session or account ID into the outputs; the ID part is replaced by an ellipsis.
_ID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|(?<![0-9a-fA-F])[0-9a-fA-F]{16,}(?![0-9a-fA-F])")


def without_ids(label: str) -> str:
    """The label with ID-shaped parts replaced by an ellipsis; a label that is
    only an ID becomes "unlabeled folder"."""
    out = _ID_RE.sub("\u2026", label)
    return out if re.search(r"[A-Za-z]", _ID_RE.sub("", label)) else ("unlabeled folder" if out != label else out)


def repo_name_from_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    match = _REMOTE_RE.search(url.strip())
    return match.group(1) if match else None


class ProjectLabeler:
    def __init__(self, home: Optional[str] = None):
        self.home = os.path.realpath(home or os.path.expanduser("~"))
        self._cache: Dict[str, str] = {}

    def label(self, cwd: Optional[str], git_url: Optional[str] = None) -> str:
        if not cwd:
            return without_ids(repo_name_from_url(git_url) or "unlabeled folder")
        key = cwd + "\x00" + (git_url or "")
        if key not in self._cache:
            self._cache[key] = without_ids(self._label(cwd, git_url))
        return self._cache[key]

    def _label(self, cwd: str, git_url: Optional[str]) -> str:
        path = os.path.normpath(cwd)
        if path in (self.home, os.path.dirname(self.home)) or _HOME_RE.match(path):
            return "home folder"  # also another machine's home (archives, backups): never a user name
        under_home = path.startswith(self.home + os.sep)
        if not under_home and path.startswith(("/tmp", "/var/tmp", "/private/tmp")):
            return "scratch folders"
        root, remote = self._git_root(path)
        name = repo_name_from_url(remote) or repo_name_from_url(git_url)
        if root:
            name = name or os.path.basename(root)
            rel = os.path.relpath(path, root).split(os.sep)
            if len(rel) >= 2 and rel[0] in _MONOREPO_PARENTS:
                return f"{name}/{rel[1]}"
            return name
        if name:
            return name
        return os.path.basename(path) or "unlabeled folder"

    def _git_root(self, path: str):
        """Nearest existing ancestor holding .git, and its origin URL."""
        current = path
        while current and current != os.path.dirname(current):
            if current == self.home:
                return None, None
            git = os.path.join(current, ".git")
            if os.path.isdir(git):
                return current, _origin_url(Path(git) / "config")
            if os.path.isfile(git):
                return current, _origin_url(_worktree_common_config(Path(git)))
            current = os.path.dirname(current)
        return None, None


def _worktree_common_config(git_file: Path) -> Optional[Path]:
    try:
        line = git_file.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    gitdir = Path(line.split(":", 1)[1].strip())
    if not gitdir.is_absolute():
        gitdir = (git_file.parent / gitdir).resolve()
    common = gitdir
    commondir = gitdir / "commondir"
    if commondir.exists():
        try:
            rel = commondir.read_text(encoding="utf-8").strip()
            common = (gitdir / rel).resolve()
        except OSError:
            pass
    return common / "config"


def _origin_url(config_path: Optional[Path]) -> Optional[str]:
    if not config_path or not config_path.exists():
        return None
    parser = configparser.RawConfigParser(strict=False)
    try:
        parser.read(config_path, encoding="utf-8")
    except (configparser.Error, OSError):
        return None
    section = 'remote "origin"'
    if parser.has_section(section) and parser.has_option(section, "url"):
        return parser.get(section, "url")
    for sec in parser.sections():
        if sec.startswith("remote ") and parser.has_option(sec, "url"):
            return parser.get(sec, "url")
    return None
