"""Attempt history and spaced-repetition schedule.

question_progress.json keeps only the latest result per question (the
rest of the app relies on that). Every saved result is therefore also
appended to attempt_log.json, so we know *when* each question was
solved, how often, and how the results developed over time.

How a new attempt is detected: every "Save result" button in the app
creates a fresh result dict without a "saved_at" field. Any record that
has no "saved_at" when progress is saved is therefore a new attempt.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
LOG_NAME = "attempt_log"  # per-student record in storage.py

RATING_ALIASES = {
    "Solved with assistance": "Solved with help",
    "Not solved": "Could not solve",
}

# Spaced repetition: days until a question should be repeated,
# based on the latest result.
REVIEW_DAYS = {
    "Could not solve": 2,
    "Solved with help": 4,
}
# Solved independently: 7 days, then 2.5x longer after every further
# independent solve in a row (7 -> 17.5 -> 44 days ...).
FIRST_INDEPENDENT_DAYS = 7
INDEPENDENT_GROWTH = 2.5


def now_utc():
    return datetime.now(timezone.utc)


def to_iso(moment):
    return moment.astimezone(timezone.utc).isoformat()


def parse_time(value):
    try:
        moment = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def normalize_rating(rating):
    return RATING_ALIASES.get(rating, rating)


def write_json_atomic(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary.replace(path)


def load_attempts():
    import storage

    data = storage.load_json(LOG_NAME, [])
    if not isinstance(data, list):
        return []
    return [a for a in data if isinstance(a, dict) and a.get("id")]


def _save_attempts(attempts):
    import storage

    storage.save_json(LOG_NAME, attempts)


def migrate_results(results):
    """Prepare results loaded from disk.

    Results saved before the attempt log existed get a "saved_at" (the
    progress file's modification time), and each of them is written to
    the log once, so old practice still counts.
    """
    fallback = now_utc()

    for record in results.values():
        if isinstance(record, dict) and not record.get("saved_at"):
            record["saved_at"] = to_iso(fallback)

    attempts = load_attempts()
    logged = {a["id"] for a in attempts}
    missing = [
        {
            "id": qid,
            "rating": normalize_rating(record.get("rating")),
            "at": record["saved_at"],
            "seconds": record.get("seconds"),
            "subject": record.get("subject"),
            "migrated": True,
        }
        for qid, record in results.items()
        if isinstance(record, dict) and qid not in logged
    ]
    if missing:
        try:
            _save_attempts(attempts + missing)
        except OSError:
            pass
    return results


def record_new_attempts(results):
    """Stamp new results and append them to the attempt log.

    Call this right before question_progress.json is written.
    """
    new_attempts = []
    stamp = to_iso(now_utc())

    for qid, record in results.items():
        if not isinstance(record, dict) or record.get("saved_at"):
            continue
        record["saved_at"] = stamp
        new_attempts.append({
            "id": qid,
            "rating": normalize_rating(record.get("rating")),
            "at": stamp,
            "seconds": record.get("seconds"),
            "subject": record.get("subject"),
            "source": record.get("source"),
        })

    if new_attempts:
        _save_attempts(load_attempts() + new_attempts)

    return new_attempts


def question_states(attempts, as_of=None):
    """Latest state of every question, considering attempts up to as_of.

    Returns {id: {"rating", "at", "seconds", "count", "streak"}}, where
    streak = number of "Solved independently" in a row ending with the
    latest attempt.
    """
    states = {}
    timed = []
    for attempt in attempts:
        moment = parse_time(attempt.get("at"))
        if moment is None or (as_of is not None and moment > as_of):
            continue
        timed.append((moment, attempt))
    timed.sort(key=lambda item: item[0])

    for moment, attempt in timed:
        rating = normalize_rating(attempt.get("rating"))
        state = states.setdefault(
            attempt["id"], {"count": 0, "streak": 0}
        )
        state["count"] += 1
        state["streak"] = (
            state["streak"] + 1 if rating == "Solved independently" else 0
        )
        state["rating"] = rating
        state["at"] = moment
        # Only exams are timed: elsewhere the clock also runs while files
        # are opened, so the time says little.
        state["seconds"] = (
            attempt.get("seconds") if attempt.get("source") == "exam" else None)

    return states


def review_interval_days(state):
    rating = state.get("rating")
    if rating == "Solved independently":
        streak = max(1, state.get("streak", 1))
        # Capped at a year: long streaks would otherwise overflow dates.
        return min(365, FIRST_INDEPENDENT_DAYS * INDEPENDENT_GROWTH ** (streak - 1))
    return REVIEW_DAYS.get(rating, REVIEW_DAYS["Could not solve"])


def due_reviews(attempts, as_of=None):
    """Questions whose review date has passed, most overdue first.

    Returns a list of (question_id, days_overdue, state).
    """
    as_of = as_of or now_utc()
    due = []
    for qid, state in question_states(attempts, as_of).items():
        due_at = state["at"] + timedelta(days=review_interval_days(state))
        if due_at <= as_of:
            overdue = (as_of - due_at).total_seconds() / 86400
            due.append((qid, overdue, state))
    due.sort(key=lambda item: item[1], reverse=True)
    return due


def states_from_results_missing(results, states):
    """States for results that have no entry in the attempt log."""
    extra = {}
    for qid, record in results.items():
        if qid in states or not isinstance(record, dict):
            continue
        rating = normalize_rating(record.get("rating"))
        extra[qid] = {
            "rating": rating,
            "at": parse_time(record.get("saved_at")),
            "seconds": (record.get("seconds")
                        if record.get("source") == "exam" else None),
            "count": 1,
            "streak": 1 if rating == "Solved independently" else 0,
        }
    return extra
