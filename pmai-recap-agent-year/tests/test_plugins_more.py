"""Plugin tests with every tool call mocked: no network, no real `gh` or `gog`."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from agent_recap.core import Window  # noqa: E402
from agent_recap.plugins.base import Plugin  # noqa: E402
from agent_recap.plugins.github import GitHubPlugin  # noqa: E402
from agent_recap.plugins.google import GooglePlugin  # noqa: E402

LOGIN = "Zebra-Fixture-77"
ADDRESS = "someone@example.org"


def contributions():
    weeks = [{"contributionDays": [{"date": "2025-12-31", "contributionCount": 50},
                                   {"date": "2026-01-02", "contributionCount": 4},
                                   {"date": "2026-03-10", "contributionCount": 6}]}]
    return {"data": {"viewer": {"contributionsCollection": {
        "totalCommitContributions": 312,
        "totalPullRequestContributions": 88,
        "totalPullRequestReviewContributions": 9,
        "totalIssueContributions": 41,
        "totalRepositoriesWithContributedCommits": 6,
        "restrictedContributionsCount": 2500,
        "contributionCalendar": {"totalContributions": 3200, "weeks": weeks},
    }}}}


def fake_subprocess(login_ok=True):
    """Stands in for subprocess.run: `gh auth status` and `gh api user` only."""
    def run(args, **kwargs):
        args = list(args)
        if args[:3] == ["gh", "auth", "status"]:
            return subprocess.CompletedProcess(args, 0, "", "")
        if args[:3] == ["gh", "api", "user"]:
            if not login_ok:
                return subprocess.CompletedProcess(args, 1, "", f"HTTP 401 for {LOGIN}")
            return subprocess.CompletedProcess(args, 0, LOGIN + "\n", "")
        raise AssertionError(f"unexpected subprocess call: {args[:3]}")
    return run


class GitHubCommits(unittest.TestCase):
    window = Window(2026, "America/New_York", "2026-12-11")

    def collect(self, commit_search, login_ok=True):
        calls = []

        def run_json(_self, args, timeout=120):
            args = list(args)
            calls.append(args)
            if "search/commits" in args:
                return commit_search(args)
            text = " ".join(args)
            if "contributionsCollection" in text:
                return contributions()
            if "is:merged" in text:
                return {"data": {"search": {"issueCount": 140}}}
            if "type:pr" in text:
                return {"data": {"search": {"issueCount": 150}}}
            raise AssertionError("unexpected run_json call")

        with mock.patch("agent_recap.plugins.base.shutil.which", return_value="/usr/bin/gh"), \
                mock.patch("subprocess.run", side_effect=fake_subprocess(login_ok)), \
                mock.patch.object(Plugin, "run_json", autospec=True, side_effect=run_json):
            res = GitHubPlugin().collect(self.window)
        return res, calls

    def assert_no_login(self, res):
        text = json.dumps(res.to_json()).lower()
        self.assertNotIn(LOGIN.lower(), text)

    def test_commits_from_commit_search(self):
        res, calls = self.collect(lambda args: {"total_count": 1234, "incomplete_results": False})
        m = res.metrics
        self.assertEqual(res.status, "ok")
        self.assertEqual(m["commits"]["value"], 1234)
        self.assertEqual(m["commits"]["label"], "Commits")
        self.assertIn("search/commits", m["commits"]["how"])
        self.assertIn("author:<you> author-date:2026-01-01..2026-12-11", m["commits"]["how"])
        self.assertNotIn("bound", m["commits"])
        self.assertEqual(m["commits_default_branches"]["value"], 312)
        self.assertEqual(m["commits_default_branches"]["label"], "Commits GitHub shows in detail")
        self.assertEqual(m["private_contributions"]["value"], 2500)
        self.assertEqual(m["private_contributions"]["label"], "Private contributions (no detail)")
        self.assertNotIn("prs_credited", m)
        for key, value in (("prs_opened", 150), ("prs_merged", 140), ("reviews", 9), ("repos", 6),
                           ("contributions", 3200)):
            self.assertEqual(m[key]["value"], value, key)
        self.assertEqual(res.monthly["contributions"][:3], [4, 0, 6])   # 2025 day left out
        searches = [c for c in calls if "search/commits" in c]
        self.assertEqual(len(searches), 1)                               # one call, no per-month loop
        args = searches[0]
        self.assertEqual(args[:5], ["gh", "api", "-X", "GET", "search/commits"])
        self.assertIn(f"q=author:{LOGIN} author-date:2026-01-01..2026-12-11", args)
        self.assertIn("per_page=1", args)
        self.assert_no_login(res)

    def test_incomplete_search_is_a_lower_bound(self):
        res, _ = self.collect(lambda args: {"total_count": 1000, "incomplete_results": True})
        self.assertEqual(res.metrics["commits"]["value"], 1000)
        self.assertEqual(res.metrics["commits"]["bound"], "lower")
        self.assertEqual(res.status, "ok")
        self.assert_no_login(res)

    def test_rate_limited_search_falls_back(self):
        def limited(args):
            raise RuntimeError(f"HTTP 403: API rate limit exceeded (q=author:{LOGIN.lower()} author-date:...)")
        res, calls = self.collect(limited)
        m = res.metrics
        self.assertEqual(res.status, "partial")
        self.assertEqual(m["commits"]["value"], 312)
        self.assertEqual(m["commits"]["label"], "Commits GitHub shows in detail (commit search failed)")
        self.assertEqual(m["commits"]["bound"], "lower")
        self.assertIn("author:<you>", m["commits"]["how"])
        self.assertEqual(m["commits_default_branches"]["value"], 312)
        self.assertEqual(m["private_contributions"]["value"], 2500)
        self.assertTrue(any(n.startswith("commit search failed:") and "rate limit" in n for n in res.notes))
        self.assertTrue(any("<you>" in n for n in res.notes))
        self.assertEqual(len([c for c in calls if "search/commits" in c]), 1)   # no retry loop
        self.assert_no_login(res)

    def test_login_failure_falls_back(self):
        res, calls = self.collect(lambda args: self.fail("search must not run without a login"), login_ok=False)
        self.assertEqual(res.status, "partial")
        self.assertEqual(res.metrics["commits"]["value"], 312)
        self.assertIn("commit search failed", " ".join(res.notes))
        self.assertFalse([c for c in calls if "search/commits" in c])
        self.assert_no_login(res)


class GoogleDrafts(unittest.TestCase):
    def test_drafts_label(self):
        def run_json(_self, args, timeout=120):
            args = list(args)
            if "gmail" in args:
                return {"totalMatches": 99 if "in:drafts" in " ".join(args) else 500}
            if "drive" in args:
                return {"files": []}
            if "chat" in args:
                return {"messages": []}
            raise AssertionError("unexpected run_json call")

        with mock.patch("agent_recap.plugins.base.shutil.which", return_value="/usr/bin/gog"), \
                mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")), \
                mock.patch.object(Plugin, "run_json", autospec=True, side_effect=run_json):
            res = GooglePlugin({"accounts": [ADDRESS]}).collect(Window(2026, "America/New_York", "2026-12-11"))
        drafts = res.metrics["drafts"]
        self.assertEqual(drafts["label"], "Unsent drafts now")
        self.assertEqual(drafts["value"], 99)
        self.assertIn("still saved today", drafts["how"])
        self.assertIn("not emails drafted during the year", drafts["how"])
        self.assertEqual(res.metrics["emails_sent"]["value"], 500)
        self.assertNotIn(ADDRESS, json.dumps(res.to_json()))


if __name__ == "__main__":
    unittest.main()
