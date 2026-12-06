"""Interface commune des prestataires : changer de prestataire (direct ou agrégateur)
revient à écrire un nouvel adaptateur, sans toucher au reste de l'application."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

# Statuts normalisés internes
CREATED, INITIATED, PENDING, CONFIRMED, FAILED, EXPIRED, REFUNDED = (
    "CREATED", "INITIATED", "PENDING", "CONFIRMED", "FAILED", "EXPIRED", "REFUNDED")


class ProviderError(Exception):
    """Erreur technique (réseau, indisponibilité) : l'opération peut être retentée."""

    def __init__(self, message: str, code: str = "technical_error"):
        super().__init__(message)
        self.code = code


class ProviderUnavailable(Exception):
    """Prestataire non configuré ou non autorisé dans cet environnement."""

    def __init__(self, message: str, prerequisites: list[str] | None = None):
        super().__init__(message)
        self.prerequisites = prerequisites or []


@dataclass
class InitiationResult:
    status: str  # INITIATED ou PENDING
    message: str = ""


@dataclass
class StatusResult:
    status: str  # PENDING | CONFIRMED | FAILED | EXPIRED
    provider_transaction_id: str | None = None
    amount: str | None = None
    currency: str | None = None
    reason: str | None = None
    raw: dict = field(default_factory=dict)


class PaymentProvider(ABC):
    name: str = "base"
    label: str = ""
    supports_refund: bool = False

    @abstractmethod
    def initiate(self, *, provider_reference: str, order_reference: str, amount_xaf: int,
                 msisdn: str, description: str, scenario: str | None = None) -> InitiationResult: ...

    @abstractmethod
    def check_status(self, *, provider_reference: str, scenario: str | None,
                     created_at_epoch: float) -> StatusResult: ...
