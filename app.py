"""Streamlit entrypoint for Flipping the Switch: the pages in story order (see the grid, plan a day, see what a money-only view hides)."""

import streamlit as st

from ui.theme import inject_theme

st.set_page_config(page_title="Flipping the Switch", layout="wide")
inject_theme()

pages = st.navigation(
    [
        st.Page("app_pages/conserve.py", title="Follow the electron", default=True),
        st.Page("app_pages/planner.py", title="Plan your home"),
        st.Page("app_pages/money_view.py", title="The money view"),
    ]
)
pages.run()
