import io
import math
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from analytics import statistics as st
from backend.api.payments import order_out
from backend.api.requests import request_out
from backend.api.survey import responses_dataframe
from backend.core.config import settings
from backend.core.security import ONLINE_MINUTES, audit, hash_password, require, validate_password_strength
from backend.db import get_db
from backend.models import (AuditLog, FeeCatalog, FinancialService, PaymentOrder,
                            PaymentTransaction, ServiceRequest, SurveyResponse, UsageMetric, User,
                            UserSession, utcnow)
from backend.schemas import FeeUpsert, StatusChange, UserCreate
from backend.services import payments as pay_svc
from backend.services import requests as req_svc

router = APIRouter(prefix="/admin", tags=["Administration"])


def _clean(obj):
    """Remplace NaN par None pour une sérialisation JSON valide."""
    if isinstance(obj, float) and math.isnan(obj):
        return None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    return obj


# ------------------------------------------------------------------ transactions
@router.get("/transactions")
def transactions(status: str | None = None, operator: str | None = None,
                 user: User = Depends(require("view_transactions")), db: Session = Depends(get_db)):
    q = select(PaymentOrder).where(PaymentOrder.environment == settings.payment_env)
    if status:
        q = q.where(PaymentOrder.status == status)
    if operator:
        q = q.where(PaymentOrder.provider == operator)
    return [order_out(o, db) for o in db.scalars(q.order_by(PaymentOrder.id.desc()).limit(1000))]


@router.post("/transactions/{ref}/verify")
def verify(ref: str, request: Request, user: User = Depends(require("verify_payments")),
           db: Session = Depends(get_db)):
    o = db.scalar(select(PaymentOrder).where(PaymentOrder.reference == ref))
    if o is None:
        raise HTTPException(404, "Opération introuvable.")
    pay_svc.refresh_order(db, settings, o)
    audit(db, user, "payment.verify", "payment_order", ref, o.status, request)
    db.commit()
    return order_out(o, db)


@router.post("/transactions/{ref}/reconcile")
def reconcile(ref: str, request: Request, user: User = Depends(require("reconcile")),
              db: Session = Depends(get_db)):
    o = db.scalar(select(PaymentOrder).where(PaymentOrder.reference == ref))
    tx = db.scalar(select(PaymentTransaction).where(PaymentTransaction.order_id == o.id)) if o else None
    if tx is None:
        raise HTTPException(409, "Seules les transactions confirmées se rapprochent.")
    if not tx.reconciled:
        tx.reconciled, tx.reconciled_at, tx.reconciled_by = True, utcnow(), user.id
        audit(db, user, "payment.reconcile", "payment_order", ref, request=request)
        db.commit()
    return order_out(o, db)


@router.get("/kpis")
def kpis(user: User = Depends(require("finance_kpis")), db: Session = Depends(get_db)):
    env = settings.payment_env
    by_status = dict(db.execute(select(PaymentOrder.status, func.count()).where(
        PaymentOrder.environment == env).group_by(PaymentOrder.status)).all())
    by_op = [{"operator": op, "n": n, "montant": int(m or 0)} for op, n, m in db.execute(
        select(PaymentOrder.provider, func.count(), func.sum(PaymentOrder.amount_xaf))
        .where(PaymentOrder.environment == env, PaymentOrder.status == "CONFIRMED")
        .group_by(PaymentOrder.provider)).all()]
    total = db.scalar(select(func.sum(PaymentOrder.amount_xaf)).where(
        PaymentOrder.environment == env, PaymentOrder.status == "CONFIRMED")) or 0
    unrec = db.scalar(select(func.count()).select_from(PaymentTransaction).join(PaymentOrder).where(
        PaymentOrder.environment == env, PaymentTransaction.reconciled.is_(False))) or 0
    req_status = dict(db.execute(select(ServiceRequest.status, func.count())
                                 .group_by(ServiceRequest.status)).all())
    return {"environment": env, "orders_by_status": by_status, "confirmed_by_operator": by_op,
            "total_confirmed_xaf": int(total), "unreconciled": unrec, "requests_by_status": req_status}


# ------------------------------------------------------------------ catalogue
@router.get("/catalog/fees")
def list_fees(user: User = Depends(require("manage_catalog")), db: Session = Depends(get_db)):
    return [{"fee_id": f.id, "service_id": f.service_id, "service": f.service.label,
             "academic_year": f.academic_year, "amount_xaf": f.amount_xaf,
             "tariff_status": f.tariff_status, "source_reference": f.source_reference,
             "active": f.active} for f in db.scalars(select(FeeCatalog).order_by(FeeCatalog.id))]


@router.get("/catalog/services")
def list_services(user: User = Depends(require("manage_catalog")), db: Session = Depends(get_db)):
    return [{"id": s.id, "label": s.label, "is_payable": s.is_payable}
            for s in db.scalars(select(FinancialService).order_by(FinancialService.label))]


@router.post("/catalog/fees", status_code=201)
def upsert_fee(body: FeeUpsert, request: Request, user: User = Depends(require("manage_catalog")),
               db: Session = Depends(get_db)):
    if db.get(FinancialService, body.service_id) is None:
        raise HTTPException(404, "Service inconnu.")
    if body.tariff_status == "officiel" and not (body.source_reference or "").strip():
        raise HTTPException(422, "Un tarif officiel exige la référence du texte qui le fixe.")
    for old in db.scalars(select(FeeCatalog).where(FeeCatalog.service_id == body.service_id,
                                                   FeeCatalog.academic_year == body.academic_year,
                                                   FeeCatalog.active.is_(True))):
        old.active = False  # historique conservé
    fee = FeeCatalog(service_id=body.service_id, academic_year=body.academic_year,
                     amount_xaf=body.amount_xaf, tariff_status=body.tariff_status,
                     source_reference=body.source_reference,
                     validated_by=user.id if body.tariff_status == "officiel" else None,
                     validated_at=utcnow() if body.tariff_status == "officiel" else None)
    db.add(fee)
    db.flush()
    audit(db, user, "catalog.fee", "fee_catalog", str(fee.id),
          f"{body.amount_xaf} XAF {body.tariff_status}", request)
    db.commit()
    return {"fee_id": fee.id}


# ------------------------------------------------------------------ demandes
@router.get("/requests")
def all_requests(status: str | None = None, user: User = Depends(require("view_requests")),
                 db: Session = Depends(get_db)):
    q = select(ServiceRequest)
    if status:
        q = q.where(ServiceRequest.status == status)
    return [request_out(r, with_requester=True)
            for r in db.scalars(q.order_by(ServiceRequest.id.desc()).limit(1000))]


@router.post("/requests/{ref}/status")
def set_status(ref: str, body: StatusChange, user: User = Depends(require("process_requests")),
               db: Session = Depends(get_db)):
    r = db.scalar(select(ServiceRequest).where(ServiceRequest.reference == ref))
    if r is None:
        raise HTTPException(404, "Demande introuvable.")
    req_svc.change_status(db, user, r, body.new_status, body.comment)
    return request_out(r, with_requester=True)


# ------------------------------------------------------------------ enquête (anonyme)
@router.get("/survey/responses")
def survey_responses(include_synthetic: bool = Query(False),
                     user: User = Depends(require("survey_stats")), db: Session = Depends(get_db)):
    df = responses_dataframe(db, include_synthetic)
    return _clean(df.astype(object).where(df.notna(), None).to_dict(orient="records"))


@router.get("/survey/stats")
def survey_stats(include_synthetic: bool = Query(False),
                 user: User = Depends(require("survey_stats")), db: Session = Depends(get_db)):
    df = responses_dataframe(db, include_synthetic)
    if df.empty:
        return {"summary": {"n": 0}, "groups": [], "data_origin": "aucune donnée"}
    real = int((~df["is_synthetic"].astype(bool)).sum())
    return _clean({"summary": st.summary(df), "groups": st.compare_groups(df),
                   "real_responses": real, "synthetic_responses": int(len(df) - real),
                   "simulation_only": int((df["environment"] == "simulation").sum())})


@router.get("/survey/export.csv")
def export_csv(request: Request, include_synthetic: bool = Query(False),
               user: User = Depends(require("survey_export")), db: Session = Depends(get_db)):
    df = st.add_dimension_scores(responses_dataframe(db, include_synthetic))
    buf = io.StringIO()
    df.to_csv(buf, index=False, sep=";")
    audit(db, user, "survey.export", "survey_responses", None,
          f"n={len(df)} synthetiques_inclus={include_synthetic}", request)
    db.commit()
    return Response(buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="enquete_enspy.csv"'})


@router.get("/metrics")
def usage_metrics(include_synthetic: bool = Query(False),
                  user: User = Depends(require("usage_metrics")), db: Session = Depends(get_db)):
    q = select(UsageMetric)
    if not include_synthetic:
        q = q.where(UsageMetric.is_synthetic.is_(False))
    return [{"metric": m.metric, "duration_ms": m.duration_ms, "steps": m.steps, "errors": m.errors,
             "success": m.success, "environment": m.environment, "is_synthetic": m.is_synthetic,
             "created_at": m.created_at.isoformat(),
             "origine": "données de simulation" if m.environment == "simulation" else "mesure observée"}
            for m in db.scalars(q.order_by(UsageMetric.id.desc()).limit(5000))]


@router.delete("/synthetic")
def purge_synthetic(request: Request, user: User = Depends(require("manage_synthetic")),
                    db: Session = Depends(get_db)):
    n = 0
    for r in db.scalars(select(SurveyResponse).where(SurveyResponse.is_synthetic.is_(True))):
        db.delete(r)
        n += 1
    m = db.execute(delete(UsageMetric).where(UsageMetric.is_synthetic.is_(True))).rowcount
    audit(db, user, "synthetic.purge", "survey_responses", None, f"reponses={n} metriques={m}", request)
    db.commit()
    return {"deleted_responses": n, "deleted_metrics": m}


# ------------------------------------------------------------------ utilisateurs et audit
@router.get("/users")
def users(user: User = Depends(require("manage_users")), db: Session = Depends(get_db)):
    return [{"id": u.id, "matricule": u.matricule, "full_name": u.full_name, "email": u.email,
             "role": u.role, "is_active": u.is_active} for u in db.scalars(select(User).order_by(User.id))]


@router.post("/users", status_code=201)
def create_user(body: UserCreate, request: Request, user: User = Depends(require("manage_users")),
                db: Session = Depends(get_db)):
    validate_password_strength(body.password)
    u = User(matricule=body.matricule, full_name=body.full_name, email=body.email.lower(),
             password_hash=hash_password(body.password), role=body.role, department=body.department)
    db.add(u)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Matricule ou adresse déjà utilisés.")
    audit(db, user, "user.create", "user", str(u.id), body.role, request)
    db.commit()
    return {"id": u.id}


@router.post("/users/{uid}/toggle")
def toggle_user(uid: int, request: Request, user: User = Depends(require("manage_users")),
                db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if u is None or u.id == user.id:
        raise HTTPException(409, "Opération impossible.")
    u.is_active = not u.is_active
    if not u.is_active:  # un compte désactivé perd aussi ses sessions ouvertes
        for sess in db.scalars(select(UserSession).where(UserSession.user_id == u.id, UserSession.active.is_(True))):
            sess.active, sess.ended_at, sess.closed_by = False, utcnow(), "administrateur"
    audit(db, user, "user.toggle", "user", str(uid), str(u.is_active), request)
    db.commit()
    return {"id": u.id, "is_active": u.is_active}


# ------------------------------------------------------------------ comptes et sessions
def _online(sess: UserSession) -> bool:
    return sess.active and (utcnow() - sess.last_seen).total_seconds() < ONLINE_MINUTES * 60


def _session_out(sess: UserSession) -> dict:
    end = sess.ended_at or sess.last_seen
    state = ("En ligne" if _online(sess) else "Fermée par l'administrateur" if sess.closed_by == "administrateur"
             else "Déconnectée" if sess.ended_at else "Inactive")
    return {"id": sess.id, "user_id": sess.user_id, "full_name": sess.user.full_name, "email": sess.user.email,
            "role": sess.user.role, "device": f"{sess.device_type} · {sess.os} · {sess.browser}",
            "started_at": sess.started_at.isoformat(), "last_seen": sess.last_seen.isoformat(),
            "ended_at": sess.ended_at.isoformat() if sess.ended_at else None,
            "duration_min": round((end - sess.started_at).total_seconds() / 60, 1),
            "online": _online(sess), "state": state}


@router.get("/accounts")
def accounts_activity(user: User = Depends(require("manage_users")), db: Session = Depends(get_db)):
    """Tous les comptes créés, avec leur activité de connexion."""
    out = []
    for u in db.scalars(select(User).order_by(User.created_at.desc())):
        ses = list(db.scalars(select(UserSession).where(UserSession.user_id == u.id)
                              .order_by(UserSession.started_at.desc())))
        out.append({"id": u.id, "full_name": u.full_name, "matricule": u.matricule, "email": u.email,
                    "role": u.role, "department": u.department, "created_via": u.created_via,
                    "created_at": u.created_at.isoformat(), "is_active": u.is_active,
                    "last_login": ses[0].started_at.isoformat() if ses else None,
                    "logins": len(ses), "online": any(_online(x) for x in ses),
                    "devices": sorted({f"{x.device_type} {x.os}" for x in ses})})
    return out


@router.get("/sessions")
def sessions(user_id: int | None = None, limit: int = Query(300, le=1000),
             user: User = Depends(require("manage_users")), db: Session = Depends(get_db)):
    q = select(UserSession).order_by(UserSession.started_at.desc())
    if user_id:
        q = q.where(UserSession.user_id == user_id)
    rows = [_session_out(x) for x in db.scalars(q.limit(limit))]
    since = utcnow() - timedelta(hours=24)
    fails = list(db.scalars(select(AuditLog).where(AuditLog.action == "auth.failed", AuditLog.created_at >= since)
                            .order_by(AuditLog.created_at.desc())))
    per_mail: dict[str, int] = {}
    for f in fails:
        per_mail[f.entity_id] = per_mail.get(f.entity_id, 0) + 1
    online = [r for r in (_session_out(x) for x in db.scalars(select(UserSession).where(UserSession.active.is_(True)))) if r["online"]]
    per_user: dict[int, list] = {}
    for r in online:
        per_user.setdefault(r["user_id"], []).append(r)
    alerts = [f"{n} échecs de mot de passe en 24 h pour {m}" for m, n in per_mail.items() if n >= 3]
    alerts += [f"{v[0]['full_name']} est connecté(e) sur {len(v)} appareils en même temps"
               for v in per_user.values() if len(v) > 1]
    return {"online": online, "history": rows, "alerts": alerts,
            "failed_logins": [{"at": f.created_at.isoformat(), "email": f.entity_id, "ip": f.ip} for f in fails[:50]],
            "kpis": {"online": len(online),
                     "logins_24h": db.scalar(select(func.count()).select_from(UserSession).where(UserSession.started_at >= since)),
                     "registered": db.scalar(select(func.count()).select_from(User).where(User.created_via == "inscription")),
                     "failed_24h": len(fails)}}


@router.post("/sessions/{sid}/close")
def close_session(sid: str, request: Request, user: User = Depends(require("manage_users")),
                  db: Session = Depends(get_db)):
    sess = db.get(UserSession, sid)
    if sess is None:
        raise HTTPException(404, "Session introuvable.")
    if sess.id == user.current_session_id:
        raise HTTPException(409, "Utilisez « Se déconnecter » pour votre propre session.")
    if sess.active:
        sess.active, sess.ended_at, sess.closed_by = False, utcnow(), "administrateur"
        audit(db, user, "session.close", "user_session", sid,
              f"{sess.user.email} · {sess.device_type} {sess.os}", request)
        db.commit()
    return _session_out(sess)


@router.get("/audit")
def audit_logs(user: User = Depends(require("view_audit")), db: Session = Depends(get_db)):
    return [{"at": a.created_at.isoformat(), "actor_id": a.actor_id, "action": a.action,
             "entity": a.entity, "entity_id": a.entity_id, "details": a.details, "ip": a.ip}
            for a in db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(500))]
