"""Market Insights: ready-made analyses with adjustable parameters."""
import streamlit as st

from steam_agent import queries, ui

st.title("Market Insights")
st.caption("Aggregate views of the Steam catalog. Every chart shows the SQL behind it.")
ui.require_db()

genres = ui.lookup("genre")


def default_index(options: list[str], wanted: str) -> int:
    return options.index(wanted) if wanted in options else 0


tab_dev, tab_tags, tab_gems, tab_market = st.tabs(
    ["Developer leaderboard", "Common tags", "Hidden gems", "Catalog overview"]
)

with tab_dev:
    st.markdown("Developers with at least N games, ranked by average percentage of positive reviews.")
    min_games = st.slider("Minimum games released", 2, 50, 10)
    sql, params = queries.developer_leaderboard(min_games)
    result = ui.run(sql, params)
    if result:
        st.dataframe(ui.to_df(result), hide_index=True, width="stretch")
        ui.show_sql(sql, params)

with tab_tags:
    st.markdown("Most common tags among games of one genre.")
    c1, c2, c3, c4 = st.columns(4)
    genre = c1.selectbox("Genre", genres, index=default_index(genres, "Strategy"), key="tags_genre")
    year_from = c2.number_input("Released in or after", 1997, 2026, 2021)
    languages = ["Any"] + ui.lookup("language")
    language = c3.selectbox("Language", languages, index=default_index(languages, "English"))
    full_audio = c4.checkbox("Full audio only", value=True)
    sql, params = queries.common_tags(
        genre, int(year_from), None if language == "Any" else language, full_audio
    )
    result = ui.run(sql, params)
    if result:
        if result["rows"]:
            df = ui.to_df(result)
            st.bar_chart(df, x="tag", y="game_count", horizontal=True, sort="-game_count",
                         x_label="Games", y_label="Tag")
        else:
            st.info("No games match. Try an earlier year or another language.")
        ui.show_sql(sql, params)

with tab_gems:
    st.markdown("Well-reviewed games that few people own.")
    c1, c2, c3, c4 = st.columns(4)
    genre = c1.selectbox("Genre", genres, index=default_index(genres, "Indie"), key="gems_genre")
    min_pct = c2.slider("Min % positive", 50, 100, 90)
    min_reviews = c3.number_input("Min total reviews", 10, 100000, 100, step=50)
    max_owners = c4.select_slider(
        "Max estimated owners", [20000, 50000, 100000, 200000, 500000], value=100000,
        format_func=lambda v: f"{v:,}",
    )
    sql, params = queries.hidden_gems(genre, min_pct, int(min_reviews), max_owners)
    result = ui.run(sql, params)
    if result:
        st.dataframe(ui.to_df(result), hide_index=True, width="stretch")
        ui.show_sql(sql, params)

with tab_market:
    sql, params = queries.releases_per_year()
    result = ui.run(sql, params)
    if result and result["rows"]:
        st.markdown("**Games released per year**")
        st.bar_chart(ui.to_df(result), x="year", y="games_released",
                     x_label="Release year", y_label="Games")
        ui.show_sql(sql, params, "SQL for releases per year")

    sql, params = queries.genre_summary()
    result = ui.run(sql, params)
    if result and result["rows"]:
        st.markdown("**Genres: size, average price, average % positive**")
        st.dataframe(
            ui.to_df(result), hide_index=True, width="stretch",
            column_config={"avg_price": st.column_config.NumberColumn("avg_price", format="$%.2f")},
        )
        ui.show_sql(sql, params, "SQL for genre summary")
