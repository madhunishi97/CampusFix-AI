"""Tests for the CampusFix AI admin dashboard.

Run with:  py -m unittest test_admin.py -v
Every test uses a throwaway SQLite file, so campusfix.db is never touched.
The admin credentials are injected through the environment, exactly the way
the application reads them at request time.
"""

import os
import re
import sqlite3
import tempfile
import unittest
from unittest import mock

import app as campusfix
import database

ADMIN_USERNAME = "campus-warden"
ADMIN_PASSWORD = "correct horse battery staple"

ADMIN_ENV = {
    "CAMPUSFIX_ADMIN_USERNAME": ADMIN_USERNAME,
    "CAMPUSFIX_ADMIN_PASSWORD": ADMIN_PASSWORD,
}

COMPLAINT = {
    "student_name": "Ananya Rao",
    "department": "Computer Science",
    "category": "Other",
    "location": "Block C, Room 204",
    "description": "The Wi-Fi in Block C drops every few minutes.",
}


class AdminTestCase(unittest.TestCase):
    """Temporary database, environment credentials and a Flask test client."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database.DB_PATH = os.path.join(self.temp_dir.name, "test_campusfix.db")
        database.init_db()
        campusfix.app.config.update(TESTING=True)
        self.client = campusfix.app.test_client()

        env = mock.patch.dict(os.environ, ADMIN_ENV)
        env.start()
        self.addCleanup(env.stop)

    def tearDown(self):
        self.temp_dir.cleanup()

    # ---------- helpers ----------

    def csrf_from(self, response):
        match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
        self.assertIsNotNone(match, "page did not contain a CSRF token")
        return match.group(1).decode()

    def login(self, username=ADMIN_USERNAME, password=ADMIN_PASSWORD):
        token = self.csrf_from(self.client.get("/admin/login"))
        return self.client.post(
            "/admin/login",
            data={"username": username, "password": password, "csrf_token": token},
        )

    def submit(self, **overrides):
        """Create a complaint through the real student form, return its ID."""
        data = dict(COMPLAINT)
        data.update(overrides)
        response = self.client.post("/submit", data=data)
        self.assertEqual(response.status_code, 302, response.data[:300])
        return response.headers["Location"].rsplit("/", 1)[-1]

    def status_of(self, complaint_id):
        return database.get_complaint(complaint_id)["status"]

    def set_status(self, complaint_id, status):
        """Write a status straight to SQLite, to set up filter tests."""
        connection = sqlite3.connect(database.DB_PATH)
        try:
            with connection:
                connection.execute(
                    "UPDATE complaints SET status = ? WHERE complaint_id = ?",
                    (status, complaint_id),
                )
        finally:
            connection.close()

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

    def dashboard_token(self):
        page = self.client.get("/admin/dashboard")
        self.assertEqual(page.status_code, 200)
        return self.csrf_from(page)

    def update_status(self, complaint_id, status, token=None, **extra):
        if token is None:
            token = self.dashboard_token()
        data = {"status": status, "csrf_token": token}
        data.update(extra)
        return self.client.post(
            f"/admin/complaints/{complaint_id}/status", data=data
        )


class AdminLoginTests(AdminTestCase):
    def test_login_page_renders_a_form(self):
        response = self.client.get("/admin/login")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Staff Sign In", response.data)
        self.assertIn(b'name="username"', response.data)
        self.assertIn(b'name="password"', response.data)
        self.assertIn(b'type="password"', response.data)

    def test_login_page_uses_the_shared_stylesheet(self):
        response = self.client.get("/admin/login")
        self.assertIn(b"css/style.css", response.data)

    def test_home_page_links_to_the_staff_sign_in(self):
        page = self.client.get("/").data
        self.assertIn(b"/admin/login", page)

    def test_correct_credentials_open_the_dashboard(self):
        response = self.login()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/admin/dashboard"))

        dashboard = self.client.get("/admin/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"Admin Dashboard", dashboard.data)

    def test_wrong_password_is_rejected(self):
        response = self.login(password="not-the-password")
        self.assertEqual(response.status_code, 401)
        self.assertIn(b"Incorrect username or password.", response.data)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 302)

    def test_wrong_username_is_rejected(self):
        response = self.login(username="someone-else")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 302)

    def test_empty_credentials_are_rejected(self):
        response = self.login(username="", password="")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 302)

    def test_password_is_never_echoed_back(self):
        response = self.login(password="hunter2-secret")
        self.assertNotIn(b"hunter2-secret", response.data)

    def test_non_ascii_password_is_rejected_without_crashing(self):
        # hmac.compare_digest needs bytes, not non-ASCII str, or it raises.
        response = self.login(password="p\u00e4ssw\u00f6rd-\u2713")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 302)

    def test_login_without_csrf_token_is_rejected(self):
        self.client.get("/admin/login")
        response = self.client.post(
            "/admin/login",
            data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 302)

    def test_login_fails_when_credentials_are_not_configured(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("CAMPUSFIX_ADMIN_USERNAME", None)
            os.environ.pop("CAMPUSFIX_ADMIN_PASSWORD", None)

            token = self.csrf_from(self.client.get("/admin/login"))
            response = self.client.post(
                "/admin/login",
                data={"username": "", "password": "", "csrf_token": token},
            )
            self.assertEqual(response.status_code, 503)
            self.assertIn(b"not configured", response.data)
            self.assertEqual(self.client.get("/admin/dashboard").status_code, 302)

    def test_credentials_come_from_the_environment(self):
        # Change the environment, not the code: the old password stops working.
        with mock.patch.dict(
            os.environ,
            {
                "CAMPUSFIX_ADMIN_USERNAME": "other-admin",
                "CAMPUSFIX_ADMIN_PASSWORD": "a-different-secret",
            },
        ):
            self.assertEqual(self.login().status_code, 401)
            self.assertEqual(self.client.get("/admin/dashboard").status_code, 302)

            response = self.login("other-admin", "a-different-secret")
            self.assertEqual(response.status_code, 302)
            self.assertEqual(self.client.get("/admin/dashboard").status_code, 200)


class AdminAccessTests(AdminTestCase):
    def test_dashboard_requires_login(self):
        complaint_id = self.submit()
        response = self.client.get("/admin/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/admin/login"))
        # No complaint data may leak through the redirect.
        self.assertNotIn(b"Block C, Room 204", response.data)
        self.assertNotIn(complaint_id.encode(), response.data)

    def test_status_update_requires_login(self):
        complaint_id = self.submit()
        # Even a valid CSRF token from the login page does not grant access.
        token = self.csrf_from(self.client.get("/admin/login"))
        response = self.client.post(
            f"/admin/complaints/{complaint_id}/status",
            data={"status": "Resolved", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/admin/login"))
        self.assertEqual(self.status_of(complaint_id), "Pending")

    def test_logout_requires_login(self):
        response = self.client.post("/admin/logout")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/admin/login"))

    def test_admin_can_sign_out_and_is_locked_out_again(self):
        self.login()
        token = self.dashboard_token()
        response = self.client.post("/admin/logout", data={"csrf_token": token})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/admin/login"))
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 302)

    def test_logout_without_csrf_token_is_rejected(self):
        self.login()
        response = self.client.post("/admin/logout")
        self.assertEqual(response.status_code, 400)
        # Still signed in.
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 200)

    def test_session_cookie_is_httponly_and_samesite(self):
        response = self.client.get("/admin/login")
        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)

    def test_student_pages_do_not_show_admin_controls(self):
        self.submit()
        for url in ("/", "/submit", "/track"):
            page = self.client.get(url).data
            self.assertNotIn(b"Update status", page, url)
            self.assertNotIn(b"Save status", page, url)


class AdminListingTests(AdminTestCase):
    def test_dashboard_lists_every_required_field(self):
        complaint_id = self.submit()
        stored = self.rows()[0]
        self.login()

        page = self.client.get("/admin/dashboard").data

        self.assertIn(complaint_id.encode(), page)
        for label in (
            b"Student name",
            b"Department",
            b"Category",
            b"Predicted category",
            b"Campus location",
            b"Description",
            b"Submitted on",
            b"Status",
        ):
            self.assertIn(label, page)

        # The values are read from the database row, not from the request.
        for field in (
            "student_name",
            "department",
            "category",
            "predicted_category",
            "location",
            "description",
            "created_at",
            "status",
        ):
            self.assertIn(stored[field].encode(), page, field)

    def test_all_complaints_are_listed(self):
        first = self.submit(location="Block A, Room 101")
        second = self.submit(location="Library, First Floor")
        self.login()

        page = self.client.get("/admin/dashboard").data
        self.assertIn(first.encode(), page)
        self.assertIn(second.encode(), page)
        self.assertIn(b"Block A, Room 101", page)
        self.assertIn(b"Library, First Floor", page)

    def test_pending_filter_shows_only_pending(self):
        pending = self.submit(location="Block A, Room 101")
        resolved = self.submit(location="Library, First Floor")
        self.set_status(resolved, "Resolved")
        self.login()

        page = self.client.get("/admin/dashboard?status=Pending").data
        self.assertIn(pending.encode(), page)
        self.assertNotIn(resolved.encode(), page)
        self.assertIn(b"with status Pending", page)

    def test_in_progress_filter_shows_only_in_progress(self):
        started = self.submit(location="Block A, Room 101")
        pending = self.submit(location="Library, First Floor")
        self.set_status(started, "In Progress")
        self.login()

        page = self.client.get("/admin/dashboard?status=In+Progress").data
        self.assertIn(started.encode(), page)
        self.assertNotIn(pending.encode(), page)

    def test_resolved_filter_shows_only_resolved(self):
        resolved = self.submit(location="Block A, Room 101")
        pending = self.submit(location="Library, First Floor")
        self.set_status(resolved, "Resolved")
        self.login()

        page = self.client.get("/admin/dashboard?status=Resolved").data
        self.assertIn(resolved.encode(), page)
        self.assertNotIn(pending.encode(), page)

    def test_unknown_filter_value_shows_everything(self):
        first = self.submit(location="Block A, Room 101")
        second = self.submit(location="Library, First Floor")
        self.login()

        response = self.client.get("/admin/dashboard?status=NotAStatus")
        self.assertEqual(response.status_code, 200)
        self.assertIn(first.encode(), response.data)
        self.assertIn(second.encode(), response.data)

    def test_filter_tabs_link_to_each_status(self):
        self.login()
        page = self.client.get("/admin/dashboard").data
        self.assertIn(b"/admin/dashboard?status=Pending", page)
        self.assertIn(b"/admin/dashboard?status=Resolved", page)
        self.assertIn(b"status=In+Progress", page)

    def test_empty_database_shows_an_empty_state(self):
        self.login()
        response = self.client.get("/admin/dashboard")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'id="admin-empty"', response.data)
        self.assertIn(b"No complaints have been submitted yet.", response.data)
        self.assertNotIn(b'class="card admin-complaint"', response.data)

    def test_empty_filter_shows_an_empty_state_for_that_status(self):
        self.submit()
        self.login()
        page = self.client.get("/admin/dashboard?status=Resolved").data
        self.assertIn(b"There are no complaints with the status Resolved.", page)

    def test_dashboard_reuses_the_shared_stylesheet(self):
        self.login()
        page = self.client.get("/admin/dashboard").data
        self.assertIn(b"css/style.css", page)


class AdminStatusUpdateTests(AdminTestCase):
    def test_admin_can_move_a_complaint_to_in_progress(self):
        complaint_id = self.submit()
        self.login()

        response = self.update_status(complaint_id, "In Progress")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.status_of(complaint_id), "In Progress")

    def test_every_status_can_be_set(self):
        complaint_id = self.submit()
        self.login()
        for status in ("In Progress", "Resolved", "Pending"):
            response = self.update_status(complaint_id, status)
            self.assertEqual(response.status_code, 302, status)
            self.assertEqual(self.status_of(complaint_id), status)

    def test_success_message_is_shown_after_an_update(self):
        complaint_id = self.submit()
        self.login()
        self.update_status(complaint_id, "Resolved")

        page = self.client.get("/admin/dashboard").data
        self.assertIn(f"Complaint {complaint_id} is now Resolved.".encode(), page)

    def test_updated_status_is_visible_on_the_dashboard(self):
        complaint_id = self.submit()
        self.login()
        self.update_status(complaint_id, "Resolved")

        page = self.client.get("/admin/dashboard").data
        self.assertIn(b"badge--resolved", page)

    def test_invalid_status_is_rejected(self):
        complaint_id = self.submit()
        self.login()

        response = self.update_status(complaint_id, "Deleted")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.status_of(complaint_id), "Pending")

    def test_unknown_complaint_id_returns_404(self):
        self.login()
        response = self.update_status("CF-20200101-ZZZZ", "Resolved")
        self.assertEqual(response.status_code, 404)

    def test_update_without_csrf_token_is_rejected(self):
        complaint_id = self.submit()
        self.login()

        response = self.client.post(
            f"/admin/complaints/{complaint_id}/status",
            data={"status": "Resolved"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.status_of(complaint_id), "Pending")

    def test_update_only_changes_the_status(self):
        complaint_id = self.submit()
        before = self.rows()[0]
        self.login()
        self.update_status(complaint_id, "Resolved")
        after = self.rows()[0]

        for field in (
            "student_name",
            "department",
            "category",
            "predicted_category",
            "predicted_confidence",
            "predicted_keywords",
            "location",
            "description",
            "created_at",
        ):
            self.assertEqual(before[field], after[field], field)
        self.assertEqual(after["status"], "Resolved")

    def test_updating_status_never_deletes_records(self):
        first = self.submit(location="Block A, Room 101")
        second = self.submit(location="Library, First Floor")
        self.login()

        self.update_status(first, "Resolved")
        self.assertEqual(len(self.rows()), 2)
        self.assertIsNotNone(database.get_complaint(first))
        self.assertIsNotNone(database.get_complaint(second))

    def test_filter_is_kept_after_an_update(self):
        complaint_id = self.submit()
        self.login()

        response = self.update_status(
            complaint_id, "Resolved", return_status="Pending"
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("status=Pending", response.headers["Location"])

    def test_student_tracking_page_shows_the_new_status(self):
        complaint_id = self.submit()
        self.login()
        self.update_status(complaint_id, "Resolved")

        page = self.client.post(
            "/track", data={"complaint_id": complaint_id}
        ).data
        self.assertIn(b"Resolved", page)

    def test_submission_and_classifier_still_work_after_admin_use(self):
        first = self.submit()
        self.login()
        self.update_status(first, "In Progress")

        second = self.submit(
            category="Cleanliness",
            description="The corridor near the library is dirty and there is garbage.",
        )
        stored = database.get_complaint(second)
        self.assertEqual(stored["predicted_category"], "Cleanliness")
        self.assertEqual(stored["status"], "Pending")
        self.assertEqual(len(self.rows()), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
