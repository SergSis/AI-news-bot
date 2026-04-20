"""
telegram/handlers.py — All message and callback_query handlers for the bot.
"""

import logging
import threading
import time

from config import TELEGRAM_USER_ID, CHANNEL_ID, ALLOWED_GROUP_ID
from core.llm_client import chat_complete
from core.news_agent import NewsAgent
from telegram.api import (
    answer_cb, delete_msg, edit_msg, send, send_action, tg,
)
from telegram.content import generate_digest, generate_short_post
from telegram.keyboards import (
    approve_kb, cancel_add_source_kb, main_kb,
)
from utils import html_escape, source_link

logger = logging.getLogger(__name__)

# ── Shared state ───────────────────────────────────────────────────────────────
# Pending drafts awaiting admin approval before publishing
pending_drafts: dict = {}
# Per-chat FSM states (e.g., awaiting source input)
user_states: dict = {}
# Per-chat conversation history for LLM chat mode
chat_history: dict = {}

CHAT_HISTORY_LIMIT = 10
ADMIN_ID = TELEGRAM_USER_ID

_CHAT_SYSTEM = (
    'Ты AI News Bot — умный ассистент, который следит за новостями об ИИ. '
    'Работаешь в Telegram и помогаешь пользователю:\n'
    '- Отвечаешь на вопросы об ИИ, нейросетях, технологиях\n'
    '- Объясняешь термины и концепции простым языком\n'
    '- Помогаешь создавать контент\n'
    '- Анализируешь тренды\n\n'
    'Отвечай кратко (2–4 абзаца), по делу, на отличном русском языке. '
    'Если пользователь хочет посмотреть новости, написать пост или дайджест — '
    'скажи что нужно нажать кнопку в меню. Используй эмодзи умеренно.'
)


def _is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID


# ── Command handlers ───────────────────────────────────────────────────────────

def handle_start(chat_id):
    send(
        chat_id,
        '👋 <b>AI News Bot v2</b>\n\n'
        'Слежу за новостями об ИИ, перевожу на русский и помогаю создавать контент.\n\n'
        '<b>Умею:</b>\n'
        '• Собирать и анализировать новости\n'
        '• Переводить заголовки на русский\n'
        '• Отвечать на вопросы об ИИ\n\n'
        'Выбери действие или просто напиши мне что-нибудь 👇',
        reply_markup=main_kb(),
    )


def handle_status(chat_id, agent: NewsAgent, cb_id: str = None):
    if cb_id:
        answer_cb(cb_id, 'Проверяю...')
    send_action(chat_id)

    try:
        chat_complete([{'role': 'user', 'content': 'ping'}], temperature=0, max_tokens=5)
        llm_status = '✅ LLM работает'
    except Exception as e:
        llm_status = f'❌ LLM: {str(e)[:50]}'

    me = tg('getMe')
    tg_status = f'✅ @{me["result"]["username"]}' if me.get('ok') else '❌ Telegram API'
    hist_len  = len(chat_history.get(chat_id, []))

    send(
        chat_id,
        f'<b>⚙️ Статус системы</b>\n\n'
        f'{tg_status}\n{llm_status}\n\n'
        f'<b>Канал:</b> {CHANNEL_ID}\n'
        f'<b>Расписание:</b> 09:00 МСК\n'
        f'<b>История чата:</b> {hist_len} сообщений',
        reply_markup=main_kb(),
    )


# ── Source management ──────────────────────────────────────────────────────────

def start_adding_source(chat_id, from_id: int):
    if not _is_admin(from_id):
        send(chat_id, '⚠️ Только администратор может добавлять источники.')
        return
    user_states[chat_id] = 'AWAITING_SOURCE_DATA'
    send(
        chat_id,
        '➕ <b>Добавление нового канала</b>\n\n'
        'Пришлите тег канала через <b>@</b>\n'
        'Например: <code>@openai</code>\n\n'
        '<i>Интернет-ссылки (RSS) добавлять нельзя.</i>',
        reply_markup=cancel_add_source_kb(),
    )


def process_add_source_input(chat_id, text: str, agent: NewsAgent):
    text = text.strip()
    if not text.startswith('@'):
        send(chat_id, '❌ Пришлите тег канала через @ (например, @username).')
        return

    handle = text.replace('@', '').strip()
    if not handle:
        send(chat_id, '❌ Пустой тег.')
        return

    url = f'https://t.me/{handle}'
    if agent.add_source(handle, url, 'Telegram'):
        total = len(agent.load_all_feeds())
        send(
            chat_id,
            f'✅ Канал <b>@{handle}</b> добавлен!\nВсего источников: <b>{total}</b>.',
            reply_markup=main_kb(),
        )
    else:
        send(chat_id, f'ℹ️ Канал @{handle} уже был в списке.', reply_markup=main_kb())

    user_states.pop(chat_id, None)


# ── News handlers ──────────────────────────────────────────────────────────────

def handle_news(chat_id, agent: NewsAgent, cb_id: str = None):
    if cb_id:
        answer_cb(cb_id, 'Собираю новые новости...')

    send_action(chat_id)
    init_msg = send(
        chat_id,
        '🕵️‍♂️ <b>Запуск AI-Агентов...</b>\nФильтрую новые события.'
    )
    msg_id = init_msg.get('result', {}).get('message_id')

    try:
        # Запрашиваем новости с момента последнего клика (флаг since_last_check=True)
        raw_data = agent.fetch_news_categorized(since_last_check=True)
        
        # Обновляем время нажатия кнопки СРАЗУ ЖЕ, чтобы отсчет начался заново
        agent.mark_news_checked()

        send_action(chat_id)
        tg_top  = agent.get_relevance_and_summary(raw_data['telegram'], count=5)
        web_top = agent.get_relevance_and_summary(raw_data['web'],      count=5)

        if msg_id:
            edit_msg(chat_id, msg_id, '🤖 <b>Шаг 2:</b> Формирование описаний...')

        sections = [
            ('📱 <b>ТОП НОВОСТЕЙ ИЗ TELEGRAM</b>',                       tg_top),
            ('🌐 <b>ТОП НОВОСТЕЙ ИЗ WEB (TechCrunch, ArXiv и др.)</b>', web_top),
        ]

        buffer = '<b>🚀 ГЛАВНЫЕ НОВОСТИ ИИ</b>\n' + '─' * 20 + '\n\n'

        for section_title, news_list in sections:
            buffer += f'{section_title}\n\n'

            if not news_list:
                buffer += '<i>Новостей не найдено</i>\n\n'
                continue

            for item in news_list:
                is_tg = item.get('is_telegram', False)
                send_action(chat_id)
                desc      = agent.describe_news(item['title'], item['summary'], is_tg)
                title_ru  = html_escape(desc.get('title',     item['title']))
                summary   = html_escape(desc.get('summary',   ''))
                full_text = html_escape(desc.get('full_text', ''))

                # Защита: если это WEB, а LLM ошиблась и засунула текст в summary
                if not is_tg and summary and not full_text:
                    full_text = summary
                    summary = ''

                entry = f'🔥 <b>{title_ru}</b>\n'
                
                # Показываем курсив ТОЛЬКО для Telegram
                if is_tg and summary:
                    entry += f'📝 <i>{summary}</i>\n\n'
                
                # Показываем обычный текст
                if full_text:
                    entry += f'{full_text}\n'
                
                entry += f'{source_link(item["link"])}\n\n'

                if len(buffer) + len(entry) > 4000:
                    send(chat_id, buffer)
                    buffer = ''

                buffer += entry

            buffer += '─' * 15 + '\n\n'

        if buffer.strip():
            send(chat_id, buffer, reply_markup=main_kb())

        if msg_id:
            delete_msg(chat_id, msg_id)

    except Exception as e:
        logger.error('handle_news error: %s', e)
        send(chat_id, f'❌ Ошибка при анализе: {e}', reply_markup=main_kb())


def handle_post(chat_id, agent: NewsAgent, cb_id: str = None, news_idx: int = None):
    if cb_id:
        answer_cb(cb_id, 'Генерирую пост...')
    send_action(chat_id)
    send(chat_id, '✍️ Генерирую пост...')

    try:
        news = agent.fetch_news(hours_back=24) or agent.fetch_news(hours_back=72)
        if not news:
            send(chat_id, '😔 Новостей не найдено.', reply_markup=main_kb())
            return

        selected = [news[news_idx]] if (news_idx is not None and 0 <= news_idx < len(news)) else news
        send_action(chat_id)
        post_text = generate_short_post(selected)

        key = str(int(time.time()))
        pending_drafts[key] = post_text
        preview = html_escape(post_text[:3500])

        send(
            chat_id,
            f'<b>✍️ Готовый пост:</b>\n\n{preview}\n\n<i>Опубликовать в {CHANNEL_ID}?</i>',
            reply_markup=approve_kb(key),
        )
    except Exception as e:
        logger.error('handle_post error: %s', e)
        send(chat_id, f'❌ Ошибка: {html_escape(str(e))}', reply_markup=main_kb())


def handle_digest(chat_id, agent: NewsAgent, cb_id: str = None):
    if cb_id:
        answer_cb(cb_id, 'Готовлю большой недельный дайджест...')
    send_action(chat_id)
    init_msg = send(chat_id, '⌛ <b>Шаг 1: Сбор новостей за 7 дней...</b>')
    msg_id = init_msg.get('result', {}).get('message_id')

    try:
        raw_data = agent.fetch_news_categorized(hours_back=168, only_today=False)
        all_news = raw_data['telegram'] + raw_data['web']

        if not all_news:
            if msg_id:
                edit_msg(chat_id, msg_id, '😔 За неделю новостей не найдено.')
            return

        top_15 = agent.get_relevance_and_summary(all_news, count=15)
        if msg_id:
            edit_msg(chat_id, msg_id, '📝 <b>Шаг 2: Анализ ТОП-15 новостей...</b>')

        buffer = '<b>📅 НЕДЕЛЬНЫЙ АЙ-ДАЙДЖЕСТ (ТОП-15)</b>\n' + '─' * 20 + '\n\n'

        for i, item in enumerate(top_15, 1):
            if msg_id and i % 3 == 0:
                edit_msg(chat_id, msg_id, f'🤖 Обрабатываю новость {i} из 15...')

            is_tg = item.get('is_telegram', False)
            send_action(chat_id)
            ai = agent.describe_news(item['title'], item['summary'], is_tg)
            
            title_ru  = html_escape(ai.get("title", item["title"]))
            summary   = html_escape(ai.get("summary", ""))
            full_text = html_escape(ai.get("full_text", ""))

            # Защита для WEB
            if not is_tg and summary and not full_text:
                full_text = summary
                summary = ''

            entry = f'{i}. 🔥 <b>{title_ru}</b>\n'
            
            # Курсив ТОЛЬКО для Telegram
            if is_tg and summary:
                entry += f'🎯 <i>{summary}</i>\n\n'
            
            if full_text:
                entry += f'{full_text}\n'
                
            entry += f'{source_link(item["link"])}\n\n'

            if len(buffer) + len(entry) > 3900:
                send(chat_id, buffer)
                buffer = ''

            buffer += entry

        if msg_id:
            delete_msg(chat_id, msg_id)

        if buffer.strip():
            send(chat_id, buffer, reply_markup=main_kb())

    except Exception as e:
        logger.error('handle_digest error: %s', e)
        send(chat_id, f'❌ Ошибка: {e}', reply_markup=main_kb())


# ── Publish flow ───────────────────────────────────────────────────────────────

def handle_approve(chat_id, msg_id: int, key: str, cb_id: str, agent: NewsAgent):
    answer_cb(cb_id, 'Публикую...')
    post_text = pending_drafts.pop(key, None)
    if not post_text:
        edit_msg(chat_id, msg_id, '❌ Пост не найден (устарел или уже опубликован).')
        return

    ok = agent.send_telegram(post_text, chat_id=CHANNEL_ID)
    if ok:
        edit_msg(chat_id, msg_id, f'✅ Пост опубликован в {CHANNEL_ID}!')
    else:
        edit_msg(chat_id, msg_id, '❌ Не удалось опубликовать. Проверьте логи.')
    send(chat_id, 'Что-то ещё?', reply_markup=main_kb())


def handle_rewrite(chat_id, key: str, cb_id: str, agent: NewsAgent):
    answer_cb(cb_id, 'Переписываю...')
    pending_drafts.pop(key, None)
    threading.Thread(target=handle_post, args=(chat_id, agent), daemon=True).start()


def handle_cancel(chat_id, msg_id: int, key: str, cb_id: str):
    answer_cb(cb_id, 'Отменено')
    pending_drafts.pop(key, None)
    edit_msg(chat_id, msg_id, '❌ Публикация отменена.')
    send(chat_id, 'Что-то ещё?', reply_markup=main_kb())


# ── LLM chat ───────────────────────────────────────────────────────────────────

def handle_chat(chat_id, user_text: str):
    send_action(chat_id)

    history = chat_history.setdefault(chat_id, [])
    history.append({'role': 'user', 'content': user_text})

    if len(history) > CHAT_HISTORY_LIMIT:
        chat_history[chat_id] = history[-CHAT_HISTORY_LIMIT:]

    try:
        messages  = [{'role': 'system', 'content': _CHAT_SYSTEM}] + chat_history[chat_id]
        response  = chat_complete(messages=messages, temperature=0.8, max_tokens=2000)
        chat_history[chat_id].append({'role': 'assistant', 'content': response})
        send(chat_id, html_escape(response), reply_markup=main_kb())
    except Exception as e:
        logger.error('handle_chat error: %s', e)
        send(chat_id, '😔 Не удалось получить ответ. Попробуйте ещё раз.', reply_markup=main_kb())


# ── Update dispatcher ──────────────────────────────────────────────────────────


def process_update(update: dict, agent: NewsAgent):
    """Route a Telegram update to the appropriate handler (group only)."""
    
    # Определяем, откуда пришло сообщение
    msg = update.get('message') or update.get('callback_query', {}).get('message')
    if not msg:
        return
        
    chat_id = msg['chat']['id']

    # ПРОВЕРКА: Если бот добавлен в другую группу или пишет кто-то в личку - игнорируем
    if chat_id != ALLOWED_GROUP_ID:
        # Можно даже отправить лог, если кто-то чужой пытается использовать бота
        return

    try:
        if 'callback_query' in update:
            _handle_callback(update['callback_query'], agent)
        elif 'message' in update:
            _handle_message(update['message'], agent)
    except Exception as e:
        logger.error('process_update error: %s', e)

def _handle_callback(cq: dict, agent: NewsAgent):
    cb_id   = cq['id']
    data    = cq.get('data', '')
    chat_id = cq['message']['chat']['id']
    from_id = cq['from']['id']
    msg_id  = cq['message']['message_id']

    if data == 'cmd_add_source':
        answer_cb(cb_id)
        start_adding_source(chat_id, from_id)

    elif data == 'cmd_cancel_add_source':
        answer_cb(cb_id, 'Отменено')
        user_states.pop(chat_id, None)
        edit_msg(chat_id, msg_id, '❌ Добавление источника отменено.')
        send(chat_id, 'Возврат в главное меню 👇', reply_markup=main_kb())

    elif data == 'cmd_news':
        threading.Thread(
            target=handle_news, args=(chat_id, agent, cb_id), daemon=True
        ).start()

    elif data == 'cmd_digest':
        threading.Thread(
            target=handle_digest, args=(chat_id, agent, cb_id), daemon=True
        ).start()

    elif data == 'cmd_status':
        threading.Thread(
            target=handle_status, args=(chat_id, agent, cb_id), daemon=True
        ).start()

    elif data == 'cmd_clear':
        chat_history.pop(chat_id, None)
        answer_cb(cb_id, 'История очищена')
        send(chat_id, '🧹 История очищена.', reply_markup=main_kb())

    elif data.startswith('approve_'):
        if not _is_admin(from_id):
            answer_cb(cb_id, '⚠️ Только админ может публиковать в канал!', show_alert=True)
            return
        key = data[len('approve_'):]
        threading.Thread(
            target=handle_approve, args=(chat_id, msg_id, key, cb_id, agent), daemon=True
        ).start()

    elif data.startswith('rewrite_'):
        if not _is_admin(from_id):
            answer_cb(cb_id, '⚠️ Только админ может переписывать!', show_alert=True)
            return
        key = data[len('rewrite_'):]
        threading.Thread(
            target=handle_rewrite, args=(chat_id, key, cb_id, agent), daemon=True
        ).start()

    elif data.startswith('cancel_'):
        if not _is_admin(from_id):
            answer_cb(cb_id, '⚠️ Только админ может отменять!', show_alert=True)
            return
        key = data[len('cancel_'):]
        handle_cancel(chat_id, msg_id, key, cb_id)

    elif data.startswith('post_about_'):
        idx = int(data[len('post_about_'):])
        answer_cb(cb_id, 'Пишу пост...')
        threading.Thread(
            target=handle_post, args=(chat_id, agent, None, idx), daemon=True
        ).start()

    else:
        answer_cb(cb_id)


def _handle_message(msg: dict, agent: NewsAgent):
    chat_id = msg['chat']['id']
    from_id = msg.get('from', {}).get('id')
    text    = msg.get('text', '').strip()

    # FSM: waiting for source URL input
    if user_states.get(chat_id) == 'AWAITING_SOURCE_DATA' and _is_admin(from_id):
        process_add_source_input(chat_id, text, agent)
        return

    if text in ('/start', '/menu'):
        user_states.pop(chat_id, None)
        handle_start(chat_id)
    elif text == '/news':
        threading.Thread(target=handle_news, args=(chat_id, agent), daemon=True).start()
    elif text:
        threading.Thread(target=handle_chat, args=(chat_id, text), daemon=True).start()
