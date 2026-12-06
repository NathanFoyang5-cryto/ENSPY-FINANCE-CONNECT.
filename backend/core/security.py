"""Authentification, hachage des mots de passe, rôles et journal d'audit."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.db import get_db
from backend.models import AuditLog, User

# Permissions par rôle : principe du moindre privilège.
PERMISSIONS: dict[str, set[str]] = {
    "student": {"pay", "own_requests", "upload", "survey"},
    "teacher": {"own_requests", "upload", "survey"},
    "finance_manager": {"view_transactions", "verify_payments", "reconcile", "manage_catalog",
                        "view_requests", "process_requests", "finance_kpis"},
    "request_agent": {"view_requests", "process_requests"},
    "survey_analyst": {"survey_stats", "survey_export", "usage_metrics"},
    "admin_tech": {"manage_users", "view_audit", "usage_metrics", "manage_synthetic"},
}
ROLE_LABELS = {
    "student": "Étudiant", "teacher": "Enseignant", "admin_tech": "Administrateur technique",
    "finance_manager": "Gestionnaire financier", "request_agent": "Agent de traitement",
    "survey_analyst": "Responsable des enquêtes",
}


# ------------------------------------------------------------ mots de passe (PBKDF2-SHA256)
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    it = settings.password_iterations
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, it)
    return f"pbkdf2_sha256${it}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt_b64, digest_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(it))
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except (ValueError, TypeError):
        return False


def validate_password_strength(password: str) -> None:
    if len(password) < 8 or password.isalpha() or password.isdigit():
        raise HTTPException(422, "Le mot de passe doit contenir au moins 8 caractères, lettres et chiffres.")


# ------------------------------------------------------------ code de paiement (5 chiffres)
PIN_MAX_FAILURES, PIN_LOCK_MINUTES, PIN_TOKEN_MINUTES = 3, 15, 5
PIN_NOTICE = ("Ce code est propre au portail ENSPY Finance Connect. Ne saisissez jamais votre code secret "
              "MTN Mobile Money ou Orange Money : seul l'opérateur vous le demande, sur votre téléphone.")


def pin_error(pin: str | None) -> str | None:
    p = str(pin or "")
    if len(p) != 5 or not p.isdigit():
        return "Le code de paiement doit comporter exactement 5 chiffres."
    if len(set(p)) == 1:
        return "Code trop simple : évitez 5 chiffres identiques."
    if p in "0123456789" or p in "9876543210":
        return "Code trop simple : évitez les suites comme 12345 ou 54321."
    return None


def validate_pin(pin: str | None, password: str | None = None) -> None:
    err = pin_error(pin)
    if err is None and password and str(pin) in password:
        err = "Le code de paiement ne doit pas figurer dans votre mot de passe."
    if err:
        raise HTTPException(422, err)


def create_pin_token(user: User, session_id: str, jti: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user.id), "sid": session_id, "jti": jti, "typ": "payment_pin", "iat": now,
               "exp": now + timedelta(minutes=PIN_TOKEN_MINUTES)}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def consume_pin_token(user: User, token: str | None) -> None:
    """Le paiement exige un jeton délivré après saisie du code ; il ne sert qu'une fois."""
    if not token:
        raise HTTPException(403, "Saisissez votre code de paiement pour continuer.")
    try:
        p = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(403, "Votre code de paiement a expiré : saisissez-le à nouveau.")
    except jwt.PyJWTError:
        raise HTTPException(403, "Confirmation par code de paiement invalide.")
    if (p.get("typ") != "payment_pin" or p.get("sub") != str(user.id)
            or p.get("sid") != getattr(user, "current_session_id", None)
            or not user.payment_pin_jti or p.get("jti") != user.payment_pin_jti):
        raise HTTPException(403, "Confirmation par code de paiement invalide ou déjà utilisée.")
    user.payment_pin_jti = None


# ------------------------------------------------------------ jetons
ONLINE_MINUTES = 10


def parse_device(ua: str | None) -> dict:
    """Type d'appareil, système et navigateur, déduits de l'en-tête User-Agent."""
    u = ua or ""
    os_ = ("Android" if "Android" in u else "iOS" if any(k in u for k in ("iPhone", "iPad", "iPod"))
           else "Windows" if "Windows" in u else "macOS" if "Mac OS X" in u or "Macintosh" in u
           else "ChromeOS" if "CrOS" in u else "Linux" if "Linux" in u else "Autre système")
    br = ("Samsung Internet" if "SamsungBrowser" in u else "Opera" if "OPR/" in u or "Opera" in u
          else "Edge" if "Edg/" in u else "Firefox" if "Firefox/" in u else "Chrome" if "Chrome/" in u
          else "Safari" if "Safari/" in u else "Autre navigateur")
    tablet = "iPad" in u or "Tablet" in u or ("Android" in u and "Mobile" not in u)
    phone = any(k in u for k in ("Mobi", "iPhone", "Android"))
    return {"device_type": "Tablette" if tablet else "Téléphone" if phone else "Ordinateur", "os": os_, "browser": br}


def create_access_token(user: User, session_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user.id), "sid": session_id, "role": user.role, "iat": now,
               "exp": now + timedelta(minutes=settings.access_token_minutes)}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


_bearer = HTTPBearer(auto_error=False)


def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
                     db: Session = Depends(get_db)) -> User:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentification requise.")
    try:
        payload = jwt.decode(creds.credentials, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session invalide ou expirée.")
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Compte inactif.")
    from backend.models import UserSession, utcnow
    sess = db.get(UserSession, payload.get("sid", ""))
    if sess is None or not sess.active or sess.user_id != user.id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Votre session a été fermée. Reconnectez-vous.")
    now = utcnow()
    if (now - sess.last_seen).total_seconds() > 60:  # dernière activité, mise à jour au plus une fois par minute
        sess.last_seen = now
        db.commit()
    user.current_session_id = sess.id  # attribut transitoire, non stocké
    return user


def require(permission: str):
    def checker(user: User = Depends(get_current_user)) -> User:
        if permission not in PERMISSIONS.get(user.role, set()):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Accès non autorisé pour votre rôle.")
        return user
    return checker


def has_perm(user: User, permission: str) -> bool:
    return permission in PERMISSIONS.get(user.role, set())


# ------------------------------------------------------------ limitation des tentatives de connexion
_failed: dict[str, list[float]] = defaultdict(list)
MAX_FAILED, WINDOW = 5, 15 * 60


def check_login_allowed(key: str) -> None:
    now = time.time()
    _failed[key] = [t for t in _failed[key] if now - t < WINDOW]
    if len(_failed[key]) >= MAX_FAILED:
        raise HTTPException(429, "Trop de tentatives. Réessayez dans 15 minutes.")


def register_failed_login(key: str) -> None:
    _failed[key].append(time.time())


def reset_failed_login(key: str) -> None:
    _failed.pop(key, None)


# ------------------------------------------------------------ audit
def audit(db: Session, actor: User | None, action: str, entity: str, entity_id: str | None = None,
          details: str = "", request: Request | None = None) -> None:
    ip = request.client.host if request is not None and request.client else None
    db.add(AuditLog(actor_id=actor.id if actor else None, action=action, entity=entity,
                    entity_id=entity_id, details=details[:2000], ip=ip))
