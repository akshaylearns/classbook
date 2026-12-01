"""Classbook web application. Run python app.py to start a local register."""

import os
import sqlite3
from datetime import date
from functools import wraps
from pathlib import Path
from uuid import uuid4

from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

import face_recognition as vision
from init_db import DATABASE, ROOT, connect, initialize

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("CLASSBOOK_SECRET") or os.urandom(32),
    DATABASE=DATABASE,
    UPLOAD_FOLDER=ROOT / "static" / "uploads",
)


def db():
    if "db" not in g:
        g.db = connect(app.config["DATABASE"])
    return g.db


@app.teardown_appcontext
def close_db(error):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def login_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") != role:
                flash(f"Sign in as a {role} to open that page.", "info")
                return redirect(url_for("login", role=role))
            return view(*args, **kwargs)

        return wrapped

    return decorator


def classes():
    return db().execute("SELECT * FROM class ORDER BY classname").fetchall()


def subjects():
    return (
        db()
        .execute(
            "SELECT * FROM subject WHERE teacherid=? ORDER BY subjectname", (session["user_id"],)
        )
        .fetchall()
    )


def exams():
    return db().execute("SELECT * FROM exam ORDER BY examname").fetchall()


def roster(class_id):
    return (
        db()
        .execute(
            """SELECT rollno, studentname, s.embedding_id, f.model_id FROM students s
                        LEFT JOIN face_embeddings f USING(embedding_id) WHERE classid=? ORDER BY rollno""",
            (class_id,),
        )
        .fetchall()
    )


def back(endpoint, message, category="success", **kwargs):
    flash(message, category)
    return redirect(url_for(endpoint, **kwargs))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    role = request.values.get("role", "teacher")
    if request.method == "POST":
        tables = {
            "teacher": ("teacher", "teachusername", "teachpass", "teacherid", "teachername"),
            "student": ("students", "studusername", "studpass", "rollno", "studentname"),
        }
        if role in tables:
            table, login_col, password_col, id_col, name_col = tables[role]
            user = (
                db()
                .execute(
                    f"SELECT * FROM {table} WHERE {login_col}=?",
                    (request.form.get("username", "").strip(),),
                )
                .fetchone()
            )
            if user and check_password_hash(user[password_col], request.form.get("password", "")):
                session.clear()
                session.update(user_id=user[id_col], username=user[name_col], role=role)
                return redirect(url_for(role + "_dashboard"))
        flash("Check your role, username and password, then try again.", "error")
    return render_template("login.html", role=role)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        f = request.form
        name, username = f.get("teachername", "").strip(), f.get("username", "").strip()
        key = (
            db()
            .execute(
                "SELECT 1 FROM signup_keys WHERE secret_key=? AND is_active=1",
                (f.get("secret_key", ""),),
            )
            .fetchone()
        )
        if not name or not username or not f.get("password"):
            flash("Enter your name, username and password.", "error")
        elif f.get("password") != f.get("confirm_password"):
            flash("The passwords must match.", "error")
        elif not key:
            flash("Check the teacher registration key.", "error")
        else:
            try:
                with db() as conn:
                    conn.execute(
                        "INSERT INTO teacher(teachername, teachusername, teachpass) VALUES (?, ?, ?)",
                        (name, username, generate_password_hash(f["password"])),
                    )
                return back("login", "Your teacher account is ready. Sign in to continue.")
            except sqlite3.IntegrityError:
                flash("That username is already in use.", "error")
    return render_template("signup.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/teacher/dashboard")
@login_required("teacher")
def teacher_dashboard():
    today = date.today()
    recent = (
        db()
        .execute(
            """SELECT sc.scheduleid, c.classname, s.subjectname, d.date, d.sessionnum,
        COUNT(a.attendanceid) AS total, SUM(a.status='present') AS present
        FROM schedules sc JOIN class c USING(classid) JOIN dateslot d USING(slotid)
        JOIN subject s USING(subjectid) JOIN attendance a USING(scheduleid)
        WHERE s.teacherid=? GROUP BY sc.scheduleid ORDER BY d.date DESC, d.sessionnum DESC LIMIT 5""",
            (session["user_id"],),
        )
        .fetchall()
    )
    counts = db().execute("""SELECT
        (SELECT COUNT(*) FROM schedules JOIN subject USING(subjectid) WHERE teacherid=?) AS lessons,
        (SELECT COUNT(*) FROM mark JOIN subject USING(subjectid) WHERE teacherid=?) AS marks""",
        (session["user_id"], session["user_id"])).fetchone()
    return render_template(
        "teacher/dashboard.html", classes=classes(), subjects=subjects(), recent=recent, today=today, counts=counts
    )


def lesson_details(form):
    class_info = (
        db().execute("SELECT * FROM class WHERE classid=?", (form.get("class_id"),)).fetchone()
    )
    subject = (
        db()
        .execute(
            "SELECT * FROM subject WHERE subjectid=? AND teacherid=?",
            (form.get("subject_id"), session["user_id"]),
        )
        .fetchone()
    )
    try:
        day = date.fromisoformat(form.get("date", "")).isoformat()
        period = int(form.get("session_num", ""))
    except ValueError:
        raise ValueError("Choose a date and a lecture hour.") from None
    if not class_info or not subject or period not in range(1, 8):
        raise ValueError("Choose a class, one of your subjects and a lecture hour from 1 to 7.")
    return dict(
        class_id=class_info["classid"],
        subject_id=subject["subjectid"],
        date=day,
        session_num=period,
        classname=class_info["classname"],
        subjectname=subject["subjectname"],
    )


def write_register(lesson, students):
    entries = [(s["rollno"], request.form.get(f"status_{s['rollno']}")) for s in students]
    if not entries or any(status not in ("present", "absent") for _, status in entries):
        raise ValueError("Review every student before saving. The class roster may have changed.")
    with db() as conn:
        slot = (lesson["date"], lesson["session_num"])
        conn.execute(
            "INSERT INTO dateslot(date, sessionnum) VALUES (?, ?) ON CONFLICT DO NOTHING", slot
        )
        slot_id = conn.execute(
            "SELECT slotid FROM dateslot WHERE date=? AND sessionnum=?", slot
        ).fetchone()[0]
        key = (lesson["class_id"], slot_id, lesson["subject_id"])
        conn.execute(
            "INSERT INTO schedules(classid, slotid, subjectid) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
            key,
        )
        schedule_id = conn.execute(
            "SELECT scheduleid FROM schedules WHERE classid=? AND slotid=? AND subjectid=?", key
        ).fetchone()[0]
        conn.executemany(
            """INSERT INTO attendance(scheduleid, studentid, status) VALUES (?, ?, ?)
            ON CONFLICT(scheduleid, studentid) DO UPDATE SET status=excluded.status""",
            [(schedule_id, student, status) for student, status in entries],
        )


def save_lesson():
    try:
        lesson = lesson_details(request.form)
        write_register(lesson, roster(lesson["class_id"]))
    except ValueError as error:
        return back("manage_attendance", str(error), "error", class_id=request.form.get("class_id"))
    return back(
        "view_attendance_records",
        "Attendance saved.",
        class_id=lesson["class_id"],
        subject_id=lesson["subject_id"],
    )


@app.route("/teacher/attendance", methods=["GET", "POST"])
@login_required("teacher")
def manage_attendance():
    if request.method == "POST":
        return save_lesson()
    class_id = request.args.get("class_id", type=int)
    return render_template(
        "teacher/attendance.html",
        classes=classes(),
        subjects=subjects(),
        class_id=class_id,
        students=roster(class_id),
        today=date.today().isoformat(),
    )


@app.post("/teacher/attendance/facial")
@login_required("teacher")
def take_attendance_facial():
    try:
        lesson = lesson_details(request.form)
    except ValueError as error:
        return back("manage_attendance", str(error), "error", class_id=request.form.get("class_id"))
    students = roster(lesson["class_id"])
    try:
        active_model = vision.model_id()
    except vision.RecognitionError as error:
        return back("manage_attendance", str(error), "error", class_id=lesson["class_id"])
    if not any(s["model_id"] == active_model for s in students):
        return back(
            "manage_attendance",
            "No photos are enrolled with the current model for this class. You can take attendance manually.",
            "info",
            class_id=lesson["class_id"],
        )
    return render_template(
        "teacher/camera.html", lesson=lesson, students=students, active_model=active_model
    )


@app.post("/teacher/attendance/facial/frame")
@login_required("teacher")
def scan_frame():
    frame = request.files.get("frame")
    try:
        candidates = (
            db()
            .execute(
                """SELECT s.rollno, f.embedding FROM students s JOIN face_embeddings f
            USING(embedding_id) WHERE s.classid=? AND f.model_id=?""",
                (request.form.get("class_id"), vision.model_id()),
            )
            .fetchall()
        )
        return jsonify(matched=vision.recognize_frame(frame.read() if frame else b"", candidates))
    except (vision.RecognitionError, ImportError) as error:
        return jsonify(error=str(error)), 422


@app.route("/teacher/attendance/facial/confirm", methods=["GET", "POST"])
@login_required("teacher")
def confirm_facial_attendance():
    if request.method == "GET":
        return redirect(url_for("manage_attendance"))
    if request.form.get("save"):
        return save_lesson()
    try:
        lesson = lesson_details(request.form)
    except ValueError as error:
        return back("manage_attendance", str(error), "error")
    return render_template(
        "teacher/register.html",
        lesson=lesson,
        students=roster(lesson["class_id"]),
        matched=set(request.form.getlist("recognized", type=int)),
        review=True,
    )


@app.route("/teacher/attendance/view")
@login_required("teacher")
def view_attendance_records():
    query = """SELECT sc.scheduleid, d.date, d.sessionnum, c.classname, sub.subjectname, st.rollno,
        st.studentname, a.status FROM attendance a JOIN schedules sc USING(scheduleid)
        JOIN dateslot d USING(slotid) JOIN class c ON c.classid=sc.classid
        JOIN subject sub USING(subjectid) JOIN students st ON st.rollno=a.studentid WHERE sub.teacherid=?"""
    params = [session["user_id"]]
    for field, condition in (
        ("class_id", "sc.classid=?"),
        ("subject_id", "sub.subjectid=?"),
        ("date_from", "d.date>=?"),
        ("date_to", "d.date<=?"),
    ):
        if request.args.get(field):
            query += " AND " + condition
            params.append(request.args[field])
    grouped = {}
    for r in db().execute(
        query + " ORDER BY d.date DESC, d.sessionnum DESC, sc.scheduleid, st.rollno", params
    ):
        grouped.setdefault(r["scheduleid"], []).append(r)
    return render_template(
        "teacher/history.html", classes=classes(), subjects=subjects(), grouped=grouped
    )


@app.route("/teacher/attendance/edit/<int:schedule_id>", methods=["GET", "POST"])
@login_required("teacher")
def edit_attendance(schedule_id):
    lesson = (
        db()
        .execute(
            """SELECT sc.classid AS class_id, sc.subjectid AS subject_id, c.classname,
        s.subjectname, d.date, d.sessionnum AS session_num FROM schedules sc JOIN class c USING(classid)
        JOIN subject s USING(subjectid) JOIN dateslot d USING(slotid) WHERE scheduleid=? AND teacherid=?""",
            (schedule_id, session["user_id"]),
        )
        .fetchone()
    )
    if not lesson:
        abort(404)
    # Edit the original session roster, even after new students join the class.
    students = (
        db()
        .execute(
            """SELECT st.rollno, st.studentname, a.status FROM attendance a
        JOIN students st ON st.rollno=a.studentid WHERE scheduleid=? ORDER BY st.rollno""",
            (schedule_id,),
        )
        .fetchall()
    )
    if request.method == "POST":
        try:
            write_register(lesson, students)
            return back(
                "view_attendance_records", "Attendance updated.", class_id=lesson["class_id"]
            )
        except ValueError as error:
            flash(str(error), "error")
    return render_template(
        "teacher/register.html",
        lesson=lesson,
        students=students,
        review=False,
        matched={s["rollno"] for s in students if s["status"] == "present"},
    )


@app.route("/teacher/attendance/summary")
@login_required("teacher")
def attendance_summary():
    class_id, subject_id = request.args.get("class_id"), request.args.get("subject_id")
    rows = (
        db()
        .execute(
            """SELECT st.rollno, st.studentname, COUNT(r.status) AS total,
        COALESCE(SUM(r.status='present'),0) AS present FROM students st LEFT JOIN (
            SELECT a.studentid, a.status FROM attendance a JOIN schedules sc USING(scheduleid)
            JOIN subject sub USING(subjectid) WHERE sc.classid=? AND sc.subjectid=? AND sub.teacherid=?
        ) r ON r.studentid=st.rollno WHERE st.classid=? GROUP BY st.rollno ORDER BY st.rollno""",
            (class_id, subject_id, session["user_id"], class_id),
        )
        .fetchall()
        if class_id and subject_id
        else []
    )
    return render_template(
        "teacher/summary.html", classes=classes(), subjects=subjects(), rows=rows
    )


@app.route("/teacher/marks", methods=["GET", "POST"])
@login_required("teacher")
def manage_marks():
    f = request.form if request.method == "POST" else request.args
    filters = {k: f.get(k, type=int) for k in ("class_id", "subject_id", "exam_id")}
    class_id, subject_id, exam_id = (filters[k] for k in ("class_id", "subject_id", "exam_id"))
    offered = subjects()
    valid = (
        subject_id in {s["subjectid"] for s in offered}
        and exam_id in {e["examid"] for e in exams()}
        and class_id in {c["classid"] for c in classes()}
    )
    rows = (
        db()
        .execute(
            """SELECT st.rollno, st.studentname, m.mark FROM students st LEFT JOIN mark m
        ON m.studentid=st.rollno AND m.subjectid=? AND m.examid=? WHERE st.classid=? ORDER BY st.rollno""",
            (subject_id, exam_id, class_id),
        )
        .fetchall()
        if valid
        else []
    )
    if request.method == "POST":
        if not rows:
            return back(
                "manage_marks",
                "Choose a class with students, a subject and an exam.",
                "error",
                **filters,
            )
        try:
            with db() as conn:
                for student in rows:
                    key = (student["rollno"], subject_id, exam_id)
                    field = f"mark_{student['rollno']}"
                    if field not in f:
                        continue
                    value = f[field].strip()
                    if value == "":
                        conn.execute(
                            "DELETE FROM mark WHERE studentid=? AND subjectid=? AND examid=?", key
                        )
                        continue
                    if not value.isascii() or not value.isdigit() or int(value) > 100:
                        raise ValueError(
                            "Enter whole-number marks from 0 to 100, or leave an ungraded result blank."
                        )
                    conn.execute(
                        """INSERT INTO mark(studentid, subjectid, examid, mark) VALUES (?, ?, ?, ?)
                        ON CONFLICT(studentid,subjectid,examid) DO UPDATE SET mark=excluded.mark""",
                        (*key, int(value)),
                    )
            return back("manage_marks", "Marks saved.", **filters)
        except ValueError as error:
            flash(str(error), "error")
    return render_template(
        "teacher/marks.html",
        classes=classes(),
        subjects=offered,
        exams=exams(),
        students=rows,
        filters=filters,
        selected=valid,
    )


def add_named_record(table, column, field, title, teacher=None):
    name = request.form.get(field, "").strip()
    if not name:
        flash(f"Enter a {title.lower()} name.", "error")
        return
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        where = f"{column} = ? COLLATE NOCASE"
        params = [name]
        if teacher is not None:
            where += " AND teacherid=?"
            params.append(teacher)
        if conn.execute(f"SELECT 1 FROM {table} WHERE {where}", params).fetchone():
            flash(f"{title} already exists.", "info")
        else:
            columns = column if teacher is None else column + ", teacherid"
            placeholders = ", ".join("?" for _ in params)
            conn.execute(f"INSERT INTO {table}({columns}) VALUES ({placeholders})", params)
            flash(f"{title} added.", "success")


@app.route("/teacher/classes", methods=["GET", "POST"])
@login_required("teacher")
def manage_classes():
    if request.method == "POST":
        add_named_record("class", "classname", "class_name", "Class")
        return redirect(url_for("manage_classes"))
    rows = (
        db()
        .execute(
            """SELECT c.*, COUNT(s.rollno) AS students FROM class c LEFT JOIN students s
        USING(classid) GROUP BY c.classid ORDER BY c.classname"""
        )
        .fetchall()
    )
    return render_template(
        "teacher/catalog.html", title="Classes", item="Class", field="class_name", rows=rows
    )


@app.route("/teacher/exams", methods=["GET", "POST"])
@login_required("teacher")
def manage_exams():
    if request.method == "POST":
        add_named_record("exam", "examname", "exam_name", "Exam")
        return redirect(url_for("manage_exams"))
    return render_template(
        "teacher/catalog.html", title="Exams", item="Exam", field="exam_name", rows=exams()
    )


@app.route("/teacher/subjects", methods=["GET", "POST"])
@login_required("teacher")
def manage_subjects():
    if request.method == "POST":
        add_named_record("subject", "subjectname", "subject_name", "Subject", session["user_id"])
        return redirect(url_for("manage_subjects"))
    return render_template(
        "teacher/catalog.html",
        title="Subjects",
        item="Subject",
        field="subject_name",
        rows=subjects(),
    )


@app.route("/teacher/classes/<int:class_id>/students", methods=["GET", "POST"])
@login_required("teacher")
def manage_class_students(class_id):
    cls = db().execute("SELECT * FROM class WHERE classid=?", (class_id,)).fetchone()
    if not cls:
        abort(404)
    if request.method == "POST":
        roll = request.form.get("roll_no", type=int)
        name = request.form.get("student_name", "").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if (
            not roll
            or roll < 1
            or roll > 2**63 - 1
            or not name
            or not username
            or len(password) < 6
        ):
            flash(
                "Enter a positive roll number, name, username and a password of at least six characters.",
                "error",
            )
        else:
            try:
                with db() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    if conn.execute(
                        "SELECT 1 FROM students WHERE studusername=?", (username,)
                    ).fetchone():
                        raise ValueError("That student username is already in use.")
                    conn.execute(
                        """INSERT INTO students(rollno,studentname,studusername,studpass,classid)
                        VALUES (?,?,?,?,?)""",
                        (roll, name, username, generate_password_hash(password), class_id),
                    )
                return back("manage_class_students", "Student added.", class_id=class_id)
            except sqlite3.IntegrityError:
                flash("That roll number is already in use.", "error")
            except ValueError as error:
                flash(str(error), "error")
    return render_template("teacher/students.html", cls=cls, students=roster(class_id))


def current_student():
    return (
        db()
        .execute(
            """SELECT st.*, c.classname FROM students st LEFT JOIN class c USING(classid)
                           WHERE st.rollno=?""",
            (session["user_id"],),
        )
        .fetchone()
    )


@app.route("/student/dashboard")
@login_required("student")
def student_dashboard():
    student = current_student()
    totals = (
        db()
        .execute(
            """SELECT COUNT(*) AS total, COALESCE(SUM(status='present'),0) AS present
                             FROM attendance WHERE studentid=?""",
            (student["rollno"],),
        )
        .fetchone()
    )
    scores = (
        db()
        .execute(
            "SELECT COUNT(*) AS total, AVG(mark) AS average FROM mark WHERE studentid=?",
            (student["rollno"],),
        )
        .fetchone()
    )
    studied = (
        db()
        .execute(
            """SELECT subjectname FROM subject WHERE subjectid IN
        (SELECT subjectid FROM schedules WHERE classid=? UNION SELECT subjectid FROM mark WHERE studentid=?)
        ORDER BY subjectname""",
            (student["classid"], student["rollno"]),
        )
        .fetchall()
    )
    return render_template(
        "student/dashboard.html", student=student, totals=totals, scores=scores, studied=studied
    )


@app.route("/student/edit-profile", methods=["GET", "POST"])
@login_required("student")
def edit_student_profile():
    student = current_student()
    if request.method == "POST":
        name, username = (request.form.get(k, "").strip() for k in ("student_name", "username"))
        new = request.form.get("new_password", "")
        if not check_password_hash(student["studpass"], request.form.get("current_password", "")):
            flash("Your current password was incorrect.", "error")
        elif not name or not username:
            flash("Enter your name and username.", "error")
        elif new != request.form.get("confirm_password", "") or (new and len(new) < 6):
            flash("Use at least six characters for the new password and enter it twice.", "error")
        else:
            with db() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute(
                    "SELECT 1 FROM students WHERE studusername=? AND rollno!=?",
                    (username, student["rollno"]),
                ).fetchone():
                    flash("That username is already in use.", "error")
                else:
                    conn.execute(
                        "UPDATE students SET studentname=?,studusername=?,studpass=? WHERE rollno=?",
                        (
                            name,
                            username,
                            generate_password_hash(new) if new else student["studpass"],
                            student["rollno"],
                        ),
                    )
                    session["username"] = name
                    return back("student_dashboard", "Profile updated.")
    return render_template("student/profile.html", student=student)


@app.post("/student/upload-profile-image")
@login_required("student")
def upload_profile_image():
    file = request.files.get("profile_image")
    if not file or not file.filename:
        return back("edit_student_profile", "Choose a face photo first.", "error")
    try:
        model_id = vision.model_id()
        photo, embedding = vision.enroll(file.stream)
    except (vision.RecognitionError, ImportError) as error:
        return back("edit_student_profile", str(error), "error")

    folder = Path(app.config["UPLOAD_FOLDER"])
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"student_{session['user_id']}_{uuid4().hex}.jpg"
    try:
        photo.save(path, "JPEG")
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            student = current_student()
            emb_id = student["embedding_id"]
            if emb_id is None:
                emb_id = conn.execute(
                    "INSERT INTO face_embeddings(embedding,model_id) VALUES (?,?)",
                    (embedding, model_id),
                ).lastrowid
            else:
                conn.execute(
                    "UPDATE face_embeddings SET embedding=?,model_id=? WHERE embedding_id=?",
                    (embedding, model_id, emb_id),
                )
            conn.execute(
                "UPDATE students SET profile_image=?, embedding_id=? WHERE rollno=?",
                (path.name, emb_id, student["rollno"]),
            )
    except (OSError, sqlite3.Error):
        path.unlink(missing_ok=True)
        return back("edit_student_profile", "Your photo could not be saved. Try again.", "error")
    previous = student["profile_image"]
    if previous and Path(previous).name == previous:
        try:
            (folder / previous).unlink(missing_ok=True)
        except OSError:
            app.logger.warning("Could not remove the previous profile image.")
    return back(
        "edit_student_profile",
        "Photo enrolled. Your teacher can now include you in a camera register.",
    )


@app.get("/student/attendance")
@login_required("student")
def view_attendance():
    records = (
        db()
        .execute(
            """SELECT d.date, d.sessionnum, sub.subjectname, a.status
        FROM attendance a JOIN schedules sc USING(scheduleid) JOIN dateslot d USING(slotid)
        JOIN subject sub ON sub.subjectid=sc.subjectid WHERE a.studentid=?
        ORDER BY d.date DESC, d.sessionnum DESC""",
            (session["user_id"],),
        )
        .fetchall()
    )
    summary = (
        db()
        .execute(
            """SELECT sub.subjectname, COUNT(*) AS total, SUM(a.status='present') AS present
        FROM attendance a JOIN schedules sc USING(scheduleid) JOIN subject sub ON sub.subjectid=sc.subjectid
        WHERE a.studentid=? GROUP BY sub.subjectid ORDER BY sub.subjectname""",
            (session["user_id"],),
        )
        .fetchall()
    )
    return render_template("student/attendance.html", records=records, summary=summary)


@app.get("/student/marks")
@login_required("student")
def view_marks():
    marks = (
        db()
        .execute(
            """SELECT m.mark, s.subjectname, e.examname FROM mark m JOIN subject s USING(subjectid)
        JOIN exam e USING(examid) WHERE m.studentid=? ORDER BY e.examname, s.subjectname""",
            (session["user_id"],),
        )
        .fetchall()
    )
    return render_template("student/marks.html", marks=marks)


if __name__ == "__main__":
    initialize(app.config["DATABASE"])
    app.run()
