"""Game Explorer: filter games with a form, open one, find similar games."""
import streamlit as st

from steam_agent import queries, tools, ui



def compact(n) -> str:
    """50000 -> 50K, 2000000 -> 2M."""
    n = n or 0
    if n >= 1_000_000:
        return f"{n / 1_000_000:g}M"
    return f"{n / 1_000:g}K" if n >= 1_000 else str(n)


st.title("Game Explorer")
st.caption("Filter the catalog without writing SQL. Select a row to see the full game record.")
ui.require_db()

with st.form("filters"):
    c1, c2, c3 = st.columns(3)
    name = c1.text_input("Name contains")
    genres = c2.multiselect("Genres (all selected)", ui.lookup("genre"))
    categories = c3.multiselect("Categories (all selected)", ui.lookup("category"))

    c1, c2, c3 = st.columns(3)
    tags = c1.multiselect("Tags (all selected)", ui.lookup("tag"))
    language = c2.selectbox("Supports language", ["Any"] + ui.lookup("language"))
    full_audio = c3.checkbox("Full audio in that language")
    with c3:
        p1, p2, p3 = st.columns(3)
        windows = p1.checkbox("Windows")
        mac = p2.checkbox("Mac")
        linux = p3.checkbox("Linux")

    c1, c2, c3, c4 = st.columns(4)
    limit_price = c1.checkbox("Limit price")
    max_price = c1.number_input("Max price ($)", min_value=0.0, value=20.0, step=1.0)
    min_positive = c2.number_input("Min positive reviews", min_value=0, value=0, step=100)
    min_pct = c3.slider("Min % positive", 0, 100, 0)
    years = c4.slider("Release year", 1997, 2026, (1997, 2026))

    c1, c2 = st.columns(2)
    sort = c1.selectbox("Sort by", list(queries.SORT_OPTIONS))
    limit = c2.select_slider("Rows", [25, 50, 100, 200], value=50)
    submitted = st.form_submit_button("Search", type="primary")

if submitted:
    st.session_state.explorer_query = queries.search_games(
        name=name, genres=genres, categories=categories, tags=tags,
        windows=windows, mac=mac, linux=linux,
        max_price=max_price if limit_price else None,
        min_positive=int(min_positive), min_pct_positive=min_pct,
        year_from=years[0] if years[0] > 1997 else None,
        year_to=years[1] if years[1] < 2026 else None,
        language=None if language == "Any" else language,
        full_audio=full_audio, sort=sort, limit=limit,
    )

if "explorer_query" not in st.session_state:
    st.info("Set any filters and press Search. With no filters you get the most-reviewed games.")
    st.stop()

sql, params = st.session_state.explorer_query
result = ui.run(sql, params)
if result is None:
    st.stop()

count = result["row_count"]
st.subheader(f"{count} game{'' if count == 1 else 's'}" + (" (limit reached)" if count == params["limit"] else ""))
ui.show_sql(sql, params)
if not result["rows"]:
    st.info("No games match these filters. Remove a filter and search again.")
    st.stop()

df = ui.to_df(result)
event = st.dataframe(
    df, hide_index=True, width="stretch", on_select="rerun",
    selection_mode="single-row", key="explorer_table",
    column_config={
        "price": st.column_config.NumberColumn("price", format="$%.2f"),
        "pct_positive": st.column_config.NumberColumn("% positive", format="%.1f"),
    },
)
selected = event.selection.rows if event and event.selection else []
if not selected:
    st.caption("Select a row (click the box at its left) to open the game.")
    st.stop()

app_id = int(df.iloc[selected[0]]["app_id"])
game = tools.game_details(app_id)
if not game:
    st.warning("That game is no longer in the database.")
    st.stop()

st.divider()
st.header(game["name"])
st.caption(f"App ID {game['app_id']} · released {game['release_date'] or 'unknown'}")

m = st.columns(5)
m[0].metric("Price", f"${game['price']:.2f}" if game["price"] is not None else "n/a")
m[1].metric("% positive", f"{game['pct_positive']}%" if game["pct_positive"] is not None else "n/a")
m[2].metric("Positive reviews", f"{game['positive_reviews'] or 0:,}")
m[3].metric("Peak players", f"{game['peak_ccu'] or 0:,}")
m[4].metric("Est. owners", f"{compact(game['estimated_owners_min'])}–{compact(game['estimated_owners_max'])}")

left, right = st.columns(2)
with left:
    platforms = [p.title() for p in ("windows", "mac", "linux") if game.get(p)]
    st.markdown(f"**Developers:** {', '.join(game['developers']) or 'n/a'}")
    st.markdown(f"**Publishers:** {', '.join(game['publishers']) or 'n/a'}")
    st.markdown(f"**Platforms:** {', '.join(platforms) or 'n/a'}")
    st.markdown(f"**Genres:** {', '.join(game['genres']) or 'n/a'}")
    st.markdown(f"**Categories:** {', '.join(game['categories']) or 'n/a'}")
with right:
    st.markdown(f"**Tags:** {', '.join(game['tags']) or 'n/a'}")
    st.markdown(f"**Languages:** {', '.join(game['languages']) or 'n/a'}")
    st.markdown(f"**Full audio:** {', '.join(game['full_audio_languages']) or 'none'}")
    st.markdown(
        f"**Other:** required age {game['required_age'] or 0} · {game['dlc_count'] or 0} DLC · "
        f"{game['achievements'] or 0} achievements · Metacritic {game['metacritic_score'] or 'n/a'} · "
        f"average playtime {game['average_playtime'] or 0} min"
    )

st.subheader(f"Games similar to {game['name']}")
st.caption("Ranked by the number of genres, tags and categories shared with this game.")
c1, c2, _ = st.columns([1, 1, 3], vertical_alignment="bottom")
sim_price = c1.number_input("Max price ($)", min_value=0.0, value=15.0, step=1.0, key="sim_price")
cap_price = c2.checkbox("Apply max price", value=True, key="sim_cap")
sim_sql, sim_params = queries.similar_games(app_id, sim_price if cap_price else None)
similar = ui.run(sim_sql, sim_params)
if similar is not None:
    st.dataframe(ui.to_df(similar), hide_index=True, width="stretch")
    ui.show_sql(sim_sql, sim_params, "SQL for similar games")
