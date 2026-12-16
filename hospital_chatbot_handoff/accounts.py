"""Patient logins.

Full database: the password is in the patients.password column (see add_passwords.sql).
Demo (USERS_FILE set): salted hashes in that file. Create or reset one (shown once):
    USERS_FILE=demo_users.json python accounts.py P900001
"""

import hashlib
import json
import os
import re
import secrets
import sys
from pathlib import Path

from connection import get_connection


def users_file() -> Path:
    return Path(os.environ.get("USERS_FILE") or Path.home() / ".config/hospital_chatbot/users.json")


def _load() -> dict:
    try:
        return json.loads(users_file().read_text())
    except FileNotFoundError:
        return {}


def _hash(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def set_password(patient_id: str) -> str:
    if not re.fullmatch(r"P\d{6}", patient_id):
        raise ValueError("patient ID must look like P000001")
    password = secrets.token_urlsafe(9)
    salt = secrets.token_hex(16)
    users = _load()
    users[patient_id] = {"salt": salt, "hash": _hash(password, salt)}
    users_file().parent.mkdir(parents=True, exist_ok=True)
    users_file().write_text(json.dumps(users, indent=1))
    return password


def _stored_password(patient_id: str) -> str | None:
    conn = get_connection(patient_id)  # row-level security: only this patient's row
    try:
        row = conn.execute("SELECT password FROM patients").fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def check_password(patient_id: str, password: str) -> bool:
    if not os.environ.get("USERS_FILE"):
        stored = _stored_password(patient_id)
        return bool(stored) and secrets.compare_digest(password.encode(), stored.encode())
    user = _load().get(patient_id)
    # hash even for unknown IDs, so timing does not reveal which accounts exist
    given = _hash(password, user["salt"] if user else "00" * 16)
    return bool(user) and secrets.compare_digest(given, user["hash"])


if __name__ == "__main__":
    print(f"Password for {sys.argv[1]}: {set_password(sys.argv[1])}")
