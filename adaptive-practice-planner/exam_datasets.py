"""Files and task notes of the datasets (same files as in Exam Studio).

Paths are resolved from this file, so the app works no matter which
folder it is started from (e.g. Streamlit Community Cloud starts it from
the root of the repository).
"""

import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE.parent / "data"
PAYROLL = DATA / "1. Excel part 3/IntegrateCo Assignment"
ETL = DATA / "1. Excel part 2/ETL Assignment/data"
CS50 = DATA / "2. SQL part 1/Assignments/cs50 assignment"

DATASET_FILES = {
    # The text file, not the ready-made workbook: importing it is a task.
    "film": [DATA / "1. Excel Part 1/PWC Excel Assignment/NYC_Film_Permits.txt"],
    "codes": [ETL / "case 3/Analytics_mindset_case_studies_ETL_Case3_Excel.xlsx"],
    "journal": [ETL / "case 4/Analytics_mindset_case_studies_ETL_Case4_Excel.xlsx"],
    "pay15": [PAYROLL / "Analytics_mindset_case_studies_IntegrateCo_2015payroll.csv"],
    "pay16": [PAYROLL / "Analytics_mindset_case_studies_IntegrateCo_2016payroll.csv"],
    "songs": [CS50 / "songs/songs.db"],
    "movies": [CS50 / "movies/movies.db"],
    "chinook": [DATA / "2. SQL part 1/Assignments/pwc assignment/Chinook_Sqlite.sqlite"],
    "pcards": [DATA / "2. SQL part 2/Pcards Assignment/pcards.db"],
}

DATASET_NAMES = {
    "film": "NYC Film Permits",
    "codes": "Employee Codes",
    "journal": "Journal Entries",
    "pay15": "IntegrateCo Payroll 2015",
    "pay16": "IntegrateCo Payroll 2016",
    "songs": "Songs",
    "movies": "Movies",
    "chinook": "Chinook",
    "pcards": "P-Cards",
}

_JOB_CODES = (
    "Job/Project codes normally start with two year digits, optionally "
    "followed by department H or S, then a three-digit job code and "
    "optionally a location suffix. The actual files include suffixes B, SG, "
    "R and SH. Examples: 14005 → 005; 15S002 → 002; 14S001SG → 001; "
    "15H001R → 001. For a code that does not follow this structure, leave "
    "the extracted job-code cell blank."
)
_PLANT_CODES = (
    "After the dash, digits identify the plant; M/Mo means Monthly and W/We "
    "means Weekly. No information before the dash needs to be extracted."
)
_PCARDS = (
    "Unless the question states a year/month condition, use the whole "
    "database. Positive purchases have Amount > 0; refunds have Amount < 0. "
    "Treat FullName as the person identifier. Date text need not be parsed: "
    "use the supplied Year/Month fields for these exercises."
)


def get_exam_files(exam):
    return [
        path
        for dataset_id in (exam["excel_dataset"], exam["sql_dataset"])
        for path in DATASET_FILES[dataset_id]
    ]


def _with_prerequisites(question, lookup, seen=None):
    """The question and everything it builds on."""
    seen = seen if seen is not None else {}
    if question["id"] not in seen:
        seen[question["id"]] = question
        for qid in question.get("prerequisiteIds", []):
            if qid in lookup:
                _with_prerequisites(lookup[qid], lookup, seen)
    return list(seen.values())


def question_context(question, lookup):
    """Data rules a student needs for this question, or None. Shown for
    the same questions as in Exam Studio."""
    dataset = question.get("fileId")
    if "import" in question.get("topics", []):
        return None
    if dataset == "pcards":
        return _PCARDS
    chain = _with_prerequisites(question, lookup)
    if dataset in ("pay15", "pay16") and any(
        "text_extraction" in q.get("topics", [])
        and re.search("job code", q["prompt"], re.I) for q in chain
    ):
        return _JOB_CODES
    if dataset == "codes" and any(
        re.search("plant|EmployeeCode|monthly|weekly|pay.frequency",
                  q["prompt"], re.I) for q in chain
    ):
        return _PLANT_CODES
    return None
