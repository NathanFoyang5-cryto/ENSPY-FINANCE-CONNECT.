"""Client HTTP vers l'API FastAPI. Aucun secret de prestataire n'est présent côté frontend :
le navigateur ne connaît que le jeton de session de l'utilisateur."""
from __future__ import annotations

import os

import requests
import streamlit as st


SECRET_KEYS = ("API_BASE_URL", "PAYMENT_ENV", "DATABASE_URL", "JWT_SECRET", "DEMO_PASSWORD", "DEMO_PIN",
               "SIM_WEBHOOK_SECRET")


def _secret(key: str) -> str | None:
    try:
        v = st.secrets.get(key)
    except Exception:  # pas de fichier secrets en local
        v = None
    return str(v) if v else os.getenv(key)


def base_url() -> str | None:
    """Adresse d'une API séparée. Absente = mode intégré : l'API tourne dans le même processus que Streamlit."""
    url = _secret("API_BASE_URL")
    return url.rstrip("/") if url else None


@st.cache_resource(show_spinner="Démarrage du portail…")
def _embedded_client():
    """Mode intégré (Streamlit Community Cloud seul) : même code FastAPI, appelé sans réseau."""
    import secrets as _s
    import sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, root)
    for k in SECRET_KEYS:
        v = _secret(k)
        if v:
            os.environ[k] = v
    os.environ.setdefault("PAYMENT_ENV", "simulation")
    os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(root, "data", "enspy_simulation.db"))
    os.environ.setdefault("JWT_SECRET", _s.token_urlsafe(48))  # sans secret fourni : nouveau à chaque redémarrage
    from fastapi.testclient import TestClient
    from backend.db import SessionLocal
    from backend.main import app
    from backend.models import User
    from scripts.seed_demo import seed
    with SessionLocal() as db:
        if db.query(User).first() is None and os.environ["PAYMENT_ENV"] == "simulation":
            seed(db, with_synthetic=True)
    return TestClient(app)


def _headers() -> dict:
    h = {}
    try:  # agent du navigateur de l'usager, pour l'historique des connexions (type d'appareil)
        ua = st.context.headers.get("User-Agent")
        if ua:
            h["X-Client-User-Agent"] = ua[:400]
    except Exception:
        pass
    token = st.session_state.get("token")
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def call(method: str, path: str, *, raw: bool = False, quiet: bool = False, **kw):
    """Retourne les données JSON (ou les octets si raw), ou None en cas d'erreur affichée."""
    url = base_url()
    try:
        if url:
            r = requests.request(method, f"{url}/api{path}", headers=_headers(), timeout=30, **kw)
        else:
            r = _embedded_client().request(method, f"/api{path}", headers=_headers(), **kw)
    except requests.RequestException:
        st.error("Le serveur de l'application est injoignable. Vérifiez que l'API est démarrée.")
        return None
    if r.status_code == 401 and st.session_state.get("token"):
        try:
            msg = r.json().get("detail")
        except ValueError:
            msg = None
        sid = st.session_state.get("session_id")
        st.session_state.clear()
        st.session_state.session_id = sid
        st.session_state.login_message = msg or "Votre session a expiré. Merci de vous reconnecter."
        st.rerun()
    if r.status_code >= 400:
        if not quiet:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = r.text
            if isinstance(detail, dict):
                st.error(detail.get("message", "Erreur"))
                for p in detail.get("prerequisites", []):
                    st.caption("• " + p)
            elif isinstance(detail, list):
                st.error("Données invalides : " + "; ".join(str(d.get("msg")) for d in detail))
            else:
                st.error(detail or f"Erreur {r.status_code}")
        return None
    return r.content if raw else r.json()


get = lambda path, **kw: call("GET", path, **kw)  # noqa: E731
post = lambda path, **kw: call("POST", path, **kw)  # noqa: E731
