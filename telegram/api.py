"""
telegram/api.py — Thin wrappers around the Telegram Bot API.
All network calls to api.telegram.org are centralised here.
"""

import logging
import requests

from config import TELEGRAM_BOT_TOKEN

logger = logging.getLogger(__name__)

_BASE = f'https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}'


def tg(method: str, **kwargs) -> dict:
    """Raw Telegram API call. Returns parsed JSON or empty dict on error."""
    try:
        r = requests.post(f'{_BASE}/{method}', json=kwargs, timeout=15)
        return r.json()
    except Exception as e:
        logger.error('Telegram API error (%s): %s', method, e)
        return {}


def send(chat_id, text: str, reply_markup=None, parse_mode: str = 'HTML') -> dict:
    kwargs = {
        'chat_id':                  chat_id,
        'text':                     text,
        'parse_mode':               parse_mode,
        'disable_web_page_preview': True,
    }
    if reply_markup:
        kwargs['reply_markup'] = reply_markup
    return tg('sendMessage', **kwargs)


def edit_msg(chat_id, message_id: int, text: str, reply_markup=None) -> dict:
    kwargs = {
        'chat_id':                  chat_id,
        'message_id':               message_id,
        'text':                     text,
        'parse_mode':               'HTML',
        'disable_web_page_preview': True,
    }
    if reply_markup is not None:
        kwargs['reply_markup'] = reply_markup
    return tg('editMessageText', **kwargs)


def delete_msg(chat_id, message_id: int):
    tg('deleteMessage', chat_id=chat_id, message_id=message_id)


def answer_cb(callback_query_id: str, text: str = '', show_alert: bool = False):
    tg('answerCallbackQuery',
       callback_query_id=callback_query_id,
       text=text,
       show_alert=show_alert)


def send_action(chat_id, action: str = 'typing'):
    tg('sendChatAction', chat_id=chat_id, action=action)


def send_to_channel(text: str, channel_id: str) -> bool:
    """Send a message directly to a channel. Returns True on success."""
    resp = requests.post(
        f'{_BASE}/sendMessage',
        json={
            'chat_id':                  channel_id,
            'text':                     text,
            'parse_mode':               'HTML',
            'disable_web_page_preview': True,
        },
        timeout=15,
    )
    data = resp.json()
    if data.get('ok'):
        logger.info('Sent to channel %s (msg_id=%s)', channel_id, data['result']['message_id'])
        return True
    logger.error('Telegram channel send error: %s', data.get('description'))
    return False
