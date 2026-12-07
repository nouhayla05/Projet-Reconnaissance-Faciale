"""Graphiques du rapport de la semaine 5 (palette validée : bleu #257de0 / orange #f47230)."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

from metrics import UNKNOWN

BLUE, ORANGE, INK, MUTED, GRID = "#257de0", "#f47230", "#191919", "#666666", "#efefef"
plt.rcParams.update({"font.size": 10, "axes.edgecolor": MUTED, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
                     "axes.axisbelow": True, "figure.dpi": 150})


def _save(fig, path):
    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def roc(rows, chosen, path, title_extra=""):
    fig, ax = plt.subplots(figsize=(6.2, 4.6))
    far, tar = [r["FAR"] for r in rows], [r["TAR"] for r in rows]
    ax.plot(far, tar, color=BLUE, lw=2, marker="o", ms=3.5)
    seen = set()
    for r in rows:
        key = (round(r["FAR"], 4), round(r["TAR"], 4))
        hot = r is chosen
        mark = abs(round(r["seuil"] * 20) - r["seuil"] * 20) < 1e-6 and key not in seen
        if hot or mark:
            seen.add(key)
            ax.plot(r["FAR"], r["TAR"], "o", ms=8 if hot else 6, color=ORANGE if hot else BLUE,
                    mec="white", mew=1.5, zorder=3)
            ax.annotate(f"seuil {r['seuil']:.2f}", (r["FAR"], r["TAR"]), textcoords="offset points",
                        xytext=(0, 10 if hot else -16), ha="center", color=INK, fontsize=8.5,
                        fontweight="bold" if hot else "normal")
    xmax = max(far) * 1.12 + 0.01
    ax.set(xlabel="FAR (imposteurs acceptés)", ylabel="TAR (légitimes identifiés)",
           xlim=(-0.02, xmax), ylim=(min(0.9, min(tar) - 0.02), 1.02),
           title=f"Courbe ROC, seuil de {rows[0]['seuil']:.1f} à {rows[-1]['seuil']:.1f}{title_extra}")
    ax.text(xmax, ax.get_ylim()[0] + 0.01, "axes recadrés sur la zone utile", ha="right", color=MUTED, fontsize=8)
    ax.title.set_color(INK)
    _save(fig, path)


def far_frr(rows, chosen, path, current=0.5):
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    t = [r["seuil"] for r in rows]
    far = [100 * r["FAR"] for r in rows]
    frr = [100 * (r["FRR"] + r["MIR"]) for r in rows]
    ax.plot(t, far, color=ORANGE, lw=2)
    ax.plot(t, frr, color=BLUE, lw=2)
    ax.text(t[-1], far[-1] + 2, "FAR : imposteurs acceptés", color=INK, ha="right", fontsize=9)
    ax.text(t[-1], frr[-1] + 4, "FRR + erreurs d'identité : légitimes refusés", color=INK, ha="right", fontsize=9)
    ax.axvline(current, color=MUTED, ls=":", lw=1)
    ax.text(current + 0.005, 60, "seuil actuel\ndu code (0,5)", color=MUTED, fontsize=8.5)
    if chosen:
        ax.axvline(chosen["seuil"], color=INK, lw=1.2)
        ax.text(chosen["seuil"] + 0.005, 80, f"seuil retenu\n{chosen['seuil']:.2f}", color=INK, fontsize=8.5, fontweight="bold")
    ax.set(xlabel="Seuil de distance cosinus", ylabel="Taux (%)", ylim=(-2, 105),
           title="FAR et FRR en fonction du seuil")
    ax.title.set_color(INK)
    _save(fig, path)


def confusion(labels, m, threshold, path):
    fig, ax = plt.subplots(figsize=(6.4, 5.4))
    cmap = LinearSegmentedColormap.from_list("bleu", ["#ffffff", "#cce3fd", "#519ced", "#0e3d7e"])
    ax.imshow(m, cmap=cmap, vmin=0, vmax=max(1, m.max()))
    ax.grid(False)
    n = len(labels)
    ax.set_xticks(range(n), labels, rotation=45, ha="right")
    ax.set_yticks(range(n), labels)
    for i in range(n):
        for j in range(n):
            if m[i, j]:
                ax.text(j, i, int(m[i, j]), ha="center", va="center", fontsize=9,
                        color="white" if m[i, j] > 0.55 * m.max() else INK)
    ax.set(xlabel="Identité prédite", ylabel="Identité réelle",
           title=f"Matrice de confusion (seuil {threshold:.2f})")
    ax.title.set_color(INK)
    for s in ax.spines.values():
        s.set_visible(False)
    _save(fig, path)


def distributions(trials, chosen, path, current=0.5):
    gen = [t["best_d"] for t in trials if t["truth"] != UNKNOWN]
    imp = [t["best_d"] for t in trials if t["truth"] == UNKNOWN]
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    bins = np.linspace(0, 0.8, 41)
    ax.hist(gen, bins=bins, color=BLUE, alpha=0.85, edgecolor="white", linewidth=1)
    ax.hist(imp, bins=bins, color=ORANGE, alpha=0.85, edgecolor="white", linewidth=1)
    ax.axvline(current, color=MUTED, ls=":", lw=1)
    ax.text(current + 0.005, ax.get_ylim()[1] * 0.9, "0,5", color=MUTED, fontsize=8.5)
    if chosen:
        ax.axvline(chosen["seuil"], color=INK, lw=1.2)
        ax.text(chosen["seuil"] + 0.005, ax.get_ylim()[1] * 0.78, f"retenu {chosen['seuil']:.2f}",
                color=INK, fontsize=8.5, fontweight="bold")
    ax.text(0.02, ax.get_ylim()[1] * 0.55, "Même personne", color=INK, fontsize=9)
    ax.text(0.55, ax.get_ylim()[1] * 0.35, "Personnes\ndifférentes", color=INK, fontsize=9)
    ax.set(xlabel="Distance cosinus au plus proche étudiant", ylabel="Nombre d'essais",
           title="Distances : même personne ou personnes différentes")
    ax.title.set_color(INK)
    _save(fig, path)
