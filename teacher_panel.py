"""Espace enseignant : accès par code PIN, verrouillage automatique, tableaux de suivi en direct.

Contenu :
    TeacherSession   état « enseignant déverrouillé » (60 s d'inactivité => reverrouillage)
    teacher_only     décorateur : la méthode refuse de s'exécuter si le mode enseignant est verrouillé
    PinDialog        saisie / création du code (utilise PinStore de Security.py)
    ActionDialog     confirmation d'une action sensible, avec motif
    TeacherWindow    fenêtre à 4 onglets : Présences | Problèmes | Journal des événements | Réglages

Principe de sécurité : les actions sensibles sont des méthodes de l'application protégées par
@teacher_only. Même si un bouton était accessible par erreur, la méthode vérifie elle-même
que l'enseignant est déverrouillé. Les dialogues sont enfants de la fenêtre enseignant : quand
elle est détruite (verrouillage), ils disparaissent avec elle.
"""
from __future__ import annotations

import functools
import time
import tkinter as tk
from tkinter import filedialog, ttk

from attendance_store import MODE_MANUAL, STATUS_PRESENT
from problems import DONE, REFUSED, RESOLVED_AUTO, SOURCE_SYSTEM
from Security import MIN_LENGTH

from theme import BG, BLUE, BORDER, CARD, FF, FF_B, GREEN, MUTED, NAVY, TEXT, VIOLET, GradientStrip

TIMEOUT_SECONDS = 60
SCOPE_SESSION, SCOPE_ALL = "Cette séance", "Tout le fichier journal"
ALL_ISSUES = "Tous"

MANUAL_REASONS = ["Échec de reconnaissance", "Problème de caméra",
                  "Étudiant sans enrôlement biométrique", "Autre"]
PROBLEM_DONE_REASONS = ["Problème résolu", "Aucune action nécessaire", "Autre"]
PROBLEM_REFUSE_REASONS = ["Demande injustifiée", "Doublon", "Fraude suspectée", "Autre"]
REMOVE_REASONS = ["Marquée par erreur", "Présence contestée à l'appel oral",
                  "Fraude suspectée", "Autre"]

# couleur des lignes du journal selon le type d'événement
ISSUE_TAGS = {"PRESENT": "ok", "MANUEL": "warn", "ANNULATION": "bad", "REJETE": "bad",
              "NON RECONNU": "bad", "PIN_ECHEC": "bad", "ACCES_REFUSE": "bad",
              "DOUBLON": "mute", "VERROUILLAGE": "mute", "VERROUILLAGE_AUTO": "mute",
              "DEBLOCAGE": "info", "EXPORT": "info", "ACCES_ENSEIGNANT": "info", "PIN_DEFINI": "info",
              "PROBLEME_SIGNALE": "warn", "PROBLEME_TRAITE": "ok", "PROBLEME_REFUSE": "mute"}


# =============================================================================== session
class TeacherSession:
    """État « enseignant déverrouillé ». L'horloge est monotone (insensible au changement d'heure)."""

    def __init__(self, pin_store, timeout: int = TIMEOUT_SECONDS, on_event=None):
        self.pin = pin_store
        self.timeout = timeout
        self.on_event = on_event or (lambda issue, details="": None)
        self._until = 0.0
        self._announced = False

    @property
    def unlocked(self) -> bool:
        return time.monotonic() < self._until

    def seconds_left(self) -> int:
        return max(0, int(self._until - time.monotonic() + 0.999)) if self.unlocked else 0

    def touch(self):
        """Toute action de l'enseignant repousse le verrouillage automatique."""
        if self.unlocked:
            self._until = time.monotonic() + self.timeout

    def _open(self):
        self._until = time.monotonic() + self.timeout
        self._announced = True

    def unlock(self, pin: str):
        ok, message = self.pin.verify(pin)
        if ok:
            self._open()
            self.on_event("ACCES_ENSEIGNANT")
        else:
            self.on_event("PIN_ECHEC", message)
        return ok, message

    def grant(self, issue: str = "ACCES_ENSEIGNANT"):
        """Accès accordé sans vérification (juste après la création du code)."""
        self._open()
        self.on_event(issue)

    def lock(self, reason: str = "manuel"):
        if self.unlocked:
            self.on_event("VERROUILLAGE", reason)
        self._until = 0.0
        self._announced = False

    def poll(self):
        """À appeler régulièrement : inscrit au journal un verrouillage par inactivité."""
        if self._announced and not self.unlocked:
            self._announced = False
            self.on_event("VERROUILLAGE_AUTO", "inactivité")


def teacher_only(method):
    """Décorateur pour les méthodes de l'application (qui doit avoir `teacher` et `_log_event`)."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        if not self.teacher.unlocked:
            self._log_event("ACCES_REFUSE", method.__name__)
            return None
        self.teacher.touch()
        return method(self, *args, **kwargs)
    return wrapper


# =============================================================================== dialogues
def _center(win: tk.Toplevel, master: tk.Misc):
    win.update_idletasks()
    x = master.winfo_rootx() + (master.winfo_width() - win.winfo_width()) // 2
    y = master.winfo_rooty() + (master.winfo_height() - win.winfo_height()) // 3
    win.geometry(f"+{max(0, x)}+{max(0, y)}")


class PinDialog(tk.Toplevel):
    """Saisie du code (verify = fonction (pin) -> (ok, message)) ou création (create=True).
    result : True (code correct) / le nouveau code (création) / None (annulé)."""

    def __init__(self, master, create: bool = False, verify=None, intro: str = ""):
        super().__init__(master, bg=CARD)
        self.create, self.verify, self.result = create, verify, None
        self.title("Code enseignant")
        self.resizable(False, False)
        self.transient(master)
        GradientStrip(self, height=3).pack(fill="x")
        head = "Définir le code enseignant" if create else "Code enseignant"
        tk.Label(self, text=head, bg=CARD, fg=NAVY, font=(FF_B, 14)).pack(anchor="w", padx=24, pady=(20, 4))
        text = intro or ("Choisissez un code personnel (au moins "
                         f"{MIN_LENGTH} caractères). Il ne sera jamais affiché ni enregistré en clair."
                         if create else "Saisissez le code pour accéder aux fonctions réservées à l'enseignant.")
        tk.Label(self, text=text, bg=CARD, fg=MUTED, font=(FF, 10), wraplength=360,
                 justify="left").pack(anchor="w", padx=24, pady=(0, 12))
        self.pin = ttk.Entry(self, show="•", width=30)
        self.pin.pack(padx=24, fill="x")
        self.confirm = None
        if create:
            tk.Label(self, text="Confirmez le code", bg=CARD, fg=TEXT, font=(FF, 10)).pack(anchor="w", padx=24, pady=(10, 0))
            self.confirm = ttk.Entry(self, show="•", width=30)
            self.confirm.pack(padx=24, fill="x")
        self.err = tk.Label(self, text="", bg=CARD, fg="#C5221F", font=(FF, 10), wraplength=360, justify="left")
        self.err.pack(anchor="w", padx=24, pady=(8, 0))
        row = tk.Frame(self, bg=CARD)
        row.pack(fill="x", padx=24, pady=(10, 20))
        ttk.Button(row, text="Annuler", command=self._cancel).pack(side="right", padx=(8, 0))
        ttk.Button(row, text="Valider", style="Primary.TButton", command=self._ok).pack(side="right")
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        _center(self, master)
        self.grab_set()
        self.pin.focus_set()

    def _ok(self):
        pin = self.pin.get()
        if self.create:
            if len(pin) < MIN_LENGTH:
                self.err.configure(text=f"Le code doit contenir au moins {MIN_LENGTH} caractères.")
            elif pin != self.confirm.get():
                self.err.configure(text="Les deux saisies sont différentes.")
            else:
                self.result = pin
                self.destroy()
            return
        ok, message = self.verify(pin)
        if ok:
            self.result = True
            self.destroy()
        else:
            self.err.configure(text=message)
            self.pin.delete(0, "end")

    def _cancel(self):
        self.result = None
        self.destroy()


class ActionDialog(tk.Toplevel):
    """Confirmation d'une action sensible, avec choix d'un motif (si `reasons` est fourni)."""

    def __init__(self, master, title: str, message: str, reasons=None,
                 confirm_text: str = "Confirmer", danger: bool = False):
        super().__init__(master, bg=CARD)
        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        self.confirmed, self.reason, self.cb = False, "", None
        GradientStrip(self, height=3).pack(fill="x")
        tk.Label(self, text=title, bg=CARD, fg=NAVY, font=(FF_B, 14)).pack(anchor="w", padx=24, pady=(20, 4))
        tk.Label(self, text=message, bg=CARD, fg=TEXT, font=(FF, 10), wraplength=420,
                 justify="left").pack(anchor="w", padx=24, pady=(0, 12))
        if reasons:
            tk.Label(self, text="Motif", bg=CARD, fg=TEXT, font=(FF, 10)).pack(anchor="w", padx=24)
            self.cb = ttk.Combobox(self, values=list(reasons), state="readonly", width=44)
            self.cb.current(0)
            self.cb.pack(padx=24, pady=(2, 12), fill="x")
        row = tk.Frame(self, bg=CARD)
        row.pack(fill="x", padx=24, pady=(4, 20))
        ttk.Button(row, text="Annuler", command=self.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(row, text=confirm_text, style="Danger.TButton" if danger else "Primary.TButton",
                   command=self._ok).pack(side="right")
        _center(self, master)
        self.grab_set()

    def _ok(self):
        self.reason = self.cb.get() if self.cb is not None else ""
        self.confirmed = True
        self.destroy()


# =============================================================================== fenêtre
class TeacherWindow(tk.Toplevel):
    PRES_COLS = (("id", "Identifiant", 180), ("nom", "Nom", 180), ("prenom", "Prénom", 180),
                 ("statut", "Statut", 180), ("heure", "Heure", 180), ("mode", "Mode", 180),
                 ("distance", "Distance", 180), ("motif", "Motif / note", 150), ("evts", "Évén.", 210))
    PROB_COLS = (("heure", "Heure", 200), ("statut", "Statut", 200), ("source", "Source", 200),
                 ("etudiant", "Étudiant", 200), ("type", "Type", 200),
                 ("contexte", "Contexte (joint automatiquement)", 300), ("comment", "Précision", 150))
    JOUR_COLS = (("heure", "Horodatage", 180), ("seance", "Séance", 180), ("issue", "Événement", 250),
                 ("id", "Identifiant", 180), ("nom", "Nom", 180), ("distance", "Distance", 180),
                 ("reco", "Reco (s)", 180), ("total", "Total (s)", 180), ("details", "Détails", 200))

    def __init__(self, app):
        super().__init__(app, bg=BG)
        self.app = app
        self.title("Espace enseignant")
        self.geometry("1923x1000")
        self.maxsize(1900, 1060)
        self.protocol("WM_DELETE_WINDOW", app.close_teacher_space)
        self._job, self._key, self._busy = None, None, False
        self.pres_search, self.search = tk.StringVar(), tk.StringVar()
        self.issue, self.scope = tk.StringVar(value=ALL_ISSUES), tk.StringVar(value=SCOPE_SESSION)
        self.show_closed = tk.BooleanVar(value=False)
        self._last_pending = 0
        self._build()
        for ev in ("<Key>", "<Button>", "<Motion>"):          # toute activité repousse le verrouillage
            self.bind(ev, self._touch, add="+")
        for var in (self.pres_search, self.search, self.issue, self.scope, self.show_closed):
            var.trace_add("write", lambda *a: self._refresh(force=True))
        self._refresh(force=True)
        self._loop()

    # ---------------------------------------------------------------- construction
    def _touch(self, _event=None):
        self.app.teacher.touch()

    def _build(self):
        header = tk.Frame(self, bg=CARD)
        header.pack(fill="x")
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")
        tk.Label(header, text="Espace enseignant", fg=TEXT, bg=CARD,
                 font=(FF_B, 16)).pack(side="left", padx=22, pady=14)
        ttk.Button(header, text="🔒 Verrouiller maintenant", style="Problem.TButton",
                   command=self.app.close_teacher_space).pack(side="right", padx=18, pady=10)
        self.countdown = tk.Label(header, text="", fg=MUTED, bg=CARD, font=(FF, 10))
        self.countdown.pack(side="right")

        self.status = tk.Label(self, text="", bg=BG, fg=MUTED, font=(FF, 10), anchor="w")
        self.status.pack(side="bottom", fill="x", padx=16, pady=(0, 8))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=12, pady=10)
        self.nb = nb
        self._build_presences(self._tab(nb, "  Présences  "))
        self.tab_problems = self._tab(nb, "  Problèmes  ")
        self._build_problems(self.tab_problems)
        self._build_journal(self._tab(nb, "  Journal des événements  "))
        self.tab_settings = self._tab(nb, "  Réglages  ")
        self._build_settings(self.tab_settings)

    @staticmethod
    def _tab(nb, title):
        frame = tk.Frame(nb, bg=BG)
        nb.add(frame, text=title)
        return frame

    def _make_tree(self, parent, cols, selectmode="browse"):
        frame = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings", selectmode=selectmode)
        for key, text, width in cols:
            tree.heading(key, text=text)
            tree.column(key, width=width, anchor="w", stretch=key in ("details", "motif"))
        for tag, (fg, bg) in {"ok": ("#2F6F53", "#EAF6F0"), "warn": ("#7A5A18", "#FBF3E2"),
                              "bad": ("#A33F48", "#FBE9EA"), "info": ("#4655B5", "#E8ECFC"),
                              "mute": ("#6F7490", "#F6F7FB")}.items():
            tree.tag_configure(tag, foreground=fg, background=bg)
        sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return frame, tree

    def _build_presences(self, tab):
        top = tk.Frame(tab, bg=BG)
        top.pack(fill="x", pady=(10, 6))
        self.counters = tk.Label(top, text="", bg=BG, fg=BLUE, font=(FF_B, 12))
        self.counters.pack(side="left")
        ttk.Entry(top, textvariable=self.pres_search, width=26).pack(side="right")
        tk.Label(top, text="Rechercher :", bg=BG, fg=MUTED, font=(FF, 10)).pack(side="right", padx=6)
        frame, self.pres = self._make_tree(tab, self.PRES_COLS)
        frame.pack(fill="both", expand=True)
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill="x", pady=10)
        ttk.Button(bar, text="✔  Marquer présent (manuel)", style="Success.TButton",
                   command=self._do_mark).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="✖  Retirer la présence", style="Danger.TButton",
                   command=self._do_unmark).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="📋 Exporter le CSV de présence…", style="Primary.TButton", command=self._do_export_presence).pack(side="left")

    def _build_problems(self, tab):
        top = tk.Frame(tab, bg=BG)
        top.pack(fill="x", pady=(10, 6))
        self.prob_counters = tk.Label(top, text="", bg=BG, fg=BLUE, font=(FF_B, 12))
        self.prob_counters.pack(side="left")
        tk.Checkbutton(top, text="Afficher les problèmes clos", variable=self.show_closed, bg=BG, fg=TEXT,
                       activebackground=BG, selectcolor=CARD, font=(FF, 10)).pack(side="right")
        frame, self.prob = self._make_tree(tab, self.PROB_COLS)
        frame.pack(fill="both", expand=True)
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill="x", pady=10)
        ttk.Button(bar, text="✔  Marquer présent et clore", style="Success.TButton",
                   command=self._do_problem_present).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="🛠 Marquer comme traité", style="Primary.TButton",
                   command=self._do_problem_done).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="❌ Refuser", style="Danger.TButton",
                   command=self._do_problem_refuse).pack(side="left", padx=(0, 8))
        # ▼ couleur modifiée : « Lever le blocage » passe en style Problem (alerte)
        ttk.Button(bar, text="🚫 Lever le blocage…", style="Problem.TButton",
                   command=self._do_unlock).pack(side="left", padx=(0, 8))
        # ▼ couleur modifiée : « Régler le seuil » passe en style Accent (réglages)
        ttk.Button(bar, text="🔧 Régler le seuil…", style="Accent.TButton",
                   command=lambda: self.nb.select(self.tab_settings)).pack(side="left")

    def _build_journal(self, tab):
        top = tk.Frame(tab, bg=BG)
        top.pack(fill="x", pady=(10, 6))
        tk.Label(top, text="Événement :", bg=BG, fg=MUTED, font=(FF, 10)).pack(side="left")
        self.issue_cb = ttk.Combobox(top, textvariable=self.issue, values=[ALL_ISSUES], state="readonly", width=18)
        self.issue_cb.pack(side="left", padx=(4, 12))
        tk.Label(top, text="Rechercher :", bg=BG, fg=MUTED, font=(FF, 10)).pack(side="left")
        ttk.Entry(top, textvariable=self.search, width=22).pack(side="left", padx=(4, 12))
        tk.Label(top, text="Portée :", bg=BG, fg=MUTED, font=(FF, 10)).pack(side="left")
        ttk.Combobox(top, textvariable=self.scope, values=[SCOPE_SESSION, SCOPE_ALL], state="readonly",
                     width=22).pack(side="left", padx=4)
        self.journal_count = tk.Label(top, text="", bg=BG, fg=MUTED, font=(FF, 10))
        self.journal_count.pack(side="right")
        frame, self.jour = self._make_tree(tab, self.JOUR_COLS)
        frame.pack(fill="both", expand=True)
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill="x", pady=10)
        ttk.Button(bar, text="📜 Exporter le journal…", style="Primary.TButton", command=self._do_export_journal).pack(side="left")
        tk.Label(bar, text="Les événements les plus récents sont en haut. Mise à jour automatique.",
                 bg=BG, fg=MUTED, font=(FF, 9)).pack(side="left", padx=12)

    def _build_settings(self, tab):
        card = tk.Frame(tab, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill="x", pady=12)
        card.columnconfigure(0, weight=1)
        tk.Label(card, text="Seuil de décision (distance cosinus)", bg=CARD, fg=TEXT,
                 font=(FF, 10)).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 0))
        self.thr_lbl = tk.Label(card, text=f"{self.app.threshold.get():.2f}", bg=CARD, fg=NAVY,
                                font=(FF_B, 10))
        self.thr_lbl.grid(row=0, column=1, sticky="e", padx=14, pady=(12, 0))
        ttk.Scale(card, from_=0.30, to=0.80, variable=self.app.threshold,
                  command=self._on_threshold).grid(row=1, column=0, columnspan=2, sticky="ew", padx=14, pady=(2, 4))
        tk.Label(card, text="Plus bas = plus strict (moins de fausses acceptations, plus de faux rejets).",
                 bg=CARD, fg=MUTED, font=(FF, 9)).grid(row=2, column=0, columnspan=2, sticky="w", padx=14)
        chk = ttk.Checkbutton(card, text="Afficher les noms et prénoms dans le tableau principal "
                                         "(sinon identifiants seuls)",
                              variable=self.app.show_names, command=self.app._refresh_table)
        chk.grid(row=3, column=0, columnspan=2, sticky="w", padx=14, pady=(10, 0))
        ttk.Checkbutton(card, text="Alerte sonore quand un problème est signalé",
                        variable=self.app.sound_on).grid(row=4, column=0, columnspan=2, sticky="w",
                                                         padx=14, pady=(4, 12))
        if not self.app.roster.loaded:
            chk.configure(state="disabled")

        lock = tk.Frame(tab, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        lock.pack(fill="x")
        self.lock_lbl = tk.Label(lock, text="", bg=CARD, fg=TEXT, font=(FF, 10))
        self.lock_lbl.pack(side="left", padx=14, pady=12)
        self.btn_unlock = ttk.Button(lock, text="🚫 Lever le blocage anti-fraude", style="Accent.TButton", command=self._do_unlock,
                                     state="disabled")
        self.btn_unlock.pack(side="right", padx=14, pady=10)

    # ---------------------------------------------------------------- rafraîchissement
    def _loop(self):
        if not self.winfo_exists():
            return
        self._refresh()
        pending = self.app.problems.pending_count()
        self.nb.tab(self.tab_problems, text=f"  Problèmes ({pending})  " if pending else "  Problèmes  ")
        if pending > self._last_pending:
            self._msg(f"Nouveau problème signalé : {pending} en attente (onglet « Problèmes »).", True)
        self._last_pending = pending
        self.countdown.configure(text=f"Verrouillage automatique dans {self.app.teacher.seconds_left()} s")
        left = self.app.lockout_left
        self.lock_lbl.configure(text=f"Poste bloqué par l'anti-fraude : {left} s restantes" if left > 0
                                else "Aucun blocage anti-fraude en cours.")
        self.btn_unlock.configure(state="normal" if left > 0 else "disabled")
        self._job = self.after(300, self._loop)

    def destroy(self):
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        super().destroy()

    def _refresh(self, force: bool = False):
        store = self.app.store
        if store is None or self._busy:
            return
        key = (store.version, self.app.problems.version, self.show_closed.get(),
               self.pres_search.get(), self.search.get(), self.issue.get(), self.scope.get())
        if key == self._key and not force:
            return
        self._busy = True
        try:
            self._fill_presences()
            self._fill_problems()
            self._fill_journal()
            self._key = (store.version, self.app.problems.version, self.show_closed.get(),
                         self.pres_search.get(), self.search.get(), self.issue.get(), self.scope.get())
        finally:
            self._busy = False

    def _fill_presences(self):
        store, roster = self.app.store, self.app.roster
        needle = self.pres_search.get().strip().lower()
        keep = self._selected_sid()
        self.pres.delete(*self.pres.get_children())
        for sid, status, hour, mode, dist, note, nevt in store.detail_rows():
            first, last = roster.first_names.get(sid, ""), roster.last_names.get(sid, "")
            if needle and needle not in f"{sid} {first} {last}".lower():
                continue
            rec = store.records.get(sid)
            tag = () if rec is None else (("warn",) if rec.mode == MODE_MANUAL else ("ok",))
            label = "Présent(e)" if status == STATUS_PRESENT else "Absent(e)"
            if not roster.is_enrolled(sid):
                label += " (non enrôlé)"
            self.pres.insert("", "end", iid=sid, tags=tag,
                             values=(sid, last, first, label, hour, mode, dist, note, nevt))
        if keep and self.pres.exists(keep):
            self.pres.selection_set(keep)
        present, absent, rate = store.counts()
        self.counters.configure(text=f"{present} présent(e)s · {absent} absent(e)s · {rate:.0f} %"
                                     f" · dont {store.manual_count()} manuel(s)")

    def _fill_problems(self):
        board, roster = self.app.problems, self.app.roster
        keep = self._selected_problem_id()
        self.prob.delete(*self.prob.get_children())
        for pb in reversed(board.items(include_closed=self.show_closed.get())):      # plus récent en haut
            who = "—" if pb.student_id is None else f"{pb.student_id} {roster.names.get(pb.student_id, '')}".strip()
            if pb.is_open:
                tag = ("bad",) if pb.source == SOURCE_SYSTEM else ("warn",)
            else:
                tag = ("ok",) if pb.status in (DONE, RESOLVED_AUTO) else ("mute",)
            context = pb.context + (f"  (×{pb.count})" if pb.count > 1 else "")
            self.prob.insert("", "end", iid=str(pb.id), tags=tag,
                             values=(pb.when.strftime("%H:%M:%S"), pb.status, pb.source, who, pb.label,
                                     context, pb.comment))
        if keep is not None and self.prob.exists(str(keep)):
            self.prob.selection_set(str(keep))
        pending = board.pending_count()
        self.prob_counters.configure(text=f"{pending} en attente · {len(board.items()) - pending} clos")

    def _fill_journal(self):
        store, roster = self.app.store, self.app.roster
        rows = store.journal_rows(self.scope.get() == SCOPE_ALL)
        issues = [ALL_ISSUES] + sorted({r[2] for r in rows})
        self.issue_cb.configure(values=issues)
        if self.issue.get() not in issues:
            self.issue.set(ALL_ISSUES)
        wanted, needle = self.issue.get(), self.search.get().strip().lower()
        self.jour.delete(*self.jour.get_children())
        shown = 0
        for r in reversed(rows):                                  # plus récent en haut
            name = roster.names.get(r[3], "")
            if wanted != ALL_ISSUES and r[2] != wanted:
                continue
            if needle and needle not in f"{' '.join(r)} {name}".lower():
                continue
            tag = (ISSUE_TAGS[r[2]],) if r[2] in ISSUE_TAGS else ()
            self.jour.insert("", "end", tags=tag,
                             values=(r[0], r[1], r[2], r[3], name, r[4], r[5], r[6], r[7]))
            shown += 1
            if shown >= 1000:
                break
        self.journal_count.configure(text=f"{shown} ligne(s) affichée(s) sur {len(rows)}")

    # ---------------------------------------------------------------- actions
    def _msg(self, text: str, error: bool = False):
        self.status.configure(text=text, fg="#C5221F" if error else "#1E8E3E")

    def _selected_sid(self):
        sel = self.pres.selection()
        return sel[0] if sel else None

    def _label(self, sid: str) -> str:
        return self.app.roster.label(sid, True)

    def _denied(self, result) -> bool:
        """Une méthode protégée renvoie None si le mode enseignant s'est verrouillé entre-temps."""
        if result is None:
            self.app.close_teacher_space()
            return True
        return False

    def _do_mark(self):
        sid = self._selected_sid()
        if not sid:
            self._msg("Sélectionnez d'abord un étudiant dans le tableau.", True)
        elif self.app.store.is_present(sid):
            self._msg(f"{self._label(sid)} est déjà présent(e).", True)
        else:
            dlg = ActionDialog(self, "Marquer présent (manuel)",
                               f"{self._label(sid)}\n\nConfirmez seulement après avoir vérifié la présence "
                               "(appel oral). La ligne sera marquée « manuel » dans le CSV et le journal.",
                               MANUAL_REASONS, "Confirmer la présence")
            self.wait_window(dlg)
            if dlg.confirmed and self.winfo_exists():
                result = self.app.t_mark(sid, dlg.reason)
                if not self._denied(result):
                    self._msg(f"Présence confirmée (manuel) : {self._label(sid)}")

    def _do_unmark(self):
        sid = self._selected_sid()
        if not sid:
            self._msg("Sélectionnez d'abord un étudiant dans le tableau.", True)
        elif not self.app.store.is_present(sid):
            self._msg(f"{self._label(sid)} n'est pas marqué(e) présent(e).", True)
        else:
            dlg = ActionDialog(self, "Retirer la présence",
                               f"{self._label(sid)} repassera en « Absent(e) ». L'action est inscrite au journal.",
                               REMOVE_REASONS, "Retirer la présence", danger=True)
            self.wait_window(dlg)
            if dlg.confirmed and self.winfo_exists():
                result = self.app.t_unmark(sid, dlg.reason)
                if not self._denied(result):
                    self._msg(f"Présence retirée : {self._label(sid)}")

    def _selected_problem_id(self):
        sel = self.prob.selection()
        return int(sel[0]) if sel else None

    def _open_problem(self):
        """Le problème sélectionné s'il est ouvert, sinon None (avec un message)."""
        pid = self._selected_problem_id()
        problem = None if pid is None else self.app.problems.get(pid)
        if problem is None:
            self._msg("Sélectionnez d'abord un problème dans le tableau.", True)
        elif not problem.is_open:
            self._msg("Ce problème est déjà clos.", True)
            return None
        return problem

    def _do_problem_present(self):
        pb = self._open_problem()
        if pb is None:
            return
        if pb.student_id is None:
            self._msg("Ce problème n'est lié à aucun étudiant : utilisez « Marquer comme traité ».", True)
            return
        dlg = ActionDialog(self, "Marquer présent et clore",
                           f"{self._label(pb.student_id)}\nProblème : {pb.label}\n\nConfirmez seulement après "
                           "avoir vérifié la présence (appel oral). La présence sera marquée « manuel ».",
                           MANUAL_REASONS, "Confirmer la présence")
        self.wait_window(dlg)
        if not (dlg.confirmed and self.winfo_exists()):
            return
        if not self.app.store.is_present(pb.student_id):
            if self._denied(self.app.t_mark(pb.student_id, dlg.reason)):
                return
        if not self._denied(self.app.t_resolve_problem(pb.id, DONE, "présence confirmée manuellement")):
            self._msg(f"Présence confirmée et problème clos : {self._label(pb.student_id)}")

    def _do_problem_done(self):
        pb = self._open_problem()
        if pb is None:
            return
        dlg = ActionDialog(self, "Marquer comme traité",
                           f"Problème : {pb.label}\n{pb.context}", PROBLEM_DONE_REASONS, "Marquer comme traité")
        self.wait_window(dlg)
        if dlg.confirmed and self.winfo_exists():
            if not self._denied(self.app.t_resolve_problem(pb.id, DONE, dlg.reason)):
                self._msg("Problème marqué comme traité.")

    def _do_problem_refuse(self):
        pb = self._open_problem()
        if pb is None:
            return
        dlg = ActionDialog(self, "Refuser la demande",
                           f"Problème : {pb.label}\nLa demande sera close sans action. Elle reste dans le journal.",
                           PROBLEM_REFUSE_REASONS, "Refuser", danger=True)
        self.wait_window(dlg)
        if dlg.confirmed and self.winfo_exists():
            if not self._denied(self.app.t_resolve_problem(pb.id, REFUSED, dlg.reason)):
                self._msg("Demande refusée.")

    def _do_unlock(self):
        dlg = ActionDialog(self, "Lever le blocage anti-fraude",
                           "Le poste est bloqué après des échecs répétés du test de reflet. "
                           "Levez le blocage seulement si vous avez vérifié la situation. "
                           "L'action est inscrite au journal.", None, "Lever le blocage")
        self.wait_window(dlg)
        if dlg.confirmed and self.winfo_exists():
            result = self.app.t_unlock_antifraud()
            if not self._denied(result):
                self._msg("Blocage levé." if result else "Aucun blocage à lever.", not result)

    def _do_export_presence(self):
        self._touch()
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile=self.app.export_name(), title="Exporter la présence")
        if path and self.winfo_exists():
            result = self.app.t_export_presence(path)
            if not self._denied(result):
                self._msg("CSV de présence exporté." if result else self.app.store.save_error, not result)

    def _do_export_journal(self):
        self._touch()
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile="journal_export.csv", title="Exporter le journal")
        if path and self.winfo_exists():
            result = self.app.t_export_journal(path, self.scope.get() == SCOPE_ALL)
            if not self._denied(result):
                self._msg("Journal exporté." if result else self.app.store.save_error, not result)

    def _on_threshold(self, _value=None):
        self.thr_lbl.configure(text=f"{self.app.threshold.get():.2f}")
        self.app.t_set_threshold()