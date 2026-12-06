"""Graphiques Plotly du tableau de bord statistique (palette bleu marine / vert)."""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from analytics.statistics import DIM_LABELS, add_dimension_scores, correlation_matrix

NAVY, BLUE, GREEN, ORANGE, GREY = "#0B2545", "#3D6FB6", "#1B873F", "#E07B00", "#8D99AE"
CAT_COLORS = {"etudiant": NAVY, "enseignant": GREEN}
CAT_LABELS = {"etudiant": "Étudiants", "enseignant": "Enseignants"}
OP_LABELS = {"mtn_momo": "MTN MoMo", "orange_money": "Orange Money", "indifferent": "Indifférent",
             "aucun": "Aucun"}


def _layout(fig, title):
    fig.update_layout(title=title, template="plotly_white", font_family="Inter, sans-serif",
                      margin=dict(l=10, r=10, t=50, b=10), legend_title_text="")
    return fig


def participants_pie(df):
    s = df["respondent_category"].map(CAT_LABELS).value_counts()
    fig = go.Figure(go.Pie(labels=s.index, values=s.values, hole=0.55,
                           marker_colors=[NAVY if "Étud" in i else GREEN for i in s.index]))
    return _layout(fig, "1. Répartition des participants")


def satisfaction_hist(df, category):
    d = df[df.respondent_category == category]
    fig = px.histogram(d, x="global_score", nbins=11, range_x=[-0.5, 10.5],
                       color_discrete_sequence=[CAT_COLORS[category]])
    fig.update_layout(xaxis_title="Note globale (0 à 10)", yaxis_title="Répondants", bargap=0.1)
    n = {"etudiant": 2, "enseignant": 3}[category]
    return _layout(fig, f"{n}. Satisfaction des {CAT_LABELS[category].lower()}")


def category_comparison(df):
    d = add_dimension_scores(df)
    rows = [{"Dimension": lbl, "Catégorie": CAT_LABELS[c], "Score": d.loc[d.respondent_category == c,
             f"score_{k}"].mean()} for k, lbl in DIM_LABELS.items() for c in CAT_LABELS]
    fig = px.bar(pd.DataFrame(rows), x="Dimension", y="Score", color="Catégorie", barmode="group",
                 color_discrete_map={"Étudiants": NAVY, "Enseignants": GREEN}, range_y=[1, 5])
    return _layout(fig, "4. Comparaison étudiants / enseignants")


def dimension_scores(df):
    d = add_dimension_scores(df)
    s = pd.Series({lbl: d[f"score_{k}"].mean() for k, lbl in DIM_LABELS.items()}).sort_values()
    fig = go.Figure(go.Bar(x=s.values, y=s.index, orientation="h", marker_color=BLUE,
                           text=[f"{v:.2f}" for v in s.values], textposition="outside"))
    fig.update_xaxes(range=[1, 5.4], title="Score moyen (1 à 5)")
    return _layout(fig, "5. Scores par dimension")


def radar(df):
    d = add_dimension_scores(df)
    fig = go.Figure()
    for c, lbl in CAT_LABELS.items():
        sub = d[d.respondent_category == c]
        if sub.empty:
            continue
        vals = [sub[f"score_{k}"].mean() for k in DIM_LABELS]
        fig.add_trace(go.Scatterpolar(r=vals + vals[:1], theta=list(DIM_LABELS.values()) +
                                      [list(DIM_LABELS.values())[0]], name=lbl, fill="toself",
                                      line_color=CAT_COLORS[c], opacity=0.7))
    fig.update_polars(radialaxis_range=[1, 5])
    return _layout(fig, "6. Profil des dimensions (radar)")


def score_distribution(df):
    fig = px.box(df.assign(Catégorie=df.respondent_category.map(CAT_LABELS)), x="Catégorie",
                 y="global_score", color="Catégorie", points="all",
                 color_discrete_map={"Étudiants": NAVY, "Enseignants": GREEN})
    fig.update_yaxes(title="Note globale", range=[-0.5, 10.5])
    return _layout(fig, "7. Distribution des notes globales")


def payment_preferences(df):
    s = df["preferred_operator"].dropna().map(OP_LABELS).value_counts()
    fig = go.Figure(go.Bar(x=s.index, y=s.values, marker_color=[ORANGE if "Orange" in i else
                                                                  ("#F2C200" if "MTN" in i else GREY)
                                                                  for i in s.index]))
    return _layout(fig, "8. Préférence d'opérateur Mobile Money")


def difficulties(df):
    s = (df["difficulties"].fillna("").str.strip().replace("", pd.NA).dropna()
         .str.capitalize().value_counts().head(10).sort_values())
    fig = go.Figure(go.Bar(x=s.values, y=s.index, orientation="h", marker_color=GREY))
    return _layout(fig, "9. Difficultés déclarées (réponses ouvertes)")


def satisfaction_by_method(df):
    d = add_dimension_scores(df)
    d = d[d.payment_method.isin(["mtn_momo", "orange_money"])]
    g = d.groupby("payment_method")["global_score"].agg(["mean", "count"]).reset_index()
    g["payment_method"] = g["payment_method"].map(OP_LABELS)
    fig = px.bar(g, x="payment_method", y="mean", text="count", color="payment_method",
                 color_discrete_map={"MTN MoMo": "#F2C200", "Orange Money": ORANGE})
    fig.update_traces(texttemplate="n = %{text}", textposition="outside")
    fig.update_layout(xaxis_title="", yaxis_title="Note globale moyenne", showlegend=False)
    fig.update_yaxes(range=[0, 10])
    return _layout(fig, "10. Satisfaction selon le moyen de paiement testé")


def evolution(df):
    d = df.copy()
    d["semaine"] = pd.to_datetime(d["submitted_on"]).dt.to_period("W").dt.start_time
    g = d.groupby("semaine")["global_score"].agg(["mean", "count"]).reset_index()
    fig = go.Figure(go.Scatter(x=g["semaine"], y=g["mean"], mode="lines+markers", line_color=NAVY,
                               customdata=g["count"],
                               hovertemplate="%{x|%d/%m/%Y}<br>Moyenne %{y:.2f}<br>n=%{customdata}"))
    fig.update_yaxes(range=[0, 10], title="Note moyenne")
    return _layout(fig, "11. Évolution hebdomadaire des évaluations")


def correlations(df):
    m = correlation_matrix(df)
    fig = px.imshow(m.round(2), text_auto=True, color_continuous_scale=["#FFFFFF", BLUE, NAVY],
                    zmin=0, zmax=1, aspect="auto")
    return _layout(fig, "12. Relations entre dimensions (Spearman)")
