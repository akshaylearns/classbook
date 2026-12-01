CREATE TABLE IF NOT EXISTS class (
  classid INTEGER PRIMARY KEY AUTOINCREMENT,
  classname TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS teacher (
  teacherid INTEGER PRIMARY KEY AUTOINCREMENT,
  teachername TEXT NOT NULL,
  teachusername TEXT NOT NULL UNIQUE,
  teachpass TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subject (
  subjectid INTEGER PRIMARY KEY AUTOINCREMENT,
  subjectname TEXT NOT NULL,
  teacherid INTEGER,
  FOREIGN KEY (teacherid) REFERENCES teacher(teacherid)
);

CREATE TABLE IF NOT EXISTS exam(
  examid INTEGER PRIMARY KEY AUTOINCREMENT,
  examname TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dateslot(
  slotid INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  sessionnum INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS schedules(
  scheduleid INTEGER PRIMARY KEY AUTOINCREMENT,
  classid INTEGER,
  slotid INTEGER,
  subjectid INTEGER,
  FOREIGN KEY (classid) REFERENCES class(classid),
  FOREIGN KEY (slotid) REFERENCES dateslot(slotid),
  FOREIGN KEY (subjectid) REFERENCES subject(subjectid)
);

CREATE TABLE IF NOT EXISTS face_embeddings (
  embedding_id INTEGER PRIMARY KEY AUTOINCREMENT,
  embedding BLOB
);

CREATE TABLE IF NOT EXISTS students (
  rollno INTEGER PRIMARY KEY,
  studentname TEXT NOT NULL,
  studusername TEXT NOT NULL UNIQUE,
  studpass TEXT NOT NULL,
  classid INTEGER,
  profile_image TEXT,
  embedding_id INTEGER,
  FOREIGN KEY (classid) REFERENCES class(classid),
  FOREIGN KEY (embedding_id) REFERENCES face_embeddings(embedding_id)
);

CREATE TABLE IF NOT EXISTS attendance(
  attendanceid INTEGER PRIMARY KEY AUTOINCREMENT,
  scheduleid INTEGER,
  studentid INTEGER,
  status TEXT NOT NULL,
  FOREIGN KEY (scheduleid) REFERENCES schedules(scheduleid),
  FOREIGN KEY (studentid) REFERENCES students(rollno)
);

CREATE TABLE IF NOT EXISTS mark(
  markid INTEGER PRIMARY KEY AUTOINCREMENT,
  studentid INTEGER,
  subjectid INTEGER,
  examid INTEGER,
  mark INTEGER,
  FOREIGN KEY (studentid) REFERENCES students(rollno),
  FOREIGN KEY (subjectid) REFERENCES subject(subjectid),
  FOREIGN KEY (examid) REFERENCES exam(examid)
);

CREATE TABLE IF NOT EXISTS signup_keys(
  key_id INTEGER PRIMARY KEY AUTOINCREMENT,
  secret_key TEXT NOT NULL UNIQUE,
  is_active INTEGER DEFAULT 1
);
