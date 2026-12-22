"""Slack message text limits.

`MAX_LENGTH` is the size past which Slack truncates a message's `text`, so the
poster refuses a longer one instead of sending a message that arrives cut off.
Nothing is split: a message over the cap is the caller's to shorten.
"""

# doc-group: platform

from __future__ import annotations

# ceiling: 40,000 characters is Slack's documented truncation point for `text` on
# chat.postMessage, assumed from the API reference and not re-read when this was
# written; Slack advises keeping `text` under 4,000. Upgrade trigger: when the
# Slack documentation, re-read, gives a different figure, or when a posted
# standup arrives truncated.
MAX_LENGTH = 40_000


def within_cap(text: str) -> bool:
    """Whether *text* is short enough for Slack to keep whole: exactly the cap is."""
    return len(text) <= MAX_LENGTH
