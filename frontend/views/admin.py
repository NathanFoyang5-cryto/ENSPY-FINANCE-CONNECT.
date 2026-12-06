"""Espaces d'administration (accès selon le rôle) et tableau de bord statistique."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from analytics import statistics as stx
from analytics import visualizations as viz
from frontend import api_client as api
from frontend.components import OPERATORS, badge, fcfa, header, kpi

REQ_STATUS = {"SUBMITTED": "Soumise", "IN_PROGRESS": "En cours", "INFO_REQUESTED": "Complément demandé",
              "DONE": "Traitée", "REJECTED": "Rejetée"}


def finance_kpis() -> None:
    header("Indicateurs financiers", "Calculés depuis la base de l'environnement actif")
    k = api.get("/admin/kpis")
    if not k:
        return
    c1, c2, c3, c4 = st.columns(4)
    kpi(c1, "Encaissements confirmés", fcfa(k["total_confirmed_xaf"]))
    kpi(c2, "Paiements confirmés", k["orders_by_status"].get("CONFIRMED", 0))
    kpi(c3, "En attente", k["orders_by_status"].get("PENDING", 0) + k["orders_by_status"].get("INITIATED", 0))
    kpi(c4, "À rapprocher", k["unreconciled"])
    if k["environment"] != "production":
        st.caption("Montants issus de l'environnement « %s » : ce ne sont pas des encaissements réels."
                   % k["environment"])
    import plotly.express as px
    c1, c2 = st.columns(2)
    if k["orders_by_status"]:
        s = pd.DataFrame(k["orders_by_status"].items(), columns=["Statut", "Nombre"])
        c1.plotly_chart(px.bar(s, x="Statut", y="Nombre", color_discrete_sequence=[viz.NAVY],
                               title="Opérations par statut"), width="stretch")
    if k["confirmed_by_operator"]:
        o = pd.DataFrame(k["confirmed_by_operator"]).assign(operator=lambda d: d.operator.map(OPERATORS))
        c2.plotly_chart(px.pie(o, names="operator", values="montant", hole=.5,
                               title="Montants confirmés par opérateur",
                               color_discrete_sequence=["#F2C200", viz.ORANGE]), width="stretch")


def transactions(user: dict) -> None:
    header("Transactions", "Vérification et rapprochement")
    c1, c2 = st.columns(2)
    status = c1.selectbox("Statut", ["", "CONFIRMED", "PENDING", "INITIATED", "FAILED", "EXPIRED"],
                          format_func=lambda s: s or "Tous")
    op = c2.selectbox("Opérateur", ["", *OPERATORS], format_func=lambda s: OPERATORS.get(s, "Tous"))
    params = {k: v for k, v in {"status": status, "operator": op}.items() if v}
    rows = api.get("/admin/transactions", params=params) or []
    if not rows:
        st.info("Aucune transaction.")
        return
    df = pd.DataFrame(rows)
    df["payeur"] = df.payer.apply(lambda p: f"{p['full_name']} ({p['matricule']})")
    st.dataframe(df[["reference", "payeur", "service", "amount_xaf", "operator", "msisdn", "status_label",
                     "transaction_id", "reconciled", "anomaly", "created_at"]],
                 hide_index=True, width="stretch")
    st.download_button("Exporter en CSV", df.drop(columns=["payer"]).to_csv(index=False, sep=";").encode("utf-8-sig"),
                       "transactions.csv", "text/csv")
    ref = st.selectbox("Opération à traiter", df.reference)
    c1, c2 = st.columns(2)
    if c1.button("Vérifier le statut auprès du prestataire"):
        r = api.post(f"/admin/transactions/{ref}/verify")
        if r:
            st.success(f"Statut vérifié : {r['status_label']}")
    if c2.button("Marquer comme rapprochée"):
        if api.post(f"/admin/transactions/{ref}/reconcile"):
            st.success("Transaction rapprochée.")


def catalog() -> None:
    header("Catalogue des frais", "Seuls les tarifs validés par l'établissement peuvent être déclarés officiels")
    fees = api.get("/admin/catalog/fees") or []
    st.dataframe(pd.DataFrame(fees), hide_index=True, width="stretch")
    services = api.get("/admin/catalog/services") or []
    with st.form("fee"):
        svc = st.selectbox("Service", services, format_func=lambda s: s["label"])
        c1, c2, c3 = st.columns(3)
        year = c1.text_input("Année académique", "2026-2027")
        amount = c2.number_input("Montant (FCFA)", min_value=1, step=500, value=1000)
        status = c3.selectbox("Statut du tarif", ["demonstration", "a_valider", "officiel"])
        source = st.text_input("Référence du texte officiel (obligatoire si « officiel »)")
        if st.form_submit_button("Enregistrer", type="primary"):
            if api.post("/admin/catalog/fees", json={"service_id": svc["id"], "academic_year": year,
                                                     "amount_xaf": int(amount), "tariff_status": status,
                                                     "source_reference": source or None}):
                st.success("Tarif enregistré (l'ancien est archivé).")
                st.rerun()


def requests_admin() -> None:
    header("Traitement des demandes", "Guichet virtuel · vue des agents")
    status = st.selectbox("Statut", ["", *REQ_STATUS], format_func=lambda s: REQ_STATUS.get(s, "Tous"))
    rows = api.get("/admin/requests", params={"status": status} if status else None) or []
    if not rows:
        st.info("Aucune demande.")
        return
    for r in rows:
        with st.expander(f"{r['reference']} · {r['requester']['full_name']} · {r['subject']} · {r['status_label']}"):
            st.markdown(badge(r["status"], r["status_label"]) + f" &nbsp; {r['category_label']} · "
                        f"{r['requester']['matricule']}", unsafe_allow_html=True)
            st.write(r["description"])
            if r["related_order_ref"]:
                st.caption(f"Paiement lié : {r['related_order_ref']}")
            if r["amount_claimed_xaf"]:
                st.caption(f"Montant indiqué : {fcfa(r['amount_claimed_xaf'])}")
            for a in r["attachments"]:
                data = api.get(f"/requests/{r['reference']}/attachments/{a['id']}", raw=True)
                if data:
                    st.download_button(f"📎 {a['filename']}", data, a["filename"], key=f"a{a['id']}")
            for h in r["history"]:
                st.markdown(f"- `{h['at'][:16].replace('T', ' ')}` **{h['label']}** {h['comment']}")
            nexts = {"SUBMITTED": ["IN_PROGRESS", "REJECTED"],
                     "IN_PROGRESS": ["INFO_REQUESTED", "DONE", "REJECTED"],
                     "INFO_REQUESTED": ["IN_PROGRESS", "REJECTED"]}.get(r["status"], [])
            if nexts:
                c1, c2 = st.columns([1, 2])
                new = c1.selectbox("Nouveau statut", nexts, format_func=REQ_STATUS.get, key=f"s{r['reference']}")
                com = c2.text_input("Commentaire", key=f"c{r['reference']}")
                if st.button("Appliquer", key=f"b{r['reference']}"):
                    if api.post(f"/admin/requests/{r['reference']}/status",
                                json={"new_status": new, "comment": com}):
                        st.rerun()


def survey_stats() -> None:
    header("Statistiques de l'enquête", "Indicateurs calculés depuis la base · réponses anonymes")
    synth = st.toggle("Inclure les données synthétiques (démonstration uniquement)", value=False)
    if synth:
        st.warning("Affichage de données FICTIVES de démonstration : à ne jamais utiliser comme résultats "
                   "de recherche.")
    rows = api.get("/admin/survey/responses", params={"include_synthetic": synth}) or []
    stats = api.get("/admin/survey/stats", params={"include_synthetic": synth}) or {}
    if not rows:
        st.info("Aucune réponse réelle enregistrée pour le moment.")
        return
    df = pd.DataFrame(rows)
    for c in stx.add_dimension_scores(df.head(0)).columns:
        if c not in df.columns:
            df[c] = pd.NA
    for col in [*[c for items in stx.DIM_ITEMS.values() for c in items], "global_score"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    s = stats.get("summary", {})
    d = s.get("dimensions", {})
    c = st.columns(5)
    kpi(c[0], "Participants", s.get("n", 0))
    kpi(c[1], "Note globale", f"{s.get('note_globale_moyenne', 0)}/10")
    kpi(c[2], "Satisfaction", d.get("satisfaction", {}).get("moyenne"))
    kpi(c[3], "Facilité", d.get("facilite", {}).get("moyenne"))
    kpi(c[4], "Confiance", d.get("confiance", {}).get("moyenne"))
    c = st.columns(5)
    kpi(c[0], "Rapidité perçue", d.get("rapidite", {}).get("moyenne"))
    kpi(c[1], "Accessibilité", d.get("accessibilite", {}).get("moyenne"))
    kpi(c[2], "Qualité de service", d.get("qualite", {}).get("moyenne"))
    kpi(c[3], "Mobile Money", d.get("mobile_money", {}).get("moyenne"))
    kpi(c[4], "Intention d'adoption", round(df["SG3"].astype(float).mean(), 2) if "SG3" in df else None)
    st.caption(f"Réponses réelles : {stats.get('real_responses', 0)} · synthétiques : "
               f"{stats.get('synthetic_responses', 0)} · issues de tests en simulation : "
               f"{stats.get('simulation_only', 0)}. Les scores sont des perceptions déclarées "
               "(échelle de 1 à 5) et non des mesures objectives.")
    figs = [viz.participants_pie(df), viz.dimension_scores(df)]
    for cat in ("etudiant", "enseignant"):
        if (df.respondent_category == cat).any():
            figs.append(viz.satisfaction_hist(df, cat))
    figs += [viz.category_comparison(df), viz.radar(df), viz.score_distribution(df),
             viz.payment_preferences(df), viz.difficulties(df), viz.satisfaction_by_method(df),
             viz.evolution(df), viz.correlations(df)]
    for i in range(0, len(figs), 2):
        cols = st.columns(2)
        for col, fig in zip(cols, figs[i:i + 2]):
            col.plotly_chart(fig, width="stretch")
    st.subheader("Fiabilité et comparaison des groupes")
    st.dataframe(pd.DataFrame([{"Dimension": v["label"], "Moyenne": v["moyenne"], "Écart-type": v["ecart_type"],
                                "n": v["n"], "Alpha de Cronbach": None if v["alpha_cronbach"] is None
                                else round(v["alpha_cronbach"], 3)} for v in d.values()]),
                 hide_index=True, width="stretch")
    st.dataframe(pd.DataFrame(stats.get("groups", [])), hide_index=True, width="stretch")
    st.caption("Test de Mann-Whitney (bilatéral) : une p-value < 0,05 suggère une différence de perception "
               "entre étudiants et enseignants, sans établir de causalité.")
    csv = api.get("/admin/survey/export.csv", params={"include_synthetic": synth}, raw=True)
    if csv:
        st.download_button("Exporter les réponses (CSV)", csv, "enquete_enspy.csv", "text/csv")


def usage_metrics() -> None:
    header("Mesures techniques du portail", "Durées et erreurs observées (sessions anonymes)")
    synth = st.toggle("Inclure les mesures synthétiques", value=False, key="m_synth")
    rows = api.get("/admin/metrics", params={"include_synthetic": synth}) or []
    if not rows:
        st.info("Aucune mesure enregistrée.")
        return
    df = pd.DataFrame(rows)
    g = (df.groupby(["metric", "origine"]).agg(n=("duration_ms", "size"),
                                                duree_mediane_s=("duration_ms", lambda x: round(x.median() / 1000, 1)),
                                                etapes_moy=("steps", "mean"), erreurs=("errors", "sum"),
                                                taux_succes=("success", "mean")).round(2).reset_index())
    st.dataframe(g, hide_index=True, width="stretch")
    st.warning("Ces durées mesurent l'usage du portail. Elles ne démontrent pas à elles seules un gain de "
               "temps par rapport au guichet physique, faute de mesures comparables au guichet.")


def accounts_admin() -> None:
    header("Comptes", "Tous les comptes créés sur le portail, avec leur activité")
    rows = api.get("/admin/accounts") or []
    if rows:
        c = st.columns(4)
        kpi(c[0], "Comptes", len(rows))
        kpi(c[1], "Créés par inscription", sum(r["created_via"] == "inscription" for r in rows))
        kpi(c[2], "Étudiants / enseignants",
            f"{sum(r['role'] == 'student' for r in rows)} / {sum(r['role'] == 'teacher' for r in rows)}")
        kpi(c[3], "En ligne maintenant", sum(r["online"] for r in rows))
        df = pd.DataFrame(rows)
        origin = st.multiselect("Origine", sorted(df.created_via.unique()))
        view = df[df.created_via.isin(origin)] if origin else df
        view = view.assign(appareils=view.devices.apply(", ".join),
                           en_ligne=view.online.map({True: "En ligne", False: ""}),
                           etat=view.is_active.map({True: "Actif", False: "Désactivé"}))
        st.dataframe(view[["full_name", "matricule", "email", "role", "department", "created_via", "created_at",
                           "last_login", "logins", "appareils", "en_ligne", "etat"]].rename(columns={
            "full_name": "Nom", "matricule": "Matricule", "email": "Adresse", "role": "Rôle",
            "department": "Filière / service", "created_via": "Origine", "created_at": "Inscrit le",
            "last_login": "Dernière connexion", "logins": "Connexions", "appareils": "Appareils",
            "en_ligne": "En ligne", "etat": "État"}), hide_index=True, width="stretch")
    with st.form("new_user", clear_on_submit=True):
        st.subheader("Créer un compte")
        c1, c2 = st.columns(2)
        mat, name = c1.text_input("Matricule"), c2.text_input("Nom complet")
        email, pwd = c1.text_input("Adresse électronique"), c2.text_input("Mot de passe initial", type="password")
        role = st.selectbox("Rôle", ["student", "teacher", "finance_manager", "request_agent",
                                     "survey_analyst", "admin_tech"])
        if st.form_submit_button("Créer le compte", type="primary"):
            if api.post("/admin/users", json={"matricule": mat, "full_name": name, "email": email,
                                              "password": pwd, "role": role}):
                st.success("Compte créé. Communiquez le mot de passe initial à son titulaire.")
                st.rerun()
    if rows:
        u = st.selectbox("Activer / désactiver un compte", rows,
                         format_func=lambda u: f"{u['full_name']} ({u['email']}) · {'actif' if u['is_active'] else 'désactivé'}")
        if st.button("Basculer l'état du compte"):
            if api.post(f"/admin/users/{u['id']}/toggle"):
                st.rerun()


def sessions_admin() -> None:
    header("Sessions et connexions", "Qui utilise le portail, depuis quel appareil et quand")
    data = api.get("/admin/sessions") or {}
    if not data:
        return
    k = data["kpis"]
    c = st.columns(4)
    kpi(c[0], "Connectés maintenant", k["online"])
    kpi(c[1], "Connexions (24 h)", k["logins_24h"])
    kpi(c[2], "Comptes créés par inscription", k["registered"])
    kpi(c[3], "Échecs de connexion (24 h)", k["failed_24h"])
    if data["alerts"]:
        st.warning("**Alertes**  \n" + "  \n".join(data["alerts"]))
    else:
        st.success("Aucune alerte de sécurité.")
    st.subheader("Connectés en ce moment")
    if not data["online"]:
        st.info("Personne n'est connecté pour le moment.")
    for s_ in data["online"]:
        a, b, c3 = st.columns([3, 3, 1])
        a.markdown(f"**{s_['full_name']}**  \n{s_['email']}")
        b.markdown(f"{s_['device']}  \ndepuis {s_['started_at'][11:16]}, actif à {s_['last_seen'][11:16]} (UTC)")
        if c3.button("Fermer", key=f"close_{s_['id']}"):
            if api.post(f"/admin/sessions/{s_['id']}/close"):
                st.rerun()
    st.caption("« En ligne » = activité dans les 10 dernières minutes.")
    st.subheader("Historique des connexions")
    hist = pd.DataFrame(data["history"])
    if not hist.empty:
        who = st.selectbox("Compte", ["Tous", *sorted(hist.email.unique())])
        if who != "Tous":
            hist = hist[hist.email == who]
        st.dataframe(hist[["started_at", "full_name", "role", "device", "duration_min", "state"]].rename(columns={
            "started_at": "Début (UTC)", "full_name": "Utilisateur", "role": "Rôle", "device": "Appareil",
            "duration_min": "Durée (min)", "state": "État"}), hide_index=True, width="stretch")
    if data["failed_logins"]:
        st.subheader("Échecs de connexion récents")
        st.dataframe(pd.DataFrame(data["failed_logins"]).rename(columns={"at": "Date (UTC)", "email": "Adresse saisie",
                                                                         "ip": "Adresse IP"}),
                     hide_index=True, width="stretch")


def audit_page() -> None:
    header("Journal d'audit", "500 derniers événements sensibles")
    st.dataframe(pd.DataFrame(api.get("/admin/audit") or []), hide_index=True, width="stretch")


def synthetic_admin() -> None:
    header("Données synthétiques", "Réponses fictives servant uniquement à la démonstration")
    st.write("Les données synthétiques sont exclues par défaut de toutes les analyses. Avant la collecte "
             "réelle, supprimez-les définitivement.")
    if st.button("Supprimer toutes les données synthétiques", type="primary"):
        r = api.call("DELETE", "/admin/synthetic")
        if r:
            st.success(f"{r['deleted_responses']} réponses et {r['deleted_metrics']} mesures supprimées.")
