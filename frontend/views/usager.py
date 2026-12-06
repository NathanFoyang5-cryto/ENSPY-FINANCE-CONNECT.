"""Espaces étudiant et enseignant : tableau de bord, paiement, historique, guichet virtuel."""
from __future__ import annotations

import time
import uuid

import pandas as pd
import streamlit as st

from frontend import api_client as api
from frontend.components import OPERATORS, badge, fcfa, header, kpi


def _metric(metric: str, started: float, steps: int, success: bool, errors: int = 0) -> None:
    api.post("/metrics", quiet=True, json={"session_id": st.session_state.session_id, "metric": metric,
                                           "duration_ms": int((time.time() - started) * 1000),
                                           "steps": steps, "errors": errors, "success": success})


# ------------------------------------------------------------------ tableau de bord
def dashboard(user: dict) -> None:
    header(f"Bonjour {user['full_name'].split()[0]}", f"{user['role_label']} · {user['matricule']}")
    orders = api.get("/payments/orders") or [] if "pay" in user["permissions"] else []
    reqs = api.get("/requests") or []
    c1, c2, c3, c4 = st.columns(4)
    confirmed = [o for o in orders if o["status"] == "CONFIRMED"]
    kpi(c1, "Paiements confirmés", len(confirmed))
    kpi(c2, "Montant réglé", fcfa(sum(o["amount_xaf"] for o in confirmed)))
    kpi(c3, "Demandes en cours", sum(r["status"] not in ("DONE", "REJECTED") for r in reqs))
    kpi(c4, "Demandes traitées", sum(r["status"] == "DONE" for r in reqs))
    st.write("")
    left, right = st.columns(2)
    with left:
        st.subheader("Dernières opérations")
        if not orders:
            st.info("Aucune opération pour le moment." if "pay" in user["permissions"]
                    else "Les paiements en ligne concernent les frais étudiants.")
        for o in orders[:5]:
            st.markdown(f'<div class="card"><b>{o["service"]}</b> · {fcfa(o["amount_xaf"])}<br>'
                        f'<small>{o["reference"]}</small> &nbsp; {badge(o["status"], o["status_label"])}'
                        f'</div>', unsafe_allow_html=True)
    with right:
        st.subheader("Mes démarches")
        if not reqs:
            st.info("Aucune demande. Le guichet virtuel vous permet d'en déposer une.")
        for r in reqs[:5]:
            st.markdown(f'<div class="card"><b>{r["subject"]}</b><br><small>{r["category_label"]} · '
                        f'{r["reference"]}</small> &nbsp; {badge(r["status"], r["status_label"])}</div>',
                        unsafe_allow_html=True)
    with st.expander("Comment utiliser le portail ?"):
        st.markdown("1. **Payer un service** : choisissez le service, l'opérateur et votre numéro, puis "
                    "validez sur votre téléphone. Le portail ne vous demande jamais votre code secret.\n"
                    "2. **Mes paiements** : suivez le statut et téléchargez votre reçu.\n"
                    "3. **Guichet virtuel** : déposez une demande (reçu, vérification, réclamation...) "
                    "et suivez son traitement.\n"
                    "4. **Questionnaire** : donnez votre avis de façon anonyme et volontaire.")


# ------------------------------------------------------------------ paiement
PIN_CAPTION = ("🔐 Ce code est propre au portail. Ne saisissez jamais ici votre code secret MTN Mobile Money "
               "ou Orange Money : seul l'opérateur vous le demande, sur votre téléphone.")


def _pin_valid() -> bool:
    return bool(st.session_state.get("pin_token")) and st.session_state.get("pin_token_exp", 0) > time.time()


def _store_pin_token(r: dict) -> None:
    st.session_state.pin_token = r["pin_token"]
    st.session_state.pin_token_exp = time.time() + r["expires_in"] - 5


def _pin_gate() -> bool:
    """Demande le code de paiement à 5 chiffres avant l'accès au paiement. Retourne True si déverrouillé."""
    if _pin_valid() or st.session_state.get("current_order"):
        return True
    me = api.get("/auth/me") or {}
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        if me.get("payment_pin_locked_until"):
            st.error("🔒 Paiements temporairement bloqués après 3 codes incorrects. Réessayez dans 15 minutes "
                     "ou redéfinissez votre code dans « Mon profil » avec votre mot de passe.")
            return False
        if not me.get("has_payment_pin"):
            st.markdown("#### 🔐 Créez votre code de paiement")
            st.write("Avant votre premier paiement, choisissez un code à 5 chiffres. Il vous sera demandé à "
                     "chaque paiement pour confirmer que c'est bien vous.")
            with st.form("pin_create", clear_on_submit=True):
                pwd = st.text_input("Votre mot de passe", type="password")
                c1, c2 = st.columns(2)
                p1 = c1.text_input("Nouveau code (5 chiffres)", type="password", max_chars=5)
                p2 = c2.text_input("Confirmer le code", type="password", max_chars=5)
                if st.form_submit_button("Créer mon code et continuer", type="primary", width="stretch"):
                    if api.post("/auth/payment-pin", json={"password": pwd, "new_pin": p1, "new_pin_confirm": p2}):
                        r = api.post("/auth/payment-pin/verify", json={"pin": p1})
                        if r:
                            _store_pin_token(r)
                            st.rerun()
            st.caption(PIN_CAPTION)
            return False
        st.markdown("#### 🔐 Saisissez votre code de paiement")
        st.write("Pour protéger vos paiements, confirmez que c'est bien vous avec votre code à 5 chiffres.")
        with st.form("pin_verify", clear_on_submit=True):
            pin = st.text_input("Code de paiement", type="password", max_chars=5)
            if st.form_submit_button("Valider et accéder au paiement", type="primary", width="stretch"):
                r = api.post("/auth/payment-pin/verify", json={"pin": pin})
                if r:
                    _store_pin_token(r)
                    st.rerun()
        st.caption(PIN_CAPTION)
        st.caption("Code oublié ? Redéfinissez-le dans « Mon profil » avec votre mot de passe.")
    return False


def payment(user: dict, env: dict) -> None:
    header("Payer un service", "Paiement Mobile Money en quelques étapes")
    ss = st.session_state
    if not _pin_gate():
        return
    ss.setdefault("pay_started", time.time())
    services = [s for s in (api.get("/catalog") or []) if s["is_payable"] and s["fees"]]
    if not services:
        st.info("Aucun service payable n'est configuré.")
        return

    st.markdown('<div class="step">Étape 1 · Service</div>', unsafe_allow_html=True)
    svc = st.selectbox("Service financier", services, format_func=lambda s: f"{s['label']} ({s['category']})")
    fee = svc["fees"][0]
    st.markdown('<div class="step">Étape 2 · Montant</div>', unsafe_allow_html=True)
    c1, c2 = st.columns([1, 2])
    kpi(c1, f"Montant {fee['academic_year']}", fcfa(fee["amount_xaf"]))
    if fee["tariff_status"] != "officiel":
        c2.warning(f"**{fee['tariff_label']}.** {svc['procedure_label']}. Ce montant ne doit pas être "
                   "considéré comme un tarif officiel de l'ENSPY.")
    else:
        c2.success(f"Tarif officiel · Référence : {fee['source_reference']}")

    st.markdown('<div class="step">Étape 3 · Moyen de paiement</div>', unsafe_allow_html=True)
    ops = {o["code"]: o for o in env["operators"]}
    operator = st.radio("Opérateur", list(OPERATORS), horizontal=True,
                        format_func=lambda c: OPERATORS[c] + ("" if ops[c]["available"] else " (indisponible)"))
    if not ops[operator]["available"]:
        st.error(ops[operator].get("reason", "Indisponible"))
        with st.expander("Prérequis d'activation"):
            for p in ops[operator]["prerequisites"]:
                st.markdown(f"- {p}")
        return
    msisdn = st.text_input("Numéro Mobile Money", placeholder="6XXXXXXXX", max_chars=13)
    st.caption("🔒 Le portail ne demande jamais votre code PIN : la validation se fait uniquement "
               "sur votre téléphone, dans l'interface de l'opérateur.")
    scenario = None
    if env["environment"] == "simulation":
        scen = api.get("/payments/scenarios") or {}
        scenario = st.selectbox("Scénario de simulation (démonstration)", list(scen),
                                format_func=lambda k: scen[k])

    st.markdown('<div class="step">Étape 4 · Récapitulatif</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="card">{svc["label"]} · <b>{fcfa(fee["amount_xaf"])}</b> · '
                f'{OPERATORS[operator]} · {msisdn or "numéro à saisir"}</div>', unsafe_allow_html=True)
    confirm = st.checkbox("J'ai vérifié le récapitulatif")
    if st.button("Créer la demande de paiement", type="primary", disabled=not (confirm and msisdn)):
        key = uuid.uuid4().hex  # clé d'idempotence : un double clic ne crée pas deux paiements
        body = {"fee_id": fee["fee_id"], "operator": operator, "msisdn": msisdn,
                "idempotency_key": key, "scenario": scenario}
        if not _pin_valid():
            st.warning("Votre code de paiement a expiré : saisissez-le à nouveau.")
            ss.pop("pin_token", None)
            st.rerun()
        order = api.post("/payments/orders", json=body | {"pin_token": ss.get("pin_token")})
        if order:
            ss.pop("pin_token", None)  # un code par paiement : le jeton ne sert qu'une fois
        if order and scenario == "double_paiement":
            replay = api.post("/payments/orders", json=body)
            if replay and replay.get("idempotent_replay"):
                st.info("Seconde soumission identique détectée : aucune nouvelle transaction n'a été "
                        f"créée (même référence {replay['reference']}).")
        if order:
            ss.current_order = order["reference"]
    if ss.get("current_order"):
        _order_tracking(ss.current_order)


def _order_tracking(ref: str) -> None:
    st.markdown('<div class="step">Étape 5 · Validation et suivi</div>', unsafe_allow_html=True)
    o = api.get(f"/payments/orders/{ref}")
    if not o:
        return
    st.markdown(f'<div class="card">Référence <b>{o["reference"]}</b> &nbsp; '
                f'{badge(o["status"], o["status_label"])}</div>', unsafe_allow_html=True)
    if o["status"] in ("CREATED", "INITIATED", "PENDING"):
        st.info("📱 Validez le paiement sur votre téléphone, puis vérifiez le statut."
                + (" (Simulation : aucune notification n'est envoyée.)" if o["environment"] == "simulation" else ""))
        if st.button("Vérifier le statut"):
            with st.spinner("Vérification auprès de l'opérateur..."):
                o = api.post(f"/payments/orders/{ref}/refresh")
            st.rerun()
    elif o["status"] == "CONFIRMED":
        st.success(f"Paiement confirmé · transaction {o['transaction_id']}")
        _receipt_button(o)
        _metric("payment_flow", st.session_state.pop("pay_started", time.time()), 6, True)
        st.session_state.current_order = None
    else:
        st.error(f"{o['status_label']} : {o.get('failure_reason') or 'opération non aboutie'}. "
                 "Vous pouvez recommencer ou déposer une réclamation au guichet virtuel.")
        _metric("payment_flow", st.session_state.pop("pay_started", time.time()), 6, False, 1)
        st.session_state.current_order = None


def _receipt_button(o: dict) -> None:
    pdf = api.get(f"/payments/orders/{o['reference']}/receipt", raw=True)
    if pdf:
        st.download_button("📄 Télécharger le reçu", pdf, file_name=f"recu_{o['reference']}.pdf",
                           mime="application/pdf", key=f"dl_{o['reference']}")


def history() -> None:
    header("Mes paiements", "Historique et reçus")
    orders = api.get("/payments/orders") or []
    if not orders:
        st.info("Aucun paiement enregistré.")
        return
    df = pd.DataFrame(orders)
    status = st.multiselect("Filtrer par statut", sorted(df.status_label.unique()))
    view = df[df.status_label.isin(status)] if status else df
    st.dataframe(view[["reference", "service", "amount_xaf", "operator", "status_label", "created_at"]]
                 .rename(columns={"reference": "Référence", "service": "Service", "amount_xaf": "Montant (FCFA)",
                                  "operator": "Opérateur", "status_label": "Statut", "created_at": "Date"}),
                 hide_index=True, width="stretch")
    pending = [o for o in orders if o["status"] in ("CREATED", "INITIATED", "PENDING")]
    if pending and st.button(f"Actualiser les {len(pending)} paiement(s) en attente"):
        for o in pending:
            api.post(f"/payments/orders/{o['reference']}/refresh")
        st.rerun()
    confirmed = [o for o in orders if o["status"] == "CONFIRMED"]
    if confirmed:
        sel = st.selectbox("Reçu à télécharger", confirmed,
                           format_func=lambda o: f"{o['reference']} · {o['service']}")
        _receipt_button(sel)


# ------------------------------------------------------------------ guichet virtuel
def guichet(user: dict) -> None:
    header("Guichet virtuel", "Démarches financières à distance, suivies en ligne")
    tab_new, tab_list = st.tabs(["Nouvelle demande", "Suivi de mes demandes"])
    with tab_new:
        cats = api.get("/requests/categories") or {}
        started = st.session_state.setdefault("req_started", time.time())
        with st.form("new_request", clear_on_submit=True):
            cat = st.selectbox("Catégorie", list(cats), format_func=lambda k: cats[k])
            subject = st.text_input("Objet")
            desc = st.text_area("Description détaillée", height=140)
            c1, c2 = st.columns(2)
            ref = c1.text_input("Référence de paiement liée (facultatif)")
            amount = c2.number_input("Montant concerné en FCFA (facultatif)", min_value=0, step=500)
            if user["role"] == "teacher":
                st.caption("Le dépôt crée un dossier soumis au circuit de validation de l'établissement. "
                           "Aucun décaissement n'est déclenché depuis le portail.")
            files = st.file_uploader("Justificatifs (PDF, PNG, JPEG · 2 Mo max)",
                                     type=["pdf", "png", "jpg", "jpeg"], accept_multiple_files=True)
            if st.form_submit_button("Soumettre la demande", type="primary"):
                r = api.post("/requests", json={"category": cat, "subject": subject, "description": desc,
                                                "related_order_ref": ref or None,
                                                "amount_claimed_xaf": int(amount) or None})
                if r:
                    for f in files or []:
                        api.post(f"/requests/{r['reference']}/attachments",
                                 files={"file": (f.name, f.getvalue(), f.type)})
                    _metric("request_flow", started, 3, True)
                    st.session_state.pop("req_started", None)
                    st.success(f"Demande enregistrée sous la référence {r['reference']}.")
    with tab_list:
        reqs = api.get("/requests") or []
        if not reqs:
            st.info("Aucune demande déposée.")
        for r in reqs:
            with st.expander(f"{r['reference']} · {r['subject']} · {r['status_label']}"):
                st.markdown(badge(r["status"], r["status_label"]) + f" &nbsp; {r['category_label']}",
                            unsafe_allow_html=True)
                st.write(r["description"])
                for h in r["history"]:
                    st.markdown(f"- `{h['at'][:16].replace('T', ' ')}` **{h['label']}** {h['comment']}")
                if r["attachments"]:
                    st.caption("Pièces : " + ", ".join(a["filename"] for a in r["attachments"]))
                if r["status"] == "INFO_REQUESTED":
                    txt = st.text_area("Votre complément", key=f"c_{r['reference']}")
                    if st.button("Envoyer le complément", key=f"b_{r['reference']}") and txt:
                        if api.post(f"/requests/{r['reference']}/complement", json={"comment": txt}):
                            st.rerun()
                if r["status"] == "DONE":
                    st.success("Démarche terminée. Votre avis nous aide : rendez-vous dans « Questionnaire ».")
