import sqlite3

from app.auth.hashing import hash_password
from app.db import AUTH_DB_PATH

db = sqlite3.connect(AUTH_DB_PATH)
cursor = db.cursor()

# example users
initial_users = [
    ('admin', hash_password('admin'), 'admin'),
    ('user1', hash_password('user1'), 'employee')
]

cursor.executemany('''
    INSERT OR IGNORE INTO users (username, password_hash, role)
    VALUES (?, ?, ?)
''', initial_users)

cursor.execute('''
    Select * from users
    ''')
print(cursor.fetchall())

# Save changes and close
db.commit()
db.close()
