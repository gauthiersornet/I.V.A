#!/usr/bin/env python3
# ============================================================================
# I.V.A. — Intelligence Vocale Agentique
# Copyright (c) 2026 Gauthier Sornet
#
# Distribué sous Business Source License 1.1 — voir le fichier LICENSE.
# Usage libre pour un établissement de santé, pour son propre fonctionnement.
# Toute prestation, intégration ou revente par un tiers requiert une licence
# commerciale : gauthier.sornet@gmail.com
# Bascule automatique sous AGPL-3.0 le 2030-08-24.
# ============================================================================
"""La palette et le style — repris de la version archivée.

Ce fichier n'est pas de la décoration. Une interface sombre, dense et posée se
lit d'un coup d'œil pendant qu'on parle à quelqu'un d'autre ; un formulaire
clair aux réglages par défaut de ttk demande qu'on s'y arrête. L'archive avait
mis des années à trouver la bonne allure, et la reperdre pour repartir d'une
fenêtre nue était une régression, pas une simplification.

Trois choses valent d'être notées, parce qu'elles ne se devinent pas :

  • **le thème « clam »** est le seul des thèmes ttk livrés qui accepte qu'on
    lui impose ses couleurs. Sur « vista » ou « xpnative », les fonds restent
    clairs quoi qu'on écrive ;
  • **une liste déroulante a DEUX moitiés** — le champ (ttk) et le menu qui
    s'ouvre (une `Listbox` Tk classique, hors de portée du style). Sans les
    `option_add`, on obtient du texte clair sur fond clair, et le menu devient
    illisible au moment précis où l'on veut choisir ;
  • **une police à emoji** (`Segoe UI Emoji`) : les pictogrammes portent la
    moitié du sens de la barre — 📋 📸 📥 ⏹ — et une police qui ne les rend pas
    laisse des carrés à la place des boutons.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

BG = "#1e1f24"
BG_ALT = "#26272e"
BG_SEL = "#33343c"
FG = "#e8e8ea"
FG_DIM = "#9a9aa5"
ACCENT = "#4f8cff"
VERT = "#3ddc84"
ORANGE = "#ffb454"
ROUGE = "#ff6b6b"
BORDURE = "#3a3b44"

EMOJI = ("Segoe UI Emoji", 9)
EMOJI_GRAS = ("Segoe UI Emoji", 10, "bold")

# Les états de la session : la pastille et ce qu'elle raconte. Le libellé
# porte le raccourci, parce qu'un bouton qu'on ne trouve pas n'existe pas.
ETATS = {
    "stopped": ("⚫", "Arrêté — configure puis ▶ Démarrer (F5)", FG_DIM),
    "loading": ("⏳", "Session en cours de lancement…", FG_DIM),
    "ready":   ("🟢", "Prêt — parle quand tu veux", VERT),
    "listen":  ("👂", "J'écoute…", VERT),
    "think":   ("🤔", "{cerveau} réfléchit…", ACCENT),
    "speak":   ("🔊", "L'agent parle (Échap pour passer)", ORANGE),
    "pause":   ("⏸", "En pause — je t'écoute", ORANGE),
    "perm":    ("🔐", "Autorisation demandée — réponds dans la bulle", ORANGE),
    "error":   ("❌", "Erreur — voir l'onglet Journal", ROUGE),
}


def poser(racine: tk.Misc) -> ttk.Style:
    """Applique la palette à toute une fenêtre. À appeler une fois."""
    racine.configure(bg=BG)
    s = ttk.Style(racine)
    # Le seul thème livré qui accepte qu'on lui impose ses couleurs.
    try:
        s.theme_use("clam")
    except tk.TclError:
        pass

    s.configure(".", background=BG, foreground=FG, fieldbackground=BG_ALT,
                font=EMOJI)
    s.configure("TFrame", background=BG)
    s.configure("TLabel", background=BG, foreground=FG)
    s.configure("Faible.TLabel", background=BG, foreground=FG_DIM)
    s.configure("Titre.TLabel", background=BG, foreground=FG,
                font=("Segoe UI Emoji", 10, "bold"))
    s.configure("Section.TLabel", background=BG, foreground=FG_DIM,
                font=("Segoe UI Emoji", 9, "italic"))
    s.configure("Alerte.TLabel", background=BG, foreground=ORANGE)
    s.configure("Erreur.TLabel", background=BG, foreground=ROUGE)

    s.configure("TNotebook", background=BG, borderwidth=0)
    s.configure("TNotebook.Tab", background=BG_ALT, foreground=FG_DIM,
                padding=(12, 6), font=EMOJI)
    s.map("TNotebook.Tab", background=[("selected", BG_SEL)],
          foreground=[("selected", FG)])

    s.configure("TLabelframe", background=BG, foreground=FG_DIM,
                bordercolor=BORDURE)
    s.configure("TLabelframe.Label", background=BG, foreground=FG_DIM)

    s.configure("TCheckbutton", background=BG, foreground=FG,
                indicatorcolor=BG_ALT)
    s.map("TCheckbutton", background=[("active", BG)],
          indicatorcolor=[("selected", ACCENT), ("pressed", ACCENT)])

    # Une liste déroulante a DEUX moitiés, et le style n'en atteint qu'une.
    s.configure("TCombobox", fieldbackground=BG_ALT, background=BG_ALT,
                foreground=FG, arrowcolor=FG, selectbackground=BG_ALT,
                selectforeground=FG, bordercolor=BORDURE, lightcolor=BG_ALT,
                darkcolor=BG_ALT)
    s.map("TCombobox",
          fieldbackground=[("readonly", BG_ALT), ("disabled", BG)],
          foreground=[("readonly", FG), ("disabled", FG_DIM)],
          selectbackground=[("readonly", BG_ALT), ("focus", BG_ALT)],
          selectforeground=[("readonly", FG), ("focus", FG)],
          arrowcolor=[("disabled", FG_DIM)])
    racine.option_add("*TCombobox*Listbox.background", BG_ALT)
    racine.option_add("*TCombobox*Listbox.foreground", FG)
    racine.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    racine.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    racine.option_add("*TCombobox*Listbox.font", EMOJI)

    # ------------------------------------------------------------------
    # LA MOLETTE NE RÈGLE PLUS RIEN AU PASSAGE — § interface
    # ------------------------------------------------------------------
    # Tk lie `<MouseWheel>` sur les CLASSES `TCombobox` et `TSpinbox` : le
    # simple survol suffit alors à changer la valeur. Sur un panneau qu'on fait
    # défiler, chaque liste déroulante rencontrée en chemin se dérègle — et le
    # pire est que rien ne le signale : on découvre le moteur de synthèse ou le
    # modèle changé bien plus tard, sans pouvoir relier la panne au geste.
    #
    # **ON NEUTRALISE, ON N'AVALE PAS.** Les étiquettes d'un widget sont lues
    # dans l'ordre `widget → TCombobox → . → all`, et le défilement du panneau
    # est posé par `bind_all`, donc sur `all` — EN DERNIER. Rendre « break »
    # ici couperait la route avant lui : la molette deviendrait morte au survol
    # de chaque liste, ce qui remplacerait une surprise par une paralysie.
    # En ne rendant RIEN, l'événement poursuit jusqu'à `all` : la liste ignore
    # la molette, le panneau défile comme si elle n'était pas là.
    #
    # La liaison est posée sur la CLASSE, pas sur chaque widget : les listes
    # naissent à cinq endroits, et une sixième écrite demain serait sinon la
    # seule à redevenir sensible — sans que personne y pense.
    def _molette_ignoree(_e):
        return None

    for classe in ("TCombobox", "TSpinbox"):
        racine.bind_class(classe, "<MouseWheel>", _molette_ignoree)
        # X11 envoie la molette en boutons 4 et 5 plutôt qu'en `<MouseWheel>`.
        racine.bind_class(classe, "<Button-4>", _molette_ignoree)
        racine.bind_class(classe, "<Button-5>", _molette_ignoree)

    s.configure("TEntry", fieldbackground=BG_ALT, foreground=FG,
                insertcolor=FG, bordercolor=BORDURE, lightcolor=BG_ALT,
                darkcolor=BG_ALT)
    s.configure("TButton", font=EMOJI, background=BG_ALT, foreground=FG,
                bordercolor=BORDURE, focuscolor=BG_ALT, padding=(8, 4))
    s.map("TButton", background=[("active", BG_SEL), ("disabled", BG)],
          foreground=[("disabled", FG_DIM)])
    s.configure("Marche.TButton", font=EMOJI_GRAS, padding=(16, 7))
    s.configure("Barre.TButton", padding=(6, 3))

    # Le tableau du carnet de voix. Sans ces deux lignes, `clam` le peint en
    # blanc au milieu d'une fenêtre sombre — et l'en-tête reste blanc même
    # ensuite, parce qu'il a son propre style.
    s.configure("Treeview", background=BG_ALT, fieldbackground=BG_ALT,
                foreground=FG, bordercolor=BORDURE, borderwidth=0,
                rowheight=22)
    s.configure("Treeview.Heading", background=BG_SEL, foreground=FG_DIM,
                relief="flat", font=EMOJI)
    s.map("Treeview", background=[("selected", ACCENT)],
          foreground=[("selected", "#ffffff")])
    s.map("Treeview.Heading", background=[("active", BG_SEL)])

    # Le curseur d'un seuil qui se règle en REGARDANT le niveau.
    s.configure("TScale", background=BG, troughcolor=BG_ALT,
                bordercolor=BORDURE, lightcolor=ACCENT, darkcolor=ACCENT)

    s.configure("TScrollbar", background=BG_ALT, troughcolor=BG,
                bordercolor=BG, arrowcolor=FG_DIM)
    s.map("TScrollbar", background=[("active", BG_SEL)])
    s.configure("TSeparator", background=BORDURE)
    return s


def zone_texte(parent, **kw) -> tk.Text:
    """Un `tk.Text` accordé à la palette — le style ttk ne l'atteint pas."""
    defauts = dict(background=BG_ALT, foreground=FG, insertbackground=FG,
                   selectbackground=ACCENT, selectforeground="#ffffff",
                   relief="flat", borderwidth=0, highlightthickness=1,
                   highlightbackground=BORDURE, highlightcolor=BORDURE,
                   font=EMOJI, wrap="word")
    defauts.update(kw)
    return tk.Text(parent, **defauts)


def infobulle(widget, texte: str, largeur: int = 0) -> None:
    """Une infobulle sombre, au survol.

    **Elle remplace le paragraphe d'aide, elle ne s'y ajoute pas.** Une aide
    posée sous chaque case allonge la fenêtre à proportion du nombre d'options,
    et c'est cette hauteur qui finit par pousser les boutons sous le bord de
    l'écran. Le titre reste visible, l'explication se demande.

    `largeur` en pixels enroule le texte : sans elle, une aide de trois lignes
    fabrique une infobulle plus large que l'écran. Zéro = pas d'enroulement,
    ce qui convient aux libellés courts d'une barre d'icônes.
    """
    boite = {}

    def montrer(_e=None):
        if boite.get("t") or not texte:
            return
        t = tk.Toplevel(widget)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        tk.Label(t, text=texte, background=BG_SEL, foreground=FG,
                 padx=8, pady=4, font=EMOJI, justify="left",
                 wraplength=largeur or 0).pack()
        # SOUS le widget quand on enroule : une aide de plusieurs lignes posée
        # au-dessus sortirait par le haut de l'écran sur la première option.
        t.update_idletasks()
        x = widget.winfo_rootx()
        y = (widget.winfo_rooty() + widget.winfo_height() + 4 if largeur
             else widget.winfo_rooty() - 30)
        t.geometry(f"+{x}+{max(0, y)}")
        boite["t"] = t

    def cacher(_e=None):
        t = boite.pop("t", None)
        if t is not None:
            try:
                t.destroy()
            except Exception:                                 # noqa: BLE001
                pass

    widget.bind("<Enter>", montrer)
    widget.bind("<Leave>", cacher)
    widget.bind("<ButtonPress>", cacher)


__all__ = ["poser", "zone_texte", "infobulle", "ETATS", "BG", "BG_ALT",
           "BG_SEL", "FG", "FG_DIM", "ACCENT", "VERT", "ORANGE", "ROUGE",
           "BORDURE", "EMOJI", "EMOJI_GRAS"]
