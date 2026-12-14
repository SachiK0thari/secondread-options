"""Third-party text made inert before anyone sees it (W18).

Post excerpts, filing snippets and headlines reach the report Markdown, the report JSON, the
Trends tab and three API routes. ``sanitise_excerpt`` runs once, where ``EvidenceItem`` and
``BottleneckEvidence`` are validated, so every consumer gets the same clean text; the render
helpers below quote it under a fixed caption.

The stored text is plain, not backslash-escaped: markup is removed rather than escaped, so the
JSON stays readable and a verbatim quote of the excerpt still matches it. ``markdown_inert``
escapes whatever punctuation is left at the moment the text goes into Markdown.

This module imports nothing from the app so ``core/models.py`` can use it; ``core/compliance.py``
takes its handle and e-mail patterns from here, so the PII check and the scrubber agree.
"""

from __future__ import annotations

import re

EXCERPT_MAX = 200  # the models' ``excerpt`` field limit
POST_CAPTION = "Unverified public post. Not the app's view."
THIRD_PARTY_CAPTION = "Unverified third-party text. Not the app's view."
SYNTHETIC_LABEL = "Synthetic sample"
# ``.invalid`` is reserved (RFC 2606) and never resolves: a synthetic item must not link to a
# real site, least of all to a missing SEC page that would read as a filing.
SYNTHETIC_URL = "https://synthetic-sample.invalid/"

HANDLE = re.compile(r"(?<![\w/.])@[A-Za-z0-9_]{2,}|\b[ur]/[A-Za-z0-9_\-]{2,}")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# W17 step 7: a profile link names a person as surely as a handle does
PROFILE_URL = re.compile(
    r"(?<![\w.])(?:https?://)?(?:(?:www|old|new|m|mobile)\.)?"
    r"(?:reddit\.com/(?:u|user)/[\w\-]+|(?:twitter|x)\.com/@?[A-Za-z0-9_]{1,15}"
    r"|instagram\.com/[\w.]+|tiktok\.com/@[\w.]+|facebook\.com/[\w.]+|linkedin\.com/in/[\w\-]+"
    r"|threads\.net/@[\w.]+)",
    re.IGNORECASE,
)
_AT = r"(?:\s*[\[({]\s*at\s*[\])}]\s*|\s+at\s+)"
_DOT = r"(?:\s*[\[({]\s*dot\s*[\])}]\s*|\s+dot\s+)"
# "jane at gmail dot com", "jane(at)gmail(dot)com"; "the dot com bubble" is not an address
OBFUSCATED_EMAIL = re.compile(
    rf"\b[A-Za-z0-9._%+-]+{_AT}(?!(?:the|a|an|this|that|its|their|his|her|our|your)\b)"
    rf"[A-Za-z0-9-]+(?:{_DOT}[A-Za-z0-9-]+)*?{_DOT}(?:com|net|org|io|edu|gov|co|us|uk|me|info|biz)\b",
    re.IGNORECASE,
)
# North American phone numbers (3-3-4 digits) and social-security numbers (3-2-4 with dashes);
# dates (2026-12-18) and candidate ids do not have these shapes
PHONE = re.compile(
    r"(?<![\w$.,/-])(?:\+?1[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?![\w-])"
)
SSN = re.compile(r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])")

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏ -‮⁠﻿]")
_HTML_TAG = re.compile(r"</?[A-Za-z!][^<>]{0,400}>")
_MD_IMAGE = re.compile(r"!\[([^\]]{0,200})\]\([^)]{0,500}\)")
_MD_LINK = re.compile(r"\[([^\]]{0,200})\]\([^)]{0,500}\)")
_URL = re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE)
# Markdown punctuation that does something anywhere in a line: emphasis, code, strike-through,
# table cells, link brackets. Underscores inside a word do nothing, so only runs are removed.
_MD_INLINE = re.compile(r"[`*~|\[\]]+|_{2,}|(?<!\w)_|_(?!\w)")
# Block markers that only act at the start of a line (heading, quote, list, rule).
_MD_LEAD = re.compile(r"^(?:[#>+\-=]+\s*|\d{1,9}[.)]\s+)+")
_SPACES = re.compile(r"\s+")


def sanitise_excerpt(text: str, max_chars: int = EXCERPT_MAX) -> str:
    """``text`` as one inert line of at most ``max_chars`` characters: HTML and control
    characters removed, Markdown images dropped, links reduced to their text, profile links, bare
    URLs, e-mail addresses (plain or spelled out), phone and social-security numbers and handles
    replaced by a placeholder (W17 step 7), Markdown punctuation removed, whitespace
    collapsed (no block structure survives), then cut with an ellipsis. Idempotent."""
    s = _CONTROL.sub(" ", text)
    s = _HTML_TAG.sub(" ", s).replace("<", " ").replace(">", " ")
    s = _MD_IMAGE.sub(" (image) ", s)
    s = _MD_LINK.sub(r"\1", s)
    s = PROFILE_URL.sub("(user)", s)
    s = _URL.sub("(link)", s)
    s = EMAIL.sub("(email)", s)
    s = OBFUSCATED_EMAIL.sub("(email)", s)
    s = SSN.sub("(id)", s)
    s = PHONE.sub("(phone)", s)
    s = HANDLE.sub("(user)", s)
    s = _MD_INLINE.sub("", s)
    s = _SPACES.sub(" ", s).strip()
    s = _MD_LEAD.sub("", s).strip()
    if len(s) > max_chars:
        s = s[: max_chars - 1].rstrip() + "…"
    return s


_MD_SPECIAL = re.compile(r"([\\`*_\[\]#|~<>$])")


def markdown_inert(text: str) -> str:
    """Backslash-escape the Markdown-active characters, ``$`` included (Streamlit renders
    ``$…$`` as LaTeX), so text shows as typed in any Markdown renderer. Sentence punctuation
    (``.``, ``-``, ``(``, ``!``) is left alone: it only acts at the start of a line or beside a
    bracket, and ``sanitise_excerpt`` has removed both, so the raw Markdown stays readable."""
    return _MD_SPECIAL.sub(r"\\\1", text)


def quoted(text: str, *, synthetic: bool = False) -> str:
    """A sanitised excerpt as a Markdown block quote, prefixed when it is a synthetic sample."""
    prefix = f"**{SYNTHETIC_LABEL}.** " if synthetic else ""
    return "> " + prefix + markdown_inert(sanitise_excerpt(text))
