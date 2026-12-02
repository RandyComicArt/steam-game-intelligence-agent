"""Tests. They need a PostgreSQL database with the schema loaded, e.g. the
synthetic one from scripts/make_sample_db.py:

    DATABASE_URL=postgresql://localhost/steamdb_sample pytest -q

No Gemini key is needed: the agent loop is tested with a scripted fake model.
"""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from google.genai import types  # noqa: E402

from steam_agent import db, queries, tools  # noqa: E402
from steam_agent.agent import SteamAgent  # noqa: E402


# ------------------------------------------------------------- SQL guard

@pytest.mark.parametrize("sql", [
    "SELECT 1",
    "select name from game where name like '%delete%';",
    "WITH x AS (SELECT 1) SELECT * FROM x",
    "SELECT 'a;b' AS s -- trailing comment",
])
def test_guard_accepts_selects(sql):
    assert db.validate_readonly_sql(sql)


@pytest.mark.parametrize("sql", [
    "",
    "DELETE FROM game",
    "SELECT 1; DROP TABLE game",
    "UPDATE game SET price = 0",
    "WITH d AS (DELETE FROM game RETURNING *) SELECT * FROM d",
    "SELECT pg_read_file('/etc/passwd')",
    "INSERT INTO genre VALUES ('x')",
])
def test_guard_rejects_everything_else(sql):
    with pytest.raises(db.UnsafeSQLError):
        db.validate_readonly_sql(sql)


def test_read_only_transaction_blocks_writes_even_without_guard():
    import psycopg
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        db.run_select("DELETE FROM game WHERE app_id = -1")


def test_row_cap_and_truncated_flag():
    result = db.run_select("SELECT app_id FROM game ORDER BY 1", max_rows=5)
    assert result["row_count"] == 5 and result["truncated"] is True


# ------------------------------------------------------------------ tools

def test_schema_tool_lists_all_thirteen_tables():
    schema = tools.get_database_schema()
    assert set(schema["tables"]) == {
        "game", "developer", "publisher", "genre", "tag", "category", "language",
        "develops", "publishes", "has_genre", "has_tag", "has_category", "supports"}
    assert schema["tables"]["supports"]["primary_key"] == ["app_id", "language_name"]
    assert "Multi-player" in schema["valid_category_names"]


def test_schema_tool_single_table_and_unknown_table():
    tag = tools.get_database_schema("tag")
    assert tag["row_count"] > 0 and "Farming Sim" in tag["values"]
    assert "error" in tools.get_database_schema("no_such_table; DROP TABLE game")


def test_search_game_metadata():
    found = tools.search_game_metadata("stardew")
    assert found["found"] and found["game"]["name"] == "Stardew Valley"
    assert "Farming Sim" in found["game"]["tags"] and found["game"]["developers"]
    assert tools.search_game_metadata("zzzz no such game")["found"] is False


def test_execute_sql_returns_errors_instead_of_raising():
    assert "error" in tools.execute_sql("SELECT nope FROM game")
    assert "error" in tools.execute_sql("DROP TABLE game")
    assert tools.execute_sql("SELECT COUNT(*) AS n FROM game")["rows"][0][0] > 0


def test_verify_result_structural_and_semantic():
    empty = tools.verify_result("x", "SELECT 1 WHERE FALSE", None)
    assert empty["verified"] is False and empty["structural_issues"]
    sql = "SELECT name FROM game ORDER BY name LIMIT 3"
    good = tools.verify_result("three games", sql, None,
                               lambda prompt: {"satisfies_request": True, "issues": []})
    assert good["verified"] is True
    bad = tools.verify_result("three games", sql, None,
                              lambda prompt: {"satisfies_request": False, "issues": ["wrong"]})
    assert bad["verified"] is False and bad["semantic_issues"] == ["wrong"]

    def broken(prompt):
        raise RuntimeError("rate limited")
    assert tools.verify_result("three games", sql, None, broken)["verified"] is True


# ---------------------------------------------------------------- queries

def test_phase1_requests_run_as_page_queries():
    sql, p = queries.search_games(genres=["RPG"], categories=["Multi-player"],
                                  windows=True, max_price=20, min_positive=1000)
    rows = db.run_select(sql, p)
    assert rows["columns"][0] == "app_id"
    for q in (queries.developer_leaderboard(2), queries.genre_summary(),
              queries.common_tags("Strategy", 2021, "English", True),
              queries.hidden_gems("Indie", 85, 100, 100000), queries.releases_per_year()):
        assert db.run_select(*q)["columns"]


def test_similar_games_ranks_by_shared_classifications():
    stardew = db.scalar("SELECT app_id FROM game WHERE name = 'Stardew Valley'")
    result = db.run_select(*queries.similar_games(stardew, max_price=15))
    names = [r[1] for r in result["rows"]]
    assert "Stardew Valley" not in names and names[0] == "Harvest Fields"
    totals = [r[-1] for r in result["rows"]]
    assert totals == sorted(totals, reverse=True)


# ------------------------------------------------------------- agent loop

class FakeModels:
    """Replays scripted model turns and records what the agent sent."""

    def __init__(self, turns):
        self.turns, self.seen = list(turns), []

    def generate_content(self, model, contents, config):
        self.seen.append(contents)
        if getattr(config, "response_mime_type", None) == "application/json":
            return _text('{"satisfies_request": true, "issues": [], "suggestion": ""}')
        return self.turns.pop(0)


class FakeClient:
    def __init__(self, turns):
        self.models = FakeModels(turns)


def _reply(parts):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))])


def _call(name, **args):
    return _reply([types.Part.from_function_call(name=name, args=args)])


def _text(text):
    return _reply([types.Part.from_text(text=text)])


def test_agent_runs_tools_then_answers():
    sql = "SELECT name, price FROM game WHERE price < 20 ORDER BY positive_reviews DESC LIMIT 5"
    client = FakeClient([
        _call("get_database_schema", table_name="category"),
        _call("execute_sql", sql_query="SELECT bad_column FROM game"),   # agent recovers
        _call("execute_sql", sql_query=sql),
        _call("verify_result", user_request="cheap games", sql_query=sql),
        _text("Here are five games.\n\nCriteria: price < $20."),
    ])
    seen_steps = []
    result = SteamAgent(client=client, model="fake").run(
        "cheap games", history=[("user", "hi"), ("model", "hello")], on_step=seen_steps.append)

    assert result.error is None and result.text.startswith("Here are five games")
    assert [s.tool for s in result.steps] == [
        "get_database_schema", "execute_sql", "execute_sql", "verify_result"]
    assert "error" in result.steps[1].result
    assert result.steps[3].result["verified"] is True
    assert result.last_table[0] == sql and result.last_table[1]["row_count"] == 5
    assert len(seen_steps) == 4
    # every tool result was sent back to the model as a function response
    final_contents = client.models.seen[-1]
    assert sum(1 for c in final_contents
               if c.parts and c.parts[0].function_response is not None) == 4


def test_agent_stops_at_step_limit(monkeypatch):
    from steam_agent import config
    monkeypatch.setattr(config, "MAX_AGENT_STEPS", 2)
    client = FakeClient([_call("get_database_schema")] * 3)
    result = SteamAgent(client=client, model="fake").run("loop forever")
    assert result.error == "step limit reached" and len(result.steps) == 2


# ---------------------------------------------------------------- UI pages

@pytest.mark.parametrize("page", ["explorer", "analytics", "manage", "schema", "chat"])
def test_pages_render_without_exceptions(page):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "views" / f"{page}.py"), default_timeout=60).run()
    assert not at.exception, at.exception


def test_chat_page_end_to_end_with_scripted_model(monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from steam_agent import agent as agent_module, config

    sql = "SELECT name, price FROM game ORDER BY positive_reviews DESC LIMIT 3"
    real_agent = agent_module.SteamAgent
    client = FakeClient([
        _call("execute_sql", sql_query=sql),
        _call("verify_result", user_request="top games", sql_query=sql),
        _text("The top three games are listed below.\n\nCriteria: most positive reviews."),
    ])
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake")
    monkeypatch.setattr(agent_module, "SteamAgent",
                        lambda: real_agent(client=client, model="fake"))
    st.cache_resource.clear()

    at = AppTest.from_file(str(ROOT / "views" / "chat.py"), default_timeout=60).run()
    at.chat_input[0].set_value("top games").run()
    st.cache_resource.clear()

    assert not at.exception, at.exception
    assert any("top three games" in m.value for m in at.markdown)
    assert len(at.dataframe) == 1 and len(at.dataframe[0].value) == 3
    assert any(sql in c.value for c in at.code)
    assert len(at.session_state.messages) == 2


def test_explorer_search_and_manage_crud_through_the_ui():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "views" / "explorer.py"), default_timeout=60).run()
    at.button[0].click().run()
    assert not at.exception and at.dataframe

    demo_id = 999999999
    db.run_write([("DELETE FROM game WHERE app_id = %(a)s", {"a": demo_id})])
    at = AppTest.from_file(str(ROOT / "views" / "manage.py"), default_timeout=60).run()
    at.text_input[0].set_value("CSE 412 Demo Game")           # Name
    at.text_input[1].set_value("Brand New Studio")            # Developers
    at.multiselect[0].set_value(["RPG"])                      # Genres
    at.multiselect[3].set_value(["English"])                  # Languages
    at.multiselect[4].set_value(["English"])                  # Full audio
    at.button[0].click().run()
    assert not at.exception and at.success, [e.value for e in at.error]

    game = tools.game_details(demo_id)
    assert game["name"] == "CSE 412 Demo Game" and game["genres"] == ["RPG"]
    assert game["developers"] == ["Brand New Studio"]
    assert game["full_audio_languages"] == ["English"]

    db.run_write([("UPDATE game SET price = 14.99 WHERE app_id = %(a)s", {"a": demo_id})])
    assert tools.game_details(demo_id)["price"] == 14.99
    db.run_write([(f"DELETE FROM {t} WHERE app_id = %(a)s", {"a": demo_id})
                  for t in ["develops", "publishes", "has_genre", "has_tag",
                            "has_category", "supports", "game"]])
    assert tools.game_details(demo_id) is None
