from __future__ import annotations

import io
import pandas as pd

REQUIRED_COLUMNS = ["Name", "Skill", "City", "Rate_INR_hr", "Rating", "Completed_Jobs", "Verified", "Reviews"]
OPTIONAL_COLUMNS = ["Review_Count", "Bio", "Phone", "Email", "Availability"]


def normalize_workers_csv(source) -> pd.DataFrame:
    if isinstance(source, str) and ("\n" in source or "," in source) and not __import__("pathlib").Path(source).exists():
        source = io.StringIO(source)
    df = pd.read_csv(source).copy()
    missing = [column for column in REQUIRED_COLUMNS if column not in df.columns]
    if missing:
        raise ValueError("CSV is missing required columns: " + ", ".join(missing))
    had_review_count = "Review_Count" in df.columns
    for col in OPTIONAL_COLUMNS:
        if col not in df.columns:
            df[col] = "Available" if col == "Availability" else ""
    if not had_review_count:
        rating_seed = pd.to_numeric(df["Rating"], errors="coerce").fillna(0)
        df["Review_Count"] = (rating_seed > 0).astype(int)
    for col in ["Name", "Skill", "City"]:
        df[col] = df[col].fillna("").astype(str).str.strip()
    for col in ["Rate_INR_hr", "Rating", "Completed_Jobs", "Review_Count"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["Verified"] = df["Verified"].fillna("No").astype(str).str.strip().str.lower().map(
        lambda value: "Yes" if value in {"yes", "true", "1", "verified"} else "No"
    )
    df["Reviews"] = df["Reviews"].fillna("").astype(str)
    df["Bio"] = df["Bio"].fillna("").astype(str)
    df["Phone"] = df["Phone"].fillna("").astype(str)
    df["Email"] = df["Email"].fillna("").astype(str)
    df["Availability"] = df["Availability"].fillna("Available").astype(str)
    if (df["Rate_INR_hr"].dropna() < 0).any():
        raise ValueError("Rate_INR_hr cannot contain negative values.")
    if ((df["Rating"].dropna() < 0) | (df["Rating"].dropna() > 5)).any():
        raise ValueError("Rating must be between 0 and 5.")
    df = df.dropna(subset=["Rate_INR_hr", "Rating", "Completed_Jobs"])
    df = df[(df["Name"] != "") & (df["Skill"] != "") & (df["City"] != "")]
    if df.empty:
        raise ValueError("No valid worker rows were found in the CSV.")
    df["Completed_Jobs"] = df["Completed_Jobs"].clip(lower=0).astype(int)
    df["Review_Count"] = df["Review_Count"].fillna(0).clip(lower=0).astype(int)
    return df[REQUIRED_COLUMNS + OPTIONAL_COLUMNS]


def get_summary_metrics(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"total": 0, "verified": 0, "avg_rating": 0.0, "cities": 0, "skills": 0, "jobs": 0}
    return {
        "total": int(len(df)),
        "verified": int((df["Verified"] == "Yes").sum()),
        "avg_rating": float(df["Rating"].mean()),
        "cities": int(df["City"].nunique()),
        "skills": int(df["Skill"].nunique()),
        "jobs": int(df["Completed_Jobs"].sum()),
    }


def df_to_prompt_text(df: pd.DataFrame) -> str:
    safe = df.drop(columns=["Phone", "Email", "Base_Reviews"], errors="ignore")
    return safe.to_csv(index=False)


def workers_csv_bytes(df: pd.DataFrame) -> bytes:
    export = df.drop(columns=["worker_id", "Created_At", "Base_Reviews"], errors="ignore")
    return export.to_csv(index=False).encode("utf-8")
