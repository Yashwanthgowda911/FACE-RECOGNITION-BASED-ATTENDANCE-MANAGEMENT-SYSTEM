import sqlite3
import os

DB_FILE = "attendance.db"

def init_db():
    """
    Initializes and safely upgrades the database schema without data loss.
    This version uses separate flags for student and instructor notifications.
    """
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()

    # --- Create tables only if they do not exist ---
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS students (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        college_id TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        face_encoding BLOB NOT NULL,
        telegram_chat_id TEXT,
        registered_on TIMESTAMP
    )''')
    
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS classes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        day_of_week INTEGER NOT NULL,
        subject_name TEXT NOT NULL,
        instructor_name TEXT NOT NULL,
        instructor_telegram_id TEXT,
        start_time TEXT NOT NULL,
        end_time TEXT NOT NULL,
        student_notification_sent INTEGER DEFAULT 0,
        instructor_notification_sent INTEGER DEFAULT 0
    )''')

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS attendance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        class_id INTEGER NOT NULL,
        timestamp TIMESTAMP,
        status TEXT NOT NULL, 
        FOREIGN KEY (student_id) REFERENCES students(id),
        FOREIGN KEY (class_id) REFERENCES classes(id)
    )''')

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password TEXT NOT NULL
    )''')
    
    # --- Safely manage schema changes for the classes table ---
    cursor.execute("PRAGMA table_info(classes)")
    columns = [col[1] for col in cursor.fetchall()]

    if 'notified' in columns:
        print("Updating 'classes' table: Removing old 'notified' column.")
        # SQLite doesn't have a simple DROP COLUMN, so we rebuild the table.
        # This is safe because it's only done once if the old column exists.
        cursor.execute("ALTER TABLE classes RENAME TO classes_old;")
        cursor.execute('''
            CREATE TABLE classes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                day_of_week INTEGER NOT NULL,
                subject_name TEXT NOT NULL,
                instructor_name TEXT NOT NULL,
                instructor_telegram_id TEXT,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                student_notification_sent INTEGER DEFAULT 0,
                instructor_notification_sent INTEGER DEFAULT 0
            );
        ''')
        cursor.execute('''
            INSERT INTO classes (id, day_of_week, subject_name, instructor_name, instructor_telegram_id, start_time, end_time)
            SELECT id, day_of_week, subject_name, instructor_name, instructor_telegram_id, start_time, end_time FROM classes_old;
        ''')
        cursor.execute("DROP TABLE classes_old;")
        print("'classes' table has been successfully rebuilt with new notification columns.")
    
    if 'student_notification_sent' not in columns and 'notified' not in columns:
         print("Updating 'classes' table: adding 'student_notification_sent' column.")
         cursor.execute("ALTER TABLE classes ADD COLUMN student_notification_sent INTEGER DEFAULT 0")

    if 'instructor_notification_sent' not in columns and 'notified' not in columns:
         print("Updating 'classes' table: adding 'instructor_notification_sent' column.")
         cursor.execute("ALTER TABLE classes ADD COLUMN instructor_notification_sent INTEGER DEFAULT 0")
    
    if 'instructor_telegram_id' not in columns:
         print("Updating 'classes' table: adding 'instructor_telegram_id' column.")
         cursor.execute("ALTER TABLE classes ADD COLUMN instructor_telegram_id TEXT")

    # Add default admin if not present
    cursor.execute("SELECT COUNT(*) FROM admins WHERE username = 'admin'")
    if cursor.fetchone()[0] == 0:
        print("Adding default admin user.")
        cursor.execute("INSERT INTO admins (username, password) VALUES (?, ?)", ('admin', 'password'))

    conn.commit()
    conn.close()
    print("Database is up to date.")

if __name__ == '__main__':
    init_db()
