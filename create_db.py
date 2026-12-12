 
import sqlite3
conn = sqlite3.connect("alzheimers.db")
conn.execute("PRAGMA journal_mode = WAL") # write-ahead logging (WAL)
conn.execute("PRAGMA foreign_keys = ON")

cursor = conn.cursor()

# Patients Table
cursor.execute("""
CREATE TABLE IF NOT EXISTS Patients (
    PatientID INTEGER PRIMARY KEY,
    Age INTEGER,
    Gender INTEGER,
    Ethnicity INTEGER,
    BMI REAL,
    Version INTEGER NOT NULL DEFAULT 1
)
""")

# Medical History Table
cursor.execute("""
CREATE TABLE IF NOT EXISTS MedicalHistory (
    PatientID INTEGER PRIMARY KEY,
    Diabetes INTEGER,
    Hypertension INTEGER,
    FamilyHistoryAlzheimers INTEGER,
    FOREIGN KEY (PatientID) REFERENCES Patients(PatientID)
)
""")

# Lifestyle Table
cursor.execute("""
CREATE TABLE IF NOT EXISTS Lifestyle (
    PatientID INTEGER PRIMARY KEY,
    Smoking INTEGER,
    PhysicalActivity REAL,
    FOREIGN KEY (PatientID) REFERENCES Patients(PatientID)
)
""")

# Clinical Assessment Table
cursor.execute("""
CREATE TABLE IF NOT EXISTS ClinicalAssessment (
    PatientID INTEGER PRIMARY KEY,
    MMSE REAL,
    FunctionalAssessment REAL,
    ADL REAL,
    MemoryComplaints INTEGER,
    Confusion INTEGER,
    Diagnosis INTEGER,
    FOREIGN KEY (PatientID) REFERENCES Patients(PatientID)
)
""")

# Secondary indexes
cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_patients_age
    ON Patients(Age)
""")

cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_patients_bmi
    ON Patients(BMI)
""")

cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_clinical_mmse
    ON ClinicalAssessment(MMSE)
""")

conn.commit()
conn.close()

print("Database and tables created.")
