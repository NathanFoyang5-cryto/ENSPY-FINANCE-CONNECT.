"""ENSPY FINANCE CONNECT · interface Streamlit.
Lancement : streamlit run frontend/app.py   (l'API FastAPI doit être démarrée)"""
from __future__ import annotations

import base64
import os
import sys
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import streamlit as st  # noqa: E402

ASSETS = os.path.join(ROOT, "assets")
st.set_page_config(page_title="ENSPY Finance Connect", page_icon=os.path.join(ASSETS, "enspy_logo.png"),
                   layout="wide")

from frontend import api_client as api  # noqa: E402
from frontend.components import env_banner, load_css  # noqa: E402
from frontend.views import admin, profil, survey, usager  # noqa: E402

load_css()
ss = st.session_state
ss.setdefault("session_id", uuid.uuid4().hex)
env = api.get("/environment", quiet=True)


def _img(name: str) -> str:
    path = os.path.join(ASSETS, name)
    mime = "image/svg+xml" if name.endswith(".svg") else "image/png"
    with open(path, "rb") as f:
        return f"data:{mime};base64,{base64.b64encode(f.read()).decode()}"


APP_LOGO, SCHOOL_LOGO = _img("app_logo.svg"), _img("enspy_logo.png")
BRAND = (f'<div class="brandrow"><img src="{APP_LOGO}" width="44" height="44" alt="Logo ENSPY Finance Connect">'
         '<div><div class="wm1">ENSPY</div><div class="wm2">Finance Connect</div></div></div>')
DEMO_ACCOUNTS = [("Étudiant", "etudiant1@demo.enspy.cm"), ("Enseignant", "enseignant1@demo.enspy.cm"),
                 ("Gestionnaire financier", "finance@demo.enspy.cm"), ("Agent de traitement", "agent@demo.enspy.cm"),
                 ("Responsable des enquêtes", "analyste@demo.enspy.cm"), ("Administrateur technique", "admin.tech@demo.enspy.cm")]


def _signed_in(r: dict) -> None:
    ss.token, ss.user = r["access_token"], r["user"]
    ss.pop("login_message", None)
    st.rerun()


def login_page() -> None:
    left, right = st.columns([1.05, 1], gap="large")
    with left:
        st.markdown(f'<div class="hero">{BRAND}<img class="seal" src="{SCHOOL_LOGO}" width="84" height="84" '
                    'alt="Logo de l\'École Nationale Supérieure Polytechnique de Yaoundé">'
                    '<h1>Simplifier les paiements, digitaliser les démarches, améliorer votre expérience.</h1>'
                    "<p>Le portail financier de l'École Nationale Supérieure Polytechnique de Yaoundé : réglez vos "
                    "frais par Mobile Money, obtenez vos reçus, suivez vos démarches et donnez votre avis, sans vous "
                    "déplacer.</p><p class='small'>Projet académique réalisé à l'ENSPY · Université de Yaoundé I · "
                    "prototype non officiel</p></div>", unsafe_allow_html=True)
    with right:
        env_banner(env)
        if env is None:
            st.error("Le portail ne répond pas. Rechargez la page dans un instant.")
            return
        if ss.get("login_message"):
            st.warning(ss.login_message)
        tab_in, tab_up = st.tabs(["Se connecter", "Créer un compte"])
        with tab_in:
            with st.form("login"):
                email = st.text_input("Adresse électronique", placeholder="prenom.nom@exemple.cm")
                pwd = st.text_input("Mot de passe", type="password")
                if st.form_submit_button("Se connecter", type="primary", width="stretch"):
                    r = api.post("/auth/login", json={"email": email, "password": pwd})
                    if r:
                        _signed_in(r)
            if env.get("show_demo_accounts"):
                with st.expander("Comptes de démonstration (mot de passe : Demo2026! · code de paiement : 24680)"):
                    for role, mail in DEMO_ACCOUNTS:
                        st.markdown(f"- **{role}** : `{mail}`")
        with tab_up:
            with st.form("register"):
                name = st.text_input("Nom complet")
                c1, c2 = st.columns(2)
                mat = c1.text_input("Matricule")
                role = c2.selectbox("Profil", ["student", "teacher"],
                                    format_func={"student": "Étudiant", "teacher": "Enseignant"}.get)
                dept = st.text_input("Filière / département")
                email = st.text_input("Adresse électronique ")
                p1 = st.text_input("Mot de passe (8 caractères, lettres et chiffres)", type="password")
                p2 = st.text_input("Confirmer le mot de passe", type="password")
                st.markdown("**Code de paiement** (étudiants)")
                st.caption("Choisissez un code à 5 chiffres, différent de votre mot de passe : il vous sera demandé "
                           "à chaque paiement. N'utilisez pas votre code secret MTN ou Orange.")
                k1, k2 = st.columns(2)
                pin1 = k1.text_input("Code (5 chiffres)", type="password", max_chars=5)
                pin2 = k2.text_input("Confirmer le code", type="password", max_chars=5)
                terms = st.checkbox("J'accepte les conditions d'utilisation et la politique de confidentialité.")
                if st.form_submit_button("Créer mon compte", type="primary", width="stretch"):
                    r = api.post("/auth/register", json={"full_name": name, "matricule": mat, "email": email,
                                                         "role": role, "department": dept, "password": p1,
                                                         "password_confirm": p2, "accept_terms": terms,
                                                         "payment_pin": pin1 if role == "student" else None,
                                                         "payment_pin_confirm": pin2 if role == "student" else None})
                    if r:
                        _signed_in(r)
            st.caption("Les comptes du personnel (service financier, guichet, analyse, administration) sont "
                       "créés par l'administrateur.")
        st.caption(env.get("connection_notice", ""))


PROFILE = {"👤 Mon profil": lambda u: profil.profile_page(u)}
MENUS = {
    "student": {"🏠 Tableau de bord": lambda u: usager.dashboard(u),
                "💳 Payer un service": lambda u: usager.payment(u, env),
                "🧾 Mes paiements": lambda u: usager.history(),
                "📨 Guichet virtuel": lambda u: usager.guichet(u),
                "📝 Questionnaire": lambda u: survey.survey_page(u, env)} | PROFILE,
    "teacher": {"🏠 Tableau de bord": lambda u: usager.dashboard(u),
                "📨 Demandes et missions": lambda u: usager.guichet(u),
                "📝 Questionnaire": lambda u: survey.survey_page(u, env)} | PROFILE,
    "finance_manager": {"📊 Indicateurs financiers": lambda u: admin.finance_kpis(),
                        "💳 Transactions": lambda u: admin.transactions(u),
                        "🏷️ Catalogue des frais": lambda u: admin.catalog(),
                        "📨 Demandes": lambda u: admin.requests_admin()} | PROFILE,
    "request_agent": {"📨 Demandes": lambda u: admin.requests_admin()} | PROFILE,
    "survey_analyst": {"📈 Statistiques de l'enquête": lambda u: admin.survey_stats(),
                       "⏱️ Mesures techniques": lambda u: admin.usage_metrics()} | PROFILE,
    "admin_tech": {"👥 Comptes": lambda u: admin.accounts_admin(),
                   "🖥️ Sessions et connexions": lambda u: admin.sessions_admin(),
                   "🛡️ Journal d'audit": lambda u: admin.audit_page(),
                   "⏱️ Mesures techniques": lambda u: admin.usage_metrics(),
                   "🧪 Données synthétiques": lambda u: admin.synthetic_admin()} | PROFILE,
}

if not ss.get("token"):
    login_page()
else:
    user = ss.user
    with st.sidebar:
        st.markdown(BRAND, unsafe_allow_html=True)
        st.markdown(f"**{user['full_name']}**  \n{user['role_label']}")
        choice = st.radio("Navigation", list(MENUS[user["role"]]), label_visibility="collapsed")
        st.divider()
        if env:
            st.caption(f"Environnement : {env['environment']}")
        if st.button("Se déconnecter", width="stretch"):
            api.post("/auth/logout", quiet=True)
            sid = ss.session_id
            ss.clear()
            ss.session_id = sid
            st.rerun()
        st.markdown(f'<div class="school"><img src="{SCHOOL_LOGO}" width="44" height="44" alt="Logo ENSPY">'
                    '<span><b>ENSPY</b><br>Université de Yaoundé I<br>Prototype non officiel</span></div>',
                    unsafe_allow_html=True)
    env_banner(env)
    MENUS[user["role"]][choice](user)
    st.markdown("---")
    st.markdown(f'<div class="school footer"><img src="{SCHOOL_LOGO}" width="30" height="30" alt="">'
                "<span>ENSPY Finance Connect · projet académique de l'École Nationale Supérieure Polytechnique de "
                "Yaoundé, Université de Yaoundé I. Prototype non officiel : les montants de démonstration ne sont "
                "pas des tarifs officiels.</span></div>", unsafe_allow_html=True)
