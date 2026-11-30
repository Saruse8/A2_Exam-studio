"""Exam readiness scoring.

Readiness is built bottom-up:

1. Every attempted question earns points:
       Solved independently  -> 1.0
       Solved with help      -> 0.4
       Could not solve       -> 0.0
   A question solved independently but much slower than its expected
   time (more than 1.5x) earns only 0.7, because the exam is timed.

2. Topic readiness = sum of points / (attempted questions + K)
   K "virtual unsolved questions" (K = 3) combine accuracy and practice
   volume into one number: 1/1 solved gives 25 %, 5/5 gives 62 %,
   20/20 gives 87 %. A topic that was never practised scores 0 %.
   The virtual questions shrink as more of the topic's pool is practised,
   so practising every question of a topic perfectly gives 100 %.

3. Area readiness (Excel, SQL, DI) = weighted average of its topics,
   weighted by how often each topic appears in the published exams
   (800 DM exams, 30 DI exams), so topics that are often examined (e.g.
   importing a file) matter more than rare ones.

   Older results count less (forgetting): points are multiplied by a
   retention factor that falls from 100 % towards RETENTION_FLOOR; the
   part above the floor halves every HALF_LIFE_DAYS since the last
   attempt (21 days -> 75 %, 42 days -> 63 %, never below 50 %). Every independent solve in a
   row makes the half-life longer, so well-repeated knowledge fades
   more slowly. Repeating a question resets its age.

4. Overall readiness = weighted average of the areas (AREA_WEIGHTS).
   If any area is below WEAK_AREA_LIMIT, the overall score is capped at
   OVERALL_CAP, because an average must not hide an area you would fail.
"""

import math

from collections import defaultdict
from datetime import datetime, timedelta, timezone

RATING_POINTS = {
    "Solved independently": 1.0,
    "Solved with help": 0.4,
    "Could not solve": 0.0,
}

RATING_ALIASES = {
    "Solved with assistance": "Solved with help",
    "Not solved": "Could not solve",
}

K = 3
SLOW_RATIO = 1.5
SLOW_INDEPENDENT_POINTS = 0.7

AREAS = ("Excel", "SQL", "DI")
AREA_LABELS = {
    "Excel": "Excel",
    "SQL": "SQL",
    "DI": "Data Interpretation",
}
AREA_WEIGHTS = {"Excel": 1 / 3, "SQL": 1 / 3, "DI": 1 / 3}

HALF_LIFE_DAYS = 21
RETENTION_FLOOR = 0.5

WEAK_AREA_LIMIT = 0.40
OVERALL_CAP = 0.60


def normalize_rating(rating):
    return RATING_ALIASES.get(rating, rating)


def question_points(rating, seconds=None, expected_seconds=None):
    """Points for one attempted question, or None if it was not rated."""
    rating = normalize_rating(rating)
    if rating not in RATING_POINTS:
        return None

    points = RATING_POINTS[rating]

    if (
        rating == "Solved independently"
        and isinstance(seconds, (int, float))
        and isinstance(expected_seconds, (int, float))
        and expected_seconds > 0
        and seconds > SLOW_RATIO * expected_seconds
    ):
        points = SLOW_INDEPENDENT_POINTS

    return points


def retention(age_days, streak=0):
    """Share of a result that still counts after age_days."""
    if age_days is None or age_days <= 0:
        return 1.0
    half_life = HALF_LIFE_DAYS * max(1, streak)
    fading = 1 - RETENTION_FLOOR
    return RETENTION_FLOOR + fading * 0.5 ** (age_days / half_life)


def _parse_time(value):
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def states_from_results(results):
    """Fallback when no attempt log is available: one attempt per result."""
    states = {}
    for qid, record in results.items():
        if not isinstance(record, dict):
            continue
        rating = normalize_rating(record.get("rating"))
        states[qid] = {
            "rating": rating,
            "at": _parse_time(record.get("saved_at")),
            "seconds": record.get("seconds"),
            "count": 1,
            "streak": 1 if rating == "Solved independently" else 0,
        }
    return states


def readiness_from(points_sum, attempts, pool_size=None, k=K):
    """Points / (attempts + virtual unsolved questions).

    The virtual questions shrink as more of the topic's question pool is
    practised, so practising every question of a topic perfectly gives
    100 % even for rare topics with only one or two questions.
    """
    if pool_size:
        k = k * max(0.0, 1 - attempts / pool_size)
    denominator = attempts + k
    return points_sum / denominator if denominator else 0.0


def calculate_readiness(questions, results=None, times=None,
                        states=None, as_of=None):
    """Compute readiness for overall, areas and topics.

    questions: list of dicts with id, area, topics, expected_seconds
    results:   {question_id: {"rating": ..., "saved_at": ...}}
    times:     {question_id: seconds} (latest solving time), optional
    states:    output of attempt_log.question_states (preferred over
               results, because it knows the full attempt history)
    as_of:     moment the readiness is evaluated at (default: now)
    """
    times = times or {}
    if states is None:
        states = states_from_results(results or {})
    as_of = as_of or datetime.now(timezone.utc)

    pool = defaultdict(int)            # (area, topic) -> questions in pool
    exam_weight = defaultdict(int)     # (area, topic) -> times in the exams
    area_pool = defaultdict(int)       # area -> questions in pool
    points = defaultdict(float)        # (area, topic) -> points after forgetting
    raw_points = defaultdict(float)    # (area, topic) -> points as rated
    attempts = defaultdict(int)        # (area, topic) -> attempted questions
    area_points = defaultdict(float)
    area_attempts = defaultdict(int)

    for q in questions:
        area = q["area"]
        area_pool[area] += 1
        topics = set(q.get("topics") or [])
        for topic in topics:
            pool[(area, topic)] += 1
            exam_weight[(area, topic)] += q.get("exam_count", 1)

        state = states.get(q["id"])
        if not state:
            continue

        seconds = state.get("seconds")
        if not isinstance(seconds, (int, float)):
            seconds = times.get(q["id"])

        p = question_points(
            state.get("rating"),
            seconds,
            q.get("expected_seconds"),
        )
        if p is None:
            continue

        moment = state.get("at")
        age_days = (
            (as_of - moment).total_seconds() / 86400 if moment else None
        )
        kept = p * retention(age_days, state.get("streak", 0))

        area_points[area] += p
        area_attempts[area] += 1
        for topic in topics:
            points[(area, topic)] += kept
            raw_points[(area, topic)] += p
            attempts[(area, topic)] += 1

    areas = {}
    for area in AREAS:
        topic_keys = [key for key in pool if key[0] == area]
        total_weight = sum(exam_weight[key] for key in topic_keys)

        topics = []
        for key in topic_keys:
            n = attempts[key]
            topic_readiness = readiness_from(points[key], n, pool[key])
            weight = exam_weight[key] / total_weight if total_weight else 0
            topics.append({
                "topic": key[1],
                "readiness": topic_readiness,
                "accuracy": raw_points[key] / n if n else None,
                "attempted": n,
                "pool": pool[key],
                "weight": weight,
                # How much the area score would gain if this topic were
                # fully mastered: used to suggest what to practise next.
                "potential_gain": weight * (1 - topic_readiness),
            })

        topics.sort(key=lambda t: (t["readiness"], -t["pool"]))

        area_readiness = sum(t["readiness"] * t["weight"] for t in topics)
        n_area = area_attempts[area]

        areas[area] = {
            "area": area,
            "label": AREA_LABELS[area],
            "readiness": area_readiness,
            "accuracy": area_points[area] / n_area if n_area else None,
            "attempted": n_area,
            "pool": area_pool[area],
            "topics_covered": sum(1 for t in topics if t["attempted"]),
            "topics_total": len(topics),
            "topics": topics,
        }

    weight_sum = sum(AREA_WEIGHTS[a] for a in AREAS)
    raw_overall = sum(
        areas[a]["readiness"] * AREA_WEIGHTS[a] for a in AREAS
    ) / weight_sum

    weak_areas = [
        areas[a]["label"] for a in AREAS
        if areas[a]["readiness"] < WEAK_AREA_LIMIT
    ]
    overall = raw_overall
    capped = False
    if weak_areas and raw_overall > OVERALL_CAP:
        overall = OVERALL_CAP
        capped = True

    total_attempted = sum(areas[a]["attempted"] for a in AREAS)
    total_points = sum(area_points[a] for a in AREAS)

    return {
        "overall": overall,
        "raw_overall": raw_overall,
        "capped": capped,
        "weak_areas": weak_areas,
        "accuracy": total_points / total_attempted if total_attempted else None,
        "attempted": total_attempted,
        "pool": sum(areas[a]["pool"] for a in AREAS),
        "areas": areas,
    }


def readiness_label(score):
    if score >= 0.75:
        return "Exam-ready"
    if score >= 0.50:
        return "Almost there"
    if score >= 0.25:
        return "Building up"
    return "Just starting"


def readiness_timeline(questions, attempts, question_states, times=None,
                       days=None, now=None):
    """Readiness at the end of every day since the first attempt.

    question_states: attempt_log.question_states (passed in to avoid a
    circular import). Returns a list of dicts with date, overall and the
    three areas (in percent).
    """
    now = now or datetime.now(timezone.utc)
    moments = [_parse_time(a.get("at")) for a in attempts]
    moments = [m for m in moments if m is not None]
    if not moments:
        return []

    first_day = min(moments).date()
    if days is not None:
        first_day = max(first_day, now.date() - timedelta(days=days - 1))

    timeline = []
    day = first_day
    while day <= now.date():
        end_of_day = min(
            now,
            datetime(day.year, day.month, day.day, 23, 59, 59,
                     tzinfo=timezone.utc),
        )
        report = calculate_readiness(
            questions,
            times=times,
            states=question_states(attempts, end_of_day),
            as_of=end_of_day,
        )
        row = {"Date": day.isoformat(),
               "Overall": round(report["overall"] * 100, 1)}
        for area in AREAS:
            row[AREA_LABELS[area]] = round(
                report["areas"][area]["readiness"] * 100, 1
            )
        timeline.append(row)
        day += timedelta(days=1)

    return timeline


# ---------------------------------------------------------------------
# How reliable is the estimate? (number of answered questions)
# ---------------------------------------------------------------------

# Below this many answers no percentages are shown at all.
MIN_ANSWERS = 10
# From this many answers the estimate is shown as one number.
PRECISE_ANSWERS = 50


def estimate_quality(answers):
    """"none" (< MIN_ANSWERS), "rough" (with a range) or "precise"."""
    if answers < MIN_ANSWERS:
        return "none"
    if answers < PRECISE_ANSWERS:
        return "rough"
    return "precise"


def readiness_range(value, success_rate, answers):
    """Approximate range of a readiness value from the uncertainty of the
    success rate: about +/- 2 standard errors, sqrt(p(1-p)/n). Readiness
    grows roughly in proportion to the success rate, so the same relative
    error is applied to it."""
    p = min(0.95, max(0.05, success_rate or 0.5))
    margin = 2 * math.sqrt(p * (1 - p) / max(1, answers))
    relative = margin / p
    return max(0.0, value * (1 - relative)), min(1.0, value * (1 + relative))


def format_estimate(value, success_rate, answers):
    """"45 %" when precise, "≈ 45 %" when rough."""
    if estimate_quality(answers) == "rough":
        return f"≈ {value * 100:.0f} %"
    return f"{value * 100:.0f} %"


def range_text(value, success_rate, answers):
    low, high = readiness_range(value, success_rate, answers)
    return f"{low * 100:.0f}–{high * 100:.0f} %"
