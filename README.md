# Alzheimer's Patient Database Management Application
**CS 348 – Fall 2026**

## Overview
A web application for managing and analyzing Alzheimer's disease patient records from a database. This application uses Python, Flask, SQLite, HTML, CSS, and JavaScript.

## Application Features
- **Home:** View record counts, preview the 10 records with the highest PatientIDs in each table, and access the data dictionary that explains the database structure and data attributes.
- **Individual Patient Management:** Search, add, update, and delete individual patients and their associated records.
- **Group Management:** Select patients by ID ranges or up to five attribute conditions using AND/OR logic. Then, preview matching records before performing batch updates or deletions.
- **Reports:** Generate a report with customizable filters, selected columns, sorting, summary statistics, and bar charts comparing patient groups.

## Database Structure
There are four tables in the database: Patients, MedicalHistory, Lifestyle, and ClinicalAssessment. 
| Table | Description |
| --- | --- |
| Patients | Patient ID, age, gender, ethnicity, and BMI |
| MedicalHistory | Diabetes, hypertension, and family history of Alzheimer's |
| Lifestyle | Smoking and physical activity |
| ClinicalAssessment | MMSE, functional assessment, ADL, symptoms, and diagnosis |

`PatientID` is the primary key and superkey in all four tables and a foreign key in each supporting table referencing `Patients.PatientID`. 
Each patient can have zero or one record in each supporting table.

## Installation and Usage
1. Install Python 3 and open a Terminal in the project directory.
2. Create a virtual environment and install Flask (macOS/Linux):
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   python3 -m pip install Flask
   ```
   
3. Initialize and populate the database:
   ```bash
   python3 create_db.py
   python3 import_data.py
   ```
4. Start the application:
   ```bash
   python3 app.py
   ```
5. Open the application in a web browser. Press Ctrl+C in the terminal to stop the server.

## Data Source
[Kaggle – Alzheimer's Disease Dataset](https://www.kaggle.com/datasets/rabieelkharoua/alzheimers-disease-dataset)

## SQL Injection Protection
- **Allowlisting**: There are predefined valid options for table names, column names, comparison operators, and sorting. This protects dynamically generated queries used in patient management (especially group management) and reports. 
- **Parameterized Queries**: All user-provided SQL values are passed separately using question mark placeholders in SQLite. This prevents user input from being wrongly interpreted as executable SQL commands. 
- **Input Validation**: User inputs are validated in the Python backend using data type checks, numerical range checks, predefined categorical values, and regular expressions. 

## Indexes
- **Primary Key**: `PatientID` is a primary key for all four tables. 
- **Secondary Indexes**: Three secondary indexes are created in `create_db.py`: 
   - `idx_patients_age` on `Patients(Age)`
   - `idx_patients_bmi` on `Patients(BMI)`
   - `idx_clinical_mmse` on `ClinicalAssessment(MMSE)`
These indexes support attribute filtering in group management and report sorting, particularly range queries involving Age, BMI, and MMSE, three crucial numerical attributes across the database. 
## Transactions and Concurrent Access to Data
Each patient has a Version attribute that increments whenever their record is updated. There are Version checks which prevent users from overwriting changes made by other users. Patient insertion, update, and deletion operations are performed within transactions; any changes across multiple tables are committed togehter or rolled back if an error occurs. 
The isolation level is serializable. `PRAGMA read_uncommitted = OFF` prevents transactions from reading uncommitted changes made by other transactions. 
I implemented a WAL (write-ahead logging) mode that allows read transactions and a write transaction to operate concurrently; this avoids conflicts between report generation and patient management. 
For reading transactions, `conn.execute("BEGIN")` is used during group previews and report generation so multiple queries can read from the same database snapshot.
For writing transactions, `conn.execute("BEGIN IMMEDIATE")` is used for individual and group management to have a writing transaction before modifying records. 
The function `group_signature()` collects selection conditions, patientIDs of all matching patients, and current version numbers of those patients. With this information, a Hash-based Message Authentication Code (HMAC) signature is generated. So before a batch update, the signature is recalculated and compared to the original signature; If they differ, the operation is rejected, and the user must preview the selection again. This prevents unintended batch modifications caused by concurrent changes to the selected records.

## AI Usage In The Application
- **Frontend Development**: ChatGPT assisted in improving the visual layout of the application through `style.css`, particularly for the styling of report visualization components and overall interface consistency. 
- **Backend Development**: ChatGPT assisted in brainstorming and planning appropriate security and concurrency control mechanisms, including allowlisting for SQL injection prevention, Write-Ahead Logging (WAL) for concurrent database access, and HMAC signature verification for detecting changes to patient selections before batch operations.

## Limitations
The current application is intended for local educational use with sample data, not production clinical use. 
