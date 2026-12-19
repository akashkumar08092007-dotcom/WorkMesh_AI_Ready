from __future__ import annotations

import os
import unittest
from unittest.mock import Mock, patch

import pandas as pd

import database
from data_utils import get_summary_metrics, normalize_workers_csv
from matching import rank_workers, trust_brief
from snowflake_api import ask_snowflake_cortex, normalize_account_url


class WorkMeshSnowflakeTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "SNOWFLAKE_ACCOUNT": "demo-org-demo-account",
            "SNOWFLAKE_USER": "WORKMESH_DEMO_USER",
            "SNOWFLAKE_PAT": "test-pat-value",
            "SNOWFLAKE_WAREHOUSE": "WORKMESH_WH",
            "SNOWFLAKE_DATABASE": "WORKMESH_DB",
            "SNOWFLAKE_SCHEMA": "PUBLIC",
            "SNOWFLAKE_ROLE": "",
        }, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_snowflake_configuration_and_identifier_validation(self):
        cfg = database.get_config()
        self.assertEqual(cfg["account"], "demo-org-demo-account")
        self.assertEqual(cfg["database"], "WORKMESH_DB")
        self.assertEqual(cfg["schema"], "PUBLIC")
        self.assertEqual(database._identifier("table", "worker_table"), "WORKER_TABLE")
        with self.assertRaises(ValueError):
            database._identifier("table", "WORKERS; DROP TABLE WORKERS")

    def test_snowflake_connector_uses_pat_and_closes_session(self):
        fake_conn = Mock()
        with patch("snowflake.connector.connect", return_value=fake_conn) as connect:
            with database.get_connection() as conn:
                self.assertIs(conn, fake_conn)
        kwargs = connect.call_args.kwargs
        self.assertEqual(kwargs["account"], "demo-org-demo-account")
        self.assertEqual(kwargs["user"], "WORKMESH_DEMO_USER")
        self.assertEqual(kwargs["token"], "test-pat-value")
        self.assertEqual(kwargs["authenticator"], "PROGRAMMATIC_ACCESS_TOKEN")
        self.assertEqual(kwargs["database"], "WORKMESH_DB")
        self.assertEqual(kwargs["warehouse"], "WORKMESH_WH")
        fake_conn.autocommit.assert_called_once_with(False)
        fake_conn.commit.assert_called_once()
        fake_conn.close.assert_called_once()

    def test_empty_snowflake_result_keeps_column_schema(self):
        class EmptyCursor:
            description = [("City",), ("Worker_Count",)]
            def fetchall(self):
                return []
        frame = database._frame(EmptyCursor())
        self.assertEqual(frame.columns.tolist(), ["City", "Worker_Count"])
        self.assertTrue(frame.empty)

    def test_worker_payload_validation(self):
        row = database._worker_payload({
            "Name": "Akash Test", "Skill": "Electrician", "City": "Gwalior",
            "Rate_INR_hr": 350, "Rating": 4.8, "Completed_Jobs": 12,
            "Verified": "yes", "Reviews": "Arrived on time", "Phone": "123",
        })
        database._validate_worker(row)
        self.assertEqual(row["verified"], "Yes")
        self.assertEqual(row["rate"], 350)
        with self.assertRaises(ValueError):
            database._validate_worker({**row, "rate": -2})

    def test_account_identifier_and_host_normalization(self):
        self.assertEqual(normalize_account_url("org-account"), "https://org-account.snowflakecomputing.com")
        self.assertEqual(normalize_account_url("org-account.snowflakecomputing.com/path"), "https://org-account.snowflakecomputing.com")
        self.assertEqual(normalize_account_url("https://org-account.snowflakecomputing.com/"), "https://org-account.snowflakecomputing.com")
        with self.assertRaises(ValueError):
            normalize_account_url("http://org-account.snowflakecomputing.com")

    def test_example_credentials_are_rejected_as_placeholders(self):
        with patch.dict(os.environ, {
            "SNOWFLAKE_ACCOUNT": "org-account",
            "SNOWFLAKE_USER": "your_snowflake_login_name",
            "SNOWFLAKE_PAT": "your_programmatic_access_token",
        }, clear=False):
            with self.assertRaisesRegex(RuntimeError, "SNOWFLAKE_USER.*SNOWFLAKE_PAT"):
                database.get_config()

    def test_snowflake_cortex_request_contract(self):
        fake_response = Mock()
        fake_response.ok = True
        fake_response.json.return_value = {"choices": [{"message": {"content": "Top match: Rahul Sharma"}}]}
        with patch("snowflake_api.requests.post", return_value=fake_response) as post:
            result = ask_snowflake_cortex(
                "demo-org-demo-account", "test-pat", "openai-gpt-5",
                "Name,Skill\nRahul Sharma,Electrician", "Find an electrician in Gwalior"
            )
        self.assertEqual(result, "Top match: Rahul Sharma")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://demo-org-demo-account.snowflakecomputing.com/api/v2/cortex/v1/chat/completions")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-pat")
        self.assertEqual(kwargs["headers"]["X-Snowflake-Authorization-Token-Type"], "PROGRAMMATIC_ACCESS_TOKEN")
        self.assertEqual(kwargs["json"]["model"], "openai-gpt-5")

    def test_csv_review_count_defaults_from_seed_rating(self):
        csv_data = (
            "Name,Skill,City,Rate_INR_hr,Rating,Completed_Jobs,Verified,Reviews\n"
            "A,Tutor,Indore,300,4.5,3,Yes,Clear teaching\n"
            "B,Helper,Gwalior,200,0,0,No,\n"
        )
        df = normalize_workers_csv(csv_data)
        self.assertEqual(df["Review_Count"].tolist(), [1, 0])

    def test_matching_filters_and_trust_brief(self):
        df = pd.DataFrame([
            {"worker_id": 1, "Name": "Rahul Sharma", "Skill": "Electrician", "City": "Gwalior",
             "Rate_INR_hr": 350, "Rating": 4.8, "Completed_Jobs": 64, "Verified": "Yes",
             "Reviews": "Fixed wiring fast and arrived on time", "Bio": "Residential wiring"},
            {"worker_id": 2, "Name": "Vikram Patel", "Skill": "Electrician", "City": "Gwalior",
             "Rate_INR_hr": 450, "Rating": 4.2, "Completed_Jobs": 23, "Verified": "No",
             "Reviews": "Good work but arrived late", "Bio": "Electrical repair"},
            {"worker_id": 3, "Name": "Amit Verma", "Skill": "Plumber", "City": "Gwalior",
             "Rate_INR_hr": 300, "Rating": 4.9, "Completed_Jobs": 41, "Verified": "Yes",
             "Reviews": "Resolved pipe leak quickly", "Bio": "Plumbing"},
        ])
        results, constraints = rank_workers(df, "Reliable verified electrician in Gwalior under ₹500/hr with high ratings")
        self.assertEqual(results["worker_id"].tolist(), [1])
        self.assertEqual(constraints["city"], "Gwalior")
        self.assertIn("directory flag: marked verified", trust_brief(results.iloc[0]).lower())

    def test_csv_validation_and_metrics(self):
        csv_data = "Name,Skill,City,Rate_INR_hr,Rating,Completed_Jobs,Verified,Reviews\nA,Tutor,Indore,300,4.5,3,Yes,Clear teaching\n"
        df = normalize_workers_csv(csv_data)
        metrics = get_summary_metrics(df)
        self.assertEqual(metrics["total"], 1)
        self.assertEqual(metrics["verified"], 1)
        with self.assertRaises(ValueError):
            normalize_workers_csv("Name,City\nA,Indore\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
