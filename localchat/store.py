"""Chats on disk: one SQLite file, one row per message.

A message is a list of *parts*, in the order they happened:

    {"type": "text", "text": ...}
    {"type": "thinking", "text": ..., "seconds": ...}
    {"type": "image", "id": ...}
    {"type": "tool", "id", "name", "args", "title", "status", "detail", "result"}

The same shape is stored, streamed, drawn, and replayed to the model.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    options TEXT NOT NULL DEFAULT '{}',
    summary TEXT NOT NULL DEFAULT '',
    summary_through INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    deleted REAL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    parts TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}',
    text TEXT NOT NULL,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_by_chat ON messages(chat_id, id);
CREATE INDEX IF NOT EXISTS chats_by_update ON chats(updated DESC);
"""

# Added since the first version, so that its chats still open.
ADDED = {
    "archived": "REAL",
    "queue": "TEXT NOT NULL DEFAULT '[]'",
    "summary_saw": "INTEGER NOT NULL DEFAULT 0",  # The newest message it was told.
    "agent": "INTEGER NOT NULL DEFAULT 0",  # Whether an AI app started it.
}

UNTITLED = "New chat"
KEEP_DELETED = 30 * 86400  # Seconds a deleted chat can still be restored.


class NotFound(LookupError):
    pass


class Store:
    def __init__(self, path: Path | str) -> None:
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(
            "PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL;"
            "PRAGMA foreign_keys = ON; PRAGMA secure_delete = ON;" + SCHEMA
        )
        existing = {row["name"] for row in self._all("PRAGMA table_info(chats)")}
        for name in ADDED.keys() - existing:
            self._run(f"ALTER TABLE chats ADD COLUMN {name} {ADDED[name]}")
        if path != ":memory:":
            Path(path).chmod(0o600)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- Chats -------------------------------------------------------------

    def chats(self, query: str = "") -> list[dict]:
        """Newest first, without the archive. A query searches that too, in titles and
        messages, and says which message matched last."""
        if not query:
            rows = self._all(
                "SELECT id, title, updated, agent FROM chats"
                " WHERE deleted IS NULL AND archived IS NULL ORDER BY updated DESC"
            )
            return [dict(row) for row in rows]
        pattern = "%" + _escape_like(query) + "%"
        rows = self._all(
            "SELECT c.id, c.title, c.updated, c.archived, c.agent, m.id AS message, m.text AS snippet"
            " FROM chats c LEFT JOIN messages m ON m.id = (SELECT MAX(id) FROM messages"
            "  WHERE chat_id = c.id AND text LIKE :q ESCAPE '\\')"
            " WHERE c.deleted IS NULL"
            " AND (c.title LIKE :q ESCAPE '\\' OR m.id IS NOT NULL)"
            " ORDER BY c.updated DESC",
            {"q": pattern},
        )
        return [
            {**dict(row), "snippet": _snippet(row["snippet"] or "", query)}
            for row in rows
        ]

    def shelf(self) -> list[dict]:
        """What is out of the way: archived chats, then recently deleted ones."""
        rows = self._all(
            "SELECT id, title, updated, archived, deleted FROM chats"
            " WHERE archived IS NOT NULL OR deleted IS NOT NULL"
            " ORDER BY deleted IS NOT NULL, COALESCE(deleted, archived) DESC"
        )
        return [dict(row) for row in rows]

    def create_chat(self, options: dict | None = None, agent: bool = False) -> dict:
        chat_id, now = uuid.uuid4().hex, time.time()
        self._run(
            "INSERT INTO chats (id, title, options, created, updated, agent)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (chat_id, UNTITLED, json.dumps(options or {}), now, now, agent),
        )
        return self.chat(chat_id)

    def chat(self, chat_id: str, deleted: bool = False) -> dict:
        rows = self._all(
            "SELECT * FROM chats WHERE id = ? AND (deleted IS NULL OR ?)",
            (chat_id, deleted),
        )
        if not rows:
            raise NotFound("This chat no longer exists.")
        chat = dict(rows[0])
        return chat | {name: json.loads(chat[name]) for name in ("options", "queue")}

    def update_chat(self, chat_id: str, **fields) -> None:
        for name in fields.keys() & {"options", "queue"}:
            fields[name] = json.dumps(fields[name])
        assignments = ", ".join(f"{name} = :{name}" for name in fields)
        self._run(
            f"UPDATE chats SET {assignments} WHERE id = :chat_id",
            {**fields, "chat_id": chat_id},
        )

    def delete_chat(self, chat_id: str) -> None:
        """Hide the chat. It can be restored for 30 days."""
        self.update_chat(chat_id, deleted=time.time())

    def archive_chat(self, chat_id: str, archived: bool = True) -> None:
        self.update_chat(chat_id, archived=time.time() if archived else None)

    def restore_chat(self, chat_id: str) -> None:
        self.update_chat(chat_id, deleted=None)

    def erase_chat(self, chat_id: str) -> None:
        """Delete a chat for good. Only one that was deleted before."""
        self._run("DELETE FROM chats WHERE id = ? AND deleted IS NOT NULL", (chat_id,))

    def purge(self) -> set[str]:
        """Erase what was deleted long ago. Returns the images still in use."""
        self._run("DELETE FROM chats WHERE deleted < ?", (time.time() - KEEP_DELETED,))
        rows = self._all(
            "SELECT json_extract(part.value, '$.id') AS id"
            " FROM messages, json_each(messages.parts) AS part"
            " WHERE json_extract(part.value, '$.type') = 'image'"
            " UNION SELECT json_extract(part.value, '$.id')"
            " FROM chats, json_each(chats.queue) AS item,"
            " json_each(item.value, '$.parts') AS part"
            " WHERE json_extract(part.value, '$.type') = 'image'"
        )
        return {row["id"] for row in rows}

    # -- Messages ----------------------------------------------------------

    def messages(self, chat_id: str) -> list[dict]:
        rows = self._all(
            "SELECT id, role, parts, meta, created FROM messages"
            " WHERE chat_id = ? ORDER BY id",
            (chat_id,),
        )
        return [
            {**dict(r), "parts": json.loads(r["parts"]), "meta": json.loads(r["meta"])}
            for r in rows
        ]

    def last_question(self, chat_id: str, through: int) -> str:
        rows = self._all(
            "SELECT text FROM messages WHERE chat_id = ? AND id <= ? AND role = 'user'"
            " ORDER BY id DESC LIMIT 1",
            (chat_id, through),
        )
        return rows[0]["text"] if rows else ""

    def add_message(self, chat_id: str, role: str, parts: list, meta=None) -> dict:
        now = time.time()
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT INTO messages (chat_id, role, parts, meta, text, created)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    chat_id,
                    role,
                    json.dumps(parts),
                    json.dumps(meta or {}),
                    plain_text(parts),
                    now,
                ),
            )
            self._db.execute(
                "UPDATE chats SET updated = ? WHERE id = ?", (now, chat_id)
            )
        return {
            "id": cursor.lastrowid,
            "role": role,
            "parts": parts,
            "meta": meta or {},
            "created": now,
        }

    def save_message(self, message: dict) -> None:
        self._run(
            "UPDATE messages SET parts = ?, meta = ?, text = ? WHERE id = ?",
            (
                json.dumps(message["parts"]),
                json.dumps(message["meta"]),
                plain_text(message["parts"]),
                message["id"],
            ),
        )

    def truncate(self, chat_id: str, from_id: int) -> None:
        """Drop a message and everything after it (edit, retry)."""
        with self._lock, self._db:
            self._db.execute(
                "DELETE FROM messages WHERE chat_id = ? AND id >= ?", (chat_id, from_id)
            )
            self._db.execute(
                "UPDATE chats SET summary = '', summary_through = 0, summary_saw = 0"
                " WHERE id = ? AND max(summary_through, summary_saw) >= ?",
                (chat_id, from_id),
            )

    def mark_interrupted(self) -> None:
        """Close out replies that were still running when the app last quit."""
        rows = self._all(
            "SELECT id, parts, meta FROM messages"
            " WHERE json_extract(meta, '$.status') = 'running'"
        )
        for row in rows:
            message = {
                "id": row["id"],
                "parts": json.loads(row["parts"]),
                "meta": {**json.loads(row["meta"]), "status": "stopped"},
            }
            close_open_tools(message["parts"])
            self.save_message(message)

    # -- SQLite ------------------------------------------------------------

    def _all(self, sql: str, values=()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, values).fetchall()

    def _run(self, sql: str, values=()) -> None:
        with self._lock, self._db:
            self._db.execute(sql, values)


def plain_text(parts: list[dict]) -> str:
    return "\n\n".join(p["text"] for p in parts if p["type"] == "text").strip()


def close_open_tools(parts: list[dict]) -> None:
    """No tool may stay “running” once its turn is over."""
    for part in parts:
        if part["type"] == "tool" and part["status"] in ("waiting", "running"):
            part["status"] = "stopped"
            part["result"] = part.get("result") or "Stopped before it finished."


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(text: str, query: str, width: int = 90) -> str:
    at = text.lower().find(query.lower())
    if at < 0:
        return ""
    start = max(0, at - width // 3)
    excerpt = " ".join(text[start : start + width].split())
    return ("…" if start else "") + excerpt
