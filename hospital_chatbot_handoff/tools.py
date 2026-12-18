from datetime import date
from decimal import Decimal
from connection import get_connection
from psycopg.rows import dict_row

# Never select the password column.
PROFILE_COLUMNS = (
    "patient_id, age, age_group, gender, education_level, employment_status, family_history, "
    "has_diabetes, has_hypertension, has_heart_disease, conditions, status"
)


def get_patient_profile(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(f"SELECT {PROFILE_COLUMNS} FROM patients")
        return cur.fetchone()


def get_health_measurements(conn):
    """Newest visit first."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT * FROM health_measurements "
            "ORDER BY visit_date DESC, measurement_id DESC LIMIT 100"
        )
        return cur.fetchall()


def _value(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def _clean(row):
    """Drops empty fields (each source dataset fills different columns) and makes values JSON-ready."""
    return {key: _value(value) for key, value in row.items() if value is not None}


def get_patient_context(patient_id: str):
    conn = get_connection(patient_id)
    try:
        profile = get_patient_profile(conn)
        measurements = get_health_measurements(conn)
    finally:
        conn.close()

    if profile is None:
        return None

    return {
        "profile": _clean(profile),
        "measurements": [_clean(m) for m in measurements],
    }
