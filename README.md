# Steam Game Intelligence Agent

CSE 412 final project. A Streamlit application where an LLM agent (Google Gemini)
answers natural-language questions about Steam games by querying the PostgreSQL
database built in Phase 2.

Team: Randy Mattoka, Khris Vicencio, Brett Schwartz, Adir Maimun

## What it does

| Page | What you can do | Database operations |
| --- | --- | --- |
| Ask the Agent | Ask questions in plain English; see the answer, the result table, and every tool call and SQL query the agent made | SELECT with joins, aggregation, grouping, sorting (written by the agent) |
| Game Explorer | Filter games with a form, open a game's full record, find similar games | SELECT over `game` and all six relationship tables |
| Market Insights | Developer leaderboard, common tags, hidden gems, catalog overview | GROUP BY / HAVING / aggregates |
| Manage Data | Add, edit and delete a game | INSERT, UPDATE, DELETE (one transaction per action) |
| Database | Tables, keys, row counts, read-only SQL console | information_schema, ad-hoc SELECT |

The agent has the four tools from the proposal: `get_database_schema`,
`search_game_metadata`, `execute_sql`, `verify_result`. PostgreSQL is the only
source of game data; the LLM plans, picks tools, writes SQL and explains results.

## Setup

Tested with Python 3.13, PostgreSQL 16, Streamlit 1.68, google-genai 3.6, psycopg 3.3.

```bash
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # then edit .env
```

### 1. Database

Pick the case that fits your machine.

**A. This machine already has the Phase 2 database (`steamdb`).** Nothing to do.

**B. Restore from the database dump** (any other machine):

```bash
createdb steamdb
gunzip -c steamdb_dump.sql.gz | psql steamdb
```

**C. Just want to try the app without the real data?** Build a small synthetic
database (random placeholder rows, not real Steam data, not for the demo):

```bash
createdb steamdb_sample
DATABASE_URL=postgresql://localhost/steamdb_sample python scripts/make_sample_db.py
```

Optional, for faster queries on the full data set: `psql steamdb -f db/indexes.sql`

### 2. Configure `.env`

```
DATABASE_URL=postgresql://localhost/steamdb
GEMINI_API_KEY=your-key-here
```

Get a free Gemini API key at https://aistudio.google.com/apikey. If the default
model name is not available to your key, set `GEMINI_MODEL` to a Flash model
listed in AI Studio. All pages except Ask the Agent work without a key.

### 3. Run

```bash
streamlit run app.py
```

The app opens at http://localhost:8501.

## Creating the database dump (for submission)

Run on the machine that has the Phase 2 database:

```bash
pg_dump --no-owner --no-privileges steamdb | gzip > steamdb_dump.sql.gz
```

GitHub rejects files over 100 MB. If the compressed dump is larger, attach it to
a GitHub Release or share a download link and reference it here:

- Database dump: _add link_

## How the agent works

1. The user's request and recent chat turns go to Gemini together with the tool
   declarations and a system prompt (schema summary, rules, definitions of vague
   terms such as "highly rated").
2. Gemini replies with a tool call. The app runs the tool against PostgreSQL and
   sends the result back.
3. Steps 1-2 repeat (up to `MAX_AGENT_STEPS`, default 8) until Gemini writes a
   final answer. A failed query returns its error text so the agent can fix it.
4. The page shows the answer, the last result table, and an expandable trace of
   each tool call with its SQL.

| Tool | Input | Output |
| --- | --- | --- |
| `get_database_schema` | optional table name | tables, columns, keys, foreign keys; valid genre/category names; for one table also row count and (lookup tables) all values |
| `search_game_metadata` | game name | the best-matching game with developers, publishers, genres, categories, tags, languages; other close matches |
| `execute_sql` | one SELECT | columns and rows (capped), or the PostgreSQL error |
| `verify_result` | user request, SQL | structural checks (empty, truncated, duplicate rows, NULL columns) plus an LLM check that the SQL matches the request |

### Safety of agent SQL

- Only a single `SELECT` / `WITH ... SELECT` passes the validator
  (`steam_agent/db.py`).
- Every read runs in a `READ ONLY` transaction, so PostgreSQL itself rejects
  writes even if the validator were bypassed.
- Statement timeout (20 s) and row cap (200 rows; 40 sent to the LLM).
- Data changes happen only on the Manage Data page, with bound parameters.

For extra isolation you can point `DATABASE_URL` at a role that only has
`SELECT`, but then the Manage Data page cannot write.

## Project layout

```
app.py                  Streamlit entry point and navigation
views/                  one file per page (chat, explorer, analytics, manage, schema)
steam_agent/agent.py    Gemini agent loop and system prompt
steam_agent/tools.py    the four agent tools and their declarations
steam_agent/db.py       PostgreSQL access, read-only guard
steam_agent/queries.py  SQL used by the non-agent pages
steam_agent/ui.py       shared Streamlit helpers
db/schema.sql           relational schema (Phase 2)
db/indexes.sql          optional indexes
scripts/make_sample_db.py   synthetic sample database
tests/test_app.py       tests (no Gemini key needed)
```

Add the Phase 2 `prepare_data.py` preprocessing script to `scripts/` so the
repository shows how the Kaggle CSV became the relational tables.

## Tests

```bash
DATABASE_URL=postgresql://localhost/steamdb_sample pytest -q
```

The tests cover the SQL guard, the four tools, the page queries, the agent loop
(with a scripted fake model) and every Streamlit page. The UI test adds and
removes a game with App ID 999999999, so run them against the sample database.

## Data source

Steam Games Dataset by Fronkon Games:
https://www.kaggle.com/datasets/fronkongames/steam-games-dataset
