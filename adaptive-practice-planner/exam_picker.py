"""Smart "Choose one for me" for DM and DI exams.

An exam is chosen in two steps:

1. Fewest questions you have already recorded a result for (ideally
   none), so every exam brings new questions.
2. Among those, the exams that target your weakest topics most, using
   the same topic readiness as the Exam Readiness tab. Weakness of a
   question = 1 - readiness of its topics; exam weakness = average over
   its questions.

To keep some variety, one of the TOP_CANDIDATES best exams is drawn at
random.
"""

import random

from adaptive_engine import load_adaptive_questions
from attempt_log import load_attempts, question_states, states_from_results_missing
from readiness import calculate_readiness

TOP_CANDIDATES = 5


def topic_readiness_map(results):
    """{(area, topic): readiness 0..1} from all recorded practice."""
    questions = load_adaptive_questions()
    states = question_states(load_attempts())
    states.update(states_from_results_missing(results, states))
    report = calculate_readiness(questions, states=states)

    readiness = {}
    for area, data in report["areas"].items():
        for topic in data["topics"]:
            readiness[(area, topic["topic"])] = topic["readiness"]
    return readiness


def dm_question_keys(question):
    area = question.get("subject")
    return [(area, topic) for topic in question.get("topics", [])]


def di_question_keys(question):
    return [("DI", question.get("model_type"))]


def describe(exam_questions, keys_of, readiness, results):
    """Weakness, already-recorded count and weakest topics of an exam."""
    weaknesses = []
    topic_scores = {}
    recorded = 0

    for question in exam_questions:
        if question.get("id") in results:
            recorded += 1
        keys = [k for k in keys_of(question) if k[1]]
        if not keys:
            continue
        values = [readiness.get(k, 0.0) for k in keys]
        weaknesses.append(1 - sum(values) / len(values))
        for key, value in zip(keys, values):
            topic_scores[key] = value

    weakest = sorted(topic_scores.items(), key=lambda item: item[1])[:3]
    return {
        "weakness": sum(weaknesses) / len(weaknesses) if weaknesses else 0.0,
        "recorded": recorded,
        "total": len(exam_questions),
        "weakest_topics": weakest,
    }


def pick_exam(exams, questions_of, keys_of, results, rng=None):
    """Return (exam, info) or (None, None) if exams is empty."""
    if not exams:
        return None, None

    rng = rng or random
    readiness = topic_readiness_map(results)

    scored = [
        (exam, describe(questions_of(exam), keys_of, readiness, results))
        for exam in exams
    ]

    fewest = min(info["recorded"] for _, info in scored)
    candidates = [item for item in scored if item[1]["recorded"] == fewest]
    # Shuffle first: the sort is stable, so exams that are equally good
    # (e.g. for a new student every exam) come in random order instead
    # of always E001, E002, …
    rng.shuffle(candidates)
    candidates.sort(key=lambda item: item[1]["weakness"], reverse=True)

    exam, info = rng.choice(candidates[:TOP_CANDIDATES])
    info = dict(info, new_student=not results)
    return exam, info


def pick_reason(info):
    """Short explanation shown after an exam was picked."""
    labels = {"Excel": "Excel", "SQL": "SQL", "DI": "DI"}
    topics = ", ".join(
        f"{labels.get(area, area)} · {topic} ({value * 100:.0f} %)"
        for (area, topic), value in info["weakest_topics"]
    )
    new = info["total"] - info["recorded"]
    if info.get("new_student"):
        return ("Picked for you at random – you have not practised yet, so "
                "every exam is new. From your results the next picks will "
                "focus on your weaker topics.")
    if all(value == 0 for _, value in info["weakest_topics"]):
        return (
            f"Picked for you: {new} of {info['total']} questions are new to "
            f"you. It covers topics you have not practised yet: "
            + ", ".join(f"{labels.get(a, a)} · {t}"
                        for (a, t), _ in info["weakest_topics"]) + "."
        )
    return (
        f"Picked for you: {new} of {info['total']} questions are new to you. "
        f"It focuses on your weaker topics: {topics}."
    )
