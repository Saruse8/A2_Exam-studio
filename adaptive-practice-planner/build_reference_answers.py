"""Build reference_answers.json: expected result and hints for every DM question.

The question bank is generated from templates, so every prompt is matched
to a reference query (SQL for the SQL datasets; the Excel datasets are
loaded into SQLite and answered with SQL as well). The app only reads the
resulting JSON; this script is run once, whenever questions.json or the
datasets change:

    python build_reference_answers.py

Results are references, not the only correct answer: SQL can be written
in many ways – what has to match is the result.
"""

import json
import re
import sqlite3
import sys
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent
DATA = BASE.parent / "data"
PREVIEW_ROWS = 8

SQL_DBS = {
    "songs": DATA / "2. SQL part 1/Assignments/cs50 assignment/songs/songs.db",
    "movies": DATA / "2. SQL part 1/Assignments/cs50 assignment/movies/movies.db",
    "chinook": DATA / "2. SQL part 1/Assignments/pwc assignment/Chinook_Sqlite.sqlite",
    "pcards": DATA / "2. SQL part 2/Pcards Assignment/pcards.db",
}
FILM = DATA / "1. Excel Part 1/PWC Excel Assignment/NYC_Film_Permits.txt"
PAY15 = DATA / "1. Excel part 3/IntegrateCo Assignment/Analytics_mindset_case_studies_IntegrateCo_2015payroll.csv"
PAY16 = DATA / "1. Excel part 3/IntegrateCo Assignment/Analytics_mindset_case_studies_IntegrateCo_2016payroll.csv"
ETL = DATA / "1. Excel part 2/ETL Assignment/data"
JOURNAL = ETL / "case 4/Analytics_mindset_case_studies_ETL_Case4_Excel.xlsx"
CODES = ETL / "case 3/Analytics_mindset_case_studies_ETL_Case3_Excel.xlsx"


# ---------------------------------------------------------------------
# Excel datasets -> SQLite
# ---------------------------------------------------------------------

def text_id(value):
    if pd.isna(value):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def job_code(series):
    """Three-digit job code: the digits after the year and letters,
    e.g. 14005 -> 005, 14H002R -> 002, 16H004SG -> 004. Codes that do not
    follow the structure (14S1440) stay blank."""
    return series.str.strip().str.extract(r"^\d{2}[HS]?(\d{3})(?:B|SG|R|SH)?$")[0]


def load_excel_db():
    db = sqlite3.connect(":memory:")

    film = pd.read_csv(FILM)
    for col in ("StartDateTime", "EndDateTime", "EnteredOn"):
        film[col] = pd.to_datetime(film[col]).dt.strftime("%Y-%m-%d %H:%M:%S")
    film.to_sql("film", db, index=False)

    pay15 = pd.read_csv(PAY15, sep="|", dtype={"Job": str})
    pay15["job_code_text"] = job_code(pay15["Job"])
    pay15["Pay_Date"] = pd.to_datetime(pay15["Pay_Date"], format="%m/%d/%Y").dt.strftime("%Y-%m-%d")
    pay15.to_sql("pay15", db, index=False)

    pay16 = pd.read_csv(PAY16, sep="|", dtype={
        "Project": str, "Employee_ID": str, "Employee_Number": "Int64",
    })
    pay16["job_code_text"] = job_code(pay16["Project"])
    pay16.to_sql("pay16", db, index=False)

    sheets = pd.read_excel(JOURNAL, sheet_name=None)
    je = sheets["JELineItems"].copy()
    je["GLAccountNumber"] = je["GLAccountNumber"].map(text_id)
    je.to_sql("je", db, index=False)
    coa = sheets["ChartOfAccounts"].copy()
    coa["GLAccountNumber"] = coa["GLAccountNumber"].map(text_id)
    coa.dropna(subset=["GLAccountNumber"]).to_sql("coa", db, index=False)
    sheets["BusinessUnits"].dropna(subset=["BusinessUnitID"]).to_sql("bu", db, index=False)
    sheets["Source"].dropna(subset=["SourceID"]).to_sql("src", db, index=False)
    prep = sheets["PreparerInfo"].dropna(subset=["PreparerID"]).copy()
    prep["PreparerName"] = prep["PreparerName"].astype(str).str.strip()
    prep.to_sql("prep", db, index=False)

    pd.read_excel(CODES, sheet_name="Case 3 data").to_sql("codes3", db, index=False)

    # Helper views used by the Excel references.
    db.executescript("""
    CREATE VIEW shooting AS
        SELECT *, (julianday(EndDateTime) - julianday(StartDateTime)) * 24 AS hours,
               julianday(StartDateTime) - julianday(EnteredOn) AS lead_days
        FROM film WHERE EventType = 'Shooting Permit';
    CREATE VIEW film_x AS
        SELECT *, (julianday(EndDateTime) - julianday(StartDateTime)) * 24 AS hours,
               julianday(StartDateTime) - julianday(EnteredOn) AS lead_days
        FROM film;
    CREATE VIEW pay15_x AS
        SELECT *, CAST(job_code_text AS INTEGER) AS job_code,
               Reg_Hrs + OT_Hrs AS total_hours, Reg_Pay + OT_Pay AS gross_wages
        FROM pay15;
    CREATE VIEW pay16_x AS
        SELECT *, CAST(job_code_text AS INTEGER) AS job_code,
               Hours + OT_Hours AS total_hours
        FROM pay16;
    CREATE VIEW je_x AS
        SELECT je.*, coa.GLAccountName, coa.AccountType, bu.BusinessUnit,
               src.Source, prep.PreparerName
        FROM je
        LEFT JOIN coa ON coa.GLAccountNumber = je.GLAccountNumber
        LEFT JOIN bu ON bu.BusinessUnitID = je.BusinessUnitID
        LEFT JOIN src ON src.SourceID = je.SourceID
        LEFT JOIN prep ON prep.PreparerID = je.PreparerID
                      AND (prep.BusinessUnitID = je.BusinessUnitID
                           OR (SELECT COUNT(*) FROM prep p2
                               WHERE p2.PreparerID = je.PreparerID) = 1);
    CREATE VIEW je_strict AS
        SELECT je.*, prep.PreparerName
        FROM je
        LEFT JOIN prep ON prep.PreparerID = je.PreparerID
                      AND prep.BusinessUnitID = je.BusinessUnitID;
    """)
    for table in ("codes3",):
        db.execute(f"""
        CREATE VIEW {table}_x AS
        SELECT *, suffix,
               CAST(rtrim(suffix, 'MoWe') AS INTEGER) AS plant,
               ltrim(suffix, '0123456789') AS letters
        FROM (SELECT *, substr(EmployeeCode, instr(EmployeeCode, '-') + 1) AS suffix
              FROM {table})
        """)
    return db


# ---------------------------------------------------------------------
# Templates: regex -> SQL
# ---------------------------------------------------------------------

def q(s):
    return s.replace("'", "''")


SONGS = [
    (r"Show song names and (\w+) for songs with \1 above ([\d.]+), highest values first\.",
     lambda c, x: f"SELECT name, {c} FROM songs WHERE {c} > {x} ORDER BY {c} DESC;"),
    (r"Find the number of songs with (\w+) above ([\d.]+) and their average duration_ms\.",
     lambda c, x: f"SELECT COUNT(*) AS songs, AVG(duration_ms) AS avg_duration_ms FROM songs WHERE {c} > {x};"),
    (r"Show artist_id and qualifying song count for songs with (\w+) above ([\d.]+), including only artists with at least two qualifying songs\.",
     lambda c, x: f"SELECT artist_id, COUNT(*) AS songs FROM songs WHERE {c} > {x} GROUP BY artist_id HAVING COUNT(*) >= 2;"),
    (r"Show artist_id and the number of songs with (\w+) above ([\d.]+) for each qualifying artist\.",
     lambda c, x: f"SELECT artist_id, COUNT(*) AS songs FROM songs WHERE {c} > {x} GROUP BY artist_id;"),
    (r"Show song names, artist names and (\w+) for songs with \1 above ([\d.]+)\.",
     lambda c, x: f"SELECT s.name, a.name AS artist, s.{c} FROM songs s JOIN artists a ON a.id = s.artist_id WHERE s.{c} > {x};"),
    (r"Show artist names and average (\w+) using songs with \1 above ([\d.]+), including only artists with at least two qualifying songs\.",
     lambda c, x: f"SELECT a.name, AVG(s.{c}) AS avg_{c} FROM songs s JOIN artists a ON a.id = s.artist_id WHERE s.{c} > {x} GROUP BY a.id, a.name HAVING COUNT(*) >= 2;"),
    (r"Show artist names and average (\w+) using their songs with \1 above ([\d.]+)\.",
     lambda c, x: f"SELECT a.name, AVG(s.{c}) AS avg_{c} FROM songs s JOIN artists a ON a.id = s.artist_id WHERE s.{c} > {x} GROUP BY a.id, a.name;"),
    (r"Find the lowest, highest and average (\w+) across all songs\.",
     lambda c: f"SELECT MIN({c}) AS lowest, MAX({c}) AS highest, AVG({c}) AS average FROM songs;"),
    (r"Show the number of songs and average (\w+) for each artist_id\.",
     lambda c: f"SELECT artist_id, COUNT(*) AS songs, AVG({c}) AS avg_{c} FROM songs GROUP BY artist_id;"),
    (r"Show artist names and average (\w+), highest averages first\.",
     lambda c: f"SELECT a.name, AVG(s.{c}) AS avg_{c} FROM songs s JOIN artists a ON a.id = s.artist_id GROUP BY a.id, a.name ORDER BY avg_{c} DESC;"),
    (r"Show artist names and average (\w+) for artists with more than two songs\.",
     lambda c: f"SELECT a.name, AVG(s.{c}) AS avg_{c} FROM songs s JOIN artists a ON a.id = s.artist_id GROUP BY a.id, a.name HAVING COUNT(*) > 2;"),
    (r"Find the number of songs containing (.+) in their names and their average energy\.",
     lambda w: f"SELECT COUNT(*) AS songs, AVG(energy) AS avg_energy FROM songs WHERE name LIKE '%{q(w)}%';"),
    (r"Show song and artist names for songs containing (.+) in their names\.",
     lambda w: f"SELECT s.name, a.name AS artist FROM songs s JOIN artists a ON a.id = s.artist_id WHERE s.name LIKE '%{q(w)}%';"),
]

MOVIES = [
    (r"Show movie titles released in (\d{4}), in alphabetical order\.",
     lambda y: f"SELECT title FROM movies WHERE year = {y} ORDER BY title;"),
    (r"Find the average rating and number of rated movies released in (\d{4})\.",
     lambda y: f"SELECT AVG(r.rating) AS avg_rating, COUNT(*) AS rated_movies FROM movies m JOIN ratings r ON r.movie_id = m.id WHERE m.year = {y};"),
    (r"Show titles and ratings of movies released in (\d{4}) with ratings of at least 8, highest-rated first\.",
     lambda y: f"SELECT m.title, r.rating FROM movies m JOIN ratings r ON r.movie_id = m.id WHERE m.year = {y} AND r.rating >= 8 ORDER BY r.rating DESC;"),
    (r"Show directors’ names and the number of their movies released in (\d{4}), including only directors with at least two movies that year\.",
     lambda y: f"SELECT p.name, COUNT(*) AS movies FROM directors d JOIN movies m ON m.id = d.movie_id JOIN people p ON p.id = d.person_id WHERE m.year = {y} GROUP BY p.id, p.name HAVING COUNT(*) >= 2;"),
    (r"Show each actor who appeared in a movie released in (\d{4}), with each person listed once\.",
     lambda y: f"SELECT DISTINCT p.id, p.name FROM stars s JOIN movies m ON m.id = s.movie_id JOIN people p ON p.id = s.person_id WHERE m.year = {y};"),
    (r"Count rated movies released in (\d{4}) that received at least 10000 votes\.",
     lambda y: f"SELECT COUNT(*) AS movies FROM movies m JOIN ratings r ON r.movie_id = m.id WHERE m.year = {y} AND r.votes >= 10000;"),
    (r"Show release years with more than (\d+) movies, largest counts first\.",
     lambda n: f"SELECT year, COUNT(*) AS movies FROM movies GROUP BY year HAVING COUNT(*) > {n} ORDER BY movies DESC;"),
    (r"Show average movie ratings by release year from (\d{4}) through (\d{4})\.",
     lambda a, b: f"SELECT m.year, AVG(r.rating) AS avg_rating FROM movies m JOIN ratings r ON r.movie_id = m.id WHERE m.year BETWEEN {a} AND {b} GROUP BY m.year ORDER BY m.year;"),
    (r"Show names of actors appearing in (.+) \((\d{4})\), each person once\.",
     lambda t, y: f"SELECT DISTINCT p.id, p.name FROM stars s JOIN movies m ON m.id = s.movie_id JOIN people p ON p.id = s.person_id WHERE m.title = '{q(t)}' AND m.year = {y};"),
    (r"Show titles and years of movies containing (.+) in their title, oldest first\.",
     lambda w: f"SELECT title, year FROM movies WHERE title LIKE '%{q(w)}%' ORDER BY year;"),
]

CHINOOK = [
    (r"Show invoice IDs and totals billed to (.+), largest totals first\.",
     lambda c: f"SELECT InvoiceId, Total FROM Invoice WHERE BillingCountry = '{q(c)}' ORDER BY Total DESC;"),
    (r"Find the number and total value of invoices billed to (.+)\.",
     lambda c: f"SELECT COUNT(*) AS invoices, SUM(Total) AS total_value FROM Invoice WHERE BillingCountry = '{q(c)}';"),
    (r"Show customer names, invoice IDs and totals for invoices billed to (.+)\.",
     lambda c: f"SELECT c.FirstName, c.LastName, i.InvoiceId, i.Total FROM Invoice i JOIN Customer c ON c.CustomerId = i.CustomerId WHERE i.BillingCountry = '{q(c)}';"),
    (r"Show customer names and their total invoice value for invoices billed to (.+), including only customers with totals above (\d+)\.",
     lambda c, n: f"SELECT c.FirstName, c.LastName, SUM(i.Total) AS total_value FROM Invoice i JOIN Customer c ON c.CustomerId = i.CustomerId WHERE i.BillingCountry = '{q(c)}' GROUP BY c.CustomerId HAVING SUM(i.Total) > {n};"),
    (r"Show total units purchased by genre on invoices billed to (.+)\. Units are recorded as Quantity\.",
     lambda c: f"SELECT g.Name AS genre, SUM(il.Quantity) AS units FROM InvoiceLine il JOIN Invoice i ON i.InvoiceId = il.InvoiceId JOIN Track t ON t.TrackId = il.TrackId JOIN Genre g ON g.GenreId = t.GenreId WHERE i.BillingCountry = '{q(c)}' GROUP BY g.GenreId ORDER BY units DESC;"),
    (r"Show billing countries with at least (\d+) invoices, together with invoice counts and total value\.",
     lambda n: f"SELECT BillingCountry, COUNT(*) AS invoices, SUM(Total) AS total_value FROM Invoice GROUP BY BillingCountry HAVING COUNT(*) >= {n};"),
    (r"Show invoice count, total value and average value by (BillingCountry|CustomerId)\.",
     lambda c: f"SELECT {c}, COUNT(*) AS invoices, SUM(Total) AS total_value, AVG(Total) AS avg_value FROM Invoice GROUP BY {c};"),
    (r"Show billing countries with total invoice value above (\d+), largest total first\.",
     lambda n: f"SELECT BillingCountry, SUM(Total) AS total_value FROM Invoice GROUP BY BillingCountry HAVING SUM(Total) > {n} ORDER BY total_value DESC;"),
    (r"Show invoice IDs and totals above (\d+), highest first\.",
     lambda n: f"SELECT InvoiceId, Total FROM Invoice WHERE Total > {n} ORDER BY Total DESC;"),
    (r"Find the number of tracks priced above ([\d.]+) and their average price\.",
     lambda p: f"SELECT COUNT(*) AS tracks, AVG(UnitPrice) AS avg_price FROM Track WHERE UnitPrice > {p};"),
    (r"Show customer names and invoice totals for invoices above (\d+)\.",
     lambda n: f"SELECT c.FirstName, c.LastName, i.Total FROM Invoice i JOIN Customer c ON c.CustomerId = i.CustomerId WHERE i.Total > {n};"),
    (r"Show track names and units purchased for tracks purchased more than once\.",
     lambda: "SELECT t.Name, SUM(il.Quantity) AS units FROM InvoiceLine il JOIN Track t ON t.TrackId = il.TrackId GROUP BY t.TrackId HAVING SUM(il.Quantity) > 1;"),
    (r"Show album titles and total units purchased, largest totals first\.",
     lambda: "SELECT a.Title, SUM(il.Quantity) AS units FROM InvoiceLine il JOIN Track t ON t.TrackId = il.TrackId JOIN Album a ON a.AlbumId = t.AlbumId GROUP BY a.AlbumId ORDER BY units DESC;"),
    (r"Show the number of tracks at each UnitPrice\.",
     lambda: "SELECT UnitPrice, COUNT(*) AS tracks FROM Track GROUP BY UnitPrice;"),
    (r"Show genre names and total units purchased for genres with more than (\d+) units purchased\.",
     lambda n: f"SELECT g.Name AS genre, SUM(il.Quantity) AS units FROM InvoiceLine il JOIN Track t ON t.TrackId = il.TrackId JOIN Genre g ON g.GenreId = t.GenreId GROUP BY g.GenreId HAVING SUM(il.Quantity) > {n};"),
]

PCARDS = [
    (r"Find the number and total Amount of positive purchases in Year (\d{4})\.",
     lambda y: f"SELECT COUNT(*) AS purchases, SUM(Amount) AS total_amount FROM pcards WHERE Year = {y} AND Amount > 0;"),
    (r"Show total positive purchases by Month in Year (\d{4}), in month order\.",
     lambda y: f"SELECT Month, SUM(Amount) AS total_amount FROM pcards WHERE Year = {y} AND Amount > 0 GROUP BY Month ORDER BY Month;"),
    (r"Show cardholders with positive purchases totalling more than (\d+) in Year (\d{4}), largest total first\.",
     lambda n, y: f"SELECT FullName, SUM(Amount) AS total_amount FROM pcards WHERE Year = {y} AND Amount > 0 GROUP BY FullName HAVING SUM(Amount) > {n} ORDER BY total_amount DESC;"),
    (r"Find the number of refunds and their total positive refund value in Year (\d{4})\.",
     lambda y: f"SELECT COUNT(*) AS refunds, -SUM(Amount) AS refund_value FROM pcards WHERE Year = {y} AND Amount < 0;"),
    (r"Show positive purchase totals by cardholder and Month in Year (\d{4})\.",
     lambda y: f"SELECT FullName, Month, SUM(Amount) AS total_amount FROM pcards WHERE Year = {y} AND Amount > 0 GROUP BY FullName, Month;"),
    (r"Show cardholder names, vendors and purchase amounts above (\d+), largest amounts first\.",
     lambda n: f"SELECT FullName, Vendor, Amount FROM pcards WHERE Amount > {n} ORDER BY Amount DESC;"),
    (r"Show vendors whose positive purchases total more than (\d+), with purchase count and total\.",
     lambda n: f"SELECT Vendor, COUNT(*) AS purchases, SUM(Amount) AS total_amount FROM pcards WHERE Amount > 0 GROUP BY Vendor HAVING SUM(Amount) > {n};"),
    (r"Show cardholders whose refunds have a total positive value above (\d+), with refund count and value\.",
     lambda n: f"SELECT FullName, COUNT(*) AS refunds, -SUM(Amount) AS refund_value FROM pcards WHERE Amount < 0 GROUP BY FullName HAVING -SUM(Amount) > {n};"),
    (r"Find the number and total Amount of positive purchases from vendors containing (.+)\.",
     lambda w: f"SELECT COUNT(*) AS purchases, SUM(Amount) AS total_amount FROM pcards WHERE Amount > 0 AND Vendor LIKE '%{q(w)}%';"),
    (r"Show positive purchase totals by cardholder for vendors containing (.+)\.",
     lambda w: f"SELECT FullName, SUM(Amount) AS total_amount FROM pcards WHERE Amount > 0 AND Vendor LIKE '%{q(w)}%' GROUP BY FullName;"),
    (r"Show vendor names and positive purchase amounts for vendors containing (.+), highest amounts first\.",
     lambda w: f"SELECT Vendor, Amount FROM pcards WHERE Amount > 0 AND Vendor LIKE '%{q(w)}%' ORDER BY Amount DESC;"),
]

FILM_T = [
    (r"Import the .* Explain how you would handle dates and numbers.*", None),
    (r"Show shooting permits in (.+), with the earliest start dates first\.",
     lambda b: f"SELECT EventID, StartDateTime, Category FROM shooting WHERE Borough = '{q(b)}' ORDER BY StartDateTime;"),
    (r"Find the number of shooting permits in (.+) and the number of other permits in that borough\.",
     lambda b: f"SELECT SUM(EventType = 'Shooting Permit') AS shooting_permits, SUM(EventType <> 'Shooting Permit') AS other_permits FROM film WHERE Borough = '{q(b)}';"),
    (r"Show shooting-permit counts by Category for (.+), with the largest counts first\.",
     lambda b: f"SELECT Category, COUNT(*) AS permits FROM shooting WHERE Borough = '{q(b)}' GROUP BY Category ORDER BY permits DESC;"),
    (r"Show permit counts by EventType and Category for (.+)\.",
     lambda b: f"SELECT EventType, Category, COUNT(*) AS permits FROM film WHERE Borough = '{q(b)}' GROUP BY EventType, Category;"),
    (r"Find the average duration in hours of shooting permits in (.+)\.",
     lambda b: f"SELECT AVG(hours) AS avg_hours FROM shooting WHERE Borough = '{q(b)}';"),
    (r"Show shooting permits in (.+) lasting longer than 24 hours, longest first\.",
     lambda b: f"SELECT EventID, StartDateTime, hours FROM shooting WHERE Borough = '{q(b)}' AND hours > 24 ORDER BY hours DESC;"),
    (r"Count shooting permits in (.+) with BROADWAY anywhere in ParkingHeld, ignoring case\.",
     lambda b: f"SELECT COUNT(*) AS permits FROM shooting WHERE Borough = '{q(b)}' AND upper(ParkingHeld) LIKE '%BROADWAY%';"),
    (r"Find the number of shooting permits that started in (\d{4})\.",
     lambda y: f"SELECT COUNT(*) AS permits FROM shooting WHERE strftime('%Y', StartDateTime) = '{y}';"),
    (r"Find the average lead time in days between EnteredOn and StartDateTime for shooting permits starting in (\d{4})\.",
     lambda y: f"SELECT AVG(lead_days) AS avg_lead_days FROM shooting WHERE strftime('%Y', StartDateTime) = '{y}';"),
    (r"Rank boroughs by the number of shooting permits starting in (\d{4})\.",
     lambda y: f"SELECT Borough, COUNT(*) AS permits FROM shooting WHERE strftime('%Y', StartDateTime) = '{y}' GROUP BY Borough ORDER BY permits DESC;"),
    (r"Show permit counts by (\w+), with the largest counts first\.",
     lambda c: f"SELECT {c}, COUNT(*) AS permits FROM film GROUP BY {c} ORDER BY permits DESC;"),
    (r"Identify the most common (\w+) and show its record count\.",
     lambda c: f"SELECT {c}, COUNT(*) AS records FROM film GROUP BY {c} ORDER BY records DESC LIMIT 1;"),
    (r"Find the average lead time in days for permits lasting longer than (\d+) hours\.",
     lambda n: f"SELECT AVG(lead_days) AS avg_lead_days FROM film_x WHERE hours > {n};"),
    (r"Show permit counts by Borough and Country\.",
     lambda: "SELECT Borough, Country, COUNT(*) AS permits FROM film GROUP BY Borough, Country;"),
]

CODES_T = [
    (r"Create a column containing only the plant number .*",
     lambda: "SELECT plant, COUNT(*) AS employees FROM {t} GROUP BY plant ORDER BY plant;"),
    (r"Create a column showing “Below (\d+)” when the extracted plant number is less than \1, and “\1 or above” otherwise\.",
     lambda n: f"SELECT CASE WHEN plant < {n} THEN 'Below {n}' ELSE '{n} or above' END AS grp, COUNT(*) AS employees FROM {{t}} GROUP BY grp;"),
    (r"Create a column showing “1–5” for extracted plant numbers .*",
     lambda: "SELECT CASE WHEN plant BETWEEN 1 AND 5 THEN '1–5' WHEN plant BETWEEN 6 AND 10 THEN '6–10' WHEN plant > 10 THEN 'Above 10' ELSE 'Other' END AS grp, COUNT(*) AS employees FROM {t} GROUP BY grp;"),
    (r"Count how many extracted plant numbers are from (\d+) to (\d+) inclusive\.",
     lambda a, b: f"SELECT COUNT(*) AS employees FROM {{t}} WHERE plant BETWEEN {a} AND {b};"),
    (r"Count how many extracted plant numbers are below 10 and how many are 10 or above\.",
     lambda: "SELECT SUM(plant < 10) AS below_10, SUM(plant >= 10) AS ten_or_above FROM {t};"),
    (r"Show rows in the “10 or above” group, ordered by the extracted plant number\.",
     lambda: "SELECT EmployeeCode, FirstName, LastName, plant FROM {t} WHERE plant >= 10 ORDER BY plant;"),
    (r"Create a column containing everything after the dash in EmployeeCode\.",
     lambda: "SELECT EmployeeCode, suffix FROM {t};"),
    (r"From the extracted suffix, create a column showing “Monthly” or “Weekly”.*",
     lambda: "SELECT CASE WHEN letters LIKE 'M%' THEN 'Monthly' WHEN letters LIKE 'W%' THEN 'Weekly' END AS frequency, COUNT(*) AS employees FROM {t} GROUP BY frequency;"),
    (r"Show employee counts for the Monthly and Weekly groups.*",
     lambda: "SELECT CASE WHEN letters LIKE 'M%' THEN 'Monthly' ELSE 'Weekly' END AS frequency, COUNT(*) AS employees FROM {t} GROUP BY frequency;"),
    (r"Show rows classified as (Monthly|Weekly) in the pay-frequency column\.",
     lambda f: f"SELECT EmployeeCode, FirstName, LastName FROM {{t}} WHERE letters LIKE '{f[0]}%';"),
    (r"Show Monthly and Weekly employee counts by extracted plant number.*",
     lambda: "SELECT plant, SUM(letters LIKE 'M%') AS monthly, SUM(letters LIKE 'W%') AS weekly FROM {t} GROUP BY plant ORDER BY plant;"),
    (r"From the extracted suffix, create a column showing “One letter”.*",
     lambda: "SELECT CASE WHEN length(letters) = 1 THEN 'One letter' ELSE 'Two letters' END AS code_type, COUNT(*) AS employees FROM {t} GROUP BY code_type;"),
    (r"Using the extracted suffix, show separate employee counts for pay-frequency codes M, Mo, W and We\.",
     lambda: "SELECT letters, COUNT(*) AS employees FROM {t} GROUP BY letters;"),
]

JOURNAL_COLS = {
    "GLAccountName": "GLAccountName",
    "business-unit name": "BusinessUnit",
    "source description": "Source",
    "PreparerName": "PreparerName",
}
JOURNAL_T = [
    (r"Add GLAccountName and AccountType to the journal lines.*",
     lambda: "SELECT JENumber, GLAccountNumber, GLAccountName, AccountType FROM je_x;"),
    (r"Add the business-unit name to the journal lines.*",
     lambda: "SELECT BusinessUnit, COUNT(*) AS lines FROM je_x GROUP BY BusinessUnit;"),
    (r"Add the source description to the journal lines.*",
     lambda: "SELECT Source, COUNT(*) AS lines FROM je_x GROUP BY Source;"),
    (r"Add the correct PreparerName to the journal lines.*",
     lambda: "SELECT PreparerName, COUNT(*) AS lines FROM je_x GROUP BY PreparerName;"),
    (r"Show total (Debit|Credit|Amount) by (GLAccountName|business-unit name|source description|PreparerName) for lines with a positive Debit, largest total first, using the enriched journal lines\.",
     lambda m, g: f"SELECT {JOURNAL_COLS[g]}, TOTAL({m}) AS total_{m.lower()} FROM je_x WHERE Debit > 0 GROUP BY {JOURNAL_COLS[g]} ORDER BY total_{m.lower()} DESC;"),
    (r"Show total (Debit|Credit|Amount) by (GLAccountName|business-unit name|source description|PreparerName) using the enriched journal lines\.",
     lambda m, g: f"SELECT {JOURNAL_COLS[g]}, TOTAL({m}) AS total_{m.lower()} FROM je_x GROUP BY {JOURNAL_COLS[g]};"),
    (r"Show the number of journal lines by (GLAccountName|business-unit name|source description|PreparerName) using the enriched journal lines\.",
     lambda g: f"SELECT {JOURNAL_COLS[g]}, COUNT(*) AS lines FROM je_x GROUP BY {JOURNAL_COLS[g]};"),
]


def pay_templates(t, cols):
    """Payroll templates for pay15 (t='pay15_x') and pay16 (t='pay16_x')."""
    reg, ot = cols["hours"]
    key = cols["key"]
    return [
        (r"Import the .* Explain how you would handle dates and numbers.*", None),
        (r"Create a column containing the three-digit job code from (\w+)\.",
         lambda c: f"SELECT job_code_text AS job_code, COUNT(*) AS records FROM {t} GROUP BY job_code_text ORDER BY job_code_text;"),
        (r"Create a column showing “Below (\d+)” when the extracted job code is numerically less than \1, and “\1 or above” otherwise\.",
         lambda n: f"SELECT CASE WHEN job_code < {n} THEN 'Below {n}' ELSE '{n} or above' END AS grp, COUNT(*) AS records FROM {t} GROUP BY grp;"),
        (r"Using the extracted job code, show the number of records in codes 001–004, 005–008 and 009–012\.",
         lambda: f"SELECT CASE WHEN job_code BETWEEN 1 AND 4 THEN '001–004' WHEN job_code BETWEEN 5 AND 8 THEN '005–008' WHEN job_code BETWEEN 9 AND 12 THEN '009–012' ELSE 'other' END AS codes, COUNT(*) AS records FROM {t} GROUP BY codes;"),
        (r"Calculate total hours from (\w+) and (\w+)\.",
         lambda a, b: f"SELECT COUNT(*) AS records, SUM(total_hours) AS sum_total_hours, MAX(total_hours) AS max_total_hours FROM {t};"),
        (r"Using the calculated total hours, show records with more than 40 hours\.",
         lambda: f"SELECT {key}, {reg}, {ot}, total_hours FROM {t} WHERE total_hours > 40 ORDER BY total_hours DESC;"),
        (r"Calculate gross wages from (\w+) and (\w+), and total hours from (\w+) and (\w+)\.",
         lambda *a: f"SELECT SUM(gross_wages) AS sum_gross_wages, SUM(total_hours) AS sum_total_hours FROM {t};"),
        (r"Using the calculated gross wages and total hours, calculate gross wages per hour\. Leave the result blank where total hours are zero\.",
         lambda: f"SELECT SUM(total_hours = 0) AS blank_rows, AVG(CASE WHEN total_hours > 0 THEN gross_wages / total_hours END) AS avg_per_hour, MAX(CASE WHEN total_hours > 0 THEN gross_wages / total_hours END) AS max_per_hour FROM {t};"),
        (r"Using the calculated total hours, calculate Gross_Wages per hour\. Leave the result blank where total hours are zero\.",
         lambda: f"SELECT SUM(total_hours = 0) AS blank_rows, AVG(CASE WHEN total_hours > 0 THEN Gross_Wages / total_hours END) AS avg_per_hour, MAX(CASE WHEN total_hours > 0 THEN Gross_Wages / total_hours END) AS max_per_hour FROM {t};"),
        (r"Calculate total employee cost from Gross_Wages, SocSec_Medicare, FUTA, SUTA and Work_Comp\.",
         lambda: f"SELECT SUM(Gross_Wages + SocSec_Medicare + FUTA + SUTA + Work_Comp) AS total_employee_cost FROM {t};"),
        (r"Find the earliest and latest Pay_Date\.",
         lambda: f"SELECT MIN(Pay_Date) AS earliest, MAX(Pay_Date) AS latest FROM {t};"),
        (r"Show total (\w+) by (\w+), largest totals first\.",
         lambda m, g: f"SELECT {g}, SUM({m}) AS total_{m} FROM {t} GROUP BY {g} ORDER BY total_{m} DESC;"),
        (r"Show records with (\w+) greater than zero, highest \1 first\.",
         lambda c: f"SELECT {key}, {c} FROM {t} WHERE {c} > 0 ORDER BY {c} DESC;"),
        (r"Find the total and largest recorded value of (\w+)\.",
         lambda c: f"SELECT SUM({c}) AS total, MAX({c}) AS largest FROM {t};"),
        (r"Show the number of payroll records by (\w+)\.",
         lambda g: f"SELECT {g}, COUNT(*) AS records FROM {t} GROUP BY {g};"),
        (r"Show total (\w+) and (\w+) by (\w+)\.",
         lambda a, b, g: f"SELECT {g}, SUM({a}) AS total_{a}, SUM({b}) AS total_{b} FROM {t} GROUP BY {g};"),
        (r"Show total (\w+) by (\w+) using only records with (\w+) greater than zero\.",
         lambda m, g, c: f"SELECT {g}, SUM({m}) AS total_{m} FROM {t} WHERE {c} > 0 GROUP BY {g};"),
        (r"Show monthly totals of (\w+) using Pay_Date\.",
         lambda m: f"SELECT substr(Pay_Date, 1, 7) AS month, SUM({m}) AS total_{m} FROM {t} GROUP BY month ORDER BY month;"),
        (r"Show total (\w+) by (\w+) and (\w+)\.",
         lambda m, a, b: f"SELECT {a}, {b}, SUM({m}) AS total_{m} FROM {t} GROUP BY {a}, {b};"),
        (r"Show total (\w+) by (\w+) for Project (\d+)\.",
         lambda m, g, p: f"SELECT {g}, SUM({m}) AS total_{m} FROM {t} WHERE Project = '{p}' GROUP BY {g};"),
    ]


# ---------------------------------------------------------------------
# Hints: three levels – what to think about, which tools, a skeleton.
# SQL hints are derived from the reference query; Excel hints by task type.
# ---------------------------------------------------------------------

SQL_KEYWORDS = ["SELECT", "FROM", "JOIN", "ON", "WHERE", "GROUP BY",
                "HAVING", "ORDER BY", "LIMIT"]


SQL_RESERVED = {"ON", "WHERE", "GROUP", "ORDER", "JOIN", "LEFT", "INNER",
                "HAVING", "LIMIT", "AS"}


def expand_aliases(sql):
    """Write full table names instead of aliases (songs s -> songs),
    so students see songs.name instead of s.name."""
    aliases = {}
    for table, alias in re.findall(r"\b(?:FROM|JOIN)\s+(\w+)\s+(\w+)\b", sql, re.I):
        if alias.upper() not in SQL_RESERVED:
            aliases[alias] = table
    for alias, table in sorted(aliases.items(), key=lambda kv: -len(kv[0])):
        sql = re.sub(rf"\b(FROM|JOIN)\s+{table}\s+{alias}\b", rf"\1 {table}", sql)
        sql = re.sub(rf"\b{alias}\.", f"{table}.", sql)
    return sql


def format_sql(sql):
    """One clause per line, so the solution is easy to read."""
    return re.sub(
        r"\s+\b(FROM|JOIN|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT)\b", r"\n\1", sql
    )


def sql_hints(sql):
    upper = sql.upper()
    tables = []
    for name in re.findall(r"(?:FROM|JOIN)\s+(\w+)", sql, re.I):
        if name not in tables:
            tables.append(name)

    steps = []
    if "JOIN" in upper:
        steps.append(
            f"You need columns from several tables ({', '.join(tables)}) – "
            "join them on their id columns."
        )
    else:
        steps.append(f"Everything you need is in the {tables[0]} table.")
    if "WHERE" in upper:
        steps.append("Keep only the rows that meet the condition in the question.")
    if "DISTINCT" in upper:
        steps.append("Each person/value should appear only once.")
    if "GROUP BY" in upper:
        group = "Then group the rows"
        if "HAVING" in upper:
            group += (" and keep only the groups that meet the condition – a "
                      "condition on a group, not on a single row")
        steps.append(group + ".")
    elif re.search(r"\b(COUNT|SUM|AVG|MIN|MAX)\(", upper):
        steps.append("The result is one row of summary values.")
    if "ORDER BY" in upper:
        steps.append("Finally sort the result as asked.")

    tools = []
    if "JOIN" in upper:
        tools.append("JOIN … ON")
    for word in ("WHERE", "GROUP BY", "HAVING"):
        if word in upper:
            tools.append(word)
    if "DISTINCT" in upper:
        tools.append("SELECT DISTINCT")
    for func in ("COUNT", "SUM", "AVG", "MIN", "MAX"):
        if func + "(" in upper:
            tools.append(func + "()")
    if "LIKE" in upper:
        tools.append("LIKE '%text%' (contains)")
    if "BETWEEN" in upper:
        tools.append("BETWEEN … AND …")
    if "-SUM(" in upper or "AMOUNT < 0" in upper:
        tools.append("refunds are negative amounts – flip the sign")
    if "ORDER BY" in upper:
        tools.append("ORDER BY … DESC" if " DESC" in upper else "ORDER BY")

    skeleton = []
    pattern = r"\b(SELECT DISTINCT|SELECT|FROM|JOIN|ON|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT)\b"
    parts = re.split(pattern, sql.rstrip(";"), flags=re.I)
    keyword = None
    for part in parts:
        if re.fullmatch(pattern, part, flags=re.I):
            keyword = part.upper()
            continue
        if keyword is None:
            continue
        if keyword in ("FROM", "JOIN"):
            skeleton.append(f"{keyword} {part.strip()}")
        elif keyword == "ON" and skeleton:
            skeleton[-1] += " ON …"
        else:
            skeleton.append(f"{keyword} …")
    return [" ".join(steps), "Use: " + ", ".join(tools) + ".",
            "\n".join(skeleton) + ";"]


def h(think, tools, skeleton):
    return [think, "Use: " + tools + ".", skeleton]


FILM_HINTS = [
    (r"Import the .*", lambda: h(
        "Excel guesses date and number formats from your computer's settings – US data (month/day, decimal point) can be read wrongly.",
        "Data → From Text/CSV (Power Query) and set the source locale, or Text to Columns with column data format MDY",
        "Data → Get Data → From Text/CSV → Transform → column type → Using Locale… → English (United States)")),
    (r"Show shooting permits in (.+), with the earliest start dates first\.", lambda b: h(
        "Two conditions on rows (event type and borough), then sort by start date.",
        "Filter (or FILTER) on EventType and Borough; Sort oldest to newest",
        f'=SORT(FILTER(Table, (Table[EventType]="Shooting Permit")*(Table[Borough]="{b}")), <StartDateTime column>, 1)')),
    (r"Find the number of shooting permits in (.+) and the number of other permits in that borough\.", lambda b: h(
        "Count rows with two conditions; 'other permits' = same borough, EventType is NOT Shooting Permit.",
        "COUNTIFS with \"<>\" for 'not equal'",
        f'=COUNTIFS(Table[Borough],"{b}",Table[EventType],"Shooting Permit")  and  =COUNTIFS(Table[Borough],"{b}",Table[EventType],"<>Shooting Permit")')),
    (r"Show shooting-permit counts by Category for (.+), with the largest counts first\.", lambda b: h(
        "Count shooting permits per Category, only for one borough.",
        "PivotTable (Rows = Category, Values = Count, Filters = Borough and EventType), sort descending",
        f"PivotTable → Filters: Borough = {b}, EventType = Shooting Permit → Rows: Category → Values: Count of EventID → Sort Z→A")),
    (r"Show permit counts by EventType and Category for (.+)\.", lambda b: h(
        "Count all permits by two fields at once, for one borough.",
        "PivotTable with two row fields (or rows + columns)",
        f"PivotTable → Filter: Borough = {b} → Rows: EventType, Category → Values: Count of EventID")),
    (r"Find the average duration in hours of shooting permits in (.+)\.", lambda b: h(
        "Duration is not a column – calculate it first: end minus start. Dates are stored in days, so multiply by 24.",
        "helper column + AVERAGEIFS",
        f'Hours: =([@EndDateTime]-[@StartDateTime])*24  then  =AVERAGEIFS(Table[Hours],Table[Borough],"{b}",Table[EventType],"Shooting Permit")')),
    (r"Show shooting permits in (.+) lasting longer than 24 hours, longest first\.", lambda b: h(
        "Calculate duration in hours, keep only shooting permits in the borough above 24 hours, sort by duration.",
        "helper column (End−Start)*24, FILTER, SORT descending",
        f'=SORT(FILTER(Table, (Table[EventType]="Shooting Permit")*(Table[Borough]="{b}")*(Table[Hours]>24)), <Hours column>, -1)')),
    (r"Count shooting permits in (.+) with BROADWAY anywhere in ParkingHeld, ignoring case\.", lambda b: h(
        "'Anywhere in the text' = wildcards on both sides; COUNTIFS ignores upper/lower case.",
        "COUNTIFS with \"*BROADWAY*\"",
        f'=COUNTIFS(Table[Borough],"{b}",Table[EventType],"Shooting Permit",Table[ParkingHeld],"*BROADWAY*")')),
    (r"Find the number of shooting permits that started in (\d{4})\.", lambda y: h(
        "A year is a date range: from 1 January to 31 December.",
        "COUNTIFS with two date conditions (or a YEAR() helper column)",
        f'=COUNTIFS(Table[EventType],"Shooting Permit",Table[StartDateTime],">="&DATE({y},1,1),Table[StartDateTime],"<"&DATE({int(y)+1},1,1))')),
    (r"Find the average lead time in days between EnteredOn and StartDateTime for shooting permits starting in (\d{4})\.", lambda y: h(
        "Lead time = start minus entered date (in days). Calculate it in a helper column, then average with conditions.",
        "helper column + AVERAGEIFS with a date range",
        f'LeadDays: =[@StartDateTime]-[@EnteredOn]  then  =AVERAGEIFS(Table[LeadDays],Table[EventType],"Shooting Permit",Table[StartDateTime],">="&DATE({y},1,1),Table[StartDateTime],"<"&DATE({int(y)+1},1,1))')),
    (r"Rank boroughs by the number of shooting permits starting in (\d{4})\.", lambda y: h(
        "Count shooting permits per borough for one year and sort from most to least.",
        "PivotTable (Rows = Borough) with a date filter, or COUNTIFS per borough + SORT",
        "PivotTable → Filters: EventType, StartDateTime (year) → Rows: Borough → Values: Count → Sort Z→A")),
    (r"Show permit counts by (\w+), with the largest counts first\.", lambda c: h(
        f"Count all permits per {c} and sort from most to least.",
        "PivotTable (or UNIQUE + COUNTIF), sort descending",
        f"PivotTable → Rows: {c} → Values: Count of EventID → Sort Z→A")),
    (r"Identify the most common (\w+) and show its record count\.", lambda c: h(
        f"Count records per {c} – the most common one has the highest count.",
        "PivotTable sorted descending, or COUNTIF + MAX",
        f"PivotTable → Rows: {c} → Values: Count → Sort Z→A → first row")),
    (r"Find the average lead time in days for permits lasting longer than (\d+) hours\.", lambda n: h(
        "Two helper columns: duration in hours and lead time in days; then average with one condition.",
        "helper columns + AVERAGEIFS",
        f'=AVERAGEIFS(Table[LeadDays],Table[Hours],">{n}")')),
    (r"Show permit counts by Borough and Country\.", lambda: h(
        "Count permits by two fields at once.",
        "PivotTable with two row fields (or Borough in rows, Country in columns)",
        "PivotTable → Rows: Borough → Columns: Country → Values: Count of EventID")),
]

CODES_HINTS = [
    (r"Create a column containing only the plant number .*", lambda: h(
        "Take the part after the dash (e.g. 19M or 3Mo) and remove the letters at the end.",
        "TEXTAFTER (or MID + FIND), SUBSTITUTE / LEFT, VALUE",
        '=VALUE(LEFT(TEXTAFTER([@EmployeeCode],"-"), LEN(TEXTAFTER([@EmployeeCode],"-")) - <number of letters>))')),
    (r"Create a column showing “Below (\d+)”.*", lambda n: h(
        "Use the extracted plant number (a number, not text!) and compare it with the limit.",
        "IF",
        f'=IF([@Plant]<{n},"Below {n}","{n} or above")')),
    (r"Create a column showing “1–5”.*", lambda: h(
        "Three groups – nest two conditions or use IFS.",
        "IFS (or nested IF)",
        '=IFS([@Plant]<=5,"1–5",[@Plant]<=10,"6–10",TRUE,"Above 10")')),
    (r"Count how many extracted plant numbers are from (\d+) to (\d+) inclusive\.", lambda a, b: h(
        "'Inclusive' means both limits count: >= and <=.",
        "COUNTIFS with two conditions on the same column",
        f'=COUNTIFS(Table[Plant],">={a}",Table[Plant],"<={b}")')),
    (r"Count how many extracted plant numbers are below 10.*", lambda: h(
        "Two counts – one for each group.",
        "COUNTIF (or a PivotTable on the group column)",
        '=COUNTIF(Table[Plant],"<10")  and  =COUNTIF(Table[Plant],">=10")')),
    (r"Show rows in the “10 or above” group.*", lambda: h(
        "Keep only the rows of one group and sort them by the plant number.",
        "FILTER + SORT (or Filter and Sort buttons)",
        '=SORT(FILTER(Table, Table[Group]="10 or above"), <Plant column>, 1)')),
    (r"Create a column containing everything after the dash in EmployeeCode\.", lambda: h(
        "Find the dash and take the text to its right.",
        "TEXTAFTER (or MID + FIND)",
        '=TEXTAFTER([@EmployeeCode],"-")')),
    (r"From the extracted suffix, create a column showing “Monthly”.*", lambda: h(
        "The pay-frequency letters start with M (monthly) or W (weekly).",
        "IF + ISNUMBER(SEARCH()) or RIGHT",
        '=IF(ISNUMBER(SEARCH("M",[@Suffix])),"Monthly","Weekly")')),
    (r"Show employee counts for the Monthly and Weekly groups.*", lambda: h(
        "Count rows per group in the new column.",
        "COUNTIF or a PivotTable",
        '=COUNTIF(Table[Frequency],"Monthly")')),
    (r"Show rows classified as (Monthly|Weekly) in the pay-frequency column\.", lambda f: h(
        "Keep only the rows of one group.",
        "FILTER (or the Filter button)",
        f'=FILTER(Table, Table[Frequency]="{f}")')),
    (r"Show Monthly and Weekly employee counts by extracted plant number.*", lambda: h(
        "Count by two fields: plant number and frequency.",
        "PivotTable (Rows = Plant, Columns = Frequency) or COUNTIFS",
        "PivotTable → Rows: Plant → Columns: Frequency → Values: Count")),
    (r"From the extracted suffix, create a column showing “One letter”.*", lambda: h(
        "Count the letters after the number – Mo/We have two, M/W one.",
        "IF + RIGHT / ISNUMBER(SEARCH(\"Mo\"))",
        '=IF(OR(RIGHT([@Suffix],2)="Mo",RIGHT([@Suffix],2)="We"),"Two letters","One letter")')),
    (r"Using the extracted suffix, show separate employee counts for pay-frequency codes M, Mo, W and We\.", lambda: h(
        "First get only the letters of the suffix, then count each code. Careful: \"M*\" would also count Mo.",
        "helper column with the letters + COUNTIF with exact text",
        '=COUNTIF(Table[Letters],"M")  … "Mo", "W", "We"')),
]

JOURNAL_HINTS = [
    (r"Add GLAccountName and AccountType.*", lambda: h(
        "The journal lines only have GLAccountNumber – look the name and type up in ChartOfAccounts.",
        "XLOOKUP (or VLOOKUP); check that both account numbers are the same type (text vs number)",
        "=XLOOKUP([@GLAccountNumber], ChartOfAccounts[GLAccountNumber], ChartOfAccounts[GLAccountName])")),
    (r"Add the business-unit name.*", lambda: h(
        "Look up the name by BusinessUnitID in the BusinessUnits sheet.",
        "XLOOKUP (or VLOOKUP)",
        "=XLOOKUP([@BusinessUnitID], BusinessUnits[BusinessUnitID], BusinessUnits[BusinessUnit])")),
    (r"Add the source description.*", lambda: h(
        "Look up the description by SourceID in the Source sheet.",
        "XLOOKUP (or VLOOKUP)",
        "=XLOOKUP([@SourceID], Source[SourceID], Source[Source])")),
    (r"Add the correct PreparerName.*", lambda: h(
        "Careful: some PreparerIDs mean a different person in each business unit. Look at PreparerInfo before you write the lookup.",
        "a lookup with two conditions (PreparerID AND BusinessUnitID); IDs with a single row apply to all units",
        "=XLOOKUP(1, (PreparerInfo[PreparerID]=[@PreparerID])*(PreparerInfo[BusinessUnitID]=[@BusinessUnitID]), PreparerInfo[PreparerName], <fallback lookup by PreparerID only>)")),
    (r"Show total (Debit|Credit|Amount) by (.+) for lines with a positive Debit.*", lambda m, g: h(
        f"First add the {g} to every line (lookup), then sum {m} per group – only lines with Debit > 0.",
        "PivotTable with a filter, or SUMIFS + SORT",
        f"PivotTable → Filter: Debit > 0 → Rows: {g} → Values: Sum of {m} → Sort Z→A")),
    (r"Show total (Debit|Credit|Amount) by (.+) using the enriched journal lines\.", lambda m, g: h(
        f"First add the {g} to every line (lookup), then sum {m} per group.",
        "PivotTable or SUMIFS",
        f"PivotTable → Rows: {g} → Values: Sum of {m}")),
    (r"Show the number of journal lines by (.+) using the enriched journal lines\.", lambda g: h(
        f"First add the {g} to every line (lookup), then count lines per group.",
        "PivotTable or COUNTIF",
        f"PivotTable → Rows: {g} → Values: Count of JENumber")),
]


def pay_hints(cols):
    reg, ot = cols["hours"]
    code_col = cols["code"]
    return [
        (r"Import the .*", lambda: FILM_HINTS[0][1]()),
        (r"Create a column containing the three-digit job code from (\w+)\.", lambda c: h(
            f"{c} looks like 14H002R or 15005: two digits of the year, maybe letters, then the three-digit code.",
            "MID / RIGHT, or remove the year and letters with TEXTAFTER / SUBSTITUTE; keep the code as text (002)",
            f'=MID([@{c}], <position after the year and letters>, 3)')),
        (r"Create a column showing “Below (\d+)” when the extracted job code is numerically.*", lambda n: h(
            "The job code is text (\"002\") – convert it to a number before comparing.",
            "IF + VALUE",
            f'=IF(VALUE([@JobCode])<{n},"Below {n}","{n} or above")')),
        (r"Using the extracted job code, show the number of records in codes.*", lambda: h(
            "Three ranges of the job code as numbers.",
            "COUNTIFS with two conditions per range (on a numeric job code column)",
            '=COUNTIFS(Table[JobNum],">=1",Table[JobNum],"<=4")  … 5–8, 9–12')),
        (r"Calculate total hours from (\w+) and (\w+)\.", lambda a, b: h(
            "A new column: the two hour columns added together.",
            "a calculated column in the table",
            f"=[@{a}]+[@{b}]")),
        (r"Using the calculated total hours, show records with more than 40 hours\.", lambda: h(
            "Use the new total-hours column as the condition.",
            "FILTER (or the Filter button: Number Filters → Greater Than)",
            "=FILTER(Table, Table[TotalHours]>40)")),
        (r"Calculate gross wages from .*", lambda: h(
            "Two new columns: wages = regular + overtime pay; hours = regular + overtime hours.",
            "calculated columns",
            f"=[@Reg_Pay]+[@OT_Pay]   and   =[@{reg}]+[@{ot}]")),
        (r"Using the calculated .*per hour\. Leave the result blank where total hours are zero\.", lambda: h(
            "Dividing by zero gives #DIV/0! – check the hours first.",
            "IF (or IFERROR)",
            '=IF([@TotalHours]=0,"",[@GrossWages]/[@TotalHours])')),
        (r"Calculate total employee cost from .*", lambda: h(
            "A new column adding all cost components.",
            "a calculated column (or SUM over the five columns)",
            "=[@Gross_Wages]+[@SocSec_Medicare]+[@FUTA]+[@SUTA]+[@Work_Comp]")),
        (r"Find the earliest and latest Pay_Date\.", lambda: h(
            "Dates are numbers in Excel – the earliest is the smallest. Make sure they were imported as dates, not text.",
            "MIN and MAX",
            "=MIN(Table[Pay_Date])   =MAX(Table[Pay_Date])")),
        (r"Show total (\w+) by (\w+), largest totals first\.", lambda m, g: h(
            f"Sum {m} per {g} and sort from largest.",
            "PivotTable (or UNIQUE + SUMIFS + SORT)",
            f"PivotTable → Rows: {g} → Values: Sum of {m} → Sort Z→A")),
        (r"Show records with (\w+) greater than zero, highest \1 first\.", lambda c: h(
            f"Keep rows where {c} > 0, then sort by it.",
            "SORT(FILTER()) or Filter + Sort",
            f"=SORT(FILTER(Table, Table[{c}]>0), <{c} column>, -1)")),
        (r"Find the total and largest recorded value of (\w+)\.", lambda c: h(
            "Two summary numbers over the whole column.",
            "SUM and MAX",
            f"=SUM(Table[{c}])   =MAX(Table[{c}])")),
        (r"Show the number of payroll records by (\w+)\.", lambda g: h(
            f"Count rows per {g}. Check for blank values.",
            "PivotTable or COUNTIF",
            f"PivotTable → Rows: {g} → Values: Count")),
        (r"Show total (\w+) and (\w+) by (\w+)\.", lambda a, b, g: h(
            f"Two sums per {g}.",
            "PivotTable with two value fields (or SUMIFS)",
            f"PivotTable → Rows: {g} → Values: Sum of {a}, Sum of {b}")),
        (r"Show total (\w+) by (\w+) using only records with (\w+) greater than zero\.", lambda m, g, c: h(
            f"Sum {m} per {g}, but only rows with {c} > 0.",
            "SUMIFS, or a PivotTable with a value filter on the source",
            f'=SUMIFS(Table[{m}],Table[{g}],<value>,Table[{c}],">0")')),
        (r"Show monthly totals of (\w+) using Pay_Date\.", lambda m: h(
            "Group dates by month.",
            "PivotTable with Pay_Date grouped by Months (or a helper column =TEXT(date,\"yyyy-mm\") + SUMIFS)",
            f"PivotTable → Rows: Pay_Date → Group → Months → Values: Sum of {m}")),
        (r"Show total (\w+) by (\w+) and (\w+)\.", lambda m, a, b: h(
            f"Sum {m} by two fields.",
            "PivotTable with two row fields (or rows + columns)",
            f"PivotTable → Rows: {a}, {b} → Values: Sum of {m}")),
        (r"Show total (\w+) by (\w+) for Project (\d+)\.", lambda m, g, pr: h(
            f"Sum {m} per {g}, only for one project. Careful: Project is a code (text).",
            "PivotTable with a Project filter, or SUMIFS",
            f'PivotTable → Filter: Project = {pr} → Rows: {g} → Values: Sum of {m}')),
    ]


NOTES = {
    "pcards": "Purchases = positive Amount, refunds = negative Amount; cardholder = FullName.",
    "film": "Shooting permits = EventType 'Shooting Permit'; duration = EndDateTime − StartDateTime; lead time = StartDateTime − EnteredOn.",
    "pay15": "Job code = the three digits after the year and letters in Job (14H002R → 002); total hours = Reg_Hrs + OT_Hrs; gross wages = Reg_Pay + OT_Pay.",
    "pay16": "Job code = the three digits after the year and letters in Project (16H004SG → 004); total hours = Hours + OT_Hours. 68 records have no employee – they appear as (blank).",
    "journal": "PreparerIDs 101 and 102 mean a different person in each business unit, so they are matched on PreparerID + BusinessUnitID; the other PreparerIDs have one person for all units. Totals of empty groups are 0.",
    "codes": "After the dash: digits = plant; M/Mo = Monthly, W/We = Weekly.",
    "songs": None,
    "movies": "Each person is counted once by id (different people can share a name).",
}


SQLITE_NOTE = (
    "SQLite shows more decimal places – values here are rounded "
    "(use ROUND(value, 2) to compare). LIKE ignores upper/lower case."
)


def match(templates, prompt):
    for pattern, build in templates:
        m = re.fullmatch(pattern, prompt.strip())
        if m:
            return build, m.groups()
    return None, None


def fmt(value):
    if value is None:
        return "(blank)"
    if isinstance(value, float):
        return round(value, 4) if abs(value) < 1 else round(value, 2)
    return value


def run(db, sql):
    cursor = db.execute(sql)
    columns = [d[0] for d in cursor.description]
    rows = cursor.fetchall()
    result = {
        "columns": columns,
        "row_count": len(rows),
        "rows": [[fmt(v) for v in row] for row in rows[:PREVIEW_ROWS]],
    }
    if len(rows) == 1:
        result["values"] = {c: fmt(v) for c, v in zip(columns, rows[0])}
    return result


def schema(db, tables=None):
    lines = []
    names = tables or [
        r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
    ]
    for name in names:
        cols = [
            r[1] for r in db.execute(f'PRAGMA table_info("{name}")')
            if r[1] != "job_code_text"  # helper column, not in the file
        ]
        lines.append(f"{name}({', '.join(cols)})")
    return "\n".join(lines)


# 148 lines have a preparer whose business unit is not in PreparerInfo:
# both ways of handling them are accepted.
PREPARER_OPTIONS = (
    ("Option 1 – ID and business unit; where that has no match, the ID alone",
     "je_x"),
    ("Option 2 – always ID and business unit: 148 lines stay without a name "
     "(#N/A in Excel, shown as blank)", "je_strict"),
)

EXCEL_SCHEMA_TABLES = {
    "film": ["film"],
    "pay15": ["pay15"],
    "pay16": ["pay16"],
    "journal": ["je", "coa", "bu", "src", "prep"],
    "codes": ["codes3"],
}
EXCEL_SHEET_NAMES = {
    "je": "JELineItems", "coa": "ChartOfAccounts", "bu": "BusinessUnits",
    "src": "Source", "prep": "PreparerInfo", "film": "NYC_Film_Permits",
    "pay15": "2015 payroll", "pay16": "2016 payroll", "codes3": "Case 3 data",
}


def main():
    questions = json.loads((BASE / "questions.json").read_text(encoding="utf-8"))
    excel_db = load_excel_db()
    sql_dbs = {k: sqlite3.connect(f"file:{p}?mode=ro", uri=True) for k, p in SQL_DBS.items()}

    schemas = {k: schema(db) for k, db in sql_dbs.items()}
    for dataset, tables in EXCEL_SCHEMA_TABLES.items():
        text = schema(excel_db, tables)
        for table, sheet in EXCEL_SHEET_NAMES.items():
            text = re.sub(rf"^{table}\(", f"{sheet}(", text, flags=re.M)
        schemas[dataset] = text

    hint_templates = {
        "film": FILM_HINTS, "codes": CODES_HINTS, "journal": JOURNAL_HINTS,
        "pay15": pay_hints({"hours": ("Reg_Hrs", "OT_Hrs"), "code": "Job"}),
        "pay16": pay_hints({"hours": ("Hours", "OT_Hours"), "code": "Project"}),
    }

    templates = {
        "songs": SONGS, "movies": MOVIES, "chinook": CHINOOK, "pcards": PCARDS,
        "film": FILM_T, "codes": CODES_T, "journal": JOURNAL_T,
        "pay15": pay_templates("pay15_x", {"hours": ("Reg_Hrs", "OT_Hrs"),
                                           "key": "Pay_Date, Emp_No, Job"}),
        "pay16": pay_templates("pay16_x", {"hours": ("Hours", "OT_Hours"),
                                           "key": "Project, Employee_Number"}),
    }

    answers, missing = {}, []
    for question in questions:
        qid, dataset = question["id"], question["fileId"]
        build, groups = match(templates[dataset], question["prompt"])
        if build is None and groups is None:
            missing.append((qid, question["prompt"]))
            continue
        entry = {"note": NOTES.get(dataset), "dataset": dataset}
        if dataset in hint_templates:
            hint_build, hint_groups = match(hint_templates[dataset], question["prompt"])
            if hint_build is None:
                missing.append((qid, "HINT: " + question["prompt"]))
            else:
                entry["hints"] = hint_build(*hint_groups)
        if build is None:
            entry["kind"] = "open"
            entry["note"] = (
                "Open question – there is no single result. Check that you "
                "handled the date format (month/day order) and the decimal "
                "separator when importing."
            )
            answers[qid] = entry
            continue

        sql = build(*groups)
        if dataset in SQL_DBS:
            sql = expand_aliases(sql)
            entry["note"] = " ".join(n for n in (entry["note"], SQLITE_NOTE) if n)
            entry.update(run(sql_dbs[dataset], sql))
            entry["solution_sql"] = format_sql(sql)
            entry["hints"] = sql_hints(sql)
        elif dataset == "codes":
            entry.update(run(excel_db, sql.replace("{t}", "codes3_x")))
        elif dataset == "journal" and "PreparerName" in sql:
            entry["variants"] = []
            for label, table in PREPARER_OPTIONS:
                result = run(excel_db, sql.replace("je_x", table))
                result["label"] = label
                entry["variants"].append(result)
        else:
            entry.update(run(excel_db, sql))
        entry["kind"] = "result"
        answers[qid] = entry

    if missing:
        print("No template for:", *missing, sep="\n  ")
        sys.exit(1)

    answers["_schemas"] = schemas
    out = BASE / "reference_answers.json"
    out.write_text(json.dumps(answers, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(answers) - 1} reference answers to {out.name}")


if __name__ == "__main__":
    main()
