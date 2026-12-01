# Classbook

**AI-based attendance and mark management for the classroom.** Classbook is a Flask application built as a B.Tech Computer Science mini project. A teacher opens a lesson register, takes the roll manually or with a camera, reviews the entries and saves them. Students sign in to see their own attendance and exam marks.

![Classbook homepage with an illustrated sample mathematics register](docs/classbook.jpg)

## Run locally

Use 64-bit Python 3.11 or 3.12. The pinned dependencies were tested with Python 3.12 on Windows. From the repository root, run the following in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On Linux or macOS, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`. Open [Classbook on localhost](http://127.0.0.1:5000). On first startup the app creates `instance/school.db` with fictional demo accounts, classes, subjects and exams. Running `python init_db.py` independently also initializes or upgrades the database and preserves existing records.

| Role | Username | Password |
| --- | --- | --- |
| Teacher | `johnsmith` | `password123` |
| Student, Class 10A | `alice` | `student123` |
| Student, Class 10A | `bob` | `student123` |

The demo teacher registration key is `SCHOOL2023`. Teachers can add students under **Classes**. The demo starts with empty registers, empty mark sheets and no face photos.

## Try a lesson

1. Sign in as the teacher. Open **Attendance**, choose **Class 10A** and select **Open class**. Choose **Mathematics**, a date and a lecture hour.
2. Mark Alice present and Bob absent. Select **Save manual register**. Open the lesson under **History** to make a correction. Re-saving the same class, subject, date and hour updates one register.
3. Open **Marks** and choose the same class, a subject and an exam. Enter a score out of 100 and save. A zero counts toward the average. A blank means ungraded, and clearing a saved score removes it.
4. Sign out, then sign in as `alice`. Open **Attendance** and **Marks** to see the records you just entered.

## Try camera attendance

1. Sign in as a student and open **Profile**. Enroll a clear photo containing one face. The first use of the default FaceNet model downloads its pretrained weights into the local Torch cache. Internet access is needed for that first download. The model then runs locally.
2. Sign in as the teacher, open the class and fill in the lesson details. Choose **Use camera**, then **Start camera**. Allow camera access in the browser. Use localhost or HTTPS.
3. As students face the camera, their names change to **Matched**. Matches accumulate while the camera runs. Choose **Review register**, correct any suggestions and save. Leaving the camera page before saving discards the draft.

OpenCV decodes each browser frame. MTCNN detects and crops faces. FaceNet (InceptionResnetV1) generates a 512-value embedding for each face. The app compares it to enrollments for the selected class and model using Euclidean distance, accepting a match below 1.0. This is the threshold inherited from the project. Lighting, pose and similar faces can affect suggestions. Camera frames are processed in memory. The enrolled profile photo and embedding stay in the local installation. The default weights are pretrained on VGGFace2. [Face recognition model and weights](https://github.com/timesler/facenet-pytorch)

## Optional fine-tuning

The original project also explored fine-tuning on classroom portraits. To reproduce that workflow with your own photos, put each person's images in a separate folder under `dataset/`. Use at least two people and at least two distinct, usable single-face images per person. Keep additional images aside to evaluate the result.

```powershell
.\.venv\Scripts\python.exe train_facenet.py dataset --epochs 5
$env:CLASSBOOK_WEIGHTS = (Resolve-Path instance/facenet_tuned.pth).Path
.\.venv\Scripts\python.exe app.py
```

The trainer aligns images with MTCNN and tunes FaceNet’s final projection with triplet loss. Each triplet contains two different photos of the same person and one photo of someone else. A compatible local InceptionResnetV1 state dictionary can also be supplied through `CLASSBOOK_WEIGHTS`. Restart after changing weights and re-enroll photos for that model. Embeddings are tagged by model so the app compares vectors produced by the same encoder.

## Project layout

| Path | Purpose |
| --- | --- |
| `app.py` | Teacher and student workflows, register review, accounts and results |
| `face_recognition.py` | Detection, enrollment, model loading and matching |
| `train_facenet.py` | Optional training on locally supplied labeled photos |
| `schema.sql`, `init_db.py` | SQLite schema, upgrades and repeatable demo setup |
| `templates/`, `static/` | Jinja pages, browser camera code, Bootstrap and custom styles |
| `tests/` | Regression checks for records, enrollment and camera review |

Set `CLASSBOOK_DATABASE` to use another SQLite file. To bring forward a register from the original school-management app, point it at a **copy** of that app’s `school.db` and run `python init_db.py`. Copy its existing profile photos to `static/uploads/`. The upgrade merges repeated lessons, keeping the latest entry for each student in that lesson. Set `CLASSBOOK_SECRET` to a stable local secret if sign-ins need to survive a server restart. The built-in Flask server and sample credentials are intended for a local demonstration.

Git ignores local databases, uploads, datasets, weight files, virtual environments and the working copy’s `_local_archive/`. Bootstrap’s license is included with its stylesheet.

## Checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The standard suite uses temporary databases. To include the real-model enrollment and frame test, set `CLASSBOOK_TEST_PHOTO` to the path of a single-face sample photo before running it. Node.js is optional for checking the browser-side camera logic with `node --test tests/camera.test.cjs`.

## Project team

Akshay Deepak Sudarshana, Amitha D M, Raj Krishna R and Saran Das H developed the original mini project at St. Thomas College of Engineering & Technology, Chengannur, under the guidance of Associate Professor Rejeenth V R. The project report was submitted in April 2025.
