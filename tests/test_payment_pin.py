"""Code de paiement à 5 chiffres : inscription, vérification, blocage, jeton à usage unique."""
import uuid

from tests.conftest import fee_id, login, pay, pin_token
from tests.test_accounts_sessions import _register


def test_register_requires_valid_pin(client):
    assert _register(client, "p1@exemple.cm", "PIN26A001", payment_pin=None, payment_pin_confirm=None).status_code == 422
    for weak in ("12345", "54321", "11111", "1234", "12a45"):
        r = _register(client, "p1@exemple.cm", "PIN26A001", payment_pin=weak, payment_pin_confirm=weak)
        assert r.status_code == 422, weak
    assert _register(client, "p1@exemple.cm", "PIN26A001", payment_pin_confirm="73916").status_code == 422
    r = _register(client, "p1@exemple.cm", "PIN26A001")
    assert r.status_code == 201 and r.json()["user"]["has_payment_pin"] is True
    # un enseignant ne paie pas : pas de code exigé
    r = _register(client, "p2@exemple.cm", "PIN26T001", role="teacher", payment_pin=None, payment_pin_confirm=None)
    assert r.status_code == 201 and r.json()["user"]["has_payment_pin"] is False


def test_payment_requires_pin_token(client):
    r = _register(client, "p4@exemple.cm", "PIN26A004")
    student = {"Authorization": f"Bearer {r.json()['access_token']}"}
    body = {"fee_id": fee_id(client, student, "RELEVE"), "operator": "mtn_momo", "msisdn": "670000009",
            "idempotency_key": uuid.uuid4().hex, "scenario": "succes"}
    assert client.post("/api/payments/orders", headers=student, json=body).status_code == 403
    assert client.post("/api/payments/orders", headers=student, json=body | {"pin_token": "faux"}).status_code == 403
    tok = pin_token(client, student, "73915")
    r = client.post("/api/payments/orders", headers=student, json=body | {"pin_token": tok})
    assert r.status_code == 201
    # rejeu de la même demande : l'ordre existant est renvoyé sans nouveau code
    r2 = client.post("/api/payments/orders", headers=student, json=body)
    assert r2.status_code == 200 and r2.json()["idempotent_replay"] is True
    # le jeton ne sert qu'une fois
    r3 = pay(client, student, "ATTESTATION", "succes", token=tok)
    assert r3.status_code == 403


def test_pin_token_bound_to_session(client):
    r = _register(client, "p5@exemple.cm", "PIN26A005")
    a = {"Authorization": f"Bearer {r.json()['access_token']}"}
    b = {"Authorization": f"Bearer {client.post('/api/auth/login', json={'email': 'p5@exemple.cm', 'password': 'Etude2026'}).json()['access_token']}"}
    tok = pin_token(client, a, "73915")
    assert pay(client, b, "RELEVE", "succes", token=tok).status_code == 403


def test_pin_lock_after_three_failures_and_reset(client):
    r = _register(client, "p3@exemple.cm", "PIN26A003")
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    for left in (2, 1):
        r = client.post("/api/auth/payment-pin/verify", headers=h, json={"pin": "11112"})
        assert r.status_code == 400 and f"{left} essai" in r.json()["detail"]
    assert client.post("/api/auth/payment-pin/verify", headers=h, json={"pin": "11112"}).status_code == 423
    # même le bon code est refusé pendant le blocage
    assert client.post("/api/auth/payment-pin/verify", headers=h, json={"pin": "73915"}).status_code == 423
    assert client.get("/api/auth/me", headers=h).json()["payment_pin_locked_until"]
    # redéfinition avec le mot de passe : mauvais mot de passe refusé, puis débloque
    bad = {"password": "Mauvais2026", "new_pin": "58204", "new_pin_confirm": "58204"}
    assert client.post("/api/auth/payment-pin", headers=h, json=bad).status_code == 403
    ok = bad | {"password": "Etude2026"}
    assert client.post("/api/auth/payment-pin", headers=h, json=ok).status_code == 200
    assert pin_token(client, h, "58204")


def test_staff_has_no_payment_pin(client, finance):
    r = client.post("/api/auth/payment-pin/verify", headers=finance, json={"pin": "24680"})
    assert r.status_code == 403
