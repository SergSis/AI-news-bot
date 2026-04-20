"""
config.py — Centralized configuration for AI News Agent.
All env vars and path constants are defined here.
"""

import os
from dotenv import load_dotenv

load_dotenv('/opt/ai-news-agent/.env')

# ── Telegram ───────────────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
TELEGRAM_USER_ID   = int(os.getenv('TELEGRAM_USER_ID', '0'))
CHANNEL_ID         = os.getenv('CHANNEL_ID', '')
ALLOWED_GROUP_ID = int(os.getenv('ALLOWED_GROUP_ID', '0'))


# ── LLM ───────────────────────────────────────────────────────────────────────
OPENAI_API_KEY    = os.getenv('OPENAI_API_KEY', '')
OPENROUTER_API_KEY = os.getenv('OPENROUTER_API_KEY', '')

OPENAI_MODEL    = 'gpt-4o-mini'          # model name for direct OpenAI API
FALLBACK_MODEL  = 'anthropic/claude-3-haiku'  # model name for OpenRouter
OPENROUTER_BASE = 'https://openrouter.ai/api/v1'

# ── LinkedIn ───────────────────────────────────────────────────────────────────
LINKEDIN_CLIENT_ID     = os.getenv('LINKEDIN_CLIENT_ID', '')
LINKEDIN_CLIENT_SECRET = os.getenv('LINKEDIN_CLIENT_SECRET', '')
LINKEDIN_REDIRECT_URI  = os.getenv(
    'LINKEDIN_REDIRECT_URI',
    'https://ai.colliecore.com/linkedin/callback'
)

# ── Notion ────────────────────────────────────────────────────────────────────
NOTION_TOKEN = os.getenv('NOTION_TOKEN', '')

# ── File paths ────────────────────────────────────────────────────────────────
DATA_DIR         = '/opt/ai-news-agent/data'
SOURCES_FILE     = f'{DATA_DIR}/sources.json'
LAST_CHECK_FILE  = f'{DATA_DIR}/last_check.txt'
SCHEDULE_FILE    = f'{DATA_DIR}/scheduled_posts.json'
LINKEDIN_TOKENS  = f'{DATA_DIR}/linkedin_tokens.json'

# ── Log paths ─────────────────────────────────────────────────────────────────
LOG_BOT       = '/var/log/ai-news-bot.log'
LOG_AGENT     = '/var/log/ai-news-agent.log'
LOG_SCHEDULER = '/var/log/ai-news-scheduler.log'

# ── Notion database IDs ───────────────────────────────────────────────────────
IDEAS_DB_ID        = '76981882-d042-4ec1-8288-00325f74c799'
IDEAS_DS_ID        = '788c8967-5122-4c1f-9f8c-a4ecf35d9e50'
CONTENT_PLAN_DB_ID = '9bb728cd-e2d6-4690-9c38-4eb1708949b8'
CONTENT_PLAN_DS_ID = '9c0f73be-f6f2-4613-bef0-629a0f2d419b'
CONTENT_PLAN_URL   = 'https://www.notion.so/9bb728cde2d646909c384eb1708949b8'

# ── Notion field constraints ───────────────────────────────────────────────────
VALID_TOPICS  = ['AI-стратегия', 'Инструменты', 'Образование', 'Кейсы', 'Личное']
VALID_FORMATS = ['Text', 'Carousel', 'Poll', 'Video', 'Link']
