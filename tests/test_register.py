import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from jinja2 import StrictUndefined

from app import app
from init_db import ROOT, connect, initialize


class CheckedInputs(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.values = {}
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and "checked" in attrs:
            self.values[attrs["name"]] = attrs["value"]


class RegisterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "school.db"
        self.uploads = Path(self.temp.name) / "uploads"
        self.config = patch.dict(
            app.config, TESTING=True, DATABASE=self.path, UPLOAD_FOLDER=self.uploads
        )
        self.config.start()
        self.addCleanup(self.config.stop)
        self.enterContext(patch.object(app.jinja_env, "undefined", StrictUndefined))
        initialize(self.path)
        self.client = app.test_client()
        self.lesson = dict(class_id=1, subject_id=1, date="2025-04-10", session_num=1)
        self.statuses = dict(status_101="present", status_102="absent")
        self.marks = dict(class_id=1, subject_id=1, exam_id=1)

    def login(self, role):
        user, password = (
            ("johnsmith", "password123") if role == "teacher" else ("alice", "student123")
        )
        response = self.client.post(
            "/login", data=dict(role=role, username=user, password=password)
        )
        self.assertEqual(response.status_code, 302)

    def query(self, sql):
        with closing(connect(self.path)) as conn:
            return [tuple(row) for row in conn.execute(sql)]

    def test_routes_render_for_both_roles(self):
        for path in ("/", "/login", "/signup"):
            self.assertEqual(self.client.get(path).status_code, 200)
        self.login("teacher")
        for path in (
            "dashboard",
            "classes",
            "classes/1/students",
            "subjects",
            "exams",
            "attendance",
            "attendance?class_id=1",
            "attendance/view",
            "attendance/summary?class_id=1&subject_id=1",
            "marks?class_id=1&exam_id=1&subject_id=1",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get("/teacher/" + path).status_code, 200)
        self.login("student")
        for path in ("dashboard", "marks", "attendance", "edit-profile"):
            self.assertEqual(self.client.get("/student/" + path).status_code, 200)

    def test_repeat_save_edit_and_subject_summary(self):
        self.login("teacher")
        for _ in range(2):
            self.client.post("/teacher/attendance", data=self.lesson | self.statuses)
        self.assertEqual(self.query("SELECT COUNT(*) FROM dateslot"), [(1,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM schedules"), [(1,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM attendance"), [(2,)])
        summary = self.client.get("/teacher/attendance/summary?class_id=1&subject_id=1")
        self.assertIn(b"50.0%", summary.data)
        self.assertIn(b"Mathematics", self.client.get("/teacher/attendance/view").data)
        self.assertEqual(self.client.get("/teacher/attendance/edit/1").status_code, 200)
        self.client.post(
            "/teacher/attendance/edit/1", data=self.statuses | {"status_101": "absent"}
        )
        self.login("student")
        page = self.client.get("/student/attendance").data
        self.assertNotIn(b"Science", page)
        self.assertIn(b"0 of 1 lessons", page)
        self.assertIn(b"Absent", page)

    def test_incomplete_or_invalid_lesson_cannot_save_partial_register(self):
        self.login("teacher")
        for values in (
            {"status_101": "present"},
            self.statuses | {"session_num": 9},
            self.statuses | {"subject_id": 99},
            self.statuses | {"date": "yesterday"},
        ):
            self.client.post("/teacher/attendance", data=self.lesson | values)
        self.assertEqual(self.query("SELECT COUNT(*) FROM attendance"), [(0,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM dateslot"), [(0,)])

    def test_review_is_a_draft_until_teacher_confirms(self):
        self.login("teacher")
        route = "/teacher/attendance/facial/confirm"
        review = self.client.post(route, data=self.lesson | {"recognized": "101"})
        self.assertIn(b"1 matched by the camera", review.data)
        self.assertEqual(CheckedInputs(review.text).values, self.statuses)
        self.assertEqual(self.query("SELECT COUNT(*) FROM attendance"), [(0,)])
        self.client.post(
            route, data=self.lesson | {"save": "1", "status_101": "absent", "status_102": "present"}
        )
        self.assertEqual(
            self.query("SELECT studentid,status FROM attendance ORDER BY studentid"),
            [(101, "absent"), (102, "present")],
        )

    def test_marks_average_zero_ungraded_and_atomic_validation(self):
        self.login("teacher")
        self.client.post("/teacher/marks", data=self.marks | {"mark_101": "80", "mark_102": ""})
        self.client.post("/teacher/marks", data=self.marks | {"mark_101": "55", "mark_102": "101"})
        self.assertEqual(self.query("SELECT studentid,mark FROM mark"), [(101, 80)])
        self.client.post("/teacher/marks", data=self.marks | {"exam_id": 2, "mark_101": "0"})
        self.login("student")
        self.assertIn(b"40.0 / 100", self.client.get("/student/marks").data)
        self.login("teacher")
        self.client.post("/teacher/marks", data=self.marks | {"mark_101": ""})
        self.assertEqual(self.query("SELECT examid,mark FROM mark"), [(2, 0)])

    def test_registration_catalog_and_profile_changes(self):
        self.client.post(
            "/signup",
            data=dict(
                teachername="New Teacher",
                username="newteacher",
                password="faculty123",
                confirm_password="faculty123",
                secret_key="SCHOOL2023",
            ),
        )
        self.assertEqual(self.query("SELECT COUNT(*) FROM teacher"), [(2,)])
        self.login("teacher")
        for path, form in (
            ("classes", {"class_name": "Class 12A"}),
            ("subjects", {"subject_name": "Biology"}),
            ("exams", {"exam_name": "Practical"}),
        ):
            for _ in range(2):
                self.client.post("/teacher/" + path, data=form)
        self.assertEqual(
            self.query("SELECT COUNT(*) FROM class WHERE classname='Class 12A'"), [(1,)]
        )
        self.assertEqual(
            self.query("SELECT COUNT(*) FROM subject WHERE subjectname='Biology'"), [(1,)]
        )
        self.assertEqual(self.query("SELECT COUNT(*) FROM exam WHERE examname='Practical'"), [(1,)])
        self.client.post(
            "/teacher/classes/1/students",
            data=dict(
                roll_no=105, student_name="Test Student", username="alice", password="sample123"
            ),
        )
        self.assertEqual(self.query("SELECT COUNT(*) FROM students"), [(4,)])
        self.client.post(
            "/teacher/classes/1/students",
            data=dict(
                roll_no=105,
                student_name="Test Student",
                username="teststudent",
                password="sample123",
            ),
        )
        self.assertEqual(self.query("SELECT COUNT(*) FROM students"), [(5,)])
        self.login("student")
        self.client.post(
            "/student/edit-profile",
            data=dict(
                student_name="Alice Example",
                username="alice2",
                current_password="student123",
                new_password="",
                confirm_password="",
            ),
        )
        self.assertEqual(
            self.query("SELECT studusername FROM students WHERE rollno=101"), [("alice2",)]
        )

    def test_bad_photo_does_not_create_an_enrollment(self):
        self.login("student")
        response = self.client.post(
            "/student/upload-profile-image",
            data={"profile_image": (io.BytesIO(b"invalid photo"), "invalid.jpg")},
            follow_redirects=True,
        )
        self.assertIn(b"readable photo", response.data)
        self.assertEqual(self.query("SELECT COUNT(*) FROM face_embeddings"), [(0,)])

    def test_setup_and_legacy_duplicate_migration(self):
        initialize(self.path)
        self.assertEqual(self.query("SELECT COUNT(*) FROM students"), [(4,)])
        old = Path(self.temp.name) / "old.db"
        with closing(sqlite3.connect(old)) as conn, conn:
            conn.executescript((ROOT / "schema.sql").read_text(encoding="utf8"))
            conn.executescript(
                """
                INSERT INTO class VALUES (1,'A');
                INSERT INTO subject VALUES (1,'English',NULL);
                INSERT INTO students VALUES (101,'A','a','unused',1,NULL,NULL);
                INSERT INTO students VALUES (102,'B','b','unused',1,NULL,NULL);
                INSERT INTO dateslot VALUES (1,'2025-04-10',1),(2,'2025-04-10',1);
                INSERT INTO schedules VALUES (1,1,1,1),(2,1,2,1);
                INSERT INTO attendance VALUES (1,1,101,'absent'),(2,1,102,'absent'),(3,2,101,'present');
            """
            )
        initialize(old)
        initialize(old)
        with closing(connect(old)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM schedules").fetchone()[0], 1)
            self.assertEqual(
                [
                    tuple(r)
                    for r in conn.execute(
                        "SELECT studentid,status FROM attendance ORDER BY studentid"
                    )
                ],
                [(101, "present"), (102, "absent")],
            )
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    @unittest.skipUnless(
        os.environ.get("CLASSBOOK_TEST_PHOTO"), "set CLASSBOOK_TEST_PHOTO for real-model inference"
    )
    def test_model_enrollment_matching_and_class_isolation(self):
        from PIL import Image

        photo = Path(os.environ["CLASSBOOK_TEST_PHOTO"]).read_bytes()
        self.login("student")
        for _ in range(2):
            response = self.client.post(
                "/student/upload-profile-image",
                data={"profile_image": (io.BytesIO(photo), "portrait.jpg")},
                follow_redirects=True,
            )
            self.assertIn(b"Photo enrolled", response.data)
        self.assertEqual(self.query("SELECT length(embedding) FROM face_embeddings"), [(2048,)])
        files = list(self.uploads.iterdir())
        self.assertEqual(len(files), 1)
        self.client.post(
            "/student/upload-profile-image",
            data={"profile_image": (io.BytesIO(b"invalid"), "photo.jpg")},
        )
        self.assertEqual(list(self.uploads.iterdir()), files)
        self.assertEqual(
            self.query("SELECT profile_image FROM students WHERE rollno=101"), [(files[0].name,)]
        )
        self.login("teacher")
        self.assertIn(
            b"Start camera", self.client.post("/teacher/attendance/facial", data=self.lesson).data
        )
        scan = "/teacher/attendance/facial/frame"
        # A resized JPEG exercises matching across independently encoded frames.
        resized = io.BytesIO()
        with Image.open(io.BytesIO(photo)) as image:
            image.thumbnail((420, 420))
            image.convert("RGB").save(resized, format="JPEG", quality=80)

        def frame(data, class_id):
            return self.client.post(
                scan, data={"class_id": class_id, "frame": (io.BytesIO(data), "frame.jpg")}
            )

        self.assertEqual(frame(resized.getvalue(), 1).json, {"matched": [101]})
        self.assertEqual(frame(resized.getvalue(), 2).status_code, 422)
        blank = io.BytesIO()
        Image.new("RGB", (320, 240)).save(blank, format="JPEG")
        self.assertEqual(frame(blank.getvalue(), 1).json, {"matched": []})
        self.assertEqual(frame(b"broken", 1).status_code, 422)


if __name__ == "__main__":
    unittest.main()
