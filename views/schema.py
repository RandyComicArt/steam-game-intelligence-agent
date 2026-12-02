"""Database: the schema the app runs on, row counts, and a read-only SQL console."""
import pandas as pd
import psycopg
import streamlit as st

from steam_agent import db, tools, ui

st.title("Database")
st.caption("The PostgreSQL schema from Phase 2, as it exists in the connected database.")
ui.require_db()


@st.cache_data(ttl=120, show_spinner="Counting rows…")
def schema_with_counts() -> dict:
    tables = tools._schema_rows()
    for name, info in tables.items():
        info["row_count"] = db.scalar(f'SELECT COUNT(*) FROM "{name}"')
    return tables


tables = schema_with_counts()
entity_names = ["game", "developer", "publisher", "genre", "tag", "category", "language"]

tab_tables, tab_console = st.tabs(["Tables", "SQL console (read-only)"])

with tab_tables:
    overview = pd.DataFrame(
        [
            {
                "table": name,
                "kind": "entity" if name in entity_names else "relationship",
                "rows": info["row_count"],
                "primary key": ", ".join(info["primary_key"]),
                "foreign keys": "; ".join(info["foreign_keys"]),
            }
            for name, info in tables.items()
        ]
    ).sort_values(["kind", "table"])
    st.dataframe(overview, hide_index=True, width="stretch",
                 height=38 + 35 * len(overview),
                 column_config={"rows": st.column_config.NumberColumn("rows", format="localized")})

    choice = st.selectbox("Show columns of", sorted(tables))
    info = tables[choice]
    if info["description"]:
        st.caption(info["description"])
    st.dataframe(pd.DataFrame(info["columns"]), hide_index=True, width="stretch")

with tab_console:
    st.markdown(
        "Run your own `SELECT`. Statements that change data are rejected, and "
        "queries run in a read-only transaction with a time limit."
    )
    default = (
        "SELECT g.name, g.price, g.positive_reviews\n"
        "FROM game g\n"
        "JOIN has_genre hg ON hg.app_id = g.app_id\n"
        "WHERE hg.genre_name = 'RPG'\n"
        "ORDER BY g.positive_reviews DESC\n"
        "LIMIT 10;"
    )
    sql = st.text_area("SQL", default, height=180)
    if st.button("Run query", type="primary"):
        try:
            result = db.run_select(sql, check=True)
        except db.UnsafeSQLError as exc:
            st.error(str(exc))
        except psycopg.Error as exc:
            st.error(f"PostgreSQL error: {str(exc).strip()}")
        else:
            note = " (more rows exist; add a LIMIT)" if result["truncated"] else ""
            st.caption(f"{result['row_count']} rows{note}")
            st.dataframe(ui.to_df(result), hide_index=True, width="stretch")
