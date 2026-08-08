"""
InsytCX Intelligence Platform Portal — Unified Streamlit entry point.

Uses Streamlit Multi-Page App (MPA) to run each page independently:
  🎵 Audio Player — Browse, play, and AI-analyze call recordings
  📊 Analytics Dashboard — KPIs, charts, agent performance
  ⚙️ Data Pipeline — Check S3 availability, generate AI intelligence
"""

import streamlit as st

# ──────────────────────────────────────────────
# Page Config MUST be the very first Streamlit command
# ──────────────────────────────────────────────
st.set_page_config(
    page_title="InsytCX Intelligence Platform",
    page_icon="📞",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ──────────────────────────────────────────────
# Define Pages (each runs independently)
# ──────────────────────────────────────────────
player_page = st.Page("app.py", title="Audio Player", icon="🎵", default=True)
analytics_page = st.Page("analytics.py", title="Analytics Dashboard", icon="📊")
pipeline_page = st.Page("api_fetcher.py", title="CallerDesk Pipeline", icon="⚙️")

pg = st.navigation([player_page, analytics_page, pipeline_page], position="hidden")

# ──────────────────────────────────────────────
# Styling & Branding
# ──────────────────────────────────────────────
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

    html, body, [class*="css"] {
        font-family: 'Inter', sans-serif;
    }

    /* Hide default streamlit menu/footer but KEEP header for sidebar toggle */
    #MainMenu { visibility: hidden; }
    footer { visibility: hidden; }

    /* Branding */
    .portal-brand {
        text-align: center;
        padding: 12px 0 16px 0;
    }

    .portal-brand h1 {
        font-size: 1.6rem;
        font-weight: 700;
        margin: 0;
        letter-spacing: -0.5px;
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 8px;
    }

    .brand-text {
        background: linear-gradient(135deg, #00d2ff 0%, #3a7bd5 50%, #764ba2 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        line-height: 1.3;
        padding-bottom: 2px;
    }

    .portal-brand p {
        font-size: 0.8rem;
        color: #5a6a80;
        margin: 4px 0 0 0;
        letter-spacing: 2px;
        text-transform: uppercase;
    }


    /* Reduce padding */
    .block-container {
        padding-bottom: 0 !important;
    }
</style>

<div class="portal-brand">
    <h1>📞 <span class="brand-text">InsytCX Intelligence Platform</span></h1>
    <p>InsytCX — AI-Powered Call Analytics</p>
</div>
""", unsafe_allow_html=True)

# ──────────────────────────────────────────────
# Tab State (Custom Navigation UI)
# ──────────────────────────────────────────────
col_pad_l, col_tabs, col_pad_r = st.columns([1, 4, 1])

with col_tabs:
    c1, c2, c3 = st.columns(3)
    with c1:
        if st.button(
            "🎵 Audio Player",
            use_container_width=True,
            type="primary" if pg.url_path == player_page.url_path else "secondary",
        ):
            st.switch_page(player_page)

    with c2:
        if st.button(
            "📊 Analytics",
            use_container_width=True,
            type="primary" if pg.url_path == analytics_page.url_path else "secondary",
        ):
            st.switch_page(analytics_page)

    with c3:
        if st.button(
            "⚙️ Data Pipeline",
            use_container_width=True,
            type="primary" if pg.url_path == pipeline_page.url_path else "secondary",
        ):
            st.switch_page(pipeline_page)
            

st.markdown("---")

# ──────────────────────────────────────────────
# Render the selected page content
# ──────────────────────────────────────────────
pg.run()
