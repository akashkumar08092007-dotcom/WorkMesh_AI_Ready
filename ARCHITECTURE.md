# WorkMesh AI — Snowflake Architecture

## Core design principle

Snowflake is mandatory and is the source of truth. There is no SQLite or local persistence path in the application.

## Request and data flow

1. Streamlit first shows an in-app configuration wizard if account/user/PAT settings are absent or still placeholders. Settings are saved to the `.env` file beside `app.py` with owner-only file permissions where supported.
2. Streamlit connects through the Snowflake Python Connector using `authenticator=PROGRAMMATIC_ACCESS_TOKEN`, the PAT, login user, warehouse, database and schema.
3. Startup verifies the prepared WorkMesh tables and seeds `WORKERS` from `workers.csv` only when the Snowflake table is empty.
4. Worker profiles, bookings and review records are read from and written to `WORKMESH_DB.PUBLIC.WORKERS`, `BOOKINGS` and `REVIEWS`.
5. When a user submits a natural-language request, the app extracts explicit constraints and applies hard filters to worker rows retrieved from Snowflake.
6. Only eligible candidate rows are sent to Snowflake Cortex Chat Completions. Phone/email fields are removed from the AI prompt.
7. Cortex returns the AI ranking, fit explanation, evidence-based Trust Brief and cautions.
8. Aggregated market metrics can be inspected from the Snowflake `WORKER_MARKETPLACE_METRICS` view.

## Snowflake objects

- `WORKERS`: worker directory, profile, rate, aggregate rating, availability and directory verification flag.
- `BOOKINGS`: customer service requests, schedule, price and state.
- `REVIEWS`: individual customer ratings and comments.
- `WORKERS_SEQ`, `BOOKINGS_SEQ`, `REVIEWS_SEQ`: unique numeric IDs.
- `WORKER_MARKETPLACE_METRICS`: city / skill aggregations queried directly by the Analytics tab.

## Snowflake services and interfaces

- Data plane: `snowflake-connector-python` using `authenticator=PROGRAMMATIC_ACCESS_TOKEN` and PAT authentication.
- AI plane: Snowflake Cortex REST endpoint `/api/v2/cortex/v1/chat/completions` using the same PAT.
- UI: Streamlit, run locally for the hackathon demo.

## Trust and security boundaries

- Explicit user filters are applied before Cortex. Cortex cannot reintroduce candidates excluded by hard constraints.
- The model is instructed to use only supplied records and not fabricate workers, qualifications, verification, ratings, job counts or review statements.
- Directory verification is labeled as a data flag, not third-party verified identity proof.
- Contact fields are not included in the Cortex prompt.
- Credentials are read from `.env` or Streamlit secrets and are never inserted into WorkMesh tables.

## Operational boundary

This is a hackathon prototype. It is not yet a multi-user production service. Production would require authentication and role-based access, audit logs, privacy/retention controls, input moderation, monitoring, backups, and a deployed UI with managed secrets.
