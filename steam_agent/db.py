"""PostgreSQL access layer.

Two paths into the database:

* run_select()  - read-only. Used by the agent, the explorer, the analytics
                  page and the SQL console. Runs inside a READ ONLY transaction
                  with a statement timeout and a row cap.
* run_write()   - used only by the Manage Data page (INSERT / UPDATE / DELETE).
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from typing import Any, Iterable, Sequence

import psycopg

from . import config


class UnsafeSQLError(ValueError):
    """Raised when SQL is not a single read-only SELECT statement."""


# String literals, quoted identifiers, dollar-quoted strings and comments.
_LITERALS = re.compile(
    r"""'(?:[^']|'')*'            # 'string'
      | "(?:[^"]|"")*"            # "identifier"
      | \$(\w*)\$.*?\$\1\$        # $tag$ string $tag$
      | --[^\n]*                  # -- comment
      | /\*.*?\*/                 # /* comment */
    """,
    re.DOTALL | re.VERBOSE,
)
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|merge)\b",
    re.IGNORECASE,
)
_SYSTEM_FUNCS = re.compile(r"\b(pg_\w+|lo_\w+|dblink\w*)\b", re.IGNORECASE)


def validate_readonly_sql(sql: str) -> str:
    """Return the SQL (without a trailing semicolon) if it is one SELECT/WITH.

    This check gives clear error messages. The real enforcement is the
    READ ONLY transaction in run_select().
    """
    if not sql or not sql.strip():
        raise UnsafeSQLError("The SQL query is empty.")
    cleaned = sql.strip()
    while cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()

    skeleton = _LITERALS.sub(" ", cleaned).strip()
    if ";" in skeleton:
        raise UnsafeSQLError("Only one SQL statement is allowed per call.")
    first = skeleton.lstrip("( \n\t").split(None, 1)[0].lower() if skeleton else ""
    if first not in ("select", "with"):
        raise UnsafeSQLError("Only SELECT queries (or WITH ... SELECT) are allowed.")
    bad = _FORBIDDEN.search(skeleton)
    if bad:
        raise UnsafeSQLError(
            f"'{bad.group(1).upper()}' is not allowed: this tool is read-only."
        )
    if _SYSTEM_FUNCS.search(skeleton):
        raise UnsafeSQLError("System catalogs and pg_* functions are not allowed.")
    return cleaned


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def connect() -> psycopg.Connection:
    return psycopg.connect(config.DATABASE_URL, connect_timeout=5)


def run_select(
    sql: str,
    params: dict | Sequence | None = None,
    max_rows: int | None = None,
    check: bool = False,
) -> dict:
    """Run a read-only query.

    Returns {"columns": [...], "rows": [[...], ...], "row_count": n,
             "truncated": bool}. Rows beyond max_rows are dropped and
    "truncated" is set.

    check=True runs validate_readonly_sql() first (use it for any SQL that
    was not written by this codebase, e.g. agent or console SQL).
    """
    if check:
        sql = validate_readonly_sql(sql)
    limit = max_rows or config.MAX_ROWS
    with connect() as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute(f"SET LOCAL statement_timeout = {int(config.STATEMENT_TIMEOUT_MS)}")
            cur.execute(sql, params)
            if cur.description is None:
                return {"columns": [], "rows": [], "row_count": 0, "truncated": False}
            columns = [d.name for d in cur.description]
            fetched = cur.fetchmany(limit + 1)
    truncated = len(fetched) > limit
    rows = [[_json_safe(v) for v in row] for row in fetched[:limit]]
    return {"columns": columns, "rows": rows, "row_count": len(rows), "truncated": truncated}


def run_write(statements: Iterable[tuple[str, dict | Sequence | None]]) -> list[int]:
    """Run INSERT/UPDATE/DELETE statements in ONE transaction.

    Returns the affected row count of each statement. If any statement fails
    the whole transaction is rolled back.
    """
    counts: list[int] = []
    with connect() as conn:
        with conn.cursor() as cur:
            for sql, params in statements:
                cur.execute(sql, params)
                counts.append(cur.rowcount)
    return counts


def scalar(sql: str, params: dict | Sequence | None = None) -> Any:
    result = run_select(sql, params, max_rows=1)
    return result["rows"][0][0] if result["rows"] else None


def column(sql: str, params: dict | Sequence | None = None, max_rows: int = 5000) -> list:
    """First column of a query as a list."""
    return [r[0] for r in run_select(sql, params, max_rows=max_rows)["rows"]]
