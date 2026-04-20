"""
core/llm_client.py — LLM client with automatic fallback.

Primary:  OpenAI (gpt-4o-mini)
Fallback: OpenRouter (claude-3-haiku)
"""

import logging
from openai import OpenAI
from config import (
    OPENAI_API_KEY,
    OPENROUTER_API_KEY,
    OPENAI_MODEL,
    FALLBACK_MODEL,
    OPENROUTER_BASE,
)

logger = logging.getLogger(__name__)


def chat_complete(
    messages: list,
    temperature: float = 0.75,
    max_tokens: int = 4096,
) -> str:
    """
    Run a chat completion with automatic provider fallback.

    Tries OpenAI first; on failure (or missing key) falls back to OpenRouter.
    Raises RuntimeError if both providers are unavailable.
    """
    if not OPENAI_API_KEY and not OPENROUTER_API_KEY:
        raise RuntimeError(
            'No LLM API keys configured (OPENAI_API_KEY or OPENROUTER_API_KEY)'
        )

    # ── Attempt 1: OpenAI ──────────────────────────────────────────────────────
    if OPENAI_API_KEY:
        try:
            client = OpenAI(api_key=OPENAI_API_KEY)
            resp = client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            logger.info('LLM: OpenAI %s — OK', OPENAI_MODEL)
            return resp.choices[0].message.content.strip()
        except Exception as e:
            logger.warning('LLM: OpenAI failed (%s), switching to OpenRouter...', e)

    # ── Attempt 2: OpenRouter ─────────────────────────────────────────────────
    if OPENROUTER_API_KEY:
        try:
            client = OpenAI(base_url=OPENROUTER_BASE, api_key=OPENROUTER_API_KEY)
            resp = client.chat.completions.create(
                model=FALLBACK_MODEL,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                extra_headers={
                    'HTTP-Referer': 'https://github.com/dmayudin/ai-news-agent',
                    'X-Title': 'AI News Agent',
                },
            )
            logger.info('LLM: OpenRouter %s (fallback) — OK', FALLBACK_MODEL)
            return resp.choices[0].message.content.strip()
        except Exception as e:
            logger.error('LLM: OpenRouter fallback also failed: %s', e)
            raise RuntimeError(f'Both LLM providers unavailable. OpenRouter error: {e}')

    raise RuntimeError('OpenAI is unavailable and OPENROUTER_API_KEY is not set.')
