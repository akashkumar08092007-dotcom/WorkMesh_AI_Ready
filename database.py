"""Snowflake-backed persistence layer for WorkMesh AI.

Snowflake is the system of record. No local database fallback is used.
"""
from __future__ import annotations

import os
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")

WORKER_COLUMNS = [
    "worker_id", "Name", "Skill", "City", "Rate_INR_hr", "Rating",
    "Completed_Jobs", "Verified", "Reviews", "Base_Reviews", "Review_Count", "Bio",
    "Phone", "Email", "Availability", "Created_At",
]


def _setting(name: str, default: str = "") -> str:
    """Read settings from Streamlit secrets, this project's .env, then process environment.

    Reading .env here (rather than relying on Streamlit's working directory) makes
    launching from Finder, Terminal, or another directory behave consistently.
    """
    try:
        import streamlit as st
        secrets = st.secrets
        if name in secrets and str(secrets[name]).strip():
            return str(secrets[name]).strip()
    except Exception:
        pass
    try:
        from dotenv import dotenv_values
        value = str(dotenv_values(BASE_DIR / ".env").get(name) or "").strip()
    except Exception:
        value = ""
    if value:
        return value
    return os.getenv(name, default).strip()


def _identifier(name: str, value: str) -> str:
    value = value.strip()
    if not IDENTIFIER_RE.fullmatch(value):
        raise ValueError(f"Invalid Snowflake {name}: {value!r}. Use letters, numbers and underscores; start with a letter or underscore.")
    return value.upper()


def get_config() -> dict[str, str]:
    account = _setting("SNOWFLAKE_ACCOUNT")
    account = re.sub(r"^https?://", "", account, flags=re.I).strip().rstrip("/")
    account = account.split("/", 1)[0]
    account = re.sub(r"\.snowflakecomputing\.com$", "", account, flags=re.I)
    user = _setting("SNOWFLAKE_USER")
    pat = _setting("SNOWFLAKE_PAT")
    warehouse = _identifier("warehouse", _setting("SNOWFLAKE_WAREHOUSE", "WORKMESH_WH"))
    database = _identifier("database", _setting("SNOWFLAKE_DATABASE", "WORKMESH_DB"))
    schema = _identifier("schema", _setting("SNOWFLAKE_SCHEMA", "PUBLIC"))
    role = _setting("SNOWFLAKE_ROLE")
    def is_placeholder(value: str, kind: str) -> bool:
        normalized = value.strip().lower()
        if not normalized:
            return True
        common = {"your_actual_account", "your_actual_username", "your_actual_pat",
                  "org-account", "your-org-your-account", "your_snowflake_login_name",
                  "your_programmatic_access_token", "your-pat", "your-login-name"}
        if normalized in common:
            return True
        if kind in {"user", "pat"} and normalized.startswith(("your_", "your-", "<", "replace_")):
            return True
        return False

    missing = []
    if is_placeholder(account, "account"):
        missing.append("SNOWFLAKE_ACCOUNT")
    if is_placeholder(user, "user"):
        missing.append("SNOWFLAKE_USER")
    if is_placeholder(pat, "pat"):
        missing.append("SNOWFLAKE_PAT")
    if missing:
        raise RuntimeError("Snowflake configuration is incomplete or still contains example values. Set: " + ", ".join(missing) + ". Use the in-app Snowflake setup form or edit the .env file beside app.py.")
    if any(ch.isspace() for ch in account) or not re.fullmatch(r"[A-Za-z0-9_.-]+", account):
        raise ValueError("SNOWFLAKE_ACCOUNT must be an account identifier or account host, without spaces.")
    return {"account": account, "user": user, "token": pat, "warehouse": warehouse,
            "database": database, "schema": schema, "role": role}


def _fq(name: str) -> str:
    cfg = get_config()
    return f'{cfg["database"]}.{cfg["schema"]}.{_identifier("object", name)}'


@contextmanager
def get_connection() -> Iterator[Any]:
    """Open a Snowflake connector session with PAT authentication."""
    try:
        import snowflake.connector
    except ImportError as exc:
        raise RuntimeError("Snowflake connector is not installed. Run: python -m pip install -r requirements.txt") from exc
    cfg = get_config()
    params: dict[str, Any] = {
        "account": cfg["account"], "user": cfg["user"], "token": cfg["token"],
        "authenticator": "PROGRAMMATIC_ACCESS_TOKEN",
        "warehouse": cfg["warehouse"], "database": cfg["database"], "schema": cfg["schema"],
        "login_timeout": 30, "connect_timeout": 20, "query_timeout": 60,
        "application": "WORKMESH_AI_HACKATHON",
    }
    if cfg["role"]:
        params["role"] = cfg["role"]
    conn = snowflake.connector.connect(**params)
    conn.autocommit(False)
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        conn.close()


def _cursor_rows(cursor: Any) -> list[dict[str, Any]]:
    names = [col[0] for col in (cursor.description or [])]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _frame(cursor: Any) -> pd.DataFrame:
    columns = [col[0] for col in (cursor.description or [])]
    rows = cursor.fetchall()
    return pd.DataFrame(rows, columns=columns)


def _next_id(cursor: Any, sequence: str) -> int:
    cursor.execute(f"SELECT {_fq(sequence)}.NEXTVAL")
    return int(cursor.fetchone()[0])


def init_db(seed_csv: str | Path | None = None) -> None:
    """Verify the prepared Snowflake schema and seed only if WORKERS is empty.

    Provisioning is intentionally performed with snowflake_setup.sql by an
    administrator; the runtime app role only needs DML/USAGE privileges.
    """
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            # These reads also provide a clear error if the one-time SQL setup was skipped.
            cur.execute(f"SELECT COUNT(*) FROM {_fq('WORKERS')}")
            count = int(cur.fetchone()[0])
            cur.execute(f"SELECT COUNT(*) FROM {_fq('BOOKINGS')}")
            cur.fetchone()
            cur.execute(f"SELECT COUNT(*) FROM {_fq('REVIEWS')}")
            cur.fetchone()
        finally:
            cur.close()
    if count == 0:
        csv_path = Path(seed_csv) if seed_csv else BASE_DIR / "workers.csv"
        if csv_path.exists():
            add_workers_from_df(pd.read_csv(csv_path).fillna(""))


def get_connection_info() -> dict[str, str]:
    cfg = get_config()
    return {"account": cfg["account"], "warehouse": cfg["warehouse"],
            "database": cfg["database"], "schema": cfg["schema"], "backend": "Snowflake"}


def _clean_text(value: Any, default: str = "") -> str:
    if value is None or pd.isna(value):
        return default
    return str(value).strip()


def _worker_payload(data: dict[str, Any]) -> dict[str, Any]:
    def number(key: str, default: float = 0) -> float:
        raw = data.get(key, default)
        try:
            return float(raw) if raw not in (None, "") else default
        except (TypeError, ValueError):
            return default
    verified_raw = _clean_text(data.get("Verified", "No")).lower()
    rating = max(0, min(5, number("Rating", number("rating"))))
    return {
        "name": _clean_text(data.get("Name", data.get("name"))),
        "skill": _clean_text(data.get("Skill", data.get("skill"))),
        "city": _clean_text(data.get("City", data.get("city"))),
        "rate": number("Rate_INR_hr", number("rate_inr_hr")),
        "rating": rating,
        "jobs": max(0, int(number("Completed_Jobs", number("completed_jobs")))),
        "verified": "Yes" if verified_raw in {"yes", "true", "1", "verified"} else "No",
        "review": _clean_text(data.get("Base_Reviews", data.get("Reviews", data.get("base_review")))),
        "review_count": max(0, int(number("Review_Count", number("review_count", 1 if rating > 0 else 0)))),
        "bio": _clean_text(data.get("Bio", data.get("bio"))),
        "phone": _clean_text(data.get("Phone", data.get("phone"))),
        "email": _clean_text(data.get("Email", data.get("email"))),
        "availability": _clean_text(data.get("Availability", data.get("availability")), "Available"),
    }


def _validate_worker(payload: dict[str, Any]) -> None:
    if not payload["name"] or not payload["skill"] or not payload["city"]:
        raise ValueError("Worker name, skill and city are required.")
    if payload["rate"] < 0 or not 0 <= payload["rating"] <= 5:
        raise ValueError("Worker rate must be non-negative and rating must be between 0 and 5.")


def _insert_worker(cur: Any, payload: dict[str, Any]) -> int:
    _validate_worker(payload)
    wid = _next_id(cur, "WORKERS_SEQ")
    cur.execute(
        f"""INSERT INTO {_fq('WORKERS')}
        (WORKER_ID,NAME,SKILL,CITY,RATE_INR_HR,RATING,COMPLETED_JOBS,VERIFIED,BASE_REVIEW,REVIEW_COUNT,BIO,PHONE,EMAIL,AVAILABILITY)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (wid,payload["name"],payload["skill"],payload["city"],payload["rate"],payload["rating"],payload["jobs"],payload["verified"],payload["review"],payload["review_count"],payload["bio"],payload["phone"],payload["email"],payload["availability"]),
    )
    return wid


def add_worker(data: dict[str, Any]) -> int:
    payload = _worker_payload(data)
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            return _insert_worker(cur, payload)
        finally:
            cur.close()


def update_worker(worker_id: int, data: dict[str, Any]) -> None:
    payload = _worker_payload(data)
    _validate_worker(payload)
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                f"""UPDATE {_fq('WORKERS')} SET NAME=%s,SKILL=%s,CITY=%s,RATE_INR_HR=%s,RATING=%s,
                COMPLETED_JOBS=%s,VERIFIED=%s,BASE_REVIEW=%s,REVIEW_COUNT=%s,BIO=%s,PHONE=%s,EMAIL=%s,
                AVAILABILITY=%s,UPDATED_AT=CURRENT_TIMESTAMP() WHERE WORKER_ID=%s""",
                (payload["name"],payload["skill"],payload["city"],payload["rate"],payload["rating"],payload["jobs"],payload["verified"],payload["review"],payload["review_count"],payload["bio"],payload["phone"],payload["email"],payload["availability"],int(worker_id)),
            )
            if cur.rowcount == 0:
                raise ValueError("Worker not found.")
        finally:
            cur.close()


def delete_worker(worker_id: int) -> None:
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(f"DELETE FROM {_fq('BOOKINGS')} WHERE WORKER_ID=%s", (int(worker_id),))
            cur.execute(f"DELETE FROM {_fq('REVIEWS')} WHERE WORKER_ID=%s", (int(worker_id),))
            cur.execute(f"DELETE FROM {_fq('WORKERS')} WHERE WORKER_ID=%s", (int(worker_id),))
            if cur.rowcount == 0:
                raise ValueError("Worker not found.")
        finally:
            cur.close()


def list_workers() -> pd.DataFrame:
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                f"""SELECT WORKER_ID AS "worker_id",NAME AS "Name",SKILL AS "Skill",CITY AS "City",
                RATE_INR_HR AS "Rate_INR_hr",RATING AS "Rating",COMPLETED_JOBS AS "Completed_Jobs",
                VERIFIED AS "Verified",BASE_REVIEW AS "Base_Reviews",REVIEW_COUNT AS "Review_Count",
                BIO AS "Bio",PHONE AS "Phone",EMAIL AS "Email",AVAILABILITY AS "Availability",
                CREATED_AT AS "Created_At" FROM {_fq('WORKERS')} ORDER BY NAME"""
            )
            df = _frame(cur)
            cur.execute(f"""SELECT WORKER_ID, COMMENT, CREATED_AT FROM {_fq('REVIEWS')}
                           QUALIFY ROW_NUMBER() OVER (PARTITION BY WORKER_ID ORDER BY CREATED_AT DESC)=1""")
            latest = {int(r[0]): str(r[1]) for r in cur.fetchall()}
            if not df.empty:
                df["Reviews"] = df.apply(lambda r: (str(r["Base_Reviews"]) + " | " if str(r["Base_Reviews"]).strip() else "") + ("Recent customer review: " + latest[int(r["worker_id"])] if int(r["worker_id"]) in latest else ""), axis=1)
            else:
                df["Reviews"] = pd.Series(dtype=str)
            return df[WORKER_COLUMNS]
        finally:
            cur.close()


def get_worker(worker_id: int) -> dict[str, Any] | None:
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(f"SELECT * FROM {_fq('WORKERS')} WHERE WORKER_ID=%s", (int(worker_id),))
            rows = _cursor_rows(cur)
            return rows[0] if rows else None
        finally:
            cur.close()


def create_booking(data: dict[str, Any]) -> int:
    required = ["worker_id", "customer_name", "service", "city", "scheduled_for", "agreed_rate"]
    missing = [key for key in required if not str(data.get(key, "")).strip()]
    if missing:
        raise ValueError("Missing booking fields: " + ", ".join(missing))
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(f"SELECT COUNT(*) FROM {_fq('WORKERS')} WHERE WORKER_ID=%s", (int(data["worker_id"]),))
            if int(cur.fetchone()[0]) == 0:
                raise ValueError("Selected worker does not exist.")
            bid = _next_id(cur, "BOOKINGS_SEQ")
            cur.execute(
                f"""INSERT INTO {_fq('BOOKINGS')}
                (BOOKING_ID,WORKER_ID,CUSTOMER_NAME,CUSTOMER_CONTACT,SERVICE,CITY,SCHEDULED_FOR,DURATION_HOURS,AGREED_RATE,STATUS,NOTES)
                VALUES (%s,%s,%s,%s,%s,%s,TO_TIMESTAMP_NTZ(%s),%s,%s,'Pending',%s)""",
                (bid,int(data["worker_id"]),str(data["customer_name"]).strip(),str(data.get("customer_contact","")).strip(),str(data["service"]).strip(),str(data["city"]).strip(),str(data["scheduled_for"]).replace("T"," "),max(0.5,float(data.get("duration_hours",1))),max(0,float(data["agreed_rate"])),str(data.get("notes","")).strip()),
            )
            return bid
        finally:
            cur.close()


def list_bookings() -> pd.DataFrame:
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                f"""SELECT B.BOOKING_ID AS "Booking_ID",B.CUSTOMER_NAME AS "Customer",
                B.CUSTOMER_CONTACT AS "Contact",W.NAME AS "Worker",W.WORKER_ID AS "Worker_ID",
                B.SERVICE AS "Service",B.CITY AS "City",B.SCHEDULED_FOR AS "Scheduled_For",
                B.DURATION_HOURS AS "Hours",B.AGREED_RATE AS "Rate_INR_hr",B.STATUS AS "Status",
                B.NOTES AS "Notes",B.CREATED_AT AS "Created_At"
                FROM {_fq('BOOKINGS')} B JOIN {_fq('WORKERS')} W ON W.WORKER_ID=B.WORKER_ID
                ORDER BY B.SCHEDULED_FOR DESC,B.BOOKING_ID DESC"""
            )
            return _frame(cur)
        finally:
            cur.close()


def update_booking_status(booking_id: int, status: str) -> None:
    allowed = {"Pending", "Accepted", "Completed", "Cancelled"}
    if status not in allowed:
        raise ValueError("Unsupported booking status.")
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(f"SELECT STATUS,WORKER_ID FROM {_fq('BOOKINGS')} WHERE BOOKING_ID=%s", (int(booking_id),))
            existing = cur.fetchone()
            if not existing:
                raise ValueError("Booking not found.")
            old_status, worker_id = str(existing[0]), int(existing[1])
            if old_status in {"Completed", "Cancelled"} and status != old_status:
                raise ValueError(f"A {old_status.lower()} booking is closed and cannot be reopened or changed.")
            cur.execute(f"UPDATE {_fq('BOOKINGS')} SET STATUS=%s,UPDATED_AT=CURRENT_TIMESTAMP() WHERE BOOKING_ID=%s", (status,int(booking_id)))
            if status == "Completed" and old_status != "Completed":
                cur.execute(f"UPDATE {_fq('WORKERS')} SET COMPLETED_JOBS=COMPLETED_JOBS+1,UPDATED_AT=CURRENT_TIMESTAMP() WHERE WORKER_ID=%s", (worker_id,))
        finally:
            cur.close()


def add_review(worker_id: int, customer_name: str, rating: float, comment: str) -> int:
    if not customer_name.strip() or not comment.strip():
        raise ValueError("Customer name and review comment are required.")
    if not 1 <= float(rating) <= 5:
        raise ValueError("Rating must be between 1 and 5.")
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(f"SELECT RATING,REVIEW_COUNT FROM {_fq('WORKERS')} WHERE WORKER_ID=%s", (int(worker_id),))
            worker = cur.fetchone()
            if not worker:
                raise ValueError("Worker not found.")
            rid = _next_id(cur, "REVIEWS_SEQ")
            cur.execute(f"INSERT INTO {_fq('REVIEWS')}(REVIEW_ID,WORKER_ID,CUSTOMER_NAME,RATING,COMMENT) VALUES (%s,%s,%s,%s,%s)",
                        (rid,int(worker_id),customer_name.strip(),float(rating),comment.strip()))
            old_rating, old_count = float(worker[0] or 0), int(worker[1] or 0)
            new_count = old_count + 1
            new_rating = ((old_rating * old_count) + float(rating)) / new_count if new_count else float(rating)
            cur.execute(f"UPDATE {_fq('WORKERS')} SET RATING=%s,REVIEW_COUNT=%s,UPDATED_AT=CURRENT_TIMESTAMP() WHERE WORKER_ID=%s",
                        (new_rating,new_count,int(worker_id)))
            return rid
        finally:
            cur.close()


def list_reviews(worker_id: int | None = None) -> pd.DataFrame:
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            sql = f"""SELECT R.REVIEW_ID AS "Review_ID",W.NAME AS "Worker",R.WORKER_ID AS "Worker_ID",
                     R.CUSTOMER_NAME AS "Customer",R.RATING AS "Rating",R.COMMENT AS "Review",R.CREATED_AT AS "Created_At"
                     FROM {_fq('REVIEWS')} R JOIN {_fq('WORKERS')} W ON W.WORKER_ID=R.WORKER_ID"""
            if worker_id is not None:
                cur.execute(sql + " WHERE R.WORKER_ID=%s ORDER BY R.CREATED_AT DESC", (int(worker_id),))
            else:
                cur.execute(sql + " ORDER BY R.CREATED_AT DESC")
            return _frame(cur)
        finally:
            cur.close()


def list_marketplace_metrics() -> pd.DataFrame:
    """Read the Snowflake-native city/skill analytics view."""
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                f"""SELECT CITY AS "City", SKILL AS "Skill", WORKER_COUNT AS "Worker_Count",
                AVG_RATING AS "Avg_Rating", AVG_RATE_INR_HR AS "Avg_Rate_INR_hr",
                DIRECTORY_MARKED_VERIFIED AS "Directory_Marked_Verified"
                FROM {_fq('WORKER_MARKETPLACE_METRICS')}
                ORDER BY CITY, WORKER_COUNT DESC, SKILL"""
            )
            return _frame(cur)
        finally:
            cur.close()


def get_database_counts() -> dict[str, int]:
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            counts = {}
            for table in ("WORKERS", "BOOKINGS", "REVIEWS"):
                cur.execute(f"SELECT COUNT(*) FROM {_fq(table)}")
                counts[table.lower()] = int(cur.fetchone()[0])
            return counts
        finally:
            cur.close()


def add_workers_from_df(df: pd.DataFrame) -> int:
    payloads = [_worker_payload(r) for r in df.to_dict(orient="records")]
    if not payloads:
        raise ValueError("The uploaded file contains no worker rows.")
    for payload in payloads:
        _validate_worker(payload)
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            for payload in payloads:
                _insert_worker(cur, payload)
        finally:
            cur.close()
    return len(payloads)


def replace_workers_from_df(df: pd.DataFrame) -> int:
    payloads = [_worker_payload(r) for r in df.to_dict(orient="records")]
    if not payloads:
        raise ValueError("The uploaded file contains no worker rows.")
    for payload in payloads:
        _validate_worker(payload)
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(f"DELETE FROM {_fq('BOOKINGS')}")
            cur.execute(f"DELETE FROM {_fq('REVIEWS')}")
            cur.execute(f"DELETE FROM {_fq('WORKERS')}")
            for payload in payloads:
                _insert_worker(cur, payload)
        finally:
            cur.close()
    return len(payloads)


def restore_workspace(snapshot: dict[str, Any]) -> dict[str, int]:
    if not isinstance(snapshot, dict):
        raise ValueError("Workspace file must contain a JSON object.")
    worker_rows = snapshot.get("workers")
    booking_rows = snapshot.get("bookings", [])
    review_rows = snapshot.get("reviews", [])
    if not isinstance(worker_rows, list) or not isinstance(booking_rows, list) or not isinstance(review_rows, list) or not worker_rows:
        raise ValueError("Workspace JSON must contain non-empty workers and bookings/reviews arrays.")
    prepared = []
    id_map: dict[int, int] = {}
    for record in worker_rows:
        if not isinstance(record, dict) or "worker_id" not in record:
            raise ValueError("Every worker record must be an object with worker_id.")
        old_id = int(record["worker_id"])
        if old_id in id_map:
            raise ValueError("Duplicate worker_id in workspace snapshot.")
        payload = _worker_payload(record)
        _validate_worker(payload)
        prepared.append((old_id, payload))
    with get_connection() as conn:
        cur = conn.cursor()
        try:
            for table in ("BOOKINGS", "REVIEWS", "WORKERS"):
                cur.execute(f"DELETE FROM {_fq(table)}")
            for old_id, payload in prepared:
                id_map[old_id] = _insert_worker(cur, payload)
            valid = {"Pending", "Accepted", "Completed", "Cancelled"}
            restored_bookings = 0
            for record in booking_rows:
                old_worker = int(record.get("Worker_ID", record.get("worker_id", -1)))
                if old_worker not in id_map:
                    raise ValueError(f"Booking references missing worker ID {old_worker}.")
                status = str(record.get("Status", "Pending"))
                if status not in valid:
                    raise ValueError(f"Unsupported booking status: {status}.")
                bid = _next_id(cur, "BOOKINGS_SEQ")
                cur.execute(f"""INSERT INTO {_fq('BOOKINGS')}
                    (BOOKING_ID,WORKER_ID,CUSTOMER_NAME,CUSTOMER_CONTACT,SERVICE,CITY,SCHEDULED_FOR,DURATION_HOURS,AGREED_RATE,STATUS,NOTES)
                    VALUES (%s,%s,%s,%s,%s,%s,TO_TIMESTAMP_NTZ(%s),%s,%s,%s,%s)""",
                    (bid,id_map[old_worker],str(record.get("Customer",record.get("customer_name","Customer"))),str(record.get("Contact",record.get("customer_contact",""))),str(record.get("Service",record.get("service","Service"))),str(record.get("City",record.get("city",""))),str(record.get("Scheduled_For",record.get("scheduled_for",""))).replace("T"," "),float(record.get("Hours",record.get("duration_hours",1))),float(record.get("Rate_INR_hr",record.get("agreed_rate",0))),status,str(record.get("Notes",record.get("notes","")))))
                restored_bookings += 1
            restored_reviews = 0
            for record in review_rows:
                old_worker = int(record.get("Worker_ID",record.get("worker_id",-1)))
                if old_worker not in id_map:
                    raise ValueError(f"Review references missing worker ID {old_worker}.")
                rating = float(record.get("Rating",record.get("rating",0)))
                comment = str(record.get("Review",record.get("comment",""))).strip()
                customer = str(record.get("Customer",record.get("customer_name","Customer"))).strip()
                if not 1 <= rating <= 5 or not comment or not customer:
                    raise ValueError("Review records require customer, comment and rating between 1 and 5.")
                rid = _next_id(cur, "REVIEWS_SEQ")
                cur.execute(f"INSERT INTO {_fq('REVIEWS')}(REVIEW_ID,WORKER_ID,CUSTOMER_NAME,RATING,COMMENT) VALUES (%s,%s,%s,%s,%s)",
                            (rid,id_map[old_worker],customer,rating,comment))
                restored_reviews += 1
        finally:
            cur.close()
    return {"workers": len(prepared), "bookings": restored_bookings, "reviews": restored_reviews}
