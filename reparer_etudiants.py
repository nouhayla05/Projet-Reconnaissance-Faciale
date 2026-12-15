"""Répare les étudiants ajoutés avec l'ANCIENNE version de l'onglet « Étudiants ».

Problème corrigé : l'ancienne version rangeait les photos de la webcam (plein cadre) directement dans
data/processed, sans recadrer les visages, et ne créait pas de dossier dans data/raw.

Ce script, SANS reprendre aucune photo :
    1. déplace les photos plein cadre de data/processed/<ID> vers data/raw/<ID> (copie exacte) ;
    2. détecte et recadre les visages (MTCNN) dans data/processed/<ID> ;
    3. recalcule l'embedding de l'étudiant et met à jour embeddings_database.npz.

Les étudiants dont data/processed contient déjà des visages recadrés ne sont PAS touchés.

Utilisation (application FERMÉE, environnement virtuel activé) :
    python reparer_etudiants.py              simulation : liste ce qui serait réparé, ne modifie rien
    python reparer_etudiants.py --appliquer  répare (une copie de la base est faite avant)
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys

import enrollment as E

BASE = os.path.dirname(os.path.abspath(__file__))


def main(argv=None, detector=None, embedder=None) -> int:
    parser = argparse.ArgumentParser(description="Répare les étudiants enrôlés avec l'ancienne version")
    parser.add_argument("--library", default=os.path.join(BASE, "embeddings_database.npz"), help="base d'embeddings")
    parser.add_argument("--images", default=os.path.join(BASE, "data", "processed"), help="dossier data/processed")
    parser.add_argument("--raw", default=None, help="dossier data/raw (par défaut : à côté de processed)")
    parser.add_argument("--roster", default=os.path.join(BASE, "etudiants.csv"), help="liste de classe")
    parser.add_argument("--appliquer", action="store_true", help="effectue la réparation (sinon : simulation)")
    args = parser.parse_args(argv)

    raw = E.raw_dir_for(args.images, args.raw)
    students = E.list_students(args.library, args.roster, args.images, raw)
    todo = [s["id"] for s in students if E.needs_repair(s["id"], args.images, raw)]

    print(f"{'Identifiant':<12} {'Base':<6} {'raw':>5} {'processed':>10}  État")
    for s in students:
        if s["id"] in todo:
            state = "à réparer (photos plein cadre dans processed, pas de raw)"
        elif s["n_raw"] and s["n_photos"]:
            state = "conforme"
        elif s["n_photos"]:
            state = "visages déjà recadrés (rien à faire)"
        else:
            state = "aucune photo"
        print(f"{s['id']:<12} {'oui' if s['enrolled'] else 'non':<6} {s['n_raw']:>5} {s['n_photos']:>10}  {state}")

    if not todo:
        print("\nRien à réparer.")
        return 0
    if not args.appliquer:
        print(f"\n{len(todo)} étudiant(s) à réparer : {', '.join(todo)}.")
        print("Simulation seulement. Relancez avec --appliquer pour réparer.")
        return 0

    if os.path.isfile(args.library):                      # copie de sécurité de la base (une seule fois)
        backup = os.path.splitext(args.library)[0] + ".sauvegarde.npz"
        if not os.path.isfile(backup):
            shutil.copyfile(args.library, backup)
            print(f"\nCopie de sécurité de la base : {os.path.basename(backup)} "
                  "(à supprimer une fois la réparation vérifiée)")
    if detector is None:
        print("Chargement des modèles…")
        from detector import FaceDetector
        from embedder import FaceEmbedder
        detector, embedder = FaceDetector(), FaceEmbedder()

    failures = 0
    for sid in todo:
        try:
            res = E.repair_student(sid, detector, embedder, args.library, args.images, raw)
            print(f"  {sid} : réparé ({res['n_exploitables']} visages exploitables sur {res['n_images']} photos)"
                  + (f" — {len(res['rejected'])} photo(s) écartée(s)" if res["rejected"] else ""))
        except Exception as exc:
            failures += 1
            print(f"  {sid} : ÉCHEC — {type(exc).__name__} : {exc}")
    print("\nTerminé." if not failures else f"\nTerminé avec {failures} échec(s) : ces étudiants n'ont pas été modifiés.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
