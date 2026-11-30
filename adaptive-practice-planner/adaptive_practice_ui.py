"""Adaptive Practice – the Practice tab.

The student works with one Excel and one SQL file (downloaded once) plus
Data Interpretation. The next question is the one that is worth most in
the published exams and is not mastered yet (recommender.py); the mode
"My weakest topics" limits this to topics solved poorly so far.
"""

import json
import time
from datetime import datetime
from pathlib import Path

import streamlit as st

import storage
from adaptive_engine import exam_counts, load_adaptive_questions
from attempt_log import (
    due_reviews,
    load_attempts,
    now_utc,
    parse_time,
    question_states,
    record_new_attempts,
    review_interval_days,
    to_iso,
)
from dataset_ui import file_size, render_context, render_downloads
from exam_datasets import DATASET_NAMES
from practice_base import expected_seconds, local_now, priority_order
from practice_modes import current_states, in_topics, topic_stats, weak_topics
from question_help import (
    help_note,
    help_was_used,
    render_di_help,
    render_di_solution,
    render_dm_check,
    render_dm_help,
)
from recommender import files_by_value, recommend

MODES = {
    "frequent": "Most frequent in the exams",
    "weak": "My weakest topics",
}
# After this many questions (2 blocks) the app moves on to another file.
QUESTIONS_PER_FILE = 6
# Suggest another file when it offers this much more to gain (only when
# the student switched the automatic change off).
CHANGE_FILE_FACTOR = 2
# Files this close to the most valuable one count as equally good.
NEARLY_EQUAL = 0.7


def rough_pct(value, attempted):
    """Readiness as "≈ 45 %" while the estimate is rough, else "45 %"."""
    from readiness import estimate_quality
    prefix = "≈ " if estimate_quality(attempted) == "rough" else ""
    return prefix + _pc(value)


def _pc(value):
    """A share as "57 %" (with the space used everywhere in the app)."""
    return f"{value * 100:.0f} %"

BASE = Path(__file__).resolve().parent
QUESTIONS_FILE = BASE / "questions.json"
REGRESSION_FILE = BASE / "regression_complete.json"

# A question left open longer than this counts only up to the cap
# (3x its expected time, at least 10 minutes): time away from the screen
# should not inflate session minutes or trigger the slow-solve penalty.
TIME_CAP_FACTOR = 3
TIME_CAP_MIN_SECONDS = 600

RATINGS = [
    "Solved independently",
    "Solved with help",
    "Could not solve",
]


def empty_session():
    return {
        "history": [],
        "current_id": None,
        "return_stack": [],
        "mode": "frequent",
        "focus_custom": None,
        "files": {},
        "file_since": {},      # area -> when its file was chosen
        "auto_files": True,
        "announce": {},        # area -> previous file, until it is used
        "skipped": {},
        "session_ends": [],
        "current_since": None,
        "placement": None,
    }


def load_session():
    data = storage.load_json("adaptive_progress", None)
    session = empty_session()
    if not isinstance(data, dict):
        return session
    for key, default in session.items():
        value = data.get(key)
        if default is None or isinstance(value, type(default)):
            session[key] = value
    session["history"] = [e for e in session["history"] if isinstance(e, dict)]
    session["return_stack"] = [
        qid for qid in session["return_stack"] if isinstance(qid, str)]
    session["session_ends"] = [
        t for t in session["session_ends"] if isinstance(t, str)]
    for key in ("focus_custom", "placement"):
        if not isinstance(session[key], dict):
            session[key] = None
    # Sessions saved before the modes existed.
    if "mode" not in data and data.get("focus_weak"):
        session["mode"] = "weak"
    if session["mode"] not in MODES:
        session["mode"] = "frequent"
    return session


def save_session(data):
    storage.save_json("adaptive_progress", data)


@st.cache_data
def load_question_content():
    dm = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))
    regression = json.loads(REGRESSION_FILE.read_text(encoding="utf-8"))

    dm_lookup = {q["id"]: q for q in dm}
    di_lookup = {}

    for scenario in regression:
        for question in scenario["questions"]:
            di_lookup[question["id"]] = {
                "question": question,
                "scenario": scenario,
            }

    return dm_lookup, di_lookup


def time_cap(item):
    return max(TIME_CAP_MIN_SECONDS, TIME_CAP_FACTOR * expected_seconds(item))


def skipped_today(session):
    """Ids skipped today; skips from earlier days are forgotten."""
    skipped = session.get("skipped") or {}
    return set(skipped.get(local_now().date().isoformat(), []))


def history_record(item, rating, seconds, review=False):
    return {
        "id": item["id"],
        "area": item["area"],
        "topics": list(item["topics"]),
        "group_id": item["group_id"],
        "rating": rating,
        "seconds": seconds,
        "review": review,
        "help_used": help_was_used(item["id"]),
        "at": to_iso(now_utc()),
    }


def normalize_history(history, lookup):
    """Make sure every history entry has id, area, topics and group_id.

    Older versions of the app saved entries without some of these keys,
    which made the recommendation engine crash with a KeyError.
    """
    normalized = []
    required = ("id", "area", "topics", "group_id")
    for entry in history:
        item = lookup.get(entry.get("id"))
        if item is None:
            # Keep complete entries even if the question is filtered out,
            # so the area-balance rule still sees the real history.
            if all(key in entry for key in required):
                normalized.append(entry)
            continue
        normalized.append({
            "id": item["id"],
            "area": item["area"],
            "topics": list(item["topics"]),
            "group_id": item["group_id"],
            "rating": entry.get("rating"),
            "seconds": entry.get("seconds"),
            "review": bool(entry.get("review", False)),
            "help_used": bool(entry.get("help_used", False)),
            "at": entry.get("at"),
        })
    return normalized


def recommend_next(candidates, progress, history, stats, skipped=(),
                   weak_first=False):
    """Recommend the next question (see recommender.py)."""
    all_questions = load_adaptive_questions()
    lookup = {q["id"]: q for q in all_questions}
    return recommend(
        candidates, all_questions, progress, normalize_history(history, lookup),
        stats, due_ids=[qid for qid, _, _ in due_reviews(load_attempts())],
        skipped=skipped, weak_first=weak_first,
    )


def pretty(topic):
    return topic.replace("_", " ")


def exam_frequency(item):
    """How often the question is in the published exams."""
    if item["area"] == "DI":
        return "In 1 of 30 exams"
    count = exam_counts()[item["id"]]
    return f"In {count} of 800 exams" if count else "Not in the exams"


def show_question(item, dm_lookup, di_lookup, render_prerequisites=None,
                  rating_key=None):
    question_id = item["id"]

    if item["area"] in ("Excel", "SQL"):
        question = dm_lookup[question_id]

        st.subheader(question_id + " · " + item["area"])
        if render_prerequisites is not None:
            render_prerequisites(question.get("prerequisiteIds", []))
        st.write(question["prompt"])
        render_context(question)
        st.caption(
            f"{exam_frequency(item)} · "
            + ", ".join(pretty(t) for t in item["topics"])
            + " · file: " + DATASET_NAMES.get(item["file"], item["file"])
        )

    else:
        entry = di_lookup[question_id]
        question = entry["question"]
        scenario = entry["scenario"]

        st.subheader(question_id + " · " + scenario["title"])
        st.write(scenario.get("context", ""))
        st.caption(f"{exam_frequency(item)} · {pretty(item['topics'][0])}")
        st.write("**Question**")
        st.write(question["prompt"])

        st.write("**Regression equation**")
        st.code(question["equation"], wrap_lines=True)

        st.write("**Regression coefficients**")
        st.dataframe(
            question["coefficients"],
            width="stretch",
            hide_index=True,
        )

        if question.get("inputs"):
            st.write("**Prediction inputs**")
            st.json(question["inputs"])

        render_di_help(question, rating_key=rating_key, key="adaptive")
        render_di_solution(question, rating_key=rating_key, key="adaptive")


def get_prerequisites(question_id, dm_lookup):
    question = dm_lookup.get(question_id)
    if question is None:
        return []
    return list(question.get("prerequisiteIds", []) or [])


def build_session(session, **changes):
    updated = {key: session.get(key, default)
               for key, default in empty_session().items()}
    updated.update(changes)
    if updated["current_id"] != session.get("current_id"):
        updated["current_since"] = to_iso(now_utc())
    return updated


def commit_session(updated_session):
    save_session(updated_session)
    st.session_state["adaptive_session"] = updated_session


RATING_POINTS_UI = {
    "Solved independently": 1.0, "Solved with help": 0.4, "Could not solve": 0.0,
}


def todays_entries(history, today):
    return [
        entry for entry in history
        if (moment := parse_time(entry.get("at"))) is not None
        and moment.astimezone().date() == today
    ]


def todays_session_ends(session, today):
    """Times today's study blocks were ended, oldest first."""
    ends = []
    for value in session.get("session_ends", []):
        moment = parse_time(value)
        if moment is not None and moment.astimezone().date() == today:
            ends.append(moment)
    return sorted(ends)


def entries_between(entries, start, end):
    result = []
    for entry in entries:
        moment = parse_time(entry.get("at"))
        if moment is not None and start < moment <= end:
            result.append(entry)
    return result


def _summary_numbers(entries):
    minutes = sum((e.get("seconds") or 90) for e in entries) / 60
    solved = sum(e.get("rating") == "Solved independently" for e in entries)
    helped = sum(bool(e.get("help_used")) for e in entries)
    points = sum(RATING_POINTS_UI.get(e.get("rating"), 0) for e in entries)
    return minutes, solved, helped, points / len(entries) if entries else 0.0


@st.dialog("Your study session", width="large")
def session_summary_dialog():
    """Summary of the last finished block of today, plus today in total.

    Within a day the student can end several blocks (e.g. morning and
    evening).
    """
    from readiness import AREA_LABELS, calculate_readiness

    session = st.session_state.get("adaptive_session") or load_session()
    questions = load_adaptive_questions()
    lookup = {q["id"]: q for q in questions}
    history = normalize_history(session.get("history", []), lookup)
    today = local_now().date()
    todays = todays_entries(history, today)
    if not todays:
        st.info("You have not practised in Adaptive Practice today yet.")
        return

    start_of_day = datetime.combine(today, datetime.min.time()).astimezone()
    ends = todays_session_ends(session, today)
    block_end = ends[-1] if ends else local_now()
    block_start = ends[-2] if len(ends) >= 2 else start_of_day
    block = entries_between(todays, block_start, block_end) or todays
    block_number = max(1, len(ends))

    results = st.session_state.get("results", {})
    attempts = load_attempts()

    states_start = question_states(attempts, block_start)
    states_morning = question_states(attempts, start_of_day)
    states_now = current_states(results)
    start = calculate_readiness(questions, states=states_start, as_of=block_start)
    morning = calculate_readiness(questions, states=states_morning, as_of=start_of_day)
    now = calculate_readiness(questions, states=states_now)

    # ---------------- This block ----------------
    minutes, solved, helped, block_rate = _summary_numbers(block)
    title = "Well done" if block_number == 1 else f"Block {block_number} of today done"
    st.write(f"### {title} – {len(block)} question(s) in {minutes:.0f} min")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Questions", len(block))
    c2.metric("Minutes", f"{minutes:.0f}")
    c3.metric("Solved independently", f"{_pc(solved / len(block))}")
    c4.metric("Used help", helped)

    st.write("**Readiness**")
    columns = st.columns(4)
    columns[0].metric(
        "Overall", rough_pct(now['overall'], now["attempted"]),
        delta=f"{(now['overall'] - start['overall']) * 100:+.1f} pp this session",
    )
    for column, area in zip(columns[1:], ("Excel", "SQL", "DI")):
        after_area = now["areas"][area]["readiness"]
        before_area = start["areas"][area]["readiness"]
        column.metric(
            AREA_LABELS[area], rough_pct(after_area, now["attempted"]),
            delta=f"{(after_area - before_area) * 100:+.1f} pp",
        )

    # ---------------- Today in total (several blocks) ----------------
    if block_number > 1 or len(block) < len(todays):
        t_minutes, t_solved, _, _ = _summary_numbers(todays)
        st.caption(
            f"Today in total: {len(todays)} questions in {t_minutes:.0f} min, "
            f"{_pc(t_solved / len(todays))} solved independently, readiness "
            f"{(now['overall'] - morning['overall']) * 100:+.1f} pp since this "
            "morning."
        )

    # ---------------- Weakest spots ----------------
    st.write("**Your weakest spots**")
    stats = topic_stats(questions, results)
    weakest = sorted(
        (item for item in stats.items() if item[1]["attempted"] > 0),
        key=lambda item: item[1]["weight"] * (1 - item[1]["readiness"]),
        reverse=True,
    )[:3]
    for (area, topic), s in weakest:
        rate = f"{_pc(s['accuracy'])}" if s["accuracy"] is not None else "–"
        st.write(
            f"- **{AREA_LABELS[area]} · {pretty(topic)}** – readiness "
            f"{rough_pct(s['readiness'], now['attempted'])}, success rate {rate}, practised "
            f"{s['attempted']}×"
        )
    missed = [e for e in block if e.get("rating") != "Solved independently"]
    if missed:
        st.write("**Questions to review from this session**")
        for entry in missed:
            days = review_interval_days({"rating": entry.get("rating"), "streak": 0})
            st.write(
                f"- {entry['id']} ({AREA_LABELS[entry['area']]} · "
                f"{', '.join(pretty(t) for t in entry.get('topics', []))}) – *{entry.get('rating')}*, "
                f"comes back for review in {days:.0f} days"
            )

    if weakest:
        (area, topic), _ = weakest[0]
        st.write(
            f"**Next time** start with **{AREA_LABELS[area]} · {pretty(topic)}** "
            "– often in the exams and still the most to gain."
        )

    if st.button("Close", type="primary", key="session_summary_close"):
        st.rerun()


def _end_session():
    """Runs as a button callback – before the page is drawn – so the End
    button is already gone when the summary opens."""
    session = st.session_state.get("adaptive_session") or load_session()
    updated = dict(session)
    today = local_now().date()
    # keep only today's ends – older days are not needed any more
    updated["session_ends"] = [
        t.isoformat() for t in todays_session_ends(session, today)
    ] + [local_now().isoformat()]
    save_session(updated)
    st.session_state["adaptive_session"] = updated
    st.session_state["open_session_summary"] = True


def render_session_end(history):
    """End the current study block / view the last summary again."""
    today = local_now().date()
    todays = todays_entries(history, today)
    if not todays:
        return
    session = st.session_state.get("adaptive_session") or {}
    ends = todays_session_ends(session, today)
    open_block = entries_between(
        todays,
        ends[-1] if ends else datetime.combine(today, datetime.min.time()).astimezone(),
        local_now(),
    )

    if ends and not open_block:
        st.caption(
            f"Session ended at {ends[-1].astimezone().strftime('%H:%M')}. "
            "The End button comes back when you save your next question."
        )
        if st.session_state.pop("open_session_summary", False):
            session_summary_dialog()
        elif st.button("View last summary", key="session_view"):
            session_summary_dialog()
        return

    label = (
        "End today's session" if not ends
        else f"End session (block {len(ends) + 1} today)"
    )
    st.button(label, key="session_end", type="primary", on_click=_end_session)


def _request_mix_from_readiness():
    import nav

    st.session_state["plan_tab"] = nav.PLAN_PRACTICE
    st.session_state["adaptive_start_mix"] = True


def render_not_enough_data(answers, key):
    """Shown instead of percentages before the first MIN_ANSWERS answers."""
    from readiness import MIN_ANSWERS

    with st.container(border=True):
        st.write(f"**Adaptive practice starts after your first {MIN_ANSWERS} answers**")
        st.write(
            "To recommend the right questions and estimate your readiness, "
            f"the app first needs {MIN_ANSWERS} of your answers ({answers} so "
            "far). Answers from all parts of the app count."
        )
        st.progress(min(1.0, answers / MIN_ANSWERS),
                    text=f"{answers} / {MIN_ANSWERS} answers")
        st.write(
            "You can start by studying a topic of your choice in Data "
            "Manipulation or Data Interpretation, or start with a mix of "
            "questions to better analyse your level:"
        )
        start_mix = st.button(
            f"Start with a mix of {sum(PLACEMENT_PER_AREA.values())} questions",
            type="tertiary", icon=":material/arrow_forward:",
            icon_position="right", key=f"{key}_start_mix",
            help="Excel, SQL and Data Interpretation from the most frequent "
                 "exam topics.",
            # Outside the Practice tab: switch to it, which starts the mix.
            on_click=None if key == "practice" else _request_mix_from_readiness,
        )
    return start_mix


def current_history():
    """The adaptive session's history (loads the session if needed)."""
    all_questions = load_adaptive_questions()
    lookup = {q["id"]: q for q in all_questions}
    if "adaptive_session" not in st.session_state:
        st.session_state["adaptive_session"] = load_session()
    session = st.session_state["adaptive_session"]
    return normalize_history(session.get("history", []), lookup)


def scroll_to_question_start(question_id):
    """Scroll up to the top of the question whenever a new one is shown
    (after Save, Skip, going to a prerequisite or back)."""
    previous = st.session_state.get("adaptive_last_displayed")
    st.session_state["adaptive_last_displayed"] = question_id
    count = st.session_state.get("adaptive_scroll_count", 0)
    should_scroll = previous is not None and previous != question_id
    if should_scroll:
        count += 1
        st.session_state["adaptive_scroll_count"] = count

    target_id = f"adaptive-question-{count}"
    st.markdown(f'<div id="{target_id}"></div>', unsafe_allow_html=True)

    if should_scroll:
        import streamlit.components.v1 as components

        components.html(
            """
            <script>
                const targetId = "TARGET_ID";
                let attempts = 0;
                const timer = setInterval(() => {
                    const target = window.parent.document.getElementById(targetId);
                    if (target) {
                        target.style.scrollMarginTop = "80px";
                        target.scrollIntoView({behavior: "smooth", block: "start"});
                        clearInterval(timer);
                    }
                    if (++attempts >= 30) {
                        clearInterval(timer);
                    }
                }, 150);
            </script>
            """.replace("TARGET_ID", target_id),
            height=0,
        )


# ---------------------------------------------------------------------
# Starter mix: 10 questions across the areas, so that the first readiness
# estimate rests on the student's real results
# ---------------------------------------------------------------------

PLACEMENT_PER_AREA = {"Excel": 4, "SQL": 3, "DI": 3}
PLACEMENT_SIZE = sum(PLACEMENT_PER_AREA.values())
MIN_ANSWERS_FOR_RESULTS = 10  # same as readiness.MIN_ANSWERS


def choose_placement(candidates, all_questions, progress, dm_lookup):
    """10 questions from the student's files and Data Interpretation, from
    the topics that are worth most in the exams, area by area. Questions
    that build on another one come after it."""
    allowed = {q["id"] for q in candidates}
    pool = [
        q for q in priority_order(all_questions, current_states(progress))
        if q["id"] in allowed and q["id"] not in progress
    ]
    chosen = set()
    per_area = {area: [] for area in PLACEMENT_PER_AREA}
    groups, topics = set(), set()

    def add(q):
        per_area[q["area"]].append(q["id"])
        chosen.add(q["id"])
        groups.add(q["group_id"])
        topics.add((q["area"], (q.get("topics") or ["other"])[0]))

    # First a different main topic for every question, then fill up the
    # area, then fill up to 10 from any area.
    for distinct, full in ((True, False), (False, False), (False, True)):
        for q in pool:
            if sum(map(len, per_area.values())) >= PLACEMENT_SIZE:
                break
            area = q["area"]
            topic = (area, (q.get("topics") or ["other"])[0])
            if q["group_id"] in groups or (distinct and topic in topics):
                continue
            if not set(get_prerequisites(q["id"], dm_lookup)) <= chosen:
                continue
            if not full and len(per_area[area]) >= PLACEMENT_PER_AREA[area]:
                continue
            add(q)
    return [qid for area in PLACEMENT_PER_AREA for qid in per_area[area]]


def finish_placement(session, progress):
    placement = dict(session.get("placement") or {})
    ids = placement.get("ids", [])
    answered = [progress[qid] for qid in ids if isinstance(progress.get(qid), dict)]
    solved = sum(r.get("rating") == "Solved independently" for r in answered)
    placement.update(state="done", finished=to_iso(now_utc()))
    st.session_state["adaptive_flash"] = (
        f"Starter mix done: you solved {solved} of {len(answered)} questions "
        "on your own. *Exam readiness* now shows what that means for the "
        "exam – a rough estimate that gets more reliable with every answer."
    )
    return placement


# ---------------------------------------------------------------------
# The student's two files
# ---------------------------------------------------------------------

FILE_AREAS = ("Excel", "SQL")


def exams_with_file():
    """{file: number of the 800 exams that use it}"""
    from exam_catalog import exam_file_counts

    return exam_file_counts()


def current_files(session, rankings):
    """The file per area: the student's choice, else the most valuable one
    (of nearly equal ones the smallest, it downloads fastest)."""
    files = {}
    for area in FILE_AREAS:
        known = [entry["file"] for entry in rankings[area]]
        chosen = (session.get("files") or {}).get(area)
        if chosen in known:
            files[area] = chosen
            continue
        best = rankings[area][0]["value"]
        close = [e["file"] for e in rankings[area]
                 if e["value"] >= NEARLY_EQUAL * best]
        files[area] = min(close, key=file_size)
    return files


def _file_changed(area):
    session = st.session_state.get("adaptive_session") or load_session()
    commit_session(build_session(
        session,
        files={**(session.get("files") or {}),
               area: st.session_state[f"adaptive_file_{area}"]},
        file_since={**(session.get("file_since") or {}),
                    area: to_iso(now_utc())},
        announce={a: f for a, f in (session.get("announce") or {}).items()
                  if a != area},
    ))


def _auto_files_changed():
    session = st.session_state.get("adaptive_session") or load_session()
    commit_session(build_session(
        session, auto_files=st.session_state["adaptive_auto_files"]))


def questions_with_file(session, area, file, history, lookup):
    """Questions answered with this file since it was chosen. Without a
    recorded choice: the latest ones in a row within the area."""
    since = parse_time((session.get("file_since") or {}).get(area))
    count = 0
    for entry in reversed(history):
        item = lookup.get(entry["id"])
        if item is None or item["area"] != area:
            continue
        moment = parse_time(entry.get("at"))
        if item["file"] != file or (
                since is not None and (moment is None or moment <= since)):
            break
        count += 1
    return count


def next_file(area, current, rankings, history, lookup, files_allowed):
    """Most valuable other file, not the one used just before."""
    used = []
    for entry in reversed(history):
        file = lookup.get(entry["id"], {}).get("file")
        if (file and file != current and file not in used
                and lookup[entry["id"]]["area"] == area):
            used.append(file)
    options = [e["file"] for e in rankings[area]
               if e["file"] != current and e["file"] in files_allowed
               and e["value"] > 0]
    fresh = [f for f in options if f not in used[:1]]
    return (fresh or options or [None])[0]


def rotate_files(session, files, rankings, history, lookup, topics):
    """Change a file after QUESTIONS_PER_FILE questions (or when all its
    exam questions are solved), but never while a
    question of that file is open. Returns the new files or None."""
    open_file = lookup.get(session.get("current_id"), {}).get("file")
    allowed = {q["file"] for q in lookup.values()
               if q.get("exam_count")
               and (not topics or in_topics(q, topics))}
    changed = dict(files)
    for area in FILE_AREAS:
        done = questions_with_file(session, area, files[area], history, lookup)
        entry = next(e for e in rankings[area] if e["file"] == files[area])
        finished = entry["solved"] == entry["total"]
        if open_file == files[area] or not (
                finished or done >= QUESTIONS_PER_FILE):
            continue
        other = next_file(area, files[area], rankings, history, lookup, allowed)
        if other is not None:
            changed[area] = other
    return changed if changed != files else None


def render_files(files, rankings, history, lookup, locked=False, auto=True,
                 coming=()):
    """Choose and download the two files – once, not per question."""
    used = {lookup[e["id"]]["file"] for e in history if e["id"] in lookup}
    counts = exams_with_file()
    first_time = not all(files[area] in used for area in FILE_AREAS)
    # coming: areas whose new file is not used yet
    names = " + ".join(
        DATASET_NAMES[files[area]]
        + (f" (from the next {area} question)" if area in coming else "")
        for area in FILE_AREAS
    )
    with st.expander(
        f"Your files: {names}",
        expanded=first_time,
        icon=":material/folder_open:",
        # Another key: it closes once both files were used.
        key=f"adaptive_files_{first_time}",
    ):
        st.caption(
            "Download both files and keep them open – like in the exam, "
            "the Excel and SQL questions come from these two. After "
            f"{QUESTIONS_PER_FILE} questions with a file you get the next one."
        )
        if not locked:
            st.session_state["adaptive_auto_files"] = auto
            st.toggle(
                "Change files automatically", key="adaptive_auto_files",
                on_change=_auto_files_changed,
                help="Off: you keep these files until you change them here.",
            )
        for column, area in zip(st.columns(2), FILE_AREAS):
            entries = {entry["file"]: entry for entry in rankings[area]}
            key = f"adaptive_file_{area}"
            st.session_state[key] = files[area]
            with column:
                st.selectbox(
                    f"{area} file", list(entries), key=key,
                    format_func=lambda f, entries=entries: (
                        f"{DATASET_NAMES[f]} – in {counts[f]} exams, "
                        f"{entries[f]['solved']}/{entries[f]['total']} solved"
                    ),
                    on_change=_file_changed, args=(area,),
                    disabled=locked,
                    help=("The starter mix uses these files – change them "
                          "afterwards." if locked else None),
                )
                render_downloads(files[area], "adaptive")
    if auto:
        return
    for area in FILE_AREAS:
        mine = next(e for e in rankings[area] if e["file"] == files[area])
        best = next((e for e in rankings[area] if e is not mine), None)
        if best is None or not best["new"]:
            continue
        if not mine["new"]:
            reason = f"you have practised everything in {DATASET_NAMES[mine['file']]}"
        elif best["value"] > CHANGE_FILE_FACTOR * mine["value"]:
            reason = "there is now more to gain in another file"
        else:
            continue
        st.caption(
            f":material/lightbulb: {area}: {reason} – next best: "
            f"**{DATASET_NAMES[best['file']]}**. Change it above when it suits you."
        )


def file_changes(session, files):
    """[(area, new file, previous file)] changed by the app and not used
    since."""
    announce = session.get("announce") or {}
    return [(area, files[area], announce[area]) for area in FILE_AREAS
            if announce.get(area) not in (None, files[area])]


def _file_card(title, file, before):
    st.markdown(
        f"<div class='new-file-card'><span>{title}</span>"
        f"<b>{DATASET_NAMES[file]}</b>"
        f"<small>instead of {DATASET_NAMES.get(before, before)}</small></div>",
        unsafe_allow_html=True,
    )


@st.dialog("New data file")
def new_file_dialog(changes):
    for area, file, before in changes:
        _file_card(f"{area} file changed", file, before)
        st.write(f"The next {area} questions use this file.")
        render_downloads(file, "adaptive_dialog")
    if st.button("Continue", type="primary", key="adaptive_new_file_ok",
                 width="stretch"):
        st.rerun()


def render_new_file_banner(area, file, before):
    with st.container(key=f"adaptive_new_file_{area}"):
        text_col, button_col = st.columns([3, 2], vertical_alignment="center")
        with text_col:
            _file_card(f"New {area} file", file, before)
        with button_col:
            render_downloads(file, "adaptive_banner")


def open_question(session, item, lookup, progress):
    """Session for "Practise" in Exam readiness: exactly this question
    (first its prerequisite, if that is still open) with its file. Then the
    normal mix continues; the file stays for QUESTIONS_PER_FILE questions."""
    target, stack = item, []
    while True:
        missing = [
            qid for qid in target.get("prerequisites") or []
            if qid in lookup and qid not in stack
            and (progress.get(qid) or {}).get("rating")
            in (None, "Could not solve", "Not solved")
        ]
        if not missing:
            break
        stack.append(target["id"])
        target = lookup[missing[0]]

    area, file = item["area"], item["file"]
    before = (session.get("files") or {}).get(area)
    announce = {a: f for a, f in (session.get("announce") or {}).items()
                if a != area}
    if before and before != file:
        announce[area] = before
    today = local_now().date().isoformat()
    opened = {target["id"], *stack}
    placement = session.get("placement")
    if placement and placement.get("state") == "active":
        placement = dict(placement, state="skipped")
    return build_session(
        session,
        current_id=target["id"], return_stack=stack,
        mode="frequent", focus_custom=None,
        files={**(session.get("files") or {}), area: file},
        file_since={**(session.get("file_since") or {}),
                    area: to_iso(now_utc())},
        announce=announce, placement=placement,
        skipped={today: sorted(skipped_today(session) - opened)},
    )


def _mode_changed():
    session = st.session_state.get("adaptive_session") or load_session()
    # Picked anew in the page: another mode always shows another question.
    st.session_state["adaptive_new_question"] = session.get("current_id")
    commit_session(build_session(
        session, mode=st.session_state["adaptive_mode"], return_stack=[]))


# ---------------------------------------------------------------------
# The Practice tab
# ---------------------------------------------------------------------

def render_adaptive_practice():
    """One recommended question at a time."""

    all_questions = load_adaptive_questions()
    lookup = {q["id"]: q for q in all_questions}
    dm_lookup, di_lookup = load_question_content()

    if "adaptive_session" not in st.session_state:
        st.session_state["adaptive_session"] = load_session()
    session = st.session_state["adaptive_session"]
    progress = st.session_state.setdefault("results", {})

    # Requests from the exam report: weakest topics, or only the topics
    # (and files) of that exam.
    # adaptive_pending_custom: None = no change, {} = clear, dict = set.
    pending_custom = st.session_state.pop("adaptive_pending_custom", None)
    pending_mode = st.session_state.pop("adaptive_pending_mode", None)
    pending_question = st.session_state.pop("adaptive_pending_question", None)
    if pending_question in lookup:
        commit_session(open_question(
            session, lookup[pending_question], lookup, progress))
        session = st.session_state["adaptive_session"]

    if pending_custom is not None or pending_mode in MODES:
        changes = {}
        if pending_mode in MODES:
            changes["mode"] = pending_mode
        if pending_custom is not None:
            changes["focus_custom"] = pending_custom or None
            if pending_custom.get("files"):
                changes["files"] = {
                    **(session.get("files") or {}), **pending_custom["files"]}
                changes["file_since"] = {
                    **(session.get("file_since") or {}),
                    **{area: to_iso(now_utc())
                       for area in pending_custom["files"]}}
        commit_session(build_session(session, **changes))
        session = st.session_state["adaptive_session"]

    history = normalize_history(session.get("history", []), lookup)
    current_id = session.get("current_id")
    return_stack = [q for q in session.get("return_stack", []) if q in lookup]
    answers = len([r for r in progress.values() if isinstance(r, dict)])
    early = answers < MIN_ANSWERS_FOR_RESULTS
    placement = session.get("placement") or {}
    placement_active = placement.get("state") == "active"

    stats = topic_stats(all_questions, progress)
    rankings = {
        area: files_by_value(all_questions, stats, progress, area)
        for area in FILE_AREAS
    }
    files = current_files(session, rankings)
    # Files stay the same until the student changes them, even when
    # another one becomes more valuable.
    if files != session.get("files") and (current_id or placement_active):
        commit_session(build_session(session, files=files))
        session = st.session_state["adaptive_session"]

    if (session["auto_files"] and not early and not placement_active
            and not return_stack
            and not (session.get("focus_custom") or {}).get("topics")):
        rotated = rotate_files(
            session, files, rankings, history, lookup,
            weak_topics(stats) if session["mode"] == "weak" else None,
        )
        if rotated:
            commit_session(build_session(
                session, files=rotated,
                file_since={
                    **(session.get("file_since") or {}),
                    **{area: to_iso(now_utc()) for area in FILE_AREAS
                       if rotated[area] != files[area]},
                },
                announce={
                    **(session.get("announce") or {}),
                    **{area: files[area] for area in FILE_AREAS
                       if rotated[area] != files[area]},
                },
            ))
            session, files = st.session_state["adaptive_session"], rotated

    # ---------------------------------------------------------------
    # Which questions are allowed
    # ---------------------------------------------------------------
    focus_custom = session.get("focus_custom") or {}
    custom_topics = {tuple(t) for t in focus_custom.get("topics", [])}
    skipped = skipped_today(session)
    my_files = set(files.values()) | {"DI"}
    in_files = [q for q in all_questions if q["file"] in my_files]

    def allowed(topics):
        return [q for q in in_files if q["id"] not in skipped
                and (topics is None or in_topics(q, topics))]

    focus_topics, note = None, None
    if custom_topics:
        focus_topics = custom_topics
    elif session["mode"] == "weak" and not early:
        focus_topics = weak_topics(stats)
        if not focus_topics:
            note = ("No weak topics – you solve at least 70 % everywhere you "
                    "have practised. You get the most frequent questions.")
            focus_topics = None
    candidates = allowed(focus_topics)
    if focus_topics is not None and not candidates:
        note = ("These topics have no questions in your two files. You get the "
                "most frequent questions – or change a file.")
        candidates = allowed(None)
    candidate_ids = {q["id"] for q in candidates}

    def next_placement(progress_state):
        if not placement_active:
            return None
        for qid in placement.get("ids", []):
            if qid in lookup and qid not in progress_state and qid not in skipped:
                return lookup[qid]
        return None

    def recommend_for(progress_state, history_state, without=frozenset()):
        upcoming = next_placement(progress_state)
        if upcoming is not None and upcoming["id"] not in without:
            return upcoming
        pool = [q for q in candidates if q["id"] not in without]
        return recommend_next(
            pool,
            progress_state, history_state,
            topic_stats(all_questions, progress_state),
            skipped=skipped | without,
            weak_first=bool(focus_topics),
        )

    # ---------------------------------------------------------------
    # Recovery: the rating was saved but the session file was not (e.g.
    # the app crashed in between). Not during a prerequisite detour.
    # ---------------------------------------------------------------
    def saved_since_opened(question_id):
        record = progress.get(question_id)
        if not isinstance(record, dict):
            return False
        since = parse_time(session.get("current_since"))
        saved = parse_time(record.get("saved_at"))
        if since is None or saved is None:
            return not any(entry["id"] == question_id for entry in history)
        return saved >= since

    if (current_id in lookup and not return_stack
            and saved_since_opened(current_id)):
        updated_history = history + [history_record(
            lookup[current_id], progress[current_id].get("rating"), None)]
        following = recommend_for(progress, updated_history)
        commit_session(build_session(
            session, history=updated_history,
            current_id=following["id"] if following else None,
        ))
        st.session_state.pop("adaptive_timer_question_id", None)
        st.rerun()

    # Starter mix finished (every question rated or skipped)?
    if placement_active and next_placement(progress) is None:
        commit_session(build_session(
            session, placement=finish_placement(session, progress)))
        st.rerun()

    flash = st.session_state.pop("adaptive_flash", None)
    if flash:
        st.success(flash)

    # ---------------------------------------------------------------
    # Before the first answers: the starter mix
    # ---------------------------------------------------------------
    mix_requested = st.session_state.pop("adaptive_start_mix", False)
    if early and not placement_active:
        if render_not_enough_data(answers, "practice") or mix_requested:
            ids = choose_placement(in_files, all_questions, progress, dm_lookup)
            if ids:
                commit_session(build_session(
                    session, history=history, current_id=ids[0],
                    return_stack=[], files=files,
                    placement={"state": "active", "ids": ids,
                               "started": to_iso(now_utc())},
                ))
                st.rerun()
        return

    # ---------------------------------------------------------------
    # Mode and files
    # ---------------------------------------------------------------
    if placement_active:
        ids = placement.get("ids", [])
        done = sum(1 for qid in ids if qid in progress)
        info_col, stop_col = st.columns([4, 1], vertical_alignment="center")
        info_col.info(
            f"**Starter mix – question {min(done + 1, len(ids))} of "
            f"{len(ids)}.** These questions help estimate how you are "
            "doing right now – rate honestly.",
            icon=":material/assignment:",
        )
        if stop_col.button("Stop the mix", type="tertiary",
                           key="placement_stop"):
            commit_session(build_session(
                session, placement=dict(placement, state="skipped")))
            st.rerun()
    elif custom_topics:
        with st.container(border=True):
            info_col, end_col = st.columns([3, 1], vertical_alignment="center")
            info_col.write(
                f"**Focused practice: {focus_custom.get('label', 'selected topics')}**"
            )
            info_col.caption(
                "Only these topics until you end it: "
                + ", ".join(f"{a} · {pretty(t)}" for a, t in sorted(custom_topics))
            )
            end_col.button(
                "End focused practice",
                key="adaptive_clear_custom",
                on_click=lambda: st.session_state.update(adaptive_pending_custom={}),
                width="stretch",
            )
    else:
        st.session_state["adaptive_mode"] = session["mode"]
        st.radio(
            "What to practise", list(MODES), key="adaptive_mode",
            format_func=MODES.get, horizontal=True, on_change=_mode_changed,
            help="*Most frequent*: the questions that are in the most published "
                 "exams and that you cannot solve yet. *My weakest topics*: "
                 "only topics you solve less than 70 % of the time, weakest "
                 "first.",
        )
    if note:
        st.info(note)

    render_files(files, rankings, history, lookup, locked=placement_active,
                 auto=session["auto_files"],
                 coming=[area for area, _, _ in file_changes(session, files)
                         if not placement_active and area
                         != lookup.get(current_id, {}).get("area")])
    render_session_end(history)

    replaced = st.session_state.pop("adaptive_new_question", None)
    if replaced is not None and not placement_active:
        following = (recommend_for(progress, history, frozenset({replaced}))
                     or recommend_for(progress, history))
        commit_session(build_session(
            session, return_stack=[],
            current_id=following["id"] if following else None))
        st.rerun()

    # The open question does not fit any more (other file, mode or focus).
    if (current_id is not None and not return_stack and not placement_active
            and current_id not in candidate_ids):
        item = lookup.get(current_id)
        # A prerequisite of an allowed question may be outside the focus.
        needed = item is not None and item["file"] in my_files and any(
            current_id in (q.get("prerequisites") or []) for q in candidates
        ) and current_id not in skipped
        if not needed:
            following = recommend_for(progress, history)
            commit_session(build_session(
                session,
                current_id=following["id"] if following else None))
            st.rerun()

    if current_id is None or current_id not in lookup:
        if st.button("Start practising", type="primary", key="adaptive_start"):
            following = recommend_for(progress, history)
            if following is None:
                st.success("No more questions available.")
                return
            commit_session(build_session(
                session, history=history, current_id=following["id"],
                return_stack=[], files=files,
            ))
            st.rerun()
        return

    item = lookup[current_id]
    if st.session_state.get("adaptive_timer_question_id") != current_id:
        st.session_state["adaptive_started_at"] = time.monotonic()
        st.session_state["adaptive_timer_question_id"] = current_id

    scroll_to_question_start(current_id)

    # A file has changed: a window (once) and a banner with the first
    # question that uses the new file.
    changes = [c for c in file_changes(session, files)
               if c[0] == item["area"] and not placement_active]
    for area, file, before in changes:
        render_new_file_banner(area, file, before)
    shown = st.session_state.setdefault("adaptive_file_announced", {})
    since = session.get("file_since") or {}
    unseen = [c for c in changes if shown.get(c[0]) != since.get(c[0], "")]
    if unseen:
        shown.update({area: since.get(area, "") for area, _, _ in unseen})
        new_file_dialog(unseen)

    # Banner shown while solving a prerequisite.
    if return_stack:
        target_id = return_stack[-1]
        info_col, back_col = st.columns([3, 1])
        info_col.info(
            f"You are solving a prerequisite for **{target_id}**. After you "
            f"save your result, you will automatically return to {target_id}."
        )
        if back_col.button(f"Back to {target_id}",
                           key=f"adaptive_back_{current_id}_{target_id}"):
            commit_session(build_session(
                session, current_id=target_id, return_stack=return_stack[:-1]))
            st.rerun()

    def render_prerequisites(prerequisites):
        if not prerequisites:
            return
        st.warning(
            "Builds on " + ", ".join(prerequisites)
            + " – you need the result of that task in your file."
        )
        for prereq_id in prerequisites:
            done = prereq_id in progress
            if st.button(
                f"{prereq_id} already rated – open again" if done
                else f"Go to {prereq_id}",
                key=f"adaptive_prereq_{current_id}_{prereq_id}",
                disabled=prereq_id not in lookup,
            ):
                commit_session(build_session(
                    session, current_id=prereq_id,
                    return_stack=return_stack + [current_id],
                ))
                st.rerun()

    previous = progress.get(current_id)
    if isinstance(previous, dict) and not return_stack:
        last_time = parse_time(previous.get("saved_at"))
        when = last_time.strftime("%d %b") if last_time else "earlier"
        st.info(
            f"**Review** – last time ({when}) you rated this question "
            f"*{previous.get('rating', '?')}*."
        )

    rating_key = f"adaptive_rating_{current_id}"
    show_question(item, dm_lookup, di_lookup, render_prerequisites,
                  rating_key=rating_key)
    if item["area"] in ("Excel", "SQL"):
        render_dm_help(dm_lookup[current_id], rating_key=rating_key,
                       key="adaptive")
        render_dm_check(current_id, key="adaptive", rating_key=rating_key)

    st.divider()
    st.write("**How did you solve this question?**")

    st.session_state.setdefault(rating_key, None)
    rating = st.radio("Your result", RATINGS, key=rating_key)
    help_note(current_id)

    save_col, skip_col = st.columns([3, 1])
    if skip_col.button(
        "Skip", key="adaptive_skip", width="stretch",
        help="Skip this question without a rating. It will not be offered "
             "again today and does not affect your scores.",
    ):
        skipped_ids = skipped | {current_id}
        if return_stack:
            # Skipping a prerequisite: go back to the original question.
            next_id, next_stack = return_stack[-1], return_stack[:-1]
        else:
            following = recommend_for(progress, history, frozenset(skipped_ids))
            next_id, next_stack = following["id"] if following else None, []
        commit_session(build_session(
            session, current_id=next_id, return_stack=next_stack,
            skipped={local_now().date().isoformat(): sorted(skipped_ids)},
        ))
        st.session_state["adaptive_flash"] = (
            f"Skipped {current_id} – it will not come back today.")
        st.rerun()

    if not save_col.button(
        f"Save result & return to {return_stack[-1]}" if return_stack
        else "Save result & next question",
        disabled=rating is None, key="adaptive_save_next", type="primary",
    ):
        return

    elapsed = max(0.0, time.monotonic() - st.session_state["adaptive_started_at"])
    # Only for the minutes in the session summary; practice is not timed.
    elapsed = min(elapsed, time_cap(item))  # time away should not count
    updated_results = dict(progress)
    updated_results[current_id] = {
        "rating": rating,
        "topics": item["topics"],
        "subject": "Data Interpretation" if item["area"] == "DI" else item["area"],
        "help_used": help_was_used(current_id),
    }
    updated_history = history + [history_record(
        item, rating, round(elapsed, 2), current_id in progress)]

    if return_stack:
        next_id, next_stack = return_stack[-1], return_stack[:-1]
        st.session_state["adaptive_flash"] = (
            f"Saved {current_id}. You are back at {next_id}.")
    else:
        # Recommend before changing any saved file.
        following = recommend_for(updated_results, updated_history)
        next_id, next_stack = following["id"] if following else None, []

    updated_session = build_session(
        session, history=updated_history, current_id=next_id,
        return_stack=next_stack, files=files,
        announce={area: before
                  for area, before in (session.get("announce") or {}).items()
                  if area != item["area"]},
    )
    try:
        # If the second write fails, the next run can recover the current
        # question from the rating already saved.
        record_new_attempts(updated_results)
        storage.save_json("question_progress", updated_results)
        save_session(updated_session)
    except (OSError, ValueError) as error:
        st.error(f"Could not save the result: {error}")
        return

    st.session_state["results"] = updated_results
    st.session_state["adaptive_session"] = updated_session
    st.session_state["adaptive_started_at"] = time.monotonic()
    st.session_state["adaptive_timer_question_id"] = next_id
    st.rerun()
