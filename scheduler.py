#!/usr/bin/env python3
"""
scheduler.py — Runs NewsAgent on a schedule (09:00 MSK) and drains the
delayed-post queue written by the Mini App every 30 seconds.
"""

import json
import logging
import os
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import schedule

os.environ['TZ'] = 'Europe/Moscow'
time.tzset()

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_USER_ID, SCHEDULE_FILE
from core.news_agent import NewsAgent
from telegram.api import send_to_channel

# ── Logging ────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('/var/log/ai-news-scheduler.log'),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

_MSK = ZoneInfo('Europe/Moscow')


# ── Agent factory ──────────────────────────────────────────────────────────────

def _create_agent() -> NewsAgent:
    return NewsAgent(
        telegram_token=TELEGRAM_BOT_TOKEN,
        user_id=str(TELEGRAM_USER_ID),
    )


# ── Scheduled news job ─────────────────────────────────────────────────────────

def run_news_job(label: str):
    logger.info('=== Running scheduled job: %s ===', label)
    try:
        agent = _create_agent()
        agent.run()
    except Exception as e:
        logger.error('Scheduled job %s failed: %s', label, e)


# ── Delayed-post queue ─────────────────────────────────────────────────────────

def _load_tasks() -> list:
    try:
        if os.path.exists(SCHEDULE_FILE):
            with open(SCHEDULE_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception as e:
        logger.warning('_load_tasks error: %s', e)
    return []


def _save_tasks(tasks: list):
    try:
        os.makedirs(os.path.dirname(SCHEDULE_FILE), exist_ok=True)
        with open(SCHEDULE_FILE, 'w', encoding='utf-8') as f:
            json.dump(tasks, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error('_save_tasks error: %s', e)


def process_scheduled_posts():
    """Send any pending posts whose publish_at time has arrived."""
    tasks = _load_tasks()
    if not tasks:
        return

    now     = datetime.now(_MSK)
    changed = False

    for task in tasks:
        if task.get('status') != 'pending':
            continue

        try:
            publish_at = datetime.fromisoformat(task['publish_at'])
            if publish_at.tzinfo is None:
                publish_at = publish_at.replace(tzinfo=_MSK)
        except Exception as e:
            logger.warning('Invalid publish_at for task %s: %s', task.get('id'), e)
            task['status'] = 'error'
            changed = True
            continue

        if now >= publish_at:
            logger.info(
                'Processing scheduled task %s (publish_at=%s)', task.get('id'), publish_at
            )
            channel = task.get('channel_id', '@ai_is_you')
            ok = send_to_channel(task['text'], channel)
            task['status']       = 'sent' if ok else 'error'
            task['processed_at'] = now.isoformat()
            changed = True

    if changed:
        _save_tasks(tasks)


# ── Entry point ────────────────────────────────────────────────────────────────

schedule.every().day.at('09:00').do(run_news_job, '09:00 МСК')

logger.info('Scheduler started. Schedule: 09:00 MSK')
logger.info('Delayed-post queue: checked every 30 seconds')
logger.info('Current MSK time: %s', time.strftime('%H:%M'))

while True:
    try:
        schedule.run_pending()
        process_scheduled_posts()
        time.sleep(30)
    except KeyboardInterrupt:
        logger.info('Scheduler stopped')
        sys.exit(0)
    except Exception as e:
        logger.error('Scheduler loop error: %s', e)
        time.sleep(60)
