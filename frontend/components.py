"""Composants visuels réutilisables."""
from __future__ import annotations

import os

import streamlit as st

STATUS_STYLE = {
    "CONFIRMED": ("ok", "✅"), "DONE": ("ok", "✅"),
    "PENDING": ("wait", "⏳"), "INITIATED": ("wait", "⏳"), "CREATED": ("wait", "🕓"),
    "SUBMITTED": ("info", "📨"), "IN_PROGRESS": ("wait", "⚙️"), "INFO_REQUESTED": ("warn", "📎"),
    "FAILED": ("ko", "❌"), "EXPIRED": ("ko", "⌛"), "REJECTED": ("ko", "⛔"),
}
OPERATORS = {"mtn_momo": "MTN Mobile Money", "orange_money": "Orange Money"}


def load_css() -> None:
    path = os.path.join(os.path.dirname(__file__), "styles", "style.css")
    with open(path, encoding="utf-8") as f:
        st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)


def fcfa(amount: int | None) -> str:
    return "-" if amount is None else f"{amount:,}".replace(",", " ") + " FCFA"


def badge(status: str, label: str) -> str:
    cls, icon = STATUS_STYLE.get(status, ("info", "•"))
    return f'<span class="badge badge-{cls}">{icon} {label}</span>'


def kpi(col, label: str, value, help_text: str | None = None) -> None:
    col.markdown(f'<div class="kpi"><div class="kpi-label">{label}</div>'
                 f'<div class="kpi-value">{value}</div></div>', unsafe_allow_html=True)
    if help_text:
        col.caption(help_text)


def env_banner(env: dict | None) -> None:
    if not env:
        return
    cls = {"simulation": "env-sim", "sandbox": "env-sbx", "production": "env-prd"}[env["environment"]]
    msg = env["label"]
    if env.get("academic_prototype"):
        msg += " · Prototype académique : aucun encaissement officiel"
    st.markdown(f'<div class="env {cls}">{msg}</div>', unsafe_allow_html=True)


def header(title: str, subtitle: str = "") -> None:
    st.markdown(f'<div class="page-title">{title}</div>', unsafe_allow_html=True)
    if subtitle:
        st.markdown(f'<div class="page-sub">{subtitle}</div>', unsafe_allow_html=True)
