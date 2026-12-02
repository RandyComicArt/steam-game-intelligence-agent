"""Settings, read from environment variables (or a .env file in the repo root)."""
import os

from dotenv import load_dotenv

load_dotenv()

# PostgreSQL connection string for the Phase 2 database.
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://localhost/steamdb")

# Google Gemini API (free tier key from https://aistudio.google.com/apikey).
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

# Safety limits for SQL the agent (or the SQL console) runs.
MAX_ROWS = int(os.getenv("MAX_ROWS", "200"))            # rows kept per query
ROWS_SENT_TO_LLM = int(os.getenv("ROWS_SENT_TO_LLM", "40"))
STATEMENT_TIMEOUT_MS = int(os.getenv("STATEMENT_TIMEOUT_MS", "20000"))

# Agent loop limits.
MAX_AGENT_STEPS = int(os.getenv("MAX_AGENT_STEPS", "8"))
VERIFY_WITH_LLM = os.getenv("VERIFY_WITH_LLM", "1") not in ("0", "false", "False")
