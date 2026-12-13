"""SQLite storage layer for CampusFix AI complaints.

The database file (campusfix.db) is created next to this file the first time
the application starts, so the app works no matter which directory it is
launched from.
"""

import os
import secrets
import sqlite3
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "campusfix.db")

STATUS_PENDING = "Pending"
STATUS_IN_PROGRESS = "In Progress"
STATUS_RESOLVED = "Resolved"
# Every status an admin may set. The dashboard filters on exactly these.
STATUSES = (STATUS_PENDING, STATUS_IN_PROGRESS, STATUS_RESOLVED)
FALLBACK_CATEGORY = "Other"

PRIORITY_LOW = "Low"
PRIORITY_MEDIUM = "Medium"
PRIORITY_HIGH = "High"
# Every priority a complaint may carry. A submission that does not send one is
# filed as DEFAULT_PRIORITY rather than rejected.
PRIORITIES = (PRIORITY_LOW, PRIORITY_MEDIUM, PRIORITY_HIGH)
DEFAULT_PRIORITY = PRIORITY_MEDIUM

# Columns added by the classifier feature. Kept in one place so init_db() can
# both create a fresh table and upgrade an older database in place.
PREDICTED_COLUMNS = (
    ("predicted_category", "TEXT NOT NULL DEFAULT 'Other'"),
    ("predicted_confidence", "REAL NOT NULL DEFAULT 0"),
    ("predicted_keywords", "TEXT NOT NULL DEFAULT ''"),
)

# Columns added by the priority feature. The default is written into the column
# so complaints created before it existed read as Medium.
PRIORITY_COLUMNS = (
    ("priority", f"TEXT NOT NULL DEFAULT '{DEFAULT_PRIORITY}'"),
)

# No 0/O or 1/I: a complaint ID has to be readable out loud and easy to type.
ID_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
ID_SUFFIX_LENGTH = 4
ID_MAX_ATTEMPTS = 25


def get_connection():
    """Open a connection that returns rows addressable by column name."""
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    """Create the complaints table if it does not exist yet."""
    connection = get_connection()
    try:
        with connection:
            connection.execute(
                f"""
                CREATE TABLE IF NOT EXISTS complaints (
                    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
                    complaint_id         TEXT NOT NULL UNIQUE,
                    student_name         TEXT NOT NULL,
                    department           TEXT NOT NULL,
                    category             TEXT NOT NULL,
                    location             TEXT NOT NULL,
                    description          TEXT NOT NULL,
                    status               TEXT NOT NULL DEFAULT 'Pending',
                    priority             TEXT NOT NULL DEFAULT '{DEFAULT_PRIORITY}',
                    created_at           TEXT NOT NULL,
                    predicted_category   TEXT NOT NULL DEFAULT 'Other',
                    predicted_confidence REAL NOT NULL DEFAULT 0,
                    predicted_keywords   TEXT NOT NULL DEFAULT ''
                )
                """
            )
            _add_missing_columns(connection)
    finally:
        connection.close()


def _add_missing_columns(connection):
    """Add the columns introduced after a database was first created."""
    existing = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(complaints)").fetchall()
    }
    for name, definition in PREDICTED_COLUMNS + PRIORITY_COLUMNS:
        if name not in existing:
            connection.execute(
                f"ALTER TABLE complaints ADD COLUMN {name} {definition}"
            )


def _new_complaint_id(connection):
    """Build a complaint ID such as CF-20261211-7K3P that is not used yet."""
    prefix = datetime.now().strftime("CF-%Y%m%d-")
    for _ in range(ID_MAX_ATTEMPTS):
        suffix = "".join(secrets.choice(ID_ALPHABET) for _ in range(ID_SUFFIX_LENGTH))
        candidate = prefix + suffix
        taken = connection.execute(
            "SELECT 1 FROM complaints WHERE complaint_id = ?", (candidate,)
        ).fetchone()
        if taken is None:
            return candidate
    raise RuntimeError("Could not generate a unique complaint ID.")


def create_complaint(
    student_name,
    department,
    category,
    location,
    description,
    priority=DEFAULT_PRIORITY,
    predicted_category=FALLBACK_CATEGORY,
    predicted_confidence=0.0,
    predicted_keywords="",
):
    """Save one complaint and return it as a dict, including its complaint_id.

    ``category`` is the category the student picked and is never changed. The
    classifier result is stored beside it in the predicted_* columns.
    """
    connection = get_connection()
    try:
        for _ in range(ID_MAX_ATTEMPTS):
            complaint_id = _new_complaint_id(connection)
            created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                with connection:
                    connection.execute(
                        """
                        INSERT INTO complaints
                            (complaint_id, student_name, department, category,
                             location, description, status, priority, created_at,
                             predicted_category, predicted_confidence,
                             predicted_keywords)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            complaint_id,
                            student_name,
                            department,
                            category,
                            location,
                            description,
                            STATUS_PENDING,
                            priority,
                            created_at,
                            predicted_category,
                            predicted_confidence,
                            predicted_keywords,
                        ),
                    )
            except sqlite3.IntegrityError:
                # Another request grabbed the same ID first: try a fresh one.
                continue
            return get_complaint(complaint_id)
        raise RuntimeError("Could not save the complaint.")
    finally:
        connection.close()


def get_complaint(complaint_id):
    """Return one complaint as a dict, or None when it does not exist."""
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT * FROM complaints WHERE complaint_id = ?", (complaint_id,)
        ).fetchone()
    finally:
        connection.close()
    return dict(row) if row is not None else None


def list_complaints(status=None):
    """Return complaints newest first, optionally only one status.

    ``status`` must be one of STATUSES; pass None for every complaint.
    """
    connection = get_connection()
    try:
        if status is None:
            rows = connection.execute(
                "SELECT * FROM complaints ORDER BY id DESC"
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM complaints WHERE status = ? ORDER BY id DESC",
                (status,),
            ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def update_complaint_status(complaint_id, status):
    """Set the status of one complaint and return it, or None if it is missing.

    Only the status column is written: the complaint text, the student's chosen
    category and the classifier result are left exactly as they were.
    """
    if status not in STATUSES:
        raise ValueError(f"Unknown complaint status: {status!r}")

    connection = get_connection()
    try:
        with connection:
            cursor = connection.execute(
                "UPDATE complaints SET status = ? WHERE complaint_id = ?",
                (status, complaint_id),
            )
        if cursor.rowcount == 0:
            return None
    finally:
        connection.close()
    return get_complaint(complaint_id)


def status_counts():
    """Return {status: number of complaints} for the dashboard filter tabs."""
    counts = {status: 0 for status in STATUSES}
    connection = get_connection()
    try:
        rows = connection.execute(
            "SELECT status, COUNT(*) AS total FROM complaints GROUP BY status"
        ).fetchall()
    finally:
        connection.close()
    for row in rows:
        counts[row["status"]] = row["total"]
    return counts
