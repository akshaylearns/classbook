"""Create a local register, or upgrade a copy of an original project database."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("CLASSBOOK_DATABASE", ROOT / "instance" / "school.db"))


def connect(path):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize(path=DATABASE):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as db, db:
        db.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            migrate_register(db)
            db.execute("PRAGMA user_version = 1")
        if "model_id" not in {r["name"] for r in db.execute("PRAGMA table_info(face_embeddings)")}:
            db.execute(
                "ALTER TABLE face_embeddings ADD COLUMN model_id TEXT NOT NULL DEFAULT 'vggface2'"
            )
        if not any(
            db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
            for table in ("teacher", "students", "class", "subject", "exam", "signup_keys")
        ):
            seed_demo(db)


def migrate_register(db):
    # Originals allowed repeated saves. Merge by lesson, preserving the latest
    # recorded status for each student even when a later roster was partial.
    db.execute(
        """UPDATE schedules SET slotid = (
        SELECT MIN(d2.slotid) FROM dateslot d1 JOIN dateslot d2
        ON d1.date = d2.date AND d1.sessionnum = d2.sessionnum
        WHERE d1.slotid = schedules.slotid)"""
    )
    db.execute(
        """UPDATE attendance SET scheduleid = (
        SELECT MIN(s2.scheduleid) FROM schedules s1 JOIN schedules s2 USING (classid, slotid, subjectid)
        WHERE s1.scheduleid = attendance.scheduleid)"""
    )
    db.execute(
        """DELETE FROM attendance WHERE attendanceid NOT IN
        (SELECT MAX(attendanceid) FROM attendance GROUP BY scheduleid, studentid)"""
    )
    db.execute(
        """DELETE FROM schedules WHERE scheduleid NOT IN
        (SELECT MIN(scheduleid) FROM schedules GROUP BY classid, slotid, subjectid)"""
    )
    db.execute(
        """DELETE FROM dateslot WHERE slotid NOT IN
        (SELECT MIN(slotid) FROM dateslot GROUP BY date, sessionnum)"""
    )
    db.execute(
        """DELETE FROM mark WHERE markid NOT IN
        (SELECT MAX(markid) FROM mark GROUP BY studentid, subjectid, examid)"""
    )
    db.execute("DELETE FROM mark WHERE mark IS NULL OR trim(mark) = ''")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_slot ON dateslot(date, sessionnum)")
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS one_lesson ON schedules(classid, slotid, subjectid)"
    )
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_status ON attendance(scheduleid, studentid)")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_score ON mark(studentid, subjectid, examid)")


def seed_demo(db):
    db.executemany(
        "INSERT INTO class(classname) VALUES (?)",
        [(f"Class {name}",) for name in ("10A", "10B", "11A", "11B")],
    )
    teacher = db.execute(
        "INSERT INTO teacher(teachername, teachusername, teachpass) VALUES (?, ?, ?)",
        ("John Smith", "johnsmith", generate_password_hash("password123")),
    ).lastrowid
    db.executemany(
        "INSERT INTO subject(subjectname, teacherid) VALUES (?, ?)",
        [(name, teacher) for name in ("Mathematics", "Science", "English", "History")],
    )
    db.executemany(
        "INSERT INTO exam(examname) VALUES (?)",
        [(name,) for name in ("Midterm Exam", "Final Exam", "Quiz 1", "Quiz 2")],
    )
    classes = [r[0] for r in db.execute("SELECT classid FROM class ORDER BY classid LIMIT 2")]
    for i, name in enumerate(("Alice Johnson", "Bob Williams", "Charlie Brown", "Diana Miller")):
        db.execute(
            """INSERT INTO students(rollno, studentname, studusername, studpass, classid)
                      VALUES (?, ?, ?, ?, ?)""",
            (
                101 + i,
                name,
                name.split()[0].lower(),
                generate_password_hash("student123"),
                classes[i // 2],
            ),
        )
    db.execute("INSERT INTO signup_keys(secret_key) VALUES ('SCHOOL2023')")


if __name__ == "__main__":
    initialize()
    print(f"Classbook database ready at {DATABASE}")
