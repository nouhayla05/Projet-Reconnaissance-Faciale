"""Registre des présences d'une séance + sauvegarde CSV automatique + journal des tentatives.

Conformité au cahier des charges :
  - CSV de présence : date, heure, identifiant, statut (+ mode et distance pour la traçabilité) ;
    réécrit à CHAQUE changement (sauvegarde automatique, SANS code : section 6.1) ;
  - aucune image n'est stockée, aucun nom n'est écrit (identifiants seuls = anonymisation) ;
  - une présence confirmée à la main est marquée « manuel » : on la distingue de celle du système ;
  - un journal (une ligne par événement) alimente la partie tests : FAR/FRR, temps de reconnaissance.

Nouveautés pour l'espace enseignant :
  - `events` : copie en mémoire des lignes du journal de la séance en cours ;
  - `version` : compteur qui augmente à chaque changement (présence, annulation, événement),
    ce qui permet à l'interface de se rafraîchir immédiatement et seulement quand c'est utile ;
  - `detail_rows()`, `journal_rows()`, `export_journal()`.
"""
from __future__ import annotations

import csv
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

STATUS_PRESENT, STATUS_ABSENT = "Présent", "Absent"
MODE_AUTO, MODE_MANUAL = "automatique", "manuel"
CSV_COLUMNS = ["date", "heure", "identifiant", "statut", "mode", "distance"]
JOURNAL_COLUMNS = ["horodatage", "seance", "issue", "identifiant", "distance",
                   "temps_reconnaissance_s", "temps_total_s", "details"]


def _safe(value) -> str:
    """Neutralise les cellules qui seraient interprétées comme des formules par Excel."""
    s = str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


def _unsafe(value: str) -> str:
    """Opération inverse de _safe, pour l'affichage d'une ligne relue depuis le fichier."""
    return value[1:] if value[:1] == "'" and value[1:2] in ("=", "+", "-", "@") else value


@dataclass
class Record:
    student_id: str
    when: datetime
    mode: str
    distance: Optional[float] = None
    note: str = ""


class AttendanceStore:
    def __init__(self, session_name: str, student_ids, out_dir: str, now: datetime = None):
        self.session_name = session_name.strip() or "Séance"
        self.student_ids = list(student_ids)
        self.started = now or datetime.now()
        self.records: dict = {}
        self.events: list = []                 # lignes du journal de CETTE séance (mémoire)
        self.version = 0                       # +1 à chaque changement visible
        self.save_error = ""
        os.makedirs(out_dir, exist_ok=True)
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", self.session_name).strip("-")[:40] or "seance"
        stamp = self.started.strftime("%Y-%m-%d_%H%M")
        self.csv_path = os.path.join(out_dir, f"presence_{stamp}_{slug}.csv")
        self.journal_path = os.path.join(out_dir, "journal_tentatives.csv")
        self._write_csv()                      # fichier créé dès le début : tout le monde « Absent »

    # --- présences ----------------------------------------------------------------------
    def is_present(self, sid: str) -> bool:
        return sid in self.records

    def mark(self, sid: str, mode: str, distance: float = None, note: str = "",
             when: datetime = None) -> bool:
        """Enregistre une présence. Retourne False si l'étudiant était déjà présent (doublon)."""
        if sid not in self.student_ids:
            raise KeyError(f"Étudiant inconnu : {sid}")
        if sid in self.records:
            return False
        self.records[sid] = Record(sid, when or datetime.now(), mode, distance, note)
        self.version += 1
        self._write_csv()
        return True

    def unmark(self, sid: str) -> bool:
        if self.records.pop(sid, None) is None:
            return False
        self.version += 1
        self._write_csv()
        return True

    def counts(self):
        """(présents, absents, taux de présence en %)."""
        total, present = len(self.student_ids), len(self.records)
        return present, total - present, (100.0 * present / total if total else 0.0)

    def manual_count(self) -> int:
        return sum(1 for r in self.records.values() if r.mode == MODE_MANUAL)

    def rows(self):
        """[(identifiant, statut, heure 'HH:MM:SS' ou '', mode)] dans l'ordre de la liste."""
        out = []
        for sid in self.student_ids:
            rec = self.records.get(sid)
            if rec:
                out.append((sid, STATUS_PRESENT, rec.when.strftime("%H:%M:%S"), rec.mode))
            else:
                out.append((sid, STATUS_ABSENT, "", ""))
        return out

    def detail_rows(self):
        """Vue détaillée pour l'enseignant :
        [(identifiant, statut, heure, mode, distance, motif/note, nombre d'événements)]."""
        per_student = Counter(r[3] for r in self.events if r[3])
        out = []
        for sid in self.student_ids:
            rec = self.records.get(sid)
            if rec:
                dist = "" if rec.distance is None else f"{rec.distance:.3f}"
                out.append((sid, STATUS_PRESENT, rec.when.strftime("%H:%M:%S"), rec.mode,
                            dist, rec.note, per_student.get(sid, 0)))
            else:
                out.append((sid, STATUS_ABSENT, "", "", "", "", per_student.get(sid, 0)))
        return out

    # --- fichiers -----------------------------------------------------------------------
    def _write_csv(self, path: str = None) -> bool:
        path = path or self.csv_path
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", newline="", encoding="utf-8-sig") as f:   # utf-8-sig : Excel FR
                w = csv.writer(f, delimiter=";")
                w.writerow(CSV_COLUMNS)
                for sid in self.student_ids:
                    rec = self.records.get(sid)
                    if rec:
                        dist = "" if rec.distance is None else f"{rec.distance:.3f}"
                        w.writerow([rec.when.strftime("%Y-%m-%d"), rec.when.strftime("%H:%M:%S"),
                                    _safe(sid), STATUS_PRESENT, rec.mode, dist])
                    else:
                        w.writerow([self.started.strftime("%Y-%m-%d"), "", _safe(sid),
                                    STATUS_ABSENT, "", ""])
            os.replace(tmp, path)
            self.save_error = ""
            return True
        except OSError as exc:
            self.save_error = (f"Sauvegarde impossible ({exc.strerror or exc}) : "
                               "fermez le fichier s'il est ouvert dans Excel.")
            return False

    def export_copy(self, dest: str) -> bool:
        """Exporte une copie du CSV de présence à l'emplacement choisi par l'enseignant."""
        return self._write_csv(dest)

    def log_attempt(self, issue: str, sid: str = None, distance: float = None,
                    recognition_s: float = None, total_s: float = None, details: str = ""):
        """Une ligne par événement : PRESENT, DOUBLON, NON RECONNU, REJETE, MANUEL, ANNULATION,
        DEBLOCAGE, EXPORT, ACCES_ENSEIGNANT, PIN_ECHEC, VERROUILLAGE, ACCES_REFUSE..."""
        fmt = lambda v, nd: "" if v is None else f"{v:.{nd}f}"
        row = [datetime.now().strftime("%Y-%m-%d %H:%M:%S"), self.session_name, issue, sid or "",
               fmt(distance, 3), fmt(recognition_s, 2), fmt(total_s, 1), details]
        self.events.append(row)                # visible tout de suite dans l'espace enseignant
        self.version += 1
        try:
            new_file = not os.path.isfile(self.journal_path) or os.path.getsize(self.journal_path) == 0
            with open(self.journal_path, "a", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                if new_file:
                    w.writerow(JOURNAL_COLUMNS)
                w.writerow([_safe(c) for c in row])
        except OSError as exc:
            self.save_error = f"Journal inaccessible ({exc.strerror or exc})."

    # --- lecture / export du journal (espace enseignant) ---------------------------------
    def journal_rows(self, all_sessions: bool = False) -> list:
        """Lignes du journal (listes de 8 champs, de la plus ancienne à la plus récente).
        all_sessions=False : séance en cours ; True : tout le fichier journal_tentatives.csv."""
        if not all_sessions:
            return [list(r) for r in self.events]
        rows = []
        try:
            with open(self.journal_path, newline="", encoding="utf-8-sig") as f:
                reader = csv.reader(f, delimiter=";")
                next(reader, None)                         # en-tête
                for row in reader:
                    if len(row) >= len(JOURNAL_COLUMNS):
                        rows.append([_unsafe(c) for c in row[:len(JOURNAL_COLUMNS)]])
        except OSError:
            pass
        return rows
    
    def ensure_student(self, sid: str):
        """Ajoute un étudiant au registre s'il n'y est pas (sans le marquer présent)."""
        if sid not in self.records and sid not in self.ids():
            self._order = sorted(set(self._order) | {sid})
            self._save()

    def remove_student(self, sid: str):
        """Retire un étudiant du registre (sans toucher aux autres)."""
        self._order = [s for s in self._order if s != sid]
        self.records.pop(sid, None)
        self._save()
        
    def export_journal(self, dest: str, all_sessions: bool = False) -> bool:
        """Écrit une copie du journal à l'emplacement choisi par l'enseignant."""
        tmp = dest + ".tmp"
        try:
            with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(JOURNAL_COLUMNS)
                for row in self.journal_rows(all_sessions):
                    w.writerow([_safe(c) for c in row])
            os.replace(tmp, dest)
            return True
        except OSError as exc:
            self.save_error = f"Export du journal impossible ({exc.strerror or exc})."
            return False
