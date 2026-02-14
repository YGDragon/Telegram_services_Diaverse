from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import psycopg
from psycopg.rows import dict_row

from . import settings


def _connect() -> psycopg.Connection:
    dsn = settings.database_url()
    if not dsn:
        raise RuntimeError("DATABASE_URL is not set (or POSTGRES_URI / EXTERNAL_POSTGRES_URI).")
    conn = psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5)
    # Safety: prevent long-running queries in case of bad inputs.
    with conn.cursor() as cur:
        cur.execute("SET statement_timeout = '5000ms'")
    return conn


def init_db() -> None:
    """Idempotent DB init. Safe to call on every container start."""
    with _connect() as conn, conn.cursor() as cur:
        # KB
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS kb_sections (
                id BIGSERIAL PRIMARY KEY,
                slug TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                search_vector tsvector NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            """
        )
        cur.execute("CREATE INDEX IF NOT EXISTS kb_sections_search_idx ON kb_sections USING GIN(search_vector);")

        # Support tickets
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS support_tickets (
                id BIGSERIAL PRIMARY KEY,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                status TEXT NOT NULL DEFAULT 'open',
                telegram_user_id BIGINT,
                telegram_chat_id BIGINT,
                message_text TEXT NOT NULL,
                meta JSONB NOT NULL DEFAULT '{}'::jsonb
            );
            """
        )
        cur.execute("CREATE INDEX IF NOT EXISTS support_tickets_created_idx ON support_tickets (created_at DESC);")

        # Soft moderation state (warn/mute counters)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS moderation_state (
                chat_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                warns INT NOT NULL DEFAULT 0,
                last_violation_at TIMESTAMPTZ,
                muted_until TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (chat_id, user_id)
            );
            """
        )
        cur.execute("CREATE INDEX IF NOT EXISTS moderation_state_updated_idx ON moderation_state (updated_at DESC);")

        # Pending actions for panel flows (ask QA / create ticket)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS pending_actions (
                chat_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                action TEXT NOT NULL,
                meta JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (chat_id, user_id)
            );
            """
        )

        conn.commit()


def upsert_kb_sections(sections: List[Dict[str, str]]) -> int:
    """Upsert KB sections. Returns count of processed sections."""
    with _connect() as conn, conn.cursor() as cur:
        for s in sections:
            slug = s["slug"]
            title = s["title"]
            content = s["content"]
            text_for_fts = f"{title}\n{content}"
            cur.execute(
                """
                INSERT INTO kb_sections (slug, title, content, search_vector, updated_at)
                VALUES (%s, %s, %s, to_tsvector('simple', %s), now())
                ON CONFLICT (slug) DO UPDATE SET
                  title = EXCLUDED.title,
                  content = EXCLUDED.content,
                  search_vector = EXCLUDED.search_vector,
                  updated_at = now();
                """,
                (slug, title, content, text_for_fts),
            )
        conn.commit()
    return len(sections)


def search_kb(query: str, limit: int = 3) -> List[Dict[str, Any]]:
    query = (query or "").strip()
    if not query:
        return []
    if len(query) > settings.MAX_QUERY_CHARS:
        query = query[: settings.MAX_QUERY_CHARS]

    limit = max(1, min(int(limit or 3), 10))

    # Prefer full-text search.
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT title, content,
                   ts_rank_cd(search_vector, websearch_to_tsquery('simple', %s)) AS rank
            FROM kb_sections
            WHERE search_vector @@ websearch_to_tsquery('simple', %s)
            ORDER BY rank DESC
            LIMIT %s;
            """,
            (query, query, limit),
        )
        rows = cur.fetchall()

    # If FTS returns nothing, fallback to ILIKE for short queries.
    if not rows and len(query) <= 3:
        with _connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT title, content, 0::float AS rank
                FROM kb_sections
                WHERE title ILIKE %s OR content ILIKE %s
                LIMIT %s;
                """,
                (f"%{query}%", f"%{query}%", limit),
            )
            rows = cur.fetchall()

    return list(rows)


def create_ticket(
    telegram_user_id: Optional[int],
    telegram_chat_id: Optional[int],
    message_text: str,
    meta: Optional[Dict[str, Any]] = None,
) -> int:
    meta = meta or {}
    message_text = (message_text or "").strip()
    if not message_text:
        raise ValueError("message_text is empty")
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO support_tickets (telegram_user_id, telegram_chat_id, message_text, meta)
            VALUES (%s, %s, %s, %s)
            RETURNING id;
            """,
            (telegram_user_id, telegram_chat_id, message_text, json.dumps(meta)),
        )
        ticket_id = cur.fetchone()["id"]
        conn.commit()
    return int(ticket_id)


def list_tickets(limit: int = 50) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit or 50), 200))
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, created_at, status, telegram_user_id, telegram_chat_id, message_text, meta
            FROM support_tickets
            ORDER BY created_at DESC
            LIMIT %s;
            """,
            (limit,),
        )
        return list(cur.fetchall())


def list_tickets_for_user(chat_id: int, user_id: int, limit: int = 10) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit or 10), 50))
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, created_at, status, telegram_user_id, telegram_chat_id, message_text, meta
            FROM support_tickets
            WHERE telegram_chat_id = %s AND telegram_user_id = %s
            ORDER BY created_at DESC
            LIMIT %s;
            """,
            (chat_id, user_id, limit),
        )
        return list(cur.fetchall())


# --- Moderation helpers ---


def inc_warning(chat_id: int, user_id: int, reset_hours: int = 24) -> int:
    """Increment warning counter with time-based reset. Returns current warns."""
    reset_hours = max(1, int(reset_hours or 24))
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO moderation_state (chat_id, user_id, warns, last_violation_at, updated_at)
            VALUES (%s, %s, 1, now(), now())
            ON CONFLICT (chat_id, user_id) DO UPDATE SET
                warns = CASE
                    WHEN moderation_state.last_violation_at IS NULL THEN 1
                    WHEN moderation_state.last_violation_at < now() - make_interval(hours => %s) THEN 1
                    ELSE moderation_state.warns + 1
                END,
                last_violation_at = now(),
                updated_at = now()
            RETURNING warns;
            """,
            (chat_id, user_id, reset_hours),
        )
        warns = cur.fetchone()["warns"]
        conn.commit()
    return int(warns)


def set_muted_until(chat_id: int, user_id: int, muted_until) -> None:
    """Store mute end time (for audit)."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO moderation_state (chat_id, user_id, warns, muted_until, updated_at)
            VALUES (%s, %s, 0, %s, now())
            ON CONFLICT (chat_id, user_id) DO UPDATE SET
                muted_until = EXCLUDED.muted_until,
                warns = 0,
                updated_at = now();
            """,
            (chat_id, user_id, muted_until),
        )
        conn.commit()


def get_moderation_state(chat_id: int, user_id: int) -> Optional[Dict[str, Any]]:
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT chat_id, user_id, warns, last_violation_at, muted_until, updated_at
            FROM moderation_state
            WHERE chat_id = %s AND user_id = %s;
            """,
            (chat_id, user_id),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def list_moderation_state(limit: int = 100) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit or 100), 500))
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT chat_id, user_id, warns, last_violation_at, muted_until, updated_at
            FROM moderation_state
            ORDER BY updated_at DESC
            LIMIT %s;
            """,
            (limit,),
        )
        return list(cur.fetchall())


def reset_warnings(chat_id: int, user_id: int) -> None:
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE moderation_state
            SET warns = 0, updated_at = now()
            WHERE chat_id = %s AND user_id = %s;
            """,
            (chat_id, user_id),
        )
        conn.commit()


# --- Pending actions for panel flows ---


def set_pending_action(chat_id: int, user_id: int, action: str, meta: Optional[Dict[str, Any]] = None) -> None:
    meta = meta or {}
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO pending_actions (chat_id, user_id, action, meta, created_at)
            VALUES (%s, %s, %s, %s, now())
            ON CONFLICT (chat_id, user_id) DO UPDATE SET
                action = EXCLUDED.action,
                meta = EXCLUDED.meta,
                created_at = now();
            """,
            (chat_id, user_id, action, json.dumps(meta)),
        )
        conn.commit()


def pop_pending_action(chat_id: int, user_id: int, max_age_minutes: int = 20) -> Optional[Dict[str, Any]]:
    """Pop pending action if exists and not too old."""
    max_age_minutes = max(1, int(max_age_minutes or 20))
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT action, meta, created_at
            FROM pending_actions
            WHERE chat_id = %s AND user_id = %s;
            """,
            (chat_id, user_id),
        )
        row = cur.fetchone()
        if not row:
            return None

        cur.execute("SELECT EXTRACT(EPOCH FROM (now() - %s::timestamptz)) AS sec;", (row["created_at"],))
        sec = float(cur.fetchone()["sec"] or 0.0)
        if sec > max_age_minutes * 60:
            cur.execute("DELETE FROM pending_actions WHERE chat_id=%s AND user_id=%s;", (chat_id, user_id))
            conn.commit()
            return None

        cur.execute("DELETE FROM pending_actions WHERE chat_id=%s AND user_id=%s;", (chat_id, user_id))
        conn.commit()
        return {"action": row["action"], "meta": row["meta"], "created_at": row["created_at"]}
