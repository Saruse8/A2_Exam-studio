"""Help for every question in the app: hints, result check and AI prompt.

Used by Data Manipulation, Data Interpretation and Adaptive Practice, so
help looks and behaves the same everywhere:

- graduated hints (3 levels: what to think about, which tools, skeleton)
- a ready-made prompt for the student's own AI (no solution given away)
- the expected result of Excel/SQL questions, to check before rating

Using a hint or the AI prompt counts as help: the rating is switched to
"Solved with help" (the student can still change it).
"""

import json
import re
from pathlib import Path

import streamlit as st

import ai_help
from dataset_ui import context_text, question_lookup

BASE = Path(__file__).resolve().parent
REFERENCE_FILE = BASE / "reference_answers.json"
HELP_RATING = "Solved with help"
HINT_LABELS = ["What to think about", "Which tools", "Skeleton of one way"]


# ---------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------

@st.cache_data
def _read_reference_answers(modified):
    # `modified` (file modification time) is part of the cache key, so a
    # regenerated file is picked up without restarting the app.
    try:
        return json.loads(REFERENCE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def load_reference_answers():
    try:
        modified = REFERENCE_FILE.stat().st_mtime
    except OSError:
        return {}
    return _read_reference_answers(modified)


# ---------------------------------------------------------------------
# Help state
# ---------------------------------------------------------------------

def _hint_levels():
    return st.session_state.setdefault("help_hint_level", {})


def help_was_used(question_id):
    return question_id in st.session_state.get("help_used", set())


def _mark_help_used(question_id, rating_key):
    st.session_state.setdefault("help_used", set()).add(question_id)
    if rating_key and st.session_state.get(rating_key) in (
        None, "Solved independently"
    ):
        st.session_state[rating_key] = HELP_RATING


def _reveal_hint(question_id, level, rating_key):
    _hint_levels()[question_id] = level
    _mark_help_used(question_id, rating_key)


def _solution_toggled(question_id, rating_key, toggle_key):
    """Looking at a solution before rating counts as help."""
    if st.session_state.get(toggle_key):
        _mark_help_used(question_id, rating_key)


def _show_ai_prompt(question_id, rating_key):
    st.session_state.setdefault("help_ai_prompt_shown", set()).add(question_id)
    _mark_help_used(question_id, rating_key)


def help_note(question_id):
    """Caption to show next to the rating when help was used."""
    if help_was_used(question_id):
        st.caption(
            "You used help on this question, so it is pre-set to "
            "*Solved with help*."
        )


# ---------------------------------------------------------------------
# Data Interpretation hints (generated from the question itself)
# ---------------------------------------------------------------------

def _outcome(question):
    lhs = question.get("equation", "").split("=")[0].strip()
    return re.sub(r"^Predicted\s+", "", lhs) or "the outcome"


def _terms(question):
    return [c for c in question.get("coefficients", [])
            if c.get("term") != "Intercept"]


def di_hints(question):
    kind = question.get("model_type")
    outcome = _outcome(question)
    terms = _terms(question)
    names = [t["term"] for t in terms]

    if kind == "prediction":
        intercept = next(
            (c["parameter"] for c in question.get("coefficients", [])
             if c.get("term") == "Intercept"), "b₀"
        )
        inputs = question.get("inputs") or {}
        parts = [intercept]
        for t in terms:
            term = t["term"]
            if "²" in term:
                base = term.replace("²", "")
                parts.append(f"{t['parameter']} × {inputs.get(base, '[' + base + ']')}²")
            elif "×" in term:
                factors = [f.strip() for f in term.split("×")]
                values = " × ".join(str(inputs.get(f, f"[{f}]")) for f in factors)
                parts.append(f"{t['parameter']} × {values}")
            else:
                parts.append(f"{t['parameter']} × {inputs.get(term, '[' + term + ']')}")
        return [
            "A prediction means putting the given values into the regression "
            "equation and calculating the result.",
            "Use: the estimates from the coefficient table (intercept and one "
            "estimate per term); multiply each estimate by its input. A yes/no "
            "(dummy) variable is 1 for yes and 0 for no.",
            f"Predicted {outcome} = " + " + ".join(parts)
            + "\n→ replace each parameter with its estimate and calculate.",
        ]

    if kind == "continuous":
        term = names[0] if names else "the predictor"
        others = (" holding the other variables constant," if len(names) > 1 else "")
        return [
            "A slope tells you how much the predicted outcome changes when "
            "the predictor increases by one unit.",
            f"Use: the estimate for {term} – its sign (higher/lower) and its "
            f"size, in the units of {outcome}.",
            f"\"A one-unit increase in {term.lower()} is associated with "
            f"predicted {outcome}{others} being ___ units higher / lower, on "
            "average.\"",
        ]

    if kind == "dummy":
        term = names[0] if names else "the dummy"
        return [
            "A dummy (0/1) variable compares two groups: the reference group "
            "(0) and the comparison group (1).",
            "Use: the intercept is the prediction for the reference group; "
            f"the estimate for {term} is the difference between the two "
            "groups.",
            f"\"The reference group is ___ ({term} = 0). The model predicts "
            f"{outcome} to be ___ units higher / lower for ___ ({term} = 1), "
            "on average. Predicted values: ___ and ___.\"",
        ]

    if kind == "quadratic":
        squared = next((n for n in names if "²" in n), "the squared term")
        return [
            "The squared term tests whether the relationship is curved "
            "(nonlinear) rather than a straight line.",
            f"Use: the p-value of {squared}, compared with the 5 % "
            "significance level (0.05).",
            f"\"The p-value of {squared} is ___, which is below / above 0.05, "
            "so the squared term is / is not statistically significant. This "
            "is / is not evidence that the relationship is nonlinear.\"",
        ]

    if kind == "interaction":
        continuous = names[0] if names else "X"
        dummy = names[1] if len(names) > 1 else "the dummy"
        return [
            f"With an interaction, the effect of {continuous.lower()} depends "
            f"on the group ({dummy.lower()} = 0 or 1).",
            "Use: intercept = prediction when all variables are 0; "
            f"{continuous} = slope in the reference group; {dummy} = "
            f"difference between groups at {continuous.lower()} = 0; "
            "interaction = how much the slope differs in the comparison group.",
            "\"Intercept (___): predicted value for ___ when ___ = 0.\n"
            f"{continuous} (___): when {dummy.lower()} = 0, one more unit "
            "changes the prediction by ___.\n"
            f"{dummy} (___): at {continuous.lower()} = 0, the comparison group "
            "is ___ higher / lower.\n"
            "Interaction (___): the slope in the comparison group is ___ "
            "higher / lower; its slope is ___ + ___ = ___.\"",
        ]
    return []


# ---------------------------------------------------------------------
# AI prompt
# ---------------------------------------------------------------------

AI_RULES = (
    "Rules: do NOT give me the full solution or the final answer. Tell me "
    "what is wrong or missing in my attempt and give me only the next step. "
    "If I have not started, help me with the first step only. Ask me a "
    "question if it helps me think."
)


def _expected_summary(reference):
    parts = []
    for variant in reference.get("variants") or [reference]:
        label = f"{variant['label']}: " if variant.get("label") else ""
        if variant.get("values") and variant.get("row_count") == 1:
            values = ", ".join(f"{k} = {v}" for k, v in variant["values"].items())
            parts.append(f"{label}{values}")
        else:
            parts.append(
                f"{label}{variant.get('row_count')} rows with columns "
                + ", ".join(variant.get("columns", []))
            )
    return "; ".join(parts)


def dm_ai_prompt(question, reference, attempt, hints_seen, output=""):
    schemas = load_reference_answers().get("_schemas", {})
    sql = question.get("subject") == "SQL"
    lines = [
        "I am practising for a Data Analytics in Accounting exam. Act as my tutor.",
        AI_RULES,
        "",
        "Tool: SQL (SQLite) – use only SQLite syntax (no MySQL / SQL Server functions)."
        if sql else "Tool: Excel",
        f"Task: {question['prompt']}",
        "",
        "Data (table/sheet and columns):",
        schemas.get(question.get("fileId"), "(see the dataset file)"),
        "Data rules: " + (context_text(question) or "none"),
        "",
        "My attempt:",
        attempt.strip() or "(I have not started yet – I don't know where to begin.)",
    ]
    if output.strip():
        lines += ["", "The output I'm getting:", output.strip()]
    if reference and reference.get("kind") == "result":
        lines += ["", "One correct result, for checking only (do not reveal how "
                  "to get it; other approaches and layouts are also correct if "
                  "the values agree): " + _expected_summary(reference)]
    if hints_seen:
        lines += ["", "Hints I have already seen:"] + [f"- {h}" for h in hints_seen]
    return "\n".join(lines)


def di_ai_prompt(question, attempt, hints_seen, output=""):
    table = "\n".join(
        f"{c.get('parameter', '')} {c.get('term')}: estimate {c.get('estimate')}, "
        f"p-value {c.get('p_value')}"
        for c in question.get("coefficients", [])
    )
    lines = [
        "I am practising regression interpretation for a Data Analytics in "
        "Accounting exam. Act as my tutor.",
        AI_RULES,
        "",
        f"Task: {question['prompt']}",
        f"Regression equation: {question.get('equation', '')}",
        "Coefficients:",
        table,
    ]
    if question.get("inputs"):
        lines.append("Prediction inputs: " + ", ".join(
            f"{k} = {v}" for k, v in question["inputs"].items()
        ))
    lines += [
        "",
        "My answer so far:",
        attempt.strip() or "(I have not started yet – I don't know where to begin.)",
    ]
    if output.strip():
        lines += ["", "My calculation / result so far:", output.strip()]
    if hints_seen:
        lines += ["", "Hints I have already seen:"] + [f"- {h}" for h in hints_seen]
    return "\n".join(lines)


# ---------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------

def _render_help_panel(question_id, hints, prompt_builder, rating_key, key,
                       code_language=None, attempt_label=None):
    """Two panels under the question, like Exam Studio: Get help from AI,
    then step-by-step hints."""
    level = _hint_levels().get(question_id, 0)
    state_key = f"{key}_{question_id}"
    ai_open = (
        state_key in st.session_state.get("ai_answers", {})
        or question_id in st.session_state.get("help_ai_prompt_shown", set())
    )

    with st.expander("Get help from AI", icon=":material/auto_awesome:",
                     expanded=ai_open, key=f"{key}_ai_exp_{question_id}"):
        _render_ai_section(question_id, hints[:level], prompt_builder,
                           rating_key, key, attempt_label)

    if not hints:
        return
    with st.expander("Hints", icon=":material/lightbulb:",
                     expanded=level > 0, key=f"{key}_help_exp_{question_id}"):
        if rating_key:
            st.caption(
                "Try on your own first. Using a hint, AI or the solution "
                "counts as help – your rating is set to *Solved with help* "
                "(you can still change it). The hints show one way; others "
                "can be just as correct."
            )
        for index in range(min(level, len(hints))):
            st.write(f"**Hint {index + 1} · {HINT_LABELS[index]}**")
            if index == 2:
                st.code(hints[index], language=code_language, wrap_lines=True)
            else:
                st.write(hints[index])
        if level < len(hints):
            st.button(
                f"Show hint {level + 1} of {len(hints)}: {HINT_LABELS[level]}",
                key=f"{key}_hint_{question_id}_{level + 1}",
                on_click=_reveal_hint, args=(question_id, level + 1, rating_key),
            )


def _clear_ai(question_id, key, state_key):
    st.session_state.get("ai_answers", {}).pop(state_key, None)
    st.session_state[f"{key}_ai_attempt_{question_id}"] = ""
    st.session_state[f"{key}_ai_output_{question_id}"] = ""
    st.session_state.get("help_ai_prompt_shown", set()).discard(question_id)


def _ask_ai_clicked(question_id, rating_key, state_key):
    _mark_help_used(question_id, rating_key)
    ai_help.request(state_key)


def _render_ai_section(question_id, hints_seen, prompt_builder, rating_key,
                       key, attempt_label=None):
    """Get help from AI: built in (Gemini) when a key is set up, otherwise
    a ready-made prompt to paste into the student's own AI."""
    state_key = f"{key}_{question_id}"
    if rating_key:
        st.caption("Asking the AI counts as help – your rating is set to "
                   "*Solved with help* (you can still change it).")
    attempt = st.text_area(
        attempt_label or "What I currently have",
        key=f"{key}_ai_attempt_{question_id}",
        height=100,
        placeholder="Paste your formula, SQL query, calculations, or describe your approach…",
    )
    output = st.text_area(
        "The output I'm getting (optional)",
        key=f"{key}_ai_output_{question_id}",
        height=68,
        placeholder="Paste the result or error message, or describe what happened…",
    )
    prompt = prompt_builder(attempt, hints_seen, output)

    if ai_help.available():
        st.button(
            "Ask AI",
            icon=":material/send:",
            icon_position="right",
            key=f"{key}_ai_ask_{question_id}",
            type="primary",
            on_click=_ask_ai_clicked,
            args=(question_id, rating_key, state_key),
        )
        ai_help.run_pending(state_key, prompt)
        ai_help.render_answer(state_key)
        if state_key in st.session_state.get("ai_answers", {}):
            st.button("Clear this help", icon=":material/refresh:",
                      type="tertiary", key=f"{key}_ai_clear_{question_id}",
                      on_click=_clear_ai, args=(question_id, key, state_key))
        else:
            st.caption("The AI points out what is wrong and gives you the "
                       "next step – it does not give away the solution.")
        if st.toggle("Prefer your own AI? Show the prompt to copy",
                     key=f"{key}_ai_copy_{question_id}"):
            st.code(prompt, language=None, wrap_lines=True)
        return

    prompt_shown = question_id in st.session_state.get("help_ai_prompt_shown", set())
    st.button(
        "Prepare prompt for my AI",
        key=f"{key}_ai_prepare_{question_id}",
        on_click=_show_ai_prompt, args=(question_id, rating_key),
    )
    if prompt_shown:
        st.code(prompt, language=None, wrap_lines=True)
        st.caption("Copy it with the icon in the top-right corner of the "
                   "box and paste it into ChatGPT, Claude, … Changed your "
                   "attempt? The prompt updates.")


def render_dm_help(question, rating_key=None, key="dm"):
    """hints + AI prompt for an Excel/SQL question (questions.json)."""
    reference = load_reference_answers().get(question["id"]) or {}
    _render_help_panel(
        question["id"],
        reference.get("hints") or [],
        lambda attempt, seen, output: dm_ai_prompt(
            question, reference, attempt, seen, output),
        rating_key,
        key,
        code_language="sql" if question.get("subject") == "SQL" else None,
    )


def render_di_help(question, rating_key=None, key="di"):
    """hints + AI prompt for a regression question."""
    _render_help_panel(
        question["id"],
        di_hints(question),
        lambda attempt, seen, output: di_ai_prompt(
            question, attempt, seen, output),
        rating_key,
        key,
        attempt_label="What I currently have (your answer or where you are stuck)",
    )


def _render_result(result):
    values = result.get("values")
    if values is not None and result.get("row_count") == 1 and len(values) <= 4:
        columns = st.columns(len(values))
        for column, (name, value) in zip(columns, values.items()):
            column.metric(name, value)
        return
    shown = len(result.get("rows", []))
    st.write(f"**{result['row_count']} row(s)** · columns: "
             + ", ".join(result.get("columns", [])))
    if shown:
        st.dataframe(
            [dict(zip(result["columns"], row)) for row in result["rows"]],
            hide_index=True, width="stretch",
        )
        if result["row_count"] > shown:
            st.caption(f"First {shown} of {result['row_count']} rows.")


def exam_locked_note():
    st.info(
        "Hints, AI help, the result check and solutions unlock when you "
        "submit the exam – just like in the real exam."
    )


def render_di_solution(question, rating_key=None, key="di"):
    """model answer of a regression question; viewing it counts as help."""
    toggle_key = f"{key}_show_solution_{question['id']}"
    if st.toggle(
        "Show solution",
        key=toggle_key,
        on_change=_solution_toggled,
        args=(question["id"], rating_key, toggle_key),
    ):
        with st.container(border=True):
            for paragraph in question["answer"]["paragraphs"]:
                st.write(paragraph)


def match_note(question_id, reference):
    """What has to match and what may differ."""
    question = question_lookup().get(question_id) or {}
    sql = question.get("subject") == "SQL"
    prompt = question.get("prompt", "")
    if prompt.startswith(("Create a column", "From the extracted suffix, create",
                          "Add ", "Calculate ")) or ", calculate " in prompt:
        return ("Your result is a new column or calculation; the table above "
                "is only a summary to check it. Your layout may look "
                "different, unless stated otherwise in the question – the values "
                "and counts should match.")
    if reference.get("values") and reference.get("row_count") == 1:
        return ("The numbers should match (small rounding differences are "
                "fine). How you get there is up to you, unless stated otherwise "
                "in the question.")
    text = ("The values should match. Unless stated otherwise in the question, "
            "your table may look different: column names, extra columns, "
            "rounding and the order of rows")
    if not sql:
        text += "; a PivotTable may also add totals or show the groups as columns"
    return text + "."


def render_dm_check(question_id, key="dm", rating_key=None, label_suffix=""):
    """expected result of an Excel/SQL question, to check before rating.

    Comparing results is not help; opening the SQL solution is.
    """
    reference = load_reference_answers().get(question_id)
    if not reference:
        return
    # A key per question: the panel starts collapsed for every new question.
    with st.expander(f"Check your result{label_suffix}",
                     key=f"{key}_check_exp_{question_id}"):
        st.caption("**One possible solution.** There is often more than one "
                   "correct way (formulas or a PivotTable, different SQL). "
                   "Compare **before** you rate yourself.")
        if reference.get("kind") == "open":
            st.info(reference.get("note", "Open question – no single result."))
            return
        toggle_key = f"{key}_show_sql_{question_id}"
        if reference.get("solution_sql") and st.toggle(
            "Show one possible SQL solution",
            key=toggle_key,
            on_change=_solution_toggled,
            args=(question_id, rating_key, toggle_key),
            help="Viewing the solution counts as help.",
        ):
            st.code(reference["solution_sql"], language="sql")
        variants = reference.get("variants") or [reference]
        if len(variants) > 1:
            st.write("Both of these results are correct:")
        for variant in variants:
            if variant.get("label"):
                st.write(f"**{variant['label']}**")
            _render_result(variant)
        st.caption(match_note(question_id, reference))
        if reference.get("note"):
            st.caption("" + reference["note"])
