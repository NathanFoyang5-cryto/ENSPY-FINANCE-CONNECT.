import json
import os
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from backend.core.config import Settings, load_settings, validate_settings
from backend.db import SessionLocal
from backend.models import PaymentEvent, PaymentTransaction, SurveyResponse
from backend.services.payments import sign_simulation_payload
from backend.services.survey import DIMENSIONS
from tests.conftest import pay


# 1-3. Utilisateurs, authentification, autorisations
def test_create_user_and_login(client, admin_tech):
    r = client.post("/api/admin/users", headers=admin_tech, json={
        "matricule": "ENSPY25X999", "full_name": "Nouvel Étudiant", "email": "nouveau@demo.enspy.cm",
        "password": "Motdepasse1", "role": "student"})
    assert r.status_code == 201
    r = client.post("/api/auth/login", json={"email": "nouveau@demo.enspy.cm", "password": "Motdepasse1"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "student"


def test_bad_password_and_missing_token(client):
    assert client.post("/api/auth/login", json={"email": "etudiant2@demo.enspy.cm",
                                                "password": "faux"}).status_code == 401
    assert client.get("/api/auth/me").status_code == 401


def test_permissions(client, student, teacher, agent):
    from tests.conftest import fee_id
    assert client.get("/api/admin/transactions", headers=student).status_code == 403
    assert client.get("/api/admin/survey/stats", headers=agent).status_code == 403
    r = client.post("/api/payments/orders", headers=teacher, json={
        "fee_id": fee_id(client, student, "ATTESTATION"), "operator": "mtn_momo",
        "msisdn": "670000009", "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 403  # un enseignant ne déclenche pas de paiement étudiant
    assert all(s["audience"] != "student" for s in client.get("/api/catalog", headers=teacher).json())


# 4-5. Demandes et statuts
def test_request_lifecycle(client, student, agent):
    r = client.post("/api/requests", headers=student, json={
        "category": "demande_recu", "subject": "Reçu d'inscription",
        "description": "Je souhaite obtenir le reçu de mon inscription."})
    assert r.status_code == 201
    ref = r.json()["reference"]
    assert client.post(f"/api/admin/requests/{ref}/status", headers=agent,
                       json={"new_status": "DONE"}).status_code == 409  # transition interdite
    for st, c in [("IN_PROGRESS", ""), ("INFO_REQUESTED", "Joindre la preuve de paiement")]:
        assert client.post(f"/api/admin/requests/{ref}/status", headers=agent,
                           json={"new_status": st, "comment": c}).status_code == 200
    assert client.post(f"/api/requests/{ref}/complement", headers=student,
                       json={"comment": "Voici la référence EFC-..."}).status_code == 200
    r = client.post(f"/api/admin/requests/{ref}/status", headers=agent, json={"new_status": "DONE"})
    assert r.json()["status"] == "DONE" and len(r.json()["history"]) == 5


def test_attachment_type_checked(client, teacher):
    ref = client.post("/api/requests", headers=teacher, json={
        "category": "frais_mission", "subject": "Mission à Douala",
        "description": "Justificatifs de la mission du 12 novembre."}).json()["reference"]
    ok = client.post(f"/api/requests/{ref}/attachments", headers=teacher,
                     files={"file": ("billet.pdf", b"%PDF-1.4 fictif", "application/pdf")})
    bad = client.post(f"/api/requests/{ref}/attachments", headers=teacher,
                      files={"file": ("x.pdf", b"MZ executable", "application/pdf")})
    assert ok.status_code == 201 and bad.status_code == 415


def test_student_cannot_see_other_request(client, student):
    assert client.get("/api/requests/DEM-SIM-DEMO-0001", headers=student).status_code == 404


# 6-7, 11. Paiement simulé, confirmation, reçu
def test_simulated_success_and_receipt(client, student):
    r = pay(client, student, "ATTESTATION", "succes")
    assert r.status_code == 201
    ref = r.json()["reference"]
    assert ref.startswith("EFC-SIM-")
    r = client.post(f"/api/payments/orders/{ref}/refresh", headers=student)
    assert r.json()["status"] == "CONFIRMED" and r.json()["transaction_id"]
    pdf = client.get(f"/api/payments/orders/{ref}/receipt", headers=student)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert ref in [o["reference"] for o in client.get("/api/payments/orders", headers=student).json()]


# 8. Refus, erreur technique
@pytest.mark.parametrize("scenario,expected", [("refus", "FAILED"), ("erreur_technique", "FAILED"),
                                               ("attente", "PENDING")])
def test_failures(client, student, scenario, expected):
    r = pay(client, student, "RELEVE", scenario)
    ref = r.json()["reference"]
    r = client.post(f"/api/payments/orders/{ref}/refresh", headers=student)
    assert r.json()["status"] == expected
    assert client.get(f"/api/payments/orders/{ref}/receipt", headers=student).status_code == 409
    if expected == "PENDING":  # libère le frais pour les tests suivants
        with SessionLocal() as db:
            from backend.models import PaymentOrder, utcnow
            o = db.scalar(select(PaymentOrder).where(PaymentOrder.reference == ref))
            o.expires_at = utcnow()
            db.commit()
        assert client.post(f"/api/payments/orders/{ref}/refresh",
                           headers=student).json()["status"] == "EXPIRED"


# 9. Expiration
def test_expired(client, student):
    ref = pay(client, student, "LABO", "expire").json()["reference"]
    assert client.post(f"/api/payments/orders/{ref}/refresh", headers=student).json()["status"] == "EXPIRED"


# 10. Double paiement : clé d'idempotence + frais déjà réglé
def test_double_payment(client, student):
    key = uuid.uuid4().hex
    a = pay(client, student, "CONCOURS", "double_paiement", key=key)
    b = pay(client, student, "CONCOURS", "double_paiement", key=key)
    assert a.status_code == 201 and b.status_code == 200
    assert a.json()["reference"] == b.json()["reference"] and b.json()["idempotent_replay"]
    client.post(f"/api/payments/orders/{a.json()['reference']}/refresh", headers=student)
    c = pay(client, student, "CONCOURS", "succes")
    assert c.status_code == 409


def test_invalid_msisdn(client, student):
    assert pay(client, student, "INSCRIPTION", "succes", msisdn="12345").status_code == 422


# 15. Notifications idempotentes et authentifiées
def test_webhook_idempotent(client, student):
    ref = pay(client, student, "INSCRIPTION", "attente").json()["reference"]
    with SessionLocal() as db:
        from backend.models import PaymentOrder
        o = db.scalar(select(PaymentOrder).where(PaymentOrder.reference == ref))
        prov_ref, amount = o.attempts[-1].provider_reference, o.amount_xaf
    body = json.dumps({"event_id": "evt-1", "provider_reference": prov_ref, "status": "CONFIRMED",
                       "amount": amount, "currency": "XAF", "transaction_id": "SIMWH1"}).encode()
    sig = sign_simulation_payload(body, "simulation-webhook-secret")
    assert client.post("/api/webhooks/simulation", content=body,
                       headers={"X-Sim-Signature": "faux"}).status_code == 401
    r1 = client.post("/api/webhooks/simulation", content=body, headers={"X-Sim-Signature": sig})
    r2 = client.post("/api/webhooks/simulation", content=body, headers={"X-Sim-Signature": sig})
    assert r1.json()["status"] == "traite" and r2.json()["status"] == "deja_traite"
    with SessionLocal() as db:
        from backend.models import PaymentOrder
        o = db.scalar(select(PaymentOrder).where(PaymentOrder.reference == ref))
        assert db.scalar(select(func.count()).select_from(PaymentTransaction)
                         .where(PaymentTransaction.order_id == o.id)) == 1
        assert db.scalar(select(func.count()).select_from(PaymentEvent)
                         .where(PaymentEvent.event_type == "webhook")) >= 1


def test_webhook_amount_mismatch_not_confirmed(client):
    from tests.conftest import login
    h = login(client, "etudiant2@demo.enspy.cm")
    ref = pay(client, h, "LABO", "attente").json()["reference"]
    with SessionLocal() as db:
        from backend.models import PaymentOrder
        prov_ref = db.scalar(select(PaymentOrder).where(PaymentOrder.reference == ref)).attempts[-1].provider_reference
    body = json.dumps({"event_id": "evt-bad", "provider_reference": prov_ref, "status": "CONFIRMED",
                       "amount": 1, "currency": "XAF"}).encode()
    client.post("/api/webhooks/simulation", content=body,
                headers={"X-Sim-Signature": sign_simulation_payload(body, "simulation-webhook-secret")})
    o = client.get(f"/api/payments/orders/{ref}", headers=h).json()
    assert o["status"] != "CONFIRMED" and o["anomaly"]


# 12-14. Questionnaire, scores, export
def _answers():
    return {c: 4 for d, (_, items) in DIMENSIONS.items() for c, _ in items}


def test_survey_consent_anonymity_and_stats(client, student, analyst):
    payload = {"consent": False, "respondent_category": "etudiant", "service_tested": "paiement",
               "payment_method": "mtn_momo", "answers": _answers(), "global_score": 8}
    assert client.post("/api/survey", headers=student, json=payload).status_code == 422
    payload["consent"] = True
    assert client.post("/api/survey", headers=student, json=payload).status_code == 201
    assert client.post("/api/survey", headers=student, json=payload).status_code == 409
    with SessionLocal() as db:
        r = db.scalar(select(SurveyResponse).where(SurveyResponse.is_synthetic.is_(False)))
        assert r.real_payment_done is False and r.environment == "simulation"
        assert not hasattr(r, "user_id")
    real = client.get("/api/admin/survey/stats", headers=analyst).json()
    assert real["summary"]["n"] == 1 and real["synthetic_responses"] == 0
    assert real["summary"]["dimensions"]["facilite"]["moyenne"] == 4.0
    allr = client.get("/api/admin/survey/stats?include_synthetic=true", headers=analyst).json()
    assert allr["summary"]["n"] == 151
    csv = client.get("/api/admin/survey/export.csv", headers=analyst)
    assert csv.status_code == 200 and "score_facilite" in csv.text


def test_cronbach_alpha():
    import pandas as pd
    from analytics.statistics import cronbach_alpha
    df = pd.DataFrame({"a": [1, 2, 3, 4, 5], "b": [1, 2, 3, 4, 5], "c": [2, 2, 3, 4, 5]})
    assert cronbach_alpha(df) > 0.9


# 16. Séparation simulation / production
def test_environment_separation(client, monkeypatch):
    monkeypatch.setenv("PAYMENT_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./x.db")
    s = load_settings()
    with pytest.raises(RuntimeError):
        validate_settings(s)  # production désactivée, secret faible, SQLite
    monkeypatch.setenv("PAYMENT_ENV", "simulation")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/enspy_prod")
    with pytest.raises(RuntimeError):
        validate_settings(load_settings())
    from backend.db import create_schema
    with pytest.raises(RuntimeError):
        create_schema("production")  # base déjà marquée « simulation »


def test_production_requires_official_tariff():
    from backend.services.payments import create_order
    s = load_settings()
    s.payment_env = "production"
    with SessionLocal() as db:
        from backend.models import User
        u = db.scalar(select(User).where(User.email == "etudiant2@demo.enspy.cm"))
        with pytest.raises(HTTPException) as e:
            create_order(db, s, u, 1, "mtn_momo", "670000009", uuid.uuid4().hex)
        assert e.value.status_code == 409


def test_sandbox_without_credentials_is_disabled(monkeypatch):
    from backend.payment_providers import provider_availability
    monkeypatch.setenv("PAYMENT_ENV", "sandbox")
    av = {p["code"]: p for p in provider_availability(load_settings())}
    assert not av["mtn_momo"]["available"] and av["mtn_momo"]["prerequisites"]
    assert not av["orange_money"]["available"]


def test_mtn_adapter_with_mock_transport():
    """Test d'intégration sur un serveur fictif reproduisant les réponses documentées."""
    import httpx
    from backend.payment_providers.mtn_momo import MtnMomoProvider

    def handler(req: httpx.Request):
        if req.url.path == "/collection/token/":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if req.url.path == "/collection/v1_0/requesttopay":
            assert req.headers["X-Reference-Id"] and req.headers["X-Target-Environment"] == "sandbox"
            return httpx.Response(202)
        return httpx.Response(200, json={"status": "SUCCESSFUL", "amount": "2000",
                                         "currency": "EUR", "financialTransactionId": "123"})
    s = load_settings()
    s.mtn_base_url, s.mtn_subscription_key, s.mtn_api_user = "https://mock", "k", "u"
    s.mtn_api_key, s.mtn_target_environment, s.mtn_currency = "a", "sandbox", "EUR"
    p = MtnMomoProvider(s, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert p.initiate(provider_reference=str(uuid.uuid4()), order_reference="EFC", amount_xaf=2000,
                      msisdn="670000000", description="test").status == "PENDING"
    res = p.check_status(provider_reference="x", scenario=None, created_at_epoch=0)
    assert res.status == "CONFIRMED" and res.provider_transaction_id == "123"
