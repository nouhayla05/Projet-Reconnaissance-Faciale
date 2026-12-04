"""Étape 1 : détection de visage avec MTCNN + recadrage."""
import numpy as np
import torch
from PIL import Image
from facenet_pytorch import MTCNN, fixed_image_standardization
from facenet_pytorch.models.utils.detect_face import extract_face


class FaceDetector:
    def __init__(self, device=None, image_size=160, margin=20):
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.image_size = image_size
        self.margin = margin
        self.mtcnn = MTCNN(keep_all=True, device=self.device)

    def detect(self, image_rgb: np.ndarray):
        """Détecte UN seul visage (le plus fiable) dans une image RGB (H, W, 3, uint8).

        Retourne (face_tensor, box) ou (None, None) si aucun visage.
        - face_tensor : tenseur (3, 160, 160), prêt pour FaceNet
        - box : [x1, y1, x2, y2]
        """
        boxes, probs = self.mtcnn.detect(image_rgb)
        if boxes is None or len(boxes) == 0:
            return None, None
        best = int(np.argmax(probs))
        box = boxes[best]
        face = extract_face(Image.fromarray(image_rgb), box,
                            self.image_size, self.margin)
        face = fixed_image_standardization(face)
        return face, box

    def detect_with_landmarks(self, image_rgb: np.ndarray):
        """Comme detect(), mais retourne aussi les 5 points du visage et le nombre de visages.

        Retourne (face_tensor, box, landmarks, n_faces) ; (None, None, None, 0) si aucun visage.
        landmarks : tableau (5, 2) = oeil gauche, oeil droit, nez, bouche gauche, bouche droite.
        """
        boxes, probs, landmarks = self.mtcnn.detect(image_rgb, landmarks=True)
        if boxes is None or len(boxes) == 0:
            return None, None, None, 0
        best = int(np.argmax(probs))
        box = boxes[best]
        face = extract_face(Image.fromarray(image_rgb), box,
                            self.image_size, self.margin)
        face = fixed_image_standardization(face)
        return face, box, landmarks[best], len(boxes)
