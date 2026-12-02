"""Steam Game Intelligence Agent - Streamlit entry point.

Run with:  streamlit run app.py
"""
import streamlit as st

from steam_agent import config, ui

st.set_page_config(page_title="Steam Game Intelligence Agent", page_icon="🎮", layout="wide")

pages = st.navigation(
    [
        st.Page("views/chat.py", title="Ask the Agent", icon="💬", default=True),
        st.Page("views/explorer.py", title="Game Explorer", icon="🔎"),
        st.Page("views/analytics.py", title="Market Insights", icon="📊"),
        st.Page("views/manage.py", title="Manage Data", icon="✏️"),
        st.Page("views/schema.py", title="Database", icon="🗄️"),
    ]
)

with st.sidebar:
    st.markdown("### Steam Game Intelligence Agent")
    st.caption("CSE 412 · LLM agent over a PostgreSQL Steam database")
    ok, detail = ui.db_status()
    if ok:
        st.success(f"Database connected · {detail}", icon="✅")
    else:
        st.error("Database not connected", icon="⚠️")
    if config.GEMINI_API_KEY:
        st.info(f"Agent model · {config.GEMINI_MODEL}", icon="🤖")
    else:
        st.warning("No GEMINI_API_KEY · agent disabled", icon="🔑")

pages.run()
