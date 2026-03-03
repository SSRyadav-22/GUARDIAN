import sqlite3
from werkzeug.security import generate_password_hash

def setup_database():
    # This creates a file named 'guardian.db' in your root folder
    conn = sqlite3.connect('guardian.db')
    cursor = conn.cursor()

    # Create the Users table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL
        )
    ''')

    # Define our default users and their roles
    default_users = [
        ('admin', generate_password_hash('admin123'), 'admin'),
        ('parent1', generate_password_hash('parent123'), 'parent'),
        ('corp1', generate_password_hash('corp123'), 'corporate')
    ]

    # Insert them into the database safely
    for user in default_users:
        try:
            cursor.execute("INSERT INTO users (username, password, role) VALUES (?, ?, ?)", user)
        except sqlite3.IntegrityError:
            pass # Skips if the user already exists

    conn.commit()
    conn.close()
    print("✅ Database 'guardian.db' created and populated successfully!")

if __name__ == '__main__':
    setup_database()