
import streamlit as st
from html import escape


# ============================================================
# Rental Business Analytics DESIGN SYSTEM
# ============================================================

COLORS = {
    "background": "#F2F2F2",
    "surface": "#FFFFFF",
    "text": "#252525",
    "muted": "#686868",
    "border": "#DADADA",
    "blue": "#4779A8",
    "red": "#B51218",
    "green": "#3F806B",
    "grid": "#EAEAEA",
}


# ============================================================
# GLOBAL THEME
# ============================================================

def apply_theme():

    st.markdown(
        f"""
        <style>

        /* MAIN APPLICATION */

        .stApp {{
            background-color: {COLORS["background"]} !important;
            color: {COLORS["text"]} !important;
        }}

        .block-container {{
            width: 100% !important;
            max-width: 100% !important;
            padding: 1.5rem 2rem 2.5rem !important;
            margin: 0 !important;
        }}

        /* TOP HEADER */

        [data-testid="stHeader"] {{
            background-color: {COLORS["background"]} !important;
        }}

        [data-testid="stToolbar"] {{
            background-color: transparent !important;
        }}

        [data-testid="stDecoration"] {{
            background-color: {COLORS["blue"]} !important;
        }}

        header {{
            background-color: {COLORS["background"]} !important;
        }}

        /* SIDEBAR */

        [data-testid="stSidebar"] {{
            background-color: {COLORS["background"]} !important;
            border-right: 1px solid {COLORS["border"]} !important;
        }}

        [data-testid="stSidebar"] .block-container {{
            padding: 1rem .8rem 2rem !important;
        }}

        /* Hide Streamlit's automatic page navigation.
           The application uses its own Workspace links. */

        [data-testid="stSidebarNav"] {{
            display: none !important;
        }}

        /* Bordered sidebar sections */

        [data-testid="stSidebar"] [data-testid="stVerticalBlockBorderWrapper"] {{
            background-color: {COLORS["surface"]} !important;
            border: 1px solid {COLORS["border"]} !important;
            border-radius: 9px !important;
            padding: 12px 13px !important;
            margin-bottom: 12px !important;
        }}

        [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
        [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h2 {{
            color: {COLORS["text"]} !important;
        }}

        [data-testid="stSidebar"] [data-testid="stCaptionContainer"],
        [data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {{
            color: #555555 !important;
        }}

        /* SELECT BOXES */

        div[data-baseweb="select"] > div {{
            background-color: #FFFFFF !important;
            border: 1px solid {COLORS["border"]} !important;
            border-radius: 7px !important;
        }}

        div[data-baseweb="select"] * {{
            color: {COLORS["text"]} !important;
            -webkit-text-fill-color: {COLORS["text"]} !important;
        }}

        div[data-baseweb="select"] svg {{
            fill: {COLORS["text"]} !important;
            color: {COLORS["text"]} !important;
        }}

        /* PAGE TYPOGRAPHY */

        .eyebrow {{
            color: {COLORS["blue"]};
            font-size: .75rem;
            font-weight: 700;
            letter-spacing: .10em;
        }}

        .page-title {{
            color: {COLORS["text"]};
            font-size: 2rem;
            font-weight: 750;
            margin: 0;
        }}

        .page-subtitle {{
            color: {COLORS["muted"]};
            margin: .25rem 0 1.2rem;
        }}

        .section-title {{
            color: {COLORS["text"]};
            font-size: 1.15rem;
            font-weight: 700;
            margin: 0;
        }}

        .section-caption {{
            color: {COLORS["muted"]};
            font-size: .86rem;
            margin: .2rem 0 .8rem;
        }}

        /* CONTEXT PANELS */

        .context-note {{
            background-color: {COLORS["surface"]};
            border: 1px solid {COLORS["border"]};
            border-radius: 9px;
            padding: 12px 15px;
            color: {COLORS["text"]};
            font-size: .88rem;
            line-height: 1.55;
        }}

        /* EXPANDERS */

        div[data-testid="stExpander"] {{
            background-color: {COLORS["surface"]} !important;
            border: 1px solid {COLORS["border"]} !important;
            border-radius: 9px !important;
        }}

        div[data-testid="stExpander"] summary,
        div[data-testid="stExpander"] summary p {{
            color: {COLORS["text"]} !important;
        }}

        /* TABS */

        .stTabs [data-baseweb="tab-list"] {{
            gap: 18px;
            border-bottom: 1px solid {COLORS["border"]};
        }}

        .stTabs [data-baseweb="tab"] {{
            color: #555555 !important;
            font-weight: 600 !important;
        }}

        .stTabs [data-baseweb="tab"] p {{
            color: #555555 !important;
        }}

        .stTabs [data-baseweb="tab"][aria-selected="true"] {{
            color: {COLORS["text"]} !important;
            border-bottom: 2px solid {COLORS["blue"]} !important;
        }}

        .stTabs [data-baseweb="tab"][aria-selected="true"] p {{
            color: {COLORS["text"]} !important;
        }}

        /* GENERAL TEXT CONTRAST */

        [data-testid="stMarkdownContainer"],
        [data-testid="stMarkdownContainer"] p,
        [data-testid="stMarkdownContainer"] li {{
            color: {COLORS["text"]};
        }}

        [data-testid="stCaptionContainer"],
        [data-testid="stCaptionContainer"] p {{
            color: {COLORS["muted"]} !important;
        }}

        /* FOOTER */

        footer {{
            visibility: hidden;
        }}

        </style>
        """,
        unsafe_allow_html=True,
    )


# ============================================================
# REUSABLE KPI CARD
# ============================================================

def render_kpi_card(
    label,
    value,
    delta,
    positive=True,
):

    # positive=True  -> blue upward indicator
    # positive=False -> red downward indicator
    # positive=None  -> neutral supporting text, no arrow

    if positive is None:
        delta_color = COLORS["muted"]
        indicator = ""
    elif positive:
        delta_color = COLORS["blue"]
        indicator = "▲ "
    else:
        delta_color = COLORS["red"]
        indicator = "▼ "

    card_html = f"""
    <div style="
        background: {COLORS["surface"]};
        border: 1px solid {COLORS["border"]};
        border-radius: 10px;
        padding: 18px 20px;
        min-height: 125px;
        box-sizing: border-box;
        width: 100%;
    ">

        <div style="
            color: {COLORS["muted"]};
            font-size: 14px;
            font-weight: 600;
            margin-bottom: 10px;
        ">
            {escape(str(label))}
        </div>

        <div style="
            color: {COLORS["text"]};
            font-size: 30px;
            line-height: 1.2;
            font-weight: 750;
            margin-bottom: 10px;
        ">
            {escape(str(value))}
        </div>

        <div style="
            color: {delta_color};
            font-size: 13px;
            font-weight: 600;
        ">
            {indicator}{escape(str(delta))}
        </div>

    </div>
    """

    st.html(card_html)
