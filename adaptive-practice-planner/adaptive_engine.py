import json
from collections import Counter
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def exam_counts():
    """How many of the 800 DM exams contain each question."""
    path = Path(__file__).resolve().parent / "dm_exams.json"
    exams = json.loads(path.read_text(encoding="utf-8"))
    return Counter(qid for exam in exams for qid in exam["questionIds"])


def load_adaptive_questions():
    """Load DM and DI questions into a common structure."""
    folder = Path(__file__).resolve().parent

    with (folder / "questions.json").open(encoding="utf-8") as f:
        dm_data = json.load(f)

    with (folder / "regression_complete.json").open(encoding="utf-8") as f:
        di_data = json.load(f)

    counts = exam_counts()
    questions = []

    # Data Manipulation: Excel and SQL
    for q in dm_data:
        questions.append({
            "id": q["id"],
            "area": q["subject"],
            "topics": q.get("topics", []),
            "expected_seconds": q.get("seconds"),
            "group_id": q["id"],
            "source": "DM",
            "file": q.get("fileId"),
            "prerequisites": list(q.get("prerequisiteIds") or []),
            "exam_count": counts.get(q["id"], 0),
        })

    # Data Interpretation: individual regression subquestions
    for regression in di_data:
        for q in regression.get("questions", []):
            questions.append({
                "id": q["id"],
                "area": "DI",
                "topics": [q["model_type"]],
                "expected_seconds": None,
                "group_id": regression["id"],
                "source": "DI",
                "file": "DI",
                "prerequisites": [],
                "exam_count": 1,  # every question is in one of the 30 exams
            })

    return questions
