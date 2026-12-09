"""Thème visuel de l'application : TOUTES les couleurs et tous les styles sont ici.

Style : application SaaS sobre. Fond gris-bleu très clair, cartes blanches à bordure discrète,
accents indigo / violet doux. Les couleurs d'état (vert sauge, rose atténué, ambre doux) sont
volontairement désaturées pour reposer les yeux.

Pour changer l'aspect, modifiez la palette ci-dessous : app.py et teacher_panel.py l'utilisent.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

FF = "Segoe UI"
FF_B = "Segoe UI Semibold"       # titres et libellés importants (retombe sur Segoe UI si absente)

# --- palette -----------------------------------------------------------------------------------
BG = "#F6F7FB"           # fond de l'application
CARD = "#FFFFFF"
SOFT = "#EEF0F8"         # surfaces secondaires (boutons neutres, en-têtes de tableau)
BORDER = "#E5E7F0"
INK = "#2B2F45"          # texte principal
TEXT = INK
MUTED = "#656A86"
NEUTRAL = "#D5D8E6"      # cadre de la caméra au repos

BLUE = "#5B6AD0"         # indigo : action principale
VIOLET = "#6C5FC4"       # violet doux : espace enseignant
GREEN = "#2E8566"        # vert sauge : valider / présent
RED = "#C24D58"          # rose atténué : arrêter / retirer / échec
AMBER = "#D9A441"        # ambre doux : manuel / attention

NAVY = INK               # alias (anciens noms)
ACCENT = BLUE
GRADIENT = ("#8E9CF5", "#B4A7EC")

# état -> couleur du cadre de la caméra
SOLID = {"info": "#7C8AE6", "ok": "#58B792", "warn": "#E3B964", "error": "#E08A92"}
# état -> (texte, fond pastel) : bandeau de résultat, pastille d'état, titres
LEVELS = {"info": ("#4655B5", "#E8ECFC"), "ok": ("#2F7A5B", "#E4F4EC"),
          "warn": ("#8A6419", "#FBF1DC"), "error": ("#B2434C", "#FBE9EA")}
BANNER = dict(LEVELS, idle=(MUTED, SOFT))
STEP_ICON = {"ok": ("✔ ", "#2F7A5B"), "current": ("▶ ", BLUE), "todo": ("○ ", "#A4A9C2")}


def mix(c1: str, c2: str, t: float) -> str:
    """Couleur intermédiaire entre c1 et c2 (t = 0 -> c1, t = 1 -> c2)."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


class GradientStrip(tk.Canvas):
    """Très fine bande à dégradé doux (liseré des fenêtres de dialogue)."""

    def __init__(self, master, colors=GRADIENT, height: int = 3):
        super().__init__(master, height=height, highlightthickness=0, bd=0, bg=CARD)
        self.colors = colors
        self.bind("<Configure>", self._draw)

    def _draw(self, event):
        self.delete("all")
        width, height = max(event.width, 1), max(event.height, 1)
        segments, step = len(self.colors) - 1, max(2, width // 240)
        for x in range(0, width, step):
            pos = x / max(width - 1, 1) * segments
            i = min(int(pos), segments - 1)
            self.create_rectangle(x, 0, x + step, height, outline="",
                                  fill=mix(self.colors[i], self.colors[i + 1], pos - i))


def apply_styles(root: tk.Misc) -> None:
    st = ttk.Style(root)
    st.theme_use("clam")

    # boutons : plats, états survol (active) et appui (pressed) discrets
    st.configure("TButton", font=(FF_B, 10), padding=(16, 10), borderwidth=0, relief="flat",
                 background=SOFT, foreground=INK, focuscolor=SOFT)
    st.map("TButton", background=[("disabled", "#F3F4F9"), ("pressed", "#D6DBEE"), ("active", "#E2E6F4")],
           foreground=[("disabled", "#A4A9C2")])

    # --- Styles de boutons colorés ------------------------------------------------------------
    # (name, base, hover, press, foreground)
    # Note : Problem utilise AMBER (ambre doux) + texte sombre pour rester lisible,
    # au lieu de YELLOW importé de live_auth.py (qui donnait un rendu noir/illisible).
    for name, base, hover, press, fg in (
            ("Primary", BLUE, "#4B59BD", "#3F4DAA", "white"),
            ("Success", GREEN, "#287356", "#206147", "white"),
            ("Danger", RED, "#AD424D", "#993943", "white"),
            ("Accent", VIOLET, "#5E52B3", "#5146A0", "white"),
            ("Problem", AMBER, "#C4922E", "#A97A1C", "white"),
            ("Light", SOFT, "#E2E6F4", "#D6DBEE", INK)):
        st.configure(f"{name}.TButton", background=base, foreground=fg, focuscolor=base)
        st.map(f"{name}.TButton",
               background=[("disabled", "#E3E6F1"), ("pressed", press), ("active", hover)],
               foreground=[("disabled", "#A4A9C2")])

    # tableaux : en-tête gris clair, lignes aérées
    st.configure("Treeview", font=(FF, 11), rowheight=36, background=CARD, fieldbackground=CARD,
                 foreground=INK, borderwidth=0)
    st.configure("Treeview.Heading", font=(FF_B, 10), background=SOFT, foreground=MUTED,
                 relief="flat", padding=9)
    st.map("Treeview.Heading", background=[("active", "#E2E6F4")])
    st.map("Treeview", background=[("selected", "#E3E7FB")], foreground=[("selected", INK)])

    # onglets
    st.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
    st.configure("TNotebook.Tab", font=(FF_B, 10), padding=(20, 11), background=SOFT,
                 foreground=MUTED, borderwidth=0)
    st.map("TNotebook.Tab", background=[("selected", CARD)], foreground=[("selected", BLUE)])

    # champs, curseurs, défilement
    st.configure("TEntry", padding=7, fieldbackground=CARD, bordercolor=BORDER)
    st.configure("TCombobox", padding=6, fieldbackground=CARD, bordercolor=BORDER)
    st.configure("TCheckbutton", background=CARD, font=(FF, 10))
    st.configure("Horizontal.TScale", background=CARD, troughcolor=BORDER)
    st.configure("Vertical.TScrollbar", background="#D5D8E6", troughcolor=BG, borderwidth=0, arrowcolor=MUTED)