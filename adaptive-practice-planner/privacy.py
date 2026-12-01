"""Privacy page: <app address>/?page=privacy (no login needed)."""

import streamlit as st


def privacy_requested():
    return st.query_params.get("page") == "privacy"


def render_privacy():
    st.title("Privacy")
    st.markdown("""
This is a student project for practising for the exam in *Data Analytics in
Accounting*. It is not an official website of the university.

**What is stored**
- **Guest:** progress is kept only in your current session and is not saved
  to the database.
- **Name and PIN:** the name you choose, a protected (hashed) version of your
  PIN, and when the account was created.
- **Google login:** your name and e-mail address, and when the account was
  created. The app never sees your Google password.
- **With an account:** your practice progress – how you rated each question,
  time spent in exams, exams completed and settings.

**What it is used for**

Only to log you in, remember your progress and show your exam readiness. The
data is not sold and not used for advertising.

**Where it is stored**

The app runs on Streamlit Community Cloud and saves accounts and progress in
a Supabase database. Both providers, and Google for the login, may keep
technical logs under their own privacy policies. A cookie keeps you logged in
when you use Google.

**AI help**

If you ask the AI, the question, what you typed, and information about the
task are sent to Google's Gemini service to create the answer. Google may
process this text under its own terms, so please do not enter personal
information. The app does not send your name or e-mail address with it.

**Deleting your data**

Ask for your account to be deleted by opening an issue in the
[source-code repository](https://github.com/Saruse8/A2_Exam-studio/issues).
Issues are public, so do not write your e-mail address or PIN there – you
will be told how to continue. You can also remove the app's access in your
[Google account](https://myaccount.google.com/connections).
""")
    st.link_button("Open the practice website",
                   "https://exam-studio-saruse8.streamlit.app")
