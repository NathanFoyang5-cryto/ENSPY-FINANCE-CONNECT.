"""Logique métier des paiements : création idempotente, machine à états,
vérification auprès du prestataire, notifications idempotentes."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import uuid
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.core.config import Settings
from backend.core.security import audit
from backend.models import (FeeCatalog, PaymentAttempt, PaymentEvent, PaymentOrder,
                            PaymentTransaction, User, utcnow)
from backend.payment_providers import get_provider
from backend.payment_providers.base import (CONFIRMED, CREATED, EXPIRED, FAILED, INITIATED,
                                            PENDING, ProviderError, ProviderUnavailable,
                                            StatusResult)
from backend.payment_providers.simulation import scenario_for

FINAL_STATES = {CONFIRMED, FAILED, EXPIRED, "REFUNDED"}
TRANSITIONS = {
    CREATED: {INITIATED, PENDING, CONFIRMED, FAILED, EXPIRED},
    INITIATED: {PENDING, CONFIRMED, FAILED, EXPIRED},
    PENDING: {CONFIRMED, FAILED, EXPIRED},
    CONFIRMED: set(),  # remboursement non pris en charge par les adaptateurs actuels
}
STATUS_LABELS = {CREATED: "Créée", INITIATED: "Initiée", PENDING: "En attente",
                 CONFIRMED: "Confirmée", FAILED: "Échouée", EXPIRED: "Expirée",
                 "REFUNDED": "Remboursée"}
MSISDN_RE = re.compile(r"^6\d{8}$")


def normalize_msisdn(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("237") and len(digits) == 12:
        digits = digits[3:]
    if not MSISDN_RE.match(digits):
        raise HTTPException(422, "Numéro invalide : 9 chiffres commençant par 6 (ex. 6XXXXXXXX).")
    return digits


def mask_msisdn(m: str) -> str:
    return m[:3] + "****" + m[-2:]


def new_reference(prefix: str, env: str) -> str:
    tag = {"simulation": "SIM", "sandbox": "SBX", "production": "PRD"}[env]
    return f"{prefix}-{tag}-{utcnow():%Y%m%d}-{secrets.token_hex(3).upper()}"


def _record_event(db: Session, order: PaymentOrder | None, provider: str, key: str,
                  etype: str, payload: dict, signature_valid: bool | None = None) -> bool:
    """Enregistre un événement. Retourne False s'il a déjà été traité (doublon)."""
    try:
        with db.begin_nested():
            db.add(PaymentEvent(order_id=order.id if order else None, provider=provider,
                                event_key=key, event_type=etype,
                                payload=json.dumps(payload, default=str, ensure_ascii=False),
                                signature_valid=signature_valid))
        return True
    except IntegrityError:
        return False


def create_order(db: Session, s: Settings, user: User, fee_id: int, operator: str, msisdn: str,
                 idempotency_key: str, scenario: str | None = None) -> tuple[PaymentOrder, bool]:
    """Retourne (ordre, rejoué). « rejoué » vaut True si la clé d'idempotence existait déjà."""
    if not idempotency_key or len(idempotency_key) > 64:
        raise HTTPException(422, "Clé d'idempotence invalide.")
    existing = db.scalar(select(PaymentOrder).where(PaymentOrder.user_id == user.id,
                                                    PaymentOrder.idempotency_key == idempotency_key))
    if existing:
        return existing, True

    msisdn = normalize_msisdn(msisdn)
    fee = db.get(FeeCatalog, fee_id)
    if fee is None or not fee.active or not fee.service.active or not fee.service.is_payable:
        raise HTTPException(404, "Service ou tarif indisponible.")
    if fee.service.audience not in ("all", {"student": "student", "teacher": "teacher"}.get(user.role)):
        raise HTTPException(403, "Ce service ne concerne pas votre profil.")
    if s.payment_env == "production" and fee.tariff_status != "officiel":
        raise HTTPException(409, "Seuls les tarifs officiellement validés peuvent être encaissés.")
    if s.payment_env != "simulation" and scenario:
        raise HTTPException(422, "Les scénarios de test n'existent qu'en simulation.")
    try:
        provider = get_provider(operator, s)
    except ProviderUnavailable as e:
        raise HTTPException(503, {"message": str(e), "prerequisites": e.prerequisites})

    # Prévention du double paiement d'un même frais
    for o in db.scalars(select(PaymentOrder).where(PaymentOrder.user_id == user.id,
                                                   PaymentOrder.fee_id == fee.id,
                                                   PaymentOrder.environment == s.payment_env)):
        if o.status == CONFIRMED:
            raise HTTPException(409, f"Ce frais est déjà réglé (référence {o.reference}).")
        if o.status in (CREATED, INITIATED, PENDING) and o.expires_at > utcnow():
            raise HTTPException(409, f"Un paiement est déjà en cours (référence {o.reference}).")

    now = utcnow()
    order = PaymentOrder(reference=new_reference("EFC", s.payment_env), user_id=user.id,
                         fee_id=fee.id, amount_xaf=fee.amount_xaf, currency="XAF",
                         environment=s.payment_env, provider=operator, msisdn=msisdn,
                         status=CREATED, idempotency_key=idempotency_key, created_at=now,
                         expires_at=now + timedelta(minutes=s.payment_ttl_minutes))
    db.add(order)
    try:
        db.flush()
    except IntegrityError:  # requête concurrente avec la même clé
        db.rollback()
        return db.scalar(select(PaymentOrder).where(PaymentOrder.user_id == user.id,
                                                    PaymentOrder.idempotency_key == idempotency_key)), True

    sim_scenario = scenario_for(msisdn, scenario) if s.is_simulation else None
    attempt = PaymentAttempt(order_id=order.id, provider=operator,
                             provider_reference=str(uuid.uuid4()), sim_scenario=sim_scenario,
                             status=CREATED, created_at=now)
    db.add(attempt)
    db.flush()
    _record_event(db, order, operator, f"{attempt.provider_reference}:created", "transition",
                  {"status": CREATED})
    try:
        res = provider.initiate(provider_reference=attempt.provider_reference,
                                order_reference=order.reference, amount_xaf=order.amount_xaf,
                                msisdn=msisdn, description=fee.service.label, scenario=sim_scenario)
        attempt.status = res.status
        _transition(db, order, res.status, "initiation")
    except ProviderError as e:
        attempt.status, attempt.error_code, attempt.error_message = FAILED, e.code, str(e)[:255]
        order.failure_reason = "Erreur technique : " + str(e)[:200]
        _transition(db, order, FAILED, "initiation")
    audit(db, user, "payment.create", "payment_order", order.reference,
          f"{operator} {order.amount_xaf} XAF env={s.payment_env}")
    db.commit()
    return order, False


def _transition(db: Session, order: PaymentOrder, new: str, source: str) -> bool:
    if new == order.status:
        return False
    if new not in TRANSITIONS.get(order.status, set()):
        return False  # état final : on ignore (notifications tardives ou rejouées)
    _record_event(db, order, order.provider, f"{order.reference}:{order.status}->{new}",
                  "transition", {"from": order.status, "to": new, "source": source})
    order.status = new
    order.updated_at = utcnow()
    return True


def apply_status(db: Session, s: Settings, order: PaymentOrder, attempt: PaymentAttempt,
                 res: StatusResult, verified_via: str) -> None:
    """Applique un statut VÉRIFIÉ auprès du prestataire (jamais un statut venu du frontend)."""
    if res.status == CONFIRMED:
        if res.amount is not None:
            expected_currency = s.mtn_currency if order.provider == "mtn_momo" else "XAF"
            try:
                amount_ok = int(float(res.amount)) == order.amount_xaf
            except ValueError:
                amount_ok = False
            if not amount_ok or (res.currency and res.currency != expected_currency):
                order.anomaly = f"Montant/devise incohérents : {res.amount} {res.currency}"
                audit(db, None, "payment.anomaly", "payment_order", order.reference, order.anomaly)
                return  # pas de confirmation, contrôle manuel requis
        if _transition(db, order, CONFIRMED, verified_via):
            attempt.status = CONFIRMED
            order.confirmed_at = utcnow()
            db.add(PaymentTransaction(order_id=order.id, attempt_id=attempt.id,
                                      provider=order.provider,
                                      provider_transaction_id=res.provider_transaction_id,
                                      amount_xaf=order.amount_xaf, currency=order.currency,
                                      verified_via=verified_via))
    elif res.status in (FAILED, EXPIRED):
        if _transition(db, order, res.status, verified_via):
            attempt.status = res.status
            order.failure_reason = res.reason
    elif res.status == PENDING:
        _transition(db, order, PENDING, verified_via)


def refresh_order(db: Session, s: Settings, order: PaymentOrder) -> PaymentOrder:
    if order.status in FINAL_STATES:
        return order
    if order.environment != s.payment_env:
        raise HTTPException(409, "Opération d'un autre environnement : consultation seule.")
    attempt = order.attempts[-1]
    provider = get_provider(order.provider, s)
    try:
        res = provider.check_status(provider_reference=attempt.provider_reference,
                                    scenario=attempt.sim_scenario,
                                    created_at_epoch=_epoch(attempt.created_at))
        apply_status(db, s, order, attempt, res,
                     "simulation" if s.is_simulation else "status_api")
    except ProviderError as e:
        attempt.error_code, attempt.error_message = e.code, str(e)[:255]
    # Expiration locale uniquement après une vérification qui n'a pas confirmé le paiement
    if order.status in (CREATED, INITIATED, PENDING) and order.expires_at <= utcnow():
        _transition(db, order, EXPIRED, "ttl")
        order.failure_reason = order.failure_reason or "Délai de validation dépassé"
    db.commit()
    return order


def _epoch(dt) -> float:
    from datetime import timezone
    return dt.replace(tzinfo=timezone.utc).timestamp()


# ------------------------------------------------------------------ notifications serveur
def sign_simulation_payload(raw: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def handle_simulation_webhook(db: Session, s: Settings, raw: bytes, signature: str | None) -> dict:
    expected = sign_simulation_payload(raw, s.sim_webhook_secret)
    valid = bool(signature) and hmac.compare_digest(expected, signature)
    if not valid:
        raise HTTPException(401, "Signature de notification invalide.")
    data = json.loads(raw)
    attempt = db.scalar(select(PaymentAttempt).where(
        PaymentAttempt.provider_reference == data.get("provider_reference")))
    if attempt is None:
        raise HTTPException(404, "Transaction inconnue.")
    order = attempt.order
    if not _record_event(db, order, "simulation", f"webhook:{data.get('event_id')}", "webhook",
                         data, signature_valid=True):
        db.commit()
        return {"status": "deja_traite", "reference": order.reference}
    res = StatusResult(status=data.get("status", PENDING), amount=str(data.get("amount")),
                       currency=data.get("currency", "XAF"),
                       provider_transaction_id=data.get("transaction_id"))
    apply_status(db, s, order, attempt, res, "webhook_signe")
    db.commit()
    return {"status": "traite", "reference": order.reference, "order_status": order.status}


def handle_mtn_callback(db: Session, s: Settings, data: dict) -> dict:
    """Le callback MTN n'est pas authentifié : il déclenche une vérification par l'API de statut."""
    order = db.scalar(select(PaymentOrder).where(PaymentOrder.reference == data.get("externalId")))
    if order is None or order.provider != "mtn_momo":
        raise HTTPException(404, "Transaction inconnue.")
    key = f"callback:{data.get('financialTransactionId') or data.get('externalId')}:{data.get('status')}"
    if not _record_event(db, order, "mtn_momo", key, "webhook", data, signature_valid=None):
        db.commit()
        return {"status": "deja_traite"}
    refresh_order(db, s, order)
    return {"status": "verifie", "order_status": order.status}
