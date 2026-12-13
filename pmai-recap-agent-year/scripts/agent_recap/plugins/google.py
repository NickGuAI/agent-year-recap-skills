"""Google Workspace through the `gog` CLI, read-only (--readonly on every call).

Numbers, summed over the chosen accounts (all accounts `gog auth list` holds
by default; pass --google-account to narrow):

- emails sent in the window, and unsent drafts still saved now whose date
  falls in the window (Gmail search counts; not emails drafted in the year);
- Google Docs, Slides and Sheets the user modified in the window
  (Drive files.list, counted by modifiedByMeTime);
- Google Chat messages the user sent (Chat search for "from:me"); accounts
  whose sign-in lacks a Chat scope report that instead of a number.

Addresses are used only to call gog and are never written out.
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
from typing import List, Optional

from ..core import Window, parse_ts
from .base import Plugin, PluginResult, scrub

_MIME = {
    "docs": ("Docs edited", "application/vnd.google-apps.document"),
    "slides": ("Slides edited", "application/vnd.google-apps.presentation"),
    "sheets": ("Sheets edited", "application/vnd.google-apps.spreadsheet"),
}


class GooglePlugin(Plugin):
    name = "google"
    label = "Google Workspace"
    command = "gog"

    def accounts(self) -> List[str]:
        chosen = [a for a in self.options.get("accounts") or [] if a]
        if chosen:
            return chosen
        try:
            out = subprocess.run(["gog", "auth", "list", "--json", "--no-input"], capture_output=True,
                                 text=True, timeout=30, check=False)
            data = json.loads(out.stdout or "{}")
        except (OSError, subprocess.SubprocessError, ValueError):
            return []
        items = data.get("accounts") if isinstance(data, dict) else data
        return [i.get("email") for i in items or [] if isinstance(i, dict) and i.get("email")]

    def _gog(self, account: str, args: List[str], timeout: int = 120):
        return self.run_json(["gog", "--readonly", "--json", "--no-input", "--account", account] + args, timeout)

    def collect(self, window: Window) -> PluginResult:
        res = PluginResult(self.name, self.label)
        ok, reason = self.available()
        if not ok:
            res.reason = reason
            return res
        accounts = self.accounts()
        if not accounts:
            res.reason = "`gog` has no signed-in Google account"
            return res
        after = window.first_day.strftime("%Y/%m/%d")
        before = (window.last_day + dt.timedelta(days=1)).strftime("%Y/%m/%d")
        totals = {"sent": 0, "drafts": 0, "docs": 0, "slides": 0, "sheets": 0, "chat": 0}
        lower_bound = set()
        errors: dict = {}
        chat_ok = 0
        for account in accounts:
            for key, query in (("sent", f"in:sent after:{after} before:{before}"),
                               ("drafts", f"in:drafts after:{after} before:{before}")):
                try:
                    out = self._gog(account, ["gmail", "search", query, "--count", "--ids-only", "--max", "1"])
                    if "totalMatches" in out:
                        totals[key] += int(out["totalMatches"])
                    else:
                        totals[key] += int(out.get("totalMatchesAtLeast") or 0)
                        lower_bound.add(key)
                except (RuntimeError, ValueError, TypeError) as exc:
                    errors.setdefault(key, scrub(str(exc)))
            for key, (_label, mime) in _MIME.items():
                try:
                    totals[key] += self._drive_count(account, mime, window)
                except (RuntimeError, ValueError, TypeError) as exc:
                    errors.setdefault(key, scrub(str(exc)))
            try:
                totals["chat"] += self._chat_count(account, window)
                chat_ok += 1
            except (RuntimeError, ValueError, TypeError) as exc:
                errors.setdefault("chat", scrub(str(exc)))
        n = len(accounts)
        acct = f"summed over {n} Google account{'s' if n != 1 else ''}"
        res.put("emails_sent", "Emails sent", totals["sent"] if "sent" not in errors else None,
                f"Gmail search `in:sent after:{after} before:{before}` count, {acct}")
        res.put("drafts", "Unsent drafts now", totals["drafts"] if "drafts" not in errors else None,
                f"Gmail search `in:drafts after:{after} before:{before}` count, {acct}: drafts still saved "
                "today whose date falls in the window, not emails drafted during the year (a draft that "
                "was sent or deleted is not counted)")
        for key, (label, mime) in _MIME.items():
            res.put(key, label, totals[key] if key not in errors else None,
                    f"Drive files.list mimeType={mime}, counted where modifiedByMeTime falls in the window, {acct}")
        res.put("chat", "Chat messages sent", totals["chat"] if chat_ok else None,
                f"Google Chat search `from:me` in the window, {chat_ok} of {n} accounts readable")
        if lower_bound:
            res.notes.append("Gmail gave a lower bound for: " + ", ".join(sorted(lower_bound)))
            for key, metric in (("sent", "emails_sent"), ("drafts", "drafts")):
                if key in lower_bound and res.metrics[metric]["value"] is not None:
                    res.metrics[metric]["bound"] = "lower"
        for key, err in errors.items():
            res.notes.append(f"{key}: {err}")
        res.status = "partial" if errors else "ok"
        return res

    def _drive_count(self, account: str, mime: str, window: Window) -> int:
        start = dt.datetime.fromtimestamp(window.start_ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        q = f"mimeType='{mime}' and modifiedTime > '{start}' and trashed = false"
        count, token = 0, None
        for _ in range(200):
            params = {"q": q, "fields": "nextPageToken,files(modifiedByMeTime)", "pageSize": 1000,
                      "includeItemsFromAllDrives": True, "supportsAllDrives": True}
            if token:
                params["pageToken"] = token
            out = self._gog(account, ["api", "call", "drive", "v3", "drive.files.list", "--params", json.dumps(params)])
            for f in out.get("files") or []:
                if window.contains(parse_ts(f.get("modifiedByMeTime"))):
                    count += 1
            token = out.get("nextPageToken")
            if not token:
                break
        return count

    def _chat_count(self, account: str, window: Window) -> int:
        out = self._gog(account, ["chat", "messages", "search", "from:me", "--all", "--max", "100"], timeout=300)
        items: Optional[list] = None
        if isinstance(out, dict):
            for key in ("messages", "results", "items"):
                if isinstance(out.get(key), list):
                    items = out[key]
                    break
        elif isinstance(out, list):
            items = out
        if items is None:
            raise RuntimeError("unexpected Chat search output")
        return sum(1 for m in items if isinstance(m, dict) and window.contains(parse_ts(m.get("createTime"))))
