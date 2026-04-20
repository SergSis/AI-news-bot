#!/usr/bin/env python3
"""
bot.py — Telegram bot entrypoint.

Sets up logging, initialises NewsAgent and starts long-polling.
All business logic lives in telegram/handlers.py.
"""

import logging
import time

import requests

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_USER_ID, CHANNEL_ID
from core.news_agent import NewsAgent
from telegram.handlers import process_update

# ── Logging ────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('/var/log/ai-news-bot.log'),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

# ── Agent ──────────────────────────────────────────────────────────────────────
agent = NewsAgent(
    telegram_token=TELEGRAM_BOT_TOKEN,
    user_id=str(TELEGRAM_USER_ID),
)


# ── Polling ────────────────────────────────────────────────────────────────────

def run_polling():
    logger.info('Bot started. Channel: %s', CHANNEL_ID)
    offset = None

    while True:
        try:
            params = {
                'timeout':          30,
                'allowed_updates':  ['message', 'callback_query'],
            }
            if offset:
                params['offset'] = offset

            r    = requests.get(
                f'https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates',
                params=params,
                timeout=40,
            )
            data = r.json()

            if not data.get('ok'):
                logger.error('getUpdates error: %s', data)
                time.sleep(5)
                continue

            for upd in data.get('result', []):
                offset = upd['update_id'] + 1
                process_update(upd, agent)

        except requests.exceptions.Timeout:
            continue
        except Exception as e:
            logger.error('Polling error: %s', e)
            time.sleep(5)


if __name__ == '__main__':
    run_polling()
