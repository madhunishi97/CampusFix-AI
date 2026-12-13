"""Tests for the Low / Medium / High complaint priority feature.

Run with:  py -m unittest test_priority.py -v
Every test uses a throwaway SQLite file, so campusfix.db is never touched.
"""

import os
import re
import sqlite3
import tempfile
import unittest
from unittest import mock

import app as campusfix
import database

ADMIN_ENV = {
    "CAMPUSFIX_ADMIN_USERNAME": "campus-warden",
    "CAMPUSFIX_ADMIN_PASSWORD": "correct horse battery staple",
}


class PriorityTestCase(unittest.TestCase):
    """Temporary database plus a Flask test client."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database.DB_PATH = os.path.join(self.temp_dir.name, "test_campusfix.db")
        database.init_db()
        campusfix.app.config.update(TESTING=True)
        self.client = campusfix.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    # ---------- helpers ----------

    def form(self, **overrides):
        """The submission form. Deliberately sends no priority by default."""
        data = {
            "student_name": "Ananya Rao",
            "department": "Computer Science",
            "category": "Wi-Fi / Network",
            "location": "Block C, Room 204",
            "description": "The Wi-Fi in Block C drops every few minutes.",
        }
        data.update(overrides)
        return data

    def saved_rows(self):
        connection = sqlite3.connect(database.DB_PATH)
        connection.row_factory = sqlite3.Row
        try:
            return connection.execute("SELECT * FROM complaints ORDER BY id").fetchall()
        finally:
            connection.close()

    def submit(self, **overrides):
        response = self.client.post("/submit", data=self.form(**overrides))
        self.assertEqual(response.status_code, 302, response.data[:400])
        return response.headers["Location"].rsplit("/", 1)[-1]

    def login(self):
        env = mock.patch.dict(os.environ, ADMIN_ENV)
        env.start()
        self.addCleanup(env.stop)

        page = self.client.get("/admin/login")
        match = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
        self.assertIsNotNone(match, "login page had no CSRF token")
        response = self.client.post(
            "/admin/login",
            data={
                "username": ADMIN_ENV["CAMPUSFIX_ADMIN_USERNAME"],
                "password": ADMIN_ENV["CAMPUSFIX_ADMIN_PASSWORD"],
                "csrf_token": match.group(1).decode(),
            },
        )
        self.assertEqual(response.status_code, 302, response.data[:300])


class PrioritySubmissionTests(PriorityTestCase):
    def test_submission_without_priority_is_saved_as_medium(self):
        self.submit()
        self.assertEqual(self.saved_rows()[0]["priority"], "Medium")

    def test_blank_priority_is_saved_as_medium(self):
        self.submit(priority="")
        self.assertEqual(self.saved_rows()[0]["priority"], "Medium")

    def test_explicit_priorities_are_saved(self):
        for priority in ("Low", "High"):
            with self.subTest(priority=priority):
                self.submit(priority=priority)
                self.assertEqual(self.saved_rows()[-1]["priority"], priority)

    def test_all_supported_priorities_are_accepted(self):
        for priority in database.PRIORITIES:
            with self.subTest(priority=priority):
                self.submit(priority=priority)
                self.assertEqual(self.saved_rows()[-1]["priority"], priority)
        self.assertEqual(len(self.saved_rows()), len(database.PRIORITIES))

    def test_invalid_priority_is_rejected_and_nothing_is_saved(self):
        response = self.client.post("/submit", data=self.form(priority="Critical"))
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Please select a valid priority.", response.data)
        self.assertEqual(len(self.saved_rows()), 0)

    def test_priority_does_not_change_the_other_columns(self):
        self.submit(priority="High", category="Other")
        row = self.saved_rows()[0]
        self.assertEqual(row["category"], "Other")
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["predicted_category"], "Wi-Fi / Network")
        self.assertEqual(row["priority"], "High")

    def test_submission_page_offers_every_priority_with_medium_preselected(self):
        page = self.client.get("/submit").data.decode("utf-8")
        self.assertIn('name="priority"', page)
        for priority in database.PRIORITIES:
            self.assertIn(f'value="{priority}"', page)
        # Medium is the option selected when the form first opens.
        medium = re.search(r'<option value="Medium"\s*\n?\s*selected>', page)
        self.assertIsNotNone(medium, page[page.find('name="priority"'):][:400])

    def test_typed_priority_is_kept_after_a_validation_error(self):
        response = self.client.post(
            "/submit", data=self.form(priority="High", description="")
        )
        self.assertEqual(response.status_code, 400)
        page = response.data.decode("utf-8")
        self.assertIn('<option value="High"', page)
        self.assertRegex(page, r'<option value="High"\s*\n?\s*selected>')


class PriorityStorageTests(PriorityTestCase):
    def test_create_complaint_defaults_to_medium(self):
        complaint = database.create_complaint(
            student_name="Ananya Rao",
            department="Computer Science",
            category="Other",
            location="Block C",
            description="Something in the corridor is not right.",
        )
        self.assertEqual(complaint["priority"], "Medium")

    def test_existing_rows_become_medium_when_the_column_is_added(self):
        legacy_path = os.path.join(self.temp_dir.name, "legacy.db")
        connection = sqlite3.connect(legacy_path)
        try:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE complaints (
                        id           INTEGER PRIMARY KEY AUTOINCREMENT,
                        complaint_id TEXT NOT NULL UNIQUE,
                        student_name TEXT NOT NULL,
                        department   TEXT NOT NULL,
                        category     TEXT NOT NULL,
                        location     TEXT NOT NULL,
                        description  TEXT NOT NULL,
                        status       TEXT NOT NULL DEFAULT 'Pending',
                        created_at   TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT INTO complaints
                        (complaint_id, student_name, department, category,
                         location, description, status, created_at)
                    VALUES ('CF-20200101-AAAA', 'Old Student', 'Civil Engineering',
                            'Plumbing / Water', 'Block A', 'Row from before priority.',
                            'Pending', '2020-01-01 10:00:00')
                    """
                )
        finally:
            connection.close()

        database.DB_PATH = legacy_path
        database.init_db()

        connection = sqlite3.connect(legacy_path)
        connection.row_factory = sqlite3.Row
        try:
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(complaints)")
            }
            row = connection.execute(
                "SELECT * FROM complaints WHERE complaint_id = 'CF-20200101-AAAA'"
            ).fetchone()
        finally:
            connection.close()

        self.assertIn("priority", columns)
        self.assertEqual(row["priority"], "Medium")
        # The rest of the old row is untouched.
        self.assertEqual(row["category"], "Plumbing / Water")
        self.assertEqual(row["status"], "Pending")

    def test_init_db_can_run_twice_with_the_priority_column(self):
        database.init_db()
        database.init_db()
        connection = sqlite3.connect(database.DB_PATH)
        try:
            columns = [
                row[1]
                for row in connection.execute("PRAGMA table_info(complaints)")
            ]
        finally:
            connection.close()
        self.assertEqual(columns.count("priority"), 1)


class PriorityDisplayTests(PriorityTestCase):
    def test_success_page_shows_the_priority(self):
        complaint_id = self.submit(priority="High")
        page = self.client.get(f"/complaint/{complaint_id}").data
        self.assertIn(b"Priority", page)
        self.assertIn(b"High", page)
        self.assertIn(b"badge--priority-high", page)

    def test_track_page_shows_the_priority(self):
        complaint_id = self.submit(priority="Low")
        page = self.client.post("/track", data={"complaint_id": complaint_id}).data
        self.assertIn(b"Priority", page)
        self.assertIn(b"badge--priority-low", page)

    def test_dashboard_shows_the_priority(self):
        self.submit(priority="High")
        self.login()
        page = self.client.get("/admin/dashboard").data
        self.assertIn(b"Priority", page)
        self.assertIn(b"badge--priority-high", page)


if __name__ == "__main__":
    unittest.main(verbosity=2)
