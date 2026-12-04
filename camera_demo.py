"""Démonstration caméra : affiche PRESENT + identifiant quand la personne est reconnue.

Usage :
  python camera_demo.py data\\processed

Le dossier contient un sous-dossier par étudiant (ID001, ID002, ...).
La bibliothèque (embedding moyen par étudiant) est construite au lancement,
uniquement pour ce test. Touche 'q' pour quitter.
"""
import glob
import os
import sys
import time
from collections import deque

import cv2
import numpy as np
from PIL import Image

from pipeline import FaceRecognizer

THRESHOLD = 0.5            # seuil distance cosinus (0.5 - 0.6)
LIVENESS_THRESHOLD = 4.0   # seuil de vivacité (à calibrer)
INTERVAL = 0.3             # secondes entre les 3 images analysées

FOLDER = sys.argv[1] if len(sys.argv) > 1 else os.path.join("data", "processed")


def load_rgb(path):
    return np.asarray(Image.open(path).convert("RGB"))


def build_library(rec, folder):
    for student_dir in sorted(glob.glob(os.path.join(folder, "*"))):
        if not os.path.isdir(student_dir):
            continue
        embs = []
        for path in glob.glob(os.path.join(student_dir, "*")):
            if not path.lower().endswith((".jpg", ".jpeg", ".png")):
                continue
            face, _ = rec.detector.detect(load_rgb(path))
            if face is not None:
                embs.append(rec.embedder.embed(face))
        name = os.path.basename(student_dir)
        print(f"{name} : {len(embs)} image(s) avec visage détecté")
        if embs:
            rec.library[name] = np.mean(embs, axis=0)


rec = FaceRecognizer({}, threshold=THRESHOLD, liveness_threshold=LIVENESS_THRESHOLD)
print("Construction de la bibliothèque, patientez...")
build_library(rec, FOLDER)
if not rec.library:
    sys.exit("Bibliothèque vide : aucun visage détecté dans " + FOLDER)

cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
if not cap.isOpened():
    cap = cv2.VideoCapture(0)
if not cap.isOpened():
    sys.exit("Webcam introuvable")

buffer = deque(maxlen=3)
last = time.time() - INTERVAL
text, color = "Regardez la camera...", (200, 200, 200)
details = ""

while True:
    ok, frame = cap.read()
    if not ok:
        break

    if time.time() - last >= INTERVAL:
        buffer.append(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        if len(buffer) == 3:
            r = rec.recognize(list(buffer))
            if r["status"] == "Présent":
                text, color = f"PRESENT : {r['id']}", (0, 200, 0)
            else:
                text, color = "NON RECONNU", (0, 0, 255)
            dist = "-" if r["distance"] is None else f"{r['distance']:.2f}"
            score = "-" if r["liveness_score"] is None else f"{r['liveness_score']:.2f}"
            details = f"distance={dist}  vivacite={score}  live={r['live']}"
        last = time.time()

    cv2.putText(frame, text, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, color, 2)
    cv2.putText(frame, details, (20, 75), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
    cv2.imshow("Test reconnaissance faciale (q pour quitter)", frame)
    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()

"""Remplacé : l'identification passe désormais uniquement par live_auth.py
(défi de vivacité aléatoire + caméra seule). Ce fichier le lance simplement.

Usage :  python camera_demo.py data\\processed
"""
from live_auth import main

if __name__ == "__main__":
    main()
"""Remplacé : l'identification passe désormais uniquement par live_auth.py
(défi de vivacité aléatoire + caméra seule). Ce fichier le lance simplement.

Usage :  python camera_demo.py data\\processed
"""
from live_auth import main

if __name__ == "__main__":
    main()
