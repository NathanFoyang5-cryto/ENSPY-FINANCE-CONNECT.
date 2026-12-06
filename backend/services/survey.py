"""Questionnaire scientifique : 8 dimensions, échelle de Likert 1 à 5, note globale 0 à 10."""
from __future__ import annotations

SURVEY_VERSION = "v1"
LIKERT = {1: "Pas du tout d'accord", 2: "Plutôt pas d'accord", 3: "Neutre",
          4: "Plutôt d'accord", 5: "Tout à fait d'accord"}

DIMENSIONS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "facilite": ("Facilité d'utilisation", [
        ("FU1", "La navigation dans le portail est intuitive."),
        ("FU2", "Les opérations sont simples à réaliser."),
        ("FU3", "Les instructions sont faciles à comprendre.")]),
    "rapidite": ("Rapidité perçue", [
        ("RP1", "Les démarches se réalisent rapidement."),
        ("RP2", "Le portail réduit les délais de traitement."),
        ("RP3", "Le processus est efficace.")]),
    "accessibilite": ("Accessibilité", [
        ("AC1", "Je peux utiliser le portail facilement depuis un téléphone."),
        ("AC2", "Les informations financières sont disponibles quand j'en ai besoin."),
        ("AC3", "Les services sont faciles d'accès.")]),
    "confiance": ("Confiance", [
        ("CF1", "J'ai confiance dans la plateforme."),
        ("CF2", "Les confirmations de paiement sont claires."),
        ("CF3", "Les opérations sont transparentes."),
        ("CF4", "Je me sens en sécurité en utilisant le portail.")]),
    "qualite": ("Qualité de service", [
        ("QS1", "Les fonctionnalités proposées sont pertinentes."),
        ("QS2", "Les services proposés sont utiles."),
        ("QS3", "L'assistance proposée est de bonne qualité."),
        ("QS4", "Le portail simplifie les démarches administratives.")]),
    "mobile_money": ("Mobile Money", [
        ("MM1", "Le paiement par Mobile Money est facile."),
        ("MM2", "Le paiement mobile est utile pour les frais universitaires."),
        ("MM3", "J'accepterais de régler mes frais universitaires par Mobile Money."),
        ("MM4", "J'ai confiance dans le processus de paiement mobile.")]),
    "satisfaction": ("Satisfaction globale", [
        ("SG1", "Je suis globalement satisfait(e) du portail."),
        ("SG2", "Mon expérience d'utilisation a été positive."),
        ("SG3", "J'ai l'intention de réutiliser le portail."),
        ("SG4", "Je recommanderais le portail à d'autres usagers.")]),
    "comparaison": ("Comparaison avec le guichet physique", [
        ("CP1", "Le portail me ferait gagner du temps par rapport au guichet physique."),
        ("CP2", "Le portail m'éviterait des déplacements."),
        ("CP3", "Le portail est plus accessible que le guichet physique."),
        ("CP4", "Le portail est plus simple que le guichet physique.")]),
}
# Les items Mobile Money sont facultatifs (sans objet si aucun paiement n'a été testé).
OPTIONAL_DIMENSIONS = {"mobile_money"}
ITEM_TO_DIMENSION = {code: dim for dim, (_, items) in DIMENSIONS.items() for code, _ in items}
SERVICES_TESTED = {"paiement": "Paiement de frais", "guichet": "Guichet virtuel",
                   "consultation": "Consultation / historique", "remboursement": "Demande de remboursement"}

CONSENT_TEXT = (
    "Ce questionnaire s'inscrit dans un projet de recherche de l'ENSPY sur la transformation "
    "digitale des services financiers. Votre participation est volontaire et n'a aucune "
    "incidence sur l'accès aux services. Les réponses sont enregistrées sans lien avec votre "
    "compte : seule votre participation est notée pour éviter les doublons. Seules les "
    "personnes chargées de l'analyse accèdent aux résultats agrégés. Les données sont "
    "conservées pendant la durée du projet puis supprimées ou archivées de façon anonyme."
)


def items_payload() -> dict:
    return {"version": SURVEY_VERSION, "likert": LIKERT, "consent_text": CONSENT_TEXT,
            "services_tested": SERVICES_TESTED,
            "dimensions": [{"code": d, "label": lbl, "optional": d in OPTIONAL_DIMENSIONS,
                            "items": [{"code": c, "text": t} for c, t in items]}
                           for d, (lbl, items) in DIMENSIONS.items()]}
