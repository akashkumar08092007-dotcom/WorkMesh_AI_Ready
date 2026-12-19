from __future__ import annotations

import requests
from urllib.parse import urlsplit

CORTEX_PATH = "/api/v2/cortex/v1/chat/completions"
DEFAULT_MODEL = "openai-gpt-5"


def normalize_account_url(account: str) -> str:
    raw = account.strip()
    if not raw:
        raise ValueError("Enter your Snowflake account identifier or account URL.")
    if raw.lower().startswith("http://"):
        raise ValueError("Use an HTTPS Snowflake account URL.")

    # Accept account identifiers, bare account hosts, and full HTTPS URLs.
    candidate = raw if "://" in raw else "https://" + raw
    parsed = urlsplit(candidate)
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("The Snowflake account URL is invalid. Enter an account identifier or host.")
    if not (host.endswith(".snowflakecomputing.com") or host.endswith(".privatelink.snowflakecomputing.com")):
        host = host + ".snowflakecomputing.com"
    return "https://" + host


def ask_snowflake_cortex(account: str, pat_token: str, model_name: str,
                         workers_text: str, user_query: str, timeout: int = 45) -> str:
    if not pat_token or not pat_token.strip():
        raise ValueError("Enter a Snowflake Programmatic Access Token (PAT).")
    if not model_name or not model_name.strip():
        raise ValueError("Enter a model name enabled for your Snowflake account.")
    base_url = normalize_account_url(account)
    if ".snowflakecomputing.com" not in base_url and ".privatelink.snowflakecomputing.com" not in base_url:
        raise ValueError("The account URL should be your Snowflake account host, such as https://org-account.snowflakecomputing.com.")

    system_prompt = """You are WorkMesh AI, a careful local-services matching assistant.
Use only the supplied candidate records. Never invent workers, qualifications, verification, ratings, job counts, prices, or review statements.
The local application has already applied explicit hard filters. Rank only the provided candidates and do not relax those filters.
Return the top 3 candidates in ranked order. For each, include (1) rank and name, (2) why the candidate fits, (3) an evidence-based Trust Brief grounded in the supplied reviews, and (4) any caution or missing evidence. Return concise Markdown.
A Verified=Yes value is only a directory field, not independent proof of identity or credentials. Reviews are customer-provided claims, not independently verified facts.
If no candidates are supplied, say that no candidates met the selected constraints."""
    payload = {
        "model": model_name.strip(),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Candidate directory (CSV):\n{workers_text}\n\nCustomer request: {user_query}"},
        ],
        "max_completion_tokens": 1200,
        "temperature": 0.2,
    }
    response = requests.post(
        base_url + CORTEX_PATH,
        headers={
            "Authorization": f"Bearer {pat_token.strip()}",
            "X-Snowflake-Authorization-Token-Type": "PROGRAMMATIC_ACCESS_TOKEN",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        json=payload,
        timeout=timeout,
    )
    if not response.ok:
        detail = response.text[:1500]
        raise RuntimeError(f"Snowflake Cortex returned HTTP {response.status_code}: {detail}")
    try:
        data = response.json()
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Snowflake returned an unexpected response format.") from exc
    if isinstance(content, list):
        content = "\n".join(str(part.get("text", part)) if isinstance(part, dict) else str(part) for part in content)
    return str(content).strip()
