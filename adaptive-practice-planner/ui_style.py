"""Visual style close to the course's Exam Studio: white, one green,
thin grey borders, no Streamlit chrome."""

import streamlit as st


CSS = """
<style>
/* Streamlit chrome: keep only the menu at the top right (theme switch) */
header[data-testid="stHeader"] {
    background: transparent !important;
}
[data-testid="stSidebar"],
[data-testid="stSidebarCollapsedControl"],
[data-testid="collapsedControl"],
[data-testid="stDecoration"] {
    display: none !important;
}
.block-container {
    max-width: 1100px;
    padding-top: 2.6rem;
}
h1 { font-size: 2rem !important; font-weight: 700 !important; }
h2 { font-size: 1.45rem !important; font-weight: 700 !important; }
h3 { font-size: 1.15rem !important; font-weight: 650 !important; }

/* Brand line + account */
.app-brand {
    font-weight: 700;
    font-size: 1.1rem;
    padding: 0.35rem 0;
}
.app-user {
    text-align: right;
    opacity: 0.7;
    font-size: 0.9rem;
    padding-top: 0.45rem;
}

/* Tabs look like the outlined buttons of Exam Studio
   (colours with transparency, so they work in light and dark mode) */
[role="tablist"] {
    gap: 0.5rem;
    flex-wrap: wrap;
    padding-bottom: 0.3rem;
}
[role="tablist"]::after,
[role="tablist"]::before,
.react-aria-SelectionIndicator {
    display: none !important;
}
[data-testid="stTab"] {
    border: 1px solid rgba(128, 128, 128, 0.35) !important;
    border-radius: 6px !important;
    padding: 0.35rem 0.9rem !important;
    height: auto !important;
}
[data-testid="stTab"] p {
    font-size: 0.9rem !important;
}
[data-testid="stTab"][aria-selected="true"] {
    background: rgba(13, 148, 136, 0.14) !important;
    border-color: rgba(13, 148, 136, 0.6) !important;
}
[data-testid="stTab"][aria-selected="true"] p {
    font-weight: 600 !important;
}

/* Warning boxes: the default yellow is too pale */
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {
    background-color: rgba(234, 179, 8, 0.26) !important;
}

/* New data file in Adaptive Practice: orange, unlike every other box */
.st-key-adaptive_new_file_Excel,
.st-key-adaptive_new_file_SQL {
    border: 2px solid #f97316;
    border-left-width: 10px;
    border-radius: 8px;
    background: rgba(249, 115, 22, 0.16);
    padding: 0.9rem 1.1rem;
}
.new-file-card span {
    display: block;
    color: #ea580c;
    font-weight: 700;
    font-size: 0.85rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
}
.new-file-card b {
    display: block;
    font-size: 1.5rem;
    line-height: 1.3;
}
.new-file-card small {
    opacity: 0.75;
}

/* Tertiary buttons read as links */
[data-testid="stBaseButton-tertiary"] p {
    color: #0d9488 !important;
    font-weight: 600;
    text-decoration: underline;
    text-underline-offset: 3px;
}

/* Buttons and boxes */
.stButton button, .stDownloadButton button, .stFormSubmitButton button {
    border-radius: 6px;
}
[data-testid="stExpander"] details {
    border-radius: 6px;
}
[data-testid="stMetricValue"] {
    font-size: 1.9rem;
}
</style>
"""


def apply_style():
    st.markdown(CSS, unsafe_allow_html=True)
