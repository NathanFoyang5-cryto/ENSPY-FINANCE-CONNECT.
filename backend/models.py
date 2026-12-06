"""Modèle relationnel d'ENSPY FINANCE CONNECT.

Trois blocs logiquement séparés :
1. Comptes et catalogue (users, financial_services, fee_catalog)
2. Opérations financières (payment_*, service_requests, ...)
3. Recherche scientifique (survey_*, usage_metrics) : aucune clé vers users
   dans survey_responses, afin que les opinions ne soient pas reliées aux comptes.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer,
                        LargeBinary, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


ROLES = ("student", "teacher", "admin_tech", "finance_manager", "request_agent", "survey_analyst")


class AppMeta(Base):
    __tablename__ = "app_meta"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


# ---------------------------------------------------------------- comptes
class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(f"role IN {ROLES}", name="ck_user_role"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    matricule: Mapped[str] = mapped_column(String(30), unique=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(30))
    department: Mapped[str | None] = mapped_column(String(80))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    created_via: Mapped[str] = mapped_column(String(20), default="administrateur")  # inscription | administrateur | demonstration
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Code de paiement à 5 chiffres, propre au portail (jamais le code secret Mobile Money)
    payment_pin_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payment_pin_set_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    payment_pin_failures: Mapped[int] = mapped_column(Integer, default=0)
    payment_pin_locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    payment_pin_jti: Mapped[str | None] = mapped_column(String(64), nullable=True)  # jeton en cours, à usage unique


# ---------------------------------------------------------------- catalogue
class FinancialService(Base):
    __tablename__ = "financial_services"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    label: Mapped[str] = mapped_column(String(150))
    category: Mapped[str] = mapped_column(String(60))
    audience: Mapped[str] = mapped_column(String(20))  # student | teacher | all
    description: Mapped[str] = mapped_column(Text, default="")
    # confirme | a_verifier | innovation : statut de la procédure (cartographie)
    procedure_status: Mapped[str] = mapped_column(String(20), default="a_verifier")
    is_payable: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    fees: Mapped[list["FeeCatalog"]] = relationship(back_populates="service")


class FeeCatalog(Base):
    __tablename__ = "fee_catalog"
    __table_args__ = (
        CheckConstraint("amount_xaf > 0", name="ck_fee_positive"),
        CheckConstraint("tariff_status IN ('officiel','demonstration','a_valider')", name="ck_fee_status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("financial_services.id"))
    academic_year: Mapped[str] = mapped_column(String(9))
    amount_xaf: Mapped[int] = mapped_column(Integer)  # FCFA : entier, jamais de float
    tariff_status: Mapped[str] = mapped_column(String(20), default="demonstration")
    source_reference: Mapped[str | None] = mapped_column(String(255))  # texte officiel
    validated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    validated_at: Mapped[datetime | None] = mapped_column(DateTime)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    service: Mapped[FinancialService] = relationship(back_populates="fees")


# ---------------------------------------------------------------- paiements
class PaymentOrder(Base):
    __tablename__ = "payment_orders"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_order_idempotency"),
        CheckConstraint("amount_xaf > 0", name="ck_order_positive"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    fee_id: Mapped[int] = mapped_column(ForeignKey("fee_catalog.id"))
    amount_xaf: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="XAF")
    environment: Mapped[str] = mapped_column(String(12))
    provider: Mapped[str] = mapped_column(String(20))
    msisdn: Mapped[str] = mapped_column(String(15))
    status: Mapped[str] = mapped_column(String(12), default="CREATED", index=True)
    failure_reason: Mapped[str | None] = mapped_column(String(255))
    anomaly: Mapped[str | None] = mapped_column(String(255))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime)  # règlement au marchand
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    user: Mapped[User] = relationship()
    fee: Mapped[FeeCatalog] = relationship()
    attempts: Mapped[list["PaymentAttempt"]] = relationship(back_populates="order", order_by="PaymentAttempt.id")


class PaymentAttempt(Base):
    __tablename__ = "payment_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("payment_orders.id"), index=True)
    provider: Mapped[str] = mapped_column(String(20))
    provider_reference: Mapped[str] = mapped_column(String(64), unique=True)  # ex. X-Reference-Id MTN
    sim_scenario: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(12), default="CREATED")
    error_code: Mapped[str | None] = mapped_column(String(50))
    error_message: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    order: Mapped[PaymentOrder] = relationship(back_populates="attempts")


class PaymentTransaction(Base):
    """Écriture confirmée et vérifiée auprès du prestataire (une seule par ordre)."""
    __tablename__ = "payment_transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("payment_orders.id"), unique=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("payment_attempts.id"))
    provider: Mapped[str] = mapped_column(String(20))
    provider_transaction_id: Mapped[str | None] = mapped_column(String(80))
    amount_xaf: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    verified_via: Mapped[str] = mapped_column(String(30))
    confirmed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    reconciled: Mapped[bool] = mapped_column(Boolean, default=False)
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime)
    reconciled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class PaymentEvent(Base):
    """Journal des notifications et changements d'état. La contrainte d'unicité
    (provider, event_key) rend le traitement des notifications idempotent."""
    __tablename__ = "payment_events"
    __table_args__ = (UniqueConstraint("provider", "event_key", name="uq_event_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("payment_orders.id"), index=True)
    provider: Mapped[str] = mapped_column(String(20))
    event_key: Mapped[str] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(30))
    payload: Mapped[str] = mapped_column(Text, default="")
    signature_valid: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- guichet virtuel
class ServiceRequest(Base):
    __tablename__ = "service_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    requester_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    category: Mapped[str] = mapped_column(String(40))
    subject: Mapped[str] = mapped_column(String(150))
    description: Mapped[str] = mapped_column(Text)
    related_order_ref: Mapped[str | None] = mapped_column(String(40))
    amount_claimed_xaf: Mapped[int | None] = mapped_column(Integer)  # informatif, aucun décaissement
    status: Mapped[str] = mapped_column(String(20), default="SUBMITTED", index=True)
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    requester: Mapped[User] = relationship(foreign_keys=[requester_id])
    history: Mapped[list["RequestStatusHistory"]] = relationship(order_by="RequestStatusHistory.id")
    attachments: Mapped[list["RequestAttachment"]] = relationship()


class RequestStatusHistory(Base):
    __tablename__ = "request_status_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("service_requests.id"), index=True)
    old_status: Mapped[str | None] = mapped_column(String(20))
    new_status: Mapped[str] = mapped_column(String(20))
    comment: Mapped[str] = mapped_column(Text, default="")
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RequestAttachment(Base):
    __tablename__ = "request_attachments"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("service_requests.id"), index=True)
    filename: Mapped[str] = mapped_column(String(150))
    content_type: Mapped[str] = mapped_column(String(60))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- recherche (anonyme)
class SurveyParticipation(Base):
    """Empêche les doubles réponses sans relier le compte au contenu des réponses."""
    __tablename__ = "survey_participations"
    __table_args__ = (UniqueConstraint("user_id", "survey_version", name="uq_participation"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    survey_version: Mapped[str] = mapped_column(String(10))


class SurveyResponse(Base):
    __tablename__ = "survey_responses"
    __table_args__ = (CheckConstraint("global_score BETWEEN 0 AND 10", name="ck_global_score"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    survey_version: Mapped[str] = mapped_column(String(10))
    respondent_category: Mapped[str] = mapped_column(String(20))  # etudiant | enseignant
    service_tested: Mapped[str] = mapped_column(String(60))
    environment: Mapped[str] = mapped_column(String(12))
    payment_method: Mapped[str | None] = mapped_column(String(20))
    real_payment_done: Mapped[bool] = mapped_column(Boolean, default=False)
    preferred_operator: Mapped[str | None] = mapped_column(String(20))
    preferred_channel: Mapped[str | None] = mapped_column(String(20))
    global_score: Mapped[int] = mapped_column(Integer)
    difficulties: Mapped[str] = mapped_column(Text, default="")
    improvements: Mapped[str] = mapped_column(Text, default="")
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    submitted_on: Mapped[date] = mapped_column(Date)  # au jour près (minimisation)
    answers: Mapped[list["SurveyAnswer"]] = relationship(cascade="all, delete-orphan")


class SurveyAnswer(Base):
    __tablename__ = "survey_answers"
    __table_args__ = (CheckConstraint("value BETWEEN 1 AND 5", name="ck_likert"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    response_id: Mapped[int] = mapped_column(ForeignKey("survey_responses.id"), index=True)
    item_code: Mapped[str] = mapped_column(String(10))
    dimension: Mapped[str] = mapped_column(String(30))
    value: Mapped[int] = mapped_column(Integer)


class UsageMetric(Base):
    """Mesures techniques anonymes (identifiant de session aléatoire)."""
    __tablename__ = "usage_metrics"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(String(40), index=True)
    metric: Mapped[str] = mapped_column(String(40))  # payment_flow | request_flow | session
    duration_ms: Mapped[int] = mapped_column(Integer)
    steps: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    environment: Mapped[str] = mapped_column(String(12))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class UserSession(Base):
    """Une connexion d'un compte depuis un appareil. Le jeton porte l'identifiant de session :
    fermer la session côté serveur invalide immédiatement le jeton."""
    __tablename__ = "user_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    device_type: Mapped[str] = mapped_column(String(20))
    os: Mapped[str] = mapped_column(String(30))
    browser: Mapped[str] = mapped_column(String(30))
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_by: Mapped[str | None] = mapped_column(String(20))  # utilisateur | administrateur | expiration
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    user: Mapped[User] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(60))
    details: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
