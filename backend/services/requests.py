"""Guichet virtuel : demandes, statuts et historique."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.core.security import audit
from backend.models import RequestStatusHistory, ServiceRequest, User, utcnow
from backend.services.payments import new_reference

# code : (libellé, public concerné)
REQUEST_CATEGORIES = {
    "verification_paiement": ("Vérification de paiement", "all"),
    "demande_recu": ("Demande de reçu", "all"),
    "reclamation": ("Réclamation financière", "all"),
    "information": ("Demande d'information", "all"),
    "remboursement": ("Demande de remboursement", "all"),
    "document_frais": ("Document associé à des frais", "student"),
    "frais_mission": ("Frais de mission", "teacher"),
    "frais_deplacement": ("Frais de déplacement", "teacher"),
    "vacations": ("Indemnités et vacations", "teacher"),
    "assistance": ("Assistance", "all"),
}
STATUS_LABELS = {"SUBMITTED": "Soumise", "IN_PROGRESS": "En cours",
                 "INFO_REQUESTED": "Complément demandé", "DONE": "Traitée", "REJECTED": "Rejetée"}
TRANSITIONS = {
    "SUBMITTED": {"IN_PROGRESS", "REJECTED"},
    "IN_PROGRESS": {"INFO_REQUESTED", "DONE", "REJECTED"},
    "INFO_REQUESTED": {"IN_PROGRESS", "REJECTED"},
    "DONE": set(), "REJECTED": set(),
}


def categories_for(role: str) -> dict:
    aud = {"student": "student", "teacher": "teacher"}.get(role)
    return {k: v[0] for k, v in REQUEST_CATEGORIES.items() if v[1] in ("all", aud)}


def create_request(db: Session, env: str, user: User, category: str, subject: str,
                   description: str, related_order_ref: str | None, amount: int | None) -> ServiceRequest:
    if category not in categories_for(user.role):
        raise HTTPException(422, "Catégorie non disponible pour votre profil.")
    req = ServiceRequest(reference=new_reference("DEM", env), requester_id=user.id,
                         category=category, subject=subject.strip(), description=description.strip(),
                         related_order_ref=related_order_ref, amount_claimed_xaf=amount)
    db.add(req)
    db.flush()
    db.add(RequestStatusHistory(request_id=req.id, old_status=None, new_status="SUBMITTED",
                                comment="Demande déposée", actor_id=user.id))
    audit(db, user, "request.create", "service_request", req.reference, category)
    db.commit()
    return req


def change_status(db: Session, actor: User, req: ServiceRequest, new_status: str, comment: str) -> None:
    if new_status not in TRANSITIONS.get(req.status, set()):
        raise HTTPException(409, f"Transition impossible : {STATUS_LABELS[req.status]} vers "
                                 f"{STATUS_LABELS.get(new_status, new_status)}.")
    if new_status in ("INFO_REQUESTED", "REJECTED") and not comment.strip():
        raise HTTPException(422, "Un commentaire est obligatoire pour ce statut.")
    db.add(RequestStatusHistory(request_id=req.id, old_status=req.status, new_status=new_status,
                                comment=comment, actor_id=actor.id))
    req.status = new_status
    req.assigned_to = actor.id if actor.id != req.requester_id else req.assigned_to
    if new_status in ("DONE", "REJECTED"):
        req.closed_at = utcnow()
    audit(db, actor, "request.status", "service_request", req.reference, new_status)
    db.commit()
