import os
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.core.security import (PERMISSIONS, PIN_LOCK_MINUTES, PIN_MAX_FAILURES, PIN_NOTICE,
                                   PIN_TOKEN_MINUTES, ROLE_LABELS, audit, check_login_allowed,
                                   create_access_token, create_pin_token, get_current_user,
                                   hash_password, parse_device, register_failed_login,
                                   reset_failed_login, validate_password_strength, validate_pin,
                                   verify_password)
from backend.db import get_db
from backend.models import User, UserSession, utcnow
from backend.payment_providers import provider_availability
from backend.schemas import LoginIn, PasswordChange, PinSet, PinVerify, RegisterIn

router = APIRouter(tags=["Authentification"])
CONNECTION_NOTICE = ("Pour la sécurité de vos opérations, chaque connexion (date, heure, type d'appareil "
                     "et navigateur) est enregistrée et consultable par l'administrateur du portail.")


def user_out(u: User) -> dict:
    return {"id": u.id, "matricule": u.matricule, "full_name": u.full_name, "email": u.email,
            "role": u.role, "role_label": ROLE_LABELS[u.role], "department": u.department,
            "created_at": u.created_at.isoformat(), "created_via": u.created_via,
            "permissions": sorted(PERMISSIONS[u.role]),
            "has_payment_pin": bool(u.payment_pin_hash),
            "payment_pin_locked_until": (u.payment_pin_locked_until.isoformat()
                                         if u.payment_pin_locked_until and u.payment_pin_locked_until > utcnow()
                                         else None)}


def _client_ua(request: Request) -> str:
    # Derrière Streamlit, l'appel vient du serveur : le frontend transmet l'agent du navigateur.
    return request.headers.get("X-Client-User-Agent") or request.headers.get("User-Agent", "")


def _open_session(db: Session, user: User, request: Request) -> dict:
    sess = UserSession(id=str(uuid.uuid4()), user_id=user.id, **parse_device(_client_ua(request)))
    db.add(sess)
    db.flush()
    audit(db, user, "auth.login", "user", str(user.id),
          f"{sess.device_type} {sess.os} {sess.browser}", request)
    db.commit()
    return {"access_token": create_access_token(user, sess.id), "token_type": "bearer",
            "user": user_out(user), "notice": CONNECTION_NOTICE}


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    key = body.email.lower().strip()
    check_login_allowed(key)
    user = db.scalar(select(User).where(User.email == key))
    if user is None or not verify_password(body.password, user.password_hash):
        register_failed_login(key)
        audit(db, None, "auth.failed", "user", key, request=request)
        db.commit()
        raise HTTPException(401, "Adresse électronique ou mot de passe incorrect.")
    if not user.is_active:
        raise HTTPException(403, "Ce compte est désactivé. Contactez le service financier.")
    reset_failed_login(key)
    return _open_session(db, user, request)


@router.post("/auth/register", status_code=201)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    if not body.accept_terms:
        raise HTTPException(422, "Acceptez les conditions d'utilisation et la politique de confidentialité.")
    if body.password != body.password_confirm:
        raise HTTPException(422, "Les deux mots de passe ne correspondent pas.")
    validate_password_strength(body.password)
    if body.role == "student":  # les étudiants paient : le code de paiement est demandé dès l'inscription
        validate_pin(body.payment_pin, body.password)
        if body.payment_pin != body.payment_pin_confirm:
            raise HTTPException(422, "Les deux codes de paiement ne correspondent pas.")
    email, mat = body.email.lower().strip(), body.matricule.strip().upper()
    if db.scalar(select(User).where(or_(User.email == email, User.matricule == mat))):
        raise HTTPException(409, "Un compte existe déjà avec cette adresse ou ce matricule.")
    user = User(matricule=mat, full_name=body.full_name.strip(), email=email, role=body.role,
                department=(body.department or "").strip() or None,
                password_hash=hash_password(body.password), created_via="inscription")
    if body.role == "student":
        user.payment_pin_hash, user.payment_pin_set_at = hash_password(body.payment_pin), utcnow()
    db.add(user)
    db.flush()
    audit(db, user, "user.register", "user", str(user.id), body.role, request)
    return _open_session(db, user, request)


@router.post("/auth/logout")
def logout(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sess = db.get(UserSession, user.current_session_id)
    sess.active, sess.ended_at, sess.closed_by = False, utcnow(), "utilisateur"
    audit(db, user, "auth.logout", "user", str(user.id), request=request)
    db.commit()
    return {"ok": True}


@router.post("/auth/change-password")
def change_password(body: PasswordChange, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(403, "Mot de passe actuel incorrect.")
    if body.new_password != body.new_password_confirm:
        raise HTTPException(422, "La confirmation ne correspond pas.")
    validate_password_strength(body.new_password)
    user.password_hash = hash_password(body.new_password)
    # Par sécurité, les autres sessions du compte sont fermées.
    for s in db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.active.is_(True),
                                                  UserSession.id != user.current_session_id)):
        s.active, s.ended_at, s.closed_by = False, utcnow(), "utilisateur"
    audit(db, user, "auth.password_change", "user", str(user.id), request=request)
    db.commit()
    return {"message": "Mot de passe mis à jour. Vos autres sessions ont été fermées."}


@router.post("/auth/payment-pin")
def set_payment_pin(body: PinSet, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Crée ou change le code de paiement ; le mot de passe est exigé (code oublié compris)."""
    if "pay" not in PERMISSIONS[user.role]:
        raise HTTPException(403, "Le code de paiement concerne les comptes qui effectuent des paiements.")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(403, "Mot de passe incorrect.")
    validate_pin(body.new_pin, body.password)
    if body.new_pin != body.new_pin_confirm:
        raise HTTPException(422, "Les deux codes ne correspondent pas.")
    had = bool(user.payment_pin_hash)
    user.payment_pin_hash, user.payment_pin_set_at = hash_password(body.new_pin), utcnow()
    user.payment_pin_failures, user.payment_pin_locked_until, user.payment_pin_jti = 0, None, None
    audit(db, user, "pin.change" if had else "pin.create", "user", str(user.id), request=request)
    db.commit()
    return {"message": "Code de paiement modifié." if had else "Code de paiement créé.", "notice": PIN_NOTICE}


@router.post("/auth/payment-pin/verify")
def verify_payment_pin(body: PinVerify, request: Request, user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    """Vérifie le code ; en cas de succès, délivre un jeton de paiement valable 5 minutes, à usage unique."""
    if "pay" not in PERMISSIONS[user.role]:
        raise HTTPException(403, "Accès non autorisé pour votre rôle.")
    if not user.payment_pin_hash:
        raise HTTPException(409, "Aucun code de paiement défini : créez-le d'abord.")
    now = utcnow()
    if user.payment_pin_locked_until and user.payment_pin_locked_until > now:
        minutes = int((user.payment_pin_locked_until - now).total_seconds() // 60) + 1
        raise HTTPException(423, f"Paiements bloqués après {PIN_MAX_FAILURES} codes incorrects. "
                                 f"Réessayez dans {minutes} minute(s) ou redéfinissez votre code dans Mon profil.")
    if not verify_password(body.pin, user.payment_pin_hash):
        user.payment_pin_failures = (user.payment_pin_failures or 0) + 1
        left = PIN_MAX_FAILURES - user.payment_pin_failures
        if left <= 0:
            user.payment_pin_failures, user.payment_pin_locked_until = 0, now + timedelta(minutes=PIN_LOCK_MINUTES)
            audit(db, user, "pin.locked", "user", str(user.id), request=request)
            db.commit()
            raise HTTPException(423, f"Code incorrect. Paiements bloqués pendant {PIN_LOCK_MINUTES} minutes.")
        audit(db, user, "pin.failed", "user", str(user.id), f"essai {user.payment_pin_failures}", request)
        db.commit()
        raise HTTPException(400, f"Code de paiement incorrect. Il vous reste {left} essai(s).")
    jti = uuid.uuid4().hex
    user.payment_pin_failures, user.payment_pin_locked_until, user.payment_pin_jti = 0, None, jti
    audit(db, user, "pin.verified", "user", str(user.id), request=request)
    db.commit()
    return {"pin_token": create_pin_token(user, user.current_session_id, jti),
            "expires_in": PIN_TOKEN_MINUTES * 60}


@router.get("/auth/me")
def me(user: User = Depends(get_current_user)):
    return user_out(user)


@router.get("/environment")
def environment():
    """Informations publiques sur l'environnement de paiement actif (aucun secret)."""
    labels = {"simulation": "Simulation (aucun paiement réel)",
              "sandbox": "Sandbox opérateur (paiements de test)",
              "production": "Production (paiements réels)"}
    return {"environment": settings.payment_env, "label": labels[settings.payment_env],
            "operators": provider_availability(settings), "connection_notice": CONNECTION_NOTICE,
            "show_demo_accounts": settings.is_simulation and not os.getenv("DEMO_PASSWORD"),
            "payment_pin_notice": PIN_NOTICE,
            "academic_prototype": settings.payment_env != "production"}
