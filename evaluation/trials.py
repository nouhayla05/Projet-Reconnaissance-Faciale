"""Construction / lecture des essais d'évaluation.

  - offline_trials : à partir des embeddings déjà calculés (data/processed), SANS modèle ni caméra.
      * essais légitimes : chaque embedding est comparé à la bibliothèque calculée SANS lui
        (leave-one-out : on ne se compare pas à soi-même) ;
      * essais imposteurs : chaque étudiant est RETIRÉ de la bibliothèque, puis ses embeddings sont
        présentés comme ceux d'une personne inconnue (leave-one-identity-out).
  - live_trials : lit resultats/essais_live.csv produit par eval_live.py (caméra réelle).
"""
from __future__ import annotations

import csv
import os

import numpy as np

from metrics import UNKNOWN

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_COLUMNS = ["horodatage", "verite", "condition", "best_id", "best_dist", "second_dist",
                "temps_reconnaissance_s", "n_images", "distances"]


def unit(v):
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-9)


def load_embeddings(root=ROOT):
    """{id: tableau (n, 512) d'embeddings normalisés} depuis embeddings_database.npz + <id>_embeddings.npy."""
    db = np.load(os.path.join(root, "embeddings_database.npz"))
    return {sid: unit(np.load(os.path.join(root, f"{sid}_embeddings.npy"))) for sid in sorted(db.files)}


def _rank(emb, library):
    d = sorted((1.0 - float(emb @ ref), sid) for sid, ref in library.items())
    return d[0][1], d[0][0], (d[1][0] if len(d) > 1 else None)


def offline_trials(embeddings: dict):
    means = {sid: unit(e.mean(0)) for sid, e in embeddings.items()}
    trials = []
    for sid, embs in embeddings.items():
        n = len(embs)
        for j in range(n):
            lib = dict(means)
            lib[sid] = unit(np.delete(embs, j, axis=0).mean(0))
            best, d1, d2 = _rank(embs[j], lib)
            trials.append({"truth": sid, "best_id": best, "best_d": d1, "second_d": d2, "source": "hors-ligne"})
        lib = {k: v for k, v in means.items() if k != sid}
        for e in embs:
            best, d1, d2 = _rank(e, lib)
            trials.append({"truth": UNKNOWN, "best_id": best, "best_d": d1, "second_d": d2,
                           "source": "hors-ligne", "origin": sid})
    return trials


def live_trials(path):
    if not os.path.isfile(path):
        return []
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f, delimiter=";"):
            if not r.get("best_dist"):          # aucun visage détecté : compté comme rejet légitime
                r["best_id"], r["best_dist"] = r.get("best_id") or "?", "9"
            out.append({"truth": r["verite"], "best_id": r["best_id"], "best_d": float(r["best_dist"]),
                        "second_d": float(r["second_dist"]) if r.get("second_dist") else None,
                        "condition": r.get("condition", ""), "time": r.get("temps_reconnaissance_s", ""),
                        "source": "camera"})
    return out
