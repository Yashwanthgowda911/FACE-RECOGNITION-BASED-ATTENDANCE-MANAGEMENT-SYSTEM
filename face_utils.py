import face_recognition
import numpy as np
import sqlite3
import io

DB_FILE = "attendance.db"

def get_known_encodings():
    """Loads all known face encodings from the database."""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("SELECT id, face_encoding FROM students")
    
    known_encodings = []
    known_ids = []
    
    for row in cursor.fetchall():
        student_id, encoding_blob = row
        encoding = np.frombuffer(encoding_blob, dtype=np.float64)
        known_encodings.append(encoding)
        known_ids.append(student_id)
        
    conn.close()
    return known_ids, known_encodings

def find_match(frame_encodings, known_ids, known_encodings):
    """Finds a match for a face encoding from a list of known encodings."""
    if not frame_encodings:
        return None, None

    # We only process the first face found in the frame
    frame_encoding = frame_encodings[0]

    if len(known_encodings) == 0:
        return None, None

    matches = face_recognition.compare_faces(known_encodings, frame_encoding, tolerance=0.5)
    face_distances = face_recognition.face_distance(known_encodings, frame_encoding)
    
    best_match_index = np.argmin(face_distances)
    
    if matches[best_match_index]:
        confidence = (1 - face_distances[best_match_index]) * 100
        return known_ids[best_match_index], confidence
        
    return None, None