# Migrations

En développement, `backend/db.py` crée les tables au démarrage (`Base.metadata.create_all`).
Pour une base déployée qui doit évoluer sans perte de données, utiliser Alembic :

    pip install alembic
    alembic init database/migrations/alembic
    # dans env.py : from backend.db import Base; import backend.models; target_metadata = Base.metadata
    alembic revision --autogenerate -m "schema initial"
    alembic upgrade head
