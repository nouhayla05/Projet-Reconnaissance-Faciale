"""Semaine 5 : séance d'essais de reconnaissance en conditions réelles (caméra).

  python eval_live.py --etudiant ID003 --essais 10 --condition normal
  python eval_live.py --etudiant ID003 --essais 10 --condition lunettes
  python eval_live.py --inconnu --essais 10          # personne NON inscrite devant la caméra
  python eval_live.py --etudiant ID003 --images data/test/ID001   # sans caméra : une image = un essai

Chaque essai (ESPACE pour lancer, q pour arrêter) enregistre dans resultats/essais_live.csv la vérité
terrain, l'étudiant le plus proche, ses distances et le temps de reconnaissance (détection + FaceNet +
comparaison). Le seuil n'est PAS appliqué ici : evaluate.py le fait varier de 0,3 à 0,8.
Conditions suggérées : normal, faible_lumiere, contre_jour, lunettes, profil, masque, loin.
"""
import argparse
import csv
import glob
import json
import os
import sys
import time
from datetime import datetime

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from trials import LIVE_COLUMNS, load_embeddings, unit  # noqa: E402

OUT = os.path.join(HERE, "resultats", "essais_live.csv")
N_FRAMES = 3                                  # comme live_auth.N_ID_FRAMES


def library():
    return {sid: unit(e.mean(0)) for sid, e in load_embeddings().items()}


def attempt(frames_rgb, detector, embedder, lib):
    """frames_rgb : liste d'images RGB. Retourne (best_id, best_d, second_d, n_ok, secondes, distances)."""
    t0 = time.perf_counter()
    embs = []
    for f in frames_rgb:
        face, _ = detector.detect(f)
        if face is not None:
            embs.append(unit(embedder.embed(face)))
    if not embs:
        return "", None, None, 0, time.perf_counter() - t0, {}
    e = unit(np.mean(embs, axis=0))
    d = {sid: round(1.0 - float(e @ ref), 4) for sid, ref in lib.items()}
    ranked = sorted((v, k) for k, v in d.items())
    return (ranked[0][1], ranked[0][0], ranked[1][0] if len(ranked) > 1 else None,
            len(embs), time.perf_counter() - t0, d)


def save(row):
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    new = not os.path.isfile(OUT) or os.path.getsize(OUT) == 0
    with open(OUT, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        if new:
            w.writerow(LIVE_COLUMNS)
        w.writerow(row)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--etudiant", help="identifiant de la personne devant la caméra (ex. ID003)")
    ap.add_argument("--inconnu", action="store_true", help="personne non inscrite (imposteur)")
    ap.add_argument("--essais", type=int, default=10)
    ap.add_argument("--condition", default="normal")
    ap.add_argument("--images", help="dossier d'images à la place de la caméra")
    a = ap.parse_args()
    if bool(a.etudiant) == a.inconnu:
        sys.exit("Précisez --etudiant IDxxx OU --inconnu.")
    truth = "INCONNU" if a.inconnu else a.etudiant
    lib = library()
    if not a.inconnu and truth not in lib:
        sys.exit(f"{truth} absent de la bibliothèque ({', '.join(lib)}).")

    from detector import FaceDetector
    from embedder import FaceEmbedder
    detector, embedder = FaceDetector(), FaceEmbedder()

    def record(frames):
        best, d1, d2, n_ok, secs, dist = attempt(frames, detector, embedder, lib)
        save([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), truth, a.condition, best,
              "" if d1 is None else d1, "" if d2 is None else d2, f"{secs:.3f}", n_ok,
              json.dumps(dist)])
        print(f"  -> {best or 'aucun visage'} d={d1} ({secs:.2f} s, {n_ok}/{len(frames)} images)")

    if a.images:
        from PIL import Image
        for p in sorted(glob.glob(os.path.join(a.images, "*.jpg")) + glob.glob(os.path.join(a.images, "*.png")))[:a.essais]:
            print(os.path.basename(p))
            record([np.asarray(Image.open(p).convert("RGB"))])
        return

    import cv2
    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        sys.exit("Webcam introuvable")
    done = 0
    while done < a.essais:
        ok, frame = cap.read()
        if not ok:
            break
        view = cv2.flip(frame, 1)
        cv2.putText(view, f"{truth} | {a.condition} | essai {done + 1}/{a.essais} | ESPACE=lancer q=quitter",
                    (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
        cv2.imshow("Essais d'evaluation", view)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        if key == 32:
            frames = []
            for _ in range(N_FRAMES):
                ok, f = cap.read()
                if ok:
                    frames.append(cv2.cvtColor(cv2.flip(f, 1), cv2.COLOR_BGR2RGB))
                time.sleep(0.15)
            done += 1
            print(f"Essai {done}/{a.essais}")
            record(frames)
    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
