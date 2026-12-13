"""Measure a prompt without keeping it.

`measure()` returns counts only; callers pass the text in and drop it. The
word lists are deliberately small and documented in references/metrics.md so
users can read exactly what counts as a thank-you, a course correction or an
apology. English and Chinese are covered; add a language by extending the
lists below and the test fixtures.
"""

from __future__ import annotations

import hashlib
import re
from typing import Optional, Tuple

from .core import Prompt, opaque

# Text that is not a prompt a person or agent typed: harness notifications,
# slash-command echoes, interrupted markers, hook output, compaction summaries.
_WRAPPER_RE = re.compile(
    r"^\s*(?:"
    r"<(?:task-notification|command-name|command-message|command-args|local-command-stdout|"
    r"local-command-stderr|local-command-caveat|system-reminder|user-prompt-submit-hook|"
    r"bash-input|bash-stdout|bash-stderr|environment_context|user_instructions|turn_aborted|"
    r"subagent_notification|permissions instructions|INSTRUCTIONS)\b"
    r"|Caveat: The messages below were generated"
    r"|\[Request interrupted by user"
    r"|This session is being continued from a previous conversation"
    r"|# AGENTS\.md instructions for"
    r"|<user_shell_command>"
    r"|Base directory for this skill:"
    r")",
    re.IGNORECASE,
)
# Image attachments that exporters write as their own user message.
_IMAGE_ONLY_RE = re.compile(r"^(?:\s*\[Image[^\]]*\]\s*)+$", re.IGNORECASE)
# Scheduler pings that open with a tag.
_SCHEDULER_TAG_RE = re.compile(r"^\s*\[(?:heartbeat|automation|scheduled|cron)\b", re.IGNORECASE)
PASTE_CHARS = 20000  # longer prompts are pasted documents, not typing
TYPED_MAX_WORDS = 300  # with no source in the log, a longer prompt is taken as pasted or relayed, not typed
REPEAT_OPENING = 3      # an opening seen this often in one session is a scheduled or cron prompt
# A comment watcher's delivery of a page comment ("From the comment watcher", "<Name> wrote on your project page").
_WATCHER_RE = re.compile(r"^\s*(?:\*\*)?\s*From the comment watcher\b|wrote on (?:your|the) (?:project |hub )?page|"
                         r"wrote on a hub page|new comment on", re.IGNORECASE)
# A worker's notice to its parent: "Ready for ...", "Blocked:", "<ID> ready ...", or a short note with an Evidence line.
_NOTICE_RE = re.compile(r"^\s*(?:\*\*)?\s*(?:Ready for\b|Blocked[:.])", re.IGNORECASE)
_ID_NOTICE_RE = re.compile(r"^\s*(?:\*\*)?\s*[A-Z][A-Za-z]{0,10}\d{1,3}[a-z]?\b[^\n]{0,60}?\b"
                           r"(?:ready|blocked|progress|done|finished|accepted)\b", re.IGNORECASE)
_EVIDENCE_RE = re.compile(r"(?m)^\s*Evidence\s*:")
_TAG_RE = re.compile(r"^\s*\[(?:follow-?up|reminder|schedule)\b", re.IGNORECASE)


def delivered(text: str) -> Optional[str]:
    """Why a person-looking prompt was not typed by the person, from its text
    alone: "watcher" (a comment watcher's delivery), "notice" (a worker's
    notice to its parent), "scheduled" (a follow-up or reminder tag), else None."""
    text = text or ""
    if _WATCHER_RE.search(text[:600]):
        return "watcher"
    if _NOTICE_RE.match(text) or _ID_NOTICE_RE.match(text) or (_EVIDENCE_RE.search(text) and word_count(text) <= 120):
        return "notice"
    if _TAG_RE.match(text):
        return "scheduled"
    return None


def opening_key(text: str) -> Optional[str]:
    """One-way key of a prompt's opening (first 160 characters, digits and
    spacing ignored); None when shorter than 40 characters."""
    head = re.sub(r"\s+", " ", re.sub(r"\d", "", (text or "")[:160])).strip().lower()
    return hashlib.sha256(head.encode("utf-8", "replace")).hexdigest()[:12] if len(head) >= 40 else None

# A relay header: a message another agent sent into this session, written as
# "From <Name>:" or "**From <Name> (role):**". Override with --agent-header.
DEFAULT_AGENT_HEADER = r"^\s*(?:\*\*|__)?\s*From\s+[A-Z][\w.' -]{0,40}(?:\([^)\n]{0,60}\))?\s*:?\s*(?:\*\*|__)?\s*:?"

_THANKS = re.compile(
    r"\b(?:thank(?:s| you)?|thx|ty|appreciate(?:d| it)?|great (?:job|work)|nice (?:job|work)|well done|"
    r"good job|awesome|perfect|love it|brilliant)\b|谢谢|感谢|多谢|辛苦了|太棒了|很好|干得好",
    re.IGNORECASE,
)
_CORRECTIONS = re.compile(
    r"\b(?:that'?s (?:wrong|not (?:right|what))|not what I (?:asked|meant|want)|you (?:missed|forgot|ignored)|"
    r"(?:don'?t|do not|stop|never) do (?:that|this)|undo|revert (?:that|this|it)|try again|wrong|"
    r"instead,|no,|nope|actually,|I said)\b|不对|不是这样|错了|别这样|不要这样|重新来|我说的是",
    re.IGNORECASE,
)
_APOLOGIES = re.compile(
    r"\b(?:sorry|apologi[sz]e|my bad|my mistake|excuse me|pardon)\b|抱歉|对不起|不好意思",
    re.IGNORECASE,
)
_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯]")
_WORD = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)?")


def is_wrapper(text: str) -> bool:
    text = text or ""
    return bool(_WRAPPER_RE.match(text) or _IMAGE_ONLY_RE.match(text))


def chain_key(previous, harness: str, role: str, ts: float, text: str) -> int:
    """Key of a message *and everything before it* in its file. A resumed or
    forked copy of a session repeats the earlier messages in order, so its keys
    match the original's; the same text sent elsewhere, or twice in one file,
    has a different history and a different key. Internal only."""
    return hash((previous, harness, role, int(ts // 60), len(text), text[:2000]))


def word_count(text: str) -> int:
    """Latin words plus one word per CJK character (a reading-length proxy)."""
    return len(_WORD.findall(text)) + len(_CJK.findall(text))


_DIGITS = re.compile(r"\d+")
_SPACE = re.compile(r"\s+")


MIN_SIGNATURE_CHARS = 40  # "continue" or "hi" repeated is a person, not a scheduler


def signature(text: str) -> Optional[str]:
    """One-way hash of the opening, digits and spacing ignored (dates vary).
    Short openings get no signature, so they never count as scheduled."""
    norm = _SPACE.sub(" ", _DIGITS.sub("0", text.strip()[:4000].lower()))[:600]
    if len(norm) < MIN_SIGNATURE_CHARS:
        return None
    return opaque("prompt", norm)


def measure(ts: float, text: str, origin: str = "human") -> Prompt:
    if len(text) > PASTE_CHARS:
        # A pasted document: still a prompt, but its length and words are not
        # typing and its words are not the user's manners.
        return Prompt(ts=ts, origin=origin, measured=False, chars=len(text), sig=signature(text), pasted=True)
    return Prompt(
        ts=ts,
        origin=origin,
        measured=True,
        chars=len(text),
        words=word_count(text),
        thanks=len(_THANKS.findall(text)),
        corrections=len(_CORRECTIONS.findall(text)),
        apologies=len(_APOLOGIES.findall(text)),
        sig=signature(text),
        source=delivered(text) or "",
        opening=opening_key(text),
    )


class OriginRules:
    """Decide who wrote a prompt: a person, or an agent relaying a brief."""

    def __init__(self, agent_header: Optional[str] = None):
        self.header = re.compile(agent_header or DEFAULT_AGENT_HEADER)

    def classify(self, text: str, session_is_subagent: bool = False) -> Optional[str]:
        """Return None for non-prompts, else human | agent."""
        if not text or not text.strip() or is_wrapper(text):
            return None
        if session_is_subagent:
            return "agent"
        if self.header.match(text):
            return "agent"
        if _SCHEDULER_TAG_RE.match(text):
            return "automation"
        return "human"


def prompt_from_text(
    rules: OriginRules, ts: float, text: str, session_is_subagent: bool = False
) -> Tuple[Optional[Prompt], Optional[str]]:
    origin = rules.classify(text, session_is_subagent)
    if origin is None:
        return None, None
    return measure(ts, text, origin), origin
