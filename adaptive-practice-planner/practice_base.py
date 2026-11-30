"""Small helpers shared by Adaptive Practice and Exam readiness."""

from datetime import datetime

from readiness import AREA_WEIGHTS

# DI questions have no time estimate: a DI exam is 4 questions in 5 min.
DI_EXPECTED_SECONDS = 75
FALLBACK_EXPECTED_SECONDS = 90


def local_now():
    return datetime.now().astimezone()


def expected_seconds(question):
    value = question.get("expected_seconds")
    if isinstance(value, (int, float)) and value > 0:
        return value
    if question.get("area") == "DI":
        return DI_EXPECTED_SECONDS
    return FALLBACK_EXPECTED_SECONDS


def priority_order(questions, states):
    """Unpractised questions, most valuable first.

    Greedy by marginal readiness gain: a topic is worth its share of the
    exam (topic frequency x area weight), and every further question in
    the same topic is worth less (gain ~ K / (n + K)^2).
    """
    from readiness import K

    area_sizes = {}
    topic_sizes = {}
    for q in questions:
        area_sizes[q["area"]] = area_sizes.get(q["area"], 0) + 1
        for topic in q.get("topics") or []:
            key = (q["area"], topic)
            topic_sizes[key] = topic_sizes.get(key, 0) + q.get("exam_count", 1)

    weight = {}
    for (area, topic), size in topic_sizes.items():
        area_topic_total = sum(
            s for (a, _), s in topic_sizes.items() if a == area
        )
        weight[(area, topic)] = (
            AREA_WEIGHTS[area] * size / area_topic_total if area_topic_total else 0
        )

    counts = {}
    for q in questions:
        if q["id"] in states:
            for topic in q.get("topics") or []:
                key = (q["area"], topic)
                counts[key] = counts.get(key, 0) + 1

    pools = {}
    for q in questions:
        if q["id"] in states or not q.get("exam_count", 1):
            continue
        key = (q["area"], (q.get("topics") or ["other"])[0])
        pools.setdefault(key, []).append(q)
    for items in pools.values():
        # Inside a topic, questions that are in more exams come first.
        items.sort(key=lambda q: -q.get("exam_count", 1))

    ordered = []
    while pools:
        def gain(key):
            n = counts.get(key, 0)
            return weight.get(key, 0) * K / (n + K) ** 2

        key = max(pools, key=gain)
        ordered.append(pools[key].pop(0))
        counts[key] = counts.get(key, 0) + 1
        if not pools[key]:
            del pools[key]
    return ordered
