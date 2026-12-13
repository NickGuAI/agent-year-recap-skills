#!/usr/bin/env python3
"""Agent year recap: collect -> numbers file -> self-contained HTML page.

    python3 recap.py detect                       # which harnesses and plugins are on this machine
    python3 recap.py collect --out DIR [options]  # writes DIR/recap-metrics.json
    python3 recap.py render DIR/recap-metrics.json [--notes notes.json] --out DIR/recap.html
    python3 recap.py run --out DIR [options]      # collect + render
    python3 recap.py rechart DIR/recap-metrics.json --sessions DIR/recap-sessions.json.gz [--reported FILE]
                                                  # rebuild the charts from the aggregate file (no log reading)
    python3 recap.py categories digest --sessions DIR/recap-sessions.json.gz --out TMP [--archive DIR]
                                                  # session digests in slices for agents (private temp folder)
    python3 recap.py categories apply TMP --sessions DIR/recap-sessions.json.gz [--metrics DIR/recap-metrics.json]
                                                  # write each session's category of work, then rechart

Read-only on every data source. See ../SKILL.md and ../references/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_recap import SCHEMA  # noqa: E402
from agent_recap import adapters as adapter_registry  # noqa: E402
from agent_recap import coverage as coverage_mod  # noqa: E402
from agent_recap import aggregate, charts, content, metrics, parallel, render, reported, world  # noqa: E402
from agent_recap import plugins as plugin_registry  # noqa: E402
from agent_recap.adapters.base import DEFAULT_SPAWN_PATTERNS, AdapterContext, scrub_error  # noqa: E402
from agent_recap.core import Accumulator, Window  # noqa: E402
from agent_recap.projects import ProjectLabeler  # noqa: E402
from agent_recap.textsignals import OriginRules  # noqa: E402

VERSION = "1.0.0"
SKILL_DIRS = (".claude/skills", ".codex/skills", ".agents/skills", ".gemini/skills", ".config/opencode/skills")


def local_tz_name() -> str:
    """The machine's IANA zone: $TZ, else the /etc/localtime link, else UTC."""
    env = os.environ.get("TZ", "").lstrip(":")
    if "/" in env or env == "UTC":
        return env
    try:
        target = os.path.realpath("/etc/localtime")
    except OSError:
        return "UTC"
    marker = os.sep + "zoneinfo" + os.sep
    return target.split(marker, 1)[1] if marker in target else "UTC"


def installed_skill_names(home: str, extra) -> set:
    names = set()
    for rel in list(SKILL_DIRS) + list(extra or []):
        root = Path(rel if os.path.isabs(rel) else os.path.join(home, rel))
        if not root.is_dir():
            continue
        for child in root.iterdir():
            if (child / "SKILL.md").exists():
                names.add(child.name)
    return names


def _date(ts, tz):
    return dt.datetime.fromtimestamp(ts, tz).date().isoformat() if ts else None


def collect(args, keep: Optional[dict] = None) -> dict:
    """Read every source and return the numbers file. With `keep`, also fills
    keep["rows"] and keep["meta"] for the aggregate file."""
    entries = reported.load(getattr(args, "reported", None))   # fail early on a bad file
    window = Window(args.year, args.tz, args.until, start=getattr(args, "start", None))
    home = os.path.expanduser(args.home or "~")
    extra_roots = defaultdict(list)
    for spec in args.source or []:
        name, _, path = spec.partition("=")
        if not path:
            raise SystemExit("--source takes NAME=DIR")
        extra_roots[name].append(path)
    if args.archive:
        extra_roots["session-archive"].append(args.archive)
    if args.archive_tz:
        extra_roots["session-archive-tz"].append(args.archive_tz)
    skills = installed_skill_names(home, args.skills_dir)
    ctx = AdapterContext(
        window=window,
        labeler=ProjectLabeler(home),
        origin=OriginRules(args.agent_header),
        home=home,
        extra_roots=dict(extra_roots),
        spawn_patterns=list(DEFAULT_SPAWN_PATTERNS) + list(args.spawn_pattern or []),
        known_skills=skills,
    )
    holidays = metrics.us_holidays(args.year) if args.holidays == "US" else []
    acc = Accumulator(window, holidays)
    reports = []
    for cls in adapter_registry.by_name(args.harness):
        adapter = cls(ctx)
        _log(args, f"reading {cls.label} ...")
        started = time.time()
        try:
            if getattr(adapter, "parallel", False):
                rep = parallel.run_adapter(adapter, acc, workers=args.workers, cache_dir=args.cache)
            else:
                rep = adapter.collect(acc)
        except Exception as exc:  # one broken adapter must not stop the recap
            rep = adapter.new_report()
            rep.status = "error"
            rep.notes.append(scrub_error(f"{type(exc).__name__}: {exc}"))
        _log(args, f"  {rep.status}: {rep.sessions} sessions from {rep.files} files in {time.time() - started:.0f}s")
        reports.append({
            "name": rep.name, "label": rep.label, "feeds": cls.feeds, "status": rep.status, "sessions": rep.sessions,
            "files": rep.files, "unreadable": rep.unreadable,
            "first": _date(rep.first_ts, window.tz), "last": _date(rep.last_ts, window.tz),
            "tiers": rep.tiers, "provides": rep.provides, "missing": rep.missing, "notes": rep.notes,
        })
    plugin_results = []
    for cls in plugin_registry.by_name(None if args.plugins is None else [p for p in args.plugins.split(",") if p]):
        options = {"accounts": args.google_account} if cls.name == "google" else {}
        plugin = cls(options)
        _log(args, f"plugin {cls.label} ...")
        try:
            res = plugin.collect(window)
        except Exception as exc:
            from agent_recap.plugins.base import PluginResult, scrub
            res = PluginResult(cls.name, cls.label, status="error", reason=scrub(f"{type(exc).__name__}: {exc}"))
        plugin_results.append(res.to_json())
    acc.finalize()
    tokens_total = sum(acc.tokens.values())
    weekly_mean = tokens_total / (window.days / 7.0) if window.days else None
    _log(args, "public leaderboards ..." if args.world else "public leaderboards: off")
    world_result = world.compare(tokens_total, window.first_day.isoformat(), window.last_day.isoformat(),
                                 weekly_mean, args.world)
    body = metrics.build(acc, reports, plugin_results, world_result, len(skills), args.machine_label,
                         args.holidays, None)
    coverage = coverage_mod.build_coverage(acc, reports, window, args.machine_label, args.backup_hint)
    flags = coverage_mod.month_flags(acc, window, {r["name"]: r["label"] for r in reports})
    for i, entry in enumerate(body["panels"].get("months", {}).get("series", [])):
        if flags.get(i + 1):
            entry["coverage"] = flags[i + 1]
    rows = aggregate.rows_from(acc)
    meta = aggregate.meta_from(acc, {r["name"]: r["label"] for r in reports})
    charts.apply(body["panels"], rows, meta)
    if keep is not None:
        keep["rows"], keep["meta"] = rows, meta
    data = {
        "schema": SCHEMA,
        "tool_version": VERSION,
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "owner_label": args.owner_label,
        "year": args.year,
        "tz": args.tz,
        "window": {"from": window.first_day.isoformat(), "to": window.last_day.isoformat(), "days": window.days,
                   "partial_year": window.last_day < dt.date(args.year, 12, 31)},
        "machine": args.machine_label,
        "coverage": coverage,
        "options": {"harnesses": args.harness or "all", "archive": bool(args.archive),
                    "plugins": args.plugins if args.plugins is not None else "all",
                    "world": bool(args.world), "holidays": args.holidays,
                    "custom_agent_header": bool(args.agent_header)},
        **body,
    }
    return reported.apply(data, entries)


def _log(args, text):
    if not getattr(args, "quiet", False):
        print(text, file=sys.stderr)


def add_collect_args(p):
    p.add_argument("--year", type=int, default=dt.date.today().year)
    p.add_argument("--tz", default=local_tz_name(), help="IANA time zone, e.g. America/New_York (default: this machine's)")
    p.add_argument("--until", help="last day to include (YYYY-MM-DD); default today")
    p.add_argument("--from", dest="start", help="first day to include (YYYY-MM-DD); default Jan 1 (for checks on part of a year)")
    p.add_argument("--home", help="home folder whose agent logs to read (default: yours)")
    p.add_argument("--harness", action="append", help="limit to these adapters (repeatable)")
    p.add_argument("--source", action="append", help="extra data folder for an adapter: NAME=DIR (repeatable)")
    p.add_argument("--archive", help="session archive root (Markdown exports) that fills pruned sessions")
    p.add_argument("--archive-tz", help="time zone the archive's HH:MM stamps were written in (default: this machine's)")
    p.add_argument("--skills-dir", action="append", help="extra skill folder to count")
    p.add_argument("--agent-header", help="regex for a message another agent relayed (default: 'From <Name>:')")
    p.add_argument("--spawn-pattern", action="append", help="extra regex for a command that starts an agent session")
    p.add_argument("--plugins", help="comma list of plugins (default: all; empty string: none)")
    p.add_argument("--google-account", action="append", help="limit the Google plugin to these accounts")
    p.add_argument("--world", action="store_true", help="read public leaderboards (GET only; nothing is sent)")
    p.add_argument("--holidays", default="US", choices=["US", "none"])
    p.add_argument("--machine-label", default=f"this {platform.system()} machine")
    p.add_argument("--owner-label", default="", help="name shown on the page and poster (optional)")
    p.add_argument("--backup-hint", default="", help="where backups that could fill gaps live (shown in coverage)")
    p.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) - 2)),
                   help="processes that parse files in parallel (default: 6, fewer on small machines); 1 = one process")
    p.add_argument("--cache", help="folder for per-file parse results, so a re-run parses only changed files (keyed by the skill's code too)")
    p.add_argument("--reported", help="JSON list of usage you report from places with no logs here "
                                      "(source, tokens, period, note, approx, may_include); shown apart from measured tokens")
    p.add_argument("--no-sessions-file", action="store_true",
                   help="do not write the per-session aggregate file (recap-sessions.json.gz)")
    p.add_argument("--quiet", action="store_true")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("detect", help="list adapters and plugins and whether their data is here")
    d.add_argument("--home")
    c = sub.add_parser("collect", help="write the numbers file")
    add_collect_args(c)
    c.add_argument("--out", required=True, help="output folder")
    r = sub.add_parser("render", help="render the page from a numbers file")
    r.add_argument("metrics")
    r.add_argument("--notes", help="JSON list of year-in-focus notes [{title, stat, label, text, cites}]; text shows only behind the tap")
    r.add_argument("--out", required=True, help="output .html path")
    r.add_argument("--reported-display", choices=render.REPORTED_DISPLAYS, default="separate",
                   help="usage reported with --reported: shown apart from measured tokens (separate, the default) "
                        "or as one total on the page and posters (merged; the parts stay in the numbers file)")
    run = sub.add_parser("run", help="collect and render")
    add_collect_args(run)
    run.add_argument("--notes")
    run.add_argument("--reported-display", choices=render.REPORTED_DISPLAYS, default="separate",
                     help="separate (default) or merged display of reported usage")
    run.add_argument("--out", required=True)
    rc = sub.add_parser("rechart", help="rebuild the charts (and reported usage) from the aggregate file; no log reading")
    rc.add_argument("metrics")
    rc.add_argument("--sessions", required=True, help="the aggregate file collect wrote (recap-sessions.json.gz)")
    rc.add_argument("--reported", help="JSON list of reported usage (replaces any in the numbers file)")
    rc.add_argument("--drop-reported", action="store_true", help="remove the numbers file's reported usage")
    rc.add_argument("--out", help="output numbers file (default: overwrite the input)")
    cat = sub.add_parser("categories", help="work categories read from session contents by agents (see SKILL.md)")
    csub = cat.add_subparsers(dest="step", required=True)
    cd = csub.add_parser("digest", help="write session digests in slices to a private temporary folder")
    cd.add_argument("--sessions", required=True, help="the aggregate file collect wrote")
    cd.add_argument("--out", required=True, help="temporary folder (created 0700; delete it when the page is done)")
    cd.add_argument("--home", help="home folder whose Claude Code store to read (default: yours)")
    cd.add_argument("--source", action="append", help="extra Claude Code store or backup copy: claude-code=DIR (repeatable)")
    cd.add_argument("--archive", help="session archive root (Markdown exports)")
    cd.add_argument("--archive-tz", help="time zone of the archive's HH:MM stamps (default: this machine's)")
    cd.add_argument("--slices", type=int, default=8, help="slices, one per agent (default 8)")
    cd.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) - 2)))
    cd.add_argument("--only-not-read", action="store_true",
                    help="a second pass: slices only for sessions still 'Not read', sorted into the categories "
                         "already in the aggregate file (no new categories, no merge step)")
    ca = csub.add_parser("apply", help="merge the agents' categories into the aggregate file")
    ca.add_argument("folder", help="the digest folder holding slice-NN.out.json and merge.json")
    ca.add_argument("--sessions", required=True)
    ca.add_argument("--metrics", help="numbers file to rechart with the categories (in place)")
    ca.add_argument("--allow-missing", action="store_true",
                    help="apply even when an agent left ids unassigned (their sessions count as not read)")
    args = parser.parse_args(argv)

    if args.cmd == "categories":
        return _categories(args)
    if args.cmd == "detect":
        home = os.path.expanduser(args.home or "~")
        ctx = AdapterContext(window=Window(dt.date.today().year, "UTC"), labeler=ProjectLabeler(home),
                             origin=OriginRules(), home=home)
        for cls in adapter_registry.ADAPTERS:
            roots = cls(ctx).roots()
            print(f"adapter {cls.name:16} {'found' if roots else 'not found'}")
        for cls in plugin_registry.PLUGINS:
            ok, reason = cls().available()
            print(f"plugin  {cls.name:16} {'on' if ok else 'off: ' + reason}")
        return 0
    if args.cmd in ("collect", "run"):
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        keep: dict = {}
        data = collect(args, keep)
        mpath = out / "recap-metrics.json"
        mpath.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(str(mpath))
        if not args.no_sessions_file:
            print(str(aggregate.write(out / aggregate.FILE_NAME, keep["rows"], keep["meta"])))
        if args.cmd == "collect":
            return 0
        html = out / f"recap-{args.year}.html"
        render.write(data, html, _load_notes(args.notes), reported_display=args.reported_display)
        print(str(html))
        return 0
    data = json.loads(Path(args.metrics).read_text(encoding="utf-8"))
    if args.cmd == "rechart":
        doc = aggregate.read(Path(args.sessions))
        if (doc["meta"].get("year"), doc["meta"].get("from"), doc["meta"].get("to")) != \
                (data.get("year"), data["window"]["from"], data["window"]["to"]):
            raise SystemExit("rechart: the aggregate file and the numbers file cover different windows")
        charts.apply(data["panels"], doc["sessions"], doc["meta"])
        if args.reported or args.drop_reported:
            entries = reported.load(args.reported)
        else:
            head = data["panels"].get("headline", {})
            entries = [{**{k: e[k] for k in ("source", "tokens", "period", "note", "approx")},
                        "may_include": [o["harness"] for o in e.get("overlap", [])]}
                       for e in (head.get("tokens_reported") or {}).get("entries", [])] or None
        reported.apply(data, entries)
        out = Path(args.out or args.metrics)
        out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(str(out))
        return 0
    render.write(data, Path(args.out), _load_notes(args.notes), reported_display=args.reported_display)
    print(args.out)
    return 0


def _categories(args) -> int:
    started = time.time()
    agg = Path(args.sessions)
    doc = aggregate.read(agg)
    rows, meta = doc["sessions"], doc["meta"]
    if args.step == "digest":
        home = os.path.expanduser(args.home or "~")
        labeler = ProjectLabeler(home)
        first, last = dt.date.fromisoformat(meta["from"]), dt.date.fromisoformat(meta["to"])
        roots = [os.path.join(home, ".claude")]
        for spec in args.source or []:
            name, _, path = spec.partition("=")
            if name != "claude-code" or not path:
                raise SystemExit("--source takes claude-code=DIR")
            roots.append(path)
        native = content.claude_items([r for r in roots if os.path.isdir(r)], labeler, first, last, args.workers)
        archived = []
        if args.archive:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(args.archive_tz) if args.archive_tz else dt.datetime.now().astimezone().tzinfo
            archived = content.archive_items(args.archive, tz, labeler, first, last, args.workers)
        history = content.history_items([r for r in roots if os.path.isdir(r)], labeler, first, last)
        items = content.combine(native, archived, history)
        joined = content.join(rows, items)   # every row competes, so an item joins its own session
        fixed = None
        if args.only_not_read:
            block = meta.get("categories")
            if not block:
                raise SystemExit("--only-not-read: the aggregate file has no categories yet; run digest and apply first")
            still = {r["n"] for r in rows if r.get("category") == block["not_read"]}
            joined = {n: i for n, i in joined.items() if n in still}
            fixed = block["categories"]
        units = content.units_from(rows, items, joined)
        out = content.private_dir(Path(args.out))
        content.write_slices(units, out, args.slices, fixed=fixed)
        turns = sum(r["turns"] for r in rows) or 1
        report = {"items": len(items), "native": len(native), "archive": len(archived), "history": len(history),
                  "resumed": sum(1 for it in native if it.get("resumed")), "joined_sessions": len(joined),
                  "joined_turn_share": round(sum(r["turns"] for r in rows if r["n"] in joined) / turns, 4),
                  "joined_your_prompts": sum(r.get("your_prompts", 0) for r in rows if r["n"] in joined),
                  "units": len(units), "slices": min(args.slices, len(units)), "only_not_read": bool(fixed),
                  "seconds": round(time.time() - started)}
        (out / "digest-report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(report))
        return 0
    folder = Path(args.folder)
    missing = content.unassigned(folder)
    if missing and not args.allow_missing:
        for tag, ids in missing.items():
            (folder / f"slice-{tag}.missing.txt").write_text("\n".join(ids) + "\n", encoding="utf-8")
        print(json.dumps({"unassigned": {tag: len(ids) for tag, ids in missing.items()},
                          "next": "send each slice's agent its slice-NN.missing.txt, or pass --allow-missing"}))
        return 3
    merge = json.loads((folder / "merge.json").read_text(encoding="utf-8"))
    unit_rows = json.loads((folder / "units.json").read_text(encoding="utf-8"))
    unit_cat = content.merge_assignments(folder, merge)
    keep = meta.get("categories") if merge.get("fixed") else None
    if merge.get("fixed") and not keep:
        raise SystemExit("apply: this digest was a second pass, but the aggregate file has no categories")
    block = content.apply_categories(rows, unit_rows, unit_cat, merge["categories"], keep=keep)
    meta["categories"] = block
    aggregate.write(agg, rows, meta)
    print(json.dumps({"categories": len(block["categories"]), "coverage": block["coverage"],
                      "seconds": round(time.time() - started)}))
    if args.metrics:
        data = json.loads(Path(args.metrics).read_text(encoding="utf-8"))
        charts.apply(data["panels"], rows, meta)
        Path(args.metrics).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(args.metrics)
    return 0


def _load_notes(path):
    if not path:
        return None
    notes = json.loads(Path(path).read_text(encoding="utf-8"))
    ok = isinstance(notes, list) and all(
        isinstance(n, dict) and isinstance(n.get("text"), str) and n["text"].strip()
        and isinstance(n.get("title", ""), str)
        and isinstance(n.get("stat", ""), str) and isinstance(n.get("label", ""), str)
        and isinstance(n.get("cites", []), list) and all(isinstance(c, str) for c in n.get("cites", []))
        for n in notes)
    if not ok:
        raise SystemExit("--notes must be a JSON list of {title: str, stat: str, label: str, text: str, cites: [str]} (stat and label optional)")
    return notes


if __name__ == "__main__":
    sys.exit(main())
