"""Anti-spoofing contre les attaques par REJEU (vidéo / photo affichée sur un écran).

Principe : défi de REFLET D'ÉCRAN (challenge-response lumineux).
  Pendant ~6 s, l'écran du PC émet une séquence ALÉATOIRE de flashs rouge / vert / bleu,
  tirée au moment du test (jamais connue à l'avance).
  - Un VRAI visage devant l'écran reçoit cette lumière : sa couleur change dans le même
    ordre que les flashs (la lumière de l'écran s'AJOUTE à la lumière ambiante).
  - Une VIDÉO affichée sur un téléphone / écran émet sa propre lumière, identique quoi que
    fasse notre écran, et ne peut pas contenir une séquence qui n'existait pas à
    l'enregistrement.

Décision STATISTIQUE (indépendante de la quantité de lumière ambiante) :
  Pour chaque flash on mesure la direction de variation de couleur du visage. Le score de la
  vraie séquence est comparé à celui des 3^8 = 6561 séquences possibles. Une source qui ne
  réagit pas à nos flashs (vidéo, écran, photo) obtient un rang uniforme : elle passe le test
  avec une probabilité <= `alpha` (0,2 %), quelle que soit la lumière. Un vrai visage, même
  faiblement éclairé par l'écran, retrouve la bonne séquence de façon cohérente.
  Une réponse minimale (`min_resp`, 1 %) évite d'accepter du bruit ou un faible reflet sur la
  vitre d'un téléphone.

Robustesse aux conditions d'éclairage / à la caméra :
  - mesure RELATIVE (visage vs anneau juste autour du visage) : l'exposition et la balance des
    blancs automatiques (gains multiplicatifs) s'annulent ;
  - retard de la caméra estimé automatiquement (0 à 0,3 s) sans utiliser la séquence ;
  - un nombre d'images variable par flash est accepté (webcam lente).

Limites : une photo IMPRIMÉE reflète aussi la lumière (elle est arrêtée par les défis de
mouvement : tourner la tête / cligner). Un deepfake généré en temps réel et synchronisé avec
l'écran, ou une vidéo sur écran très brillant et vitre très réfléchissante avec arrière-plan
nettement plus clair que le visage, ne sont pas garantis bloqués.
"""
import itertools
import random
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

CHANNEL_NAMES = ("rouge", "vert", "bleu")
FLASH_BGR = ((0, 0, 255), (0, 255, 0), (255, 0, 0))   # couleurs affichées par OpenCV (BGR)

HINTS = {
    "face_lost": "restez de face et immobile pendant les flashs",
    "weak": "ecran a la luminosite maximale, rapprochez-vous (30-60 cm), evitez la lumiere directe",
    "incoherent": "restez immobile et regardez la camera pendant les flashs",
}


@dataclass
class FlashResult:
    passed: bool
    correct: int          # flashs dont la couleur a été correctement retrouvée sur le visage
    total: int
    valid: int            # flashs avec assez d'images exploitables
    mean_response: float  # excès médian de la couleur émise sur les autres, visage - anneau (0.03 = 3 %)
    reason: str
    p_value: float = 1.0  # probabilité qu'une source NON réactive obtienne un aussi bon score
    latency: float = 0.0  # retard caméra estimé (s)
    kind: str = "ok"      # ok | face_lost | weak | incoherent
    hint: str = ""


@lru_cache(maxsize=4)
def _all_sequences(n):
    return np.array(list(itertools.product(range(3), repeat=n)), dtype=np.int8)


def _frame_stats(rgb, box, step=3, shrink=0.15, ring_pad=0.5):
    """Couleur moyenne (R,G,B) du visage et de l'ANNEAU autour du visage. None si inexploitable."""
    sub = rgb[::step, ::step]
    h, w = sub.shape[:2]
    x1, y1, x2, y2 = [v / step for v in box]
    bw, bh = x2 - x1, y2 - y1
    if bw < 4 or bh < 4:
        return None
    fx1, fx2 = int(max(0, x1 + shrink * bw)), int(min(w, x2 - shrink * bw))
    fy1, fy2 = int(max(0, y1 + shrink * bh)), int(min(h, y2 - shrink * bh))
    if fx2 - fx1 < 2 or fy2 - fy1 < 2:
        return None
    face = sub[fy1:fy2, fx1:fx2].reshape(-1, 3).mean(0)
    bx1, bx2, by1, by2 = int(max(0, x1)), int(min(w, x2)), int(max(0, y1)), int(min(h, y2))
    px1, px2 = int(max(0, x1 - ring_pad * bw)), int(min(w, x2 + ring_pad * bw))
    py1, py2 = int(max(0, y1 - ring_pad * bh)), int(min(h, y2 + ring_pad * bh))
    padded = sub[py1:py2, px1:px2].reshape(-1, 3)
    inner = sub[by1:by2, bx1:bx2].reshape(-1, 3)
    n_ring = padded.shape[0] - inner.shape[0]
    if n_ring >= max(30, 0.03 * h * w):               # anneau = surfaces voisines du visage
        ring = (padded.sum(0, dtype=np.float64) - inner.sum(0, dtype=np.float64)) / n_ring
    else:                                              # visage presque plein cadre : tout sauf le visage
        n_bg = h * w - inner.shape[0]
        if n_bg < 0.1 * h * w:
            return None
        ring = (sub.reshape(-1, 3).sum(0, dtype=np.float64) - inner.sum(0, dtype=np.float64)) / n_bg
    return face.astype(np.float64), ring


def lighting_quality(rgb, box, low=30.0, high=225.0, min_width=0.18):
    """Contrôle AVANT le test de reflet : (ok, message). Un visage trop sombre, trop clair
    (contre-jour, saturation) ou trop petit/loin donnerait un reflet inexploitable."""
    if box is None:
        return False, "Visage non detecte"
    if (box[2] - box[0]) < min_width * rgb.shape[1]:
        return False, "Rapprochez-vous de la camera (30-60 cm)"
    st = _frame_stats(rgb, box)
    if st is None:
        return False, "Visage trop pres du bord : centrez-vous"
    lum = 0.299 * st[0][0] + 0.587 * st[0][1] + 0.114 * st[0][2]
    if lum < low:
        return False, "Trop sombre : ajoutez de la lumiere devant vous"
    if lum > high:
        return False, "Trop clair / contre-jour : evitez la lumiere directe sur le visage"
    return True, ""


class FlashChallenge:
    """Séquence de flashs : pour chaque k, une fenêtre sombre (référence) puis une fenêtre
    colorée (flash). La séquence de couleurs est tirée à la création (SystemRandom)."""

    def __init__(self, n_flashes=8, on_s=0.35, off_s=0.35, tail_s=0.45, settle_s=0.08,
                 guard_s=0.04, min_frames=2, floor=8.0, alpha=0.002, min_resp=0.01,
                 eps=0.003, min_valid=None, latencies=None, rng=None):
        rng = rng or random.SystemRandom()
        while True:
            self.sequence = [rng.randrange(3) for _ in range(n_flashes)]
            if len(set(self.sequence)) >= 2:       # au moins deux couleurs différentes
                break
        self.n = n_flashes
        self.on_s, self.off_s, self.tail_s = on_s, off_s, tail_s
        self.settle_s, self.guard_s = settle_s, guard_s
        self.min_frames, self.floor = min_frames, floor
        self.alpha, self.min_resp, self.eps = alpha, min_resp, eps
        self.min_valid = n_flashes - 2 if min_valid is None else min_valid
        # retard caméra + affichage plausible : 0 à 0,30 s (au-delà d'une demi-période, le signe s'inverse)
        self.latencies = np.arange(0.0, 0.3001, 0.025) if latencies is None else np.asarray(latencies)
        self._t0 = None
        self._frames = []

    # --- chronologie -------------------------------------------------------------
    @property
    def duration(self) -> float:
        return self.n * (self.on_s + self.off_s)

    def start(self, now: float):
        """Démarre à l'instant `now` (peut être dans le futur : écran noir en attendant)."""
        self._t0 = now
        self._frames = []

    def finished(self, now: float) -> bool:
        """Fini quand la séquence ET la fin de latence caméra sont écoulées."""
        return self._t0 is not None and now - self._t0 >= self.duration + self.tail_s + 0.05

    def state(self, now: float):
        """("off"|"on"|"end", k) : ce que l'écran doit afficher maintenant."""
        t = now - self._t0
        if t < 0 or t >= self.duration:
            return "end", self.n - 1
        period = self.on_s + self.off_s
        k, r = int(t // period), t - int(t // period) * period
        return ("off", k) if r < self.off_s else ("on", k)

    def screen_bgr(self, now: float):
        """Couleur BGR à afficher plein écran, ou None (écran noir)."""
        kind, k = self.state(now)
        return FLASH_BGR[self.sequence[k]] if kind == "on" else None

    # --- acquisition -------------------------------------------------------------
    def add_stats(self, now: float, face, ring):
        t = now - self._t0
        if 0.0 <= t <= self.duration + self.tail_s:
            self._frames.append((t, np.asarray(face, float), np.asarray(ring, float)))

    def add_frame(self, now: float, rgb, box):
        """À appeler pour chaque image caméra pendant le défi (box = cadre du visage)."""
        if self._t0 is None or box is None:
            return
        stats = _frame_stats(rgb, box)
        if stats is not None:
            self.add_stats(now, *stats)

    # --- décision ----------------------------------------------------------------
    def _vectors(self, tau, T, F, R):
        """Pour chaque flash : variation relative de couleur (visage - anneau), chroma seule."""
        period = self.on_s + self.off_s
        d = np.zeros((self.n, 3))
        ok = np.zeros(self.n, bool)
        for k in range(self.n):
            t_off = k * period
            t_on = t_off + self.off_s
            mo = (T >= t_off + tau + self.settle_s) & (T <= t_off + tau + self.off_s - self.guard_s)
            mn = (T >= t_on + tau + self.settle_s) & (T <= t_on + tau + self.on_s - self.guard_s)
            if mo.sum() < self.min_frames or mn.sum() < self.min_frames:
                continue
            off_f, off_r = F[mo].mean(0), R[mo].mean(0)
            on_f, on_r = F[mn].mean(0), R[mn].mean(0)
            rel_f = (on_f - off_f) / np.maximum(off_f, self.floor)
            rel_r = (on_r - off_r) / np.maximum(off_r, self.floor)
            v = rel_f - rel_r
            d[k] = v - v.mean()                        # on garde la couleur, pas la luminosité
            ok[k] = True
        return d, ok

    def evaluate(self) -> FlashResult:
        n = self.n
        if not self._frames:
            return FlashResult(False, 0, n, 0, 0.0, "aucune image exploitable", kind="face_lost",
                               hint=HINTS["face_lost"])
        T = np.array([f[0] for f in self._frames])
        F = np.array([f[1] for f in self._frames])
        R = np.array([f[2] for f in self._frames])
        # Retard caméra : on retient l'alignement qui donne la plus forte réponse TOTALE,
        # sans utiliser la séquence (le test statistique reste donc valide).
        best = None
        for tau in self.latencies:
            d, ok = self._vectors(tau, T, F, R)
            m = float(np.linalg.norm(d, axis=1).sum())
            if best is None or m > best[0]:
                best = (m, float(tau), d, ok)
        _, tau, d, ok = best
        valid = int(ok.sum())
        seq = np.array(self.sequence)
        idx = np.arange(n)
        s = d / (np.linalg.norm(d, axis=1, keepdims=True) + self.eps)
        s_true = s[idx, seq].sum()
        s_all = s[idx[None, :], _all_sequences(n)].sum(1)
        p_value = float(np.mean(s_all >= s_true - 1e-9))   # rang de la vraie séquence parmi 3^n
        # excès de la couleur émise sur les deux autres (= d_c * 3/2) : lisible en % de variation
        resp = 1.5 * d[idx, seq][ok]
        med = float(np.median(resp)) if valid else 0.0
        correct = int(sum(1 for k in range(n) if ok[k] and int(np.argmax(d[k])) == seq[k]))
        passed = valid >= self.min_valid and p_value <= self.alpha and med >= self.min_resp
        if passed:
            kind, reason = "ok", "ok"
        elif valid < self.min_valid:
            kind, reason = "face_lost", "visage perdu pendant le test"
        elif med < self.min_resp:
            kind, reason = "weak", "reflet trop faible ou absent (ecran, video ou lumiere trop forte)"
        else:
            kind, reason = "incoherent", "reflet incoherent avec la sequence emise"
        return FlashResult(passed, correct, n, valid, med, reason, p_value, tau, kind,
                           "" if passed else HINTS[kind])

    # --- affichage ---------------------------------------------------------------
    def render(self, now: float, h: int, w: int):
        """Image plein écran à afficher : couleur du flash, ou noir + consigne."""
        import cv2
        color = self.screen_bgr(now)
        canvas = np.zeros((h, w, 3), np.uint8)
        if color is not None:
            canvas[:] = color
        else:
            msg = "Preparation... ne bougez pas" if now < self._t0 else "Ne bougez pas - regardez la camera"
            cv2.putText(canvas, msg, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        return canvas


def final_decision(actions_ok: bool, reflet_ok: bool, same_person: bool, student_id):
    """Décision finale. PRESENT n'est possible QUE si la vivacité est confirmée
    (3 actions validées ET reflet d'écran confirmé) ET que la personne est reconnue
    dans la base (student_id non None) ET identique à celle du début du défi.

    Retourne (statut, identifiant) avec statut dans {"PRESENT", "NON RECONNU", "REJETE"}.
    """
    if not (actions_ok and reflet_ok):
        return "REJETE", None
    if student_id is None or not same_person:
        return "NON RECONNU", None
    return "PRESENT", student_id