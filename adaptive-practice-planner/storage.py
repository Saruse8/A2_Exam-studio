"""Per-student storage.

Every student's data (results, attempt log, adaptive practice,
exam progress, exam timings) is stored separately under their user id.

Two backends, chosen automatically:

- Supabase – when SUPABASE_URL and SUPABASE_KEY are set in Streamlit
  secrets (.streamlit/secrets.toml or the Streamlit Cloud settings).
  Data survives restarts and works from any device. Needed online,
  because the disk of Streamlit Community Cloud is wiped on restart.
- Local files – otherwise: user_data/<user_id>/<name>.json next to the app.
  Good for running the app on your own computer.

Data is read once per browser session and kept in memory; every save is
written through to the backend.
"""

import hashlib
import json
import re
import secrets as token
from datetime import datetime, timezone
from pathlib import Path

import requests
import streamlit as st

BASE = Path(__file__).resolve().parent
LOCAL_DIR = BASE / "user_data"
USERS_RECORD = "_account"          # per-user record holding the PIN hash
CACHE_KEY = "_storage_cache"
USER_KEY = "user_id"
GUEST_ID = "_guest"
GUEST_DATA_KEY = "_guest_data"
TIMEOUT = 10


# ---------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------

def _secret(name):
    try:
        return st.secrets.get(name)
    except Exception:  # no secrets file at all
        return None


def backend_name():
    return "supabase" if _secret("SUPABASE_URL") and _secret("SUPABASE_KEY") else "local"


class LocalBackend:
    def _path(self, user_id, name):
        return LOCAL_DIR / user_id / f"{name}.json"

    def get(self, user_id, name):
        path = self._path(user_id, name)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def put(self, user_id, name, data):
        path = self._path(user_id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                             encoding="utf-8")
        temporary.replace(path)


class StorageError(requests.RequestException):
    """Saved data cannot be read or written; the text is safe to show."""


def _check(response):
    """Raise a StorageError that says what to check (never the key)."""
    if response.ok:
        return
    hints = {
        401: "the SUPABASE_KEY is not valid for this project",
        403: "the SUPABASE_KEY must be the secret (service_role) key, and the "
             "table needs the grant from supabase_setup.sql",
        404: "the table user_data or the SUPABASE_URL was not found",
    }
    hint = hints.get(response.status_code, "unexpected answer")
    try:
        code = response.json().get("code") or ""
    except ValueError:
        code = ""
    raise StorageError(
        f"Supabase error {response.status_code} {code}".strip() + f": {hint}."
    )


class SupabaseBackend:
    """Table user_data(user_id text, name text, data jsonb, updated_at
    timestamptz, primary key (user_id, name)) via the REST API.

    Use the service_role key: it stays on the server (Streamlit runs the
    code server-side) and is never sent to the browser.
    """

    def __init__(self, url, key):
        base = url.strip().rstrip("/").removesuffix("/rest/v1")
        key = key.strip()
        self.url = base + "/rest/v1/user_data"
        self.headers = {"apikey": key, "Content-Type": "application/json"}
        # New keys (sb_secret_…) are not tokens; only the old JWT keys
        # also go into the Authorization header.
        if not key.startswith("sb_"):
            self.headers["Authorization"] = f"Bearer {key}"

    def get(self, user_id, name):
        response = requests.get(
            self.url,
            headers=self.headers,
            params={"user_id": f"eq.{user_id}", "name": f"eq.{name}",
                    "select": "data"},
            timeout=TIMEOUT,
        )
        _check(response)
        rows = response.json()
        return rows[0]["data"] if rows else None

    def put(self, user_id, name, data):
        response = requests.post(
            self.url,
            headers={**self.headers,
                     "Prefer": "resolution=merge-duplicates,return=minimal"},
            params={"on_conflict": "user_id,name"},
            data=json.dumps([{
                "user_id": user_id,
                "name": name,
                "data": data,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }]),
            timeout=TIMEOUT,
        )
        _check(response)


class GuestBackend:
    """Data of a student without an account: kept in this browser session
    only, lost when the page is closed."""

    def _store(self):
        return st.session_state.setdefault(GUEST_DATA_KEY, {})

    def get(self, user_id, name):
        return self._store().get(name)

    def put(self, user_id, name, data):
        self._store()[name] = json.loads(json.dumps(data))


def _backend():
    if backend_name() == "supabase":
        return SupabaseBackend(_secret("SUPABASE_URL"), _secret("SUPABASE_KEY"))
    return LocalBackend()


# ---------------------------------------------------------------------
# Data of the logged-in student
# ---------------------------------------------------------------------

def current_user():
    return st.session_state.get(USER_KEY)


def is_guest():
    return current_user() == GUEST_ID


def _data_backend():
    return GuestBackend() if is_guest() else _backend()


def _cache():
    return st.session_state.setdefault(CACHE_KEY, {})


def load_json(name, default=None):
    """Data of the logged-in student, or `default` if there is none."""
    user_id = current_user()
    if user_id is None:
        return default
    cache = _cache()
    if name not in cache:
        try:
            cache[name] = _data_backend().get(user_id, name)
        except requests.RequestException as error:
            st.error(f"Could not load your data ({name}): {error}")
            return default
    value = cache[name]
    return default if value is None else json.loads(json.dumps(value))


def save_json(name, data):
    """Save data of the logged-in student (raises OSError on failure)."""
    user_id = current_user()
    if user_id is None:
        raise OSError("Not logged in.")
    try:
        _data_backend().put(user_id, name, data)
    except requests.RequestException as error:
        raise OSError(f"Could not save your data ({name}): {error}") from error
    _cache()[name] = json.loads(json.dumps(data))


# ---------------------------------------------------------------------
# Accounts: name + PIN
# ---------------------------------------------------------------------

def normalize_user_id(name):
    return re.sub(r"[^a-z0-9_-]", "", name.strip().lower().replace(" ", "_"))


def _hash_pin(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 200_000).hex()


def account_exists(user_id):
    return _backend().get(user_id, USERS_RECORD) is not None


def create_account(display_name, pin):
    user_id = normalize_user_id(display_name)
    salt = token.token_hex(16)
    _backend().put(user_id, USERS_RECORD, {
        "display_name": display_name.strip(),
        "salt": salt,
        "pin_hash": _hash_pin(pin, salt),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return user_id


def check_pin(user_id, pin):
    record = _backend().get(user_id, USERS_RECORD)
    if not record:
        return False
    return token.compare_digest(_hash_pin(pin, record["salt"]), record["pin_hash"])


def display_name(user_id):
    record = _backend().get(user_id, USERS_RECORD) or {}
    return record.get("display_name", user_id)


# ---------------------------------------------------------------------
# Google accounts (st.login): no passwords are stored by the app
# ---------------------------------------------------------------------

DATA_NAMES = [
    "question_progress", "attempt_log", "adaptive_progress", "study_settings",
    "exam_progress", "di_exam_progress", "dm_question_times",
    "di_question_times", "account_settings",
]


def google_user_id(email):
    """Storage id of a Google account. A hash keeps it safe as a folder
    name and keeps the address itself out of file paths."""
    digest = hashlib.sha256(email.strip().lower().encode()).hexdigest()[:20]
    return f"g_{digest}"


def ensure_google_account(email, name):
    user_id = google_user_id(email)
    record = _backend().get(user_id, USERS_RECORD)
    if record is None:
        _backend().put(user_id, USERS_RECORD, {
            "provider": "google",
            "email": email.strip().lower(),
            "display_name": (name or email).strip(),
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    return user_id


def has_saved_progress(user_id):
    return any(_backend().get(user_id, name) for name in DATA_NAMES
               if name != "account_settings")


def move_pin_account(old_user_id, new_user_id):
    """Copy all progress of a name + PIN account into another account and
    mark the old one as moved, so it is not imported twice."""
    backend = _backend()
    for name in DATA_NAMES:
        data = backend.get(old_user_id, name)
        if data is not None:
            backend.put(new_user_id, name, data)
    old = backend.get(old_user_id, USERS_RECORD) or {}
    backend.put(old_user_id, USERS_RECORD, {**old, "moved_to": new_user_id})


def moved_to(user_id):
    return (_backend().get(user_id, USERS_RECORD) or {}).get("moved_to")


def guest_has_progress():
    return any(value for value in st.session_state.get(GUEST_DATA_KEY, {}).values())


def start_as_guest():
    log_in(GUEST_ID)


def log_in(user_id, take_guest_progress=False):
    """Switch this browser session to `user_id`. With take_guest_progress
    (a new account), what the student practised as a guest moves into
    the account."""
    guest_data = st.session_state.get(GUEST_DATA_KEY, {}) if take_guest_progress else {}
    # Forget everything of a previous user in this browser session.
    keep = {"main_tab"}
    for key in list(st.session_state.keys()):
        if key not in keep:
            del st.session_state[key]
    st.session_state[USER_KEY] = user_id
    for name, data in guest_data.items():
        if data:
            _backend().put(user_id, name, data)
    return bool(guest_data)


def log_out():
    for key in list(st.session_state.keys()):
        del st.session_state[key]


# ---------------------------------------------------------------------
# Import of progress saved before accounts existed (local files)
# ---------------------------------------------------------------------

LEGACY_FILES = {
    "question_progress": "question_progress.json",
    "attempt_log": "attempt_log.json",
    "adaptive_progress": "adaptive_progress.json",
    "study_settings": "study_settings.json",
    "exam_progress": "exam_progress.json",
    "di_exam_progress": "di_exam_progress.json",
    "dm_question_times": "dm_question_times.json",
    "di_question_times": "di_question_times.json",
}


LEGACY_MARKER = LOCAL_DIR / ".legacy_imported"


def legacy_data_available():
    """Old single-user files – offered once, to the first account only."""
    if LEGACY_MARKER.exists():
        return []
    return [n for n, f in LEGACY_FILES.items() if (BASE / f).is_file()]


def mark_legacy_handled():
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    LEGACY_MARKER.write_text(current_user() or "", encoding="utf-8")


def import_legacy_data():
    imported = []
    for name, file_name in LEGACY_FILES.items():
        path = BASE / file_name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        save_json(name, data)
        imported.append(name)
    mark_legacy_handled()
    return imported
