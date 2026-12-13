#!/usr/bin/env python3
"""La fenêtre — onglets, fil, barre d'état. § 4.8, § 13.3.

Elle assemble, elle n'invente rien : les blocs viennent de `core/panneau.py`,
les questions de la file, les décisions de la porte. Ce qui se trouverait ici
et nulle part ailleurs serait une règle que le banc ne peut pas voir.

**Le contrat de fil, tenu en trois points** (§ 3.5) :

  • la pompe bat toutes les 80 ms sur le fil Tk et ne fait jamais rien de long ;
  • aucune fenêtre modale : les bulles s'affichent et rendent la main ;
  • rien de ce que la fenêtre appelle ne bloque en attendant un humain — c'est
    l'inverse, ce sont les fils de travail qui attendent, et elle qui les
    réveille.

**Et l'allure vient de l'archive** (`core/ui/theme.py`). Une interface sombre,
dense et posée se lit d'un coup d'œil pendant qu'on parle à quelqu'un d'autre.
Le premier onglet est la CONVERSATION, pas les réglages : ce qu'on fait tout le
temps se trouve devant, ce qu'on règle une fois se trouve derrière.

Lancement :  python -m core.ui.fenetre
"""

from __future__ import annotations

import logging
import queue
import threading
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from core import config as cf
from core import contrats as ct
from core import panneau as pn
from core import peripheriques as per
from core.hote import HoteCorps
from core import orchestrateur as orc
from core.porte.porte import Memoire, Porte
from core.porte.questions import FileQuestions
from core import cible as cb
from core import sources as src
from core.registre import DROITS_CORPS, Registre
from core.sas import Sas
from core.ui import BATTEMENT_MS
from core.ui import accords as ac
from core.ui import fichier as fi
from core.ui import feutre as ft
from core.ui import image as ig
from core.ui import requetes as rq
from core.ui import tables as tb
from core.ui import theme as th
from core.ui.bulles import Zone
from core.ui.pompe import Pompe
from core.ui.rendu import BlocRepliable, RenduPanneau
from core.ui import voix as uv
from core.voix import carnet as cr
from core.voix import chaine as ch
from core.voix import lecteur as lct
from core.voix import moteurs as mt
from core.voix.parole import Interruption

logger = logging.getLogger("core.ui.fenetre")

PRINCIPAL, JOURNAL = "💬 Principal", "📜 Journal"
# Le découpage de l'archive : on règle son micro une fois, et l'on ne veut pas
# le chercher au milieu des politiques de confidentialité.
#
# Les TITRES disent ce qu'on vient y faire, pas comment la configuration est
# rangée. « Périphériques » nommait un onglet dont les trois quarts parlent de
# voix — le micro n'y est qu'un groupe parmi cinq ; il s'appelle donc Vocal, et
# « Périphériques » est redescendu sur le groupe qui contient vraiment des
# appareils. « Modèle » ne disait pas davantage ce qui s'y branche : c'est le
# CERVEAU, et c'est le mot qu'emploie tout le reste de l'application.
TITRES_ONGLET = {pn.PERIPHERIQUES: "🎙 Vocal", pn.POSTE: "🖥 Poste",
                 pn.AGENTIQUE: "🔧 Agentique", pn.MODELE: "🧠 Cerveau"}

# Les boutons de la barre : (clé, icône, infobulle, méthode). Ils vivent dans
# une table plutôt qu'en dur, pour que « ce bouton a-t-il un sens dans cet
# état ? » se règle en un seul endroit.
BOUTONS = (
    ("micro",    "🎙", "Couper ou rouvrir le micro", "_basculer_micro"),
    ("voix",     "🔑", "Les voix de ce micro (clic droit : enrôler)", "_ouvrir_carnet"),
    ("presse",   "📋", "Embarquer le presse-papier maintenant", "_joindre_presse"),
    ("capturer", "📸", "Capturer l'écran", "_capturer"),
    ("joindre",  "📥", "Déposer un fichier", "_deposer"),
    ("skip",     "⏭", "Passer la phrase en cours (Échap)", "_passer"),
    ("stop",     "⏹", "Interrompre le tour", "_stop"),
)


# Un outil PAR GENRE, et la table dit lesquels existent (§ 5.2). Un genre
# absent d'ici rend « pas d'outil » : le sas applique alors le repli de son
# genre, ce qui est le comportement juste — et non « rien à masquer ».
PRESENTATEURS = {
    ct.TEXTE: ft.presenter,
    ct.IMAGE: ig.presenter,
    ct.FICHIER: fi.presenter,
}

# Ce que chaque moteur FAIT, pour la ligne de progression. « transcription »
# est le nom du métier dans le code ; ce n'est pas ce qu'on lit en attendant.
DIT_METIER = {
    mt.ECOUTE: "détection de la parole",
    mt.TRANSCRIPTION: "transcription (Whisper — le plus long)",
    mt.SYNTHESE: "synthèse vocale",
    mt.EMPREINTE: "reconnaissance des voix",
    mt.FIN_DE_TOUR: "détecteur de fin de phrase",
}

# LE CERVEAU EST UNE ÉTAPE DU LANCEMENT, pas une note en marge. Il en comptait
# cinq — les cinq moteurs de la voix — et l'ouverture de l'accès au modèle
# arrivait à côté, sans rang : on lisait « ✓ 5/5 » et l'on croyait le
# démarrage fini alors que la console Edge cherchait encore sa page.
#
# Les deux fils avancent EN PARALLÈLE, donc les rangs s'entremêlent à l'écran.
# C'est voulu : chaque ligne porte le sien, et voir le sixième commencer avant
# la fin du troisième dit exactement ce qui se passe — deux choses chargent en
# même temps. Les séquencer pour faire joli ferait attendre une minute là où il
# en faut trente secondes.
ETAPE_CERVEAU = len(mt.METIERS) + 1
ETAPES_TOTAL = ETAPE_CERVEAU

MOTIFS_OUTIL = {
    ct.TEXTE: "Passe le feutre sur ce qui ne doit pas sortir du poste.",
    ct.IMAGE: "Recadre pour ne garder que l'utile, et noircis ce qui ne doit "
              "pas sortir.",
    ct.FICHIER: "Personne n'a su lire ce fichier : la confirmation est la "
                "seule protection.",
}


class FilJournal(logging.Handler):
    """Le journal du corps, versé dans le fil de la fenêtre.

    Il passe par une FILE plutôt que d'écrire directement : un journal peut
    être émis depuis n'importe quel fil, et toucher un widget hors du fil Tk
    est la façon la plus fiable de faire tomber une interface au hasard.
    """

    def __init__(self, boite: queue.Queue):
        super().__init__()
        self.boite = boite

    def emit(self, record):
        try:
            self.boite.put_nowait(record.getMessage())
        except Exception:                                     # noqa: BLE001
            pass


class Fenetre(tk.Tk):
    def __init__(self, racine: Optional[Path] = None):
        super().__init__()
        self.racine = Path(racine) if racine else Path.cwd()
        self.title("VocalAgent")
        # Le gabarit de l'ancienne fenêtre : compacte, elle se pose à côté
        # de ce sur quoi on travaille au lieu de le recouvrir.
        # Celles de l'archive, à la largeur près : 680 × 400 laissait la barre
        # d'état juste, et il fallait tirer la fenêtre pour que les sept
        # boutons passent. 760 est ce que l'utilisateur a réglé à la main.
        # (J'avais d'abord mis 700 × 470 « pour être à l'aise » : la barre
        # sortait du cadre. La HAUTEUR de l'archive fait foi.)
        self.geometry("760x400")
        self.minsize(620, 320)
        th.poser(self)

        # --- le socle -----------------------------------------------------
        self.chemin_config = self.racine / "config.json"
        try:
            self.config_ = cf.charger(self.chemin_config, self.racine)
        except cf.ConfigIllisible as e:
            # On refuse de démarrer plutôt que de repartir aux défauts : ce
            # serait perdre le réglage ET l'écraser au premier enregistrement.
            messagebox.showerror("Configuration illisible", str(e))
            raise SystemExit(1)

        self.interruption = Interruption()
        self.file = FileQuestions()
        self.porte = Porte(self.config_, self.file,
                           memoire=Memoire(sur_changement=self._maj_accords),
                           contexte_vocal=self._contexte_vocal)
        # Les outils de confidentialité s'appellent depuis un fil de TRAVAIL
        # et doivent ouvrir une fenêtre : ils passent donc par une file, comme
        # les questions (§ 3.5). Sans elle, le sas appellerait Tk depuis un
        # fil qui n'est pas le sien.
        self.outils = rq.FileOutils()
        self.sas = Sas(self.config_, confidentialiser=self._confidentialiser)
        self.registre = Registre(
            {"mcp": self.racine / "MCP", "ai": self.racine / "AIConnector"},
            self.config_)
        # La fenêtre où l'agent a le droit de taper. Elle est du CORPS : si
        # le mod la choisissait, le modèle choisirait où taper (§ 12).
        self.cible = cb.Cible(prevenir=self._dire,
                              est_a_nous=self._nos_fenetres)

        # Les sources de l'utilisateur — § 4.5. Elles ne dépendent d'aucun mod :
        # copier, capturer et parler doit marcher avec tout décoché.
        self.embarquement = src.FileEmbarquement()
        self.veilleur = src.Veilleur(self.config_, self.sas,
                                     deposer=self._embarquer)
        self.hote = HoteCorps(config=self.config_, registre=self.registre,
                              porte=self.porte, file=self.file, sas=self.sas,
                              interruption=self.interruption,
                              ressources={"cible": self.cible},
                              capturer=self._capturer_brut,
                              ecrire_presse=self.veilleur.ecrire,
                              workspace=self.racine / "workspace")
        # La chaîne vocale est construite VIDE : les moteurs se chargent au
        # démarrage de la session, pas à l'ouverture de la fenêtre. Charger un
        # demi-gigaoctet pour afficher un onglet de réglages ferait attendre
        # quelqu'un qui venait juste régler son micro.
        self.chaine: Optional[ch.Chaine] = None
        # L'orchestrateur naît AVEC la session, pas avec la fenêtre : construire
        # le canal d'outils à l'ouverture de l'écran ouvrirait une console Edge
        # pour quelqu'un venu régler son micro.
        self.orchestrateur: Optional[orc.Orchestrateur] = None
        # La dernière réponse a-t-elle pu être PRONONCÉE ? Réglé « à la voix
        # seulement », un poste sans synthèse perdrait le tour en silence.
        self._parole_muette = False
        self.carnet = None
        self._carnet_micro = ""      # pour quel micro il a été ouvert
        self.panneau_voix = None

        self.registre.hote = self.hote
        self.registre.decouvrir()
        # LES MCP SEULEMENT. Un connecteur `ai` démarre un NAVIGATEUR : ici,
        # nous sommes sur le fil d'interface, et la fenêtre n'existe même pas
        # encore. Edge s'ouvrait donc avant elle, et le sélecteur de compte
        # Microsoft posait sa question sur le fil qui doit l'afficher —
        # l'application demandait le compte avant que l'interface soit là, et
        # se figeait à l'attendre. Le cerveau s'ouvre au ▶ Démarrer, avec la
        # session et sur un fil de travail, comme les moteurs de la voix.
        echecs = self.registre.activer_les_coches(espaces=("mcp",))

        self.etat = "stopped"
        self.en_marche = False
        self._journal_boite: queue.Queue = queue.Queue()
        self._brancher_journal()

        # --- l'écran ------------------------------------------------------
        # LA BARRE D'ÉTAT D'ABORD, en bas. C'est l'idiome de l'archive et il
        # n'est pas décoratif : `pack` sert les widgets dans l'ORDRE, et celui
        # qui prend l'espace restant doit passer en DERNIER. Empilée après le
        # carnet d'onglets, la barre — donc « ▶ Démarrer » — se faisait pousser
        # hors du cadre dès que la fenêtre était un peu juste.
        self._barre_etat()
        self.onglets = ttk.Notebook(self)
        self.onglets.pack(fill="both", expand=True, padx=8, pady=(8, 4))
        self._cadres: dict[str, ttk.Frame] = {}
        self.rendu: Optional[RenduPanneau] = None
        # L'ordre compte : Principal et Journal encadrent les onglets de
        # réglage, qui s'INSÈRENT entre les deux à chaque reconstruction. Les
        # créer après empêcherait l'insertion — il n'y aurait pas de place où
        # insérer.
        self._principal()
        self._journal_onglet()
        self._batir()

        self.zone = Zone(self, self.file)
        self.pompe = Pompe(self.file, ecran=self.zone.presenter)
        self.pompe.brancher(self, BATTEMENT_MS)
        # Les outils ont leur propre battement, sur le même rythme : une
        # fenêtre de feutre n'est pas une question, et les mêler ferait
        # dépendre l'une de la file de l'autre.
        self.after(BATTEMENT_MS, self._battre_outils)
        self.after(200, self._vider_journal)
        self._raccourcis()

        for ident, motif in echecs.items():
            self._dire(f"🧩 {ident} n'a pas démarré : {motif}")
        self._rafraichir_etat()
        self.protocol("WM_DELETE_WINDOW", self._fermer)

    # ==================================================================
    # L'onglet qu'on regarde tout le temps
    # ==================================================================
    def _principal(self) -> None:
        cadre = ttk.Frame(self.onglets, padding=6)
        self.onglets.add(cadre, text=PRINCIPAL)

        # Même règle qu'en haut : ce qui doit rester visible se pose EN
        # PREMIER, en bas ; la conversation prend ce qui reste.
        bas = ttk.Frame(cadre)
        bas.pack(side="bottom", fill="x", pady=(6, 0))
        ttk.Button(bas, text="📎", width=3, style="Barre.TButton",
                   command=self._deposer).pack(side="left")
        # LE BOUTON ⌨ A DISPARU. Il servait à désigner la fenêtre où l'agent
        # pouvait taper ; c'est le focus qui la désigne maintenant, et rien à
        # armer veut dire rien à oublier armé.
        self.saisie = ttk.Entry(bas)
        self.saisie.pack(side="left", fill="x", expand=True, padx=6)
        self.saisie.bind("<Return>", lambda _e: self._envoyer())
        ttk.Button(bas, text="Envoyer", command=self._envoyer).pack(side="left")

        haut = ttk.Frame(cadre)
        haut.pack(fill="both", expand=True)
        # `height` MODESTE : sans elle, un `tk.Text` demande vingt-quatre
        # lignes et c'est LUI qui fixe la hauteur de la fenêtre — 563 pixels
        # réclamés pour 400 demandés, donc la barre d'état hors du cadre. Il
        # s'étire de toute façon, puisqu'il est le seul à prendre l'espace.
        self.fil = th.zone_texte(haut, state="disabled", height=10, width=60)
        defilement = ttk.Scrollbar(haut, orient="vertical",
                                   command=self.fil.yview)
        self.fil.configure(yscrollcommand=defilement.set)
        self.fil.pack(side="left", fill="both", expand=True)
        defilement.pack(side="right", fill="y")

        # La file d'embarquement : ce qui partira avec la prochaine phrase.
        # Elle est ici, sous la saisie, parce que c'est là qu'on la relit.
        # `badge_file`, et non `badge` : la barre d'état a le SIEN, pour les
        # questions en attente, et il écrasait celui-ci à chaque battement.
        # Deux choses différentes sous le même nom — la faute que l'invariant 8
        # nomme, et je l'ai commise dans mon propre fichier.
        self.badge_file = ttk.Label(cadre, text="", style="Faible.TLabel")
        self.badge_file.pack(anchor="w", pady=(4, 0))
        # Clic sur le badge : la file s'ouvre et l'on retire ce qu'on ne veut
        # pas envoyer. C'est ce geste qui rend l'embarquement automatique
        # acceptable — on copie sans y penser, on retire avant d'envoyer.
        self.badge_file.bind("<Button-1>", lambda _e: self._ouvrir_file())

    def _journal_onglet(self) -> None:
        cadre = ttk.Frame(self.onglets, padding=6)
        self.onglets.add(cadre, text=JOURNAL)
        self.journal_txt = th.zone_texte(cadre, state="disabled")
        barre = ttk.Scrollbar(cadre, orient="vertical",
                              command=self.journal_txt.yview)
        self.journal_txt.configure(yscrollcommand=barre.set)
        self.journal_txt.pack(side="left", fill="both", expand=True)
        barre.pack(side="right", fill="y")

    # ==================================================================
    # Les onglets de réglage — dérivés, jamais écrits à la main
    # ==================================================================
    def _batir(self) -> None:
        garde = self.onglets.index("current") if self.onglets.tabs() else 0
        for nom, cadre in list(self._cadres.items()):
            try:
                self.onglets.forget(cadre.master.master)
            except Exception:                                 # noqa: BLE001
                pass
        self._cadres.clear()

        panneau = pn.construire(self.registre, self.config_,
                                droits_corps=DROITS_CORPS)
        self.rendu = RenduPanneau(self, panneau, sur_bascule=self._basculer,
                                  sur_rafraichir=self._rafraichir,
                                  sur_editer=self._editer_table,
                                  sur_cerveau=self._choisir_cerveau,
                                  racine=self.racine)
        self.panneau_voix = None
        # Les réglages s'insèrent APRÈS Principal et AVANT Journal : ce qu'on
        # fait tout le temps devant, ce qu'on relit ensuite derrière.
        place = 1
        # Les onglets viennent du PANNEAU, jamais d'une liste écrite ici : un
        # onglet ajouté au schéma et oublié dans la fenêtre laisserait ses
        # champs sans widget, donc jamais collectés (§ 11.2, invariant 1).
        for nom in panneau.onglets():
            titre = TITRES_ONGLET.get(nom, nom.capitalize())
            cadre = self._onglet_defilant(titre, place)
            self._cadres[nom] = cadre
            self.rendu.poser(cadre, nom)
            if nom == pn.PERIPHERIQUES:
                self._bloc_carnet(cadre)
            place += 1

        if panneau.avertissements:
            # Ce que le corps SEUL peut dire (§ 12.1) : un mod ignore les
            # autres, donc personne d'autre ne sait qu'une case est inerte.
            f = ttk.LabelFrame(self._cadres[pn.POSTE], text=" À savoir ",
                               padding=8)
            f.pack(fill="x", pady=(4, 10))
            for a in panneau.avertissements:
                ttk.Label(f, text="• " + a, wraplength=740,
                          style="Alerte.TLabel").pack(anchor="w")

        # 💾 SUR CHAQUE ONGLET DE RÉGLAGE, et « relire » là où sont les mods.
        # Les deux vivaient au bas de POSTE : on réglait son micro dans Vocal,
        # et il fallait changer d'onglet pour enregistrer — donc on oubliait.
        # Et « relire les mods » n'avait rien à faire dans un onglet qui n'en
        # contient aucun ; les mods sont dans Agentique, les connecteurs dans
        # Cerveau.
        RELIRE = {pn.AGENTIQUE: "↻  Relire les services",
                  pn.MODELE: "↻  Relire les connecteurs"}
        for nom, cadre in self._cadres.items():
            boutons = ttk.Frame(cadre)
            boutons.pack(fill="x", pady=(14, 4))
            ttk.Button(boutons, text="💾  Enregistrer (Ctrl+S)",
                       command=self._enregistrer).pack(side="left")
            if nom in RELIRE:
                ttk.Button(boutons, text=RELIRE[nom],
                           command=self._recharger).pack(side="left", padx=6)
        try:
            self.onglets.select(min(garde, len(self.onglets.tabs()) - 1))
        except Exception:                                     # noqa: BLE001
            pass

    def _onglet_defilant(self, titre: str, place: int) -> ttk.Frame:
        exterieur = ttk.Frame(self.onglets)
        self.onglets.insert(place, exterieur, text=titre)
        toile = tk.Canvas(exterieur, highlightthickness=0, bg=th.BG,
                          borderwidth=0)
        barre = ttk.Scrollbar(exterieur, orient="vertical",
                              command=toile.yview)
        dedans = ttk.Frame(toile, padding=10)
        fenetre_interne = toile.create_window((0, 0), window=dedans,
                                              anchor="nw")

        def _region(_e=None):
            """La zone défilable, JAMAIS plus courte que la vue.

            Elle valait `bbox("all")` — la taille du contenu. Quand tout est
            replié, ce contenu est plus COURT que la toile, et Tk laisse alors
            défiler quand même : on remontait dans du vide, le contenu
            s'enfonçait vers le bas, et l'ascenseur restait plein. Un plancher
            à la hauteur de la vue rend le clampage à Tk.
            """
            try:
                toile.configure(
                    scrollregion=(0, 0, toile.winfo_width(),
                                  max(dedans.winfo_reqheight(),
                                      toile.winfo_height())))
            except tk.TclError:
                pass

        def _sur_toile(e):
            toile.itemconfigure(fenetre_interne, width=e.width)
            _region()

        dedans.bind("<Configure>", _region)
        toile.bind("<Configure>", _sur_toile)
        toile.configure(yscrollcommand=barre.set)
        toile.pack(side="left", fill="both", expand=True)
        barre.pack(side="right", fill="y")

        # LA MOLETTE SE LIE À CETTE TOILE, pas à l'application. `bind_all`
        # posait un gestionnaire par onglet — six au total — et chacun faisait
        # défiler SA toile : un cran de molette les décalait toutes les six à
        # la fois, y compris celles qu'on ne regardait pas. On retrouvait
        # ensuite un onglet dont le contenu semblait collé en bas.
        def _molette(e):
            # ET RIEN QUAND TOUT TIENT. Le plancher de `_region` suffit à Tk,
            # mais laisser la molette agir sur une page entièrement visible
            # donne l'impression que quelque chose se cache plus haut.
            if dedans.winfo_reqheight() <= toile.winfo_height():
                return "break"
            toile.yview_scroll(-e.delta // 120, "units")
            return "break"

        toile.bind("<Enter>", lambda _e: toile.bind_all("<MouseWheel>",
                                                        _molette))
        toile.bind("<Leave>", lambda _e: toile.unbind_all("<MouseWheel>"))
        # ET ON REVIENT EN HAUT. Une toile construite garde la position de
        # défilement qu'on lui a donnée avant de connaître sa hauteur.
        toile.after_idle(lambda: toile.yview_moveto(0.0))
        return dedans

    # ==================================================================
    # Le carnet de voix, DANS l'onglet — repris de l'archive
    # ==================================================================
    def _bloc_carnet(self, cadre) -> None:
        """Le carnet de ce micro, replié, sous les réglages de la voix.

        Il vivait derrière le 🔑 de la barre d'état, et ce bouton ne s'allume
        qu'une fois la session démarrée : il fallait donc charger cinq modèles
        pour voir à qui l'on avait donné l'autorité — ou pour la donner. Le
        panneau, lui, n'en charge aucun (§ 4.2).

        **Replié.** L'onglet sert d'abord à régler son micro ; le carnet se
        touche rarement, et déplié il pousserait tout le reste hors de l'écran.
        """
        pli = BlocRepliable(cadre, "🔑  Le carnet de voix de ce micro",
                            ouvert=False, sous_titre=self._resume_carnet())
        # EN HAUT DE L'ONGLET. `pack` sert dans l'ordre des appels, et le
        # carnet est posé après les blocs dérivés : `before=` le remonte
        # au-dessus d'eux sans avoir à les reposer. C'est ce qu'on vient
        # vérifier en premier — qui a l'autorité sur ce micro — et il était
        # cinq blocs plus bas, hors de l'écran.
        premier = next(iter(cadre.pack_slaves()), None)
        pli.pack(fill="x", pady=(0, 10),
                 **({"before": premier} if premier is not None else {}))
        self.panneau_voix = uv.PanneauCarnet(
            pli.corps, self._carnet_courant,
            micro=per.nom_effectif(self.config_),
            chaine=lambda: self.chaine, enroler=self._enroler_voix,
            apres=self._carnet_change, journal=logger)
        self.panneau_voix.pack(fill="x")

    def _carnet_change(self, dit: str) -> None:
        """Un rôle réglé à l'écran doit mordre TOUT DE SUITE.

        La chaîne travaille sur une copie des rôles, prise au démarrage : sans
        ce report, on retirait l'autorité à quelqu'un, l'écran le montrait, et
        cette voix continuait d'accorder des permissions jusqu'au redémarrage.
        """
        self._dire(f"🔑 {dit}")
        carnet = self._carnet_courant()
        if self.chaine is not None and carnet is not None:
            self.chaine.roles = carnet.roles_du_micro()
            self.chaine.suivi.voix = dict(carnet.voix)

    def _resume_carnet(self) -> str:
        """Ce que le pli dit SANS qu'on l'ouvre. L'absence d'autorité est la
        seule chose qu'il faut voir sans chercher : sans elle, les validations
        vocales repassent à l'écran, en silence (§ 9.4)."""
        carnet = self._carnet_courant()
        if carnet is None:
            return ""
        roles = carnet.roles_du_micro()
        if not roles.voix():
            return "aucune voix enrôlée"
        if roles.autorite() is None:
            return f"{len(roles.voix())} voix — ⚠ aucune autorité"
        return f"{len(roles.voix())} voix — 🔑 {roles.autorite()}"

    def _carnet_courant(self):
        """Le carnet du micro branché, ouvert SANS charger le moindre modèle.

        Il faut le NOM du modèle d'empreinte pour vérifier l'estampille du
        carnet, pas le modèle lui-même : on le lit dans la configuration. C'est
        ce qui permet de voir et de régler ses voix sans démarrer la session.
        """
        micro = per.nom_effectif(self.config_)
        # LE CARNET EST PAR MICRO. Le garder en cache sans retenir POUR QUEL
        # micro il a été ouvert montrait, après un changement d'appareil et un
        # enregistrement, les voix de l'ancien — donc « Gauthier a l'autorité »
        # sur un micro où l'on ne sait pas le reconnaître (§ 4.2).
        if self.carnet is not None and self._carnet_micro == micro:
            return self.carnet
        dossier = self.racine / str(self.config_.lire("core.voices_dir",
                                                      "mes_voix"))
        try:
            self.carnet, dit = cr.pour_le_micro(
                dossier,
                # LE MÊME défaut que celui du moteur d'empreinte, lu au schéma :
                # un défaut recopié à la main ici ferait juger l'estampille du
                # carnet sur un nom de modèle que personne ne charge, donc
                # « les voix sont à réenrôler » sur un carnet parfaitement bon.
                str(self.config_.lire("core.embedding_model",
                                      cf.defaut_de("embedding_model"))),
                # Le micro RÉELLEMENT ouvert, jamais le champ de réglage : vide
                # veut dire « celui du système », et le prendre tel quel
                # cherchait un carnet nommé « defaut » qui n'existe pas.
                micro)
            self.carnet.charger()
            self._carnet_micro = micro
        except Exception as e:                                # noqa: BLE001
            logger.warning("🔑 carnet illisible : %s", e)
            return None
        if dit:
            logger.info("🔑 %s", dit)
        return self.carnet

    # ==================================================================
    # La barre d'état — la pastille, le libellé, les boutons, ▶ Démarrer
    # ==================================================================
    def _barre_etat(self) -> None:
        barre = ttk.Frame(self, padding=(10, 8))
        barre.pack(side="bottom", fill="x")
        ttk.Separator(self).pack(side="bottom", fill="x")

        self.pastille = tk.Canvas(barre, width=18, height=18,
                                  highlightthickness=0, bg=th.BG)
        self.pastille.pack(side="left")
        self._rond = self.pastille.create_oval(2, 2, 16, 16, fill=th.FG_DIM,
                                               outline="")
        self.libelle = ttk.Label(barre, text="", style="Faible.TLabel")
        self.libelle.pack(side="left", padx=10)

        # Le compte des blancs-seings, à gauche avec l'état — c'est un ÉTAT,
        # pas une action. Vide tant qu'il n'y en a aucun : un indicateur qui
        # affiche « 0 » occupe la place sans rien apprendre.
        # Les questions en attente ont leur PROPRE étiquette. Elles
        # empruntaient celle de la file d'embarquement, dans l'autre onglet :
        # chaque battement effaçait « 2 pièces partiront avec ta prochaine
        # phrase » pour écrire « 0 question(s) », et l'on ne voyait jamais sa
        # file.
        self.badge_questions = ttk.Label(barre, text="", style="Faible.TLabel")
        self.badge_questions.pack(side="left", padx=(0, 10))

        self.accords = ttk.Label(barre, text="", style="Faible.TLabel",
                                 cursor="hand2")
        self.accords.pack(side="left")
        self.accords.bind("<Button-1>", lambda _e: self._ouvrir_accords())

        self.marche = ttk.Button(barre, text="▶  Démarrer",
                                 style="Marche.TButton",
                                 command=self._demarrer_arreter)
        self.marche.pack(side="right")

        self.boutons: dict[str, ttk.Button] = {}
        groupe = ttk.Frame(barre)
        groupe.pack(side="right", padx=10)
        for cle, icone, aide, methode in BOUTONS:
            b = ttk.Button(groupe, text=icone, width=3, style="Barre.TButton",
                           command=getattr(self, methode))
            b.pack(side="left", padx=1)
            _infobulle(b, aide)
            self.boutons[cle] = b
        # Clic droit sur 🔑 : enrôler. Le geste rare se met sous le geste
        # fréquent, comme le retrait de la fenêtre désignée sous ⌨.
        self.boutons["voix"].bind("<Button-3>",
                                  lambda _e: self._enroler_voix())

    def _rafraichir_etat(self) -> None:
        icone, texte, couleur = th.ETATS.get(self.etat, th.ETATS["stopped"])
        cerveau = self.config_.lire("ai.actif") or "le cerveau"
        self.libelle.configure(text=f"{icone}  " + texte.format(cerveau=cerveau))
        self.pastille.itemconfigure(self._rond, fill=couleur)
        self.marche.configure(text="⏹  Arrêter" if self.en_marche
                              else "▶  Démarrer")
        for cle, b in self.boutons.items():
            # 🔑 reste VIVANT session arrêtée : le carnet se lit et se règle
            # sans charger un modèle, et c'est justement avant de démarrer
            # qu'on vient vérifier qui porte l'autorité.
            vivant = self.en_marche or cle == "voix"
            b.state(["!disabled"] if vivant else ["disabled"])
        n = self.file.en_attente()
        self.badge_questions.configure(
            text=f"🧾 {n} question(s) en attente" if n else "")

    def _etat(self, nom: str) -> None:
        self.etat = nom
        self._rafraichir_etat()

    # ==================================================================
    # Les gestes
    # ==================================================================
    def _demarrer_arreter(self) -> None:
        if self.en_marche:
            self.en_marche = False
            self.interruption.lever("session arrêtée")
            # Le veilleur s'arrête AVEC la session. Le laisser tourner
            # continuerait de lire le presse-papier alors que l'utilisateur
            # croit avoir tout coupé.
            self.veilleur.arreter()
            self._arreter_voix()
            # Le canal se referme AVEC la session. Le laisser ouvert laisserait
            # un catalogue d'outils déclaré à un cerveau que l'utilisateur croit
            # débranché — et le § 7.3 tient au désarmement, pas au silence.
            self.orchestrateur = None
            # ET L'ON OUBLIE OÙ L'ON TAPAIT. Une cible qui survit à la session
            # ferait frapper, au démarrage suivant, dans une fenêtre relevée la
            # veille — et qui n'existe peut-être plus.
            oubliee = self.cible.oublier()
            if oubliee:
                self._dire(f"⌨ on n'écrit plus dans « {oubliee} »")
            # ET LE NAVIGATEUR SE FERME. Une console Playwright survivant au ⏹
            # laisserait un Edge invisible avec une session M365 ouverte,
            # pendant que l'application se dit arrêtée. On garde la COCHE : le
            # cerveau reste choisi, il rouvrira au prochain ▶ Démarrer.
            for cle, e in list(self.registre.entrees.items()):
                if e.espace == "ai" and self.registre.module(cle) is not None:
                    coche = self.config_.actif(e.espace, e.nom)
                    self.registre.desactiver(cle)
                    self.config_.ecrire(f"{e.espace}.{e.nom}.actif", coche)
                    self._dire(f"🧠 {e.nom} refermé avec la session")
            n = self.embarquement.vider("session arrêtée")
            self._etat_badge()
            self._etat("stopped")
            self._dire("⏹ session arrêtée"
                       + (f" — {n} pièce(s) en file abandonnée(s)" if n else ""))
            return
        self.en_marche = True
        self.interruption.ouvrir_tour()
        # Il adopte l'état courant du presse-papier sans le lire : ce qui y
        # était AVANT l'ouverture ne concerne pas la session.
        self.veilleur.marquer()
        self.veilleur.demarrer()
        # « LANCÉE », PAS « OUVERTE ». Rien n'écoute encore : les cinq moteurs
        # mettent une trentaine de secondes à se charger, et pendant tout ce
        # temps la fenêtre annonçait une session ouverte où l'on pouvait
        # parler. On dit ce qui est vrai, et l'on montre l'avancement.
        self._etat("loading")
        self._dire("▶ session en cours de lancement — les moteurs se "
                   "chargent…")
        # Les moteurs se chargent MAINTENANT, et sur un fil : Whisper met une
        # vingtaine de secondes, et les charger sur le fil d'interface figerait
        # la fenêtre sans un mot pendant tout ce temps.
        threading.Thread(target=self._demarrer_voix, name="voix-chargement",
                         daemon=True).start()
        # LE CERVEAU EN PARALLÈLE. Il n'a pas à attendre Whisper : ouvrir la
        # console Copilot et déclarer les outils prend son propre temps, et
        # séquencer les deux ferait attendre une minute là où il en faut trente
        # secondes.
        threading.Thread(target=self._demarrer_cerveau, name="cerveau-canal",
                         daemon=True).start()

    def _envoyer(self) -> None:
        texte = self.saisie.get().strip()
        if not texte:
            return
        self.saisie.delete(0, "end")

        # L'ORDRE COMPTE. Le mode `dernier` ne lit le presse-papier QU'ICI, au
        # moment où l'on parle ; relever la file avant lirait pour le tour
        # suivant, c'est-à-dire jamais pour celui-ci.
        self.veilleur.au_moment_de_parler()
        for perdu in self.embarquement.ouvrir_tour():
            self._dire(f"📥 {perdu.apercu} — oublié, trop ancien")
        pieces = self.embarquement.relever()
        self._etat_badge()

        self._dire(f"🗣 {texte}"
                   + (f"   (+{len(pieces)} pièce(s))" if pieces else ""))
        # ET ÇA PART. Les pièces relevées juste au-dessus n'étaient consommées
        # par personne : on les sortait de la file pour en afficher le compte,
        # puis on les laissait tomber. Elles avaient traversé le sas, elles
        # étaient prêtes, et elles n'allaient nulle part.
        self._soumettre(texte, pieces)

    def _deposer(self) -> None:
        chemins = filedialog.askopenfilenames(title="Déposer un ou des fichiers")
        for c in chemins:
            p = Path(c)
            # Le dépôt traverse le sas comme tout le reste (§ 5.3) : une source
            # de l'utilisateur et un résultat de MCP sont de rang égal.
            piece = ct.Piece(genre=ct.FICHIER, nom=p.name,
                             octets=_lire(p), origine="depot")
            v = self.sas.traverser(piece, origine="depot")
            self._dire(f"📥 {p.name} — " +
                       ("retenu" if v.retenue else v.pour_le_modele()))
        self._rafraichir_etat()

    def _passer(self) -> None:
        self._dire("⏭ passer la phrase en cours (arrive avec la synthèse)")

    def _stop(self) -> None:
        """⏹ — coupure de TOUR. Elle résout les questions pendantes."""
        self.interruption.lever("bouton ⏹")
        n = self.file.interrompre("bouton ⏹")
        n += self.outils.interrompre("bouton ⏹")
        self.zone.interrompre()
        self._dire(f"⏹ interrompu — {n} question(s) pendante(s) résolue(s)")
        self._rafraichir_etat()

    def _raccourcis(self) -> None:
        self.bind("<F5>", lambda _e: self._demarrer_arreter())
        self.bind("<Escape>", lambda _e: self._passer())
        self.bind("<Control-s>", lambda _e: self._enregistrer())
        # Reprendre un blanc-seing sans lâcher le clavier : c'est souvent en
        # pleine séquence qu'on décide qu'elle est finie.
        self.bind("<Control-Shift-T>", lambda _e: self._ouvrir_accords())
        self.bind("<Control-Shift-t>", lambda _e: self._ouvrir_accords())

    # ==================================================================
    # Les réglages
    # ==================================================================
    def _enregistrer(self) -> None:
        """Collecter, écrire, et DIRE ce qu'il faut relancer.

        Les valeurs sortent du rendu par le même CHEMIN que la dérivation les a
        posées : c'est ce qui rend « déclaré ⇒ collecté » vrai par
        construction, et non par vigilance.
        """
        if self.rendu is None:
            return
        aecrire, plaintes = pn.collecter(self.rendu.panneau,
                                         self.rendu.valeurs())
        for p in plaintes:
            self._dire("⚙️  " + p)
        regimes = pn.appliquer(self.config_, aecrire)
        cf.enregistrer(self.config_, self.chemin_config)
        # Durcir un réglage en séance doit mordre TOUT DE SUITE : les accords
        # « toujours » d'avant ne valent plus (§ 3.5).
        self.porte.reglages_ont_change("le paramétrage")
        if cf.REDEMARRAGE in regimes:
            self._dire("💾 enregistré — un redémarrage est nécessaire pour une "
                       "partie des réglages")
        elif cf.RECONNEXION in regimes:
            self._dire("💾 enregistré — rebranche le cerveau (🔁) pour le reste")
        else:
            self._dire("💾 enregistré — tout s'applique tout de suite")
        self._batir()

    def _basculer(self, ident: str) -> None:
        entree = self.registre.entrees.get(ident)
        if entree is None:
            return
        if self.config_.actif(entree.espace, entree.nom):
            self.registre.desactiver(ident)
            self._dire(f"🧩 {ident} décoché")
        else:
            ok, motif = self.registre.activer(ident)
            self._dire(f"🧩 {ident} " + ("activé" if ok else f"refusé : {motif}"))
        self._batir()

    def _choisir_cerveau(self, ident: Optional[str]) -> None:
        """UN cerveau à la fois : le choisir, c'est débrancher l'autre.

        `ai.actif` porte le NOM du connecteur branché — c'est lui que la barre
        d'état affiche. L'écrire sans éteindre les autres laisserait deux
        connecteurs actifs avec un seul nom au tableau : l'application
        marcherait avec un cerveau que l'écran ne nomme pas.
        """
        for cle, e in list(self.registre.entrees.items()):
            if e.espace != "ai" or cle == ident:
                continue
            if self.config_.actif(e.espace, e.nom):
                self.registre.desactiver(cle)
                self._dire(f"🧠 {e.nom} débranché")
        if ident is None:
            self.config_.ecrire("ai.actif", "")
            self._dire("🧠 aucun cerveau — la voix, les captures et le "
                       "presse-papier continuent de marcher.")
        else:
            # ON COCHE, ON N'OUVRE PAS. `activer()` démarre le connecteur,
            # c'est-à-dire lance Edge — ici, sur le fil d'interface, au moment
            # d'un clic dans une liste déroulante. Le sélecteur de compte
            # Microsoft posait alors sa question au fil qui devait l'afficher.
            # Le navigateur s'ouvre au ▶ Démarrer, avec la session.
            entree = self.registre.entrees.get(ident)
            if entree is not None:
                self.config_.ecrire(f"{entree.espace}.{entree.nom}.actif", True)
                self.config_.ecrire("ai.actif", entree.nom)
                self._dire(f"🧠 {entree.nom} choisi — il s'ouvrira au "
                           f"▶ Démarrer.")
        self._dire("   (💾 Enregistrer pour le retrouver au prochain "
                   "démarrage)")
        self._batir()
        self._rafraichir_etat()

    def _rafraichir(self, champ):
        """Le bouton ⟳ — § 6.5. Un relevé qui échoue s'ANNONCE."""
        # Les champs du CORPS ont leur propre releveur : le micro n'appartient
        # à aucun mod, et c'est le corps qui découvre les périphériques (§ 4.2).
        propre = per.rafraichir(champ.cle)
        if propre is not None:
            options, courant = propre
            self._dire(f"⟳ {champ.libelle} : {len(options)} appareil(s)"
                       if options else
                       f"⟳ {champ.libelle} : aucun appareil listé "
                       "(sounddevice absent ?)")
            return options, courant
        bloc = next((b for b in self.rendu.panneau.blocs
                     if champ in b.champs or champ in b.avances), None)
        mod = self.registre.module(bloc.id) if bloc else None
        if mod is None or not hasattr(mod, "rafraichir"):
            self._dire(f"⟳ {champ.cle} : le module n'est pas actif")
            return [], None
        resultat = mod.rafraichir(champ.cle)
        if not resultat:
            self._dire(f"⟳ {champ.cle} : rien n'a été relevé")
            return [], None
        options, courant = resultat
        self._dire(f"⟳ {champ.cle} : {len(options)} choix relevé(s)")
        return options, courant

    def _recharger(self) -> None:
        # LES MCP SEULEMENT, ici aussi. Ce bouton est sur le fil d'interface :
        # sans la restriction, « ↻ Relire les services » rouvrait un navigateur
        # depuis le fil qui doit afficher la question du compte — la même
        # panne que celle du montage de la fenêtre, par une autre porte. Le
        # cerveau, lui, se relit au prochain ▶ Démarrer.
        self.registre.decouvrir()
        self.registre.activer_les_coches(espaces=("mcp",))
        self._batir()
        self._dire("↻ mods relus — le cerveau se rebranchera au ▶ Démarrer")

    def _confidentialiser(self, genre: str, contenu):
        """L'outil du genre — § 5.2. **Appelé depuis un fil de travail.**

        Trois issues, jamais deux : le contenu retenu, `None` (rejeté), et
        `SANS_OUTIL` (aucun outil pour ce genre, ou personne n'a répondu).
        """
        motif = MOTIFS_OUTIL.get(genre, "")
        if not motif:
            # Un genre sans outil se DIT, plutôt que de rendre le contenu tel
            # quel : rendre l'original ferait passer « pas d'outil » pour
            # « rien à masquer », et le sas appliquerait sa politique sur une
            # pièce qui n'a été filtrée par personne.
            return ct.SANS_OUTIL
        return self.outils.demander(genre, contenu, motif=motif,
                                    interrompu=self._interrompu)

    def _interrompu(self) -> str:
        try:
            return self.interruption.leve() or self.file.interrompu()
        except Exception:                                     # noqa: BLE001
            return ""

    def _battre_outils(self) -> None:
        """Un battement : au plus UNE fenêtre d'outil, et on rend la main."""
        try:
            r = self.outils.prochaine()
            if r is not None:
                try:
                    PRESENTATEURS[r.genre](self, r, self.config_)
                except Exception as e:                        # noqa: BLE001
                    # La fenêtre n'a pas pu s'ouvrir : on ne laisse SURTOUT pas
                    # le fil de travail attendre son échéance. « Pas d'outil »
                    # est la réponse juste — c'est une panne, pas un refus.
                    logging.getLogger("core.ui").warning("🛡️  feutre : %s", e)
                    r.repondre(ct.SANS_OUTIL)
            self._peindre_niveau()
            # ET L'ON SUIT LE FOCUS. Un appel système par battement, et c'est
            # ce qui remplace la désignation : au moment de la frappe, notre
            # bulle d'autorisation est devant, et le premier plan ne dit plus
            # rien de l'endroit où l'utilisateur travaillait.
            self._suivre_le_focus()
        finally:
            # Le battement se REPROGRAMME quoi qu'il arrive. Une exception qui
            # l'interromprait laisserait la file grossir en silence, et chaque
            # fil de travail attendrait son échéance.
            self.after(BATTEMENT_MS, self._battre_outils)

    def _peindre_niveau(self) -> None:
        """Le niveau du micro, poussé aux jauges. `None` quand rien n'écoute.

        C'est la fenêtre qui POUSSE : le rendu ne connaît pas la chaîne vocale,
        et c'est ce qui lui permet de se monter sans charger un seul modèle.
        """
        if self.rendu is None:
            return
        micro = getattr(self.chaine, "micro", None) if self.chaine else None
        # Micro coupé ⇒ `None`, pas zéro : une barre à fond de course ressemble
        # exactement à un micro qui n'entend rien, et c'est cette confusion-là
        # qui a coûté une demi-journée pendant la calibration.
        self.rendu.niveau(None if micro is None or micro.coupe
                          else getattr(micro, "niveau_db", None))

    def _contexte_vocal(self) -> dict:
        """Les trois conditions du § 9.4. Tant que la chaîne vocale n'est pas
        branchée, aucune n'est remplie — et la question part à l'écran, ce qui
        est le repli voulu."""
        return {"autorite": False, "peut_parler": False, "micro_vivant": False}

    # ==================================================================
    # Le fil
    # ==================================================================
    def _brancher_journal(self) -> None:
        h = FilJournal(self._journal_boite)
        h.setLevel(logging.INFO)
        for nom in ("core", "mod"):
            jrn = logging.getLogger(nom)
            jrn.setLevel(logging.INFO)
            jrn.addHandler(h)

    def _vider_journal(self) -> None:
        try:
            while True:
                self._ecrire(self.journal_txt, self._journal_boite.get_nowait())
        except queue.Empty:
            pass
        except Exception:                                     # noqa: BLE001
            pass
        self.after(250, self._vider_journal)

    def _dire(self, texte: str) -> None:
        self._ecrire(self.fil, texte)

    # ==================================================================
    # LE TOUR DE CONVERSATION — le segment qui manquait
    # ==================================================================
    # Tout le chemin existait, éprouvé, de `Orchestrateur.tour()` jusqu'au
    # connecteur et retour. Ce qui manquait tenait en un segment : personne
    # n'allait de la phrase entendue jusqu'à l'orchestrateur. On cochait
    # Copilot, il s'ouvrait, on parlait — et rien ne partait. Le fil affichait
    # la phrase, la file d'embarquement était relevée, et les deux mouraient là.
    def _demarrer_cerveau(self) -> None:
        """Construit l'orchestrateur et OUVRE le canal d'outils. Fil de travail.

        Sur un fil, comme les moteurs : `ouvrir_canal()` interroge le
        connecteur — chez Copilot cela veut dire une console Edge — et
        `declarer_outils()` coûte plusieurs tours de conversation.

        **Le canal peut refuser de s'ouvrir, et c'est voulu** (§ 7.3). Sans
        garantie de session sans trace, les outils ne sont pas déclarés ET la
        passerelle est désarmée. On le DIT : un canal fermé en silence
        ressemble exactement à un canal ouvert qui ne sert pas.
        """
        nom = str(self.config_.lire("ai.actif", "") or "").strip()
        libelle = f"accès au cerveau ({nom})" if nom else "accès au cerveau"
        self._etape(ETAPE_CERVEAU, libelle)
        # C'EST ICI QUE LE NAVIGATEUR S'OUVRE, et nulle part avant. On est sur
        # un fil de travail : la console peut donc prendre son temps, et la
        # question du compte Microsoft peut s'afficher en bulle — la pompe de
        # l'interface, elle, continue de battre.
        for cle, e in list(self.registre.entrees.items()):
            if e.espace == "ai" and e.nom == nom and nom:
                ok, dit = self.registre.activer(cle)
                if not ok:
                    self._etape(ETAPE_CERVEAU, libelle, fini=False, motif=dit)
                    return
                if dit:
                    self.after(0, self._dire, f"   🧠 {dit}")
        cerveau, motif = self.registre.cerveau()
        if cerveau is None:
            self.orchestrateur = None
            self._etape(ETAPE_CERVEAU, libelle, fini=False, motif=motif)
            self.after(0, self._dire, "   (tu peux parler et écrire : ce qui "
                                      "part au cerveau attendra qu'il y en ait "
                                      "un.)")
            return
        self.orchestrateur = orc.Orchestrateur(
            cerveau, self.registre, self.porte, self.sas,
            interruption=self.interruption,
            # La réponse qui CLÔT la chaîne se prononce. Les paroles
            # intermédiaires sont journalisées et tues — c'est la sourdine de
            # chaîne, et elle est déjà éprouvée à l'étape 4.
            dire=self._prononcer,
            journal=logger)
        ok, dit = self.orchestrateur.ouvrir_canal()
        self._etape(ETAPE_CERVEAU, libelle, fini=ok,
                    motif=f"canal d'outils DÉSARMÉ — {dit}")
        if ok:
            self.after(0, self._dire, f"🔌 canal d'outils ouvert — {dit}")

    def _retours(self) -> str:
        """Où va la réponse du cerveau — « fil », « voix », ou les deux.

        Le réglage existait, s'affichait, se sauvegardait, et n'était lu par
        personne : j'ai câblé la réponse pour qu'elle parte à la fois à l'écran
        et à voix haute, sans le consulter une seconde. C'est le défaut du jour,
        commis le jour même où je le corrigeais ailleurs.
        """
        return str(self.config_.lire("core.retours_copilot", "les_deux")
                   or "les_deux")

    def _etape(self, rang: int, quoi: str, *, fini: Optional[bool] = None,
               motif: str = "") -> None:
        """Une étape du lancement. **Appelée depuis un fil de travail.**

        `fini=None` annonce, `True` conclut, `False` dit ce qui manque — et
        l'on continue quand même : la chaîne démarre à moitié quand il le faut.
        """
        marque = "⏳" if fini is None else ("✓" if fini else "⚠")
        ligne = f"   {marque} {rang}/{ETAPES_TOTAL} — {quoi}"
        if fini is False and motif:
            ligne += f" : {motif}"
        self.after(0, self._dire, ligne + ("…" if fini is None else ""))

    def _prononcer(self, texte: str) -> None:
        """Ce que l'orchestrateur fait dire. **Appelé depuis le fil de travail.**

        Il ne touche pas à Tk : `Chaine.dire()` bloque le fil qui l'appelle —
        c'est son contrat — et l'affichage repasse par `after`.
        """
        self._parole_muette = False
        chaine = self.chaine
        if self._retours() == "fil":
            # « Retours au fil seulement » : on se tait, et `_tour_fini` écrit.
            self._parole_muette = True
            return
        if chaine is None:
            self._parole_muette = True
            return
        motif = chaine.dire([texte])
        if motif:
            # LA RÉPONSE NE SE PERD PAS. Réglé « à la voix seulement », un poste
            # sans synthèse rendrait une réponse que personne n'entend et que
            # personne ne lit — le réglage aurait effacé le travail du tour.
            self._parole_muette = True
            self.after(0, self._dire, f"   🔇 {motif}")

    def _soumettre(self, texte: str, pieces) -> None:
        """Un tour part au cerveau, SUR UN FIL. Jamais sur celui de Tk.

        `Orchestrateur.tour()` est synchrone et longuement bloquant : il
        consomme le flux du connecteur — chez Copilot une scrutation qui va
        jusqu'à trois minutes — et jusqu'à douze relances d'outils. L'appeler
        depuis `_phrase_entendue` gèlerait le fil d'interface, donc la pompe
        des questions, donc la PORTE : l'orchestrateur attendrait une réponse
        que la fenêtre n'est plus en état d'afficher. C'est le troisième point
        du contrat de fil, et il se paie en interblocage.
        """
        if not self.en_marche:
            self._dire("   (session arrêtée — ▶ Démarrer d'abord)")
            return
        if self.orchestrateur is None:
            cerveau, motif = self.registre.cerveau()
            self._dire(f"🧠 rien n'est parti : {motif}")
            return
        self._etat("think")
        threading.Thread(target=self._tour_de_travail, args=(texte, pieces),
                         name="tour-cerveau", daemon=True).start()

    def _tour_de_travail(self, texte: str, pieces) -> None:
        """Le tour, sur le fil. Ne lève jamais : une panne du cerveau n'est pas
        une panne de la session, et l'utilisateur doit pouvoir reparler."""
        try:
            resume = self.orchestrateur.tour(texte, pieces)
        except Exception as e:                                # noqa: BLE001
            logger.warning("🧠 le tour a levé : %s", e)
            self.after(0, self._dire, f"🧠 le tour n'a pas abouti : {e}")
            self.after(0, self._etat, "error")
            return
        self.after(0, self._tour_fini, resume)

    def _tour_fini(self, resume) -> None:
        """Ce qu'on montre du tour. **Fil Tk.**"""
        if resume.texte and (self._retours() != "voix" or self._parole_muette):
            self._dire(f"🤖 {resume.texte}")
        # CE QUI S'EST PASSÉ SE DIT, quand il s'est passé quelque chose. Une
        # ligne de comptes à chaque tour ordinaire noierait la conversation ;
        # un refus ou une pièce rejetée qu'on tait ferait raisonner l'un et
        # l'autre sur ce qui n'a pas eu lieu.
        details = []
        if resume.appels:
            details.append(f"{resume.appels} outil(s)"
                           + (f", {resume.refuses} refusé(s)"
                              if resume.refuses else ""))
        if resume.pieces_rejetees:
            details.append(f"{resume.pieces_rejetees} pièce(s) non transmise(s)")
        if resume.productions:
            details.append(f"{len(resume.productions)} production(s)")
        if details:
            self._dire("   (" + " · ".join(details) + ")")
        if resume.interrompu:
            self._dire(f"   ⏹ {resume.motif_arret}")
        if not resume.texte and not details:
            self._dire("   (le cerveau n'a rien rendu)")
        self._etat("ready" if self.en_marche else "stopped")

    # ==================================================================
    # La chaîne vocale — § 4.2
    # ==================================================================
    def _demarrer_voix(self) -> None:
        """Charge les moteurs et ouvre le micro. **Fil de travail.**

        La chaîne démarre À MOITIÉ quand il le faut : sans synthèse on lit à
        l'écran, sans détecteur de fin de tour on se fie au silence, sans
        empreinte on présume un seul utilisateur. Tout faire tomber parce
        qu'un modèle manque priverait de ce qui marchait.
        """
        # LA PROGRESSION SE DIT, moteur par moteur. Whisper met une vingtaine
        # de secondes et Kokoro autant : sans ces lignes, la fenêtre restait
        # muette une demi-minute après « ▶ Démarrer », et rien ne distinguait
        # « ça charge » de « ça a planté ».
        charges = {}
        for rang, metier in enumerate(mt.METIERS, 1):
            self._etape(rang, DIT_METIER.get(metier, metier))
            charges[metier] = mt.charger(metier, self.config_, logger)
            self._etape(rang, DIT_METIER.get(metier, metier),
                        fini=charges[metier] is not None,
                        motif="indisponible, on continue sans")
        absents = [m for m, v in charges.items() if v is None]

        # LE MÊME carnet que celui de l'onglet, quand il s'estampille pareil.
        # En rouvrir un second ici laissait deux objets sur le même fichier :
        # un rôle réglé à l'écran pendant la session était écrasé par la copie
        # de la chaîne au premier enrôlement.
        estampille = getattr(charges.get(mt.EMPREINTE), "modele", "")
        carnet = self._carnet_courant()
        if carnet is None or (estampille and carnet.modele != estampille):
            self.carnet, self._carnet_micro = None, ""
            self.carnet, _dit = cr.pour_le_micro(
                self.racine / str(self.config_.lire("core.voices_dir",
                                                    "mes_voix")),
                estampille or "aucun",
                # Le micro RÉELLEMENT ouvert, pas le champ de réglage : vide
                # veut dire « celui du système », et le prendre tel quel
                # cherchait un carnet nommé « defaut » qui n'existe pas — alors
                # que celui du micro branché était là, avec les voix et
                # l'autorité dedans.
                per.nom_effectif(self.config_))
            self.carnet.charger()
            self._carnet_micro = per.nom_effectif(self.config_)

        self.chaine = ch.Chaine(
            self.config_, ecoute=charges[mt.ECOUTE],
            transcription=charges[mt.TRANSCRIPTION],
            synthese=charges[mt.SYNTHESE], empreinte=charges[mt.EMPREINTE],
            fin_de_tour=charges[mt.FIN_DE_TOUR],
            roles=self.carnet.roles_du_micro(), voix=dict(self.carnet.voix),
            # La voix de l'assistant vient du CARNET : enregistrée depuis ce
            # qu'on a vraiment ENTENDU, elle vaut mieux qu'une empreinte prise
            # sur la sortie propre de la synthèse.
            assistant=self.carnet.assistant,
            sur_phrase=lambda p: self.after(0, self._phrase_entendue, p),
            sur_rejet=lambda m: self.after(0, self._dire, m),
            interruption=self.interruption,
            lecteur=lct.Lecteur(
                peripherique=self.config_.lire("core.output_device"),
                interrompu=self._interrompu),
            journal=logger)

        ok, motif = self.chaine.demarrer(
            self.config_.lire("core.input_device"))
        lignes = []
        if absents:
            lignes.append("🎧 non chargé : "
                          + ", ".join(DIT_METIER.get(a, a) for a in absents)
                          + " — le reste marche.")
        lignes.append("🎙 " + ("micro ouvert" if ok else f"micro : {motif}"))
        if not len(self.carnet):
            lignes.append("🔑 aucune voix enrôlée sur ce micro : clic droit "
                          "sur 🔑 pour en enrôler une. Sans autorité, les "
                          "validations vocales basculent à l'écran.")
        # LA SESSION EST OUVERTE MAINTENANT, et pas une seconde avant : c'est
        # ici que le micro écoute pour de bon. La pastille suit — elle restait
        # sur « lancement » alors qu'on pouvait parler, ou l'inverse.
        lignes.append("🟢 session ouverte — parle quand tu veux."
                      if ok else "⚠ session lancée SANS micro : ce que tu "
                                 "écris part quand même.")
        for ligne in lignes:
            self.after(0, self._dire, ligne)
        self.after(0, self._etat, "ready" if ok else "error")
        if charges[mt.SYNTHESE] is not None:
            # Sans cette empreinte, l'assistant ne se reconnaît pas et se coupe
            # lui-même dès la première syllabe.
            self.chaine.apprendre_ma_voix()
            # PUIS ON L'ANNONCE, à voix haute. L'ordre compte : l'empreinte
            # d'abord, sinon la toute première phrase de l'assistant se ferait
            # prendre pour quelqu'un qui parle et il se couperait lui-même.
            self.after(0, self._dire, f"🔊 {ch.PHRASE_ACCUEIL}")
            motif = self.chaine.annoncer()
            if motif:
                self.after(0, self._dire, f"   ({motif})")
            # ET ON LA GARDE. Apprise à chaque session, la voix de l'assistant
            # serait reperdue à chaque fermeture — et la toute première phrase
            # de la session suivante se ferait de nouveau prendre pour un
            # inconnu, donc couperait. Le carnet la range sous `__assistant__`,
            # à côté des voix, avec la même estampille de modèle.
            entendue = self.chaine.assistant_entendu
            if entendue and self.carnet is not None:
                self.carnet.assistant = entendue
                ecrit, dit = self.carnet.enregistrer()
                self.after(0, self._dire,
                           "🔊 voix de l'assistant apprise depuis le micro et "
                           "gardée au carnet." if ecrit
                           else f"🔊 voix apprise, mais le carnet n'a pas pu "
                                f"être écrit : {dit}")

    def _arreter_voix(self) -> None:
        chaine, self.chaine = self.chaine, None
        if chaine is not None:
            chaine.arreter()

    def _phrase_entendue(self, phrase) -> None:
        """Une phrase reconnue, d'un locuteur qui a le droit de parler."""
        qui = phrase.locuteur or "quelqu'un"
        if phrase.provisoire:
            qui += " (voix non enrôlée)"
        self._dire(f"🗣 {qui} : {phrase.texte}")
        if self.panneau_voix is not None and not phrase.provisoire:
            # Le 🎙 sur la dernière voix entendue : c'est la seule façon de
            # vérifier que l'application reconnaît bien QUI parle, et non
            # seulement qu'elle entend quelque chose.
            self.panneau_voix.entendue(phrase.locuteur)
        self.veilleur.au_moment_de_parler()
        for perdu in self.embarquement.ouvrir_tour():
            self._dire(f"📥 {perdu.apercu} — oublié, trop ancien")
        pieces = self.embarquement.relever() if phrase.peut_embarquer else []
        if pieces:
            self._dire(f"   (+{len(pieces)} pièce(s))")
        elif len(self.embarquement):
            # Le rôle décide aussi de la file : quelqu'un qui peut parler ne
            # peut pas forcément faire partir ce qui attend (§ 4.5, règle 1).
            self._dire("   (la file reste : cette voix ne peut pas la faire "
                       "partir)")
        self._etat_badge()
        # ET ÇA PART AU CERVEAU. Même point de jonction que la saisie clavier :
        # les deux voies produisent exactement le couple (texte, pièces) que
        # l'orchestrateur attend, et il n'y a donc qu'un seul endroit où l'on
        # décide qu'un tour a lieu.
        self._soumettre(phrase.texte, pieces)

    def _basculer_micro(self) -> None:
        if self.chaine is None:
            self._dire("🎙 la session n'est pas ouverte.")
            return
        coupe = self.chaine.micro is not None and self.chaine.micro.coupe
        self.chaine.couper_micro(not coupe)
        self._dire("🎙 micro " + ("rouvert" if coupe else "coupé"))

    def _ouvrir_carnet(self) -> None:
        """Le 🔑 de la barre mène au PANNEAU, il n'ouvre plus de fenêtre.

        Deux écrans pour le même carnet, c'est deux vues à tenir d'accord — et
        celle qu'on ne rafraîchit pas montre l'ancien rôle. Le panneau vit dans
        l'onglet, sous les yeux, et le bouton y conduit.
        """
        try:
            self.onglets.select(self._cadres[pn.PERIPHERIQUES].master.master)
        except Exception:                                     # noqa: BLE001
            pass
        if self.panneau_voix is not None:
            self.panneau_voix.peupler()

    def _enroler_voix(self) -> None:
        if self.chaine is None or self.carnet is None:
            self._dire("🔑 l'enrôlement demande une session ouverte : le micro "
                       "doit tourner pour entendre ta voix.")
            return
        uv.FenetreEnrolement(self, self.chaine, self.carnet,
                             apres=self._voix_enrolee, journal=logger)

    def _voix_enrolee(self, nom: str) -> None:
        self._dire(f"🔑 « {nom} » enrôlé — seul son vecteur est gardé, "
                   f"l'enregistrement est effacé.")
        # La chaîne relit le carnet : sans cela, la voix qu'on vient d'apprendre
        # ne serait reconnue qu'au prochain démarrage.
        if self.chaine is not None:
            self.chaine.roles = self.carnet.roles_du_micro()
            self.chaine.suivi.voix = dict(self.carnet.voix)
        if self.panneau_voix is not None:
            self.panneau_voix.peupler()

    # ==================================================================
    # Reprendre un « toujours autoriser » — § 3.5
    # ==================================================================
    def _maj_accords(self, evenement: str = "", accord=None) -> None:
        """Appelée par la mémoire, depuis N'IMPORTE QUEL fil.

        D'où le `after(0, …)` : toucher un widget hors du fil d'interface est
        le genre de faute qui marche mille fois puis casse une fois, sans
        rapport apparent avec la cause.
        """
        try:
            self.after(0, self._peindre_accords)
            if evenement == "retenu" and accord is not None:
                # On le DIT là où l'utilisateur vient de cliquer. La pastille
                # 🔓 suffirait à qui la cherche ; cette ligne s'adresse à qui
                # ne la connaît pas encore.
                self.after(0, self._dire,
                           f"🔓 « toujours » retenu pour {accord.libelle} — "
                           f"clique le 🔓 de la barre d'état pour revenir "
                           f"dessus (Ctrl+Maj+T).")
        except Exception:                                     # noqa: BLE001
            pass

    def _peindre_accords(self) -> None:
        try:
            self.accords.configure(text=ac.compte(self.porte.memoire))
        except Exception:                                     # noqa: BLE001
            pass

    def _ouvrir_accords(self) -> None:
        if not len(self.porte.memoire):
            # Le raccourci s'emploie sans regarder la barre. Ne rien faire
            # laisserait croire qu'il ne marche pas ; on RÉPOND que la réponse
            # est « rien à retirer ».
            self._dire("🔓 Aucun « toujours » en cours — chaque appel te "
                       "demande déjà.")
            return
        ac.FenetreAccords(self, self.porte.memoire, apres=self._accord_retire)

    def _accord_retire(self, n: int) -> None:
        self._dire(f"🔓 {n} « toujours » retiré{'s' if n > 1 else ''} — "
                   f"la question redevient systématique.")
        self._peindre_accords()

    def _editer_table(self, champ) -> None:
        """Le bouton « Régler… » d'une table imbriquée — § 4.5, § 9.

        Reconstruire l'onglet après l'enregistrement n'est pas un raffinement :
        le résumé affiché à côté du bouton vient de la table, et le laisser
        périmé ferait lire l'ancien réglage à côté du nouveau.
        """
        fen = tb.ouvrir(self, champ.chemin, self.config_, apres=self._batir,
                        **({"autorite_connue": self._autorite_connue()}
                           if champ.chemin == "core.validations" else {}))
        if fen is None:
            self._dire(f"⚙️ « {champ.libelle} » n'a pas encore d'éditeur — "
                       "la table reste telle quelle, elle n'est pas écrasée.")

    def _autorite_connue(self):
        """Une voix a-t-elle l'autorité ? `None` quand on n'en sait rien.

        Le distinguer de `False` évite d'avertir à tort : une alarme qui crie
        sans raison est une alarme qu'on cesse de lire.
        """
        contexte = self._contexte_vocal() or {}
        return contexte.get("autorite") if "autorite" in contexte else None

    # ==================================================================
    # Les sources de l'utilisateur — § 4.5
    # ==================================================================
    # ==================================================================
    # Les outils de confidentialité — un par genre, § 5.2
    # ==================================================================
    def _capturer_brut(self, ecrans: str = ""):
        """Ce que le corps sait faire, et qu'un module ne refait pas.

        Rend des pièces BRUTES : c'est la vue prêtée au module qui les fait
        traverser le sas, avec l'identité du module. Filtrer ici appliquerait
        la politique du corps à la place de celle du mod.
        """
        return [ct.Piece(genre=ct.IMAGE, nom=c.nom, octets=c.octets,
                         origine="capture")
                for c in src.capturer(ecrans)]

    def _embarquer(self, piece) -> str:
        """Ce que le veilleur dépose. Le badge suit tout de suite."""
        identifiant = self.embarquement.deposer(piece)
        self.after(0, self._etat_badge)
        return identifiant

    def _capturer(self) -> None:
        """📸 — le geste EST l'intention. Rien à interpréter derrière.

        Distinct de `_capturer_brut` à dessein : l'un est la CAPACITÉ prêtée
        aux modules, qui rend des pièces brutes filtrées avec l'identité du
        module ; l'autre est le GESTE de l'utilisateur, filtré avec la
        politique du corps et déposé en file. Les confondre ferait passer une
        capture du modèle pour une capture de l'utilisateur.
        """
        brutes = self._capturer_brut("")
        if not brutes:
            self._dire("📸 Aucun écran n'a pu être capturé.")
            return
        retenues = 0
        for piece in brutes:
            v = self.sas.traverser(piece, origine="capture")
            if v.retenue:
                self.embarquement.deposer(v.piece)
                retenues += 1
            else:
                self._dire(f"📸 {piece.nom} — {v.motif}")
        if retenues:
            self._dire(f"📸 {retenues} écran(s) en file.")
        self._etat_badge()

    def _joindre_presse(self) -> None:
        """📋 — embarquer le presse-papier MAINTENANT, quelle que soit la
        politique de ramassage.

        C'est un geste explicite : il passe outre `jamais` comme outre
        `dernier`, parce que l'utilisateur vient de le demander. Il ne passe
        pas outre le SAS — l'automatisme et le geste portent tous deux sur le
        déclenchement, jamais sur le filtrage (§ 4.5).
        """
        genre = self.veilleur.presse.genre_disponible()
        if not genre:
            self._dire("📋 le presse-papier est vide.")
            return
        piece = self.veilleur.presse.lire(genre)
        if piece is None:
            self._dire("📋 rien d'utilisable dans le presse-papier.")
            return
        self.veilleur.marquer()      # ce qu'on vient de prendre est vu
        v = self.sas.traverser(piece, origine="presse")
        if v.retenue:
            self.embarquement.deposer(v.piece)
            self._dire(f"📥 {src.apercu_de(v.piece)}")
        else:
            self._dire(f"📋 non embarqué — {v.motif}")
        self._etat_badge()

    def _etat_badge(self) -> None:
        try:
            self.badge_file.configure(text=self.embarquement.badge())
        except Exception:                                     # noqa: BLE001
            pass

    def _ouvrir_file(self) -> None:
        """La file, pour la relire et en retirer. Non modale."""
        articles = self.embarquement.articles()
        if not articles:
            return
        w = tk.Toplevel(self)
        w.title("Ce qui partira avec ta prochaine phrase")
        w.configure(bg=th.BG)
        w.transient(self)
        w.geometry("560x300")
        ttk.Label(w, text="Sélectionne ce que tu ne veux pas envoyer, puis "
                          "« Retirer ».", style="Faible.TLabel",
                  wraplength=520, justify="left").pack(anchor="w", padx=10,
                                                       pady=(10, 6))
        liste = tk.Listbox(w, bg=th.BG_ALT, fg=th.FG,
                           selectbackground=th.ACCENT, activestyle="none",
                           highlightthickness=0, borderwidth=0,
                           selectmode="extended")
        liste.pack(fill="both", expand=True, padx=10)
        for a in articles:
            liste.insert("end", a.apercu)

        def retirer():
            for i in reversed(liste.curselection()):
                self.embarquement.oublier(articles[i].identifiant)
                liste.delete(i)
            self._etat_badge()
            if not len(self.embarquement):
                w.destroy()

        barre = ttk.Frame(w)
        barre.pack(fill="x", padx=10, pady=8)
        ttk.Button(barre, text="Fermer",
                   command=w.destroy).pack(side="right")
        ttk.Button(barre, text="Retirer",
                   command=retirer).pack(side="right", padx=(0, 6))

    # ==================================================================
    # OÙ L'AGENT TAPE — § 12 : c'est le FOCUS qui désigne
    # ==================================================================
    # Il fallait désigner la fenêtre dans une liste, avant chaque séquence.
    # Le geste coûtait plus que la frappe ne faisait gagner, et un outil qu'on
    # n'emploie pas ne protège personne. L'agent tape désormais LÀ OÙ
    # L'UTILISATEUR TRAVAILLAIT — il n'y a rien à armer, rien à retirer.
    #
    # Ce n'est PAS « la fenêtre au premier plan ». Au moment de la frappe, la
    # fenêtre devant est presque toujours la NÔTRE : la porte vient d'afficher
    # sa question, ou l'utilisateur vient de cliquer « oui » dans la bulle.
    # On retient donc la dernière fenêtre au premier plan qui n'était pas à
    # nous, relevée par la pompe (`core/cible.py`).
    #
    # Et puisque plus rien ne s'arme, la seule protection restante est la
    # PORTE : sa question NOMME la fenêtre où le texte va partir.
    def _suivre_le_focus(self) -> None:
        """Relève où travaille l'utilisateur. Appelée à chaque battement."""
        try:
            self.cible.observer()
        except Exception:                                     # noqa: BLE001
            pass

    def _nos_fenetres(self, f) -> bool:
        """Cette fenêtre est-elle une des nôtres ?

        Par la POIGNÉE d'abord — c'est exact — et par le titre ensuite, qui
        rattrape les bulles et les fenêtres d'outil dont on ne tient pas la
        liste. Se tromper ici fait taper l'agent dans sa propre commande.
        """
        try:
            poignees = {int(self.winfo_id())}
        except Exception:                                     # noqa: BLE001
            poignees = set()
        for enfant in self.winfo_children():
            try:
                if isinstance(enfant, tk.Toplevel):
                    poignees.add(int(enfant.winfo_id()))
            except Exception:                                 # noqa: BLE001
                pass
        return (int(getattr(f, "handle", 0)) in poignees
                or "VocalAgent" in (getattr(f, "titre", "") or ""))

    @staticmethod
    def _ecrire(widget, texte: str) -> None:
        try:
            widget.configure(state="normal")
            widget.insert("end", texte + "\n")
            widget.see("end")
            widget.configure(state="disabled")
        except Exception:                                     # noqa: BLE001
            pass

    def _fermer(self) -> None:
        try:
            self.veilleur.arreter()
        except Exception:                                     # noqa: BLE001
            pass
        self.interruption.lever("fermeture", definitif=True)
        self.file.interrompre("fermeture", definitif=True)
        for ident in list(self.registre.entrees):
            try:
                self.registre.desactiver(ident)
            except Exception:                                 # noqa: BLE001
                pass
        self.destroy()


def _lire(p: Path) -> bytes:
    try:
        return p.read_bytes()
    except OSError:
        return b""


def _infobulle(widget, texte: str) -> None:
    """Une infobulle sombre. Les icônes portent la moitié du sens de la barre ;
    sans elles, il faut pouvoir demander ce qu'elles veulent dire."""
    boite = {}

    def montrer(_e=None):
        if boite.get("t") or not texte:
            return
        t = tk.Toplevel(widget)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        tk.Label(t, text=texte, background=th.BG_SEL, foreground=th.FG,
                 padx=8, pady=4, font=th.EMOJI).pack()
        x = widget.winfo_rootx()
        y = widget.winfo_rooty() - 30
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


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s",
                        stream=sys.stdout)
    Fenetre(Path(__file__).resolve().parent.parent.parent).mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
