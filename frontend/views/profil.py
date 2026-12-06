"""Profil de l'utilisateur et changement de mot de passe."""
from __future__ import annotations

import streamlit as st

from frontend import api_client as api
from frontend.components import header


def profile_page(user: dict) -> None:
    header("Mon profil", user["role_label"])
    left, right = st.columns(2)
    with left:
        st.markdown(f'<div class="card"><b>{user["full_name"]}</b><br><small>{user["email"]}</small></div>',
                    unsafe_allow_html=True)
        st.table({"Information": ["Matricule", "Rôle", "Service / filière", "Compte créé le", "Origine"],
                  "Valeur": [user["matricule"], user["role_label"], user.get("department") or "-",
                             user["created_at"][:10], user.get("created_via", "-")]})
    with right:
        st.subheader("Changer de mot de passe")
        with st.form("pwd", clear_on_submit=True):
            cur = st.text_input("Mot de passe actuel", type="password")
            new = st.text_input("Nouveau mot de passe (8 caractères, lettres et chiffres)", type="password")
            conf = st.text_input("Confirmation", type="password")
            if st.form_submit_button("Mettre à jour", type="primary"):
                r = api.post("/auth/change-password", json={"current_password": cur, "new_password": new,
                                                           "new_password_confirm": conf})
                if r:
                    st.success(r["message"])
        if "pay" in user.get("permissions", []):
            st.subheader("Code de paiement")
            st.caption("Code à 5 chiffres demandé à chaque paiement. Pour le changer, ou si vous l'avez oublié, "
                       "confirmez avec votre mot de passe. N'utilisez jamais votre code secret Mobile Money.")
            with st.form("pin", clear_on_submit=True):
                pwd = st.text_input("Mot de passe", type="password", key="pin_pwd")
                c1, c2 = st.columns(2)
                p1 = c1.text_input("Nouveau code (5 chiffres)", type="password", max_chars=5)
                p2 = c2.text_input("Confirmation du code", type="password", max_chars=5)
                if st.form_submit_button("Enregistrer mon code", type="primary"):
                    r = api.post("/auth/payment-pin", json={"password": pwd, "new_pin": p1, "new_pin_confirm": p2})
                    if r:
                        st.session_state.pop("pin_token", None)
                        st.success(r["message"])
