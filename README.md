# WorkMesh AI — Snowflake Edition

A Snowflake-first skill and service marketplace prototype for the DrishtiConn / MITS Gwalior hackathon. **Snowflake is the required operational database** for worker profiles, bookings and reviews. Snowflake Cortex provides optional live AI ranking and Trust Brief generation.

## What's included

- Marketplace overview and Snowflake-backed metrics.
- Natural-language worker discovery with deterministic hard filters and ranking.
- Optional Snowflake Cortex Chat Completions for model-generated ranking and explanations.
- Worker profile create, edit, delete and search.
- Booking creation and status management.
- Customer reviews with aggregate profile rating updates.
- Analytics queried from a Snowflake view.
- CSV import/export and JSON backup/restore.
- First-run in-app Snowflake configuration wizard.
- Mac launcher that uses Python 3.12 to avoid PyArrow wheel/build problems on very new Python versions.

## 1. Requirements

- macOS Apple Silicon or Intel, Windows, or Linux.
- Python **3.12** recommended (the included Mac launcher will try to install it with Homebrew if it is missing).
- Snowflake account with permission to create or use the database, schema, warehouse, tables and sequences.
- Snowflake username and active Programmatic Access Token (PAT).
- Cortex model access enabled in the Snowflake account/region to use live AI features.

## 2. Easiest setup on Mac

1. Download and extract `WorkMesh_AI_Ready.zip`.
2. Open the extracted `WorkMesh_AI_Ready` folder.
3. Double-click `start_workmesh.command` (or run `./run_mac_linux.sh` from Terminal inside that folder).
4. The launcher selects Python 3.12, creates `.venv312`, installs dependencies and starts Streamlit.
5. Open the local URL shown in Terminal, normally `http://localhost:8501`.
6. On first launch, enter Snowflake account, login user and PAT in the **in-app setup form**. Settings are saved in the `.env` file beside `app.py`.

If macOS blocks the `.command` file, right-click it and choose **Open**. Alternatively, open Terminal in the project folder and run:

```bash
chmod +x run_mac_linux.sh
./run_mac_linux.sh
```

If Homebrew is not installed and the launcher cannot find Python 3.12, install Homebrew from https://brew.sh, then run `brew install python@3.12` and launch again.

## 3. Create the Snowflake database objects

Before connecting the app for the first time:

1. Sign in to Snowsight.
2. Open a SQL Worksheet.
3. Open `snowflake_setup.sql` from this project, paste the full script, and run it using a role with permission to create the warehouse, database, schema, tables, sequences and view.
4. Confirm the final query returns `WORKMESH_AI_READY`.

The script creates:

- Warehouse `WORKMESH_WH` (X-Small, auto-suspend 60 seconds).
- Database and schema `WORKMESH_DB.PUBLIC`.
- Tables `WORKERS`, `BOOKINGS`, `REVIEWS`.
- Sequences for primary identifiers.
- View `WORKER_MARKETPLACE_METRICS`.

Use the same role for the app if permitted. Otherwise, grant the application role `USAGE` on the warehouse, database, schema and sequences, plus `SELECT`, `INSERT`, `UPDATE`, `DELETE` on the tables and `SELECT` on the view. Update the optional `SNOWFLAKE_ROLE` setting accordingly.

## 4. Configure Snowflake

On first launch, the setup screen collects:

- **Account identifier or host**: e.g. `org-account` or `org-account.snowflakecomputing.com` (with or without `https://`).
- **Snowflake login name**: the account user associated with the PAT.
- **PAT**: active Programmatic Access Token.
- Warehouse/database/schema and optional role.
- Cortex model and live Cortex toggle.

The setup form writes to `.env` next to `app.py`; the app reloads it automatically. Do not commit `.env`, upload it, or share screenshots containing the PAT. `.gitignore` excludes it.

You may also create `.env` manually from `.env.example` and fill in the values. Do not leave example or placeholder values in the required fields.

## 5. Run manually

### macOS / Linux

```bash
python3.12 -m venv .venv312
source .venv312/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

### Windows

```powershell
py -3.12 -m venv .venv312
.venv312\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

## 6. Cortex AI

The app uses the hackathon-specified endpoint:

```text
POST https://<account-identifier>.snowflakecomputing.com/api/v2/cortex/v1/chat/completions
Authorization: Bearer <PAT>
X-Snowflake-Authorization-Token-Type: PROGRAMMATIC_ACCESS_TOKEN
Content-Type: application/json
```

The initial model setting is `openai-gpt-5`. Model availability varies by account and region; use a model enabled for your Snowflake account. The user query first goes through structured filters. Only eligible candidate records (without phone/email) are sent to Cortex. Cortex output is an explanation/ranking aid; profile fields and source reviews remain the evidence.

Database reads/writes do not depend on Cortex being enabled. If Cortex is unavailable, the deterministic shortlist remains visible and the app shows the API error.

## 7. Demo flow

1. Show the Overview and Snowflake status.
2. Show worker records stored in `WORKMESH_DB.PUBLIC.WORKERS`.
3. Search: `Reliable verified electrician in Gwalior under ₹500/hr with high ratings`.
4. Show deterministic hard filters and ranking.
5. Show the Snowflake Cortex ranking and evidence-based Trust Brief.
6. Create a booking and verify the row in `BOOKINGS`.
7. Add a review and verify `REVIEWS` plus the aggregate rating on `WORKERS`.
8. Open `WORKER_MARKETPLACE_METRICS` in Snowsight.

## 8. Tests

Run offline tests (these do not require your Snowflake account):

```bash
python -m unittest discover -s tests -v
```

These tests verify configuration parsing, Snowflake connector parameter construction, Cortex REST request construction, CSV validation and local matching logic. A true live integration check requires a real Snowflake account, active PAT, role grants, warehouse and Cortex model permissions.

## 9. Troubleshooting

- **Python/PyArrow build error:** use Python 3.12 and run `./run_mac_linux.sh`. Do not use Python 3.15 for this environment yet; the Arrow wheel required by Streamlit may not be available for that Python version.
- **Snowflake configuration form appears:** fill all three required fields: account, user and PAT. The PAT is not the Snowflake password.
- **Object does not exist:** run `snowflake_setup.sql` in Snowsight and confirm database/schema names match `.env`.
- **Warehouse not authorized:** grant `USAGE` on `WORKMESH_WH` to the configured role.
- **Insufficient privileges:** grant access to database, schema, tables, sequences and view; check `SNOWFLAKE_ROLE`.
- **Authentication error:** verify that the PAT is active, belongs to `SNOWFLAKE_USER`, and PAT authentication is enabled by account policy.
- **Cortex request fails while DB works:** verify model availability and Cortex permissions. Choose another model enabled for your account in `.env` or the app sidebar.
- **Streamlit port is occupied:** run `python -m streamlit run app.py --server.port 8502` and open `http://localhost:8502`.

## 10. Trust and production limitations

- `Verified=Yes` is a directory field, not independent identity or credential verification.
- Reviews are user-provided statements and are not independently validated.
- The matching score is a demo heuristic, not a validated prediction of worker quality.
- This is a hackathon prototype, not a production marketplace. Authentication, customer/worker roles, payment collection, dispute handling, SMS/email delivery, independent identity checks and public deployment hardening are not included.

## Project files

```text
WorkMesh_AI_Ready/
├── app.py
├── database.py
├── matching.py
├── snowflake_api.py
├── data_utils.py
├── workers.csv
├── snowflake_setup.sql
├── requirements.txt
├── .env.example
├── .python-version
├── start_workmesh.command
├── run_mac_linux.sh
├── run_windows.bat
└── tests/test_core.py
```
