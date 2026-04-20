"""
telegram/content.py — LLM-powered content generation for Telegram posts and digests.
"""

import logging
import re
from datetime import datetime

from core.llm_client import chat_complete
from utils import html_escape, source_link

logger = logging.getLogger(__name__)

_POST_SYSTEM = """
Пишешь живо, по-человечески — как объясняешь коллеге за кофе.

Правила:
— Первая содержательная строка — удар без вводных: тезис, парадокс или неожиданный угол
— Короткие абзацы — 1–3 предложения
— Конкретика: цифры, названия компаний, продуктов
— Скептицизм к хайпу — твоя фирменная черта
— Финал — вывод или наблюдение. Никаких вопросов к аудитории
— Ноль эмодзи. Ноль хэштегов.
— Когда пишешь новости — дай ссылку на источники.
— ПЕРЕВОДИ все заголовки на русский язык
""".strip()

_DIGEST_SYSTEM = """
Пишешь дайджест как живой человек — не как новостной агрегатор.
Каждый тезис — суть + твой угол. Разговорный тон, конкретика, скептицизм к хайпу.
Ноль эмодзи. Ноль хэштегов. ПЕРЕВОДИ заголовки на русский.
""".strip()


def generate_short_post(news_items: list) -> str:
    """Generate a short authored post (150–200 words) from recent news."""
    if not news_items:
        return 'Свежих новостей об ИИ пока нет.'

    news_text = '\n'.join(
        f'{i}. {item["title"]}' for i, item in enumerate(news_items[:10], 1)
    )
    prompt = (
        'Напиши короткий авторский пост (150–200 слов) по следующим новостям об ИИ.\n'
        'Выбери 1–2 самых важных события, добавь свой угол. Не пересказывай заголовки.\n\n'
        f'НОВОСТИ:\n{news_text}'
    )
    try:
        return chat_complete(
            messages=[
                {'role': 'system', 'content': _POST_SYSTEM},
                {'role': 'user',   'content': prompt},
            ],
            temperature=0.8,
            max_tokens=500,
        )
    except Exception as e:
        logger.error('generate_short_post error: %s', e)
        return f'Ошибка генерации поста: {e}'


def generate_digest(news_items: list, agent) -> str:
    """
    Generate a weekly digest from news_items.
    `agent` is a NewsAgent instance used for describe_news calls.
    Returns formatted HTML text ready for Telegram.
    """
    if not news_items:
        return 'Свежих новостей об ИИ пока нет.'

    today     = datetime.now().strftime('%d.%m.%Y')
    news_text = '\n'.join(
        f'{i}. {item["title"]}' for i, item in enumerate(news_items[:12], 1)
    )
    prompt = f"""Каждая из новостей должна содержать:

- Заголовок
- Сжатую информацию без потери сути и основных цифр в одно предложение.
- Полную структуру с введением, основной частью и, желательно, выводом.

Если несколько новостей по одной теме — объедини их в одну.
Переводи английские слова там, где это возможно и не искажает смысл.

НОВОСТИ:
{news_text}"""

    try:
        raw = chat_complete(
            messages=[
                {'role': 'system', 'content': _DIGEST_SYSTEM},
                {'role': 'user',   'content': prompt},
            ],
            temperature=0.75,
            max_tokens=8000,
        )
    except Exception as e:
        logger.error('generate_digest LLM error: %s', e)
        return f'Ошибка генерации дайджеста: {e}'

    lines = raw.split('\n')
    result_lines = []
    news_idx = 0
    for line in lines:
        stripped = line.strip()
        if not stripped:
            result_lines.append('')
            continue
        if re.match(r'^\d+\.', stripped) and news_idx < len(news_items):
            link = news_items[news_idx]['link']
            result_lines.append(f'{html_escape(stripped)}  {source_link(link)}')
            news_idx += 1
        else:
            result_lines.append(html_escape(stripped))

    return '\n'.join(result_lines)
