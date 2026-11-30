"""Built-in AI help through the Gemini API.

The API key stays on the server: it is read from Streamlit secrets
(GEMINI_API_KEY) or an environment variable and never sent to the browser.
Without a key the app falls back to "copy the prompt for your own AI".
"""

import os

import requests
import streamlit as st

API = "https://generativelanguage.googleapis.com/v1beta"
# Models in the order they are tried: a fast one first, then others in case
# it is overloaded, out of quota or retired. GEMINI_MODEL goes first if set.
MODELS = (
    "gemini-3.5-flash-lite",
    "gemini-3-flash-preview",
    "gemini-flash-lite-latest",
    "gemini-flash-latest",
)
MAX_CALLS_PER_SESSION = 40
TIMEOUT_SECONDS = 15    # per model

SYSTEM_TUTOR = (
    "You are a patient tutor for university students practising Excel, "
    "SQL (SQLite) and regression interpretation for an accounting data "
    "analytics exam. Answer in English, briefly (at most about 150 words), "
    "with short paragraphs or a few bullet points. Follow the rules in the "
    "student's message exactly."
)


def _secret(name):
    try:
        value = st.secrets.get(name)
    except Exception:  # no secrets.toml at all
        value = None
    return value or os.environ.get(name)


def api_key():
    return _secret("GEMINI_API_KEY")


def available():
    return bool(api_key())


def models_to_try():
    preferred = _secret("GEMINI_MODEL")
    return list(dict.fromkeys(([preferred] if preferred else []) + list(MODELS)))


def _ask_model(model, key, body):
    """(answer, problem) of one model; exactly one is None."""
    try:
        response = requests.post(
            f"{API}/models/{model}:generateContent",
            headers={"x-goog-api-key": key}, json=body,
            timeout=TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        return None, "no connection"
    if response.status_code != 200:
        return None, response.status_code
    try:
        candidate = response.json()["candidates"][0]
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts
                       if not p.get("thought")).strip()
    except (ValueError, KeyError, IndexError):
        text = ""
    return (text, None) if text else (None, "empty")


def ask(prompt):
    """Send one prompt. Returns (answer, error); exactly one is None."""
    key = api_key()
    if not key:
        return None, "AI help is not set up (no GEMINI_API_KEY)."

    calls = st.session_state.get("ai_calls", 0)
    if calls >= MAX_CALLS_PER_SESSION:
        return None, (
            "You have used the AI help many times in this session. Use the "
            "copy-prompt option below, or try again later."
        )
    st.session_state["ai_calls"] = calls + 1

    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM_TUTOR}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 4096},
    }
    problems = []
    for model in models_to_try():
        answer, problem = _ask_model(model, key, body)
        if answer:
            return answer, None
        problems.append(problem)
        if problem in (400, 401, 403):  # wrong key or request: no use retrying
            break

    if 429 in problems:
        return None, (
            "AI help is busy right now – the free limit was reached. Try "
            "again in a minute, or copy the prompt into your own AI below."
        )
    return None, (
        "AI help is unavailable right now "
        f"({problems[-1] if problems else 'no model'}). Try again in a moment, "
        "or copy the prompt into your own AI below."
    )


def render_answer(state_key):
    """Show the stored answer (or error) for this question, if any."""
    stored = st.session_state.get("ai_answers", {}).get(state_key)
    if not stored:
        return
    answer, error = stored
    if error:
        st.warning(error)
    else:
        with st.container(border=True):
            st.markdown(answer)
        st.caption("AI can make mistakes – check its advice against the data.")


def request(state_key):
    """Button callback: remember that this question wants an AI answer.
    The call itself runs in the page (run_pending), so the spinner shows
    where the answer will appear."""
    st.session_state["ai_pending"] = state_key


def run_pending(state_key, prompt):
    """If the student just clicked Ask AI for this question, ask now."""
    if st.session_state.get("ai_pending") != state_key:
        return
    st.session_state.pop("ai_pending", None)
    with st.spinner("Preparing a hint…"):
        result = ask(prompt)
    st.session_state.setdefault("ai_answers", {})[state_key] = result
