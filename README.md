# Alzheimer's Patient Database
**CS 348 – Fall 2026**

## Overview
A database-driven web application for managing and analyzing sample Alzheimer's disease patient records. The application uses Python, Flask, SQLite, HTML, CSS, and JavaScript.

## Features
- **Home:** View record counts, preview the 10 records with the highest PatientIDs in each table, and access the data dictionary.
- **Individual management:** Add, search, update, and delete patients and their associated records.
- **Group management:** Select patients by ID ranges or up to five attribute conditions using AND/OR logic. Preview matching records before performing batch updates or deletions.
- **Reports:** Generate read-only reports with customizable filters, selected columns, sorting, pagination, summary statistics, and charts comparing patient groups.
- **Data integrity:** Foreign key enforcement, parameterized SQL queries, input validation, CSRF protection, and transactional updates.

## Database Structure
| Table | Description |
| --- | --- |
| Patients | Patient ID, age, gender, ethnicity, and BMI |
| MedicalHistory | Diabetes, hypertension, and family history of Alzheimer's |
| Lifestyle | Smoking and physical activity |
| ClinicalAssessment | MMSE, functional assessment, ADL, symptoms, and diagnosis |

`PatientID` is the primary key in all four tables and a foreign key in each supporting table. Each patient can have zero or one record in each supporting table.

## Project Structure
```text
project/
├── app.py
├── create_db.py
├── import_data.py
├── alzheimers.db
├── alzheimers_disease_data.csv
├── README.md
├── static/
│   └── style.css
└── templates/
    ├── base.html
    ├── index.html
    ├── patients.html
    ├── group.html
    └── reports.html
```

## Installation and Usage
1. Install Python 3 and open a terminal in the project directory.
2. Create a virtual environment and install Flask (macOS/Linux):
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   python -m pip install Flask
   ```
   On Windows, activate the environment with `venv\Scripts\activate` instead (use `python` in place of `python3` if needed).
3. If `alzheimers.db` is not already provided, initialize and populate the database:
   ```bash
   python create_db.py
   python import_data.py
   ```
4. Start the application:
   ```bash
   python app.py
   ```
5. Open http://127.0.0.1:5000/ in a web browser. Press Ctrl+C in the terminal to stop the server.

## Data Source
[Kaggle – Alzheimer's Disease Dataset](https://www.kaggle.com/datasets/rabieelkharoua/alzheimers-disease-dataset)

## Limitations
The current application displays reports in the browser but does not implement report file downloads. It is intended for local educational use with sample data, not production clinical use. Back up the database before testing destructive operations.
