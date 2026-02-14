import os

def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        return int(raw)
    except ValueError:
        return default

def database_url() -> str:
    # Prefer DATABASE_URL, but accept common Northflank addon keys too.
    for key in ("DATABASE_URL", "POSTGRES_URI", "EXTERNAL_POSTGRES_URI"):
        val = os.getenv(key, "").strip()
        if val:
            return val
    return ""

TELEGRAM_QA_BOT_TOKEN = os.getenv("TELEGRAM_QA_BOT_TOKEN", "").strip()
TELEGRAM_SUPPORT_BOT_TOKEN = os.getenv("TELEGRAM_SUPPORT_BOT_TOKEN", "").strip()
TELEGRAM_ALLOWED_CHAT_IDS = [
    s.strip() for s in os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",") if s.strip()
]

KB_SOURCE_PATH = os.getenv("KB_SOURCE_PATH", "/app/data/qa_kb.md").strip()

ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "").strip()

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").strip().upper()
MAX_QUERY_CHARS = _get_int("MAX_QUERY_CHARS", 256)
MAX_MESSAGE_CHARS = _get_int("MAX_MESSAGE_CHARS", 1500)

# --- Moderation (soft) ---
MODERATION_ENABLED = os.getenv("MODERATION_ENABLED", "1").strip().lower() in ("1", "true", "yes", "on")
MOD_WARN_LIMIT = _get_int("MOD_WARN_LIMIT", 2)          # warn up to this count
MOD_MUTE_AFTER = _get_int("MOD_MUTE_AFTER", 3)          # mute at/after this count
MOD_MUTE_MINUTES = _get_int("MOD_MUTE_MINUTES", 10)     # mute duration
MOD_RESET_HOURS = _get_int("MOD_RESET_HOURS", 24)       # reset warns after inactivity
MOD_MAX_LINKS = _get_int("MOD_MAX_LINKS", 3)            # spam heuristic
MOD_MAX_REPEATS = _get_int("MOD_MAX_REPEATS", 10)       # repeated char heuristic

# Comma-separated keywords. Keep it minimal by default; customize per community.
MOD_BANNED_WORDS = [
    s.strip().lower() for s in os.getenv("MOD_BANNED_WORDS", "").split(",") if s.strip()
]
# Users to exempt (admins, moderators, bots).
MOD_EXEMPT_USER_IDS = [
    s.strip() for s in os.getenv("MOD_EXEMPT_USER_IDS", "").split(",") if s.strip()
]

# --- QA panel quick topics (for inline menu) ---
# Format: "Label|query,Label|query,..."
# Example: "XDV|XDV,Рейды|рейды,Пасс|Step Pass"
QA_QUICK_TOPICS_RAW = os.getenv("QA_QUICK_TOPICS", "").strip()

def qa_quick_topics() -> list[tuple[str, str]]:
    raw = QA_QUICK_TOPICS_RAW
    if not raw:
        return [
            ("XDV", "XDV"),
            ("Рейды", "рейды"),
            ("Фабрика", "фабрика"),
            ("Пасс", "Step Pass"),
            ("Кланы", "кланы"),
            ("Сундуки", "сундуки"),
        ]
    items: list[tuple[str, str]] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "|" in part:
            label, q = part.split("|", 1)
        else:
            label, q = part, part
        label = label.strip()
        q = q.strip()
        if label and q:
            items.append((label, q))
    return items
