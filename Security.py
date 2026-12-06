"""Authentification de l'enseignant : code PIN stocké HACHÉ, avec nombre d'essais limité.

Pourquoi un code PIN ?
    Le mode enseignant donne des pouvoirs (confirmation manuelle, annulation, déblocage, export,
    clôture). Sans authentification, un étudiant pourrait s'en servir quand le professeur s'absente.

Comment c'est protégé :
    - le PIN n'est JAMAIS écrit en clair : on enregistre seulement une empreinte PBKDF2-SHA256
      (200 000 itérations) avec un sel aléatoire ; deviner le PIN depuis le fichier est très lent ;
    - après 5 erreurs, l'accès est bloqué 5 minutes ; ce blocage est SAUVEGARDÉ dans le fichier,
      donc fermer puis rouvrir le programme ne remet pas le compteur à zéro.

Limite à connaître (à écrire dans le rapport) : quelqu'un qui peut supprimer ou modifier les fichiers
du dossier (ou fermer le programme depuis le système) contourne ces protections. Elles visent l'abus
en classe, pas un attaquant qui contrôle tout l'ordinateur. Utilisez un compte Windows limité pour les
étudiants et gardez le fichier du PIN dans un dossier que seul l'enseignant peut modifier.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time

MIN_LENGTH = 4
MAX_ATTEMPTS = 5
LOCK_SECONDS = 300
ITERATIONS = 200_000


def _derive(pin: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations)


class PinStore:
    def __init__(self, path: str):
        self.path = path
        self._data = self._load()

    # --- fichier -------------------------------------------------------------------------
    def _load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._data, f)
        os.replace(tmp, self.path)

    # --- état ----------------------------------------------------------------------------
    def is_set(self) -> bool:
        return bool(self._data.get("hash")) and bool(self._data.get("salt"))

    def locked_for(self) -> int:
        """Secondes restantes de blocage (0 si l'accès est possible)."""
        return max(0, int(self._data.get("locked_until", 0) - time.time() + 0.999))

    # --- actions -------------------------------------------------------------------------
    def set_pin(self, pin: str):
        if len(pin) < MIN_LENGTH:
            raise ValueError(f"Le code doit contenir au moins {MIN_LENGTH} caractères.")
        salt = os.urandom(16)
        self._data = {"salt": salt.hex(), "iter": ITERATIONS, "hash": _derive(pin, salt, ITERATIONS).hex(),
                      "failed": 0, "locked_until": 0}
        self._save()

    def verify(self, pin: str):
        """Retourne (ok, message). Compte les erreurs et bloque après MAX_ATTEMPTS."""
        if not self.is_set():
            return False, "Aucun code enseignant défini."
        left = self.locked_for()
        if left > 0:
            return False, f"Trop d'essais incorrects. Réessayez dans {left // 60 + 1} min."
        expected = bytes.fromhex(self._data["hash"])
        got = _derive(pin, bytes.fromhex(self._data["salt"]), int(self._data.get("iter", ITERATIONS)))
        if hmac.compare_digest(expected, got):
            if self._data.get("failed"):
                self._data["failed"] = 0
                self._save()
            return True, ""
        failed = int(self._data.get("failed", 0)) + 1
        if failed >= MAX_ATTEMPTS:
            self._data["failed"], self._data["locked_until"] = 0, time.time() + LOCK_SECONDS
            self._save()
            return False, f"Code incorrect. Accès bloqué {LOCK_SECONDS // 60} minutes."
        self._data["failed"] = failed
        self._save()
        return False, f"Code incorrect ({MAX_ATTEMPTS - failed} essai(s) restant(s))."
