"""Which question comes next in Adaptive Practice.

Three ideas:

1. Exam value. A question is worth its share of the 800 published exams
   (and 30 regression exams) times the chance that the student would not
   solve it yet, plus what it teaches for other questions of its topics.
2. Two files. The student works with one Excel and one SQL file, like in
   the exam, and downloads them once. Questions come in blocks of
   BLOCK_SIZE from one of them or from Data Interpretation.
3. Prerequisites. A question that builds on another one is offered only
   after that one was solved; until then the prerequisite is offered (a
   missed one again when the file has nothing else to offer).

Spaced repetition: questions due for review are part of the blocks.
"""

import random

from readiness import AREA_WEIGHTS

BLOCK_SIZE = 3
MAX_BLOCKS_WITHOUT_AREA = 3    # every area comes at least every 4th block
REVIEW_BACKLOG = 5             # with more due reviews, 2 per block
TOP_CHOICES = 2                # a little variety between equal choices

PRIOR_RATE, PRIOR_ANSWERS = 0.45, 3   # success rate assumed before answers
REPEAT_RATE = {"Solved independently": 0.9, "Solved with help": 0.6}
REPEAT_RATE_MISSED = 0.3
TRANSFER = 0.05                # how much one answer teaches for its topic
VARIETY = 0.4                  # same main topic twice in a block
CHAIN_BONUS = 1.5              # continue with what was just prepared


def area_totals(questions):
    totals = {}
    for q in questions:
        totals[q["area"]] = totals.get(q["area"], 0) + q.get("exam_count", 1)
    return totals


def question_share(question, totals):
    """Share of the whole exam this question stands for."""
    total = totals.get(question["area"]) or 1
    return (AREA_WEIGHTS.get(question["area"], 0)
            * question.get("exam_count", 1) / total)


def topic_rate(stats, key):
    s = stats.get(key) or {}
    n = s.get("attempted") or 0
    accuracy = s.get("accuracy") or 0.0
    return (accuracy * n + PRIOR_RATE * PRIOR_ANSWERS) / (n + PRIOR_ANSWERS)


def exam_value(question, stats, totals, progress):
    """Expected exam points gained by practising this question now."""
    keys = [(question["area"], t) for t in question.get("topics", [])]
    if not keys:
        return 0.0
    rate = sum(topic_rate(stats, k) for k in keys) / len(keys)
    record = progress.get(question["id"])
    if isinstance(record, dict):
        seen = REPEAT_RATE.get(record.get("rating"), REPEAT_RATE_MISSED)
        rate = (rate + seen) / 2
    own = question_share(question, totals) * (1 - rate)
    transfer = sum(
        (stats.get(k) or {}).get("weight", 0) * (1 - topic_rate(stats, k))
        / (((stats.get(k) or {}).get("attempted") or 0) + PRIOR_ANSWERS)
        for k in keys
    ) / len(keys)
    return own + TRANSFER * transfer


def _solved(progress, question_id):
    record = progress.get(question_id)
    return isinstance(record, dict) and record.get("rating") not in (
        None, "Could not solve", "Not solved"
    )


def ready_question(question, lookup, progress, depth=0):
    """The question itself, or the first prerequisite still to solve.
    None when that prerequisite was already tried and is not solved."""
    if depth > 10:
        return None
    for qid in question.get("prerequisites") or []:
        if qid in lookup and not _solved(progress, qid):
            if qid in progress:
                return None
            return ready_question(lookup[qid], lookup, progress, depth + 1)
    return question


def split_blocks(history, lookup):
    """[(file, area, [ids])] – consecutive questions with the same file."""
    blocks = []
    for entry in history:
        q = lookup.get(entry["id"])
        if q is None:
            continue
        if blocks and blocks[-1][0] == q["file"] and len(blocks[-1][2]) < BLOCK_SIZE:
            blocks[-1][2].append(q["id"])
        else:
            blocks.append((q["file"], q["area"], [q["id"]]))
    return blocks


def _choose(scored, rng):
    scored = sorted(scored, key=lambda item: item[0], reverse=True)
    best = scored[0][0]
    close = [q for value, q in scored[:TOP_CHOICES] if value >= 0.9 * best]
    return rng.choice(close)


def recommend(candidates, all_questions, progress, history, stats, due_ids,
              skipped=(), weak_first=False, rng=None):
    """Next question, or None.

    candidates: questions allowed by the filters (without skipped ones)
    due_ids:    questions due for review, most overdue first
    weak_first: False – exam frequency decides; a due review competes with
                new questions by its value for the exam.
                True – the weakest topics first, reviews mixed in.
    """
    rng = rng or random
    lookup = {q["id"]: q for q in all_questions}
    totals = area_totals(all_questions)
    blocks = split_blocks(history, lookup)
    last_id = history[-1]["id"] if history else None
    recent_ids = {entry["id"] for entry in history[-BLOCK_SIZE:]}
    last_group = history[-1].get("group_id") if history else None
    block = blocks[-1] if blocks else None
    block_open = block is not None and len(block[2]) < BLOCK_SIZE
    just_done = set(block[2]) if block else set()
    block_topics = [lookup[qid]["topics"][:1] for qid in just_done]
    due_rank = {qid: i for i, qid in enumerate(due_ids)}

    new, reviews, blocked = {}, {}, {}
    for q in candidates:
        if q["id"] == last_id:
            continue
        if q["area"] == "DI" and q["group_id"] == last_group:
            continue
        if q["id"] in due_rank and q.get("exam_count", 1):
            # A missed question whose prerequisite is open comes later.
            if ready_question(q, lookup, progress) is q:
                reviews[q["id"]] = q
            continue
        if q["id"] in progress or not q.get("exam_count", 1):
            continue
        ready = ready_question(q, lookup, progress)
        if ready is None:
            # Waits for a missed prerequisite: that one may come again.
            for qid in q.get("prerequisites") or []:
                if (qid in progress and qid in lookup and qid not in skipped
                        and qid not in recent_ids and qid not in due_rank
                        and not _solved(progress, qid)):
                    blocked[qid] = lookup[qid]
            continue
        if ready["id"] in skipped or ready["id"] == last_id:
            continue
        new[ready["id"]] = ready

    for file in {q["file"] for q in blocked.values()}:
        if not any(q["file"] == file for q in [*new.values(), *reviews.values()]):
            new.update({qid: q for qid, q in blocked.items() if q["file"] == file})

    if not weak_first:
        new.update(reviews)
        reviews = {}

    def value(q):
        v = exam_value(q, stats, totals, progress)
        if weak_first:
            rates = [topic_rate(stats, (q["area"], t)) for t in q["topics"]]
            v *= (1 - min(rates)) ** 2 if rates else 1
        if just_done & set(q.get("prerequisites") or []):
            v *= CHAIN_BONUS
        elif (block_open and q["file"] == block[0]
              and q["topics"][:1] in block_topics):
            v *= VARIETY
        return v

    if not new and not reviews:
        # Everything allowed was practised: the most useful repetition.
        again = [q for q in candidates
                 if q["id"] in progress and q["id"] != last_id
                 and q.get("exam_count", 1)]
        return _choose([(value(q), q) for q in again], rng) if again else None

    reviews_wanted = 2 if len(reviews) >= REVIEW_BACKLOG else 1

    def pick_from(file):
        in_new = [q for q in new.values() if q["file"] == file]
        in_due = sorted((q for q in reviews.values() if q["file"] == file),
                        key=lambda q: due_rank[q["id"]])
        done = set(block[2]) if block_open and block[0] == file else set()
        reviewed = sum(1 for e in history[-len(done):] if e.get("review")) if done else 0
        if in_due and (not in_new or reviewed < reviews_wanted):
            return in_due[0]
        if in_new:
            return _choose([(value(q), q) for q in in_new], rng)
        return None

    if block_open:
        choice = pick_from(block[0])
        if choice is not None:
            return choice

    # ---- A new block: first the area, then the file ----
    files = {}
    for q in new.values():
        files.setdefault((q["area"], q["file"]), []).append(value(q))
    for q in reviews.values():
        # A due review is worth at least as much as a typical question.
        files.setdefault((q["area"], q["file"]), []).append(
            max(value(q), question_share(q, totals) + TRANSFER * 0.01))

    areas = {area for area, _ in files}
    recent = [b[1] for b in blocks]
    if len(areas) > 1 and recent:
        areas.discard(recent[-1])
    overdue = [a for a in areas
               if len(recent) >= MAX_BLOCKS_WITHOUT_AREA
               and a not in recent[-MAX_BLOCKS_WITHOUT_AREA:]]

    def area_score(area):
        readiness = next((s["area_readiness"] for (a, _), s in stats.items()
                          if a == area), 0.0)
        score = AREA_WEIGHTS.get(area, 0) * (1 - readiness) + 1e-6
        return score * (0.7 if area in recent[-2:] else 1.0)

    area = max(overdue or areas, key=area_score)
    options = {f: sum(sorted(v, reverse=True)[:BLOCK_SIZE])
               for (a, f), v in files.items() if a == area}
    if len(options) > 1:
        # Not the file this area used last time.
        last_file = next((b[0] for b in reversed(blocks) if b[1] == area), None)
        options.pop(last_file, None)
    file = max(options, key=options.get)
    return pick_from(file)


def files_by_value(questions, stats, progress, area, top=10):
    """Files of an area, the one with the most exam points to gain first.

    Returns a list of dicts: file, value, solved, total, new (= never
    practised)."""
    totals = area_totals(questions)
    files = {}
    for q in questions:
        if q["area"] != area or not q.get("exam_count", 1):
            continue
        entry = files.setdefault(q["file"], {
            "file": q["file"], "values": [], "solved": 0, "total": 0,
            "new": 0})
        entry["total"] += 1
        entry["new"] += q["id"] not in progress
        record = progress.get(q["id"])
        if (isinstance(record, dict)
                and record.get("rating") == "Solved independently"):
            entry["solved"] += 1
        else:
            entry["values"].append(exam_value(q, stats, totals, progress))
    for entry in files.values():
        entry["value"] = sum(sorted(entry.pop("values"), reverse=True)[:top])
    return sorted(files.values(), key=lambda e: e["value"], reverse=True)
