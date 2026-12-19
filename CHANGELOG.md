# Changelog

## 1.2.0 — Mac setup and Snowflake connection hardening

- Added an in-app Snowflake setup wizard that saves credentials to the project-local `.env` file.
- Improved missing/placeholder credential detection and account host normalization.
- Explicitly set the Python Connector authenticator to `PROGRAMMATIC_ACCESS_TOKEN`.
- Added a macOS launcher that uses Python 3.12 and creates a clean `.venv312` environment to avoid Python 3.15 / PyArrow wheel-build failures.
- Removed the unnecessary Snowflake connector Pandas extra.
- Added first-run setup and troubleshooting instructions.

## 1.1.0 — Snowflake-first hackathon build

- Replaced SQLite persistence with Snowflake as the mandatory system of record.
- Added Snowflake connector PAT authentication and Snowflake-native CRUD for workers, bookings and reviews.
- Added first-run seed loading from `workers.csv` into an empty Snowflake WORKERS table.
- Added Snowflake setup SQL for a warehouse, database, schema, sequences, tables and an analytics view.
- Changed search flow so Cortex AI ranking and Trust Brief generation run automatically after the eligible candidate shortlist is created (when enabled).
- Excluded worker phone/email fields from Cortex prompts.
- Added Snowflake connection information and row counts to the Data & Settings page.
- Updated setup, architecture, troubleshooting and demo documentation for a Snowflake-only deployment.
- Added PAT token-type header to Cortex REST calls and support for account identifiers without typing the Snowflake hostname.

## 1.0.0 — Initial marketplace prototype

- Added worker profile management, bookings, reviews, analytics, CSV import/export and JSON backup/restore.
- Added transparent candidate shortlisting and Snowflake Cortex integration.
