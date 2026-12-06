# Déploiement

## Déploiement simple : Streamlit Community Cloud seul (environ 15 minutes, gratuit)

L'API FastAPI tourne à l'intérieur de l'application Streamlit (mode intégré) : un seul site à configurer.

1. **GitHub** : créer un dépôt public `enspy-finance-connect` et y déposer le CONTENU du dossier
   `enspy_finance_connect` (Add file > Upload files). `requirements.txt` et `frontend/` doivent être à la racine.
2. **Streamlit Community Cloud** (share.streamlit.io) : se connecter avec GitHub, Create app, choisir le dépôt,
   branche `main`, fichier principal `frontend/app.py`, et une adresse (par exemple `enspy-finance-connect`).
3. **Advanced settings** : Python 3.12 ; dans Secrets, coller le contenu de `.streamlit/secrets.toml.example`
   en remplaçant les valeurs (`DEMO_PASSWORD` et `JWT_SECRET` au minimum). Deploy.
4. **Tester** : créer un compte, payer en simulation, puis se connecter avec `admin.tech@demo.enspy.cm` et le
   `DEMO_PASSWORD` choisi pour voir les comptes et les connexions.

Tous les visiteurs utilisent la même instance : le groupe partage les mêmes données. Sans `DATABASE_URL`,
la base est un fichier SQLite effacé quand Streamlit redémarre l'application (mise à jour du code, mise en
veille après une longue inactivité). Pour conserver les données, créer une base PostgreSQL gratuite chez un
fournisseur en ligne et coller son adresse de connexion dans le secret `DATABASE_URL`.

## Déploiement complet : API sur Render + interface sur Streamlit (environ 30 minutes, gratuit)

Résultat : une API sur `https://enspy-finance-api.onrender.com` (Render, avec PostgreSQL) et l'interface sur
`https://<nom-choisi>.streamlit.app` (Streamlit Community Cloud). Tout le groupe partage les mêmes données.

1. **GitHub** : créer un compte, puis un dépôt `enspy-finance-connect`. Décompresser l'archive et déposer
   le CONTENU du dossier `enspy_finance_connect` à la racine du dépôt (Add file > Upload files, ou `git push`).
   Vérifier que `render.yaml`, `requirements.txt`, `backend/`, `frontend/` sont à la racine.
2. **Render** (render.com) : se connecter avec GitHub, puis New > Blueprint, choisir le dépôt. Render lit
   `render.yaml` et crée la base PostgreSQL et l'API. Il demande `DEMO_PASSWORD` : choisir un mot de passe
   connu du seul groupe (8 caractères, lettres et chiffres). Attendre « Live », puis ouvrir
   `https://<adresse-render>/health` : la réponse doit être `{"status":"ok","environment":"simulation"}`.
3. **Streamlit Community Cloud** (share.streamlit.io) : se connecter avec GitHub, Create app, choisir le dépôt,
   branche `main`, fichier `frontend/app.py`, et un nom d'adresse (par exemple `enspy-finance-connect`).
   Dans Advanced settings : Python 3.12, et dans Secrets :
   `API_BASE_URL = "https://<adresse-render>"`. Déployer.
4. **Tester** : ouvrir l'adresse Streamlit, créer un compte étudiant, payer en simulation, puis se connecter
   avec `admin.tech@demo.enspy.cm` et le `DEMO_PASSWORD` choisi : le compte et la connexion apparaissent dans
   Comptes et dans Sessions et connexions.

Limites des offres gratuites, à vérifier sur les sites des hébergeurs au moment du déploiement :
- l'API gratuite de Render se met en veille après une période d'inactivité ; la première page peut mettre
  environ une minute à s'afficher. Ouvrir le site quelques minutes avant une démonstration ;
- la base PostgreSQL gratuite de Render a une durée de vie limitée : noter la date d'expiration affichée
  par Render et prévoir une base payante ou un autre fournisseur pour un usage durable ;
- les comptes de démonstration restent dans la base : ne jamais publier `DEMO_PASSWORD`.
- les comptes étudiants de démonstration ont un code de paiement à 5 chiffres (`24680` par défaut) : sur un site public, définir aussi le secret `DEMO_PIN`.


## 1 à 6. Installation locale et tests en simulation

```bash
# 1. Python 3.11 ou plus récent : https://www.python.org/downloads/
python --version
# 2. Dépendances
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# 3. Base de données (SQLite : data/enspy_simulation.db)
python -m scripts.seed_demo
# 4. API
uvicorn backend.main:app --reload --port 8000
# 5. Interface
streamlit run frontend/app.py
# 6. Tests automatisés puis test manuel du parcours de paiement
pytest -q
```

## 7. Dépôt GitHub

```bash
git init && git add . && git commit -m "ENSPY FINANCE CONNECT : version initiale"
git branch -M main
git remote add origin https://github.com/<compte>/enspy-finance-connect.git
git push -u origin main
```
Le fichier `.gitignore` exclut `.env`, `data/` et `.streamlit/secrets.toml`.

## 8. Frontend sur Streamlit Community Cloud

1. https://share.streamlit.io, « New app », dépôt et branche `main`, fichier `frontend/app.py`.
2. « Advanced settings », Secrets :
   ```toml
   API_BASE_URL = "https://<votre-backend>.example.com"
   ```
3. Streamlit Cloud ne reçoit pas de webhooks : seuls les appels sortants vers l'API sont utilisés.

## 9. Backend FastAPI sur un hébergement HTTPS

Tout hébergeur Python avec HTTPS convient (Render, Railway, Fly.io, VPS avec Nginx et Let's Encrypt).
- Commande de build : `pip install -r requirements.txt`
- Commande de démarrage : `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
- Vérification : `curl https://<backend>/health`

## 10. PostgreSQL

Créer une base hébergée distincte **par environnement** (ex. `enspy_simulation`, `enspy_sandbox`,
plus tard `enspy_live` sur une instance séparée), puis :
```
DATABASE_URL=postgresql+psycopg2://user:motdepasse@hote:5432/enspy_simulation
```
Les tables sont créées au démarrage. Pour faire évoluer le schéma en production, adopter Alembic
(voir `database/migrations/README.md`). Initialisation de démonstration :
`python -m scripts.seed_demo` (refusé hors simulation).

## 11. Secrets (variables d'environnement du backend)

`PAYMENT_ENV`, `DATABASE_URL`, `JWT_SECRET` (générer avec
`python -c "import secrets;print(secrets.token_urlsafe(48))"`), `CORS_ORIGINS`, `SIM_WEBHOOK_SECRET`,
puis les variables `MTN_*` le moment venu. Ne jamais les placer dans le dépôt ni dans Streamlit.

## 12. Communication entre services

```bash
curl https://<backend>/api/environment
curl -X POST https://<backend>/api/auth/login -H "Content-Type: application/json" \
     -d '{"email":"etudiant1@demo.enspy.cm","password":"Demo2026!"}'
```
Puis ouvrir l'application Streamlit et réaliser le scénario de validation du README.

## 13 et 14. Sandbox MTN MoMo

1. Créer un compte sur https://momodeveloper.mtn.com et s'abonner au produit **Collection**.
2. Créer l'API User et l'API Key (API de provisioning sandbox, avec un UUID v4 comme `X-Reference-Id`).
3. Configurer le backend sandbox (base distincte) :
   ```
   PAYMENT_ENV=sandbox
   DATABASE_URL=postgresql+psycopg2://.../enspy_sandbox
   MTN_COLLECTION_SUBSCRIPTION_KEY=...
   MTN_API_USER=<uuid>
   MTN_API_KEY=...
   MTN_TARGET_ENVIRONMENT=sandbox
   MTN_CURRENCY=EUR            # la sandbox MTN n'accepte que l'EUR
   MTN_CALLBACK_URL=https://<backend>/api/webhooks/mtn   # facultatif
   ```
4. Créer un tarif de test dans le catalogue, payer depuis l'espace étudiant avec un numéro de test
   de la sandbox MTN, puis « Vérifier le statut ».
5. Orange Money reste désactivé jusqu'à réception de la documentation marchand Cameroun ; les prérequis
   sont affichés dans l'écran de paiement et dans `backend/payment_providers/__init__.py`.

Remarque : le numéro est transmis au format `237` + 9 chiffres. Les numéros de test de la sandbox MTN
ont un autre format ; adapter `MtnMomoProvider.initiate` si nécessaire pendant la phase sandbox.

## 15. Liste de vérification avant toute activation en production

La capacité technique d'initier un paiement ne vaut pas autorisation d'encaisser des frais universitaires.

- [ ] Accord écrit de l'établissement (Direction de l'ENSPY, Université de Yaoundé I)
- [ ] Bénéficiaire légal des paiements identifié ; agent comptable informé
- [ ] Liste des frais à encaisser validée, avec références des textes, saisie en statut `officiel`
- [ ] Compte(s) marchand(s) ouvert(s) au nom du bénéficiaire légal
- [ ] Contrats signés avec l'opérateur ou l'agrégateur ; conditions de commission connues
- [ ] Obligations réglementaires vérifiées (paiements électroniques, comptabilité publique,
      protection des données personnelles au Cameroun)
- [ ] Identifiants de production stockés dans le gestionnaire de secrets de l'hébergeur
- [ ] Campagne de tests sandbox complète (succès, refus, attente, expiration, notifications répétées)
- [ ] Tests de sécurité : revue de code, analyse des dépendances (`pip-audit`), test d'intrusion,
      HTTPS obligatoire, CORS restreint, sauvegardes de la base
- [ ] Procédure de rapprochement quotidien avec les relevés du prestataire
- [ ] Procédures de remboursement et de gestion des litiges écrites et validées
- [ ] Procédure d'incident (interruption, paiement débité non confirmé, fraude)
- [ ] Information des usagers sur le traitement des données et la conservation
- [ ] Puis seulement : `PAYMENT_ENV=production`, `PRODUCTION_ENABLED=true`, base PostgreSQL dédiée
