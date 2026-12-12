import csv
import sqlite3

conn = sqlite3.connect("alzheimers.db")
conn.execute("PRAGMA foreign_keys = ON")

cursor = conn.cursor()

with open("alzheimers_disease_data.csv") as file:
    reader = csv.DictReader(file)

    for row in reader:
        patient_id = int(row["PatientID"])

        # Patients table
        cursor.execute("""
            INSERT OR IGNORE INTO Patients
            (PatientID, Age, Gender, Ethnicity, BMI)
            VALUES (?, ?, ?, ?, ?)
        """, (
            patient_id,
            int(row["Age"]),
            int(row["Gender"]),
            int(row["Ethnicity"]),
            float(row["BMI"])
        ))

        # MedicalHistory table
        cursor.execute("""
            INSERT OR IGNORE INTO MedicalHistory
            (PatientID, Diabetes, Hypertension,
             FamilyHistoryAlzheimers)
            VALUES (?, ?, ?, ?)
        """, (
            patient_id,
            int(row["Diabetes"]),
            int(row["Hypertension"]),
            int(row["FamilyHistoryAlzheimers"])
        ))

        # Lifestyle table
        cursor.execute("""
            INSERT OR IGNORE INTO Lifestyle
            (PatientID, Smoking, PhysicalActivity)
            VALUES (?, ?, ?)
        """, (
            patient_id,
            int(row["Smoking"]),
            float(row["PhysicalActivity"])
        ))

        # ClinicalAssessment table
        cursor.execute("""
            INSERT OR IGNORE INTO ClinicalAssessment
            (PatientID, MMSE, FunctionalAssessment,
             ADL, MemoryComplaints, Confusion, Diagnosis)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            patient_id,
            float(row["MMSE"]),
            float(row["FunctionalAssessment"]),
            float(row["ADL"]),
            int(row["MemoryComplaints"]),
            int(row["Confusion"]),
            int(row["Diagnosis"])
        ))

conn.commit()

print("CSV is imported.")

for table in ["Patients", "MedicalHistory",
              "Lifestyle", "ClinicalAssessment"]:
    cursor.execute(f"SELECT COUNT(*) FROM {table}")
    print(f"{table}: {cursor.fetchone()[0]} records")

conn.close()
