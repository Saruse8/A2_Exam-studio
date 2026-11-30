# Exam practice for Data Analytics in Accounting

Practice website for the oral exam: the 800 published Data Manipulation exams
(Excel + SQL), the 30 Data Interpretation exams (regression) and all individual
questions.

**Added functionality – readiness measured on the real exams.** The app saves
your answers and compares them with the published exams: how many questions of
a typical exam you would probably solve, how much of the exams you have solved
already, and which unsolved questions are in the most exams. *Practice* then
serves exactly those questions (or your weakest topics), from one Excel and one
SQL file at a time.

## Run it

```
cd adaptive-practice-planner
pip install -r requirements.txt
streamlit run app.py
```

Optional settings (AI help, Google login, Supabase storage) go into
`.streamlit/secrets.toml`; see `secrets.toml.example`. Without them the app
works with local files and a prompt to copy into your own AI.

## Sources

Questions, exams and data files come from the course materials and the course's
[Exam Studio](https://exam-studio.raz-b4c.workers.dev/). The data files are the
original course files; Movies and P-Cards are the full databases, so results can
differ from the reduced versions in Exam Studio.
