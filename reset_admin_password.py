import sqlite3
import sys

DB_FILE = "attendance.db"
ADMIN_USERNAME = "admin"

def reset_admin_password(new_password):
    """
    Directly updates the password for the default admin user in the database.
    """
    try:
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()

        # Check if the admin user exists
        cursor.execute("SELECT COUNT(*) FROM admins WHERE username = ?", (ADMIN_USERNAME,))
        if cursor.fetchone()[0] == 0:
            print(f"Error: Admin user '{ADMIN_USERNAME}' not found in the database.")
            print("You may need to run the main application first to initialize the database.")
            return

        # Update the password
        cursor.execute("UPDATE admins SET password = ? WHERE username = ?", (new_password, ADMIN_USERNAME))
        conn.commit()
        
        print(f"Success! The password for admin user '{ADMIN_USERNAME}' has been reset to:")
        print(f"New Password: {new_password}")

    except sqlite3.Error as e:
        print(f"Database error: {e}")
    finally:
        if conn:
            conn.close()

if __name__ == '__main__':
    # Check if a new password was provided as a command-line argument
    if len(sys.argv) != 2:
        print("Usage: python reset_admin_password.py <new_password>")
        print("Example: python reset_admin_password.py my_new_secret_password")
        sys.exit(1)

    new_password_from_arg = sys.argv[1]
    reset_admin_password(new_password_from_arg)

