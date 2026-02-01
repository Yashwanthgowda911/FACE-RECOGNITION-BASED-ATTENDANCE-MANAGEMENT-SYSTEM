import flask
from flask import Flask, render_template, request, redirect, url_for, jsonify, session, Response
import sqlite3
import cv2
import numpy as np
import face_recognition
from PIL import Image
import io
import os
import base64
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from database import init_db
from face_utils import get_known_encodings, find_match
import openpyxl
from openpyxl.styles import Font
from fpdf import FPDF
import threading
import telegram.error
from telegram.ext import Application
import asyncio

# --- CONFIGURATION & SETUP ---
TELEGRAM_BOT_TOKEN = "8455173881:AAH059NZoBkmI4Fn7hHLGrZsuuqPqipGVD4" 

app = Flask(__name__)
app.secret_key = 'your_super_secret_key'
app.jinja_env.globals.update(enumerate=enumerate)
DB_FILE = "attendance.db"
KNOWN_FACES_DIR = "known_faces"

# --- UTILITY & DB CONNECTION ---
def get_db_connection():
    """Establishes a database connection with a timeout to prevent lock errors."""
    conn = sqlite3.connect(DB_FILE, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn

def convert_to_12hr(time_str):
    if not time_str: return ""
    try: return datetime.strptime(time_str, '%H:%M:%S').strftime('%I:%M %p')
    except ValueError:
        try: return datetime.strptime(time_str, '%H:%M').strftime('%I:%M %p')
        except (ValueError, TypeError): return time_str

# --- PUBLIC ROUTES ---
@app.route('/')
def index(): return render_template('index.html')

@app.route('/about')
def about(): return render_template('about.html')

@app.route('/attendance')
def attendance_page():
    now_ist = datetime.now(ZoneInfo("Asia/Kolkata"))
    conn = get_db_connection()
    cursor = conn.cursor()
    today_weekday = now_ist.weekday()
    current_time_str = now_ist.strftime('%H:%M')
    cursor.execute("SELECT * FROM classes WHERE day_of_week = ? AND start_time <= ? AND end_time >= ?", (today_weekday, current_time_str, current_time_str))
    current_class_row = cursor.fetchone()
    if current_class_row:
        current_class = dict(current_class_row)
        current_class.update({'start_time_12hr': convert_to_12hr(current_class['start_time']), 'end_time_12hr': convert_to_12hr(current_class['end_time'])})
        conn.close()
        return render_template('attendance_log.html', current_class=current_class)
    cursor.execute("SELECT * FROM classes WHERE day_of_week = ? AND start_time > ? ORDER BY start_time ASC LIMIT 1", (today_weekday, current_time_str))
    next_class_row = cursor.fetchone()
    conn.close()
    next_class = dict(next_class_row) if next_class_row else None
    if next_class:
        next_class.update({'start_time_12hr': convert_to_12hr(next_class['start_time']), 'end_time_12hr': convert_to_12hr(next_class['end_time'])})
    return render_template('attendance_log.html', next_class=next_class)

@app.route('/recognize_face', methods=['POST'])
def recognize_face():
    data = request.get_json()
    if 'image' not in data: return jsonify({'status': 'error', 'message': 'No image data found'})
    image_data = data['image'].split(',')[1]
    image = Image.open(io.BytesIO(base64.b64decode(image_data)))
    rgb_frame = np.array(image)
    face_locations = face_recognition.face_locations(rgb_frame)
    if not face_locations: return jsonify({'status': 'no_face_detected'})
    frame_encodings = face_recognition.face_encodings(rgb_frame, face_locations)
    known_ids, known_encodings = get_known_encodings()
    student_id, confidence = find_match(frame_encodings, known_ids, known_encodings)
    if student_id:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT name, college_id FROM students WHERE id = ?", (student_id,))
        student_info = cursor.fetchone()
        conn.close()
        return jsonify({
            'status': 'success', 
            'id': student_id, 
            'name': student_info['name'], 
            'college_id': student_info['college_id'],
            'confidence': f"{confidence:.2f}"
        })
    return jsonify({'status': 'unknown_face'})

@app.route('/mark_attendance', methods=['POST'])
def mark_attendance():
    data = request.get_json()
    student_id, class_id, status = data['id'], data['class_id'], data.get('status', 'LOGIN')
    ist_time = datetime.now(ZoneInfo("Asia/Kolkata"))
    conn = get_db_connection()
    cursor = conn.cursor()
    today_str = ist_time.strftime("%Y-%m-%d")
    cursor.execute("SELECT 1 FROM attendance WHERE student_id = ? AND class_id = ? AND date(timestamp) = ? AND status = 'LOGIN'", (student_id, class_id, today_str))
    already_logged_in = cursor.fetchone()
    if status == 'LOGIN' and already_logged_in:
        conn.close()
        return jsonify({'status': 'already_logged_in', 'message': 'You have already logged in for this class today.'})
    cursor.execute("INSERT INTO attendance (student_id, class_id, status, timestamp) VALUES (?, ?, ?, ?)", (student_id, class_id, status, ist_time))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': f'Attendance marked as {status}'})

# --- ADMIN ROUTES ---
@app.route('/admin', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username, password = request.form['username'], request.form['password']
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM admins WHERE username = ? AND password = ?", (username, password))
        admin = cursor.fetchone()
        conn.close()
        if admin:
            session['admin_logged_in'] = True
            return redirect(url_for('dashboard'))
        else:
            return render_template('admin_login.html', error='Invalid credentials')
    return render_template('admin_login.html')

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_logged_in', None)
    return redirect(url_for('admin_login'))

@app.route('/admin/dashboard')
def dashboard():
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    conn = get_db_connection()
    cursor = conn.cursor()
    today_str = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d")
    cursor.execute("SELECT COUNT(*) FROM students")
    total_students = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(DISTINCT student_id) FROM attendance WHERE date(timestamp) = ? AND status='LOGIN'", (today_str,))
    present_today = cursor.fetchone()[0]
    conn.close()
    stats = {'total_students': total_students, 'present_today': present_today}
    return render_template('dashboard.html', stats=stats)

@app.route('/admin/students')
def view_students():
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM students ORDER BY name")
    students = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return render_template('students.html', students=students)

@app.route('/admin/add_student', methods=['POST'])
def add_student():
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    name, college_id = request.form['name'], request.form['college_id']
    telegram_id = request.form.get('telegram_id')
    photo = request.files['photo']
    if not photo or photo.filename == '':
        return "Photo is required.", 400
    filename = f"{college_id}.jpg"
    filepath = os.path.join(KNOWN_FACES_DIR, filename)
    photo.save(filepath)
    try:
        image = face_recognition.load_image_file(filepath)
        encoding = face_recognition.face_encodings(image)[0]
    except IndexError:
        os.remove(filepath)
        return "Could not find a face in the uploaded image. Please try again.", 400
    conn = get_db_connection()
    cursor = conn.cursor()
    ist_time = datetime.now(ZoneInfo("Asia/Kolkata"))
    cursor.execute("INSERT INTO students (college_id, name, telegram_chat_id, face_encoding, registered_on) VALUES (?, ?, ?, ?, ?)", (college_id, name, telegram_id, encoding.tobytes(), ist_time))
    conn.commit()
    conn.close()
    return redirect(url_for('view_students'))

@app.route('/admin/edit_student', methods=['POST'])
def edit_student():
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    student_id, name, college_id = request.form['student_id'], request.form['name'], request.form['college_id']
    telegram_id = request.form.get('telegram_id')
    photo = request.files.get('photo')
    conn = get_db_connection()
    cursor = conn.cursor()
    if photo and photo.filename != '':
        filename = f"{college_id}.jpg"
        filepath = os.path.join(KNOWN_FACES_DIR, filename)
        photo.save(filepath)
        try:
            image = face_recognition.load_image_file(filepath)
            encoding = face_recognition.face_encodings(image)[0]
            cursor.execute("UPDATE students SET name = ?, college_id = ?, telegram_chat_id = ?, face_encoding = ? WHERE id = ?", (name, college_id, telegram_id, encoding.tobytes(), student_id))
        except IndexError:
            cursor.execute("UPDATE students SET name = ?, college_id = ?, telegram_chat_id = ? WHERE id = ?", (name, college_id, telegram_id, student_id))
    else:
        cursor.execute("UPDATE students SET name = ?, college_id = ?, telegram_chat_id = ? WHERE id = ?", (name, college_id, telegram_id, student_id))
    conn.commit()
    conn.close()
    return redirect(url_for('view_students'))

@app.route('/admin/delete_student/<int:student_id>')
def delete_student(student_id):
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT college_id FROM students WHERE id = ?", (student_id,))
    college_id_row = cursor.fetchone()
    if college_id_row:
        image_path = os.path.join(KNOWN_FACES_DIR, f"{college_id_row['college_id']}.jpg")
        if os.path.exists(image_path): os.remove(image_path)
    cursor.execute("DELETE FROM students WHERE id = ?", (student_id,))
    cursor.execute("DELETE FROM attendance WHERE student_id = ?", (student_id,))
    conn.commit()
    conn.close()
    return redirect(url_for('view_students'))

@app.route('/admin/classes')
def manage_classes():
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM classes ORDER BY day_of_week, start_time")
    timetable = {i: [] for i in range(7)}
    for row in cursor.fetchall():
        class_item = dict(row)
        class_item.update({'start_time_12hr': convert_to_12hr(class_item['start_time']), 'end_time_12hr': convert_to_12hr(class_item['end_time'])})
        timetable[class_item['day_of_week']].append(class_item)
    conn.close()
    days_of_week = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return render_template('classes.html', timetable=timetable, days_of_week=days_of_week)

@app.route('/admin/add_class', methods=['POST'])
def add_class():
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    day_of_week, subject_name, instructor_name = request.form['day_of_week'], request.form['subject_name'], request.form['instructor_name']
    instructor_telegram_id, start_time, end_time = request.form.get('instructor_telegram_id'), request.form['start_time'], request.form['end_time']
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO classes (day_of_week, subject_name, instructor_name, instructor_telegram_id, start_time, end_time) VALUES (?, ?, ?, ?, ?, ?)", (day_of_week, subject_name, instructor_name, instructor_telegram_id, start_time, end_time))
    conn.commit()
    conn.close()
    return redirect(url_for('manage_classes'))

@app.route('/admin/edit_class', methods=['POST'])
def edit_class():
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    class_id, day_of_week, subject_name, instructor_name = request.form['class_id'], request.form['day_of_week'], request.form['subject_name'], request.form['instructor_name']
    instructor_telegram_id, start_time, end_time = request.form.get('instructor_telegram_id'), request.form['start_time'], request.form['end_time']
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE classes SET day_of_week = ?, subject_name = ?, instructor_name = ?, instructor_telegram_id = ?, start_time = ?, end_time = ? WHERE id = ?", (day_of_week, subject_name, instructor_name, instructor_telegram_id, start_time, end_time, class_id))
    conn.commit()
    conn.close()
    return redirect(url_for('manage_classes'))

@app.route('/admin/delete_class/<int:class_id>')
def delete_class(class_id):
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM attendance WHERE class_id = ?", (class_id,))
    cursor.execute("DELETE FROM classes WHERE id = ?", (class_id,))
    conn.commit()
    conn.close()
    return redirect(url_for('manage_classes'))

@app.route('/admin/attendance_records')
def attendance_records():
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    conn = get_db_connection()
    cursor = conn.cursor()
    selected_date = request.args.get('date', datetime.now(ZoneInfo("Asia/Kolkata")).strftime('%Y-%m-%d'))
    query = "SELECT a.id, s.college_id, s.name, c.subject_name, c.instructor_name, a.timestamp, a.status FROM attendance a JOIN students s ON a.student_id = s.id JOIN classes c ON a.class_id = c.id WHERE date(a.timestamp) = ? ORDER BY a.timestamp DESC"
    cursor.execute(query, (selected_date,))
    records = [dict(r) for r in cursor.fetchall()]
    for r in records: r['timestamp_12hr'] = datetime.fromisoformat(r['timestamp']).strftime('%I:%M:%S %p')
    conn.close()
    return render_template('attendance_records.html', records=records, selected_date=selected_date)

@app.route('/admin/delete_record/<int:record_id>')
def delete_record(record_id):
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    record_date = request.args.get('date')
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM attendance WHERE id = ?", (record_id,))
    conn.commit()
    conn.close()
    return redirect(url_for('attendance_records', date=record_date))

@app.route('/admin/clear_records')
def clear_records():
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    record_date = request.args.get('date')
    if not record_date:
        return "Error: Date parameter is missing.", 400
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM attendance WHERE date(timestamp) = ?", (record_date,))
    conn.commit()
    conn.close()
    return redirect(url_for('attendance_records', date=record_date))

@app.route('/admin/export/<format>')
def export_records(format):
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    selected_date = request.args.get('date', datetime.now(ZoneInfo("Asia/Kolkata")).strftime('%Y-%m-%d'))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, college_id, name FROM students ORDER BY name")
    all_students = {row['id']: dict(row) for row in cursor.fetchall()}
    all_student_ids = set(all_students.keys())
    
    selected_day_of_week = datetime.strptime(selected_date, '%Y-%m-%d').weekday()
    cursor.execute("SELECT id, subject_name FROM classes WHERE day_of_week = ?", (selected_day_of_week,))
    classes_today = cursor.fetchall()

    absentee_records = []
    
    for cls in classes_today:
        cursor.execute("SELECT DISTINCT student_id FROM attendance WHERE class_id = ? AND date(timestamp) = ? AND status = 'LOGIN'", (cls['id'], selected_date))
        present_for_class = {row['student_id'] for row in cursor.fetchall()}
        absent_for_class = all_student_ids - present_for_class
        for student_id in absent_for_class:
            student_info = all_students[student_id]
            absentee_records.append({
                'college_id': student_info['college_id'],
                'name': student_info['name'],
                'subject_name': cls['subject_name']
            })

    present_records_query = "SELECT s.college_id, s.name, c.subject_name, c.instructor_name, a.timestamp, a.status FROM attendance a JOIN students s ON a.student_id = s.id JOIN classes c ON a.class_id = c.id WHERE date(a.timestamp) = ? ORDER BY s.name, a.timestamp ASC"
    cursor.execute(present_records_query, (selected_date,))
    present_records = cursor.fetchall()
    conn.close()
    
    if format == 'excel':
        wb = openpyxl.Workbook()
        ws_present = wb.active
        ws_present.title = "Present Students Log"
        headers_present = ["College ID", "Name", "Subject", "Instructor", "Time", "Status"]
        ws_present.append(headers_present)
        for cell in ws_present[1]: cell.font = Font(bold=True)
        for record in present_records:
            ts = datetime.fromisoformat(record['timestamp']).strftime('%I:%M:%S %p')
            ws_present.append([record['college_id'], record['name'], record['subject_name'], record['instructor_name'], ts, record['status']])
        ws_absent = wb.create_sheet("Absent Students")
        headers_absent = ["College ID", "Name", "Subject Missed"]
        ws_absent.append(headers_absent)
        for cell in ws_absent[1]: cell.font = Font(bold=True)
        for record in absentee_records: ws_absent.append([record['college_id'], record['name'], record['subject_name']])
        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return Response(buffer, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', headers={'Content-Disposition': f'attachment;filename=attendance_{selected_date}.xlsx'})
    
    elif format == 'pdf':
        class PDF(FPDF):
            def header(self):
                self.set_font('Arial', 'B', 16)
                self.cell(0, 15, 'Daily Attendance Summary Report', 0, 1, 'C')
                self.set_font('Arial', '', 10)
                self.cell(0, 10, f'Date: {selected_date}', 0, 1, 'C')
                self.ln(5)

            def footer(self):
                self.set_y(-15)
                self.set_font('Arial', 'I', 8)
                self.cell(0, 10, f'Page {self.page_no()}', 0, 0, 'C')

            def summary_box(self, total, present_unique, absent_unique, rate):
                self.set_font('Arial', 'B', 11)
                self.cell(0, 10, 'Overall Summary', 0, 1, 'L')
                self.set_font('Arial', '', 10)
                summary_text = (f"Total Registered Students: {total}\n"
                                f"Unique Students Present Today: {present_unique}\n"
                                f"Unique Students Absent at least once: {absent_unique}\n"
                                f"Daily Attendance Rate: {rate:.2f}%")
                self.multi_cell(0, 6, summary_text, 1, 'L')
                self.ln(10)

            def section_title(self, title):
                self.set_font('Arial', 'B', 12)
                self.cell(0, 10, title, 0, 1, 'L')
                self.ln(2)

            def attendance_table(self, header, data, col_widths):
                self.set_font('Arial', 'B', 10)
                self.set_fill_color(220, 220, 220)
                for i, h in enumerate(header): self.cell(col_widths[i], 7, h, 1, 0, 'C', 1)
                self.ln()
                self.set_font('Arial', '', 9)
                fill = False
                for i, row in enumerate(data):
                    self.set_fill_color(245, 245, 245) if fill else self.set_fill_color(255, 255, 255)
                    self.cell(col_widths[0], 6, str(i + 1), 1, 0, 'C', fill)
                    for j, item in enumerate(row):
                        self.cell(col_widths[j+1], 6, str(item), 1, 0, 'L', fill)
                    self.ln()
                    fill = not fill
        
        pdf = PDF('P', 'mm', 'A4')
        pdf.add_page()

        unique_present_ids = {r['college_id'] for r in present_records if r['status'] == 'LOGIN'}
        unique_absent_ids = {r['college_id'] for r in absentee_records}
        
        pdf.summary_box(len(all_students), len(unique_present_ids), len(unique_absent_ids), (len(unique_present_ids) / len(all_students) * 100) if all_students else 0)
        
        if absentee_records:
            pdf.section_title("Absentee Log (By Class)")
            absent_header = ['#', 'ID', 'Name', 'Subject Missed']
            absent_widths = [10, 35, 85, 60]
            absent_data = [[r['college_id'], r['name'], r['subject_name']] for r in absentee_records]
            pdf.attendance_table(absent_header, absent_data, absent_widths)
            pdf.ln(10)
        
        if present_records:
            pdf.section_title("Present Students Log")
            present_header = ['#', 'ID', 'Name', 'Subject', 'Time']
            present_widths = [10, 30, 60, 60, 30]
            present_data = [[r['college_id'], r['name'], r['subject_name'], datetime.fromisoformat(r['timestamp']).strftime('%I:%M %p')] for r in present_records if r['status'] == 'LOGIN']
            pdf.attendance_table(present_header, present_data, present_widths)

        buffer = pdf.output(dest='S').encode('latin-1')
        return Response(buffer, mimetype='application/pdf', headers={'Content-Disposition': f'attachment;filename=attendance_summary_{selected_date}.pdf'})
    
    return "Invalid format", 400

# --- AUTOMATED NOTIFICATION LOGIC ---
async def send_telegram_message(bot, chat_id, message):
    try:
        await bot.send_message(chat_id=chat_id, text=message, parse_mode='Markdown')
    except Exception as e:
        print(f"SCHEDULER: Failed to send message to {chat_id}: {e}")

def reset_all_notification_statuses():
    try:
        with get_db_connection() as conn:
            conn.execute("UPDATE classes SET student_notification_sent = 0, instructor_notification_sent = 0")
            conn.commit()
    except Exception as e:
        print(f"SCHEDULER: Error during daily reset: {e}")

async def handle_student_notifications_and_logout(bot):
    tasks = []
    class_ids_processed = []
    with get_db_connection() as conn:
        cursor = conn.cursor()
        now = datetime.now(ZoneInfo("Asia/Kolkata"))

        cursor.execute("""
            SELECT * FROM classes 
            WHERE day_of_week = ? 
            AND TIME(end_time) < TIME(?) 
            AND student_notification_sent = 0
        """, (now.weekday(), now.strftime('%H:%M:%S')))
        
        classes_to_process = cursor.fetchall()

        if not classes_to_process: return

        print(f"SCHEDULER: Found {len(classes_to_process)} class(es) for student notifications & auto-logout.")

        for cls in classes_to_process:
            class_ids_processed.append(cls['id'])
            cursor.execute("SELECT id, name, college_id, telegram_chat_id FROM students")
            all_students = {row['id']: dict(row) for row in cursor.fetchall()}
            
            today_str = now.strftime('%Y-%m-%d')
            cursor.execute("SELECT DISTINCT student_id FROM attendance WHERE class_id = ? AND date(timestamp) = ? AND status = 'LOGIN'", (cls['id'], today_str))
            present_ids = {row['student_id'] for row in cursor.fetchall()}
            absent_ids = set(all_students.keys()) - present_ids

            today_formatted_date = now.strftime('%B %d, %Y')
            
            for student_id in absent_ids:
                student = all_students[student_id]
                if student['telegram_chat_id']:
                    message = (
                        f"**Attendance Alert: {cls['subject_name']}**\n\n"
                        f"Hi {student['name']},\n\n"
                        f"Our automated system has marked you as absent for the class held today, {today_formatted_date}.\n\n"
                        f"**Class Details:**\n"
                        f"📚 Subject: {cls['subject_name']}\n"
                        f"👨‍🏫 Instructor: {cls['instructor_name']}\n\n"
                        f"If you believe this is a mistake, please contact your instructor."
                    )
                    tasks.append(send_telegram_message(bot, student['telegram_chat_id'], message))
            
            for student_id in present_ids:
                cursor.execute("INSERT INTO attendance (student_id, class_id, status, timestamp) VALUES (?, ?, 'LOGOUT', ?)", (student_id, cls['id'], now))
                print(f"SCHEDULER: Auto-logged out student {student_id} for class {cls['id']}.")

        if tasks:
            await asyncio.gather(*tasks)
            
        if class_ids_processed:
            placeholders = ','.join('?' for _ in class_ids_processed)
            cursor.execute(f"UPDATE classes SET student_notification_sent = 1 WHERE id IN ({placeholders})", class_ids_processed)
            conn.commit()
            print(f"SCHEDULER: Student notifications and auto-logouts processed for class IDs: {class_ids_processed}")

async def handle_instructor_notifications(bot):
    tasks = []
    class_ids_processed = []
    with get_db_connection() as conn:
        cursor = conn.cursor()
        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        cursor.execute("SELECT * FROM classes WHERE day_of_week = ? AND student_notification_sent = 1 AND instructor_notification_sent = 0", (now.weekday(),))
        classes_to_process = cursor.fetchall()
        
        if not classes_to_process: return
        print(f"SCHEDULER: Found {len(classes_to_process)} class(es) for instructor reports.")

        for cls in classes_to_process:
            if not cls['instructor_telegram_id']:
                class_ids_processed.append(cls['id'])
                continue

            class_ids_processed.append(cls['id'])
            cursor.execute("SELECT id, name, college_id FROM students")
            all_students = {row['id']: dict(row) for row in cursor.fetchall()}
            today_str = now.strftime('%Y-%m-%d')
            cursor.execute("SELECT DISTINCT student_id FROM attendance WHERE class_id = ? AND date(timestamp) = ? AND status = 'LOGIN'", (cls['id'], today_str))
            present_ids = {row['student_id'] for row in cursor.fetchall()}
            absent_ids = set(all_students.keys()) - present_ids
            
            today_formatted_date = now.strftime('%B %d, %Y')
            absentee_list_str = "\n".join([f"• {all_students[sid]['name']} ({all_students[sid]['college_id']})" for sid in sorted(list(absent_ids))]) if absent_ids else "None"
            
            message = (
                f"**Attendance Summary: {cls['subject_name']}**\n\n"
                f"The attendance period for your class on {today_formatted_date} has concluded. Here is the summary:\n\n"
                f"✅ Present: {len(present_ids)} / {len(all_students)}\n"
                f"❌ Absent: {len(absent_ids)} / {len(all_students)}\n\n"
                f"**Absentee List:**\n{absentee_list_str}"
            )
            tasks.append(send_telegram_message(bot, cls['instructor_telegram_id'], message))
        
        if tasks: await asyncio.gather(*tasks)
        if class_ids_processed:
            placeholders = ','.join('?' for _ in class_ids_processed)
            cursor.execute(f"UPDATE classes SET instructor_notification_sent = 1 WHERE id IN ({placeholders})", class_ids_processed)
            conn.commit()
            print(f"SCHEDULER: Instructor reports sent for class IDs: {class_ids_processed}")

async def async_scheduler():
    bot_instance = None
    reset_all_notification_statuses()
    last_reset_day = datetime.now(ZoneInfo("Asia/Kolkata")).day

    while True:
        if not bot_instance and TELEGRAM_BOT_TOKEN != "YOUR_TELEGRAM_BOT_TOKEN_HERE":
            print("SCHEDULER: Bot not initialized. Attempting to connect...")
            try:
                application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
                bot_instance = application.bot
                print("SCHEDULER: Telegram bot initialized successfully.")
            except Exception as e:
                print(f"SCHEDULER: Failed to initialize bot, will retry in 1 minute. Error: {e}")
                bot_instance = None

        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        if now.day != last_reset_day:
            reset_all_notification_statuses()
            last_reset_day = now.day

        if bot_instance:
            print(f"[{datetime.now()}] SCHEDULER: Running absentee check...")
            await handle_student_notifications_and_logout(bot_instance)
            await handle_instructor_notifications(bot_instance)
        else:
            print("SCHEDULER: Skipping notification check because bot is not connected.")
        
        await asyncio.sleep(60)

def scheduler_thread_target():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(async_scheduler())

# --- START THE APP ---
if __name__ == '__main__':
    init_db()
    if not os.path.exists(KNOWN_FACES_DIR):
        os.makedirs(KNOWN_FACES_DIR)
        
    scheduler_thread = threading.Thread(target=scheduler_thread_target, daemon=True)
    scheduler_thread.start()
    
    app.run(debug=True, port=5000, use_reloader=False)

