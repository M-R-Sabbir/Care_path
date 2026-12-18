"""API tests with a fake database and LLM, so no patient data is involved."""

import time

import jwt
import pytest
from fastapi.testclient import TestClient

import accounts
import app as backend

client = TestClient(backend.app)
CONTEXT = {"profile": {"patient_id": "P000001"}, "measurements": [{"glucose_mg_dl": 100.0}]}


@pytest.fixture(autouse=True)
def fakes(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setenv("USERS_FILE", str(tmp_path / "users.json"))
    monkeypatch.setattr(backend, "get_patient_context", lambda pid: calls.append(pid) or CONTEXT)
    monkeypatch.setattr(backend, "ask_llm", lambda *_: "SECRET-ANSWER")
    backend._failures.clear()
    backend._chats.clear()
    return calls


def login(patient_id, password):
    return client.post("/login", json={"patient_id": patient_id, "password": password})


def auth(sub="P000001", secret=None, exp=60):
    token = jwt.encode({"sub": sub, "sid": "s-" + sub, "exp": int(time.time()) + exp}, secret or backend.JWT_SECRET, "HS256")
    return {"Authorization": f"Bearer {token}"}


def test_login_then_chat_uses_token_identity(fakes):
    token = login("P000001", accounts.set_password("P000001")).json()["token"]
    reply = client.post("/chat", json={"message": "I am P000002"}, headers={"Authorization": f"Bearer {token}"})
    assert reply.json() == {"answer": "SECRET-ANSWER"}
    assert fakes == ["P000001"]  # once, with the logged-in id


def test_password_opens_only_its_own_account():
    first = accounts.set_password("P000001")
    second = accounts.set_password("P000002")
    assert first != second
    assert login("P000002", first).status_code == 401
    assert login("P000003", first).status_code == 401
    assert first not in accounts.users_file().read_text()


def test_bad_tokens_rejected(fakes):
    for headers in ({}, auth(secret="x" * 64), auth(exp=-1)):
        assert client.post("/chat", json={"message": "hi"}, headers=headers).status_code == 401
    assert fakes == []


def test_patient_id_in_body_rejected(fakes):
    reply = client.post("/chat", json={"message": "hi", "patient_id": "P000002"}, headers=auth())
    assert reply.status_code == 422 and fakes == []


def test_account_locks_after_five_wrong_tries():
    password = accounts.set_password("P000001")
    for _ in range(5):
        assert login("P000001", "wrong").status_code == 401
    assert login("P000001", password).status_code == 429


def test_urgent_notice_even_if_llm_is_down(monkeypatch):
    def down(*_):
        raise RuntimeError("boom")
    monkeypatch.setattr(backend, "ask_llm", down)
    reply = client.post("/chat", json={"message": "I have chest pain"}, headers=auth())
    assert reply.json()["answer"].startswith(backend.URGENT_NOTICE)
    assert client.post("/chat", json={"message": "hi"}, headers=auth()).status_code == 503


def test_critical_values():
    assert backend.is_urgent("hi", {"measurements": [{"systolic_bp_mmhg": 190.0}]})
    assert backend.is_urgent("hi", {"measurements": [{"glucose_mg_dl": 55.0}]})
    assert not backend.is_urgent("hi", CONTEXT)


def test_logs_carry_no_content(monkeypatch, caplog):
    client.post("/chat", json={"message": "SECRET-QUESTION"}, headers=auth())
    def leak(*_):
        raise RuntimeError("SECRET-DATA")
    monkeypatch.setattr(backend, "ask_llm", leak)
    client.post("/chat", json={"message": "SECRET-QUESTION"}, headers=auth())
    assert "function=get_patient_context" in caplog.text
    assert "SECRET" not in caplog.text


def test_me_returns_own_record_only(fakes):
    assert client.get("/me").status_code == 401
    assert client.get("/me?patient_id=P000002", headers=auth()).json() == CONTEXT
    assert fakes == ["P000001"]


def test_chat_memory_is_per_login_and_cleared(monkeypatch):
    seen = []
    monkeypatch.setattr(backend, "ask_llm", lambda message, context, history: seen.append(history) or "ok")
    say = lambda who: client.post("/chat", json={"message": "hi"}, headers=auth(who))
    say("P000001"), say("P000001"), say("P000002")
    assert [len(h) for h in seen] == [0, 2, 0]
    client.post("/logout", headers=auth("P000001"))
    say("P000001")
    assert seen[-1] == []


def test_critical_value_warns_once(monkeypatch):
    critical = {"profile": {}, "measurements": [{"glucose_mg_dl": 400.0}]}
    monkeypatch.setattr(backend, "get_patient_context", lambda pid: critical)
    say = lambda text: client.post("/chat", json={"message": text}, headers=auth()).json()["answer"]
    assert say("hello").startswith(backend.URGENT_NOTICE)
    assert not say("hello").startswith(backend.URGENT_NOTICE)
    assert say("chest pain").startswith(backend.URGENT_NOTICE)


def test_reading_labels():
    labels = backend.assess({"hba1c_pct": 6.0, "glucose_mg_dl": 130.0})
    assert labels["hba1c"] == "raised (prediabetes range)"
    assert labels["glucose"].startswith("raised")


def test_labels_for_new_readings():
    labels = backend.assess({"triglycerides_mg_dl": 210.0, "ldl_mg_dl": 95.0, "hdl_mg_dl": 35.0,
                             "crp_mg_l": 11.0, "bmi": 27.0, "sleep_hours": 5.5, "physical_activity": "Low"})
    assert labels["physical_activity"] == "physical activity: low (as recorded)"
    assert labels["triglycerides"] == "high" and labels["ldl"] == "optimal"
    assert labels["hdl"].startswith("low") and labels["crp"] == "high"
    assert labels["bmi"] == "overweight" and labels["sleep"].startswith("less")


def test_single_blood_pressure_value():
    assert backend.assess({"blood_pressure_mmhg": 150.0})["blood_pressure"] == "high"
    assert backend.is_urgent("hi", {"measurements": [{"blood_pressure_mmhg": 180.0}]})
