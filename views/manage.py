"""Manage Data: INSERT, UPDATE and DELETE on the game catalog."""
import datetime as dt

import psycopg
import streamlit as st

from steam_agent import db, tools, ui

RELATIONSHIP_TABLES = ["develops", "publishes", "has_genre", "has_tag", "has_category", "supports"]

st.title("Manage Data")
st.caption("Add a game, edit a game, or delete a game. Each action runs in one transaction.")
ui.require_db()


def names(text: str) -> list[str]:
    return [n.strip() for n in text.split(",") if n.strip()]


def execute(statements: list, success: str) -> bool:
    """Run the statements in one transaction and report the outcome."""
    try:
        counts = db.run_write(statements)
    except psycopg.errors.UniqueViolation:
        st.error("That App ID already exists. Choose a different App ID.")
        return False
    except psycopg.Error as exc:
        st.error(f"The database rejected the change, nothing was saved: {str(exc).strip()}")
        return False
    st.success(f"{success} ({sum(c for c in counts if c > 0)} rows affected)")
    with st.expander("SQL that was run"):
        st.code(";\n".join(ui.bound_sql(sql, params) for sql, params in statements) + ";",
                language="sql")
    ui.db_status.clear()
    return True


def party_statements(kind: str, link: str, app_id: int, party_names: list[str]) -> list:
    """Create a developer/publisher if the name is new, then link it to the game."""
    out = []
    for n in party_names:
        p = {"app_id": app_id, "name": n}
        out.append((
            f"INSERT INTO {kind} ({kind}_id, name) "
            f"SELECT COALESCE(MAX({kind}_id), 0) + 1, %(name)s FROM {kind} "
            f"HAVING NOT EXISTS (SELECT 1 FROM {kind} WHERE name = %(name)s)", p))
        out.append((
            f"INSERT INTO {link} (app_id, {kind}_id) "
            f"SELECT %(app_id)s, MIN({kind}_id) FROM {kind} WHERE name = %(name)s", p))
    return out


tab_add, tab_edit, tab_delete = st.tabs(["Add a game", "Edit a game", "Delete a game"])

# ----------------------------------------------------------------------- add
with tab_add:
    with st.form("add_game"):
        c1, c2, c3 = st.columns(3)
        app_id = c1.number_input("App ID *", min_value=1, value=999999999, step=1)
        name = c2.text_input("Name *", placeholder="CSE 412 Demo Game")
        release = c3.date_input("Release date", value=dt.date.today(),
                                min_value=dt.date(1990, 1, 1))

        c1, c2, c3, c4 = st.columns(4)
        price = c1.number_input("Price ($)", min_value=0.0, value=19.99, step=1.0)
        discount = c2.number_input("Discount (%)", 0, 100, 0)
        required_age = c3.number_input("Required age", 0, 21, 0)
        dlc_count = c4.number_input("DLC count", 0, 10000, 0)

        c1, c2, c3 = st.columns(3)
        windows = c1.checkbox("Windows", value=True)
        mac = c2.checkbox("Mac")
        linux = c3.checkbox("Linux")

        c1, c2 = st.columns(2)
        developers = c1.text_input("Developers (comma separated)")
        publishers = c2.text_input("Publishers (comma separated)")
        c1, c2, c3 = st.columns(3)
        genres = c1.multiselect("Genres", ui.lookup("genre"))
        categories = c2.multiselect("Categories", ui.lookup("category"))
        tags = c3.multiselect("Tags", ui.lookup("tag"))
        c1, c2 = st.columns(2)
        languages = c1.multiselect("Supported languages", ui.lookup("language"))
        audio = c2.multiselect("…of which full audio", ui.lookup("language"))
        add = st.form_submit_button("Add game", type="primary")

    if add:
        if not name.strip():
            st.error("Name is required.")
        else:
            aid = int(app_id)
            statements = [(
                """INSERT INTO game
   (app_id, name, release_date, estimated_owners_min, estimated_owners_max,
    peak_ccu, required_age, price, discount, dlc_count, windows, mac, linux,
    metacritic_score, positive_reviews, negative_reviews, achievements,
    recommendations, average_playtime, median_playtime)
VALUES
   (%(app_id)s, %(name)s, %(release)s, 0, 0, 0, %(age)s, %(price)s, %(discount)s,
    %(dlc)s, %(windows)s, %(mac)s, %(linux)s, 0, 0, 0, 0, 0, 0, 0)""",
                {"app_id": aid, "name": name.strip(), "release": release,
                 "age": required_age, "price": price, "discount": discount,
                 "dlc": dlc_count, "windows": windows, "mac": mac, "linux": linux},
            )]
            statements += party_statements("developer", "develops", aid, names(developers))
            statements += party_statements("publisher", "publishes", aid, names(publishers))
            for table, col, values in (("has_genre", "genre_name", genres),
                                       ("has_category", "category_name", categories),
                                       ("has_tag", "tag_name", tags)):
                for v in values:
                    statements.append((
                        f"INSERT INTO {table} (app_id, {col}) VALUES (%(app_id)s, %(v)s)",
                        {"app_id": aid, "v": v}))
            for lang in sorted(set(languages) | set(audio)):
                statements.append((
                    "INSERT INTO supports (app_id, language_name, full_audio) "
                    "VALUES (%(app_id)s, %(v)s, %(audio)s)",
                    {"app_id": aid, "v": lang, "audio": lang in audio}))
            execute(statements, f"Added '{name.strip()}' with App ID {aid}.")

# ---------------------------------------------------------------------- edit
with tab_edit:
    edit_id = ui.pick_game("edit")
    game = tools.game_details(edit_id) if edit_id else None
    if game:
        with st.form(f"edit_{edit_id}"):
            c1, c2 = st.columns(2)
            new_name = c1.text_input("Name", game["name"])
            has_date = game["release_date"] is not None
            new_release = c2.date_input(
                "Release date",
                value=dt.date.fromisoformat(game["release_date"]) if has_date else None,
                min_value=dt.date(1990, 1, 1),
            )
            c1, c2, c3, c4 = st.columns(4)
            new_price = c1.number_input("Price ($)", min_value=0.0,
                                        value=float(game["price"] or 0), step=1.0)
            new_discount = c2.number_input("Discount (%)", 0, 100, int(game["discount"] or 0))
            new_pos = c3.number_input("Positive reviews", min_value=0,
                                      value=int(game["positive_reviews"] or 0))
            new_neg = c4.number_input("Negative reviews", min_value=0,
                                      value=int(game["negative_reviews"] or 0))
            c1, c2, c3, c4 = st.columns(4)
            new_meta = c1.number_input("Metacritic score", 0, 100,
                                       int(game["metacritic_score"] or 0))
            new_windows = c2.checkbox("Windows", bool(game["windows"]))
            new_mac = c3.checkbox("Mac", bool(game["mac"]))
            new_linux = c4.checkbox("Linux", bool(game["linux"]))
            save = st.form_submit_button("Save changes", type="primary")
        if save:
            if not new_name.strip():
                st.error("Name is required.")
            else:
                execute([(
                    """UPDATE game
SET name = %(name)s, release_date = %(release)s, price = %(price)s,
    discount = %(discount)s, positive_reviews = %(pos)s, negative_reviews = %(neg)s,
    metacritic_score = %(meta)s, windows = %(windows)s, mac = %(mac)s, linux = %(linux)s
WHERE app_id = %(app_id)s""",
                    {"name": new_name.strip(), "release": new_release, "price": new_price,
                     "discount": new_discount, "pos": new_pos, "neg": new_neg,
                     "meta": new_meta, "windows": new_windows, "mac": new_mac,
                     "linux": new_linux, "app_id": edit_id},
                )], f"Updated '{new_name.strip()}'.")

# -------------------------------------------------------------------- delete
with tab_delete:
    delete_id = ui.pick_game("delete")
    game = tools.game_details(delete_id) if delete_id else None
    if game:
        st.warning(
            f"This permanently deletes **{game['name']}** (App ID {delete_id}) and its links to "
            f"{len(game['developers'])} developers, {len(game['publishers'])} publishers, "
            f"{len(game['genres'])} genres, {len(game['categories'])} categories, "
            f"{len(game['tags'])} tags and {len(game['languages'])} languages."
        )
        confirm = st.checkbox("I understand this cannot be undone", key=f"confirm_{delete_id}")
        if st.button("Delete game", type="primary", disabled=not confirm):
            p = {"app_id": delete_id}
            statements = [(f"DELETE FROM {t} WHERE app_id = %(app_id)s", p)
                          for t in RELATIONSHIP_TABLES]
            statements.append(("DELETE FROM game WHERE app_id = %(app_id)s", p))
            execute(statements, f"Deleted '{game['name']}'.")
