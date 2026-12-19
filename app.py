from __future__ import annotations

import io
import json
import html
import os
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import dotenv_values, load_dotenv, set_key

import database as db
from data_utils import normalize_workers_csv, get_summary_metrics, df_to_prompt_text, workers_csv_bytes
from matching import rank_workers, trust_brief
from snowflake_api import ask_snowflake_cortex, DEFAULT_MODEL

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
load_dotenv(ENV_FILE, override=False)
st.set_page_config(page_title="WorkMesh AI", page_icon="🕸️", layout="wide", initial_sidebar_state="expanded")


def config_value(name: str, default: str = "") -> str:
    """Resolve a setting consistently from Streamlit secrets or this app's .env."""
    try:
        value = st.secrets.get(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    except Exception:
        pass
    try:
        value = str(dotenv_values(ENV_FILE).get(name) or "").strip()
        if value:
            return value
    except Exception:
        pass
    return os.getenv(name, default).strip()


def render_snowflake_setup(message: str | None = None) -> None:
    """Show an in-app setup wizard instead of a cryptic first-run exception."""
    st.title("WorkMesh AI · Connect Snowflake")
    st.write("Snowflake is the required database for WorkMesh AI. Add your Snowflake connection details below.")
    if message:
        st.error(message)

    sql_path = BASE_DIR / "snowflake_setup.sql"
    st.markdown("**Before connecting:** run the included `snowflake_setup.sql` once in a Snowflake worksheet using a role allowed to create the WorkMesh warehouse, database, schema, tables, view and sequences.")
    if sql_path.exists():
        st.download_button("Download Snowflake setup SQL", sql_path.read_bytes(), file_name="snowflake_setup.sql", mime="text/plain")

    with st.form("snowflake_connection_setup", clear_on_submit=False):
        st.subheader("Snowflake connection")
        account = st.text_input("Account identifier or host", value=config_value("SNOWFLAKE_ACCOUNT"), placeholder="myorg-myaccount or myorg-myaccount.snowflakecomputing.com")
        user = st.text_input("Snowflake login name", value=config_value("SNOWFLAKE_USER"))
        pat = st.text_input("Programmatic Access Token (PAT)", value=config_value("SNOWFLAKE_PAT"), type="password")
        c1, c2 = st.columns(2)
        with c1:
            warehouse = st.text_input("Warehouse", value=config_value("SNOWFLAKE_WAREHOUSE", "WORKMESH_WH"))
            database = st.text_input("Database", value=config_value("SNOWFLAKE_DATABASE", "WORKMESH_DB"))
        with c2:
            schema = st.text_input("Schema", value=config_value("SNOWFLAKE_SCHEMA", "PUBLIC"))
            role = st.text_input("Role (optional)", value=config_value("SNOWFLAKE_ROLE"))
        model = st.text_input("Cortex model", value=config_value("SNOWFLAKE_MODEL", DEFAULT_MODEL))
        cortex_enabled = st.checkbox("Enable live Snowflake Cortex", value=config_value("WORKMESH_LIVE_CORTEX", "true").lower() == "true")
        submitted = st.form_submit_button("Save settings and connect", type="primary", use_container_width=True)

    if submitted:
        values = {
            "SNOWFLAKE_ACCOUNT": account.strip(),
            "SNOWFLAKE_USER": user.strip(),
            "SNOWFLAKE_PAT": pat.strip(),
            "SNOWFLAKE_WAREHOUSE": warehouse.strip() or "WORKMESH_WH",
            "SNOWFLAKE_DATABASE": database.strip() or "WORKMESH_DB",
            "SNOWFLAKE_SCHEMA": schema.strip() or "PUBLIC",
            "SNOWFLAKE_ROLE": role.strip(),
            "SNOWFLAKE_MODEL": model.strip() or DEFAULT_MODEL,
            "WORKMESH_LIVE_CORTEX": "true" if cortex_enabled else "false",
        }
        missing = [key for key in ("SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER", "SNOWFLAKE_PAT") if not values[key]]
        if missing:
            st.error("Please fill in: " + ", ".join(missing))
        else:
            try:
                ENV_FILE.touch(exist_ok=True)
                for key, value in values.items():
                    set_key(str(ENV_FILE), key, value, quote_mode="always")
                try:
                    os.chmod(ENV_FILE, 0o600)
                except OSError:
                    pass
                load_dotenv(ENV_FILE, override=True)
                st.success("Settings saved locally. Connecting to Snowflake…")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not save .env: {exc}")

    st.caption(f"Configuration file: {ENV_FILE}")
    st.info("The PAT is saved only in the local .env file on this Mac. Do not upload that file or share screenshots containing the token.")
    st.stop()


@st.cache_resource
def initialize_snowflake_workspace():
    db.init_db()
    return True


try:
    db.get_config()
except Exception as exc:
    render_snowflake_setup(str(exc))

try:
    initialize_snowflake_workspace()
except Exception as exc:
    st.title("WorkMesh AI · Snowflake connection issue")
    st.error(f"Could not initialize the Snowflake workspace: {exc}")
    st.markdown("Check that `snowflake_setup.sql` has been executed and that the configured role can use the warehouse, database, schema, tables and sequences.")
    if st.button("Edit Snowflake connection settings"):
        render_snowflake_setup()
    st.stop()

st.markdown("""
<style>
:root { --wm-accent: #0f766e; }
.block-container {padding-top: 1.25rem; padding-bottom: 2.8rem; max-width: 1500px;}
[data-testid="stSidebar"] {border-right: 1px solid rgba(128,128,128,.18);}
.wm-hero {padding: 1.55rem 1.7rem; border: 1px solid rgba(100,116,139,.25); border-radius: 20px;
 background: linear-gradient(120deg, rgba(13,148,136,.14), rgba(37,99,235,.09), rgba(14,165,233,.04)); margin-bottom: 1.1rem;}
.wm-eyebrow {text-transform:uppercase; letter-spacing:.13em; font-size:.72rem; font-weight:750; color:#0d9488;}
.wm-hero h1 {font-size:2.5rem; line-height:1.1; margin:.4rem 0 .45rem 0;}
.wm-muted {color:var(--text-color); opacity:.68; font-size:.92rem;}
.wm-card {border:1px solid rgba(128,128,128,.24); border-radius:15px; padding:1rem 1.1rem; margin:.45rem 0;}
.wm-trust {border-left:4px solid #0d9488; padding:.65rem .85rem; background:rgba(13,148,136,.075); border-radius:6px; margin-top:.5rem;}
div[data-testid="stMetric"] {border:1px solid rgba(128,128,128,.18); padding:.75rem .9rem; border-radius:13px;}
.small-note {font-size:.82rem; opacity:.7;}
</style>
""", unsafe_allow_html=True)





def refresh_workers() -> pd.DataFrame:
    return db.list_workers()


def money(value: float) -> str:
    return f"₹{float(value):,.0f}"


def show_worker_card(row: pd.Series, rank: int | None = None, show_actions: bool = False) -> None:
    with st.container(border=True):
        left, right = st.columns([4, 1])
        with left:
            prefix = f"#{rank} · " if rank is not None else ""
            st.markdown(f"### {prefix}{row['Name']}")
            st.caption(f"{row['Skill']} · {row['City']} · {row.get('Availability', 'Availability not specified')}")
        with right:
            st.metric("Match score" if "Match_Score" in row.index else "Rating", f"{float(row['Match_Score']):.1f}/100" if "Match_Score" in row.index else f"{float(row['Rating']):.1f}/5")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Hourly rate", money(row["Rate_INR_hr"]))
        m2.metric("Rating", f"⭐ {float(row['Rating']):.1f}")
        m3.metric("Completed jobs", int(row["Completed_Jobs"]))
        m4.metric("Verification", "Marked yes" if row["Verified"] == "Yes" else "Not verified")
        if row["Verified"] == "Yes":
            st.success("Directory flag: marked verified. This is not independent proof of identity or credentials.")
        else:
            st.warning("Unverified profile — confirm identity, credentials and references before hiring.")
        if str(row.get("Bio", "")).strip():
            st.write(str(row["Bio"]))
        st.markdown(f"<div class='wm-trust'><b>Trust Brief · supplied evidence</b><br>{html.escape(trust_brief(row))}</div>", unsafe_allow_html=True)
        contact = [x for x in [str(row.get("Phone", "")).strip(), str(row.get("Email", "")).strip()] if x and x.lower() != "nan"]
        if contact:
            st.caption("Worker contact on file: " + " · ".join(contact))


workers = refresh_workers()
metrics = get_summary_metrics(workers)

with st.sidebar:
    st.markdown("# 🕸️ WorkMesh AI")
    st.caption("Snowflake-powered skill & service marketplace intelligence")
    st.divider()
    st.markdown("**Workspace status**")
    conn_info = db.get_connection_info()
    st.success("Snowflake database connected")
    st.caption(f"{metrics['total']} worker profiles · {conn_info['database']}.{conn_info['schema']}")
    st.divider()
    st.markdown("**AI engine**")
    use_live = st.toggle("Enable live Snowflake Cortex", value=config_value("WORKMESH_LIVE_CORTEX", "true").lower() == "true")
    account = st.text_input("Snowflake account URL / identifier", value=config_value("SNOWFLAKE_ACCOUNT", ""), placeholder="org-account.snowflakecomputing.com")
    pat = st.text_input("Snowflake PAT", value=config_value("SNOWFLAKE_PAT", ""), type="password")
    model = st.text_input("Cortex model", value=config_value("SNOWFLAKE_MODEL", DEFAULT_MODEL))
    st.caption("Credentials are used for live API requests and are not stored in the WorkMesh database.")
    st.divider()
    st.caption("Snowflake is the required system of record. Cortex AI is enabled by default for the hackathon demo.")

st.markdown("""
<div class="wm-hero">
  <div class="wm-eyebrow">Decentralized skill & service intelligence</div>
  <h1>Find skilled people. Hire with confidence.</h1>
  <div class="wm-muted">Discover local talent, compare evidence-backed profiles, manage service requests and turn community reviews into useful trust signals.</div>
</div>
""", unsafe_allow_html=True)

# Fresh metrics are intentionally loaded on every Streamlit rerun; Snowflake is the source of truth.
workers = refresh_workers()
metrics = get_summary_metrics(workers)

home_tab, discover_tab, workers_tab, bookings_tab, reviews_tab, analytics_tab, data_tab = st.tabs([
    "Overview", "Find talent", "Worker directory", "Bookings", "Reviews", "Analytics", "Data & settings"
])

with home_tab:
    st.subheader("Marketplace at a glance")
    a, b, c, d, e = st.columns(5)
    a.metric("Worker profiles", metrics["total"])
    b.metric("Directory-marked verified", metrics["verified"])
    c.metric("Average rating", f"{metrics['avg_rating']:.2f}/5")
    d.metric("Cities covered", metrics["cities"])
    e.metric("Completed jobs", f"{metrics['jobs']:,}")
    st.divider()
    lcol, rcol = st.columns([1.2, 1], gap="large")
    with lcol:
        st.markdown("#### Discover the network")
        if workers.empty:
            st.info("No workers have been added yet. Add a worker from the Worker directory tab or import a CSV.")
        else:
            city_counts = workers.groupby("City").size().sort_values(ascending=False).rename("Workers")
            st.bar_chart(city_counts)
    with rcol:
        st.markdown("#### What you can do")
        st.markdown("""
        - **Find talent:** search in plain English and apply explicit filters.
        - **Manage profiles:** add, edit, remove and export worker records.
        - **Manage bookings:** create service requests and update their status.
        - **Build trust:** collect customer ratings and written reviews.
        - **Understand the network:** inspect location, skill and quality metrics.
        - **Use AI:** ask Snowflake Cortex to explain and rank filtered matches.
        """)
        st.info("Sample profiles are demonstration data. Replace them with consented, accurate worker records before real-world use.")
    st.divider()
    st.markdown("#### Recently added workers")
    if not workers.empty:
        st.dataframe(workers[["Name", "Skill", "City", "Rate_INR_hr", "Rating", "Verified", "Availability"]].head(6),
                     use_container_width=True, hide_index=True,
                     column_config={"Rate_INR_hr": st.column_config.NumberColumn("Rate (₹/hr)", format="₹%.0f"),
                                    "Rating": st.column_config.NumberColumn("Rating", format="%.1f ⭐")})

with discover_tab:
    st.subheader("Find the right person")
    st.write("Describe the task naturally. WorkMesh extracts constraints, filters candidates and ranks the remaining profiles transparently.")
    cities = ["Any city"] + sorted(workers["City"].dropna().astype(str).unique().tolist()) if not workers.empty else ["Any city"]
    skills = ["Any skill"] + sorted(workers["Skill"].dropna().astype(str).unique().tolist()) if not workers.empty else ["Any skill"]
    with st.form("search_form"):
        query = st.text_input("What do you need?", value="Reliable verified electrician in Gwalior under ₹500/hr with high ratings",
                              placeholder="Example: verified plumber in Indore below ₹400 per hour")
        f1, f2, f3, f4 = st.columns(4)
        selected_city = f1.selectbox("City override", cities)
        selected_skill = f2.selectbox("Skill override", skills)
        budget_enabled = f3.checkbox("Set maximum hourly budget")
        budget = f3.number_input("Maximum rate (₹/hour)", min_value=0, max_value=100000, value=500, step=50, disabled=not budget_enabled)
        verified_only_ui = f4.checkbox("Verified profiles only")
        rating_filter = st.select_slider("Minimum rating", options=[0.0, 3.0, 3.5, 4.0, 4.5, 4.8], value=0.0)
        top_n = st.selectbox("Number of matches", [3, 5, 10], index=0)
        search_clicked = st.form_submit_button("Find best matches", type="primary", use_container_width=True)

    if search_clicked:
        search_results, detected = rank_workers(
            workers, query, top_n=top_n,
            min_rating=rating_filter if rating_filter > 0 else None,
            max_rate=float(budget) if budget_enabled else None,
            city=selected_city if selected_city != "Any city" else None,
            skill=selected_skill if selected_skill != "Any skill" else None,
            verified_only=True if verified_only_ui else None,
        )
        st.session_state["last_search"] = {"query": query, "constraints": detected, "candidate_ids": search_results.get("worker_id", pd.Series(dtype=int)).astype(int).tolist()}
        st.session_state["last_results"] = search_results.to_dict(orient="records")
        st.session_state.pop("cortex_answer", None)
        st.session_state.pop("cortex_error", None)
        if use_live and not search_results.empty:
            try:
                with st.spinner("Snowflake Cortex is ranking the eligible workers and preparing evidence-based Trust Briefs…"):
                    st.session_state["cortex_answer"] = ask_snowflake_cortex(
                        account, pat, model, df_to_prompt_text(search_results), query
                    )
            except Exception as exc:
                st.session_state["cortex_error"] = str(exc)
    if "last_search" in st.session_state:
        last = st.session_state["last_search"]
        results = pd.DataFrame(st.session_state.get("last_results", []))
        st.divider()
        st.markdown("#### Matching results")
        st.caption(f"Request: {last['query']}")
        if results.empty:
            st.warning("No workers meet the detected constraints. Try widening the city, budget, rating or verification requirement.")
        else:
            st.caption(f"{len(results)} matching profiles · structured shortlist from Snowflake")
            for i, (_, row) in enumerate(results.iterrows(), start=1):
                show_worker_card(row, rank=i)
            with st.expander("Detected constraints and scoring"):
                st.json(last["constraints"])
                st.markdown("**Scoring:** rating 35%, completed jobs (capped at 100) 20%, directory verification flag 10%, text relevance 25%, budget fit 10%. Explicit constraints are applied as filters before ranking.")
                st.caption("The score is a demo heuristic, not an objectively validated quality prediction.")
            if use_live:
                st.markdown("#### Snowflake Cortex · AI ranking & Trust Brief")
                if st.session_state.get("cortex_answer"):
                    st.markdown(st.session_state["cortex_answer"])
                    st.caption("Generated by Snowflake Cortex from the candidate records retrieved from Snowflake. Review the underlying profile and review evidence before hiring.")
                elif st.session_state.get("cortex_error"):
                    st.error(f"Snowflake Cortex request failed: {st.session_state['cortex_error']}")
                    st.info("The eligible candidates above remain available. Check your PAT, Cortex model availability, account permissions and network access.")
                else:
                    st.info("Run a search to send its eligible candidates to Snowflake Cortex for AI ranking.")
            else:
                st.info("Cortex AI ranking is switched off. The directory, booking and review data still comes from Snowflake; turn Cortex on in the sidebar for model-generated ranking and Trust Briefs.")

with workers_tab:
    st.subheader("Worker directory")
    if workers.empty:
        st.info("The worker directory is empty.")
    else:
        filt1, filt2, filt3 = st.columns(3)
        name_filter = filt1.text_input("Search workers", placeholder="Name, skill or city", key="dir_search")
        city_filter = filt2.selectbox("Filter city", ["All"] + sorted(workers["City"].unique().tolist()), key="dir_city")
        verify_filter = filt3.selectbox("Verification", ["All", "Marked verified", "Unverified"], key="dir_verify")
        directory = workers.copy()
        if name_filter:
            mask = directory.astype(str).apply(lambda col: col.str.contains(name_filter, case=False, na=False)).any(axis=1)
            directory = directory[mask]
        if city_filter != "All":
            directory = directory[directory["City"] == city_filter]
        if verify_filter == "Marked verified":
            directory = directory[directory["Verified"] == "Yes"]
        elif verify_filter == "Unverified":
            directory = directory[directory["Verified"] != "Yes"]
        st.dataframe(directory[["worker_id", "Name", "Skill", "City", "Rate_INR_hr", "Rating", "Completed_Jobs", "Verified", "Availability"]],
                     use_container_width=True, hide_index=True,
                     column_config={"Rate_INR_hr": st.column_config.NumberColumn("Rate (₹/hr)", format="₹%.0f"),
                                    "Rating": st.column_config.NumberColumn("Rating", format="%.1f ⭐")})
    st.divider()
    add_col, edit_col = st.columns(2, gap="large")
    with add_col:
        with st.expander("＋ Add a worker", expanded=True):
            with st.form("add_worker_form", clear_on_submit=True):
                new_name = st.text_input("Full name*")
                new_skill = st.text_input("Primary skill*")
                new_city = st.text_input("City*")
                c1, c2 = st.columns(2)
                new_rate = c1.number_input("Hourly rate (₹)*", min_value=0, value=350, step=50)
                new_rating = c2.number_input("Initial rating", min_value=0.0, max_value=5.0, value=0.0, step=0.1)
                c3, c4 = st.columns(2)
                new_jobs = c3.number_input("Completed jobs", min_value=0, value=0, step=1)
                new_verified = c4.selectbox("Directory verification", ["No", "Yes"])
                new_bio = st.text_area("Short profile / bio")
                new_phone = st.text_input("Phone (optional)")
                new_email = st.text_input("Email (optional)")
                new_avail = st.selectbox("Availability", ["Available", "Busy", "Unavailable", "Ask for availability"])
                new_review = st.text_area("Existing review evidence (optional)")
                submitted = st.form_submit_button("Save worker", type="primary", use_container_width=True)
                if submitted:
                    try:
                        worker_id = db.add_worker({"Name": new_name, "Skill": new_skill, "City": new_city,
                            "Rate_INR_hr": new_rate, "Rating": new_rating, "Completed_Jobs": new_jobs,
                            "Verified": new_verified, "Reviews": new_review, "Review_Count": 1 if new_rating > 0 else 0,
                            "Bio": new_bio, "Phone": new_phone, "Email": new_email, "Availability": new_avail})
                        st.success(f"Worker saved successfully (ID {worker_id}).")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
    with edit_col:
        with st.expander("✎ Edit or remove a worker"):
            if workers.empty:
                st.caption("Add or import a worker first.")
            else:
                worker_lookup = {f"{r['Name']} · {r['Skill']} · {r['City']} (ID {r['worker_id']})": r for _, r in workers.iterrows()}
                chosen_label = st.selectbox("Select profile", list(worker_lookup), key="edit_worker_select")
                current = worker_lookup[chosen_label]
                wid = int(current["worker_id"])
                with st.form(f"edit_worker_form_{wid}"):
                    ename = st.text_input("Name", value=str(current["Name"]), key=f"e_name_{wid}")
                    eskill = st.text_input("Skill", value=str(current["Skill"]), key=f"e_skill_{wid}")
                    ecity = st.text_input("City", value=str(current["City"]), key=f"e_city_{wid}")
                    c1, c2 = st.columns(2)
                    erate = c1.number_input("Hourly rate (₹)", min_value=0, value=int(current["Rate_INR_hr"]), step=50, key=f"e_rate_{wid}")
                    erating = c2.number_input("Rating", min_value=0.0, max_value=5.0, value=float(current["Rating"]), step=0.1, key=f"e_rating_{wid}")
                    c3, c4 = st.columns(2)
                    ejobs = c3.number_input("Completed jobs", min_value=0, value=int(current["Completed_Jobs"]), key=f"e_jobs_{wid}")
                    everified = c4.selectbox("Verification", ["No", "Yes"], index=1 if current["Verified"] == "Yes" else 0, key=f"e_verified_{wid}")
                    ebio = st.text_area("Bio", value=str(current.get("Bio", "")), key=f"e_bio_{wid}")
                    ephone = st.text_input("Phone", value=str(current.get("Phone", "")), key=f"e_phone_{wid}")
                    eemail = st.text_input("Email", value=str(current.get("Email", "")), key=f"e_email_{wid}")
                    eavail = st.selectbox("Availability", ["Available", "Busy", "Unavailable", "Ask for availability"],
                                         index=["Available", "Busy", "Unavailable", "Ask for availability"].index(current.get("Availability", "Available")) if current.get("Availability", "Available") in ["Available", "Busy", "Unavailable", "Ask for availability"] else 0,
                                         key=f"e_avail_{wid}")
                    save_edit = st.form_submit_button("Save changes", type="primary", use_container_width=True)
                    if save_edit:
                        try:
                            db.update_worker(wid, {"Name": ename, "Skill": eskill, "City": ecity, "Rate_INR_hr": erate,
                                "Rating": erating, "Completed_Jobs": ejobs, "Verified": everified,
                                "Review_Count": int(current.get("Review_Count", 0)), "Reviews": current.get("Base_Reviews", current.get("Reviews", "")),
                                "Bio": ebio, "Phone": ephone, "Email": eemail, "Availability": eavail})
                            st.success("Worker updated.")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))
                confirm_delete = st.checkbox("I understand this also removes this worker's bookings and reviews.", key=f"delete_confirm_{wid}")
                if st.button("Delete selected worker", disabled=not confirm_delete, key=f"delete_worker_{wid}"):
                    db.delete_worker(wid)
                    st.success("Worker deleted.")
                    st.rerun()

with bookings_tab:
    st.subheader("Service bookings")
    workers = refresh_workers()
    if workers.empty:
        st.info("Add a worker before creating bookings.")
    else:
        worker_options = {f"{r['Name']} · {r['Skill']} · {r['City']} · {money(r['Rate_INR_hr'])}/hr": r for _, r in workers.iterrows()}
        with st.expander("＋ Create a service request", expanded=True):
            with st.form("create_booking_form"):
                selected_worker_label = st.selectbox("Choose worker", list(worker_options))
                selected_worker = worker_options[selected_worker_label]
                b1, b2 = st.columns(2)
                customer_name = b1.text_input("Customer name*")
                customer_contact = b2.text_input("Phone or email (optional)")
                b3, b4, b5 = st.columns(3)
                booking_date = b3.date_input("Preferred date", value=date.today() + timedelta(days=1), min_value=date.today())
                booking_time = b4.time_input("Preferred time", value=time(10, 0), step=900)
                duration = b5.number_input("Duration (hours)", min_value=0.5, max_value=24.0, value=1.0, step=0.5)
                agreed_rate = st.number_input("Agreed hourly rate (₹)", min_value=0, value=int(selected_worker["Rate_INR_hr"]), step=50)
                booking_notes = st.text_area("Task details / notes")
                make_booking = st.form_submit_button("Create booking request", type="primary", use_container_width=True)
                if make_booking:
                    try:
                        booking_id = db.create_booking({"worker_id": int(selected_worker["worker_id"]), "customer_name": customer_name,
                            "customer_contact": customer_contact, "service": str(selected_worker["Skill"]), "city": str(selected_worker["City"]),
                            "scheduled_for": datetime.combine(booking_date, booking_time).isoformat(timespec="minutes"),
                            "duration_hours": duration, "agreed_rate": agreed_rate, "notes": booking_notes})
                        st.success(f"Booking request #{booking_id} created. Status: Pending.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
    st.divider()
    bookings = db.list_bookings()
    if bookings.empty:
        st.info("No bookings yet. Create a service request above.")
    else:
        totals = bookings["Status"].value_counts().to_dict()
        cols = st.columns(4)
        for col, status in zip(cols, ["Pending", "Accepted", "Completed", "Cancelled"]):
            col.metric(status, int(totals.get(status, 0)))
        st.dataframe(bookings.drop(columns=["Worker_ID"]), use_container_width=True, hide_index=True,
                     column_config={"Rate_INR_hr": st.column_config.NumberColumn("Rate (₹/hr)", format="₹%.0f")})
        st.markdown("#### Update booking status")
        for _, booking in bookings.iterrows():
            with st.expander(f"Booking #{int(booking['Booking_ID'])} · {booking['Customer']} → {booking['Worker']} · {booking['Status']}"):
                st.write(f"{booking['Service']} in {booking['City']} · {booking['Scheduled_For']} · {booking['Hours']} hour(s) · {money(booking['Rate_INR_hr'])}/hr")
                if booking["Notes"]:
                    st.caption(booking["Notes"])
                with st.form(f"booking_status_form_{int(booking['Booking_ID'])}"):
                    statuses = ["Pending", "Accepted", "Completed", "Cancelled"]
                    new_status = st.selectbox("Status", statuses, index=statuses.index(booking["Status"]))
                    update_status = st.form_submit_button("Update status")
                    if update_status:
                        try:
                            db.update_booking_status(int(booking["Booking_ID"]), new_status)
                            st.success("Booking status updated.")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

with reviews_tab:
    st.subheader("Community reviews")
    workers = refresh_workers()
    if workers.empty:
        st.info("Add workers before collecting reviews.")
    else:
        options = {f"{r['Name']} · {r['Skill']} · {r['City']} (ID {r['worker_id']})": r for _, r in workers.iterrows()}
        with st.expander("＋ Add a customer review", expanded=True):
            with st.form("add_review_form"):
                review_worker_label = st.selectbox("Worker", list(options))
                review_worker = options[review_worker_label]
                reviewer = st.text_input("Customer name")
                rating = st.slider("Rating", min_value=1.0, max_value=5.0, value=5.0, step=0.5)
                comment = st.text_area("What happened? Include specific, factual details.")
                submit_review = st.form_submit_button("Publish review", type="primary", use_container_width=True)
                if submit_review:
                    try:
                        db.add_review(int(review_worker["worker_id"]), reviewer, rating, comment)
                        st.success("Review saved and worker's average rating updated.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
    review_df = db.list_reviews()
    st.divider()
    st.markdown("#### Published reviews")
    if review_df.empty:
        st.info("No customer reviews have been submitted in this workspace yet. Existing seed review snippets remain visible on worker profiles.")
    else:
        for _, review in review_df.iterrows():
            with st.container(border=True):
                st.markdown(f"**{review['Worker']}** · {'⭐' * int(round(review['Rating']))} {review['Rating']:.1f}/5")
                st.write(str(review["Review"]))
                st.caption(f"By {review['Customer']} · {review['Created_At']}")

with analytics_tab:
    st.subheader("Marketplace analytics")
    workers = refresh_workers()
    bookings = db.list_bookings()
    snowflake_metrics = db.list_marketplace_metrics()
    if workers.empty:
        st.info("Add workers to generate analytics.")
    else:
        a, b, c, d = st.columns(4)
        a.metric("Median hourly rate", money(workers["Rate_INR_hr"].median()))
        b.metric("Verified share", f"{(workers['Verified'].eq('Yes').mean() * 100):.1f}%")
        c.metric("Average completed jobs", f"{workers['Completed_Jobs'].mean():.1f}")
        d.metric("Pending bookings", int((bookings["Status"] == "Pending").sum()) if not bookings.empty else 0)
        left, right = st.columns(2)
        with left:
            st.markdown("#### Workers by skill")
            st.bar_chart(workers.groupby("Skill").size().sort_values(ascending=False).rename("Workers"))
        with right:
            st.markdown("#### Average hourly rate by city")
            st.bar_chart(workers.groupby("City")["Rate_INR_hr"].mean().sort_values(ascending=False).rename("Average rate (₹/hr)"))
        st.markdown("#### Rating distribution")
        rating_counts = workers.assign(Rating_Band=pd.cut(workers["Rating"], bins=[-0.01, 2, 3, 4, 5], labels=["0–2", "2–3", "3–4", "4–5"])).groupby("Rating_Band", observed=False).size()
        st.bar_chart(rating_counts.rename("Profiles"))
        st.divider()
        st.markdown("#### Snowflake SQL view · worker marketplace metrics")
        st.caption("This table is queried directly from WORKMESH_DB.PUBLIC.WORKER_MARKETPLACE_METRICS.")
        st.dataframe(snowflake_metrics, use_container_width=True, hide_index=True)

with data_tab:
    st.subheader("Data management & configuration")
    workers = refresh_workers()
    st.markdown("#### Export your data")
    exp1, exp2 = st.columns(2)
    exp1.download_button("Download worker directory (CSV)", data=workers_csv_bytes(workers), file_name="workmesh_workers_export.csv", mime="text/csv", use_container_width=True)
    snapshot = {"schema_version": 1, "exported_at": datetime.now().isoformat(timespec="seconds"),
                "workers": workers.to_dict(orient="records"),
                "bookings": db.list_bookings().to_dict(orient="records"),
                "reviews": db.list_reviews().to_dict(orient="records")}
    exp2.download_button("Download workspace backup (JSON)", data=json.dumps(snapshot, indent=2, default=str).encode("utf-8"), file_name="workmesh_backup.json", mime="application/json", use_container_width=True)
    st.divider()
    st.markdown("#### Import a worker directory")
    st.caption("Required CSV columns: Name, Skill, City, Rate_INR_hr, Rating, Completed_Jobs, Verified, Reviews. Optional columns: Review_Count, Bio, Phone, Email, Availability.")
    import_file = st.file_uploader("Choose worker CSV", type=["csv"], key="csv_import")
    import_mode = st.radio("Import mode", ["Add to existing directory", "Replace worker directory"], horizontal=True)
    replace_confirm = False
    if import_mode.startswith("Replace"):
        st.warning("Replacing the directory also deletes its linked bookings and submitted reviews. Download a workspace JSON first.")
        replace_confirm = st.checkbox("I understand and want to replace the current worker directory.", key="replace_workers_confirm")
    if st.button("Import CSV", disabled=import_file is None or (import_mode.startswith("Replace") and not replace_confirm), type="primary"):
        try:
            parsed = normalize_workers_csv(import_file)
            count = db.add_workers_from_df(parsed) if import_mode.startswith("Add") else db.replace_workers_from_df(parsed)
            st.success(f"Imported {count} worker profiles.")
            st.rerun()
        except Exception as exc:
            st.error(f"Import failed: {exc}")
    st.markdown("#### Restore a workspace backup")
    backup_file = st.file_uploader("Choose a WorkMesh JSON backup", type=["json"], key="json_restore")
    restore_confirm = st.checkbox("I understand this replaces all current workers, bookings and reviews.", key="restore_confirm")
    if st.button("Restore workspace backup", disabled=backup_file is None or not restore_confirm):
        try:
            backup_data = json.load(backup_file)
            restored = db.restore_workspace(backup_data)
            st.success(f"Restored {restored['workers']} workers, {restored['bookings']} bookings and {restored['reviews']} reviews.")
            st.rerun()
        except Exception as exc:
            st.error(f"Restore failed: {exc}")
    st.divider()
    st.markdown("#### Snowflake connection & AI")
    st.write("Snowflake is the system of record for worker profiles, bookings and customer reviews. Snowflake Cortex performs AI ranking and Trust Brief generation automatically after a search when enabled. Only eligible, filtered candidate records are sent to Cortex.")
    st.code("POST https://<account-identifier>.snowflakecomputing.com/api/v2/cortex/v1/chat/completions\nAuthorization: Bearer <PROGRAMMATIC_ACCESS_TOKEN>", language="http")
    st.markdown("Required setup: a Snowflake account identifier, login user, PAT, active warehouse, database/schema, an available Cortex model, and the relevant permissions for the token's role.")
    st.markdown("**Current model field:** `" + str(model) + "`  ")
    st.link_button("Snowflake Cortex REST API documentation", "https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-rest-api")
    st.divider()
    st.markdown("#### Snowflake workspace")
    conn_info = db.get_connection_info()
    st.json(conn_info)
    counts = db.get_database_counts()
    st.json(counts)
    st.caption("Worker profiles, bookings and reviews are persisted in Snowflake tables. The local CSV is used only to seed a new, empty Snowflake WORKERS table.")

st.divider()
st.caption("WorkMesh AI · Built for the DrishtiConn / Snowflake hackathon prototype. Sample data is illustrative; verification flags and reviews are not independently validated.")
