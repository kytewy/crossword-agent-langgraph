"""Real-word dictionary for candidate generation and non-word detection.

The repair loop's residue is dominated by right-length non-words -- OREGA,
JALAPEO, CLOVEB -- invented under length pressure. A lexicon lets the prompt
offer real words that actually fit a slot's pattern, and lets the eval count
non-word answers.

Everything is uppercase to match the corpus. Coverage caveat, measured by
scripts/check_lexicon.py: web2 is a 1934 wordlist, so modern vocabulary
(SNOWBOARDING, SCUBA) and multi-word fills (GUINEAPIG) are missing. All use is
therefore ADVISORY -- candidates are suggestions, membership is never a hard
gate, and `is_word` must not be wired into validation while ground-truth
answers are missing from the list.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Dict, Iterable, List

from english_words import get_english_words_set
from wordfreq import zipf_frequency


class Lexicon:
    """A length-indexed set of real English words."""

    def __init__(self, extra_words: Iterable[str] | None = None):
        """Load the word set, optionally merged with `extra_words`."""
        # web2 is the larger of the package's word sets (~230k entries).
        words = get_english_words_set(["web2"], lower=True)
        self._words = {w.upper() for w in words if w.isalpha()}
        if extra_words:
            self._words |= {w.upper() for w in extra_words if w.isalpha()}
        self._by_len: Dict[int, List[str]] = {}
        for word in self._words:
            self._by_len.setdefault(len(word), []).append(word)
        # Buckets are frequency-sorted lazily on first use: sorting all ~230k
        # words up front costs seconds, and most callers touch few lengths.
        self._sorted_lengths: set[int] = set()

    def __len__(self) -> int:
        """Return the number of words in the lexicon."""
        return len(self._words)

    def is_word(self, word: str) -> bool:
        """Report whether the word is in the lexicon."""
        return word.upper() in self._words

    def frequency(self, word: str) -> float:
        """Return the word's zipf frequency in English (0.0 if unseen)."""
        return zipf_frequency(word.lower(), "en")

    def candidates(
        self, length: int, pattern: str | None = None, limit: int | None = None
    ) -> List[str]:
        """Return real words of `length` matching `pattern`, most common first.

        `pattern` marks unknown letters with `.`, `_`, or `?` (e.g. `C..EN..`).
        Spaces are ignored, so the `C _ _ E N _ E`-style strings rendered for
        prompts can be passed straight in.
        """
        # Lazy sort mutates shared state; safe because every caller runs on
        # the single asyncio thread. Concurrent OS threads would need a lock.
        if length not in self._sorted_lengths and length in self._by_len:
            self._by_len[length].sort(key=lambda w: -zipf_frequency(w.lower(), "en"))
            self._sorted_lengths.add(length)
        pool = self._by_len.get(length, [])
        if pattern:
            cleaned = pattern.replace(" ", "").upper()
            if len(cleaned) != length:
                raise ValueError(f"pattern length {len(cleaned)} != {length}")
            rx = re.compile(re.sub(r"[_?]", ".", cleaned) + "$")
            pool = [w for w in pool if rx.match(w)]
        return pool[:limit] if limit else pool


@lru_cache(maxsize=1)
def get_lexicon() -> Lexicon:
    """Return the shared lexicon; the ~230k-word load happens once per process."""
    return Lexicon()
