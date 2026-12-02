"""Small Streamlit helpers shared by the pages."""
from __future__ import annotations

import pandas as pd
import psycopg
import streamlit as st

from . import config, db

LOOKUP_TABLES = ("genre", "category", "tag", "language")


def to_df(result: dict) -> pd.DataFrame:
    return pd.DataFrame(result["rows"], columns=result["columns"])


@st.cache_data(ttl=600, show_spinner=False)
def lookup(table: str) -> list[str]:
    """All names in genre / category / tag / language (cached for 10 minutes)."""
    if table not in LOOKUP_TABLES:
        raise ValueError(table)
    return db.column(f"SELECT name FROM {table} ORDER BY 1")


@st.cache_data(ttl=30, show_spinner=False)
def db_status() -> tuple[bool, str]:
    try:
        games = db.scalar("SELECT COUNT(*) FROM game")
        return True, f"{games:,} games"
    except Exception as exc:  # connection refused, missing table, ...
        return False, str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__


def require_db() -> None:
    """Stop the page with setup help when PostgreSQL is not reachable."""
    ok, detail = db_status()
    if not ok:
        st.error(f"Cannot reach the database: {detail}")
        st.markdown(
            "Check that PostgreSQL is running and that `DATABASE_URL` in `.env` "
            f"points at the Steam database. Current value: `{_safe_url()}`"
        )
        st.stop()


def _safe_url() -> str:
    """DATABASE_URL with any password hidden."""
    url = config.DATABASE_URL
    if "@" in url and "://" in url:
        scheme, rest = url.split("://", 1)
        creds, host = rest.rsplit("@", 1)
        user = creds.split(":", 1)[0]
        return f"{scheme}://{user}:***@{host}" if ":" in creds else url
    return url


def bound_sql(sql: str, params: dict | None) -> str:
    """The SQL with its parameters filled in, for display."""
    if not params:
        return sql
    try:
        with db.connect() as conn:
            return psycopg.ClientCursor(conn).mogrify(sql, params)
    except Exception:
        return f"{sql}\n-- parameters: {params}"


def show_sql(sql: str, params: dict | None = None, label: str = "SQL for this result") -> None:
    with st.expander(label):
        st.code(bound_sql(sql, params), language="sql")


def run(sql: str, params: dict | None = None, max_rows: int | None = None) -> dict | None:
    """run_select with errors shown on the page instead of a traceback."""
    try:
        return db.run_select(sql, params, max_rows=max_rows)
    except psycopg.Error as exc:
        st.error(f"Database error: {str(exc).strip()}")
        return None


def pick_game(key: str, label: str = "Find a game by name or App ID") -> int | None:
    """Text box + match list. Returns the chosen app_id, or None."""
    text = st.text_input(label, key=f"{key}_text", placeholder="e.g. Stardew Valley or 413150")
    if not text.strip():
        return None
    if text.strip().isdigit():
        found = run("SELECT app_id, name FROM game WHERE app_id = %(id)s",
                    {"id": int(text.strip())})
    else:
        found = run(
            """SELECT app_id, name FROM game WHERE name ILIKE %(p)s
               ORDER BY (LOWER(name) = LOWER(%(n)s)) DESC,
                        positive_reviews + negative_reviews DESC
               LIMIT 15""",
            {"p": f"%{text.strip()}%", "n": text.strip()},
        )
    if not found or not found["rows"]:
        st.info("No game matches that.")
        return None
    options = {f"{name}  (App ID {app_id})": app_id for app_id, name in found["rows"]}
    choice = st.selectbox("Matching games", list(options), key=f"{key}_choice")
    return options[choice]
