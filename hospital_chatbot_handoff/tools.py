from decimal import Decimal
from connection import get_connection
from psycopg.rows import dict_row


def get_patient_profile(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT patient_id, age, age_group, gender, has_diabetes, "
            "has_hypertension, has_heart_disease, conditions, status "
            "FROM patients"
        )
        return cur.fetchone()


def get_health_measurements(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM health_measurements ORDER BY measurement_id DESC LIMIT 100")
        return cur.fetchall()



def _clean(row):
    return {
        key: float(value) if isinstance(value, Decimal) else value
        for key, value in row.items()
        if value is not None
    }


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