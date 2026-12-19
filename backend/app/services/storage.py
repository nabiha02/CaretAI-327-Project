"""Persistence helpers. UUID IDs are canonical across API and database records."""

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


VISIT_JSON_FIELDS = {
    "reportedInformation",
    "quotes",
    "notMentioned",
    "review",
    "recommendations",
    "followup",
    "askedQuestionIds",
    "coveredFactIds",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _canonical_id_column(connection: sqlite3.Connection, table: str) -> str:
    if getattr(connection, "is_postgres", False):
        return "id"
    columns = {row["name"] for row in connection.execute(f'PRAGMA table_info("{table}")')}
    return "public_id" if "public_id" in columns else "id"


def _storage_id(connection: sqlite3.Connection, table: str, public_id: Any) -> Any | None:
    id_column = _canonical_id_column(connection, table)
    row = connection.execute(
        f'SELECT id AS storage_id FROM "{table}" WHERE "{id_column}" = ?',
        (str(public_id),),
    ).fetchone()
    return row["storage_id"] if row else None


def _visit_storage_id(connection: sqlite3.Connection, visit_id: Any) -> Any | None:
    return _storage_id(connection, "visits", visit_id)


def _report_storage_id(connection: sqlite3.Connection, report_id: Any) -> Any | None:
    return _storage_id(connection, "reports", report_id)


def insert_visit(
    connection: sqlite3.Connection,
    values: dict[str, Any],
    *,
    intake_step: int = 0,
    completed: bool = False,
    owner_id: str | None = None,
) -> dict[str, Any]:
    data = dict(values)
    data.setdefault("askedQuestionIds", [])
    data.setdefault("coveredFactIds", [])
    data.setdefault("safetyEscalated", False)
    for field in VISIT_JSON_FIELDS:
        value = data.get(field)
        data[field] = json.dumps(value, ensure_ascii=False) if value is not None else None
    data["safetyEscalated"] = int(bool(data["safetyEscalated"]))
    public_id = str(uuid4())
    data[_canonical_id_column(connection, "visits")] = public_id
    data["owner_id"] = owner_id
    data.update({"intake_step": intake_step, "completed": int(completed), "created_at": utc_now()})
    columns = list(data)
    placeholders = ", ".join("?" for _ in columns)
    quoted_columns = ", ".join(f'"{column}"' for column in columns)
    connection.execute(
        f"INSERT INTO visits ({quoted_columns}) VALUES ({placeholders})",
        [data[column] for column in columns],
    )
    return get_visit(connection, public_id)  # type: ignore[return-value]


def get_visit(connection: sqlite3.Connection, visit_id: Any, owner_id: str | None = None) -> dict[str, Any] | None:
    id_column = _canonical_id_column(connection, "visits")
    query = f'SELECT * FROM visits WHERE "{id_column}" = ?'
    parameters: list[Any] = [str(visit_id)]
    if owner_id is not None:
        query += " AND owner_id = ?"
        parameters.append(owner_id)
    row = connection.execute(query, parameters).fetchone()
    return visit_from_row(row) if row else None


def get_intake_state(connection: sqlite3.Connection, visit_id: Any, owner_id: str | None = None) -> sqlite3.Row | None:
    id_column = _canonical_id_column(connection, "visits")
    query = (
        f'SELECT intake_step, completed, "askedQuestionIds", "coveredFactIds", "safetyEscalated" '
        f'FROM visits WHERE "{id_column}" = ?'
    )
    parameters: list[Any] = [str(visit_id)]
    if owner_id is not None:
        query += " AND owner_id = ?"
        parameters.append(owner_id)
    return connection.execute(query, parameters).fetchone()


def list_visits(connection: sqlite3.Connection, owner_id: str | None = None) -> list[dict[str, Any]]:
    if owner_id is None:
        rows = connection.execute("SELECT * FROM visits ORDER BY created_at DESC, rowid DESC").fetchall()
    else:
        rows = connection.execute(
            "SELECT * FROM visits WHERE owner_id = ? ORDER BY created_at DESC, rowid DESC",
            (owner_id,),
        ).fetchall()
    return [visit_from_row(row) for row in rows]


def update_visit(connection: sqlite3.Connection, visit_id: Any, values: dict[str, Any]) -> dict[str, Any] | None:
    data = dict(values)
    for field in VISIT_JSON_FIELDS:
        if field in data:
            data[field] = json.dumps(data[field], ensure_ascii=False) if data[field] is not None else None
    if "safetyEscalated" in data:
        data["safetyEscalated"] = int(bool(data["safetyEscalated"]))
    storage_id = _visit_storage_id(connection, visit_id)
    if storage_id is None:
        return None
    if data:
        assignments = ", ".join(f'"{column}" = ?' for column in data)
        connection.execute(
            f"UPDATE visits SET {assignments} WHERE id = ?",
            [*data.values(), storage_id],
        )
    return get_visit(connection, visit_id)


def _message_from_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["id"] = data.pop("message_public_id")
    data["visit_id"] = data.pop("visit_public_id")
    return data


def _message_select(connection: sqlite3.Connection) -> str:
    message_id = _canonical_id_column(connection, "messages")
    visit_id = _canonical_id_column(connection, "visits")
    return f"""SELECT m."{message_id}" AS message_public_id,
                      v."{visit_id}" AS visit_public_id,
                      m.author, m.text, m.created_at
               FROM messages m JOIN visits v ON v.id = m.visit_id"""


def insert_message(connection: sqlite3.Connection, visit_id: Any, author: str, text: str) -> dict[str, Any]:
    storage_visit_id = _visit_storage_id(connection, visit_id)
    if storage_visit_id is None:
        raise ValueError("Visit not found")
    public_id = str(uuid4())
    message_id_column = _canonical_id_column(connection, "messages")
    connection.execute(
        f"INSERT INTO messages (\"{message_id_column}\", visit_id, author, text, created_at) VALUES (?, ?, ?, ?, ?)",
        (public_id, storage_visit_id, author, text, utc_now()),
    )
    row = connection.execute(
        _message_select(connection) + " WHERE m.\"" + message_id_column + "\" = ?",
        (public_id,),
    ).fetchone()
    return _message_from_row(row)


def list_messages(
    connection: sqlite3.Connection,
    visit_id: Any | None = None,
    owner_id: str | None = None,
) -> list[dict[str, Any]]:
    query = _message_select(connection)
    conditions: list[str] = []
    parameters: list[Any] = []
    if visit_id is not None:
        storage_visit_id = _visit_storage_id(connection, visit_id)
        if storage_visit_id is None:
            return []
        conditions.append("m.visit_id = ?")
        parameters.append(storage_visit_id)
    if owner_id is not None:
        conditions.append("v.owner_id = ?")
        parameters.append(owner_id)
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY m.rowid"
    rows = connection.execute(query, parameters).fetchall()
    return [_message_from_row(row) for row in rows]


def _report_from_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["id"] = data.pop("report_public_id")
    data["visit_id"] = data.pop("visit_public_id")
    return data


def _report_select(connection: sqlite3.Connection) -> str:
    report_id = _canonical_id_column(connection, "reports")
    visit_id = _canonical_id_column(connection, "visits")
    return f"""SELECT r."{report_id}" AS report_public_id,
                      v."{visit_id}" AS visit_public_id,
                      r.report_name, r.status, r.summary, r.created_at, r.updated_at
               FROM reports r JOIN visits v ON v.id = r.visit_id"""


def insert_report(connection: sqlite3.Connection, values: dict[str, Any]) -> dict[str, Any]:
    storage_visit_id = _visit_storage_id(connection, values["visit_id"])
    if storage_visit_id is None:
        raise ValueError("Visit not found")
    now = utc_now()
    public_id = str(uuid4())
    report_id_column = _canonical_id_column(connection, "reports")
    connection.execute(
        f"""INSERT INTO reports ("{report_id_column}", visit_id, report_name, status, summary, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            public_id,
            storage_visit_id,
            values["report_name"],
            values["status"],
            values.get("summary"),
            now,
            now,
        ),
    )
    return get_report(connection, public_id)  # type: ignore[return-value]


def get_report(connection: sqlite3.Connection, report_id: Any, owner_id: str | None = None) -> dict[str, Any] | None:
    id_column = _canonical_id_column(connection, "reports")
    query = _report_select(connection) + f' WHERE r."{id_column}" = ?'
    parameters: list[Any] = [str(report_id)]
    if owner_id is not None:
        query += " AND v.owner_id = ?"
        parameters.append(owner_id)
    row = connection.execute(query, parameters).fetchone()
    return _report_from_row(row) if row else None


def list_reports(
    connection: sqlite3.Connection,
    visit_id: Any | None = None,
    status: str | None = None,
    owner_id: str | None = None,
) -> list[dict[str, Any]]:
    query = _report_select(connection) + " WHERE 1 = 1"
    parameters: list[Any] = []
    if visit_id is not None:
        storage_visit_id = _visit_storage_id(connection, visit_id)
        if storage_visit_id is None:
            return []
        query += " AND r.visit_id = ?"
        parameters.append(storage_visit_id)
    if status is not None:
        query += " AND r.status = ?"
        parameters.append(status)
    if owner_id is not None:
        query += " AND v.owner_id = ?"
        parameters.append(owner_id)
    query += " ORDER BY r.rowid DESC"
    return [_report_from_row(row) for row in connection.execute(query, parameters).fetchall()]


def update_report(
    connection: sqlite3.Connection,
    report_id: Any,
    values: dict[str, Any],
    owner_id: str | None = None,
) -> dict[str, Any] | None:
    data = dict(values)
    if owner_id is not None and get_report(connection, report_id, owner_id) is None:
        return None
    storage_id = _report_storage_id(connection, report_id)
    if storage_id is None:
        return None
    if data:
        data["updated_at"] = utc_now()
        assignments = ", ".join(f'"{column}" = ?' for column in data)
        connection.execute(
            f"UPDATE reports SET {assignments} WHERE id = ?",
            [*data.values(), storage_id],
        )
    return get_report(connection, report_id, owner_id)


def visit_from_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["id"] = data.pop("public_id", data["id"])
    data.pop("created_at", None)
    data.pop("rowid", None)
    for field in VISIT_JSON_FIELDS:
        if data[field] is not None:
            data[field] = json.loads(data[field])
    data["safetyEscalated"] = bool(data["safetyEscalated"])
    data.pop("askedQuestionIds", None)
    data.pop("coveredFactIds", None)
    data.pop("safetyEscalated", None)
    data.pop("intake_step", None)
    data.pop("completed", None)
    return data
