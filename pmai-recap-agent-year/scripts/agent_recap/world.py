"""Place the user's yearly token total against public leaderboards.

Read-only, unauthenticated GETs of public pages; nothing about the user is
sent anywhere (the user's total stays local and is compared here).

- tokscale.ai: the robots-allowed /leaderboard HTML pages (its /api/ path is
  disallowed by robots.txt) embed 50 ranked rows per page. A binary search
  over pages finds the user's rank in a handful of requests, one per second.
- opencode.ai/data: publishes per-model traffic, not per-user totals, so only
  a rough "tokens per model-user per week" mean is available.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Dict, Optional

UA = "agent-year-recap/1.0 (local read-only comparison)"
TOKSCALE = "https://tokscale.ai/leaderboard"
OPENCODE = "https://opencode.ai/data/index.json"


def _get(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def tokscale_page(frm: str, to: str, page: int, get: Callable[[str], str] = _get) -> dict:
    query = urllib.parse.urlencode({"period": "custom", "from": frm, "to": to, "page": page})
    html = get(f"{TOKSCALE}?{query}")
    pushes = re.findall(r"self\.__next_f\.push\((\[.*?\])\)</script>", html, re.S)
    flight = ""
    for raw in pushes:
        try:
            arr = json.loads(raw)
        except ValueError:
            continue
        if len(arr) > 1 and isinstance(arr[1], str):
            flight += arr[1]
    start = flight.find('{"initialData":')
    if start < 0:
        raise ValueError("leaderboard data not found in the page (layout changed?)")
    obj, _ = json.JSONDecoder().raw_decode(flight, start)
    data = obj["initialData"]
    if data.get("period") != "custom":
        raise ValueError("the site ignored the custom date window")
    return data


def place_on_tokscale(total: int, frm: str, to: str, get: Callable[[str], str] = _get,
                      delay: float = 1.0) -> Dict[str, object]:
    first = tokscale_page(frm, to, 1, get)
    pag = first["pagination"]
    users = int(pag.get("totalUsers") or 0)
    pages = int(pag.get("totalPages") or 1)
    top = int(first["users"][0]["totalTokens"]) if first.get("users") else None
    fetched = {1: first}
    lo, hi = 1, pages
    reads = 1
    # Find the first page whose last row is at or below the user's total.
    while lo < hi:
        mid = (lo + hi) // 2
        if mid not in fetched:
            time.sleep(delay)
            fetched[mid] = tokscale_page(frm, to, mid, get)
            reads += 1
        rows = fetched[mid]["users"]
        if rows and int(rows[-1]["totalTokens"]) > total:
            lo = mid + 1
        else:
            hi = mid
    if lo not in fetched:
        time.sleep(delay)
        fetched[lo] = tokscale_page(frm, to, lo, get)
        reads += 1
    rows = fetched[lo]["users"]
    limit = int(fetched[lo]["pagination"].get("limit") or len(rows) or 50)
    above_on_page = sum(1 for r in rows if int(r["totalTokens"]) > total)
    rank = (lo - 1) * limit + above_on_page + 1
    below = max(0, users - (rank - 1))
    return {
        "status": "ok",
        "site": "tokscale.ai",
        "window": f"{frm} to {to}",
        "read_at": _now(),
        "participants": users,
        "rank": rank,
        "of": users + 1,
        "beats_percent": round(100.0 * below / users, 1) if users else None,
        "top_total": top,
        "site_total": int(first.get("stats", {}).get("totalTokens") or 0),
        "pages_read": reads,
        "how": "binary search over the public leaderboard pages (50 ranked rows each); rank = 1 + listed users above your total",
        "caveat": "Only people who chose to submit are listed, so the board skews toward heavy users; its totals include cache reads and writes, as yours do.",
    }


def opencode_context(weekly_mean: Optional[float], get: Callable[[str], str] = _get) -> Dict[str, object]:
    data = json.loads(get(OPENCODE))
    weeks = []
    for w, u in zip(data.get("weeklyTokens") or [], data.get("weeklyUniqueUsers") or []):
        tokens, users = w.get("total"), u.get("total")
        if tokens and users:
            weeks.append(tokens / users)
    weeks = weeks[:-1] if len(weeks) > 1 else weeks  # drop the partial current week
    weeks.sort()
    median = weeks[len(weeks) // 2] if weeks else None
    out = {
        "status": "ok",
        "site": "opencode.ai/data",
        "read_at": _now(),
        "updated_at": data.get("updatedAt"),
        "coverage_from": (data.get("weeklyTokens") or [{}])[0].get("date"),
        "per_user_ranking": False,
        "model_user_week_median": round(median) if median else None,
        "how": "median over full weeks of weeklyTokens.total / weeklyUniqueUsers.total (a model-user, not a person)",
        "caveat": "OpenCode publishes traffic per model, not per person, and only since late July; this is a rough scale, not a rank.",
    }
    if weekly_mean and median:
        out["your_average_week"] = round(weekly_mean)
        out["ratio"] = round(weekly_mean / median, 1)
    return out


def compare(total: int, frm: str, to: str, weekly_mean: Optional[float], enabled: bool) -> Dict[str, object]:
    if not enabled:
        reason = "not checked: run with --world to read the public leaderboards"
        return {"tokscale": {"status": "off", "reason": reason}, "opencode": {"status": "off", "reason": reason}}
    result = {}
    try:
        result["tokscale"] = place_on_tokscale(total, frm, to)
    except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError) as exc:
        result["tokscale"] = {"status": "error", "site": "tokscale.ai", "read_at": _now(),
                              "reason": f"could not read the leaderboard: {type(exc).__name__}: {str(exc)[:160]}"}
    try:
        result["opencode"] = opencode_context(weekly_mean)
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        result["opencode"] = {"status": "error", "site": "opencode.ai/data", "read_at": _now(),
                              "reason": f"could not read the data page: {type(exc).__name__}: {str(exc)[:160]}"}
    return result
