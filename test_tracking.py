"""Tests for the CampusFix AI complaint tracking page.

Run with:  py -m unittest test_tracking.py -v
Every test uses a throwaway SQLite file, so campusfix.db is never touched.
"""

import os
import sqlite3
import tempfile
import unittest

import app as campusfix
import database


class ComplaintTrackingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database.DB_PATH = os.path.join(self.temp_dir.name, "test_campusfix.db")
        database.init_db()
        campusfix.app.config.update(TESTING=True)
        self.client = campusfix.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    # ---------- helpers ----------

    def submit(self, **overrides):
        """Create a complaint through the real submission form, return its ID."""
        data = {
            "student_name": "Ananya Rao",
            "department": "Computer Science",
            "category": "Other",
            "location": "Block C, Room 204",
            "description": "The Wi-Fi in Block C drops every few minutes.",
        }
        data.update(overrides)
        response = self.client.post("/submit", data=data)
        self.assertEqual(response.status_code, 302, response.data[:400])
        return response.headers["Location"].rsplit("/", 1)[-1]

    def track(self, complaint_id):
        return self.client.post("/track", data={"complaint_id": complaint_id})

    def rows(self):
        connection = sqlite3.connect(database.DB_PATH)
        connection.row_factory = sqlite3.Row
        try:
            return [
                dict(row)
                for row in connection.execute("SELECT * FROM complaints ORDER BY id")
            ]
        finally:
            connection.close()

    def set_status(self, complaint_id, status):
        connection = sqlite3.connect(database.DB_PATH)
        try:
            with connection:
                connection.execute(
                    "UPDATE complaints SET status = ? WHERE complaint_id = ?",
                    (status, complaint_id),
                )
        finally:
            connection.close()

    # ---------- the page itself ----------

    def test_track_page_renders_the_id_form(self):
        response = self.client.get("/track")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Track a Complaint", response.data)
        self.assertIn(b'name="complaint_id"', response.data)
        self.assertIn(b'action="/track"', response.data)
        self.assertNotIn(b'id="track-result"', response.data)

    def test_track_page_reuses_the_shared_stylesheet(self):
        response = self.client.get("/track")
        self.assertIn(b"css/style.css", response.data)

    def test_home_page_has_a_track_complaint_button(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'href="/track"', response.data)
        self.assertIn(b"Track Complaint", response.data)
        # The Get Started button still goes to the form.
        self.assertIn(b'href="/submit"', response.data)

    # ---------- valid IDs ----------

    def test_valid_id_shows_every_required_field(self):
        complaint_id = self.submit()
        stored = self.rows()[0]

        response = self.track(complaint_id)
        self.assertEqual(response.status_code, 200)
        page = response.data

        self.assertIn(complaint_id.encode(), page)
        for label in (
            b"Complaint ID",
            b"Issue category",
            b"Predicted category",
            b"Campus location",
            b"Description",
            b"Submitted on",
            b"Current status",
        ):
            self.assertIn(label, page)

        # The values come from the database row, not from the request.
        self.assertIn(b"Other", page)                       # selected category
        self.assertIn(b"Wi-Fi / Network", page)             # predicted category
        self.assertIn(stored["location"].encode(), page)
        self.assertIn(stored["description"].encode(), page)
        self.assertIn(stored["created_at"].encode(), page)
        self.assertIn(stored["status"].encode(), page)

    def test_lowercase_and_padded_id_still_finds_the_complaint(self):
        complaint_id = self.submit()
        response = self.track(f"  {complaint_id.lower()}  ")
        self.assertEqual(response.status_code, 200)
        self.assertIn(complaint_id.encode(), response.data)
        self.assertIn(b'id="track-result"', response.data)

    def test_tracking_a_second_complaint_shows_only_that_one(self):
        first = self.submit(location="Block A, Room 101")
        second = self.submit(location="Library, First Floor")
        self.assertNotEqual(first, second)

        page = self.track(second).data
        self.assertIn(b"Library, First Floor", page)
        self.assertNotIn(b"Block A, Room 101", page)

    def test_complaint_without_keywords_shows_other_and_says_why(self):
        complaint_id = self.submit(
            category="Canteen",
            description="Something in the main building is not right.",
        )
        page = self.track(complaint_id).data
        self.assertIn(b"No category keywords were found", page)
        self.assertIn(b"Canteen", page)
        self.assertIn(b"Other", page)

    # ---------- invalid IDs ----------

    def test_unknown_id_shows_a_clear_error(self):
        response = self.track("CF-20200101-ZZZZ")
        self.assertEqual(response.status_code, 404)
        self.assertIn(b"No complaint was found with the ID CF-20200101-ZZZZ", response.data)
        self.assertIn(b"Please check the ID and try again.", response.data)
        self.assertNotIn(b'id="track-result"', response.data)
        # The form is still there so the student can correct the ID.
        self.assertIn(b'name="complaint_id"', response.data)

    def test_empty_id_asks_for_an_id(self):
        response = self.track("   ")
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Please enter your complaint ID.", response.data)
        self.assertNotIn(b'id="track-result"', response.data)

    def test_over_long_id_is_rejected(self):
        response = self.track("CF-" + "9" * 40)
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"too long to be a complaint ID", response.data)

    def test_wrong_id_does_not_leak_another_complaint(self):
        self.submit(description="A private description about a hostel tap.")
        page = self.track("CF-20200101-AAAA").data
        self.assertEqual(page.count(b"hostel tap"), 0)

    # ---------- status display ----------

    def test_status_is_read_from_the_database(self):
        complaint_id = self.submit()
        self.set_status(complaint_id, "In Progress")

        response = self.track(complaint_id)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"In Progress", response.data)
        self.assertNotIn(b"Pending", response.data)

    def test_default_status_is_pending(self):
        complaint_id = self.submit()
        page = self.track(complaint_id).data
        self.assertIn(b"Pending", page)

    # ---------- nothing is modified ----------

    def test_tracking_does_not_change_or_delete_records(self):
        complaint_id = self.submit()
        before = self.rows()

        self.assertEqual(self.track(complaint_id).status_code, 200)
        self.assertEqual(self.track("CF-20200101-ZZZZ").status_code, 404)
        self.assertEqual(self.track("").status_code, 400)

        after = self.rows()
        self.assertEqual(before, after)
        self.assertEqual(len(after), 1)

    def test_submission_and_classifier_still_work_after_tracking(self):
        first = self.submit()
        self.assertEqual(self.track(first).status_code, 200)

        second = self.submit(
            category="Cleanliness",
            description="The corridor near the library is dirty and there is garbage.",
        )
        page = self.track(second).data
        self.assertEqual(page.count(b"id=\"track-result\""), 1)
        self.assertIn(b"Cleanliness", page)
        self.assertIn(b"corridor near the library", page)
        self.assertEqual(len(self.rows()), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
