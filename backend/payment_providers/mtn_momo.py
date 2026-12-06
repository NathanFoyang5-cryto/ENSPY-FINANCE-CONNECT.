"""Adaptateur MTN MoMo, API Collection (« Request to Pay »).

Endpoints utilisés, tels que documentés sur https://momodeveloper.mtn.com :
  POST {base}/collection/token/                         (Basic api_user:api_key)
  POST {base}/collection/v1_0/requesttopay              (202 Accepted)
  GET  {base}/collection/v1_0/requesttopay/{referenceId} (PENDING | SUCCESSFUL | FAILED)
En-têtes : Authorization, X-Reference-Id (UUID v4), X-Target-Environment,
Ocp-Apim-Subscription-Key, X-Callback-Url (facultatif).

Le rappel (callback) MTN n'étant pas signé, il ne sert que de déclencheur :
la confirmation repose toujours sur l'appel GET de statut ci-dessus.
Activation : variables MTN_* (voir .env.example). Sans elles, l'adaptateur refuse de démarrer.
"""
from __future__ import annotations

import time

import httpx

from backend.core.config import Settings
from backend.payment_providers.base import (CONFIRMED, FAILED, PENDING, InitiationResult,
                                            PaymentProvider, ProviderError, ProviderUnavailable,
                                            StatusResult)

MTN_PREREQUISITES = [
    "Compte sur https://momodeveloper.mtn.com et abonnement au produit Collection",
    "Clé d'abonnement (Ocp-Apim-Subscription-Key) du produit Collection",
    "API User (UUID) et API Key créés via l'API de provisioning sandbox",
    "Pour la production : contrat marchand MTN Cameroon, URL de base, X-Target-Environment "
    "et identifiants fournis par MTN après validation du dossier (KYC)",
    "URL HTTPS publique du backend pour X-Callback-Url (facultatif)",
]


class MtnMomoProvider(PaymentProvider):
    name = "mtn_momo"
    label = "MTN Mobile Money"

    def __init__(self, s: Settings, client: httpx.Client | None = None):
        if not s.mtn_configured:
            raise ProviderUnavailable("MTN MoMo n'est pas configuré dans cet environnement.",
                                      MTN_PREREQUISITES)
        self.s = s
        self.client = client or httpx.Client(timeout=20)
        self._token: str | None = None
        self._token_exp = 0.0

    def _headers(self, extra: dict | None = None) -> dict:
        h = {"Authorization": f"Bearer {self._get_token()}",
             "X-Target-Environment": self.s.mtn_target_environment,
             "Ocp-Apim-Subscription-Key": self.s.mtn_subscription_key}
        h.update(extra or {})
        return h

    def _get_token(self) -> str:
        if self._token and time.time() < self._token_exp - 60:
            return self._token
        try:
            r = self.client.post(f"{self.s.mtn_base_url}/collection/token/",
                                 auth=(self.s.mtn_api_user, self.s.mtn_api_key),
                                 headers={"Ocp-Apim-Subscription-Key": self.s.mtn_subscription_key})
        except httpx.HTTPError as e:
            raise ProviderError(f"MTN injoignable : {e}") from e
        if r.status_code != 200:
            raise ProviderError(f"Authentification MTN refusée ({r.status_code})", "mtn_auth")
        data = r.json()
        self._token = data["access_token"]
        self._token_exp = time.time() + int(data.get("expires_in", 3600))
        return self._token

    def initiate(self, *, provider_reference, order_reference, amount_xaf, msisdn, description,
                 scenario=None) -> InitiationResult:
        body = {"amount": str(amount_xaf), "currency": self.s.mtn_currency,
                "externalId": order_reference,
                "payer": {"partyIdType": "MSISDN", "partyId": "237" + msisdn},
                "payerMessage": description[:160], "payeeNote": order_reference}
        extra = {"X-Reference-Id": provider_reference}
        if self.s.mtn_callback_url:
            extra["X-Callback-Url"] = self.s.mtn_callback_url
        try:
            r = self.client.post(f"{self.s.mtn_base_url}/collection/v1_0/requesttopay",
                                 json=body, headers=self._headers(extra))
        except httpx.HTTPError as e:
            raise ProviderError(f"MTN injoignable : {e}") from e
        if r.status_code == 202:
            return InitiationResult(PENDING, "Validez le paiement sur votre téléphone MTN.")
        if r.status_code == 409:
            raise ProviderError("Référence déjà utilisée chez MTN", "mtn_duplicate")
        raise ProviderError(f"Requête refusée par MTN ({r.status_code})", f"mtn_{r.status_code}")

    def check_status(self, *, provider_reference, scenario, created_at_epoch) -> StatusResult:
        try:
            r = self.client.get(
                f"{self.s.mtn_base_url}/collection/v1_0/requesttopay/{provider_reference}",
                headers=self._headers())
        except httpx.HTTPError as e:
            raise ProviderError(f"MTN injoignable : {e}") from e
        if r.status_code != 200:
            raise ProviderError(f"Statut MTN indisponible ({r.status_code})", f"mtn_{r.status_code}")
        d = r.json()
        mapping = {"SUCCESSFUL": CONFIRMED, "FAILED": FAILED, "PENDING": PENDING}
        reason = d.get("reason")
        if isinstance(reason, dict):
            reason = reason.get("message") or reason.get("code")
        return StatusResult(mapping.get(d.get("status"), PENDING),
                            provider_transaction_id=d.get("financialTransactionId"),
                            amount=d.get("amount"), currency=d.get("currency"),
                            reason=reason, raw=d)
