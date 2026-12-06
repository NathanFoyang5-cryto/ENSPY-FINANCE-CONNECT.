import hashlib

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.core.security import audit, get_current_user, has_perm, require
from backend.db import get_db
from backend.models import RequestAttachment, ServiceRequest, User
from backend.schemas import Complement, RequestCreate
from backend.services import requests as svc

router = APIRouter(tags=["Guichet virtuel"])
ALLOWED_TYPES = {"application/pdf": b"%PDF", "image/png": b"\x89PNG", "image/jpeg": b"\xff\xd8\xff"}


def request_out(r: ServiceRequest, with_requester: bool = False) -> dict:
    d = {"reference": r.reference, "category": r.category,
         "category_label": svc.REQUEST_CATEGORIES[r.category][0], "subject": r.subject,
         "description": r.description, "related_order_ref": r.related_order_ref,
         "amount_claimed_xaf": r.amount_claimed_xaf, "status": r.status,
         "status_label": svc.STATUS_LABELS[r.status], "created_at": r.created_at.isoformat(),
         "updated_at": r.updated_at.isoformat(),
         "closed_at": r.closed_at.isoformat() if r.closed_at else None,
         "history": [{"old": h.old_status, "new": h.new_status,
                      "label": svc.STATUS_LABELS[h.new_status], "comment": h.comment,
                      "at": h.created_at.isoformat()} for h in r.history],
         "attachments": [{"id": a.id, "filename": a.filename, "size": a.size} for a in r.attachments]}
    if with_requester:
        d["requester"] = {"full_name": r.requester.full_name, "matricule": r.requester.matricule,
                          "role": r.requester.role}
    return d


def _get(db: Session, ref: str, user: User) -> ServiceRequest:
    r = db.scalar(select(ServiceRequest).where(ServiceRequest.reference == ref))
    if r is None or (r.requester_id != user.id and not has_perm(user, "view_requests")):
        raise HTTPException(404, "Demande introuvable.")
    return r


@router.get("/requests/categories")
def categories(user: User = Depends(get_current_user)):
    return svc.categories_for(user.role)


@router.post("/requests", status_code=201)
def create(body: RequestCreate, user: User = Depends(require("own_requests")),
           db: Session = Depends(get_db)):
    r = svc.create_request(db, settings.payment_env, user, body.category, body.subject,
                           body.description, body.related_order_ref, body.amount_claimed_xaf)
    return request_out(r)


@router.get("/requests")
def mine(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(ServiceRequest).where(ServiceRequest.requester_id == user.id)
    return [request_out(r) for r in db.scalars(q.order_by(ServiceRequest.id.desc()))]


@router.get("/requests/{ref}")
def detail(ref: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = _get(db, ref, user)
    return request_out(r, with_requester=has_perm(user, "view_requests"))


@router.post("/requests/{ref}/complement")
def complement(ref: str, body: Complement, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    r = _get(db, ref, user)
    if r.requester_id != user.id or r.status != "INFO_REQUESTED":
        raise HTTPException(409, "Aucun complément n'est attendu sur cette demande.")
    svc.change_status(db, user, r, "IN_PROGRESS", "Complément de l'usager : " + body.comment)
    return request_out(r)


@router.post("/requests/{ref}/attachments", status_code=201)
async def upload(ref: str, file: UploadFile = File(...), user: User = Depends(require("upload")),
                 db: Session = Depends(get_db)):
    r = _get(db, ref, user)
    if r.requester_id != user.id or r.status in ("DONE", "REJECTED"):
        raise HTTPException(409, "Ajout de pièce impossible sur cette demande.")
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(413, "Fichier trop volumineux (2 Mo maximum).")
    magic = ALLOWED_TYPES.get(file.content_type or "")
    if magic is None or not data.startswith(magic):  # vérifie le contenu réel du fichier
        raise HTTPException(415, "Formats acceptés : PDF, PNG, JPEG.")
    name = "".join(ch for ch in (file.filename or "piece") if ch.isalnum() or ch in "._-")[:150]
    att = RequestAttachment(request_id=r.id, filename=name or "piece", content_type=file.content_type,
                            size=len(data), sha256=hashlib.sha256(data).hexdigest(), data=data,
                            uploaded_by=user.id)
    db.add(att)
    audit(db, user, "request.attachment", "service_request", r.reference, name)
    db.commit()
    return {"id": att.id, "filename": att.filename, "size": att.size}


@router.get("/requests/{ref}/attachments/{att_id}")
def download(ref: str, att_id: int, user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    r = _get(db, ref, user)
    att = db.get(RequestAttachment, att_id)
    if att is None or att.request_id != r.id:
        raise HTTPException(404, "Pièce introuvable.")
    return Response(att.data, media_type=att.content_type,
                    headers={"Content-Disposition": f'attachment; filename="{att.filename}"'})
