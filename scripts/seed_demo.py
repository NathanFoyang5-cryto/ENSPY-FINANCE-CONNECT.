"""Données de démonstration (fictives) pour l'environnement de simulation.

Usage :
  python -m scripts.seed_demo              # comptes, catalogue, opérations et 150 réponses synthétiques
  python -m scripts.seed_demo --no-synthetic
  python -m scripts.seed_demo --purge-synthetic
"""
from __future__ import annotations

import argparse
import random
import sys
import uuid
from datetime import date, timedelta

import numpy as np
from sqlalchemy import delete, select

from backend.core.config import settings
from backend.db import SessionLocal, create_schema, init_engine
from backend.models import (FeeCatalog, FinancialService, PaymentAttempt, PaymentOrder,
                            PaymentTransaction, RequestStatusHistory, ServiceRequest, SurveyAnswer,
                            SurveyResponse, UsageMetric, User, utcnow)
from backend.core.security import hash_password
from backend.services.survey import DIMENSIONS, ITEM_TO_DIMENSION, SURVEY_VERSION

import os

# Sur un site public, définir DEMO_PASSWORD (secret) : le mot de passe n'est alors plus affiché.
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD") or "Demo2026!"
DEMO_PIN = os.getenv("DEMO_PIN") or "24680"  # code de paiement des comptes étudiants de démonstration
USERS = [
    ("ENSPY24A001", "Aïcha Mballa", "etudiant1@demo.enspy.cm", "student", "Génie informatique"),
    ("ENSPY23B014", "Paul Nkodo", "etudiant2@demo.enspy.cm", "student", "Génie civil"),
    ("ENS-0042", "Dr Clarisse Fouda", "enseignant1@demo.enspy.cm", "teacher", "Génie électrique"),
    ("ADM-001", "Admin Technique", "admin.tech@demo.enspy.cm", "admin_tech", None),
    ("ADM-002", "Gestionnaire Financier", "finance@demo.enspy.cm", "finance_manager", None),
    ("ADM-003", "Agent Guichet", "agent@demo.enspy.cm", "request_agent", None),
    ("ADM-004", "Analyste Enquêtes", "analyste@demo.enspy.cm", "survey_analyst", None),
]

# (code, libellé, catégorie, public, statut de procédure, payable, montant de démonstration)
# Les montants ci-dessous sont FICTIFS : ils ne reproduisent aucun tarif officiel.
SERVICES = [
    ("CONCOURS", "Frais de dossier de concours", "Concours", "student", "a_verifier", True, 20000),
    ("INSCRIPTION", "Droits universitaires / inscription", "Scolarité", "student", "a_verifier", True, 50000),
    ("ATTESTATION", "Frais de délivrance d'attestation", "Documents", "student", "a_verifier", True, 2000),
    ("RELEVE", "Frais de relevé de notes", "Documents", "student", "a_verifier", True, 3000),
    ("LABO", "Contribution aux travaux pratiques de laboratoire", "Laboratoires", "student", "innovation", True, 5000),
    ("CONSULT_SITUATION", "Consultation de la situation financière", "Consultation", "all", "innovation", False, None),
    ("REMB_ETUDIANT", "Demande de remboursement (étudiant)", "Remboursements", "student", "a_verifier", False, None),
    ("MISSION", "Dossier de frais de mission", "Enseignants", "teacher", "a_verifier", False, None),
    ("VACATIONS", "Suivi des indemnités et vacations", "Enseignants", "teacher", "a_verifier", False, None),
]


def seed(db, with_synthetic: bool = True, n_synthetic: int = 150, rng_seed: int = 42) -> None:
    if settings.payment_env != "simulation":
        raise SystemExit("Le jeu de démonstration n'est autorisé qu'en environnement de simulation.")
    if db.scalar(select(User).limit(1)):
        print("Base déjà initialisée : seules les réponses synthétiques seront (re)générées.")
    else:
        pwd, pin = hash_password(DEMO_PASSWORD), hash_password(DEMO_PIN)
        for mat, name, email, role, dept in USERS:
            db.add(User(matricule=mat, full_name=name, email=email, password_hash=pwd, role=role,
                        department=dept, is_synthetic=True, created_via="demonstration",
                        payment_pin_hash=pin if role == "student" else None,
                        payment_pin_set_at=utcnow() if role == "student" else None))
        for code, label, cat, aud, proc, payable, amount in SERVICES:
            s = FinancialService(code=code, label=label, category=cat, audience=aud,
                                 procedure_status=proc, is_payable=payable,
                                 description="Service de démonstration. Procédure et montant à "
                                             "confirmer auprès des services financiers de l'ENSPY.")
            db.add(s)
            db.flush()
            if amount:
                db.add(FeeCatalog(service_id=s.id, academic_year="2026-2027", amount_xaf=amount,
                                  tariff_status="demonstration"))
        db.flush()
        _demo_operations(db)
    if with_synthetic:
        generate_synthetic_responses(db, n_synthetic, rng_seed)
    db.commit()


def _demo_operations(db) -> None:
    student = db.scalar(select(User).where(User.email == "etudiant2@demo.enspy.cm"))
    agent = db.scalar(select(User).where(User.role == "request_agent"))
    fee = db.scalar(select(FeeCatalog).join(FinancialService).where(FinancialService.code == "ATTESTATION"))
    now = utcnow()
    for i, (op, status) in enumerate([("mtn_momo", "CONFIRMED"), ("orange_money", "FAILED")]):
        o = PaymentOrder(reference=f"EFC-SIM-DEMO-{i:04d}", user_id=student.id, fee_id=fee.id,
                         amount_xaf=fee.amount_xaf, environment="simulation", provider=op,
                         msisdn="690000004" if op == "orange_money" else "670000004", status=status,
                         idempotency_key=uuid.uuid4().hex, expires_at=now, is_synthetic=True,
                         confirmed_at=now if status == "CONFIRMED" else None,
                         failure_reason=None if status == "CONFIRMED" else "Paiement refusé (simulation)")
        db.add(o)
        db.flush()
        a = PaymentAttempt(order_id=o.id, provider=op, provider_reference=str(uuid.uuid4()),
                           sim_scenario="succes" if status == "CONFIRMED" else "refus", status=status)
        db.add(a)
        db.flush()
        if status == "CONFIRMED":
            db.add(PaymentTransaction(order_id=o.id, attempt_id=a.id, provider=op,
                                      provider_transaction_id="SIMDEMO0001", amount_xaf=o.amount_xaf,
                                      currency="XAF", verified_via="simulation"))
    r = ServiceRequest(reference="DEM-SIM-DEMO-0001", requester_id=student.id,
                       category="reclamation", subject="Paiement débité mais non confirmé",
                       description="Mon compte a été débité mais le portail affiche un échec.",
                       related_order_ref="EFC-SIM-DEMO-0001", status="IN_PROGRESS", is_synthetic=True)
    db.add(r)
    db.flush()
    db.add_all([RequestStatusHistory(request_id=r.id, new_status="SUBMITTED", comment="Demande déposée",
                                     actor_id=student.id),
                RequestStatusHistory(request_id=r.id, old_status="SUBMITTED", new_status="IN_PROGRESS",
                                     comment="Vérification en cours auprès de l'opérateur",
                                     actor_id=agent.id)])


def generate_synthetic_responses(db, n: int = 150, rng_seed: int = 42) -> None:
    """Réponses FICTIVES (is_synthetic=True) servant uniquement à démontrer les tableaux de bord."""
    db.execute(delete(SurveyAnswer).where(SurveyAnswer.response_id.in_(
        select(SurveyResponse.id).where(SurveyResponse.is_synthetic.is_(True)))))
    db.execute(delete(SurveyResponse).where(SurveyResponse.is_synthetic.is_(True)))
    db.execute(delete(UsageMetric).where(UsageMetric.is_synthetic.is_(True)))
    rng = np.random.default_rng(rng_seed)
    random.seed(rng_seed)
    start = date.today() - timedelta(days=60)
    for _ in range(n):
        cat = "etudiant" if rng.random() < 0.75 else "enseignant"
        latent = rng.normal(3.7 if cat == "etudiant" else 3.4, 0.6)  # satisfaction latente
        method = random.choice(["mtn_momo", "orange_money"]) if cat == "etudiant" else "aucun"
        answers = []
        for dim, (_, items) in DIMENSIONS.items():
            if dim == "mobile_money" and method == "aucun":
                continue
            shift = {"confiance": -0.3, "rapidite": 0.2}.get(dim, 0.0)
            for code, _t in items:
                v = int(np.clip(np.rint(latent + shift + rng.normal(0, 0.55)), 1, 5))
                answers.append(SurveyAnswer(item_code=code, dimension=ITEM_TO_DIMENSION[code], value=v))
        score = int(np.clip(np.rint((latent - 1) * 2.5 + rng.normal(0, 0.8)), 0, 10))
        db.add(SurveyResponse(
            survey_version=SURVEY_VERSION, respondent_category=cat,
            service_tested=random.choice(["paiement", "guichet", "consultation"]) if cat == "etudiant"
            else random.choice(["guichet", "remboursement"]),
            environment="simulation", payment_method=method, real_payment_done=False,
            preferred_operator=random.choice(["mtn_momo", "orange_money", "indifferent"]),
            preferred_channel=random.choices(["portail", "guichet", "indifferent"], [6, 2, 2])[0],
            global_score=score, is_synthetic=True,
            difficulties=random.choice(["", "Connexion lente", "Délai de confirmation", "Aucune"]),
            improvements=random.choice(["", "Notifications SMS", "Mode hors ligne", "Plus de services"]),
            submitted_on=start + timedelta(days=int(rng.integers(0, 60))), answers=answers))
        db.add(UsageMetric(session_id=uuid.uuid4().hex, metric="payment_flow",
                           duration_ms=int(max(20_000, rng.normal(95_000, 25_000))),
                           steps=int(rng.integers(6, 10)), errors=int(rng.poisson(0.3)),
                           success=bool(rng.random() < 0.9), environment="simulation",
                           is_synthetic=True))


def purge_synthetic(db) -> None:
    db.execute(delete(SurveyAnswer).where(SurveyAnswer.response_id.in_(
        select(SurveyResponse.id).where(SurveyResponse.is_synthetic.is_(True)))))
    db.execute(delete(SurveyResponse).where(SurveyResponse.is_synthetic.is_(True)))
    db.execute(delete(UsageMetric).where(UsageMetric.is_synthetic.is_(True)))
    db.commit()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--no-synthetic", action="store_true")
    p.add_argument("--purge-synthetic", action="store_true")
    args = p.parse_args()
    init_engine(settings.database_url)
    create_schema(settings.payment_env)
    with SessionLocal() as session:
        if args.purge_synthetic:
            purge_synthetic(session)
            print("Données synthétiques supprimées.")
            sys.exit(0)
        seed(session, with_synthetic=not args.no_synthetic)
    print("Base initialisée." + ("" if os.getenv("DEMO_PASSWORD") else f" Mot de passe des comptes de démonstration : {DEMO_PASSWORD}"))
