"""Açık / koyu tema düğmesi: sayfanın en üstünde, sağdaki 'Fork' yazısının solunda durur.

Seçim adres çubuğunda saklanır (?tema=koyu), sayfa yenilense de korunur.
"""
from __future__ import annotations

import streamlit as st

_BUTTON_CSS = """<style>
/* düğmeyi Streamlit'in üst çubuğuna, Fork'un soluna sabitle */
.st-key-theme_flip{position:fixed !important;top:.55rem;right:172px;z-index:1000002;width:auto !important}
.st-key-theme_flip button{min-height:2rem !important;height:2rem;padding:0 .55rem !important;border-radius:999px !important;
border:1px solid rgba(127,127,127,.35) !important;background:transparent !important;font-size:1rem}
</style>"""

_DARK_CSS = """<style>
[data-testid="stApp"],[data-testid="stHeader"],[data-testid="stBottomBlockContainer"]{background:#0e1117 !important;color:#e8eaed !important}
[data-testid="stSidebar"]{background:#1a1c24 !important}
[data-testid="stApp"] h1,[data-testid="stApp"] h2,[data-testid="stApp"] h3,[data-testid="stApp"] h4,
[data-testid="stApp"] p,[data-testid="stApp"] li,[data-testid="stApp"] label,[data-testid="stApp"] summary,
[data-testid="stCaptionContainer"],[data-testid="stMarkdownContainer"],[data-testid="stWidgetLabel"]{color:#e8eaed !important}
[data-testid="stApp"] button[kind="secondary"],[data-testid="stBaseButton-secondary"]{background:#1a1c24 !important;color:#e8eaed !important;border-color:rgba(232,234,237,.22) !important}
[data-testid="stApp"] button[kind="secondary"]:hover{border-color:#00a86b !important;color:#00c77b !important}
[data-testid="stApp"] [data-baseweb="input"],[data-testid="stApp"] [data-baseweb="select"]>div,
[data-testid="stApp"] [data-baseweb="input"] input,[data-testid="stApp"] textarea{background:#1a1c24 !important;color:#e8eaed !important;border-color:rgba(232,234,237,.22) !important}
[data-baseweb="popover"] ul,[data-baseweb="popover"] li{background:#1a1c24 !important;color:#e8eaed !important}
[data-testid="stExpander"] details{background:#12151c !important;border-color:rgba(232,234,237,.15) !important}
[data-testid="stPageLink"] a p{color:#e8eaed !important}
[data-testid="stHeader"] a,[data-testid="stHeader"] span,[data-testid="stHeader"] button{color:#e8eaed !important}
[data-testid="stDataFrame"]{filter:invert(.92) hue-rotate(180deg)}
[data-testid="stApp"] hr{border-color:rgba(232,234,237,.15) !important}
</style>"""


def _flip() -> None:
    if st.query_params.get("tema") == "koyu":
        st.query_params.pop("tema", None)
    else:
        st.query_params["tema"] = "koyu"


def theme_toggle() -> None:
    dark = st.query_params.get("tema") == "koyu"
    st.markdown(_BUTTON_CSS + (_DARK_CSS if dark else ""), unsafe_allow_html=True)
    st.button("☀️" if dark else "🌙", key="theme_flip", on_click=_flip,
              help="Açık temaya geç" if dark else "Koyu temaya geç")
