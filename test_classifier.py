"""Tests for the CampusFix AI complaint classifier.

Run with:  py -m unittest test_classifier.py -v
The Flask tests use a throwaway SQLite file, so campusfix.db is never touched.
"""

import os
import sqlite3
import tempfile
import unittest

import app as campusfix
import classifier
import database


class ClassifierUnitTests(unittest.TestCase):
    def test_each_category_is_detected_from_a_realistic_description(self):
        examples = {
            "Classroom / Lab": (
                "The projector in Lecture Hall 2 has not worked for a week and "
                "the whiteboard is broken."
            ),
            "Hostel": (
                "My roommate and I reported the broken door in our hostel room "
                "to the warden twice."
            ),
            "Wi-Fi / Network": (
                "The Wi-Fi in Block C drops every few minutes and the internet "
                "is very slow during lab hours."
            ),
            "Electrical": (
                "The power socket in the corridor sparks when I plug in my "
                "laptop charger."
            ),
            "Plumbing / Water": (
                "The tap in the second floor washroom has been leaking since "
                "Monday and water is everywhere."
            ),
            "Cleanliness": (
                "The corridor near the library is very dirty and there is "
                "garbage all over the floor."
            ),
            "Furniture": (
                "Two chairs in Room 12 have a broken leg and the desk wobbles."
            ),
            "Canteen": (
                "The food in the canteen is stale and the kitchen is not clean."
            ),
            "Library": (
                "The librarian said the book I borrowed is not in the catalogue."
            ),
            "Security": (
                "A stranger was found near the parking gate and the security "
                "guard was not at his post."
            ),
        }
        for expected, description in examples.items():
            with self.subTest(expected=expected):
                result = classifier.classify(description)
                self.assertEqual(result.category, expected)
                self.assertGreater(result.confidence, 0.5)
                self.assertTrue(result.keywords)

    def test_classifier_categories_match_the_form_categories(self):
        self.assertTrue(set(classifier.KEYWORDS) <= set(campusfix.CATEGORIES))
        self.assertIn(classifier.FALLBACK_CATEGORY, campusfix.CATEGORIES)
        self.assertNotIn(classifier.FALLBACK_CATEGORY, classifier.KEYWORDS)

    def test_text_without_keywords_returns_other(self):
        result = classifier.classify(
            "Something is wrong in the main building and nobody is responding."
        )
        self.assertEqual(result.category, "Other")
        self.assertEqual(result.confidence, 0.0)
        self.assertEqual(result.keywords, ())
        self.assertEqual(result.scores, {})

    def test_empty_or_missing_description_returns_other(self):
        for description in ("", "   ", None):
            with self.subTest(description=description):
                result = classifier.classify(description)
                self.assertEqual(result.category, "Other")
                self.assertEqual(result.confidence, 0.0)

    def test_tie_between_two_categories_returns_other(self):
        result = classifier.classify(
            "The projector is broken and the librarian was rude."
        )
        self.assertEqual(result.scores.get("Classroom / Lab"), 3.0)
        self.assertEqual(result.scores.get("Library"), 3.0)
        self.assertEqual(result.category, "Other")
        # The explanation still shows what was found.
        self.assertIn("projector", result.keywords)

    def test_weak_evidence_returns_other(self):
        # Wi-Fi scores 3, but plumbing and cleanliness each add 2, so the
        # winner owns less than MIN_CONFIDENCE of the evidence.
        result = classifier.classify(
            "The router keeps dropping and the washroom smells bad."
        )
        self.assertEqual(result.scores.get("Wi-Fi / Network"), 3.0)
        self.assertLess(result.confidence, classifier.MIN_CONFIDENCE)
        self.assertEqual(result.category, "Other")

    def test_confidence_is_a_share_of_all_evidence(self):
        result = classifier.classify(
            "The canteen food is stale and the kitchen is dirty."
        )
        self.assertEqual(result.category, "Canteen")
        self.assertGreater(result.confidence, 0)
        self.assertLessEqual(result.confidence, 1.0)
        self.assertAlmostEqual(
            result.confidence,
            round(result.scores["Canteen"] / sum(result.scores.values()), 2),
        )

    def test_repeated_keywords_do_not_skew_the_score(self):
        once = classifier.classify("The projector is broken in the lab.")
        many = classifier.classify("projector projector projector projector")
        self.assertEqual(once.category, "Classroom / Lab")
        self.assertEqual(many.category, "Classroom / Lab")
        self.assertLessEqual(
            many.scores["Classroom / Lab"],
            classifier.MAX_HITS_PER_KEYWORD * 3,
        )

    def test_matched_keywords_belong_to_the_predicted_category(self):
        result = classifier.classify(
            "The tap in the washroom is leaking and the pipe is broken."
        )
        self.assertEqual(result.category, "Plumbing / Water")
        for keyword in result.keywords:
            self.assertIn(keyword, classifier.KEYWORDS["Plumbing / Water"])

    def test_explanation_mentions_the_matched_keywords(self):
        result = classifier.classify("The canteen food is stale.")
        self.assertIn("canteen", result.explanation)


class ClassifierStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database.DB_PATH = os.path.join(self.temp_dir.name, "test_campusfix.db")
        database.init_db()
        campusfix.app.config.update(TESTING=True)
        self.client = campusfix.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def form(self, **overrides):
        data = {
            "student_name": "Ananya Rao",
            "department": "Computer Science",
            # The student's own choice differs from what the text says.
            "category": "Other",
            "location": "Block C, Room 204",
            "description": "The Wi-Fi in Block C drops every few minutes and "
                           "the internet is very slow.",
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

    def test_prediction_is_saved_in_sqlite(self):
        self.submit()
        row = self.saved_rows()[0]
        self.assertEqual(row["predicted_category"], "Wi-Fi / Network")
        self.assertGreater(row["predicted_confidence"], 0.5)
        stored = {word.strip() for word in row["predicted_keywords"].split(",")}
        self.assertTrue(stored & {"wifi", "wi-fi", "internet"}, row["predicted_keywords"])

    def test_student_category_is_not_overwritten(self):
        self.submit()
        row = self.saved_rows()[0]
        self.assertEqual(row["category"], "Other")
        self.assertEqual(row["predicted_category"], "Wi-Fi / Network")
        self.assertNotEqual(row["category"], row["predicted_category"])

    def test_unclear_description_saves_other(self):
        self.submit(
            category="Canteen",
            description="Something in the main building is not right.",
        )
        row = self.saved_rows()[0]
        self.assertEqual(row["category"], "Canteen")
        self.assertEqual(row["predicted_category"], "Other")
        self.assertEqual(row["predicted_confidence"], 0.0)
        self.assertEqual(row["predicted_keywords"], "")

    def test_success_page_shows_the_prediction(self):
        complaint_id = self.submit()
        page = self.client.get(f"/complaint/{complaint_id}")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Predicted category", page.data)
        self.assertIn(b"Wi-Fi / Network", page.data)
        self.assertIn(b"Matched keywords", page.data)
        self.assertIn(b"not a trained AI model", page.data)

    def test_success_page_still_shows_the_student_category(self):
        complaint_id = self.submit()
        page = self.client.get(f"/complaint/{complaint_id}")
        self.assertIn(b"Issue category", page.data)
        self.assertIn(b"Your selected category (Other) is unchanged.", page.data)

    def test_database_created_before_the_feature_is_migrated(self):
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
                            'Plumbing / Water', 'Block A', 'Old row from before.',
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

        self.assertIn("predicted_category", columns)
        self.assertIn("predicted_confidence", columns)
        self.assertIn("predicted_keywords", columns)
        self.assertEqual(row["category"], "Plumbing / Water")
        self.assertEqual(row["predicted_category"], "Other")

    def test_init_db_can_run_twice(self):
        database.init_db()
        database.init_db()
        self.assertEqual(len(self.saved_rows()), 0)


class WifiRegressionTests(unittest.TestCase):
    """Regression tests for the reported "Wi-Fi ... computer lab" bug."""

    WIFI_SENTENCES = (
        "Wi-Fi connection is not working",
        "wifi is slow",
        "internet keeps disconnecting",
        # The sentence reported from the browser.
        "Wi-Fi connection is not working properly in the computer lab.",
    )

    def test_wifi_sentences_are_classified_as_wifi(self):
        for sentence in self.WIFI_SENTENCES:
            with self.subTest(sentence=sentence):
                result = classifier.classify(sentence)
                self.assertEqual(
                    result.category, "Wi-Fi / Network", result.scores
                )
                self.assertGreaterEqual(result.confidence, classifier.MIN_CONFIDENCE)

    def test_phrase_and_the_word_inside_it_do_not_score_twice(self):
        # "computer lab" already covers "lab". Counting both gave the location
        # mention 3 + 2 = 5, which outranked the Wi-Fi evidence of 4.
        result = classifier.classify(
            "Wi-Fi connection is not working properly in the computer lab."
        )
        self.assertEqual(result.scores["Classroom / Lab"], 3.0)
        self.assertEqual(result.scores["Wi-Fi / Network"], 4.0)
        self.assertIn("wi-fi", result.keywords)

    def test_a_computer_lab_problem_is_still_classified_as_a_lab(self):
        result = classifier.classify(
            "The computer lab projector is not working and the chairs are broken."
        )
        self.assertEqual(result.category, "Classroom / Lab")


if __name__ == "__main__":
    unittest.main(verbosity=2)
