"""Script de test du module ML.

Usage :
  python test_model.py same  image1.jpg image2.jpg   # distance cosinus entre 2 visages
  python test_model.py live                          # score de vivacité (webcam)
  python test_model.py recognize dossier_inscription # reconnaissance complète (webcam)

Pour 'recognize' : dossier_inscription/ contient un sous-dossier par étudiant
(ex. dossier_inscription/ID_01/*.jpg). La bibliothèque est construite ici
uniquement pour le test (embedding moyen par étudiant).
"""
import glob
import os
import sys
import time

import cv2
import numpy as np
from PIL import Image

from detector import FaceDetector
from embedder import FaceEmbedder
from similarity import cosine_distance
from liveness import face_crop_gray, liveness_score
from pipeline import FaceRecognizer


def load_rgb(path):
    return np.asarray(Image.open(path).convert("RGB"))


def grab_frames(n=3, delay=0.3):
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        sys.exit("Webcam introuvable")
    for _ in range(10):  # laisser la caméra se stabiliser
        cap.read()
    print("Capture... clignez des yeux / bougez légèrement la tête")
    frames = []
    for _ in range(n):
        ok, frame = cap.read()
        if not ok:
            sys.exit("Échec de capture")
        frames.append(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        time.sleep(delay)
    cap.release()
    return frames


def test_same(path_a, path_b):
    det, emb = FaceDetector(), FaceEmbedder()
    face_a, _ = det.detect(load_rgb(path_a))
    face_b, _ = det.detect(load_rgb(path_b))
    if face_a is None or face_b is None:
        sys.exit("Aucun visage détecté dans une des images")
    d = cosine_distance(emb.embed(face_a), emb.embed(face_b))
    verdict = "même personne" if d < 0.5 else "personnes différentes"
    print(f"Distance cosinus : {d:.3f} -> {verdict} (seuil 0.5)")


def test_live():
    det = FaceDetector()
    frames = grab_frames()
    boxes = [det.detect(f)[1] for f in frames]
    if any(b is None for b in boxes):
        sys.exit("Visage non détecté sur les 3 images")
    crops = [face_crop_gray(f, boxes[1]) for f in frames]
    print(f"Score de vivacité : {liveness_score(crops):.2f} (seuil par défaut 4.0)")


def test_recognize(folder):
    rec = FaceRecognizer({})
    for student_dir in sorted(glob.glob(os.path.join(folder, "*"))):
        if not os.path.isdir(student_dir):
            continue
        embs = []
        for img in glob.glob(os.path.join(student_dir, "*")):
            face, _ = rec.detector.detect(load_rgb(img))
            if face is not None:
                embs.append(rec.embedder.embed(face))
        if embs:
            rec.library[os.path.basename(student_dir)] = np.mean(embs, axis=0)
    print(f"Bibliothèque : {len(rec.library)} étudiant(s)")
    print(rec.recognize(grab_frames()))


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["same"] and len(args) == 3:
        test_same(args[1], args[2])
    elif args[:1] == ["live"]:
        test_live()
    elif args[:1] == ["recognize"] and len(args) == 2:
        test_recognize(args[1])
    else:
        print(__doc__)
