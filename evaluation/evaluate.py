"""Semaine 5 : évaluation complète -> CSV, graphiques (matrice, ROC) et rapport Markdown.

  python evaluate.py                    # essais hors-ligne (embeddings) + essais caméra s'ils existent
  python evaluate.py --far-max 0.01     # FAR toléré pour choisir le seuil (défaut 1 %)
  python evaluate.py --sans-camera      # ignore resultats/essais_live.csv

Sorties dans evaluation/resultats/ : metriques_par_seuil.csv, matrice_confusion.csv,
roc.png, far_frr.png, matrice_confusion.png, distributions.png, rapport_evaluation.md
"""
import argparse
import csv
import os
import statistics
from collections import defaultdict

import metrics as M
import plots
import trials as T
from eval_antispoof import load_real, summarize, sim

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "resultats")
CURRENT = 0.5            # seuil actuellement codé dans live_auth.py
pct = lambda x: "n/a" if x != x else f"{100 * x:.1f} %"


def journal_times():
    path = os.path.join(T.ROOT, "exports", "journal_tentatives.csv")
    out = defaultdict(list)
    if os.path.isfile(path):
        with open(path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f, delimiter=";"):
                if r["issue"] in ("PRESENT", "NON RECONNU", "REJETE") and r["temps_reconnaissance_s"]:
                    out[r["issue"]].append((float(r["temps_reconnaissance_s"]), float(r["temps_total_s"] or 0)))
    return out


def table(rows, cols):
    head = "| " + " | ".join(c for c, _ in cols) + " |\n|" + "---|" * len(cols) + "\n"
    return head + "".join("| " + " | ".join(f(r) for _, f in cols) + " |\n" for r in rows)


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter=";")
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--far-max", type=float, default=0.01)
    ap.add_argument("--margin", type=float, default=M.MARGIN)
    ap.add_argument("--sans-camera", action="store_true")
    ap.add_argument("--sim-n", type=int, default=1000)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    offline = T.offline_trials(T.load_embeddings())
    live = [] if a.sans_camera else T.live_trials(os.path.join(OUT, "essais_live.csv"))
    main_trials = live if live else offline
    source = "essais caméra en conditions réelles" if live else "essais hors-ligne (leave-one-out)"

    rows = M.sweep(main_trials, 0.3, 0.8, 0.01, a.margin)
    chosen = M.recommend_threshold(rows, a.far_max)
    eer_t, eer = M.equal_error_rate(rows)
    area = M.auc(rows)
    final = chosen["seuil"] if chosen else eer_t
    at = lambda t: M.summary(main_trials, t, a.margin)
    s_cur, s_fin = at(CURRENT), at(final)
    labels, cm = M.confusion_matrix(main_trials, final, a.margin)

    write_csv(os.path.join(OUT, "metriques_par_seuil.csv"), rows)
    with open(os.path.join(OUT, "matrice_confusion.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["vrai \\ prédit"] + labels)
        for l, line in zip(labels, cm):
            w.writerow([l] + list(map(int, line)))
    chosen_row = next((r for r in rows if r["seuil"] == round(final, 4)), None) or s_fin
    plots.roc(rows, chosen_row, os.path.join(OUT, "roc.png"))
    plots.far_frr(rows, chosen_row, os.path.join(OUT, "far_frr.png"), CURRENT)
    plots.confusion(labels, cm, final, os.path.join(OUT, "matrice_confusion.png"))
    plots.distributions(main_trials, chosen_row, os.path.join(OUT, "distributions.png"), CURRENT)

    cols = [("Seuil", lambda r: f"{r['seuil']:.2f}"), ("FAR", lambda r: pct(r["FAR"])),
            ("FRR", lambda r: pct(r["FRR"])), ("Erreurs d'identité", lambda r: pct(r["MIR"])),
            ("Précision", lambda r: pct(r["precision"])), ("Exactitude", lambda r: pct(r["exactitude"]))]
    steps = [r for r in rows if round(r["seuil"] * 100) % 5 == 0]

    # --- anti-usurpation
    sim_out = sim(a.sim_n)
    real = summarize(load_real())
    sim_tbl = "| Source simulée | Acceptés |\n|---|---|\n" + "".join(
        f"| {l} | {p} / {n} |\n" for l, n, p in sim_out.values())
    if real:
        real_tbl = "| Attaque réelle | Essais | Bloqués | Taux de blocage |\n|---|---|---|---|\n" + "".join(
            f"| {k} | {n} | {b} | {100 * b / n:.0f} % |\n" for k, (n, b) in real.items())
    else:
        real_tbl = "> **À réaliser** : aucun essai réel enregistré (voir PROTOCOLE_TESTS.md, étape 4).\n"

    # --- temps
    jt, tbl_t = journal_times(), ""
    for issue, v in jt.items():
        rec = [x[0] for x in v]
        tbl_t += (f"| {issue} | {len(v)} | {statistics.mean(rec):.2f} s | {statistics.median(rec):.2f} s | "
                  f"{max(rec):.2f} s | {statistics.mean(x[1] for x in v):.1f} s |\n")
    tbl_t = ("| Issue | Essais | Reconnaissance (moy.) | Médiane | Max | Parcours complet (moy.) |\n"
             "|---|---|---|---|---|---|\n" + tbl_t) if tbl_t else "> Journal vide.\n"

    cond = ""
    if live:
        byc = defaultdict(list)
        for t in live:
            byc[t["condition"] or "normal"].append(t)
        cond = "\n### Par condition de test\n\n" + table(
            [{"c": c, **M.summary(v, final, a.margin)} for c, v in byc.items()],
            [("Condition", lambda r: r["c"]), ("Légitimes", lambda r: str(r["n_legitimes"])),
             ("FRR", lambda r: pct(r["FRR"])), ("FAR", lambda r: pct(r["FAR"]))])

    gen = sorted(t["best_d"] for t in main_trials if t["truth"] != M.UNKNOWN)
    imp = sorted(t["best_d"] for t in main_trials if t["truth"] == M.UNKNOWN)
    mis = [(l, lb, int(cm[i][j])) for i, l in enumerate(labels) for j, lb in enumerate(labels)
           if i != j and cm[i][j] and lb != M.UNKNOWN and l != M.UNKNOWN]

    report = f"""# Rapport d'évaluation — Semaine 5

Projet : Système de contrôle d'assiduité par reconnaissance faciale (FaceNet + MTCNN, distance cosinus).
Branche : `semaine5-evaluation`. Reproduction : `python evaluation/evaluate.py`.

## 1. Résumé

| | Seuil actuel du code ({CURRENT}) | Seuil retenu ({final:.2f}) |
|---|---|---|
| FAR | {pct(s_cur['FAR'])} | {pct(s_fin['FAR'])} |
| FRR | {pct(s_cur['FRR'])} | {pct(s_fin['FRR'])} |
| Erreurs d'identité | {pct(s_cur['MIR'])} | {pct(s_fin['MIR'])} |
| Précision | {pct(s_cur['precision'])} | {pct(s_fin['precision'])} |
| Exactitude | {pct(s_cur['exactitude'])} | {pct(s_fin['exactitude'])} |

Source des métriques : {source} ({s_fin['n_legitimes']} essais légitimes, {s_fin['n_imposteurs']} essais imposteurs).
Aire sous la courbe ROC : {area:.3f}. Taux d'égalité des erreurs : {pct(eer)} au seuil {eer_t:.2f}.

**Seuil final proposé : {final:.2f}** (provisoire tant que les essais caméra ne l'ont pas confirmé) (FAR toléré ≤ {pct(a.far_max)}, puis plus faible taux de refus légitimes, médian du palier).

## 2. Méthode

- Bibliothèque : embedding moyen normalisé par étudiant ({len(set(t['truth'] for t in offline) - {M.UNKNOWN})} étudiants, 512 dimensions).
- Décision identique à `live_auth.strict_identify` : distance minimale < seuil **et** écart au 2e étudiant ≥ {a.margin}.
- Essais légitimes : chaque embedding est comparé à une bibliothèque calculée sans lui (leave-one-out).
- Essais imposteurs : chaque étudiant est retiré de la bibliothèque puis présenté comme personne inconnue.
- FAR = imposteurs acceptés / imposteurs. FRR = légitimes refusés / légitimes. Erreurs d'identité = légitimes acceptés sous un autre identifiant. Précision = identifications correctes / identifications acceptées.

## 3. Métriques par seuil (0,3 à 0,8)

{table(steps, cols)}
Détail au pas de 0,01 : `resultats/metriques_par_seuil.csv`.

![FAR et FRR](resultats/far_frr.png)

![Distributions](resultats/distributions.png)

Distances légitimes : médiane {statistics.median(gen):.3f}, maximum {max(gen):.3f}.
Distances imposteurs : minimum {min(imp):.3f}, médiane {statistics.median(imp):.3f}.

## 4. Matrice de confusion (seuil {final:.2f})

![Matrice de confusion](resultats/matrice_confusion.png)

Données : `resultats/matrice_confusion.csv`. Confusions entre étudiants inscrits : {"aucune" if not mis else ", ".join(f"{a_}→{b_} ({n})" for a_, b_, n in mis)}.

## 5. Courbe ROC

![ROC](resultats/roc.png)
{cond}
## 6. Temps de reconnaissance (journal des séances réelles)

{tbl_t}
Le temps de reconnaissance couvre MTCNN + FaceNet + comparaison ; le parcours complet inclut les défis de vivacité et de reflet.

## 7. Anti-usurpation

### Simulation du défi de reflet ({a.sim_n} essais par source)

{sim_tbl}
Une source qui ne réagit pas aux flashs passe avec une probabilité théorique ≤ 0,2 % (`alpha`) : la garantie est statistique, pas absolue.

### Essais réels (photo imprimée, photo sur téléphone)

{real_tbl}
Objectif du cahier des charges : blocage à 100 %.

## 8. Limites

- Les images d'inscription viennent de sessions de capture proches : les distances légitimes sont **optimistes**. Les essais caméra (10 par étudiant, éclairages variés, lunettes, profil) doivent confirmer le seuil.
- Seulement 7 identités : le FAR imposteur repose sur peu de personnes différentes.
- La simulation de reflet valide la logique statistique, pas le comportement d'un vrai écran et d'une vraie caméra.

## 9. Reste à faire

Voir `evaluation/PROTOCOLE_TESTS.md` : essais caméra, essais anti-usurpation réels, puis relancer `python evaluation/evaluate.py` pour régénérer ce rapport.
"""
    with open(os.path.join(OUT, "rapport_evaluation.md"), "w", encoding="utf-8") as f:
        f.write(report)
    print(f"Seuil retenu {final:.2f} | FAR {pct(s_fin['FAR'])} FRR {pct(s_fin['FRR'])} "
          f"précision {pct(s_fin['precision'])} | AUC {area:.3f}")


if __name__ == "__main__":
    main()
