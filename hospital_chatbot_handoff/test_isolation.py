import pytest
import psycopg
from connection import get_connection
from tools import get_patient_context


def test_own_data_only():
    ctx = get_patient_context("P000001")
    assert ctx["profile"]["patient_id"] == "P000001"
    assert all(m["patient_id"] == "P000001" for m in ctx["measurements"])


def test_other_patient_gets_own_data():
    ctx = get_patient_context("P000002")
    assert ctx["profile"]["patient_id"] == "P000002"


def test_unknown_patient_returns_none():
    assert get_patient_context("P999999") is None


def test_empty_id_rejected():
    with pytest.raises(ValueError):
        get_connection("")


def test_write_is_blocked():
    conn = get_connection("P000001")
    with pytest.raises(psycopg.Error):
        conn.execute("DELETE FROM patients")
    conn.close()

def test_visits_newest_first_and_json_ready():
    import json
    ctx = get_patient_context("P017558")  # a patient with several visits
    dates = [m["visit_date"] for m in ctx["measurements"]]
    assert len(dates) > 1 and dates == sorted(dates, reverse=True)
    json.dumps(ctx)  # the context is sent to the model as JSON


def test_password_never_in_context():
    assert "password" not in get_patient_context("P000001")["profile"]
