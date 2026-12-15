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
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from core import coffre as cfr
from core import config as cf
from core import contrats as ct
from core import entete as ent
from core import inventaire as inv
from core import journal_session as jsn
from core import modeles as md
from core import panneau as pn
from core import peripheriques as per
from core import politique as pol
from core import reactivite as rea
from core.hote import HoteCorps
from core import orchestrateur as orc
from core.porte.porte import Memoire, Porte
from core.porte import validation as vd
from core.porte.questions import (ANNONCE, ARBITRAGE, ECRAN, EMBARQUEMENT,
                                  FileQuestions, Question)
from core import cible as cb
from core import racine as rc
from core import sources as src
from core import relance as rl
from core.registre import DROITS_CORPS, Registre
from core.sas import Sas, DELAI_PROPOSER_S
from core.ui import BATTEMENT_MS
from core.ui import accords as ac
from core.ui import fichier as fi
from core.ui import feutre as ft
from core.voix import filtre_parole as fp
from core.ui import incident as inc
from core.ui import image as ig
from core.ui import requetes as rq
from core.ui import secret as sc
from core.ui import tables as tb
from core.ui import theme as th
from core.ui.bulles import Zone
from core.ui.pompe import Pompe
from core.ui.rendu import BlocRepliable, RenduPanneau
from core.ui import voix as uv
from core.voix import arbitrage as av
from core.voix import carnet as cr
from core.voix import chaine as ch
from core.voix import anticipation as an
from core.voix import echelle as ec
from core.voix import roles as vr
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

# TROIS SITUATIONS, ET IL N'Y EN AVAIT QUE DEUX.
#
# La barre se grisait sur `en_marche or cle == "voix"` — donc « session ou
# pas ». Or `en_marche` passe à vrai AVANT que les moteurs commencent à se
# charger : pendant les trente à quarante secondes du lancement, tous les
# boutons étaient vifs alors que rien n'était prêt. Cliquer sur 🎙 ou ⏭ ne
# faisait rien, ou pire, tombait sur une chaîne encore absente — et
# l'utilisateur en déduisait que le bouton ne marchait pas.
#
# Un bouton qui répond parfois n'apprend rien. Un bouton grisé, lui, dit
# exactement ce qu'il faut : pas maintenant.
# LES DEUX VUES DE L'ÉCRAN PRINCIPAL — § l'écran dynamique.
#
# « Historique » par défaut, et ce n'est pas une timidité : c'est la vue qui
# porte la conversation, donc celle qu'on veut trouver en ouvrant. « En direct »
# se choisit quand on attend quelque chose.
VUE_HISTORIQUE, VUE_DYNAMIQUE = "historique", "dynamique"

# UNE ICÔNE PAR VERBE. Elle porte l'information avant que la phrase soit lue —
# c'est ce qui permet de LEVER LES YEUX plutôt que de lire.
ICONE_ETAPE = {
    orc.REFLECHIT: "🧠",
    orc.PARLE: "💬",
    orc.REGARDE: "👀",
    orc.AGIT: "⚙",
    orc.FINI: "✅",
    orc.REPOS: "⏸",
}

# Combien d'étapes on garde sous les yeux. Au-delà, on ne lit plus : on fait
# défiler. Et une zone qui grossit sans borne finit par coûter plus cher à
# redessiner que le tour à s'exécuter.
ETAPES_GARDEES = 40

# LES CASES DU SCHÉMA, dans l'ordre où la boucle les traverse. C'est
# `Orchestrateur.tour()` qu'on dessine, pas une idée de ce qu'un agent fait :
# envoyer, lire le flux, appeler les outils, recommencer, répondre.
#
# « il agit » et « il regarde » PARTAGENT UNE CASE, et c'est voulu : ce sont
# deux façons d'appeler un outil, au même moment de la boucle. Leur donner
# deux cases ferait croire à deux étapes successives, et l'on chercherait la
# seconde après la première.
CASES_SCHEMA = (
    (orc.REFLECHIT, "réfléchit"),
    (orc.REGARDE, "regarde"),
    (orc.AGIT, "agit"),
    (orc.FINI, "répond"),
)
HAUTEUR_CASE = 34
HAUTEUR_SCHEMA = 78

ARRET, LANCEMENT, SEANCE = "arret", "lancement", "seance"

# La situation, déduite de l'état affiché — une seule source, celle que la
# pastille montre déjà. La déduire ailleurs ferait deux vérités.
SITUATION = {"stopped": ARRET, "loading": LANCEMENT}

# Les boutons de la barre : (clé, icône, infobulle, méthode, situations où il a
# un sens). Ils vivent dans une table plutôt qu'en dur, pour que « ce bouton
# a-t-il un sens dans cet état ? » se règle en un seul endroit — et la
# cinquième colonne est enfin cet endroit-là.
TOUJOURS = (ARRET, LANCEMENT, SEANCE)
PREPARER = (LANCEMENT, SEANCE)
# LE TEMPS QU'IL FAUT AU BUREAU POUR SE REDESSINER SANS NOUS. `withdraw()` rend
# la main tout de suite ; le compositeur, lui, repeint à l'image suivante. Sans
# cette attente, la capture prise dans la foulée montre encore la fenêtre — on
# aurait donc tout le coût du masquage et aucun de son bénéfice.
#
# Cent cinquante millisecondes : environ neuf images à 60 Hz, imperceptible pour
# qui vient de cliquer 📸, et large sur un poste qui rame. C'est le seul chiffre
# à toucher si une capture montre encore un bord de fenêtre.
MASQUER_MS = 150

BOUTONS = (
    # 🎙 exige la CHAÎNE, qui n'existe qu'une fois les moteurs chargés.
    ("micro",    "🎙", "Couper ou rouvrir le micro", "_basculer_micro",
     (SEANCE,)),
    # 🔑 A ÉTÉ RETIRÉ, et il faut dire pourquoi plutôt que de le laisser
    # disparaître sans trace.
    #
    # Il ne FAISAIT rien : il sélectionnait l'onglet Vocal, où le panneau du
    # carnet se trouve déjà, et le repeuplait. Un bouton dont toute l'action
    # est « va voir ailleurs » double une navigation qui existe — l'onglet est
    # à deux centimètres — et occupe une place dans une barre où chaque icône
    # doit se justifier. L'enrôlement, lui, n'est pas perdu : il se déclenche
    # depuis le panneau lui-même (`PanneauCarnet(..., enroler=…)`), qui est
    # l'endroit où l'on regarde les voix.
    # Les trois qui PRÉPARENT ce qui partira : ils remplissent la file
    # d'embarquement, et rien n'empêche de la remplir pendant que les moteurs
    # chargent. À l'arrêt, en revanche, la file ne survivrait pas au démarrage
    # suivant — elle se vide avec la session.
    ("presse",   "📋", "Embarquer le presse-papier maintenant",
     "_joindre_presse", PREPARER),
    ("capturer", "📸", "Capturer l'écran", "_capturer", PREPARER),
    ("joindre",  "📥", "Déposer un fichier", "_deposer", PREPARER),
    # ⏭ et ⏹ portent sur un TOUR. Pendant le lancement il n'y en a pas, et
    # pour arrêter la session il y a ⏹ Arrêter, qui reste vif lui.
    ("skip",     "⏭", "Passer la phrase en cours (Échap) — clic droit ou "
                      "Maj+Échap : verrouiller, et passer TOUTES les synthèses "
                      "jusqu'à nouvel ordre", "_passer", (SEANCE,)),
    ("stop",     "⏹", "Interrompre le tour", "_stop", (SEANCE,)),
    # LE FIL À ZÉRO, PAS LA SESSION. Les moteurs de voix restent chargés, le
    # navigateur reste ouvert, l'authentification reste payée : seule la
    # conversation repart vide. C'est le geste de la dernière chance, quand un
    # échange s'est embrouillé au point qu'on n'en tire plus rien — et il
    # DEMANDE CONFIRMATION, parce qu'il jette le contexte.
    #
    # Il exige un CERVEAU, qui n'est pas encore branché au lancement.
    ("neuf",     "🔄", "Nouvelle discussion avec le cerveau",
     "_nouvelle_discussion", (SEANCE,)),
    # 🐞 VIT PARTOUT, session arrêtée comprise — et c'est le point : on signale
    # une panne quand ça ne marche pas, donc souvent quand rien ne tourne. Un
    # bouton de signalement qui exige une session ouverte manque exactement le
    # cas où l'on en a besoin.
    ("incident", "🐞", "Signaler un incident", "_signaler", TOUJOURS),
    # 🔊 RELIRE. Une réponse se manque pour trois fois rien — quelqu'un entre
    # dans la pièce, le casque glisse, on regardait ailleurs. Sans ce bouton, la
    # seule façon de la réentendre était de reposer la question, donc de
    # consommer un tour et d'obtenir une AUTRE réponse. Il exige la séance,
    # parce qu'il exige la chaîne vocale.
    ("relire",   "🔊", "Relire la dernière réponse à voix haute", "_relire",
     (SEANCE,)),
    # LE RÉGIME EST VIF PARTOUT, session arrêtée comprise, et c'est le point :
    # on verrouille AVANT de partager son écran, pas après. Son icône DIT le
    # régime courant — un bouton qui garderait le même dessin dans les trois
    # positions obligerait à ouvrir un menu pour savoir où l'on en est.
    ("regime",   "🛡", "Régime de séance", "_menu_regime", TOUJOURS),
)

# L'icône dit le régime, et le libellé dit ce qu'il FAIT — pas son nom. « Le
# corps répond seul aux lectures locales » se comprend sans avoir lu la
# documentation ; « autonome » ne se comprend qu'après.
ICONE_REGIME = {pol.PRUDENT: "🛡", pol.AUTONOME: "⚡",
                pol.VERROUILLE: "🔒", pol.NEVERMIND_EMBARQUE: "📤",
                pol.NEVERMIND: "🏳"}


# Un outil PAR GENRE, et la table dit lesquels existent (§ 5.2). Un genre
# absent d'ici rend « pas d'outil » : le sas applique alors le repli de son
# genre, ce qui est le comportement juste — et non « rien à masquer ».
PRESENTATEURS = {
    ct.TEXTE: ft.presenter,
    ct.IMAGE: ig.presenter,
    ct.FICHIER: fi.presenter,
    # `secret` n'est PAS un genre de pièce (cf. contrats.py) : il n'entre
    # jamais par `_confidentialiser`, seulement par `_demander_secret`. Il
    # partage la file et le battement, pas le vocabulaire — et c'est pour cela
    # qu'il est absent de `MOTIFS_OUTIL`, dont l'absence d'une clé signifie
    # « aucun outil pour ce genre ».
    ct.SECRET: sc.presenter,
}

# Ce que chaque moteur FAIT, pour la ligne de progression. « transcription »
# est le nom du métier dans le code ; ce n'est pas ce qu'on lit en attendant.
DIT_METIER = {
    mt.ECOUTE: "détection de la parole",
    mt.TRANSCRIPTION: "transcription (Whisper — le plus long)",
    mt.SYNTHESE: "synthèse vocale",
    mt.EMPREINTE: "reconnaissance des voix",
    mt.FIN_DE_TOUR: "détecteur de fin de phrase",
    mt.CHEVAUCHEMENT: "détection de voix superposées",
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
            # LE NIVEAU VOYAGE AVEC LE MESSAGE, et ce n'est pas un détail de
            # mise en forme. Un AVERTISSEMENT d'un mod — « approuve la
            # connexion sur ton téléphone, le nombre est 88 » — atterrissait
            # dans l'onglet Journal, que personne ne regarde pendant qu'il
            # attend son écran de connexion. Il se lisait donc comme une
            # absence de message, et l'on croyait la fonction muette.
            self.boite.put_nowait((record.levelno, record.getMessage()))
        except Exception:                                     # noqa: BLE001
            pass


def espaces(racine: Path) -> dict:
    """OÙ LE REGISTRE CHERCHE LES MODS. Nommé une fois, ici.

    La fenêtre le sait, et `--montrer-config` doit le savoir aussi — sans quoi
    le rapport décrirait un registre composé autrement que celui qui tourne,
    c'est-à-dire exactement le mensonge qu'il existe pour lever.
    """
    return {"mcp": racine / "MCP", "ai": racine / "AIConnector"}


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

        # QUEL FIL EST CELUI DE TK. Retenu ici, où l'on en est sûr : `__init__`
        # tourne sur la boucle. Il sert à `_sur_le_fil_tk`, qui doit savoir
        # appeler directement plutôt que de s'attendre lui-même.
        self._fil_tk = threading.get_ident()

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
        # LA FILE PARTAGE LE DRAPEAU, elle n'en tient plus un second. Voir
        # `FileQuestions` : les deux se levaient ensemble et un seul se
        # baissait, et l'autre restait levé pour le reste de la séance.
        self.file = FileQuestions(interruption=self.interruption)
        # LA MÉMOIRE REÇOIT LA CONFIGURATION. C'est ce qui permet à un
        # « Toujours » de basculer le réglage correspondant — en mémoire, pas
        # sur le disque — et au retrait de le remettre exactement comme il
        # était. Sans elle, le blanc-seing restait invisible : l'onglet
        # annonçait « demander » pendant que la porte accordait sans demander.
        # ET LA PORTE SAIT ANNONCER. Le mode « prévenir » d'un droit
        # (§ 3.4) exécute et affiche une bulle ; sans ce branchement il
        # retomberait sur le journal, c'est-à-dire nulle part pour qui regarde
        # l'écran. Un mode choisi POUR être prévenu et qui ne prévient pas est
        # pire que son absence : l'utilisateur croit voir passer les gestes.
        #
        # `module="core"` : c'est le corps qui annonce, pas le mod dont
        # l'appel a déclenché la bulle. Le lui attribuer le rendrait
        # retirable par lui, et un mod pourrait effacer la trace de son propre
        # geste.
        self.porte = Porte(self.config_, self.file,
                           # LE SAS RÉPOND SUR LE RETOUR — branché par une
                           # lambda parce qu'il est monté APRÈS la porte. Sans
                           # ce fil, la porte n'offrirait jamais « masqué » et
                           # la seconde question reviendrait.
                           # Les réglages qui RESSERRENT, dictés par le sas
                           # — c'est lui qui connaît le vocabulaire de la
                           # confidentialité. Même montage tardif que
                           # `question_de_retour` : le sas naît après la porte.
                           reglages_confidentiels=lambda e, i: (
                               self.sas.reglages_pour_confidentialiser(e, i)
                               if getattr(self, "sas", None) else {}),
                           question_de_retour=lambda g, e, i: (
                               self.sas.interrogerait(g, e, i)
                               if getattr(self, "sas", None) else False),
                           memoire=Memoire(sur_changement=self._maj_accords,
                                           cfg=self.config_),
                           contexte_vocal=self._contexte_vocal,
                           annonce=lambda titre, message: self._annoncer(
                               "core", titre, message))
        # Les outils de confidentialité s'appellent depuis un fil de TRAVAIL
        # et doivent ouvrir une fenêtre : ils passent donc par une file, comme
        # les questions (§ 3.5). Sans elle, le sas appellerait Tk depuis un
        # fil qui n'est pas le sien.
        self.outils = rq.FileOutils()
        # ET LE SAS SAIT ENFIN À QUI DEMANDER.
        #
        # Il était monté sans `questionner`. Tant que la politique générale
        # valait `autoriser`, il ne demandait jamais et le trou ne se voyait
        # pas ; le jour où le défaut est passé à `imposer`, TOUT ce qui devait
        # remonter s'est mis à être refusé par « personne ne peut répondre à la
        # question d'embarquement » — sans qu'aucune fenêtre s'ouvre.
        #
        # Relevé en séance : l'utilisateur accorde la capture d'écran, aucune
        # seconde fenêtre ne paraît, et Copilot reçoit « la capture a été
        # refusée ou n'a rien laissé passer ». Un réglage qui promet une
        # question et n'en pose aucune est pire que pas de réglage : il refuse
        # en silence au nom d'un arbitrage qui n'a pas eu lieu.
        self.sas = Sas(self.config_, confidentialiser=self._confidentialiser,
                       questionner=self._question_embarquement)
        self.registre = Registre(espaces(self.racine), self.config_)
        # La fenêtre où l'agent a le droit de taper. Elle est du CORPS : si
        # le mod la choisissait, le modèle choisirait où taper (§ 12).
        self.cible = cb.Cible(prevenir=self._dire,
                              est_a_nous=self._nos_fenetres)

        # Les sources de l'utilisateur — § 4.5. Elles ne dépendent d'aucun mod :
        # copier, capturer et parler doit marcher avec tout décoché.
        self.embarquement = src.FileEmbarquement()
        self.veilleur = src.Veilleur(self.config_, self.sas,
                                     deposer=self._embarquer)
        # LA SONNETTE — § 3.6. Un module qui a lancé un travail de fond peut
        # réclamer un tour pour en rendre le résultat. Elle ne déclenche rien
        # elle-même : elle met en file et prévient, et c'est la fenêtre qui
        # décroche quand elle est libre. C'est ce qui garde la priorité à
        # l'utilisateur — un module ne choisit pas le moment où il coupe.
        self.sonnette = rl.Sonnette(prevenir=self._sonnerie_deposee,
                                    journal=logger)
        self.hote = HoteCorps(config=self.config_, registre=self.registre,
                              porte=self.porte, file=self.file, sas=self.sas,
                              interruption=self.interruption,
                              ressources={"cible": self.cible},
                              sonnette=self.sonnette,
                              capturer=self._capturer_brut,
                              ecrire_presse=self.veilleur.ecrire,
                              demander_secret=self._demander_secret,
                              # ET LE SORT DU SECRET : refusé par la page, on
                              # ne le ressert pas du coffre ; accepté, on
                              # propose alors — et alors seulement — de le
                              # ranger.
                              secret_refuse=self._secret_refuse,
                              secret_valide=self._secret_valide,
                              # UNE LISTE APPRISE À CHAUD SE REPEINT : les
                              # assistants relevés dans la console paraissent
                              # dans l'onglet Cerveau sans qu'on les
                              # redemande — et sans rien écrire sur le disque.
                              options_apprises=self._options_apprises,
                              parametre_appris=self._parametre_appris,
                              annoncer=self._annoncer,
                              # ET DE QUOI RETIRER CE QUI A CESSÉ D'ÊTRE VRAI.
                              # Une annonce n'attend pas de réponse : sans ce
                              # chemin, rien ne peut la fermer avant son
                              # échéance, même quand son objet a disparu.
                              retirer_annonce=self._retirer_annonce,
                              # « La session vit-elle ? » et non « suis-je
                              # interrompu ? » : un travail de fond ne s'arrête
                              # que sur un ⏹, jamais sur un barge-in.
                              session_vivante=lambda: bool(self.en_marche),
                              # LE COFFRE EST UNE RESSOURCE DU CORPS, comme
                              # l'écran et le presse-papier. On prête de quoi
                              # l'OUVRIR : un mod ne connaît ni son chemin ni
                              # son maître, donc il ne peut pas désigner un
                              # autre fichier que celui qui est réglé — et le
                              # maître se demande une fois pour toute
                              # l'application, pas une fois par mod.
                              ouvrir_coffre=self._coffre_ouvert,
                              workspace=self.racine / "workspace")
        # Le coffre naît fermé et sans maître : l'ouvrir demanderait un mot de
        # passe au démarrage de chaque session, pour un service dont on ne se
        # servira peut-être pas — et la question tomberait pendant le
        # chargement des moteurs, au moment où l'on regarde ailleurs.
        self.coffre: Optional[cfr.Coffre] = None
        # Ce qu'on ne REPROPOSERA plus de ranger, pour cette session. Voir
        # `_proposer_au_coffre` : reposer la question à chaque démarrage à qui
        # a dit non fait cliquer sans lire.
        self._coffre_refuse: set[str] = set()
        # LES SECRETS DONT ON ATTEND LE SORT. Clé (module, cle) → ce qu'on a
        # fourni : `("coffre", "")` si l'entrée du coffre a servi, `("saisi",
        # valeur, libelle)` si l'utilisateur l'a tapé. Une valeur tapée n'est
        # proposée au coffre qu'une fois VALIDÉE par le module — pas avant.
        self._secrets_en_attente: dict[tuple[str, str], tuple] = {}
        # Ceux que la page vient de REFUSER : le coffre ne sert plus pour eux
        # tant qu'une saisie n'a pas marché, et cette saisie-là remplacera
        # l'entrée périmée.
        self._secrets_refuses: set[tuple[str, str]] = set()
        # La chaîne vocale est construite VIDE : les moteurs se chargent au
        # démarrage de la session, pas à l'ouverture de la fenêtre. Charger un
        # demi-gigaoctet pour afficher un onglet de réglages ferait attendre
        # quelqu'un qui venait juste régler son micro.
        self.chaine: Optional[ch.Chaine] = None
        # La dernière réponse du modèle, telle qu'elle a été prononcée. Elle
        # sert au 🔊 et à rien d'autre — voir `_relire`.
        self._derniere_reponse = ""
        self._fil_relecture: Optional[threading.Thread] = None
        # L'orchestrateur naît AVEC la session, pas avec la fenêtre : construire
        # le canal d'outils à l'ouverture de l'écran ouvrirait une console Edge
        # pour quelqu'un venu régler son micro.
        self.orchestrateur: Optional[orc.Orchestrateur] = None
        # La dernière réponse a-t-elle pu être PRONONCÉE ? Réglé « à la voix
        # seulement », un poste sans synthèse perdrait le tour en silence.
        self._parole_muette = False
        # La réponse du tour a-t-elle déjà été écrite dans le fil ? Elle l'est
        # AVANT d'être prononcée — une phrase met plusieurs secondes à se dire,
        # et la lire après l'avoir entendue ne sert à rien.
        self._reponse_ecrite = False
        # QUI A ÉCRIT LA DERNIÈRE LIGNE DU FIL. La réponse arrive maintenant
        # phrase par phrase : répéter le 🤖 devant chacune donnerait une
        # colonne de robots pour un seul tour de parole. On ne le pose donc
        # qu'au CHANGEMENT d'auteur — c'est là qu'il dit quelque chose — et les
        # phrases qui suivent se déroulent dessous, alignées.
        self._dernier_au_fil = ""
        # Un tour est-il en vol ? La sonnette ne décroche que si non : deux
        # tours en parallèle sur le même cerveau mêleraient deux conversations.
        self._tour_en_vol = False
        # LE FIL QUE CE DRAPEAU PRÉTEND DÉCRIRE. Voir `_soumettre` : sans lui,
        # « un tour est en vol » ne peut jamais être démenti, et un tour bloqué
        # mure l'application pour le reste de la session.
        self._fil_tour: Optional[threading.Thread] = None
        # Ce qui a été dit PENDANT un tour, et qui part dès qu'il se termine.
        # Une seule place : voir `_mettre_en_attente`.
        self._en_attente: Optional[tuple] = None
        # LA FILE DE L'ENVOI ANTICIPÉ — § 8.1. Distincte de `_en_attente`, et
        # il faut dire pourquoi : celle-ci garde une parole dite PENDANT qu'un
        # tour vole et la rend à la fin du tour ; celle-là garde un morceau en
        # attendant la CLÔTURE d'un tour qu'on vient d'interrompre. Les
        # confondre reviendrait à faire partir le morceau à la fin du tour
        # interrompu — c'est-à-dire exactement une fois trop tard, puisque
        # c'est l'interruption qui l'a provoqué.
        self._garde = an.Garde(journal=logger)
        # L'outil à effet que la réponse jetée avait lancé, à dire dans la
        # suite (§ 9.3). Il se consomme avec elle.
        self._outil_parti = ""
        # L'ENVELOPPE D'UNE LECTURE QU'ON VIENT DE JETER — § 6.2 point 3.
        #
        # Elle est POSÉE À L'INSTANT DE LA COUPURE et consommée par la
        # prochaine parole qui part : entre les deux il y a Whisper,
        # c'est-à-dire deux à onze secondes. La durée décide tout de suite,
        # le texte arrive après — et l'enveloppe doit porter l'état de la
        # lecture AU MOMENT OÙ ON L'A COUPÉE, pas celui d'une lecture qui
        # n'existe plus.
        self._enveloppe_interruption = ""
        # LE JETON DE SESSION — § 3.5. Les deux chargements tournent sur des
        # fils de travail qui vivent trente à quarante secondes, et rien ne les
        # rappelait : un ⏹ pendant le lancement ne les touchait pas.
        #
        # Le défaut se voyait à l'usage, et il est vicieux. `_arreter_voix()`
        # fait `chaine, self.chaine = self.chaine, None` — mais si le fil n'a
        # pas ENCORE assigné `self.chaine`, l'arrêt ne trouve rien à arrêter.
        # Le fil finit son chargement, assigne une chaîne toute neuve et
        # prononce l'accueil : la session qu'on croyait coupée repart seule. En
        # relançant, on en obtenait deux, et deux messages d'accueil.
        #
        # Chaque ▶ et chaque ⏹ incrémentent ce compteur. Un fil retient sa
        # valeur au départ et se tait dès qu'elle a bougé — c'est ce qui rend
        # un fil PÉRIMÉ reconnaissable, ce qu'un simple `en_marche` ne dit pas
        # (relancer le remet à vrai, et le vieux fil s'y croirait encore).
        self._session = 0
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
        # LE CANAL VOCAL A ENFIN QUELQU'UN AU BOUT. La grille du § 9 choisissait
        # « vocal », la pompe cherchait un présentateur vocal, et il n'y en
        # avait pas : chaque question réglée « à la voix » repartait à
        # l'écran avec une ligne de journal pour seule explication. L'arbitre
        # (`core/voix/arbitrage.py`) pose la question en une phrase, montre la
        # bulle en miroir, et juge la prochaine phrase entendue.
        self.arbitre = av.Arbitre(dire=self._dire_a_la_voix,
                                  montrer=self.zone.presenter,
                                  retirer=self.zone.retirer,
                                  en_cours=self.file.en_cours, journal=logger)
        self.pompe = Pompe(self.file, ecran=self.zone.presenter,
                           vocal=self.arbitre.presenter)
        self.pompe.brancher(self, BATTEMENT_MS)
        # Les outils ont leur propre battement, sur le même rythme : une
        # fenêtre de feutre n'est pas une question, et les mêler ferait
        # dépendre l'une de la file de l'autre.
        self.after(BATTEMENT_MS, self._battre_outils)
        self.after(200, self._vider_journal)
        self._raccourcis()

        # « NEVERMIND » NE SE GARDE PAS d'une séance à l'autre. On le dit,
        # parce qu'un régime qui change tout seul sans le dire est pire que
        # celui qu'on croyait avoir.
        _dit = pol.au_demarrage(self.config_, logger)
        if _dit:
            self._dire(f"🔒 {_dit}")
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

        # DEUX VUES DU MÊME TOUR, et une bascule au-dessus.
        #
        # L'historique dit ce qui EST ARRIVÉ ; il ne dit rien pendant que ça
        # arrive. Rapporté trois fois : « on ne sait pas trop ce que fait le
        # modèle entre deux interactions vocales » — l'application se tait dix
        # à soixante secondes, et rien ne distingue « il réfléchit » de « il
        # est planté ».
        #
        # Deux vues plutôt qu'une seule enrichie : mêler l'état courant au fil
        # écrirait une ligne par appel d'outil dans la conversation, et l'on ne
        # relirait plus ce qu'on s'est dit. Ce sont deux lectures différentes —
        # « où en est-il maintenant » et « qu'est-ce qui s'est dit » — et
        # l'utilisateur choisit laquelle il regarde.
        bascule = ttk.Frame(cadre)
        bascule.pack(fill="x", pady=(0, 4))
        self.vue = tk.StringVar(value=VUE_HISTORIQUE)
        for cle, libelle, aide in (
                (VUE_HISTORIQUE, "🗒 Historique", "Ce qui s'est dit"),
                (VUE_DYNAMIQUE, "⚡ En direct",
                 "Ce que l'agent est en train de faire")):
            b = ttk.Radiobutton(bascule, text=libelle, value=cle,
                                variable=self.vue, style="Toolbutton",
                                command=self._basculer_vue)
            b.pack(side="left", padx=(0, 4))
            _infobulle(b, aide)

        haut = ttk.Frame(cadre)
        haut.pack(fill="both", expand=True)
        self._cadre_vues = haut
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
        self._vue_historique = (self.fil, defilement)
        self._monter_vue_dynamique(haut)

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

    def _monter_vue_dynamique(self, parent) -> None:
        """La boucle agentique DESSINÉE, avec l'étape courante allumée.

        **Pourquoi un schéma et pas une liste.** Une liste de lignes se LIT :
        il faut la parcourir, retrouver la dernière, comprendre où l'on en est.
        Un schéma se REGARDE — on lève les yeux, on voit quelle case est
        allumée, on retourne à ce qu'on faisait. C'est la différence entre
        savoir et devoir chercher, et c'est tout ce qu'on demande à cet écran.

        La boucle telle qu'elle tourne vraiment, dans `Orchestrateur.tour()` :

            tu parles → il réfléchit → il agit/regarde ─┐
                            ▲                           │
                            └────── relance n/N ────────┘
                                        │
                                    il répond

        **Pourquoi « monter » et non « bâtir ».** Un banc découpe ce fichier
        à la première occurrence du nom de la méthode qui reconstruit les
        onglets, pour éprouver l'ORDRE de ses gestes. Un nom qui PARTAGE ce
        préfixe et qui la précède dans le fichier vole la découpe : dix
        critères justes sont tombés d'un coup, sur un ordre qui n'avait pas
        bougé. Et le premier jet de ce paragraphe citait le nom en toutes
        lettres, ce qui retendait le piège qu'il décrit — d'où la périphrase.
        Même leçon que le `if parle:` de l'écoute : ce qu'un banc lit dans une
        source se déplace pour des raisons qu'on ne voit pas en écrivant.
        """
        self._dyn = ttk.Frame(parent)
        # LE DESSIN EST SUR UN CANVAS, et il se REDESSINE à chaque étape.
        # Des widgets qu'on allumerait et éteindrait coûteraient un `configure`
        # par case et par battement, et Tk redessine de toute façon.
        self._toile = tk.Canvas(self._dyn, height=HAUTEUR_SCHEMA,
                                background=th.BG, highlightthickness=0)
        self._toile.pack(fill="x", pady=(14, 8))
        # Le dessin suit la LARGEUR de la fenêtre : figé, il laisserait un vide
        # à droite dès qu'on agrandit, ce qui se voit tout de suite.
        self._toile.bind("<Configure>", lambda _e: self._peindre_schema())

        self._dyn_detail = ttk.Label(self._dyn, text="", style="Faible.TLabel",
                                     anchor="w", justify="left",
                                     wraplength=560)
        self._dyn_detail.pack(fill="x", padx=4)
        ttk.Separator(self._dyn, orient="horizontal").pack(fill="x",
                                                           pady=(10, 0))
        # LA TRACE RESTE, EN PETIT ET DESSOUS. Le schéma dit OÙ l'on en est ;
        # elle dit CE QUI S'EST PASSÉ pour y arriver — deux questions, et la
        # seconde ne se pose qu'après coup, quand un tour a duré trop
        # longtemps et qu'on cherche pourquoi.
        self._dyn_suite = th.zone_texte(self._dyn, state="disabled", height=6)
        self._dyn_suite.pack(fill="both", expand=True, pady=(6, 0))
        self._etapes: list = []
        self._etape_courante = None
        self._poser_etape(None)

    # -- le dessin -----------------------------------------------------------
    def _peindre_schema(self) -> None:
        """Redessine la boucle. **Fil Tk.** Ne lève jamais.

        L'étape courante est PLEINE et vive ; les autres sont creuses et
        sourdes. Un seul contraste, pas trois : deux façons de mettre en
        évidence dans le même dessin, et l'œil ne sait plus laquelle porte
        l'information.
        """
        try:
            t = self._toile
            t.delete("all")
            largeur = max(t.winfo_width(), 420)
            courant = getattr(self._etape_courante, "quoi", orc.REPOS)
            n = len(CASES_SCHEMA)
            marge, ecart = 14, 10
            large = (largeur - 2 * marge - (n - 1) * ecart) / n
            haut, bas = 16, 16 + HAUTEUR_CASE
            for i, (etat, libelle) in enumerate(CASES_SCHEMA):
                x = marge + i * (large + ecart)
                actif = (etat == courant)
                t.create_rectangle(
                    x, haut, x + large, bas,
                    fill=(th.ACCENT if actif else th.BG_ALT),
                    outline=(th.ACCENT if actif else th.BORDURE), width=1)
                # DEUX TEXTES ET NON UN, parce qu'ils n'ont pas la même
                # police. Un Canvas Tk ne rend PAS les emojis en couleur avec
                # une police d'interface : « Segoe UI » les ramène à des
                # glyphes monochromes minuscules, illisibles à cette taille.
                # « Segoe UI Emoji » les rend, mais dessinerait mal le
                # libellé. Chacun la sienne.
                couleur = th.BG if actif else th.FG_DIM
                t.create_text(x + 14, haut + HAUTEUR_CASE / 2,
                              text=ICONE_ETAPE.get(etat, "·"), anchor="w",
                              fill=couleur, font=("Segoe UI Emoji", 12))
                t.create_text(x + 40, haut + HAUTEUR_CASE / 2,
                              text=libelle, anchor="w", fill=couleur,
                              font=("Segoe UI", 10,
                                    "bold" if actif else "normal"))
                if i < n - 1:
                    # La flèche vers la case suivante, dans l'écart.
                    t.create_line(x + large + 1, (haut + bas) / 2,
                                  x + large + ecart - 1, (haut + bas) / 2,
                                  fill=th.BORDURE, arrow="last")
            # LA BOUCLE DE RELANCE, sous le dessin. Elle n'est tracée QUE
            # lorsqu'elle sert : une flèche de retour permanente ferait croire
            # que le modèle repasse toujours par là, alors qu'un tour ordinaire
            # va tout droit.
            relance = getattr(self._etape_courante, "relance", 0) or 0
            if relance:
                x1 = marge + 1 * (large + ecart) + large / 2
                x2 = marge + 2 * (large + ecart) + large / 2
                y = bas + 12
                t.create_line(x2, bas, x2, y, x1, y, x1, bas,
                              fill=th.ORANGE, arrow="last", smooth=False)
                maxi = getattr(self._etape_courante, "relances_max", 0)
                t.create_text((x1 + x2) / 2, y + 9,
                              text=f"relance {relance + 1}/{maxi}",
                              fill=th.ORANGE, font=("Segoe UI", 8))
        except Exception as e:                                # noqa: BLE001
            logger.debug("👁 dessin du schéma : %s", e)

    def _basculer_vue(self) -> None:
        """Montre l'une, cache l'autre. Ne lève jamais.

        `pack_forget` et non `destroy` : on rebascule sans reconstruire, et le
        fil garde son défilement là où l'utilisateur l'avait laissé.
        """
        try:
            fil, barre = self._vue_historique
            if self.vue.get() == VUE_DYNAMIQUE:
                fil.pack_forget()
                barre.pack_forget()
                self._dyn.pack(fill="both", expand=True)
                self._peindre_schema()
            else:
                self._dyn.pack_forget()
                fil.pack(side="left", fill="both", expand=True)
                barre.pack(side="right", fill="y")
        except Exception as e:                                # noqa: BLE001
            logger.debug("👁 bascule de vue : %s", e)

    # -- ce que l'orchestrateur rapporte ------------------------------------
    def _sur_etape(self, etape) -> None:
        """Appelé DEPUIS LE FIL DE TRAVAIL. On repasse par Tk, toujours.

        C'est la règle de tout ce fichier, et elle a déjà coûté une fois :
        toucher un widget depuis un autre fil lève `main thread is not in main
        loop`, parfois tout de suite, souvent au pire moment.
        """
        self.after(0, self._poser_etape, etape)

    def _poser_etape(self, etape) -> None:
        """Allume la case courante et écrit son détail. **Fil Tk.**"""
        try:
            self._etape_courante = etape
            if etape is None:
                self._dyn_detail.configure(text="rien en cours")
            else:
                self._dyn_detail.configure(
                    text=f"{etape.libelle}"
                         + (f"\n{etape.detail}" if etape.detail else ""))
                if etape.quoi != orc.FINI:
                    self._etapes.append(etape)
            self._peindre_schema()
            self._ecrire_les_etapes()
        except Exception as e:                                # noqa: BLE001
            logger.debug("👁 affichage d'étape : %s", e)

    def _ecrire_les_etapes(self) -> None:
        """La suite des étapes du tour, la plus récente en bas."""
        # BORNÉE. Un tour qui part en boucle produirait des centaines de
        # lignes, et la zone finirait par coûter plus cher à redessiner que le
        # tour à s'exécuter.
        self._etapes = self._etapes[-ETAPES_GARDEES:]
        lignes = [f"{ICONE_ETAPE.get(e.quoi, '·')} {e.libelle}"
                  + (f"  ·  {e.detail}" if e.detail else "")
                  for e in self._etapes]
        z = self._dyn_suite
        z.configure(state="normal")
        z.delete("1.0", "end")
        z.insert("end", "\n".join(lignes))
        z.configure(state="disabled")
        z.see("end")

    def _nouveau_tour_dyn(self) -> None:
        """Un tour commence : la suite repart de zéro.

        Garder les étapes du tour précédent ferait lire l'ancien travail comme
        s'il était en cours — la confusion exacte que cet écran existe pour
        lever.
        """
        self._etapes = []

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
    def _batir(self, ouvrir: str = "") -> None:
        # ---- CE QUI EST TAPÉ ET PAS ENCORE ENREGISTRÉ SURVIT À LA -----------
        # ---- RECONSTRUCTION -------------------------------------------------
        #
        # `refleter()` porte cet avertissement depuis longtemps : « reconstruire
        # relirait la configuration et effacerait les modifications non
        # enregistrées ». L'idée était juste, et elle n'avait été appliquée
        # qu'au chemin qui l'avait fait découvrir. `_batir` continuait de faire
        # exactement ce qu'elle décrit, depuis CINQ de ses sept appels : cocher
        # un mod, choisir un cerveau, relire les services, fermer un éditeur de
        # table — et le seuil de micro qu'on venait de régler revenait à sa
        # valeur d'avant, sans un mot.
        #
        # Le pire n'est pas la perte : c'est qu'elle est INDISCERNABLE. Le champ
        # réaffiche une valeur plausible — l'ancienne — et l'on croit avoir
        # tapé de travers.
        #
        # LA RÉFÉRENCE EST CE QU'ON A RENDU, pas ce que dit la configuration.
        # Comparer à `config_` obligerait à retraverser les conversions de type
        # (une chaîne « 0.65 » contre un flottant), et l'on prendrait des
        # égalités pour des différences.
        vole = {}
        if getattr(self, "rendu", None) is not None:
            ref = getattr(self, "_rendues", {})
            vole = {c: v for c, v in self.rendu.valeurs().items()
                    if c in ref and v != ref[c]}
        garde = self.onglets.index("current") if self.onglets.tabs() else 0
        for nom, cadre in list(self._cadres.items()):
            try:
                self.onglets.forget(cadre.master.master)
            except Exception:                                 # noqa: BLE001
                pass
        self._cadres.clear()

        # TOUT REPLIÉ, sauf le bloc qu'on vient de cocher : au démarrage
        # `ouvrir` est vide, donc l'écran s'ouvre toujours de la même façon,
        # quels que soient les mods branchés ce jour-là.
        panneau = pn.construire(self.registre, self.config_,
                                droits_corps=DROITS_CORPS, ouvrir=ouvrir)
        self.rendu = RenduPanneau(self, panneau, sur_bascule=self._basculer,
                                  sur_rafraichir=self._rafraichir,
                                  sur_editer=self._editer_table,
                                  sur_cerveau=self._choisir_cerveau,
                                  sur_essai=self._essayer_peripherique,
                                  racine=self.racine,
                                  memoire=self.porte.memoire)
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

        # LES CHAMPS SONT POSÉS : on peut rendre ce qui était en cours de
        # saisie, et prendre la nouvelle référence. Dans cet ordre — la
        # référence doit inclure ce qu'on vient de rétablir, sinon la
        # reconstruction SUIVANTE croirait ces valeurs modifiées une seconde
        # fois et les traînerait indéfiniment.
        self._rendues = self.rendu.valeurs()
        rendus = self.rendu.restaurer(vole)
        self._rendues.update({c: vole[c] for c in rendus})
        if rendus:
            # ON LE DIT. Une saisie qu'on garde en silence laisse croire qu'elle
            # a été enregistrée ; le rappel du 💾 est ce qui manque le plus au
            # moment précis où l'écran vient de se refaire sous les doigts.
            self._dire(f"✎ {len(rendus)} saisie(s) en cours conservée(s) — "
                       "💾 Enregistrer pour les garder.")
        # CE QU'ON REFUSE DE RÉTABLIR N'EST PAS PERDU.
        #
        # Relevé à l'écran, sur une capture : « ⚠ 1 saisie(s) perdue(s) —
        # mcp.navigateur.actif », juste après avoir coché le navigateur. Or
        # cette coche n'a rien perdu : elle n'est PAS restaurée exprès, parce
        # que c'est le registre qui décide de son état et non le clic. La
        # compter parmi les pertes transforme un refus délibéré en alarme — et
        # une alarme qui crie à tort est une alarme qu'on cesse de lire.
        #
        # « Non rétabli » et « perdu » sont deux choses différentes, et c'est
        # `NON_RESTAURABLES` qui les sépare.
        perdus = [c for c in vole if c not in rendus
                  and not any(c.endswith(s)
                              for s in self.rendu.NON_RESTAURABLES)]
        if perdus:
            # ET CE QU'ON N'A PAS PU GARDER SE NOMME. Décocher un mod fait
            # disparaître ses champs : la saisie n'a plus de case où vivre. La
            # taire ferait disparaître le travail de quelqu'un sans un mot.
            self._dire(f"⚠ {len(perdus)} saisie(s) perdue(s) — leur réglage "
                       f"n'est plus à l'écran : {', '.join(sorted(perdus)[:3])}")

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
            # AU FIL, PAS SEULEMENT AU JOURNAL. C'est ici que se dit « aucun
            # carnet pour ce micro, on peut en reprendre un autre » — la seule
            # phrase qui explique pourquoi l'autorité vocale vient de
            # disparaître. Journalisée seule, elle attendait qu'on ouvre
            # l'onglet Journal pour comprendre ce qu'on venait de perdre.
            logger.info("🔑 %s", dit)
            self.after(0, self._dire, f"🔑 {dit}")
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
        for cle, icone, aide, methode, _situations in BOUTONS:
            b = ttk.Button(groupe, text=icone, width=3, style="Barre.TButton",
                           command=getattr(self, methode))
            b.pack(side="left", padx=1)
            _infobulle(b, aide)
            self.boutons[cle] = b
        # ⏭ SE VERROUILLE D'UN CLIC DROIT : le même bouton, un second geste.
        # Le clic gauche passe la phrase en cours ; le droit passe TOUT ce qui
        # arrive, jusqu'au prochain clic droit. Voir `_verrouiller_saut`.
        self.boutons["skip"].bind("<Button-3>",
                                  lambda _e: self._verrouiller_saut())

    def _nom_du_cerveau(self) -> str:
        """« copilot », ou « copilot · Prompt Coach » quand un assistant est en
        cours — lu sur le MODULE, pas sur le réglage : le réglage dit ce qu'on
        veut, le module ce qu'il a (un assistant introuvable n'y figure pas).
        Demandé : « avoir le nom de l'assistant dans la zone en bas à gauche »."""
        nom = str(self.config_.lire("ai.actif") or "").strip() or "le cerveau"
        try:
            cerveau, _ = self.registre.cerveau()
            assistant = (str((cerveau.etat() or {}).get("assistant") or "")
                         if cerveau is not None else "")
        except Exception:                                     # noqa: BLE001
            assistant = ""
        # « copilot-Prompt Coach », au trait d'union : c'est la forme demandée.
        return f"{nom}-{assistant}" if assistant else nom

    def _rafraichir_etat(self) -> None:
        icone, texte, couleur = th.ETATS.get(self.etat, th.ETATS["stopped"])
        cerveau = self._nom_du_cerveau()
        self.libelle.configure(text=f"{icone}  " + texte.format(cerveau=cerveau))
        self.pastille.itemconfigure(self._rond, fill=couleur)
        # ▶ SE GRISE PENDANT UN ENRÔLEMENT, parce qu'il tient déjà le micro.
        # Le laisser cliquable pour refuser ensuite fait deviner à
        # l'utilisateur une règle qu'on aurait pu lui montrer.
        enrole = bool(getattr(self, "_chaine_enrolement", None))
        self.marche.configure(
            text="⏹  Arrêter" if self.en_marche
            else ("🔑 enrôlement…" if enrole else "▶  Démarrer"))
        self.marche.state(["disabled"] if enrole and not self.en_marche
                          else ["!disabled"])
        # LA SITUATION SE LIT SUR L'ÉTAT AFFICHÉ, pas sur `en_marche`.
        #
        # `en_marche` ne distingue pas « lancée » de « ouverte » : il passe à
        # vrai avant que le premier moteur commence à se charger. C'est
        # exactement l'écart qui rendait toute la barre vive pendant quarante
        # secondes où rien ne répondait.
        situation = SITUATION.get(self.etat, SEANCE)
        if not self.en_marche:
            # Le filet : un état resté sur « ready » après un arrêt raté ne
            # doit pas laisser la barre vive. `en_marche` fait alors foi dans
            # le sens le plus prudent — jamais dans l'autre.
            situation = ARRET
        for cle, _i, _a, _m, situations in BOUTONS:
            b = self.boutons.get(cle)
            if b is not None:
                b.state(["!disabled"] if situation in situations
                        else ["disabled"])
        n = self.file.en_attente()
        self.badge_questions.configure(
            text=f"🧾 {n} question(s) en attente" if n else "")
        self._rafraichir_regime()
        self._rafraichir_saut()

    def _relire(self) -> None:
        """🔊 — reprononcer la dernière réponse. **Fil Tk : il ne bloque pas.**

        `Chaine.dire()` bloque le fil qui l'appelle — c'est son contrat, et
        c'est pour cela que `_prononcer` vit sur le fil du tour. L'appeler ici
        gèlerait la fenêtre pendant toute la lecture, y compris le ⏹ censé
        l'arrêter : on n'aurait plus aucun moyen de se taire.

        Les trois refus se DISENT, et pas du même mot. « Rien à relire »,
        « pas de synthèse » et « une lecture est déjà en cours » se corrigent
        de trois façons différentes ; un bouton qui ne ferait rien dans les
        trois cas passerait pour cassé.
        """
        if not (self._derniere_reponse or "").strip():
            self._dire("🔊 rien à relire — le modèle n'a pas encore répondu")
            return
        if self.chaine is None:
            self._dire("🔊 pas de synthèse chargée")
            return
        if getattr(self.chaine, "sauter_tout", False):
            # Relire sous le verrou ne dirait rien, et l'on croirait le bouton
            # cassé : on nomme le verrou, et le geste qui le lève.
            self._dire("🔊 la synthèse est verrouillée (🔇) — déverrouille "
                       "d'un clic droit sur 🔇 ou par Maj+Échap pour relire")
            return
        if self._fil_relecture is not None and self._fil_relecture.is_alive():
            # On ne SUPERPOSE pas deux voix. La chaîne s'en garde déjà de son
            # côté — une seule voix à la fois est une garantie, pas une
            # politesse — mais le dire ici évite d'empiler des fils qui
            # attendront chacun leur tour pour lire la même chose.
            self._dire("🔊 une lecture est déjà en cours — ⏹ pour l'arrêter")
            return
        self._fil_relecture = threading.Thread(
            target=self._relire_de_travail, name="relecture", daemon=True)
        self._fil_relecture.start()

    def _relire_de_travail(self) -> None:
        """La relecture, sur son fil. Ne lève jamais.

        Le découpage passe par `filtre_parole.phrases`, LE MÊME que la lecture
        d'origine : un second découpage écrit ici prononcerait les nombres, les
        sigles et les chemins autrement que la première fois, et l'on
        n'entendrait pas la même réponse.
        """
        texte = self._derniere_reponse
        chaine = self.chaine
        if chaine is None or not texte:
            return
        try:
            motif = chaine.dire(fp.phrases(texte))
        except Exception as e:                                # noqa: BLE001
            self.after(0, self._dire, f"🔊 la relecture n'a pas abouti : {e}")
            return
        if motif:
            self.after(0, self._dire, f"🔊 {motif}")

    def _rafraichir_regime(self) -> None:
        """L'icône du régime, et son infobulle. Ne lève jamais.

        Elle se refait à chaque battement d'état parce que le régime peut
        changer AILLEURS — dans l'onglet Poste, ou par un rechargement de
        configuration. Une barre qui montrerait 🛡 pendant que la porte accorde
        seule serait pire que pas d'indicateur du tout.
        """
        b = getattr(self, "boutons", {}).get("regime")
        if b is None:
            return
        r = pol.regime(self.config_)
        b.configure(text=ICONE_REGIME.get(r, "🛡"))
        _infobulle(b, f"Régime de séance : {r} — {pol.DIT_REGIME.get(r, '')}")

    def _menu_regime(self) -> None:
        """Le choix du régime, sous le bouton. Trois lignes, pas un onglet.

        On y vient en cours de travail — quelqu'un entre dans la pièce, on
        verrouille — et un réglage qu'il faut aller chercher dans un onglet à
        ce moment-là est un réglage qu'on n'emploie pas. C'est la même raison
        qui a mis les blancs-seings derrière la pastille 🔓.
        """
        b = self.boutons.get("regime")
        if b is None:
            return
        menu = tk.Menu(self, tearoff=0)
        courant = pol.regime(self.config_)
        for r in pol.REGIMES:
            menu.add_command(
                label=f"{ICONE_REGIME.get(r, '·')}  "
                      f"{'●' if r == courant else '○'} {r.capitalize()} — "
                      f"{pol.DIT_REGIME.get(r, '')}",
                command=lambda choix=r: self._poser_regime(choix))
        try:
            menu.tk_popup(b.winfo_rootx(),
                          b.winfo_rooty() - menu.yposition("end") - 40)
        finally:
            menu.grab_release()

    def _poser_regime(self, choix: str) -> None:
        """Pose le régime, le DIT au fil, et invalide ce qu'il durcit.

        Le durcissement mord TOUT DE SUITE — passer à « verrouillé » en
        gardant les « toujours » d'avant laisserait croire qu'on a serré alors
        qu'on n'a rien serré. C'est la règle d'invalidation du § 3.1, et elle
        vaut pour le régime comme pour un réglage.
        """
        if choix not in pol.REGIMES:
            return
        avant = pol.regime(self.config_)
        if choix == avant:
            return
        self.config_.ecrire("core.regime_seance", choix)
        if choix == pol.VERROUILLE:
            self.porte.reglages_ont_change("le régime de séance")
        self._dire(f"{ICONE_REGIME.get(choix, '')} régime « {choix} » — "
                   f"{pol.DIT_REGIME.get(choix, '')} "
                   f"(non enregistré tant que tu ne cliques pas "
                   f"« Enregistrer »)")
        self._rafraichir_regime()

    def _etat(self, nom: str) -> None:
        self.etat = nom
        self._rafraichir_etat()

    # ==================================================================
    # Les gestes
    # ==================================================================
    def _demarrer_arreter(self) -> None:
        # UN ENRÔLEMENT EN COURS TIENT DÉJÀ LE MICRO.
        #
        # Démarrer une session pendant qu'il tourne ouvrirait un SECOND flux
        # sur le même périphérique. Selon le pilote, ou bien les deux reçoivent
        # l'audio — deux détections de parole, deux surveillances de barge-in,
        # et un enrôlement qui apprend une voix pendant que l'assistant y
        # répond — ou bien la session échoue sur « micro : erreur », sans que
        # rien ne dise pourquoi.
        #
        # On refuse, et l'on DIT quoi faire. Fermer l'enrôlement de force
        # perdrait les secondes de voix déjà données, ce qui est le contraire
        # d'un service rendu.
        if not self.en_marche and getattr(self, "_chaine_enrolement", None):
            self._dire("🔑 un enrôlement est en cours et tient le micro — "
                       "termine-le ou ferme sa fenêtre, puis relance.")
            return
        # LE JETON BOUGE D'ABORD, avant tout le reste. Les fils de chargement
        # en vol deviennent périmés à cet instant précis : ce qu'ils feront
        # ensuite ne s'appliquera pas, et surtout ne s'annoncera pas.
        self._session += 1
        if self.en_marche:
            self.en_marche = False
            self.interruption.lever("session arrêtée")
            # Le veilleur s'arrête AVEC la session. Le laisser tourner
            # continuerait de lire le presse-papier alors que l'utilisateur
            # croit avoir tout coupé.
            self.veilleur.arreter()
            # LE COFFRE SE REFERME AVEC LA SESSION. Le laisser ouvert
            # garderait le mot de passe maître en mémoire sur un poste que son
            # propriétaire croit avoir fermé.
            self._fermer_le_coffre()
            self._arreter_voix()
            # Le canal se referme AVEC la session. Le laisser ouvert laisserait
            # un catalogue d'outils déclaré à un cerveau que l'utilisateur croit
            # débranché — et le § 7.3 tient au désarmement, pas au silence.
            self.orchestrateur = None
            # LES MESURES SE DÉBRANCHENT AVEC LA SÉANCE. Un tour encore en vol
            # est versé au journal de CETTE séance ; au-delà, plus rien n'est
            # mesuré tant qu'une autre n'est pas ouverte — une mesure à cheval
            # sur deux séances ne veut rien dire.
            rea.debrancher()
            # Et les sonneries en attente s'écartent. Une demande de parole
            # déposée avant l'arrêt qui partirait après ressemblerait à une
            # conséquence de l'arrêt : on coupe, et l'assistant se met à
            # parler.
            self.sonnette.vider("session arrêtée")
            self._tour_en_vol = False
            # ET CE QUI ATTENDAIT NE SURVIT PAS À L'ARRÊT. Une phrase dite
            # avant qu'on coupe, qui partirait au démarrage suivant,
            # ressemblerait à une réponse à ce qu'on vient de faire.
            perdue, self._en_attente = self._en_attente, None
            if perdue is not None:
                self._dire(f"   ⏹ « {perdue[0][:60]} » n'est pas parti.")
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
        jeton = self._session
        threading.Thread(target=self._demarrer_voix, args=(jeton,),
                         name="voix-chargement", daemon=True).start()
        # LE CERVEAU EN PARALLÈLE. Il n'a pas à attendre Whisper : ouvrir la
        # console Copilot et déclarer les outils prend son propre temps, et
        # séquencer les deux ferait attendre une minute là où il en faut trente
        # secondes.
        threading.Thread(target=self._demarrer_cerveau, args=(jeton,),
                         name="cerveau-canal", daemon=True).start()

    def _envoyer(self) -> None:
        texte = self.saisie.get().strip()
        if not texte:
            return
        self.saisie.delete(0, "end")

        self._dire(f"🗣 {texte}")
        self._partir(texte)

    def _traverser_en_fond(self, pieces, origine: str, quoi: str) -> None:
        """Fait traverser le sas SUR UN FIL, et rapporte à l'écran.

        **JAMAIS SUR LE FIL TK, ET ÇA A GELÉ L'APPLICATION.**

        `Sas.traverser` peut POSER UNE QUESTION — c'est tout l'objet des modes
        `proposer` et `imposer` — et `file.poser()` bloque jusqu'à la réponse.
        Or seule la boucle Tk affiche la bulle et recueille le clic. Appelé
        depuis elle, le fil qui attend la réponse est celui-là même qui devrait
        la donner : plus rien ne s'affiche, plus rien ne répond, et l'arrêt de
        session se bloque à son tour.

        Constaté en séance : une capture manuelle a figé l'interface, un Ctrl+C
        dans la console n'a rien fermé, et l'arrêt a planté. Tant que la
        politique générale valait `autoriser`, le sas ne demandait rien et le
        défaut dormait ; il s'est réveillé le jour où l'on a branché le canal
        de question. C'est le troisième point du contrat de fil, et il se paie
        toujours en interblocage.

        Ce qui reste sur Tk : l'AFFICHAGE, marshallé par `after`. Ce qui part
        sur le fil : le sas, la question, et l'attente.
        """
        pieces = list(pieces)
        if not pieces:
            return
        # DÉPOSER, CAPTURER, COLLER SONT DES GESTES : ils ouvrent un tour.
        #
        # Le sas POSE une question sous `proposer` et sous `imposer`, et une
        # coupure restée levée la faisait rendre `None` avant même de
        # l'afficher — donc « sans réponse — rien n'a été transmis » sur une
        # capture que personne n'avait vue passer. On accusait le collage de
        # l'image ; l'image n'était jamais arrivée jusqu'au collage.
        self._ouvrir_un_tour(f"{quoi} {origine}")

        def un_par_un():
            """L'ancien chemin, gardé comme REPLI : une pièce qui fait lever
            le sas ne doit pas emporter les autres."""
            rendus = []
            for piece in pieces:
                try:
                    rendus.append(self.sas.traverser(piece))
                except Exception as e:                        # noqa: BLE001
                    self.after(0, self._dire, f"{quoi} {piece.nom} — le sas a "
                                              f"levé : {e}")
                    rendus.append(None)
            return rendus

        def travail():
            retenues = 0
            # UNE QUESTION POUR TOUTES LES PIÈCES DU GESTE. Constaté le
            # 2026-09-29 : « si je fais une copie d'écran, j'ai deux notifs
            # qui me demandent la même chose, embarquer le png ». 📸 rend une
            # image par écran, et l'on traversait le sas pièce PAR pièce —
            # donc une question par écran. `traverser_ensemble` existait
            # depuis le 23 pour exactement cela, mais il n'avait été branché
            # que sur les captures du MODÈLE (`hote`, `orchestrateur`) : le
            # geste de l'utilisateur, lui, était resté sur l'ancien chemin.
            try:
                verdicts = self.sas.traverser_ensemble(pieces)
            except Exception as e:                            # noqa: BLE001
                logger.warning("🛡️  question groupée impossible (%s) — les "
                               "pièces passent une par une", e)
                verdicts = un_par_un()
            for piece, v in zip(pieces, verdicts):
                if v is None:
                    continue
                if v.retenue:
                    self.embarquement.deposer(v.piece)
                    retenues += 1
                else:
                    self.after(0, self._dire,
                               f"{quoi} {piece.nom} — {v.motif}")
            if retenues:
                self.after(0, self._dire,
                           f"{quoi} {retenues} pièce(s) en file.")
            self.after(0, self._etat_badge)
            self.after(0, self._rafraichir_etat)

        threading.Thread(target=travail, name="sas-piece",
                         daemon=True).start()

    def _deposer(self) -> None:
        chemins = filedialog.askopenfilenames(title="Déposer un ou des fichiers")
        # Le dépôt traverse le sas comme tout le reste (§ 5.3) : une source
        # de l'utilisateur et un résultat de MCP sont de rang égal.
        self._traverser_en_fond(
            [ct.Piece(genre=ct.FICHIER, nom=Path(c).name,
                      octets=_lire(Path(c)), origine="depot")
             for c in chemins], "depot", "📥")

    def _passer(self) -> None:
        """⏭ — la phrase EN COURS, jamais le tour. Aussi sur Échap.

        Le bouton existait, son infobulle annonçait le raccourci, et derrière
        il n'y avait qu'un message : « arrive avec la synthèse ». Elle est
        arrivée depuis longtemps. Un bouton qu'on peut presser sans effet est
        pire qu'un bouton absent — on croit que le geste a été pris.

        **Il suffit d'arrêter le lecteur**, et c'est `Pipeline.suspendre` qui
        l'écrit : « `arreter()` coupe le morceau en cours, puis la boucle de
        lecture enchaînait sur le suivant : la pause ne faisait que sauter une
        phrase ». Ce défaut-là est très exactement le geste qu'on veut ici.

        Distinct de ⏹, qui termine le TOUR, et de la pause réflexe, qui retient
        la lecture pour la reprendre. Ici, la phrase est abandonnée et la
        suivante enchaîne : rien n'est rejoué, rien n'est annulé.
        """
        chaine = getattr(self, "chaine", None)
        if chaine is not None and getattr(chaine, "sauter_tout", False):
            # Verrouillé, il n'y a rien à passer : tout l'est déjà. On le
            # rappelle, et l'on dit comment en sortir.
            self._dire("🔇 la synthèse est verrouillée — tout ce qui arrive "
                       "est déjà passé (clic droit sur ⏭ ou Maj+Échap pour "
                       "déverrouiller)")
            return
        lecteur = getattr(chaine, "lecteur", None) if chaine is not None else None
        if lecteur is None or not lecteur.parle:
            # ON LE DIT. Un geste sans effet doit s'annoncer comme tel, sinon
            # l'utilisateur appuie trois fois et cherche la panne ailleurs.
            self._dire("⏭ rien à passer — l'assistant ne parle pas")
            return
        try:
            lecteur.arreter()
        except Exception as e:                                # noqa: BLE001
            self._dire(f"⏭ la phrase n'a pas pu être passée : {e}")
            return
        self._dire("⏭ phrase passée — la suivante enchaîne")

    def _verrouiller_saut(self) -> None:
        """⏭ verrouillé — passer TOUTES les synthèses, jusqu'à nouvel ordre.

        Demandé tel quel : « ce bouton, il faut pouvoir le bloquer pour zapper
        toutes les synthèses qui arrivent ». Un clic droit sur ⏭ (ou Maj+Échap)
        pose le verrou ; le même geste le lève. Verrouillé, le bouton devient
        🔇, la phrase en cours se coupe, et plus rien ne se dit — ni ce qui est
        déjà synthétisé d'avance, ni ce qui arrivera — tandis que le fil
        continue de s'écrire. Distinct de « Retours : fil » (un réglage, pour
        la séance) : ceci est un geste, pour tout de suite, et il se lève d'un
        clic.
        """
        chaine = getattr(self, "chaine", None)
        if chaine is None or not hasattr(chaine, "sauter"):
            self._dire("⏭ pas de synthèse à verrouiller — la chaîne n'est pas "
                       "chargée")
            return
        verrou = chaine.sauter(tout=not getattr(chaine, "sauter_tout", False))
        self._rafraichir_saut()
        self._dire("🔇 synthèse VERROUILLÉE — tout ce qui arrive est passé sans "
                   "être lu ; le fil continue de s'écrire. Clic droit sur 🔇 "
                   "ou Maj+Échap pour déverrouiller" if verrou
                   else "⏭ synthèse déverrouillée — les prochaines réponses se "
                        "diront")

    def _rafraichir_saut(self) -> None:
        """L'icône de ⏭ suit le verrou : 🔇 tant qu'il est posé."""
        b = self.boutons.get("skip")
        if b is None:
            return
        chaine = getattr(self, "chaine", None)
        b.configure(text="🔇" if chaine is not None
                    and getattr(chaine, "sauter_tout", False) else "⏭")

    def _stop(self) -> None:
        """⏹ — coupure de TOUR. Elle résout les questions pendantes.

        **ET ELLE TERMINE LE TOUR, PAR DÉFINITION.** Elle ne touchait pas au
        drapeau : un tour bloqué chez le connecteur restait « en vol » après le
        ⏹, donc toute parole suivante partait en attente et 🔄 refusait de
        partir. On appuyait sur ⏹, il répondait « 0 question résolue », et rien
        ne se débloquait — à l'infini.

        Le fil de travail, lui, peut mettre du temps à s'en apercevoir ou ne
        jamais s'en apercevoir : c'est justement pour ça qu'on ne l'attend pas.
        Le ⏹ dit « ce tour est fini » ; s'il rend la main plus tard, son
        `finally` retrouvera un drapeau déjà baissé, ce qui ne coûte rien.
        """
        self.interruption.lever("bouton ⏹")
        # ET L'ENVELOPPE D'INTERRUPTION TOMBE. Elle annonçait au modèle une
        # lecture coupée par l'échelle ; après un ⏹ elle se collerait à la
        # prochaine phrase, qui n'a rien interrompu du tout.
        self._enveloppe_interruption = ""
        # ET LA FILE DE GARDE SE VIDE. Ce qui y attendait n'a plus d'objet :
        # ⏹ veut dire « arrête tout », et faire partir une suite juste après
        # serait relancer le cerveau qu'on vient d'arrêter.
        perdu = self._garde.vider()
        self._outil_parti = ""
        if perdu:
            self._dire(f"   🔭 abandonné : {perdu[:60]}")
        n = self.file.interrompre("bouton ⏹")
        n += self.outils.interrompre("bouton ⏹")
        self.zone.interrompre()
        self.arbitre.oublier()
        # LE CERVEAU AUSSI. Sans ça, le connecteur continue de scruter sa page
        # pendant qu'on croit avoir tout arrêté.
        cerveau, _ = self.registre.cerveau()
        if cerveau is not None:
            try:
                cerveau.interrompre_tour()
            except Exception as e:                            # noqa: BLE001
                logger.debug("⏹ le cerveau n'a pas pris l'interruption : %s", e)
        en_vol, self._tour_en_vol = self._tour_en_vol, False
        self._dire(f"⏹ interrompu — {n} question(s) pendante(s) résolue(s)"
                   + (" · le tour en cours est déclaré terminé" if en_vol
                      else ""))
        self._rafraichir_etat()

    def _signaler(self) -> None:
        """🐞 — décrire un souci. **L'envoi n'est pas branché** (SMTP à régler).

        La fenêtre existe pour une raison qu'un formulaire ordinaire n'a pas :
        elle doit dire ce qui PART. Sur ce poste, le journal de session porte ce
        qu'on a envoyé au modèle et les traces portent la conversation
        transcrite — deux choses qu'on ne joint pas sans le savoir. Les cases
        sont donc décochées à l'ouverture, chacune avec son avertissement à
        côté, et la liste de ce qui part se recalcule sous les yeux.
        """
        try:
            inc.Signalement(self, sur_ecrit=self._incident_ecrit)
        except Exception as e:                                # noqa: BLE001
            self._dire(f"🐞 la fenêtre de signalement n'a pas pu s'ouvrir : {e}")

    def _incident_ecrit(self, chemin, motif: str) -> None:
        if chemin is None:
            self._dire(f"🐞 rapport non écrit : {motif}")
            return
        self._dire(f"🐞 rapport écrit : {chemin}")
        self._dire("   (l'envoi par courriel n'est pas encore branché — "
                   "relis-le, puis envoie-le à la main)")

    def _nouvelle_discussion(self) -> None:
        """🔄 — le fil du cerveau à zéro. **Fil Tk.** Demande confirmation.

        ON DEMANDE, PARCE QU'ON JETTE. Tout ce que le cerveau a compris de
        l'échange en cours disparaît : ce qu'on lui a expliqué, ce qu'il a
        déduit, les fichiers dont on lui a parlé. C'est parfois exactement ce
        qu'on veut — et jamais quelque chose qu'on veut par mégarde, sur un
        bouton voisin du ⏹.

        La confirmation se pose par la MÊME file que les autres questions : un
        `messagebox` modal bloquerait le fil Tk, donc la pompe des questions,
        donc la porte — c'est le troisième point du contrat de fil.
        """
        cerveau, motif = self.registre.cerveau()
        if cerveau is None:
            self._dire(f"🔄 aucun cerveau à relancer : {motif}")
            return
        # ON NE REFUSE PLUS PARCE QU'UN TOUR TRAÎNE — ON LE COUPE.
        #
        # 🔄 refusait tant qu'un tour était en vol, et renvoyait vers ⏹. C'était
        # exactement à l'envers : le geste de la dernière chance devenait
        # inaccessible dans le seul cas où l'on en a besoin. Quand le tour est
        # bloqué chez le connecteur, ⏹ ne le débloquait pas, et 🔄 refusait de
        # partir — l'application était murée. Relevé en séance : « impossible
        # de relancer la session ».
        #
        # Un tour en cours n'est donc plus un obstacle, c'est une chose à
        # terminer : on l'interrompt d'abord, on repart ensuite. La
        # confirmation reste — c'est elle qui protège du geste par mégarde, et
        # elle dit maintenant ce qu'elle emporte.
        #
        # ET LA CONFIRMATION DOIT POUVOIR SE POSER. Sous une coupure restée
        # levée, `poser()` rendait `None` sans rien afficher, et `None` n'est
        # pas « Repartir » : 🔄 répondait « annulé — la discussion continue »
        # aussitôt appuyé. Le geste de la dernière chance se refusait tout
        # seul, précisément dans le cas où l'on en a besoin.
        self._ouvrir_un_tour("🔄")
        threading.Thread(target=self._nouvelle_discussion_de_travail,
                         args=(cerveau, self._tour_en_vol),
                         name="discussion-neuve", daemon=True).start()

    def _nouvelle_discussion_de_travail(self, cerveau, en_vol: bool = False,
                                        confirmer: bool = True) -> None:
        """La question PUIS le geste, sur un fil. **Jamais celui de Tk.**

        `poser()` bloque jusqu'à la réponse et `nouvelle_discussion()` va
        jusqu'à la minute — chez Copilot, il faut recharger la page et
        redéclarer le catalogue.

        `en_vol` dit qu'un tour traîne : on le nomme dans la question, parce
        qu'on va l'emporter avec le reste. `confirmer=False` : la question a
        DÉJÀ été posée — par la bulle qui propose 🔄 après un réglage — et la
        reposer ferait répondre deux fois à la même chose.
        """
        if confirmer:
            q = Question(genre=ARBITRAGE,
                         titre="Repartir d'une discussion neuve ?",
                         message="Le cerveau OUBLIERA tout l'échange en "
                                 "cours. Les moteurs de voix restent chargés "
                                 "et la session reste ouverte."
                                 + (" Le tour en cours sera interrompu."
                                    if en_vol else ""),
                         options=["Repartir", "Annuler"], defaut=None,
                         # C'EST L'APPLICATION QUI DEMANDE, pas le modèle :
                         # c'est l'utilisateur qui vient d'appuyer. La
                         # distinction porte la grille du § 9 — un « llm » ici
                         # ferait chercher quel cerveau a réclamé quelque
                         # chose que personne n'a réclamé.
                         origine="agent", demandeur=vd.APPLICATION,
                         module="core")
            if self.file.poser(q) != "Repartir":
                self.after(0, self._dire, "🔄 annulé — la discussion continue.")
                return
        # ON COUPE AVANT DE REPARTIR. Recharger la page sous les pieds d'un fil
        # qui la lit encore lui ferait lire une page qui a changé — et c'est
        # justement quand ce fil est BLOQUÉ qu'on appuie sur 🔄.
        self.after(0, self._stop)
        self.after(0, self._dire, "🔄 nouvelle discussion…")
        try:
            ok, dit = cerveau.nouvelle_discussion()
        except Exception as e:                                # noqa: BLE001
            ok, dit = False, f"le connecteur a levé : {e}"
        # UNE DISCUSSION NEUVE QUI REFUSE DÉSARME LE CANAL. Le connecteur
        # refuse quand la page neuve ne lui rend pas sa garantie — chez
        # Copilot, la conversation temporaire s'éteint au retour à l'accueil
        # (mesuré le 21 septembre 2026) — et il ne redéclare alors pas le
        # catalogue. Le corps, lui, croyait encore son canal ouvert : une
        # trame trouvée dans une réponse se serait exécutée sur une
        # conversation traçable. C'est le § 7.3 pris après l'ouverture.
        orchestrateur = self.orchestrateur
        if not ok and orchestrateur is not None:
            orchestrateur.desarmer(f"la discussion neuve a refusé — {dit}")
        # ET L'ON REPART VRAIMENT DE ZÉRO DE NOTRE CÔTÉ AUSSI : ce qui
        # attendait un tour qui n'aura pas lieu n'a plus de sens dans une
        # conversation où il ne s'est rien dit.
        self.after(0, self._apres_discussion_neuve, ok, dit)

    def _apres_discussion_neuve(self, ok: bool, dit: str) -> None:
        """Ce qu'on en montre. **Fil Tk.**"""
        self._en_attente = None
        self.sonnette.vider("nouvelle discussion")
        self._dire(f"🔄 {dit}" if ok else f"🔄 échec : {dit}")
        self._rafraichir_etat()

    def _raccourcis(self) -> None:
        self.bind("<F5>", lambda _e: self._demarrer_arreter())
        self.bind("<Escape>", lambda _e: self._passer())
        self.bind("<Shift-Escape>", lambda _e: self._verrouiller_saut())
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
        # LES CHANGEMENTS SE LISENT AVANT L'ÉCRITURE, sans quoi il n'y a plus
        # rien à comparer : `appliquer()` écrit, et l'ancien devient le neuf.
        changes = pn.changements(self.config_, aecrire)
        regimes = pn.appliquer(self.config_, aecrire, self.rendu.panneau)
        cf.enregistrer(self.config_, self.chemin_config)
        # Durcir un réglage en séance doit mordre TOUT DE SUITE : les accords
        # « toujours » d'avant ne valent plus (§ 3.5).
        self.porte.reglages_ont_change("le paramétrage")
        refus = self._prevenir_les_mods(changes)
        if cf.REDEMARRAGE in regimes:
            self._dire("💾 enregistré — un redémarrage est nécessaire pour une "
                       "partie des réglages")
        elif refus:
            # LE MOTIF DU MOD PASSE AVANT LE NÔTRE. Il sait lequel de ses
            # réglages attend quoi ; le corps ne sait dire que « rebranche ».
            self._dire("💾 enregistré — " + refus[0])
            for autre in refus[1:]:
                self._dire("⚙️  " + autre)
        elif cf.RECONNEXION in regimes:
            self._dire("💾 enregistré — rebranche le cerveau (🔁) pour le reste")
        else:
            self._dire("💾 enregistré — tout s'applique tout de suite")
        self._batir()
        # UNE DISCUSSION NEUVE SUFFIT ? ON LA PROPOSE. Un mod qui répond
        # « 🔄 » dans son motif (voir `Module.appliquer`) dit que le réglage
        # s'appliquera à la prochaine conversation : plutôt que de laisser
        # l'utilisateur chercher le bouton, une bulle le lui offre — c'est
        # l'assistant Copilot choisi en séance. Demandé en ces mots : « si
        # l'utilisateur sélectionne un assistant, on doit lui demander via
        # notif s'il veut relancer la session pour basculer ».
        for motif in refus:
            if "🔄" in motif and self.en_marche:
                self._proposer_une_discussion_neuve(motif)
                break

    RELANCER_DISCUSSION, PLUS_TARD = "🔄 Relancer la conversation", "Plus tard"

    def _proposer_une_discussion_neuve(self, motif: str) -> None:
        """La bulle qui offre 🔄 après un réglage qui l'attend. **Fil Tk.**

        Par la zone de notification et non par la file : personne n'attend la
        réponse, et la file ferait attendre un fil qui n'existe pas. Le geste
        est celui du bouton 🔄, SANS sa seconde confirmation — la bulle en
        tient lieu, et elle dit ce qu'elle emporte.
        """
        cerveau, _ = self.registre.cerveau()
        if cerveau is None:
            return

        def repondre(choix):
            if choix != self.RELANCER_DISCUSSION:
                self._dire("🔄 plus tard — le réglage s'appliquera à la "
                           "prochaine conversation")
                return
            self._ouvrir_un_tour("🔄")
            threading.Thread(target=self._nouvelle_discussion_de_travail,
                             args=(cerveau, self._tour_en_vol, False),
                             name="discussion-neuve", daemon=True).start()

        try:
            q = Question(
                genre=ARBITRAGE, titre="Basculer maintenant ?",
                message=(f"{motif}\n\nLa conversation repart de zéro : le "
                         f"cerveau oublie l'échange en cours. Les moteurs de "
                         f"voix restent chargés et la session reste ouverte."),
                options=[self.RELANCER_DISCUSSION, self.PLUS_TARD],
                origine="agent", demandeur=vd.APPLICATION, module="core",
                delai=180.0)
            self.zone.presenter(q, repondre)
        except Exception as e:                                # noqa: BLE001
            logger.warning("🔄 proposition impossible : %s", e)

    def _parametre_appris(self, chemin: str, valeur) -> None:
        """Un module a écrit un de ses réglages (`maj_parametre`). **Tout
        fil.** Le champ affiché suit, sinon 💾 recopierait l'ancien par-dessus
        — la liste des assistants relevée en séance se perdait ainsi."""
        def peindre():
            if self.rendu is None:
                return
            try:
                self.rendu.poser_valeur(chemin, valeur)
            except Exception as e:                            # noqa: BLE001
                logger.debug("⚙️  valeur non repeinte (%s) : %s", chemin, e)
        self.after(0, peindre)

    def _options_apprises(self, chemin: str, options: list, courant) -> None:
        """Un module a appris une liste (assistants, modèles…). **Tout fil** :
        on repasse par Tk pour repeindre l'onglet."""
        def peindre():
            if self.rendu is None:
                return
            try:
                self.rendu.poser_options(chemin, list(options), courant)
            except Exception as e:                            # noqa: BLE001
                logger.debug("⚙️  liste non repeinte (%s) : %s", chemin, e)
            cle = chemin.rsplit(".", 1)[-1]
            n = len([o for o in options if o])
            self._dire(f"⟳ {cle} : {n} choix relevé(s) — enregistre (💾) pour "
                       f"les garder")
        self.after(0, peindre)

    def _prevenir_les_mods(self, changes: dict) -> list:
        """Dit à chaque mod ce qui vient de changer chez lui — § 11.2.

        **Le contrat le promettait, personne ne l'appelait.** `Module.appliquer`
        porte en toutes lettres « le corps appelle à CHAQUE changement en
        séance », et le connecteur Claude prépare son motif exact — « ce réglage
        part avec l'ouverture de la session » — depuis toujours. Aucun appel
        n'existait : le champ s'affichait, s'enregistrait et n'agissait pas,
        c'est-à-dire l'invariant 2 en personne, dans le mécanisme même écrit
        pour l'empêcher.

        Seul un mod CHARGÉ est prévenu : un mod décoché n'a pas d'instance, et
        rien de ce qu'on règle chez lui n'est encore en train de tourner.

        Un mod qui lève ne fait pas tomber l'enregistrement : ce qui est écrit
        l'est déjà, et perdre la sauvegarde parce qu'un module s'étrangle en
        étant prévenu serait une punition sans rapport avec la faute.
        """
        refus = []
        for chemin, valeur in changes.items():
            morceaux = chemin.split(".")
            # `{espace}.{nom}.config.{cle}` — les droits et les politiques ne
            # passent pas par là : ils vivent dans la porte, pas dans le mod.
            if len(morceaux) < 4 or morceaux[2] != "config":
                continue
            espace, nom, cle = morceaux[0], morceaux[1], ".".join(morceaux[3:])
            entree = next((e for e in self.registre.entrees.values()
                           if e.espace == espace and e.nom == nom), None)
            if entree is None or entree.instance is None:
                continue
            try:
                ok, motif = entree.instance.appliquer(cle, valeur)
            except Exception as e:                            # noqa: BLE001
                logger.debug("⚙️  %s.%s a levé en étant prévenu : %s",
                             espace, nom, e)
                continue
            if not ok and motif:
                refus.append(motif)
        return refus

    def _basculer(self, ident: str) -> None:
        entree = self.registre.entrees.get(ident)
        if entree is None:
            return
        if self.config_.actif(entree.espace, entree.nom):
            self.registre.desactiver(ident)
            self._dire(f"🧩 {ident} décoché")
            # DÉCOCHÉ, ON NE DÉPLIE PAS : il n'y a plus rien à y régler, et
            # l'ouvrir pousserait vers le bas ce qu'on regarde ensuite.
            ouvrir = ""
        else:
            ok, motif = self.registre.activer(ident)
            self._dire(f"🧩 {ident} " + ("activé" if ok else f"refusé : {motif}"))
            # COCHÉ, ON DÉPLIE CELUI-LÀ — et lui seul. C'est ce qu'on
            # regardait au moment du clic, et ses droits demandent souvent un
            # réglage dans la foulée.
            ouvrir = ident if ok else ""
        self._batir(ouvrir)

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
        # Les champs du CORPS ont DEUX releveurs, et il faut passer par les
        # deux. Le micro n'appartient à aucun mod, et c'est le corps qui
        # découvre les périphériques (§ 4.2) ; les modèles non plus, ils sont
        # simplement posés sur le disque. N'interroger que le premier faisait
        # un ⟳ qui marchait sur « Micro » et restait muet sur « Modèle de
        # transcription » — le bouton était là, il ne relevait rien, et l'on
        # cherchait la panne du côté des modèles.
        propre, quoi, sans = (per.rafraichir(champ.cle), "appareil(s)",
                              "(sounddevice absent ?)")
        du_disque = propre is None
        if propre is None:
            propre = md.rafraichir(champ.cle, self.config_)
            quoi, sans = "modèle(s)", "(rien de posé sous models/ ?)"
        if propre is not None:
            releves, courant = propre
            # LA LISTE N'OFFRE QUE CE QUI EST POSÉ — et l'on DIT ce qui manque.
            # Le ⟳ est le geste de qui vient de poser, ou de retirer, un
            # dossier : c'est là qu'on veut l'apprendre, pas au prochain
            # démarrage quand le moteur refusera de charger.
            #
            # **La question se pose sur le relevé BRUT** : `injecter_valeur_
            # courante` y ajoute la valeur réglée, donc l'y chercher ensuite la
            # trouverait toujours et l'avertissement ne partirait jamais.
            if du_disque and pn.dire_si_introuvable(
                    champ, releves, getattr(self.config_, "racine", None)):
                self._dire(f"⟳ {champ.libelle} : {len(releves)} {quoi} — mais "
                           f"« {champ.valeur} », qui est réglé, n'est posé "
                           f"nulle part : le moteur refusera de démarrer")
                return list(releves), courant
            # La valeur réglée ne doit pas disparaître parce qu'elle n'a pas
            # été relevée : un modèle rangé ailleurs, un micro débranché.
            options = pn.injecter_valeur_courante(champ, releves)
            self._dire(f"⟳ {champ.libelle} : {len(options)} {quoi}"
                       if options else
                       f"⟳ {champ.libelle} : rien de relevé {sans}")
            return options, courant
        bloc = next((b for b in self.rendu.panneau.blocs
                     if champ in b.champs or champ in b.avances), None)
        mod = self.registre.module(bloc.id) if bloc else None
        if mod is None or not hasattr(mod, "rafraichir"):
            # SANS MODULE, CE QUI EST DÉCLARÉ ET RETENU : « aucun » et les
            # assistants du dernier relevé, pour choisir AVANT le ▶.
            declarees = pn.options_declarees(champ, self.config_)
            if declarees:
                self._dire(f"⟳ {champ.cle} : le module n'est pas chargé — "
                           f"{len(declarees)} choix retenu(s) de la dernière "
                           f"séance")
                courant = champ.valeur if champ.valeur in declarees \
                    else declarees[0]
                return declarees, courant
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

    def _question_embarquement(self, *, genre: str, apercu: str, branches,
                               defaut=None, delai=None,
                               provenance: str = ""):
        """« Ce que je m'apprête à envoyer » — § 4.5. **Fil de travail.**

        Rend la branche choisie (`Embarquer`, `Confidentialiser`, `Rejeter`)
        ou `None` — interrompu, expiré, ou personne pour répondre.

        **`defaut` PEUT valoir `None`, et c'est là toute la différence entre
        les deux modes.** Sous `proposer`, la question porte un défaut
        protecteur et se valide seule après quelques secondes. Sous `imposer`,
        elle n'en porte aucun : rien ne part tant qu'on n'a pas répondu, et le
        décompte de la bulle annonce alors le refus plutôt qu'un défaut.

        LE CANAL SUIT LA GRILLE DE LA PROVENANCE. Elle partait à l'écran par
        décision — « lire ce qu'on s'apprête à envoyer est un geste des
        yeux » — et la décision tient encore : l'aperçu reste à l'écran, dans
        la bulle. Ce qui a changé, c'est que la voix peut RÉPONDRE pendant
        que les yeux lisent : l'arbitre (`core/voix/arbitrage.py`) montre la
        bulle ET pose la question en une phrase. Sous le régime « nevermind
        avec embarquement », c'est la seule question du tour ; la laisser à
        l'écran seul pendant que le reste se règle à la voix aurait remis le
        clic qu'on venait de retirer. Une provenance qui n'a pas de ligne dans
        la grille garde l'écran.
        """
        # ON REFUSE DE BLOQUER LE FIL TK, PLUTÔT QUE DE GELER L'APPLICATION.
        #
        # `poser()` attend la réponse ; seule la boucle Tk peut la donner.
        # Appelée depuis elle, l'attente est un interblocage complet — plus
        # rien ne s'affiche, plus rien ne répond, et l'arrêt de session se
        # bloque à son tour. C'est arrivé, par la capture manuelle.
        #
        # Les appelants passent tous par un fil (`_traverser_en_fond`,
        # `_tour_de_travail`). Cette garde est là pour le PROCHAIN qui ne le
        # saura pas : mieux vaut une pièce écartée avec son motif qu'une
        # application morte, et le motif nomme la faute plutôt que la pièce.
        if threading.current_thread() is threading.main_thread():
            self._dire("⚠ une question d'embarquement a été demandée depuis "
                       "le fil de l'interface — refusée pour ne pas la geler.")
            logger.error("🛡️  sas interrogé depuis le fil Tk (%s/%s) — voir "
                         "`_traverser_en_fond`", genre, provenance)
            return None
        # `origine` EST LA LIGNE DE GRILLE QUI A SERVI, dans le vocabulaire
        # fermé du § 9 — jamais la provenance brute de la pièce (« depot »,
        # « navigateur »), qui est un autre vocabulaire. Elle se traduit par
        # `origine_de`, comme à la porte ; vide quand rien n'a été consulté.
        origine, canal = "", ECRAN
        if provenance:
            origine = vd.origine_de(provenance)
            mode = vd.mode_pour(self.config_.lire("core.validations"),
                                vd.LLM, origine)
            canal, repli = vd.canal(mode, **self._contexte_vocal())
            if repli:
                logger.info("🔒 embarquement (%s) : %s", origine, repli)
        q = Question(genre=EMBARQUEMENT,
                     titre=f"Ce que je m'apprête à envoyer — {genre}",
                     message="Vérifie avant que ça parte au modèle.",
                     options=list(branches), defaut=defaut, apercu=apercu,
                     origine=origine, demandeur=vd.LLM, module="core",
                     canal=canal, delai=delai)
        return self.file.poser(q)

    def _demander_secret(self, module: str, cle: str, libelle: str,
                         motif: str = "", masque: bool = True,
                         defaut: str = ""):
        """Un secret réclamé par un module — § 11.3. **Fil de travail.**

        Ce câblage MANQUAIT, et son absence ne se voyait pas : `HoteCorps`
        acceptait `demander_secret`, le rangeait, et personne ne le lui
        passait. `Vue.secret()` rendait donc `None` en toutes circonstances —
        c'est-à-dire « l'utilisateur a renoncé », alors qu'on ne lui avait rien
        demandé. Le mode « clé API » du connecteur Claude s'authentifiait ainsi
        avec une clé vide depuis toujours, et le message d'échec accusait la
        clé.

        Deux issues seulement, contrairement aux outils du § 5.2 : la valeur,
        ou `None`. `SANS_OUTIL` — « personne n'a pu répondre » — se traduit ici
        en `None` : pour un secret, ne pas avoir été demandé et avoir été
        refusé se corrigent au même endroit, et l'appelant n'a rien à faire du
        troisième cas.
        """
        # UN SECRET QUE LA PAGE VIENT DE REFUSER NE SE REPREND PAS DU COFFRE.
        # Constaté : l'entrée périmée était resservie telle quelle au second
        # essai, et la console rendait la main sur « refusé deux fois » sans
        # qu'on ait jamais demandé le bon. Ici on saute le coffre, on demande,
        # et la saisie — si elle marche — remplacera l'entrée.
        refuse = (module, cle) in self._secrets_refuses
        # LE COFFRE D'ABORD, LA QUESTION ENSUITE. C'est tout l'intérêt d'avoir
        # un coffre : le mot de passe de la session Microsoft se retape à
        # chaque démarrage, et c'est précisément ce qu'on veut cesser.
        garde = "" if refuse else self._du_coffre(module, cle)
        if garde:
            self._secrets_en_attente[(module, cle)] = ("coffre", "", libelle)
            return garde
        # ET LE COFFRE S'OUVRE AVANT QU'ON FASSE TAPER QUOI QUE CE SOIT.
        #
        # Rapporté le 23 septembre 2026, à la connexion Copilot : « le coffre
        # n'est même pas ouvert — on propose de saisir son mot de passe, puis
        # de le ranger ; on devrait d'abord proposer d'ouvrir le coffre, et
        # seulement si l'on n'y trouve rien, demander la saisie ». La règle
        # d'avant — « on ne se sert que d'un coffre DÉJÀ ouvert, sinon on
        # poserait deux questions » — comptait mal : quand l'entrée existe,
        # ouvrir coûte UNE question (le maître) là où taper coûte la saisie,
        # puis « ranger ? », puis le maître — trois. Et le maître, on le
        # paie une fois par séance, pour tous les secrets qui suivent.
        #
        # Seulement si le coffre EXISTE : l'ouvrir pour chercher n'est pas le
        # créer, et la création accompagnée est un autre moment. Et un refus
        # d'ouvrir vaut pour la séance : redemander le maître à chaque secret
        # serait la question de trop qu'on voulait éviter.
        if not refuse and self._coffre_a_proposer(cle):
            if self._coffre_ouvert() is not None:
                garde = self._du_coffre(module, cle)
                if garde:
                    self._secrets_en_attente[(module, cle)] = ("coffre", "",
                                                               libelle)
                    return garde
                self.after(0, self._dire,
                           f"🔐 « {self._titre_de_coffre(module, cle)} » n'est "
                           "pas au coffre — je te le demande, puis je "
                           "proposerai de l'y ranger.")
            else:
                self._coffre_refuse.add(self.OUVERTURE_REFUSEE)

        valeur = self.outils.demander(
            ct.SECRET, {"module": module, "cle": cle, "masque": masque,
                        "defaut": defaut},
            apercu=libelle or cle, motif=motif,
            interrompu=self._interrompu)
        # `is` et non `==` : `SANS_OUTIL` est faux au sens booléen, un test
        # distrait le confondrait avec une saisie vide.
        if valeur is ct.SANS_OUTIL:
            return None
        if valeur:
            if self._secret_verifie_par(module, cle):
                # ON NE PROPOSE PAS ENCORE : le module va l'essayer, et c'est
                # `_secret_valide` qui proposera — ou `_secret_refuse` qui
                # l'oubliera. Un mot de passe faux n'entre pas au coffre.
                self._secrets_en_attente[(module, cle)] = ("saisi", valeur,
                                                           libelle)
            else:
                self._proposer_au_coffre(module, cle, libelle, valeur)
        return valeur

    def _secret_verifie_par(self, module: str, cle: str) -> bool:
        """Le module DÉCLARE-t-il qu'il vérifie ce secret à l'usage ?

        `"verifie": true` sur le champ « secret » du manifeste : le module
        promet d'appeler `secret_refuse` ou `secret_valide`. Sans cette
        promesse, on garde le comportement d'avant — proposer dès la saisie —
        plutôt qu'une valeur qui attendrait à jamais une validation qui ne
        viendra pas.
        """
        try:
            for champ in self.registre.schema(module) or ():
                if champ.get("cle") == cle:
                    return bool(champ.get("verifie"))
        except Exception as e:                                # noqa: BLE001
            logger.debug("🔑 schéma de %s illisible : %s", module, e)
        return False

    def _secret_refuse(self, module: str, cle: str) -> None:
        """Le module dit : « refusé ». **Fil de travail.**

        Ce qu'on avait fourni ne vaut plus : une saisie s'oublie, une entrée
        du coffre est marquée périmée — elle ne sera plus resservie, et la
        prochaine saisie qui marche la remplacera.
        """
        fourni = self._secrets_en_attente.pop((module, cle), None)
        self._secrets_refuses.add((module, cle))
        titre = self._titre_de_coffre(module, cle)
        if fourni and fourni[0] == "coffre":
            self.after(0, self._dire,
                       f"🔐 « {titre} » repris du coffre a été REFUSÉ — "
                       f"l'entrée est périmée. Je te le demande ; s'il "
                       f"marche, je proposerai de mettre le coffre à jour.")
        else:
            self.after(0, self._dire,
                       f"🔐 « {titre} » a été refusé — rien n'a été rangé.")

    def _secret_valide(self, module: str, cle: str) -> None:
        """Le module dit : « accepté ». **Fil de travail.** C'est MAINTENANT
        qu'une saisie se propose au coffre — et qu'une entrée périmée se
        remplace."""
        fourni = self._secrets_en_attente.pop((module, cle), None)
        remplacer = (module, cle) in self._secrets_refuses
        self._secrets_refuses.discard((module, cle))
        if not fourni or fourni[0] != "saisi" or not fourni[1]:
            return                         # venu du coffre, ou rien : rien à ranger
        self._proposer_au_coffre(module, cle, fourni[2] or cle, fourni[1],
                                 remplacer=remplacer)

    # -- le coffre, du côté du CORPS ----------------------------------------
    #
    # LE COFFRE NE SE RANGE JAMAIS DANS LE COFFRE. C'est une évidence écrite
    # parce qu'elle ne s'écrit nulle part ailleurs : sans cette garde, ouvrir
    # le coffre demanderait le maître, qui proposerait de ranger le maître, qui
    # rouvrirait le coffre — **une récursion sans fin**, et si l'écriture
    # aboutissait, le coffre porterait sa propre clé.
    #
    # LA GARDE PORTE SUR LA FAMILLE, PAS SUR UNE CLÉ. Elle ne visait que
    # `coffre_maitre`, et la seconde saisie de la création — `coffre_maitre_2`
    # — passait à côté : la confirmation du maître se serait fait proposer au
    # rangement. Un préfixe couvre aussi `coffre_nouveau`, qui part déjà au
    # coffre par un autre chemin et qu'il serait absurde de reproposer.
    PREFIXE_COFFRE = "coffre_"
    # La marque, dans `_coffre_refuse`, d'une ouverture refusée cette séance :
    # on ne repropose pas le maître à chaque secret.
    OUVERTURE_REFUSEE = "__ouverture__"

    def _chemin_du_coffre(self) -> Optional[Path]:
        """Le fichier du coffre tel que réglé, résolu — ou `None`."""
        brut = str(self.config_.lire("core.coffre_fichier", "") or "").strip()
        if not brut:
            return None
        chemin = Path(brut)
        return chemin if chemin.is_absolute() else self.racine / chemin

    def _coffre_a_proposer(self, cle: str) -> bool:
        """Faut-il proposer d'OUVRIR le coffre avant de demander ce secret ?

        Oui quand un coffre est réglé, qu'il EXISTE, qu'il n'est pas déjà
        ouvert, que ce secret n'est pas le sien, et qu'on n'a pas déjà refusé
        de l'ouvrir cette séance.
        """
        if cle.startswith(self.PREFIXE_COFFRE):
            return False
        if self.OUVERTURE_REFUSEE in self._coffre_refuse:
            return False
        if self.coffre is not None and self.coffre.ouvert:
            return False
        chemin = self._chemin_du_coffre()
        try:
            return chemin is not None and chemin.exists()
        except OSError:
            return False

    def _titre_de_coffre(self, module: str, cle: str) -> str:
        """« ai.copilot · mot_de_passe » — lisible dans KeePassXC, et STABLE.

        Le titre est la clé de recherche : le composer d'un libellé qui change
        avec la langue ou l'humeur ferait perdre l'entrée au premier
        remaniement, sans que rien ne le dise — on redemanderait simplement le
        mot de passe, et l'on croirait le coffre inutile.
        """
        return f"{module} · {cle}"

    def _du_coffre(self, module: str, cle: str) -> str:
        """Le secret déjà rangé, ou "". **Ne fait jamais ouvrir le coffre.**

        S'il fallait le mot de passe maître pour CHERCHER un mot de passe, on
        poserait deux questions là où il y en avait une — le coffre coûterait
        plus qu'il ne rend. On ne se sert donc que d'un coffre DÉJÀ ouvert :
        l'utilisateur l'a ouvert pour autre chose, et le bénéfice est gratuit.
        """
        if cle.startswith(self.PREFIXE_COFFRE):
            return ""
        coffre = self.coffre
        if coffre is None or not coffre.ouvert:
            return ""
        try:
            mot, motif = coffre.secret(self._titre_de_coffre(module, cle))
        except Exception as e:                                # noqa: BLE001
            logger.info("🔐 lecture du coffre impossible : %s", e)
            return ""
        if not mot:
            return ""
        # ON LE DIT. Un mot de passe fourni en silence ferait croire que la
        # connexion s'est faite sans secret — et le jour où il est périmé, on
        # chercherait la panne partout sauf dans le coffre.
        self.after(0, self._dire,
                   f"🔐 « {self._titre_de_coffre(module, cle)} » repris du "
                   f"coffre — rien n'a été redemandé.")
        return mot

    def _proposer_au_coffre(self, module: str, cle: str, libelle: str,
                            valeur: str, remplacer: bool = False) -> None:
        """Propose de RANGER ce qu'on vient de saisir. **Une seule fois.**

        Sans le « une seule fois », la proposition reviendrait à chaque
        démarrage pour qui a répondu non — et l'on finit par cliquer sans lire,
        ce qui est le contraire d'une protection.

        `remplacer` : l'entrée existe et vient d'être REFUSÉE par la page ; la
        saisie, elle, vient d'être acceptée. On propose la mise à jour, et le
        coffre garde l'ancien dans l'historique de l'entrée.
        """
        if cle.startswith(self.PREFIXE_COFFRE):
            return
        titre = self._titre_de_coffre(module, cle)
        if titre in self._coffre_refuse:
            return
        if not str(self.config_.lire("core.coffre_fichier", "") or "").strip():
            return                        # aucun coffre réglé : rien à proposer
        q = Question(
            genre=ARBITRAGE,
            titre=("Mettre le coffre à jour ?" if remplacer
                   else "Ranger ce mot de passe au coffre ?"),
            message=((f"« {libelle or cle} » vient d'être ACCEPTÉ pour "
                      f"{module}, alors que l'entrée « {titre} » du coffre "
                      f"venait d'être refusée : elle est périmée.\n\nLa "
                      f"mettre à jour ? L'ancien reste dans l'historique de "
                      f"l'entrée, lisible dans KeePassXC.")
                     if remplacer else
                     (f"« {libelle or cle} » vient d'être saisi pour "
                      f"{module}, et il a MARCHÉ.\n\nRangé au coffre, il ne "
                      f"te sera plus redemandé tant qu'il est valable — "
                      f"l'application ira le chercher toute seule, et te le "
                      f"dira.\n\nIl sera écrit sous le titre « {titre} ».")),
            options=["Ranger au coffre", "Non"], defaut=None,
            origine="agent", demandeur=vd.APPLICATION, module="core")
        if self.file.poser(q) != "Ranger au coffre":
            # ON RETIENT LE REFUS POUR LA SESSION, pas sur le disque : c'est
            # une humeur du moment, pas un réglage, et l'écrire ferait un
            # paramètre invisible que personne ne saurait défaire.
            self._coffre_refuse.add(titre)
            return
        coffre = self._coffre_ouvert()     # peut demander le maître, une fois
        if coffre is None:
            self.after(0, self._dire, "🔐 rien n'a été rangé — le coffre n'a "
                                      "pas été ouvert.")
            return
        try:
            ok, dit = coffre.ajouter(titre, "", valeur, remplacer=remplacer)
        except Exception as e:                                # noqa: BLE001
            ok, dit = False, str(e)
        self.after(0, self._dire, f"🔐 {dit}")
        if not ok:
            self._coffre_refuse.add(titre)

    def _retirer_annonce(self, cle: str) -> None:
        """Ferme la bulle portant cette clé. **Depuis n'importe quel fil.**

        Une annonce n'attend aucune réponse : rien ne la ferme quand son objet
        disparaît. Le nombre de la double authentification vaut une minute, et
        la bulle restait à l'écran après l'approbation, réclamant un geste déjà
        fait — le genre de message qui apprend à ne plus lire les messages.

        Marshallé par `after` : la fermeture touche des widgets, et l'appelant
        est un fil de travail (le connecteur qui surveille la page).
        """
        def enlever():
            try:
                n = self.zone.retirer(cle)
            except Exception as e:                            # noqa: BLE001
                logger.info("📣 retrait impossible : %s", e)
                return
            if n:
                logger.info("📣 annonce « %s » retirée — elle a cessé d'être "
                            "vraie", cle)
        self.after(0, enlever)

    def _annoncer(self, module: str, titre: str, message: str = "",
                  delai: Optional[float] = None, cle: str = "") -> None:
        """Une bulle qui MONTRE, sans rien demander. **Fil de travail.**

        Elle ne passe PAS par la file des questions : la file fait attendre
        celui qui pose, et l'appelant d'une annonce n'attend rien. On dépose
        directement dans la zone de notification, qui affiche et rend la main
        (`core/ui/bulles.py`).

        C'est ce qui manquait au nombre de la double authentification : écrit
        dans le fil, il défilait avec le reste et se manquait ; il vaut une
        minute, et on le lit une fois.
        """
        def poser():
            try:
                # PAS DE LIGNE DE GRILLE : une annonce ne décide de rien, donc
                # aucune grille n'a été consultée pour choisir son canal.
                # « corps » nommait une ligne qui n'existe pas au § 9.
                q = Question(genre=ANNONCE, titre=titre, message=message,
                             options=["J'ai vu"], module=module or "core",
                             demandeur="auto", delai=delai,
                             cle=cle)
                # `repondre` ne mène nulle part, et c'est la définition d'une
                # annonce : le clic ferme la bulle, il ne décide de rien.
                self.zone.presenter(q, lambda _r=None: None)
            except Exception as e:                            # noqa: BLE001
                logger.warning("📣 bulle impossible : %s", e)
            # ET DANS LE FIL AUSSI : la bulle s'efface, le fil se relit. Perdre
            # le nombre parce qu'on a cliqué trop vite serait le même défaut
            # sous une autre forme.
            self._dire(f"📣 {titre}" + (f" — {message}" if message else ""))
        self.after(0, poser)

    # ==================================================================
    # Le coffre — § 4.5. Une ressource du CORPS
    # ==================================================================
    def _coffre_ouvert(self):
        """Le coffre, ouvert — ou `None`. **Fil de travail, jamais Tk.**

        Il s'ouvre au PREMIER usage et pas avant : demander le mot de passe
        maître au démarrage de chaque session, pour un coffre dont on ne se
        servira peut-être pas, poserait la question pendant le chargement des
        moteurs — au moment précis où l'on regarde ailleurs.

        Une fois ouvert, il le reste jusqu'à l'arrêt de la session : c'est ce
        qui fait le « demandé une fois par session ». Le maître vit en mémoire
        vive, jamais sur le disque, jamais dans la configuration.

        `None` n'est pas une panne : aucun coffre réglé, refus de le créer,
        maître non donné. Trois réponses, et l'appelant les rend telles quelles.
        """
        brut = str(self.config_.lire("core.coffre_fichier", "") or "").strip()
        if not brut:
            return None
        chemin = Path(brut)
        if not chemin.is_absolute():
            chemin = self.racine / chemin
        cle = str(self.config_.lire("core.coffre_cle", "") or "").strip()

        if self.coffre is not None and self.coffre.fichier != chemin:
            # Le réglage a changé en séance. On repart d'un coffre neuf : le
            # maître de l'ancien ne s'applique pas au nouveau, et le garder
            # ferait échouer l'ouverture en accusant le mot de passe.
            self.coffre.oublier()
            self.coffre = None
        if self.coffre is None:
            self.coffre = cfr.Coffre(
                chemin, Path(cle) if cle else None,
                delai_presse=self.config_.lire("core.coffre_delai_presse",
                                               cfr.DELAI_PRESSE_S),
                longueur=self.config_.lire("core.coffre_longueur",
                                           cfr.LONGUEUR_DEFAUT),
                lettres=self.config_.lire("core.coffre_lettres", True),
                chiffres=self.config_.lire("core.coffre_chiffres", True),
                symboles=self.config_.lire("core.coffre_symboles", True),
                journal=logger)
        if self.coffre.ouvert:
            return self.coffre

        if not self.coffre.existe:
            return self._creer_le_coffre(chemin)

        # LE MODE « SESSION » ESSAIE D'ABORD LE SCELLÉ. S'il ouvre, aucune
        # question. S'il manque — réglage tout juste coché, coffre venu
        # d'ailleurs — ou s'il n'ouvre plus, on demande le maître UNE fois et
        # on le rescelle : la prochaine session n'aura plus rien à taper.
        mode = self._ouverture_du_coffre()
        if mode == cfr.SESSION:
            scelle, dit = cfr.desceller_maitre(chemin)
            if scelle:
                try:
                    ok, dit_ouverture = self.coffre.ouvrir(scelle)
                except cfr.CoffreIndisponible as e:
                    self.after(0, self._dire, f"🔐 {e}")
                    return None
                if ok:
                    self.after(0, self._dire, f"🔐 {dit_ouverture} — par le "
                                              f"scellé de ta session Windows")
                    return self.coffre
                self.after(0, self._dire,
                           "🔐 le scellé de session n'ouvre plus ce coffre — "
                           "le maître est demandé, puis rescellé")
            else:
                self.after(0, self._dire,
                           f"🔐 {dit} — le maître est demandé une fois, puis "
                           f"scellé dans ta session Windows")

        maitre = self._demander_secret(
            "core", "coffre_maitre", "Mot de passe maître du coffre",
            motif=(f"Le mot de passe MAÎTRE du coffre « {chemin.name} ». "
                   + ("Demandé une fois, puis scellé dans ta session Windows."
                      if mode == cfr.SESSION else
                      "Demandé une fois par session, jamais enregistré.")))
        if not maitre:
            return None
        try:
            ok, dit = self.coffre.ouvrir(maitre)
        except cfr.CoffreIndisponible as e:
            self.after(0, self._dire, f"🔐 {e}")
            return None
        self.after(0, self._dire, f"🔐 {dit}")
        if ok and mode == cfr.SESSION:
            self._sceller_le_maitre(maitre, chemin)
        return self.coffre if ok else None

    def _ouverture_du_coffre(self) -> str:
        """« demander » ou « session » — et le repli hors Windows, dit une fois.

        Un réglage illisible vaut « demander » (invariant 1) : c'est le mode
        qui ne fait rien sans l'utilisateur.
        """
        mode = str(self.config_.lire("core.coffre_ouverture", cfr.DEMANDER)
                   or cfr.DEMANDER).strip().lower()
        if mode not in cfr.OUVERTURES:
            mode = cfr.DEMANDER
        if mode == cfr.SESSION:
            ok, motif = cfr.scelle_disponible()
            if not ok:
                if not getattr(self, "_scelle_refuse_dit", False):
                    self._scelle_refuse_dit = True
                    self.after(0, self._dire,
                               f"🔐 {motif} — le coffre demandera son maître")
                return cfr.DEMANDER
        return mode

    def _sceller_le_maitre(self, maitre: str, chemin: Path) -> None:
        """Scelle, et dit ce qui s'est passé. **Fil de travail.** Un scellé
        qui échoue n'est pas une panne du coffre : il est ouvert, on le
        redemandera la prochaine fois."""
        ok, dit = cfr.sceller_maitre(maitre, chemin)
        self.after(0, self._dire, f"🔐 {dit}"
                   + ("" if ok else " — il sera redemandé à la prochaine "
                                    "session"))

    def _montrer_le_maitre(self, maitre: str, chemin: Path) -> None:
        """Le maître ENGENDRÉ, montré UNE fois — dans une bulle, jamais dans
        le fil. **Fil de travail.**

        Pas `_annoncer` : elle recopie son message dans le fil, qui défile,
        se relit, et part dans une capture d'écran. Un mot de passe maître
        n'a rien à faire là. La bulle, elle, s'efface — et l'aperçu s'y
        sélectionne pour être recopié dans KeePassXC ou sur une feuille.
        """
        def poser():
            try:
                q = Question(
                    genre=ANNONCE,
                    titre="🔐 Ton mot de passe maître — montré une seule fois",
                    message=(f"Il ouvre « {chemin.name} » dans KeePassXC ou "
                             f"sur un autre poste. Ici, il est scellé dans ta "
                             f"session Windows : tu n'auras pas à le retaper. "
                             f"NOTE-LE AILLEURS — il ne sera plus jamais "
                             f"affiché."),
                    apercu=maitre, options=["J'ai noté"], module="core",
                    demandeur="auto", delai=600.0)
                self.zone.presenter(q, lambda _r=None: None)
            except Exception as e:                            # noqa: BLE001
                logger.warning("🔐 bulle du maître impossible : %s", e)
        self.after(0, poser)
        self.after(0, self._dire,
                   "🔐 le maître engendré t'est montré dans une bulle — une "
                   "seule fois, et jamais dans ce fil")

    def _question(self, titre: str, message: str, options, defaut=None):
        """Une question de l'APPLICATION, posée par la file. **Fil de travail.**"""
        return self.file.poser(Question(
            genre=ARBITRAGE, titre=titre, message=message,
            options=list(options), defaut=defaut, origine="coffre",
            demandeur=vd.APPLICATION, module="core"))

    def _creer_le_coffre(self, chemin: Path):
        """La création ACCOMPAGNÉE. **Fil de travail, jamais Tk.**

        Créer un coffre est un geste qu'on ne fait qu'une fois et qu'on ne
        rattrape pas. Quatre temps, et chacun ferme une porte par laquelle on
        perd tout :

          ① on DIT ce qu'on s'apprête à faire, et surtout qu'il n'y a pas de
            récupération. Le découvrir plus tard, c'est le découvrir trop tard ;
          ② le fichier CLÉ, engendré au hasard — un second facteur, avec sa
            contrepartie dite franchement : le perdre perd le coffre aussi ;
          ③ le maître SAISI DEUX FOIS. C'est le point le plus important de
            toute la procédure : une faute de frappe dans un mot de passe
            qu'on ne reverra jamais produit un coffre que PERSONNE ne peut
            plus ouvrir — et l'on ne s'en aperçoit qu'à la session suivante,
            quand il est déjà rempli ;
          ④ la feuille de secours, qui dit où sont les deux fichiers.

        Chaque temps se pose par la file, donc s'affiche et se répond
        normalement. Une seule fenêtre à cinq champs aurait paru plus élégante
        et aurait fait cliquer sans lire — ici chaque écran porte UNE décision.
        """
        # LE MODE SE LIT AVANT LE PREMIER ÉCRAN : c'est lui qui dit ce qu'on
        # s'apprête à faire du maître, et l'on ne le dit qu'une fois.
        session = self._ouverture_du_coffre() == cfr.SESSION
        # ET LE CHOIX SE POSE ICI, pas seulement dans l'onglet. Constaté en
        # séance : coffre proposé, maître demandé, rien donné — donc pas de
        # coffre. Celui qui crée ne sait pas encore qu'un réglage existe. On
        # le lui demande une fois, le réglage SUIT la réponse et s'écrit sur
        # le disque tout de suite : sinon la session suivante rouvrirait en
        # « demander » un coffre dont personne ne connaît le maître.
        maitre_choisi = "Mot de passe maître, que je choisis"
        scelle_session = "Scellé de session Windows, rien à retenir"
        if not session and cfr.scelle_disponible()[0]:
            rep = self._question(
                "Comment ouvrir ce coffre, à l'avenir ?",
                "C'est le réglage « Ouverture du coffre » de l'onglet Poste, "
                "à choisir maintenant.\n\n"
                f"• {maitre_choisi} : tu le choisis, tu le retiens, il n'est "
                "écrit nulle part. S'il se perd, le coffre est illisible pour "
                "toujours.\n\n"
                f"• {scelle_session} : l'application l'engendre et Windows le "
                "scelle dans ta session. Il t'est montré une fois. Mais "
                "quiconque exécute du code dans ta session Windows ouvre alors "
                "le coffre : sur un poste partagé, garde le mot de passe.",
                [maitre_choisi, scelle_session])
            if rep is None:
                return None
            if rep == scelle_session:
                self.config_.ecrire("core.coffre_ouverture", cfr.SESSION)
                self._persister_le_reglage("coffre_ouverture")
                session = True
        garde = (
            "Le mot de passe maître sera ENGENDRÉ par l'application et scellé "
            "par Windows dans ta session (DPAPI) : rien à retenir sur ce "
            "poste. Il te sera montré UNE fois — note-le ailleurs, pour "
            "KeePassXC ou un autre poste.\n\n"
            "⚠ Quiconque exécute du code dans ta session Windows pourra "
            "ouvrir ce coffre. Sur un poste partagé, règle « Ouverture du "
            "coffre » sur « demander » AVANT de créer."
            if session else
            "⚠ IL N'Y A AUCUNE RÉCUPÉRATION POSSIBLE. Le mot de passe "
            "maître n'est enregistré nulle part — ni ici, ni ailleurs. "
            "S'il se perd, le coffre est illisible pour toujours, et c'est "
            "précisément ce qui le rend sûr. Une porte de secours serait "
            "une seconde porte tout court.")
        if self._question(
                "Créer ton coffre de mots de passe ?",
                f"Il n'existe pas encore de coffre à « {chemin} ».\n\n"
                "Ce sera un fichier au format KeePass : tu pourras l'ouvrir "
                "aussi dans KeePassXC, le sauvegarder, et le garder même si "
                "cette application disparaît.\n\n" + garde,
                ["Créer le coffre", "Non"]) != "Créer le coffre":
            return None

        # ---- ② le fichier clé -------------------------------------------
        cle = None
        rep = self._question(
            "Ajouter un fichier clé ?",
            f"Un fichier clé est un SECOND facteur : il faut alors le mot de "
            f"passe maître ET ce fichier pour ouvrir le coffre. "
            f"L'application en engendrerait un de "
            f"{cfr.OCTETS_CLE} octets tirés au hasard.\n\n"
            f"⚠ Et la contrepartie est sévère : perdre le fichier clé, c'est "
            f"perdre le coffre, exactement comme perdre le maître.\n\n"
            f"Posé À CÔTÉ du coffre, il protège de quelqu'un qui vole le seul "
            f".kdbx — pas de celui qui copie le dossier. Il n'est vraiment un "
            f"second facteur que rangé AILLEURS : une clé USB, un autre "
            f"disque. Tu pourras le déplacer et corriger le chemin dans "
            f"l'onglet Poste.",
            ["Oui, à côté du coffre", "Non, mot de passe seul"])
        if rep is None:
            return None
        if rep == "Oui, à côté du coffre":
            cle = chemin.with_suffix(".clé")
            ok, dit = cfr.engendrer_cle(cle)
            self.after(0, self._dire, f"🔐 {dit}")
            if not ok:
                return None
            # LE RÉGLAGE SUIT LE FICHIER. Engendrer la clé sans l'inscrire
            # produirait un coffre qu'on ne saurait plus ouvrir au démarrage
            # suivant — la pire façon d'ajouter une sécurité.
            self.config_.ecrire("core.coffre_cle", str(cle))
            self._persister_le_reglage("coffre_cle")
            self.coffre.cle = cle

        # ---- ③ le maître, DEUX FOIS — ou ENGENDRÉ, en mode « session » ----
        if session:
            # Personne ne le tape jamais : il est long, tiré au hasard, et
            # c'est le scellé qui le porte. La double saisie n'a plus d'objet,
            # la faute de frappe non plus.
            maitre = cfr.engendrer(cfr.LONGUEUR_MAITRE)
        else:
            maitre = self._demander_secret(
                "core", "coffre_maitre", "Mot de passe maître (choisis-le)",
                motif=(f"CHOISIS le mot de passe maître du coffre "
                       f"« {chemin.name} ».\n\nIl n'est enregistré nulle "
                       f"part. Prends-le long — une phrase plutôt qu'un mot "
                       f"— et note-le hors de cette machine."))
            if not maitre:
                return None
            encore = self._demander_secret(
                "core", "coffre_maitre_2", "Le même, pour vérifier",
                motif="Saisis-le une seconde fois. Une faute de frappe ici "
                      "produirait un coffre que personne ne pourrait plus "
                      "ouvrir, et l'on ne s'en apercevrait qu'à la prochaine "
                      "session.")
            if encore != maitre:
                # ON NE CRÉE RIEN. Créer avec le premier serait supposer que
                # la seconde saisie est la fautive — on n'en sait rien, et se
                # tromper ici coûte tout le coffre.
                self.after(0, self._dire,
                           "🔐 les deux saisies diffèrent — rien n'a été créé.")
                return None

        try:
            ok, dit = self.coffre.creer(maitre)
        except cfr.CoffreIndisponible as e:
            self.after(0, self._dire, f"🔐 {e}")
            return None
        self.after(0, self._dire, f"🔐 {dit}")
        if not ok:
            return None
        if session:
            # LE SCELLÉ D'ABORD, LA BULLE ENSUITE : si le scellé échoue, la
            # bulle est la seule trace du maître, et elle le dit.
            self._sceller_le_maitre(maitre, chemin)
            self._montrer_le_maitre(maitre, chemin)

        # ---- ④ la feuille de secours -------------------------------------
        # ELLE NE CONTIENT PAS LE MAÎTRE, et ce n'est pas un oubli : l'écrire
        # quelque part annulerait tout ce qui précède. Elle dit OÙ sont les
        # fichiers — c'est ce qui se perd vraiment, et ce qu'aucune mémoire ne
        # retient six mois plus tard.
        self._annoncer(
            "core", "🔐 Ta feuille de secours",
            f"Coffre        : {chemin}\n"
            + (f"Fichier clé   : {cle}\n" if cle else "Fichier clé   : aucun\n")
            + ("Mot de passe  : celui qui vient de t'être montré — scellé "
               "dans ta session Windows (« "
               f"{cfr.chemin_du_scelle(chemin).name} »), à noter AILLEURS "
               "pour tout autre poste.\n\n" if session else
               "Mot de passe  : celui que tu viens de choisir — il n'est "
               "écrit nulle part, et personne ne peut le retrouver.\n\n")
            + ("SAUVEGARDE LES DEUX FICHIERS, et de préférence à deux "
               "endroits différents : ensemble, ils ouvrent le coffre ; "
               "séparés, aucun ne sert à rien.\n\n" if cle else
               "SAUVEGARDE LE FICHIER, il porte tous tes mots de passe.\n\n")
            + "Des copies de sûreté (.bak1 à .bak3) sont faites à côté du "
              "coffre avant chaque écriture — elles protègent d'un fichier "
              "abîmé, pas d'un maître oublié.",
            delai=180.0)
        return self.coffre

    def _persister_le_reglage(self, cle: str) -> None:
        """La configuration SUR LE DISQUE, tout de suite. **Fil de travail.**

        Un réglage du coffre posé pendant sa création — fichier clé, mode
        d'ouverture — ne vaut rien s'il attend un 💾 : au démarrage suivant le
        coffre ne s'ouvrirait plus, et l'on accuserait le mot de passe. Le
        fichier clé s'écrivait déjà en mémoire seule ; c'était le même piège,
        en attente de se refermer.
        """
        try:
            cf.enregistrer(self.config_, self.chemin_config)
        except Exception as e:                                # noqa: BLE001
            self.after(0, self._dire,
                       f"⚙️ « {cle} » n'a pas pu s'écrire dans le fichier "
                       f"({e}) — 💾 Enregistrer avant de quitter, sinon le "
                       f"coffre ne se rouvrira pas")

    def _fermer_le_coffre(self) -> None:
        """À l'arrêt de session, toujours. Le maître ne survit pas.

        « Une fois par session » n'a de sens que si la session finit : sans cet
        oubli, le maître survivrait à un ⏹ et le coffre resterait ouvert sur un
        poste que son propriétaire croit avoir fermé.
        """
        if self.coffre is not None:
            self.coffre.oublier()

    def _interrompu(self) -> str:
        """Le motif d'arrêt, ou "". **Une seule source.**

        Il en interrogeait deux — `interruption` et `file` — parce qu'il y
        avait deux drapeaux. Les interroger tous les deux ne réparait rien : ça
        garantissait au contraire que le plus tenace des deux l'emporte, et
        c'était celui que personne ne baissait.
        """
        try:
            return self.interruption.leve()
        except Exception:                                     # noqa: BLE001
            return ""

    def _ouvrir_un_tour(self, pourquoi: str) -> None:
        """Le geste de l'utilisateur OUVRE le tour suivant. **Fil Tk.**

        C'est la moitié qui manquait au ⏹. Une coupure de tour est faite pour
        arrêter ce qui court ; elle n'a aucun titre à arrêter ce que
        l'utilisateur entreprend APRÈS. Or rien ne la baissait : le seul
        `ouvrir_tour()` de l'application est celui de l'orchestrateur, tout au
        fond du tour — donc après la question du sas, après la confirmation de
        🔄, après la première phrase de synthèse. Tout ce qui devait précéder le
        tour se heurtait à la coupure du tour précédent.

        Trois gestes ouvrent un tour, et ce sont les trois qui commencent un
        travail : PARLER ou envoyer, 🔄, et faire traverser le sas à une pièce
        (dépôt, capture, presse-papier). Ce n'est pas une liste de rattrapages :
        c'est la définition de « commencer quelque chose ».

        **Session arrêtée, on n'ouvre rien.** L'arrêt de session n'est pas
        `definitif` au sens de l'`Interruption` — c'est ⏹ qui l'est — et
        l'ouvrir ici relèverait un fil resté en vol après l'arrêt.
        """
        if not self.en_marche:
            return
        avant = self.interruption.leve()
        self.interruption.ouvrir_tour()
        if avant:
            logger.info("▶ tour ouvert par %s — la coupure « %s » est levée",
                        pourquoi, avant)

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
            # LE DÉLAI DE GARDE — § 8.1. La `Fin` n'est pas promise : si elle
            # n'arrive jamais, c'est ce battement-ci qui finit par envoyer la
            # suite, et le journal dit que le cerveau n'a pas tenu son
            # contrat. Sans lui, une parole resterait en file pour le reste de
            # la séance sans que rien ne le montre.
            if self._garde.expiree():
                self._liberer_la_garde()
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
        """Les trois conditions du § 9.4, LUES SUR LA CHAÎNE. **Tout fil.**

        Elles étaient rendues fausses en dur — « tant que la chaîne vocale
        n'est pas branchée » — et personne n'est revenu les brancher : le
        réglage « à la voix » de l'onglet Validations se tournait, se
        sauvegardait, et ne changeait rien. Voir `core/voix/arbitrage.py`.

        Sans chaîne, rien n'est rempli et la question part à l'écran : c'est
        le repli voulu, et le seul cas où « faux » se dit sans regarder.
        """
        vide = {"autorite": False, "peut_parler": False, "micro_vivant": False}
        chaine = self.chaine
        if chaine is None:
            return vide
        try:
            roles = getattr(chaine, "roles", None)
            autorite = bool(roles.autorite()) if roles is not None else False
            moteurs = getattr(chaine, "moteurs", None) or {}
            synthese = moteurs.get(mt.SYNTHESE)
            # Parler, c'est une synthèse ET un lecteur ET aucun verrou ⏭ ET un
            # réglage qui ne demande pas le silence : une question posée à une
            # voix qui n'a pas le droit de sortir attendrait son délai en
            # silence — exactement la panne que la grille veut éviter.
            peut_parler = (synthese is not None
                           and getattr(chaine, "lecteur", None) is not None
                           and not bool(getattr(chaine, "sauter_tout", False))
                           and self._retours() != "fil")
            micro = getattr(chaine, "micro", None)
            micro_vivant = (micro is not None
                            and not bool(getattr(micro, "coupe", False)))
        except Exception as e:                                # noqa: BLE001
            # Le doute se lit « écran » (invariant 1), et il se dit.
            logger.debug("🔑 contexte vocal illisible : %s", e)
            return vide
        return {"autorite": autorite, "peut_parler": peut_parler,
                "micro_vivant": micro_vivant}

    def _dire_a_la_voix(self, texte: str) -> None:
        """Une question vocale, prononcée. **Fil Tk, ne bloque jamais.**

        PENDANT UN TOUR, LA SYNTHÈSE APPARTIENT À LA BOUCHE DE L'ORCHESTRATEUR
        — un seul `dire()` pour tout le tour, sous le verrou de parole. Un
        `chaine.dire()` direct attendrait la fin du tour, c'est-à-dire la
        réponse à la question qu'il devait poser : la question expirerait en
        silence, et l'outil avec. On VERSE donc dans cette bouche, en
        redisant même si c'est déjà dit, et l'on relâche pour que
        l'équilibrage ne retienne pas la question derrière un suivant qui ne
        viendra pas.

        Hors tour — 📋, livrables, coffre — la bouche n'existe pas : on parle
        directement, sur un fil, et le verrou est libre.
        """
        orch = self.orchestrateur
        bouche = getattr(orch, "bouche", None) if orch is not None else None
        if bouche is not None:
            try:
                if bouche.verser(texte, redire=True):
                    bouche.relacher()
                    return
            except Exception as e:                            # noqa: BLE001
                logger.warning("🔑 la bouche du tour n'a pas pris la "
                               "question : %s", e)
        chaine = self.chaine
        if chaine is None:
            self._dire(f"   🔇 {texte}")
            return
        self._dire(f"   🔊 {texte}")

        def _parler():
            try:
                motif = chaine.dire([texte])
            except Exception as e:                            # noqa: BLE001
                motif = str(e)
            if motif:
                self.after(0, self._dire, f"   🔇 {motif}")

        threading.Thread(target=_parler, name="question-vocale",
                         daemon=True).start()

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
                niveau, texte = self._journal_boite.get_nowait()
                self._ecrire(self.journal_txt, texte)
                # UN AVERTISSEMENT REMONTE AUSSI DANS LE FIL PRINCIPAL. C'est
                # là que l'utilisateur regarde ; l'onglet Journal se relit
                # après coup, pas pendant qu'on attend une double
                # authentification. Le message du nombre à taper y était bien
                # écrit, et invisible pour cette seule raison.
                if niveau >= logging.WARNING:
                    self._dire(texte)
        except queue.Empty:
            pass
        except Exception:                                     # noqa: BLE001
            pass
        self.after(250, self._vider_journal)

    def _dire(self, texte: str, auteur: str = "") -> None:
        # Sans `auteur`, la ligne vient de « quelqu'un d'autre » — l'écoute, un
        # outil, le journal. C'est exactement ce qu'il faut : la prochaine
        # phrase de la réponse reposera son 🤖, puisque le fil a changé de main.
        self._dernier_au_fil = auteur
        self._ecrire(self.fil, texte)

    def _dire_du_robot(self, phrase: str) -> None:
        """Une phrase de la réponse. Le 🤖 ne se répète pas d'une à l'autre."""
        suite = self._dernier_au_fil == "robot"
        self._dire(("   " if suite else "🤖 ") + phrase, auteur="robot")

    # ==================================================================
    # LE TOUR DE CONVERSATION — le segment qui manquait
    # ==================================================================
    # Tout le chemin existait, éprouvé, de `Orchestrateur.tour()` jusqu'au
    # connecteur et retour. Ce qui manquait tenait en un segment : personne
    # n'allait de la phrase entendue jusqu'à l'orchestrateur. On cochait
    # Copilot, il s'ouvrait, on parlait — et rien ne partait. Le fil affichait
    # la phrase, la file d'embarquement était relevée, et les deux mouraient là.
    def _ouvrir_le_journal(self, cerveau):
        """Le journal de la séance, ou `None`. **Ne fait jamais tomber.**

        `None` n'est pas une panne : c'est « il n'y aura pas de trace ». Le
        décoché en est une raison parfaitement valable, et un dossier
        inutilisable en est une autre — mais celle-là se DIT, sinon l'absence de
        journal serait indiscernable d'une séance où rien ne s'est passé.
        """
        # LES MESURES REPARTENT À VIDE AVANT TOUT, et pas seulement en cas de
        # succès. Sans cette ligne, une séance dont le journal est décoché
        # continuerait d'écrire dans le fichier de la séance PRÉCÉDENTE — un
        # journal qui s'ajoute à un autre ne prouve plus rien.
        rea.brancher(None, journal=logger)
        if not bool(self.config_.lire("core.journal_session", True)):
            return None
        try:
            j = jsn.JournalSession(
                self.racine / "workspace" / "journal",
                contenu=bool(self.config_.lire("core.journal_contenu", False)),
                journal=logger)
            # LES ANGLES MORTS VIENNENT DES MODS, pas du corps : la fenêtre a
            # le registre, elle est donc le seul endroit qui puisse les porter
            # jusqu'au journal sans que celui-ci connaisse un connecteur.
            if j.ouvrir(cerveau=getattr(cerveau, "ID", ""),
                        angles=self.registre.angles_morts()) is None:
                self._dire(f"📓 pas de journal de séance — {j.motif_muet}")
                return None
        except Exception as e:                                # noqa: BLE001
            self._dire(f"📓 pas de journal de séance — {e}")
            return None
        # LES MESURES DE RÉACTIVITÉ SE BRANCHENT SUR CE JOURNAL-LÀ, et c'est
        # ici parce que c'est le seul endroit qui le tienne : la capture,
        # l'orchestrateur et le lecteur posent leurs instants sans jamais
        # connaître le journal. Elles n'écrivent que des nombres — voir
        # `core/reactivite.py`.
        rea.brancher(j, journal=logger)
        if j.contenu:
            # ON LE RAPPELLE À CHAQUE OUVERTURE. Ce réglage se coche une fois et
            # s'oublie ; ce qu'il écrit, non. Le taire ferait accumuler des
            # dossiers patients sur un disque sans que personne y repense.
            self._dire("📓 journal de séance — ⚠ le CONTENU y est écrit : "
                       f"{j.chemin}")
        return j

    def _demarrer_cerveau(self, jeton: int = 0) -> None:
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
        # LE DÉPART DE LA SÉANCE nomme son dossier — voir `_dossier_seance`.
        # Posé ici, une fois par séance, avant tout ce qui pourrait y écrire.
        self._seance_depart = time.strftime("%Y%m%d-%H%M%S")
        # C'EST ICI QUE LE NAVIGATEUR S'OUVRE, et nulle part avant. On est sur
        # un fil de travail : la console peut donc prendre son temps, et la
        # question du compte Microsoft peut s'afficher en bulle — la pompe de
        # l'interface, elle, continue de battre.
        for cle, e in list(self.registre.entrees.items()):
            if e.espace == "ai" and e.nom == nom and nom:
                if self._perime(jeton):
                    return
                ok, dit = self.registre.activer(cle)
                # ARRÊTÉ PENDANT L'OUVERTURE DE LA CONSOLE. `activer()` a pu
                # durer une minute — login, double authentification — et le ⏹
                # est passé entre-temps. On REFERME ce qu'on vient d'ouvrir :
                # sans cela, un Edge invisible reste sur une session M365
                # ouverte pendant que l'application se dit arrêtée, et c'est
                # exactement ce que la branche d'arrêt s'emploie à éviter.
                if self._perime(jeton):
                    if ok:
                        coche = self.config_.actif(e.espace, e.nom)
                        self.registre.desactiver(cle)
                        self.config_.ecrire(f"{e.espace}.{e.nom}.actif", coche)
                        self.after(0, self._dire,
                                   f"   ⏹ {e.nom} refermé — la session a été "
                                   f"arrêtée pendant son ouverture.")
                    return
                if not ok:
                    self._etape(ETAPE_CERVEAU, libelle, fini=False, motif=dit)
                    return
                if dit:
                    self.after(0, self._dire, f"   🧠 {dit}")
        if self._perime(jeton):
            return
        cerveau, motif = self.registre.cerveau()
        if cerveau is None:
            self.orchestrateur = None
            self._etape(ETAPE_CERVEAU, libelle, fini=False, motif=motif)
            self.after(0, self._dire, "   (tu peux parler et écrire : ce qui "
                                      "part au cerveau attendra qu'il y en ait "
                                      "un.)")
            return
        orchestrateur = orc.Orchestrateur(
            cerveau, self.registre, self.porte, self.sas,
            interruption=self.interruption,
            # La réponse qui CLÔT la chaîne se prononce. Les paroles
            # intermédiaires sont journalisées et tues — c'est la sourdine de
            # chaîne, et elle est déjà éprouvée à l'étape 4.
            dire=self._prononcer,
            # LE SECOND DES DEUX GESTES. `Tour.consigne_systeme` était lu par
            # les trois connecteurs, accepté par l'orchestrateur — et personne
            # ne le remplissait. En remplir un seul des deux ne produit rien,
            # sans que rien ne le dise : c'est pour cela qu'ils sont posés
            # ensemble, et que le banc éprouve les deux bouts.
            consigne_systeme=str(
                self.config_.lire("core.consigne_systeme", "") or ""),
            # LA LAMBDA EST LE POINT, pas un détour. Elle est rappelée à chaque
            # tour : c'est ce qui fait que l'heure envoyée est celle du tour, et
            # non celle du démarrage de la session. Elle lit aussi la
            # configuration VIVE — cocher la case en cours de séance mord au
            # tour suivant, sans rien relancer.
            entete=lambda: ent.entete(self.config_),
            # CE QUI FAIT VIVRE LA VUE « en direct ». Il n'y a rien de plus à
            # instrumenter : l'orchestrateur savait déjà tout cela, il ne le
            # disait qu'au journal de séance — qui n'est pas un écran.
            sur_etape=self._sur_etape,
            # LA CASE DU TOUR DÉCOUPLÉ, lue au MOMENT où le tour se termine —
            # même raison que l'en-tête juste au-dessus : la cocher en cours de
            # séance doit mordre au tour suivant, sans rien relancer. Décochée,
            # `tour()` attend la voix comme il l'a toujours fait.
            decouple=lambda: bool(
                self.config_.lire("core.tour_decouple", False)),
            trace=self._ouvrir_le_journal(cerveau),
            journal=logger)
        # ON NE DÉCLARE PAS UN CATALOGUE À UNE SESSION MORTE. `ouvrir_canal()`
        # coûte plusieurs tours de conversation avec le cerveau : les dépenser
        # après un ⏹ arme une passerelle que l'utilisateur croit désarmée, ce
        # que le § 7.3 interdit précisément.
        if self._perime(jeton):
            return
        self.orchestrateur = orchestrateur
        ok, dit = orchestrateur.ouvrir_canal()
        if self._perime(jeton):
            if self.orchestrateur is orchestrateur:
                self.orchestrateur = None
            return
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

    def _au_fil(self, phrases):
        """Écrit chaque phrase AU MOMENT où elle part à la synthèse.

        ON L'ÉCRIT AVANT DE LE LIRE. La synthèse prend plusieurs secondes par
        phrase et `dire()` bloque : écrire à la fin ferait lire après avoir
        entendu — ce qui rend l'écrit inutile — et l'on ne pourrait pas
        parcourir des yeux une réponse longue pendant qu'elle se dit.

        Rien en mode « voix seulement » : ce réglage demande explicitement que
        rien ne s'écrive, et l'ignorer ferait mentir la case.
        """
        for phrase in phrases:
            # Une phrase VIDE est une frontière de la bouche, pas une parole :
            # elle passe à la chaîne, elle ne s'écrit pas.
            if phrase and self._retours() != "voix":
                self._reponse_ecrite = True
                self.after(0, self._dire_du_robot, phrase)
            yield phrase

    def _prononcer(self, phrases) -> None:
        """Ce que l'orchestrateur fait dire. **Appelé depuis le fil de travail.**

        Il ne touche pas à Tk : `Chaine.dire()` bloque le fil qui l'appelle —
        c'est son contrat — et l'affichage repasse par `after`.

        `phrases` est un FLUX qui s'écrit encore : il ne se parcourt qu'une
        fois, et le parcourir en entier ici attendrait la fin de la rédaction
        du modèle avant le premier mot. On le laisse donc couler jusqu'à la
        synthèse, en écrivant chaque phrase au passage.
        """
        self._parole_muette = False
        chaine = self.chaine
        if self._retours() == "fil":
            # « Retours au fil seulement » : on se tait, et `_tour_fini` écrit.
            self._parole_muette = True
            # ON DRAINE QUAND MÊME. Le flux vient d'une file que l'orchestrateur
            # remplit ; l'abandonner sans le lire laisserait `Bouche.fermer`
            # attendre un fil qui ne consomme plus.
            for _ in phrases:
                pass
            return
        if chaine is None:
            self._parole_muette = True
            for _ in phrases:
                pass
            return
        motif = chaine.dire(self._au_fil(phrases))
        if motif:
            # LA RÉPONSE NE SE PERD PAS. Réglé « à la voix seulement », un poste
            # sans synthèse rendrait une réponse que personne n'entend et que
            # personne ne lit — le réglage aurait effacé le travail du tour.
            self._parole_muette = True
            self.after(0, self._dire, f"   🔇 {motif}")

    def _sortie_choisie(self):
        """L'index de la sortie CHOISIE À L'ÉCRAN, relu à chaque phrase.

        Passée au lecteur comme fonction et non comme valeur : voir
        `Lecteur.sortie`. Le micro, lui, ne peut pas se retargeter en cours de
        route — son flux d'entrée est ouvert — et reste donc un réglage de
        redémarrage. La sortie, elle, rouvre un flux à chaque morceau : rien
        n'empêchait de la suivre, sinon qu'on ne l'avait pas fait.
        """
        return per.index(per.nom_effectif(self.config_, per.SORTIE),
                         per.SORTIE, self.config_.lire("core.output_device"))

    def _entree_choisie(self):
        """L'index du micro CHOISI À L'ÉCRAN. `None` = celui du système.

        Même défaut qu'à la sortie, et il était plus vicieux ici parce qu'il ne
        se voyait pas : on ne lisait que `input_device`, le champ avancé
        « index forcé », et la liste déroulante `input_device_name` n'arrivait
        jamais jusqu'au flux. `sounddevice` prenait donc l'entrée par défaut de
        Windows.

        L'INCOHÉRENCE QUE ÇA CRÉAIT : le CARNET, lui, se choisit bien par
        `per.nom_effectif()`, donc par le micro sélectionné. On chargeait les
        empreintes d'un micro pendant qu'on écoutait par un autre — et rien ne
        pouvait plus être reconnu, sans qu'une ligne l'explique. Tant que le
        micro choisi se trouvait être aussi celui du système, tout marchait par
        coïncidence.
        """
        return per.index(per.nom_effectif(self.config_, per.ENTREE),
                         per.ENTREE, self.config_.lire("core.input_device"))

    # ==================================================================
    # L'échelle d'interruption — § 6.2 du tour découplé
    # ==================================================================
    def _graduee(self) -> bool:
        """La case `interruption_graduee`. Ne lève jamais."""
        try:
            return bool(self.config_.lire("core.interruption_graduee", False))
        except Exception:                                     # noqa: BLE001
            return False

    def _lecture_en_cours(self) -> bool:
        """Une lecture est-elle en train de se faire entendre ?

        Ce n'est PAS « un tour en vol » : découplé, le tour peut être fini depuis
        une minute pendant que la voix lit encore, et c'est exactement la
        situation où une parole dite par-dessus doit être gardée.
        """
        k = self.chaine
        try:
            return bool(k is not None and k.en_lecture)
        except Exception:                                     # noqa: BLE001
            return False

    def _lecture_interrompue(self, interrompue) -> None:
        """L'échelle a jeté la lecture. **Fil Tk.**

        Trois décisions séparées (§ 6.2 point 8), et on les prend dans cet
        ordre :

          1. **ce que fait la voix** — déjà fait, la chaîne a jeté ;
          2. **ce que devient le modèle** — `interrompre_la_generation`, qui
             refuse d'elle-même s'il a fini ou si un outil à effet est parti ;
          3. **ce qu'on lui dit** — l'enveloppe, posée ici et consommée par la
             prochaine parole qui part.

        L'ordre compte : c'est l'interruption qui NOMME l'outil encore en vol,
        et l'enveloppe doit le dire au modèle pour qu'il ne le relance pas.
        """
        critere = getattr(interrompue, "critere", "") or "durée"
        self._dire(f"🎚 lecture interrompue — critère « {critere} » "
                   f"(cumul {getattr(interrompue, 'cumul_ms', 0)} ms, "
                   f"{getattr(interrompue, 'coupures', 0)} coupure(s))")
        outil = ""
        o = self.orchestrateur
        if o is not None:
            outil = getattr(o, "outil_a_effet", "") or ""
            coupe, dit = o.interrompre_la_generation(
                f"interruption graduée ({critere})")
            self._dire(f"   {'⏹' if coupe else '↻'} {dit}")
        self._enveloppe_interruption = ent.enveloppe_interruption(
            getattr(interrompue, "lues", None),
            getattr(interrompue, "en_cours", ""),
            getattr(interrompue, "restantes", None), outil=outil)
        self._rafraichir_etat()

    def _lecture_finie(self) -> None:
        """Une lecture vient de s'achever — § 6.2 point 6. **Fil Tk.**

        « Si la lecture va au bout après une parole gardée : cette parole part
        à la fin, comme un message ordinaire en attente. »

        **Rien ici quand la case est décochée** : la place d'attente se vide
        déjà à la fin du tour, et décochée une lecture ne survit jamais à son
        tour. Ajouter un second point de départ changerait le comportement
        d'aujourd'hui, ce que la case promet de ne pas faire.
        """
        if not self._graduee():
            return
        if self._tour_en_vol and self._fil_tour_vivant():
            # LE TOUR S'EN CHARGERA. Partir d'ici lancerait un second tour sur
            # la même console, et chez Copilot deux messages tapés dans le même
            # champ mêlent les deux conversations.
            return
        attente, self._en_attente = self._en_attente, None
        if attente is None:
            return
        texte, pieces = attente
        self._dire(f"   ⏳ la lecture est finie — ça part : {texte[:60]}")
        self._soumettre(texte, pieces)

    # ------------------------------------------------------------------
    # L'ENVOI ANTICIPÉ — § 4 et § 9.3 de `briefing_envoi_speculatif.md`
    # ------------------------------------------------------------------
    def _capable_d_anticiper(self) -> tuple[bool, str]:
        """Le cerveau actif déclare-t-il `envoi_anticipe` ? Et sinon, pourquoi.

        **Lu au manifeste, jamais au nom du connecteur.** Le corps ne connaît
        aucun cerveau par son nom (§ 4.5) : le jour où Copilot saura
        interrompre une génération, il le déclarera, et rien ici ne changera.
        """
        try:
            capacites, nom = self.registre.capacites_du_cerveau()
            capable = bool(capacites.get("envoi_anticipe"))
            return capable, an.motif_sans_capacite(nom or "ce cerveau",
                                                   capable=capable)
        except Exception as e:                                # noqa: BLE001
            logger.debug("🔭 capacité d'envoi anticipé : %s", e)
            return False, an.motif_sans_capacite("ce cerveau")

    def _anticipe(self) -> bool:
        """La case est-elle cochée ET le cerveau sait-il faire ? Ne lève
        jamais — sans réponse, c'est non, et rien ne change."""
        try:
            if not self.config_.lire("core.envoi_speculatif", False):
                return False
        except Exception:                                     # noqa: BLE001
            return False
        return self._capable_d_anticiper()[0]

    def _engagement_deja_atteint(self) -> bool:
        """Le silence a-t-il DÉJÀ tenu `engagement_ms` ? **Fil Tk, non bloquant.**

        Une lecture d'entier dans l'écouteur, rien de plus — le contrat de fil
        est tenu (REPRISE § 4.4). Ne lève jamais, et le doute dit « non » :
        retenir à tort se rattrape au battement suivant, engager à tort fait
        parler par-dessus quelqu'un qui n'a pas fini.
        """
        try:
            return bool(self.chaine is not None
                        and self.chaine.engagement_atteint)
        except Exception as e:                                # noqa: BLE001
            logger.debug("🔭 seuil d'engagement : %s", e)
            return False

    def _morceau_entendu(self, texte: str) -> None:
        """Un morceau transcrit arrive de la chaîne. **Fil Tk.**

        DEUX CHEMINS, ET UN SEUL TEST POUR LES DISTINGUER :

          • la file est OUVERTE et VIDE, et aucun tour ne vole → ce morceau
            ouvre un tour RETENU, et il part tout de suite ;
          • sinon → il se POSE. Un tour vole déjà : le laisser partir mettrait
            deux réponses dans la même session (§ 8.1).

        Ce n'est pas la reprise de parole qui interrompt depuis ici —
        `_reprise_de_parole` l'a déjà fait, à l'instant même où la parole a
        repris, et c'est tout l'intérêt de les avoir séparés : entre la reprise
        et la pause suivante, il peut s'écouler plusieurs secondes de parole,
        et chacune aurait été payée en jetons de sortie.
        """
        texte = (texte or "").strip()
        if not texte or not self._anticipe():
            return
        if self._garde.ouverte and self._garde.vide and not self._tour_en_vol:
            self._dire(f"   🔭 {texte}")
            self._soumettre(texte, [], anticipe=True)
            return
        self._garde.poser(texte)
        self._dire(f"   🔭 gardé en attendant la clôture : {texte[:50]}")

    def _reprise_de_parole(self) -> None:
        """L'utilisateur a repris la parole. **Fil Tk.**

        Trois situations, et une seule ligne de code les distingue (§ 9.3) :

          • **après le premier son** — l'échelle d'interruption a déjà tout
            fait, et elle seule doit décider. On ne touche à rien : jeter la
            réponse ici couperait une voix que l'échelle est peut-être en train
            de faire simplement baisser ;
          • **avant le premier son**, engagée ou non — on jette. Personne n'a
            rien entendu, et un outil à effet déjà parti finit, ce que le
            motif rendu nous dit ;
          • **aucun tour retenu** — rien à faire.
        """
        if not self._anticipe() or self.orchestrateur is None:
            return
        if self._lecture_en_cours():
            # L'ÉCHELLE A LA MAIN. Point 5 de la directive, et c'est la
            # frontière entre les deux chantiers : à partir du premier son,
            # interrompre une voix est son affaire, pas la nôtre.
            return
        if not self._tour_en_vol:
            return
        ok, motif = self.orchestrateur.jeter_la_reponse(
            "l'utilisateur a repris la parole")
        rea.chrono().compter("reponses_interrompues")
        # L'OUTIL À EFFET SE RETIENT POUR LA SUITE. C'est la seule chose que
        # le modèle ne peut pas déduire : il a lancé l'outil, il n'a pas reçu
        # son résultat, et sans un mot il le relancera.
        self._outil_parti = (self.orchestrateur.outil_a_effet or ""
                             if not ok else "")
        self._dire(f"   🔭 réponse interrompue — {motif}")
        # ET LA FILE SE FERME : la clôture du tour coupé n'est pas arrivée.
        self._garde.fermer()

    def _engagement(self) -> None:
        """Le silence a tenu `engagement_ms` : la réponse part vraiment."""
        if not self._anticipe() or self.orchestrateur is None:
            return
        if not self.orchestrateur.retenue:
            return
        self.orchestrateur.engager()
        self._dire("   🔭 réponse engagée — la voix peut parler")

    def _liberer_la_garde(self) -> None:
        """Ce qui attendait la clôture part MAINTENANT, en un seul message.

        Appelé à la fin de chaque tour, et par le battement quand le délai de
        garde a expiré. Ne fait rien quand il n'y a rien : c'est le cas
        ordinaire, et il doit rester gratuit.
        """
        if not self._anticipe():
            return
        if self._garde.vide or not self._garde.ouverte:
            return
        if self._tour_en_vol and self._fil_tour_vivant():
            return
        texte, pieces = self._garde.prendre()
        if not texte:
            return
        outil, self._outil_parti = self._outil_parti, ""
        rea.chrono().compter("suites")
        self._dire(f"   🔭 la suite part : {texte[:60]}")
        self._soumettre(an.etiquette_suite(texte, outil=outil), pieces,
                        anticipe=True, deja_etiquete=True)

    def _parole_par_dessus_la_lecture(self, phrase) -> bool:
        """La transcription CONFIRME ce que la durée a décidé — § 6.4 point 1.

        Rend `True` quand la phrase a été consommée ici et ne doit pas partir
        au modèle. Trois classes, et deux seulement agissent :

          • **arrêt** (« stop », « non », « tais-toi ») — on jette ce qui
            restait à lire et RIEN ne part. Il a demandé le silence, pas une
            réponse ;
          • **attente** (« attends », « une seconde ») — la voix reste tue, et
            ce qu'il a dit est gardé. « Attends » n'est pas une demande à
            laquelle répondre. La pause est bornée par `segment_max_ms` : si
            personne ne la lève, la lecture repart d'elle-même au bout d'un
            tour de parole, avec un avertissement.
          • **mot d'écoute** — rien de particulier : la règle de la durée a
            déjà tout fait.

        **La classe ne se reconnaît que sur un segment qui ne contient RIEN
        d'autre**, et c'est ce qui rend la règle utilisable : « non » seul
        arrête, « non, ce n'est pas ce que je voulais » est une demande.
        """
        if not self._graduee():
            return False
        k = self.chaine
        if k is None:
            return False
        en_lecture = self._lecture_en_cours()
        if not en_lecture and not self._enveloppe_interruption:
            # Ni lecture en cours, ni lecture jetée à l'instant : cette parole
            # n'a été dite par-dessus rien du tout.
            return False
        try:
            classe = k.echelle.classer(phrase.texte)
        except Exception as e:                                # noqa: BLE001
            logger.debug("🎚 classement impossible : %s", e)
            return False
        if classe == ec.ARRET:
            if en_lecture:
                k.jeter_la_lecture("mot d'arrêt")
            # ET L'ENVELOPPE TOMBE AVEC. Elle annonçait au modèle une parole
            # qui ne part pas : la laisser posée la collerait à la phrase
            # SUIVANTE, qui n'a rien interrompu.
            self._enveloppe_interruption = ""
            attente, self._en_attente = self._en_attente, None
            self._dire("   🔇 silence demandé — la lecture est jetée, "
                       "rien ne part au modèle"
                       + (" (et ce qui attendait est abandonné)"
                          if attente is not None else ""))
            return True
        if classe == ec.ATTENTE and en_lecture:
            k.suspendre_la_lecture()
            self._mettre_en_attente(phrase.texte, [])
            self._dire("   ⏸ la voix attend — ce que tu as dit est gardé")
            return True
        return False

    def _mettre_en_attente(self, texte: str, pieces) -> None:
        """Une parole arrivée pendant qu'un tour vole. **Fil Tk.**

        UNE SEULE PLACE, et ce qui arrive ensuite s'y AJOUTE. Empiler produirait
        autant de tours qu'on a dit de phrases, envoyés en rafale dès que la
        console se libère — et le modèle répondrait à chacun séparément alors
        que l'utilisateur, lui, tenait un seul propos. C'est le raisonnement du
        rassembleur, à une autre échelle de temps : celle du tour, pas celle du
        souffle.
        """
        if self._en_attente is None:
            self._en_attente = (texte, list(pieces or []))
            self._dire("   ⏳ un tour est en cours — ça part juste après.")
        else:
            avant, gardees = self._en_attente
            self._en_attente = (f"{avant} {texte}".strip(),
                                gardees + list(pieces or []))

    def _soumettre(self, texte: str, pieces, *, anticipe: bool = False,
                   deja_etiquete: bool = False) -> None:
        """Un tour part au cerveau, SUR UN FIL. Jamais sur celui de Tk.

        `anticipe` — ce tour part AVANT que l'utilisateur ait fini de parler
        (§ 4.2). Sa réponse s'écrira muette et ses outils attendront, jusqu'à
        l'engagement ou jusqu'à ce qu'une reprise de parole la jette.

        `deja_etiquete` — le texte porte déjà l'étiquette de suite : on ne
        recolle rien devant. Sans ce drapeau, une suite recevrait l'enveloppe
        d'interruption de l'échelle par-dessus son étiquette, et le modèle
        lirait deux préambules contradictoires pour une seule phrase.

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
        # UN SEUL TOUR À LA FOIS SUR LE MÊME CERVEAU, ET LA GARDE MANQUAIT.
        #
        # `_tour_en_vol` était posé, remis à zéro, et JAMAIS LU : deux phrases
        # rapprochées lançaient deux fils, donc deux `tour()` sur la même
        # console. Chez Copilot cela veut dire deux messages tapés dans le même
        # champ pendant qu'on lit la réponse du premier — les deux
        # conversations se mêlent, et aucune des deux réponses n'est celle
        # qu'on croit.
        #
        # ON MET EN ATTENTE PLUTÔT QUE DE JETER. Ce que quelqu'un a dit lui
        # appartient ; le refuser parce que la machine était occupée le perdrait
        # sans qu'il le sache. Un tour de Copilot dure jusqu'à la minute, et
        # c'est long pour se taire.
        # LE DRAPEAU SE VÉRIFIE CONTRE LE FIL QU'IL PRÉTEND DÉCRIRE.
        #
        # « Un tour est en vol » est une affirmation sur un fil de travail ;
        # tant qu'on ne la confronte pas au fil, elle peut mentir indéfiniment
        # — et alors plus rien ne part, pour le reste de la session. Le fil
        # mort est la preuve que le tour est fini, quoi qu'en dise le drapeau.
        #
        # Ce n'est pas la correction principale — le drapeau se baisse
        # désormais par toutes les sorties du fil, et ⏹ le baisse aussi — c'est
        # le filet sous les deux. Un état qui ne peut se corriger que par un
        # redémarrage n'est pas un état, c'est une impasse.
        if self._tour_en_vol and not self._fil_tour_vivant():
            logger.warning("🧠 « tour en vol » sans fil vivant — le drapeau "
                           "était resté levé, on le baisse")
            self._tour_en_vol = False
        if self._tour_en_vol:
            self._mettre_en_attente(texte, pieces)
            return
        # LA PAROLE DITE PAR-DESSUS UNE LECTURE EST GARDÉE, PAS ENVOYÉE —
        # § 6.2 point 3. Elle partira à la fin de la lecture (point 6), ou
        # avec l'enveloppe si la lecture saute (point 5).
        #
        # CE CAS N'EXISTE QUE SI LES DEUX CASES SONT COCHÉES, et c'est pour
        # cela qu'il est ici plutôt que confondu avec le précédent : sans
        # `tour_decouple`, le tour vole pendant toute la lecture et la garde du
        # dessus suffit. Découplé, le tour peut être fini depuis une minute
        # pendant que la voix lit encore — et une parole dite là-dessus partait
        # alors sur-le-champ, c'est-à-dire par-dessus la voix qu'elle
        # interrompait.
        if self._graduee() and self._lecture_en_cours() and not anticipe:
            self._mettre_en_attente(texte, pieces)
            return
        if self._graduee() and not deja_etiquete:
            # TOUT CE QU'IL A DIT PAR-DESSUS CETTE LECTURE PART EN UN SEUL
            # MESSAGE — § 6.2 point 5. Deux « ah d'accord » à deux secondes
            # d'écart sont deux segments, donc deux transcriptions : les
            # envoyer séparément ferait répondre le modèle à chacun alors que
            # l'utilisateur, lui, tenait un seul propos.
            attente, self._en_attente = self._en_attente, None
            if attente is not None:
                texte = f"{attente[0]} {texte}".strip()
                pieces = list(attente[1] or []) + list(pieces or [])
            # ET L'ENVELOPPE SE POSE DEVANT. Elle porte ce que l'historique ne
            # contient pas : où la voix s'est arrêtée. Elle se CONSOMME —
            # laissée posée, elle se collerait à la phrase suivante, qui n'a
            # rien interrompu.
            if self._enveloppe_interruption:
                ligne, self._enveloppe_interruption = (
                    self._enveloppe_interruption, "")
                texte = ent.coller(texte, ligne)
                self._dire(f"   🎚 {ligne}")
        # ET LE TOUR S'OUVRE ICI, avant que quoi que ce soit ne parte. Le
        # faire au fond de l'orchestrateur, c'était le faire après la synthèse
        # de la première phrase : une coupure restée levée les mangeait toutes.
        self._ouvrir_un_tour("une phrase envoyée")
        self._etat("think")
        self._tour_en_vol = True
        # LA RETENUE SE POSE AVANT LE FIL, jamais après : `tour()` lit le
        # drapeau à son entrée pour construire sa bouche, et une retenue
        # arrivée une milliseconde trop tard donnerait une bouche ordinaire —
        # c'est-à-dire une réponse prononcée que personne n'attendait encore.
        if anticipe and self.orchestrateur is not None:
            # ON NE RETIENT PAS CE QUI EST DÉJÀ ENGAGÉ. Entre la pause qui a
            # fait partir le morceau et l'instant où il arrive ici, il s'est
            # écoulé une transcription — des dixièmes, parfois des secondes.
            # Si le seuil est tombé pendant ce temps-là, l'événement
            # d'engagement a déjà eu lieu et n'a trouvé aucune réponse à
            # engager : retenir maintenant, ce serait retenir pour toujours.
            # C'est l'une des deux faces du défaut du 2026-12-15 23:30.
            if self._engagement_deja_atteint():
                logger.info("🔭 le seuil d'engagement était déjà franchi — la "
                            "réponse part ENGAGÉE, sans passer par la retenue")
                self._dire("   🔭 engagée d'emblée (le silence a déjà tenu)")
            else:
                self.orchestrateur.retenir()
            # ET LA FILE SE FERME : à partir d'ici un tour vole, et le morceau
            # suivant devra attendre sa clôture (§ 8.1). Dans les deux cas :
            # engagé ou retenu, c'est un tour, et il n'y en a jamais deux.
            self._garde.fermer()
        # Chaque tour repart d'une réponse non écrite : sans cette remise à
        # zéro, un tour où `_prononcer` n'est pas passé — panne du cerveau,
        # réponse vide — hériterait du drapeau du tour d'avant et sa réponse ne
        # s'écrirait jamais.
        self._reponse_ecrite = False
        self._nouveau_tour_dyn()
        self._fil_tour = threading.Thread(
            target=self._tour_de_travail, args=(texte, pieces),
            name="tour-cerveau", daemon=True)
        self._fil_tour.start()

    def _fil_tour_vivant(self) -> bool:
        """Le fil du tour tourne-t-il VRAIMENT ? Voir `_soumettre`."""
        fil = getattr(self, "_fil_tour", None)
        return fil is not None and fil.is_alive()

    def _tour_de_travail(self, texte: str, pieces) -> None:
        """Le tour, sur le fil. Ne lève jamais : une panne du cerveau n'est pas
        une panne de la session, et l'utilisateur doit pouvoir reparler."""
        try:
            resume = self.orchestrateur.tour(texte, pieces)
            # LES FICHIERS PRODUITS ATTERRISSENT ICI, SUR CE FIL : la
            # politique du § 10 peut poser une question, et `_tour_fini`
            # vit sur Tk, où une question gèle tout. Une panne du dépôt
            # n'est pas une panne du tour : elle se dit, et le tour s'affiche.
            try:
                self._atterrir_livrables(resume)
            except Exception as e:                            # noqa: BLE001
                logger.warning("📥 dépôt des livrables impossible : %s", e)
            self._journal_conversation(texte, resume)
        except Exception as e:                                # noqa: BLE001
            logger.warning("🧠 le tour a levé : %s", e)
            self.after(0, self._dire, f"🧠 le tour n'a pas abouti : {e}")
            self.after(0, self._etat, "error")
            # Le drapeau se baisse même quand le tour tombe : sans cela, une
            # panne du cerveau condamnerait la sonnette pour le reste de la
            # session — elle attendrait la fin d'un tour qui n'aura pas lieu.
            self.after(0, self._decrocher)
            return
        finally:
            # LE DRAPEAU APPARTIENT AU FIL, PAS À L'AFFICHAGE DE SON RÉSULTAT.
            #
            # Il n'était baissé que dans `_tour_fini` — donc UNIQUEMENT quand
            # le tour réussissait. Un tour qui LÈVE le laissait posé, et
            # l'application se murait : toute parole partait en attente, 🔄
            # refusait « un tour est en cours », et ⏹ n'y touchait pas. Relevé
            # en séance, et l'utilisateur ne pouvait plus rien relancer :
            #
            #     ⏳ un tour est en cours — ⏹ d'abord, puis 🔄.
            #     ⏹ interrompu — 0 question(s) pendante(s) résolue(s)
            #     ⏳ un tour est en cours — ⏹ d'abord, puis 🔄.
            #     … à l'infini
            #
            # Ici, il se baisse par TOUTES les sorties — réussite, panne,
            # interruption. C'est le seul endroit qui les voit toutes.
            self.after(0, self._tour_termine)
        self.after(0, self._tour_fini, resume)

    # Les deux branches de la question du § 10 offertes ici. « Parcourir… »
    # attend un dialogue de fichiers, qui vit sur Tk : pas encore.
    DEPOSER_LIVRABLE, REJETER_LIVRABLE = "Déposer", "Rejeter"

    def _atterrir_livrables(self, resume) -> None:
        """Les fichiers que le modèle a PRODUITS atterrissent — § 10. **Fil de
        travail, jamais Tk.**

        `core.fichiers_entrants` existait dans l'onglet, s'affichait, se
        sauvegardait, et n'était lu par personne : un Markdown produit par
        Copilot n'arrivait nulle part. Copilot l'a écrit lui-même dans sa
        synthèse du 23 septembre 2026 — « aucun fichier n'est apparu, le lien
        rendait 404 » — parce qu'un `blob:` ne vit que dans sa page. Le
        connecteur le lit désormais dans la page et rend une pièce FICHIER
        avec ses octets ; c'est ici qu'elle se pose.

        Trois modes, ceux du réglage : `workspace` dépose et le dit ;
        `proposer` demande, avec « Déposer » retenu au silence après le délai
        d'une proposition ; `imposer` demande sans échéance, rien n'est écrit
        tant qu'on n'a pas répondu. Jamais d'écrasement : un nom pris devient
        « nom (2).ext ». Ce qui a été fait REMPLACE la pièce dans le résumé,
        pour que le fil dise où est le fichier plutôt qu'un lien mort.
        """
        livrables = list(getattr(resume, "livrables", None) or ())
        if not any(getattr(p, "octets", None) for p in livrables):
            return
        mode = str(self.config_.lire("core.fichiers_entrants", "workspace")
                   or "workspace").strip()
        dossier = self._dossier_seance()
        for i, piece in enumerate(livrables):
            octets = getattr(piece, "octets", None)
            if not octets:
                continue
            nom = _nom_de_fichier_sur(piece.nom or "livrable")
            if mode == "workspace":
                choix = self.DEPOSER_LIVRABLE
            else:
                propose = mode != "imposer"
                q = Question(
                    genre=EMBARQUEMENT if propose else ARBITRAGE,
                    titre="Un fichier produit par le modèle",
                    message=(f"« {nom} » ({len(octets)} octets). Le déposer "
                             f"dans l'espace de travail ({dossier}) ?"),
                    options=[self.DEPOSER_LIVRABLE, self.REJETER_LIVRABLE],
                    defaut=self.DEPOSER_LIVRABLE if propose else None,
                    delai=DELAI_PROPOSER_S if propose else None,
                    apercu=_apercu_octets(octets),
                    origine="agent", demandeur=vd.APPLICATION, module="core")
                choix = self.file.poser(q)
            if choix == self.DEPOSER_LIVRABLE:
                chemin = _ecrire_sans_ecraser(dossier, nom, bytes(octets))
                logger.info("📥 livrable déposé : %s", chemin)
                dit = f"déposé dans {chemin}"
            elif choix == self.REJETER_LIVRABLE:
                dit = "non retenu — rien n'a été écrit"
            else:
                dit = "sans réponse — rien n'a été écrit"
            livrables[i] = ct.Piece(genre=ct.TEXTE, nom=piece.nom, texte=dit,
                                    origine="livrable", preambule="[livrable]")
        resume.livrables = livrables

    def _dossier_seance(self) -> Path:
        """`workspace/seances/<départ>/` — tout ce qu'une séance produit, au
        même endroit : les fichiers du modèle, la conversation.

        Demandé en ces mots : « à voir si ces fichiers dans le workspace ne
        devraient pas être placés dans un sous-dossier de session avec
        notamment le md de la conversation ». Le départ est celui de la
        séance ; sans séance ouverte, « hors-seance ». Créé à la première
        écriture, jamais avant : une séance sans fichier ne laisse pas de
        dossier vide.
        """
        workspace = (self.config_.chemin_absolu("core.workspace")
                     or (self.config_.racine / "workspace"))
        depart = getattr(self, "_seance_depart", None) or "hors-seance"
        dossier = Path(workspace) / "seances" / depart
        dossier.mkdir(parents=True, exist_ok=True)
        return dossier

    def _journal_conversation(self, texte: str, resume) -> None:
        """`conversation.md` s'enrichit à chaque tour — `core.log_conversations`.
        **Fil de travail. Ne lève jamais.**

        Le réglage existait — « Journaliser les tours », coché — et n'était
        lu par personne. Ce fichier est CE QUE L'UTILISATEUR RELIT : sa phrase,
        la réponse, les outils passés, les fichiers déposés. Le journal de
        séance (`workspace/journal/*.jsonl`), lui, est fait pour prouver après
        coup, et n'écrit le contenu que si `core.journal_contenu` le demande ;
        celui-ci écrit le contenu par nature, c'est son objet — et c'est
        pourquoi il a sa propre case, qu'on peut décocher.
        """
        if not bool(self.config_.lire("core.log_conversations", True)):
            return
        try:
            chemin = self._dossier_seance() / "conversation.md"
            neuf = not chemin.exists()
            lignes = []
            if neuf:
                lignes.append(f"# Conversation — séance "
                              f"{getattr(self, '_seance_depart', '') or ''}\n")
            # CE QU'IL A DIT, PAS CE QU'ON A AJOUTÉ DEVANT. L'étiquette d'une
            # suite et l'enveloppe de l'échelle d'interruption parlent AU
            # MODÈLE ; ce fichier-ci est fait pour être relu par l'utilisateur,
            # et son instrument n'a rien à y faire (§ 9.2, point 6).
            lignes.append(f"\n### {time.strftime('%H:%M:%S')} — 🗣\n\n"
                          f"{an.sans_etiquette(texte)}\n")
            reponse = (getattr(resume, "texte", "") or "").strip()
            if reponse:
                lignes.append(f"\n🤖 {reponse}\n")
            appels = int(getattr(resume, "appels", 0) or 0)
            if appels:
                lignes.append(f"\n_({appels} outil(s)"
                              + (f", {resume.refuses} refusé(s)"
                                 if getattr(resume, "refuses", 0) else "")
                              + ")_\n")
            for piece in getattr(resume, "livrables", None) or ():
                nom = (getattr(piece, "nom", "") or "").strip()
                ou = (getattr(piece, "texte", "") or "").strip()
                lignes.append(f"\n🔗 {nom} — {ou}\n" if nom and ou != nom
                              else f"\n🔗 {ou or nom}\n")
            if getattr(resume, "motif_arret", ""):
                lignes.append(f"\n⏹ {resume.motif_arret}\n")
            with chemin.open("a", encoding="utf-8") as f:
                f.write("".join(lignes))
            if neuf:
                self.after(0, self._dire,
                           f"📝 la conversation s'écrit dans {chemin}")
        except Exception as e:                                # noqa: BLE001
            logger.warning("📝 conversation.md : %s", e)

    def _tour_termine(self) -> None:
        """Le fil du tour a rendu la main, quelle qu'en soit la raison."""
        self._tour_en_vol = False

    def _tour_fini(self, resume) -> None:
        """Ce qu'on montre du tour. **Fil Tk.**"""
        # ON LA RETIENT ICI, et seulement si elle existe. Un tour qui n'a rien
        # produit — panne du cerveau, flux vide — ne doit pas effacer la
        # dernière vraie réponse : 🔊 relirait alors le silence, juste après le
        # moment où l'on en a le plus besoin.
        if (resume.texte or "").strip():
            self._derniere_reponse = resume.texte
        # `_prononcer` l'a peut-être DÉJÀ écrite, juste avant de la faire lire.
        # La réécrire ici la ferait apparaître deux fois — une fois avant la
        # parole, une fois après.
        if (resume.texte and not self._reponse_ecrite
                and (self._retours() != "voix" or self._parole_muette)):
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
        # ET LE MOTIF DE CHAQUE REFUS, sous le compte. « 1 outil(s), 1
        # refusé(s) » ne dit pas si c'est la réponse de l'utilisateur qui
        # s'est perdue, un second arbitrage qu'il n'a pas vu, ou l'outil qui a
        # échoué — trois causes, trois remèdes, et un seul chiffre pour les
        # trois. Le modèle, lui, reçoit ce motif depuis toujours.
        for motif in resume.motifs_refus:
            self._dire(f"      ↳ {motif}")
        # LES FICHIERS QUE LE CERVEAU A PRODUITS, ET OÙ ILS SONT. Un document
        # généré par Copilot n'est pas téléchargé : il est posé dans le
        # OneDrive de l'utilisateur, et la réponse n'en montre qu'une carte.
        # L'écrire ici est le seul moyen qu'il ne soit pas perdu — la voix
        # ne relit pas une adresse, et une carte que personne n'a lue est un
        # fichier que personne ne retrouvera.
        for piece in getattr(resume, "livrables", None) or ():
            nom = (getattr(piece, "nom", "") or "").strip()
            ou = (getattr(piece, "texte", "") or "").strip()
            self._dire(f"   🔗 {nom} — {ou}" if nom and ou and nom != ou
                       else f"   🔗 {ou or nom}")
        if resume.interrompu:
            self._dire(f"   ⏹ {resume.motif_arret}")
        if not resume.texte and not details:
            self._dire("   (le cerveau n'a rien rendu)")
        self._etat("ready" if self.en_marche else "stopped")
        # LA CLÔTURE EST ARRIVÉE : ce qui attendait dans la file de garde peut
        # partir — § 8.1. AVANT la place d'attente ordinaire, parce qu'une
        # suite est la CONTINUATION de ce qui vient d'être interrompu, et que
        # l'ordre de la conversation ne se négocie pas.
        if self._anticipe():
            self._garde.ouvrir()
            if not self._garde.vide:
                self.after(0, self._liberer_la_garde)
                return
        # CE QUI A ÉTÉ DIT PENDANT LE TOUR PART MAINTENANT, et AVANT la
        # sonnette : une parole humaine passe devant la demande d'un module.
        attente, self._en_attente = self._en_attente, None
        if attente is not None:
            texte, pieces = attente
            self._dire(f"   ⏳ et voilà ce qui attendait : {texte[:60]}")
            self._soumettre(texte, pieces)
            return
        # On décroche À LA FIN D'UN TOUR, et pas seulement quand la sonnette
        # prévient : une sonnerie arrivée PENDANT un tour a été mise en file
        # et son avis est tombé dans le vide, puisque nous n'étions pas libres.
        # Sans ce second point de reprise, elle attendrait la prochaine.
        self._decrocher()

    # ==================================================================
    # La sonnette — § 3.6, quand un module réclame un tour
    # ==================================================================
    def _sonnerie_deposee(self, relance) -> None:
        """La sonnette prévient. **Depuis un fil quelconque.**

        On ne fait RIEN ici que sauter sur le fil de Tk : la sonnette est
        appelée depuis la boucle d'un SDK ou le fil d'un mod, et toucher un
        widget depuis là est le défaut que le contrat de fil (§ 3.5) existe
        pour empêcher.
        """
        try:
            self.after(0, self._decrocher)
        except Exception:                                     # noqa: BLE001
            # La fenêtre se ferme : la sonnerie reste en file et mourra avec
            # elle. Ce n'est pas une panne.
            pass

    def _decrocher(self) -> None:
        """Donner la parole à UN module qui l'a réclamée. **Fil Tk.**

        Trois conditions, et chacune protège l'utilisateur plutôt que le code :

          • la session tourne — sinon l'assistant repartirait tout seul après
            un ⏹, ce qui ressemblerait à un arrêt qui n'a pas pris ;
          • aucun tour en vol — deux tours en parallèle sur le même cerveau
            mêleraient deux conversations ;
          • un cerveau est branché — sinon il n'y a personne pour répondre.

        Le barge-in reste la protection de dernier ressort : si l'utilisateur
        se met à parler pendant que l'assistant rend son résultat, c'est la
        chaîne vocale qui tranche, comme pour n'importe quelle réponse.
        """
        self._tour_en_vol = False
        if not self.en_marche or self.orchestrateur is None:
            return
        relance = self.sonnette.prochaine()
        if relance is None:
            return
        # CE QUI SE PASSE SE VOIT. Un tour qui démarre sans que personne ait
        # parlé est déroutant si rien ne l'annonce — on dit qui a sonné et
        # pourquoi, avant que le cerveau ne prenne la parole.
        self._dire(f"🔔 {relance.source} : {relance.motif or 'demande la parole'}")
        self._soumettre(relance.texte, [])

    # ==================================================================
    # La chaîne vocale — § 4.2
    # ==================================================================
    def _perime(self, jeton: int) -> bool:
        """Ce fil appartient-il encore à la session en cours ? § 3.5.

        Appelée depuis un fil de TRAVAIL, et volontairement sans verrou : une
        lecture d'entier est atomique en Python, et ce qu'on veut ici n'est pas
        une exclusion mutuelle mais un constat — « on m'a arrêté pendant que je
        chargeais ». La seule course possible est de se croire encore vivant un
        instant de trop, et le contrôle suivant la rattrape.
        """
        return jeton != self._session

    def _demarrer_voix(self, jeton: int = 0) -> None:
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
            # ENTRE DEUX MOTEURS, on regarde si l'on nous a arrêtés. Whisper
            # seul met une vingtaine de secondes : attendre la fin des cinq
            # pour s'apercevoir qu'un ⏹ est passé ferait charger un
            # demi-gigaoctet pour rien, et retarderait d'autant la session
            # suivante que l'utilisateur a peut-être déjà relancée.
            if self._perime(jeton):
                self.after(0, self._dire,
                           "   ⏹ chargement abandonné — la session a été "
                           "arrêtée pendant le lancement.")
                return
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
            # `_dit` ÉTAIT JETÉ. `pour_le_micro` compose depuis toujours ce
            # qu'il faut dire — « aucun carnet pour ce micro », et depuis
            # lesquels on pourrait repartir — et personne ne l'affichait. On
            # changeait de micro, on perdait l'autorité vocale, et le seul
            # message qui l'expliquait mourait dans une variable.
            if _dit:
                self.after(0, self._dire, f"🔑 {_dit}")
        # LA PROPOSITION DÉPEND DU CARNET VIDE, PAS DE SA RECONSTRUCTION.
        #
        # Elle était enfermée dans la garde ci-dessus — « le carnet est absent,
        # ou son estampille a changé ». Or changer de MICRO ne change pas le
        # modèle d'empreinte : `_carnet_courant()` reconstruisait bien le
        # carnet du nouvel appareil, rendait un objet valide, et la garde était
        # donc FAUSSE. On n'entrait jamais dans le bloc, et la proposition ne
        # partait pas.
        #
        # Relevé en séance : « je viens de changer le périphérique vers un
        # casque et cela ne m'a pas proposé de reprendre un carnet existant ».
        # Les empreintes étaient là, sous le nom de l'appareil d'avant, et la
        # phrase qui l'expliquait ne sortait qu'au journal.
        #
        # La bonne condition n'a jamais été « a-t-on refait le carnet » mais
        # « ce carnet-ci est-il vide » — c'est elle qui décrit le problème de
        # l'utilisateur, et elle est vraie dans les deux chemins.
        if (self.carnet is not None and not len(self.carnet)
                and not self._perime(jeton)):
            self._proposer_un_carnet(estampille or "aucun")

        # LA CHAÎNE SE CONSTRUIT DANS UNE VARIABLE LOCALE, et ne devient
        # `self.chaine` qu'après un dernier contrôle. C'est LE défaut corrigé
        # ici : l'assignation directe ressuscitait la session qu'un ⏹ venait
        # d'arrêter, parce que `_arreter_voix()` n'avait rien trouvé à arrêter
        # au moment où il est passé.
        if self._perime(jeton):
            self.after(0, self._dire,
                       "   ⏹ moteurs chargés, mais la session a été arrêtée — "
                       "le micro ne s'ouvre pas.")
            return

        # QUELLE VOIX PARLE, avant de demander au carnet ce qu'il en sait. Le
        # carnet garde une empreinte par timbre — moteur et voix choisie — et
        # sans cette ligne il rendrait celle d'une autre voix, ou rien.
        try:
            synthese = charges.get(mt.SYNTHESE)
            self.carnet.signature = (synthese.signature() if synthese
                                     is not None else "")
        except Exception as e:                                # noqa: BLE001
            logger.info("🔊 signature de la voix inconnue (%s) — le carnet "
                        "retombera sur son empreinte sans signature", e)
            self.carnet.signature = ""

        # LE DÉTECTEUR NEUTRALISÉ SE DIT DANS LE FIL, pas seulement au
        # journal — § 11.2, invariant 1.
        #
        # Rapporté en séance : « il manque plus que le… », et le modèle
        # répondant « je n'ai pas la fin ». La phrase avait été coupée en plein
        # milieu, sur une pause de réflexion.
        #
        # La cause n'était dans aucun seuil. La case « Attendre la fin de ma
        # phrase » était COCHÉE, le modèle était sur le disque, il se chargeait
        # sans erreur — et il rendait 1,0 (« fini ») sur TOUT, parce que le
        # variant posé là ne sait pas juger le français. Mesuré : sur des
        # phrases françaises clairement finies, il rend 0,00002 à 0,0004 ; sur
        # des phrases clairement inachevées, 0,00001 à 0,0015. Les deux
        # nuages se recouvrent — il ne discrimine pas. En anglais, la même
        # mesure donne 0,99 contre 0,39.
        #
        # Le chargeur le détecte et le neutralise, ce qui est juste. Mais il ne
        # le disait qu'en AVERTISSEMENT au journal, au milieu de quarante
        # lignes de démarrage. À l'écran, la case restait cochée et promettait
        # une attente qui n'avait jamais lieu : chaque phrase se fermait sur le
        # seul minuteur de silence. C'est la panne qui imite le bon
        # fonctionnement, prise par l'autre bout — et le réglage qu'on croit
        # actif est justement ce que ce projet passe ses journées à traquer.
        #
        # On le dit donc AVEC SA CONSÉQUENCE CHIFFRÉE. « Le détecteur est
        # neutralisé » ne veut rien dire pour qui ne l'a pas écrit ; « chaque
        # phrase se fermera au bout de 2,5 s de silence » se comprend, et se
        # corrige — en remontant le silence, ou en posant le bon modèle.
        _fdt = charges.get(mt.FIN_DE_TOUR)
        if (_fdt is not None and getattr(_fdt, "muet", False)
                and ct.coche(self.config_.lire("core.use_turn_detector",
                                               True))):
            _sil = _entier_ou(self.config_.lire("core.silence_ms", 1500), 1500)
            self.after(
                0, self._dire,
                f"   ⚠ « Attendre la fin de ma phrase » est cochée, mais le "
                f"détecteur ne sait pas juger cette langue — il est "
                f"NEUTRALISÉ. Chaque phrase se fermera donc au bout de "
                f"{_sil / 1000:.1f} s de silence : une pause pour réfléchir "
                f"la coupera en deux. "
                f"{getattr(_fdt, 'motif', '') or ''}".rstrip())

        chaine = ch.Chaine(
            self.config_, ecoute=charges[mt.ECOUTE],
            transcription=charges[mt.TRANSCRIPTION],
            synthese=charges[mt.SYNTHESE], empreinte=charges[mt.EMPREINTE],
            fin_de_tour=charges[mt.FIN_DE_TOUR],
            chevauchement=charges[mt.CHEVAUCHEMENT],
            roles=self.carnet.roles_du_micro(), voix=dict(self.carnet.voix),
            # La générosité de chaque voix — mesurée à l'enrôlement, c'est
            # l'échelle sur laquelle se place la barre de l'inconnu.
            generosites=dict(getattr(self.carnet, "generosites", {}) or {}),
            # La voix de l'assistant vient du CARNET : enregistrée depuis ce
            # qu'on a vraiment ENTENDU, elle vaut mieux qu'une empreinte prise
            # sur la sortie propre de la synthèse.
            #
            # ET SOUS LA SIGNATURE DE LA VOIX COURANTE. Le carnet en garde
            # plusieurs — une par moteur et par voix choisie — parce que ce
            # qu'on entend de Kokoro ne ressemble pas à ce qu'on entend de
            # Piper. Sans la poser, on comparerait l'assistant à un timbre qui
            # n'est plus le sien : il se prendrait pour un inconnu et se
            # couperait lui-même.
            assistant=self.carnet.assistant,
            sur_phrase=lambda p: self.after(0, self._phrase_entendue, p),
            sur_rejet=lambda m: self.after(0, self._dire, m),
            # L'ÉCHELLE D'INTERRUPTION — § 6.2. Les deux rappels arrivent du
            # FIL AUDIO : on ne fait rien ici que sauter sur celui de Tk, et
            # c'est le troisième point du contrat de fil (REPRISE § 4.4).
            sur_interruption=lambda i: self.after(
                0, self._lecture_interrompue, i),
            sur_fin_de_lecture=lambda: self.after(0, self._lecture_finie),
            # L'ENVOI ANTICIPÉ — § 4.1 et § 9.3. Trois rappels, et tous
            # sautent sur le fil de Tk : ce qu'ils déclenchent ouvre un tour,
            # interrompt un cerveau, pilote une console web. Rien de cela n'a
            # sa place dans un rappel de carte son.
            sur_morceau=lambda x: self.after(0, self._morceau_entendu, x),
            sur_engagement=lambda: self.after(0, self._engagement),
            sur_reprise_parole=lambda: self.after(
                0, self._reprise_de_parole),
            interruption=self.interruption,
            # LA SORTIE CHOISIE À L'ÉCRAN, PAS SEULEMENT L'INDEX FORCÉ.
            #
            # On ne lisait que `output_device` — le champ AVANCÉ, « index
            # forcé », vide chez tout le monde. La liste déroulante que
            # l'utilisateur voit et règle, `output_device_name`, n'était jamais
            # consultée : `None` partait à `sounddevice`, qui prend alors la
            # sortie par DÉFAUT de Windows. On croyait avoir choisi son casque
            # et l'assistant parlait ailleurs — ou, si le défaut du système
            # était muet, ne parlait plus du tout.
            #
            # Le plus trompeur : le bouton d'essai, lui, passait par
            # `per.essayer_sortie`, qui RÉSOUT le nom. Il rendait donc du son
            # sur l'appareil choisi, à l'instant même où la session n'en
            # rendait aucun. Le seul endroit qui disait vrai était celui qui
            # servait à vérifier.
            #
            # `per.index` fait le travail — le nom fait foi, l'index forcé
            # reste l'échappatoire quand deux appareils portent le même nom, et
            # `None` veut dire « le système décide », pas « le premier venu ».
            #
            # ET ON PASSE UNE FONCTION, PAS UN INDEX. Le lecteur vit toute la
            # session ; un index résolu ici serait celui du démarrage, et
            # changer la sortie dans l'onglet Périphériques ne toucherait plus
            # rien jusqu'au prochain ▶. Relevé en séance : le casque est
            # choisi, le bouton d'essai joue dedans, et la synthèse sort
            # ailleurs. Résoudre coûte un dixième de milliseconde, mesuré.
            lecteur=lct.Lecteur(peripherique=self._sortie_choisie,
                                interrompu=self._interrompu),
            journal=logger)

        # OUVRIR LE MICRO EST UN GESTE, pas un calcul : on ne le fait pas pour
        # une session morte. Et l'on publie AVANT d'ouvrir, pour qu'un ⏹ qui
        # arriverait pendant `demarrer()` trouve enfin quelque chose à arrêter.
        if self._perime(jeton):
            return
        self.chaine = chaine

        # ON CHAUFFE LA SYNTHÈSE AVANT D'OUVRIR LE MICRO, et c'est mesuré : le
        # tout premier `prononcer()` du processus — amorçage espeak, première
        # inférence onnxruntime, du natif qui ne relâche pas le GIL — fige tout
        # Python de 258 à 860 ms d'un seul tenant. Micro déjà ouvert, le rappel
        # PortAudio est en Python : il n'est plus servi, et le pilote jette
        # l'entrée. C'est le « input overflow » qui arrivait pile après
        # « session ouverte ».
        #
        # Un mot jeté suffit — le gel retombe à 5-7 ms — et il ne s'entend pas :
        # `chauffer()` synthétise sans lire. Ne PAS compter sur
        # `apprendre_ma_voix()` pour le faire : quand le carnet porte déjà une
        # référence d'assistant, elle sort sans rien prononcer, et la première
        # synthèse redevient celle de l'accueil.
        self._chauffer_la_synthese(chaine)

        ok, motif = chaine.demarrer(self._entree_choisie())
        if self._perime(jeton):
            # Arrêté PENDANT l'ouverture du micro. On referme ce qu'on vient
            # d'ouvrir : un micro qui reste actif après un ⏹ écoute une pièce
            # où l'on croit avoir tout coupé.
            chaine.arreter()
            if self.chaine is chaine:
                self.chaine = None
            self.after(0, self._dire,
                       "   ⏹ micro refermé — la session a été arrêtée pendant "
                       "son ouverture.")
            return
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
        # L'ACCUEIL EST LE DERNIER CONTRÔLE, et c'est par lui que le défaut se
        # voyait : deux messages d'accueil pour une session relancée, parce que
        # le fil de la PREMIÈRE finissait sa course et prononçait le sien.
        # Prononcer est irréversible — on ne rattrape pas une phrase dite.
        if charges[mt.SYNTHESE] is not None and not self._perime(jeton):
            # Sans cette empreinte, l'assistant ne se reconnaît pas et se coupe
            # lui-même dès la première syllabe.
            chaine.apprendre_ma_voix()
            # PUIS ON L'ANNONCE, à voix haute. L'ordre compte : l'empreinte
            # d'abord, sinon la toute première phrase de l'assistant se ferait
            # prendre pour quelqu'un qui parle et il se couperait lui-même.
            self.after(0, self._dire, f"🔊 {ch.PHRASE_ACCUEIL}")
            motif = chaine.annoncer()
            if motif:
                self.after(0, self._dire, f"   ({motif})")
            # ET ON LA GARDE. Apprise à chaque session, la voix de l'assistant
            # serait reperdue à chaque fermeture — et la toute première phrase
            # de la session suivante se ferait de nouveau prendre pour un
            # inconnu, donc couperait. Le carnet la range sous `__assistant__`,
            # à côté des voix, avec la même estampille de modèle.
            entendue = chaine.assistant_entendu
            if entendue and self.carnet is not None:
                self.carnet.assistant = entendue
                ecrit, dit = self.carnet.enregistrer()
                self.after(0, self._dire,
                           "🔊 voix de l'assistant apprise depuis le micro et "
                           "gardée au carnet." if ecrit
                           else f"🔊 voix apprise, mais le carnet n'a pas pu "
                                f"être écrit : {dit}")

    def _proposer_un_carnet(self, modele: str) -> None:
        """Aucune voix sur ce micro : en reprendre d'un autre ? **Fil de travail.**

        Changer de micro faisait perdre l'autorité vocale d'un coup. Les
        empreintes étaient pourtant là, intactes, rangées sous le nom de
        l'appareil d'avant — et rien ne le disait ni ne proposait de les
        reprendre. On réenrôlait tout en croyant avoir tout perdu.

        **On PROPOSE, on n'adopte pas**, et le message dit pourquoi : une
        empreinte dépend du micro qui l'a prise, donc reprendre peut mal
        reconnaître. C'est un choix qui appartient à qui va parler.
        """
        try:
            dossier = self.racine / str(self.config_.lire("core.voices_dir",
                                                          "mes_voix"))
            candidats = cr.Carnet.suggerer(dossier, self._carnet_micro, modele)
        except Exception as e:                                # noqa: BLE001
            logger.warning("🔑 suggestion de carnet impossible : %s", e)
            return
        if not candidats:
            return
        # Trois au plus : au-delà, on ne choisit plus, on subit une liste.
        options = [f"{c['micro']} ({c['voix']} voix)" for c in candidats[:3]]
        rien = "Repartir de zéro"
        rep = self.file.poser(Question(
            genre=ARBITRAGE,
            titre="Reprendre des voix déjà enrôlées ?",
            message=(f"Aucune voix n'est enrôlée sur « {self._carnet_micro} ». "
                     "D'autres micros en ont. Les empreintes dépendent de "
                     "l'appareil qui les a prises : la reprise fait gagner "
                     "l'enrôlement, mais si l'on te reconnaît mal, il faudra "
                     "réenrôler."),
            options=options + [rien], defaut=None,
            # Aucune ligne de grille : cette question passe par la file, pas
            # par la porte, et rien n'a lu de grille pour choisir son canal.
            module="core", demandeur="auto",
            delai=45.0))
        if not rep or rep == rien:
            return
        choisi = candidats[options.index(rep)] if rep in options else None
        if choisi is None:
            return
        ok, dit = self.carnet.reprendre(choisi["chemin"])
        self.after(0, self._dire, ("🔑 " if ok else "⚠ ") + dit)

    def _chauffer_la_synthese(self, chaine) -> None:
        """Fait synthétiser un mot SANS le lire, micro encore fermé.

        Le coût réel n'est pas la lecture, c'est la PREMIÈRE inférence : espeak
        s'amorce, onnxruntime alloue, et tout cela est du natif qui garde le
        GIL. Le faire pendant que la capture tourne coûte de l'audio jeté ; le
        faire avant ne coûte qu'une fraction de seconde, sur un fil où personne
        n'attend.

        Ne lève jamais et ne dit rien en cas d'échec : un préchauffage raté ne
        doit pas empêcher une session de s'ouvrir — au pire on retombe sur le
        comportement d'avant.
        """
        moteur = None
        try:
            moteur = chaine.moteurs.get(mt.SYNTHESE)
        except Exception:                                     # noqa: BLE001
            return
        if moteur is None:
            return
        try:
            debut = time.monotonic()
            moteur.prononcer("bonjour")
            logger.info("🔊 synthèse chauffée en %.0f ms — micro encore fermé",
                        (time.monotonic() - debut) * 1000)
        except Exception as e:                                # noqa: BLE001
            logger.info("🔊 préchauffage de la synthèse impossible (%s) — on "
                        "continue", e)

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
        # UNE QUESTION VOCALE ATTEND-ELLE ? Alors cette phrase est peut-être
        # sa réponse, et elle ne part pas au modèle. L'arbitre tranche — qui
        # parle, ce qu'il dit — et rend la main sans bloquer (§ 9.4).
        ecoute = self.arbitre.entendre(
            phrase.texte, qui=phrase.locuteur or "quelqu'un",
            autorite=vr.peut_accorder(phrase.role) and not phrase.provisoire)
        if ecoute.dit:
            self._dire(f"   {ecoute.dit}")
        if ecoute.consommee:
            return
        # LA TRANSCRIPTION CONFIRME CE QUE LA DURÉE A DÉCIDÉ — § 6.4 point 1.
        # « Stop » est bref et veut l'inverse d'un « mm-hmm » : la durée seule
        # le ferait reprendre la lecture.
        if self._parole_par_dessus_la_lecture(phrase):
            return
        # LE RASSEMBLEUR N'ENVOIE PLUS RIEN QUAND LE MODE EST ACTIF — point 6
        # de la directive. Il garde tout son rôle : la phrase entière vient
        # d'être écrite au fil, et le journal de conversation la recevra. Mais
        # le modèle, lui, l'a DÉJÀ reçue, morceau par morceau, à chaque pause —
        # la renvoyer ici la ferait traiter deux fois, et la seconde fois il
        # répondrait à une question à laquelle il vient de répondre.
        #
        # Rien n'est perdu : l'écouteur annonce aussi LE RESTE à la fermeture
        # du segment, donc toute parole est couverte par au moins un morceau,
        # y compris une phrase trop brève pour qu'une pause se soit installée
        # au milieu.
        if self._anticipe():
            return
        # ET ÇA PART AU CERVEAU. Même point de jonction que la saisie clavier :
        # les deux voies produisent exactement le couple (texte, pièces) que
        # l'orchestrateur attend, et il n'y a donc qu'un seul endroit où l'on
        # décide qu'un tour a lieu.
        self._partir(phrase.texte, phrase.peut_embarquer)

    # ------------------------------------------------------------------
    # Le presse-papier D'ABORD, le tour ENSUITE
    # ------------------------------------------------------------------
    def _partir(self, texte: str, peut_embarquer: bool = True) -> None:
        """Ramasse ce qui doit l'être, puis lance le tour. **Fil Tk.**

        **LE RAMASSAGE AUTOMATIQUE NE MARCHAIT PLUS DÈS QUE LE SAS DEMANDAIT.**

        `au_moment_de_parler()` était appelé ici même, sur le fil d'interface.
        Tant que la politique valait `autoriser`, le sas ne demandait rien et
        l'on ne voyait pas la faute. Le jour où l'utilisateur a réglé
        `politique_generale = imposer` — « je veux que tout soit demandé » —
        le ramassage s'est mis à poser une question, et la garde de
        `_question_embarquement` l'a refusée : elle refuse TOUTE question
        d'embarquement venue du fil Tk, parce que l'attendre depuis lui est un
        interblocage complet. Le sas rendait donc `None`, la pièce n'était
        jamais retenue, et **rien ne partait plus jamais avec la parole.**

        Le geste 📋, lui, continuait de marcher — il passe par
        `_traverser_en_fond`, c'est-à-dire par un fil. Deux chemins pour la
        même chose, un seul conforme au contrat : c'est la signature de ce
        défaut-là, et on l'a déjà payée trois fois dans ce fichier.

        LE TOUR ATTEND LA RÉPONSE, et c'est voulu : décider si le
        presse-papier part est une décision SUR CE TOUR-CI. La prendre après
        l'envoi n'aurait aucun sens, et la prendre avant est exactement ce que
        `imposer` demande.

        Le chemin rapide reste rapide : sans rien en attente, on ne crée aucun
        fil et l'on part sur-le-champ. `en_attente()` ne lit pas le contenu,
        seulement le numéro de séquence et les formats.
        """
        if not self.veilleur.en_attente():
            self._partir_vraiment(texte, peut_embarquer)
            return
        self._dire("   📋 presse-papier à examiner…")
        threading.Thread(
            target=self._ramasser_puis_partir, args=(texte, peut_embarquer),
            name="presse-avant-tour", daemon=True).start()

    def _ramasser_puis_partir(self, texte: str, peut_embarquer: bool) -> None:
        """Le sas sur un FIL DE TRAVAIL, puis on rend la main à Tk."""
        try:
            self.veilleur.au_moment_de_parler()
        except Exception as e:                                # noqa: BLE001
            # UN RAMASSAGE QUI ÉCHOUE NE MANGE PAS LA PAROLE. Ce que
            # l'utilisateur a dit lui appartient : il part avec ou sans pièce,
            # et l'on dit laquelle des deux.
            logger.warning("📋 ramassage impossible : %s", e)
            self.after(0, self._dire, f"   📋 non ramassé : {e}")
        self.after(0, self._partir_vraiment, texte, peut_embarquer)

    def _partir_vraiment(self, texte: str, peut_embarquer: bool) -> None:
        """La file relevée et le tour lancé. **Fil Tk.**"""
        for perdu in self.embarquement.ouvrir_tour():
            self._dire(f"📥 {perdu.apercu} — oublié, trop ancien")
        pieces = self.embarquement.relever() if peut_embarquer else []
        if pieces:
            self._dire(f"   (+{len(pieces)} pièce(s))")
        elif len(self.embarquement):
            # Le rôle décide aussi de la file : quelqu'un qui peut parler ne
            # peut pas forcément faire partir ce qui attend (§ 4.5, règle 1).
            self._dire("   (la file reste : cette voix ne peut pas la faire "
                       "partir)")
        self._etat_badge()
        # ET ÇA PART. Les pièces relevées juste au-dessus n'étaient consommées
        # par personne : on les sortait de la file pour en afficher le compte,
        # puis on les laissait tomber. Elles avaient traversé le sas, elles
        # étaient prêtes, et elles n'allaient nulle part.
        self._soumettre(texte, pieces)

    def _basculer_micro(self) -> None:
        if self.chaine is None:
            self._dire("🎙 la session n'est pas ouverte.")
            return
        coupe = self.chaine.micro is not None and self.chaine.micro.coupe
        self.chaine.couper_micro(not coupe)
        self._dire("🎙 micro " + ("rouvert" if coupe else "coupé"))

    def _enroler_voix(self, nom: str = "") -> None:
        """Enrôler sans avoir à ouvrir une session.

        `nom` pré-remplit la fenêtre : demander à ré-enrôler QUELQU'UN et
        obtenir un formulaire vide n'est pas la même chose, et l'écart se paie
        — on retape le nom, ou on croit avoir ré-enrôlé alors qu'on a créé une
        seconde entrée sous une orthographe voisine.

        **Le besoin réel est de DEUX moteurs, pas de sept.** L'enrôlement veut
        entendre une voix et en tirer un vecteur : la détection de parole et
        l'empreinte suffisent. On exigeait une session ouverte — donc Whisper,
        la synthèse, la fin de tour, la détection de superposition, ET
        l'ouverture de la console du cerveau — pour dix secondes de voix.

        C'est la même faute que celle déjà corrigée pour la CONSULTATION du
        carnet (voir `_bloc_carnet`) : « il fallait charger cinq modèles pour
        voir à qui l'on avait donné l'autorité ». On l'avait réparée d'un côté
        et laissée de l'autre.

        Session déjà ouverte : on s'y greffe, rien à charger.
        """
        if self.carnet is None:
            self._dire("🔑 aucun carnet pour ce micro.")
            return
        if self.chaine is not None:
            # SESSION OUVERTE : on se GREFFE dessus. Rien à charger, rien à
            # ouvrir — le micro tourne déjà, l'empreinte est déjà en mémoire,
            # et `observer()` existe justement pour qu'un tiers reçoive les
            # trames sans rien décider ni rien déranger.
            #
            # Ouvrir un second flux « pour être tranquille » coûterait un
            # périphérique pris deux fois et quelques secondes de chargement,
            # pour un résultat identique.
            self._panneau_dit("")
            uv.FenetreEnrolement(self, self.chaine, self.carnet, nom=nom,
                                 apres=self._voix_enrolee, journal=logger)
            return
        self._nom_a_enroler = nom
        self._dire("🔑 enrôlement — j'ouvre le micro avec la détection de "
                   "parole et l'empreinte seules. Un instant.")
        threading.Thread(target=self._chaine_pour_enroler,
                         name="enrolement-leger", daemon=True).start()

    def _panneau_dit(self, texte: str, occupe: bool = False) -> None:
        """Parle DANS le panneau du carnet, là où l'on a cliqué."""
        if self.panneau_voix is not None:
            try:
                self.panneau_voix.dire(texte, occupe)
            except Exception:                                 # noqa: BLE001
                pass

    def _chaine_pour_enroler(self) -> None:
        """Charge les deux moteurs et ouvre le micro. **Fil de travail.**

        Sur un fil, parce que l'empreinte met quelques secondes à se charger et
        que le fil d'interface ne doit jamais attendre — une fenêtre figée sans
        un mot est le pire des retours.
        """
        try:
            ecoute = mt.charger(mt.ECOUTE, self.config_, logger)
            empreinte = mt.charger(mt.EMPREINTE, self.config_, logger)
        except Exception as e:                                # noqa: BLE001
            self.after(0, self._echec_enrolement,
                       f"🔑 chargement impossible : {e}")
            return
        if empreinte is None:
            self.after(0, self._echec_enrolement,
                       "🔑 le modèle d'empreinte n'a pas pu se charger — sans "
                       "lui, une voix ne peut pas être apprise.")
            return
        chaine = ch.Chaine(self.config_, ecoute=ecoute, empreinte=empreinte,
                           roles=self.carnet.roles_du_micro(),
                           voix=dict(self.carnet.voix), journal=logger)
        ok, motif = chaine.demarrer(self._entree_choisie())
        self.after(0, self._ouvrir_enrolement_leger, chaine, ok, motif)

    def _echec_enrolement(self, dit: str) -> None:
        """Un enrôlement qui n'a pas pu s'ouvrir le DIT dans le panneau, et
        rend son bouton — sinon il reste grisé sur « chargement… » pour
        toujours, et l'on croit l'application bloquée."""
        self._dire(dit)
        self._panneau_dit(dit)

    def _ouvrir_enrolement_leger(self, chaine, ok: bool, motif: str) -> None:
        if not ok:
            chaine.arreter()
            self._echec_enrolement(f"🔑 le micro ne s'ouvre pas : {motif}")
            return
        self._panneau_dit("")
        # LE MICRO EST PRIS : on le marque, et ▶ Démarrer le respecte.
        self._chaine_enrolement = chaine
        self._rafraichir_etat()
        fenetre = uv.FenetreEnrolement(
            self, chaine, self.carnet, nom=getattr(self, "_nom_a_enroler", ""),
            apres=self._voix_enrolee, journal=logger)

        # ON REFERME LE MICRO QUOI QU'IL ARRIVE — enrôlement conclu, annulé,
        # ou fenêtre fermée d'une croix. Ne le fermer que sur le succès
        # laisserait un micro ouvert sur une pièce où l'on croit avoir tout
        # coupé, et c'est exactement ce qu'on promet de ne pas faire.
        def refermer(evenement=None) -> None:
            if evenement is not None and evenement.widget is not fenetre:
                return                        # un widget enfant, pas la fenêtre
            chaine.arreter()
            self._chaine_enrolement = None
            self._rafraichir_etat()
            self._dire("🔑 micro refermé.")
        fenetre.bind("<Destroy>", refermer)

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
            # LES RÉGLAGES BASCULÉS SE VOIENT TOUT DE SUITE, et sans
            # reconstruire l'onglet : reconstruire relirait la configuration et
            # effacerait les modifications non enregistrées faites ailleurs.
            # On touche la seule ligne concernée.
            if accord is not None:
                for chemin in accord.reglages:
                    self.after(0, self._refleter, chemin)
            elif evenement == "retire":
                # « Tout retirer » ne nomme aucun accord : on repeint ce qui
                # est à l'écran plutôt que de laisser des marques périmées.
                self.after(0, self._refleter_tout)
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

    def _essayer_peripherique(self, champ, valeur: str) -> None:
        """Le bouton ▶ d'un périphérique. **Appelé depuis le fil d'interface.**

        L'essai JOUE et ENREGISTRE : quelques secondes pendant lesquelles le
        fil qui l'exécute ne fait rien d'autre. Le tenir sur le fil d'interface
        figerait la fenêtre — et pendant un essai de micro, la barre de niveau
        qu'on regarde justement cesserait de bouger.
        """
        if self.en_marche:
            # LA SESSION TIENT DÉJÀ LES APPAREILS. Ouvrir un second flux sur le
            # même micro échoue selon le pilote, ou pire, vole l'entrée à la
            # chaîne en cours sans que rien ne le dise.
            self._dire("🎚 arrête la session (⏹) avant d'essayer un "
                       "périphérique : elle les tient déjà.")
            return
        self._dire(f"🎚 essai de « {valeur or 'l\'appareil du système'} »…")

        def travail():
            try:
                ok, dit = per.essayer(champ.cle, valeur)
            except Exception as e:                            # noqa: BLE001
                ok, dit = False, f"l'essai a levé : {e}"
            self.after(0, self._dire, ("🎚 " if ok else "⚠ ") + dit)

        threading.Thread(target=travail, name="essai-peripherique",
                         daemon=True).start()

    def _refleter(self, chemin: str) -> None:
        """Une ligne de réglage relit sa valeur. **Fil d'interface.**"""
        if self.rendu is None:
            return
        try:
            self.rendu.refleter(chemin, self.config_.lire(chemin))
        except Exception:                                     # noqa: BLE001
            pass

    def _refleter_tout(self) -> None:
        if self.rendu is None:
            return
        for ligne in self.rendu.panneau.lignes():
            self._refleter(ligne.chemin)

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
        # LE COFFRE S'OUVRE SUR UN FIL, JAMAIS ICI.
        #
        # `_coffre_ouvert()` peut poser DEUX questions — « créer le coffre ? »
        # puis le mot de passe maître — et les deux passent par la file, donc
        # attendent la boucle Tk. Les attendre DEPUIS elle est l'interblocage
        # complet du contrat de fil : le fil qui attend la réponse est celui-là
        # même qui devrait l'afficher. C'est la quatrième fois que ce piège se
        # présente dans ce fichier, et il se paie toujours en application morte.
        if champ.chemin == "core.coffre":
            self._dire("🔐 ouverture du coffre…")
            threading.Thread(target=self._editer_coffre_en_fond,
                             name="coffre-editeur", daemon=True).start()
            return
        fen = tb.ouvrir(self, champ.chemin, self.config_, apres=self._batir,
                        **({"autorite_connue": self._autorite_connue()}
                           if champ.chemin == "core.validations" else {}))
        if fen is None:
            self._dire(f"⚙️ « {champ.libelle} » n'a pas encore d'éditeur — "
                       "la table reste telle quelle, elle n'est pas écrasée.")

    def _editer_coffre_en_fond(self) -> None:
        """Ouvre le coffre, PUIS rend la main à Tk pour l'afficher."""
        coffre = self._coffre_ouvert()
        self.after(0, self._montrer_le_coffre, coffre)

    def _montrer_le_coffre(self, coffre) -> None:
        """La fenêtre du coffre. **Fil Tk**, et le coffre est déjà ouvert."""
        if coffre is None:
            self._dire("🔐 le coffre n'a pas été ouvert — rien à montrer.")
            return
        tb.ouvrir(self, "core.coffre", self.config_, apres=self._batir,
                  coffre=coffre)

    def _autorite_connue(self):
        """Une voix a-t-elle l'autorité ? `None` quand on n'en sait rien.

        Le distinguer de `False` évite d'avertir à tort : une alarme qui crie
        sans raison est une alarme qu'on cesse de lire.
        """
        # La chaîne quand elle tourne, le carnet sinon : l'autorité est
        # ÉCRITE au carnet (§ 4.2), on n'a pas besoin d'une session ouverte
        # pour savoir si quelqu'un la porte.
        try:
            if self.chaine is not None:
                return bool(self.chaine.roles.autorite())
            if self.carnet is not None:
                return bool(self.carnet.roles_du_micro().autorite())
        except Exception as e:                                # noqa: BLE001
            logger.debug("🔑 autorité illisible : %s", e)
        return None

    # ==================================================================
    # Les sources de l'utilisateur — § 4.5
    # ==================================================================
    # ==================================================================
    # Les outils de confidentialité — un par genre, § 5.2
    # ==================================================================
    # ==================================================================
    # Se retirer de l'écran le temps d'une capture
    # ==================================================================
    def _sur_le_fil_tk(self, faire, defaut=None, delai: float = 2.0):
        """Exécute `faire` sur la boucle Tk et rend ce qu'il rend.

        **Depuis Tk, on appelle tout de suite.** Poster et attendre son propre
        fil est l'interblocage complet — le piège qui s'est présenté quatre fois
        dans ce fichier (§ 4, piège 4).

        **Depuis un fil de travail, on poste et l'on attend, BORNÉ.** La capture
        du modèle arrive par là, et une attente sans délai ferait pendre l'outil
        si la boucle Tk est occupée ou déjà fermée. Passé le délai, on rend le
        défaut : on capture alors avec la fenêtre à l'écran, ce qui est laid
        mais jamais bloquant.
        """
        if threading.get_ident() == self._fil_tk:
            return faire()
        boite, fini = {}, threading.Event()

        def _dans_tk():
            try:
                boite["v"] = faire()
            except Exception as e:                            # noqa: BLE001
                logger.debug("🖥️  geste Tk refusé : %s", e)
            finally:
                fini.set()

        try:
            self.after(0, _dans_tk)
        except Exception:                                     # noqa: BLE001
            return defaut
        if not fini.wait(delai):
            return defaut
        return boite.get("v", defaut)

    def _masquer_pour_la_capture(self) -> list:
        """Retire de l'écran ce qui y est À NOUS. Rend de quoi le remettre.

        **On ne touche QUE ce qui est visible**, et c'est tout le sel : une
        fenêtre déjà réduite, déjà retirée, ou jamais montrée n'est pas cachée
        — donc pas remise ensuite. Masquer sans regarder aurait produit
        l'inverse du geste demandé : la capture terminée, l'application
        réapparaîtrait devant l'utilisateur qui l'avait justement réduite.

        **Et l'on retient l'ÉTAT, pas seulement le fait.** Une fenêtre
        maximisée remise par `deiconify()` seul revient en taille normale : le
        geste aurait redimensionné l'application au passage.
        """
        # ÉTIONS-NOUS DEVANT ? La question se pose AVANT de cacher quoi que ce
        # soit, et elle décide de la restitution.
        #
        # `withdraw()` démappe ; `deiconify()` remappe — et remapper REMONTE la
        # fenêtre dans la pile. Une application posée derrière l'éditeur, donc
        # invisible pour l'utilisateur mais parfaitement « viewable » pour Tk,
        # se retrouvait devant après chaque capture. Relevé en séance :
        # « l'application était déjà cachée, après le print-écran elle est
        # réaffichée ».
        #
        # Une fenêtre RÉDUITE, elle, n'a jamais été concernée : `state()` rend
        # « iconic », on ne la retient pas, on ne la rend pas. C'est le cas
        # « derrière » qui manquait, et les deux se ressemblent vus de l'écran.
        devant = cb.fenetre_au_premier_plan()
        self._etions_devant = bool(
            devant is not None
            and (cb.de_notre_processus(devant.handle)
                 or self._nos_fenetres(devant)))
        caches = []
        fenetres = [self] + [w for w in self.winfo_children()
                             if isinstance(w, tk.Toplevel)]
        for f in fenetres:
            try:
                etat = f.state()
                if etat not in ("normal", "zoomed") or not f.winfo_viewable():
                    continue
                f.withdraw()
                caches.append((f, etat))
            except Exception as e:                            # noqa: BLE001
                logger.debug("📸 fenêtre non masquée : %s", e)
        if caches:
            # Le retrait doit être POSÉ avant qu'on rende la main : sans cela,
            # l'attente qui suit court pendant que Tk n'a encore rien fait.
            try:
                self.update_idletasks()
            except Exception:                                 # noqa: BLE001
                pass
        return caches

    def _rendre_les_fenetres(self, caches: list) -> None:
        """Remet exactement ce qu'on avait retiré, dans l'état où c'était.

        **Y COMPRIS SA PLACE DANS LA PILE.** Remettre une fenêtre, c'est la
        remapper, et remapper la remonte devant. Si nous n'étions pas au
        premier plan avant la capture, nous n'avons aucune raison d'y être
        après : on la redescend. Sans cela, chaque capture du modèle ramenait
        l'application par-dessus ce que l'utilisateur regardait — c'est-à-dire
        le contraire exact du geste qu'on venait d'ajouter.
        """
        devant = getattr(self, "_etions_devant", True)
        for f, etat in caches:
            try:
                f.deiconify()
                if etat == "zoomed":
                    f.state("zoomed")
                if not devant:
                    f.lower()
            except Exception as e:                            # noqa: BLE001
                logger.debug("📸 fenêtre non rendue : %s", e)

    def _capturer_brut(self, ecrans: str = ""):
        """Ce que le corps sait faire, et qu'un module ne refait pas.

        Rend des pièces BRUTES : c'est la vue prêtée au module qui les fait
        traverser le sas, avec l'identité du module. Filtrer ici appliquerait
        la politique du corps à la place de celle du mod.

        **On se retire de l'écran d'abord**, et c'est ici parce que les DEUX
        chemins passent par là : le 📸 de l'utilisateur et l'outil du modèle.
        Le faire dans `_capturer` seul aurait laissé la capture du modèle
        montrer l'application — c'est-à-dire le cas où elle gêne le plus, un
        modèle qui regarde l'écran pour décider où cliquer.
        """
        # `remplace` PAR ÉCRAN, et c'est le numéro qui l'identifie — pas le nom
        # du fichier, qui porte un horodatage et serait donc toujours neuf.
        #
        # Reprendre l'écran 1 périme la capture précédente de l'écran 1 ; l'
        # écran 2 ne touche à rien. C'est le producteur qui le déclare parce
        # qu'il est le seul à savoir ce qui, chez lui, se remplace.
        caches = self._sur_le_fil_tk(self._masquer_pour_la_capture, []) or []
        # RIEN DE VISIBLE, RIEN À ATTENDRE. L'application réduite ou en tâche de
        # fond ne coûte alors pas un dixième de seconde à chaque capture du
        # modèle — et il en prend beaucoup.
        if caches:
            time.sleep(MASQUER_MS / 1000.0)
        try:
            vues = src.capturer(ecrans)
        finally:
            # DANS TOUS LES CAS. Une capture qui échoue ne doit pas laisser
            # l'application invisible : on ne saurait même plus la rappeler.
            if caches:
                self._sur_le_fil_tk(
                    lambda: self._rendre_les_fenetres(caches))
        return [ct.Piece(genre=ct.IMAGE, nom=c.nom, octets=c.octets,
                         origine="capture", remplace=f"ecran:{c.numero}")
                for c in vues]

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
        # SUR UN FIL : le sas peut poser une question, et l'attendre depuis Tk
        # gèle l'application entière. Voir `_traverser_en_fond`.
        self._traverser_en_fond(brutes, "capture", "📸")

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
        # SUR UN FIL, comme la capture et le dépôt : le sas peut poser une
        # question, et l'attendre depuis Tk gèle l'application entière.
        self._traverser_en_fond([piece], "presse", "📋")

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


def _entier_ou(valeur, defaut: int) -> int:
    """Un entier de configuration, ou le repli. Ne lève jamais.

    Elle ne sert qu'à ÉCRIRE un chiffre dans une phrase d'avertissement : une
    valeur illisible ne doit pas empêcher l'avertissement de sortir, sans quoi
    on perdrait le message pour la faute qu'il signale.
    """
    try:
        return int(float(valeur))
    except (TypeError, ValueError):
        return defaut


def _nom_de_fichier_sur(nom: str) -> str:
    """Un nom que Windows accepte, sans chemin : ce qui vient du modèle ne
    choisit ni le dossier ni la lettre du lecteur."""
    # Le NOM d'abord — après le dernier séparateur, quel qu'il soit —, puis
    # ce que Windows refuse dans un nom. Dans l'autre ordre, « ..\C:\plan.md »
    # devenait un seul nom plat, « _.._C__plan.md ».
    base = nom.replace("\\", "/").rsplit("/", 1)[-1]
    propre = "".join("_" if c in ':*?"<>|' else c for c in base).strip(". ")
    return (propre or "livrable")[:120]


def _ecrire_sans_ecraser(dossier: Path, nom: str, octets: bytes) -> Path:
    """Écrit dans `dossier`, JAMAIS par-dessus : un nom pris devient
    « nom (2).ext » (§ 10, règle 2)."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    cible = dossier / nom
    racine, ext = Path(nom).stem, Path(nom).suffix
    n = 2
    while cible.exists():
        cible = dossier / f"{racine} ({n}){ext}"
        n += 1
    cible.write_bytes(octets)
    return cible


def _apercu_octets(octets: bytes, borne: int = 300) -> str:
    """Ce que l'utilisateur va lire d'un fichier produit : le début, s'il se
    lit comme du texte ; sa taille sinon."""
    try:
        t = bytes(octets[:borne * 2]).decode("utf-8")
    except UnicodeDecodeError:
        return f"{len(octets)} octets (binaire)"
    t = t.strip()
    return t[:borne] + ("…" if len(octets) > borne else "")


def _infobulle(widget, texte: str) -> None:
    """L'infobulle du THÈME, pas une seconde.

    Elle vivait ici, et le feutre en a eu besoin à son tour. Deux copies d'un
    même comportement, c'est deux occasions de les voir diverger — et celle
    qu'on n'a pas modifiée est toujours celle qu'on regarde quand on cherche
    pourquoi l'autre se comporte autrement.

    Les icônes de la barre portent la moitié du sens : sans infobulle, il faut
    pouvoir demander ce qu'elles veulent dire. C'est un libellé court, donc pas
    d'enroulement — il se pose au-dessus, comme avant.
    """
    th.infobulle(widget, texte)


# CE QUE LE DRAPEAU DEMANDE. Deux orthographes pour une seule chose : celle
# qu'on retient et celle qu'on tape par réflexe. Refuser la seconde ferait
# croire à un outil absent.
MONTRER_CONFIG = ("--montrer-config", "--dump-config")
# CHARGER LES MOTEURS UN PAR UN, ET DIRE CE QUI MANQUE. Rapporté sur un poste
# où le paquet zippé a été déposé : « erreurs de chargement des modèles, il
# les cherche dans _internal/transformers/models… » — sans le texte exact, ni
# ce que le dossier `models/` et le cache contenaient là-bas. Ce mode rend
# tout cela en une commande, sans fenêtre, avec la trace complète.
ESSAYER_MOTEURS = ("--essayer-moteurs", "--test-engines")


def essayer_moteurs(racine: Path) -> int:
    """Charge chaque moteur et imprime ce qui a marché, ce qui a manqué, et
    où l'on a cherché. **Sans fenêtre.** Rend 0 si tout charge, 1 sinon.

    Le même chargeur que la session (`mt.charger`), la même configuration,
    la même racine : un rapport bâti autrement décrirait un autre poste.
    """
    import os
    from core.voix import moteurs as mt
    chemin = racine / "config.json"
    try:
        config = cf.charger(chemin, racine)
    except cf.ConfigIllisible as e:
        print(f"configuration ILLISIBLE : {e}")
        return 1
    hf = os.environ.get("HF_HOME", "")
    print(f"racine         : {racine}")
    print(f"paquet         : {rc.ressources()}")
    print(f"HF_HOME        : {hf or '(non posé)'}")
    print(f"hors ligne     : {config.lire('core.offline_models', True)}")
    modeles = racine / "models"
    print("models/        : " + (", ".join(sorted(p.name for p in
                                                   modeles.iterdir()))
                                 if modeles.is_dir() else "ABSENT"))
    hub = Path(hf) / "hub" if hf else None
    print("cache HF       : " + (", ".join(sorted(
        p.name for p in hub.iterdir() if p.name.startswith("models--")))
        if hub is not None and hub.is_dir() else "ABSENT"))
    for cle in ("whisper_path", "turn_detector_path", "embedding_model",
                "overlap_model", "tts_engine", "kokoro_voice", "piper_voice"):
        print(f"  core.{cle:<18} = {config.lire('core.' + cle)!r}")
    # LA TRACE COMPLÈTE : c'est elle qu'on demande à quelqu'un de coller.
    # `charger()` la joint à son avertissement quand LE JOURNAL QU'ON LUI
    # PASSE est en DEBUG — pas un autre. Mesuré : passer `logger` (celui de
    # la fenêtre) et régler « core.voix » ne donnait que la ligne d'erreur.
    j = logging.getLogger("core.voix")
    j.setLevel(logging.DEBUG)
    echecs = 0
    charges = {}
    for metier in mt.METIERS:
        depart = time.monotonic()
        m = mt.charger(metier, config, j)
        duree = time.monotonic() - depart
        if m is None:
            echecs += 1
            print(f"  ✗ {metier:<14} {duree:5.1f} s — voir l'avertissement "
                  f"ci-dessus")
        else:
            print(f"  ✓ {metier:<14} {duree:5.1f} s — "
                  f"{getattr(m, 'nom', type(m).__name__)}")
            charges[metier] = m
    print(f"{len(mt.METIERS) - echecs}/{len(mt.METIERS)} moteur(s) chargé(s)")
    echecs += _aller_retour(charges.get(mt.SYNTHESE),
                            charges.get(mt.TRANSCRIPTION), config)
    echecs += essayer_mods(racine, config)
    for m in charges.values():
        try:
            m.fermer()
        except Exception:                                     # noqa: BLE001
            pass
    return 1 if echecs else 0


#: Ce que le diagnostic fait dire à la synthèse, puis relire à la
#: transcription. Court, sans nom propre, et sans rien d'un patient.
PHRASE_D_ESSAI = "Bonjour, ceci est un essai de la chaîne vocale."


def _aller_retour(synthese, transcription, config) -> int:
    """La synthèse PRONONCE, la transcription RELIT. Rend 1 si ça rate.

    **Un moteur chargé n'est pas un moteur qui marche.** Charger prouve que
    les poids sont là ; décoder prouve que tout ce que le décodage appelle
    est dans le paquet — le filtre de parole, le découpeur de jetons, et
    depuis le 2026-09-29 la fenêtre ajustée, qui conduit l'encodeur à la
    main. C'est exactement le genre de chemin qu'un paquet perd sans que le
    chargement le dise : mesuré avec `language_tags`, dont les données
    manquaient alors que Kokoro « se chargeait ».

    Sans synthèse ou sans transcription, rien à éprouver : on le dit, et ce
    n'est pas un échec de plus — le compte des moteurs l'a déjà porté.
    """
    if synthese is None or transcription is None:
        print("aller-retour   : non éprouvé (il faut la synthèse ET la "
              "transcription)")
        return 0
    try:
        depart = time.monotonic()
        son = synthese.prononcer(PHRASE_D_ESSAI)
        dit = time.monotonic() - depart
        if son is None or not len(son):
            print("aller-retour   : ✗ la synthèse n'a rien rendu")
            return 1
        depart = time.monotonic()
        texte = transcription.transcrire(son)
        lu = time.monotonic() - depart
    except Exception as e:                                    # noqa: BLE001
        logger.warning("aller-retour : %s", e, exc_info=True)
        print(f"aller-retour   : ✗ {type(e).__name__} : {e}")
        return 1
    ajustee = config.lire("core.stt_fenetre_ajustee", False)
    passages = getattr(transcription, "passages", None)
    print(f"aller-retour   : {'✓' if texte.strip() else '✗'} synthèse "
          f"{dit:.1f} s, transcription {lu:.1f} s")
    print(f"  dit          : « {PHRASE_D_ESSAI} »")
    print(f"  relu         : « {texte} »")
    print(f"  fenêtre ajustée : {ajustee}"
          + (f" — passages {passages}" if passages is not None else ""))
    return 0 if texte.strip() else 1


def essayer_mods(racine: Path, config) -> int:
    """Charge le CODE de chaque mod, puis éprouve le navigateur. Rend le
    nombre de ce qui a raté.

    **Un mod listé n'est pas un mod qui se charge.** Le registre découvre par
    le manifeste ; le code, lui, ne s'exécute qu'au démarrage du mod. Mesuré
    le 2026-09-29 sur un paquet déposé ailleurs : Copilot était proposé,
    sélectionnable — et tombait à l'ouverture, sur un import que seul le
    paquet faisait rater. `MCP/courriel` de même, sur deux modules de la
    bibliothèque standard que le paquet ne portait pas.

    On fait donc ici ce que le démarrage fera : importer chaque fichier de
    chaque mod, et lancer le pilote de Playwright puis Edge — sans ouvrir de
    session, sans toucher à aucun profil.
    """
    import importlib
    from core.registre import ENTREES
    echecs = 0
    print("mods           :")
    registre = Registre(espaces(racine), config)
    registre.decouvrir()
    for cle, entree in sorted(registre.entrees.items()):
        manifeste = getattr(entree, "manifeste", None)
        absentes = (registre._dependances_absentes(manifeste)
                    if manifeste is not None else [])
        if absentes:
            # GRISÉ PAR SA DÉPENDANCE : ce n'est pas un échec du paquet, c'est
            # ce que le manifeste annonce. On le dit, on ne le compte pas.
            print(f"  – {cle:<14} grisé : dépendance(s) absente(s) "
                  f"{', '.join(absentes)}")
            continue
        try:
            classe = registre._classe(manifeste)
            if classe is None:
                raise RuntimeError("aucune classe d'entrée")
            # LES AUTRES FICHIERS DU MOD, un par un : ce sont eux qu'un import
            # tardif va chercher, et c'est là que Copilot tombait.
            paquet = f"_mod_{manifeste.espace}_{manifeste.id}"
            dossier = Path(manifeste.racine)
            autres = ([f.stem for f in sorted(dossier.glob("*.py"))
                       if f.name not in ENTREES]
                      if dossier.is_dir() else [])
            for nom in autres:
                importlib.import_module(f"{paquet}.{nom}")
            print(f"  ✓ {cle:<14} {classe.__name__}"
                  + (f" + {', '.join(autres)}" if autres else ""))
        except Exception as e:                                # noqa: BLE001
            echecs += 1
            print(f"  ✗ {cle:<14} {type(e).__name__} : {e}")
            logger.debug("mod %s", cle, exc_info=True)
    echecs += _essayer_le_navigateur()
    return echecs


def _essayer_le_navigateur() -> int:
    """Playwright démarre-t-il, et Edge avec lui ? Rend 1 si non.

    Copilot et le mod navigateur en dépendent tous deux. Le pilote est un
    binaire Node que le paquet transporte ; Edge, lui, est celui DU POSTE
    (`channel="msedge"`) — il faut donc l'éprouver sur chaque poste, pas une
    fois à la construction.

    Un Edge sans fenêtre, sans profil, ouvert et refermé aussitôt : rien du
    profil de Copilot ni de celui de l'agent n'est touché.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        print(f"navigateur     : ✗ playwright ne s'importe pas ({e})")
        return 1
    depart = time.monotonic()
    pw = None
    try:
        pw = sync_playwright().start()
    except Exception as e:                                    # noqa: BLE001
        print(f"navigateur     : ✗ le pilote de Playwright ne démarre pas "
              f"({type(e).__name__} : {e})")
        return 1
    try:
        edge = pw.chromium.launch(channel="msedge", headless=True)
        version = edge.version
        edge.close()
    except Exception as e:                                    # noqa: BLE001
        print(f"navigateur     : ✗ Playwright démarre, mais Edge ne s'ouvre "
              f"pas ({type(e).__name__} : {str(e)[:160]})")
        return 1
    finally:
        try:
            pw.stop()
        except Exception:                                     # noqa: BLE001
            pass
    print(f"navigateur     : ✓ Playwright et Edge {version} "
          f"({time.monotonic() - depart:.1f} s)")
    return 0


def montrer_config(racine: Path) -> int:
    """Imprime l'arbre réellement composé, puis rend la main. Sans fenêtre.

    **Le même montage que l'application, pas un montage parallèle.** Charger,
    découvrir, composer : les trois gestes sont ceux de `Fenetre.__init__`, et
    ils passent par les mêmes fonctions. Un rapport bâti autrement décrirait un
    arbre qui n'est pas celui qui tourne.
    """
    chemin = racine / "config.json"
    try:
        config = cf.charger(chemin, racine)
    except cf.ConfigIllisible as e:
        # ICI, ON N'ABANDONNE PAS. La fenêtre refuse de démarrer sur une
        # configuration illisible, et elle a raison. Mais cet outil sert
        # justement à comprendre pourquoi elle refuse : rendre la main sans
        # rien dire le rendrait inutile au seul moment où on en a besoin.
        print(f"configuration ILLISIBLE : {e}")
        print(f"  fichier : {chemin}")
        return 1
    registre = Registre(espaces(racine), config)
    registre.decouvrir()
    panneau = pn.construire(registre, config, droits_corps=DROITS_CORPS)
    print(inv.rapport(chemin, config, registre, panneau))
    return 0


def main(argv: Optional[list] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    racine = rc.racine_installation()
    montrer = any(a in MONTRER_CONFIG for a in args)
    # LA SORTIE D'UN EXÉCUTABLE N'EST PAS CELLE D'UN TERMINAL. Mesuré au
    # premier paquet : `--montrer-config` est mort sur son PROPRE rapport —
    # `UnicodeEncodeError: '⟳'` — parce que la console d'un binaire
    # Windows encode en cp1252. L'outil qu'on demande à quelqu'un de lancer
    # quand plus rien ne marche tombait donc, et sur un caractère de décor.
    # `errors="replace"` plutôt qu'un flux strict : un rapport avec un « ? » à
    # la place d'une flèche se lit encore, une trace d'encodage ne dit rien.
    for _flux in (sys.stdout, sys.stderr):
        try:
            _flux.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            # Fenêtré, `sys.stdout` vaut `None` : il n'y a rien à régler.
            pass
    # LE JOURNAL S'OUVRE AVANT LA DÉCOUVERTE, et plus bas pour le rapport.
    # `--montrer-config` s'imprime sur la sortie standard et se colle à
    # quelqu'un pour qu'il aide : y déverser les lignes d'information de tout
    # le chargement noierait ce qu'on lui demande de lire. Les avertissements,
    # eux, y restent — un mod qui râle en se découvrant fait partie du rapport.
    _niveau = logging.WARNING if montrer else logging.INFO
    _sortie = sys.stdout or sys.stderr
    if _sortie is None:
        # FENÊTRÉ, IL N'Y A PAS DE CONSOLE — et ce n'est pas une perte : la
        # fenêtre branche son propre récepteur sur les journaux « core » et
        # « mod » (`_brancher_journal`), et l'onglet Journal montre tout. Sans
        # ce garde-fou, chaque ligne partirait dans un flux nul et logging
        # imprimerait ses propres erreurs par-dessus.
        logging.basicConfig(level=_niveau, format="%(message)s",
                            handlers=[logging.NullHandler()])
    else:
        logging.basicConfig(level=_niveau, format="%(message)s",
                            stream=_sortie)
    # AVANT TOUTE DÉCOUVERTE DE MODS, `--montrer-config` compris : ce rapport
    # dit quel mod est grisé et POURQUOI, et il jugerait de travers des
    # dépendances dont le dossier n'est pas encore branché.
    libs = rc.brancher_libs(racine)
    if montrer:
        if libs is not None:
            print(f"libs branché : {libs}")
        # LE RAPPORT NE CRÉE RIEN. On le lance justement quand une installation
        # ne se comporte pas comme prévu : y écrire un fichier changerait l'état
        # qu'on est venu observer, et « ABSENT — tout ce qui suit vient des
        # défauts » est précisément le diagnostic qu'on cherchait.
        return montrer_config(racine)
    if any(a in ESSAYER_MOTEURS for a in args):
        if libs is not None:
            print(f"libs branché : {libs}")
        return essayer_moteurs(racine)
    # PAS DE CONFIGURATION ⇒ ON EN POSE UNE. Voir `cf.creer_si_absent` : le
    # fichier n'est pas nécessaire pour tourner, mais l'écrire au démarrage fait
    # découvrir TOUT DE SUITE un dossier où l'on ne peut pas écrire — au lieu
    # du premier 💾, c'est-à-dire après avoir réglé le micro, le cerveau et les
    # droits. Un échec ne fait pas tomber le démarrage : il se dit.
    cree, motif = cf.creer_si_absent(racine / "config.json", racine)
    if cree:
        logger.info("⚙️  aucune configuration : « %s » a été créé avec les "
                    "défauts", racine / "config.json")
    elif motif:
        logger.warning("⚙️  %s", motif)
    Fenetre(racine).mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
