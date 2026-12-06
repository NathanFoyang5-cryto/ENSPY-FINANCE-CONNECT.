"""Analyse statistique des réponses au questionnaire.

Entrée : DataFrame « large » (une ligne par réponse, une colonne par item).
Les données synthétiques sont exclues par défaut de toute analyse scientifique.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from backend.services.survey import DIMENSIONS

DIM_LABELS = {d: lbl for d, (lbl, _) in DIMENSIONS.items()}
DIM_ITEMS = {d: [c for c, _ in items] for d, (_, items) in DIMENSIONS.items()}


def add_dimension_scores(df: pd.DataFrame) -> pd.DataFrame:
    """Score de dimension = moyenne des items renseignés (1 à 5)."""
    out = df.copy()
    for dim, items in DIM_ITEMS.items():
        cols = [c for c in items if c in out.columns]
        out[f"score_{dim}"] = out[cols].mean(axis=1, skipna=True) if cols else np.nan
    return out


def cronbach_alpha(items: pd.DataFrame) -> float | None:
    items = items.dropna()
    k = items.shape[1]
    if k < 2 or len(items) < 3:
        return None
    total_var = items.sum(axis=1).var(ddof=1)
    if total_var == 0:
        return None
    return float(k / (k - 1) * (1 - items.var(ddof=1).sum() / total_var))


def summary(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"n": 0}
    d = add_dimension_scores(df)
    res = {
        "n": int(len(d)),
        "repartition": d["respondent_category"].value_counts().to_dict(),
        "note_globale_moyenne": round(float(d["global_score"].mean()), 2),
        "dimensions": {},
        "nps_like": None,
    }
    for dim, label in DIM_LABELS.items():
        col = d[f"score_{dim}"]
        res["dimensions"][dim] = {
            "label": label,
            "moyenne": None if col.dropna().empty else round(float(col.mean()), 2),
            "ecart_type": None if col.dropna().shape[0] < 2 else round(float(col.std()), 2),
            "n": int(col.notna().sum()),
            "alpha_cronbach": cronbach_alpha(d[[c for c in DIM_ITEMS[dim] if c in d.columns]]),
        }
    # Part des notes 9-10 moins part des notes 0-6 (indicateur de recommandation)
    g = d["global_score"]
    res["nps_like"] = round(float(((g >= 9).mean() - (g <= 6).mean()) * 100), 1)
    return res


def compare_groups(df: pd.DataFrame) -> list[dict]:
    """Test de Mann-Whitney étudiants vs enseignants (échelles ordinales)."""
    d = add_dimension_scores(df)
    out = []
    for dim, label in DIM_LABELS.items():
        a = d.loc[d.respondent_category == "etudiant", f"score_{dim}"].dropna()
        b = d.loc[d.respondent_category == "enseignant", f"score_{dim}"].dropna()
        row = {"dimension": label, "moy_etudiants": round(a.mean(), 2) if len(a) else None,
               "moy_enseignants": round(b.mean(), 2) if len(b) else None, "U": None, "p_value": None}
        if len(a) >= 5 and len(b) >= 5:
            u, p = stats.mannwhitneyu(a, b, alternative="two-sided")
            row.update(U=float(u), p_value=round(float(p), 4))
        out.append(row)
    return out


def correlation_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Corrélations de Spearman entre dimensions et note globale."""
    d = add_dimension_scores(df)
    cols = [f"score_{dim}" for dim in DIM_LABELS] + ["global_score"]
    m = d[cols].corr(method="spearman")
    names = {f"score_{k}": v for k, v in DIM_LABELS.items()} | {"global_score": "Note globale"}
    return m.rename(index=names, columns=names)


def satisfaction_by(df: pd.DataFrame, column: str) -> pd.DataFrame:
    d = add_dimension_scores(df)
    return (d.dropna(subset=[column]).groupby(column)
            .agg(n=("global_score", "size"), note_moyenne=("global_score", "mean"),
                 satisfaction=("score_satisfaction", "mean")).round(2).reset_index())
