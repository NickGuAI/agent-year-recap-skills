"""GitHub through the `gh` CLI (read-only API calls).

Numbers:

- commits: the REST commit search total for the signed-in user's login and
  the window's author dates (one call). It reaches private repositories the
  sign-in can read, which GitHub's contribution graph only counts in bulk.
- the contribution graph (GraphQL viewer.contributionsCollection): commits
  GitHub shows in detail, private contributions it counts without detail,
  reviews, repositories with commits, all contributions and a monthly series;
- pull requests opened and merged (search counts).

The login is read with `gh api user` and held in memory only: it is never
written out, and `how` shows the query with `<you>` in its place.
"""

from __future__ import annotations

import datetime as dt
import re
import subprocess
from typing import Optional

from ..core import Window
from .base import Plugin, PluginResult, scrub

_CONTRIB = """
query($from: DateTime!, $to: DateTime!) {
  viewer {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      totalIssueContributions
      totalRepositoriesWithContributedCommits
      restrictedContributionsCount
      contributionCalendar { totalContributions weeks { contributionDays { date contributionCount } } }
    }
  }
}"""

_SEARCH = """
query($q: String!) { search(query: $q, type: ISSUE, first: 1) { issueCount } }"""

_LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


class GitHubPlugin(Plugin):
    name = "github"
    label = "GitHub"
    command = "gh"

    def available(self):
        ok, reason = super().available()
        if not ok:
            return ok, reason
        proc = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True, timeout=30, check=False)
        if proc.returncode != 0:
            return False, "`gh` is not signed in (run `gh auth login`)"
        return True, ""

    def login(self) -> str:
        """The signed-in login, for the commit search only. Never written out."""
        try:
            proc = subprocess.run(["gh", "api", "user", "--jq", ".login"], capture_output=True, text=True,
                                  timeout=30, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(scrub(str(exc)))
        login = (proc.stdout or "").strip()
        if proc.returncode != 0 or not _LOGIN_RE.match(login):
            raise RuntimeError("could not read the signed-in login (`gh api user` failed)")
        return login

    def commit_search(self, window: Window) -> dict:
        """One REST commit search; returns total_count and incomplete_results.

        Errors are raised with the login replaced by `<you>`, then scrubbed.
        """
        login: Optional[str] = None
        try:
            login = self.login()
            q = f"author:{login} author-date:{window.first_day.isoformat()}..{window.last_day.isoformat()}"
            out = self.run_json(["gh", "api", "-X", "GET", "search/commits", "-f", "q=" + q, "-f", "per_page=1"])
            return {"total": int(out["total_count"]), "incomplete": bool(out.get("incomplete_results"))}
        except (RuntimeError, KeyError, TypeError, ValueError) as exc:
            text = str(exc)
            if login:
                text = re.sub(re.escape(login), "<you>", text, flags=re.IGNORECASE)
            raise RuntimeError(scrub(text))

    def collect(self, window: Window) -> PluginResult:
        res = PluginResult(self.name, self.label)
        ok, reason = self.available()
        if not ok:
            res.reason = reason
            return res
        start = dt.datetime.fromtimestamp(window.start_ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        end = dt.datetime.fromtimestamp(window.end_ts - 1, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            data = self.run_json(["gh", "api", "graphql", "-f", "query=" + _CONTRIB, "-f", "from=" + start, "-f", "to=" + end])
            cc = data["data"]["viewer"]["contributionsCollection"]
        except (RuntimeError, KeyError, TypeError) as exc:
            res.status = "error"
            res.reason = scrub(str(exc))
            return res
        first, last = window.first_day.isoformat(), window.last_day.isoformat()
        how = f"GitHub GraphQL viewer.contributionsCollection(from {start}, to {end})"
        detailed = cc["totalCommitContributions"]
        errors = []

        search_q = f"author:<you> author-date:{first}..{last}"
        try:
            found = self.commit_search(window)
            res.put("commits", "Commits", found["total"],
                    f"GitHub REST search/commits total_count for `{search_q}` (<you> is the signed-in login; "
                    "default branches of every repository the sign-in can read, private ones included)")
            if found["incomplete"]:
                res.metrics["commits"]["bound"] = "lower"
                res.notes.append("commit search reported incomplete results; the commit count is a lower bound")
        except RuntimeError as exc:
            errors.append("commit search failed: " + str(exc))
            res.put("commits", "Commits GitHub shows in detail (commit search failed)", detailed,
                    how + ".totalCommitContributions, used because the commit search for "
                    f"`{search_q}` failed; leaves out commits in private repositories counted only as "
                    "private contributions")
            res.metrics["commits"]["bound"] = "lower"

        res.put("commits_default_branches", "Commits GitHub shows in detail", detailed,
                how + ".totalCommitContributions (default-branch commits GitHub itemizes on the "
                "contribution graph; private work it does not itemize is under private contributions)")
        res.put("private_contributions", "Private contributions (no detail)", cc["restrictedContributionsCount"],
                how + ".restrictedContributionsCount (commits, pull requests, issues and reviews in private "
                "repositories that GitHub counts but does not itemize)")
        res.put("reviews", "Pull request reviews", cc["totalPullRequestReviewContributions"],
                how + ".totalPullRequestReviewContributions")
        res.put("repos", "Repositories with commits", cc["totalRepositoriesWithContributedCommits"],
                how + ".totalRepositoriesWithContributedCommits")
        res.put("contributions", "All contributions", cc["contributionCalendar"]["totalContributions"],
                how + ".contributionCalendar.totalContributions (detailed and private contributions together)")
        monthly = [0] * 12
        for week in cc["contributionCalendar"]["weeks"]:
            for day in week["contributionDays"]:
                d = dt.date.fromisoformat(day["date"])
                if d.year == window.year:
                    monthly[d.month - 1] += day["contributionCount"]
        res.monthly["contributions"] = monthly

        searches = {
            "prs_opened": ("Pull requests opened", f"author:@me type:pr created:{first}..{last}"),
            "prs_merged": ("Pull requests merged", f"author:@me type:pr is:merged merged:{first}..{last}"),
        }
        for key, (label, query) in searches.items():
            try:
                out = self.run_json(["gh", "api", "graphql", "-f", "query=" + _SEARCH, "-f", "q=" + query])
                res.put(key, label, out["data"]["search"]["issueCount"], f"GitHub search issueCount for `{query}`")
            except (RuntimeError, KeyError, TypeError) as exc:
                errors.append("search failed: " + scrub(str(exc)))
        res.status = "partial" if errors else "ok"
        res.notes.extend(errors)
        return res
