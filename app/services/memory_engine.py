"""AI Memory & Learning System with full user inspection, editing, and deletion."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.audit import log_audit
from app.database import connect, utc_now

MEMORY_CATEGORIES = {
    "objective",
    "identity",
    "preference",
    "pattern",
    "experiment",
    "performance",
    "task",
    "failed_strategy",
}


def add_memory(
    *,
    category: str,
    title: str,
    content: str,
    source: str = "user",
    importance: int = 3,
    db_path: Path | None = None,
) -> dict[str, Any]:
    cat = category.strip().lower()
    if cat not in MEMORY_CATEGORIES:
        raise ValueError(f"Invalid memory category. Use one of: {', '.join(sorted(MEMORY_CATEGORIES))}")
    now = utc_now()
    imp = max(1, min(5, int(importance)))
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO ai_memories (category, title, content, source, importance, active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (cat, title.strip(), content.strip(), source.strip(), imp, now, now),
        )
        row = conn.execute("SELECT * FROM ai_memories WHERE id = ?", (int(cur.lastrowid),)).fetchone()
    log_audit("memory_created", target=title.strip(), detail={"category": cat, "source": source})
    return dict(row)


def list_memories(category: str | None = None, include_inactive: bool = False, db_path: Path | None = None) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if not include_inactive:
        clauses.append("active = 1")
    if category:
        clauses.append("category = ?")
        params.append(category.strip().lower())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM ai_memories {where} ORDER BY importance DESC, id DESC LIMIT 200",
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def update_memory(
    memory_id: int,
    *,
    title: str | None = None,
    content: str | None = None,
    importance: int | None = None,
    active: bool | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM ai_memories WHERE id = ?", (memory_id,)).fetchone()
        if not row:
            raise LookupError("Memory entry not found")
        updates = ["updated_at = ?"]
        vals: list[Any] = [utc_now()]
        if title is not None:
            updates.append("title = ?")
            vals.append(title.strip())
        if content is not None:
            updates.append("content = ?")
            vals.append(content.strip())
        if importance is not None:
            updates.append("importance = ?")
            vals.append(max(1, min(5, int(importance))))
        if active is not None:
            updates.append("active = ?")
            vals.append(1 if active else 0)
        vals.append(memory_id)
        conn.execute(f"UPDATE ai_memories SET {', '.join(updates)} WHERE id = ?", vals)
        updated = conn.execute("SELECT * FROM ai_memories WHERE id = ?", (memory_id,)).fetchone()
    log_audit("memory_updated", target=row["title"], detail={"id": memory_id})
    return dict(updated)


def delete_memory(memory_id: int, db_path: Path | None = None) -> None:
    with connect(db_path) as conn:
        row = conn.execute("SELECT title FROM ai_memories WHERE id = ?", (memory_id,)).fetchone()
        if not row:
            raise LookupError("Memory entry not found")
        conn.execute("DELETE FROM ai_memories WHERE id = ?", (memory_id,))
    log_audit("memory_deleted", target=row["title"], detail={"id": memory_id})


def get_memory_context_text(limit: int = 12, db_path: Path | None = None) -> str:
    items = list_memories(db_path=db_path)[:limit]
    if not items:
        return "No saved AI memory entries yet."
    return "\n".join(f"- [{m['category']}] {m['title']}: {m['content']}" for m in items)
