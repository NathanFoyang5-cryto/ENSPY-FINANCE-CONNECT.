import sqlite3

import numpy as np
import pandas as pd
import pytest

from analytics import impact_simulation as sim


def test_erlang_c_reference_values():
    r = sim.erlang_c(24, 10, 3)             # 24 arrivées/h, 3 guichets, 6 min de service
    assert r["charge"] == pytest.approx(0.8) and r["p_attente"] == pytest.approx(0.647, abs=1e-3)
    assert r["wq_min"] == pytest.approx(6.47, abs=0.01)
    assert sim.erlang_c(30, 10, 3)["wq_min"] == float("inf")   # file instable


def test_auc_known_cases_and_mann_whitney():
    from sklearn.metrics import roc_auc_score
    y = np.array([0, 0, 0, 1, 1, 1])
    assert sim.auc_mann_whitney(y, [1, 2, 3, 4, 5, 6]) == 1.0
    rng = np.random.default_rng(0)
    yy, s = rng.integers(0, 2, 4000), rng.random(4000)
    assert sim.auc_mann_whitney(yy, s) == pytest.approx(0.5, abs=0.03)
    assert sim.auc_mann_whitney(yy, s) == pytest.approx(roc_auc_score(yy, s))


def test_database_reproducible_and_constrained():
    a = pd.read_sql("SELECT * FROM enquete", sim.build_database())
    b = pd.read_sql("SELECT * FROM enquete", sim.build_database())
    assert a.equals(b)
    con = sim.build_database()
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO enquete VALUES (1,'x',120,50,50,50,50,50,1)")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO demandes VALUES (999999,1,'actuel','paiement','guichet',-1,10,0,1)")


def test_digital_scenario_effects_and_inclusion():
    con = sim.build_database()
    s = pd.read_sql(sim.Q_SCENARIOS, con).set_index("scenario")
    assert s.loc["digital", "attente_min"] < s.loc["actuel", "attente_min"]
    assert s.loc["digital", "delai_h"] < s.loc["actuel", "delai_h"]
    assert s.loc["digital", "taux_erreur"] < s.loc["actuel", "taux_erreur"]
    assert s.loc["digital", "paye_echeance"] > s.loc["actuel", "paye_echeance"]
    assert s.loc["digital", "satisfaction"] > s.loc["actuel", "satisfaction"]
    inc = pd.read_sql(sim.Q_INCLUSION, con).set_index("fracture")
    assert inc.loc["forte", "part_portail"] < inc.loc["faible", "part_portail"]


def test_composite_separates_satisfied():
    df = pd.read_sql(sim.Q_APPRENTISSAGE, sim.build_database())
    assert sim.auc_mann_whitney(df.satisfait, df[sim.SCORES].mean(axis=1)) > 0.75
