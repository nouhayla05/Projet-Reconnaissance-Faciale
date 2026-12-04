"""Étape 3 : distance cosinus et décision par seuil (recommandé : 0,5 – 0,6)."""
import numpy as np


def cosine_distance(a: np.ndarray, b: np.ndarray) -> float:
    """Distance cosinus = 1 - similarité cosinus (0 = identiques)."""
    return float(1.0 - np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def identify(embedding: np.ndarray, library: dict, threshold: float = 0.5):
    """Compare un embedding à la bibliothèque {id_etudiant: embedding_moyen}.

    Retourne (id_etudiant ou None, distance_minimale).
    """
    best_id, best_dist = None, float("inf")
    for student_id, ref in library.items():
        d = cosine_distance(embedding, ref)
        if d < best_dist:
            best_id, best_dist = student_id, d
    if best_dist < threshold:
        return best_id, best_dist
    return None, best_dist
