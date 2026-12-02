"""The four agent tools from the Phase 1 proposal.

    get_database_schema(table_name?)        -> schema information
    search_game_metadata(game_name)         -> a game and its related metadata
    execute_sql(sql_query)                  -> query result rows
    verify_result(user_request, sql_query)  -> verification feedback

Each tool returns a JSON-serialisable dict. Errors are returned as
{"error": "..."} instead of raised, so the agent can read them and retry.
"""
from __future__ import annotations

import json
from typing import Any, Callable

import psycopg

from . import config, db, queries

TABLE_NOTES = {
    "game": "One row per Steam game. Platform flags and statistics are columns here.",
    "developer": "Studios. Linked to games through develops.",
    "publisher": "Publishers. Linked to games through publishes.",
    "genre": "Genre names (e.g. RPG, Strategy, Indie).",
    "tag": "Community tag names (e.g. Farming Sim, Roguelike).",
    "category": "Steam feature categories (e.g. Multi-player, Co-op).",
    "language": "Language names.",
    "develops": "GAME - DEVELOPER relationship (many-to-many).",
    "publishes": "GAME - PUBLISHER relationship (many-to-many).",
    "has_genre": "GAME - GENRE relationship (many-to-many).",
    "has_tag": "GAME - TAG relationship (many-to-many).",
    "has_category": "GAME - CATEGORY relationship (many-to-many).",
    "supports": "GAME - LANGUAGE relationship; full_audio is TRUE when the "
                "game has full audio in that language.",
}

# Small lookup tables whose exact spellings the agent needs for WHERE clauses.
VALUE_TABLES = {"genre": 100, "category": 100, "tag": 600, "language": 200}


# ------------------------------------------------------------------ schema

def _schema_rows() -> dict[str, dict]:
    cols = db.run_select(
        """SELECT table_name, column_name, data_type, is_nullable
           FROM information_schema.columns
           WHERE table_schema = 'public'
           ORDER BY table_name, ordinal_position""",
        max_rows=2000,
    )["rows"]
    pks = db.run_select(
        """SELECT tc.table_name, kcu.column_name
           FROM information_schema.table_constraints tc
           JOIN information_schema.key_column_usage kcu
             ON kcu.constraint_name = tc.constraint_name
            AND kcu.table_schema = tc.table_schema
           WHERE tc.table_schema = 'public' AND tc.constraint_type = 'PRIMARY KEY'
           ORDER BY tc.table_name, kcu.ordinal_position""",
        max_rows=2000,
    )["rows"]
    fks = db.run_select(
        """SELECT tc.table_name, kcu.column_name, ccu.table_name, ccu.column_name
           FROM information_schema.table_constraints tc
           JOIN information_schema.key_column_usage kcu
             ON kcu.constraint_name = tc.constraint_name
            AND kcu.table_schema = tc.table_schema
           JOIN information_schema.constraint_column_usage ccu
             ON ccu.constraint_name = tc.constraint_name
            AND ccu.table_schema = tc.table_schema
           WHERE tc.table_schema = 'public' AND tc.constraint_type = 'FOREIGN KEY'
           ORDER BY tc.table_name, kcu.column_name""",
        max_rows=2000,
    )["rows"]

    tables: dict[str, dict] = {}
    for table, column, dtype, nullable in cols:
        entry = tables.setdefault(
            table,
            {"description": TABLE_NOTES.get(table, ""), "columns": [],
             "primary_key": [], "foreign_keys": []},
        )
        entry["columns"].append(
            {"name": column, "type": dtype, "nullable": nullable == "YES"}
        )
    for table, column in pks:
        if table in tables:
            tables[table]["primary_key"].append(column)
    for table, column, ref_table, ref_column in fks:
        if table in tables:
            tables[table]["foreign_keys"].append(f"{column} -> {ref_table}.{ref_column}")
    return tables


def get_database_schema(table_name: str | None = None) -> dict:
    """Tables, columns, keys and relationships. With a table name, also row
    count and (for genre/category/tag/language) the exact stored values."""
    try:
        tables = _schema_rows()
        if not table_name:
            return {
                "tables": tables,
                "valid_genre_names": db.column("SELECT name FROM genre ORDER BY 1"),
                "valid_category_names": db.column("SELECT name FROM category ORDER BY 1"),
                "hint": "Call again with table_name='tag' or 'language' for those value lists.",
            }
        name = table_name.strip().lower()
        if name not in tables:
            return {"error": f"No table named '{table_name}'.", "tables": sorted(tables)}
        info = dict(tables[name])
        # name is validated against the catalog above, so it is safe to embed.
        info["row_count"] = db.scalar(f'SELECT COUNT(*) FROM "{name}"')
        if name in VALUE_TABLES:
            info["values"] = db.column(
                f'SELECT name FROM "{name}" ORDER BY 1', max_rows=VALUE_TABLES[name]
            )
        return {"table": name, **info}
    except psycopg.Error as exc:
        return {"error": f"Database error: {exc}".strip()}


# ---------------------------------------------------------------- metadata

def game_details(app_id: int) -> dict | None:
    """Every GAME attribute plus related developers, publishers, genres,
    categories, tags and languages for one app_id."""
    sql, params = queries.game_row(app_id)
    result = db.run_select(sql, params, max_rows=1)
    if not result["rows"]:
        return None
    details = dict(zip(result["columns"], result["rows"][0]))
    total = (details.get("positive_reviews") or 0) + (details.get("negative_reviews") or 0)
    details["pct_positive"] = (
        round(100.0 * details["positive_reviews"] / total, 1) if total else None
    )
    for key, (link_sql, link_params) in queries.game_links(app_id).items():
        details[key] = db.column(link_sql, link_params)
    return details


def search_game_metadata(game_name: str) -> dict:
    """Find a game by name (exact match first, then partial) and return its
    metadata plus other close name matches."""
    try:
        name = (game_name or "").strip()
        if not name:
            return {"error": "game_name is required."}
        matches = db.run_select(
            """SELECT app_id, name, release_date
               FROM game
               WHERE name ILIKE %(pattern)s
               ORDER BY (LOWER(name) = LOWER(%(name)s)) DESC,
                        positive_reviews + negative_reviews DESC
               LIMIT 6""",
            {"pattern": f"%{name}%", "name": name},
        )["rows"]
        if not matches:
            return {"found": False, "message": f"No game name contains '{name}'."}
        return {
            "found": True,
            "game": game_details(matches[0][0]),
            "other_matches": [
                {"app_id": m[0], "name": m[1], "release_date": m[2]} for m in matches[1:]
            ],
        }
    except psycopg.Error as exc:
        return {"error": f"Database error: {exc}".strip()}


# --------------------------------------------------------------------- sql

def execute_sql(sql_query: str) -> dict:
    """Run one read-only SELECT and return its rows (capped at MAX_ROWS)."""
    try:
        return db.run_select(sql_query, check=True)
    except db.UnsafeSQLError as exc:
        return {"error": str(exc)}
    except psycopg.errors.QueryCanceled:
        return {"error": "Query timed out. Add filters or a LIMIT and try again."}
    except psycopg.Error as exc:
        return {"error": f"PostgreSQL error: {exc}".strip()}


# ------------------------------------------------------------------ verify

def structural_checks(sql_query: str, result: dict) -> list[str]:
    """Checks that need no LLM: errors, empty/truncated/duplicate results."""
    issues: list[str] = []
    if "error" in result:
        return [f"The query failed: {result['error']}"]
    rows, columns = result["rows"], result["columns"]
    if not rows:
        issues.append(
            "The query returned 0 rows. Check spellings of genre/category/tag "
            "names with get_database_schema, or relax a filter."
        )
    if result.get("truncated"):
        issues.append(
            f"Only the first {len(rows)} rows were kept. Add ORDER BY and LIMIT "
            "so the most relevant rows come first."
        )
    if rows and len({json.dumps(r, default=str) for r in rows}) < len(rows):
        issues.append("The result has duplicate rows. Use DISTINCT or GROUP BY.")
    for i, col in enumerate(columns):
        if rows and all(r[i] is None for r in rows):
            issues.append(f"Column '{col}' is NULL in every row.")
    lowered = sql_query.lower()
    if rows and len(rows) > 1 and "order by" not in lowered:
        issues.append("No ORDER BY: the row order is arbitrary.")
    return issues


VERIFY_PROMPT = """You are checking a SQL answer for a Steam games database.

User request:
{request}

SQL that was run:
{sql}

Result: {row_count} rows{truncated}. Columns: {columns}
First rows:
{rows}

Does the SQL correctly and completely answer the user request? Check every
filter the user asked for (price, platform, dates, review counts, genre,
category, tag, language/full audio), the aggregation, and the sort order.
Reply with JSON only:
{{"satisfies_request": true or false,
  "issues": ["short issue", ...],
  "suggestion": "what to change in the SQL, or empty string"}}"""


def verify_result(
    user_request: str,
    sql_query: str,
    result: dict | None,
    llm_json: Callable[[str], dict] | None = None,
) -> dict:
    """Check whether a query result satisfies the user's request.

    result   - the stored result of sql_query (re-run when None).
    llm_json - optional callable: prompt -> parsed JSON dict (the semantic
               check). When it is missing or fails, only structural checks run.
    """
    if result is None:
        result = execute_sql(sql_query)
    issues = structural_checks(sql_query, result)
    feedback: dict[str, Any] = {
        "row_count": result.get("row_count", 0),
        "structural_issues": issues,
    }
    semantic_ok = True
    if llm_json is not None and "error" not in result:
        prompt = VERIFY_PROMPT.format(
            request=user_request,
            sql=sql_query,
            row_count=result["row_count"],
            truncated=" (truncated)" if result.get("truncated") else "",
            columns=", ".join(result["columns"]),
            rows=json.dumps(result["rows"][:15], default=str),
        )
        try:
            verdict = llm_json(prompt)
            semantic_ok = bool(verdict.get("satisfies_request", True))
            feedback["semantic_issues"] = list(verdict.get("issues") or [])
            feedback["suggestion"] = verdict.get("suggestion") or ""
        except Exception as exc:  # rate limit, bad JSON, network...
            feedback["semantic_check"] = f"skipped ({type(exc).__name__})"
    else:
        feedback["semantic_check"] = "skipped"

    blocking = [i for i in issues if not i.startswith("No ORDER BY")]
    feedback["verified"] = semantic_ok and not blocking
    feedback["next_step"] = (
        "Result looks right. Write the final answer."
        if feedback["verified"]
        else "Fix the issues with another execute_sql call, or explain the limitation."
    )
    return feedback


# ------------------------------------------------- declarations for Gemini

TOOL_DECLARATIONS = [
    {
        "name": "get_database_schema",
        "description": (
            "Inspect the PostgreSQL schema: tables, columns, primary keys, foreign "
            "keys. Without arguments it returns every table plus the exact valid "
            "genre and category names. With table_name it returns that table's "
            "details, its row count and, for genre/category/tag/language, the "
            "exact stored values. Use it before filtering on a name you are not "
            "sure how the database spells."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "table_name": {
                    "type": "string",
                    "description": "Optional table name, e.g. 'game', 'tag', 'supports'.",
                }
            },
        },
    },
    {
        "name": "search_game_metadata",
        "description": (
            "Look up one game by (partial) name. Returns all of its attributes and "
            "its developers, publishers, genres, categories, tags and languages, "
            "plus other games with similar names. Use it when the user names a "
            "specific game, e.g. to find games similar to it."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "game_name": {"type": "string", "description": "Full or partial game name."}
            },
            "required": ["game_name"],
        },
    },
    {
        "name": "execute_sql",
        "description": (
            "Run ONE read-only PostgreSQL SELECT (or WITH ... SELECT) and get the "
            "rows back. Supports filtering, joins, aggregation, grouping and "
            "sorting. Always include ORDER BY and LIMIT. On a SQL error the "
            "error message is returned so you can fix the query."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "sql_query": {"type": "string", "description": "A single SELECT statement."}
            },
            "required": ["sql_query"],
        },
    },
    {
        "name": "verify_result",
        "description": (
            "Check that the result of a query you already ran with execute_sql "
            "really satisfies the user's request. Returns verification feedback "
            "and whether another query is needed. Call it before the final answer."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "user_request": {
                    "type": "string",
                    "description": "The user's request, restated in full.",
                },
                "sql_query": {
                    "type": "string",
                    "description": "The exact SQL passed to execute_sql.",
                },
            },
            "required": ["user_request", "sql_query"],
        },
    },
]
