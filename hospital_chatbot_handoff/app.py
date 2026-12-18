"""FastAPI chat backend. Stores nothing: no chat text or patient data touches disk."""

import json
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from accounts import check_password
from tools import get_patient_context

JWT_SECRET = os.environ.get("JWT_SECRET") or secrets.token_hex(32)
TOKEN_SECONDS = 15 * 60
# Must stay on this machine or inside the hospital network: patient data is sent here.
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:8b")

SYSTEM_PROMPT = """You are a warm, friendly assistant for a hospital patient. Talk naturally, like a
thoughtful person in a conversation. You are an AI, so never claim to be human.
- Greetings, small talk and everyday topics: just chat. Do not bring up their record unless it is relevant.
- General health questions: you may share common, general information, and say it is general.
- If they ask for tips or advice about their own health, first name the conditions and latest readings
  in their record that matter, using latest_reading_labels exactly to say whether each is high, normal or low,
  then give two to four everyday food, activity and sleep tips that fit those. No medicines.
- Readings without a label in latest_reading_labels: give the number and its date, but do not say
  whether it is high or low.
- Each measurement has a visit_date. Say which visit a value comes from, and the newest visit is first.
- Facts about THIS patient: use only the patient data below, never invent values, and say it comes
  from their record. If it is not there, say you have no record of it.
- You are not a doctor. Never diagnose, never suggest a medicine or dose, never tell them to start
  or stop a treatment. Gently point them to their doctor for that.
- If they describe urgent symptoms or thoughts of harming themselves, respond with care and tell them
  to contact a doctor, emergency services or go to hospital now.
Keep answers short, in plain text without Markdown symbols."""

URGENT_NOTICE = "Please contact your doctor or go to the hospital now.\n\n"
# Backstop that does not depend on the model. Needs review by a clinician.
URGENT_WORDS = re.compile(
    r"chest (pain|pressure|tightness)|can('|no)?t breathe|(difficulty|trouble) breathing|"
    r"short(ness)? of breath|faint(ed|ing)?\b|unconscious|seizure|stroke|heart attack|"
    r"severe (bleeding|pain|headache)|suicid|kill myself|end my life|overdose|"
    r"বুকে ব্যথা|শ্বাসকষ্ট|অজ্ঞান|আত্মহত্যা",
    re.IGNORECASE,
)

logging.basicConfig(format="%(asctime)s %(name)s %(message)s")
audit = logging.getLogger("audit")  # metadata only: who, when, which function
audit.setLevel(logging.INFO)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
bearer = HTTPBearer()

_failures: dict[str, list[float]] = {}  # in memory only; run a single worker
# short-term chat memory per login, in RAM only; dropped at logout or token expiry
_chats: dict[str, dict] = {}
HISTORY_MESSAGES = 12
_llm_slots = threading.BoundedSemaphore(2)  # keeps a shared link from swamping the model


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Body):
    patient_id: str = Field(pattern=r"^P\d{6}$")
    password: str = Field(min_length=1, max_length=100)


class ChatRequest(Body):
    message: str = Field(min_length=1, max_length=2000)


@app.post("/login")
def login(body: Login):
    now = time.time()
    recent = [t for t in _failures.get(body.patient_id, []) if now - t < 900]
    if len(recent) >= 5:
        raise HTTPException(429, "Too many wrong tries. Try again in 15 minutes.")
    # count the try before checking, so parallel requests cannot get extra guesses
    _failures[body.patient_id] = recent + [now]
    if not check_password(body.patient_id, body.password):
        raise HTTPException(401, "Wrong patient ID or password")
    del _failures[body.patient_id]
    audit.info("patient=%s function=login", body.patient_id)
    claims = {"sub": body.patient_id, "sid": secrets.token_hex(16), "exp": int(now) + TOKEN_SECONDS}
    return {"token": jwt.encode(claims, JWT_SECRET, algorithm="HS256")}


def session(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    try:
        return jwt.decode(
            creds.credentials, JWT_SECRET, algorithms=["HS256"],
            options={"require": ["sub", "sid", "exp"]},
        )
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Please log in again")


def current_patient(claims: dict = Depends(session)) -> str:
    """The only source of patient_id for data access."""
    return claims["sub"]


def chat_memory(claims: dict) -> dict:
    now = time.time()
    for sid in [s for s, c in list(_chats.items()) if c["expires"] < now]:
        _chats.pop(sid, None)
    return _chats.setdefault(claims["sid"], {"expires": claims["exp"], "messages": [], "warned": False})


@app.post("/logout")
def logout(claims: dict = Depends(session)):
    _chats.pop(claims["sid"], None)
    return {"ok": True}


def is_urgent(message: str, context: dict) -> bool:
    latest = context["measurements"][0] if context["measurements"] else {}
    glucose = latest.get("glucose_mg_dl")
    return bool(
        URGENT_WORDS.search(message)
        or latest.get("systolic_bp_mmhg", 0) >= 180
        or latest.get("blood_pressure_mmhg", 0) >= 180  # heart records: top number only
        or latest.get("diastolic_bp_mmhg", 0) >= 120
        or (glucose is not None and (glucose >= 300 or glucose < 70))
    )


def assess(latest: dict) -> dict:
    """Labels the latest readings by common adult ranges, so the model does not judge numbers itself.
    Needs review by a clinician."""
    labels = {}
    if (v := latest.get("hba1c_pct")) is not None:
        labels["hba1c"] = "normal" if v < 5.7 else "raised (prediabetes range)" if v < 6.5 else "high (diabetes range)"
    if (v := latest.get("glucose_mg_dl")) is not None:
        labels["glucose"] = (
            "low" if v < 70 else "normal" if v < 100 else
            "raised if measured fasting (can be normal after a meal)" if v < 200 else "high"
        )
    if (v := latest.get("total_cholesterol_mg_dl")) is not None:
        labels["total_cholesterol"] = "normal" if v < 200 else "borderline high" if v < 240 else "high"
    if (v := latest.get("triglycerides_mg_dl")) is not None:
        labels["triglycerides"] = "normal" if v < 150 else "borderline high" if v < 200 else "high" if v < 500 else "very high"
    if (v := latest.get("ldl_mg_dl")) is not None:
        labels["ldl"] = (
            "optimal" if v < 100 else "near optimal" if v < 130 else "borderline high" if v < 160
            else "high" if v < 190 else "very high"
        )
    if (v := latest.get("hdl_mg_dl")) is not None:
        labels["hdl"] = "low (HDL is the good cholesterol, higher is better)" if v < 40 else "normal"
    top, bottom = latest.get("systolic_bp_mmhg"), latest.get("diastolic_bp_mmhg")
    if top is None and bottom is None:
        top = latest.get("blood_pressure_mmhg")  # heart records hold only the top number
    if top is not None or bottom is not None:
        top, bottom = top or 0, bottom or 0
        labels["blood_pressure"] = (
            "high" if top >= 140 or bottom >= 90 else "raised" if top >= 120 or bottom >= 80 else "normal"
        )
    if (v := latest.get("heart_rate_bpm")) is not None:
        labels["heart_rate"] = "low" if v < 60 else "normal" if v <= 100 else "high"
    if (v := latest.get("bmi")) is not None:
        labels["bmi"] = "underweight" if v < 18.5 else "healthy" if v < 25 else "overweight" if v < 30 else "obese"
    if (v := latest.get("crp_mg_l")) is not None:
        labels["crp"] = "normal" if v < 3 else "raised" if v < 10 else "high"
    if (v := latest.get("homocysteine_umol_l")) is not None:
        labels["homocysteine"] = "normal" if v <= 15 else "raised"
    if (v := latest.get("sleep_hours")) is not None:
        labels["sleep"] = "less than the 7 to 9 hours adults need" if v < 7 else "normal" if v <= 9 else "more than usual"
    # lifestyle answers recorded as words: pass them on as they are, so the model does not guess
    for key, name in (("physical_activity", "physical activity"), ("stress_level", "stress"),
                      ("sugar_consumption", "sugar intake"), ("smoking_status", "smoking")):
        if (v := latest.get(key)) is not None:
            labels[key] = f"{name}: {v.lower()} (as recorded)"
    # the dataset gives no unit for these, so there is nothing to compare them with
    for key in ("alcohol_intake", "salt_intake"):
        if latest.get(key) is not None:
            labels[key] = "no unit or reference range recorded: give the bare number with no unit, never call it high, low or normal"
    return labels


def ask_llm(message: str, context: dict, history: list) -> str:
    # newest visits only, so the data never crowds the instructions out of the model's memory
    context = {**context, "measurements": context["measurements"][:5]}
    if context["measurements"]:
        context["latest_reading_labels"] = assess(context["measurements"][0])
    reply = httpx.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": OLLAMA_MODEL,
            "stream": False,
            "think": False,
            "options": {"temperature": 0.4, "num_ctx": 16384},
            "messages": [
                {"role": "system", "content": f"{SYSTEM_PROMPT}\n\nPatient data:\n{json.dumps(context)}"},
                *history,
                {"role": "user", "content": message},
            ],
        },
        timeout=120,
        trust_env=False,  # never route patient data through an HTTP proxy
    )
    reply.raise_for_status()
    return reply.json()["message"]["content"]


@app.get("/me")
def me(response: Response, patient_id: str = Depends(current_patient)):
    """The logged-in patient's own record, for the summary cards."""
    response.headers["Cache-Control"] = "no-store"
    audit.info("patient=%s function=get_patient_context", patient_id)
    try:
        context = get_patient_context(patient_id)
    except Exception as error:
        audit.error("patient=%s function=me error=%s", patient_id, type(error).__name__)
        raise HTTPException(503, "Your record is unavailable right now")
    if context is None:
        raise HTTPException(404, "No record was found")
    return context


@app.post("/chat")
def chat(body: ChatRequest, response: Response, claims: dict = Depends(session)):
    response.headers["Cache-Control"] = "no-store"
    patient_id = current_patient(claims)
    try:
        audit.info("patient=%s function=get_patient_context", patient_id)
        context = get_patient_context(patient_id)
        if context is None:
            raise HTTPException(404, "No record was found")
        memory = chat_memory(claims)
        # urgent words always warn; critical recorded values warn once per login, not on every "hello"
        urgent = bool(URGENT_WORDS.search(body.message)) or (
            not memory["warned"] and is_urgent(body.message, context)
        )
        try:
            audit.info("patient=%s function=ask_llm", patient_id)
            if not _llm_slots.acquire(timeout=30):
                raise HTTPException(429, "The assistant is busy. Please try again shortly.")
            try:
                answer = ask_llm(body.message, context, list(memory["messages"]))
            finally:
                _llm_slots.release()
        except Exception as error:
            if not urgent:
                raise
            audit.error("patient=%s function=chat error=%s", patient_id, type(error).__name__)
            answer = "The assistant is unavailable right now."
    except HTTPException:
        raise
    except Exception as error:
        # type only: exception messages and tracebacks can carry patient data
        audit.error("patient=%s function=chat error=%s", patient_id, type(error).__name__)
        raise HTTPException(503, "The assistant is unavailable. If this is urgent, contact your doctor.")
    memory["warned"] = memory["warned"] or urgent
    memory["messages"] += [{"role": "user", "content": body.message}, {"role": "assistant", "content": answer}]
    del memory["messages"][:-HISTORY_MESSAGES]
    return {"answer": (URGENT_NOTICE if urgent else "") + answer}


@app.get("/")
def page():
    return FileResponse(Path(__file__).with_name("index.html"))
