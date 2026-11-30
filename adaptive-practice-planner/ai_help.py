"""Built-in AI help through the Gemini API.

The API key stays on the server: it is read from Streamlit secrets
(GEMINI_API_KEY) or an environment variable and never sent to the browser.
Without a key the app falls back to "copy the prompt for your own AI".
"""

import os
import re

import requests
import streamlit as st

API = "https://generativelanguage.googleapis.com/v1beta"
# Preferred model; if Google retires it, the app picks the newest Flash
# model the key can use (see _pick_model).
DEFAULT_MODEL = "gemini-3.5-flash"
MAX_CALLS_PER_SESSION = 40
TIMEOUT_SECONDS = 60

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


def _version(name):
    """Sort key: numbers in the model name, e.g. gemini-3.5-flash -> (3, 5)."""
    return tuple(int(n) for n in re.findall(r"\d+", name))


@st.cache_data(ttl=3600, show_spinner=False)
def _pick_model(key_fingerprint, preferred):
    """The preferred model if the key can use it, else the newest Flash."""
    del key_fingerprint  # only part of the cache key
    try:
        response = requests.get(
            f"{API}/models", headers={"x-goog-api-key": api_key()},
            params={"pageSize": 200}, timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        models = response.json().get("models", [])
    except Exception:
        return preferred
    names = [
        m["name"].removeprefix("models/") for m in models
        if "generateContent" in m.get("supportedGenerationMethods", [])
    ]
    if preferred in names:
        return preferred
    skip = ("lite", "image", "tts", "audio", "live", "embedding", "vision")
    flash = [n for n in names
             if "flash" in n and not any(word in n for word in skip)]
    stable = [n for n in flash if "preview" not in n and "exp" not in n]
    candidates = stable or flash
    if not candidates:
        return preferred
    return max(candidates, key=_version)


def model_name():
    preferred = _secret("GEMINI_MODEL") or DEFAULT_MODEL
    key = api_key() or ""
    return _pick_model(key[-6:], preferred)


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
    try:
        response = requests.post(
            f"{API}/models/{model_name()}:generateContent",
            headers={"x-goog-api-key": key},
            json=body,
            timeout=TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        return None, "AI help is unavailable right now (no connection). Try again in a moment."

    if response.status_code == 429:
        return None, (
            "AI help is busy right now – the free limit was reached. Try "
            "again in a minute, or copy the prompt into your own AI below."
        )
    if response.status_code == 404:
        _pick_model.clear()  # the model was retired; pick again next time
        return None, "AI help is being updated. Please try again."
    if response.status_code != 200:
        return None, f"AI help is unavailable right now (error {response.status_code})."

    try:
        data = response.json()
        candidate = data["candidates"][0]
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts
                       if not p.get("thought")).strip()
    except (ValueError, KeyError, IndexError):
        text = ""
    if not text:
        return None, "The AI did not return an answer. Please try again."
    return text, None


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
