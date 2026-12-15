"""Session d'authentification pour l'interface graphique (AUCUNE fenêtre ici).

Ce module reprend, étape par étape, la logique de `live_auth.main()` :
    3 actions aléatoires -> contrôle de la lumière -> reflet d'écran anti-rejeu
    -> MTCNN + FaceNet -> décision finale (PRESENT / NON RECONNU / REJETE)

Il RÉUTILISE vos modules existants sans les modifier (live_auth, liveness, antispoof,
detector, embedder, similarity). La différence : au lieu de dessiner du texte dans une
fenêtre OpenCV, il renvoie un objet `Status` que l'interface affiche comme elle veut.

Pièces principales :
    Engine        modèles lourds + bibliothèque d'embeddings (chargés une seule fois)
    AuthSession   machine à états : process_frame(image) -> (image annotée, Status)
    CameraWorker  thread qui lit la webcam et appelle AuthSession (l'interface ne gèle pas)
"""
from __future__ import annotations

import os
import queue
import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

import live_auth as la  # constantes et fonctions du module existant (non modifié)
from antispoof import FlashChallenge, final_decision, lighting_quality
from detector import FaceDetector
from embedder import FaceEmbedder
from liveness import LivenessChallenge, mesh_ear, mesh_yaw
from similarity import cosine_distance

STEP_LABELS = {"gauche": "Tourner la tête à GAUCHE",
               "droite": "Tourner la tête à DROITE",
               "clignement": "Cligner des yeux"}

# Messages des modules existants (sans accents) -> version affichée à l'écran.
_FR = {
    "Visage non detecte": "Visage non détecté",
    "Rapprochez-vous de la camera (30-60 cm)": "Rapprochez-vous de la caméra (30-60 cm)",
    "Visage trop pres du bord : centrez-vous": "Visage trop près du bord : centrez-vous",
    "Trop sombre : ajoutez de la lumiere devant vous": "Trop sombre : ajoutez de la lumière devant vous",
    "Trop clair / contre-jour : evitez la lumiere directe sur le visage":
        "Trop clair / contre-jour : évitez la lumière directe sur le visage",
    "ecran a la luminosite maximale, rapprochez-vous (30-60 cm), evitez la lumiere directe":
        "écran à la luminosité maximale, rapprochez-vous (30-60 cm), évitez la lumière directe",
    "restez immobile et regardez la camera pendant les flashs":
        "restez immobile et regardez la caméra pendant les flashs",
    "aucune image exploitable": "aucune image exploitable",
    "visage perdu pendant le test": "visage perdu pendant le test",
    "reflet trop faible ou absent (ecran, video ou lumiere trop forte)":
        "reflet trop faible ou absent (écran, vidéo ou lumière trop forte)",
    "reflet incoherent avec la sequence emise": "reflet incohérent avec la séquence émise",
    "absente de la base": "absente de la base",
    "ambigue entre deux etudiants": "ambiguë entre deux étudiants",
    "Temps ecoule, reessayez": "Temps écoulé, réessayez",
}


def _tr(text: str) -> str:
    return _FR.get(text, text)


# ----------------------------------------------------------------------------------------
# Données échangées avec l'interface
# ----------------------------------------------------------------------------------------
@dataclass
class AuthResult:
    status: str                        # "PRESENT" | "NON RECONNU" | "REJETE"
    student_id: Optional[str]
    distance: Optional[float]
    reason: str
    recognition_s: Optional[float]     # vivacité confirmée -> décision (objectif cahier : < 2 s)
    total_s: Optional[float]           # début du défi -> décision
    reflet_info: str = ""              # chiffres du test de reflet (utile pour calibrer le seuil)


@dataclass
class Status:
    stage: str                         # attente | actions | lumiere | reflet | identification | resultat | blocage
    title: str
    detail: str = ""
    level: str = "info"                # info | ok | warn | error
    steps: list = field(default_factory=list)   # [(texte, "ok" | "current" | "todo")]
    lockout_left: int = 0
    new_result: Optional[AuthResult] = None     # renseigné UNE seule fois, au moment du résultat


# ----------------------------------------------------------------------------------------
# Chargement des modèles et de la bibliothèque
# ----------------------------------------------------------------------------------------
def load_library(npz_path: str) -> dict:
    """Charge embeddings_database.npz : {id_etudiant: vecteur 512 normalisé}."""
    data = np.load(npz_path, allow_pickle=False)
    library = {}
    for sid in data.files:
        v = np.asarray(data[sid], dtype=np.float64).reshape(-1)
        if v.shape != (512,) or not np.isfinite(v).all():
            raise ValueError(f"Embedding invalide pour {sid} : forme {v.shape}")
        library[sid] = (v / (np.linalg.norm(v) + 1e-9)).astype(np.float32)
    return library


class Engine:
    """Modèles MTCNN + FaceNet et bibliothèque d'embeddings (à créer une seule fois)."""

    def __init__(self, npz_path: str, images_folder: str):
        self.detector = FaceDetector()
        self.embedder = FaceEmbedder()
        if os.path.isfile(npz_path):
            self.library = load_library(npz_path)
            self.library_source = os.path.basename(npz_path)
        else:  # repli : on reconstruit depuis les images d'inscription (plus lent)
            self.library = la.build_library(self.detector, self.embedder, images_folder)
            self.library_source = f"images de {images_folder}"
        if not self.library:
            raise RuntimeError("Bibliothèque vide : aucun étudiant enregistré.")
    def reload_library(self, npz_path: str):
            """Recharge la bibliothèque après un ajout ou une suppression d'étudiant."""
            if os.path.isfile(npz_path):
                self.library = load_library(npz_path)


# ----------------------------------------------------------------------------------------
# Machine à états (équivalent de la boucle de live_auth.main)
# ----------------------------------------------------------------------------------------
class AuthSession:
    def __init__(self, engine: Engine, mesh, threshold: float = None):
        self.engine, self.mesh = engine, mesh
        self.threshold = la.THRESHOLD if threshold is None else threshold
        self.margin = la.MATCH_MARGIN
        self.spoof_rejects = 0        # rejets anti-fraude consécutifs (blocage progressif)
        self.lockout_until = 0.0
        self.frame_i = 0
        self.last_box = None
        self.restart()

    # --- remise à zéro (ne touche pas au blocage anti-fraude) -----------------------------
    def restart(self):
        self.challenge = LivenessChallenge()
        self.start_face = None
        self.result: Optional[AuthResult] = None
        self.result_t = 0.0
        self._result_emitted = False
        self.identifying_since = None
        self.frontal_count = 0
        self.last_done = 0
        self.flash_until = 0.0
        self.reflet = None
        self.reflet_ok = None
        self.reflet_info = ""
        self.reflet_attempts = 0
        self.retry_msg = ("", 0.0)
        self.embs = []
        self.t_challenge = None   # début du défi
        self.t_alive = None       # vivacité confirmée

    def clear_lockout(self):
        """Action de l'enseignant : lève le blocage anti-fraude."""
        self.lockout_until, self.spoof_rejects = 0.0, 0

    # --- ce que l'interface doit afficher en plein écran pendant le reflet ----------------
    def flash_view(self):
        """None si pas de test de reflet ; sinon (couleur BGR ou None = noir, message)."""
        r = self.reflet
        if r is None or self.reflet_ok is not None or getattr(r, "_t0", None) is None:
            return None
        now = time.time()
        color = r.screen_bgr(now)
        if color is not None:
            return color, ""
        msg = "Préparation… ne bougez pas" if now < r._t0 else "Ne bougez pas — regardez la caméra"
        return None, msg

    # --- point d'entrée : une image de la webcam -------------------------------------------
    def process_frame(self, frame_bgr):
        frame = cv2.flip(frame_bgr, 1)                    # miroir : "droite" = droite de l'écran
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        self.frame_i += 1

        rgb.flags.writeable = False
        res = self.mesh.process(rgb)
        rgb.flags.writeable = True
        faces = res.multi_face_landmarks or []
        face_ok = len(faces) == 1
        ear = yaw = 0.0
        if face_ok:
            pts = np.array([[p.x * w, p.y * h] for p in faces[0].landmark])
            ear, yaw = mesh_ear(pts), mesh_yaw(pts)
            x1, y1, x2, y2 = pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()
            self.last_box = (int(x1), int(y1), int(x2), int(y2))
            cv2.rectangle(frame, self.last_box[:2], self.last_box[2:], (255, 200, 0), 2)
        self.ear, self.yaw = ear, yaw
        return frame, self._step(rgb, faces, face_ok, yaw)

    # --- étapes -------------------------------------------------------------------------
    def _step(self, rgb, faces, face_ok, yaw) -> Status:
        in_reflet = self.reflet is not None and self.reflet_ok is None
        if in_reflet:
            now = time.time()
            self.reflet.add_frame(now, rgb, self.last_box)
            if self.reflet.finished(now):
                self._finish_reflet()
                in_reflet = False
        if in_reflet:
            return Status("reflet", "Test anti-écran en cours",
                          "Restez immobile et regardez la caméra", "info", self._steps("running"))
        if self.result is not None:
            return self._result_status()
        now = time.time()
        if now < self.lockout_until:
            left = int(self.lockout_until - now) + 1
            return Status("blocage", "Vérification bloquée",
                          f"Anti-fraude : 3 échecs du test d'écran. Nouvel essai dans {left} s.",
                          "error", [], lockout_left=left)
        return self._run_challenge(rgb, faces, face_ok, yaw)

    def _run_challenge(self, rgb, faces, face_ok, yaw) -> Status:
        ch = self.challenge
        phase = ch.update(self.ear, yaw, face_ok)
        if phase != "wait" and self.t_challenge is None:
            self.t_challenge = time.time()
        if len(ch.done_steps) > self.last_done:           # une action vient d'être détectée
            self.last_done = len(ch.done_steps)
            self.flash_until = time.time() + 0.9
        if phase == "wait" and face_ok and abs(yaw) < ch.frontal_threshold and self.frame_i % 5 == 0:
            f, _, _, n = self.engine.detector.detect_with_landmarks(rgb)
            if f is not None and n == 1:
                self.start_face = f                       # visage de face avant le défi
        if phase != "done":
            return self._actions_status(faces, face_ok)
        return self._after_actions(rgb, face_ok)

    def _actions_status(self, faces, face_ok) -> Status:
        ch = self.challenge
        n, i = len(ch.steps), ch.idx + 1
        titles = {"wait": "Placez-vous de face devant la caméra",
                  "gauche": f"Étape {i}/{n} : tournez la tête à GAUCHE",
                  "droite": f"Étape {i}/{n} : tournez la tête à DROITE",
                  "clignement": f"Étape {i}/{n} : regardez la caméra et CLIGNEZ DES YEUX"}
        detail, level = "", "info"
        if time.time() < self.flash_until:
            detail, level = "Action détectée ! Étape suivante…", "ok"
        elif len(faces) > 1:
            detail, level = "Un seul visage devant la caméra", "warn"
        elif not face_ok:
            detail, level = "Visage non détecté : placez-vous dans le cadre", "warn"
        elif ch.notice:
            detail, level = _tr(ch.notice), "warn"
        stage = "attente" if ch.phase == "wait" else "actions"
        return Status(stage, titles[ch.phase], detail, level, self._steps("pending"))

    def _after_actions(self, rgb, face_ok) -> Status:
        now = time.time()
        if self.identifying_since is None:
            self.identifying_since = now
        self.frontal_count = self.frontal_count + 1 if (face_ok and abs(self.yaw) < 0.15) else 0

        if self.reflet is None:                           # lumière OK ? puis test anti-écran
            light_ok, light_msg = lighting_quality(rgb, self.last_box if face_ok else None)
            detail, level = "", "info"
            if now < self.retry_msg[1]:
                detail, level = self.retry_msg[0], "warn"
            elif not light_ok:
                detail, level = _tr(light_msg), "warn"
            elif self.frontal_count >= 3:
                self.reflet = FlashChallenge(min_resp=la.REFLET_MIN_RESP)   # séquence aléatoire tirée ICI
                self.reflet.start(now + la.REFLET_PREP_SECONDS)
            if self.reflet is None and now >= self.retry_msg[1] \
                    and now - self.identifying_since > la.FRONTAL_WAIT_MAX:
                self.restart()
                return self._wait_status()
            return Status("lumiere", "Actions validées — regardez la caméra de face, immobile",
                          detail, level, self._steps("pending"))

        # vivacité CONFIRMÉE (actions + reflet) : seulement maintenant, FaceNet
        if self.frontal_count >= 3:
            face, _, _, n = self.engine.detector.detect_with_landmarks(rgb)
            if face is not None and n == 1:
                self.embs.append(self.engine.embedder.embed(face))
        if len(self.embs) >= la.N_ID_FRAMES:
            self._decide()
            return self._result_status()
        if now - self.identifying_since > la.FRONTAL_WAIT_MAX:
            self.restart()
            return self._wait_status()
        return Status("identification", "Vivacité confirmée — identification…",
                      "Regardez la caméra de face", "ok", self._steps("ok"))

    def _finish_reflet(self):
        fr = self.reflet.evaluate()
        self.reflet_info = (f"reflet {fr.correct}/{fr.total} p={fr.p_value:.4f} "
                            f"rep={fr.mean_response * 100:.1f}% ret={fr.latency:.2f}s")
        if fr.passed:
            self.reflet_ok = True
            self.identifying_since, self.frontal_count, self.embs = time.time(), 0, []
            self.t_alive = time.time()
            return
        self.reflet = None
        self.reflet_attempts += 1
        if self.reflet_attempts >= la.MAX_REFLET_ATTEMPTS:   # vivacité NON confirmée -> jamais PRESENT
            self.spoof_rejects += 1
            lock = min(300, la.LOCKOUT_BASE_SECONDS * 2 ** (self.spoof_rejects - 1))
            self.lockout_until = time.time() + la.RESULT_SECONDS + lock
            self._set_result(AuthResult("REJETE", None, None, _tr(fr.reason), None,
                                        self._elapsed(self.t_challenge), self.reflet_info))
        else:                                                # nouvel essai guidé, nouvelle séquence
            self.retry_msg = (f"Essai {self.reflet_attempts}/{la.MAX_REFLET_ATTEMPTS} non concluant : "
                              f"{_tr(fr.hint)}", time.time() + 3.5)
            self.identifying_since, self.frontal_count = time.time(), 0

    def _decide(self):
        emb = np.mean([e / (np.linalg.norm(e) + 1e-9) for e in self.embs], axis=0)
        emb = emb / (np.linalg.norm(emb) + 1e-9)
        same = (self.start_face is None or
                cosine_distance(self.engine.embedder.embed(self.start_face), emb) < la.SAME_PERSON_MAX)
        student_id, dist, why = la.strict_identify(emb, self.engine.library, self.threshold, self.margin)
        status, who = final_decision(self.challenge.phase == "done", self.reflet_ok is True,
                                     same, student_id)
        self.spoof_rejects = 0                               # vivacité confirmée : compteur remis à 0
        if status == "PRESENT":
            reason = "personne réelle identifiée"
        else:
            reason = "visage différent pendant le défi" if not same else _tr(why)
        self._set_result(AuthResult(status, who, dist, reason, self._elapsed(self.t_alive),
                                    self._elapsed(self.t_challenge), self.reflet_info))

    # --- utilitaires --------------------------------------------------------------------
    @staticmethod
    def _elapsed(t0):
        return None if t0 is None else time.time() - t0

    def _set_result(self, r: AuthResult):
        self.result, self.result_t, self._result_emitted = r, time.time(), False

    def _result_status(self) -> Status:
        r, new = self.result, None
        if not self._result_emitted:
            new, self._result_emitted = r, True
        if r.status == "PRESENT":
            st = Status("resultat", f"PRÉSENT : {r.student_id}",
                        f"Personne réelle — distance {r.distance:.2f}", "ok")
        elif r.status == "NON RECONNU":
            st = Status("resultat", "NON RECONNU",
                        f"Personne réelle mais {r.reason} (distance {r.distance:.2f})", "error")
        else:
            st = Status("resultat", "REJETÉ : vivacité non confirmée", r.reason, "error")
        st.new_result = new
        if time.time() - self.result_t > la.RESULT_SECONDS:  # puis nouvel essai automatique
            self.restart()
        return st

    def _wait_status(self) -> Status:
        return Status("attente", "Placez-vous de face devant la caméra", "", "info", self._steps("pending"))

    def _steps(self, reflet_state: str) -> list:
        ch, out = self.challenge, []
        for i in range(len(ch.steps)):
            if i < len(ch.done_steps):
                out.append((f"{i + 1}. {STEP_LABELS[ch.done_steps[i]]}", "ok"))
            elif ch.phase in STEP_LABELS and i == ch.idx:
                out.append((f"{i + 1}. {STEP_LABELS[ch.phase]}", "current"))
            else:                                            # étapes à venir masquées (ordre aléatoire)
                out.append((f"{i + 1}. ???", "todo"))
        state = {"ok": "ok", "running": "current"}.get(reflet_state, "todo")
        out.append((f"{len(ch.steps) + 1}. Test anti-écran (reflet)", state))
        return out


# ----------------------------------------------------------------------------------------
# Thread webcam : l'interface reste fluide pendant que MTCNN / FaceNet travaillent
# ----------------------------------------------------------------------------------------
class CameraWorker(threading.Thread):
    def __init__(self, engine: Engine, camera_index: int = 0, threshold: float = None):
        super().__init__(daemon=True)
        self.engine, self.camera_index = engine, camera_index
        self.threshold = la.THRESHOLD if threshold is None else threshold
        self.session: Optional[AuthSession] = None
        self.events: "queue.Queue[AuthResult]" = queue.Queue()   # un AuthResult par résultat
        self.error = ""
        self._stop_evt = threading.Event()
        self._cmds: "queue.Queue[str]" = queue.Queue()
        self._lock = threading.Lock()
        self._latest = None
        self._seq = 0

    def stop(self):
        self._stop_evt.set()

    def send(self, cmd: str):                 # "restart" | "unlock"
        self._cmds.put(cmd)

    def latest(self):
        """(numéro de l'image, image BGR annotée, Status) ou None."""
        with self._lock:
            return self._latest

    def run(self):
        cap = mesh = None
        try:
            cap = cv2.VideoCapture(self.camera_index, cv2.CAP_DSHOW)
            if not cap.isOpened():
                cap = cv2.VideoCapture(self.camera_index)
            if not cap.isOpened():
                self.error = "Webcam introuvable. Vérifiez qu'elle est branchée et libre."
                return
            mesh = la.mp.solutions.face_mesh.FaceMesh(
                static_image_mode=False, max_num_faces=2,
                min_detection_confidence=0.5, min_tracking_confidence=0.5)
            self.session = AuthSession(self.engine, mesh, self.threshold)
            while not self._stop_evt.is_set():
                ok, frame = cap.read()
                if not ok:
                    self.error = "Lecture de la webcam impossible."
                    break
                while not self._cmds.empty():
                    cmd = self._cmds.get_nowait()
                    if cmd == "restart":
                        self.session.restart()
                    elif cmd == "unlock":
                        self.session.clear_lockout()
                self.session.threshold = self.threshold
                image, status = self.session.process_frame(frame)
                if status.new_result is not None:
                    self.events.put(status.new_result)
                with self._lock:
                    self._seq += 1
                    self._latest = (self._seq, image, status)
        except Exception as exc:                  # erreur inattendue : on la remonte à l'interface
            traceback.print_exc()
            self.error = f"{type(exc).__name__} : {exc}"
        finally:
            if cap is not None:
                cap.release()
            if mesh is not None:
                mesh.close()
