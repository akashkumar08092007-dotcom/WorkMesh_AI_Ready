from __future__ import annotations

import re
import unicodedata
from typing import Any

import pandas as pd

SKILL_ALIASES = {
    "electrician": ["electrician", "electrical", "wiring", "electric work", "electrician"],
    "plumber": ["plumber", "plumbing", "pipe leak", "leak repair"],
    "math tutor": ["math tutor", "mathematics tutor", "maths tutor", "calculus tutor", "probability tutor", "math teacher"],
    "web developer": ["web developer", "website developer", "web development", "frontend developer", "react developer"],
    "carpenter": ["carpenter", "carpentry", "furniture repair", "woodwork"],
    "graphic designer": ["graphic designer", "graphic design", "poster designer", "reels designer"],
    "ac technician": ["ac technician", "air conditioner", "air conditioning", "ac repair", "hvac"],
}


def _norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _extract_budget(query: str) -> float | None:
    patterns = [
        r"(?:under|below|less than|maximum|max|upto|up to|within|budget(?: of)?)\s*(?:₹|rs\.?|inr)?\s*([\d,]+)",
        r"(?:₹|rs\.?|inr)\s*([\d,]+)\s*(?:/\s*hr|per hour|hourly)?",
    ]
    for pattern in patterns:
        match = re.search(pattern, query, flags=re.I)
        if match:
            return float(match.group(1).replace(",", ""))
    return None


def extract_constraints(query: str, df: pd.DataFrame) -> dict[str, Any]:
    q = _norm(query)
    available_skills = sorted({str(s) for s in df.get("Skill", pd.Series(dtype=str)).dropna()}, key=len, reverse=True)
    available_cities = sorted({str(c) for c in df.get("City", pd.Series(dtype=str)).dropna()}, key=len, reverse=True)

    skill = next((s for s in available_skills if _norm(s) in q), None)
    if skill is None:
        for canonical, aliases in SKILL_ALIASES.items():
            if any(_norm(alias) in q for alias in aliases):
                skill = next((s for s in available_skills if _norm(s) == _norm(canonical)), None)
                if skill:
                    break

    city = next((c for c in available_cities if _norm(c) in q), None)
    verified_only = bool(re.search(r"\b(verified|trusted|vetted|identity checked)\b", q))
    min_rating = 4.5 if re.search(r"\b(high ratings?|highly rated|top rated|best rated|excellent rated)\b", q) else None
    return {
        "skill": skill,
        "city": city,
        "max_rate": _extract_budget(query),
        "verified_only": verified_only,
        "min_rating": min_rating,
    }


def _text_similarity(query: str, row: pd.Series) -> float:
    terms = {t for t in _norm(query).split() if len(t) > 2}
    haystack = " ".join(_norm(row.get(col, "")) for col in ["Skill", "City", "Bio", "Reviews"])
    if not terms:
        return 0.0
    overlap = sum(1 for term in terms if term in haystack)
    return min(1.0, overlap / max(2, len(terms)))


def rank_workers(df: pd.DataFrame, query: str, top_n: int = 3, min_rating: float | None = None,
                 max_rate: float | None = None, city: str | None = None,
                 skill: str | None = None, verified_only: bool | None = None):
    constraints = extract_constraints(query, df)
    # Explicit UI controls override any values parsed from the natural-language request.
    if min_rating is not None:
        constraints["min_rating"] = min_rating
    if max_rate is not None:
        constraints["max_rate"] = max_rate
    if city:
        constraints["city"] = city
    if skill:
        constraints["skill"] = skill
    if verified_only is not None:
        constraints["verified_only"] = bool(verified_only)

    candidates = df.copy()
    if constraints["skill"]:
        candidates = candidates[candidates["Skill"].astype(str).str.casefold() == str(constraints["skill"]).casefold()]
    if constraints["city"]:
        candidates = candidates[candidates["City"].astype(str).str.casefold() == str(constraints["city"]).casefold()]
    if constraints["max_rate"] is not None:
        candidates = candidates[pd.to_numeric(candidates["Rate_INR_hr"], errors="coerce") <= float(constraints["max_rate"])]
    if constraints["verified_only"]:
        candidates = candidates[candidates["Verified"].astype(str).str.casefold() == "yes"]
    if constraints["min_rating"] is not None:
        candidates = candidates[pd.to_numeric(candidates["Rating"], errors="coerce") >= float(constraints["min_rating"])]

    if candidates.empty:
        return candidates, constraints

    candidates = candidates.copy()
    jobs = pd.to_numeric(candidates["Completed_Jobs"], errors="coerce").fillna(0).clip(0, 100) / 100
    rating = pd.to_numeric(candidates["Rating"], errors="coerce").fillna(0).clip(0, 5) / 5
    verified = (candidates["Verified"].astype(str).str.casefold() == "yes").astype(float)
    query_fit = candidates.apply(lambda row: _text_similarity(query, row), axis=1)
    if constraints["max_rate"] is not None and float(constraints["max_rate"]) > 0:
        price_fit = (1 - (pd.to_numeric(candidates["Rate_INR_hr"], errors="coerce") / float(constraints["max_rate"])).clip(0, 1)).clip(0, 1)
    else:
        max_rate_all = max(float(pd.to_numeric(candidates["Rate_INR_hr"], errors="coerce").max()), 1)
        price_fit = 1 - pd.to_numeric(candidates["Rate_INR_hr"], errors="coerce") / max_rate_all
    candidates["Match_Score"] = (rating * 35 + jobs * 20 + verified * 10 + query_fit * 25 + price_fit * 10).round(1)
    candidates["Match_Reason"] = candidates.apply(
        lambda row: "; ".join([
            f"{row['Rating']:.1f}/5 rating",
            f"{int(row['Completed_Jobs'])} completed jobs",
            "directory marked verified" if row["Verified"] == "Yes" else "not verified",
            f"₹{float(row['Rate_INR_hr']):.0f}/hour",
        ]), axis=1
    )
    candidates = candidates.sort_values(["Match_Score", "Rating", "Completed_Jobs"], ascending=False).head(max(1, int(top_n)))
    return candidates, constraints


def trust_brief(row: Any) -> str:
    review = str(row.get("Reviews", "") or "").strip()
    verified = row.get("Verified", "No") == "Yes"
    status = "Directory flag: marked verified." if verified else "Caution: this profile is not marked verified in the directory."
    if review:
        return f"{status} Review evidence supplied: {review}"
    return f"{status} No written review evidence is available yet."
