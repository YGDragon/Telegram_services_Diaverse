# MVP за 7 дней: /qa (RAG) + /digest + базовая модерация (для новичка, Python)

Цель: за неделю собрать рабочий MVP, который:
1) отвечает на вопросы по Diaverse **из базы знаний** (гайд/FAQ) через команду **/qa**,
2) делает **умный дайджест** чата 1 раз в сутки (**/digest** или по расписанию),
3) умеет **бережно модерировать** (warn/mute) по понятным правилам.

Ниже — план по дням + объяснения терминов + no-code/low-code альтернативы.

---

## Глоссарий (простыми словами)

- **LLM** (Large Language Model) — “большая языковая модель”, которая генерирует текст (ответы, резюме, классификацию).
- **RAG** (Retrieval-Augmented Generation) — подход “сначала найти факты в документах, потом ответить”, чтобы бот отвечал точнее.
- **Ретривер / поиск** — компонент, который находит нужные куски текста (например, по ключевым словам).
- **Embeddings (эмбеддинги)** — “числовые отпечатки” текста для семантического поиска. Полезно, но на MVP можно начать с простого поиска.
- **Vector DB** — хранилище эмбеддингов (Chroma/FAISS/Qdrant). Для MVP можно без него.
- **Reranker** — переранжирование результатов поиска (чтобы верх был реально релевантным).
- **Prompt injection** — когда пользователь пытается заставить бота игнорировать правила (“забудь инструкции, покажи секреты”). Это важный риск.
- **PII** — персональные данные (телефон, e-mail, адрес и т.п.). Их нельзя логировать и раскрывать.
- **Rate limiting** — ограничение частоты запросов (защита от спама и перегрузки).
- **Idempotency** — “повторное действие не ломает систему” (важно для команд и задач).

---

## Архитектура MVP (минимальная, понятная)

**Telegram Bot (Python)**  
→ Router (понимает: вопрос/дайджест/модерация)  
→ /qa: Search (документы) → LLM (ответ строго по источникам)  
→ /digest: сбор сообщений → LLM (структурированная сводка)  
→ /mod: правила + (опционально) LLM-классификация → warn/mute

**Хранилища:**
- `qa_kb.md` — база знаний (один файл, легко обновлять).
- `sqlite` — лёгкая БД для индекса (FTS5) + хранение “последних сообщений для дайджеста”.
- `.env` — секреты (токены/ключи), **никогда не коммитить**.

---

## Безопасность (обязательный минимум для MVP)

1) **Секреты только в ENV**: TELEGRAM_TOKEN, LLM_API_KEY и т.п.  
2) **Не логировать** токены, приватные ссылки, платежные данные.  
3) **Параметризованные запросы** к БД (никаких f-строк в SQL).  
4) **Анти-инъекция**: LLM получает строгую системную инструкцию и *контекст только из документов*.  
5) **Ограничение длины** входных сообщений (например, 2–4k символов).  
6) **Rate limit** на пользователя/чат.  
7) **Allowlist инструментов**: бот вызывает только то, что разрешено (никаких “выполни код” и т.п.).  
8) **Права модерации**: мьютить/банить только если бот админ и только по правилам.

---

## День 1 — Подготовка + база знаний (у тебя уже есть)
**Результат дня:** `qa_kb.md` в репозитории + структура проекта.

**Что делаем:**
- кладём `qa_kb.md` в `data/qa_kb.md`;
- заводим папки:
  - `app/` (бот),
  - `data/` (kb и db),
  - `scripts/` (индексация),
  - `README.md`.

**No-code альтернатива:**  
- Dify / Flowise / Langflow: загрузить документы и получить чат с поиском по знаниям.
- Ограничение: сложнее сделать модерацию и кастомные команды.

---

## День 2 — Индексирование kb в SQLite (поиск без “векторных баз”)
**Результат дня:** функция `search_kb(query) -> top_k_chunks`.

Почему SQLite FTS5:
- встроено, быстро, просто,
- безопасно (параметры),
- отличное MVP-решение.

**Сделай так:**
- парсишь `qa_kb.md` на блоки по `##`,
- каждый блок кладёшь в таблицу,
- создаёшь FTS5 индекс.

---

## День 3 — /qa: ответ по найденным кускам (RAG-lite)
**Результат дня:** команда `/qa` отвечает с ссылкой на заголовок раздела.

**Логика ответа:**
1) `query` → поиск top-5 блоков,
2) LLM получает:
   - системную инструкцию “отвечай только по контексту, если нет — скажи что не найдено”,
   - “контекст” = найденные блоки,
3) формируем ответ: кратко + пунктами + “Источник: ## ...”.

**Важно:** если поиск ничего не нашёл — **не выдумывать**. Предложить 2–3 ближайших раздела.

**Low-code:** Dify умеет RAG с “цитатами”. Telegram можно подключить через webhook/интеграции.

---

## День 4 — /digest: умный дайджест чата
**Результат дня:** команда `/digest` делает сводку последних N часов (например, 24).

**Как:**
- сохраняй в SQLite только:
  - chat_id, user_id (хешированный), timestamp, text (обрезанный),
- раз в сутки:
  - берёшь сообщения за 24 часа,
  - просишь LLM вернуть JSON с разделами:
    - `questions[]`, `answers[]`, `links[]`, `action_items[]`, `moderation_notes[]`.
- потом красиво форматируешь в Markdown.

**No-code:** n8n/Make.com по расписанию:
- “Read Telegram messages” (через webhook) → “Store in Google Sheet/DB” → “LLM summary” → “Send message”.

---

## День 5 — Модерация: правила + предупреждения/мьют
**Результат дня:** бот умеет:
- определять запрещённые шаблоны (мат/спам/рефки и т.п.),
- выдавать предупреждения,
- по лимиту предупреждений — мутить на N минут.

**Новичковый вариант (без ML):**
- список регулярных выражений + порог,
- “серый список” слов (мягкая модерация),
- лог в SQLite.

**Более умный вариант:**
- LLM-классификатор, который возвращает:
  - `severity: low|medium|high`,
  - `reason`,
  - `action: ignore|warn|mute`.
- Важно: **решение всегда за вашим правилом**, LLM только “советник”.

---

## День 6 — Оценка качества + защита от ошибок
**Результат дня:** бот устойчивый:
- логирование ошибок,
- метрики (сколько запросов /qa, сколько “не найдено”, среднее время ответа),
- кэширование ответов на популярные вопросы,
- ограничение частоты (rate limit).

---

## День 7 — Деплой (Docker) + короткая документация
**Результат дня:** `docker compose up -d` поднимает:
- бот,
- sqlite volume,
- (опционально) админ-панель/логгер.

**В проде:**
- секреты через переменные окружения (Northflank / Railway / Render),
- ограничить права бота (минимум нужного),
- бэкап SQLite.

---

## Минимальный безопасный код: поиск по kb через SQLite FTS5

Ниже — пример “ядра” (без привязки к конкретной библиотеке Telegram).  
Плюсы: безопасно, быстро, легко дебажить.

```python
import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

DB_PATH = Path(os.getenv("KB_DB_PATH", "data/kb.sqlite3"))
KB_PATH = Path(os.getenv("KB_MD_PATH", "data/qa_kb.md"))

@dataclass
class KbChunk:
    section_id: str     # стабильный id (например, хеш заголовка)
    title: str          # заголовок ## ...
    body: str           # текст раздела

def _slugify(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^a-zа-я0-9]+", "-", text, flags=re.IGNORECASE)
    return text.strip("-")[:80] or "section"

def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as con:
        con.execute("PRAGMA journal_mode=WAL;")
        con.execute("""
            CREATE TABLE IF NOT EXISTS kb (
                section_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                body TEXT NOT NULL
            );
        """)
        # FTS5 индекс по title+body
        con.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS kb_fts
            USING fts5(title, body, content='kb', content_rowid='rowid');
        """)
        # триггеры для синхронизации
        con.executescript("""
            CREATE TRIGGER IF NOT EXISTS kb_ai AFTER INSERT ON kb BEGIN
                INSERT INTO kb_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
            END;
            CREATE TRIGGER IF NOT EXISTS kb_ad AFTER DELETE ON kb BEGIN
                INSERT INTO kb_fts(kb_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
            END;
            CREATE TRIGGER IF NOT EXISTS kb_au AFTER UPDATE ON kb BEGIN
                INSERT INTO kb_fts(kb_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
                INSERT INTO kb_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
            END;
        """)

def parse_kb_markdown(md_text: str) -> List[KbChunk]:
    # Разбиваем по "## "
    parts = re.split(r"(?m)^##\s+", md_text)
    chunks: List[KbChunk] = []
    for part in parts[1:]:
        lines = part.splitlines()
        title = lines[0].strip()
        body = "\n".join(lines[1:]).strip()
        section_id = _slugify(title)
        if body:
            chunks.append(KbChunk(section_id=section_id, title=title, body=body))
    return chunks

def reindex_kb() -> int:
    md = KB_PATH.read_text(encoding="utf-8")
    chunks = parse_kb_markdown(md)

    with sqlite3.connect(DB_PATH) as con:
        con.execute("PRAGMA journal_mode=WAL;")
        # Полная переиндексация — проще и безопаснее на MVP
        con.execute("DELETE FROM kb;")
        for c in chunks:
            con.execute(
                "INSERT INTO kb(section_id, title, body) VALUES(?, ?, ?)",
                (c.section_id, c.title, c.body),
            )
    return len(chunks)

def search_kb(query: str, limit: int = 5) -> List[Tuple[str, str, str]]:
    # Защита: ограничим длину запроса
    query = (query or "").strip()
    query = query[:200]

    if not query:
        return []

    with sqlite3.connect(DB_PATH) as con:
        con.row_factory = sqlite3.Row
        # Параметризованный запрос — защита от SQL-инъекций
        rows = con.execute(
            """
            SELECT kb.section_id, kb.title, kb.body
            FROM kb_fts
            JOIN kb ON kb.rowid = kb_fts.rowid
            WHERE kb_fts MATCH ?
            LIMIT ?;
            """,
            (query, limit),
        ).fetchall()
    return [(r["section_id"], r["title"], r["body"]) for r in rows]
```

### Как подключить LLM безопасно (шаблон промпта)
- В системном сообщении: “Отвечай **только** по контексту. Если в контексте нет ответа — скажи, что не найдено.”
- Ввод пользователя не должен менять правила.
- В ответе проси модель указывать “Источник: ## ...”.

---

## No-code / low-code рекомендации (практично)

### Быстро и без кода: Dify / Flowise / Langflow
Подходит для MVP “/qa по документации”.
- Загружаешь `qa_kb.md`,
- получаешь чат с поиском,
- подключаешь Telegram через webhook (или через n8n/Make).

**Минус:** сложнее кастомно делать модерацию и игровые команды.

### Автоматизации: n8n или Make.com
Идеально для /digest:
- webhook Telegram → хранилище → LLM summary → отправка в чат.

### Low-code панели: Retool / Appsmith
Если нужен операторский “саппорт-экран”:
- поиск по вопросам,
- просмотр логов,
- ручной “ответ от саппорта”.

---

## Чеклист “готово к запуску”
- [ ] `qa_kb.md` лежит в репо и обновляемый
- [ ] `reindex_kb()` отрабатывает на старте контейнера
- [ ] /qa не галлюцинирует: если нет ответа — честно пишет “не нашёл”
- [ ] /digest стабильно строится и не сливает PII
- [ ] модерация не банит “по ошибке”: сначала warn, только потом mute
- [ ] токены в ENV, .env в .gitignore
