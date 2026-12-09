"""Interface de contrôle d'assiduité par reconnaissance faciale (Tkinter).

Lancement (depuis le dossier du projet, venv activé) :
    python app.py

Rôles des fichiers :
    app.py               cette interface (fenêtre principale = MODE ÉTUDIANT, plein écran du reflet)
    teacher_panel.py     espace enseignant (PIN, verrouillage auto, tableaux Présences / Problèmes / Journal)
    problems.py          notifications : problèmes signalés par les étudiants ou détectés par le système
    Security.py          code PIN haché, essais limités (PinStore)
    auth_session.py      logique de vérification (reprend live_auth.py, sans fenêtre) + thread webcam
    attendance_store.py  présences, sauvegarde CSV automatique, journal des tentatives
    roster.py            liste de classe (identifiant -> nom), fichier local etudiants.csv

Deux niveaux d'accès :
    ÉTUDIANT (par défaut) : démarrer / arrêter le contrôle, caméra, consigne, résultat, tableau en
                            lecture seule, « Personne suivante », « J'ai un problème », quitter.
                            Aucun code demandé.
    ENSEIGNANT (code PIN, SEULEMENT via le bouton « Mode enseignant ») : confirmer ou retirer une
                            présence, exporter (présence et journal), lever le blocage, régler le seuil.
    Le mode enseignant se reverrouille seul après 60 s d'inactivité.

L'interface ne contient AUCUNE logique de reconnaissance : elle affiche ce que renvoie auth_session.
"""
from __future__ import annotations

import argparse
import os
import queue
import threading
import time
import tkinter as tk
import traceback
from tkinter import messagebox, ttk

import cv2
from PIL import Image, ImageTk

from attendance_store import MODE_AUTO, MODE_MANUAL, STATUS_PRESENT, AttendanceStore
from problems import DONE, MAX_COMMENT, RESOLVED_AUTO, SOURCE_STUDENT, STUDENT_REASONS, ProblemBoard
from roster import Roster
from Security import PinStore
from teacher_panel import PinDialog, TeacherSession, TeacherWindow, teacher_only
from theme import (AMBER, BANNER, BG, BLUE, BORDER, CARD, FF, FF_B, GREEN, LEVELS, MUTED, NAVY, NEUTRAL, RED, SOLID,
                   STEP_ICON, TEXT, GradientStrip, apply_styles, mix)

BASE = os.path.dirname(os.path.abspath(__file__))
VW, VH = 520, 390                                   # taille d'affichage de la webcam

PLACEHOLDER_STEPS = [("1. ???", "todo"), ("2. ???", "todo"), ("3. ???", "todo"),
                     ("4. Test anti-écran (reflet)", "todo")]
FAIL_ALERT = 3                                      # échecs consécutifs avant l'alerte automatique
HELP_DEFAULT = "Un souci avec la caméra ou la reconnaissance ? Appuyez sur « J'ai un problème »."
HELP_PENDING = "Demande envoyée : l'enseignant est prévenu."
CONSENT_TEXT = (
    "Avant de commencer, vérifiez que :\n"
    "• chaque participant a donné son consentement écrit (objectif, durée de conservation, "
    "droit à l'effacement) ;\n"
    "• aucune image n'est enregistrée : seuls l'identifiant, l'heure et le statut sont conservés ;\n"
    "• les données sont supprimées après la démonstration ;\n"
    "• en cas d'échec de reconnaissance, l'enseignant peut confirmer la présence manuellement.")


def center(win: tk.Toplevel, master: tk.Misc):
    win.update_idletasks()
    x = master.winfo_rootx() + (master.winfo_width() - win.winfo_width()) // 2
    y = master.winfo_rooty() + (master.winfo_height() - win.winfo_height()) // 3
    win.geometry(f"+{max(0, x)}+{max(0, y)}")


class SetupDialog(tk.Toplevel):
    """Nouvelle séance : nom du cours + consentement obligatoire."""

    def __init__(self, master):
        super().__init__(master, bg=CARD)
        self.title("Nouvelle séance")
        self.resizable(False, False)
        self.transient(master)
        self.result = None
        GradientStrip(self, height=3).pack(fill="x")
        tk.Label(self, text="Nouvelle séance de contrôle", bg=CARD, fg=NAVY,
                 font=(FF_B, 15)).pack(anchor="w", padx=24, pady=(20, 6))
        tk.Label(self, text="Nom du cours / de la séance", bg=CARD, fg=MUTED,
                 font=(FF, 10)).pack(anchor="w", padx=24)
        self.course = tk.StringVar(value="Séance")
        ttk.Entry(self, textvariable=self.course, width=48).pack(padx=24, pady=(2, 14), fill="x")
        tk.Label(self, text=CONSENT_TEXT, bg=CARD, fg=TEXT, justify="left", wraplength=470,
                 font=(FF, 10)).pack(anchor="w", padx=24)
        self.consent = tk.BooleanVar(value=False)
        ttk.Checkbutton(self, text="Je confirme que le consentement écrit des participants a été obtenu.",
                        variable=self.consent, command=self._toggle).pack(anchor="w", padx=24, pady=14)
        row = tk.Frame(self, bg=CARD)
        row.pack(fill="x", padx=24, pady=(0, 20))
        ttk.Button(row, text="Quitter", command=self._cancel).pack(side="right", padx=(8, 0))
        self.ok_btn = ttk.Button(row, text="Commencer", style="Primary.TButton",
                                 command=self._ok, state="disabled")
        self.ok_btn.pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        center(self, master)
        self.grab_set()
        self.focus_set()

    def _toggle(self):
        self.ok_btn.configure(state="normal" if self.consent.get() else "disabled")

    def _ok(self):
        self.result = self.course.get().strip() or "Séance"
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()


class ReportDialog(tk.Toplevel):
    """« J'ai un problème » : l'étudiant choisit son nom et un motif. Ne crée JAMAIS de présence."""

    def __init__(self, master, choices, reasons):
        super().__init__(master, bg=CARD)
        self.title("J'ai un problème")
        self.resizable(False, False)
        self.transient(master)
        self.result = None
        self._ids = {label: sid for sid, label in choices}
        GradientStrip(self, height=3).pack(fill="x")
        tk.Label(self, text="Prévenir l'enseignant", bg=CARD, fg=NAVY,
                 font=(FF_B, 15)).pack(anchor="w", padx=24, pady=(20, 4))
        tk.Label(self, text="Votre demande est transmise à l'enseignant, qui vérifiera et règlera le "
                            "problème. Elle ne vous marque pas présent(e).",
                 bg=CARD, fg=MUTED, font=(FF, 10), wraplength=430, justify="left").pack(
            anchor="w", padx=24, pady=(0, 12))
        tk.Label(self, text="Qui êtes-vous ?", bg=CARD, fg=TEXT, font=(FF, 10)).pack(anchor="w", padx=24)
        self.student = ttk.Combobox(self, values=[label for _, label in choices], state="readonly", width=46)
        self.student.pack(padx=24, pady=(2, 10), fill="x")
        tk.Label(self, text="Quel est le problème ?", bg=CARD, fg=TEXT, font=(FF, 10)).pack(anchor="w", padx=24)
        self.reason = ttk.Combobox(self, values=list(reasons), state="readonly", width=46)
        self.reason.current(0)
        self.reason.pack(padx=24, pady=(2, 10), fill="x")
        tk.Label(self, text="Précision (facultatif)", bg=CARD, fg=TEXT, font=(FF, 10)).pack(anchor="w", padx=24)
        self.comment = tk.StringVar()
        self.comment.trace_add("write", self._limit)
        ttk.Entry(self, textvariable=self.comment, width=48).pack(padx=24, pady=(2, 6), fill="x")
        self.err = tk.Label(self, text="", bg=CARD, fg=LEVELS["error"][0], font=(FF, 10))
        self.err.pack(anchor="w", padx=24)
        row = tk.Frame(self, bg=CARD)
        row.pack(fill="x", padx=24, pady=(8, 20))
        ttk.Button(row, text="Annuler", command=self.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(row, text="Envoyer à l'enseignant", style="Primary.TButton", command=self._ok).pack(side="right")
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        center(self, master)
        self.grab_set()

    def _limit(self, *_):
        value = self.comment.get()
        if len(value) > MAX_COMMENT:
            self.comment.set(value[:MAX_COMMENT])

    def _ok(self):
        label = self.student.get()
        if not label:
            self.err.configure(text="Choisissez votre nom dans la liste.")
            return
        self.result = (self._ids[label], self.reason.get(), self.comment.get().strip())
        self.destroy()


class FlashWindow:
    """Fenêtre plein écran du test de reflet : l'écran émet les flashs rouge / vert / bleu.

    Elle est pilotée par l'horloge de la session (flash_view), pas par les images de la caméra :
    la couleur affichée correspond donc exactement à la séquence attendue par antispoof.py.
    """

    def __init__(self, master):
        self.master = master
        self.win = tk.Toplevel(master, bg="black")
        self.win.withdraw()
        self.win.title("Test anti-écran")
        self.label = tk.Label(self.win, text="", fg="white", bg="black", font=(FF, 24))
        self.label.place(relx=0.5, rely=0.5, anchor="center")
        self.visible, self._key = False, None

    def update_view(self, view):
        if view is None:
            if self.visible:
                self.win.withdraw()
                self.visible, self._key = False, None
                self.master.focus_force()
            return
        color, msg = view
        if not self.visible:
            self.win.attributes("-fullscreen", True)
            self.win.attributes("-topmost", True)
            self.win.deiconify()
            self.win.lift()
            self.visible = True
        hexcol = "#000000" if color is None else "#%02x%02x%02x" % (color[2], color[1], color[0])
        if (hexcol, msg) != self._key:
            self.win.configure(bg=hexcol)
            self.label.configure(bg=hexcol, text=msg)
            self._key = (hexcol, msg)


class App(tk.Tk):
    def __init__(self, args):
        super().__init__()
        self.args = args
        self.title("Contrôle d'assiduité — Reconnaissance faciale")
        self.geometry("1240x780")
        self.minsize(1100, 700)
        self.configure(bg=BG)
        self.auth = self.engine = self.store = self.roster = self.worker = None
        self.session_name = "Séance"
        self._loader_q: "queue.Queue" = queue.Queue()
        self._last_seq, self._last_img_t, self._status_key, self._photo = -1, 0.0, None, None
        self.show_names = tk.BooleanVar(value=True)
        self.threshold = tk.DoubleVar(value=0.50)
        self.lockout_left = 0                       # secondes de blocage anti-fraude (lu par l'espace enseignant)
        self._pending_events: list = []             # événements survenus avant la création du registre
        self.pin = PinStore(os.path.join(BASE, ".code_enseignant.json"))
        self.teacher = TeacherSession(self.pin, on_event=self._log_event)
        self.teacher_win = None
        self.problems = ProblemBoard()                  # notifications (problèmes signalés)
        self.sound_on = tk.BooleanVar(value=True)       # alerte sonore, réglable par l'enseignant
        self._fail_streak, self._was_lockout, self._blink = 0, False, False
        self._help_job = None                           # minuteur du message d'aide temporaire
        self._glow_job, self._fade_job, self._cam_color = None, None, NEUTRAL
        self._setup_styles()
        self._build_ui()
        self.flash = FlashWindow(self)
        self.protocol("WM_DELETE_WINDOW", self._quit)
        self.after(150, self._open_setup)
        self.after(15, self._poll)
        self.after(500, self._tick)

    # ------------------------------------------------------------------ styles / construction
    def _setup_styles(self):
        apply_styles(self)

    @staticmethod
    def _card(parent):
        return tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)

    def _build_ui(self):
        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(3, weight=1)

        header = tk.Frame(self, bg=CARD)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        tk.Label(header, text="Contrôle d'assiduité", fg=TEXT, bg=CARD,
                 font=(FF_B, 18)).pack(side="left", padx=(24, 12), pady=16)
        tk.Label(header, text="Reconnaissance faciale · ENSA Fès", fg=MUTED, bg=CARD,
                 font=(FF, 11)).pack(side="left")
        self.teacher_btn = ttk.Button(header, text="Mode enseignant", style="Accent.TButton",
                                      command=self._toggle_teacher, state="disabled")
        self.teacher_btn.pack(side="right", padx=(8, 24), pady=10)
        self.badge = tk.Label(header, text="", font=(FF_B, 10), padx=14, pady=5)
        self.badge.pack(side="right", padx=8)
        self.session_lbl = tk.Label(header, text="", fg=MUTED, bg=CARD, font=(FF, 10))
        self.session_lbl.pack(side="right")
        tk.Frame(self, bg=BORDER, height=1).grid(row=1, column=0, columnspan=2, sticky="ew")
        # barre d'alerte : visible tant qu'un problème attend l'enseignant (aucun nom affiché)
        self.alert_bar = tk.Label(self, text="", font=(FF_B, 11), anchor="w", padx=24, pady=9,
                                  fg=LEVELS["warn"][0], bg=LEVELS["warn"][1])
        self.alert_bar.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.alert_bar.grid_remove()

        # --- colonne gauche : caméra (cadre qui prend la couleur de l'état), commandes, consignes, résultat
        left = tk.Frame(self, bg=BG)
        left.grid(row=3, column=0, sticky="ns", padx=(18, 10), pady=14)
        self.cam_frame = tk.Frame(left, bg=NEUTRAL, padx=5, pady=5)
        self.cam_frame.pack(fill="x")
        holder = tk.Frame(self.cam_frame, width=VW, height=VH, bg="#0B1020")
        holder.pack()
        holder.pack_propagate(False)
        self.video = tk.Label(holder, text="Caméra arrêtée", fg="#8F96B8", bg="#0B1020", font=(FF, 13))
        self.video.pack(fill="both", expand=True)

        ctrl = tk.Frame(left, bg=BG)
        ctrl.pack(fill="x", pady=12)
        self.btn_start = ttk.Button(ctrl, text="▶  Démarrer le contrôle", style="Success.TButton",
                                    command=self._start, state="disabled")
        self.btn_stop = ttk.Button(ctrl, text="■  Arrêter", style="Danger.TButton",
                                   command=self._stop, state="disabled")
        self.btn_restart = ttk.Button(ctrl, text="↻  Personne suivante", style="Primary.TButton",
                                      command=self._restart, state="disabled")
        for b in (self.btn_start, self.btn_stop, self.btn_restart):
            b.pack(side="left", padx=(0, 8))

        guide = self._card(left)
        guide.pack(fill="x")
        guide.columnconfigure(0, weight=1)
        info = tk.Frame(guide, bg=CARD)
        info.grid(row=0, column=0, sticky="nw", padx=16, pady=12)
        self.title_lbl = tk.Label(info, text="", bg=CARD, fg=TEXT, font=(FF_B, 14),
                                  wraplength=290, justify="left")
        self.title_lbl.pack(anchor="w")
        self.detail_lbl = tk.Label(info, text="", bg=CARD, fg=MUTED, font=(FF, 10),
                                   wraplength=290, justify="left")
        self.detail_lbl.pack(anchor="w", pady=(4, 0))
        steps = tk.Frame(guide, bg=CARD)
        steps.grid(row=0, column=1, sticky="ne", padx=16, pady=12)
        self.step_lbls = [tk.Label(steps, text="", bg=CARD, font=(FF, 10), anchor="w") for _ in range(4)]
        for lb in self.step_lbls:
            lb.pack(anchor="w", pady=2)

        # hauteur fixe (3 lignes) : le bandeau ne fait pas sauter la mise en page quand le texte change
        self.banner = tk.Label(left, text="", font=(FF_B, 17), height=3, wraplength=VW + 10,
                               justify="center")
        self.banner.pack(fill="x", pady=(12, 0))
        self._banner("Aucun résultat pour l'instant", "idle")
        self._apply_status_raw("Contrôle arrêté", "Chargement…", "info", PLACEHOLDER_STEPS)

        # --- colonne droite : statistiques / tableau / « J'ai un problème » / note
        right = tk.Frame(self, bg=BG)
        right.grid(row=3, column=1, sticky="nsew", padx=(10, 18), pady=14)
        right.rowconfigure(1, weight=1)          # le tableau (row=1) prend l'espace vertical
        right.columnconfigure(0, weight=1)

        # row=0 : statistiques
        stats = tk.Frame(right, bg=BG)
        stats.grid(row=0, column=0, sticky="ew")
        self.stat_lbls = {}
        for i, (key, caption, color) in enumerate((("present", "Présent(e)s", LEVELS["ok"][0]),
                                                   ("absent", "Absent(e)s", LEVELS["error"][0]),
                                                   ("rate", "Taux de présence", LEVELS["info"][0]))):
            stats.columnconfigure(i, weight=1)
            card = self._card(stats)
            card.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 10, 0))
            tk.Frame(card, bg=mix(color, "#FFFFFF", 0.45), height=3).pack(fill="x")
            self.stat_lbls[key] = tk.Label(card, text="–", bg=CARD, fg=color, font=(FF_B, 30))
            self.stat_lbls[key].pack(pady=(8, 0))
            tk.Label(card, text=caption, bg=CARD, fg=MUTED, font=(FF, 10)).pack(pady=(0, 10))

        # row=1 : tableau des présences (lecture seule)
        tbl = self._card(right)
        tbl.grid(row=1, column=0, sticky="nsew", pady=12)
        tbl.rowconfigure(0, weight=1)
        tbl.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(tbl, columns=("id", "nom", "prenom", "statut", "heure", "mode"),
                                 show="headings", selectmode="none")      # lecture seule pour les étudiants
        for col, text, width in (("id", "Identifiant", 90), ("nom", "Nom", 140),
                                 ("prenom", "Prénom", 140), ("statut", "Statut", 140),
                                 ("heure", "Heure", 80), ("mode", "Mode", 100)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor="w")
        self.tree.tag_configure("present", background="#EAF6F0", foreground="#2F6F53")
        self.tree.tag_configure("manual", background="#FBF3E2", foreground="#7A5A18")
        self.tree.tag_configure("absent", foreground=MUTED)
        sb = ttk.Scrollbar(tbl, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

        # row=2 : « J'ai un problème » + son message, SOUS le tableau
        # ⚠ ttk.Button n'accepte PAS bg= : on utilise un style ttk personnalisé (Problem.TButton)
        helpbar = tk.Frame(right, bg=BG)
        helpbar.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        self.btn_help = ttk.Button(helpbar, text="⚠  J'ai un problème", style="Problem.TButton",
                                   command=self._report_dialog, state="disabled")
        self.btn_help.pack(side="left")
        self.help_lbl = tk.Label(helpbar, text="", bg=BG, fg=MUTED, font=(FF, 10), anchor="w",
                                 wraplength=520, justify="left")
        self.help_lbl.pack(side="left", padx=12)

        # row=3 : note de bas de colonne
        tk.Label(right, text="Confirmation manuelle, annulation, export et réglages : réservés à "
                             "l'enseignant (bouton « Mode enseignant »).",
                 bg=BG, fg=MUTED, font=(FF, 9), anchor="w").grid(row=3, column=0, sticky="ew")

        self.footer = tk.Label(self, text="", bg=BG, fg=MUTED, font=(FF, 9), anchor="w")
        self.footer.grid(row=4, column=0, columnspan=2, sticky="ew", padx=18, pady=(0, 8))
        self._set_badge("En attente", "info")

    # ------------------------------------------------------------------ petits utilitaires UI
    def _set_badge(self, text, level):
        fg, bg = LEVELS[level]
        self.badge.configure(text=text, fg=fg, bg=bg)

    def _banner(self, text, level):
        """Bandeau de résultat en teinte pastel ; le cadre de la caméra prend la couleur de l'état."""
        fg, bg = BANNER[level]
        self.banner.configure(text=text, fg=fg, bg=bg)
        if level == "idle":
            self._glow(None)
        else:
            self._glow(level, hold_ms=4000 if level in ("ok", "warn", "error") else 0)

    def _glow(self, level=None, hold_ms: int = 0):
        """Couleur du cadre de la caméra ; après un résultat, il revient au bleu au bout de 4 s."""
        if self._glow_job is not None:
            self.after_cancel(self._glow_job)
            self._glow_job = None
        self._paint_cam(SOLID.get(level, NEUTRAL))
        if hold_ms:
            self._glow_job = self.after(hold_ms, self._glow_rest)

    def _paint_cam(self, target: str, steps: int = 6):
        """Fondu rapide (~0,15 s) vers la nouvelle couleur du cadre : seule animation de l'interface."""
        if self._fade_job is not None:
            self.after_cancel(self._fade_job)
            self._fade_job = None
        start = self._cam_color

        def step(i):
            self._cam_color = mix(start, target, i / steps)
            self.cam_frame.configure(bg=self._cam_color)
            self._fade_job = self.after(25, step, i + 1) if i < steps else None
        step(1)

    def _glow_rest(self):
        self._glow_job = None
        self._glow("info" if self.worker is not None else None)

    def _apply_status_raw(self, title, detail, level, steps):
        fg, _ = LEVELS[level]
        self.title_lbl.configure(text=title, fg=fg if level != "info" else TEXT)
        self.detail_lbl.configure(text=detail)
        for lb, (text, state) in zip(self.step_lbls, steps):
            icon, color = STEP_ICON[state]
            lb.configure(text=icon + text, fg=color,
                         font=(FF, 10, "bold" if state == "current" else "normal"))

    def _apply_status(self, st):
        key = (st.title, st.detail, st.level, tuple(st.steps))
        if key != self._status_key:
            self._status_key = key
            self._apply_status_raw(st.title, st.detail, st.level, st.steps or PLACEHOLDER_STEPS)
        left = st.lockout_left
        if left > 0 and not self._was_lockout:                       # le poste vient d'être bloqué
            self._auto_alert("ANTIFRAUDE", f"poste bloqué {left} s après des échecs du test de reflet")
        elif left == 0 and self.problems.open_system("ANTIFRAUDE"):   # blocage terminé ou levé
            self._auto_resolve("ANTIFRAUDE", "blocage terminé : le poste est de nouveau disponible")
        self._was_lockout, self.lockout_left = left > 0, left

    def _apply_threshold(self):
        value = round(self.threshold.get(), 2)
        if self.worker is not None:
            self.worker.threshold = value

    # ------------------------------------------------------------------ notifications : problèmes signalés
    def _set_help(self, text: str, level: str = "info", hold_ms: int = 0):
        """Message à côté du bouton « J'ai un problème ». Avec hold_ms, il disparaît tout seul."""
        if self._help_job is not None:
            self.after_cancel(self._help_job)
            self._help_job = None
        self.help_lbl.configure(text=text, fg=LEVELS[level][0] if text else MUTED)
        if hold_ms:
            self._help_job = self.after(hold_ms, self._reset_help)

    def _reset_help(self):
        """Retour au message d'aide normal (ou « demande envoyée » s'il reste une demande ouverte)."""
        self._help_job = None
        if any(p.is_open and p.source == SOURCE_STUDENT for p in self.problems.items()):
            self._set_help(HELP_PENDING, "ok")
        else:
            self._set_help(HELP_DEFAULT if self.engine is not None else "")

    def _journal(self, issue: str, sid: str = None, details: str = ""):
        if self.store is not None:
            self.store.log_attempt(issue, sid, details=details)
        else:
            self._pending_events.append((issue, details))

    def _diagnostic(self) -> str:
        """Contexte joint à chaque signalement (texte seul, aucune image)."""
        parts = ["caméra active" if self.worker is not None else "caméra arrêtée",
                 f"seuil {self.threshold.get():.2f}"]
        if self.lockout_left > 0:
            parts.append(f"poste bloqué {self.lockout_left} s")
        if self.store is not None:
            fails = [r for r in self.store.events if r[2] in ("NON RECONNU", "REJETE")][-3:]
            if fails:
                parts.append("derniers échecs : " + ", ".join(
                    r[2] + (f" (distance {r[4]})" if r[4] else "") for r in fails))
        return " | ".join(parts)

    def _report_dialog(self):
        """Bouton étudiant « J'ai un problème »."""
        if self.store is None:
            return
        choices = [(sid, self.roster.label(sid, self.show_names.get()))
                   for sid, status, _, _ in self.store.rows() if status != STATUS_PRESENT]
        if not choices:
            messagebox.showinfo("J'ai un problème", "Tous les étudiants sont déjà présents.", parent=self)
            return
        dlg = ReportDialog(self, choices, STUDENT_REASONS)
        self.wait_window(dlg)
        if dlg.result:
            self._submit_report(*dlg.result)

    def _submit_report(self, sid: str, reason: str, comment: str):
        problem, message = self.problems.report_student(sid, reason, comment, self._diagnostic())
        if problem is None:
            self._set_help(message, "warn", hold_ms=8000)
            return
        self._journal("PROBLEME_SIGNALE", sid, f"#{problem.id} {reason}"
                      + (f" | {comment}" if comment else "") + f" | {problem.context}")
        self._set_help(HELP_PENDING, "ok")
        self._notify_teacher()

    def _auto_alert(self, kind: str, details: str):
        """Alerte du système (caméra, modèle, blocage, échecs répétés) : une seule alerte ouverte par type."""
        problem, is_new = self.problems.report_system(kind, details)
        if is_new:
            self._journal("PROBLEME_SIGNALE", None, f"#{problem.id} [système] {problem.label} : {details}")
            self._notify_teacher()

    def _auto_resolve(self, kind: str, note: str):
        """Ferme tout seul une alerte du système dont la cause a disparu (blocage terminé, caméra
        rétablie, reconnaissance de nouveau fonctionnelle). L'alerte disparaît de l'écran et reste
        dans le journal (PROBLEME_TRAITE, marqué [auto])."""
        changed = False
        for problem in self.problems.open_system(kind):
            if self.problems.close(problem.id, RESOLVED_AUTO, note):
                self._journal("PROBLEME_TRAITE", None, f"#{problem.id} [auto] {note}")
                changed = True
        if changed:
            self._update_alert_bar()
            self._update_teacher_btn()
            self._reset_help()

    def _track_failures(self, r):
        """Trois échecs de suite : alerte automatique à l'enseignant."""
        if r.status == "PRESENT":
            self._fail_streak = 0
            self._auto_resolve("ECHECS", "reconnaissance rétablie : une présence vient d'être enregistrée")
            return
        self._fail_streak += 1
        if self._fail_streak >= FAIL_ALERT:
            distance = getattr(r, "distance", None)
            dist = "" if distance is None else f", dernière distance {distance:.2f}"
            self._auto_alert("ECHECS", f"{self._fail_streak} échecs consécutifs (dernier : {r.status}{dist}, "
                                       f"seuil {self.threshold.get():.2f})")
            self._set_help("Plusieurs échecs : l'enseignant a été prévenu. "
                           "Vous pouvez aussi appuyer sur « J'ai un problème ».", "warn", hold_ms=15000)
            self._fail_streak = 0

    def _notify_teacher(self):
        self._update_alert_bar()
        self._update_teacher_btn()
        self._beep()

    def _beep(self):
        if not self.sound_on.get():
            return
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception:
            self.bell()

    def _update_alert_bar(self):
        pending = self.problems.pending_count()
        if pending:
            self.alert_bar.configure(text=f"⚠  L'enseignant a été prévenu : {pending} demande(s) "
                                          "en attente de traitement.")
            self.alert_bar.grid()
        else:
            self.alert_bar.grid_remove()

    # ------------------------------------------------------------------ accès enseignant
    def _log_event(self, issue: str, details: str = ""):
        """Inscrit un événement de sécurité au journal (mis en attente si le registre n'existe pas encore)."""
        if self.store is not None:
            self.store.log_attempt(issue, details=details)
        else:
            self._pending_events.append((issue, details))

    def _ask_teacher(self, allow_create: bool = True, intro: str = "") -> bool:
        """Retourne True si l'enseignant est (ou vient d'être) déverrouillé."""
        if self.teacher.unlocked:
            self.teacher.touch()
            return True
        if not self.pin.is_set():
            if not allow_create:
                messagebox.showwarning("Code enseignant", "Aucun code n'est défini. "
                                       "Redémarrez l'application pour le créer.", parent=self)
                return False
            dlg = PinDialog(self, create=True, intro=intro)
            self.wait_window(dlg)
            if dlg.result is None:
                return False
            try:
                self.pin.set_pin(dlg.result)
            except ValueError as exc:
                messagebox.showerror("Code enseignant", str(exc), parent=self)
                return False
            self.teacher.grant("PIN_DEFINI")
            return True
        dlg = PinDialog(self, verify=self.teacher.unlock, intro=intro)
        self.wait_window(dlg)
        return dlg.result is True

    def _toggle_teacher(self):
        if self.teacher.unlocked:
            self.close_teacher_space()
        elif self.store is not None and self._ask_teacher(intro=self._pin_intro()):
            self.open_teacher_space()

    def _pin_intro(self) -> str:
        return "" if self.pin.is_set() else (
            "Première utilisation : choisissez le code qui protégera l'espace enseignant "
            "(confirmation manuelle, annulation, export, réglages).")

    def open_teacher_space(self):
        if self.teacher_win is not None and self.teacher_win.winfo_exists():
            self.teacher_win.lift()
            return
        self.teacher_win = TeacherWindow(self)

    def close_teacher_space(self):
        """Ferme l'espace enseignant ET reverrouille (fermer la fenêtre = se déconnecter)."""
        win, self.teacher_win = self.teacher_win, None
        self.teacher.lock()
        if win is not None and win.winfo_exists():
            win.destroy()
        self._update_teacher_btn()

    def _update_teacher_btn(self):
        pending = self.problems.pending_count()
        if self.teacher.unlocked:
            self.teacher_btn.configure(text=f"🔒 Verrouiller ({self.teacher.seconds_left()} s)", style="Accent.TButton")
        elif pending:
            self.teacher_btn.configure(text=f"👨🏼‍🏫 Mode enseignant ({pending})", style="Danger.TButton")
        else:
            self.teacher_btn.configure(text="👨🏼‍🏫 Mode enseignant", style="Accent.TButton")

    def _tick(self):
        """Toutes les 500 ms : verrouillage automatique et état du bouton enseignant."""
        try:
            self.teacher.poll()
            if not self.teacher.unlocked and self.teacher_win is not None:
                win, self.teacher_win = self.teacher_win, None
                if win.winfo_exists():
                    win.destroy()
            self._update_teacher_btn()
            if self.problems.pending_count():                  # la barre d'alerte clignote doucement
                self._blink = not self._blink
                fg, bg = LEVELS["warn"]
                self.alert_bar.configure(fg=fg, bg=bg if self._blink else mix(bg, SOLID["warn"], 0.5))
        except Exception:
            traceback.print_exc()
        finally:
            self.after(500, self._tick)

    # ------------------------------------------------------------------ démarrage / chargement
    def _open_setup(self):
        dlg = SetupDialog(self)
        self.wait_window(dlg)
        if dlg.result is None:
            self.destroy()
            return
        self.session_name = dlg.result
        self.session_lbl.configure(text=f"{self.session_name}   ·   ")
        self._set_badge("Chargement des modèles…", "warn")
        threading.Thread(target=self._load_engine, daemon=True).start()

    def _load_engine(self):
        """Thread : import et chargement des modèles lourds (la fenêtre reste réactive)."""
        try:
            import auth_session
            engine = auth_session.Engine(self.args.library, self.args.images)
            self._loader_q.put(("ok", auth_session, engine))
        except Exception as exc:
            traceback.print_exc()
            self._loader_q.put(("err", f"{type(exc).__name__} : {exc}", None))

    def _poll_loader(self):
        try:
            kind, a, b = self._loader_q.get_nowait()
        except queue.Empty:
            return
        if kind == "err":
            self._set_badge("Erreur de chargement", "error")
            self._auto_alert("MODELE", a)
            messagebox.showerror("Chargement impossible", a, parent=self)
            return
        self.auth, self.engine = a, b
        self.roster = Roster(self.args.roster, self.engine.library.keys())
        self.store = AttendanceStore(self.session_name, self.roster.ids(), self.args.out)
        for issue, details in self._pending_events:        # événements d'accès survenus avant la séance
            self.store.log_attempt(issue, details=details)
        self._pending_events.clear()
        self.threshold.set(self.auth.la.THRESHOLD)
        self._apply_threshold()
        if not self.roster.loaded:
            self.show_names.set(False)
        self.tree["displaycolumns"] = ("id", "nom", "prenom", "statut", "heure", "mode")
        for sid in self.roster.ids():
            self.tree.insert("", "end", iid=sid, values=(sid, "", "", "", "", ""))
        self._refresh_table()
        self.btn_start.configure(state="normal")
        self.btn_help.configure(state="normal")
        self._set_help(HELP_DEFAULT)
        self.teacher_btn.configure(state="normal")
        self._set_badge("Prêt", "ok")
        self._apply_status_raw("Contrôle arrêté", "Cliquez sur « Démarrer le contrôle ».",
                               "info", PLACEHOLDER_STEPS)
        note = f" · {self.roster.warning}" if self.roster.warning else ""
        self.footer.configure(text=f"{len(self.engine.library)} étudiant(s) enrôlé(s) "
                                   f"({self.engine.library_source}){note}", fg=MUTED)

    # ------------------------------------------------------------------ contrôle de la caméra
    def _set_running(self, running: bool):
        self.btn_start.configure(state="disabled" if running or self.engine is None else "normal")
        self.btn_stop.configure(state="normal" if running else "disabled")
        self.btn_restart.configure(state="normal" if running else "disabled")
        if not running:
            self.lockout_left, self._was_lockout = 0, False
            self._glow(None)
            self._set_badge("Prêt" if self.engine else "En attente", "ok" if self.engine else "info")
        else:
            self._set_badge("Contrôle en cours", "info")
            self._glow("info")

    def _start(self):
        if self.worker is not None and self.worker.is_alive():
            return
        self.worker = self.auth.CameraWorker(self.engine, self.args.camera, round(self.threshold.get(), 2))
        self.worker.start()
        self._last_seq, self._status_key = -1, None
        self._set_running(True)
        self.video.configure(text="Démarrage de la caméra…", image="")

    def _stop(self):
        if self.worker is not None:
            self.worker.stop()
            self.worker.join(timeout=3)
            self.worker = None
        self.flash.update_view(None)
        self._photo = None
        self.video.configure(image="", text="Caméra arrêtée")
        self._status_key = None
        self._apply_status_raw("Contrôle arrêté", "Cliquez sur « Démarrer le contrôle ».",
                               "info", PLACEHOLDER_STEPS)
        self._set_running(False)

    def _restart(self):
        if self.worker is not None:
            self.worker.send("restart")

    # ------------------------------------------------------------------ boucle d'affichage
    def _poll(self):
        try:
            self._poll_loader()
            self._poll_worker()
        except Exception:
            traceback.print_exc()
        finally:
            self.after(15, self._poll)

    def _poll_worker(self):
        w = self.worker
        if w is None:
            return
        if not w.is_alive():                               # la caméra s'est arrêtée seule
            err = w.error
            self.worker = None
            self.flash.update_view(None)
            self.video.configure(image="", text="Caméra arrêtée")
            self._set_running(False)
            if err:
                self._auto_alert("CAMERA", err)
                messagebox.showerror("Caméra", err, parent=self)
            return
        s = w.session
        self.flash.update_view(s.flash_view() if s is not None else None)
        while True:
            try:
                self._handle_result(w.events.get_nowait())
            except queue.Empty:
                break
        snap = w.latest()
        if snap is not None and snap[0] != self._last_seq:
            self._last_seq = snap[0]
            _, image, status = snap
            self._apply_status(status)
            if self.problems.open_system("CAMERA"):                      # des images arrivent de nouveau
                self._auto_resolve("CAMERA", "caméra rétablie : les images arrivent de nouveau")
            if time.time() - self._last_img_t >= 0.03:
                self._show_frame(image)
                self._last_img_t = time.time()

    def _show_frame(self, bgr):
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        scale = min(VW / w, VH / h)
        if abs(scale - 1.0) > 0.01:
            rgb = cv2.resize(rgb, (int(w * scale), int(h * scale)))
        self._photo = ImageTk.PhotoImage(Image.fromarray(rgb))
        self.video.configure(image=self._photo, text="")

    # ------------------------------------------------------------------ résultats et présences
    def _handle_result(self, r):
        names = self.show_names.get()
        timing = "" if r.recognition_s is None else f"\nTemps de reconnaissance : {r.recognition_s:.1f} s"
        if r.status == "PRESENT":
            label = self.roster.label(r.student_id, names)
            if self.store.mark(r.student_id, MODE_AUTO, r.distance):
                self.store.log_attempt("PRESENT", r.student_id, r.distance, r.recognition_s,
                                       r.total_s, r.reflet_info)
                self._banner(f"✔ PRÉSENT — {label}{timing}", "ok")
            else:
                when = self.store.records[r.student_id].when.strftime("%H:%M:%S")
                self.store.log_attempt("DOUBLON", r.student_id, r.distance, r.recognition_s,
                                       r.total_s, "déjà enregistré")
                self._banner(f"Déjà enregistré à {when} — {label}", "info")
        elif r.status == "NON RECONNU":
            self.store.log_attempt("NON RECONNU", None, r.distance, r.recognition_s, r.total_s,
                                   f"{r.reason} | {r.reflet_info}")
            self._banner(f"✖ NON RECONNU{timing}", "error")
        else:
            self.store.log_attempt("REJETE", None, None, None, r.total_s, f"{r.reason} | {r.reflet_info}")
            self._banner("✖ REJETÉ — vivacité non confirmée", "error")
        self._track_failures(r)
        self._refresh_table()

    def _refresh_table(self):
        if self.store is None:
            return
        names = self.show_names.get() and self.roster.loaded
        self.tree["displaycolumns"] = (("id", "nom", "prenom") if names else ("id",)) + ("statut", "heure", "mode")
        for sid, status, hour, mode in self.store.rows():
            rec = self.store.records.get(sid)
            tag = ("absent",) if rec is None else (("manual",) if rec.mode == MODE_MANUAL else ("present",))
            first_name = self.roster.first_names.get(sid, "") if names else ""
            last_name = self.roster.last_names.get(sid, "") if names else ""
            status_label = "Présent(e)" if status == STATUS_PRESENT else "Absent(e)"
            if not self.roster.is_enrolled(sid):
                status_label = f"{status_label} (non enrôlé)"
            self.tree.item(sid, values=(sid, last_name, first_name, status_label, hour, mode), tags=tag)
        present, absent, rate = self.store.counts()
        self.stat_lbls["present"].configure(text=str(present))
        self.stat_lbls["absent"].configure(text=str(absent))
        self.stat_lbls["rate"].configure(text=f"{rate:.0f} %")
        if self.store.save_error:
            self.footer.configure(text=self.store.save_error, fg="#C5221F")
        else:
            self.footer.configure(text=f"Sauvegarde automatique : {os.path.relpath(self.store.csv_path)}",
                                  fg=MUTED)

    # ------------------------------------------------------------------ actions RÉSERVÉES À L'ENSEIGNANT
    # Chaque méthode « t_* » est protégée par @teacher_only : elle refuse de s'exécuter (et inscrit
    # ACCES_REFUSE au journal) si le mode enseignant est verrouillé, quel que soit le chemin d'appel.
    def export_name(self) -> str:
        return os.path.basename(self.store.csv_path)

    @teacher_only
    def t_mark(self, sid: str, reason: str) -> bool:
        """Confirmation manuelle d'une présence (après appel oral)."""
        if not self.store.mark(sid, MODE_MANUAL, note=reason):
            return False
        self.store.log_attempt("MANUEL", sid, details=reason)
        self._banner(f"Présence confirmée manuellement — {self.roster.label(sid, self.show_names.get())}", "warn")
        self._refresh_table()
        return True

    @teacher_only
    def t_unmark(self, sid: str, reason: str) -> bool:
        """Retire une présence."""
        if not self.store.unmark(sid):
            return False
        self.store.log_attempt("ANNULATION", sid, details=f"annulée par l'enseignant : {reason}")
        self._refresh_table()
        return True

    @teacher_only
    def t_export_presence(self, path: str) -> bool:
        ok = self.store.export_copy(path)
        if ok:
            self.store.log_attempt("EXPORT", details=f"CSV de présence : {os.path.basename(path)}")
        return ok

    @teacher_only
    def t_export_journal(self, path: str, all_sessions: bool = False) -> bool:
        ok = self.store.export_journal(path, all_sessions)
        if ok:
            portee = "tout le fichier" if all_sessions else "séance en cours"
            self.store.log_attempt("EXPORT", details=f"journal ({portee}) : {os.path.basename(path)}")
        return ok

    @teacher_only
    def t_unlock_antifraud(self) -> bool:
        if self.worker is None:
            return False
        self.worker.send("unlock")
        self.store.log_attempt("DEBLOCAGE", details="levé par l'enseignant")
        self._auto_resolve("ANTIFRAUDE", "blocage levé par l'enseignant")
        return True

    @teacher_only
    def t_resolve_problem(self, problem_id: int, status: str, note: str = "") -> bool:
        """Clôture un problème (Traité ou Refusé). Réservé à l'enseignant."""
        problem = self.problems.get(problem_id)
        if problem is None or not self.problems.close(problem_id, status, note):
            return False
        self.store.log_attempt("PROBLEME_TRAITE" if status == DONE else "PROBLEME_REFUSE", problem.student_id,
                               details=f"#{problem_id} {note}".strip())
        self._update_alert_bar()
        self._update_teacher_btn()
        if problem.source == SOURCE_STUDENT:       # l'étudiant voit brièvement le résultat, puis le message normal revient
            self._set_help("Votre problème a été traité par l'enseignant." if status == DONE
                           else "Votre demande a été clôturée par l'enseignant.", "ok", hold_ms=8000)
        else:
            self._reset_help()
        return True

    @teacher_only
    def t_set_threshold(self) -> bool:
        self._apply_threshold()
        return True

    # ------------------------------------------------------------------ fermeture
    def _quit(self):
        if self.teacher_win is not None and self.teacher_win.winfo_exists():
            self.teacher_win.destroy()
        if self.worker is not None:
            self.worker.stop()
            self.worker.join(timeout=3)
        self.destroy()


def main():
    parser = argparse.ArgumentParser(description="Contrôle d'assiduité par reconnaissance faciale")
    parser.add_argument("--library", default=os.path.join(BASE, "embeddings_database.npz"),
                        help="base d'embeddings (npz)")
    parser.add_argument("--images", default=os.path.join(BASE, "data", "processed"),
                        help="images d'inscription (utilisées seulement si le npz est absent)")
    parser.add_argument("--roster", default=os.path.join(BASE, "etudiants.csv"), help="liste de classe")
    parser.add_argument("--out", default=os.path.join(BASE, "exports"), help="dossier des CSV générés")
    parser.add_argument("--camera", type=int, default=0, help="indice de la webcam")
    args = parser.parse_args()
    try:                                    # rendu net sous Windows (écrans haute résolution)
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    App(args).mainloop()


if __name__ == "__main__":
    main()