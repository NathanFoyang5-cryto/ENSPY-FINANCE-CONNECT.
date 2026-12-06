"""Volet 2 : simulation de l'impact du service financier digital (étude ex ante).

Génère par code une base SQLite imaginaire et reproductible qui représente les MÊMES usagers dans deux
scénarios (situation actuelle au guichet, scénario avec service digital), puis :
  * sélectionne les grandeurs par requêtes SQL ;
  * chiffre l'attente au guichet par une file M/M/c (formule d'Erlang C) ;
  * entraîne des classifieurs de la satisfaction et mesure leur qualité par la courbe ROC et l'AUC.

Toutes les données sont IMAGINAIRES : les paramètres sont des hypothèses illustratives, enregistrées
dans la table parametres_simulation.

Usage : python -m analytics.impact_simulation --out rapport_resultats
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3

import numpy as np
import pandas as pd
from scipy import stats

PARAMS = {
    "graine": 2026, "n_usagers": 600, "part_enseignants": 0.15, "demarches_par_usager": 3,
    "arrivees_par_heure": 24.0, "guichets": 3, "service_min": 6.0,
    "delai_guichet_h": 72.0, "delai_portail_h": 24.0,
    "erreur_guichet": 0.08, "erreur_portail": 0.02,
    "echeance_guichet": 0.70, "echeance_portail": 0.88,
    "seuil_satisfaction": 70.0,
}
SCORES = ["score_facilite", "score_rapidite", "score_fiabilite", "score_transparence", "score_accessibilite"]

SCHEMA = """
CREATE TABLE parametres_simulation (cle TEXT PRIMARY KEY, valeur TEXT NOT NULL);
CREATE TABLE usagers (
  id INTEGER PRIMARY KEY, statut TEXT NOT NULL CHECK (statut IN ('etudiant','enseignant')),
  niveau TEXT NOT NULL, connexion TEXT NOT NULL CHECK (connexion IN ('bonne','moyenne','faible')),
  smartphone INTEGER NOT NULL CHECK (smartphone IN (0,1)),
  score_fracture REAL NOT NULL CHECK (score_fracture BETWEEN 0 AND 100));
CREATE TABLE demandes (
  id INTEGER PRIMARY KEY, usager_id INTEGER NOT NULL REFERENCES usagers(id),
  scenario TEXT NOT NULL CHECK (scenario IN ('actuel','digital')), type TEXT NOT NULL,
  canal TEXT NOT NULL CHECK (canal IN ('guichet','portail')),
  attente_min REAL NOT NULL CHECK (attente_min >= 0), delai_traitement_h REAL NOT NULL CHECK (delai_traitement_h > 0),
  erreur INTEGER NOT NULL CHECK (erreur IN (0,1)), paye_a_echeance INTEGER CHECK (paye_a_echeance IN (0,1)));
CREATE TABLE enquete (
  usager_id INTEGER NOT NULL REFERENCES usagers(id), scenario TEXT NOT NULL,
  score_facilite REAL NOT NULL CHECK (score_facilite BETWEEN 0 AND 100),
  score_rapidite REAL NOT NULL CHECK (score_rapidite BETWEEN 0 AND 100),
  score_fiabilite REAL NOT NULL CHECK (score_fiabilite BETWEEN 0 AND 100),
  score_transparence REAL NOT NULL CHECK (score_transparence BETWEEN 0 AND 100),
  score_accessibilite REAL NOT NULL CHECK (score_accessibilite BETWEEN 0 AND 100),
  score_satisfaction REAL NOT NULL CHECK (score_satisfaction BETWEEN 0 AND 100),
  satisfait INTEGER NOT NULL CHECK (satisfait IN (0,1)), PRIMARY KEY (usager_id, scenario));
CREATE VIEW vue_analyse AS
  SELECT e.*, u.statut, u.connexion, u.smartphone, u.score_fracture,
         AVG(d.attente_min) AS attente_moy, AVG(d.delai_traitement_h) AS delai_moy,
         AVG(d.erreur) AS taux_erreur, AVG(d.canal = 'portail') AS part_portail
  FROM enquete e JOIN usagers u ON u.id = e.usager_id
  JOIN demandes d ON d.usager_id = e.usager_id AND d.scenario = e.scenario
  GROUP BY e.usager_id, e.scenario;
"""


# ------------------------------------------------------------------ file d'attente M/M/c
def erlang_c(lam: float, mu: float, c: int) -> dict:
    """Probabilité d'attendre (Erlang C) et attente moyenne en file Wq, en minutes."""
    a, rho = lam / mu, lam / (c * mu)
    if rho >= 1:
        return {"charge": rho, "p_attente": 1.0, "wq_min": math.inf}
    s = sum(a ** k / math.factorial(k) for k in range(c))
    top = a ** c / (math.factorial(c) * (1 - rho))
    p_wait = top / (s + top)
    return {"charge": rho, "p_attente": p_wait, "wq_min": p_wait / (c * mu - lam) * 60}


def queue_table(adoption: float = 0.70) -> list[dict]:
    p = PARAMS
    mu = 60 / p["service_min"]
    rows = []
    for name, lam in [("Actuel (tout au guichet)", p["arrivees_par_heure"]),
                      (f"Avec service digital ({int(adoption * 100)} % en ligne)", p["arrivees_par_heure"] * (1 - adoption))]:
        r = erlang_c(lam, mu, p["guichets"])
        rows.append({"scenario": name, "arrivees_h": lam, "guichets": p["guichets"], "service_min": p["service_min"], **r})
    return rows


def queue_sensitivity() -> pd.DataFrame:
    mu = 60 / PARAMS["service_min"]
    out = []
    for c in (2, 3, 4):
        for ad in (0.0, 0.3, 0.5, 0.7, 0.9):
            r = erlang_c(PARAMS["arrivees_par_heure"] * (1 - ad), mu, c)
            out.append({"guichets": c, "adoption": ad, **r})
    return pd.DataFrame(out)


# ------------------------------------------------------------------ génération de la base
def _clip(x):
    return np.clip(x, 0, 100)


def build_database(path: str = ":memory:", params: dict | None = None) -> sqlite3.Connection:
    p = {**PARAMS, **(params or {})}
    rng = np.random.default_rng(p["graine"])
    con = sqlite3.connect(path)
    con.executescript("DROP VIEW IF EXISTS vue_analyse; DROP TABLE IF EXISTS enquete; DROP TABLE IF EXISTS demandes;"
                      "DROP TABLE IF EXISTS usagers; DROP TABLE IF EXISTS parametres_simulation;" + SCHEMA)
    con.executemany("INSERT INTO parametres_simulation VALUES (?,?)", [(k, str(v)) for k, v in p.items()])
    n = p["n_usagers"]
    statut = np.where(rng.random(n) < p["part_enseignants"], "enseignant", "etudiant")
    niveau = np.where(statut == "enseignant", "personnel", rng.choice(["L1-L3", "M1-M2", "ingenieur 4-5"], n))
    connexion = rng.choice(["bonne", "moyenne", "faible"], n, p=[0.45, 0.35, 0.20])
    smartphone = (rng.random(n) < np.where(connexion == "faible", 0.70, 0.93)).astype(int)
    base = np.select([connexion == "bonne", connexion == "moyenne"], [15, 40], 70)
    fracture = _clip(base + (1 - smartphone) * 20 + rng.normal(0, 8, n))
    con.executemany("INSERT INTO usagers VALUES (?,?,?,?,?,?)",
                    [(i + 1, statut[i], niveau[i], connexion[i], int(smartphone[i]), round(float(fracture[i]), 1)) for i in range(n)])

    mu = 60 / p["service_min"]
    trait = rng.normal(0, 5, n)       # particularité personnelle persistante (même usager, deux scénarios)
    exig = rng.normal(0, 4, n)        # exigence personnelle persistante
    p_adopt = 1 / (1 + np.exp(-(3.2 - 0.06 * fracture)))   # adoption décroissante avec la fracture
    dem_rows, enq_rows = [], []
    did = 0
    for scen in ("actuel", "digital"):
        portail_mask = (rng.random((n, p["demarches_par_usager"])) < p_adopt[:, None]) if scen == "digital" \
            else np.zeros((n, p["demarches_par_usager"]), bool)
        adoption = portail_mask.mean()
        wq = erlang_c(p["arrivees_par_heure"] * (1 - adoption), mu, p["guichets"])["wq_min"]
        for i in range(n):
            types = ["paiement", "attestation", "remboursement" if statut[i] == "enseignant" else "recu"]
            att, dl, er = [], [], []
            for k in range(p["demarches_par_usager"]):
                portal = bool(portail_mask[i, k])
                attente = float(rng.exponential(1.0)) if portal else float(rng.exponential(wq) + rng.uniform(10, 40))  # déplacement inclus
                delai = float(rng.lognormal(math.log(p["delai_portail_h" if portal else "delai_guichet_h"]), 0.45))
                err = int(rng.random() < p["erreur_portail" if portal else "erreur_guichet"])
                paye = int(rng.random() < p["echeance_portail" if portal else "echeance_guichet"]) if types[k] == "paiement" else None
                did += 1
                dem_rows.append((did, i + 1, scen, types[k], "portail" if portal else "guichet",
                                 round(attente, 2), round(delai, 2), err, paye))
                att.append(attente); dl.append(delai); er.append(err)
            share = portail_mask[i].mean()
            f = fracture[i]
            s_rap = _clip(92 - 0.55 * np.mean(att) - 0.30 * np.mean(dl) + rng.normal(0, 6))
            s_fia = _clip(85 - 180 * np.mean(er) + 6 * share + rng.normal(0, 6))
            s_fac = _clip(58 + 22 * share - 0.18 * f * share + trait[i] + rng.normal(0, 7))
            s_tra = _clip(48 + 30 * share + rng.normal(0, 8))
            s_acc = _clip(50 + 28 * share - 0.25 * f * share + rng.normal(0, 7))
            sat = _clip(0.25 * s_rap + 0.20 * s_fia + 0.20 * s_fac + 0.15 * s_tra + 0.20 * s_acc
                        + 8 + trait[i] - exig[i] + rng.normal(0, 6))
            enq_rows.append((i + 1, scen, *(round(float(v), 1) for v in (s_fac, s_rap, s_fia, s_tra, s_acc, sat)),
                             int(sat >= p["seuil_satisfaction"])))
    con.executemany("INSERT INTO demandes VALUES (?,?,?,?,?,?,?,?,?)", dem_rows)
    con.executemany("INSERT INTO enquete VALUES (?,?,?,?,?,?,?,?,?)", enq_rows)
    con.commit()
    return con


# ------------------------------------------------------------------ requêtes de sélection
Q_SCENARIOS = """
SELECT d.scenario, AVG(d.attente_min) AS attente_min, AVG(d.delai_traitement_h) AS delai_h,
       AVG(d.erreur) AS taux_erreur, AVG(d.canal='portail') AS part_portail,
       (SELECT AVG(paye_a_echeance) FROM demandes x WHERE x.scenario=d.scenario AND x.type='paiement') AS paye_echeance,
       (SELECT AVG(score_satisfaction) FROM enquete e WHERE e.scenario=d.scenario) AS satisfaction,
       (SELECT AVG(satisfait) FROM enquete e WHERE e.scenario=d.scenario) AS taux_satisfaits
FROM demandes d GROUP BY d.scenario ORDER BY d.scenario"""
Q_INCLUSION = """
SELECT CASE WHEN score_fracture < 33 THEN 'faible' WHEN score_fracture < 66 THEN 'moyenne' ELSE 'forte' END AS fracture,
       COUNT(*) AS n, AVG(part_portail) AS part_portail, AVG(score_satisfaction) AS satisfaction, AVG(satisfait) AS taux_satisfaits
FROM vue_analyse WHERE scenario='digital' GROUP BY 1 ORDER BY MIN(score_fracture)"""
Q_APPRENTISSAGE = "SELECT " + ", ".join(SCORES) + ", statut, score_fracture, satisfait FROM vue_analyse WHERE scenario='digital'"


# ------------------------------------------------------------------ ROC et AUC
def auc_mann_whitney(y, s) -> float:
    """AUC = U / (n1 n0) : probabilité qu'un satisfait ait un score plus élevé qu'un non satisfait."""
    y, s = np.asarray(y), np.asarray(s)
    u = stats.mannwhitneyu(s[y == 1], s[y == 0], alternative="two-sided").statistic
    return float(u / ((y == 1).sum() * (y == 0).sum()))


def classification(con: sqlite3.Connection, seed: int = 2026) -> dict:
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import confusion_matrix, roc_auc_score, roc_curve
    from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    df = pd.read_sql(Q_APPRENTISSAGE, con)
    X = df[SCORES].to_numpy()          # le score de satisfaction est EXCLU (pas de fuite de données)
    y = df["satisfait"].to_numpy()
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.30, stratify=y, random_state=seed)
    models = {"Régression logistique": make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)),
              "Forêt aléatoire": RandomForestClassifier(n_estimators=300, min_samples_leaf=5, random_state=seed)}
    cv = StratifiedKFold(5, shuffle=True, random_state=seed)
    rng = np.random.default_rng(seed)
    res, curves = {}, {}
    for name, m in models.items():
        m.fit(Xtr, ytr)
        p = m.predict_proba(Xte)[:, 1]
        auc = roc_auc_score(yte, p)
        boots = []
        for _ in range(1000):
            idx = rng.integers(0, len(yte), len(yte))
            if len(set(yte[idx])) == 2:
                boots.append(roc_auc_score(yte[idx], p[idx]))
        fpr, tpr, thr = roc_curve(yte, p)
        j = int(np.argmax(tpr - fpr))
        tn, fp, fn, tp = confusion_matrix(yte, (p >= thr[j]).astype(int)).ravel()
        res[name] = {"auc_test": auc, "ic95": [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))],
                     "auc_cv": float(cross_val_score(m, X, y, cv=cv, scoring="roc_auc").mean()),
                     "auc_mann_whitney": auc_mann_whitney(yte, p), "seuil_youden": float(thr[j]),
                     "sensibilite": tp / (tp + fn), "specificite": tn / (tn + fp),
                     "confusion": [[int(tn), int(fp)], [int(fn), int(tp)]]}
        curves[name] = (fpr, tpr)
    comp_te = Xte.mean(axis=1)
    res["Indice composite (moyenne des 5 scores)"] = {"auc_test": roc_auc_score(yte, comp_te),
                                                      "auc_mann_whitney": auc_mann_whitney(yte, comp_te)}
    fpr, tpr, _ = roc_curve(yte, comp_te)
    curves["Indice composite"] = (fpr, tpr)
    single = {s: roc_auc_score(yte, Xte[:, k]) for k, s in enumerate(SCORES)}
    lr = models["Régression logistique"]
    coefs = dict(zip(SCORES, lr[-1].coef_[0].round(3).tolist()))
    # sensibilité au seuil de satisfaction : on redéfinit la cible et on réévalue la régression logistique
    sens = {}
    allsat = pd.read_sql("SELECT score_satisfaction FROM vue_analyse WHERE scenario='digital'", con)["score_satisfaction"].to_numpy()
    for s_ in (60, 65, 70, 75, 80):
        yy = (allsat >= s_).astype(int)
        if 0 < yy.mean() < 1:
            sens[s_] = {"part_satisfaits": float(yy.mean()),
                        "auc_cv": float(cross_val_score(make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)),
                                                        X, yy, cv=cv, scoring="roc_auc").mean())}
    return {"n": int(len(y)), "n_test": int(len(yte)), "part_satisfaits": float(y.mean()), "modeles": res,
            "auc_scores_seuls": single, "coefficients_logistique": coefs, "sensibilite_seuil": sens, "_curves": curves}


# ------------------------------------------------------------------ analyse complète
def run(out_dir: str) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    con = build_database(os.path.join(out_dir, "simulation_enspy.db"))
    scen = pd.read_sql(Q_SCENARIOS, con)
    incl = pd.read_sql(Q_INCLUSION, con)
    enq = pd.read_sql("SELECT usager_id, scenario, score_satisfaction FROM enquete", con)
    a = enq[enq.scenario == "actuel"].sort_values("usager_id")["score_satisfaction"].to_numpy()
    d = enq[enq.scenario == "digital"].sort_values("usager_id")["score_satisfaction"].to_numpy()
    mw = stats.mannwhitneyu(d, a, alternative="greater")
    wil = stats.wilcoxon(d, a, alternative="greater")
    clf = classification(con)
    curves = clf.pop("_curves")
    results = {"parametres": PARAMS, "scenarios": scen.to_dict(orient="records"), "inclusion": incl.to_dict(orient="records"),
               "file_attente": queue_table(), "sensibilite_file": queue_sensitivity().to_dict(orient="records"),
               "h2": {"mediane_actuel": float(np.median(a)), "mediane_digital": float(np.median(d)),
                      "mann_whitney_U": float(mw.statistic), "p_mann_whitney": float(mw.pvalue),
                      "p_wilcoxon_apparie": float(wil.pvalue), "gain_moyen": float((d - a).mean())},
               "classification": clf}
    _figures(out_dir, scen, incl, curves, results)
    with open(os.path.join(out_dir, "resultats.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2, default=float)
    return results


def _figures(out, scen, incl, curves, res):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})
    NAVY, GREEN, GREY, ORANGE = "#0B2545", "#1B873F", "#8D99AE", "#E07B00"
    # ROC
    fig, ax = plt.subplots(figsize=(5.2, 4.4))
    for (name, (f, t)), c in zip(curves.items(), [NAVY, GREEN, ORANGE]):
        key = name if name in res["classification"]["modeles"] else "Indice composite (moyenne des 5 scores)"
        ax.plot(f, t, color=c, lw=2, label=f"{name} (AUC = {res['classification']['modeles'][key]['auc_test']:.3f})")
    ax.plot([0, 1], [0, 1], "--", color=GREY, lw=1, label="Hasard (AUC = 0,5)")
    ax.set_xlabel("Taux de faux positifs (1 − spécificité)"); ax.set_ylabel("Taux de vrais positifs (sensibilité)")
    ax.legend(loc="lower right", fontsize=8, frameon=False); fig.tight_layout(); fig.savefig(f"{out}/roc.pdf"); plt.close(fig)
    # file d'attente : sensibilité
    s = queue_sensitivity()
    fig, ax = plt.subplots(figsize=(5.6, 3.6))
    for c, col in zip((2, 3, 4), [ORANGE, NAVY, GREEN]):
        sub = s[(s.guichets == c) & np.isfinite(s.wq_min)]
        ax.plot(sub.adoption * 100, sub.wq_min, "o-", color=col, label=f"{c} guichets")
    ax.set_yscale("log"); ax.set_xlabel("Part des démarches réalisées en ligne (%)")
    ax.set_ylabel("Attente moyenne en file (min, échelle log)"); ax.legend(frameon=False)
    fig.tight_layout(); fig.savefig(f"{out}/file_attente.pdf"); plt.close(fig)
    # comparaison des scénarios
    sc = scen.set_index("scenario")
    labels = ["Attente\n(min)", "Délai\n(heures)", "Erreurs\n(%)", "Paiement à\nl'échéance (%)", "Satisfaits\n(%)"]
    act = [sc.loc["actuel", "attente_min"], sc.loc["actuel", "delai_h"], 100 * sc.loc["actuel", "taux_erreur"],
           100 * sc.loc["actuel", "paye_echeance"], 100 * sc.loc["actuel", "taux_satisfaits"]]
    dig = [sc.loc["digital", "attente_min"], sc.loc["digital", "delai_h"], 100 * sc.loc["digital", "taux_erreur"],
           100 * sc.loc["digital", "paye_echeance"], 100 * sc.loc["digital", "taux_satisfaits"]]
    fig, axes = plt.subplots(1, 5, figsize=(9, 2.9))
    for ax, l, v1, v2 in zip(axes, labels, act, dig):
        ax.bar([0, 1], [v1, v2], color=[GREY, NAVY], width=0.6)
        ax.set_xticks([0, 1], ["Actuel", "Digital"]); ax.set_title(l, fontsize=9)
        for x, v in zip([0, 1], [v1, v2]):
            ax.text(x, v, f"{v:.0f}" if v >= 10 else f"{v:.1f}", ha="center", va="bottom", fontsize=8)
        ax.set_yticks([])
    fig.tight_layout(); fig.savefig(f"{out}/scenarios.pdf"); plt.close(fig)
    # inclusion
    fig, ax = plt.subplots(figsize=(5.2, 3.2))
    x = np.arange(len(incl))
    ax.bar(x - 0.18, 100 * incl.part_portail, 0.36, color=NAVY, label="Démarches en ligne (%)")
    ax.bar(x + 0.18, 100 * incl.taux_satisfaits, 0.36, color=GREEN, label="Usagers satisfaits (%)")
    ax.set_xticks(x, [f"Fracture {f}\n(n = {n})" for f, n in zip(incl.fracture, incl.n)])
    ax.set_ylim(0, 100); ax.legend(frameon=False, fontsize=8)
    fig.tight_layout(); fig.savefig(f"{out}/inclusion.pdf"); plt.close(fig)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="resultats_simulation")
    r = run(ap.parse_args().out)
    print(json.dumps({k: r[k] for k in ("scenarios", "inclusion", "h2")}, ensure_ascii=False, indent=1, default=float))
    print(json.dumps({k: v for k, v in r["classification"].items()}, ensure_ascii=False, indent=1, default=float))
    print(json.dumps(r["file_attente"], ensure_ascii=False, indent=1, default=float))
