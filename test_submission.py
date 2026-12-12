"""Tests for the CampusFix AI complaint submission module.

Each test runs against a throwaway SQLite file, so the real campusfix.db is
never touched. Run with:  py -m unittest test_submission.py -v
"""

import os
import sqlite3
import tempfile
import unittest

import app as campusfix
import database


class ComplaintSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database.DB_PATH = os.path.join(self.temp_dir.name, "test_campusfix.db")
        database.init_db()
        campusfix.app.config.update(TESTING=True)
        self.client = campusfix.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def valid_form(self, **overrides):
        data = {
            "student_name": "Ananya Rao",
            "department": "Computer Science",
            "category": "Wi-Fi / Network",
            "location": "Block C, Room 204",
            "description": "The Wi-Fi in Block C drops every few minutes during lab hours.",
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

    def test_home_page_links_to_submission_form(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'href="/submit"', response.data)
        self.assertNotIn(b'href="#" class="btn"', response.data)

    def test_submission_page_has_all_fields(self):
        response = self.client.get("/submit")
        self.assertEqual(response.status_code, 200)
        for field in (
            b'name="student_name"',
            b'name="department"',
            b'name="category"',
            b'name="location"',
            b'name="description"',
        ):
            self.assertIn(field, response.data)

    def test_valid_submission_is_saved_with_unique_id(self):
        response = self.client.post("/submit", data=self.valid_form())
        self.assertEqual(response.status_code, 302)

        location = response.headers["Location"]
        self.assertTrue(location.startswith("/complaint/CF-"), location)
        complaint_id = location.rsplit("/", 1)[-1]

        rows = self.saved_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["complaint_id"], complaint_id)
        self.assertEqual(rows[0]["student_name"], "Ananya Rao")
        self.assertEqual(rows[0]["department"], "Computer Science")
        self.assertEqual(rows[0]["category"], "Wi-Fi / Network")
        self.assertEqual(rows[0]["location"], "Block C, Room 204")
        self.assertEqual(rows[0]["status"], "Pending")
        self.assertTrue(rows[0]["created_at"])

    def test_success_page_shows_message_and_id(self):
        response = self.client.post("/submit", data=self.valid_form())
        complaint_id = response.headers["Location"].rsplit("/", 1)[-1]

        page = self.client.get(f"/complaint/{complaint_id}")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Complaint submitted successfully", page.data)
        self.assertIn(complaint_id.encode(), page.data)
        self.assertIn(b"Ananya Rao", page.data)

    def test_two_submissions_get_different_ids(self):
        first = self.client.post("/submit", data=self.valid_form())
        second = self.client.post("/submit", data=self.valid_form())
        first_id = first.headers["Location"].rsplit("/", 1)[-1]
        second_id = second.headers["Location"].rsplit("/", 1)[-1]

        self.assertNotEqual(first_id, second_id)
        self.assertEqual(len(self.saved_rows()), 2)

    def test_empty_form_is_rejected_and_nothing_is_saved(self):
        response = self.client.post(
            "/submit",
            data={
                "student_name": "",
                "department": "",
                "category": "",
                "location": "",
                "description": "",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Please enter your full name.", response.data)
        self.assertIn(b"Please select your department.", response.data)
        self.assertIn(b"Please select an issue category.", response.data)
        self.assertIn(b"Please enter where the issue is on campus.", response.data)
        self.assertIn(b"Please describe the issue.", response.data)
        self.assertEqual(len(self.saved_rows()), 0)

    def test_unknown_department_and_category_are_rejected(self):
        response = self.client.post(
            "/submit",
            data=self.valid_form(department="Hogwarts", category="Dragons"),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Please select your department.", response.data)
        self.assertIn(b"Please select an issue category.", response.data)
        self.assertEqual(len(self.saved_rows()), 0)

    def test_name_with_digits_is_rejected(self):
        response = self.client.post(
            "/submit", data=self.valid_form(student_name="Ananya 123")
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Enter 2-80 characters", response.data)
        self.assertEqual(len(self.saved_rows()), 0)

    def test_short_and_long_descriptions_are_rejected(self):
        too_short = self.client.post(
            "/submit", data=self.valid_form(description="Broken")
        )
        self.assertEqual(too_short.status_code, 400)
        self.assertIn(b"at least 15 characters", too_short.data)

        too_long = self.client.post(
            "/submit", data=self.valid_form(description="x" * 1001)
        )
        self.assertEqual(too_long.status_code, 400)
        self.assertIn(b"under 1000 characters", too_long.data)
        self.assertEqual(len(self.saved_rows()), 0)

    def test_form_keeps_typed_values_after_validation_error(self):
        response = self.client.post(
            "/submit",
            data=self.valid_form(student_name="Ananya Rao", description=""),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b'value="Ananya Rao"', response.data)
        self.assertIn(b'value="Block C, Room 204"', response.data)
        self.assertIn(b"<option value=\"Computer Science\"\n                                selected>",
                      response.data.replace(b"\r\n", b"\n"))

    def test_unknown_complaint_id_returns_404(self):
        response = self.client.get("/complaint/CF-20200101-ZZZZ")
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
