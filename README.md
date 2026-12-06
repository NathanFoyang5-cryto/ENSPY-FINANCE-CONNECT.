---
title: ENSPY Finance Connect
emoji: 💳
colorFrom: blue
colorTo: green
sdk: docker
app_port: 8501
pinned: false
---

# ENSPY FINANCE CONNECT

> « Simplifier les paiements, digitaliser les démarches, améliorer votre expérience. »

Portail financier universitaire de l'École Nationale Supérieure Polytechnique de Yaoundé (prototype académique),
réalisé pour le projet : **« Impact de la transformation digitale des services financiers sur la qualité de
service et la satisfaction des étudiants et enseignants à l'ENSPY »**.

Deux missions :
- **A. Digitalisation** : catalogue des services, paiement Mobile Money (MTN MoMo, Orange Money), reçus PDF,
  historique, guichet virtuel avec suivi des dossiers, espaces d'administration par rôle.
- **B. Évaluation scientifique** : questionnaire anonyme (8 dimensions, Likert 1 à 5, note 0 à 10),
  mesures techniques d'usage, tableau de bord statistique (12 graphiques Plotly, alpha de Cronbach,
  Mann-Whitney, corrélations de Spearman), export CSV.

**Mise en ligne la plus simple : Streamlit Community Cloud seul, voir `docs/DEPLOIEMENT.md`.**

> ⚠️ Tant qu'aucune autorisation institutionnelle n'est obtenue, l'application fonctionne en **simulation** :
> aucune transaction réelle, montants de démonstration non officiels, reçus marqués
> « PAIEMENT SIMULÉ — DOCUMENT SANS VALEUR OFFICIELLE ».

## Démarrage rapide (5 minutes)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # facultatif en simulation
streamlit run frontend/app.py                           # mode intégré : l'API tourne dans Streamlit
# ou, avec une API séparée (documentation interactive sur http://localhost:8000/docs) :
python -m scripts.seed_demo && uvicorn backend.main:app --port 8000
API_BASE_URL=http://localhost:8000 streamlit run frontend/app.py
```

Comptes de démonstration (mot de passe commun `Demo2026!`, simulation uniquement) :

| Rôle | Adresse |
|---|---|
| Étudiant | etudiant1@demo.enspy.cm |
| Enseignant | enseignant1@demo.enspy.cm |
| Gestionnaire financier | finance@demo.enspy.cm |
| Agent de traitement des demandes | agent@demo.enspy.cm |
| Responsable de l'analyse des enquêtes | analyste@demo.enspy.cm |
| Administrateur technique | admin.tech@demo.enspy.cm |

Tests : `pytest -q` (26 tests, base temporaire isolée).

## Comptes et connexions

- **Inscription libre** des étudiants et enseignants (onglet « Créer un compte ») ; les comptes du personnel sont créés par l'administrateur technique.
- **Mon profil** : informations du compte et changement de mot de passe (les autres sessions du compte sont alors fermées).
- **Sessions** : chaque connexion ouvre une session liée au jeton (type d'appareil, système, navigateur). L'administrateur voit dans **Comptes** tous les comptes créés avec leur dernière connexion et leurs appareils, et dans **Sessions et connexions** les personnes en ligne, l'historique, les échecs de connexion et les alertes. Il peut **fermer une session à distance** : le jeton est refusé dès l'appel suivant.
- L'écran de connexion informe les usagers que leurs connexions sont enregistrées.
- Logos : `assets/app_logo.svg` (application) et `assets/enspy_logo.png` (école, dans l'interface et sur les reçus PDF), avec la mention « prototype non officiel ».

## Scénario de validation (jury)

1. Connexion étudiant, **Payer un service**, choix du frais, MTN ou Orange, numéro `6XXXXXXXX`.
2. Scénario « Paiement réussi », création de la demande : une référence `EFC-SIM-...` est attribuée.
3. **Vérifier le statut** : statut Confirmé, **téléchargement du reçu** PDF de démonstration.
4. **Mes paiements** : l'opération figure dans l'historique.
5. **Guichet virtuel** : dépôt d'une demande (avec justificatif PDF/PNG/JPEG).
6. Connexion agent : traitement de la demande (En cours, Complément demandé, Traitée...).
7. Connexion gestionnaire financier : transactions, vérification, rapprochement, indicateurs.
8. Retour étudiant : **Questionnaire** (consentement, réponses anonymes).
9. Connexion analyste : statistiques actualisées, inclusion facultative des données synthétiques, export CSV.

Les autres scénarios de simulation (refus, attente, expiration, erreur technique, double paiement) sont
sélectionnables dans l'écran de paiement. Sans sélection, le dernier chiffre du numéro fixe le scénario
(0 refus, 1 attente, 2 expiration, 3 erreur technique, autre réussite).

## Architecture

```
Navigateur ── Streamlit (frontend/) ──HTTPS + jeton JWT──▶ FastAPI (backend/) ──▶ PostgreSQL / SQLite
                                                              │
                                     notifications ◀──────────┤──▶ Adaptateurs de paiement
                                    (/api/webhooks/*)          │    simulation | MTN MoMo | Orange (désactivé)
```

- Toute la logique de paiement est côté backend ; Streamlit ne détient aucun secret de prestataire.
- Un paiement n'est confirmé qu'après vérification auprès du prestataire (API de statut ou notification
  authentifiée), jamais sur la foi du frontend.
- Idempotence : clé par demande de paiement, référence prestataire unique (UUID v4), table
  `payment_events` avec contrainte d'unicité : une notification reçue deux fois ne valide qu'une fois.
- Séparation des environnements : variable `PAYMENT_ENV`, base distincte par environnement
  (`app_meta.environment` vérifiée au démarrage), références préfixées `SIM` / `SBX` / `PRD`,
  production bloquée sans `PRODUCTION_ENABLED=true`, secret fort et PostgreSQL.
- Données de recherche : `survey_responses` n'a **aucune** clé vers `users` ; la table
  `survey_participations` empêche seulement les doublons.

```
enspy_finance_connect/
├── backend/            main.py · db.py · models.py · schemas.py
│   ├── api/            auth · payments (+ webhooks) · requests · survey · admin
│   ├── core/           config.py (environnements) · security.py (PBKDF2, JWT, rôles, audit)
│   ├── services/       payments (machine à états) · receipts (ReportLab) · requests · survey
│   └── payment_providers/  base · simulation · mtn_momo (API Collection documentée)
├── frontend/           app.py · api_client.py · components.py · views/ (usager, profil, survey, admin) · styles/
├── analytics/          statistics.py · visualizations.py
├── scripts/seed_demo.py
├── assets/             app_logo.svg · enspy_logo.png
├── tests/              conftest.py · test_platform.py · test_accounts_sessions.py
├── database/migrations/README.md
├── docs/               ANALYSE_FONCTIONNELLE.md · DEPLOIEMENT.md
├── web/index.html      version web de démonstration en un seul fichier (Netlify, GitHub Pages)
└── ENSPY_Finance_Connect.ipynb   notebook qui recrée et démontre tout le projet
```

## Modèle de données

`users`, `financial_services`, `fee_catalog` (montants entiers en FCFA, statut du tarif :
officiel / démonstration / à valider, référence du texte officiel obligatoire pour « officiel »),
`payment_orders`, `payment_attempts`, `payment_transactions` (une seule par ordre, rapprochement),
`payment_events`, `service_requests`, `request_status_history`, `request_attachments`,
`survey_participations`, `survey_responses`, `survey_answers`, `usage_metrics`, `user_sessions`, `audit_logs`, `app_meta`.
Les rôles sont une colonne contrainte (`CHECK`) associée à une matrice de permissions dans
`backend/core/security.py` ; l'assistance est une catégorie du guichet virtuel (pas de table `support_tickets`
séparée, pour rester simple).

## Ce qui est réel, simulé ou désactivé

| Élément | État |
|---|---|
| Portail, comptes, rôles, guichet, reçus, enquête, statistiques | Fonctionnels et testés |
| Paiements MTN / Orange en simulation | Fonctionnels, aucun appel réseau |
| Adaptateur MTN MoMo (sandbox / production) | Codé selon la documentation officielle, testé sur un serveur fictif ; **jamais testé avec de vrais identifiants** |
| Orange Money Cameroun | **Désactivé** : endpoints marchands non publics, prérequis listés dans l'application |
| Remboursements via prestataire | Non pris en charge (gérés comme demandes au guichet) |
| Tarifs officiels ENSPY | **Non fournis** : à saisir par le gestionnaire financier avec leur référence |

Voir `docs/ANALYSE_FONCTIONNELLE.md` (cartographie, comparaison direct/agrégateur) et `docs/DEPLOIEMENT.md`
(déploiement, sandbox, liste de vérification avant production).
