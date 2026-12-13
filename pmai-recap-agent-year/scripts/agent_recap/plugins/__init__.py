"""Plugins for work beyond the terminal. Add one: write a module with a
Plugin subclass (see base.py and references/plugins.md) and list it here."""

from .github import GitHubPlugin
from .google import GooglePlugin

PLUGINS = [GitHubPlugin, GooglePlugin]


def by_name(names=None):
    if names is None:
        return list(PLUGINS)
    wanted = {n.strip() for n in names if n.strip()}
    unknown = wanted - {cls.name for cls in PLUGINS}
    if unknown:
        raise SystemExit("unknown plugin(s): " + ", ".join(sorted(unknown)))
    return [cls for cls in PLUGINS if cls.name in wanted]
