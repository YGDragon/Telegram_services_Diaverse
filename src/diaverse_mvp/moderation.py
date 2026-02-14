from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Tuple

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import ChatPermissions, Message

from . import db, settings


@dataclass(frozen=True)
class ModerationDecision:
    violated: bool
    reason: str = ""


_LINK_RE = re.compile(r"https?://\S+|t\.me/\S+|www\.\S+", re.IGNORECASE)


def _default_banned_words() -> Tuple[str, ...]:
    # Keep the default list short and generic; project owner should customize it.
    return (
        "fuck",
        "shit",
        "сука",
        "бля",
        "бляд",
        "хуй",
    )


def _normalized_text(message: Message) -> str:
    text = (message.text or message.caption or "").strip()
    return text


def detect_violation(message: Message) -> ModerationDecision:
    """Heuristic detection (safe, explainable). No LLM in MVP."""
    text = _normalized_text(message)
    if not text:
        return ModerationDecision(False)

    low = text.lower()

    # 1) Banned words (customizable)
    banned = settings.MOD_BANNED_WORDS or list(_default_banned_words())
    for w in banned:
        if not w:
            continue
        # Word boundary-ish match to reduce false positives
        if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low):
            return ModerationDecision(True, "нецензурная лексика")

    # 2) Spam: too many links
    links = _LINK_RE.findall(text)
    if len(links) >= settings.MOD_MAX_LINKS:
        return ModerationDecision(True, "спам: слишком много ссылок")

    # 3) Spam: repeated characters (e.g., !!!!!!!!!! or aaaaaaaaaaaa)
    # Find the longest run of the same character
    max_run = 1
    run = 1
    prev = ""
    for ch in low:
        if ch == prev:
            run += 1
            max_run = max(max_run, run)
        else:
            run = 1
            prev = ch
    if max_run >= settings.MOD_MAX_REPEATS:
        return ModerationDecision(True, "спам: повторяющиеся символы")

    return ModerationDecision(False)


# --- Admin check cache (reduce API calls) ---
_admin_cache: Dict[Tuple[int, int], Tuple[bool, float]] = {}
_ADMIN_CACHE_TTL_SEC = 300  # 5 minutes


async def is_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    key = (chat_id, user_id)
    now = time.time()
    cached = _admin_cache.get(key)
    if cached and (now - cached[1]) < _ADMIN_CACHE_TTL_SEC:
        return cached[0]

    try:
        member = await bot.get_chat_member(chat_id, user_id)
        ok = member.status in ("administrator", "creator")
    except Exception:
        ok = False

    _admin_cache[key] = (ok, now)
    return ok


def _is_exempt_user(user_id: Optional[int]) -> bool:
    if not user_id:
        return True
    return str(user_id) in set(settings.MOD_EXEMPT_USER_IDS)


def _mute_permissions() -> ChatPermissions:
    # Deny everything. Telegram interprets missing as False; explicit is clearer.
    return ChatPermissions(
        can_send_messages=False,
        can_send_audios=False,
        can_send_documents=False,
        can_send_photos=False,
        can_send_videos=False,
        can_send_video_notes=False,
        can_send_voice_notes=False,
        can_send_polls=False,
        can_send_other_messages=False,
        can_add_web_page_previews=False,
        can_change_info=False,
        can_invite_users=False,
        can_pin_messages=False,
        can_manage_topics=False,
    )


async def handle_soft_moderation(bot: Bot, message: Message) -> None:
    """Warn / mute flow. Call this from a message handler.

    Rules:
    - Only in groups/supergroups
    - Skip bots and admins
    - Escalation: warn -> warn -> mute (default)
    - If mute fails (missing permissions), just warn.
    """
    if not settings.MODERATION_ENABLED:
        return
    if not message.from_user or message.from_user.is_bot:
        return
    if message.chat.type not in ("group", "supergroup"):
        return
    if not message.text and not message.caption:
        return
    if not settings.TELEGRAM_ALLOWED_CHAT_IDS:
        # Allowed everywhere if allowlist empty.
        pass
    else:
        if str(message.chat.id) not in settings.TELEGRAM_ALLOWED_CHAT_IDS:
            return

    user_id = message.from_user.id
    if _is_exempt_user(user_id):
        return

    # Skip admins/creators
    if await is_admin(bot, message.chat.id, user_id):
        return

    decision = detect_violation(message)
    if not decision.violated:
        return

    # Increment warn counter in DB (with auto-reset)
    warns = await db.inc_warning(message.chat.id, user_id, reset_hours=settings.MOD_RESET_HOURS)

    # Warn
    if warns < settings.MOD_MUTE_AFTER:
        await message.reply(
            f"⚠️ Предупреждение ({warns}/{settings.MOD_MUTE_AFTER - 1}): {decision.reason}. "
            f"Пожалуйста, соблюдайте правила чата."
        )
        return

    # Mute (attempt)
    mute_minutes = max(1, settings.MOD_MUTE_MINUTES)
    until = datetime.now(timezone.utc) + timedelta(minutes=mute_minutes)

    try:
        await bot.restrict_chat_member(
            chat_id=message.chat.id,
            user_id=user_id,
            permissions=_mute_permissions(),
            until_date=until,
        )
        await db.set_muted_until(message.chat.id, user_id, until)
        await message.reply(f"🔇 Мьют на {mute_minutes} минут за повторные нарушения ({decision.reason}).")
    except (TelegramForbiddenError, TelegramBadRequest):
        # Bot lacks rights or chat doesn't allow it: fall back to warn.
        await message.reply(
            f"⚠️ Нарушение: {decision.reason}. "
            f"Я не могу выдать мьют (нет прав), поэтому это предупреждение. "
            f"Пожалуйста, соблюдайте правила."
        )
