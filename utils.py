"""
utils.py — Shared helper functions used across the project.
"""


def html_escape(text: str) -> str:
    """Escape HTML special characters for Telegram HTML parse mode."""
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def source_link(url: str) -> str:
    """Format a clickable source link for Telegram HTML."""
    return f'<a href="{url}">➡️ Источник</a>'


def split_text(text: str, limit: int = 4000) -> list[str]:
    """Split text into chunks without breaking lines, respecting Telegram's message limit."""
    chunks = []
    while len(text) > limit:
        idx = text.rfind('\n', 0, limit)
        if idx == -1:
            idx = limit
        chunks.append(text[:idx])
        text = text[idx:].lstrip()
    if text:
        chunks.append(text)
    return chunks
