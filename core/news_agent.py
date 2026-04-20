"""
core/news_agent.py — Fetches news from Telegram channels (web scrape) and RSS feeds,
then enriches items using LLM.
"""

import feedparser
import json
import logging
import os
import re
import socket
import requests
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from bs4 import BeautifulSoup

from config import SOURCES_FILE, LAST_CHECK_FILE
from core.llm_client import chat_complete
from utils import html_escape

logger = logging.getLogger(__name__)

MOSCOW_TZ = timezone(timedelta(hours=3))


class NewsAgent:
    def __init__(self, telegram_token: str, user_id: str):
        self.telegram_token = telegram_token
        self.user_id = user_id
        self._ensure_sources_exist()
        logger.info('NewsAgent initialized')

    # ── Sources ────────────────────────────────────────────────────────────────

    def _ensure_sources_exist(self):
        os.makedirs(os.path.dirname(SOURCES_FILE), exist_ok=True)
        if not os.path.exists(SOURCES_FILE):
            with open(SOURCES_FILE, 'w', encoding='utf-8') as f:
                json.dump([], f, ensure_ascii=False, indent=4)

    def load_all_feeds(self) -> List[Dict]:
        """Load the current sources list from disk."""
        if not os.path.exists(SOURCES_FILE):
            logger.warning('Sources file not found: %s', SOURCES_FILE)
            return []
        try:
            with open(SOURCES_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception as e:
            logger.error('Failed to read sources.json: %s', e)
            return []

    def add_source(self, name: str, url: str, category: str = 'Telegram') -> bool:
        """
        Add a new source to sources.json.
        Returns False if the URL already exists.
        """
        feeds = self.load_all_feeds()

        if any(f['url'].lower() == url.lower() for f in feeds):
            logger.info('Source already exists: %s', url)
            return False

        feeds.append({'name': name, 'url': url, 'category': category})

        try:
            with open(SOURCES_FILE, 'w', encoding='utf-8') as f:
                json.dump(feeds, f, ensure_ascii=False, indent=4)
            logger.info('Source added: %s (%s). Total: %d', name, url, len(feeds))
            return True
        except Exception as e:
            logger.error('Failed to write sources.json: %s', e)
            return False

    # ── Last-check bookmark ────────────────────────────────────────────────────

    def mark_news_checked(self):
        """Persist the current UTC time as last-checked timestamp."""
        try:
            with open(LAST_CHECK_FILE, 'w') as f:
                f.write(datetime.now(timezone.utc).isoformat())
        except Exception as e:
            logger.error('Failed to save last-check time: %s', e)

    def get_last_checked(self) -> Optional[datetime]:
        """Return the last-checked datetime or None."""
        try:
            if os.path.exists(LAST_CHECK_FILE):
                with open(LAST_CHECK_FILE, 'r') as f:
                    raw = f.read().strip()
                    if raw:
                        return datetime.fromisoformat(raw)
        except Exception as e:
            logger.error('Failed to read last-check time: %s', e)
        return None

    # ── Scrapers ───────────────────────────────────────────────────────────────

    def scrape_telegram_web(self, handle: str) -> List[Dict]:
        """Scrape the public Telegram web preview of a channel."""
        logger.info('[Scraping] Telegram @%s...', handle)
        url = f'https://t.me/s/{handle}'
        headers = {'User-Agent': 'Mozilla/5.0'}
        items = []

        try:
            resp = requests.get(url, headers=headers, timeout=15)
            if resp.status_code != 200:
                return []

            soup = BeautifulSoup(resp.text, 'html.parser')
            messages = soup.find_all('div', class_='tgme_widget_message_wrap', limit=15)

            for msg in messages:
                time_tag = msg.find('time', class_='time')
                post_time = (
                    datetime.fromisoformat(time_tag['datetime'])
                    if time_tag and time_tag.get('datetime')
                    else datetime.now(timezone.utc)
                )

                text_area = msg.find('div', class_='tgme_widget_message_text')
                if not text_area:
                    continue

                content = text_area.get_text(separator='\n')
                link_tag = msg.find('a', class_='tgme_widget_message_date')
                post_link = link_tag['href'] if link_tag else f'https://t.me/{handle}'

                items.append({
                    'title':        content.split('\n')[0][:120],
                    'link':         post_link,
                    # УБРАЛИ [:1200], ТЕПЕРЬ БЕРЕМ ВЕСЬ ТЕКСТ:
                    'summary':      content.strip(), 
                    'published_dt': post_time,
                    'published':    post_time.strftime('%d.%m %H:%M'),
                    'is_telegram':  True,
                })

        except Exception as e:
            logger.error('Failed to scrape @%s: %s', handle, e)

        return items

    # ── Fetching ───────────────────────────────────────────────────────────────

    def fetch_news(
        self,
        hours_back: int = 24,
        only_today: bool = False,
        since_last_check: bool = False,
    ) -> List[Dict]:
        """
        Fetch news from all configured sources.

        Modes (in priority order):
          only_today      — from 00:00 MSK today
          since_last_check — from last mark_news_checked() call, max 24 h back
          default         — last `hours_back` hours
        """
        now_msk = datetime.now(MOSCOW_TZ)
        cutoff_time = now_msk - timedelta(hours=hours_back)

        if only_today:
            cutoff_time = now_msk.replace(hour=0, minute=0, second=0, microsecond=0)
            logger.info("Mode 'TODAY': news since %s MSK", cutoff_time.strftime('%H:%M'))
        elif since_last_check:
            last_checked = self.get_last_checked()
            if last_checked:
                last_checked_msk = last_checked.astimezone(MOSCOW_TZ)
                # ЕСЛИ ПРОШЛО БОЛЬШЕ 24 ЧАСОВ - БЕРЕМ С 00:00 СЕГОДНЯШНЕГО ДНЯ
                if (now_msk - last_checked_msk) > timedelta(hours=24):
                    cutoff_time = now_msk.replace(hour=0, minute=0, second=0, microsecond=0)
                    logger.info("Mode 'BUTTON': >24h passed, fallback to 00:00 MSK")
                else:
                    cutoff_time = last_checked_msk
                    logger.info("Mode 'BUTTON': news since %s MSK", cutoff_time.strftime('%d.%m %H:%M'))
            else:
                # Если нажимают в самый первый раз
                cutoff_time = now_msk.replace(hour=0, minute=0, second=0, microsecond=0)
                logger.info("Mode 'BUTTON': first run, fallback to 00:00 MSK")
        else:
            logger.info("Mode 'AUTO': news for %d hours", hours_back)

        news_items: List[Dict] =[]

        for feed_config in self.load_all_feeds():
            name = feed_config['name']
            url  = feed_config['url']
            is_tg = any(x in url for x in ('t.me/', 'telegram/channel/', '@'))

            logger.info('Processing: %s...', name)

            if is_tg:
                handle = url.strip('/').split('/')[-1].replace('@', '')
                for post in self.scrape_telegram_web(handle):
                    if post['published_dt'].astimezone(MOSCOW_TZ) >= cutoff_time:
                        post.update({'source': name, 'category': feed_config['category']})
                        news_items.append(post)
            else:
                self._fetch_rss(feed_config, cutoff_time, news_items)

        return news_items

    def _fetch_rss(self, feed_config: Dict, cutoff_time: datetime, out: List[Dict]):
        """Parse one RSS feed and append matching items to `out`."""
        name = feed_config['name']
        url  = feed_config['url']
        old_timeout = socket.getdefaulttimeout()
        try:
            socket.setdefaulttimeout(10)
            feed = feedparser.parse(url)
            socket.setdefaulttimeout(old_timeout)

            count = 0
            for entry in feed.entries[:15]:
                pub_date = None
                for attr in ('published_parsed', 'updated_parsed'):
                    val = getattr(entry, attr, None)
                    if val:
                        pub_date = datetime(*val[:6], tzinfo=timezone.utc)
                        break

                if not pub_date:
                    continue

                if pub_date.astimezone(MOSCOW_TZ) >= cutoff_time:
                    raw_summary = ''
                    if 'content' in entry and entry.content:
                        raw_summary = entry.content[0].value
                    else:
                        raw_summary = entry.get('summary', '') or entry.get('description', '')

                    summary = re.sub(r'<[^<]+?>', '', raw_summary).strip()

                    out.append({
                        'title':       entry.get('title', 'No title')[:150],
                        'link':        entry.get('link', ''),
                        'summary':     summary,
                        'published':   pub_date.astimezone(MOSCOW_TZ).strftime('%d.%m %H:%M'),
                        'source':      name,
                        'category':    feed_config['category'],
                        'is_telegram': False,
                    })
                    count += 1

            if count:
                logger.info('[RSS] %s: +%d items', name, count)
        except Exception as e:
            logger.error('RSS error for %s: %s', name, e)
        finally:
            socket.setdefaulttimeout(old_timeout)

    def fetch_news_categorized(
        self, hours_back: int = 24, only_today: bool = False, since_last_check: bool = False
    ) -> Dict[str, List[Dict]]:
        """Return news split into telegram/web buckets."""
        # Передаем since_last_check дальше по цепочке
        all_news = self.fetch_news(hours_back=hours_back, only_today=only_today, since_last_check=since_last_check)
        categorized: Dict[str, List[Dict]] = {'telegram': [], 'web':[]}
        for item in all_news:
            key = 'telegram' if item.get('is_telegram') else 'web'
            categorized[key].append(item)
        return categorized
    
    # ── AI analysis ────────────────────────────────────────────────────────────

    def get_relevance_and_summary(self, news_list: List[Dict], count: int = 5) -> List[Dict]:
        """Rank news items by AI relevance score, return top `count`."""
        if not news_list:
            return []

        input_text = ''.join(
            f'ID: {i} | {item["title"]} | {item["source"]}\n'
            for i, item in enumerate(news_list)
        )
        prompt = (
            f'Ты эксперт. Оцени важность новостей ИИ (1-100). '
            f'Выбери ТОП-{count}. Ответь JSON списком объектов с id и score.\n\n'
            f'{input_text}'
        )

        try:
            raw = chat_complete([{'role': 'user', 'content': prompt}], temperature=0.3)
            rankings = json.loads(re.search(r'\[.*\]', raw, re.DOTALL).group(0))
            result = []
            for r in rankings:
                idx = r.get('id', -1)
                if 0 <= idx < len(news_list):
                    item = news_list[idx].copy()
                    item['relevance_score'] = r['score']
                    result.append(item)
            return sorted(result, key=lambda x: x['relevance_score'], reverse=True)[:count]
        except Exception:
            return news_list[:count]

    def describe_news(self, original_title: str, summary: str, is_telegram: bool = False) -> Dict[str, str]:
        """
        Ask the LLM to write a structured article for a news item.
        """
        if is_telegram:
            prompt = f"""Ты — профессиональный редактор. 
                        ТЕКСТ ИЗ TELEGRAM:
                        {original_title}
                        {summary}

                        ТРЕБОВАНИЯ К СТРУКТУРЕ:
                        1. "title": Придумай мощный заголовок.
                        2. "summary": Одно предложение, передающее главную суть.
                        3. "full_text": 2-3 небольших предложение которые формирует целостную картину, с выводами если есть. Сделай текст красивым и легко читаемым. При этом сохрани ВЕСЬ изначальный смысл, детали и объем.

                        Ответь СТРОГО в формате JSON. Обязательно экранируй переносы строк как \\n:
                        {{
                            "title": "Заголовок",
                            "summary": "Одно предложение сути.",
                            "full_text": "Отредактированный полный текст..."
                        }}"""
        else:
            prompt = f"""Ты — профессиональный редактор. 
                        СТАТЬЯ ИЗ ИНТЕРНЕТА:
                        {original_title}
                        {summary}

                        ТРЕБОВАНИЯ К СТРУКТУРЕ:
                        1. "title": Придумай мощный заголовок на русском.
                        2. "full_text": Суммаризируй всю статью до 2-3 главных предложений. Обязательно включи главные цифры и ВЫВОДЫ. Поле "summary" НЕ создавай вообще.

                        Ответь СТРОГО в формате JSON без markdown блоков:
                        {{
                            "title": "Заголовок",
                            "full_text": "2-3 главных предложения с выводами."
                        }}"""

        try:
            raw = chat_complete([{'role': 'user', 'content': prompt}], temperature=0.7, max_tokens=2500)
            raw = re.sub(r'^```json\s*', '', raw.strip())
            raw = re.sub(r'\s*```$', '', raw)
            return json.loads(raw)
        except Exception as e:
            logger.error('describe_news JSON error: %s', e)
            return {
                'title':     original_title,
                'summary':   'Ошибка генерации (JSON).' if is_telegram else '',
                'full_text': summary if is_telegram else 'Ошибка генерации текста.',
            }

    def analyze_with_ai(self, news_items: List[Dict]) -> str:
        """Generate a short AI summary of the news batch (used by scheduler)."""
        if not news_items:
            return 'Новостей нет.'

        text = '\n'.join(f'- {i["title"]} ({i["source"]})' for i in news_items[:15])
        prompt = (
            'Проанализируй эти новости ИИ и сделай краткую сводку с ТОП-3 событиями, '
            f'трендами и инсайтами:\n{text}'
        )
        try:
            return chat_complete([{'role': 'user', 'content': prompt}], max_tokens=1000)
        except Exception:
            return 'Ошибка анализа.'

    # ── Telegram notifications ─────────────────────────────────────────────────

    def send_telegram(self, text: str, chat_id: str = None) -> bool:
        """Send a message via Telegram Bot API."""
        try:
            url = f'https://api.telegram.org/bot{self.telegram_token}/sendMessage'
            requests.post(url, json={
                'chat_id':                  chat_id or self.user_id,
                'text':                     text,
                'parse_mode':               'HTML',
                'disable_web_page_preview': True,
            }, timeout=15)
            return True
        except Exception:
            return False

    # ── Scheduler entry point ──────────────────────────────────────────────────

# ── Scheduler entry point ──────────────────────────────────────────────────

    def run(self) -> bool:
        """Daily job: collect news, summarise, send to user."""
        # Рассылка берет жестко 24 часа (с 9:00 до 9:00) и больше не использует since_last_check!
        news = self.fetch_news(hours_back=24)
        
        now = datetime.now(MOSCOW_TZ).strftime('%d.%m.%Y %H:%M')

        if not news:
            return self.send_telegram(
                f'<b>🤖 УТРЕННЯЯ AI-СВОДКА</b>\n<i>{now} МСК</i>\n\n'
                '😔 Новых событий за сутки не найдено.'
            )

        summary = self.analyze_with_ai(news)
        return self.send_telegram(
            f'<b>🤖 УТРЕННЯЯ AI-СВОДКА</b>\n<i>{now} МСК</i>\n\n{html_escape(summary)}'
        )
