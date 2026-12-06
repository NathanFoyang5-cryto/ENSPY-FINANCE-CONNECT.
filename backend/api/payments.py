from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.core.security import consume_pin_token, get_current_user, has_perm, require
from backend.db import get_db
from backend.models import FeeCatalog, FinancialService, PaymentOrder, PaymentTransaction, User
from backend.payment_providers.simulation import SCENARIOS
from backend.schemas import PaymentCreate
from backend.services import payments as svc
from backend.services.receipts import build_receipt

router = APIRouter(tags=["Services et paiements"])
TARIFF_LABELS = {"officiel": "Tarif officiel", "demonstration": "Montant de démonstration (non officiel)",
                 "a_valider": "Tarif à valider par l'établissement"}
PROC_LABELS = {"confirme": "Procédure confirmée", "a_verifier": "Procédure à vérifier",
               "innovation": "Fonctionnalité proposée (innovation)"}


def order_out(o: PaymentOrder, db: Session) -> dict:
    tx = db.scalar(select(PaymentTransaction).where(PaymentTransaction.order_id == o.id))
    return {"reference": o.reference, "service": o.fee.service.label, "service_code": o.fee.service.code,
            "academic_year": o.fee.academic_year, "amount_xaf": o.amount_xaf, "currency": o.currency,
            "operator": o.provider, "msisdn": svc.mask_msisdn(o.msisdn), "status": o.status,
            "status_label": svc.STATUS_LABELS.get(o.status, o.status),
            "failure_reason": o.failure_reason, "anomaly": o.anomaly, "environment": o.environment,
            "created_at": o.created_at.isoformat(), "expires_at": o.expires_at.isoformat(),
            "confirmed_at": o.confirmed_at.isoformat() if o.confirmed_at else None,
            "transaction_id": tx.provider_transaction_id if tx else None,
            "reconciled": bool(tx and tx.reconciled), "receipt_available": o.status == "CONFIRMED",
            "scenario": o.attempts[-1].sim_scenario if o.attempts else None,
            "payer": {"full_name": o.user.full_name, "matricule": o.user.matricule}}


def _get_order(db: Session, ref: str, user: User) -> PaymentOrder:
    o = db.scalar(select(PaymentOrder).where(PaymentOrder.reference == ref))
    if o is None or (o.user_id != user.id and not has_perm(user, "view_transactions")):
        raise HTTPException(404, "Opération introuvable.")  # 404 : ne révèle pas l'existence
    return o


@router.get("/catalog")
def catalog(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    aud = {"student": "student", "teacher": "teacher"}.get(user.role)
    q = select(FinancialService).where(FinancialService.active.is_(True))
    out = []
    for s in db.scalars(q.order_by(FinancialService.category, FinancialService.label)):
        if aud and s.audience not in ("all", aud):
            continue
        fees = [{"fee_id": f.id, "academic_year": f.academic_year, "amount_xaf": f.amount_xaf,
                 "tariff_status": f.tariff_status, "tariff_label": TARIFF_LABELS[f.tariff_status],
                 "source_reference": f.source_reference} for f in s.fees if f.active]
        out.append({"id": s.id, "code": s.code, "label": s.label, "category": s.category,
                    "audience": s.audience, "description": s.description,
                    "procedure_status": s.procedure_status,
                    "procedure_label": PROC_LABELS[s.procedure_status],
                    "is_payable": s.is_payable, "fees": fees})
    return out


@router.get("/payments/scenarios")
def scenarios():
    if not settings.is_simulation:
        return {}
    return SCENARIOS


@router.post("/payments/orders", status_code=201)
def create_payment(body: PaymentCreate, response: Response, user: User = Depends(require("pay")),
                   db: Session = Depends(get_db)):
    # Le code de paiement confirme que c'est bien le titulaire. Un simple rejeu de la même demande
    # (même clé d'idempotence) renvoie l'ordre existant sans nouveau code.
    replay = db.scalar(select(PaymentOrder).where(PaymentOrder.user_id == user.id,
                                                  PaymentOrder.idempotency_key == body.idempotency_key))
    if replay is None:
        consume_pin_token(user, body.pin_token)
    order, replayed = svc.create_order(db, settings, user, body.fee_id, body.operator, body.msisdn,
                                       body.idempotency_key, body.scenario)
    if replayed:
        response.status_code = 200
    return order_out(order, db) | {"idempotent_replay": replayed}


@router.get("/payments/orders")
def my_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(PaymentOrder).where(PaymentOrder.user_id == user.id,
                                   PaymentOrder.environment == settings.payment_env)
    return [order_out(o, db) for o in db.scalars(q.order_by(PaymentOrder.id.desc()))]


@router.get("/payments/orders/{ref}")
def get_order(ref: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return order_out(_get_order(db, ref, user), db)


@router.post("/payments/orders/{ref}/refresh")
def refresh(ref: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    o = _get_order(db, ref, user)
    return order_out(svc.refresh_order(db, settings, o), db)


@router.get("/payments/orders/{ref}/receipt")
def receipt(ref: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    o = _get_order(db, ref, user)
    if o.status != "CONFIRMED":
        raise HTTPException(409, "Reçu disponible uniquement pour un paiement confirmé.")
    tx = db.scalar(select(PaymentTransaction).where(PaymentTransaction.order_id == o.id))
    pdf = build_receipt(o, tx.provider_transaction_id if tx else None)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="recu_{o.reference}.pdf"'})


# --------------------------------------------------------------- notifications serveur à serveur
@router.post("/webhooks/simulation", tags=["Notifications"])
async def simulation_webhook(request: Request, x_sim_signature: str | None = Header(default=None),
                             db: Session = Depends(get_db)):
    if not settings.is_simulation:
        raise HTTPException(404, "Indisponible.")
    return svc.handle_simulation_webhook(db, settings, await request.body(), x_sim_signature)


@router.post("/webhooks/mtn", tags=["Notifications"])
async def mtn_callback(request: Request, db: Session = Depends(get_db)):
    if settings.is_simulation:
        raise HTTPException(404, "Indisponible en simulation.")
    return svc.handle_mtn_callback(db, settings, await request.json())
