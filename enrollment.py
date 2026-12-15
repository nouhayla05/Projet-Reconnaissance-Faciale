"""Enrôlement / désinscription d'étudiants depuis l'interface enseignant.

Ne contient AUCUNE fenêtre : uniquement la logique, appelée par les méthodes `t_*` de App.

Organisation des données (identique à celle du dataset d'origine) :

    data/raw/<ID>/image_N.jpg         photos ORIGINALES de la webcam, telles quelles (plein cadre)
    data/processed/<ID>/image_N.jpg   visages DÉTECTÉS PAR MTCNN et RECADRÉS (160 x 160, marge 20),
                                      c'est avec ces images que l'embedding est calculé
    embeddings_database.npz           un vecteur (512,) normalisé par étudiant
    etudiants.csv                     identifiant ; nom ; prénom

Le traitement d'une nouvelle photo suit exactement le même chemin que pour les autres étudiants :
    photo webcam -> data/raw -> MTCNN (un seul visage) -> recadrage -> data/processed
    -> relecture de l'image recadrée -> détection -> FaceNet -> moyenne normalisée -> .npz
(la dernière partie est celle de live_auth.build_library : les vecteurs sont donc comparables).

Sécurité des données : tout est écrit d'abord dans des dossiers temporaires « <ID>.__nouveau » ;
les anciens dossiers ne sont remplacés qu'une fois le calcul réussi. En cas d'erreur, le .npz
est remis dans son état précédent et rien n'est perdu.

NOTE : les en-têtes de etudiants.csv peuvent contenir des accents (« prénom ») et des variantes
d'encodage (UTF-8 BOM, cp1252, latin-1). `_norm_col` retire les accents pour reconnaître les colonnes.
"""
from __future__ import annotations

import csv
import os
import shutil
import unicodedata

import cv2
import numpy as np
from PIL import Image

from roster import Roster

# --- constantes -------------------------------------------------------------------------------
N_CAPTURES = 25              # nombre de photos capturées par étudiant
MIN_EXPLOITABLES = 10        # minimum de visages valides pour accepter l'enrôlement
IMAGE_EXT = ".jpg"
IMAGE_EXTS = (".jpg", ".jpeg", ".png")
STAGE_SUFFIX = ".__nouveau"  # dossiers temporaires (jamais conservés)
OLD_SUFFIX = ".__ancien"     # anciens dossiers mis de côté pendant un remplacement
FULL_FRAME_MIN = 300         # une image « traitée » plus grande que cela est une photo plein cadre


# =============================================================================== utilitaires
def _norm_col(name: str) -> str:
    """Normalise un nom de colonne : minuscules, sans accents, sans espaces."""
    if name is None:
        return ""
    nfkd = unicodedata.normalize("NFKD", name)
    ascii_only = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return ascii_only.strip().lower().replace(" ", "").replace("_", "")


def _write_npz_atomic(path: str, data: dict):
    tmp = path + ".tmp.npz"
    np.savez(tmp, **data)
    os.replace(tmp, path)


def _load_npz(path: str) -> dict:
    if not os.path.isfile(path):
        return {}
    with np.load(path, allow_pickle=False) as d:
        return {k: np.asarray(d[k]) for k in d.files}


def _read_csv_rows(path: str):
    """Retourne (delimiter, fieldnames, rows, encoding) en gérant l'encodage et le séparateur.

    Si le fichier n'existe pas : (';', ['identifiant', 'nom', 'prenom'], [], 'utf-8-sig').
    """
    if not os.path.isfile(path):
        return ";", ["identifiant", "nom", "prenom"], [], "utf-8-sig"

    text, encoding = None, "utf-8-sig"
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            with open(path, newline="", encoding=enc) as f:
                text = f.read()
            encoding = enc
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise OSError("etudiants.csv illisible (encodage)")

    first = text.splitlines()[0] if text.strip() else ""
    delim = ";" if first.count(";") >= first.count(",") else ","
    reader = csv.DictReader(text.splitlines(), delimiter=delim)
    return delim, list(reader.fieldnames or []), list(reader), encoding


def _write_csv_rows(path: str, delimiter: str, fieldnames: list, rows: list, encoding: str):
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding=encoding) as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, delimiter=delimiter)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fieldnames})
    os.replace(tmp, path)


def _find_columns(fieldnames: list):
    """Identifie les colonnes réelles correspondant à identifiant / nom / prénom.

    Retourne (id_col, last_col, first_col) — chacun peut être None si absent."""
    norm_to_real = {_norm_col(f): f for f in fieldnames if f}

    def _pick(*candidates):
        for cand in candidates:
            if cand in norm_to_real:
                return norm_to_real[cand]
        return None

    id_col = _pick("identifiant", "id")
    last_col = _pick("nom", "name", "nomcomplet", "lastname", "last")
    first_col = _pick("prenom", "firstname", "first", "prenoms")
    if first_col is None:
        for key, real in norm_to_real.items():
            if "pr" in key and "nom" in key:
                first_col = real
                break
    return id_col, last_col, first_col


# =============================================================================== dossiers
def raw_dir_for(processed_dir: str, raw_dir: str = None) -> str:
    """Dossier des photos originales : `raw` à côté de `processed` (data/raw / data/processed)."""
    return raw_dir or os.path.join(os.path.dirname(os.path.normpath(processed_dir)), "raw")


def _list_images(folder: str) -> list:
    if not os.path.isdir(folder):
        return []
    return sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(IMAGE_EXTS))


def _clean(path: str):
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)


def _swap_dirs(pairs):
    """Remplace chaque dossier `final` par son dossier `staging`, TOUS ou AUCUN.

    Les anciens dossiers sont d'abord mis de côté (« .__ancien ») ; en cas d'échec (fichier verrouillé
    par l'explorateur Windows, par exemple), ils sont remis en place, et raw et processed restent
    cohérents entre eux. Les anciens dossiers ne sont supprimés qu'une fois tout remplacé."""
    done = []                                                  # [(final, backup ou None)]
    try:
        for staging, final in pairs:
            backup = None
            if os.path.isdir(final):
                backup = final + OLD_SUFFIX
                _clean(backup)
                os.replace(final, backup)
            done.append((final, backup))
            os.replace(staging, final)
    except Exception:
        for final, backup in reversed(done):
            _clean(final)
            if backup is not None and os.path.isdir(backup):
                os.replace(backup, final)
        raise
    for _, backup in done:
        if backup is not None:
            _clean(backup)


# =============================================================================== traitement d'image
def _crop_face_pil(pil_img: Image.Image, box, image_size: int, margin: int) -> Image.Image:
    """Visage recadré comme le fait MTCNN (même fonction que `FaceDetector`), en image PIL."""
    try:
        from facenet_pytorch.models.utils.detect_face import extract_face
    except ImportError:          # environnement sans facenet (tests) : même formule que la bibliothèque
        m = [margin * (box[2] - box[0]) / (image_size - margin), margin * (box[3] - box[1]) / (image_size - margin)]
        w, h = pil_img.size
        b = [int(max(box[0] - m[0] / 2, 0)), int(max(box[1] - m[1] / 2, 0)),
             int(min(box[2] + m[0] / 2, w)), int(min(box[3] + m[1] / 2, h))]
        return pil_img.crop(b).copy().resize((image_size, image_size), Image.BILINEAR)
    tensor = extract_face(pil_img, box, image_size, margin)          # (3, H, W), valeurs 0..255
    arr = np.clip(tensor.permute(1, 2, 0).cpu().numpy(), 0, 255).astype(np.uint8)
    return Image.fromarray(arr)


def _stage_images(items, detector, raw_stage: str, proc_stage: str):
    """Écrit les originales dans raw_stage et les visages recadrés dans proc_stage.

    items : liste de (nom_de_fichier, image BGR, chemin_source ou None).
    Une photo sans visage, ou avec plusieurs visages, est conservée dans raw (original, tel quel)
    mais n'est pas retenue dans processed.
    Retourne (nombre_retenues, [(nom, motif de rejet), ...])."""
    kept, rejected = 0, []
    for name, bgr, src in items:
        dst = os.path.join(raw_stage, name)
        if src is not None:
            shutil.copyfile(src, dst)                        # original conservé octet pour octet
        elif not cv2.imwrite(dst, bgr):
            raise OSError(f"Écriture impossible : {dst}")
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        face, box, _, n_faces = detector.detect_with_landmarks(rgb)
        if face is None or n_faces != 1:
            rejected.append((name, "aucun visage" if not n_faces else f"{n_faces} visages"))
            continue
        crop = _crop_face_pil(Image.fromarray(rgb), box, detector.image_size, detector.margin)
        crop.save(os.path.join(proc_stage, name), quality=95)
        kept += 1
    return kept, rejected


def embedding_from_folder(folder: str, detector, embedder):
    """Embedding moyen normalisé des images recadrées d'un dossier (méthode de build_library).

    Retourne (vecteur float32 (512,), nombre d'images utilisées)."""
    embs = []
    for path in _list_images(folder):
        face, _ = detector.detect(np.asarray(Image.open(path).convert("RGB")))
        if face is None:
            continue
        e = embedder.embed(face)
        embs.append(e / (np.linalg.norm(e) + 1e-9))
    if not embs:
        raise ValueError("Aucun visage exploitable dans les images recadrées.")
    mean = np.mean(embs, axis=0)
    return (mean / (np.linalg.norm(mean) + 1e-9)).astype(np.float32), len(embs)


def _rejection_summary(rejected: list) -> str:
    if not rejected:
        return ""
    shown = ", ".join(f"{name} ({why})" for name, why in rejected[:5])
    return f" Photos écartées : {shown}" + (" …" if len(rejected) > 5 else "") + "."


def _enroll_images(sid, items, detector, embedder, npz_path, processed_dir, raw_dir, *, overwrite):
    """Cœur de l'enrôlement : staging -> embedding -> .npz -> remplacement des dossiers."""
    library = _load_npz(npz_path)
    if sid in library and not overwrite:
        raise ValueError(f"L'identifiant {sid} existe déjà (utilisez le ré-enrôlement).")

    raw_final, proc_final = os.path.join(raw_dir, sid), os.path.join(processed_dir, sid)
    raw_stage, proc_stage = raw_final + STAGE_SUFFIX, proc_final + STAGE_SUFFIX
    for folder in (raw_stage, proc_stage):
        _clean(folder)
        os.makedirs(folder)
    previous = dict(library)
    try:
        kept, rejected = _stage_images(items, detector, raw_stage, proc_stage)
        if kept < MIN_EXPLOITABLES:
            raise ValueError(f"Seulement {kept} photo(s) avec exactement un visage sur {len(items)} "
                             f"(minimum {MIN_EXPLOITABLES}). Reprenez la capture, bien de face, dans une "
                             f"pièce éclairée, seul(e) devant la caméra.{_rejection_summary(rejected)}")
        vec, n_used = embedding_from_folder(proc_stage, detector, embedder)
        if n_used < MIN_EXPLOITABLES:
            raise ValueError(f"Seulement {n_used} visage(s) exploitable(s) après recadrage "
                             f"(minimum {MIN_EXPLOITABLES}). Reprenez la capture.")
        library[sid] = vec
        _write_npz_atomic(npz_path, library)
        try:
            _swap_dirs([(raw_stage, raw_final), (proc_stage, proc_final)])
        except Exception:
            _write_npz_atomic(npz_path, previous)            # on remet la base comme avant
            raise
    finally:
        for folder in (raw_stage, proc_stage, raw_final + OLD_SUFFIX, proc_final + OLD_SUFFIX):
            _clean(folder)
    return {"id": sid, "n_exploitables": n_used, "n_images": len(items),
            "n_processed": kept, "rejected": rejected}


# =============================================================================== ajout / ré-enrôlement
def add_student(sid: str, first: str, last: str, images_bgr,
                detector, embedder, npz_path: str, roster_path: str, processed_dir: str,
                overwrite: bool = False, raw_dir: str = None) -> dict:
    """Ajoute (ou ré-enrôle si overwrite=True) un étudiant.

    Les photos de la webcam sont enregistrées TELLES QUELLES dans data/raw/<ID>/, puis les visages
    sont détectés, recadrés et enregistrés dans data/processed/<ID>/ ; l'embedding est calculé à
    partir de ces images recadrées.

    Retourne {"id", "first", "last", "n_exploitables", "n_images", "n_processed", "rejected"}."""
    sid = sid.strip().upper()
    first, last = first.strip(), last.strip()
    raw_dir = raw_dir_for(processed_dir, raw_dir)

    items = [(f"image_{i}{IMAGE_EXT}", bgr, None) for i, bgr in enumerate(images_bgr, start=1)]
    summary = _enroll_images(sid, items, detector, embedder, npz_path, processed_dir, raw_dir,
                             overwrite=overwrite)

    # etudiants.csv : ajout ou remplacement de la ligne
    delim, fields, rows, enc = _read_csv_rows(roster_path)
    if not fields:
        fields = ["identifiant", "nom", "prenom"]
    id_col, last_col, first_col = _find_columns(fields)
    if id_col is None:
        fields = ["identifiant", "nom", "prenom"]
        id_col, last_col, first_col = fields
        rows = []

    replaced = False
    for r in rows:
        if (r.get(id_col) or "").strip().upper() == sid:
            r[id_col] = sid
            if last_col:
                r[last_col] = last
            if first_col:
                r[first_col] = first
            replaced = True
            break
    if not replaced:
        new = {k: "" for k in fields}
        new[id_col] = sid
        if last_col:
            new[last_col] = last
        if first_col:
            new[first_col] = first
        rows.append(new)
    _write_csv_rows(roster_path, delim, fields, rows, enc)

    return {**summary, "first": first, "last": last}


# =============================================================================== réparation
def needs_repair(sid: str, processed_dir: str, raw_dir: str = None) -> bool:
    """Vrai pour un étudiant enrôlé avec l'ANCIENNE version : pas de dossier raw, et des photos
    plein cadre (webcam) rangées directement dans data/processed au lieu de visages recadrés."""
    raw_dir = raw_dir_for(processed_dir, raw_dir)
    if _list_images(os.path.join(raw_dir, sid)):
        return False
    images = _list_images(os.path.join(processed_dir, sid))
    if not images:
        return False
    big = 0
    for path in images:
        with Image.open(path) as im:
            big += max(im.size) > FULL_FRAME_MIN
    return big * 2 > len(images)


def repair_student(sid: str, detector, embedder, npz_path: str, processed_dir: str, raw_dir: str = None) -> dict:
    """Répare un étudiant de l'ancienne version SANS reprendre de photos : les images plein cadre de
    data/processed sont déplacées dans data/raw (copie exacte), les visages sont recadrés dans
    data/processed, et l'embedding est recalculé."""
    sid = sid.strip().upper()
    raw_dir = raw_dir_for(processed_dir, raw_dir)
    if not needs_repair(sid, processed_dir, raw_dir):
        raise ValueError(f"{sid} n'a pas besoin de réparation.")
    sources = _list_images(os.path.join(processed_dir, sid))
    items = []
    for path in sources:
        bgr = cv2.imread(path)
        if bgr is not None:
            items.append((os.path.basename(path), bgr, path))
    return _enroll_images(sid, items, detector, embedder, npz_path, processed_dir, raw_dir, overwrite=True)


# =============================================================================== suppression
def remove_student(sid: str, npz_path: str, roster_path: str, processed_dir: str, raw_dir: str = None) -> dict:
    """Supprime TOUT ce qui concerne un étudiant : clé du .npz, photos originales (raw), visages
    recadrés (processed) et ligne de la liste de classe (droit à l'effacement)."""
    sid = sid.strip().upper()
    raw_dir = raw_dir_for(processed_dir, raw_dir)
    removed = {"npz": False, "csv": False, "processed": False, "raw": False}

    library = _load_npz(npz_path)
    if sid in library:
        del library[sid]
        _write_npz_atomic(npz_path, library)
        removed["npz"] = True

    for key, base in (("processed", processed_dir), ("raw", raw_dir)):
        folder = os.path.join(base, sid)
        if os.path.isdir(folder):
            shutil.rmtree(folder)                            # erreur claire si un fichier est verrouillé
            removed[key] = True
        _clean(folder + STAGE_SUFFIX)
        _clean(folder + OLD_SUFFIX)

    if os.path.isfile(roster_path):
        delim, fields, rows, enc = _read_csv_rows(roster_path)
        id_col, _, _ = _find_columns(fields) if fields else (None, None, None)
        if id_col:
            kept = [r for r in rows if (r.get(id_col) or "").strip().upper() != sid]
            if len(kept) != len(rows):
                _write_csv_rows(roster_path, delim, fields, kept, enc)
                removed["csv"] = True

    if not any(removed.values()):
        raise ValueError(f"Aucune trace de {sid} (ni dans la base, ni dans la liste, ni dans les images).")
    return {"id": sid, **removed}


# =============================================================================== listing
def list_students(npz_path: str, roster_path: str, processed_dir: str, raw_dir: str = None) -> list:
    """Liste fusionnée pour le tableau de l'onglet Étudiants.

    Chaque entrée : {"id", "first", "last", "enrolled", "n_photos" (recadrées), "n_raw" (originales)}."""
    raw_dir = raw_dir_for(processed_dir, raw_dir)
    enrolled = set(_load_npz(npz_path).keys())
    r = Roster(roster_path, enrolled)
    out = []
    for sid in sorted(set(enrolled) | set(r.names)):
        out.append({
            "id": sid,
            "first": r.first_names.get(sid, ""),
            "last": r.last_names.get(sid, ""),
            "enrolled": sid in enrolled,
            "n_photos": len(_list_images(os.path.join(processed_dir, sid))),
            "n_raw": len(_list_images(os.path.join(raw_dir, sid))),
        })
    return out
