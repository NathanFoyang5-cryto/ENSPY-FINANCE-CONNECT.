"""Simulateur MTN MoMo / Orange Money. Aucun appel réseau : aucune transaction réelle
ne peut être déclenchée. Les scénarios sont déterministes et donc reproductibles."""
from __future__ import annotations

import hashlib
import time

from backend.payment_providers.base import (CONFIRMED, EXPIRED, FAILED, INITIATED, PENDING,
                                            InitiationResult, PaymentProvider, ProviderError,
                                            StatusResult)

SCENARIOS = {
    "succes": "Paiement réussi",
    "refus": "Paiement refusé par l'usager ou l'opérateur",
    "attente": "Paiement resté en attente de validation",
    "expire": "Paiement expiré (délai de validation dépassé)",
    "erreur_technique": "Erreur technique chez l'opérateur",
    "double_paiement": "Tentative de double paiement (double clic ou renvoi)",
}

# Sans scénario explicite, le dernier chiffre du numéro de test fixe le résultat.
_BY_LAST_DIGIT = {"0": "refus", "1": "attente", "2": "expire", "3": "erreur_technique"}


def scenario_for(msisdn: str, explicit: str | None) -> str:
    if explicit:
        if explicit not in SCENARIOS:
            raise ValueError(f"Scénario inconnu : {explicit}")
        return explicit
    return _BY_LAST_DIGIT.get(msisdn[-1], "succes")


class SimulationProvider(PaymentProvider):
    supports_refund = False

    def __init__(self, operator: str, confirm_delay_seconds: int = 3):
        self.name = operator
        self.label = {"mtn_momo": "MTN Mobile Money (simulé)",
                      "orange_money": "Orange Money (simulé)"}[operator]
        self.confirm_delay = confirm_delay_seconds

    def initiate(self, *, provider_reference, order_reference, amount_xaf, msisdn, description,
                 scenario=None) -> InitiationResult:
        if scenario == "erreur_technique":
            raise ProviderError("Service opérateur momentanément indisponible (simulation).",
                                code="sim_503")
        return InitiationResult(status=PENDING if self.confirm_delay else INITIATED,
                                message="Demande envoyée. Validez sur votre téléphone (simulation).")

    def check_status(self, *, provider_reference, scenario, created_at_epoch) -> StatusResult:
        elapsed = time.time() - created_at_epoch
        tx_id = "SIM" + hashlib.sha256(provider_reference.encode()).hexdigest()[:12].upper()
        if scenario in ("succes", "double_paiement"):
            if elapsed < self.confirm_delay:
                return StatusResult(PENDING, reason="En attente de validation sur le téléphone")
            return StatusResult(CONFIRMED, provider_transaction_id=tx_id)
        if scenario == "refus":
            return StatusResult(FAILED, reason="Paiement refusé (simulation)")
        if scenario == "expire":
            return StatusResult(EXPIRED, reason="Délai de validation dépassé (simulation)")
        return StatusResult(PENDING, reason="Toujours en attente (simulation)")
