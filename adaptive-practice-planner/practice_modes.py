"""Focused practice modes for Adaptive Practice.

- Weak spots: topics you have practised but solve poorly
  (success rate below WEAK_SUCCESS_RATE).
"""

from attempt_log import load_attempts, question_states, states_from_results_missing
from readiness import AREA_WEIGHTS, calculate_readiness

WEAK_SUCCESS_RATE = 0.7


def current_states(results):
    states = question_states(load_attempts())
    states.update(states_from_results_missing(results, states))
    return states


def stats_from_report(report):
    """{(area, topic): readiness, accuracy, attempted, weight} of a report."""
    stats = {}
    for area, data in report["areas"].items():
        for topic in data["topics"]:
            stats[(area, topic["topic"])] = {
                "readiness": topic["readiness"],
                "accuracy": topic["accuracy"],
                "attempted": topic["attempted"],
                "weight": topic["weight"] * AREA_WEIGHTS[area],
                "area_readiness": data["readiness"],
            }
    return stats


def topic_stats(questions, results):
    return stats_from_report(
        calculate_readiness(questions, states=current_states(results)))


def weak_topics(stats):
    return {
        key for key, s in stats.items()
        if s["attempted"] > 0
        and s["accuracy"] is not None
        and s["accuracy"] < WEAK_SUCCESS_RATE
    }


def question_keys(question):
    return [(question["area"], topic) for topic in question.get("topics", [])]


def in_topics(question, topics):
    return any(key in topics for key in question_keys(question))
