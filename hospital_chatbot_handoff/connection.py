import os
import psycopg


def get_connection(patient_id: str):
    if not isinstance(patient_id, str) or not patient_id.strip():
        raise ValueError("patient_id required")
    conn = psycopg.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        port=5432,
        dbname="hospital_dw",
        user="chatbot_ro",
        password=os.environ["DB_PASSWORD"],
    )
    conn.execute("SELECT set_config('app.patient_id', %s, false)", (patient_id,))
    return conn