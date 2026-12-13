---
name: pmai-scan-privacy
description: >
  Use when files about to be shared (a page, a numbers file, a gzipped
  aggregate) must hold no absolute paths, home shorthand, email addresses,
  UUIDs or long hex IDs, secret-shaped tokens, private keys, or any private
  string the caller lists. One operation, one tool; read only. Not for
  redacting, for scanning a repository's history, or for secret rotation.
CAD: 0
uses: []
user-invocable: true
argument-hint: "FILE [FILE ...] [--forbid-file strings.txt] [--allow REGEX ...]"
---

# Scan for private data

## Goal

Say, for each file, `clean` or how many things it holds that must not be
shared, without printing them.

## Run

```bash
SKILL=~/.claude/skills/pmai-scan-privacy
python3 $SKILL/scripts/privacy_scan.py FILE [FILE ...] [--forbid-file strings.txt] [--allow REGEX ...]
```

Python 3.9, no other dependency. Exit 0 when every file is clean, 1 when
anything is found.

- `--forbid-file`: one private string per line (the user's home folder,
  account emails, names they asked to keep out). Matched without case. The
  list itself is never printed.
- `--allow REGEX`: a finding the caller expects (for example a public
  contact address on the page); repeatable.
- A `.gz` file is decompressed before the scan.
- Embedded `data:font/woff2;base64,...` fonts are skipped.

Each finding prints as `file: rule: excerpt`, where the excerpt is the first
4 characters and the length (`/hom…17 chars`), never the whole match; at most
50 per file, then `file: N finding(s)` or `file: clean`.

## Rules

| Rule | Matches |
|------|---------|
| absolute path | `/home/`, `/Users/`, `/root/`, `/mnt/`, `/var/`, `/tmp/`, `/private/`, `C:\\Users\\` followed by a name |
| home shorthand | `~/name` |
| email address | `name@domain.tld` |
| uuid | 8-4-4-4-12 hex |
| long hex id | 16 or more lowercase hex characters |
| secret-shaped token | `sk-`, `ghp_`, `gho_`, `github_pat_`, `AKIA`, `xox?-`, `AIza`, `ya29.` prefixes |
| private key | `-----BEGIN ... PRIVATE KEY-----` |
| private string | any line of `--forbid-file` |

## Limits

- Patterns, not meaning: a person's name or a place is found only when it is
  in the forbid list.
- Text inside images or other binary files is not read.
- Relative paths and Windows paths outside `Users` are not flagged.

## Acceptance criteria

1. A file with none of the above prints `clean` and the script exits 0.
2. A file with an email, a home path or a listed private string exits 1 and
   prints each rule with a masked excerpt that does not contain the match.
3. Tests: `python3 -m unittest discover -s tests -p 'test_*.py'` passes.
