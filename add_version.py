import sqlite3

conn = sqlite3.connect("alzheimers.db")

columns = conn.execute(
    "PRAGMA table_info(Patients)"
).fetchall()

if "Version" not in [column[1] for column in columns]:
    conn.execute("""
        ALTER TABLE Patients
        ADD COLUMN Version INTEGER NOT NULL DEFAULT 1
    """)

conn.commit()
conn.close()

print("Version column added.")