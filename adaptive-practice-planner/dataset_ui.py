"""Data rules and dataset downloads shown with a question."""

import json
from pathlib import Path

import streamlit as st

from exam_datasets import BASE, DATASET_FILES, question_context


@st.cache_data
def _question_lookup():
    questions = json.loads((BASE / "questions.json").read_text(encoding="utf-8"))
    return {q["id"]: q for q in questions}


def context_text(question):
    return question_context(question, _question_lookup())


def render_context(question):
    text = context_text(question)
    if text:
        st.info(text)


@st.cache_data(max_entries=10, show_spinner=False)
def file_bytes(path, modified):
    """File contents, read once and shared (the SQL databases are large)."""
    return Path(path).read_bytes()


def file_size(dataset_id):
    return sum(path.stat().st_size for path in DATASET_FILES.get(dataset_id, [])
               if path.is_file())


def render_downloads(dataset_id, key):
    for i, path in enumerate(DATASET_FILES.get(dataset_id, [])):
        if not path.is_file():
            st.warning(f"Dataset file not found: {path.name}")
            continue
        st.download_button(
            f"Download {path.name}",
            # A function: the file is read only when the student clicks.
            data=lambda p=path: file_bytes(str(p), p.stat().st_mtime),
            file_name=path.name,
            key=f"{key}_file_{dataset_id}_{i}",
            on_click="ignore",
        )
