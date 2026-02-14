from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse

from .. import db, settings

app = FastAPI(title="Diaverse MVP Admin", version="0.1.0")

UI_HTML = '<!doctype html>\n<html>\n<head>\n  <meta charset="utf-8" />\n  <meta name="viewport" content="width=device-width, initial-scale=1" />\n  <title>Diaverse Admin UI</title>\n  <style>\n    body { font-family: sans-serif; margin: 24px; max-width: 1100px; }\n    .row { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; }\n    input, button { padding: 10px 12px; font-size: 14px; }\n    input { min-width: 280px; }\n    button { cursor: pointer; }\n    table { width: 100%; border-collapse: collapse; margin-top: 12px; }\n    th, td { border: 1px solid #ddd; padding: 8px; vertical-align: top; }\n    th { background: #f5f5f5; text-align: left; }\n    code { background: #f3f3f3; padding: 2px 6px; border-radius: 4px; }\n    .card { border: 1px solid #ddd; border-radius: 10px; padding: 14px; margin-top: 16px; }\n    .muted { color: #666; }\n    .error { color: #b00020; white-space: pre-wrap; }\n    .ok { color: #0b7; }\n    .small { font-size: 12px; }\n    .snippet { white-space: pre-wrap; max-width: 800px; }\n  </style>\n</head>\n<body>\n  <h2>Diaverse MVP Admin UI</h2>\n  <p class="muted">Все запросы данных требуют заголовок <code>x-api-key</code>. Введите ключ ниже.</p>\n\n  <div class="row">\n    <label>API key:</label>\n    <input id="apiKey" type="password" placeholder="ADMIN_API_KEY" />\n    <button onclick="ping()">Ping /health</button>\n    <span id="pingStatus" class="small"></span>\n  </div>\n\n  <div class="card">\n    <h3>KB search</h3>\n    <div class="row">\n      <input id="kbQuery" type="text" placeholder="например: XDV сгорают" />\n      <button onclick="kbSearch()">Search</button>\n    </div>\n    <div id="kbResults"></div>\n  </div>\n\n  <div class="card">\n    <h3>Support tickets</h3>\n    <div class="row">\n      <button onclick="loadTickets()">Load latest</button>\n      <span class="muted small">Показывает последние тикеты, созданные Support-ботом.</span>\n    </div>\n    <div id="tickets"></div>\n  </div>\n\n  <div class="card">\n    <h3>Moderation</h3>\n    <div class="row">\n      <input id="modChatId" type="text" placeholder="chat_id" />\n      <input id="modUserId" type="text" placeholder="user_id" />\n      <button onclick="modStatus()">Get status</button>\n      <button onclick="modReset()">Reset warns</button>\n    </div>\n    <div id="modStatus"></div>\n    <div class="row" style="margin-top:10px">\n      <button onclick="modRecent()">Load recent</button>\n      <input id="modLimit" type="text" placeholder="limit (default 50)" style="min-width:160px" />\n    </div>\n    <div id="modRecent"></div>\n  </div>\n\n  <div id="error" class="error"></div>\n\n  <script>\n    function getKey() { return document.getElementById(\'apiKey\').value.trim(); }\n\n    async function apiGet(url) {\n      const key = getKey();\n      const res = await fetch(url, { headers: { \'x-api-key\': key } });\n      if (!res.ok) throw new Error(`${res.status} ${res.statusText}\\n` + await res.text());\n      return res.json();\n    }\n\n    async function apiPost(url, body) {\n      const key = getKey();\n      const res = await fetch(url, {\n        method: \'POST\',\n        headers: { \'Content-Type\': \'application/json\', \'x-api-key\': key },\n        body: JSON.stringify(body)\n      });\n      if (!res.ok) throw new Error(`${res.status} ${res.statusText}\\n` + await res.text());\n      return res.json();\n    }\n\n    function setError(e) { document.getElementById(\'error\').textContent = e ? String(e) : \'\'; }\n\n    async function ping() {\n      setError(\'\');\n      const el = document.getElementById(\'pingStatus\');\n      el.textContent = \'...\';\n      try {\n        const res = await fetch(\'/health\');\n        const j = await res.json();\n        el.textContent = j.ok ? \'OK\' : \'NOT OK\';\n        el.className = j.ok ? \'small ok\' : \'small error\';\n      } catch (e) {\n        el.textContent = \'ERROR\';\n        el.className = \'small error\';\n        setError(e);\n      }\n    }\n\n    async function kbSearch() {\n      setError(\'\');\n      const q = document.getElementById(\'kbQuery\').value.trim();\n      if (!q) return;\n      try {\n        const j = await apiGet(\'/kb/search?q=\' + encodeURIComponent(q));\n        const container = document.getElementById(\'kbResults\');\n        const items = (j.results || []);\n        if (!items.length) { container.innerHTML = \'<p class="muted">Ничего не найдено.</p>\'; return; }\n        let html = \'<table><thead><tr><th>#</th><th>Title</th><th>Snippet</th></tr></thead><tbody>\';\n        items.forEach((it, idx) => {\n          html += `<tr><td>${idx+1}</td><td>${escapeHtml(it.title || \'\')}</td><td class="snippet">${escapeHtml(it.snippet || \'\')}</td></tr>`;\n        });\n        html += \'</tbody></table>\';\n        container.innerHTML = html;\n      } catch (e) { setError(e); }\n    }\n\n    async function loadTickets() {\n      setError(\'\');\n      try {\n        const j = await apiGet(\'/tickets\');\n        const rows = (j.tickets || []);\n        const container = document.getElementById(\'tickets\');\n        if (!rows.length) { container.innerHTML = \'<p class="muted">Тикетов нет.</p>\'; return; }\n        let html = \'<table><thead><tr><th>ID</th><th>Created</th><th>Status</th><th>User</th><th>Chat</th><th>Message</th></tr></thead><tbody>\';\n        rows.forEach(r => {\n          html += `<tr>\n            <td>${r.id}</td>\n            <td>${escapeHtml(String(r.created_at || \'\'))}</td>\n            <td>${escapeHtml(String(r.status || \'\'))}</td>\n            <td>${escapeHtml(String(r.telegram_user_id || \'\'))}</td>\n            <td>${escapeHtml(String(r.telegram_chat_id || \'\'))}</td>\n            <td class="snippet">${escapeHtml(String(r.message_text || \'\'))}</td>\n          </tr>`;\n        });\n        html += \'</tbody></table>\';\n        container.innerHTML = html;\n      } catch (e) { setError(e); }\n    }\n\n    async function modStatus() {\n      setError(\'\');\n      const chatId = document.getElementById(\'modChatId\').value.trim();\n      const userId = document.getElementById(\'modUserId\').value.trim();\n      if (!chatId || !userId) return;\n      try {\n        const j = await apiGet(`/mod/user?chat_id=${encodeURIComponent(chatId)}&user_id=${encodeURIComponent(userId)}`);\n        document.getElementById(\'modStatus\').innerHTML =\n          \'<pre class="small">\' + escapeHtml(JSON.stringify(j, null, 2)) + \'</pre>\';\n      } catch (e) { setError(e); }\n    }\n\n    async function modReset() {\n      setError(\'\');\n      const chatId = document.getElementById(\'modChatId\').value.trim();\n      const userId = document.getElementById(\'modUserId\').value.trim();\n      if (!chatId || !userId) return;\n      try {\n        const j = await apiPost(\'/mod/reset\', { chat_id: Number(chatId), user_id: Number(userId) });\n        document.getElementById(\'modStatus\').innerHTML =\n          \'<pre class="small">\' + escapeHtml(JSON.stringify(j, null, 2)) + \'</pre>\';\n      } catch (e) { setError(e); }\n    }\n\n    async function modRecent() {\n      setError(\'\');\n      const limit = document.getElementById(\'modLimit\').value.trim() || \'50\';\n      try {\n        const j = await apiGet(\'/mod/recent?limit=\' + encodeURIComponent(limit));\n        const rows = (j.items || []);\n        const container = document.getElementById(\'modRecent\');\n        if (!rows.length) { container.innerHTML = \'<p class="muted">Нет данных.</p>\'; return; }\n        let html = \'<table><thead><tr><th>Chat</th><th>User</th><th>Warns</th><th>Last</th><th>Muted until</th><th>Updated</th></tr></thead><tbody>\';\n        rows.forEach(r => {\n          html += `<tr>\n            <td>${escapeHtml(String(r.chat_id || \'\'))}</td>\n            <td>${escapeHtml(String(r.user_id || \'\'))}</td>\n            <td>${escapeHtml(String(r.warns || \'\'))}</td>\n            <td>${escapeHtml(String(r.last_violation_at || \'\'))}</td>\n            <td>${escapeHtml(String(r.muted_until || \'\'))}</td>\n            <td>${escapeHtml(String(r.updated_at || \'\'))}</td>\n          </tr>`;\n        });\n        html += \'</tbody></table>\';\n        container.innerHTML = html;\n      } catch (e) { setError(e); }\n    }\n\n    function escapeHtml(str) {\n      return String(str).replace(/[&<>"\']/g, s => ({\n        \'&\': \'&amp;\', \'<\': \'&lt;\', \'>\': \'&gt;\', \'"\': \'&quot;\', "\'": \'&#39;\'\n      }[s]));\n    }\n  </script>\n\n  <p class="muted small">Подсказка: открой <a href="/docs">/docs</a> для Swagger.</p>\n</body>\n</html>\n'



def require_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    # Simple protection suitable for MVP.
    if not settings.ADMIN_API_KEY:
        raise HTTPException(status_code=500, detail="ADMIN_API_KEY is not configured")
    if x_api_key != settings.ADMIN_API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.on_event("startup")
async def _startup() -> None:
    logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL, logging.INFO))
    await asyncio.to_thread(db.init_db)


@app.get("/", response_class=HTMLResponse)
async def home() -> str:
    return """<html><body style="font-family: sans-serif">
  <h2>Diaverse MVP Admin</h2>
  <p>UI: <a href="/ui">/ui</a> (введите API key в браузере)</p>
  <p>Docs: <a href="/docs">/docs</a> (Swagger)</p>
  <p>Все методы данных защищены заголовком <code>x-api-key</code>.</p>
  <ul>
    <li><code>GET /health</code></li>
    <li><code>GET /kb/search?q=...</code></li>
    <li><code>GET /tickets</code></li>
    <li><code>GET /mod/user?chat_id=...&user_id=...</code></li>
    <li><code>GET /mod/recent?limit=...</code></li>
    <li><code>POST /mod/reset</code> JSON: {chat_id, user_id}</li>
  </ul>
</body></html>"""

@app.get("/ui", response_class=HTMLResponse)
async def ui() -> str:
    # Public page; data calls require x-api-key (entered in the UI).
    return UI_HTML



@app.get("/health")
async def health() -> dict:
    return {"ok": True}


@app.get("/kb/search")
async def kb_search(q: str, _: None = Depends(require_api_key)) -> dict:
    results = await asyncio.to_thread(db.search_kb, q, 10)
    # Return smaller payloads
    compact = [{"title": r["title"], "snippet": (r["content"][:400] + "…") if len(r["content"]) > 400 else r["content"]} for r in results]
    return {"query": q, "results": compact}


@app.get("/tickets")
async def tickets(_: None = Depends(require_api_key)) -> dict:
    rows = await asyncio.to_thread(db.list_tickets, 100)
    return {"tickets": rows}


@app.get("/mod/user")
async def mod_user(chat_id: int, user_id: int, _: None = Depends(require_api_key)) -> dict:
    row = await asyncio.to_thread(db.get_moderation_state, chat_id, user_id)
    return {"item": row}


@app.get("/mod/recent")
async def mod_recent(limit: int = 50, _: None = Depends(require_api_key)) -> dict:
    rows = await asyncio.to_thread(db.list_moderation_state, limit)
    return {"items": rows}


@app.post("/mod/reset")
async def mod_reset(payload: dict, _: None = Depends(require_api_key)) -> dict:
    try:
        chat_id = int(payload.get("chat_id"))
        user_id = int(payload.get("user_id"))
    except Exception:
        raise HTTPException(status_code=400, detail="payload must contain chat_id and user_id as integers")
    await asyncio.to_thread(db.reset_warnings, chat_id, user_id)
    row = await asyncio.to_thread(db.get_moderation_state, chat_id, user_id)
    return {"ok": True, "item": row}
