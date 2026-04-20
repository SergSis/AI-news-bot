"""
telegram/keyboards.py — Inline keyboard builders for the Telegram bot.
"""


def main_kb() -> dict:
    return {'inline_keyboard': [
        [{'text': '📰 Новости сейчас',   'callback_data': 'cmd_news'}],
        [
            {'text': '📊 Дайджест',          'callback_data': 'cmd_digest'},
            {'text': '➕ Добавить источник', 'callback_data': 'cmd_add_source'},
        ],
        [
            {'text': '⚙️ Статус системы',   'callback_data': 'cmd_status'},
            {'text': '🧹 Очистить чат',      'callback_data': 'cmd_clear'},
        ],
    ]}


def cancel_add_source_kb() -> dict:
    return {'inline_keyboard': [[
        {'text': '❌ Отмена', 'callback_data': 'cmd_cancel_add_source'}
    ]]}


def approve_kb(key: str) -> dict:
    return {'inline_keyboard': [[
        {'text': '✅ Опубликовать', 'callback_data': f'approve_{key}'},
        {'text': '✏️ Переписать',   'callback_data': f'rewrite_{key}'},
        {'text': '❌ Отменить',     'callback_data': f'cancel_{key}'},
    ]]}
