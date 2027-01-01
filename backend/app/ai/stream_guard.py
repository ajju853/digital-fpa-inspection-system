"""Streaming output guard for LLM tokens (Advanced AI V2).

safety.strip_invalid_citations() validates a *complete* answer, but
a streamed answer reaches the user token by token: a fabricated
[SRC-99], an HTML/script tag or an external URL must never be
flushed to the client before it can be recognised. TagBufferFilter
is the incremental equivalent. Normal prose flushes immediately;
anything that could still become a citation tag, an HTML tag, a
markdown link target or a URL is held in a small buffer until the
next token(s) disambiguate it, so split-token attacks such as
"[SR" + "C-99]", "<scr" + "ipt>" or "ht" + "tps://evil.test" are
caught exactly like their unsplit forms.

Rules mirror safety.py:
  * [SRC-n] kept (normalised) only for 1 <= n <= max_citations;
    out-of-range / fabricated tags are stripped, never flushed.
  * HTML tags are stripped; script/style/iframe/object/noscript/
    template content is dropped entirely, not just the tags.
  * External URLs (http(s)://, www., //host.tld, javascript:/data:/
    vbscript:/file:) become "[external link removed]".
  * Markdown links/images keep their visible text, drop the target.

Usage:
    guard = TagBufferFilter(max_citations=len(sources))
    for token in client.chat_stream(messages):
        safe = guard.feed(token)      # flushable text, may be ""
        ...send(safe)...
    tail, valid_citation_count = guard.finish()
    if valid_citation_count == 0:     # zero-citation -> refuse
        ...discard streamed text, send refusal...

valid_citation_count counts *distinct* valid [SRC-n] indexes that
were emitted. PII (email/phone) is redacted incrementally too: a
trailing word/digit run that could still grow into an email or
phone number across token boundaries is held until a delimiter
disambiguates it, so "ajim@" + "gmail.com" or a split phone number
is never flushed raw. Invented numbers are not checked here; the
complete answer should still pass safety.verify_answer /
numbers_outside_stats before it is stored or treated as final.
"""
import re

from .safety import redact as _redact_pii

__all__ = ["TagBufferFilter", "EXTERNAL_LINK_REMOVED"]

EXTERNAL_LINK_REMOVED = "[external link removed]"

# Bounds on held fragments: a citation/tag/link that never closes
# must not buffer (or swallow) the whole answer. Over-cap fragments
# fail closed (dropped / re-scanned), never flushed raw.
_CITE_CAP = 256
_TAG_CAP = 2048
_LINK_TEXT_CAP = 512
_LINK_TARGET_CAP = 1024

_DROP_CONTENT_TAGS = frozenset(
    {"script", "style", "iframe", "object", "noscript", "template"})
_SCHEMES = ("javascript:", "data:", "vbscript:", "file:")
_HTTP_TRIGGERS = ("https://", "http://", "https:", "http:")
_URL_DELIMITERS = frozenset(" \t\r\n<>\"'`")

# Complete-string patterns for already-closed segments (markdown link
# text / bracket contents), mirroring safety.py exactly.
_CITE_RE = re.compile(r"\[SRC-(\d{1,6})(?:[^\]]*)\]")
_URL_RE = re.compile(
    r"https?://\S+|www\.\S+|(?<![\w/])//[\w.-]+\.[a-z]{2,}(?:/\S*)?"
    r"|\b(?:javascript|data|vbscript|file):\S+", re.I)
_MD_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_TAG_RE = re.compile(r"<[^>]+>")
_DROP_BLOCK_RE = re.compile(
    r"<(script|style|iframe|object|noscript|template)\b[^>]*>"
    r".*?</\1\s*>", re.I | re.S)
_TAG_NAME_RE = re.compile(r"(/?)\s*([a-zA-Z][\w-]*)")
_HOST_TAIL_RE = re.compile(r"//[\w.-]*$")
# Trailing run that could still become PII with the next token:
# an email local-part / partial address (word chars, dots, +, -,
# optional @domain) or a phone-like digit run (digits with space/
# hyphen separators, optional leading +). Held, never flushed,
# until a delimiter or finish() proves what it is.
# Phone runs include dot separators and a parenthesised area code
# ("98765.43210", "(98765) 43210") so a split token can never flush
# the "(" or first half raw; email tails include dot-less intranet
# domains ("qa@nexvitech"). Holding a harmless trailing number/date
# one token longer is safe: finish() only redacts true PII shapes.
_PII_TAIL_RE = re.compile(
    r"(?:\(\d{2,5}\)[\s.-]?(?:\d[\s.-]?)*"
    r"|\(?\+?\d(?:[\s.()-]?\d)*[\s.()-]*"
    r"|[A-Za-z]{2,}(?:-[A-Za-z0-9]+)+[ \t]?"
    r"|[\w.+-]+(?:@[\w.-]*)?)$")


class TagBufferFilter:
    """Incremental citation/HTML/URL filter for streamed tokens."""

    def __init__(self, max_citations=None, valid_count=None):
        if max_citations is None:
            max_citations = valid_count
        # Fail closed: no citation budget given -> no citation is
        # valid, every [SRC-n] is stripped.
        self.max_citations = max(0, int(max_citations or 0))
        self._buf = ""
        self._prev_char = ""
        self._cited = []          # distinct valid indexes, in order
        self._mode = None         # None | "consume" | "drop"
        self._drop_tag = None
        self._pii_hold = ""       # trailing possible-PII run

    # -- public API -------------------------------------------------
    @property
    def cited_indexes(self) -> list:
        return list(self._cited)

    @property
    def valid_citation_count(self) -> int:
        return len(self._cited)

    def feed(self, token) -> str:
        """Feed one token; return text safe to flush now (maybe '')."""
        if not token:
            return ""
        self._buf += str(token)
        return self._pii_filter(self._drain(final=False), final=False)

    def _pii_filter(self, text: str, final: bool) -> str:
        """Redact complete email/phone; hold a trailing run that
        could still grow into PII with the next token."""
        buf = self._pii_hold + text
        if final:
            self._pii_hold = ""
            return _redact_pii(buf)
        if len(buf) > 4096:
            # Bound rescan cost on pathological digit/word runs,
            # but never cut through a possible PII run: if the
            # head ends inside an email/phone/record-id tail, move
            # the cut back to that run's start so the whole run is
            # held in the tail window (overlap), not split across
            # two separately-redacted halves that each look safe.
            cut = len(buf) - 512
            tail = _PII_TAIL_RE.search(buf[:cut])
            if tail and tail.end() == cut and tail.start() < cut:
                cut = tail.start()
            if cut <= 0:
                # One giant possible-PII run: hold it all (the
                # tail regex / finish() decides); never flush raw.
                self._pii_hold = buf
                return ""
            return _redact_pii(buf[:cut]) + self._pii_filter(
                buf[cut:], final=False)
        match = _PII_TAIL_RE.search(buf)
        if match and match.start() < len(buf):
            self._pii_hold = buf[match.start():]
            buf = buf[:match.start()]
        else:
            self._pii_hold = ""
        return _redact_pii(buf)

    def finish(self):
        """Flush the held remainder.

        Returns (remaining_safe_text, valid_citation_count) where the
        count is the number of distinct valid [SRC-n] indexes emitted
        over the whole stream. Unclosed citation/tag fragments fail
        closed (dropped); harmless partial prose ("ht", "[SR") is
        emitted as-is.
        """
        text = self._pii_filter(self._drain(final=True), final=True)
        return text, len(self._cited)

    # -- internals --------------------------------------------------
    def _record_citation(self, n: int) -> bool:
        if 1 <= n <= self.max_citations:
            if n not in self._cited:
                self._cited.append(n)
            return True
        return False

    def _clean_complete(self, text: str) -> str:
        """safety.py rules applied to an already-closed segment."""
        def _cite(match):
            n = int(match.group(1))
            return f"[SRC-{n}]" if self._record_citation(n) else ""
        text = _DROP_BLOCK_RE.sub("", text)
        text = _CITE_RE.sub(_cite, text)
        text = _MD_LINK_RE.sub(r"\1", text)
        text = _URL_RE.sub(EXTERNAL_LINK_REMOVED, text)
        return _TAG_RE.sub("", text)

    def _drain(self, final: bool) -> str:
        out = []
        while True:
            if self._mode == "consume":
                # Inside a URL / link target: swallow silently until
                # a delimiter, across as many tokens as it takes.
                buf = self._buf
                i = 0
                while i < len(buf) and buf[i] not in _URL_DELIMITERS:
                    i += 1
                if i:
                    self._prev_char = buf[i - 1]
                self._buf = buf[i:]
                if i < len(buf):
                    self._mode = None
                    continue          # delimiter is normal text
                if final:
                    self._mode = None
                return "".join(out)
            if self._mode == "drop":
                # Inside <script>...</script> etc.: discard up to the
                # closing tag, keeping only a possible partial tail.
                buf = self._buf
                close = re.search(
                    r"</" + re.escape(self._drop_tag) + r"\s*>",
                    buf, re.I)
                if close:
                    self._prev_char = ">"
                    self._buf = buf[close.end():]
                    self._mode = None
                    self._drop_tag = None
                    continue
                if final:
                    self._buf = ""
                    self._mode = None
                    self._drop_tag = None
                    return "".join(out)
                keep = len(self._drop_tag) + 3
                if len(buf) > keep:
                    self._prev_char = buf[-keep - 1]
                    self._buf = buf[-keep:]
                return "".join(out)

            buf = self._buf
            i = 0
            plain_start = 0
            switched_mode = False
            while i < len(buf):
                decision = self._decide(buf, i, final)
                if decision is None:      # plain character
                    i += 1
                    continue
                if plain_start < i:
                    out.append(buf[plain_start:i])
                kind = decision[0]
                if kind == "hold":
                    self._prev_char = buf[i - 1] if i else self._prev_char
                    self._buf = buf[i:]
                    return "".join(out)
                text, advance = decision[1], decision[2]
                if text:
                    out.append(text)
                i += advance
                plain_start = i
                if kind in ("consume", "dropmode"):
                    self._prev_char = buf[i - 1] if i else self._prev_char
                    self._buf = buf[i:]
                    if kind == "consume":
                        self._mode = "consume"
                    else:
                        self._mode = "drop"
                        self._drop_tag = decision[3]
                    switched_mode = True
                    break
            if switched_mode:
                continue
            if plain_start < len(buf):
                out.append(buf[plain_start:])
            if buf:
                self._prev_char = buf[-1]
            self._buf = ""
            return "".join(out)

    def _decide(self, buf, i, final):
        """Classify buf[i:].

        None -> plain char. ("hold",) -> need more input.
        ("emit", text, advance) / ("drop", None, advance) /
        ("consume", text, advance) enter URL-swallow mode /
        ("dropmode", None, advance, tag) enter drop-content mode.
        """
        ch = buf[i]
        rest = buf[i:]
        prev = buf[i - 1] if i else self._prev_char
        if ch == "[":
            return self._decide_bracket(rest, final)
        if ch == "!":
            if rest.startswith("!["):
                inner = self._decide_bracket(rest[1:], final)
                if inner is None:
                    return None
                if inner[0] == "hold":
                    return inner
                # Advance past the '!' as well as the bracket part.
                return (inner[0], inner[1], inner[2] + 1) + inner[3:]
            if len(rest) == 1 and not final:
                return ("hold",)   # may become "![" next token
            return None
        if ch == "<":
            return self._decide_tag(rest, final)
        if ch == "/":
            return self._decide_slashes(rest, prev, final)
        lower = rest.lower()
        if ch in "hH":
            for trigger in _HTTP_TRIGGERS:
                if lower.startswith(trigger):
                    if trigger.endswith("://") or (
                            len(rest) > len(trigger)
                            and rest[len(trigger)] not in " \t\r\n"):
                        return ("consume", EXTERNAL_LINK_REMOVED,
                                len(trigger))
                    break   # "http:" + space/end: prose, see below
            if not final and any(t.startswith(lower)
                                 for t in _HTTP_TRIGGERS):
                return ("hold",)
            return None
        if ch in "wW":
            if lower.startswith("www."):
                if len(rest) > 4 and rest[4] not in " \t\r\n":
                    return ("consume", EXTERNAL_LINK_REMOVED, 4)
                if len(rest) == 4 and not final:
                    return ("hold",)
                return None
            if not final and "www.".startswith(lower):
                return ("hold",)
            return None
        if ch in "jJdDvVfF" and not (prev.isalnum() or prev == "_"):
            for scheme in _SCHEMES:
                if lower.startswith(scheme):
                    if len(rest) > len(scheme) and \
                            rest[len(scheme)] not in " \t\r\n":
                        return ("consume", EXTERNAL_LINK_REMOVED,
                                len(scheme))
                    break   # "data:" + space: prose
            if not final and any(s.startswith(lower) for s in _SCHEMES):
                return ("hold",)
            return None
        return None

    def _decide_bracket(self, rest, final):
        # Citation tag, possibly split: "[SR" + "C-99]".
        if len(rest) < 6 and "[SRC-".startswith(rest):
            return None if final else ("hold",)
        if rest.startswith("[SRC-"):
            after = rest[5:]
            if not after:
                return ("drop", None, len(rest)) if final else ("hold",)
            if after[0].isdigit():
                end = rest.find("]", 5, _CITE_CAP + 1)
                if end == -1:
                    if not final and len(rest) <= _CITE_CAP:
                        return ("hold",)
                    # Unclosed/over-long citation: fail closed.
                    return ("drop", None, min(len(rest), _CITE_CAP))
                digits = re.match(r"\d+", after).group(0)
                # Mirror safety.py: first 6 digits are the index,
                # any further junk before ']' is ignored.
                n = int(digits[:6])
                if self._record_citation(n):
                    return ("emit", f"[SRC-{n}]", end + 1)
                return ("drop", None, end + 1)
            # "[SRC-abc]" is not a citation (safety.py leaves it as
            # prose); fall through to generic bracket handling.
        # Generic bracket / markdown link: "[text](target)".
        end = rest.find("]", 1, _LINK_TEXT_CAP + 2)
        if end == -1:
            if not final and len(rest) <= _LINK_TEXT_CAP:
                return ("hold",)
            # Unclosed/over-long: emit '[' and re-scan the inside so
            # a URL/tag hiding in it is still caught.
            return ("emit", "[", 1)
        inner = rest[1:end]
        if "[SRC-" in inner:
            # Truncated bracket before a real citation, e.g.
            # "Contact [ [SRC-1]" (snippet cut inside
            # [redacted-email]): emit '[' and rescan so the
            # citation is recorded, not swallowed as link text.
            return ("emit", "[", 1)
        if end + 1 >= len(rest):
            if not final:
                return ("hold",)   # '(' may arrive next token
            return ("emit", "[" + self._clean_complete(inner) + "]",
                    end + 1)
        if rest[end + 1] != "(":
            return ("emit", "[" + self._clean_complete(inner) + "]",
                    end + 1)
        close = rest.find(")", end + 2, end + 2 + _LINK_TARGET_CAP)
        if close == -1:
            if not final and len(rest) <= end + 2 + _LINK_TARGET_CAP:
                return ("hold",)
            if final:
                # Unclosed link target: keep text, drop the rest.
                return ("emit", self._clean_complete(inner), len(rest))
            # Over-long target: keep text, swallow the target.
            return ("consume", self._clean_complete(inner), end + 2)
        return ("emit", self._clean_complete(inner), close + 1)

    def _decide_tag(self, rest, final):
        if len(rest) == 1:
            return None if final else ("hold",)
        if rest.startswith("<!--"):
            end = rest.find("-->", 4, _TAG_CAP + 3)
            if end != -1:
                return ("drop", None, end + 3)
            if not final and len(rest) <= _TAG_CAP:
                return ("hold",)
            return ("drop", None, min(len(rest), _TAG_CAP))
        second = rest[1]
        if not (second.isalpha() or second in "/!?"):
            return None            # "< 3", "<3", "<=": prose
        end = rest.find(">", 1, _TAG_CAP + 1)
        if end == -1:
            if not final and len(rest) <= _TAG_CAP:
                return ("hold",)
            # Unclosed tag-like fragment: fail closed.
            return ("drop", None, min(len(rest), _TAG_CAP))
        inner = rest[1:end]
        match = _TAG_NAME_RE.match(inner)
        if match and not match.group(1):
            name = match.group(2).lower()
            if name in _DROP_CONTENT_TAGS and \
                    not inner.rstrip().endswith("/"):
                return ("dropmode", None, end + 1, name)
        return ("drop", None, end + 1)

    def _decide_slashes(self, rest, prev, final):
        if len(rest) == 1:
            return None if final else ("hold",)
        if not rest.startswith("//"):
            return None
        if prev.isalnum() or prev in "_/":
            return None            # mirror safety.py (?<![\w/])
        host = re.match(r"//[\w.-]+\.[a-zA-Z]{2,}", rest)
        if host:
            return ("consume", EXTERNAL_LINK_REMOVED, host.end())
        if not final and _HOST_TAIL_RE.match(rest):
            return ("hold",)       # host may still be arriving
        return None
