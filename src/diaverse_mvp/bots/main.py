from __future__ import annotations

import asyncio
import logging
from typing import Optional

from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from .. import db, settings
from ..moderation import handle_soft_moderation, is_admin as tg_is_admin


def _allowed_chat(message: Message) -> bool:
    # If allow-list is empty -> allow everywhere.
    if not settings.TELEGRAM_ALLOWED_CHAT_IDS:
        return True
    chat_id = str(message.chat.id)
    return chat_id in settings.TELEGRAM_ALLOWED_CHAT_IDS


def _kb_snippet(text: str, limit: int = 280) -> str:
    t = (text or "").strip().replace("\n", " ")
    if len(t) > limit:
        return t[:limit].rstrip() + "…"
    return t


# -------- Panel keyboards (Support bot) --------

def _panel_main_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="🆘 SOS", callback_data="panel:sos")
    kb.button(text="📖 GAID", callback_data="panel:gaid")
    kb.adjust(2)
    return kb.as_markup()


def _panel_support_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="🆘 Создать тикет", callback_data="panel:support:create")
    kb.button(text="📌 Мои тикеты", callback_data="panel:support:my")
    kb.button(text="📎 Как оформить", callback_data="panel:support:how")
    kb.button(text="⬅️ Назад", callback_data="panel:back")
    kb.adjust(2, 1, 1)
    return kb.as_markup()


def _panel_qa_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="🔎 Задать вопрос", callback_data="panel:qa:ask")
    kb.button(text="⭐ Популярные темы", callback_data="panel:qa:topics")
    kb.button(text="ℹ️ Как пользоваться", callback_data="panel:qa:how")
    kb.button(text="⬅️ Назад", callback_data="panel:back")
    kb.adjust(2, 1, 1)
    return kb.as_markup()


def _panel_qa_topics_kb():
    kb = InlineKeyboardBuilder()
    topics = settings.qa_quick_topics()[:10]
    for i, (label, _q) in enumerate(topics):
        kb.button(text=label, callback_data=f"panel:qa:topic:{i}")
    kb.button(text="⬅️ Назад", callback_data="panel:gaid")
    kb.adjust(2)
    return kb.as_markup()


# -------- QA bot --------

def build_qa_dispatcher() -> Dispatcher:
    router = Router()

    @router.message(Command("start"))
    async def start(message: Message) -> None:
        if not _allowed_chat(message):
            return
        await message.answer(
            "Привет! Я QA-бот Diaverse.\n"
            "Команда: /qa <вопрос> — поиск ответа в базе знаний."
        )

    @router.message(Command("whereami"))
    async def whereami(message: Message) -> None:
        if not _allowed_chat(message):
            return
        await message.answer(
            f"chat_id={message.chat.id}\n"
            f"user_id={getattr(message.from_user, 'id', None)}"
        )

    @router.message(Command("qa"))
    async def qa(message: Message) -> None:
        if not _allowed_chat(message):
            return

        text = (message.text or "").strip()
        parts = text.split(maxsplit=1)
        query = parts[1].strip() if len(parts) > 1 else ""
        if not query:
            await message.answer("Использование: /qa <вопрос>\nПример: /qa что такое Diaverse?")
            return

        results = await asyncio.to_thread(db.search_kb, query, 3)
        if not results:
            await message.answer("Не нашёл в базе знаний. Попробуй переформулировать запрос.")
            return

        lines = []
        for i, r in enumerate(results, start=1):
            title = (r.get("title", "") or "").strip()
            snippet = _kb_snippet(r.get("content", ""))
            lines.append(f"{i}) {title}\n{snippet}")

        msg = "\n\n".join(lines)
        if len(msg) > settings.MAX_MESSAGE_CHARS:
            msg = msg[: settings.MAX_MESSAGE_CHARS - 1] + "…"
        await message.answer(msg)

    dp = Dispatcher()
    dp.include_router(router)
    return dp


# -------- Support bot (tickets + panel + soft moderation) --------

def build_support_dispatcher() -> Dispatcher:
    router = Router()

    @router.message(Command("start"))
    async def start(message: Message) -> None:
        if not _allowed_chat(message):
            return
        await message.answer(
            "Привет! Я Support-бот Diaverse.\n"
            "Команда: /support <сообщение> — создать тикет.\n"
            "Админам: /panel — отправить панель кнопок (SOS/GAID)."
        )

    @router.message(Command("whereami"))
    async def whereami(message: Message) -> None:
        if not _allowed_chat(message):
            return
        await message.answer(
            f"chat_id={message.chat.id}\n"
            f"user_id={getattr(message.from_user, 'id', None)}"
        )

    @router.message(Command("support"))
    async def support(message: Message) -> None:
        if not _allowed_chat(message):
            return

        text = (message.text or "").strip()
        parts = text.split(maxsplit=1)
        body = parts[1].strip() if len(parts) > 1 else ""
        if not body:
            await message.answer("Использование: /support <сообщение>\nПример: /support не работает вход")
            return

        ticket_id = await asyncio.to_thread(
            db.create_ticket,
            getattr(message.from_user, "id", None),
            message.chat.id,
            body[:2000],
            {"username": getattr(message.from_user, "username", None), "source": "command"},
        )
        await message.answer(f"✅ Тикет создан: #{ticket_id}. Мы ответим как можно быстрее.")

    @router.message(Command("panel"))
async def panel(message: Message) -> None:
    if not _allowed_chat(message):
        return
    if message.chat.type not in ("group", "supergroup"):
        await message.answer("Команда /panel работает только в группах.")
        return
    if not message.from_user:
        return

    # Only admins can create/refresh the pinned panel
    if not await tg_is_admin(message.bot, message.chat.id, message.from_user.id):
        await message.answer("Эта команда доступна только администраторам чата.")
        return

    panel_text = "📌 Панель Diaverse\nВыберите раздел:"

    # 1) Try to update existing pinned panel (no extra messages)
    try:
        chat = await message.bot.get_chat(message.chat.id)
        pinned = getattr(chat, "pinned_message", None)
        if pinned and getattr(pinned, "message_id", None):
            me = await message.bot.get_me()
            from_user = getattr(pinned, "from_user", None)
            pinned_text = (getattr(pinned, "text", None) or getattr(pinned, "caption", None) or "").strip()

            # Update only if the pinned message belongs to this bot and looks like our panel
            if from_user and getattr(from_user, "id", None) == me.id and "Панель Diaverse" in pinned_text:
                try:
                    await message.bot.edit_message_text(
                        chat_id=message.chat.id,
                        message_id=pinned.message_id,
                        text=panel_text,
                        reply_markup=_panel_main_kb(),
                    )
                    await message.answer("✅ Панель обновлена (закреплённое сообщение обновлено).")
                    return
                except Exception:
                    # Editing text can fail (например, слишком старое сообщение). Пробуем обновить только кнопки.
                    try:
                        await message.bot.edit_message_reply_markup(
                            chat_id=message.chat.id,
                            message_id=pinned.message_id,
                            reply_markup=_panel_main_kb(),
                        )
                        await message.answer("✅ Панель обновлена (кнопки обновлены).")
                        return
                    except Exception:
                        pass
    except Exception:
        # If we can't read pinned message (permissions) we'll just send a new one
        pass

    # 2) Fallback: send a new panel message and pin it (may replace existing pinned message)
    sent = await message.answer(panel_text, reply_markup=_panel_main_kb())

    try:
        await message.bot.pin_chat_message(
            chat_id=message.chat.id,
            message_id=sent.message_id,
            disable_notification=True,
        )
        await message.answer("✅ Панель закреплена.")
    except Exception:
        await message.answer("ℹ️ Я не смог закрепить панель (нет прав). Закрепите это сообщение вручную.")


    @router.callback_query()
    async def panel_callbacks(query: CallbackQuery) -> None:
        if not query.message:
            return
        if not _allowed_chat(query.message):
            return

        data = (query.data or "").strip()
        if not data.startswith("panel:"):
            return

        await query.answer()

        # Navigation
        if data == "panel:back":
            await query.message.edit_text("📌 Панель Diaverse\nВыберите раздел:", reply_markup=_panel_main_kb())
            return
        if data == "panel:sos":
            await query.message.edit_text("🆘 Support меню:", reply_markup=_panel_support_kb())
            return
        if data == "panel:gaid":
            await query.message.edit_text("📖 GAID (QA) меню:", reply_markup=_panel_qa_kb())
            return

        # Support submenu
        if data == "panel:support:how":
            await query.message.edit_text(
                "📎 Как оформить обращение\n"
                "1) Что случилось (кратко)\n"
                "2) Когда (примерное время)\n"
                "3) Ваш ник/ID (если есть)\n"
                "4) Скрин/видео (по возможности)\n\n"
                "Нажмите «Создать тикет» и ответьте одним сообщением.",
                reply_markup=_panel_support_kb(),
            )
            return
        if data == "panel:support:create":
            if not query.from_user:
                return
            await asyncio.to_thread(db.set_pending_action, query.message.chat.id, query.from_user.id, "support_ticket", {})
            await query.message.answer(
                "📝 Опишите проблему одним сообщением (ответьте *реплаем* на это сообщение).",
                parse_mode="Markdown",
            )
            return
        if data == "panel:support:my":
            if not query.from_user:
                return
            rows = await asyncio.to_thread(db.list_tickets_for_user, query.message.chat.id, query.from_user.id, 10)
            if not rows:
                await query.message.answer("У вас пока нет тикетов в этом чате.")
                return
            lines = [f"#{r['id']} • {str(r['created_at'])[:19]} • {r['status']}" for r in rows]
            await query.message.answer("Ваши последние тикеты:\n" + "\n".join(lines))
            return

        # QA submenu
        if data == "panel:qa:how":
            await query.message.edit_text(
                "ℹ️ Как пользоваться GAID (QA)\n"
                "— Нажмите «Задать вопрос» и ответьте одним сообщением\n"
                "— Или выберите тему в «Популярные темы»\n\n"
                "Бот покажет 1–3 наиболее подходящих фрагмента из базы знаний.",
                reply_markup=_panel_qa_kb(),
            )
            return
        if data == "panel:qa:ask":
            if not query.from_user:
                return
            await asyncio.to_thread(db.set_pending_action, query.message.chat.id, query.from_user.id, "qa_question", {})
            await query.message.answer(
                "🔎 Напишите ваш вопрос одним сообщением (ответьте *реплаем* на это сообщение).",
                parse_mode="Markdown",
            )
            return
        if data == "panel:qa:topics":
            await query.message.edit_text("⭐ Популярные темы:", reply_markup=_panel_qa_topics_kb())
            return
        if data.startswith("panel:qa:topic:"):
            try:
                idx = int(data.split("panel:qa:topic:", 1)[1])
            except Exception:
                return
            topics = settings.qa_quick_topics()
            if idx < 0 or idx >= len(topics):
                return
            qtext = topics[idx][1]

            results = await asyncio.to_thread(db.search_kb, qtext, 3)
            if not results:
                await query.message.answer("Не нашёл в базе знаний по этой теме.")
                return

            lines = []
            for i, r in enumerate(results, start=1):
                title = (r.get("title", "") or "").strip()
                snippet = _kb_snippet(r.get("content", ""))
                lines.append(f"{i}) {title}\n{snippet}")

            msg = "\n\n".join(lines)
            if len(msg) > settings.MAX_MESSAGE_CHARS:
                msg = msg[: settings.MAX_MESSAGE_CHARS - 1] + "…"
            await query.message.answer(msg)
            return

    @router.message()
    async def pending_or_moderation(message: Message) -> None:
        # 1) Handle pending actions from the panel (QA ask / support create).
        if not _allowed_chat(message):
            return
        if not message.from_user or message.from_user.is_bot:
            return
        if message.chat.type not in ("group", "supergroup"):
            return

        text = (message.text or message.caption or "").strip()
        if not text or text.startswith("/"):
            return

        pending = await asyncio.to_thread(db.pop_pending_action, message.chat.id, message.from_user.id, 20)
        if pending:
            action = pending.get("action")
            if action == "support_ticket":
                ticket_id = await asyncio.to_thread(
                    db.create_ticket,
                    getattr(message.from_user, "id", None),
                    message.chat.id,
                    text[:2000],
                    {"username": getattr(message.from_user, "username", None), "source": "panel"},
                )
                await message.reply(f"✅ Тикет создан: #{ticket_id}.")
                return

            if action == "qa_question":
                results = await asyncio.to_thread(db.search_kb, text, 3)
                if not results:
                    await message.reply("Не нашёл в базе знаний. Попробуйте переформулировать вопрос.")
                    return
                lines = []
                for i, r in enumerate(results, start=1):
                    title = (r.get("title", "") or "").strip()
                    snippet = _kb_snippet(r.get("content", ""))
                    lines.append(f"{i}) {title}\n{snippet}")

                msg = "\n\n".join(lines)
                if len(msg) > settings.MAX_MESSAGE_CHARS:
                    msg = msg[: settings.MAX_MESSAGE_CHARS - 1] + "…"
                await message.reply(msg)
                return

        # 2) If no pending action, run soft moderation (warn/mute)
        await handle_soft_moderation(bot=message.bot, message=message)

    dp = Dispatcher()
    dp.include_router(router)
    return dp


async def _run_one(token: str, dispatcher: Dispatcher, name: str) -> None:
    bot = Bot(token=token)
    logging.info("Starting %s polling…", name)
    await dispatcher.start_polling(bot)


async def main() -> None:
    logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL, logging.INFO))
    db.init_db()

    tasks = []
    if settings.TELEGRAM_QA_BOT_TOKEN:
        tasks.append(_run_one(settings.TELEGRAM_QA_BOT_TOKEN, build_qa_dispatcher(), "QA bot"))
    if settings.TELEGRAM_SUPPORT_BOT_TOKEN:
        tasks.append(_run_one(settings.TELEGRAM_SUPPORT_BOT_TOKEN, build_support_dispatcher(), "Support bot"))

    if not tasks:
        raise RuntimeError("No Telegram bot tokens set. Provide TELEGRAM_QA_BOT_TOKEN and/or TELEGRAM_SUPPORT_BOT_TOKEN.")

    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())
