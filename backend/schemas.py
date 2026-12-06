"""Schémas Pydantic : validation stricte des entrées de l'API."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from backend.models import ROLES
from backend.services.survey import ITEM_TO_DIMENSION, SERVICES_TESTED


class LoginIn(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=128)


class UserCreate(BaseModel):
    matricule: str = Field(min_length=3, max_length=30)
    full_name: str = Field(min_length=3, max_length=120)
    email: str = Field(max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)
    role: str
    department: str | None = None

    @field_validator("role")
    @classmethod
    def _role(cls, v):
        if v not in ROLES:
            raise ValueError("Rôle inconnu")
        return v


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=3, max_length=120)
    matricule: str = Field(min_length=3, max_length=30)
    email: str = Field(max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: str = Field(pattern="^(student|teacher)$")  # le personnel est créé par l'administrateur
    department: str | None = Field(default=None, max_length=80)
    password: str = Field(min_length=8, max_length=128)
    password_confirm: str = Field(max_length=128)
    accept_terms: bool
    payment_pin: str | None = Field(default=None, max_length=5)  # obligatoire pour les étudiants
    payment_pin_confirm: str | None = Field(default=None, max_length=5)


class PinSet(BaseModel):
    password: str = Field(max_length=128)
    new_pin: str = Field(max_length=5)
    new_pin_confirm: str = Field(max_length=5)


class PinVerify(BaseModel):
    pin: str = Field(max_length=5)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=8, max_length=128)
    new_password_confirm: str = Field(max_length=128)


class PaymentCreate(BaseModel):
    fee_id: int
    operator: str = Field(pattern="^(mtn_momo|orange_money)$")
    msisdn: str = Field(max_length=20)
    idempotency_key: str = Field(min_length=8, max_length=64)
    scenario: str | None = None  # simulation uniquement
    pin_token: str | None = None  # délivré par /auth/payment-pin/verify, à usage unique


class RequestCreate(BaseModel):
    category: str
    subject: str = Field(min_length=3, max_length=150)
    description: str = Field(min_length=10, max_length=5000)
    related_order_ref: str | None = Field(default=None, max_length=40)
    amount_claimed_xaf: int | None = Field(default=None, gt=0, le=100_000_000)


class Complement(BaseModel):
    comment: str = Field(min_length=3, max_length=3000)


class StatusChange(BaseModel):
    new_status: str = Field(pattern="^(IN_PROGRESS|INFO_REQUESTED|DONE|REJECTED)$")
    comment: str = Field(default="", max_length=3000)


class FeeUpsert(BaseModel):
    service_id: int
    academic_year: str = Field(pattern=r"^\d{4}-\d{4}$")
    amount_xaf: int = Field(gt=0, le=100_000_000)
    tariff_status: str = Field(pattern="^(officiel|demonstration|a_valider)$")
    source_reference: str | None = Field(default=None, max_length=255)


class SurveyIn(BaseModel):
    consent: bool
    respondent_category: str = Field(pattern="^(etudiant|enseignant)$")
    service_tested: str
    payment_method: str | None = Field(default=None, pattern="^(mtn_momo|orange_money|aucun)$")
    preferred_operator: str | None = Field(default=None, pattern="^(mtn_momo|orange_money|indifferent)$")
    preferred_channel: str | None = Field(default=None, pattern="^(portail|guichet|indifferent)$")
    answers: dict[str, int]
    global_score: int = Field(ge=0, le=10)
    difficulties: str = Field(default="", max_length=2000)
    improvements: str = Field(default="", max_length=2000)

    @field_validator("service_tested")
    @classmethod
    def _svc(cls, v):
        if v not in SERVICES_TESTED:
            raise ValueError("Service testé inconnu")
        return v

    @field_validator("answers")
    @classmethod
    def _answers(cls, v):
        for code, val in v.items():
            if code not in ITEM_TO_DIMENSION:
                raise ValueError(f"Item inconnu : {code}")
            if not 1 <= int(val) <= 5:
                raise ValueError("Les réponses vont de 1 à 5")
        return v


class MetricIn(BaseModel):
    session_id: str = Field(min_length=8, max_length=40)
    metric: str = Field(pattern="^(payment_flow|request_flow|session|survey_flow)$")
    duration_ms: int = Field(ge=0, le=86_400_000)
    steps: int = Field(default=0, ge=0, le=100)
    errors: int = Field(default=0, ge=0, le=100)
    success: bool = True


