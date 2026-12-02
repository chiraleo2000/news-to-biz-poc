"""Pure-Python Aho-Corasick automaton for multi-pattern keyword matching (Step 3)."""

from __future__ import annotations

from collections import deque


def _is_ascii_word(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


class AhoCorasick:
    """Case-insensitive multi-pattern matcher with ASCII word-boundary checks.

    Thai patterns match as substrings (Thai has no spaces); ASCII patterns such as
    "ai" only match whole words, so "said" does not hit "ai".
    """

    def __init__(self, patterns: list[str]) -> None:
        self._goto: list[dict[str, int]] = [{}]
        self._fail: list[int] = [0]
        self._out: list[list[str]] = [[]]
        for pat in patterns:
            self._add(pat.lower())
        self._build()

    def _add(self, pat: str) -> None:
        if not pat:
            return
        node = 0
        for ch in pat:
            nxt = self._goto[node].get(ch)
            if nxt is None:
                self._goto.append({})
                self._fail.append(0)
                self._out.append([])
                nxt = len(self._goto) - 1
                self._goto[node][ch] = nxt
            node = nxt
        if pat not in self._out[node]:
            self._out[node].append(pat)

    def _build(self) -> None:
        queue: deque[int] = deque()
        for nxt in self._goto[0].values():
            queue.append(nxt)
        while queue:
            node = queue.popleft()
            for ch, child in self._goto[node].items():
                queue.append(child)
                f = self._fail[node]
                while f and ch not in self._goto[f]:
                    f = self._fail[f]
                self._fail[child] = self._goto[f].get(ch, 0)
                if self._fail[child] == child:
                    self._fail[child] = 0
                self._out[child] = self._out[child] + self._out[self._fail[child]]

    def find(self, text: str) -> dict[str, int]:
        """Return {pattern: occurrence_count} honouring ASCII word boundaries."""
        low = text.lower()
        hits: dict[str, int] = {}
        node = 0
        for idx, ch in enumerate(low):
            while node and ch not in self._goto[node]:
                node = self._fail[node]
            node = self._goto[node].get(ch, 0)
            for pat in self._out[node]:
                start = idx - len(pat) + 1
                if _is_ascii_word(pat[0]) and start > 0 and _is_ascii_word(low[start - 1]):
                    continue
                end = idx + 1
                if _is_ascii_word(pat[-1]) and end < len(low) and _is_ascii_word(low[end]):
                    continue
                hits[pat] = hits.get(pat, 0) + 1
        return hits
