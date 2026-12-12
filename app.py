import hashlib
import hmac
import json
import math
import os
import re
import sqlite3

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "alzheimers.db")

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "cs348-local-demo-change-this-secret")

TABLES = (
    ("Patients", "Patients", "Patient demographics and body measurements"),
    ("MedicalHistory", "Medical History", "Pre-existing conditions and family history"),
    ("Lifestyle", "Lifestyle", "Smoking and physical activity"),
    ("ClinicalAssessment", "Clinical Assessment", "Scores, symptoms, and diagnosis"),
)

# All editable table/column names come from this fixed allowlist, never user input.
FIELD_GROUPS = (
    {
        "table": "Patients", "title": "Patient Information", "required": True,
        "description": "All five fields are required.",
        "fields": (
            {"name": "PatientID", "label": "Patient ID", "kind": "int", "min": 1, "max": 2147483647},
            {"name": "Age", "label": "Age", "kind": "int", "min": 0, "max": 120},
            {"name": "Gender", "label": "Gender", "kind": "choice", "choices": (("0", "Male (0)"), ("1", "Female (1)"))},
            {"name": "Ethnicity", "label": "Ethnicity", "kind": "choice", "choices": (("0", "Caucasian (0)"), ("1", "African American (1)"), ("2", "Asian (2)"), ("3", "Other (3)"))},
            {"name": "BMI", "label": "BMI", "kind": "float", "min": 0.01, "max": 150},
        ),
    },
    {
        "table": "MedicalHistory", "title": "Medical History", "required": False,
        "description": "Optional. Leave fields blank if unknown.",
        "fields": (
            {"name": "Diabetes", "label": "Diabetes", "kind": "choice", "choices": (("0", "No (0)"), ("1", "Yes (1)"))},
            {"name": "Hypertension", "label": "Hypertension", "kind": "choice", "choices": (("0", "No (0)"), ("1", "Yes (1)"))},
            {"name": "FamilyHistoryAlzheimers", "label": "Family history of Alzheimer's", "kind": "choice", "choices": (("0", "No (0)"), ("1", "Yes (1)"))},
        ),
    },
    {
        "table": "Lifestyle", "title": "Lifestyle", "required": False,
        "description": "Optional. Leave fields blank if unknown.",
        "fields": (
            {"name": "Smoking", "label": "Smoking", "kind": "choice", "choices": (("0", "No (0)"), ("1", "Yes (1)"))},
            {"name": "PhysicalActivity", "label": "Physical activity score", "kind": "float", "min": 0, "max": 10},
        ),
    },
    {
        "table": "ClinicalAssessment", "title": "Clinical Assessment", "required": False,
        "description": "Optional. Leave fields blank if unknown.",
        "fields": (
            {"name": "MMSE", "label": "MMSE score", "kind": "float", "min": 0, "max": 30},
            {"name": "FunctionalAssessment", "label": "Functional assessment score", "kind": "float", "min": 0, "max": 10},
            {"name": "ADL", "label": "Activities of daily living (ADL)", "kind": "float", "min": 0, "max": 10},
            {"name": "MemoryComplaints", "label": "Memory complaints", "kind": "choice", "choices": (("0", "No (0)"), ("1", "Yes (1)"))},
            {"name": "Confusion", "label": "Confusion", "kind": "choice", "choices": (("0", "No (0)"), ("1", "Yes (1)"))},
            {"name": "Diagnosis", "label": "Alzheimer's diagnosis", "kind": "choice", "choices": (("0", "No (0)"), ("1", "Yes (1)"))},
        ),
    },
)


# Group filters can access columns in all four tables. PatientID can be
# filtered, but is deliberately excluded from fields that can be batch edited.
GROUP_MAX_CONDITIONS = 5
GROUP_PREVIEW_LIMIT = 50
GROUP_MAX_ID_PARTS = 100

GROUP_FIELD_MAP = {
    field["name"]: {**field, "table": group["table"]}
    for group in FIELD_GROUPS for field in group["fields"]
}

GROUP_UPDATE_FIELDS = [
    (group["title"], [field for field in group["fields"] if field["name"] != "PatientID"])
    for group in FIELD_GROUPS
]

GROUP_ALIASES = {
    "Patients": "p",
    "MedicalHistory": "m",
    "Lifestyle": "l",
    "ClinicalAssessment": "c"
}

GROUP_FROM = """
    FROM Patients AS p
    LEFT JOIN MedicalHistory AS m ON p.PatientID = m.PatientID
    LEFT JOIN Lifestyle AS l ON p.PatientID = l.PatientID
    LEFT JOIN ClinicalAssessment AS c ON p.PatientID = c.PatientID
"""

GROUP_OPERATORS = {"=", "!=", "<", "<=", ">", ">=", "IS NULL", "IS NOT NULL"}


def group_state_from(source):
    """Read a selection form without ever accepting user-supplied SQL names."""
    return {
        "ids": source.get("ids", "").strip(),
        "combine": source.get("combine", "all"),
        "conditions": [
            {
                "field": source.get(f"field_{i}", ""),
                "operator": source.get(f"operator_{i}", "="),
                "value": source.get(f"value_{i}", "").strip()
            }
            for i in range(1, GROUP_MAX_CONDITIONS + 1)
        ],
    }


def parse_group_ids(raw):
    """Return parameterized SQL conditions for ID singles and ranges."""
    if not raw:
        return None, []

    if len(raw) > 2000:
        raise ValueError("The PatientID list is too long.")

    parts = raw.split(",")

    if len(parts) > GROUP_MAX_ID_PARTS:
        raise ValueError("Specify at most 100 comma-separated IDs or ranges.")

    clauses, params = [], []

    for part in parts:
        part = part.strip()
        match = re.fullmatch(r"([0-9]+)(?:\s*-\s*([0-9]+))?", part)

        if match is None:
            raise ValueError(
                "Invalid PatientID list. Example: 4751, 4753, 4760-4765"
            )

        first = parse_patient_id(match.group(1))
        last = parse_patient_id(match.group(2)) if match.group(2) else first

        if first is None or last is None or first > last:
            raise ValueError(
                "PatientIDs must be positive, within range, and ordered low-to-high."
            )

        if first == last:
            clauses.append("p.PatientID = ?")
            params.append(first)
        else:
            clauses.append("p.PatientID BETWEEN ? AND ?")
            params.extend((first, last))

    return "(" + " OR ".join(clauses) + ")", params


def parse_group_value(field, raw):
    """Validate a filter or batch update value against the field's type/range."""
    if not raw:
        raise ValueError("Enter a value for this field.")

    if field["kind"] == "choice":
        if raw not in {value for value, _ in field["choices"]}:
            raise ValueError(f"{field['label']}: choose a valid coded value.")
        return int(raw)

    if field["kind"] == "int":
        if not re.fullmatch(r"[0-9]+", raw):
            raise ValueError(f"{field['label']}: enter a whole number.")
        number = int(raw)
    else:
        try:
            number = float(raw)
        except ValueError:
            raise ValueError(
                f"{field['label']}: enter a valid number."
            ) from None

    if not math.isfinite(number) or not field["min"] <= number <= field["max"]:
        raise ValueError(
            f"{field['label']}: value must be between "
            f"{field['min']} and {field['max']}."
        )

    return number


def group_where(state):
    """Build a safe WHERE clause. ID list intersects with AND/OR filters."""
    if state["combine"] not in ("all", "any"):
        raise ValueError("Choose All conditions or Any condition.")

    id_clause, id_params = parse_group_ids(state["ids"])
    clauses, params = [], []

    for index, cond in enumerate(state["conditions"], 1):
        field_name = cond["field"]
        op = cond["operator"]
        raw = cond["value"]

        if not field_name and not raw and op == "=":
            continue

        if field_name not in GROUP_FIELD_MAP:
            raise ValueError(
                f"Condition {index}: select a valid attribute."
            )

        field = GROUP_FIELD_MAP[field_name]

        if op not in GROUP_OPERATORS:
            raise ValueError(
                f"Condition {index}: select a valid comparison."
            )

        column = f'{GROUP_ALIASES[field["table"]]}."{field_name}"'

        if op in ("IS NULL", "IS NOT NULL"):
            if field["table"] == "Patients":
                raise ValueError(
                    f"Condition {index}: null checks are only for optional tables."
                )

            if raw:
                raise ValueError(
                    f"Condition {index}: leave the value empty for {op}."
                )

            clauses.append(f"{column} {op}")
        else:
            if field["kind"] == "choice" and op not in ("=", "!="):
                raise ValueError(
                    f"Condition {index}: coded attributes allow = or != only."
                )

            value = parse_group_value(field, raw)
            clauses.append(f"{column} {op} ?")
            params.append(value)

    if not id_clause and not clauses:
        raise ValueError(
            "Enter PatientIDs and/or at least one attribute condition to preview."
        )

    where, arguments = [], []

    if id_clause:
        where.append(id_clause)
        arguments.extend(id_params)

    if clauses:
        connector = " AND " if state["combine"] == "all" else " OR "
        where.append("(" + connector.join(clauses) + ")")
        arguments.extend(params)

    return " WHERE " + " AND ".join(where), arguments


def group_selection(conn, state, page=1):
    where, params = group_where(state)

    ids = [
        row[0] for row in conn.execute(
            "SELECT p.PatientID " + GROUP_FROM + where + " ORDER BY p.PatientID",
            params
        ).fetchall()
    ]

    columns = [
        f'{GROUP_ALIASES[group["table"]]}."{f["name"]}" AS "{f["name"]}"'
        for group in FIELD_GROUPS
        for f in group["fields"]
    ]

    rows = conn.execute(
        "SELECT " + ", ".join(columns) + GROUP_FROM + where
        + " ORDER BY p.PatientID LIMIT ? OFFSET ?",
        [*params, GROUP_PREVIEW_LIMIT, (page - 1) * GROUP_PREVIEW_LIMIT]
    ).fetchall()

    return ids, rows


def group_signature(conn, state, ids):
    versions = []

    for patient_id in ids:
        row = conn.execute("""
            SELECT Version
            FROM Patients
            WHERE PatientID = ?
        """, (patient_id,)).fetchone()

        if row is None:
            raise ValueError("A selected patient no longer exists.")

        versions.append((patient_id, row["Version"]))

    payload = json.dumps(
        {
            "selection": state,
            "patient_versions": versions
        },
        sort_keys=True
    )

    return hmac.new(
        app.secret_key.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()

def group_page(state=None, preview=False, error=None, status=200, page=1):
    if state is None:
        state = group_state_from({})

    rows, ids, signature = [], [], ""
    pages = 1

    if preview:
        conn = get_db_connection()

        try:
            conn.execute("BEGIN")
            page = max(page, 1)
            ids, rows = group_selection(conn, state, page=page)

            pages = max(
                1,
                (len(ids) + GROUP_PREVIEW_LIMIT - 1) // GROUP_PREVIEW_LIMIT
            )

            if page > pages:
                page = pages
                ids, rows = group_selection(conn, state, page=page)

            signature = group_signature(conn, state, ids) if ids else ""
            conn.commit()

        except ValueError as exc:
            error = str(exc)
            status = 400
            conn.rollback()

        finally:
            conn.close()

    return render_template(
        "patients.html",
        active_page="patients",
        mode="group",
        fields=FIELD_GROUPS,
        group_state=state,
        group_update_fields=GROUP_UPDATE_FIELDS,
        group_error=error,
        group_previewed=preview and not error,
        group_rows=rows,
        group_total=len(ids),
        group_signature=signature,
        group_preview_limit=GROUP_PREVIEW_LIMIT,
        group_current_page=page,
        group_pages=pages,
        group_column_names=[f["name"] for f in all_fields()],
    ), status


def verify_group_preview(conn, state):
    """Never operate on an unreviewed or stale selection."""
    ids, _ = group_selection(conn, state)

    supplied = request.form.get("selection_signature", "")

    if (
        not ids
        or not supplied
        or not hmac.compare_digest(
            supplied,
            group_signature(conn, state, ids)
        )
    ):
        raise ValueError(
            "The selected patients changed or were not previewed. "
            "Preview again before saving."
        )

    return ids


def group_action_error(state, message, status=400):
    return group_page(
        state,
        preview=True,
        error=message,
        status=status
    )


def get_db_connection():
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA read_uncommitted = OFF") # disallows reading uncommitted changes
    return conn


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = os.urandom(32).hex()
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


def verify_csrf():
    supplied = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")

    if not expected or not hmac.compare_digest(supplied, expected):
        abort(
            400,
            description="Invalid form token. Reload the page and try again."
        )


def all_fields():
    return (
        field
        for group in FIELD_GROUPS
        for field in group["fields"]
    )


def blank_values():
    return {
        field["name"]: ""
        for field in all_fields()
    }


def as_form_values(row):
    """Convert a single joined row (or None) to HTML form-friendly strings."""
    if row is None:
        return blank_values()

    values = {
        field["name"]: (
            ""
            if row[field["name"]] is None
            else str(row[field["name"]])
        )
        for field in all_fields()
    }
    values["Version"] = str(row["Version"])
    return values


def parse_patient_id(raw):
    raw = raw.strip()

    if not re.fullmatch(r"[0-9]+", raw):
        return None

    num = int(raw)
    return num if 1 <= num <= 2147483647 else None


def validate_patient_form(data, is_new):
    """Returns parsed values + per-field errors. Never trust browser validation."""
    values, errors = {}, {}

    for group in FIELD_GROUPS:
        for field in group["fields"]:
            name, kind = field["name"], field["kind"]

            if not is_new and name == "PatientID":
                continue  # Primary keys are immutable on the edit form.

            raw = data.get(name, "").strip()

            if not raw:
                if group["required"]:
                    errors[name] = "This field is required."
                else:
                    values[name] = None
                continue

            if kind == "choice":
                choices = {
                    value for value, _ in field["choices"]
                }

                if raw not in choices:
                    errors[name] = "Select a valid option from the list."
                else:
                    values[name] = int(raw)

            elif kind == "int":
                if not re.fullmatch(r"[0-9]+", raw):
                    errors[name] = "Enter a whole number."
                    continue

                number = int(raw)

                if not field["min"] <= number <= field["max"]:
                    errors[name] = (
                        f"Enter a value between "
                        f"{field['min']} and {field['max']}."
                    )
                else:
                    values[name] = number

            else:
                try:
                    number = float(raw)
                except ValueError:
                    errors[name] = "Enter a valid number."
                    continue

                if (
                    not math.isfinite(number)
                    or not field["min"] <= number <= field["max"]
                ):
                    errors[name] = (
                        f"Enter a number between "
                        f"{field['min']} and {field['max']}."
                    )
                else:
                    values[name] = number

    return values, errors


def fetch_patient(conn, patient_id):
    return conn.execute("""
        SELECT p.PatientID, p.Age, p.Gender, p.Ethnicity, p.BMI, p.Version,
               m.Diabetes, m.Hypertension, m.FamilyHistoryAlzheimers,
               l.Smoking, l.PhysicalActivity,
               c.MMSE, c.FunctionalAssessment, c.ADL,
               c.MemoryComplaints, c.Confusion, c.Diagnosis
        FROM Patients AS p
        LEFT JOIN MedicalHistory AS m USING (PatientID)
        LEFT JOIN Lifestyle AS l USING (PatientID)
        LEFT JOIN ClinicalAssessment AS c USING (PatientID)
        WHERE p.PatientID = ?
    """, (patient_id,)).fetchone()


def save_supporting_tables(conn, patient_id, values):
    """Insert/update optional records; don't create completely empty new rows."""
    for group in FIELD_GROUPS[1:]:
        table = group["table"]  # Fixed trusted allowlist.
        names = [field["name"] for field in group["fields"]]
        supplied = [values[name] for name in names]

        exists = conn.execute(
            f'SELECT 1 FROM "{table}" WHERE PatientID = ?',
            (patient_id,)
        ).fetchone()

        if exists:
            updates = ", ".join(
                f'"{name}" = ?' for name in names
            )

            conn.execute(
                f'UPDATE "{table}" SET {updates} WHERE PatientID = ?',
                (*supplied, patient_id)
            )

        elif any(value is not None for value in supplied):
            columns = ", ".join(
                ['"PatientID"'] + [f'"{name}"' for name in names]
            )

            placeholders = ", ".join(
                "?" for _ in range(len(names) + 1)
            )

            conn.execute(
                f'INSERT INTO "{table}" ({columns}) VALUES ({placeholders})',
                (patient_id, *supplied)
            )


def patient_page(*, action="add", values=None, errors=None,
                 search_error=None, found=False, status=200):

    if action not in ("add", "edit"):
        action = "add"

    if values is None:
        values = blank_values()

        if action == "add":
            conn = get_db_connection()

            try:
                largest_id = conn.execute(
                    "SELECT MAX(PatientID) FROM Patients"
                ).fetchone()[0]

                values["PatientID"] = str((largest_id or 0) + 1)

            finally:
                conn.close()

    return render_template(
        "patients.html",
        active_page="patients",
        mode="individual",
        action=action,
        fields=FIELD_GROUPS,
        values=values,
        errors=errors or {},
        search_error=search_error,
        found=found,
    ), status


@app.get("/")
def home():
    selected_table = request.args.get("table", "Patients")
    table_names = {name for name, _, _ in TABLES}

    if selected_table not in table_names:
        selected_table = "Patients"

    conn = get_db_connection()
    try:
        conn.execute("BEGIN")
        overview = [
            {
                "name": name,
                "title": title,
                "description": description,
                "count": conn.execute(
                    f'SELECT COUNT(*) FROM "{name}"'
                ).fetchone()[0]
            }
            for name, title, description in TABLES
        ]

        columns = [
            row[1]
            for row in conn.execute(
                f'PRAGMA table_info("{selected_table}")'
            )
        ][:10]

        records = conn.execute(
            f'SELECT * FROM "{selected_table}" '
            'ORDER BY PatientID DESC LIMIT 10'
        ).fetchall()

        selected_title = next(
            title for name, title, _ in TABLES
            if name == selected_table
        )

        selected_count = next(
            row["count"] for row in overview
            if row["name"] == selected_table
        )
        conn.commit()
    except sqlite3.DatabaseError:
        conn.rollback()
        raise

    finally:
        conn.close()

    return render_template(
        "index.html",
        active_page="home",
        overview=overview,
        selected_table=selected_table,
        selected_title=selected_title,
        selected_count=selected_count,
        columns=columns,
        records=records,
    )


@app.get("/patients")
def manage_patients():
    mode = request.args.get("mode", "individual")

    if mode not in ("individual", "group", "csv"):
        mode = "individual"

    if mode == "group":
        raw_page = request.args.get("page", "1")
        page = min(int(raw_page), 100000) if raw_page.isdecimal() else 1

        return group_page(
            group_state_from(request.args),
            preview=request.args.get("preview") == "1",
            page=page
        )

    if mode == "csv":
        return render_template(
            "patients.html",
            active_page="patients",
            mode=mode
        )

    action = request.args.get("action", "add")

    if action != "edit":
        return patient_page()

    search = request.args.get("patient_id", "").strip()

    if not search:
        return patient_page(action="edit")

    patient_id = parse_patient_id(search)

    if patient_id is None:
        return patient_page(
            action="edit",
            search_error="Enter a valid positive numeric PatientID."
        )

    conn = get_db_connection()

    try:
        patient = fetch_patient(conn, patient_id)
    finally:
        conn.close()

    if patient is None:
        return patient_page(
            action="edit",
            search_error=f"Patient #{patient_id} was not found."
        )

    return patient_page(
        action="edit",
        values=as_form_values(patient),
        found=True
    )


@app.post("/patients/add")
def add_patient():
    verify_csrf()
    values, errors = validate_patient_form(
        request.form,
        is_new=True
    )

    form_values = {
        name: request.form.get(name, "")
        for name in blank_values()
    }

    if errors:
        return patient_page(
            action="add",
            values=form_values,
            errors=errors,
            status=400
        )

    patient_id = values["PatientID"]
    conn = get_db_connection()

    try:
        if fetch_patient(conn, patient_id) is not None:
            return patient_page(
                action="add",
                values=form_values,
                errors={
                    "PatientID": (
                        f"PatientID {patient_id} already exists. "
                        "Choose a unique ID."
                    )
                },
                status=409,
            )

        with conn:
            conn.execute(
                "INSERT INTO Patients "
                "(PatientID, Age, Gender, Ethnicity, BMI) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    patient_id,
                    values["Age"],
                    values["Gender"],
                    values["Ethnicity"],
                    values["BMI"]
                ),
            )

            save_supporting_tables(conn, patient_id, values)

    except sqlite3.IntegrityError:
        return patient_page(
            action="add",
            values=form_values,
            errors={
                "PatientID": (
                    "This PatientID already exists or "
                    "conflicts with another record."
                )
            },
            status=409,
        )

    except sqlite3.DatabaseError:
        app.logger.exception("Unable to add patient")

        flash(
            "Database error: the patient could not be added. "
            "No changes were saved.",
            "error"
        )

        return patient_page(
            action="add",
            values=form_values,
            status=500
        )

    finally:
        conn.close()

    flash(
        f"Patient #{patient_id} added successfully. "
        "Changes are saved in all applicable tables.",
        "success"
    )

    return redirect(
        url_for(
            "manage_patients",
            mode="individual",
            action="edit",
            patient_id=patient_id
        )
    )


@app.post("/patients/<int:patient_id>/edit")
def edit_patient(patient_id):
    verify_csrf()
    values, errors = validate_patient_form(
        request.form,
        is_new=False
    )

    form_values = {
        name: request.form.get(name, "")
        for name in blank_values()
    }

    form_values["PatientID"] = str(patient_id)
    form_values["Version"] = request.form.get("Version", "")

    version = request.form.get("Version", type=int)

    if version is None or version < 1:
        abort(400, description="Invalid record version.")

    if errors:
        return patient_page(
            action="edit",
            values=form_values,
            errors=errors,
            found=True,
            status=400
        )

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")
        # update only if version matches
        cursor = conn.execute(
            "UPDATE Patients SET "
            "Age = ?, Gender = ?, Ethnicity = ?, BMI = ?, "
            "Version = Version + 1 "
            "WHERE PatientID = ? AND Version = ?",
            (
                values["Age"],
                values["Gender"],
                values["Ethnicity"],
                values["BMI"],
                patient_id,
                version
            ),
        )

        if cursor.rowcount == 0:
            conn.rollback()

            flash(
                "This patient record has been modified or deleted by another user. "
                "Please review the latest information.",
                "error"
            )

            return redirect(
                url_for(
                    "manage_patients",
                    mode="individual",
                    action="edit",
                    patient_id=patient_id
                )
            )

        save_supporting_tables(conn, patient_id, values)

        conn.commit()

    except sqlite3.DatabaseError:
        conn.rollback()
        app.logger.exception("Unable to update patient")

        flash(
            "Database error: the update failed. "
            "No changes were saved.",
            "error"
        )

        return patient_page(
            action="edit",
            values=form_values,
            found=True,
            status=500
        )

    finally:
        conn.close()

    flash(
        f"Patient #{patient_id} updated successfully.",
        "success"
    )

    return redirect(
        url_for(
            "manage_patients",
            mode="individual",
            action="edit",
            patient_id=patient_id
        )
    )

@app.post("/patients/<int:patient_id>/delete")
def delete_patient(patient_id):
    verify_csrf()

    version = request.form.get("Version", type=int)

    if version is None or version < 1:
        abort(400, description="Invalid record version.")

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        patient = conn.execute("""
            SELECT Version
            FROM Patients
            WHERE PatientID = ?
        """, (patient_id,)).fetchone()

        if patient is None or patient["Version"] != version:
            conn.rollback()

            flash(
                "This record has been modified or deleted "
                "by another user. Please reload it.",
                "error"
            )

            return redirect(url_for(
                "manage_patients",
                mode="individual",
                action="edit",
                patient_id=patient_id
            ))

        for table in (
            "MedicalHistory",
            "Lifestyle",
            "ClinicalAssessment"
        ):
            conn.execute(
                f'DELETE FROM "{table}" WHERE PatientID = ?',
                (patient_id,)
            )

        conn.execute("""
            DELETE FROM Patients
            WHERE PatientID = ?
        """, (patient_id,))

        conn.commit()

    except sqlite3.DatabaseError:
        conn.rollback()

        app.logger.exception("Unable to delete patient")

        flash(
            "Database error: the patient could not be deleted. "
            "No changes were saved.",
            "error"
        )

        return redirect(url_for(
            "manage_patients",
            mode="individual",
            action="edit",
            patient_id=patient_id
        ))

    finally:
        conn.close()

    flash(
        f"Patient #{patient_id} and all associated "
        "records were deleted.",
        "success"
    )

    return redirect(url_for(
        "manage_patients",
        mode="individual",
        action="edit"
    ))

@app.post("/patients/group/update")
def group_update():
    verify_csrf()
    state = group_state_from(request.form)
    name = request.form.get("update_field", "")

    if name == "PatientID" or name not in GROUP_FIELD_MAP:
        return group_action_error(
            state,
            "Select an editable attribute (not PatientID)."
        )

    field = GROUP_FIELD_MAP[name]
    mode = request.form.get("value_mode", "value")

    if mode == "null":
        if field["table"] == "Patients":
            return group_action_error(
                state,
                "Required patient attributes cannot be set to unknown."
            )

        new_value = None

    elif mode == "value":
        try:
            new_value = parse_group_value(
                field,
                request.form.get("new_value", "").strip()
            )

        except ValueError as exc:
            return group_action_error(state, str(exc))

    else:
        return group_action_error(
            state,
            "Choose a valid update mode."
        )

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")
        selected = verify_group_preview(conn, state)
        table = field["table"] 

        if table == "Patients":
            conn.executemany(
                f'UPDATE "Patients" SET "{name}" = ? '
                'WHERE PatientID = ?',
                [
                    (new_value, patient_id)
                    for patient_id in selected
                ],
            )

        else:
            # Supporting-table records may not exist for every patient.
            if new_value is None:
                conn.executemany(
                    f'UPDATE "{table}" SET "{name}" = NULL '
                    'WHERE PatientID = ?',
                    [(patient_id,) for patient_id in selected],
                )

            else:
                conn.executemany(
                    f'INSERT INTO "{table}" '
                    f'(PatientID, "{name}") VALUES (?, ?) '
                    f'ON CONFLICT(PatientID) '
                    f'DO UPDATE SET "{name}" = excluded."{name}"',
                    [
                        (patient_id, new_value)
                        for patient_id in selected
                    ],
                )
        # Increment the version of every selected patient
        conn.executemany(
            """
            UPDATE Patients
            SET Version = Version + 1
            WHERE PatientID = ?
            """,
            [(patient_id,) for patient_id in selected]
        )

        conn.commit()

    except ValueError as exc:
        conn.rollback()
        return group_action_error(
            state,
            str(exc),
            status=409
        )

    except sqlite3.DatabaseError:
        conn.rollback()
        app.logger.exception("Group update failed")

        return group_action_error(
            state,
            "Database error: no records were changed.",
            status=500
        )

    finally:
        conn.close()

    flash(
        f"Updated {name} for {len(selected)} patients.",
        "success"
    )

    return redirect(
        url_for("manage_patients", mode="group")
    )


@app.post("/patients/group/delete")
def group_delete():
    verify_csrf()
    state = group_state_from(request.form)
    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")
        selected = verify_group_preview(conn, state)

        # Delete children before parents.
        for table in (
            "MedicalHistory",
            "Lifestyle",
            "ClinicalAssessment"
        ):
            conn.executemany(
                f'DELETE FROM "{table}" WHERE PatientID = ?',
                [(patient_id,) for patient_id in selected]
            )

        conn.executemany(
            "DELETE FROM Patients WHERE PatientID = ?",
            [(patient_id,) for patient_id in selected]
        )

        conn.commit()

    except ValueError as exc:
        conn.rollback()

        return group_action_error(
            state,
            str(exc),
            status=409
        )

    except sqlite3.DatabaseError:
        conn.rollback()
        app.logger.exception("Group delete failed")

        return group_action_error(
            state,
            "Database error: no records were deleted.",
            status=500
        )

    finally:
        conn.close()

    flash(
        f"Deleted {len(selected)} patients and their "
        "related records from all four tables.",
        "success"
    )

    return redirect(
        url_for("manage_patients", mode="group")
    )


# Reports reuse the same validated conditions and four-table joins as Group Editing. 
REPORT_PAGE_SIZE = 25
REPORT_PAGE_SIZES = (10, 25, 50, 100)
REPORT_COLUMN_LIMITS = (3, 5, 8, 12, 16)
REPORT_DEFAULT_COLUMNS = ("PatientID", "Age", "Gender", "Diabetes", "MMSE", "Diagnosis")
REPORT_GROUPS = {
    "age": ("Age group", "CASE WHEN p.Age < 60 THEN 'Under 60' WHEN p.Age < 70 THEN '60–69' WHEN p.Age < 80 THEN '70–79' ELSE '80+' END"),
    "gender": ("Gender", "CASE p.Gender WHEN 0 THEN 'Male' WHEN 1 THEN 'Female' ELSE 'Unknown' END"),
    "diabetes": ("Diabetes", "CASE m.Diabetes WHEN 0 THEN 'No' WHEN 1 THEN 'Yes' ELSE 'Unknown' END"),
    "smoking": ("Smoking", "CASE l.Smoking WHEN 0 THEN 'No' WHEN 1 THEN 'Yes' ELSE 'Unknown' END"),
    "family": ("Family history", "CASE m.FamilyHistoryAlzheimers WHEN 0 THEN 'No' WHEN 1 THEN 'Yes' ELSE 'Unknown' END"),
}
REPORT_METRICS = {
    "diagnosis": ("Diagnosis rate", "100.0 * SUM(CASE WHEN c.Diagnosis = 1 THEN 1 ELSE 0 END) / NULLIF(COUNT(c.Diagnosis), 0)", "%"),
    "count": ("Patients", "COUNT(*)", ""),
    "mmse": ("Average MMSE", "AVG(c.MMSE)", ""),
    "bmi": ("Average BMI", "AVG(p.BMI)", ""),
}


def report_settings(source):
    requested = source.getlist("columns")
    columns = [name for name in requested if name in GROUP_FIELD_MAP]
    if not columns:
        columns = list(REPORT_DEFAULT_COLUMNS)
    if "PatientID" not in columns:
        columns.insert(0, "PatientID")
    columns = list(dict.fromkeys(columns))
    sort_by = source.get("sort_by", "PatientID")
    if sort_by not in GROUP_FIELD_MAP:
        sort_by = "PatientID"
    sort_dir = source.get("sort_dir", "asc").lower()
    if sort_dir not in ("asc", "desc"):
        sort_dir = "asc"
    try:
        column_limit = int(source.get("column_limit", "5"))
    except (ValueError, TypeError):
        column_limit = 5
    if column_limit not in REPORT_COLUMN_LIMITS:
        column_limit = 5
    try:
        page_size = int(source.get("page_size", str(REPORT_PAGE_SIZE)))
    except (ValueError, TypeError):
        page_size = REPORT_PAGE_SIZE
    if page_size not in REPORT_PAGE_SIZES:
        page_size = REPORT_PAGE_SIZE
    return {
        "columns": columns,
        "display_columns": columns,
        "page_size": page_size,
        "sort_by": sort_by,
        "sort_dir": sort_dir,
        "group": source.get("group", "age") if source.get("group", "age") in REPORT_GROUPS else "age",
        "metric": source.get("metric", "diagnosis") if source.get("metric", "diagnosis") in REPORT_METRICS else "diagnosis",
    }


def report_where(state):
    if not state["ids"] and all(not c["field"] and not c["value"] and c["operator"] == "=" for c in state["conditions"]):
        return "", []
    return group_where(state)


def report_query(conn, state, settings, *, page=1):
    where, params = report_where(state)
    columns = settings["display_columns"]
    projections = [
        f'{GROUP_ALIASES[GROUP_FIELD_MAP[name]["table"]]}."{name}" AS "{name}"'
        for name in columns
    ]
    sort_name = settings["sort_by"] 
    sort_alias = GROUP_ALIASES[GROUP_FIELD_MAP[sort_name]["table"]]
    sort_expression = f'{sort_alias}."{sort_name}"'
    direction = settings["sort_dir"].upper()  # ASC or DESC only.
    base_sql = ("SELECT " + ", ".join(projections) + GROUP_FROM + where
                + f' ORDER BY {sort_expression} {direction}, p.PatientID ASC')
    kpis = conn.execute("""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN c.Diagnosis = 1 THEN 1 ELSE 0 END) AS diagnosed,
               COUNT(c.Diagnosis) AS assessed,
               AVG(p.Age) AS avg_age,
               AVG(p.BMI) AS avg_bmi,
               AVG(c.MMSE) AS avg_mmse
    """ + GROUP_FROM + where, params).fetchone()
    total = kpis["total"]
    page_size = settings["page_size"]
    page_count = max(1, (total + page_size - 1) // page_size)
    page = max(1, min(page, page_count))
    rows = conn.execute(base_sql + " LIMIT ? OFFSET ?", [*params, page_size, (page - 1) * page_size]).fetchall()
    

    diagnosis = conn.execute("""
        SELECT SUM(CASE WHEN c.Diagnosis = 1 THEN 1 ELSE 0 END) AS yes_count,
               SUM(CASE WHEN c.Diagnosis = 0 THEN 1 ELSE 0 END) AS no_count,
               SUM(CASE WHEN c.Diagnosis IS NULL THEN 1 ELSE 0 END) AS unknown_count
    """ + GROUP_FROM + where, params).fetchone()
    group_title, expression = REPORT_GROUPS[settings["group"]]
    metric_title, metric_expr, unit = REPORT_METRICS[settings["metric"]]
    chart_rows = conn.execute(
        f"SELECT {expression} AS label, COUNT(*) AS population, {metric_expr} AS result "
        + GROUP_FROM + where + " GROUP BY 1 ORDER BY 1", params
    ).fetchall()
    chart = [dict(row) for row in chart_rows]
    scale = max((float(row["result"]) for row in chart if row["result"] is not None), default=0)
    for row in chart:
        row["width"] = round(100 * float(row["result"]) / scale, 1) if scale and row["result"] is not None else 0
    return {
        "rows": rows, "kpis": kpis, "diagnosis": diagnosis, "chart": chart,
        "group_title": group_title, "metric_title": metric_title, "unit": unit,
        "page": page, "page_count": page_count, "total": total,
        "diagnosis_rate": 100 * (kpis["diagnosed"] or 0) / kpis["assessed"] if kpis["assessed"] else None,
    
    
    
    }


@app.get("/reports")
def reports():
    state = group_state_from(request.args)
    settings = report_settings(request.args)
    raw_page = request.args.get("page", "1")
    page = min(int(raw_page), 100000) if raw_page.isdecimal() else 1
    conn = get_db_connection()
    try:
        conn.execute("BEGIN")
        data = report_query(conn, state, settings, page=page)
        conn.commit()
        error = None
    except ValueError as exc:
        conn.rollback()
        error = str(exc)
        data = None
    finally:
        conn.close()
    return render_template(
        "reports.html", active_page="reports", fields=FIELD_GROUPS,
        state=state, settings=settings, data=data, error=error,
        report_groups=REPORT_GROUPS, report_metrics=REPORT_METRICS,
        pagination_args={key: request.args.getlist(key) for key in request.args if key != "page"},
        report_page_sizes=REPORT_PAGE_SIZES, report_column_limits=REPORT_COLUMN_LIMITS,
    ), 400 if error else 200



if __name__ == "__main__":
    app.run(debug=True)
