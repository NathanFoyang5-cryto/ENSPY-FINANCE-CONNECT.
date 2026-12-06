"""Questionnaire de satisfaction (anonyme, volontaire)."""
from __future__ import annotations

import time

import streamlit as st

from frontend import api_client as api
from frontend.components import header


def survey_page(user: dict, env: dict) -> None:
    header("Questionnaire de satisfaction", "Participation volontaire et anonyme · environ 7 minutes")
    status = api.get("/survey/status") or {}
    if status.get("already_answered"):
        st.success("Vous avez déjà répondu à ce questionnaire. Merci pour votre contribution !")
        return
    meta = api.get("/survey/items")
    if not meta:
        return
    started = st.session_state.setdefault("survey_started", time.time())
    st.info(meta["consent_text"])
    if env["environment"] == "simulation":
        st.caption("Vous avez utilisé l'environnement de simulation : vos réponses seront classées comme "
                   "« test en simulation », sans paiement réel.")
    likert = {int(k): v for k, v in meta["likert"].items()}
    with st.form("survey"):
        consent = st.checkbox("J'ai lu ces informations et j'accepte de participer.")
        c1, c2 = st.columns(2)
        service = c1.selectbox("Service principalement testé", list(meta["services_tested"]),
                               format_func=lambda k: meta["services_tested"][k])
        method = c2.selectbox("Moyen de paiement testé", ["aucun", "mtn_momo", "orange_money"],
                              format_func={"aucun": "Aucun", "mtn_momo": "MTN Mobile Money",
                                           "orange_money": "Orange Money"}.get)
        answers = {}
        for dim in meta["dimensions"]:
            st.markdown(f"**{dim['label']}**" + (" (si vous avez testé un paiement)" if dim["optional"] else ""))
            for it in dim["items"]:
                opts = list(likert) + ([0] if dim["optional"] else [])
                v = st.radio(it["text"], opts, horizontal=True, index=2, key=it["code"],
                             format_func=lambda x: "Sans objet" if x == 0 else f"{x} · {likert[x]}")
                if v:
                    answers[it["code"]] = v
        c1, c2 = st.columns(2)
        op = c1.selectbox("Opérateur préféré", ["indifferent", "mtn_momo", "orange_money"],
                          format_func={"indifferent": "Indifférent", "mtn_momo": "MTN Mobile Money",
                                       "orange_money": "Orange Money"}.get)
        ch = c2.selectbox("Pour vos démarches, vous préférez", ["portail", "guichet", "indifferent"],
                          format_func={"portail": "Le portail en ligne", "guichet": "Le guichet physique",
                                       "indifferent": "Indifférent"}.get)
        score = st.slider("Note globale du portail", 0, 10, 7)
        diff = st.text_area("Difficultés rencontrées")
        impr = st.text_area("Améliorations souhaitées")
        if st.form_submit_button("Envoyer mes réponses", type="primary"):
            r = api.post("/survey", json={
                "consent": consent, "respondent_category": "etudiant" if user["role"] == "student" else "enseignant",
                "service_tested": service, "payment_method": method, "preferred_operator": op,
                "preferred_channel": ch, "answers": answers, "global_score": score,
                "difficulties": diff, "improvements": impr})
            if r:
                api.post("/metrics", quiet=True, json={
                    "session_id": st.session_state.session_id, "metric": "survey_flow",
                    "duration_ms": int((time.time() - started) * 1000), "steps": 1, "success": True})
                st.success(r["message"])
                st.balloons()
