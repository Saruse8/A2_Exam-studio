"""Practice exams (Data Manipulation and Data Interpretation) in 3 steps.

1. Exam    – questions and timer only (no ratings, no help); the time on
             each question is measured.
2. Review  – after submitting: a window explains the step, the review
             starts at Question 1; for every question: time spent, the
             expected result / solution, an AI prompt that explains it,
             then "solved / not solved".
3. Report  – after "Submit my results": score, time per question, where
             the time went, which topics to practise – with buttons that
             open the practice section already filtered on that topic.

One ExamFlow object per exam type holds what differs between DM and DI.
"""

import streamlit as st

import ai_help
import nav
from dataset_ui import context_text, render_context

from question_help import load_reference_answers, render_dm_check


def _pc(value):
    """A share as "57 %" (with the space used everywhere in the app)."""
    return f"{value * 100:.0f} %"

SOLVED = "Solved"
NOT_SOLVED = "Not solved"
SLOW_RATIO = 1.5
DI_EXPECTED_SECONDS = 75


def fmt(seconds):
    seconds = max(0, int(round(seconds or 0)))
    return f"{seconds // 60}:{seconds % 60:02d}"


NAV_CSS = """
<style>
div[class*="st-key-PREFIX_exam_nav_"] button {
    min-height: 70px; border-radius: 10px; font-weight: 600; border-width: 2px;
}
div[class*="st-key-PREFIX_exam_nav_green_"] button {
    background-color: rgba(34, 197, 94, 0.17) !important;
    border-color: #22c55e !important;
}
div[class*="st-key-PREFIX_exam_nav_red_"] button {
    background-color: rgba(239, 68, 68, 0.17) !important;
    border-color: #ef4444 !important;
}
div[class*="st-key-PREFIX_exam_nav_gray_"] button {
    background-color: rgba(128, 128, 128, 0.12) !important;
    border-color: rgba(128, 128, 128, 0.45) !important;
}
/* the question you are on: blue, on top of any result colour */
div[class*="st-key-PREFIX_exam_nav_"][class*="_current_"] button {
    background-color: rgba(59, 130, 246, 0.30) !important;
    border-color: #3b82f6 !important;
    border-width: 3px !important;
    box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.35);
}
div[class*="st-key-PREFIX_exam_nav_green_current_"] button {
    background-color: rgba(34, 197, 94, 0.30) !important;
}
div[class*="st-key-PREFIX_exam_nav_red_current_"] button {
    background-color: rgba(239, 68, 68, 0.30) !important;
}
</style>
"""


def _scroll_to(anchor_id):
    import streamlit.components.v1 as components

    components.html(
        """
        <script>
            let attempts = 0;
            const timer = setInterval(() => {
                const target = window.parent.document.getElementById("TARGET");
                if (target) {
                    target.style.scrollMarginTop = "90px";
                    target.scrollIntoView({behavior: "smooth", block: "start"});
                    clearInterval(timer);
                }
                if (++attempts >= 30) { clearInterval(timer); }
            }, 150);
        </script>
        """.replace("TARGET", anchor_id),
        height=0,
    )


class ExamFlow:
    def __init__(self, kind):
        assert kind in ("dm", "di")
        self.kind = kind
        self.prefix = kind
        if kind == "dm":
            self.submitted_key = "dm_exam_submitted"
            self.index_key = "exam_question_index"
            self.limit_seconds = 480
        else:
            self.submitted_key = "di_exam_finished"
            self.index_key = "di_exam_question_index"
            self.limit_seconds = 300

    # ---------------------------------------------------------------
    # State
    # ---------------------------------------------------------------
    def key(self, name):
        return f"{self.prefix}_{name}"

    def phase(self):
        if not st.session_state.get(self.submitted_key, False):
            return "exam"
        if not st.session_state.get(self.key("results_submitted"), False):
            return "review"
        return "report"

    def reset_review_state(self):
        st.session_state[self.key("exam_review")] = {}
        st.session_state[self.key("results_submitted")] = False
        st.session_state.pop(self.key("review_intro"), None)
        for name in list(st.session_state.keys()):
            if str(name).startswith((self.key("review_"), self.key("explain_"))):
                del st.session_state[name]

    def ratings(self):
        return st.session_state.setdefault(self.key("exam_review"), {})

    def start_review(self):
        """Call when the exam is submitted: review starts at Question 1
        and an explanation window opens."""
        st.session_state[self.index_key] = 0
        st.session_state[self.key("review_intro")] = True

    # ---------------------------------------------------------------
    # What differs between DM and DI
    # ---------------------------------------------------------------
    def subject(self, q):
        return q["subject"] if self.kind == "dm" else "Data Interpretation"

    def area(self, q):
        return q["subject"] if self.kind == "dm" else "DI"

    def topics(self, q):
        return q["topics"] if self.kind == "dm" else [q["model_type"]]

    def expected(self, q):
        return (q.get("seconds") or 0) if self.kind == "dm" else DI_EXPECTED_SECONDS

    def label(self, q, n):
        return f"Q{n}\n{q['id']}" if self.kind == "dm" else f"Q{n}"

    # ---------------------------------------------------------------
    # Navigation
    # ---------------------------------------------------------------
    def render_navigation(self, questions, current_phase):
        st.markdown(NAV_CSS.replace("PREFIX", self.prefix), unsafe_allow_html=True)
        index = st.session_state.setdefault(self.index_key, 0)
        index = min(index, len(questions) - 1)
        st.session_state[self.index_key] = index
        ratings = self.ratings()
        columns = st.columns(len(questions), gap="small")
        for i, q in enumerate(questions):
            rating = ratings.get(q["id"]) if current_phase != "exam" else None
            color = {"solved": "green", "not_solved": "red"}.get(rating, "gray")
            current = "current_" if i == index else ""
            with columns[i]:
                if st.button(
                    ("" if i == index else "") + self.label(q, i + 1),
                    key=f"{self.prefix}_exam_nav_{color}_{current}{i}",
                    width="stretch",
                ):
                    st.session_state[self.index_key] = i
                    st.rerun()
        if current_phase == "review":
            st.caption("Blue frame: the question you are on  |  Green: solved  |  "
                       "Red: not solved  |  Grey: not checked yet")
        else:
            st.caption("Blue: the question you are on")

    def render_prev_next(self, count):
        selected = st.session_state[self.index_key]
        previous_col, next_col = st.columns(2)
        with previous_col:
            if st.button("← Previous", disabled=selected == 0,
                         key=self.key("exam_prev")):
                st.session_state[self.index_key] = selected - 1
                st.rerun()
        with next_col:
            if st.button("Next →", disabled=selected == count - 1,
                         key=self.key("exam_next")):
                st.session_state[self.index_key] = selected + 1
                st.rerun()

    def question_anchor(self, question_id):
        """Anchor at the top of the question; scrolls there when the
        question changes (Next, Previous, a question button)."""
        previous = st.session_state.get(self.key("last_shown"))
        st.session_state[self.key("last_shown")] = question_id
        count = st.session_state.get(self.key("scroll_count"), 0)
        changed = previous is not None and previous != question_id
        if changed:
            count += 1
            st.session_state[self.key("scroll_count")] = count
        anchor = f"{self.prefix}-exam-question-{count}"
        st.markdown(f'<div id="{anchor}"></div>', unsafe_allow_html=True)
        if changed:
            _scroll_to(anchor)

    # ---------------------------------------------------------------
    # Window after submitting
    # ---------------------------------------------------------------
    def maybe_show_review_intro(self):
        if self.phase() == "review" and st.session_state.pop(
            self.key("review_intro"), False
        ):
            self._review_intro_dialog()

    def _review_intro_dialog(self):
        solution = (
            "the expected result (and one possible SQL solution)"
            if self.kind == "dm" else "the model solution"
        )

        @st.dialog("Exam submitted – now check your answers", width="large")
        def dialog():
            st.markdown(
                f"""
Your exam is submitted – **now you can check your answers.**

For every question you will see:
- how long you spent on it,
- {solution},
- an AI explanation of the question (*Explain this question with AI*).

**To evaluate the exam and record your progress, mark every question as
Solved or Not solved.** Only then can you submit your results and get
your report: score, time per question and which topics to practise.

Nothing is saved to your progress until you click **Submit my results**.
"""
            )
            if st.button("Start checking with Question 1 →", type="primary",
                         key=self.key("review_intro_ok")):
                st.rerun()

        dialog()

    # ---------------------------------------------------------------
    # AI prompt that explains a question after the exam
    # ---------------------------------------------------------------
    def explain_prompt(self, q, my_answer):
        intro = [
            "I have just finished a practice exam in Data Analytics in "
            "Accounting. Explain this question to me like a tutor:",
            "1. what the task is really asking,",
            "2. the steps to solve it and why,",
            "3. the most common mistake,",
            "4. one similar practice task for me to try (without its solution).",
            "",
        ]
        if self.kind == "dm":
            reference = load_reference_answers().get(q["id"]) or {}
            schemas = load_reference_answers().get("_schemas", {})
            lines = intro + [
                "Tool: SQL (SQLite) – use only SQLite syntax."
                if q.get("subject") == "SQL" else "Tool: Excel",
                f"Task: {q['prompt']}",
                "",
                "Data (table/sheet and columns):",
                schemas.get(q.get("fileId"), "(see the dataset file)"),
            ]
            if context_text(q):
                lines += ["", "Data rules: " + context_text(q)]
            if reference.get("solution_sql"):
                lines += ["", "One correct solution:", reference["solution_sql"]]
            if reference.get("kind") == "result":
                from question_help import _expected_summary
                lines += ["", "One correct result (other layouts are fine if the values agree): " + _expected_summary(reference)]
        else:
            table = "\n".join(
                f"{c.get('parameter', '')} {c.get('term')}: estimate "
                f"{c.get('estimate')}, p-value {c.get('p_value')}"
                for c in q.get("coefficients", [])
            )
            lines = intro + [
                "Topic: interpreting a regression model",
                f"Task: {q['prompt']}",
                f"Regression equation: {q.get('equation', '')}",
                "Coefficients:",
                table,
            ]
            if q.get("inputs"):
                lines.append("Prediction inputs: " + ", ".join(
                    f"{k} = {v}" for k, v in q["inputs"].items()))
            lines += ["", "Model answer:"] + list(q["answer"]["paragraphs"])
        lines += ["", "My answer in the exam:",
                  my_answer.strip() or "(I did not get to an answer.)"]
        return "\n".join(lines)

    def render_explain(self, q, default_answer=""):
        label = ("Explain this question with AI" if ai_help.available()
                 else "Ask your AI to explain this question")
        with st.expander(label, key=self.key(f"explain_exp_{q['id']}")):
            st.caption("The exam is over, so the AI may explain the full solution.")
            answer_key = self.key(f"explain_answer_{q['id']}")
            if answer_key not in st.session_state and default_answer:
                st.session_state[answer_key] = default_answer
            answer = st.text_area("Your answer from the exam (optional)",
                                  key=answer_key, height=90)
            prompt = self.explain_prompt(q, answer)
            if ai_help.available():
                state_key = self.key(f"explain_{q['id']}")
                st.button("Explain with AI", type="primary",
                          key=self.key(f"explain_ask_{q['id']}"),
                          on_click=ai_help.request, args=(state_key,))
                ai_help.run_pending(state_key, prompt)
                ai_help.render_answer(state_key)
                if st.toggle("Prefer your own AI? Show the prompt to copy",
                             key=self.key(f"explain_copy_{q['id']}")):
                    st.code(prompt, language=None, wrap_lines=True)
            else:
                st.code(prompt, language=None, wrap_lines=True)
                st.caption("Copy it with the icon in the top-right corner and "
                           "paste it into ChatGPT, Claude, …")

    # ---------------------------------------------------------------
    # Step 1: exam question (DM; DI keeps its own rendering in app.py)
    # ---------------------------------------------------------------
    def render_dm_exam_question(self, q, number, count):
        st.subheader(f"Question {number} of {count}")
        st.write(q["prompt"])
        render_context(q)
        st.caption(f"Subject: {q['subject']}")
        st.caption("Skills: " + ", ".join(q["topics"]))

    # ---------------------------------------------------------------
    # Step 2: review
    # ---------------------------------------------------------------
    def _set_review(self, question_id, widget_key):
        value = st.session_state.get(widget_key)
        self.ratings()[question_id] = (
            "solved" if value == SOLVED
            else "not_solved" if value == NOT_SOLVED else None
        )

    def render_review_question(self, q, number, count, elapsed_fn,
                               render_question_body=None, my_answer=""):
        seconds = float(elapsed_fn(q["id"]) or 0)
        expected = self.expected(q)
        st.subheader(f"Question {number} of {count}")
        if render_question_body:
            render_question_body(q)
        else:
            st.write(q["prompt"])
            render_context(q)
            st.caption(f"Subject: {q['subject']} · Skills: {', '.join(q['topics'])}")
        slow = expected and seconds > SLOW_RATIO * expected
        st.write(
            f"Time spent: **{fmt(seconds)}** (expected about {fmt(expected)})"
            + (" – slower than expected" if slow else "")
        )
        if my_answer:
            st.write("**Your answer:**")
            st.write(my_answer)

        if self.kind == "dm":
            render_dm_check(q["id"], key=self.key("exam"), label_suffix=f" · Q{number}")
        else:
            with st.expander(f"Solution · Q{number}",
                             key=self.key(f"solution_exp_{q['id']}")):
                for paragraph in q["answer"]["paragraphs"]:
                    st.write(paragraph)
        self.render_explain(q, my_answer)

        st.write("**Did you solve it?**")
        widget_key = self.key(f"review_{q['id']}")
        saved = self.ratings().get(q["id"])
        if widget_key not in st.session_state and saved:
            st.session_state[widget_key] = SOLVED if saved == "solved" else NOT_SOLVED
        st.session_state.setdefault(widget_key, None)
        st.radio(
            "Compare your answer with the solution",
            [SOLVED, NOT_SOLVED],
            key=widget_key,
            horizontal=True,
            on_change=self._set_review,
            args=(q["id"], widget_key),
        )

    def render_submit_results(self, questions, elapsed_fn, save_progress):
        ratings = self.ratings()
        done = sum(ratings.get(q["id"]) in ("solved", "not_solved") for q in questions)
        st.divider()
        st.progress(done / len(questions),
                    text=f"Checked {done} of {len(questions)} questions")
        if st.button(
            "Submit my results",
            type="primary",
            disabled=done < len(questions),
            key=self.key("submit_results"),
            help="Check every question first.",
        ):
            results = st.session_state.setdefault("results", {})
            for q in questions:
                solved = ratings.get(q["id"]) == "solved"
                results[q["id"]] = {
                    "rating": "Solved independently" if solved else "Could not solve",
                    "topics": self.topics(q),
                    "subject": self.subject(q),
                    "seconds": round(float(elapsed_fn(q["id"]) or 0), 2),
                    "source": "exam",
                }
            save_progress()
            st.session_state[self.key("results_submitted")] = True
            st.rerun()

    # ---------------------------------------------------------------
    # Step 3: report
    # ---------------------------------------------------------------
    def go_practise_topic(self, area, topic):
        if self.kind == "dm":
            st.session_state["main_tab"] = nav.MAIN_DM
            st.session_state["dm_tab"] = nav.DM_QUESTIONS
            st.session_state["dm_q_subject"] = area
            st.session_state["dm_q_topic"] = topic
            st.session_state["current_question"] = None
            st.session_state["dm_practice_flash"] = (
                f"Practising **{area} · {topic}** – recommended by your exam report."
            )
        else:
            st.session_state["main_tab"] = nav.MAIN_DI
            st.session_state["di_tab"] = nav.DI_QUESTIONS
            st.session_state["di_model_filter"] = topic
            st.session_state["di_current_question"] = None
            st.session_state["di_practice_flash"] = (
                f"Practising **{topic}** questions – recommended by your exam report."
            )

    @staticmethod
    def go_adaptive_weak_spots():
        st.session_state["main_tab"] = nav.MAIN_PLAN
        st.session_state["plan_tab"] = nav.PLAN_PRACTICE
        st.session_state["adaptive_pending_mode"] = "weak"
        st.session_state["adaptive_pending_custom"] = {}

    @staticmethod
    def go_adaptive_exam_topics(label, topics, files):
        st.session_state["main_tab"] = nav.MAIN_PLAN
        st.session_state["plan_tab"] = nav.PLAN_PRACTICE
        st.session_state["adaptive_pending_custom"] = {
            "label": label, "topics": [list(t) for t in topics],
            # The files of the exam: the student has them open already.
            "files": files,
        }

    def render_report(self, exam_name, questions, elapsed_fn):
        from adaptive_engine import load_adaptive_questions
        from practice_modes import topic_stats

        ratings = self.ratings()
        rows = []
        for i, q in enumerate(questions, 1):
            seconds = float(elapsed_fn(q["id"]) or 0)
            expected = self.expected(q)
            rows.append({
                "q": q, "n": i, "seconds": seconds, "expected": expected,
                "solved": ratings.get(q["id"]) == "solved",
                "ratio": seconds / expected if expected else 0,
            })

        solved = sum(r["solved"] for r in rows)
        total = sum(r["seconds"] for r in rows)
        st.header(f"Exam report · {exam_name}")

        if self.kind == "dm":
            c1, c2, c3, c4 = st.columns(4)
        else:
            c1, c2 = st.columns(2)
        c1.metric("Solved", f"{solved} / {len(rows)}")
        c2.metric(
            "Total time", fmt(total),
            delta=f"{fmt(abs(total - self.limit_seconds))} "
                  + ("over" if total > self.limit_seconds else "under")
                  + f" the {fmt(self.limit_seconds)} limit",
            delta_color="off",
        )
        if self.kind == "dm":
            for column, subject in ((c3, "Excel"), (c4, "SQL")):
                part = [r for r in rows if r["q"]["subject"] == subject]
                column.metric(subject, f"{sum(r['solved'] for r in part)} / {len(part)}")

        st.subheader("Question by question")
        st.dataframe(
            [
                {
                    "#": f"Q{r['n']}",
                    "ID": r["q"]["id"],
                    ("Subject" if self.kind == "dm" else "Type"):
                        r["q"]["subject"] if self.kind == "dm" else r["q"]["model_type"],
                    **({"Skills": ", ".join(r["q"]["topics"])} if self.kind == "dm" else {}),
                    "Time": fmt(r["seconds"]),
                    "Expected": fmt(r["expected"]),
                    "Result": "Solved" if r["solved"] else "Not solved",
                    "Pace": "slow" if r["ratio"] > SLOW_RATIO else "ok",
                }
                for r in rows
            ],
            hide_index=True, width="stretch",
        )

        # ---------------- Where the time went ----------------
        slow = sorted((r for r in rows if r["ratio"] > SLOW_RATIO),
                      key=lambda r: r["ratio"], reverse=True)
        st.subheader("Where your time went")
        if slow:
            for r in slow:
                what = (f"{r['q']['subject']} · {', '.join(r['q']['topics'])}"
                        if self.kind == "dm" else r["q"]["model_type"])
                st.write(
                    f"- **Q{r['n']} · {what}** – {fmt(r['seconds'])} instead of "
                    f"{fmt(r['expected'])} ({r['ratio']:.1f}× the expected time)"
                    + (" – and not solved" if not r["solved"] else "")
                )
            st.caption("Slow but solved = you know it, practise for speed. "
                       "Slow and not solved = the topic itself needs work.")
        else:
            st.write("No question took much longer than expected – good pacing. ")

        # ---------------- What to practise ----------------
        st.subheader("What to practise next")
        stats = topic_stats(load_adaptive_questions(),
                            st.session_state.get("results", {}))
        focus = {}
        for r in rows:
            if r["solved"] and r["ratio"] <= SLOW_RATIO:
                continue
            reason = "not solved" if not r["solved"] else "slow"
            for topic in self.topics(r["q"]):
                key = (self.area(r["q"]), topic)
                if key not in focus or reason == "not solved":
                    focus[key] = reason
        if not focus:
            st.success("Everything solved at a good pace – try another exam, or "
                       "keep your weak spots fresh in Adaptive Practice.")
        ranked = sorted(
            focus.items(),
            key=lambda item: (item[1] != "not solved",
                              stats.get(item[0], {}).get("readiness", 0)),
        )
        for (area, topic), reason in ranked:
            readiness = stats.get((area, topic), {}).get("readiness")
            name = f"{area} · {topic}" if self.kind == "dm" else topic
            text_col, button_col = st.columns([3, 2])
            text_col.write(
                f"**{name}** – {reason} in this exam"
                + (f", overall readiness {_pc(readiness)}" if readiness is not None else "")
            )
            button_col.button(
                f"Practise {topic} →",
                key=self.key(f"report_practise_{area}_{topic}"),
                on_click=self.go_practise_topic, args=(area, topic),
                width="stretch",
            )
        if focus:
            st.write("")
            exam_col, all_col = st.columns(2)
            exam_col.button(
                f"Practise these {len(focus)} topics in Adaptive Practice →",
                key=self.key("report_adaptive_exam"),
                on_click=self.go_adaptive_exam_topics,
                args=(
                    f"topics from exam {exam_name}", list(focus.keys()),
                    {q["subject"]: q["fileId"] for q in questions}
                    if self.kind == "dm" else {},
                ),
                type="primary",
                width="stretch",
                help="Only the topics listed above, in the files of this "
                     "exam, with hints and result checks.",
            )
            all_col.button(
                "Practise all my weak spots →",
                key=self.key("report_adaptive"),
                on_click=self.go_adaptive_weak_spots,
                width="stretch",
                help="Every practised topic with a success rate below 70 % – "
                     "Excel, SQL and Data Interpretation.",
            )


DM_EXAM = ExamFlow("dm")
DI_EXAM = ExamFlow("di")
