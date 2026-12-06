from datetime import date

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.core.security import get_current_user, require
from backend.db import get_db
from backend.models import (PaymentOrder, SurveyAnswer, SurveyParticipation, SurveyResponse,
                            UsageMetric, User)
from backend.schemas import MetricIn, SurveyIn
from backend.services.survey import (DIMENSIONS, ITEM_TO_DIMENSION, OPTIONAL_DIMENSIONS,
                                     SURVEY_VERSION, items_payload)

router = APIRouter(tags=["Enquête"])
REQUIRED_ITEMS = {c for d, (_, items) in DIMENSIONS.items() if d not in OPTIONAL_DIMENSIONS
                  for c, _ in items}


@router.get("/survey/items")
def items():
    return items_payload()


@router.get("/survey/status")
def survey_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    done = db.scalar(select(SurveyParticipation).where(SurveyParticipation.user_id == user.id,
                                                       SurveyParticipation.survey_version == SURVEY_VERSION))
    return {"already_answered": done is not None, "version": SURVEY_VERSION}


@router.post("/survey", status_code=201)
def submit(body: SurveyIn, user: User = Depends(require("survey")), db: Session = Depends(get_db)):
    if not body.consent:
        raise HTTPException(422, "Le consentement éclairé est requis pour participer.")
    expected = {"student": "etudiant", "teacher": "enseignant"}[user.role]
    if body.respondent_category != expected:
        raise HTTPException(422, "Catégorie de répondant incohérente avec votre profil.")
    missing = REQUIRED_ITEMS - set(body.answers)
    if missing:
        raise HTTPException(422, f"Questions obligatoires sans réponse : {sorted(missing)}")
    # Paiement réel uniquement si un paiement confirmé existe en production
    real = settings.payment_env == "production" and db.scalar(
        select(PaymentOrder.id).where(PaymentOrder.user_id == user.id,
                                      PaymentOrder.environment == "production",
                                      PaymentOrder.status == "CONFIRMED")) is not None
    try:
        db.add(SurveyParticipation(user_id=user.id, survey_version=SURVEY_VERSION))
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Vous avez déjà répondu à ce questionnaire. Merci !")
    resp = SurveyResponse(
        survey_version=SURVEY_VERSION, respondent_category=body.respondent_category,
        service_tested=body.service_tested, environment=settings.payment_env,
        payment_method=body.payment_method, real_payment_done=real,
        preferred_operator=body.preferred_operator, preferred_channel=body.preferred_channel,
        global_score=body.global_score, difficulties=body.difficulties.strip(),
        improvements=body.improvements.strip(), is_synthetic=False, submitted_on=date.today(),
        answers=[SurveyAnswer(item_code=c, dimension=ITEM_TO_DIMENSION[c], value=int(v))
                 for c, v in body.answers.items()])
    db.add(resp)
    db.commit()
    return {"message": "Merci ! Vos réponses ont été enregistrées de façon anonyme."}


@router.post("/metrics", status_code=201)
def record_metric(body: MetricIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Aucune clé utilisateur n'est enregistrée : seulement un identifiant de session aléatoire.
    db.add(UsageMetric(session_id=body.session_id, metric=body.metric, duration_ms=body.duration_ms,
                       steps=body.steps, errors=body.errors, success=body.success,
                       environment=settings.payment_env))
    db.commit()
    return {"ok": True}


def responses_dataframe(db: Session, include_synthetic: bool = False) -> pd.DataFrame:
    q = select(SurveyResponse)
    if not include_synthetic:
        q = q.where(SurveyResponse.is_synthetic.is_(False))
    rows = []
    for r in db.scalars(q):
        row = {"response_id": r.id, "respondent_category": r.respondent_category,
               "service_tested": r.service_tested, "environment": r.environment,
               "payment_method": r.payment_method, "real_payment_done": r.real_payment_done,
               "preferred_operator": r.preferred_operator, "preferred_channel": r.preferred_channel,
               "global_score": r.global_score, "difficulties": r.difficulties,
               "improvements": r.improvements, "is_synthetic": r.is_synthetic,
               "submitted_on": r.submitted_on.isoformat()}
        row.update({a.item_code: a.value for a in r.answers})
        rows.append(row)
    cols = list(ITEM_TO_DIMENSION)
    df = pd.DataFrame(rows)
    for c in cols:
        if c not in df.columns:
            df[c] = pd.NA
    return df
