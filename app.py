import hmac
import os
import re
import secrets
from functools import wraps

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import classifier
import database

app = Flask(__name__)

# Admin sessions are signed with SECRET_KEY. Set CAMPUSFIX_SECRET_KEY in the
# environment so logins survive a restart; without it a random key is generated
# per process, which is safe but signs every admin out when the server restarts.
app.config.update(
    SECRET_KEY=os.environ.get("CAMPUSFIX_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # The demo runs on plain HTTP. Set this to True when serving over HTTPS.
    SESSION_COOKIE_SECURE=False,
)

DEPARTMENTS = [
    "Computer Science",
    "Information Technology",
    "Artificial Intelligence and Data Science",
    "Electronics and Communication",
    "Electrical and Electronics",
    "Mechanical Engineering",
    "Civil Engineering",
    "Biotechnology",
    "Management Studies",
    "Other",
]

CATEGORIES = [
    "Classroom / Lab",
    "Hostel",
    "Wi-Fi / Network",
    "Electrical",
    "Plumbing / Water",
    "Cleanliness",
    "Furniture",
    "Canteen",
    "Library",
    "Security",
    "Other",
]

PRIORITIES = [
    "Low",
    "Medium",
    "High",
]

# Letters, spaces, apostrophes, hyphens and full stops only.
NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z .'\-]{1,79}$")

NAME_MIN_LENGTH, NAME_MAX_LENGTH = 2, 80
LOCATION_MIN_LENGTH, LOCATION_MAX_LENGTH = 3, 120
DESCRIPTION_MIN_LENGTH, DESCRIPTION_MAX_LENGTH = 15, 1000

# A real ID is 16 characters (CF-20261211-7K3P); this only rejects pasted junk.
TRACKING_ID_MAX_LENGTH = 32

# Admin credentials are read from the environment on every request; they are
# never written into this file or into the database.
ADMIN_USERNAME_ENV = "CAMPUSFIX_ADMIN_USERNAME"
ADMIN_PASSWORD_ENV = "CAMPUSFIX_ADMIN_PASSWORD"
SESSION_ADMIN_KEY = "admin_username"
CSRF_SESSION_KEY = "_csrf_token"
CSRF_FORM_FIELD = "csrf_token"

EMPTY_FORM_VALUES = {
    "student_name": "",
    "department": "",
    "category": "",
    "location": "",
    "description": "",
    "priority": "",
}

database.init_db()


@app.route("/")
def home():
    return render_template("index.html")


def validate_complaint(form):
    """Check a submitted form and return (cleaned values, field errors)."""
    values = {
        "student_name": (form.get("student_name") or "").strip(),
        "department": (form.get("department") or "").strip(),
        "category": (form.get("category") or "").strip(),
        "location": (form.get("location") or "").strip(),
        "description": (form.get("description") or "").strip(),
        "priority": (form.get("priority") or "").strip(),
    }
    errors = {}

    name = values["student_name"]
    if not name:
        errors["student_name"] = "Please enter your full name."
    elif not NAME_PATTERN.match(name):
        errors["student_name"] = (
            "Enter 2-80 characters using letters, spaces, apostrophes, "
            "hyphens or full stops."
        )

    if values["department"] not in DEPARTMENTS:
        errors["department"] = "Please select your department."

    if values["category"] not in CATEGORIES:
        errors["category"] = "Please select an issue category."

    # Priority is optional on the wire: anything that does not send one (an
    # older form, a scripted POST) is filed as Medium instead of being rejected.
    if not values["priority"]:
        values["priority"] = database.DEFAULT_PRIORITY
    elif values["priority"] not in PRIORITIES:
        errors["priority"] = "Please select a valid priority."

    location = values["location"]
    if not location:
        errors["location"] = "Please enter where the issue is on campus."
    elif not LOCATION_MIN_LENGTH <= len(location) <= LOCATION_MAX_LENGTH:
        errors["location"] = (
            f"Location must be between {LOCATION_MIN_LENGTH} and "
            f"{LOCATION_MAX_LENGTH} characters."
        )

    description = values["description"]
    if not description:
        errors["description"] = "Please describe the issue."
    elif len(description) < DESCRIPTION_MIN_LENGTH:
        errors["description"] = (
            f"Please use at least {DESCRIPTION_MIN_LENGTH} characters so staff "
            "can understand the issue."
        )
    elif len(description) > DESCRIPTION_MAX_LENGTH:
        errors["description"] = (
            f"Please keep the description under {DESCRIPTION_MAX_LENGTH} characters."
        )

    return values, errors


@app.route("/submit", methods=["GET", "POST"])
def submit_complaint():
    if request.method == "POST":
        values, errors = validate_complaint(request.form)
        if errors:
            return (
                render_template(
                    "submit.html",
                    departments=DEPARTMENTS,
                    categories=CATEGORIES,
                    values=values,
                    errors=errors,
                    description_max=DESCRIPTION_MAX_LENGTH,
                    priorities=PRIORITIES,
                    default_priority=database.DEFAULT_PRIORITY,
                ),
                400,
            )

        # Classify from the description only. The student's own category is
        # saved untouched; the prediction goes into separate columns.
        prediction = classifier.classify(values["description"])
        complaint = database.create_complaint(
            **values,
            predicted_category=prediction.category,
            predicted_confidence=prediction.confidence,
            predicted_keywords=", ".join(prediction.keywords),
        )
        # Redirect after POST so refreshing the success page cannot resubmit.
        return redirect(
            url_for("complaint_success", complaint_id=complaint["complaint_id"])
        )

    return render_template(
        "submit.html",
        departments=DEPARTMENTS,
        categories=CATEGORIES,
        values=EMPTY_FORM_VALUES,
        errors={},
        description_max=DESCRIPTION_MAX_LENGTH,
        priorities=PRIORITIES,
        default_priority=database.DEFAULT_PRIORITY,
    )


@app.route("/complaint/<complaint_id>")
def complaint_success(complaint_id):
    complaint = database.get_complaint(complaint_id)
    if complaint is None:
        abort(404)
    return render_template("success.html", complaint=complaint)


@app.route("/track", methods=["GET", "POST"])
def track_complaint():
    """Look a complaint up by its ID.

    GET renders the empty form. POST reads the database and renders the same
    page with either the complaint or an error message, so the student can
    correct a mistyped ID without leaving the page.
    """
    if request.method == "POST":
        # IDs are stored in upper case; accept a pasted or typed lower-case ID
        # and any stray spaces around it.
        entered_id = (request.form.get("complaint_id") or "").strip().upper()
        complaint = None
        error = ""
        status_code = 200

        if not entered_id:
            error = "Please enter your complaint ID."
            status_code = 400
        elif len(entered_id) > TRACKING_ID_MAX_LENGTH:
            error = (
                "That is too long to be a complaint ID. A complaint ID looks "
                "like CF-20261211-7K3P."
            )
            status_code = 400
        else:
            complaint = database.get_complaint(entered_id)
            if complaint is None:
                error = (
                    f"No complaint was found with the ID {entered_id}. "
                    "Please check the ID and try again."
                )
                status_code = 404

        return (
            render_template(
                "track.html",
                complaint=complaint,
                error=error,
                complaint_id=entered_id,
            ),
            status_code,
        )

    return render_template(
        "track.html", complaint=None, error="", complaint_id=""
    )


# ---------------------------------------------------------------------------
# Admin dashboard
#
# Access is controlled by a signed session cookie, and the credentials are read
# from environment variables on every request, so nothing secret lives in this
# file. Every admin POST also carries a per-session CSRF token.
# ---------------------------------------------------------------------------


def admin_credentials():
    """Return (username, password) from the environment, empty when unset."""
    return (
        os.environ.get(ADMIN_USERNAME_ENV, ""),
        os.environ.get(ADMIN_PASSWORD_ENV, ""),
    )


def admin_is_configured():
    """True only when both admin environment variables hold a value."""
    username, password = admin_credentials()
    return bool(username and password)


def _safe_equals(submitted, expected):
    """Compare two strings in constant time, tolerating non-ASCII input.

    hmac.compare_digest refuses str objects containing non-ASCII characters,
    so both sides are encoded to UTF-8 bytes first.
    """
    return hmac.compare_digest(submitted.encode("utf-8"), expected.encode("utf-8"))


def admin_is_logged_in():
    
    return bool(session.get(SESSION_ADMIN_KEY))


def csrf_token():
    """Return this session's CSRF token, creating one on first use."""
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def csrf_token_is_valid(submitted):
    """Check a submitted CSRF token against the one stored in the session."""
    expected = session.get(CSRF_SESSION_KEY)
    if not expected or not submitted:
        return False
    return _safe_equals(submitted, expected)


def admin_required(view):
    """Send anyone without an admin session back to the login page."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not admin_is_logged_in():
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    error = ""
    username = ""
    status_code = 200

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not csrf_token_is_valid(request.form.get(CSRF_FORM_FIELD)):
            error = "Your session expired. Please try signing in again."
            status_code = 400
        elif not admin_is_configured():
            error = (
                "Admin sign-in is not configured on this server. Set "
                f"{ADMIN_USERNAME_ENV} and {ADMIN_PASSWORD_ENV} before "
                "starting the app."
            )
            status_code = 503
        else:
            expected_username, expected_password = admin_credentials()
            # Both comparisons always run, so a wrong username and a wrong
            # password take the same amount of time to reject.
            username_ok = _safe_equals(username, expected_username)
            password_ok = _safe_equals(password, expected_password)
            if username_ok and password_ok:
                # Drop anything from the anonymous session before granting
                # admin access, so a pre-login session cannot be reused.
                session.clear()
                session[SESSION_ADMIN_KEY] = expected_username
                return redirect(url_for("admin_dashboard"))
            error = "Incorrect username or password."
            status_code = 401

    return (
        render_template(
            "admin_login.html",
            error=error,
            username=username,
            csrf_token=csrf_token(),
            admin_configured=admin_is_configured(),
            username_env=ADMIN_USERNAME_ENV,
            password_env=ADMIN_PASSWORD_ENV,
        ),
        status_code,
    )


@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    selected_status = (request.args.get("status") or "").strip()
    if selected_status not in database.STATUSES:
        # An unknown ?status= value shows everything instead of erroring.
        selected_status = ""

    counts = database.status_counts()

    return render_template(
        "admin_dashboard.html",
        complaints=database.list_complaints(selected_status or None),
        statuses=database.STATUSES,
        selected_status=selected_status,
        counts=counts,
        total=sum(counts.values()),
        csrf_token=csrf_token(),
        admin_username=session.get(SESSION_ADMIN_KEY),
    )


@app.route("/admin/complaints/<complaint_id>/status", methods=["POST"])
@admin_required
def admin_update_status(complaint_id):
    if not csrf_token_is_valid(request.form.get(CSRF_FORM_FIELD)):
        abort(400, description="Your session expired. Reload the dashboard.")

    new_status = (request.form.get("status") or "").strip()
    if new_status not in database.STATUSES:
        abort(400, description="That is not a valid complaint status.")

    complaint = database.update_complaint_status(complaint_id, new_status)
    if complaint is None:
        abort(404)

    flash(f"Complaint {complaint['complaint_id']} is now {new_status}.", "success")

    # Return the admin to the filter they were looking at.
    return_status = (request.form.get("return_status") or "").strip()
    if return_status in database.STATUSES:
        return redirect(url_for("admin_dashboard", status=return_status))
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/logout", methods=["POST"])
@admin_required
def admin_logout():
    if not csrf_token_is_valid(request.form.get(CSRF_FORM_FIELD)):
        abort(400, description="Your session expired. Reload the dashboard.")
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("admin_login"))


if __name__ == "__main__":
    app.run(debug=True)
