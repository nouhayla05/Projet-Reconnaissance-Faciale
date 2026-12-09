"""Composants visuels modernes (coins arrondis, dégradés, ombres douces) dessinés avec Pillow.

Tkinter ne sait pas dessiner de coins arrondis ni de dégradés : chaque composant fabrique donc une
petite image (anti-crénelée) et la pose dans un Canvas. Les images sont mises en cache.

    StyledButton   bouton arrondi à dégradé (survol, appui, désactivé) ; accepte les mêmes
                   arguments que ttk.Button (text, command, style="Primary.TButton", state)
    Tabs           onglets arrondis (la méthode add(frame, text=...) imite ttk.Notebook)
    Card           carte arrondie avec bordure fine et ombre douce ; le contenu va dans card.body
    Banner         bandeau de résultat arrondi (texte + couleur modifiables)
    Badge          pastille d'état arrondie
    BrandPanel     bloc de marque à dégradé (haut de la barre latérale)

Aucun de ces composants ne change le comportement de l'application : ils remplacent seulement
l'apparence de widgets qui existaient déjà.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter

from theme import BG, BORDER, BUTTON_KINDS, CARD, FF, FF_B, INK, MUTED, SOFT, mix

_SS = 3                                   # suréchantillonnage pour des bords lisses
_LANCZOS = Image.Resampling.LANCZOS
_CACHE: dict = {}


# ------------------------------------------------------------------------------ dessin (Pillow)
def _rgb(color: str):
    return ImageColor.getrgb(color)[:3]


def gradient_image(w: int, h: int, c1: str, c2: str, horizontal: bool = True) -> Image.Image:
    n = max(w if horizontal else h, 1)
    a, b = _rgb(c1), _rgb(c2)
    pixels = [tuple(round(a[k] + (b[k] - a[k]) * i / max(n - 1, 1)) for k in range(3)) for i in range(n)]
    strip = Image.new("RGB", (n, 1) if horizontal else (1, n))
    strip.putdata(pixels)
    return strip.resize((max(w, 1), max(h, 1)))


def _mask(w: int, h: int, box, radius: float) -> Image.Image:
    big = Image.new("L", (w * _SS, h * _SS), 0)
    ImageDraw.Draw(big).rounded_rectangle(
        (box[0] * _SS, box[1] * _SS, box[2] * _SS - 1, box[3] * _SS - 1), radius=radius * _SS, fill=255)
    return big.resize((w, h), _LANCZOS)


def surface(w: int, h: int, *, radius: float, bg: str, fill: str = None, gradient=None,
            horizontal: bool = True, border: str = None, shadow=None, margin: int = 0) -> Image.Image:
    """Rectangle arrondi (uni ou en dégradé), avec bordure fine et ombre douce facultatives.
    shadow = (couleur, opacité 0-1, flou, décalage vertical). `margin` réserve la place de l'ombre."""
    w, h = max(int(w), 2), max(int(h), 2)
    key = ("surface", w, h, radius, bg, fill, gradient, horizontal, border, shadow, margin)
    if key in _CACHE:
        return _CACHE[key]
    img = Image.new("RGB", (w, h), _rgb(bg))
    box = (margin, margin, w - margin, h - margin)
    radius = max(0, min(radius, (box[2] - box[0]) / 2, (box[3] - box[1]) / 2))
    if shadow:
        color, alpha, blur, dy = shadow
        sm = Image.new("L", (w, h), 0)
        ImageDraw.Draw(sm).rounded_rectangle((box[0], box[1] + dy, box[2] - 1, box[3] - 1 + dy),
                                             radius=radius, fill=255)
        sm = sm.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * alpha))
        img.paste(Image.new("RGB", (w, h), _rgb(color)), (0, 0), sm)
    body = gradient_image(w, h, gradient[0], gradient[1], horizontal) if gradient else Image.new("RGB", (w, h), _rgb(fill))
    img.paste(body, (0, 0), _mask(w, h, box, radius))
    if border:
        outer = _mask(w, h, box, radius)
        inner = _mask(w, h, (box[0] + 1, box[1] + 1, box[2] - 1, box[3] - 1), max(radius - 1, 0))
        img.paste(Image.new("RGB", (w, h), _rgb(border)), (0, 0), ImageChops.subtract(outer, inner))
    if len(_CACHE) > 300:
        _CACHE.clear()
    _CACHE[key] = img
    return img


def _photo(img: Image.Image):
    from PIL import ImageTk                # importé ici : nécessite Tkinter
    return ImageTk.PhotoImage(img)


def _bg_of(widget, default: str = BG) -> str:
    try:
        return str(widget.cget("bg"))
    except (tk.TclError, AttributeError):
        return default


# ------------------------------------------------------------------------------ boutons
_STYLE_KIND = {"Primary.TButton": "primary", "Success.TButton": "success", "Danger.TButton": "danger",
               "Accent.TButton": "accent", "Light.TButton": "soft", "TButton": "soft"}
_OFF_GRADIENT, _OFF_FG, _OFF_BORDER = ("#E9ECF5", "#E1E5F1"), "#9AA3BA", "#DCE0EC"


class StyledButton(tk.Canvas):
    """Bouton arrondi à dégradé. Même usage que ttk.Button : pack/grid, configure(state=, text=)."""

    def __init__(self, master, text: str = "", command=None, style: str = "TButton", state: str = "normal",
                 font=None, width: int = None, height: int = None, padx: int = 20, radius: int = 12,
                 bg: str = None, kind: str = None):
        self._kind = kind or _STYLE_KIND.get(style, "soft")
        self._font = tkfont.Font(font=font or (FF_B, 10))
        self._text, self._command, self._state, self._radius = text, command, state, radius
        self._bgc = bg or _bg_of(master)
        w = width or self._font.measure(text) + 2 * padx
        h = height or self._font.metrics("linespace") + 22
        super().__init__(master, width=w, height=h, bg=self._bgc, highlightthickness=0, bd=0, takefocus=1,
                         cursor="hand2" if state != "disabled" else "arrow")
        self._size, self._hover, self._pressed, self._photo, self._txt = (w, h), False, False, None, None
        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Return>", lambda e: self._invoke())
        self.bind("<space>", lambda e: self._invoke())
        self._draw()

    # --- API compatible ttk.Button
    def configure(self, cnf=None, **kw):
        kw = dict(cnf or {}, **kw)
        full_redraw = text_changed = False
        if "state" in kw:
            self._state = kw.pop("state")
            super().configure(cursor="hand2" if self._state != "disabled" else "arrow")
            full_redraw = True
        if "style" in kw:
            self._kind = _STYLE_KIND.get(kw.pop("style"), "soft")
            full_redraw = True
        if "kind" in kw:
            self._kind = kw.pop("kind")
            full_redraw = True
        if "command" in kw:
            self._command = kw.pop("command")
        if "text" in kw:
            self._text = kw.pop("text")
            text_changed = True
        if kw:
            super().configure(**kw)
        if full_redraw:
            self._draw()
        elif text_changed:
            if self._txt is not None:
                self.itemconfigure(self._txt, text=self._text)      # texte seul : pas de nouveau dessin
            else:
                self._draw()

    config = configure

    def invoke(self):
        self._invoke()

    # --- dessin
    def _visual(self) -> str:
        if self._state == "disabled":
            return "disabled"
        return "pressed" if self._pressed else ("hover" if self._hover else "normal")

    def _draw(self):
        w, h = self._size
        if w < 4 or h < 4:
            return
        spec, vis = BUTTON_KINDS[self._kind], self._visual()
        if vis == "disabled":
            grad, fg, border = _OFF_GRADIENT, _OFF_FG, _OFF_BORDER
        else:
            grad, fg, border = spec["grad"], spec["fg"], spec["border"]
            if vis in ("hover", "pressed"):
                target, amount = ("#1E2A55", 0.10 if vis == "hover" else 0.20) if border is None \
                    else ("#8E9CE0", 0.22 if vis == "hover" else 0.38)
                grad = tuple(mix(c, target, amount) for c in grad)
        img = surface(w, h, radius=self._radius, bg=self._bgc, gradient=grad, border=border)
        self._photo = _photo(img)
        self.delete("all")
        self.create_image(0, 0, image=self._photo, anchor="nw")
        self._txt = self.create_text(w // 2, h // 2 + (1 if vis == "pressed" else 0), text=self._text,
                                     fill=fg, font=self._font)

    # --- événements
    def _on_configure(self, event):
        if (event.width, event.height) != self._size and event.width > 4:
            self._size = (event.width, event.height)
            self._draw()

    def _on_enter(self, _e):
        if self._state != "disabled":
            self._hover = True
            self._draw()

    def _on_leave(self, _e):
        if self._hover or self._pressed:
            self._hover = self._pressed = False
            self._draw()

    def _on_press(self, _e):
        if self._state != "disabled":
            self._pressed = True
            self.focus_set()
            self._draw()

    def _on_release(self, e):
        was_pressed, self._pressed = self._pressed, False
        self._draw()
        if was_pressed and 0 <= e.x < self._size[0] and 0 <= e.y < self._size[1]:
            self._invoke()

    def _invoke(self):
        if self._command is not None and self._state != "disabled":
            self._command()


# ------------------------------------------------------------------------------ onglets
class Tabs(tk.Frame):
    """Onglets arrondis. Les frames sont créés avec ce widget comme parent, puis enregistrés avec
    add(frame, text=...) : même usage que ttk.Notebook.add."""

    def __init__(self, master, bg: str = None):
        super().__init__(master, bg=bg or _bg_of(master))
        self._bar = tk.Frame(self, bg=self.cget("bg"))
        self._bar.pack(fill="x", pady=(0, 10))
        self._items: list = []

    def add(self, frame, text: str = ""):
        index = len(self._items)
        button = StyledButton(self._bar, text=text, style="TButton", padx=24, radius=14,
                              bg=self.cget("bg"), command=lambda i=index: self.select(i))
        button.pack(side="left", padx=(0, 8))
        self._items.append((button, frame))
        if index == 0:
            self.select(0)

    def select(self, index: int):
        for i, (button, frame) in enumerate(self._items):
            button.configure(style="Primary.TButton" if i == index else "TButton")
            if i == index:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()


# ------------------------------------------------------------------------------ cartes
class Card(tk.Frame):
    """Carte arrondie, bordure fine, ombre douce. Placer le contenu dans `card.body`.

    L'image de fond est un Canvas placé derrière le contenu ; la taille de la carte vient du
    contenu (pack), donc la carte s'adapte comme un Frame ordinaire."""

    SHADOW = ("#2A3A78", 0.17, 5, 3)

    def __init__(self, master, *, fill: str = CARD, border: str = BORDER, pad: int = 12, radius: int = 14,
                 margin: int = 9, shadow: bool = True, bg: str = None):
        self._bgc = bg or _bg_of(master)
        super().__init__(master, bg=self._bgc)
        self._fill, self._border, self._radius, self._margin = fill, border, radius, margin
        self._shadow = self.SHADOW if shadow else None
        self._canvas = tk.Canvas(self, bg=self._bgc, highlightthickness=0, bd=0)
        self._canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=fill)
        self.body.pack(fill="both", expand=True, padx=margin + pad, pady=margin + pad)
        self._size, self._job, self._photo = (0, 0), None, None
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event):
        if (event.width, event.height) != self._size:
            self._size = (event.width, event.height)
            if self._job is not None:
                self.after_cancel(self._job)
            self._job = self.after(25, self._render)

    def _render(self):
        self._job = None
        w, h = self._size
        if w < 10 or h < 10:
            return
        img = surface(w, h, radius=self._radius, bg=self._bgc, fill=self._fill, border=self._border,
                      shadow=self._shadow, margin=self._margin)
        self._photo = _photo(img)
        self._canvas.delete("all")
        self._canvas.create_image(0, 0, image=self._photo, anchor="nw")


# ------------------------------------------------------------------------------ bandeau et pastille
class Banner(tk.Canvas):
    """Bandeau de résultat arrondi : set(texte, couleur_du_texte, couleur_de_fond)."""

    def __init__(self, master, height: int = 96, radius: int = 14, font=None, bg: str = None):
        self._bgc = bg or _bg_of(master)
        super().__init__(master, height=height, bg=self._bgc, highlightthickness=0, bd=0)
        self._font, self._radius = font or (FF_B, 16), radius
        self._text, self._fg, self._fill, self._size, self._photo = "", INK, SOFT, (1, height), None
        self.bind("<Configure>", self._on_configure)

    def set(self, text: str, fg: str, fill: str):
        self._text, self._fg, self._fill = text, fg, fill
        self._draw()

    def _on_configure(self, event):
        if (event.width, event.height) != self._size:
            self._size = (event.width, event.height)
            self._draw()

    def _draw(self):
        w, h = self._size
        if w < 8:
            return
        img = surface(w, h, radius=self._radius, bg=self._bgc, fill=self._fill,
                      border=mix(self._fill, "#5267B8", 0.18))
        self._photo = _photo(img)
        self.delete("all")
        self.create_image(0, 0, image=self._photo, anchor="nw")
        self.create_text(w // 2, h // 2, text=self._text, fill=self._fg, font=self._font,
                         width=max(w - 48, 60), justify="center")


class Badge(tk.Canvas):
    """Pastille d'état arrondie : set(texte, couleur_du_texte, couleur_de_fond)."""

    def __init__(self, master, font=None, bg: str = None):
        self._bgc = bg or _bg_of(master)
        self._font = tkfont.Font(font=font or (FF_B, 10))
        super().__init__(master, width=60, height=28, bg=self._bgc, highlightthickness=0, bd=0)
        self._photo = None

    def set(self, text: str, fg: str, fill: str):
        w, h = self._font.measure(text) + 30, 28
        self.configure(width=w, height=h)
        self._photo = _photo(surface(w, h, radius=14, bg=self._bgc, fill=fill))
        self.delete("all")
        self.create_image(0, 0, image=self._photo, anchor="nw")
        self.create_text(w // 2, h // 2, text=text, fill=fg, font=self._font)


class BrandPanel(tk.Canvas):
    """Bloc de marque à dégradé horizontal (haut de la barre latérale)."""

    def __init__(self, master, title: str, subtitle: str, height: int = 120, colors=("#4A62B8", "#7866B5")):
        super().__init__(master, height=height, highlightthickness=0, bd=0, bg=colors[0])
        self._title, self._subtitle, self._colors, self._photo = title, subtitle, colors, None
        self.bind("<Configure>", self._draw)

    def _draw(self, event):
        w, h = max(event.width, 2), max(event.height, 2)
        self._photo = _photo(gradient_image(w, h, self._colors[0], self._colors[1]))
        self.delete("all")
        self.create_image(0, 0, image=self._photo, anchor="nw")
        self.create_text(22, h * 0.40, text=self._title, anchor="w", fill="#FFFFFF", font=(FF_B, 16),
                         width=w - 44)
        self.create_text(22, h * 0.72, text=self._subtitle, anchor="w", fill="#E4E8FA", font=(FF, 10))
