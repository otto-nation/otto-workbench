"""Slack mrkdwn building blocks and the length cap on a message.

Slack reads three characters in text as markup: `&`, `<` and `>`. A PR title holding `<!here>`
or `<@U123>` would otherwise ping people from a bot's message, so every piece of text that did
not come from the renderer's own template goes through `escape` before it is placed in a message.

`MAX_LENGTH` is the size past which Slack truncates a message's `text`, so the poster refuses a
longer one instead of sending a message that arrives cut off. Nothing is split: a message over
the cap is the caller's to shorten.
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


def escape(text: str) -> str:
    """*text* with `&`, `<` and `>` replaced by the entities Slack reads as the plain characters."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def link(url: str, label: str) -> str:
    """A `<url|label>` link whose label is escaped and flattened to one line."""
    return f"<{url}|{escape(' '.join(label.split()))}>"


def heading(text: str) -> str:
    """A bold heading line. *text* is the renderer's own and is not escaped."""
    return f"*{text}*"
