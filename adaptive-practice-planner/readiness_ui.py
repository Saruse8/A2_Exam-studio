from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

from adaptive_engine import load_adaptive_questions
from attempt_log import (
    due_reviews,
    load_attempts,
    question_states,
    states_from_results_missing,
)
from readiness import (
    AREAS,
    AREA_WEIGHTS,
    HALF_LIFE_DAYS,
    K,
    OVERALL_CAP,
    RETENTION_FLOOR,
    SLOW_RATIO,
    WEAK_AREA_LIMIT,
    calculate_readiness,
    readiness_label,
    readiness_timeline,
)

BASE = Path(__file__).resolve().parent


def rpct(value):
    """A readiness value: "≈ 45 %" while the estimate is still rough
    (fewer than PRECISE_ANSWERS answers), else "45 %"."""
    prefix = "≈ " if st.session_state.get("_readiness_rough") else ""
    return prefix + pct(value)


def pct(value):
    return "–" if value is None else f"{value * 100:.0f} %"


def readiness_context():
    """Everything the readiness numbers need, computed once per rerun."""
    questions = load_adaptive_questions()
    question_ids = {q["id"] for q in questions}
    results = st.session_state.get("results", {})
    attempts = load_attempts()
    states = question_states(attempts)
    # Results not (yet) in the log still count, as a single attempt.
    states.update(states_from_results_missing(results, states))

    report = calculate_readiness(questions, states=states)
    due = [item for item in due_reviews(attempts) if item[0] in question_ids]
    return {
        "questions": questions,
        "attempts": attempts,
        "states": states,
        "report": report,
        "due": due,
    }


def _practise_question(question_id):
    import nav

    st.session_state["plan_tab"] = nav.PLAN_PRACTICE
    st.session_state["adaptive_pending_question"] = question_id


def render_exam_outlook(ctx):
    """Top of Exam readiness: your results measured on the published exams."""
    from adaptive_engine import exam_counts
    from exam_datasets import DATASET_NAMES
    from exam_outlook import DI_QUESTIONS, DM_QUESTIONS, exam_outlook
    from readiness import estimate_quality

    report, states = ctx["report"], ctx["states"]
    answers = report["attempted"]
    outlook = exam_outlook(
        ctx["questions"], report, states, datetime.now(timezone.utc)
    )

    def count(share, total):
        # Whole questions: the estimate is not more precise than that.
        return f"≈ {share * total:.0f} of {total}"

    with st.container(border=True):
        st.write("**If you took the exam today**")
        dm_col, di_col, solved_col = st.columns(3)
        dm_col.metric(
            "Data Manipulation", count(outlook["dm"], DM_QUESTIONS),
            help=("Questions of a typical exam you would probably solve on "
                  f"your own – the average over all {outlook['dm_exams']} "
                  "published exams. Your own pace; the time limit is not "
                  "included."),
        )
        di_col.metric(
            "Data Interpretation", count(outlook["di"], DI_QUESTIONS),
            help="The average over all 30 published regression exams.",
        )
        solved_col.metric(
            "Exam questions already solved",
            pct(outlook["dm_solved_share"]),
            help=("Not an estimate: the questions you solved on your own "
                  "make up this share of all questions in the "
                  f"{outlook['dm_exams']} Data Manipulation exams. Data "
                  f"Interpretation: {pct(outlook['di_solved_share'])}."),
        )
        low = round(outlook["dm_hard"] * DM_QUESTIONS)
        high = round(outlook["dm_easy"] * DM_QUESTIONS)
        if low == high:
            text = "About the same in every exam. "
        else:
            text = (f"Depending on which exam you get: {low} to {high} of "
                    f"{DM_QUESTIONS} Data Manipulation questions. ")
        text += "The estimate can be off by one question."
        if estimate_quality(answers) == "rough":
            text += (f" Based on only {answers} answers – it gets more "
                     "accurate as you practise.")
        st.caption(text)
        if outlook["wins"]:
            st.write("**Biggest wins** – questions that are in many exams "
                     "and that you have not solved on your own yet:")
            for q in outlook["wins"]:
                state = states.get(q["id"])
                text_col, button_col = st.columns(
                    [4, 1], vertical_alignment="center")
                button_col.button(
                    "Practise", key=f"outlook_win_{q['id']}", width="stretch",
                    help="Opens this question. Its file stays for several "
                         "questions, mixed with the other areas.",
                    on_click=_practise_question, args=(q["id"],),
                )
                text_col.write(
                    f"**{q['id']}** ({q['area']} · "
                    f"{DATASET_NAMES.get(q['file'], q['file'])}) – in "
                    f"{exam_counts()[q['id']]} of {outlook['dm_exams']} exams, "
                    + (f"last time *{state['rating']}*" if state
                       else "not practised yet")
                )


def render_readiness(ctx=None):
    """Details behind the readiness score (the "Exam readiness" tab of Adaptive Practice)."""
    ctx = ctx or readiness_context()
    from readiness import estimate_quality
    st.session_state["_readiness_rough"] = (
        estimate_quality(ctx["report"]["attempted"]) == "rough"
    )
    questions = ctx["questions"]
    attempts = ctx["attempts"]
    states = ctx["states"]
    report = ctx["report"]
    due = ctx["due"]

    st.write(
        "The score grows only when you solve questions well **and** practise "
        "enough of them, and it slowly drops for topics you have not "
        "practised for a while."
    )

    col_acc, col_count, col_due = st.columns(3)
    col_acc.metric(
        "Success rate",
        pct(report["accuracy"]),
        help="Average points per attempted question, ignoring volume.",
    )
    col_count.metric(
        "Questions practised",
        f"{report['attempted']} / {report['pool']}",
    )
    col_due.metric(
        "Due for review",
        len(due),
        help="The Practice tab mixes in the ones from your files.",
    )

    if report["capped"]:
        st.warning(
            f"Overall score is capped at {pct(OVERALL_CAP)} because "
            f"{', '.join(report['weak_areas'])} is below "
            f"{pct(WEAK_AREA_LIMIT)}. Without the cap it would be "
            f"{pct(report['raw_overall'])}."
        )
    elif report["weak_areas"]:
        st.info(
            "Weakest area(s): " + ", ".join(report["weak_areas"])
            + f" (below {pct(WEAK_AREA_LIMIT)})."
        )

    # ---------------- Progress over time ----------------
    with st.expander("Progress over time"):
        timeline = readiness_timeline(
            questions, attempts, question_states, days=60
        )
        if len(timeline) >= 2:
            st.line_chart(
                timeline,
                x="Date",
                y=["Overall", "Excel", "SQL", "Data Interpretation"],
                y_label="Readiness (%)",
            )
            change = timeline[-1]["Overall"] - timeline[-8 if len(timeline) >= 8 else 0]["Overall"]
            period = "in the last 7 days" if len(timeline) >= 8 else "since you started"
            st.caption(
                f"Overall readiness changed by {change:+.1f} percentage points "
                f"{period}. Without practice the line slowly drops – that "
                "is forgetting."
            )
        else:
            st.caption(
                "The chart appears after you have practised on at least two "
                "different days."
            )

    # ---------------- Reviews due ----------------
    if due:
        st.caption(
            "Most overdue reviews: "
            + ", ".join(
                f"{qid} ({state['rating'].lower()}, "
                f"{(state['count'])}× practised)"
                for qid, _, state in due[:5]
            )
        )

    # ---------------- Areas ----------------
    st.subheader("By area")
    columns = st.columns(len(AREAS))
    for column, area in zip(columns, AREAS):
        data = report["areas"][area]
        with column:
            with st.container(border=True):
                st.metric(data["label"], rpct(data["readiness"]))
                st.progress(
                    min(max(data["readiness"], 0.0), 1.0),
                    text=readiness_label(data["readiness"]),
                )
                st.caption(
                    f"Success rate: {pct(data['accuracy'])}  \n"
                    f"Questions practised: {data['attempted']} / {data['pool']}  \n"
                    f"Topics covered: {data['topics_covered']} / {data['topics_total']}"
                )

    # ---------------- What to practise next ----------------
    suggestions = []
    for area in AREAS:
        for topic in report["areas"][area]["topics"]:
            suggestions.append((
                topic["potential_gain"] * AREA_WEIGHTS[area],
                report["areas"][area]["label"],
                topic,
            ))
    suggestions.sort(key=lambda item: item[0], reverse=True)

    if suggestions:
        st.subheader("Practise next")
        st.caption(
            "Topics where more practice raises your overall score the most "
            "(frequent in the exam and still weak)."
        )
        for _, label, topic in suggestions[:3]:
            st.write(
                f"- **{label} · {topic['topic']}** – readiness "
                f"{rpct(topic['readiness'])}, practised {topic['attempted']} "
                f"of {topic['pool']} questions"
            )

    # ---------------- Topics per area ----------------
    st.subheader("By topic")
    for area in AREAS:
        data = report["areas"][area]
        with st.expander(
            f"{data['label']} – {rpct(data['readiness'])} "
            f"({data['topics_covered']}/{data['topics_total']} topics covered)"
        ):
            rows = [
                {
                    "Topic": t["topic"],
                    "Readiness": round(t["readiness"] * 100),
                    "Success rate": (
                        None if t["accuracy"] is None
                        else round(t["accuracy"] * 100)
                    ),
                    "Practised": t["attempted"],
                    "Questions in pool": t["pool"],
                    "Weight in area": round(t["weight"] * 100, 1),
                }
                for t in data["topics"]
            ]
            st.dataframe(
                rows,
                hide_index=True,
                column_config={
                    "Readiness": st.column_config.ProgressColumn(
                        "Readiness (≈)" if st.session_state.get("_readiness_rough")
                        else "Readiness",
                        min_value=0, max_value=100, format="%d %%"
                    ),
                    "Success rate": st.column_config.NumberColumn(format="%d %%"),
                    "Weight in area": st.column_config.NumberColumn(format="%.1f %%"),
                },
            )

    # ---------------- Method ----------------
    with st.expander("How is readiness calculated?"):
        st.markdown(
            f"""
**1. Points per question**
- Solved independently → 1.0 (0.7 if it took more than {SLOW_RATIO}× the expected time in an exam – practice is not timed)
- Solved with help → 0.4 (in the exam nobody helps you)
- Could not solve → 0

**2. Topic readiness** = points / (questions practised + {K})

The {K} extra "virtual unsolved questions" combine success rate and practice volume:
1 of 1 solved → 25 %, 5 of 5 → 62 %, 20 of 20 → 87 %. A topic never practised scores 0 %.
The virtual questions shrink as you work through more of the topic's question pool,
so solving every question of a topic gives 100 %.

**3. Area readiness** = average of its topics, weighted by how often each topic
appears in the published exams, so topics that are examined often matter more.

**Forgetting.** Older results count less: after {HALF_LIFE_DAYS} days a result counts
about 75 %, after {2 * HALF_LIFE_DAYS} days about 63 %, and never less than {pct(RETENTION_FLOOR)}. Each independent solve
in a row makes this slower, and practising the question again resets it.

**Spaced repetition.** Questions come back in the Practice tab after
2 days (could not solve), 4 days (solved with help) or 7 days (solved independently,
then 17, 44, … days for every further independent solve in a row).

**4. Overall readiness** (in the chart) = average of Excel, SQL and Data Interpretation.
If any area is below {pct(WEAK_AREA_LIMIT)}, the overall score is capped at
{pct(OVERALL_CAP)}, so a good average cannot hide an area you would fail.
"""
        )
