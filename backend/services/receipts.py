"""Génération des reçus PDF (ReportLab)."""
from __future__ import annotations

import io
import os

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas

from backend.models import PaymentOrder
from backend.payment_providers import OPERATORS

LOGO = os.path.join(os.path.dirname(__file__), "..", "..", "assets", "enspy_logo.png")
NAVY = colors.HexColor("#0B2545")
GREEN = colors.HexColor("#1B873F")
WATERMARK = {
    "simulation": "PAIEMENT SIMULÉ — DOCUMENT SANS VALEUR OFFICIELLE",
    "sandbox": "PAIEMENT DE TEST (SANDBOX) — DOCUMENT SANS VALEUR OFFICIELLE",
    "production": None,
}


def fmt_xaf(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " FCFA"


def build_receipt(order: PaymentOrder, tx_id: str | None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    c.setTitle(f"Reçu {order.reference}")

    c.setFillColor(NAVY)
    c.rect(0, h - 3.2 * cm, w, 3.2 * cm, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(2 * cm, h - 1.6 * cm, "ENSPY FINANCE CONNECT")
    c.setFont("Helvetica", 10)
    c.drawString(2 * cm, h - 2.3 * cm, "École Nationale Supérieure Polytechnique de Yaoundé")
    c.drawString(2 * cm, h - 2.8 * cm, "Prototype académique non officiel")
    if os.path.exists(LOGO):
        c.setFillColor(colors.white)
        c.circle(w - 2.6 * cm, h - 1.6 * cm, 1.35 * cm, fill=1, stroke=0)
        c.drawImage(LOGO, w - 3.85 * cm, h - 2.85 * cm, 2.5 * cm, 2.5 * cm, mask="auto")

    label = WATERMARK.get(order.environment)
    if label:
        c.saveState()
        c.setFillColor(colors.Color(0.8, 0.1, 0.1, alpha=0.18))
        c.setFont("Helvetica-Bold", 22)
        c.translate(w / 2, h / 2)
        c.rotate(35)
        c.drawCentredString(0, 0, label)
        c.restoreState()
        c.setFillColor(colors.HexColor("#B00020"))
        c.setFont("Helvetica-Bold", 11)
        c.drawCentredString(w / 2, h - 4.2 * cm, label)

    c.setFillColor(NAVY)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(2 * cm, h - 5.4 * cm, "Reçu de paiement")
    rows = [
        ("Référence", order.reference),
        ("Bénéficiaire du service", f"{order.user.full_name} ({order.user.matricule})"),
        ("Service", order.fee.service.label),
        ("Année académique", order.fee.academic_year),
        ("Montant", fmt_xaf(order.amount_xaf)),
        ("Statut du tarif", {"officiel": "Tarif officiel validé",
                             "demonstration": "Montant de démonstration (non officiel)",
                             "a_valider": "Tarif à valider"}[order.fee.tariff_status]),
        ("Moyen de paiement", OPERATORS.get(order.provider, order.provider)),
        ("Numéro payeur", order.msisdn[:3] + "****" + order.msisdn[-2:]),
        ("Transaction opérateur", tx_id or "-"),
        ("Date de confirmation", f"{order.confirmed_at:%d/%m/%Y %H:%M} UTC" if order.confirmed_at else "-"),
        ("Environnement", order.environment),
    ]
    y = h - 6.6 * cm
    for k, v in rows:
        c.setFont("Helvetica", 10)
        c.setFillColor(colors.HexColor("#555555"))
        c.drawString(2 * cm, y, k)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(7.5 * cm, y, str(v))
        c.setStrokeColor(colors.HexColor("#E3E7EE"))
        c.line(2 * cm, y - 0.25 * cm, w - 2 * cm, y - 0.25 * cm)
        y -= 0.85 * cm

    c.setFillColor(GREEN)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(2 * cm, y - 0.4 * cm, "PAIEMENT CONFIRMÉ")
    c.setFillColor(colors.HexColor("#555555"))
    c.setFont("Helvetica", 8)
    c.drawString(2 * cm, 2 * cm, "Document généré automatiquement. Vérifiable auprès du service "
                                 "financier à partir de la référence.")
    c.showPage()
    c.save()
    return buf.getvalue()
