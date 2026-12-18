# Patient AI Chatbot: database and data-access layer

This package contains the finished data layer for the hospital patient chatbot.
The next piece of work is the FastAPI chat backend (login, `/chat` endpoint, LLM, UI).

## Project rules (must hold in every later step)

1. The hospital database is the only place patient data lives.
2. The bot is read-only: it can fetch data and never write, update or delete.
3. No ChromaDB or any other vector store, cache file or chat transcript that contains patient data.
4. No training or fine-tuning of any LLM on patient data.
5. `patient_id` always comes from the verified login session, never from the user's message and never from the LLM.
6. The bot explains and guides. It does not diagnose or prescribe. Urgent symptoms or critical values lead to "contact your doctor or go to the hospital now".

## What is in this folder

| File | Purpose |
|---|---|
| `synthetic_dataset_hospital_dw.sql` (in `../airc_updated dataset/`) | Full dump of the `hospital_dw` database (structure, data, indexes, row-level security policies, grants) |
| `connection.py` | `get_connection(patient_id)`: opens a connection as the read-only role `chatbot_ro` and sets the patient for that connection |
| `tools.py` | `get_patient_profile`, `get_health_measurements`, and `get_patient_context(patient_id)` which returns both together |
| `test_isolation.py` | Five pytest tests that prove the security behaviour |
| `try_connection.py`, `try_tools.py` | Small scripts to run by hand and look at the output |
| `requirements.txt` | Python libraries |

## What the database contains

- Database `hospital_dw`, loaded from `synthetic_dataset_hospital_dw.sql` (dumped 2026-12-17). `patient_id` is TEXT, for example `P000001`.
- `patients`: 278,701 rows. Profile (age, gender, education, employment, family history), condition flags and `source_dataset` (`diabetes` 93,844, `hypertension` 174,982, `heart` 9,875). A `password` column is added after loading by `add_passwords.sql`.
- `health_measurements`: 278,728 visits, each with a `visit_date` (2025-01 to 2026-12). Most patients have one visit; a few have several (for example `P017558`). `get_health_measurements` returns the newest visit first.
- Which readings are filled depends on `source_dataset`; empty fields are dropped before they reach the model:
  - diabetes: BMI, smoking, HbA1c, glucose
  - heart: BMI, smoking, glucose, total cholesterol, triglycerides, a single blood pressure value (`blood_pressure_mmhg`, the top number), CRP, homocysteine, sleep, activity, stress, sugar intake
  - hypertension: BMI, smoking, glucose, full lipid panel, systolic/diastolic blood pressure, heart rate, sleep, activity, stress, alcohol and salt intake (no unit in the source, so these are never labelled high or low)
- Read-only role `chatbot_ro`: SELECT only on those two tables, `default_transaction_read_only = on`, `statement_timeout = 5s`.
- Row-Level Security on both tables. The policy only shows rows where `patient_id` equals the setting `app.patient_id`. If the setting is missing, no rows are returned.
- Indexes on `health_measurements(patient_id)` and `(patient_id, visit_date)`.
- Reading labels in `app.py` (`assess`) use common adult ranges. Some patients in the diabetes source are children, so these labels need clinician review before real use.

### Loading a new dump over an existing database

Load into a staging database, add passwords, then swap, so the running database is never half-loaded:

```
psql -d postgres -c "CREATE DATABASE hospital_dw_new;"
psql -d hospital_dw_new -f synthetic_dataset_hospital_dw.sql
psql -d hospital_dw_new -f add_passwords.sql
psql -d postgres -c "ALTER DATABASE hospital_dw RENAME TO hospital_dw_old;" -c "ALTER DATABASE hospital_dw_new RENAME TO hospital_dw;"
```

## Setup on a new machine (Windows)

1. Install PostgreSQL 18 (the dump was made with 18; older psql versions may fail on the `\restrict` lines at the top of the file) and Python 3.12 or newer.
2. Create the role and database. Choose your own password for `chatbot_ro`:

```
psql -U postgres -c "CREATE ROLE chatbot_ro LOGIN PASSWORD 'choose_a_password';"
psql -U postgres -c "CREATE DATABASE hospital_dw;"
psql -U postgres -d hospital_dw -f synthetic_dataset_hospital_dw.sql
psql -U postgres -d hospital_dw -f add_passwords.sql
psql -U postgres -d hospital_dw -c "ALTER ROLE chatbot_ro SET default_transaction_read_only = on;"
psql -U postgres -d hospital_dw -c "ALTER ROLE chatbot_ro SET statement_timeout = '5s';"
```

The role must be created before the dump is loaded, because the dump contains GRANT statements for it. The two ALTER ROLE settings are not part of the dump, so they are run separately.

3. Create a virtual environment and install the libraries (PowerShell):

```
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell blocks the activate script, use Command Prompt and run `venv\Scripts\activate` instead.

4. Set the password for this terminal only and run the tests:

```
$env:DB_PASSWORD = "the_password_you_chose"
pytest -v
```

`21 passed` means the database, the role and the security rules are working on your machine.

## How to use the data layer from FastAPI

```python
from tools import get_patient_context

context = get_patient_context(patient_id)   # patient_id from the verified login
# returns {"profile": {...}, "measurements": [...]}  or None if the patient does not exist
```

Pass `context` to the LLM as the only source of facts for that one request.

## Rules for the FastAPI part

- Take `patient_id` only from the verified login token (for example a JWT). Never take it from the request body, the chat text or the LLM output.
- Call `get_patient_context(patient_id)` once per request. `get_connection` opens a fresh connection and sets the patient for the whole connection, so do not pool or reuse connections between patients. Doing so could leak one patient's setting to the next request.
- The password comes from the environment variable `DB_PASSWORD`. Do not put it in code, logs or git. Host and port are fixed to `localhost:5432` in `connection.py`; change them there if the database moves.
- Do not store chat text or patient data anywhere (no files, no vector store, no logs with content). Log only metadata such as who, when and which function was called. Keep short-term chat history in server memory and delete it when the session ends.
- Use an LLM service with zero data retention, or a model hosted inside the hospital network. No training on patient data.
- Keep the model away from SQL. It receives the fetched context and nothing else.

## Draft system prompt for the LLM

```
You are a patient-guidance assistant.
Use ONLY the patient data provided in this request. Never invent values.
For every fact, say which record it comes from (for example "from your measurement record").
Explain in simple language. Do not diagnose and do not prescribe medicines.
If values look critical or the patient describes urgent symptoms, tell them to contact
their doctor or go to the hospital immediately.
If the data needed to answer is missing, say that no record was found.
```

## Known limits and what comes next

- Only the CSV-derived tables exist. PDF and image reports (OCR, file storage in hospital-controlled storage, a `report_files` table, human review of low-confidence OCR) come later.
- Analysis of a newly uploaded report should be processed in memory only and compared with the history fetched through `get_patient_context`.
- Still to do: chat backend, login (OTP or hospital login), chat UI with a visible "guidance, not medical advice" notice, rate limiting, safety testing (cross-patient requests, prompt injection, hallucination checks, emergency phrases, a check that no patient text is persisted), and a review of DPDP Act 2023 consent and data-handling requirements.

## Handling of the data

`synthetic_dataset_hospital_dw.sql` contains the full dataset. Share it only with people allowed to see it, keep it out of git and public folders, and delete copies when work is finished.
