import json
import time
from pathlib import Path
import streamlit as st

import storage
from attempt_log import migrate_results, record_new_attempts
from auth_ui import render_account_bar, render_login
from dataset_ui import file_bytes, render_context, render_downloads
from exam_flow import DI_EXAM, DM_EXAM
from privacy import privacy_requested, render_privacy
from question_help import (
    help_note,
    render_di_help,
    render_di_solution,
    render_dm_check,
    render_dm_help,
)

st.set_page_config(
    page_title="Adaptive Practice Planner",
    layout="wide"
)

from nav import (
    DI_EXAMS, DI_QUESTIONS, DM_DATASETS, DM_EXAMS, DM_QUESTIONS,
    MAIN_DI, MAIN_DM, MAIN_PLAN,
)
from ui_style import apply_style

apply_style()

BASE = Path(__file__).resolve().parent


@st.cache_data
def load_questions():
    with open(BASE / "questions.json", encoding="utf-8") as f:
        return json.load(f)

questions = load_questions()

# The privacy page is open to everyone, without logging in.
if privacy_requested():
    render_privacy()
    st.stop()

# Every student logs in (name + PIN); all their data is stored per user
# (see storage.py).
if not render_login():
    st.stop()


def load_question_progress():
    data = storage.load_json("question_progress", {})
    return data if isinstance(data, dict) else {}


def save_question_progress():
    results = st.session_state.get("results", {})

    # Every new result is also stored with its date in attempt_log.json
    # (used for spaced repetition and readiness over time).
    try:
        record_new_attempts(results)
    except OSError as error:
        st.warning(f"Could not update the attempt log: {error}")

    try:
        storage.save_json("question_progress", results)
    except OSError as error:
        st.error(str(error))


render_account_bar()

if "results" not in st.session_state:
    st.session_state["results"] = migrate_results(load_question_progress())



st.markdown("<hr style='margin:0.2rem 0 1rem 0'>", unsafe_allow_html=True)

# Keys + on_change="rerun" let buttons switch tabs (e.g. "Practise this
# topic" in the exam report). Labels live in nav.py.
tab_manipulation, tab_interpretation, tab_plan = st.tabs(
    [MAIN_DM, MAIN_DI, MAIN_PLAN], key="main_tab", on_change="rerun"
)

with tab_manipulation:
    tab_exams, tab_questions, tab_datasets = st.tabs(
        [DM_EXAMS, DM_QUESTIONS, DM_DATASETS], key="dm_tab", on_change="rerun"
    )

with tab_questions:
    st.header("Data Manipulation Questions")

    practice_flash = st.session_state.pop("dm_practice_flash", None)
    if practice_flash:
        st.success(practice_flash)

    subject = st.selectbox(
        "Choose a subject",
        ["All subjects", "Excel", "SQL"],
        key="dm_q_subject",
    )

    filtered = [
        q for q in questions
        if subject == "All subjects" or q["subject"] == subject
    ]

    topics = sorted({
        topic
        for q in filtered
        for topic in q["topics"]
    })

    if st.session_state.get("dm_q_topic") not in (["All skills"] + topics):
        st.session_state["dm_q_topic"] = "All skills"
    selected_topic = st.selectbox(
        "Choose a skill to practice",
        ["All skills"] + topics,
        key="dm_q_topic",
    )

    if selected_topic != "All skills":
        filtered = [
            q for q in filtered
            if selected_topic in q["topics"]
        ]

    search_id = st.text_input(
        "Search by question ID",
        placeholder="e.g. Q062"
    ).strip().upper()

    if search_id:
        filtered = [
            q for q in filtered
            if search_id in q["id"].upper()
        ]

    dm_status_options = [
        "Not attempted yet",
        "Solved independently",
        "Solved with help",
        "Could not solve"
    ]

    selected_dm_statuses = st.multiselect(
        "Filter by question status",
        dm_status_options,
        default=[],
        placeholder="All questions",
        key="dm_status_filter"
    )

    def dm_question_status(question_id):
        result = st.session_state.get(
            "results", {}
        ).get(question_id, {})

        rating = result.get("rating")

        if rating == "Solved independently":
            return "Solved independently"
        if rating in ("Solved with help", "Solved with assistance"):
            return "Solved with help"
        if rating in ("Could not solve", "Not solved"):
            return "Could not solve"
        return "Not attempted yet"

    if selected_dm_statuses:
        filtered = [
            q for q in filtered
            if dm_question_status(q["id"]) in selected_dm_statuses
        ]

    st.write(f"**{len(filtered)} questions available**")

    # Reset visible question count when filters change.
    filter_key = (
        subject,
        selected_topic,
        search_id,
        tuple(sorted(selected_dm_statuses))
    )

    if st.session_state.get("last_filter") != filter_key:
        st.session_state["last_filter"] = filter_key
        st.session_state["visible_count"] = 9

    visible_count = st.session_state.get("visible_count", 9)
    visible_questions = filtered[:visible_count]

    st.subheader("Available practice questions")

    for start_index in range(0, len(visible_questions), 3):
        row_questions = visible_questions[start_index:start_index + 3]
        columns = st.columns(3)

        for column, item in zip(columns, row_questions):
            with column:
                with st.container(border=True):
                    st.markdown(f"### {item['id']}")

                    saved_result = st.session_state.get("results", {}).get(item["id"])
                    saved_rating = saved_result.get("rating") if saved_result else None

                    if saved_rating == "Solved independently":
                        st.success("Solved independently")
                    elif saved_rating in ("Solved with help", "Solved with assistance"):
                        st.warning("Solved with help")
                    elif saved_rating in ("Could not solve", "Not solved"):
                        st.error("Could not solve")
                    else:
                        st.caption("Not attempted yet")

                    prerequisites = item.get("prerequisiteIds", [])
                    if prerequisites:
                        st.warning(
                            "Complete " + ", ".join(prerequisites)
                            + " first. This question builds on previous tasks."
                        )

                        for prerequisite_id in prerequisites:
                            if st.button(
                                f"Go to {prerequisite_id}",
                                key=f"card_go_{item['id']}_{prerequisite_id}"
                            ):
                                previous_question = next(
                                    (q for q in questions if q["id"] == prerequisite_id),
                                    None
                                )

                                if previous_question:
                                    st.session_state["return_to_question"] = item["id"]
                                    st.session_state["current_question"] = previous_question
                                    st.session_state["scroll_to_question"] = True
                                    st.rerun()
                                else:
                                    st.error("Previous question not found.")

                    st.caption(f"Subject: {item['subject']}")
                    st.caption("Skills: " + ", ".join(item["topics"]))

                    if st.button("Practice question", key=f"practice_{item['id']}"):
                        st.session_state["current_question"] = item
                        st.session_state["scroll_to_question"] = True
                        st.rerun()

    if visible_count < len(filtered):
        if st.button("Show 9 more questions"):
            st.session_state["visible_count"] = visible_count + 9
            st.rerun()


    question = st.session_state.get("current_question")

    if question:
        st.divider()
        scroll_count = st.session_state.get(
            "dm_scroll_count", 0
        )

        previous_displayed = st.session_state.get(
            "dm_last_displayed_question"
        )

        should_scroll = (
            st.session_state.pop("scroll_to_question", False)
            or previous_displayed != question["id"]
        )

        st.session_state[
            "dm_last_displayed_question"
        ] = question["id"]

        if should_scroll:
            scroll_count += 1
            st.session_state["dm_scroll_count"] = scroll_count

        target_id = f"dm-question-{scroll_count}"

        st.markdown(
            f'<div id="{target_id}"></div>',
            unsafe_allow_html=True
        )

        if should_scroll:
            import streamlit.components.v1 as components

            components.html(
                """
                <script>
                    const targetId = "TARGET_ID";
                    let attempts = 0;

                    const timer = setInterval(() => {
                        const target =
                            window.parent.document.getElementById(
                                targetId
                            );

                        if (target) {
                            target.style.scrollMarginTop = "120px";
                            target.scrollIntoView({
                                behavior: "smooth",
                                block: "start"
                            });
                            clearInterval(timer);
                        }

                        if (++attempts >= 30) {
                            clearInterval(timer);
                        }
                    }, 150);
                </script>
                """.replace("TARGET_ID", target_id),
                height=0
            )

        st.subheader(f"{question['id']} · {question['subject']}")

        prerequisites = question.get("prerequisiteIds", [])
        if prerequisites:
            st.warning(
                "Before starting, complete "
                + ", ".join(prerequisites)
                + ". This question depends on previous tasks."
            )

        if prerequisites:
            for prerequisite_id in prerequisites:
                if st.button(
                    f"Go to {prerequisite_id}",
                    key=f"go_to_{question['id']}_{prerequisite_id}"
                ):
                    previous_question = next(
                        (q for q in questions if q["id"] == prerequisite_id),
                        None
                    )

                    if previous_question:
                        st.session_state["current_question"] = previous_question
                        st.session_state["scroll_to_question"] = True
                        st.rerun()
                    else:
                        st.error("Previous question not found.")

        st.write(question["prompt"])
        render_context(question)
        render_downloads(question["fileId"], "dm_practice")
        st.caption(
            "Skills: " + ", ".join(question["topics"])
        )
        st.caption(
            f"Estimated time: {question['seconds']} seconds"
        )

        render_dm_help(
            question, rating_key=f"rating_{question['id']}", key="dm_practice"
        )
        render_dm_check(
            question["id"], key="dm_practice",
            rating_key=f"rating_{question['id']}",
        )

    if question:
        st.divider()
        st.subheader("How did you perform?")
        st.write("Evaluate your solution after attempting the question.")

        rating = st.radio(
            "Your result",
            [
                "Solved independently",
                "Solved with help",
                "Could not solve"
            ],
            index=None,
            key=f"rating_{question['id']}"
        )
        help_note(question["id"])

        results = st.session_state.get("results", {})

        # Find the next question in the currently selected skill.
        next_question = None

        if selected_topic != "All skills":
            current_index = next(
                (i for i, q in enumerate(filtered)
                 if q["id"] == question["id"]),
                None
            )

            if current_index is not None:
                for candidate in filtered[current_index + 1:]:
                    candidate_result = results.get(candidate["id"], {})
                    candidate_rating = candidate_result.get("rating")

                    if candidate_rating != "Solved independently":
                        next_question = candidate
                        break

        save_col, next_col = st.columns([1, 2])

        with save_col:
            if st.button("Save result", type="primary"):
                if rating is None:
                    st.error("Choose how you did first.")
                else:
                    st.session_state.setdefault("results", {})[question["id"]] = {
                        "rating": rating,
                        "topics": question["topics"],
                        "subject": question["subject"]
                    }
                    save_question_progress()

                    st.session_state["just_saved_question"] = question["id"]
                    st.success("Your result has been saved!")

        with next_col:
            current_saved = st.session_state.get("results", {}).get(
                question["id"]
            )

            if next_question:
                if st.button(
                    f"Next question: {next_question['id']}",
                    key=f"next_skill_{question['id']}_{next_question['id']}",
                    disabled=current_saved is None
                ):
                    st.session_state["current_question"] = next_question
                    st.session_state["scroll_to_question"] = True
                    st.session_state.pop("just_saved_question", None)
                    st.rerun()
            elif selected_topic != "All skills" and not st.session_state.get("return_to_question"):
                st.caption("No more questions to practice in this skill.")

        return_id = st.session_state.get("return_to_question")
        saved_id = st.session_state.get("just_saved_question")

        if return_id and saved_id == question["id"]:
            target_question = next(
                (q for q in questions if q["id"] == return_id),
                None
            )

            if target_question:
                st.info(
                    f"Great! You have completed {question['id']}. "
                    f"You can now continue to {return_id}."
                )

                if st.button(
                    f"Continue to {return_id}",
                    key=f"continue_to_{return_id}"
                ):
                    st.session_state["current_question"] = target_question
                    st.session_state["scroll_to_question"] = True
                    st.session_state.pop("return_to_question", None)
                    st.session_state.pop("just_saved_question", None)
                    st.rerun()

        results = st.session_state.get("results", {})
        st.metric("Questions evaluated", len(results))

    st.divider()


def load_exam_progress():
    data = storage.load_json("exam_progress", {})
    return data if isinstance(data, dict) else {}


def save_completed_exam():
    exam = st.session_state.get("active_exam")

    if exam is None:
        return

    progress = load_exam_progress()
    exam_id = exam["name"]

    from exam_catalog import is_completed

    if not is_completed(exam, progress):
        from datetime import datetime, timezone

        progress[exam_id] = {
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "question_ids": [q["id"] for q in exam["questions"]]
        }

    try:
        storage.save_json("exam_progress", progress)
    except OSError as error:
        st.error(str(error))


def save_dm_question_times():
    """Save one DM exam attempt with question timings."""
    from datetime import datetime, timezone
    import uuid

    exam = st.session_state.get("active_exam")
    exam_id = exam.get("name") if isinstance(exam, dict) else exam
    if exam_id is None:
        return

    if st.session_state.get("dm_question_times_saved", False):
        return

    dm_question_timer_stop()

    history = storage.load_json("dm_question_times", [])
    if not isinstance(history, list):
        history = []

    times = st.session_state.get("dm_question_times", {})

    history.append({
        "attempt_id": str(uuid.uuid4()),
        "exam_id": exam_id,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "question_times_seconds": {
            str(question_id): round(float(seconds), 2)
            for question_id, seconds in times.items()
        },
        "question_ratings": dict(
            st.session_state.get("dm_exam_current_results", {})
        )
    })

    try:
        storage.save_json("dm_question_times", history)
    except OSError as error:
        st.error(str(error))

    st.session_state["dm_question_times_saved"] = True


def dm_question_timer_switch(question_id):
    """Accumulate time on the previous question and activate another."""
    now = time.monotonic()
    times = st.session_state.setdefault("dm_question_times", {})

    previous = st.session_state.get("dm_question_timer_active")
    started = st.session_state.get("dm_question_timer_started_at")

    if previous == question_id:
        return

    if previous is not None and started is not None:
        times[previous] = (
            times.get(previous, 0.0)
            + max(0.0, now - started)
        )

    st.session_state["dm_question_timer_active"] = question_id
    st.session_state["dm_question_timer_started_at"] = (
        now if question_id is not None else None
    )


def dm_question_timer_elapsed(question_id):
    """Return accumulated seconds, including the current visit."""
    total = st.session_state.get(
        "dm_question_times", {}
    ).get(question_id, 0.0)

    if st.session_state.get("dm_question_timer_active") == question_id:
        started = st.session_state.get("dm_question_timer_started_at")
        if started is not None:
            total += max(0.0, time.monotonic() - started)

    return total


def dm_question_timer_stop():
    """Stop tracking the active question."""
    if st.session_state.get("dm_question_timer_active") is not None:
        dm_question_timer_switch(None)


@st.cache_data(max_entries=8, show_spinner="Preparing exam files…")
def exam_files_zip(file_keys):
    """ZIP of the exam files; file_keys = ((path, mtime), …) as cache key."""
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, _ in file_keys:
            archive.write(path, arcname=Path(path).name)
    return buffer.getvalue()


@st.dialog("Time is up!", dismissible=False)
def dm_time_up_dialog():
    st.warning("The 8-minute time limit has expired.")
    st.write("Submit your exam or continue without a time limit.")

    if st.button("Submit exam", key="dm_expired_submit"):
        dm_question_timer_stop()
        save_dm_question_times()
        save_completed_exam()
        DM_EXAM.start_review()
        st.session_state["dm_exam_submitted"] = True
        st.session_state["dm_exam_time_up_pending"] = False
        st.session_state["exam_timer_running"] = False
        st.rerun()

    if st.button("Continue in overtime", key="dm_expired_continue"):
        st.session_state["dm_exam_overtime"] = True
        st.session_state["dm_exam_time_up_pending"] = False
        st.session_state["dm_exam_overtime_started_at"] = time.monotonic()
        st.rerun()


@st.fragment(run_every="1s")
def exam_timer_widget():
    duration = 480

    if "exam_timer_remaining" not in st.session_state:
        st.session_state["exam_timer_remaining"] = duration
        st.session_state["exam_timer_running"] = False
        st.session_state["exam_timer_started_at"] = None

    if st.session_state.get("dm_exam_submitted", False):
        st.success("Exam submitted.")
        return

    running = st.session_state.get("exam_timer_running", False)
    overtime = st.session_state.get("dm_exam_overtime", False)
    pending = st.session_state.get("dm_exam_time_up_pending", False)

    if not running and not overtime and not pending:
        if st.button("Start exam", key="exam_timer_start"):
            st.session_state["exam_timer_remaining"] = duration
            st.session_state["exam_timer_started_at"] = time.monotonic()
            st.session_state["exam_timer_running"] = True
            st.rerun()
        return

    remaining = st.session_state["exam_timer_remaining"]

    if running:
        started = st.session_state.get("exam_timer_started_at")
        if started is not None:
            remaining = max(
                0,
                st.session_state["exam_timer_remaining"]
                - (time.monotonic() - started)
            )

        if remaining <= 0:
            remaining = 0
            st.session_state["exam_timer_remaining"] = 0
            st.session_state["exam_timer_running"] = False
            st.session_state["exam_timer_started_at"] = None
            st.session_state["dm_exam_time_up_pending"] = True
            pending = True

    def format_time(seconds):
        seconds = max(0, int(seconds))
        return f"{seconds // 60}:{seconds % 60:02d}"

    col1, col2 = st.columns(2)

    with col1:
        st.metric("Remaining", format_time(remaining))

    with col2:
        if overtime:
            started = st.session_state.get("dm_exam_overtime_started_at")
            extra = time.monotonic() - started if started else 0
            st.metric("Overtime", "+" + format_time(extra))
        else:
            st.metric("Elapsed", format_time(duration - remaining))

    if st.button("Submit exam", key="dm_exam_submit"):
        dm_question_timer_stop()
        save_dm_question_times()
        save_completed_exam()
        DM_EXAM.start_review()
        st.session_state["dm_exam_submitted"] = True
        st.session_state["dm_exam_time_up_pending"] = False
        st.session_state["exam_timer_running"] = False
        st.rerun()

    if pending:
        dm_time_up_dialog()



with tab_exams:
    import io
    import zipfile

    from exam_datasets import get_exam_files

    st.header("Data Manipulation Exams")
    st.write(
        "Each exam combines Excel and SQL questions using two data files. "
        "You have eight minutes."
    )

    from exam_catalog import build_exam_catalog, composition, is_completed

    @st.cache_data
    def load_exam_catalog():
        return build_exam_catalog(questions)

    catalog = load_exam_catalog()

    def reset_exam():
        st.session_state["dm_question_times"] = {}
        st.session_state["dm_question_timer_active"] = None
        st.session_state["dm_question_timer_started_at"] = None
        st.session_state["dm_question_times_saved"] = False
        st.session_state["exam_question_index"] = 0
        st.session_state["dm_exam_current_results"] = {}
        st.session_state["exam_timer_remaining"] = 480
        st.session_state["exam_timer_running"] = False
        st.session_state["exam_timer_started_at"] = None
        st.session_state["dm_exam_submitted"] = False
        st.session_state["dm_exam_overtime"] = False
        st.session_state["dm_exam_time_up_pending"] = False
        st.session_state["dm_exam_overtime_started_at"] = None
        DM_EXAM.reset_review_state()

    if "active_exam" not in st.session_state:
        st.session_state["active_exam"] = None

    if st.session_state["active_exam"] is None:
        completed_exams = load_exam_progress()
        completed_names = {
            exam["name"] for exam in catalog
            if is_completed(exam, completed_exams)
        }
        not_completed = [
            exam for exam in catalog if exam["name"] not in completed_names
        ]

        if st.button(
            "Choose one for me",
            key="dm_choose_random",
            type="primary",
            help=(
                "Picks an exam with as few already practised questions "
                "as possible, focused on your weakest topics."
            )
        ):
            from exam_picker import dm_question_keys, pick_exam, pick_reason

            picked, pick_info = pick_exam(
                not_completed or catalog,
                lambda exam: exam["questions"],
                dm_question_keys,
                st.session_state.get("results", {}),
            )
            st.session_state["active_exam"] = picked
            reset_exam()
            st.session_state["dm_pick_reason"] = pick_reason(pick_info)
            st.rerun()
        st.caption("Picks questions you have not practised yet, from your weakest topics.")

        with st.expander("How the exam works"):
            st.markdown("""
- Download and open both data files **before** you start the timer – any import task is part of the timed exam.
- When the eight minutes are up you can submit or continue in overtime.
- After submitting you check each solution, mark it solved or not solved and get a short report with what to practise next.
            """)

        st.subheader("Prefer to pick your own?")
        st.caption(
            f"{len(catalog) - len(not_completed)} of {len(catalog)} exams completed."
        )

        with st.expander(f"Browse all {len(catalog)} exams"):
            exam_filter = st.radio(
                "Show",
                options=["All exams", "Not completed", "Completed"],
                horizontal=True,
                key="dm_exam_completion_filter"
            )

            if exam_filter == "Not completed":
                filtered_catalog = not_completed
            elif exam_filter == "Completed":
                filtered_catalog = [
                    exam for exam in catalog
                    if exam["name"] in completed_names
                ]
            else:
                filtered_catalog = catalog

            selected_exam_name = st.selectbox(
                "Exam",
                options=[exam["name"] for exam in filtered_catalog],
                index=None,
                placeholder="Select an exam...",
                key="dm_exam_catalog_selection"
            )

            if selected_exam_name is not None:
                selected_exam = next(
                    exam for exam in filtered_catalog
                    if exam["name"] == selected_exam_name
                )

                st.caption(
                    f"Excel: {selected_exam['excel_dataset']} | "
                    f"SQL: {selected_exam['sql_dataset']} | "
                    f"Estimated time: "
                    f"{selected_exam['estimated_seconds'] // 60}:"
                    f"{selected_exam['estimated_seconds'] % 60:02d}"
                )

                if st.button("Open selected exam", key="dm_open_selected"):
                    st.session_state["active_exam"] = selected_exam
                    st.session_state.pop("dm_pick_reason", None)
                    reset_exam()
                    st.rerun()

    else:
        if st.button("Back to exam selection", key="dm_back_to_selection"):
            st.session_state["active_exam"] = None
            st.session_state.pop("dm_pick_reason", None)
            reset_exam()
            st.rerun()

        if st.session_state.get("dm_pick_reason"):
            st.info(st.session_state["dm_pick_reason"])

    if st.session_state["active_exam"] is not None:
        exam = st.session_state["active_exam"]
        exam_questions = exam["questions"]

        exam_left, exam_right = st.columns([1, 1], gap="large")

        with exam_left:
            st.subheader(exam["name"])
            st.caption(
                f"{composition(exam)} · "
                f"Estimated {exam['estimated_seconds'] // 60}:"
                f"{exam['estimated_seconds'] % 60:02d}"
            )

            if not (
                st.session_state.get("exam_timer_running", False)
                or st.session_state.get("dm_exam_overtime", False)
                or st.session_state.get("dm_exam_time_up_pending", False)
                or st.session_state.get("dm_exam_submitted", False)
            ):
                st.info(
                    "First download and open both datasets. The questions "
                    "appear when you click **Start exam** – the timer starts "
                    "at the same moment."
                )

            st.markdown("""
            <style>
            .st-key-dm_sticky_timer {
                position: fixed !important;
                top: 3.75rem;
                right: 1.5rem;
                width: min(440px, calc(100vw - 3rem));
                z-index: 9999;
                background: rgba(128, 128, 128, 0.22) !important;
                backdrop-filter: blur(14px) saturate(1.2);
                -webkit-backdrop-filter: blur(14px) saturate(1.2);
                color: inherit !important;
                padding: 0.75rem 1rem;
                border: 1px solid rgba(128, 128, 128, 0.35);
                border-radius: 12px;
                box-shadow: 0 4px 16px rgba(0, 0, 0, 0.18);
            }

            .st-key-dm_sticky_timer [data-testid="stMetricValue"] {
                font-size: 1.5rem;
            }

            .st-key-dm_sticky_timer [data-testid="stMetricLabel"] {
                font-size: 0.75rem;
            }

            .st-key-dm_sticky_timer [data-testid="stButton"] button {
                font-size: 0.8rem;
                padding: 0.25rem 0.5rem;
            }
            </style>
            """, unsafe_allow_html=True)

            timer_active = (
                st.session_state.get("exam_timer_running", False)
                or st.session_state.get("dm_exam_overtime", False)
                or st.session_state.get("dm_exam_time_up_pending", False)
            ) and not st.session_state.get("dm_exam_submitted", False)

            if timer_active:
                with st.container(key="dm_sticky_timer"):
                    exam_timer_widget()
            else:
                exam_timer_widget()

            st.divider()
            current_phase = DM_EXAM.phase()
            if current_phase == "review":
                st.info(
                    "**Step 2 of 3 – check your answers.** For each question "
                    "compare your result with the expected one, then mark it "
                    "solved or not solved. When all are checked, submit your "
                    "results to get your report."
                )
            elif current_phase == "report":
                st.success("**Step 3 of 3 – your report is below.**")

        with exam_right:
            st.subheader("Exam files")

            files = get_exam_files(exam)

            missing = [p for p in files if not p.is_file()]

            if missing:
                st.error("Some exam files are missing.")
                for p in missing:
                    st.write(str(p))
            else:
                # Files are read and zipped once and then served from the
                # cache – zipping the large SQL databases on every click
                # made the exam lag.
                file_keys = tuple(
                    (str(p), p.stat().st_mtime) for p in files
                )

                st.download_button(
                    "Download all exam files",
                    data=exam_files_zip(file_keys),
                    file_name="Data_Manipulation_Exam.zip",
                    mime="application/zip",
                    key="active_exam_zip",
                    on_click="ignore",
                )

                for i, p in enumerate(files):
                    st.download_button(
                        f"{p.name}",
                        data=file_bytes(str(p), p.stat().st_mtime),
                        file_name=p.name,
                        key=f"active_exam_file_{i}",
                        on_click="ignore",
                    )

        st.divider()

        exam_started = (
            st.session_state.get("exam_timer_running", False)
            or st.session_state.get("dm_exam_overtime", False)
            or st.session_state.get("dm_exam_time_up_pending", False)
            or st.session_state.get("dm_exam_submitted", False)
        )

        if exam_started:
            current_phase = DM_EXAM.phase()
            DM_EXAM.maybe_show_review_intro()

            if current_phase == "report":
                DM_EXAM.render_report(
                    exam["name"], exam_questions, dm_question_timer_elapsed
                )
            else:
                st.subheader(
                    "Exam questions" if current_phase == "exam"
                    else "Check your answers"
                )
                DM_EXAM.render_navigation(exam_questions, current_phase)

                selected = st.session_state["exam_question_index"]
                question = exam_questions[selected]
                DM_EXAM.question_anchor(question["id"])

                if current_phase == "exam":
                    dm_question_timer_switch(question["id"])
                    DM_EXAM.render_dm_exam_question(
                        question, selected + 1, len(exam_questions)
                    )
                else:
                    DM_EXAM.render_review_question(
                        question, selected + 1, len(exam_questions),
                        dm_question_timer_elapsed,
                    )

                st.divider()
                DM_EXAM.render_prev_next(len(exam_questions))

                if current_phase == "review":
                    DM_EXAM.render_submit_results(
                        exam_questions, dm_question_timer_elapsed,
                        save_question_progress,
                    )

with tab_datasets:

    st.header("Practice by Dataset")
    st.write(
        "Choose a specific Excel or SQL dataset and practice "
        "all related questions at your own pace."
    )

    from exam_datasets import DATASET_NAMES as dataset_names

    dataset_subject = st.selectbox(
        "Choose subject",
        ["Excel", "SQL"],
        index=None,
        placeholder="Select a subject",
        key="practice_dataset_subject"
    )

    available_datasets = sorted({
        q["fileId"]
        for q in questions
        if dataset_subject is not None
        and q.get("subject") == dataset_subject
        and q.get("fileId")
    })

    # Clear the previous selection when the subject changes.
    if st.session_state.get("dataset_last_subject") != dataset_subject:
        st.session_state["dataset_last_subject"] = dataset_subject
        st.session_state["practice_dataset_file"] = None
        st.session_state["dataset_active_question"] = None

    selected_dataset = st.selectbox(
        "Choose dataset",
        available_datasets,
        index=None,
        placeholder="Select a dataset to begin",
        format_func=lambda x: dataset_names.get(x, x),
        key="practice_dataset_file"
    )

    if selected_dataset is not None:

        dataset_questions = sorted(
            [
                q for q in questions
                if q.get("subject") == dataset_subject
                and q.get("fileId") == selected_dataset
            ],
            key=lambda q: q["id"]
        )

        dataset_status_options = [
            "Not attempted yet",
            "Solved independently",
            "Solved with help",
            "Could not solve"
        ]

        selected_dataset_statuses = st.multiselect(
            "Filter by question status",
            dataset_status_options,
            default=[],
            placeholder="All questions",
            key="dataset_status_filter"
        )

        def get_dataset_question_status(question_id):
            result = st.session_state.get(
                "results", {}
            ).get(question_id, {})

            rating = result.get("rating")

            if rating == "Solved independently":
                return "Solved independently"
            if rating in ("Solved with help", "Solved with assistance"):
                return "Solved with help"
            if rating in ("Could not solve", "Not solved"):
                return "Could not solve"
            return "Not attempted yet"

        search_dataset_id = st.text_input(
            "Search by question ID",
            placeholder="e.g. Q062",
            key="dataset_search_id"
        ).strip().upper()

        if search_dataset_id:
            dataset_questions = [
                q for q in dataset_questions
                if search_dataset_id in q["id"].upper()
            ]

        if selected_dataset_statuses:
            dataset_questions = [
                q for q in dataset_questions
                if get_dataset_question_status(q["id"])
                in selected_dataset_statuses
            ]

        st.write(
            f"**{len(dataset_questions)} questions available**"
        )

        st.caption("No time limit. Practice at your own pace.")
        render_downloads(selected_dataset, "dataset_tab")

        # Reset cards and open question when filters change.
        dataset_filter_key = (
            dataset_subject,
            selected_dataset,
            search_dataset_id,
            tuple(sorted(selected_dataset_statuses))
        )

        if (
            st.session_state.get("dataset_last_filter")
            != dataset_filter_key
        ):
            st.session_state["dataset_last_filter"] = dataset_filter_key
            st.session_state["dataset_visible_count"] = 9
            st.session_state["dataset_active_question"] = None

        visible_count = st.session_state.get(
            "dataset_visible_count", 9
        )

        visible_questions = dataset_questions[:visible_count]

        if dataset_questions:
            st.subheader("Available practice questions")

            for start_index in range(0, len(visible_questions), 3):
                row_questions = visible_questions[
                    start_index:start_index + 3
                ]

                columns = st.columns(3)

                for column, item in zip(columns, row_questions):
                    with column:
                        with st.container(border=True):
                            st.markdown(f"### {item['id']}")

                            status = get_dataset_question_status(
                                item["id"]
                            )

                            if status == "Solved independently":
                                st.success(status)
                            elif status == "Solved with help":
                                st.warning(status)
                            elif status == "Could not solve":
                                st.error(status)
                            else:
                                st.caption(status)

                            prerequisites = item.get(
                                "prerequisiteIds", []
                            )

                            if prerequisites:
                                st.warning(
                                    "Complete "
                                    + ", ".join(prerequisites)
                                    + " first. This question builds on previous tasks."
                                )

                                for prereq_id in prerequisites:
                                    if st.button(
                                        f"Go to {prereq_id}",
                                        key=f"dataset_card_prereq_{item['id']}_{prereq_id}"
                                    ):
                                        st.session_state["dataset_return_to"] = item["id"]
                                        st.session_state["dataset_active_question"] = prereq_id
                                        st.session_state["dataset_scroll_to_question"] = True
                                        st.rerun()

                            st.caption(
                                "Subject: " + item["subject"]
                            )

                            st.caption(
                                "Skills: " + ", ".join(
                                    item.get("topics", [])
                                )
                            )

                            if st.button(
                                "Practice question",
                                key=f"dataset_practice_{item['id']}"
                            ):
                                st.session_state[
                                    "dataset_active_question"
                                ] = item["id"]
                                st.session_state["dataset_scroll_to_question"] = True
                                st.rerun()

            if visible_count < len(dataset_questions):
                if st.button(
                    "Show 9 more questions",
                    key="dataset_show_more"
                ):
                    st.session_state["dataset_visible_count"] = (
                        visible_count + 9
                    )
                    st.rerun()

            question_ids = [
                q["id"] for q in dataset_questions
            ]

            active_id = st.session_state.get(
                "dataset_active_question"
            )

            if active_id in question_ids:
                selected_question = next(
                    q for q in dataset_questions
                    if q["id"] == active_id
                )

                st.divider()

                scroll_count = st.session_state.get(
                    "dataset_scroll_count", 0
                )

                previous_displayed = st.session_state.get(
                    "dataset_last_displayed_question"
                )

                should_scroll = (
                    st.session_state.pop(
                        "dataset_scroll_to_question", False
                    )
                    or previous_displayed != active_id
                )

                st.session_state[
                    "dataset_last_displayed_question"
                ] = active_id

                if should_scroll:
                    scroll_count += 1
                    st.session_state[
                        "dataset_scroll_count"
                    ] = scroll_count

                target_id = f"dataset-question-{scroll_count}"

                st.markdown(
                    f'<div id="{target_id}"></div>',
                    unsafe_allow_html=True
                )

                if should_scroll:
                    import streamlit.components.v1 as components

                    components.html(
                        """
                        <script>
                            const targetId = "TARGET_ID";
                            let attempts = 0;

                            const timer = setInterval(() => {
                                const target =
                                    window.parent.document.getElementById(
                                        targetId
                                    );

                                if (target) {
                                    target.style.scrollMarginTop = "120px";
                                    target.scrollIntoView({
                                        behavior: "smooth",
                                        block: "start"
                                    });
                                    clearInterval(timer);
                                }

                                if (++attempts >= 30) {
                                    clearInterval(timer);
                                }
                            }, 150);
                        </script>
                        """.replace("TARGET_ID", target_id),
                        height=0
                    )

                st.subheader(
                    f"Question {selected_question['id']}"
                )

                st.write(selected_question["prompt"])
                render_context(selected_question)

                prerequisites = selected_question.get(
                    "prerequisiteIds", []
                )

                if prerequisites:
                    st.warning(
                        "Before starting, complete "
                        + ", ".join(prerequisites)
                        + ". This question depends on previous tasks."
                    )

                    for prereq_id in prerequisites:
                        if st.button(
                            f"Go to {prereq_id}",
                            key=f"dataset_detail_prereq_{selected_question['id']}_{prereq_id}"
                        ):
                            st.session_state["dataset_return_to"] = selected_question["id"]
                            st.session_state["dataset_active_question"] = prereq_id
                            st.session_state["dataset_scroll_to_question"] = True
                            st.rerun()
                else:
                    st.caption(
                        "Independent question – no prerequisites."
                    )

                if selected_question.get("topics"):
                    st.caption(
                        "Skills: " + ", ".join(
                            selected_question["topics"]
                        )
                    )

                render_dm_help(
                    selected_question,
                    rating_key=f"dataset_rating_{selected_question['id']}",
                    key="dataset",
                )
                render_dm_check(
                    selected_question["id"], key="dataset",
                    rating_key=f"dataset_rating_{selected_question['id']}",
                )

                st.divider()
                st.subheader("How did you perform?")
                st.write(
                    "Evaluate your solution after attempting the question."
                )

                rating_options = [
                    "Solved independently",
                    "Solved with help",
                    "Could not solve"
                ]

                previous_result = st.session_state.get(
                    "results", {}
                ).get(selected_question["id"], {})

                previous_rating = previous_result.get("rating")

                rating_aliases = {
                    "Solved with assistance": "Solved with help",
                    "Not solved": "Could not solve"
                }

                previous_rating = rating_aliases.get(
                    previous_rating, previous_rating
                )

                rating_index = (
                    rating_options.index(previous_rating)
                    if previous_rating in rating_options
                    else None
                )

                dataset_rating = st.radio(
                    "Your result",
                    rating_options,
                    index=rating_index,
                    key=f"dataset_rating_{selected_question['id']}"
                )
                help_note(selected_question["id"])

                if st.button(
                    "Save result",
                    key=f"dataset_save_{selected_question['id']}",
                    type="primary",
                ) and dataset_rating is None:
                    st.error("Choose how you did first.")
                elif st.session_state.get(f"dataset_save_{selected_question['id']}"):
                    if "results" not in st.session_state:
                        st.session_state["results"] = {}

                    st.session_state["results"][
                        selected_question["id"]
                    ] = {
                        "rating": dataset_rating,
                        "topics": selected_question["topics"],
                        "subject": selected_question["subject"]
                    }
                    save_question_progress()

                    st.success("Your result has been saved!")
                    st.rerun()

                return_id = st.session_state.get("dataset_return_to")

                if (
                    return_id
                    and return_id != selected_question["id"]
                    and selected_question["id"]
                    in st.session_state.get("results", {})
                ):
                    if st.button(
                        f"Continue to {return_id}",
                        key=f"dataset_return_{selected_question['id']}_{return_id}"
                    ):
                        st.session_state["dataset_active_question"] = return_id
                        st.session_state["dataset_scroll_to_question"] = True
                        st.session_state.pop("dataset_return_to", None)
                        st.rerun()

                current_index = question_ids.index(active_id)

                previous_col, next_col = st.columns(2)

                with previous_col:
                    if st.button(
                        "← Previous question",
                        disabled=current_index == 0,
                        key="dataset_previous"
                    ):
                        st.session_state[
                            "dataset_active_question"
                        ] = question_ids[current_index - 1]
                        st.rerun()

                with next_col:
                    if st.button(
                        "Next question →",
                        disabled=(
                            current_index == len(question_ids) - 1
                        ),
                        key="dataset_next"
                    ):
                        st.session_state[
                            "dataset_active_question"
                        ] = question_ids[current_index + 1]
                        st.rerun()

        else:
            st.info(
                "No questions match the selected filters."
            )



def load_di_exam_progress():
    data = storage.load_json("di_exam_progress", {})
    return data if isinstance(data, dict) else {}


def save_completed_di_exam():
    exam_id = st.session_state.get("di_active_exam")
    if exam_id is None:
        return

    progress = load_di_exam_progress()

    if exam_id not in progress:
        from datetime import datetime, timezone

        progress[exam_id] = {
            "completed_at": datetime.now(timezone.utc).isoformat()
        }

    try:
        storage.save_json("di_exam_progress", progress)
    except OSError as error:
        st.error(str(error))


def save_di_question_times():
    """Save one completed DI exam attempt with question timings."""
    from datetime import datetime, timezone
    import uuid

    exam_id = st.session_state.get("di_active_exam")
    if exam_id is None:
        return

    if st.session_state.get("di_question_times_saved", False):
        return

    di_question_timer_stop()

    history = storage.load_json("di_question_times", [])
    if not isinstance(history, list):
        history = []

    times = st.session_state.get("di_question_times", {})

    history.append({
        "attempt_id": str(uuid.uuid4()),
        "exam_id": exam_id,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "question_times_seconds": {
            str(question_id): round(float(seconds), 2)
            for question_id, seconds in times.items()
        },
        "question_ratings": dict(
            st.session_state.get("di_exam_current_results", {})
        )
    })

    try:
        storage.save_json("di_question_times", history)
    except OSError as error:
        st.error(str(error))

    st.session_state["di_question_times_saved"] = True


def di_question_timer_switch(question_id):
    """Accumulate time on the previous question and activate another."""
    now = time.monotonic()
    times = st.session_state.setdefault("di_question_times", {})
    completed = st.session_state.setdefault("di_question_completed", set())

    previous = st.session_state.get("di_question_timer_active")
    started = st.session_state.get("di_question_timer_started_at")

    if previous == question_id:
        return

    if previous is not None and started is not None:
        if previous not in completed:
            times[previous] = times.get(previous, 0.0) + max(
                0.0, now - started
            )

    if question_id in completed:
        st.session_state["di_question_timer_active"] = None
        st.session_state["di_question_timer_started_at"] = None
    else:
        st.session_state["di_question_timer_active"] = question_id
        st.session_state["di_question_timer_started_at"] = now


def di_question_timer_finish(question_id):
    """Freeze the accumulated time when a question is evaluated."""
    now = time.monotonic()
    times = st.session_state.setdefault("di_question_times", {})
    completed = st.session_state.setdefault("di_question_completed", set())

    if question_id in completed:
        return

    if st.session_state.get("di_question_timer_active") == question_id:
        started = st.session_state.get("di_question_timer_started_at")
        if started is not None:
            times[question_id] = times.get(question_id, 0.0) + max(
                0.0, now - started
            )

        st.session_state["di_question_timer_active"] = None
        st.session_state["di_question_timer_started_at"] = None

    completed.add(question_id)


def di_question_timer_elapsed(question_id):
    """Return total accumulated seconds, including the current visit."""
    total = st.session_state.get("di_question_times", {}).get(question_id, 0.0)

    if (
        st.session_state.get("di_question_timer_active") == question_id
        and question_id not in st.session_state.get("di_question_completed", set())
    ):
        started = st.session_state.get("di_question_timer_started_at")
        if started is not None:
            total += max(0.0, time.monotonic() - started)

    return total


def di_question_timer_stop():
    """Stop tracking the active question when the exam is submitted."""
    previous = st.session_state.get("di_question_timer_active")
    if previous is not None:
        di_question_timer_switch(None)


@st.dialog("Time is up!", dismissible=False)
def di_time_up_dialog():
    st.warning("The 5-minute time limit has expired.")
    st.write("Submit your exam or continue without a time limit.")

    if st.button("Submit exam", key="di_expired_submit"):
        di_question_timer_stop()
        save_di_question_times()
        save_completed_di_exam()
        DI_EXAM.start_review()
        st.session_state["di_exam_finished"] = True
        st.session_state["di_exam_time_up_pending"] = False
        st.session_state["di_timer_running"] = False
        st.rerun()

    if st.button("Continue in overtime", key="di_expired_continue"):
        st.session_state["di_exam_overtime"] = True
        st.session_state["di_exam_time_up_pending"] = False
        st.session_state["di_exam_overtime_started_at"] = time.monotonic()
        st.rerun()


@st.fragment(run_every="1s")
def di_exam_timer_widget():
    duration = 300

    if st.session_state.get("di_exam_finished", False):
        st.success("Exam submitted and completion saved.")
        return

    running = st.session_state.get("di_timer_running", False)
    overtime = st.session_state.get("di_exam_overtime", False)
    pending = st.session_state.get("di_exam_time_up_pending", False)

    remaining = st.session_state.get("di_timer_remaining", duration)

    if running:
        started = st.session_state.get("di_timer_started_at")
        if started is not None:
            remaining = max(
                0,
                st.session_state["di_timer_remaining"]
                - (time.monotonic() - started)
            )

        if remaining <= 0:
            remaining = 0
            st.session_state["di_timer_remaining"] = 0
            st.session_state["di_timer_running"] = False
            st.session_state["di_timer_started_at"] = None
            st.session_state["di_exam_time_up_pending"] = True
            pending = True

    def format_time(seconds):
        seconds = max(0, int(seconds))
        return f"{seconds // 60}:{seconds % 60:02d}"

    col1, col2 = st.columns(2)

    with col1:
        st.metric("Remaining", format_time(remaining))

    with col2:
        if overtime:
            started = st.session_state.get("di_exam_overtime_started_at")
            extra = time.monotonic() - started if started else 0
            st.metric("Overtime", "+" + format_time(extra))
        else:
            st.metric("Elapsed", format_time(duration - remaining))

    if pending:
        di_time_up_dialog()


with tab_interpretation:

    import json

    regression_path = BASE / "regression_complete.json"

    if not regression_path.exists():
        st.error("Regression questions file not found.")

    else:
        @st.cache_data
        def load_regression_exams():
            return json.loads(
                regression_path.read_text(encoding="utf-8")
            )

        regression_exams = load_regression_exams()

        di_exams_tab, di_questions_tab = st.tabs(
            [DI_EXAMS, DI_QUESTIONS], key="di_tab", on_change="rerun"
        )

        with di_questions_tab:
            st.header("Data Interpretation Questions")

            di_practice_flash = st.session_state.pop("di_practice_flash", None)
            if di_practice_flash:
                st.success(di_practice_flash)

            all_di_questions = [
                {**q, "exam_id": exam["id"], "exam_title": exam["title"]}
                for exam in regression_exams
                for q in exam["questions"]
            ]

            model_types = sorted({
                q["model_type"] for q in all_di_questions
            })

            selected_model = st.selectbox(
                "Choose regression model type",
                ["All types"] + model_types,
                key="di_model_filter"
            )

            search_di = st.text_input(
                "Search by question ID",
                placeholder="e.g. REG009 or REG009-P",
                key="di_search_id"
            ).strip().upper()

            status_options = [
                "Not attempted yet",
                "Solved independently",
                "Solved with help",
                "Could not solve"
            ]

            selected_statuses = st.multiselect(
                "Filter by question status",
                status_options,
                default=[],
                placeholder="All questions",
                key="di_status_filter"
            )

            active_statuses = selected_statuses

            def di_question_status(question_id):
                result = st.session_state.get(
                    "results", {}
                ).get(question_id, {})

                rating = result.get("rating")

                if rating == "Solved independently":
                    return "Solved independently"
                if rating in ("Solved with help", "Solved with assistance"):
                    return "Solved with help"
                if rating in ("Could not solve", "Not solved"):
                    return "Could not solve"
                return "Not attempted yet"

            filtered_di = [
                q for q in all_di_questions
                if (
                    selected_model == "All types"
                    or q["model_type"] == selected_model
                )
                and (
                    not search_di
                    or search_di in q["id"].upper()
                )
                and (
                    not active_statuses
                    or di_question_status(q["id"]) in active_statuses
                )
            ]

            st.write(f"**{len(filtered_di)} questions available**")

            di_filter_key = (
                selected_model,
                search_di,
                tuple(sorted(active_statuses))
            )

            if st.session_state.get("di_last_filter") != di_filter_key:
                st.session_state["di_last_filter"] = di_filter_key
                st.session_state["di_visible_count"] = 9

            di_visible_count = st.session_state.get("di_visible_count", 9)
            visible_di = filtered_di[:di_visible_count]

            st.subheader("Available regression questions")

            for start_index in range(0, len(visible_di), 3):
                row_questions = visible_di[start_index:start_index + 3]
                columns = st.columns(3)

                for column, item in zip(columns, row_questions):
                    with column:
                        with st.container(border=True):
                            st.markdown(f"### {item['id']}")

                            saved_result = st.session_state.get(
                                "results", {}
                            ).get(item["id"], {})

                            saved_rating = saved_result.get("rating")

                            if saved_rating == "Solved independently":
                                st.success("Solved independently")
                            elif saved_rating in (
                                "Solved with help",
                                "Solved with assistance"
                            ):
                                st.warning("Solved with help")
                            elif saved_rating in (
                                "Could not solve",
                                "Not solved"
                            ):
                                st.error("Could not solve")
                            else:
                                st.caption("Not attempted yet")

                            st.caption(
                                f"Exam: {item['exam_title']}"
                            )
                            st.caption(
                                f"Model: {item['model_type'].title()}"
                            )

                            if st.button(
                                "Practice question",
                                key=f"di_practice_{item['id']}"
                            ):
                                st.session_state["di_current_question"] = item["id"]
                                st.rerun()

            if di_visible_count < len(filtered_di):
                if st.button("Show 9 more questions", key="di_show_more"):
                    st.session_state["di_visible_count"] = di_visible_count + 9
                    st.rerun()

            active_di_id = st.session_state.get("di_current_question")

            if active_di_id:
                question = next(
                    (q for q in all_di_questions if q["id"] == active_di_id),
                    None
                )

                if question:
                    st.divider()
                    st.subheader(
                        f"{question['id']} · {question['exam_title']}"
                    )

                    st.write("**Question**")
                    st.write(question["prompt"])

                    st.write("**Regression equation**")
                    st.code(question["equation"])

                    st.write("**Regression coefficients**")
                    st.dataframe(
                        question["coefficients"],
                        width="stretch",
                        hide_index=True
                    )

                    if question.get("inputs"):
                        st.write("**Prediction inputs**")
                        st.json(question["inputs"])

                    di_rating_key = f"di_rating_{question['id']}"
                    render_di_help(question, rating_key=di_rating_key,
                                   key="di_practice")
                    render_di_solution(question, rating_key=di_rating_key,
                                       key="di_practice")

                    st.divider()
                    st.subheader("How did you perform?")
                    st.write("Evaluate your answer after attempting the question.")

                    saved_di = st.session_state.get("results", {}).get(
                        question["id"], {}
                    )
                    di_options = [
                        "Solved independently",
                        "Solved with help",
                        "Could not solve",
                    ]
                    di_rating = st.radio(
                        "Your result",
                        di_options,
                        index=None,
                        key=di_rating_key,
                    )
                    help_note(question["id"])
                    if saved_di.get("rating"):
                        st.caption(f"Saved earlier: {saved_di['rating']}")

                    if st.button("Save result", key=f"di_save_{question['id']}",
                                 type="primary"):
                        if di_rating is None:
                            st.error("Choose how you did first.")
                        else:
                            st.session_state.setdefault("results", {})[question["id"]] = {
                                "rating": di_rating,
                                "topics": [question["model_type"]],
                                "subject": "Data Interpretation",
                            }
                            save_question_progress()
                            st.session_state["di_saved_question"] = question["id"]
                            st.rerun()
                    if st.session_state.get("di_saved_question") == question["id"]:
                        st.success("Your result has been saved!")

        with di_exams_tab:
            st.header("Data Interpretation Exams")
            st.write(
                "Each exam contains four regression questions, each with its "
                "own model and coefficients. You have five minutes."
            )

            exam_options = {
                f"{exam['id']} · {exam['title']}": exam
                for exam in regression_exams
            }

            completed_di_exams = load_di_exam_progress()
            completed_ids = set(completed_di_exams)

            total_exams = len(regression_exams)
            completed_count = sum(
                exam["id"] in completed_ids
                for exam in regression_exams
            )

            if "di_active_exam" not in st.session_state:
                st.session_state["di_active_exam"] = None
                st.session_state["di_exam_question_index"] = 0

            if st.session_state["di_active_exam"] is None:
                import random

                if st.button(
                    "Choose one for me",
                    key="di_random_exam",
                    type="primary",
                    help=(
                        "Picks an exam with as few already practised "
                        "questions as possible, focused on your weakest "
                        "regression types."
                    )
                ):
                    from exam_picker import di_question_keys, pick_exam, pick_reason

                    selected, pick_info = pick_exam(
                        [exam for exam in regression_exams if exam["id"] not in completed_ids] or regression_exams,
                        lambda exam: exam["questions"],
                        di_question_keys,
                        st.session_state.get("results", {}),
                    )
                    st.session_state["di_pick_reason"] = pick_reason(pick_info)
                    st.session_state["di_active_exam"] = selected["id"]
                    st.session_state["di_exam_overtime"] = False
                    st.session_state["di_exam_time_up_pending"] = False
                    st.session_state["di_exam_overtime_started_at"] = None
                    st.session_state["di_exam_current_results"] = {}
                    st.session_state["di_exam_question_index"] = 0
                    st.session_state["di_exam_started"] = False
                    st.session_state["di_exam_finished"] = False
                    st.session_state["di_timer_remaining"] = 300
                    st.session_state["di_timer_running"] = False
                    st.session_state["di_timer_started_at"] = None
                    st.rerun()

                st.caption(
                    "Picks questions you have not practised yet, from your "
                    "weakest regression types."
                )

                with st.expander("How the exam works"):
                    st.markdown("""
- Read the model output, make the predictions and interpret the coefficients.
- After submitting you check each solution, mark it solved or not solved and get a short report with what to practise next.
                    """)

                st.subheader("Prefer to pick your own?")
                st.caption(f"{completed_count} of {total_exams} exams completed.")

                browse = st.expander(f"Browse all {total_exams} exams")
                with browse:
                    exam_filter = st.radio(
                        "Show",
                        ["All exams", "Not completed", "Completed"],
                        horizontal=True,
                        key="di_exam_completion_filter"
                    )

                if exam_filter == "Not completed":
                    filtered_exams = [
                        exam for exam in regression_exams
                        if exam["id"] not in completed_ids
                    ]
                elif exam_filter == "Completed":
                    filtered_exams = [
                        exam for exam in regression_exams
                        if exam["id"] in completed_ids
                    ]
                else:
                    filtered_exams = regression_exams

                filtered_options = {
                    f"{exam['id']} · {exam['title']}": exam
                    for exam in filtered_exams
                }

                selected_exam_label = browse.selectbox(
                    "Exam",
                    list(filtered_options),
                    index=None,
                    placeholder="Select an exam...",
                    key="di_exam_selection"
                )

                if selected_exam_label is not None:
                    if browse.button(
                        "Open selected exam",
                        key="di_open_selected"
                    ):
                        selected = filtered_options[selected_exam_label]
                        st.session_state.pop("di_pick_reason", None)
                        st.session_state["di_active_exam"] = selected["id"]
                        st.session_state["di_exam_overtime"] = False
                        st.session_state["di_exam_time_up_pending"] = False
                        st.session_state["di_exam_overtime_started_at"] = None
                        st.session_state["di_exam_current_results"] = {}
                        st.session_state["di_exam_question_index"] = 0
                        st.session_state["di_exam_started"] = False
                        st.session_state["di_exam_finished"] = False
                        st.session_state["di_timer_remaining"] = 300
                        st.session_state["di_timer_running"] = False
                        st.session_state["di_timer_started_at"] = None
                        st.rerun()

            else:
                if st.button(
                    "Back to exam selection",
                    key="di_back_to_selection"
                ):
                    st.session_state.pop("di_pick_reason", None)
                    st.session_state["di_active_exam"] = None
                    st.session_state["di_exam_question_index"] = 0
                    st.session_state["di_exam_started"] = False
                    st.session_state["di_timer_running"] = False
                    st.session_state["di_timer_started_at"] = None
                    st.rerun()

            active_id = st.session_state["di_active_exam"]

            if active_id is not None:
                selected_exam = next(
                    exam for exam in regression_exams
                    if exam["id"] == active_id
                )

                st.caption("4 questions · 5 minutes")
                st.subheader(
                    f"{selected_exam['id']} · {selected_exam['title']}"
                )

                if st.session_state.get("di_pick_reason"):
                    st.info(st.session_state["di_pick_reason"])

                if not st.session_state.get("di_exam_started", False):
                    st.info(
                        "4 questions · 5 minutes. "
                        "Click Start exam to begin."
                    )
                    if st.button("Start exam", key="di_begin_exam"):
                        st.session_state["di_question_times_saved"] = False
                        st.session_state["di_exam_started"] = True
                        st.session_state["di_question_times"] = {}
                        st.session_state["di_question_completed"] = set()
                        st.session_state["di_question_timer_active"] = None
                        st.session_state["di_question_timer_started_at"] = None
                        st.session_state["di_exam_overtime"] = False
                        st.session_state["di_exam_time_up_pending"] = False
                        st.session_state["di_exam_overtime_started_at"] = None
                        for di_question in selected_exam["questions"]:
                            st.session_state.pop(
                                f"di_rating_{di_question['id']}", None
                            )
                        st.session_state["di_exam_answers"] = {}
                        st.session_state["di_exam_question_index"] = 0
                        DI_EXAM.reset_review_state()
                        st.session_state["di_exam_finished"] = False
                        st.session_state["di_timer_remaining"] = 300
                        st.session_state["di_timer_running"] = True
                        st.session_state["di_timer_started_at"] = time.monotonic()
                        st.rerun()

                if st.session_state.get("di_exam_started", False):
                    st.markdown("""
                    <style>
                    .st-key-di_sticky_timer {
                        position: fixed !important;
                        top: 3.75rem;
                        right: 1.5rem;
                        width: min(440px, calc(100vw - 3rem));
                        z-index: 9999;
                        background: rgba(128, 128, 128, 0.22) !important;
                backdrop-filter: blur(14px) saturate(1.2);
                -webkit-backdrop-filter: blur(14px) saturate(1.2);
                        color: inherit !important;
                        padding: 0.75rem 1rem;
                        border: 1px solid rgba(128, 128, 128, 0.35);
                        border-radius: 12px;
                        box-shadow: 0 4px 16px rgba(0, 0, 0, 0.18);
                    }
                    .st-key-di_sticky_timer [data-testid="stMetricValue"] {
                        font-size: 1.5rem;
                    }
                    .st-key-di_sticky_timer [data-testid="stMetricLabel"] {
                        font-size: 0.75rem;
                    }
                    </style>
                    """, unsafe_allow_html=True)

                    if not st.session_state.get("di_exam_finished", False):
                        with st.container(key="di_sticky_timer"):
                            di_exam_timer_widget()

                        if st.button("Submit exam", key="di_finish_exam"):
                            di_question_timer_stop()
                            save_di_question_times()
                            save_completed_di_exam()
                            DI_EXAM.start_review()
                            st.session_state["di_exam_finished"] = True
                            st.session_state["di_timer_running"] = False
                            st.session_state["di_timer_started_at"] = None
                            st.session_state["di_exam_time_up_pending"] = False
                            st.rerun()
                    else:
                        st.success("Exam submitted and completion saved.")

                    st.divider()
                    st.header(
                        f"{selected_exam['id']} · {selected_exam['title']}"
                    )

                    st.write(selected_exam.get("context", ""))

                    di_questions = selected_exam["questions"]
                    di_question_count = len(di_questions)

                    if di_question_count == 0:
                        st.error("This exam contains no questions.")
                        st.stop()

                    di_phase = DI_EXAM.phase()
                    DI_EXAM.maybe_show_review_intro()

                    def di_question_body(q):
                        st.caption(f"{q['id']} · {q['model_type'].title()}")
                        st.write(q["prompt"])
                        st.write("**Regression equation**")
                        st.code(q["equation"])
                        st.write("**Regression coefficients**")
                        st.dataframe(
                            q["coefficients"],
                            width="stretch",
                            hide_index=True
                        )
                        if q.get("inputs"):
                            st.write("**Prediction inputs**")
                            st.json(q["inputs"])

                    di_answers = st.session_state.setdefault("di_exam_answers", {})

                    def keep_di_answer(question_id):
                        # Text areas lose their value when another question
                        # is shown – keep the answers in a separate dict.
                        di_answers[question_id] = st.session_state.get(
                            f"di_exam_answer_{question_id}", ""
                        )

                    if di_phase == "report":
                        DI_EXAM.render_report(
                            selected_exam["id"], di_questions,
                            di_question_timer_elapsed,
                        )
                    else:
                        st.subheader(
                            "Exam questions" if di_phase == "exam"
                            else "Check your answers"
                        )
                        if di_phase == "review":
                            st.info(
                                "**Step 2 of 3 – check your answers.** For each "
                                "question compare your answer with the solution, "
                                "then mark it solved or not solved. When all are "
                                "checked, submit your results to get your report."
                            )
                        DI_EXAM.render_navigation(di_questions, di_phase)

                        selected_index = st.session_state["di_exam_question_index"]
                        question = di_questions[selected_index]
                        DI_EXAM.question_anchor(question["id"])

                        if di_phase == "exam":
                            di_question_timer_switch(question["id"])
                            st.subheader(
                                f"Question {selected_index + 1} of {di_question_count}"
                            )
                            di_question_body(question)
                            st.text_area(
                                "Your answer",
                                value=di_answers.get(question["id"], ""),
                                key=f"di_exam_answer_{question['id']}",
                                height=100,
                                on_change=keep_di_answer,
                                args=(question["id"],),
                            )
                        else:
                            DI_EXAM.render_review_question(
                                question, selected_index + 1, di_question_count,
                                di_question_timer_elapsed,
                                render_question_body=di_question_body,
                                my_answer=di_answers.get(question["id"], ""),
                            )

                        st.divider()
                        DI_EXAM.render_prev_next(di_question_count)

                        if di_phase == "review":
                            DI_EXAM.render_submit_results(
                                di_questions, di_question_timer_elapsed,
                                save_question_progress,
                            )



with tab_plan:
    from plan_ui import render_my_plan
    render_my_plan()
