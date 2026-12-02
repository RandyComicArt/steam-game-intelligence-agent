"""Ask the Agent: natural-language requests answered from PostgreSQL."""
import streamlit as st

from steam_agent import config, ui
from steam_agent.agent import AgentError, AgentResult, Step, SteamAgent

EXAMPLES = [
    "Find multiplayer RPGs under $20 that support Windows and have at least 1,000 positive reviews",
    "Which developers have released at least ten games, and what is the average "
    "percentage of positive reviews for their games?",
    "Find highly rated indie games with relatively low estimated ownership that I may not have heard of",
    "What are the most common tags among strategy games released after 2020 that support full English audio?",
    "Find games similar to Stardew Valley based on shared genres, tags, and categories that cost less than $15",
]
TOOL_LABELS = {
    "get_database_schema": "Inspected the schema",
    "search_game_metadata": "Looked up a game",
    "execute_sql": "Ran a SQL query",
    "verify_result": "Verified the result",
}


@st.cache_resource(show_spinner=False)
def get_agent() -> SteamAgent:
    return SteamAgent()


def step_summary(step: Step) -> str:
    label = TOOL_LABELS.get(step.tool, step.tool)
    r = step.result
    if "error" in r:
        return f"{label}: error, retrying"
    if step.tool == "execute_sql":
        return f"{label}: {r['row_count']} rows"
    if step.tool == "search_game_metadata":
        return f"{label}: {r['game']['name']}" if r.get("found") else f"{label}: no match"
    if step.tool == "verify_result":
        return f"{label}: {'passed' if r.get('verified') else 'found issues'}"
    if step.tool == "get_database_schema" and step.args.get("table_name"):
        return f"{label}: {step.args['table_name']}"
    return label


def render_steps(steps: list[Step]) -> None:
    if not steps:
        return
    with st.expander(f"How the agent answered this ({len(steps)} tool calls)"):
        for i, step in enumerate(steps, 1):
            st.markdown(f"**Step {i} · `{step.tool}`** — {step_summary(step)}")
            r = step.result
            if step.tool == "execute_sql":
                st.code(step.args.get("sql_query", ""), language="sql")
                if "error" in r:
                    st.error(r["error"])
            elif step.tool == "verify_result":
                issues = r.get("structural_issues", []) + r.get("semantic_issues", [])
                for issue in issues:
                    st.markdown(f"- {issue}")
                if r.get("suggestion"):
                    st.caption(f"Suggestion: {r['suggestion']}")
            else:
                if step.args:
                    st.caption(f"Arguments: {step.args}")
                st.json(r, expanded=False)


def render_table(result: AgentResult) -> None:
    table = result.last_table
    if not table:
        return
    _, data = table
    if data["rows"]:
        note = " (first rows only)" if data.get("truncated") else ""
        st.caption(f"Query result · {data['row_count']} rows{note}")
        st.dataframe(ui.to_df(data), hide_index=True, width="stretch")


def render_answer(result: AgentResult) -> None:
    if result.error:
        st.warning(result.text)
    else:
        st.markdown(result.text)
    render_table(result)
    render_steps(result.steps)


def history_for_agent(messages: list[dict], turns: int = 4) -> list[tuple[str, str]]:
    """Recent turns as text, so follow-ups like "only the ones on Mac" work."""
    history: list[tuple[str, str]] = []
    for m in messages[-2 * turns:]:
        if m["role"] == "user":
            history.append(("user", m["content"]))
        else:
            result: AgentResult = m["result"]
            text = result.text
            table = result.last_table
            if table:
                text += f"\n\n(SQL used for this answer: {table[0]})"
            history.append(("model", text))
    return history


# ---------------------------------------------------------------------- page

st.title("Ask the Agent")
st.caption(
    "Ask about Steam games in plain English. The agent writes SQL, runs it on "
    "PostgreSQL, checks the result, and explains it."
)
ui.require_db()

if not config.GEMINI_API_KEY:
    st.warning(
        "The agent needs a Google Gemini API key. Create a free key in Google AI "
        "Studio, put `GEMINI_API_KEY=...` in the `.env` file, and restart the app. "
        "The other pages work without it."
    )
    st.stop()

st.session_state.setdefault("messages", [])

top = st.columns([5, 1])
with top[0].expander("Example requests", expanded=not st.session_state.messages):
    for i, example in enumerate(EXAMPLES):
        if st.button(example, key=f"example_{i}", width="stretch"):
            st.session_state.pending = example
if top[1].button("Clear chat", width="stretch"):
    st.session_state.messages = []
    st.rerun()

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        if message["role"] == "user":
            st.markdown(message["content"])
        else:
            render_answer(message["result"])

typed = st.chat_input("Ask about Steam games…")
prompt = typed or st.session_state.pop("pending", None)

if prompt:
    with st.chat_message("user"):
        st.markdown(prompt)
    history = history_for_agent(st.session_state.messages)
    st.session_state.messages.append({"role": "user", "content": prompt})

    with st.chat_message("assistant"):
        with st.status("Working on it…", expanded=True) as status:
            try:
                result = get_agent().run(
                    prompt, history, on_step=lambda s: st.write(step_summary(s))
                )
            except AgentError as exc:
                result = AgentResult(text=str(exc), error=str(exc))
            except Exception as exc:  # network failure etc.
                result = AgentResult(text=f"Something went wrong: {exc}", error=str(exc))
            status.update(
                label="Could not finish" if result.error else "Done",
                state="error" if result.error else "complete",
                expanded=False,
            )
        render_answer(result)
    st.session_state.messages.append({"role": "assistant", "content": result.text, "result": result})
