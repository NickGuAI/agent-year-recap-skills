# Plugins: work beyond the terminal

Load when adding a plugin or explaining the "Beyond the terminal" card. One
plugin = one module in `scripts/agent_recap/plugins/`, listed in
`plugins/__init__.py`. Choose plugins with `--plugins github,google`
(default all; `--plugins ""` for none).

## Interface

```python
class MyToolPlugin(Plugin):              # plugins/base.py
    name = "mytool"
    label = "My Tool"
    command = "mytool"                   # off when not on PATH

    def available(self): ...             # (False, "why") when not signed in
    def collect(self, window) -> PluginResult:
        res = PluginResult(self.name, self.label)
        out = self.run_json(["mytool", "--json", "count", ...])   # raises RuntimeError(scrubbed)
        res.put("things", "Things made", out["count"], "the exact query that produced it")
        res.status = "ok"                # ok | partial | off | error
        return res
```

Rules: read-only commands only; numbers only (no message text, file names,
addresses or IDs); every number's `how` names its query; errors go through
`scrub()` (addresses and long tokens removed). A plugin whose tool is missing
or signed out is `off` with the reason and the page says so.

## GitHub (`gh`)

All reads are for the signed-in user. The login comes from
`gh api user --jq .login` and stays in memory: it is never written out, and
`how` shows the query with `<you>` in its place.

| Number (key) | Query |
|---|---|
| Commits (`commits`) | One REST call: `gh api -X GET search/commits -f q="author:<you> author-date:<first>..<last>" -f per_page=1`, `total_count`. Default branches of every repository the sign-in can read, private ones included |
| Commits GitHub shows in detail (`commits_default_branches`) | GraphQL `viewer.contributionsCollection(from, to).totalCommitContributions`: the commits the contribution graph itemizes |
| Private contributions, no detail (`private_contributions`) | `contributionsCollection.restrictedContributionsCount`: private-repository work GitHub counts but does not itemize |
| Pull request reviews (`reviews`) | `contributionsCollection.totalPullRequestReviewContributions` |
| Repositories with commits (`repos`) | `contributionsCollection.totalRepositoriesWithContributedCommits` |
| All contributions (`contributions`) | `contributionsCollection.contributionCalendar.totalContributions` (detailed and private together), with a monthly series |
| Pull requests opened (`prs_opened`) | Search count `author:@me type:pr created:<first>..<last>` |
| Pull requests merged (`prs_merged`) | Search count `author:@me type:pr is:merged merged:<first>..<last>` |

Commits come from commit search because the contribution graph itemizes only
part of the work: private-repository commits can land in the undetailed
private count, so the detailed figure can be a small fraction of the
commits search finds. If the login or commit search fails (for example the search rate
limit), `commits` falls back to the detailed count, labelled "Commits GitHub
shows in detail (commit search failed)" and marked as a lower bound; the
status is `partial` and the scrubbed error is in the notes. If commit search
reports `incomplete_results`, `commits` is marked as a lower bound. Use one
search call, never one per month: per-month calls hit the rate limit.

"Pull requests credited" (`totalPullRequestContributions`) is not reported:
it is the detailed subset of pull requests opened, so it repeated
`prs_opened` with a smaller number.

## Google Workspace (`gog`)

Every call carries `--readonly --json --no-input --account <address>`; the
addresses come from `gog auth list` (all accounts) or `--google-account`
(repeatable) and are never written out. Numbers are summed over accounts:

| Number | Query |
|---|---|
| Emails sent | Gmail search `in:sent after:Y/01/01 before:<day after window>` count |
| Unsent drafts now | Gmail search `in:drafts ...` count: drafts still saved today whose date falls in the window, not emails drafted during the year (sent or deleted drafts are gone from it) |
| Docs, Slides, Sheets edited | Drive `files.list` by mimeType, `modifiedTime` after Jan 1, counted where `modifiedByMeTime` is in the window |
| Chat messages sent | Chat search `from:me`; accounts whose sign-in lacks a Chat scope report the API error instead |

Gmail and Drive count everything the user's account did; they cannot tell an
agent's draft from the user's own.
