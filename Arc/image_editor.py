#!/usr/bin/env python3
"""
Éditeur d'image SIMPLE (tkinter) pour le point de validation avant envoi cloud :
l'utilisateur peut CAVIARDER (rectangle noir) ou ANNOTER (rectangle + libellé)
à la souris, avec UNDO, puis valider ou annuler.

Utilisé quand la couche de confidentialité demande une revue manuelle, ou
simplement quand l'utilisateur veut masquer/annoter lui-même avant l'envoi.

    edit_image(master, "capture.png")   # -> chemin sauvé, ou None si annulé
    python image_editor.py capture.png   # test standalone
"""

import tkinter as tk
from pathlib import Path
from tkinter import ttk, simpledialog

from PIL import Image, ImageDraw, ImageTk

MAX_W, MAX_H = 1200, 750   # taille d'affichage max (pleine résolution conservée)
UNDO_MAX = 20


class ImageEditor(tk.Toplevel):
    def __init__(self, master, image_path: str, out_path: str = None):
        super().__init__(master)
        self.title("Confidentialité — caviarder / annoter avant envoi")
        self.image_path = image_path
        self.out_path = out_path or str(
            Path(image_path).with_name(Path(image_path).stem + "_edited.png"))
        self.result = None

        self.img = Image.open(image_path).convert("RGB")   # pleine résolution
        self.scale = min(MAX_W / self.img.width, MAX_H / self.img.height, 1.0)
        self._history = []                                 # pile d'annulation (copies PIL)

        self.mode = tk.StringVar(value="redact")
        bar = ttk.Frame(self, padding=6); bar.pack(fill="x")
        ttk.Radiobutton(bar, text="⬛ Caviarder", value="redact", variable=self.mode).pack(side="left")
        ttk.Radiobutton(bar, text="🖍️ Annoter", value="annotate", variable=self.mode).pack(side="left", padx=(8, 0))
        self.btn_undo = ttk.Button(bar, text="↶ Annuler (Ctrl+Z)", command=self._undo, state="disabled")
        self.btn_undo.pack(side="left", padx=12)
        ttk.Button(bar, text="Fermer sans envoyer", command=self._cancel).pack(side="right")
        ttk.Button(bar, text="✓ Valider", command=self._validate).pack(side="right", padx=4)

        self.canvas = tk.Canvas(self, cursor="crosshair", highlightthickness=0)
        self.canvas.pack(padx=6, pady=6)
        self._img_id = None
        self._redraw()
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.bind("<Control-z>", lambda e: self._undo())
        self._start = None
        self._rect_id = None

        self.transient(master); self.grab_set()

    def _redraw(self):
        """Régénère l'aperçu à l'échelle depuis l'image pleine résolution."""
        w, h = int(self.img.width * self.scale), int(self.img.height * self.scale)
        self._disp = self.img.resize((w, h))
        self._tk = ImageTk.PhotoImage(self._disp)
        self.canvas.config(width=w, height=h)
        if self._img_id is None:
            self._img_id = self.canvas.create_image(0, 0, anchor="nw", image=self._tk)
        else:
            self.canvas.itemconfig(self._img_id, image=self._tk)

    def _push_undo(self):
        self._history.append(self.img.copy())
        if len(self._history) > UNDO_MAX:
            self._history.pop(0)
        self.btn_undo.config(state="normal")

    def _undo(self):
        if not self._history:
            return
        self.img = self._history.pop()
        self.draw = ImageDraw.Draw(self.img)
        if not self._history:
            self.btn_undo.config(state="disabled")
        self._redraw()

    def _press(self, e):
        self._start = (e.x, e.y)
        self._rect_id = self.canvas.create_rectangle(e.x, e.y, e.x, e.y, outline="red", width=2)

    def _motion(self, e):
        if self._rect_id:
            self.canvas.coords(self._rect_id, self._start[0], self._start[1], e.x, e.y)

    def _release(self, e):
        if not self._start:
            return
        (x0, y0), (x1, y1) = self._start, (e.x, e.y)
        self._start = None
        if self._rect_id:
            self.canvas.delete(self._rect_id); self._rect_id = None
        if abs(x1 - x0) < 4 or abs(y1 - y0) < 4:
            return
        s = self.scale
        bx = [min(x0, x1) / s, min(y0, y1) / s, max(x0, x1) / s, max(y0, y1) / s]
        self._push_undo()                       # état AVANT l'édition (pour reculer)
        draw = ImageDraw.Draw(self.img)
        if self.mode.get() == "redact":
            draw.rectangle(bx, fill="black")
        else:
            label = simpledialog.askstring("Annotation", "Libellé :", parent=self) or ""
            draw.rectangle(bx, outline="red", width=3)
            if label:
                draw.text((bx[0], max(0, bx[1] - 14)), label, fill="red")
        self._redraw()

    def _validate(self):
        self.img.save(self.out_path)
        self.result = self.out_path
        self.grab_release(); self.destroy()

    def _cancel(self):
        self.result = None
        self.grab_release(); self.destroy()


def edit_image(master, image_path: str, out_path: str = None):
    """Ouvre l'éditeur en modal et renvoie le chemin sauvé (ou None si annulé)."""
    ed = ImageEditor(master, image_path, out_path)
    master.wait_window(ed)
    return ed.result


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python image_editor.py <image>")
        raise SystemExit(1)
    root = tk.Tk(); root.withdraw()
    print("Résultat :", edit_image(root, sys.argv[1]))
    root.destroy()
