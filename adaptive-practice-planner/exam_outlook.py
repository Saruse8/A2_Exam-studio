"""What your results mean for the real exam.

The exams are published (800 DM and 30 DI exams), so instead of an
abstract score the app can say how many questions of a typical exam you
would probably solve on your own, and which questions matter most.

Chance of solving one question:
- practised: depends on the last result; with time it fades towards your
  usual success in its topics (same forgetting as readiness),
- not practised: your success rate in its topics. With few answers this
  starts from your success in the area, and before that from PRIOR_RATE.
- a question that builds on another one is never more likely to be
  solved than that one.
Time pressure is included only through slow solves (they count less).
"""

import json
from functools import lru_cache
from pathlib import Path

from readiness import question_points, retention
from recommender import (
    PRIOR_ANSWERS, PRIOR_RATE, REPEAT_RATE, REPEAT_RATE_MISSED,
)

BASE = Path(__file__).resolve().parent
DM_QUESTIONS = 5     # a typical DM exam (541 of 800)
DI_QUESTIONS = 4


@lru_cache(maxsize=1)
def published_exams():
    dm = json.loads((BASE / "dm_exams.json").read_text(encoding="utf-8"))
    di = json.loads((BASE / "regression_complete.json").read_text(encoding="utf-8"))
    return (
        [exam["questionIds"] for exam in dm],
        [[q["id"] for q in exam["questions"]] for exam in di],
    )


def solve_chances(questions, report, states, as_of, times=None):
    """{question id: chance to solve it on your own}"""
    times = times or {}
    topic_rate = {}
    for area, data in report["areas"].items():
        n = data["attempted"]
        prior = ((data["accuracy"] or 0) * n + PRIOR_RATE * PRIOR_ANSWERS) / (
            n + PRIOR_ANSWERS)
        for t in data["topics"]:
            m = t["attempted"]
            topic_rate[(area, t["topic"])] = (
                (t["accuracy"] or 0) * m + prior * PRIOR_ANSWERS
            ) / (m + PRIOR_ANSWERS)

    chances = {}
    for q in questions:
        rates = [topic_rate[(q["area"], t)] for t in q["topics"]
                 if (q["area"], t) in topic_rate]
        usual = sum(rates) / len(rates) if rates else PRIOR_RATE
        state = states.get(q["id"])
        if not state or state.get("rating") is None:
            chances[q["id"]] = usual
            continue
        seconds = state.get("seconds")
        if not isinstance(seconds, (int, float)):
            seconds = times.get(q["id"])
        seen = REPEAT_RATE.get(state["rating"], REPEAT_RATE_MISSED)
        if state["rating"] == "Solved independently":
            seen *= question_points(state["rating"], seconds,
                                    q.get("expected_seconds"))
        age = ((as_of - state["at"]).total_seconds() / 86400
               if state.get("at") else None)
        keep = retention(age, state.get("streak", 0))
        chances[q["id"]] = keep * seen + (1 - keep) * usual

    lookup = {q["id"]: q for q in questions}

    def limited(qid, depth=0):
        value = chances[qid]
        for before in lookup[qid].get("prerequisites") or []:
            if before in chances and depth < 10:
                value = min(value, limited(before, depth + 1))
        return value

    return {qid: limited(qid) for qid in chances}


def exam_outlook(questions, report, states, as_of, times=None):
    chances = solve_chances(questions, report, states, as_of, times)
    dm_exams, di_exams = published_exams()

    def shares(exams):
        return [sum(chances[qid] for qid in exam) / len(exam) for exam in exams]

    dm, di = shares(dm_exams), shares(di_exams)
    slots = sum(len(exam) for exam in dm_exams)
    solved = {
        qid for qid, s in states.items()
        if s.get("rating") == "Solved independently"
    }
    wins = sorted(
        (q for q in questions
         if q["area"] != "DI" and q["exam_count"] and q["id"] not in solved),
        key=lambda q: q["exam_count"] * (1 - chances[q["id"]]), reverse=True,
    )
    return {
        "dm": sum(dm) / len(dm),
        "di": sum(di) / len(di),
        "dm_exams": len(dm_exams),
        "dm_hard": min(dm), "dm_easy": max(dm),
        # Fact, no estimate: how much of all exams you solved already.
        "dm_solved_share": sum(
            qid in solved for exam in dm_exams for qid in exam) / slots,
        "di_solved_share": sum(
            qid in solved for exam in di_exams for qid in exam
        ) / sum(len(e) for e in di_exams),
        "wins": wins[:3],
    }
