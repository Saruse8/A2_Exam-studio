"""The 800 Data Manipulation exams.

The exams are the ones published in the course's Exam Studio
(dm_exams.json), so students practise exactly what they may get in the
oral exam: same exam IDs, questions, order and files.
"""

import json
from pathlib import Path

EXAMS_FILE = Path(__file__).resolve().parent / "dm_exams.json"


def build_exam_catalog(questions):
    lookup = {q["id"]: q for q in questions}
    exams = json.loads(EXAMS_FILE.read_text(encoding="utf-8"))
    return [
        {
            "name": exam["id"],
            "questions": [lookup[qid] for qid in exam["questionIds"]],
            "excel_dataset": exam["excelFileId"],
            "sql_dataset": exam["sqlFileId"],
            "estimated_seconds": exam["seconds"],
        }
        for exam in exams
    ]


def composition(exam):
    """'5 questions · 2 Excel + 3 SQL'"""
    excel = sum(q["subject"] == "Excel" for q in exam["questions"])
    sql = len(exam["questions"]) - excel
    return f"{excel + sql} questions · {excel} Excel + {sql} SQL"


def is_completed(exam, progress):
    """Saved exams count only if they had the same questions: before
    30 Nov 2026 the app generated its own exams under the same IDs."""
    saved = progress.get(exam["name"])
    if not isinstance(saved, dict):
        return False
    return saved.get("question_ids") == [q["id"] for q in exam["questions"]]


def exam_file_counts():
    """{file: in how many of the 800 exams it is used}"""
    counts = {}
    for exam in json.loads(EXAMS_FILE.read_text(encoding="utf-8")):
        for dataset in (exam["excelFileId"], exam["sqlFileId"]):
            counts[dataset] = counts.get(dataset, 0) + 1
    return counts
