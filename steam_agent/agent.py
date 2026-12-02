"""Lightweight custom agent loop on the Google Gemini API (no agent framework).

    user request -> Gemini picks a tool -> tool runs against PostgreSQL ->
    result goes back to Gemini -> ... -> final natural-language answer

The LLM never answers from its own knowledge of Steam: every fact in the
answer comes from a tool result.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from google import genai
from google.genai import errors, types

from . import config, tools

SYSTEM_PROMPT = """You are the Steam Game Intelligence Agent. You help users explore, compare \
and analyze Steam games stored in a PostgreSQL database.

RULES
- The database is your only source of game data. Never answer from memory. If the \
database does not have something (e.g. reviews text, screenshots), say so.
- Tools: get_database_schema, search_game_metadata, execute_sql, verify_result.
- Before filtering on a genre, category, tag or language, make sure you know the exact \
stored spelling (get_database_schema). For example the category is 'Multi-player'.
- When the user names a specific game, call search_game_metadata first.
- execute_sql takes ONE read-only SELECT. Always add ORDER BY and LIMIT (default 15 \
rows, at most 50 unless asked). Use DISTINCT or GROUP BY when joins can repeat a game.
- If a query errors or returns nothing, fix it and try again.
- After the query that answers the request, call verify_result once, then answer. \
If verification finds a real problem, run a corrected query.
- You may run several queries when a request needs information from an earlier step.

SCHEMA (PostgreSQL)
game(app_id PK, name, release_date DATE, estimated_owners_min, estimated_owners_max, \
peak_ccu, required_age, price, discount, dlc_count, windows BOOL, mac BOOL, linux BOOL, \
metacritic_score, positive_reviews, negative_reviews, achievements, recommendations, \
average_playtime, median_playtime)
developer(developer_id PK, name)      develops(app_id, developer_id)
publisher(publisher_id PK, name)      publishes(app_id, publisher_id)
genre(name PK)                        has_genre(app_id, genre_name)
tag(name PK)                          has_tag(app_id, tag_name)
category(name PK)                     has_category(app_id, category_name)
language(name PK)                     supports(app_id, language_name, full_audio BOOL)

INTERPRETING VAGUE TERMS (state the criteria you used in the answer)
- percent positive = 100.0 * positive_reviews / NULLIF(positive_reviews + negative_reviews, 0)
- "highly rated": percent positive >= 85 with at least 100 total reviews
- "low ownership" / "hidden gem" / "may not have heard of": estimated_owners_max <= 100000
- "indie": genre 'Indie'.  "multiplayer": category 'Multi-player'.  "free": price = 0
- "similar to X": rank other games by the number of genres, tags and categories they \
share with X (count shared rows from has_genre, has_tag, has_category), excluding X.
- playtime columns are in minutes. price is in US dollars.

ANSWER FORMAT
- Short and direct, in Markdown. Lead with the answer.
- For lists of games use a Markdown table with the most useful columns.
- End with one line starting "Criteria:" that states the filters and definitions used.
- The app shows the full result table and the SQL separately, so do not paste SQL."""


@dataclass
class Step:
    """One tool call made while answering a request."""
    tool: str
    args: dict
    result: dict
    seconds: float = 0.0


@dataclass
class AgentResult:
    text: str
    steps: list[Step] = field(default_factory=list)
    error: str | None = None

    @property
    def last_table(self) -> tuple[str, dict] | None:
        """(sql, result) of the last successful execute_sql call, if any."""
        for step in reversed(self.steps):
            if step.tool == "execute_sql" and "error" not in step.result:
                return step.args.get("sql_query", ""), step.result
        return None


class AgentError(RuntimeError):
    pass


def friendly_api_error(exc: Exception) -> str:
    code = getattr(exc, "code", None)
    if code == 429:
        return ("Gemini rate limit reached (free tier). Wait about a minute and try "
                "again, or set GEMINI_MODEL to a Flash-Lite model in .env.")
    if code in (401, 403) or (code == 400 and "API key" in str(exc)):
        return "Gemini rejected the API key. Check GEMINI_API_KEY in your .env file."
    if code == 404:
        return (f"Gemini model '{config.GEMINI_MODEL}' was not found. Set GEMINI_MODEL "
                "in .env to a model listed in Google AI Studio.")
    if code and code >= 500:
        return "Gemini is temporarily unavailable. Try again in a moment."
    return f"Gemini API error: {exc}"


class SteamAgent:
    def __init__(self, client: Any = None, model: str | None = None):
        if client is None:
            if not config.GEMINI_API_KEY:
                raise AgentError("GEMINI_API_KEY is not set. Add it to your .env file.")
            client = genai.Client(api_key=config.GEMINI_API_KEY)
        self.client = client
        self.model = model or config.GEMINI_MODEL
        self._config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=[types.Tool(function_declarations=tools.TOOL_DECLARATIONS)],
            temperature=0.1,
        )

    # ------------------------------------------------------------ LLM calls

    def _generate(self, contents, cfg):
        """generate_content with a short retry on rate limits / server errors."""
        delays = [4, 12]
        while True:
            try:
                return self.client.models.generate_content(
                    model=self.model, contents=contents, config=cfg
                )
            except errors.APIError as exc:
                retryable = getattr(exc, "code", None) in (429, 500, 503)
                if retryable and delays:
                    time.sleep(delays.pop(0))
                    continue
                raise

    def _llm_json(self, prompt: str) -> dict:
        """Used by verify_result for its semantic check."""
        response = self._generate(
            prompt,
            types.GenerateContentConfig(
                response_mime_type="application/json", temperature=0.0
            ),
        )
        return json.loads(response.text or "{}")

    # ---------------------------------------------------------------- tools

    def _call_tool(self, name: str, args: dict, sql_results: dict[str, dict]) -> dict:
        if name == "get_database_schema":
            return tools.get_database_schema(args.get("table_name"))
        if name == "search_game_metadata":
            return tools.search_game_metadata(args.get("game_name", ""))
        if name == "execute_sql":
            sql = args.get("sql_query", "")
            result = tools.execute_sql(sql)
            sql_results[sql.strip()] = result
            return result
        if name == "verify_result":
            sql = args.get("sql_query", "")
            return tools.verify_result(
                args.get("user_request", ""),
                sql,
                sql_results.get(sql.strip()),
                self._llm_json if config.VERIFY_WITH_LLM else None,
            )
        return {"error": f"Unknown tool '{name}'."}

    @staticmethod
    def _for_llm(name: str, result: dict) -> dict:
        """Trim big results before sending them back to the model."""
        if name == "execute_sql" and "rows" in result:
            keep = config.ROWS_SENT_TO_LLM
            if len(result["rows"]) > keep:
                return {
                    **result,
                    "rows": result["rows"][:keep],
                    "note": f"Showing the first {keep} of {result['row_count']} rows.",
                }
        return result

    # ----------------------------------------------------------------- loop

    def run(
        self,
        user_message: str,
        history: list[tuple[str, str]] | None = None,
        on_step: Callable[[Step], None] | None = None,
    ) -> AgentResult:
        """Answer one request.

        history - earlier turns as (role, text), role is "user" or "model".
        on_step - called after every tool call (the UI uses it for live progress).
        """
        contents: list[Any] = [
            types.Content(role=role, parts=[types.Part.from_text(text=text)])
            for role, text in (history or [])
        ]
        contents.append(
            types.Content(role="user", parts=[types.Part.from_text(text=user_message)])
        )
        steps: list[Step] = []
        sql_results: dict[str, dict] = {}

        try:
            for _ in range(config.MAX_AGENT_STEPS):
                response = self._generate(contents, self._config)
                calls = response.function_calls or []
                if not calls:
                    text = (response.text or "").strip()
                    if not text:
                        text = "I could not produce an answer for that request. Try rephrasing it."
                    return AgentResult(text=text, steps=steps)

                # Keep the model's own turn (it carries the function calls).
                contents.append(response.candidates[0].content)
                reply_parts = []
                for call in calls:
                    args = dict(call.args or {})
                    started = time.perf_counter()
                    result = self._call_tool(call.name, args, sql_results)
                    step = Step(call.name, args, result, time.perf_counter() - started)
                    steps.append(step)
                    if on_step:
                        on_step(step)
                    reply_parts.append(
                        types.Part.from_function_response(
                            name=call.name, response=self._for_llm(call.name, result)
                        )
                    )
                contents.append(types.Content(role="user", parts=reply_parts))

            return AgentResult(
                text=("I ran out of steps before finishing. The queries I ran are "
                      "shown below; try a more specific request."),
                steps=steps,
                error="step limit reached",
            )
        except errors.APIError as exc:
            message = friendly_api_error(exc)
            return AgentResult(text=message, steps=steps, error=message)
