"""Étape 5 : intégration du flux de reconnaissance en temps réel.

Capture -> MTCNN -> FaceNet -> distance cosinus vs bibliothèque -> vivacité
Présent si (distance < seuil ET vivacité OK), sinon Non reconnu.
"""
import numpy as np

from detector import FaceDetector
from embedder import FaceEmbedder
from similarity import identify
from liveness import face_crop_gray, is_live


class FaceRecognizer:
    def __init__(self, library: dict, threshold: float = 0.5,
                 liveness_threshold: float = 4.0, device=None):
        """library : {id_etudiant: embedding_moyen (np.ndarray de taille 512)}."""
        self.library = library
        self.threshold = threshold
        self.liveness_threshold = liveness_threshold
        self.detector = FaceDetector(device)
        self.embedder = FaceEmbedder(device)

    def recognize(self, frames: list) -> dict:
        """frames : 3 images RGB (uint8) consécutives, un seul visage.

        Retourne un dict :
        {"status": "Présent" | "Non reconnu", "id": ..., "distance": ...,
         "live": bool, "liveness_score": float}
        """
        assert len(frames) == 3, "3 images consécutives sont requises"

        faces, boxes = zip(*[self.detector.detect(f) for f in frames])
        if any(f is None for f in faces):
            return {"status": "Non reconnu", "id": None, "distance": None,
                    "live": False, "liveness_score": None}

        # Vivacité : même boîte (image centrale) appliquée aux 3 images
        crops = [face_crop_gray(f, boxes[1]) for f in frames]
        live, score = is_live(crops, self.liveness_threshold)

        # Reconnaissance sur l'image centrale
        embedding = self.embedder.embed(faces[1])
        student_id, dist = identify(embedding, self.library, self.threshold)

        present = student_id is not None and live
        return {"status": "Présent" if present else "Non reconnu",
                "id": student_id if present else None,
                "distance": dist, "live": live, "liveness_score": score}
