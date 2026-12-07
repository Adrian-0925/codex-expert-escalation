"""Tiny demo package used to validate the orchestrator workflow. Both functions start unimplemented."""

from __future__ import annotations


def word_count(text: str) -> int:
    """Number of whitespace-separated words in ``text``."""
    raise NotImplementedError


def display_width(text: str) -> int:
    """Terminal display width: East Asian Wide/Fullwidth characters count 2, combining marks 0, others 1."""
    raise NotImplementedError


def wrap(text: str, width: int) -> list[str]:
    """Greedy word wrap by *display width* (see display_width).

    - Words are separated by whitespace; output lines are joined by single spaces.
    - A line's display width never exceeds ``width``.
    - A word wider than ``width`` is split at character boundaries; a wide character is never cut.
    - CJK text without spaces may break between any two characters.
    - Empty or whitespace-only input returns [].
    - ``width`` < 2 raises ValueError (a wide character could never fit).
    """
    raise NotImplementedError
