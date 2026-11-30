"""Adaptive Practice: the added functionality in one place.

Practice: one recommended question at a time, with two fixed files.
Exam readiness: what the results mean for the published exams.
"""

import streamlit as st

import nav
from adaptive_practice_ui import (
    render_adaptive_practice,
    render_not_enough_data,
)
from readiness import MIN_ANSWERS
from readiness_ui import (
    readiness_context,
    render_exam_outlook,
    render_readiness,
)


def render_my_plan():
    practice_tab, readiness_tab = st.tabs(
        [nav.PLAN_PRACTICE, nav.PLAN_PROGRESS],
        key="plan_tab",
        on_change="rerun",
    )
    with readiness_tab:
        ctx = readiness_context()
        answers = ctx["report"]["attempted"]
        if answers < MIN_ANSWERS:
            render_not_enough_data(answers, "readiness")
        else:
            render_exam_outlook(ctx)
            render_readiness(ctx)

    # Last: saving an answer reruns the page from here.
    with practice_tab:
        render_adaptive_practice()
