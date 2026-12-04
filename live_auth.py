"""Identification en temps réel, CAMÉRA UNIQUEMENT, avec anti-spoofing avant FaceNet.

Déroulement :
  1. La personne se place de face devant la caméra : la vérification démarre.
  2. 3 actions dans un ORDRE ALÉATOIRE tiré à ce moment-là (gauche / droite / clignement),
     chacune demandée une seule fois, passage automatique à la suivante.
     Les étapes à venir restent masquées ("???").
  3. Contrôle de l'éclairage, puis test de REFLET D'ÉCRAN anti-rejeu : l'écran passe en plein
     écran et émet une séquence aléatoire de flashs rouge/vert/bleu ; le visage doit les
     refléter (une vidéo affichée sur un téléphone / écran ne réagit pas). Restez immobile ~7 s.
     Jusqu'à 3 essais guidés (conseils affichés) ; après 3 échecs : blocage progressif.
  4. SEULEMENT si les 3 actions ET le reflet sont validés : MTCNN + FaceNet, comparaison avec la
     base des étudiants enregistrés (seuil + marge) :
        - personne réelle ET identifiée          -> "PRESENT : <id>"
        - personne réelle mais absente de la base -> "NON RECONNU"
        - vivacité non confirmée                  -> "REJETE" (jamais PRESENT)

Technologies : MTCNN (détection/recadrage du visage pour FaceNet), FaceNet (embeddings),
MediaPipe FaceMesh (paupières et tête image par image pour la vivacité).

Aucune image n'est acceptée depuis un fichier / une galerie : la seule source est la webcam.
Les images du dossier d'inscription servent uniquement à construire la bibliothèque.

Touches :  r = recommencer tout de suite   d = valeurs techniques   q = quitter

Usage :  python live_auth.py data\\processed
"""
import glob
import os
import sys
import time

import cv2
import mediapipe as mp
import numpy as np
from PIL import Image

from detector import FaceDetector
from embedder import FaceEmbedder
from similarity import cosine_distance
from liveness import LivenessChallenge, mesh_ear, mesh_yaw
from antispoof import FlashChallenge, final_decision, lighting_quality

THRESHOLD = 0.5            # seuil distance cosinus (0.5 - 0.6) : au-delà = personne inconnue
MATCH_MARGIN = 0.05        # écart min. entre le meilleur et le 2e étudiant (sinon ambigu = refusé)
N_ID_FRAMES = 3            # nombre d'images de face moyennées pour l'identification
SAME_PERSON_MAX = 0.6      # distance max entre le visage avant le défi et celui après
RESULT_SECONDS = 2.5       # durée d'affichage du résultat avant un nouvel essai automatique
FRONTAL_WAIT_MAX = 10.0    # attente max (retour de face / éclairage) avant de recommencer
FLASH_FULLSCREEN = True    # plein écran pendant le reflet : plus de lumière sur le visage
REFLET_MIN_RESP = 0.01     # réponse minimale du visage au reflet (1 %) : à calibrer, voir touche d
REFLET_PREP_SECONDS = 1.0  # le plein écran s'installe avant le 1er flash
MAX_REFLET_ATTEMPTS = 3    # essais guidés du reflet (nouvelle séquence aléatoire à chaque essai)
LOCKOUT_BASE_SECONDS = 30  # blocage après 3 échecs : 30 s, 60 s, 120 s... (max 300 s)
WINDOW = "Identification en direct (r: recommencer, q: quitter)"

FOLDER = sys.argv[1] if len(sys.argv) > 1 else os.path.join("data", "processed")

GREEN, RED, YELLOW, WHITE, ORANGE = (0, 200, 0), (0, 0, 255), (0, 255, 255), (255, 255, 255), (0, 165, 255)


def build_library(detector, embedder, folder):
    """Inscription : embedding moyen (normalisé) par étudiant (hors identification)."""
    library = {}
    for student_dir in sorted(glob.glob(os.path.join(folder, "*"))):
        if not os.path.isdir(student_dir):
            continue
        embs = []
        for path in glob.glob(os.path.join(student_dir, "*")):
            if not path.lower().endswith((".jpg", ".jpeg", ".png")):
                continue
            face, _ = detector.detect(np.asarray(Image.open(path).convert("RGB")))
            if face is not None:
                e = embedder.embed(face)
                embs.append(e / (np.linalg.norm(e) + 1e-9))
        name = os.path.basename(student_dir)
        print(f"{name} : {len(embs)} image(s) avec visage détecté")
        if embs:
            m = np.mean(embs, axis=0)
            library[name] = m / (np.linalg.norm(m) + 1e-9)
    return library


def strict_identify(embedding, library, threshold, margin):
    """Compare à TOUS les étudiants de la base. Retourne (id ou None, distance, raison).
    Refus si le meilleur est trop loin (inconnu) ou trop proche du 2e (ambigu)."""
    ranked = sorted((cosine_distance(embedding, ref), sid) for sid, ref in library.items())
    best_d, best_id = ranked[0]
    if best_d >= threshold:
        return None, best_d, "absente de la base"
    if len(ranked) > 1 and ranked[1][0] - best_d < margin:
        return None, best_d, "ambigue entre deux etudiants"
    return best_id, best_d, "ok"


def put(frame, text, y, color, scale=0.8, thick=2):
    cv2.putText(frame, text, (20, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), thick + 3)
    cv2.putText(frame, text, (20, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick)


STEP_LABELS = {"gauche": "Tourner la tete a GAUCHE",
               "droite": "Tourner la tete a DROITE",
               "clignement": "Cligner des yeux"}


def draw_steps(frame, ch, reflet_state="pending"):
    """Étapes : [OK] validée (vert), > en cours (jaune), - à venir (masquée : l'ordre est aléatoire).
    reflet_state : "pending" | "running" | "ok" pour le test anti-écran."""
    n = len(ch.steps)
    for i in range(n):
        if i < len(ch.done_steps):
            text, color = f"[OK] {i + 1}. {STEP_LABELS[ch.done_steps[i]]}", GREEN
        elif ch.phase in STEP_LABELS and i == ch.idx:
            text, color = f"> {i + 1}. {STEP_LABELS[ch.phase]}", YELLOW
        else:
            text, color = f"- {i + 1}. ???", WHITE
        put(frame, text, 115 + 25 * i, color, 0.6, 1)
    mark, color = {"ok": ("[OK]", GREEN), "running": (">", YELLOW)}.get(reflet_state, ("-", WHITE))
    put(frame, f"{mark} {n + 1}. Test anti-ecran (reflet)", 115 + 25 * n, color, 0.6, 1)


def main():
    detector, embedder = FaceDetector(), FaceEmbedder()
    print("Construction de la bibliothèque, patientez...")
    library = build_library(detector, embedder, FOLDER)
    if not library:
        sys.exit("Bibliothèque vide : aucun visage détecté dans " + FOLDER)

    mesh = mp.solutions.face_mesh.FaceMesh(
        static_image_mode=False, max_num_faces=2,
        min_detection_confidence=0.5, min_tracking_confidence=0.5)

    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        sys.exit("Webcam introuvable")
    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)

    challenge = LivenessChallenge()
    start_face = None        # visage de face capturé (MTCNN) avant le défi
    result = None            # (texte, couleur, détails, heure)
    identifying_since = None  # début de l'attente (retour de face / éclairage) après le défi
    frontal_count = 0
    frame_i = 0
    debug = False
    last_done = 0            # nombre d'étapes déjà validées (pour afficher la confirmation)
    flash_until = 0.0
    reflet = None            # défi de reflet d'écran (anti-rejeu)
    reflet_ok = None         # None = pas encore fait, True / False = résultat
    reflet_info = ""
    reflet_attempts = 0
    retry_msg = ("", 0.0)    # (conseil affiché après un essai non concluant, jusqu'à quand)
    embs = []                # embeddings FaceNet des images de face (identification)
    spoof_rejects = 0        # rejets anti-fraude consécutifs (blocage progressif)
    lockout_until = 0.0
    last_box = None          # dernier cadre du visage (FaceMesh)
    fullscreen = False

    def set_fullscreen(on):
        nonlocal fullscreen
        if not FLASH_FULLSCREEN or on == fullscreen:
            return
        cv2.setWindowProperty(WINDOW, cv2.WND_PROP_FULLSCREEN,
                              cv2.WINDOW_FULLSCREEN if on else cv2.WINDOW_NORMAL)
        fullscreen = on

    def restart():
        nonlocal challenge, start_face, result, identifying_since, frontal_count, last_done, flash_until
        nonlocal reflet, reflet_ok, reflet_info, reflet_attempts, retry_msg, embs
        challenge, start_face, result = LivenessChallenge(), None, None
        identifying_since, frontal_count = None, 0
        last_done, flash_until = 0, 0.0
        reflet, reflet_ok, reflet_info, reflet_attempts = None, None, "", 0
        retry_msg, embs = ("", 0.0), []
        set_fullscreen(False)

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frame = cv2.flip(frame, 1)                       # image miroir : "droite" = droite de l'écran
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        frame_i += 1

        # --- suivi image par image (rapide) : yeux + tête
        rgb.flags.writeable = False
        res = mesh.process(rgb)
        rgb.flags.writeable = True
        faces = res.multi_face_landmarks or []
        face_ok = len(faces) == 1
        ear = yaw = 0.0
        if face_ok:
            pts = np.array([[l.x * w, l.y * h] for l in faces[0].landmark])
            ear, yaw = mesh_ear(pts), mesh_yaw(pts)
            x1, y1, x2, y2 = pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()
            last_box = (int(x1), int(y1), int(x2), int(y2))
            cv2.rectangle(frame, last_box[:2], last_box[2:], (255, 200, 0), 2)

        in_reflet = reflet is not None and reflet_ok is None
        if in_reflet:
            # --- test de reflet d'écran : plein écran coloré, on mesure la réponse du visage
            now = time.time()
            reflet.add_frame(now, rgb, last_box)
            if reflet.finished(now):
                fr = reflet.evaluate()
                set_fullscreen(False)
                in_reflet = False
                reflet_info = (f"reflet {fr.correct}/{fr.total} p={fr.p_value:.4f} "
                               f"rep={fr.mean_response * 100:.1f}% ret={fr.latency:.2f}s")
                if fr.passed:
                    reflet_ok = True
                    identifying_since, frontal_count, embs = time.time(), 0, []
                else:
                    reflet, reflet_attempts = None, reflet_attempts + 1
                    if reflet_attempts >= MAX_REFLET_ATTEMPTS:   # vivacité NON confirmée -> jamais PRESENT
                        spoof_rejects += 1
                        lock = min(300, LOCKOUT_BASE_SECONDS * 2 ** (spoof_rejects - 1))
                        lockout_until = time.time() + RESULT_SECONDS + lock
                        result = ("REJETE : reflet ecran non confirme", RED, fr.reason, time.time())
                    else:                                        # nouvel essai guidé, nouvelle séquence
                        retry_msg = (f"Essai {reflet_attempts}/{MAX_REFLET_ATTEMPTS} non concluant : "
                                     f"{fr.hint}", time.time() + 3.5)
                        identifying_since, frontal_count = time.time(), 0
            else:
                frame = reflet.render(now, h, w)

        if in_reflet:
            pass                                          # l'image plein écran est déjà prête
        elif result is not None:                          # affichage du résultat puis nouvel essai
            text, color, details, t = result
            put(frame, text, 40, color, 1.0)
            put(frame, details, 75, color, 0.6, 1)
            if time.time() - t > RESULT_SECONDS:
                restart()
        elif time.time() < lockout_until:                 # blocage anti-fraude après 3 échecs
            put(frame, "REJETE : vivacite non prouvee", 40, RED, 1.0)
            put(frame, f"Anti-fraude : 3 echecs du reflet ecran. Reessayez dans "
                       f"{int(lockout_until - time.time()) + 1} s", 75, RED, 0.6, 1)
        else:
            phase = challenge.update(ear, yaw, face_ok)
            if len(challenge.done_steps) > last_done:    # une action vient d'être détectée
                last_done = len(challenge.done_steps)
                flash_until = time.time() + 0.9

            if phase == "wait":
                # visage de face capturé avec MTCNN (toutes les 5 images, pas à chaque image)
                if face_ok and abs(yaw) < challenge.frontal_threshold and frame_i % 5 == 0:
                    f, _, _, n = detector.detect_with_landmarks(rgb)
                    if f is not None and n == 1:
                        start_face = f

            if phase != "done":
                put(frame, challenge.instruction, 40, YELLOW, 0.9)
                if time.time() < flash_until:
                    put(frame, "Action detectee ! Etape suivante...", 75, GREEN, 0.7, 2)
                elif len(faces) > 1:
                    put(frame, "Un seul visage devant la camera", 75, ORANGE, 0.6, 1)
                elif not face_ok:
                    put(frame, "Visage non detecte : placez-vous dans le cadre", 75, ORANGE, 0.6, 1)
                elif challenge.notice:
                    put(frame, challenge.notice, 75, ORANGE, 0.6, 1)
                draw_steps(frame, challenge, "pending")
            else:
                # --- 3 actions validées
                now = time.time()
                if identifying_since is None:
                    identifying_since = now
                frontal_count = frontal_count + 1 if (face_ok and abs(yaw) < 0.15) else 0

                if reflet is None:
                    # --- éclairage OK ? puis test anti-écran dès que la personne est de face et immobile
                    put(frame, "Actions validees - regardez la camera de face, immobile", 40, GREEN, 0.7)
                    draw_steps(frame, challenge, "pending")
                    light_ok, light_msg = lighting_quality(rgb, last_box if face_ok else None)
                    if now < retry_msg[1]:
                        put(frame, retry_msg[0], 75, ORANGE, 0.5, 1)
                    elif not light_ok:
                        put(frame, light_msg, 75, ORANGE, 0.6, 1)
                    elif frontal_count >= 3:
                        reflet = FlashChallenge(min_resp=REFLET_MIN_RESP)   # séquence aléatoire tirée ICI
                        reflet.start(now + REFLET_PREP_SECONDS)
                        set_fullscreen(True)
                    if reflet is None and now >= retry_msg[1] and now - identifying_since > FRONTAL_WAIT_MAX:
                        restart()
                elif reflet_ok:
                    # --- vivacité CONFIRMÉE (actions + reflet) : seulement maintenant, FaceNet
                    put(frame, "Vivacite confirmee - identification...", 40, GREEN, 0.8)
                    draw_steps(frame, challenge, "ok")
                    if frontal_count >= 3:
                        face, _, _, n = detector.detect_with_landmarks(rgb)
                        if face is not None and n == 1:
                            embs.append(embedder.embed(face))
                    if len(embs) >= N_ID_FRAMES:
                        emb = np.mean([e / (np.linalg.norm(e) + 1e-9) for e in embs], axis=0)
                        emb = emb / (np.linalg.norm(emb) + 1e-9)
                        same = (start_face is None or
                                cosine_distance(embedder.embed(start_face), emb) < SAME_PERSON_MAX)
                        student_id, dist, why = strict_identify(emb, library, THRESHOLD, MATCH_MARGIN)
                        status, who = final_decision(challenge.phase == "done", reflet_ok is True,
                                                     same, student_id)
                        spoof_rejects = 0                        # vivacité confirmée : compteur remis à 0
                        if status == "PRESENT":
                            result = (f"PRESENT : {who}", GREEN,
                                      f"personne reelle - distance={dist:.2f}", time.time())
                        else:
                            why = "visage different pendant le defi" if not same else why
                            result = ("NON RECONNU", RED,
                                      f"personne reelle mais {why} (distance={dist:.2f})", time.time())
                    elif now - identifying_since > FRONTAL_WAIT_MAX:
                        restart()

        if debug:
            put(frame, f"EAR={ear:.3f} base={challenge.baseline or 0:.3f} yaw={yaw:+.2f} "
                       f"phase={challenge.phase} retries={challenge.retries} {reflet_info}", h - 15, WHITE, 0.5, 1)
        cv2.imshow(WINDOW, frame)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        if key == ord("r"):
            restart()
        if key == ord("d"):
            debug = not debug

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()