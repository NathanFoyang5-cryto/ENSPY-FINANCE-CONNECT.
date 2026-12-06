import os
import sys
import tempfile
import uuid

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_tmp = tempfile.mkdtemp()
os.environ.update({"PAYMENT_ENV": "simulation", "DATABASE_URL": f"sqlite:///{_tmp}/test.db",
                   "PASSWORD_ITERATIONS": "1000", "SIM_CONFIRM_DELAY_SECONDS": "0",
                   "JWT_SECRET": "test-secret-0123456789-abcdefghijklmn"})

from fastapi.testclient import TestClient  # noqa: E402

from backend.db import SessionLocal  # noqa: E402
from backend.main import app  # noqa: E402
from scripts.seed_demo import DEMO_PASSWORD, DEMO_PIN, seed  # noqa: E402

with SessionLocal() as _db:
    seed(_db, with_synthetic=True, n_synthetic=150)


@pytest.fixture(scope="session")
def client():
    return TestClient(app)


def login(client, email):
    r = client.post("/api/auth/login", json={"email": email, "password": DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def student(client):
    return login(client, "etudiant1@demo.enspy.cm")


@pytest.fixture()
def teacher(client):
    return login(client, "enseignant1@demo.enspy.cm")


@pytest.fixture()
def finance(client):
    return login(client, "finance@demo.enspy.cm")


@pytest.fixture()
def agent(client):
    return login(client, "agent@demo.enspy.cm")


@pytest.fixture()
def analyst(client):
    return login(client, "analyste@demo.enspy.cm")


@pytest.fixture()
def admin_tech(client):
    return login(client, "admin.tech@demo.enspy.cm")


def fee_id(client, headers, code):
    for s in client.get("/api/catalog", headers=headers).json():
        if s["code"] == code:
            return s["fees"][0]["fee_id"]
    raise AssertionError(code)


def pin_token(client, headers, pin=None):
    r = client.post("/api/auth/payment-pin/verify", headers=headers, json={"pin": pin or DEMO_PIN})
    assert r.status_code == 200, r.text
    return r.json()["pin_token"]


def pay(client, headers, code, scenario, msisdn="670000009", key=None, token=None):
    return client.post("/api/payments/orders", headers=headers, json={
        "fee_id": fee_id(client, headers, code), "operator": "mtn_momo", "msisdn": msisdn,
        "idempotency_key": key or uuid.uuid4().hex, "scenario": scenario,
        "pin_token": token if token is not None else pin_token(client, headers)})
