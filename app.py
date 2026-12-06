"""Point d'entrée racine pour le déploiement (Streamlit / Hugging Face Spaces)."""
import os
import runpy

runpy.run_path(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend", "app.py"),
    run_name="__main__",
)
