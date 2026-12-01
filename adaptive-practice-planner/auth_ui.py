"""Login screen: name + PIN, so every student has their own data."""

import html
import re

import requests
import streamlit as st

import storage


def _valid_pin(pin):
    return bool(re.fullmatch(r"\d{4,6}", pin or ""))


def google_configured():
    """True when secrets.toml has an [auth] section for Google."""
    try:
        auth = st.secrets.get("auth") or {}
        return bool(auth.get("client_id") and auth.get("client_secret"))
    except Exception:
        return False


def _google_logged_in():
    try:
        return google_configured() and bool(st.user.is_logged_in)
    except Exception:
        return False


def _sync_google_user():
    """After the redirect back from Google this is a new session: open the
    student's account (created on the first login)."""
    if storage.current_user():
        return
    email, name = _google_identity()
    if not email:
        return
    try:
        user_id = storage.ensure_google_account(email, name)
        storage.log_in(user_id)
    except requests.RequestException as error:
        st.error(
            "You are logged in with Google, but your saved progress cannot "
            f"be opened right now. {error} You can practise without an "
            "account in the meantime."
        )


def _google_identity():
    """(e-mail, name) of the Google user logged in, or (None, None)."""
    if not _google_logged_in():
        return None, None
    return st.user.get("email"), st.user.get("name")


def render_login():
    """Show the login screen; returns True once a student is logged in."""
    _sync_google_user()
    if storage.current_user() and not st.session_state.get("show_login"):
        return True

    guest = storage.is_guest()
    st.title("Adaptive Practice Planner")
    st.write(
        "Oral exam practice for Data Analytics in Accounting, showing how "
        "ready you are for the published exams and what to practise next."
    )

    if guest:
        if st.button("Back to practising as a guest", icon=":material/arrow_back:",
                     key="back_to_guest"):
            st.session_state.pop("show_login", None)
            st.rerun()
        if storage.guest_has_progress():
            st.info("Create a new account and what you practised as a guest "
                    "moves into it. (Logging in to an existing account opens "
                    "that account's saved progress instead.)")
    else:
        with st.container(border=True):
            st.write("**Just want to try it?**")
            if st.button("Start practising without an account", type="primary",
                         key="start_guest"):
                storage.start_as_guest()
                st.rerun()
            st.caption(
                "Everything works, but your progress is kept only until you "
                "close the page. Log in so the app remembers what you have "
                "practised – that is what makes the recommendations and the "
                "exam readiness work."
            )

    where = (
        "online – you can continue on any device"
        if storage.backend_name() == "supabase"
        else "on this computer"
    )
    st.subheader("Log in to save your progress")
    st.caption(f"Your progress is stored {where}.")

    if google_configured():
        with st.container(border=True):
            st.write("**Log in with Google**")
            st.button("Log in with Google", type="primary", key="google_login",
                      icon=":material/login:", on_click=st.login)
            st.caption("No password to remember – Google takes care of "
                       "signing in. The app only gets your name and e-mail "
                       "address.")
            if guest and storage.guest_has_progress():
                st.warning("Progress from guest mode cannot be carried over "
                           "to a Google login – it is lost when you log in.")
    with st.container(border=True):
        st.write("**Log in with a name and PIN**")
        st.warning(
            "**A forgotten PIN cannot be reset.** If you forget it, you "
            "cannot get back into your account and your progress is lost"
            + (" – log in with Google if you want to be safe." if google_configured() else "."),
            icon=":material/warning:",
        )
        _render_pin_login()
    st.caption("[Privacy](https://exam-studio-saruse8.streamlit.app/?page=privacy)"
               " – what the app stores and why.")
    return False


def _render_pin_login():
    login_tab, create_tab = st.tabs(["Log in", "Create account"])

    with login_tab:
        with st.form("login_form"):
            name = st.text_input("Name")
            pin = st.text_input("PIN", type="password", max_chars=6)
            if st.form_submit_button("Log in", type="primary"):
                user_id = storage.normalize_user_id(name)
                try:
                    ok = bool(user_id) and storage.check_pin(user_id, pin)
                except Exception as error:  # backend not reachable
                    st.error(f"Could not reach the storage: {error}")
                    ok = None
                if ok and storage.moved_to(user_id):
                    st.error("This account was moved to your Google login – "
                             "use *Log in with Google*.")
                elif ok:
                    storage.log_in(user_id)
                    st.rerun()
                elif ok is False:
                    st.error("Name or PIN is not correct.")

    with create_tab:
        with st.form("create_form"):
            name = st.text_input(
                "Choose a name",
                help="Letters, numbers, - and _. Not case-sensitive.",
            )
            pin = st.text_input("Choose a PIN (4–6 digits)", type="password",
                                max_chars=6)
            pin_again = st.text_input("Repeat the PIN", type="password",
                                      max_chars=6)
            if st.form_submit_button("Create account", type="primary"):
                user_id = storage.normalize_user_id(name)
                if len(user_id) < 2:
                    st.error("Please choose a name with at least 2 letters or numbers.")
                elif not _valid_pin(pin):
                    st.error("The PIN must be 4–6 digits.")
                elif pin != pin_again:
                    st.error("The two PINs are different.")
                else:
                    try:
                        exists = storage.account_exists(user_id)
                    except Exception as error:
                        st.error(f"Could not reach the storage: {error}")
                        exists = None
                    if exists:
                        st.error("This name is already taken – log in, or "
                                 "choose another name.")
                    elif exists is False:
                        storage.create_account(name, pin)
                        moved = storage.log_in(user_id, take_guest_progress=True)
                        st.session_state["new_account"] = True
                        if moved:
                            st.session_state["guest_moved"] = True
                        st.rerun()


def render_header():
    """Top line like Exam Studio: app name left, student + Log out right."""
    user_id = storage.current_user()
    if "display_name" not in st.session_state:
        st.session_state["display_name"] = (
            "Guest" if storage.is_guest() else storage.display_name(user_id)
        )
    brand_col, name_col, out_col = st.columns(
        [6, 2, 1.4], vertical_alignment="center"
    )
    brand_col.markdown(
        '<div class="app-brand">Adaptive Practice Planner</div>',
        unsafe_allow_html=True,
    )
    name_col.markdown(
        f'<div class="app-user">{html.escape(st.session_state["display_name"])}</div>',
        unsafe_allow_html=True,
    )
    if storage.is_guest():
        if out_col.button("Log in / Sign up", key="guest_login", type="primary"):
            st.session_state["show_login"] = True
            st.rerun()
        return
    if out_col.button("Log out", key="log_out"):
        storage.log_out()
        if _google_logged_in():
            st.logout()
        st.rerun()


def render_account_bar():
    """Header plus the one-time import of progress from before accounts."""
    render_header()

    if st.session_state.pop("legacy_imported", None):
        st.success("Your earlier progress was imported.")
    if st.session_state.pop("guest_moved", None):
        st.success("Your account is ready – what you practised as a guest is saved in it.")

    if st.session_state.pop("pin_moved", None):
        st.success("Your progress from the name + PIN account is now in "
                   "your Google account.")
    if storage.current_user().startswith("g_"):
        _render_pin_import()

    if storage.is_guest():
        st.caption(
            ":material/info: You are practising as a guest – your progress "
            "is lost when you close the page. **Log in / Sign up** (top "
            "right) to keep it."
        )
        return

    # One-time offer to import progress saved before accounts existed.
    if storage.backend_name() != "local":
        return
    settings = storage.load_json("account_settings", {})
    if settings.get("legacy_offer_done") or not storage.legacy_data_available():
        return
    with st.container(border=True):
        st.write(
            "**Progress from before accounts was found on this computer.** "
            "Import it into your account?"
        )
        yes_col, no_col, _ = st.columns([1, 1, 3])
        if yes_col.button("Import my progress", type="primary", key="legacy_yes"):
            imported = storage.import_legacy_data()
            storage.save_json("account_settings", {**settings, "legacy_offer_done": True})
            for key in ("results", "adaptive_session"):
                st.session_state.pop(key, None)
            st.session_state["legacy_imported"] = len(imported)
            st.rerun()
        if no_col.button("No, start fresh", key="legacy_no"):
            storage.save_json("account_settings", {**settings, "legacy_offer_done": True})
            st.rerun()
        st.caption("This is offered only once – to the first account that "
                   "imports it.")


def _render_pin_import():
    """Google accounts: bring progress over from an older name + PIN
    account (offered while the Google account has no progress yet)."""
    user_id = storage.current_user()
    key = "pin_import_checked"
    if key not in st.session_state:
        st.session_state[key] = storage.has_saved_progress(user_id)
    if st.session_state[key]:
        return
    with st.expander("Used the app before with a name and PIN? Bring your "
                     "progress over", icon=":material/move_down:"):
        with st.form("pin_import_form"):
            name = st.text_input("Name")
            pin = st.text_input("PIN", type="password", max_chars=6)
            if not st.form_submit_button("Move my progress", type="primary"):
                return
            old_id = storage.normalize_user_id(name)
            if not old_id or not storage.check_pin(old_id, pin):
                st.error("Name or PIN is not correct.")
                return
            if storage.moved_to(old_id):
                st.error("This account was already moved.")
                return
            storage.move_pin_account(old_id, user_id)
            storage.log_in(user_id)   # reload everything from storage
            st.session_state["pin_moved"] = True
            st.rerun()
