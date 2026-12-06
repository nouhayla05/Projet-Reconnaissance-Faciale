"""Liste de classe : correspondance identifiant -> nom (fichier LOCAL, jamais sur GitHub).

Format attendu de `etudiants.csv` (séparateur « ; » ou « , », avec une ligne d'en-tête) :

    identifiant;prenom;nom
    ID001;Prénom;Nom

Si le fichier n'existe pas, l'interface fonctionne avec les identifiants seuls (anonyme).
Les noms ne servent qu'à l'AFFICHAGE : ils ne sont jamais écrits dans le CSV de présence.
"""
from __future__ import annotations

import csv
import os

_ID_KEYS = ("identifiant", "id")
_NAME_KEYS = ("nom", "name", "nom_complet")
_FIRST_KEYS = ("prenom", "prénom", "pr�nom", "prnom", "firstname")


class Roster:
    def __init__(self, csv_path: str, enrolled_ids):
        self.enrolled = set(enrolled_ids)       # étudiants présents dans la bibliothèque d'embeddings
        self.names: dict = {}
        self.first_names: dict = {}
        self.last_names: dict = {}
        self.loaded = False
        self.warning = ""
        if os.path.isfile(csv_path):
            try:
                self._load(csv_path)
                self.loaded = True
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                self.warning = f"Liste de classe illisible ({exc}) : identifiants seuls."

    def _load(self, path: str):
        text = None
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                with open(path, newline="", encoding=encoding) as f:
                    text = f.read()
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise UnicodeDecodeError("csv", b"", 0, 1, "encodage non pris en charge")
        first_line = text.splitlines()[0] if text.strip() else ""
        delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","
        reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
        if not reader.fieldnames:
            raise ValueError("fichier vide")
        cols = {c.strip().lower(): c for c in reader.fieldnames if c}
        id_col = next((cols[k] for k in _ID_KEYS if k in cols), None)
        name_col = next((cols[k] for k in _NAME_KEYS if k in cols), None)
        first_col = next((cols[k] for k in _FIRST_KEYS if k in cols), None)
        if first_col is None:
            first_col = next((column for key, column in cols.items()
                              if "pr" in key and ("nom" in key or "�" in key or "prn" in key)), None)
        if id_col is None or name_col is None:
            raise ValueError("colonnes « identifiant » et « nom » attendues")
        for row in reader:
            sid = (row.get(id_col) or "").strip()
            if not sid:
                continue
            name = (row.get(name_col) or "").strip()
            first = (row.get(first_col) or "").strip() if first_col else ""
            if not first and " " in name:
                first, name = name.split(" ", 1)
            self.first_names[sid] = first
            self.last_names[sid] = name
            self.names[sid] = f"{first} {name}".strip()

    def ids(self) -> list:
        """Tous les étudiants de la séance : inscrits (biométrie) + éventuels ajouts de la liste."""
        return sorted(self.enrolled | set(self.names))

    def is_enrolled(self, sid: str) -> bool:
        return sid in self.enrolled

    def label(self, sid: str, show_names: bool = True) -> str:
        name = self.names.get(sid, "") if show_names else ""
        return f"{sid} — {name}" if name else sid
