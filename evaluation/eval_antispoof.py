"""Semaine 5 : test anti-usurpation.

  python eval_antispoof.py sim [N]      simulation du défi de reflet (sans caméra) : sources légitime / rejeu
  python eval_antispoof.py noter        enregistre les essais RÉELS (photo imprimée, photo sur téléphone...)
  python eval_antispoof.py resume       taux de blocage des essais réels

Les essais réels se font avec l'application (live_auth.py ou app.py) : on présente l'attaque à la caméra,
puis on note ici le résultat affiché (REJETE, NON RECONNU ou PRESENT). Blocage = tout sauf PRESENT.
"""
import csv
import os
import random
import sys
from collections import defaultdict
from datetime import datetime

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from antispoof import FlashChallenge  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REAL_CSV = os.path.join(HERE, "resultats", "antispoof_reel.csv")
COLUMNS = ["horodatage", "attaque", "resultat", "commentaire"]
ATTACKS = {"1": "photo imprimée", "2": "photo sur téléphone", "3": "vidéo sur téléphone"}
FPS, BASE = 30, np.array([150.0, 120.0, 105.0])
UNIT = np.eye(3)


def _simulate(kind, rng):
    ch = FlashChallenge(rng=random.Random(int(rng.integers(1 << 31))))
    ch.start(0.0)
    own = [int(rng.integers(3)) for _ in range(ch.n)]          # séquence propre à une vidéo rejouée
    period = ch.on_s + ch.off_s
    t = 0.0
    while t < ch.duration + ch.tail_s:
        noise = rng.normal(0, 0.6, 3)
        ring = BASE * 0.8 + rng.normal(0, 0.6, 3)
        face = BASE + noise
        if kind == "reel":
            state, k = ch.state(t - 0.1)                          # retard caméra 0,1 s
            if state == "on":
                face = face + 6.0 * UNIT[ch.sequence[k]]
                ring = ring + 1.5 * UNIT[ch.sequence[k]]
        elif kind == "rejeu_video":
            k = min(int(t // period), ch.n - 1)
            if (t % period) >= ch.off_s:
                face = face + 6.0 * UNIT[own[k]]
        elif kind == "lumiere_variable":
            g = 1 + 0.08 * np.sin(t * 1.7 + rng.uniform(0, 0.2))
            face, ring = face * g, ring * g
        ch.add_stats(t, face, ring)
        t += 1.0 / FPS
    return ch.evaluate().passed


def sim(n=1000):
    rng = np.random.default_rng(7)
    labels = {"reel": "Visage réel (reflet présent)", "statique": "Photo / écran qui ne réagit pas",
              "lumiere_variable": "Photo + lumière ambiante variable", "rejeu_video": "Vidéo avec ses propres flashs"}
    out = {}
    for kind, label in labels.items():
        passed = sum(_simulate(kind, rng) for _ in range(n))
        out[kind] = (label, n, passed)
        print(f"{label:38s} acceptés {passed}/{n}")
    return out


def load_real(path=REAL_CSV):
    if not os.path.isfile(path):
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f, delimiter=";"))


def summarize(rows):
    by = defaultdict(lambda: [0, 0])
    for r in rows:
        by[r["attaque"]][0] += 1
        by[r["attaque"]][1] += r["resultat"].upper() != "PRESENT"
    return {k: (n, b) for k, (n, b) in by.items()}


def noter():
    os.makedirs(os.path.dirname(REAL_CSV), exist_ok=True)
    new = not os.path.isfile(REAL_CSV)
    print("Attaques :", ", ".join(f"{k}={v}" for k, v in ATTACKS.items()), "| vide = terminer")
    with open(REAL_CSV, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        if new:
            w.writerow(COLUMNS)
        while True:
            a = input("Attaque (1/2/3) : ").strip()
            if not a:
                break
            r = input("Résultat affiché (R=REJETE, N=NON RECONNU, P=PRESENT) : ").strip().upper()[:1]
            if a not in ATTACKS or r not in "RNP" or not r:
                print("Entrée invalide.")
                continue
            c = input("Commentaire (optionnel) : ").strip()
            w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), ATTACKS[a],
                        {"R": "REJETE", "N": "NON RECONNU", "P": "PRESENT"}[r], c])
            f.flush()


def resume():
    s = summarize(load_real())
    if not s:
        print("Aucun essai réel enregistré.")
    for k, (n, b) in s.items():
        print(f"{k:22s} bloqués {b}/{n} ({100 * b / n:.0f} %)")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "sim":
        sim(int(sys.argv[2]) if len(sys.argv) > 2 else 1000)
    elif cmd == "noter":
        noter()
    elif cmd == "resume":
        resume()
    else:
        print(__doc__)
