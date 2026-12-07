"""Semaine 5 : métriques d'évaluation (matrice de confusion, FAR, FRR, précision, ROC).

Un ESSAI est un dict :
    {"truth": "ID003" | "INCONNU",   # vérité terrain (INCONNU = personne non inscrite)
     "best_id": "ID003",             # étudiant le plus proche dans la bibliothèque
     "best_d": 0.21,                 # distance cosinus au plus proche
     "second_d": 0.64 | None}        # distance au 2e plus proche (règle de marge)

Règle de décision identique à live_auth.strict_identify :
    accepté si best_d < seuil ET (2e - meilleur) >= marge ; sinon "INCONNU".

Définitions :
    FAR  = imposteurs acceptés / essais imposteurs
    FRR  = légitimes rejetés (INCONNU) / essais légitimes
    MIR  = légitimes acceptés sous une AUTRE identité / essais légitimes
    TAR  = légitimes correctement identifiés / essais légitimes = 1 - FRR - MIR
    précision = identifications correctes / identifications acceptées
"""
from __future__ import annotations

import numpy as np

UNKNOWN = "INCONNU"
MARGIN = 0.05            # identique à live_auth.MATCH_MARGIN


def decide(trial: dict, threshold: float, margin: float = MARGIN) -> str:
    if trial["best_d"] >= threshold:
        return UNKNOWN
    second = trial.get("second_d")
    if second is not None and margin and (second - trial["best_d"]) < margin:
        return UNKNOWN
    return trial["best_id"]


def confusion_matrix(trials, threshold, margin=MARGIN, labels=None):
    """Retourne (labels, matrice) ; lignes = vérité, colonnes = prédiction (dernier = INCONNU)."""
    if labels is None:
        ids = sorted({t["truth"] for t in trials} | {t["best_id"] for t in trials} - {UNKNOWN})
        labels = [i for i in ids if i != UNKNOWN] + [UNKNOWN]
    index = {l: i for i, l in enumerate(labels)}
    m = np.zeros((len(labels), len(labels)), dtype=int)
    for t in trials:
        m[index[t["truth"]], index[decide(t, threshold, margin)]] += 1
    return labels, m


def _ratio(a, b):
    return float(a) / b if b else float("nan")


def summary(trials, threshold, margin=MARGIN) -> dict:
    ta = fr = mi = fa = tr = 0
    for t in trials:
        pred = decide(t, threshold, margin)
        if t["truth"] == UNKNOWN:
            fa, tr = (fa + 1, tr) if pred != UNKNOWN else (fa, tr + 1)
        elif pred == t["truth"]:
            ta += 1
        elif pred == UNKNOWN:
            fr += 1
        else:
            mi += 1
    n_gen, n_imp = ta + fr + mi, fa + tr
    accepted = ta + mi + fa
    return {"seuil": round(float(threshold), 4), "n_legitimes": n_gen, "n_imposteurs": n_imp,
            "TA": ta, "FR": fr, "MI": mi, "FA": fa, "TR": tr,
            "FAR": _ratio(fa, n_imp), "FRR": _ratio(fr, n_gen), "MIR": _ratio(mi, n_gen),
            "TAR": _ratio(ta, n_gen), "precision": _ratio(ta, accepted),
            "exactitude": _ratio(ta + tr, n_gen + n_imp)}


def sweep(trials, lo=0.3, hi=0.8, step=0.01, margin=MARGIN):
    """Balaye le seuil de lo à hi (inclus) : une ligne de métriques par seuil (courbe ROC)."""
    n = int(round((hi - lo) / step))
    return [summary(trials, lo + i * step, margin) for i in range(n + 1)]


def equal_error_rate(rows):
    """Point où FAR et FRR+MIR se croisent : (seuil, taux)."""
    best = min(rows, key=lambda r: abs(r["FAR"] - (r["FRR"] + r["MIR"])))
    return best["seuil"], (best["FAR"] + best["FRR"] + best["MIR"]) / 2


def auc(rows) -> float:
    """Aire sous la courbe ROC (TAR en fonction de FAR), par trapèzes."""
    pts = sorted({(r["FAR"], r["TAR"]) for r in rows})
    xs = [0.0] + [p[0] for p in pts] + [1.0]
    ys = [0.0] + [p[1] for p in pts] + [max(p[1] for p in pts)]
    return float(sum((xs[i + 1] - xs[i]) * (ys[i + 1] + ys[i]) / 2 for i in range(len(xs) - 1)))


def recommend_threshold(rows, far_max=0.0, tol=0.005):
    """Seuil final : parmi les seuils dont FAR <= far_max, ceux dont l'erreur légitime
    (FRR + MIR) est à moins de `tol` du minimum ; on prend le MÉDIAN de ce palier
    (le plus éloigné des deux bords, donc le plus robuste). None si aucun seuil ne convient."""
    ok = [r for r in rows if r["FAR"] <= far_max]
    if not ok:
        return None
    best = min(r["FRR"] + r["MIR"] for r in ok)
    plateau = [r for r in ok if r["FRR"] + r["MIR"] <= best + tol]
    return plateau[len(plateau) // 2]
