"""Étape 4 : détection de vivacité par différence de pixels sur 3 images successives."""
import numpy as np
from PIL import Image


def face_crop_gray(image_rgb: np.ndarray, box, size=(64, 64)) -> np.ndarray:
    """Recadre le visage (même boîte pour les 3 images), niveaux de gris, taille fixe."""
    x1, y1, x2, y2 = [int(v) for v in box]
    h, w = image_rgb.shape[:2]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)
    crop = Image.fromarray(image_rgb[y1:y2, x1:x2]).convert("L").resize(size)
    return np.asarray(crop, dtype=np.float32)


def liveness_score(crops: list) -> float:
    """Moyenne des différences absolues de pixels entre images consécutives."""
    diffs = [np.mean(np.abs(crops[i + 1] - crops[i])) for i in range(len(crops) - 1)]
    return float(np.mean(diffs))


def is_live(crops: list, threshold: float = 4.0):
    """Retourne (vivant: bool, score). Un score élevé = mouvement réel (clignement, tête).

    Le seuil (échelle 0-255) est à calibrer à l'étape d'évaluation :
    une photo statique donne un score proche du bruit de la webcam.
    """
    score = liveness_score(crops)
    return score > threshold, score


# ---------------------------------------------------------------------------
# Anti-spoofing : 1) tourner à gauche  2) tourner à droite  3) cligner des yeux
# ---------------------------------------------------------------------------
import random
import time
from collections import deque

# Indices MediaPipe FaceMesh (6 points par oeil : coin, 2 haut, coin, 2 bas)
LEFT_EYE = [33, 160, 158, 133, 153, 144]
RIGHT_EYE = [362, 385, 387, 263, 373, 380]
NOSE_TIP, EYE_OUTER_A, EYE_OUTER_B = 1, 33, 263


def head_yaw(landmarks) -> float:
    """Rotation horizontale à partir des 5 points MTCNN (conservé : ~0 = de face)."""
    left_eye, right_eye, nose = landmarks[0], landmarks[1], landmarks[2]
    eye_dist = float(np.hypot(right_eye[0] - left_eye[0], right_eye[1] - left_eye[1]))
    if eye_dist < 1.0:
        return 0.0
    return float((nose[0] - (left_eye[0] + right_eye[0]) / 2.0) / eye_dist)


def _ear(pts) -> float:
    """Eye Aspect Ratio d'un oeil (6 points en pixels) : ~0.30 ouvert, <0.20 fermé."""
    horiz = np.linalg.norm(pts[0] - pts[3])
    if horiz < 1e-6:
        return 0.0
    return float((np.linalg.norm(pts[1] - pts[5]) + np.linalg.norm(pts[2] - pts[4])) / (2.0 * horiz))


def mesh_ear(mesh_pts) -> float:
    """Ouverture moyenne des deux yeux. mesh_pts : tableau (468+, 2) en pixels."""
    return (_ear(mesh_pts[LEFT_EYE]) + _ear(mesh_pts[RIGHT_EYE])) / 2.0


def mesh_yaw(mesh_pts) -> float:
    """Rotation horizontale de la tête (FaceMesh) : décalage du nez / milieu des coins externes
    des yeux, normalisé. ~0 = de face ; positif = nez vers la DROITE de l'image."""
    a, b, nose = mesh_pts[EYE_OUTER_A], mesh_pts[EYE_OUTER_B], mesh_pts[NOSE_TIP]
    width = abs(b[0] - a[0])
    if width < 1.0:
        return 0.0
    return float((nose[0] - (a[0] + b[0]) / 2.0) / width)


class LivenessChallenge:
    """Vivacité en 3 actions : tourner la tête à GAUCHE, à DROITE, cligner des yeux, chacune
    demandée UNE SEULE fois. L'ORDRE est tiré au hasard (SystemRandom) au moment où la
    vérification démarre (fin du calibrage de face), jamais avant : une vidéo pré-enregistrée
    ne peut pas le connaître. `randomize=False` donne l'ordre fixe gauche, droite, clignement.
    Dès qu'une action est détectée, on passe automatiquement à la suivante ; quand les trois
    sont validées, phase = "done" (la vivacité des gestes est confirmée ; le test de reflet
    d'écran antispoof.py doit ensuite aussi être validé avant FaceNet).

    Anti faux-échecs :
    - Pas d'échec définitif ni de blocage : si le temps d'une étape est écoulé, seule CETTE étape
      redémarre (message "Temps ecoule"), les étapes déjà validées restent validées.
    - Le chronomètre ne tourne que lorsqu'un seul visage est visible.
    - Se tromper de sens pour une rotation n'est pas une erreur : on attend le bon sens.
    - Rotation : angle lissé (médiane des 3 dernières images) et tenu sur `hold_frames` images,
      donc un seul pic de mesure ne valide jamais une rotation.
    - Clignement : l'ouverture des yeux de référence est RE-calibrée juste avant l'étape (la
      personne vient de tourner la tête : lumière et pose ont changé), de face uniquement.
    - Clignement : seuil adaptatif à la personne, yeux ignorés si la tête n'est pas de face,
      yeux fermés trop longtemps = pas un clignement.
    - Directions de l'image affichée (miroir) : "droite" = droite de l'écran.

    Phases : "wait" (calibrage de face) -> "gauche" -> "droite" -> "clignement" -> "done".
    """

    def __init__(self, steps=("gauche", "droite", "clignement"),
                 blink_timeout=10.0, turn_timeout=10.0,
                 calib_frames=10, recalib_frames=6, recalib_timeout=15.0,
                 close_ratio=0.75, open_ratio=0.88,
                 max_closed_seconds=1.5, blink_max_yaw=0.30,
                 turn_threshold=0.22, frontal_threshold=0.18, hold_frames=2, yaw_smooth=3,
                 randomize=True, rng=None):
        self.steps = list(steps)
        self.randomize = randomize                 # ordre des 3 actions tiré au hasard
        self._rng = rng or random.SystemRandom()
        self.blink_timeout, self.turn_timeout = blink_timeout, turn_timeout
        self.calib_frames, self.hold_frames = calib_frames, hold_frames
        self.recalib_frames, self.recalib_timeout = recalib_frames, recalib_timeout
        self.close_ratio, self.open_ratio = close_ratio, open_ratio
        self.max_closed_seconds, self.blink_max_yaw = max_closed_seconds, blink_max_yaw
        self.turn_threshold, self.frontal_threshold = turn_threshold, frontal_threshold
        self.phase = "wait"
        self.idx = 0                 # étape en cours
        self.done_steps = []         # étapes validées, dans l'ordre
        self.notice = ""             # message court ("Temps ecoule, reessayez")
        self.retries = 0             # nombre de redémarrages d'étape (information)
        self.baseline = None         # ouverture moyenne des yeux (calibrée sur la personne)
        self._sigma = 0.0            # bruit de mesure de l'ouverture (calibrage)
        self._samples = []
        self._calibrating = False    # re-calibrage des yeux au début de l'étape clignement
        self._yaws = deque(maxlen=yaw_smooth)
        self._closed_since = None
        self._closure_invalid = False   # yeux restés fermés trop longtemps : ce n'est pas un clignement
        self._closed_frames = 0         # images consécutives yeux fermés
        self._closed_min = 1.0          # ouverture minimale pendant la fermeture
        self._turn_count = 0
        self._t0 = None
        self._last = None

    # --- état exposé à l'affichage -------------------------------------------------
    @property
    def blink_done(self) -> bool:
        return "clignement" in self.done_steps

    @property
    def left_done(self) -> bool:
        return "gauche" in self.done_steps

    @property
    def right_done(self) -> bool:
        return "droite" in self.done_steps

    @property
    def turn_done(self) -> bool:
        return self.left_done and self.right_done

    @property
    def instruction(self) -> str:
        if self.phase == "wait":
            return "Placez-vous de face devant la camera"
        if self.phase == "done":
            return "Verification reussie"
        n, i = len(self.steps), self.idx + 1
        if self.phase == "gauche":
            return f"Etape {i}/{n} : tournez la tete a GAUCHE <<"
        if self.phase == "droite":
            return f"Etape {i}/{n} : tournez la tete a DROITE >>"
        return f"Etape {i}/{n} : regardez la camera et CLIGNEZ DES YEUX"

    # --- transitions ---------------------------------------------------------------
    def _reset_step_state(self):
        self._closed_since, self._closed_frames, self._closed_min = None, 0, 1.0
        self._closure_invalid = False
        self._turn_count = 0
        self._yaws.clear()
        if self.phase == "clignement":
            self._calibrating, self._samples = True, []

    def _enter_step(self, now):
        self.phase = self.steps[self.idx]
        self._t0, self.notice = now, ""
        self._reset_step_state()

    def _advance(self, now):
        self.done_steps.append(self.phase)
        self.idx += 1
        if self.idx >= len(self.steps):
            self.phase, self.notice = "done", ""
        else:
            self._enter_step(now)

    def _restart_step(self, now, why):
        self._t0 = now
        self._reset_step_state()
        self.retries += 1
        self.notice = why

    # --- boucle principale ---------------------------------------------------------
    def update(self, ear: float, yaw: float, face_ok: bool, now: float = None) -> str:
        """À appeler à chaque image. ear = mesh_ear(), yaw = mesh_yaw(), face_ok = 1 seul visage."""
        now = time.time() if now is None else now
        dt = 0.0 if self._last is None else max(0.0, now - self._last)
        self._last = now
        if self.phase == "done":
            return self.phase

        if self.phase == "wait":
            if face_ok and abs(yaw) < self.frontal_threshold and ear > 0.12:
                self._samples.append(ear)
            else:
                self._samples = []
            if len(self._samples) >= self.calib_frames:
                self.baseline = float(np.median(self._samples))
                self._sigma = float(np.std(self._samples))
                self.idx = 0
                if self.randomize:                 # ordre généré APRÈS le démarrage de la vérification
                    self._rng.shuffle(self.steps)
                self._enter_step(now)
            return self.phase

        if not face_ok:                       # le temps est suspendu tant que le visage manque
            self._t0 += dt
            self._closed_since, self._closed_frames, self._closed_min = None, 0, 1.0
            self._yaws.clear()
            self._turn_count = 0
            return self.phase

        if self.phase == "clignement":
            timeout = self.recalib_timeout if self._calibrating else self.blink_timeout
        else:
            timeout = self.turn_timeout
        if now - self._t0 > timeout:
            self._restart_step(now, "Temps ecoule, reessayez")
            return self.phase

        if self.phase == "clignement":
            return self._update_blink(ear, yaw, now)
        return self._update_turn(yaw, now)

    def _update_turn(self, yaw, now):
        """Rotation : le mauvais sens n'est pas pénalisé, on attend simplement le bon sens."""
        self._yaws.append(yaw)
        smooth = float(np.median(self._yaws))
        target = 1.0 if self.phase == "droite" else -1.0
        if smooth * target > self.turn_threshold:
            self._turn_count += 1
        else:
            self._turn_count = 0
        if self._turn_count >= self.hold_frames:
            self._advance(now)
        return self.phase

    def _update_blink(self, ear, yaw, now):
        # 0) re-calibrage de l'ouverture des yeux, de face, juste après les rotations
        if self._calibrating:
            if abs(yaw) < self.frontal_threshold and ear > 0.12:
                self._samples.append(ear)
            else:
                self._samples = []
            if len(self._samples) >= self.recalib_frames:
                self.baseline = float(np.median(self._samples))
                self._sigma = float(np.std(self._samples))
                self._calibrating = False
                self._t0 = now                 # le chronomètre du clignement démarre ici
            return self.phase

        if abs(yaw) > self.blink_max_yaw:              # on ignore les yeux si la tête bouge
            self._closed_since, self._closed_frames, self._closed_min = None, 0, 1.0
            return self.phase
        # seuil de fermeture adaptatif : au moins (1-close_ratio) de baisse ET 5x le bruit mesuré
        drop = min(max((1.0 - self.close_ratio) * self.baseline, 5.0 * self._sigma),
                   0.5 * self.baseline)
        if ear < self.baseline - drop:                 # yeux fermés
            self._closed_frames += 1
            self._closed_min = min(self._closed_min, ear)
            if self._closure_invalid:
                pass
            elif self._closed_since is None:
                self._closed_since = now
            elif now - self._closed_since > self.max_closed_seconds:
                self._closed_since = None              # fermés trop longtemps : pas un clignement
                self._closure_invalid = True
        elif ear >= self.baseline * self.open_ratio:   # yeux rouverts
            if self._closure_invalid:
                self._closure_invalid = False          # réouverture ignorée
                self._closed_frames, self._closed_min = 0, 1.0
            elif self._closed_since is not None:       # fermés puis rouverts = clignement
                # validé si >= 2 images fermées, ou 1 seule image mais très profonde (anti-bruit)
                if self._closed_frames >= 2 or self._closed_min < 0.5 * self.baseline:
                    self._advance(now)
                    return self.phase
                self._closed_since, self._closed_frames, self._closed_min = None, 0, 1.0
            else:                                       # suivi lent de l'ouverture normale
                self.baseline = 0.97 * self.baseline + 0.03 * ear
        return self.phase