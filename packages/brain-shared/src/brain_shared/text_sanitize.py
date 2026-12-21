"""Incremental reasoning-block removal shared by text and chat responses."""

from __future__ import annotations

import re

_FENCE = "```"
_OPENERS = {
    "<think>": "</think>",
    "<thinking>": "</thinking>",
    "<redacted_thinking>": "</redacted_thinking>",
    "```think": _FENCE,  # Also covers ```thinking.
    "```reasoning": _FENCE,
}
_MARKERS = (*_OPENERS, *(tag for tag in _OPENERS.values() if tag != _FENCE))
_PREFIXES = frozenset(token[:i] for token in _MARKERS for i in range(1, len(token)))
_LONGEST = max(map(len, _MARKERS))
_MARKER_START = re.compile(r"[<`]")
_MAX_DEPTH = 16

# Only delay a potential narration prefix. Most answers can be emitted from
# their very first character. Keep the untagged vocabulary deliberately narrow.
_META = (
    "okay, let's see",
    "okay, lets see",
    "okay let's see",
    "okay lets see",
    *(f"the user {verb}" for verb in ("is asking", "wants", "asked", "said")),
    *(f"i need to {verb}" for verb in ("provide", "check", "find", "look", "verify", "get")),
    *(f"i should {verb}" for verb in ("check", "look", "find", "provide", "verify")),
    *(f"let me {verb}" for verb in ("check", "look", "find", "think", "see", "rewrite")),
)
_AFTER_PREAMBLE = (
    *_META,
    "okay",
    "let me",
    "i need to",
    "the user",
    "i'll",
    "i will",
    "hmm",
    "wait",
    "looking at",
)
_MAX_PROBE = 64


class ThinkingFilter:
    """One filter per response. Discard hidden text as it arrives, including at EOF."""

    def __init__(self) -> None:
        self._closing: list[str] = []
        self._partial = ""
        self._probe = ""
        self._after_preamble = False
        self._skip_line = False
        self._started = False
        self._blocked = False

    @property
    def _preambles(self) -> tuple[str, ...]:
        return _AFTER_PREAMBLE if self._after_preamble else _META

    def _visible(self, text: str) -> str:
        if self._started:
            return text

        for index, char in enumerate(text):
            if self._skip_line:
                self._skip_line = char != "\n"
                continue
            if self._after_preamble and not self._probe and char in "\r\n":
                continue

            prefix = self._probe.lstrip().lower()
            if prefix in self._preambles and not (char.isalnum() or char == "_"):
                self._probe = ""
                self._after_preamble = True
                self._skip_line = char != "\n"
                continue

            self._probe += char
            candidate = self._probe.lstrip().lower()
            if len(self._probe) < _MAX_PROBE and any(
                phrase.startswith(candidate) for phrase in self._preambles
            ):
                continue

            self._started = True
            result = self._probe + text[index + 1 :]
            self._probe = ""
            return result
        return ""

    def _flush_probe(self) -> str:
        prefix = self._probe.lstrip().lower()
        result = self._probe if prefix and prefix not in self._preambles else ""
        self._probe = ""
        if result:
            self._started = True
        return result

    def feed(self, chunk: str) -> str:
        if self._blocked:
            return ""
        text = self._partial + chunk
        self._partial = ""
        output: list[str] = []
        offset = 0
        for match in _MARKER_START.finditer(text):
            start = match.start()
            if start < offset:
                continue
            candidate = text[start : start + _LONGEST].lower()
            in_fence = bool(self._closing) and self._closing[-1] == _FENCE
            if in_fence and candidate.startswith(_FENCE):
                token = _FENCE
            elif candidate in _PREFIXES:
                # Only the suffix that could still become a tag crosses chunks.
                self._partial = text[start:]
                text = text[:start]
                break
            else:
                token = next((tag for tag in _MARKERS if candidate.startswith(tag)), "")
                if not token or in_fence:
                    continue

            if not self._closing:
                output.append(self._visible(text[offset:start]))
                output.append(self._flush_probe())
                self._after_preamble = True
                self._skip_line = False
            if token in _OPENERS:
                if len(self._closing) == _MAX_DEPTH:
                    # Once we stop tracking nesting we cannot safely resume emission.
                    self._blocked = True
                    return "".join(output)
                self._closing.append(_OPENERS[token])
            elif self._closing and self._closing[-1] == token:
                self._closing.pop()
            offset = start + len(token)

        if not self._closing:
            output.append(self._visible(text[offset:]))
        return "".join(output)

    def finish(self) -> str:
        """Flush literal prefixes (e.g. a closing Markdown fence) only outside hidden blocks."""
        partial, self._partial = self._partial, ""
        if self._closing:
            return ""
        return self._visible(partial) + self._flush_probe()


def strip_model_thinking(raw: str) -> str:
    sanitizer = ThinkingFilter()
    return sanitizer.feed(raw) + sanitizer.finish()
