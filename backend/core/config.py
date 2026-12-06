"""Configuration centralisée, lue depuis les variables d'environnement.

Trois environnements de paiement strictement séparés : simulation, sandbox, production.
Chaque environnement utilise par défaut sa propre base de données.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

VALID_ENVS = ("simulation", "sandbox", "production")
DEFAULT_JWT_SECRET = "dev-secret-a-changer"


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "oui", "on"}


@dataclass
class Settings:
    payment_env: str
    database_url: str
    production_enabled: bool
    jwt_secret: str
    access_token_minutes: int
    password_iterations: int
    sim_confirm_delay_seconds: int
    payment_ttl_minutes: int
    sim_webhook_secret: str
    cors_origins: list[str]
    max_upload_bytes: int
    # MTN MoMo (API Collection, documentation officielle momodeveloper.mtn.com)
    mtn_base_url: str
    mtn_subscription_key: str
    mtn_api_user: str
    mtn_api_key: str
    mtn_target_environment: str
    mtn_callback_url: str
    mtn_currency: str
    # Orange Money : désactivé tant que la documentation marchand Cameroun n'est pas fournie
    orange_enabled: bool

    @property
    def is_simulation(self) -> bool:
        return self.payment_env == "simulation"

    @property
    def mtn_configured(self) -> bool:
        return all([self.mtn_base_url, self.mtn_subscription_key, self.mtn_api_user,
                    self.mtn_api_key, self.mtn_target_environment])


def load_settings() -> Settings:
    env = os.getenv("PAYMENT_ENV", "simulation").strip().lower()
    if env not in VALID_ENVS:
        raise RuntimeError(f"PAYMENT_ENV invalide : {env}. Valeurs admises : {VALID_ENVS}")
    default_mtn_base = "https://sandbox.momodeveloper.mtn.com" if env == "sandbox" else ""
    return Settings(
        payment_env=env,
        database_url=os.getenv("DATABASE_URL", f"sqlite:///./data/enspy_{env}.db"),
        production_enabled=_bool(os.getenv("PRODUCTION_ENABLED")),
        jwt_secret=os.getenv("JWT_SECRET", DEFAULT_JWT_SECRET),
        access_token_minutes=int(os.getenv("ACCESS_TOKEN_MINUTES", "60")),
        password_iterations=int(os.getenv("PASSWORD_ITERATIONS", "310000")),
        sim_confirm_delay_seconds=int(os.getenv("SIM_CONFIRM_DELAY_SECONDS", "3")),
        payment_ttl_minutes=int(os.getenv("PAYMENT_TTL_MINUTES", "15")),
        sim_webhook_secret=os.getenv("SIM_WEBHOOK_SECRET", "simulation-webhook-secret"),
        cors_origins=[o for o in os.getenv("CORS_ORIGINS", "").split(",") if o],
        max_upload_bytes=int(os.getenv("MAX_UPLOAD_BYTES", str(2 * 1024 * 1024))),
        mtn_base_url=os.getenv("MTN_BASE_URL", default_mtn_base),
        mtn_subscription_key=os.getenv("MTN_COLLECTION_SUBSCRIPTION_KEY", ""),
        mtn_api_user=os.getenv("MTN_API_USER", ""),
        mtn_api_key=os.getenv("MTN_API_KEY", ""),
        mtn_target_environment=os.getenv("MTN_TARGET_ENVIRONMENT", "sandbox" if env == "sandbox" else ""),
        mtn_callback_url=os.getenv("MTN_CALLBACK_URL", ""),
        # La sandbox MTN n'accepte que l'EUR ; la production camerounaise utilise XAF.
        mtn_currency=os.getenv("MTN_CURRENCY", "EUR" if env == "sandbox" else "XAF"),
        orange_enabled=_bool(os.getenv("ORANGE_ENABLED")),
    )


def validate_settings(s: Settings) -> None:
    """Garde-fous empêchant toute confusion entre simulation et production."""
    if s.payment_env == "production":
        problems = []
        if not s.production_enabled:
            problems.append("PRODUCTION_ENABLED doit valoir true (décision institutionnelle).")
        if s.jwt_secret == DEFAULT_JWT_SECRET or len(s.jwt_secret) < 32:
            problems.append("JWT_SECRET doit être un secret fort (32 caractères minimum).")
        if s.database_url.startswith("sqlite"):
            problems.append("La production exige PostgreSQL (DATABASE_URL).")
        if "simulation" in s.database_url or "sandbox" in s.database_url:
            problems.append("La base de production ne doit pas être celle d'un autre environnement.")
        if problems:
            raise RuntimeError("Production refusée : " + " ".join(problems))
    elif "prod" in s.database_url.lower():
        raise RuntimeError("Un environnement de test ne peut pas utiliser une base nommée 'prod'.")


settings = load_settings()
