# Phase 1 : analyse fonctionnelle

## 1. Statut des sources

Aucun document officiel de l'ENSPY (arrêté de frais, guide de l'étudiant, procédures comptables)
n'a été fourni pour ce travail. En conséquence :

- **aucune procédure n'est marquée « confirmée »** dans le catalogue de démonstration ;
- les montants livrés sont des **montants de démonstration** (statut `demonstration`) ;
- le passage d'un tarif au statut `officiel` exige la référence du texte qui le fixe, saisie par un
  gestionnaire financier, et seule cette catégorie de tarif peut être encaissée en production.

Légende : **C** confirmée par une source fiable · **V** à vérifier auprès de l'établissement ·
**I** fonctionnalité proposée comme innovation.

## 2. Cartographie des processus financiers

### A. Étudiants

| Processus | Statut | Traitement dans le portail |
|---|---|---|
| Frais de concours | V | Service payable (catalogue) |
| Frais d'inscription / droits universitaires | V | Service payable |
| Frais de scolarité (si applicables) | V | Ajout possible au catalogue |
| Paiements administratifs (attestations, relevés) | V | Services payables |
| Demande de reçu | V | Guichet virtuel + reçu PDF automatique |
| Vérification de paiement | V | Guichet virtuel, vérification par le gestionnaire |
| Réclamation financière | V | Guichet virtuel avec historique |
| Demande de remboursement | V | Guichet virtuel (dossier, sans décaissement automatique) |
| Documents associés à des frais | V | Guichet virtuel |
| Consultation de la situation financière | I | Tableau de bord étudiant |
| Suivi des opérations | I | Historique, statuts en temps réel |

### B. Enseignants

| Processus | Statut | Traitement |
|---|---|---|
| Remboursements, frais de mission, frais de déplacement | V | Dossier au guichet + justificatifs |
| Indemnités et vacations | V | Dossier de suivi (aucun paiement initié) |
| Justificatifs administratifs | V | Téléversement contrôlé (type réel, 2 Mo) |
| Réclamations, suivi des dossiers | I | Guichet virtuel |

Aucun enseignant ne peut déclencher un décaissement : le portail produit des dossiers soumis au circuit
de validation de l'établissement.

### C. Administration

| Processus | Statut | Rôle |
|---|---|---|
| Suivi des encaissements, vérification, rapprochement | V | Gestionnaire financier |
| Gestion du catalogue et des tarifs validés | V | Gestionnaire financier |
| Traitement des demandes et réclamations | V | Agent de traitement |
| Analyse de la satisfaction | I | Responsable des enquêtes (données anonymes) |
| Comptes, audit, purge des données synthétiques | I | Administrateur technique |

### D. Autres processus (hors périmètre du prototype, à étudier)

Concours (inscription en ligne complète), laboratoires (contributions TP : service de démonstration),
recherche et projets (suivi de budgets), fournisseurs et achats (circuit de bons de commande),
aides financières (bourses, exonérations). Ces processus relèvent de circuits comptables publics
spécifiques qu'il faut documenter avec les services concernés avant toute digitalisation.

## 3. Besoins par profil

- **Étudiant** : connaître le montant exact, payer sans se déplacer, obtenir une preuve immédiate,
  suivre une réclamation, sans jamais communiquer de code secret.
- **Enseignant** : déposer un dossier complet en une fois, savoir où il en est, recevoir les demandes
  de complément.
- **Administration** : n'encaisser que des frais validés, vérifier chaque paiement auprès du
  prestataire, rapprocher avec les relevés, tracer toutes les actions, accéder aux seules données
  nécessaires à son rôle.

## 4. Mobile Money : intégration directe ou agrégateur

| Critère | Option A : opérateurs en direct | Option B : agrégateur agréé |
|---|---|---|
| Disponibilité | MTN : API Collection documentée publiquement (momodeveloper.mtn.com), sandbox ouverte. Orange : API « Orange Money Web Payment » annoncée pour le Cameroun sur developer.orange.com ; documentation marchand remise après contractualisation | Dépend du prestataire ; à vérifier au cas par cas |
| Conditions d'accès | Deux contrats marchands, deux dossiers KYC, comptes marchands au nom du bénéficiaire légal | Un contrat ; le prestataire doit être autorisé à opérer au Cameroun (à vérifier auprès des autorités monétaires) |
| Complexité technique | Deux intégrations, deux formats de statut | Une seule API |
| Sécurité | Contrôle complet, mais deux surfaces | Dépend du prestataire ; exiger la signature des notifications |
| Coûts | Commissions opérateurs (à obtenir par devis) | Commission de l'agrégateur en plus ou à la place (devis) |
| Confirmation | MTN : interrogation de statut `GET requesttopay/{id}` (callback non signé) | Variable |
| Remboursements | Produits distincts (Disbursement chez MTN), contrat spécifique | Variable |
| Maintenance | Deux évolutions d'API à suivre | Une seule, mais dépendance à un tiers |

**Position retenue** : architecture neutre (interface `PaymentProvider`) permettant l'une ou l'autre
option sans réécriture. Aucun agrégateur n'est recommandé faute d'informations vérifiées ; la sélection
devra s'appuyer sur les devis, l'agrément, la documentation technique et un test sandbox.

## 5. Limites méthodologiques pour l'étude

- Les répondants ayant testé la simulation sont identifiés comme tels (`environment = simulation`,
  `real_payment_done = false`).
- Les durées mesurées portent sur le portail. Un gain de temps par rapport au guichet physique ne peut
  être affirmé qu'avec des mesures comparables au guichet (chronométrage, files d'attente).
- Les scores sont des **perceptions déclarées**. Le tableau de bord distingue perceptions, mesures
  observées et données de simulation ; les 150 réponses synthétiques sont exclues par défaut et
  supprimables avant la collecte réelle.
