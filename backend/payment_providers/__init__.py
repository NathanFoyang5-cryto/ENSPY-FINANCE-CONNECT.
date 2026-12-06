"""Sélection du prestataire selon l'environnement (simulation / sandbox / production)."""
from __future__ import annotations

from backend.core.config import Settings
from backend.payment_providers.base import PaymentProvider, ProviderUnavailable
from backend.payment_providers.simulation import SimulationProvider

OPERATORS = {"mtn_momo": "MTN Mobile Money", "orange_money": "Orange Money"}

# Orange Money : l'API « Orange Money Web Payment » est annoncée pour le Cameroun sur
# developer.orange.com, mais les endpoints et identifiants marchands propres au Cameroun
# sont communiqués après contractualisation. Aucun endpoint n'est donc codé ici.
ORANGE_PREREQUISITES = [
    "Compte marchand Orange Money Cameroun au nom du bénéficiaire légal (ENSPY / Université)",
    "Souscription à l'API Orange Money Web Payment sur developer.orange.com",
    "Documentation technique Cameroun : URL de base, format du token, endpoint d'initialisation, "
    "endpoint de statut, mécanisme d'authentification des notifications",
    "Identifiants client_id / client_secret et clé marchand (merchant key) de test puis de production",
    "URL HTTPS publique du backend pour notif_url et return_url",
]

_cache: dict[tuple, PaymentProvider] = {}


def get_provider(operator: str, s: Settings) -> PaymentProvider:
    if operator not in OPERATORS:
        raise ProviderUnavailable(f"Moyen de paiement inconnu : {operator}")
    key = (s.payment_env, operator, s.sim_confirm_delay_seconds)
    if key in _cache:
        return _cache[key]
    if s.payment_env == "simulation":
        provider: PaymentProvider = SimulationProvider(operator, s.sim_confirm_delay_seconds)
    elif operator == "mtn_momo":
        from backend.payment_providers.mtn_momo import MtnMomoProvider
        provider = MtnMomoProvider(s)
    else:
        raise ProviderUnavailable("Orange Money n'est pas encore intégré (documentation et "
                                  "identifiants marchands requis).", ORANGE_PREREQUISITES)
    _cache[key] = provider
    return provider


def provider_availability(s: Settings) -> list[dict]:
    out = []
    for op, label in OPERATORS.items():
        try:
            get_provider(op, s)
            out.append({"code": op, "label": label, "available": True, "prerequisites": []})
        except ProviderUnavailable as e:
            out.append({"code": op, "label": label, "available": False,
                        "reason": str(e), "prerequisites": e.prerequisites})
    return out
