"""Registre des problèmes signalés à l'enseignant (notifications).

Deux sources :
    - l'ÉTUDIANT, avec le bouton « J'ai un problème » (son nom, un motif, une précision facultative) ;
    - le SYSTÈME, qui signale seul les problèmes techniques (caméra, modèle, blocage anti-fraude,
      échecs répétés).

Règles :
    - une notification ne crée JAMAIS de présence : seul l'enseignant décide (appel oral, puis
      confirmation manuelle) ;
    - une seule demande ouverte par étudiant, et un délai avant de pouvoir en refaire une ;
    - une seule alerte système ouverte par type : si le problème se répète, on incrémente un
      compteur au lieu d'empiler des lignes ;
    - aucune image : du texte seulement (anonymisation, section 7.1 du cahier des charges).

Ce module ne dépend pas de Tkinter : il se teste seul.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

PENDING, DONE, REFUSED = "En attente", "Traité", "Refusé"
RESOLVED_AUTO = "Résolu (auto)"             # le système a constaté que le problème a disparu
SOURCE_STUDENT, SOURCE_SYSTEM = "Étudiant", "Système"
MAX_COMMENT = 120

KIND_LABELS = {"CAMERA": "Caméra", "MODELE": "Modèle de reconnaissance",
               "ANTIFRAUDE": "Blocage anti-fraude", "ECHECS": "Échecs répétés"}
STUDENT_REASONS = ["La caméra ne fonctionne pas",
                   "Je ne suis pas reconnu(e) après plusieurs essais",
                   "Le test anti-écran échoue",
                   "Je ne figure pas dans la liste",
                   "Autre problème"]


@dataclass
class Problem:
    id: int
    when: datetime
    source: str
    kind: str                       # code (système) ou motif choisi (étudiant)
    student_id: Optional[str]
    comment: str
    context: str                    # diagnostic joint automatiquement
    status: str = PENDING
    closed_at: Optional[datetime] = None
    note: str = ""
    count: int = 1                  # nombre de répétitions (alertes système)

    @property
    def is_open(self) -> bool:
        return self.status == PENDING

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)


class ProblemBoard:
    def __init__(self, cooldown: float = 30.0, max_open: int = 50, clock=time.monotonic):
        self.cooldown, self.max_open, self._clock = cooldown, max_open, clock
        self._problems: list = []
        self._last_report: dict = {}          # étudiant -> instant du dernier signalement
        self._next_id = 1
        self.version = 0                      # +1 à chaque changement (rafraîchissement de l'interface)

    # ---------------------------------------------------------------- signalements
    def report_student(self, student_id: str, reason: str, comment: str, context: str):
        """Signalement d'un étudiant. Retourne (Problem, "") ou (None, message d'explication)."""
        if len(self._open()) >= self.max_open:
            return None, "Trop de demandes en attente : prévenez l'enseignant à voix haute."
        if any(p.student_id == student_id and p.source == SOURCE_STUDENT for p in self._open()):
            return None, "Une demande est déjà en attente pour cet étudiant."
        now, last = self._clock(), self._last_report.get(student_id)
        if last is not None and now - last < self.cooldown:
            return None, f"Patientez {math.ceil(self.cooldown - (now - last))} s avant de signaler à nouveau."
        problem = self._new(SOURCE_STUDENT, reason, student_id, comment.strip()[:MAX_COMMENT], context)
        self._last_report[student_id] = now
        return problem, ""

    def report_system(self, kind: str, details: str):
        """Alerte du système. Retourne (Problem, True) si nouvelle, (Problem, False) si déjà ouverte."""
        for p in self._open():
            if p.source == SOURCE_SYSTEM and p.kind == kind:
                p.count += 1
                p.context = details
                self.version += 1
                return p, False
        return self._new(SOURCE_SYSTEM, kind, None, "", details), True

    # ---------------------------------------------------------------- traitement (enseignant)
    def close(self, problem_id: int, status: str, note: str = "") -> bool:
        problem = self.get(problem_id)
        if problem is None or not problem.is_open or status not in (DONE, REFUSED, RESOLVED_AUTO):
            return False
        problem.status, problem.note, problem.closed_at = status, note, datetime.now()
        self.version += 1
        return True

    # ---------------------------------------------------------------- lecture
    def get(self, problem_id: int) -> Optional[Problem]:
        return next((p for p in self._problems if p.id == problem_id), None)

    def items(self, include_closed: bool = True) -> list:
        """Du plus ancien au plus récent."""
        return [p for p in self._problems if include_closed or p.is_open]

    def open_system(self, kind: str) -> list:
        """Alertes du système encore ouvertes pour ce type de problème."""
        return [p for p in self._open() if p.source == SOURCE_SYSTEM and p.kind == kind]

    def pending_count(self) -> int:
        return len(self._open())

    # ---------------------------------------------------------------- interne
    def _open(self) -> list:
        return [p for p in self._problems if p.is_open]

    def _new(self, source, kind, student_id, comment, context) -> Problem:
        problem = Problem(self._next_id, datetime.now(), source, kind, student_id, comment, context)
        self._next_id += 1
        self._problems.append(problem)
        self.version += 1
        return problem
