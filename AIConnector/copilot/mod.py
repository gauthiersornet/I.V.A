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
"""Le connecteur COPILOT — un cerveau qui n'a pas d'appel de fonction. § 7.

Copilot ne sait pas appeler un outil. Il faut lui ÉCRIRE une consigne, puis
RELIRE ses réponses pour y trouver ce qui ressemble à un appel. Ce savoir-faire
lui appartient (`protocole.py`, § 7.2) ; ce fichier le
branche, et porte ce qui est propre à Copilot :

  • **le verrou de la session sans trace** (§ 7.3). Sur un poste hospitalier
    c'est la garantie qui compte le plus. Elle se MESURE dans une console qu'un
    tiers contrôle — d'où un fait déclaré, pas une promesse ;
  • **déclarer les outils coûte des TOURS.** Ce n'est pas un enregistrement,
    c'est une conversation : le catalogue part en messages, chacun un tour
    complet qui peut échouer. D'où `(ok, motif)` et non `None` (§ 7.1) ;
  • **les résultats se GROUPENT.** Un aller-retour coûte 11 à 16 secondes
    mesurées : grouper est le contrat, pas une optimisation ;
  • **l'`id` d'un appel vient d'ici.** Copilot écrit volontiers « 1 » pour tous
    les appels d'une salve, et l'on rendrait trois résultats à la même
    question.

Les GESTES dans la page sont dans `console.py` — ils ne se prouvent qu'en
séance réelle, contre une console qui change sans prévenir. Tout ce fichier-ci
se prouve au banc.
"""

from __future__ import annotations

import itertools
import logging
import re
import threading
import time
from pathlib import Path
from typing import Iterator, Optional

from core import contrats as ct
# LE PROTOCOLE EST À CE CONNECTEUR, pas au corps — voir `protocole.py`.
# Copilot et llama.cpp n'ont pas le même niveau de contrôle : l'un négocie
# avec une console web, l'autre contraint son échantillonnage. Leur imposer
# une implémentation commune les tiendrait tous deux au plus faible.
from . import protocole as pt
from core.voix import filtre_parole as fp

logger = logging.getLogger("mod.ai.copilot")


# CE QU'UNE RÉPONSE DIT D'UN FICHIER. Un nom avec extension ET un verbe de
# production : c'est le signe qu'un lien PEUT paraître, et qu'il vaut de
# l'attendre un peu. Le nom seul ne suffit pas — une réponse qui parle de
# `config.json` ne produit rien, et l'attendre retarderait chaque tour.
_FICHIER_NOMME = re.compile(
    r"/mnt/data/|\b[\w\-À-ſ]+\.(md|csv|txt|json|docx|xlsx|pptx|pdf|"
    r"html?|xml|zip)\b", re.IGNORECASE)
_FICHIER_PRODUIT = re.compile(
    r"\b(cré[ée]|génér|produi|enregistr|écri[ts]|téléch|joint|pièce jointe|"
    r"export|sauvegard)", re.IGNORECASE)
_BAC_A_SABLE = re.compile(r"/mnt/data/([^\s\"'«»()<>:;,]+)")

# L'ASSISTANT — un agent Copilot de l'établissement (« Prompt Coach », un
# agent Copilot Studio…) que l'utilisateur veut solliciter à la place du
# Copilot nu. Le réglage `assistant` porte son NOM tel que la barre latérale
# l'affiche ; le premier choix, celui d'AVANT, est « aucun ». Ce libellé est
# la valeur du réglage quand rien n'est choisi — un choix se lit, un vide se
# devine.
SANS_ASSISTANT = "(aucun — Copilot seul)"
SEPARATEUR_ASSISTANTS = ";"


def _annonce_un_fichier(texte: str) -> bool:
    """La réponse dit-elle avoir PRODUIT un fichier ?"""
    t = texte or ""
    return bool(_FICHIER_NOMME.search(t) and _FICHIER_PRODUIT.search(t))


def _fichiers_du_bac_a_sable(texte: str) -> list[str]:
    """Les noms écrits sous `/mnt/data/` — le bac à sable de Copilot, que rien
    d'extérieur n'atteint. Dans l'ordre, sans doublon."""
    vus: set[str] = set()
    noms: list[str] = []
    for m in _BAC_A_SABLE.finditer(texte or ""):
        nom = m.group(1).rstrip(".").split("/")[-1]
        if nom and nom not in vus:
            vus.add(nom)
            noms.append(nom)
    return noms


def _cause(e: Exception, console) -> str:
    """La cause, en clair, quand on la connaît — sinon l'exception telle quelle.

    **UNE PANNE ORDINAIRE NE DOIT PAS SE LIRE COMME UN DÉFAUT.** Arrêter la
    session pendant qu'un tour vole referme la console ; le tour, lui, court
    encore, et tout ce qu'il touche s'écroule. Rapporté brut, cela donne :

        ⏹ le message n'est pas parti : 'NoneType' object has no attribute
          'compter_reponses'

    L'utilisateur cherche alors un bug là où il n'y a que l'arrêt qu'il vient
    de demander. On le nomme donc — et l'on ne le nomme QUE si la console a
    bien disparu : présumer la cause d'une exception qu'on n'a pas comprise
    masquerait le vrai défaut le jour où il se présentera.
    """
    if console is None and isinstance(e, AttributeError):
        return "la console a été fermée pendant le tour (session arrêtée)"
    return str(e)

# Ce que Copilot n'accepte pas : une consigne système. Elle part donc en tête
# du PREMIER message, et une seule fois — la répéter à chaque tour consomme du
# contexte et finit par être ignorée.
LIBELLE_MODELE = "Modèle"
LIBELLE_VITESSE = "Mode de réponse"

# Combien de temps on laisse la console écrire avant de conclure qu'elle a
# fini. Mesuré : un tour va de 11 à 16 secondes, une réponse longue davantage.
DELAI_REPONSE_S = 180.0
PAS_S = 0.4
# Combien de scrutations sans rien avant de conclure que la console a fini.
# Trois : elle n'a pas toujours commencé quand on regarde la première fois, et
# conclure au premier tour prendrait un démarrage lent pour une absence de
# réponse.
GRACE = 3

# COMBIEN DE TEMPS ON ATTEND QUE LA RÉPONSE COMMENCE. Ce n'est PAS la même
# question que « a-t-elle fini », et les confondre a coûté une session entière.
#
# `GRACE` répond à la seconde : trois sondages sans que rien bouge, la console
# n'écrit plus, on conclut. Appliquée à la PREMIÈRE — « a-t-elle commencé ? » —
# elle donne une patience d'une seconde deux. Copilot met couramment plus que
# cela à ouvrir la bouche, et le tout premier tour après le catalogue est le
# plus lent de tous : il porte encore le contexte qu'on vient de lui donner.
#
# Mesuré en séance, journal à l'appui : « (le cerveau n'a rien rendu) » sur le
# premier message, puis la réponse à CE message lue par le tour suivant, et le
# décalage qui ne se rattrape plus — « tout est décalé et cumulé ». La réponse
# était bien arrivée ; on avait cessé de l'attendre.
#
# RAMENÉ DE 90 À 30 SECONDES LE 21 SEPTEMBRE 2026, et ce n'est pas la même
# question qu'avant. « Apparition » désignait la BULLE de réponse — qui ne
# paraît qu'une fois Copilot en train d'écrire, d'où quatre-vingt-dix secondes
# de patience. Elle désigne désormais le CONTENEUR D'ÉCHANGE, que la page crée
# à l'envoi, mesuré 100 à 360 ms après Entrée et AVANT le premier mot (voir la
# table `ECHANGE` de `console.py`). S'il n'est pas là en trente secondes, il ne
# viendra pas : le message n'a pas été pris, et chaque seconde de plus est une
# seconde où l'utilisateur attend un tour que le corps pourrait déjà rejouer.
# Une génération en cours repousse toujours cette échéance — voir `_lire`.
DELAI_APPARITION_S = 30.0

# COMBIEN DE TEMPS ON LAISSE UN MODÈLE « EN TRAIN D'ÉCRIRE » SANS QUE RIEN NE
# BOUGE. Le bouton d'arrêt allumé prouve que la console CROIT travailler ; il
# ne prouve pas qu'elle travaille. Un modèle planté — réseau tombé, service
# qui ne répond plus — laisse ce bouton allumé jusqu'au délai total, trois
# minutes pendant lesquelles l'utilisateur parle à une console qui n'écrit
# rien, sans qu'un mot lui dise quoi faire.
#
# On regarde donc ce qui BOUGE (`Console.empreinte`) : le texte, la longueur
# brute de la zone — boutons compris, « Raisonnement… » qui avance est une
# activité —, l'état de fin. Rien n'a changé pendant ce délai, bouton
# allumé ? On INTERROMPT la génération, on le dit, et l'on rend la main : la
# console est alors propre pour le message suivant, au lieu de recevoir une
# frappe pendant une génération fantôme.
#
# Quatre-vingt-dix secondes, parce qu'une production de fichier travaille
# longtemps sans un mot visible : plus court prendrait un Copilot qui rédige
# un document pour un Copilot planté, et l'on perdrait le document.
DELAI_FIGE_S = 90.0

# Le temps laissé à la page d'authentification entre deux relectures. Elle
# navigue, redirige, rend un formulaire : relire tout de suite verrait l'écran
# d'avant et l'on retaperait dans un champ qui vient de partir. Le banc le
# ramène à zéro — il joue des états, il n'attend aucune page.
PAS_CONNEXION_S = 2.0

# Combien de fois on retape la même chose avant de conclure que ce n'est pas la
# page qui traîne, mais la valeur qui est fausse.
#
# **Sans cette borne, une adresse erronée boucle.** Microsoft la refuse, la page
# revient sur l'écran d'identifiant, on relit le réglage — le même — et on le
# retape, jusqu'à l'expiration du délai. L'utilisateur voit une console qui
# s'obstine et aucun message ne lui dit qu'il s'est peut-être trompé d'une
# lettre. Au deuxième passage on REDEMANDE, en proposant ce qui vient d'être
# refusé pour qu'il n'ait qu'à le corriger.
ESSAIS_MAX = 2

# Combien de temps on laisse la page avancer après une saisie avant de conclure
# qu'elle a été REFUSÉE.
#
# **Ni le nombre de sondages ni le changement d'écran ne distinguent les deux
# cas**, et j'ai écrit les deux avant de le voir. Compter les sondages prend la
# latence pour un refus : l'écran « Se connecter » porte les deux champs, donc
# deux secondes après l'envoi l'état vaut encore « identifiant », et l'on
# accusait une adresse juste. Attendre un changement d'écran ne marche pas
# davantage : Microsoft refuse une adresse EN RESTANT sur la même page, qu'il
# réaffiche avec un message — l'état ne bouge donc jamais, et l'on n'aurait
# plus jamais redemandé.
#
# Ce qui les sépare est le TEMPS. Une page qui a accepté avance en deux ou
# trois secondes ; une page qui refuse revient sur elle-même et y reste. Huit
# secondes laissent passer une liaison lente sans faire attendre qui s'est
# trompé d'une lettre.
PATIENCE_ECRAN_S = 8.0

# La clé de la bulle du défi. Elle sert à la RETIRER quand la connexion est
# approuvée : le nombre vaut une minute, et une annonce qui survit à son objet
# réclame un geste déjà fait. Un message qui reste après avoir cessé d'être
# vrai apprend à ne plus lire les messages.
CLE_MFA = "defi"

# Ce qu'on laisse à Copilot pour répondre aux messages d'AMORÇAGE — le
# catalogue d'outils, une correction de trame. Ce ne sont pas des tours de
# conversation, mais ils comptent comme des échanges : leur réponse occupe un
# bloc de la page, et tout ce qui vient après se compte à partir de là.
#
# **Elle doit ABOUTIR.** Un amorçage dont on n'a pas vu la réponse laisse le
# compte des blocs faux d'un, et la session entière lit alors la réponse du
# tour précédent. Mieux vaut refuser d'ouvrir le canal que l'ouvrir décalé.
DELAI_AMORCE_S = 90.0


class Mod(ct.ConnecteurIA):
    ID = "copilot"

    # Le banc remplace la console pour éprouver tout le reste sans ouvrir Edge.
    _CONSOLE = None

    def __init__(self, config, hote):
        super().__init__(config, hote)
        self.console = None
        self._ids = itertools.count(1)
        self._coupe = threading.Event()
        self._outils: list[dict] = []
        self._amorce = False
        # Combien de réponses la page portait AVANT notre message. Sans ce
        # compte, `_lire` relisait le dernier bloc — c'est-à-dire la réponse
        # PRÉCÉDENTE — et l'assistant reprononçait tout ce qu'il venait de dire
        # avant de répondre à la question posée. À chaque tour, et de plus en
        # plus long.
        self._reponses_avant = 0
        # CE QU'ON A RÉELLEMENT CONSOMMÉ AU TOUR PRÉCÉDENT.
        #
        # Relire la page à l'entrée du tour pour s'en faire un repère est
        # fragile : la réponse d'avant peut n'être pas encore publiée, et l'on
        # prend alors pour « déjà dit » un texte qui ne l'est pas. Ce qu'on a
        # dit, en revanche, on le SAIT — c'est nous qui l'avons dit.
        self._dernier_bloc = ""
        # UN ENVOI DONT ON N'A PAS VU LA RÉPONSE, et c'est ce qui manquait pour
        # que le recalage tienne. `_poser_la_page` attendait que la page soit
        # STABLE — or une page où Copilot n'a pas encore commencé à écrire est
        # parfaitement stable. On comptait donc trop bas d'un, et le tour
        # suivant lisait la réponse en retard comme la sienne.
        self._attend_reponse = False
        self._sans_trace = None
        self._motif_trace = "la console n'a pas été ouverte"
        # CE QU'ON A DÉJÀ RENDU comme livrable dans cette conversation. Les
        # liens se relèvent désormais sur tous les échanges présents dans la
        # page ; sans cette mémoire, une carte OneDrive reviendrait dans le
        # fil à chaque tour tant que la page la garde.
        self._livres: set[str] = set()
        # L'ASSISTANT EN COURS : son chemin `/chat/agent/<id>` et son nom, ""
        # quand on parle au Copilot nu. Posés par `_prendre_l_assistant`, lus
        # par le verrou § 7.3 et par la discussion neuve.
        self._assistant_href = ""
        self._assistant_nom = ""
        self._assistants: list[dict] = []

    @classmethod
    def schema_config(cls):
        return []          # le manifeste le porte — une seule source

    # ------------------------------------------------------------------
    def demarrer(self) -> tuple[bool, str]:
        fabrique = self.__class__._CONSOLE or _ouvrir_console
        try:
            self.console = fabrique(
                profil=self._profil(),
                compte=str(self.hote.reglage("compte", "") or ""),
                visible=bool(self.hote.reglage("fenetre", False)))
        except ImportError as e:
            # ON NOMME CE QUI MANQUE, on ne le devine pas. Ce message disait
            # « playwright n'est pas installé » pour TOUT import raté — y
            # compris celui de notre propre console : on a cherché Playwright
            # sur un poste où il était là.
            manque = str(getattr(e, "name", "") or "")
            if manque.split(".")[0] == "playwright":
                return False, (f"playwright n'est pas installé ({e}) — la "
                               "dépendance est VÉRIFIÉE, jamais installée en "
                               "silence")
            return False, (f"le connecteur n'a pas pu charger sa console "
                           f"({e}) — c'est un défaut du connecteur, pas une "
                           f"dépendance à installer")
        except Exception as e:                                # noqa: BLE001
            return False, f"la console n'a pas pu s'ouvrir : {e}"

        ok, motif = self.console.ouvrir()
        if not ok:
            return False, motif
        # LA CONNEXION SE FRANCHIT AVANT TOUT LE RESTE. Sans elle, le sélecteur
        # de compte n'existe pas, la conversation temporaire non plus, et le
        # § 7.3 désarme un canal en accusant la page d'avoir changé.
        franchi = self._franchir_la_connexion()
        dit = self._resoudre_compte()
        # UN COMPTE CLIQUÉ, C'EST UNE PAGE QUI REPART. Vu en séance réelle le
        # 21 septembre 2026 : la tuile est cliquée à 17:55:26.171, le verrou
        # est posé à 17:55:26.175 — quatre millisecondes plus tard, sur la
        # page de connexion qui n'a pas encore redirigé — et la garantie
        # tombe : « aucun bouton de conversation temporaire trouvé ». Le canal
        # d'outils aurait été désarmé au démarrage pour une page qui arrivait
        # deux secondes après. On la laisse donc arriver — la traversée sait
        # attendre, franchir « Rester connecté ? », ou rendre la main.
        if dit and "choisi" in dit:
            apres = self._franchir_la_connexion(apres_compte=True)
            if apres:
                dit = f"{dit} ; {apres}"
        # LES ASSISTANTS SE RELÈVENT SUR LA PAGE OUVERTE, et l'on va chez
        # celui qui est réglé — AVANT le verrou, parce que la page d'un
        # assistant n'a pas de bascule et que le verrou doit le savoir.
        _, assistant = self._prendre_l_assistant()
        self._verrouiller_la_trace()
        dits = [d for d in (motif, franchi, dit, assistant) if d]
        return True, " — ".join(dits)

    # ------------------------------------------------------------------
    # Les assistants — un agent à la place du Copilot nu
    # ------------------------------------------------------------------
    def _assistant_voulu(self) -> str:
        """Le nom réglé, ou "" pour « aucun »."""
        v = str(self.hote.reglage("assistant", "") or "").strip()
        return "" if v in ("", SANS_ASSISTANT) else v

    def _relever_les_assistants(self, fraiche: bool = False) -> list[dict]:
        """Ce que la page propose, poussé à l'onglet Cerveau SANS l'écrire sur
        le disque : la liste des choix (`maj_options`) et la mémoire
        `assistants_connus` (`maj_parametre`, en mémoire — 💾 l'écrit).
        Demandé en ces mots : « on réutilise cette liste détectée dans la
        page pour mettre à jour les choix dispo dans l'application, sans
        sauvegarder dans la config pour le moment ».

        `fraiche` : relevé dans un second onglet — voir `Console.assistants`.
        À l'ouverture la page vient d'être chargée, ce n'est pas nécessaire ;
        sur ⟳ et sur 🔄, la barre de la console peut avoir vieilli."""
        if self.console is None:
            return []
        try:
            trouves = [a for a in (self.console.assistants(fraiche=fraiche)
                                   or ())
                       if isinstance(a, dict) and a.get("nom")]
        except Exception as e:                                # noqa: BLE001
            self.hote.journal().info("🧠 assistants non relevés : %s", e)
            trouves = []
        self._assistants = trouves
        noms = [a["nom"] for a in trouves]
        try:
            self.hote.maj_options("assistant", [SANS_ASSISTANT] + noms)
            self.hote.maj_parametre("assistants_connus",
                                    SEPARATEUR_ASSISTANTS.join(noms))
        except Exception as e:                                # noqa: BLE001
            self.hote.journal().debug("🧠 liste d'assistants non poussée : %s",
                                      e)
        return trouves

    def _href_de(self, nom: str) -> str:
        for a in self._assistants:
            if str(a.get("nom") or "").strip().lower() == nom.strip().lower():
                return str(a.get("href") or "")
        return ""

    def _prendre_l_assistant(self, neuve: bool = False) -> tuple[bool, str]:
        """Relève les assistants, va chez celui qui est réglé. Rend `(ok, dit)`
        — `ok` dit si la PAGE est utilisable, `dit` ce qu'il faut en dire.

        `neuve` : on repart d'une discussion neuve (🔄) — l'assistant réglé
        s'y applique, y compris s'il vient de changer, et « aucun » ramène à
        l'accueil. Un assistant réglé mais ABSENT de la page, ou qui refuse de
        s'ouvrir, se dit et l'on continue sans lui : un nom mal orthographié
        ne doit pas coûter la séance.
        """
        # À 🔄, la barre de la page courante a pu vieillir depuis l'ouverture
        # (un agent ajouté entre-temps dans un autre navigateur) : on relit
        # dans un onglet à part. À l'ouverture, la page est fraîche.
        self._relever_les_assistants(fraiche=neuve)
        voulu = self._assistant_voulu()
        self._assistant_href = self._assistant_nom = ""
        if not voulu:
            if neuve:
                return self.console.nouvelle_discussion()
            return True, ""
        href = self._href_de(voulu)
        if href:
            try:
                ok, dit = self.console.choisir_assistant(href)
            except Exception as e:                            # noqa: BLE001
                ok, dit = False, str(e)
            if ok:
                self._assistant_href, self._assistant_nom = href, voulu
                return True, f"assistant « {voulu} »"
            sans = f"assistant « {voulu} » : {dit} — conversation sans assistant"
        else:
            connus = ", ".join(a["nom"] for a in self._assistants) or "aucun"
            sans = (f"assistant « {voulu} » introuvable dans la page "
                    f"(proposés : {connus}) — conversation sans assistant")
        if neuve:
            ok, d2 = self.console.nouvelle_discussion()
            return ok, f"{sans} ; {d2}"
        return True, sans

    def _choix_d_assistants(self) -> tuple[list, str]:
        """Les options de l'onglet : la page si la console est ouverte, sinon
        ce qu'on a retenu (`assistants_connus`). « aucun » en tête, toujours."""
        noms: list[str] = []
        if self.console is not None:
            # ⟳ : DANS UN SECOND ONGLET. La barre de la console cachée ne
            # réapprend pas un assistant ajouté ailleurs tant qu'elle n'est
            # pas rechargée, et la recharger perdrait la conversation.
            noms = [a["nom"] for a in self._relever_les_assistants(fraiche=True)]
        if not noms:
            brut = str(self.hote.reglage("assistants_connus", "") or "")
            noms = [n.strip() for n in brut.split(SEPARATEUR_ASSISTANTS)
                    if n.strip()]
        options = [SANS_ASSISTANT] + noms
        voulu = self._assistant_voulu()
        return options, (voulu if voulu in noms else SANS_ASSISTANT)

    def appliquer(self, cle: str, valeur) -> tuple[bool, str]:
        """Un réglage change EN SÉANCE. L'assistant ne se change pas au milieu
        d'une conversation : il s'appliquera à la prochaine, et le corps
        propose 🔄 tout de suite — c'est le « 🔄 » du motif qui le lui dit."""
        if cle != "assistant" or self.console is None:
            return True, ""
        v = str(valeur or "").strip()
        voulu = "" if v in ("", SANS_ASSISTANT) else v
        if voulu == self._assistant_nom:
            return True, ""
        return False, (f"« {voulu or 'sans assistant'} » s'appliquera à la "
                       f"PROCHAINE conversation — 🔄 pour basculer maintenant "
                       f"(le cerveau oublie l'échange en cours)")

    # ------------------------------------------------------------------
    # Franchir la connexion Microsoft — § 7.5
    # ------------------------------------------------------------------
    def _franchir_la_connexion(self, delai: float = 240.0,
                               apres_compte: bool = False) -> str:
        """Traverse ce qui sépare la console de la conversation.

        **Une machine à états, et c'est le point.** Le chemin dépend du réseau :
        hors VPN on traverse identifiant → mot de passe → correspondance de
        nombre → « Rester connecté ? » ; sur le VPN de l'établissement,
        l'authentification intégrée peut mener droit au but, ou passer par un
        ADFS local dont ce code ne sait rien. Rejouer une séquence figée serait
        juste sur un réseau et faux sur l'autre. On relit donc la page à chaque
        tour, et l'on agit sur ce qu'on y voit.

        **Ce qu'on ne sait pas franchir, on le REND À L'HUMAIN** plutôt que de
        cliquer au hasard dans un formulaire d'authentification : la console se
        rouvre en fenêtre et l'utilisateur finit. C'est ce qui manquait le plus
        — le connecteur détectait la page de connexion, disait « coche Fenêtre
        visible », et rien ne le faisait. La panne était diagnostiquée et
        insoluble dans le même message.

        Ne lève jamais : ne pas savoir se connecter n'est pas une raison de
        faire tomber le connecteur, la conversation seule reste utilisable.
        """
        # RELATIF, et c'est ce qui le fait marcher dans le paquet — voir
        # `_ouvrir_console`.
        from . import console as cs

        assiste = bool(self.hote.reglage("connexion_assistee", True))
        # LE CHRONOMÈTRE NE COURT PAS PENDANT QU'ON ATTEND UN HUMAIN.
        #
        # `fin` borne la PATIENCE ENVERS LA PAGE : combien de temps on laisse
        # Microsoft rediriger, charger, réafficher. Or les deux appels qui
        # posent une question — l'adresse et le mot de passe — BLOQUENT ce fil
        # aussi longtemps que l'utilisateur met à répondre, et ce temps-là
        # était décompté du même budget.
        #
        # Conséquence, constatée : on pose la question du mot de passe, la
        # personne prend le temps de le chercher, et à l'instant où elle
        # répond — ou pendant qu'elle cherche encore — le budget expire. La
        # boucle sort par le bas et `_rendre_la_main` jette une fenêtre Edge à
        # l'écran, alors qu'on lui avait promis d'attendre.
        #
        # On rend donc à `fin` exactement le temps passé à attendre quelqu'un.
        # La patience envers la PAGE reste la même ; celle envers la PERSONNE
        # n'est plus bornée par elle.
        fin = time.time() + delai
        dits: list[str] = []
        defi_dit = ""
        vu = 0
        # Quand la dernière saisie est partie, par écran. `0.0` = on n'a encore
        # rien tapé ici, donc rien à laisser avancer.
        depuis = {cs.SAISIE_ID: 0.0, cs.SAISIE_MDP: 0.0}
        # REVENIR SUR LE MÊME ÉCRAN VEUT DIRE QUE ÇA A ÉTÉ REFUSÉ. La page ne
        # dit pas « faux » : elle réaffiche simplement le champ. Compter les
        # passages est le seul moyen de distinguer « elle n'a pas encore
        # avancé » de « elle n'en veut pas ».
        essais_id = essais_mdp = 0
        # UN MOT DE PASSE TAPÉ ATTEND SON SORT. La page ne dit pas « accepté » :
        # elle passe à l'écran suivant — double authentification, « rester
        # connecté », ou la console. C'est là qu'on le dit au corps, qui
        # pourra alors proposer de le ranger ; et c'est le RETOUR sur l'écran
        # du mot de passe qui vaut refus. Voir `Hote.secret_valide`.
        mdp_tape = False
        # UN COMPTE VIENT D'ÊTRE CLIQUÉ : le sélecteur reste à l'écran pendant
        # que la page redirige, et le lire comme « il y a un sélecteur » ferait
        # rendre la main à l'instant — sur une page qui part. On lui laisse la
        # patience d'un écran, comme à une saisie.
        clique_a = time.monotonic() if apres_compte else None

        while time.time() < fin:
            # LA SESSION, PAS LE TOUR. `interrompu()` rend un drapeau UNIQUE
            # dans l'application, que le barge-in lève exactement comme le ⏹ :
            # y renoncer ici abandonnait une traversée de quatre minutes sur
            # une coupure de parole — alors que cette traversée est lancée par
            # le ▶ et n'appartient à AUCUN tour. Mesuré en séance : la
            # connexion tombait pendant que l'utilisateur approuvait sur son
            # téléphone, et la double authentification, le canal d'outils et le
            # premier tour tombaient avec elle.
            #
            # `_coupe` reste : il n'est posé que par `fermer()`, c'est-à-dire
            # la fin du mod, et là il faut bien s'arrêter.
            if self._coupe.is_set() or not self.hote.session_vivante():
                return "connexion interrompue — la session a été arrêtée"
            etat, detail = self.console.etat_connexion()

            # LE MOT DE PASSE A ÉTÉ ACCEPTÉ dès que la page est passée à
            # autre chose que lui — et une seule fois.
            if mdp_tape and etat in (cs.PRET, cs.MFA, cs.KMSI, cs.COMPTE):
                mdp_tape = False
                self.hote.secret_valide("mot_de_passe")

            if etat == cs.PRET:
                return " ; ".join(dits)

            if etat == cs.COMPTE:
                if (clique_a is not None
                        and time.monotonic() - clique_a < PATIENCE_ECRAN_S):
                    time.sleep(PAS_CONNEXION_S)
                    continue
                # Le sélecteur de compte a son propre traitement, éprouvé et
                # antérieur : on ne le refait pas ici.
                return " ; ".join(dits)

            if etat == cs.KMSI:
                # LE CLIC QUI REND LA SESSION DURABLE. Sans lui, le profil ne
                # retient qu'une session de navigateur et l'on refait une
                # double authentification tous les deux ou trois jours — c'est
                # la cause du blocage qu'on croyait venir de l'expiration.
                ok, dit = self.console.repondre_kmsi(rester=True)
                self.hote.journal().info("🔐 « Rester connecté ? » → %s", dit)
                dits.append(dit if ok else f"KMSI : {dit}")
                time.sleep(PAS_CONNEXION_S)
                continue

            if etat == cs.MFA:
                # RIEN À SAISIR, ET RIEN À DEMANDER. Le tenant valide par
                # correspondance de nombre : la page affiche un nombre que
                # l'utilisateur retape sur son téléphone. On le MONTRE, et l'on
                # attend. Demander un « code » ici inventerait un secret qui
                # n'existe pas.
                if detail and detail != defi_dit:
                    defi_dit = detail
                    # UNE BULLE, PAS UNE LIGNE DE JOURNAL. Le nombre vaut une
                    # minute et se lit une fois : écrit dans un fil qui défile,
                    # il passait inaperçu — l'utilisateur regardait son
                    # téléphone sans savoir quoi y taper. `annoncer` montre et
                    # rend la main : on continue de surveiller la page pendant
                    # qu'il approuve, ce qu'`arbitrer` interdirait.
                    self.hote.annoncer(
                        f"Approuve la connexion : tape {detail}",
                        "Microsoft demande une double authentification. Ce "
                        "nombre est à saisir dans ton application "
                        "d'authentification, sur ton téléphone.",
                        # ELLE PORTE UNE CLÉ, pour pouvoir être RETIRÉE. Voir
                        # `_defi_passe` : ce nombre vaut une minute, et il
                        # cesse d'être vrai à la seconde où la connexion est
                        # approuvée.
                        cle=CLE_MFA)
                    self.hote.journal().warning(
                        "🔐 Approuve la connexion sur ton téléphone — le "
                        "nombre à taper est %s", detail)
                    dits.append(f"double authentification (nombre {detail})")
                time.sleep(PAS_CONNEXION_S)
                continue

            # ---- ON N'EST PLUS SUR LE DÉFI : la bulle a cessé d'être vraie.
            #
            # Le retrait se fait ICI, après l'aiguillage sur `MFA` et avant
            # tous les autres états, parce que c'est le seul endroit qui les
            # voit tous — sortie par PRÊT, retour à l'identifiant, KMSI,
            # rendu à l'humain. Le poser sur la seule sortie « PRÊT » laisserait
            # la bulle debout dans tous les autres cas, qui sont justement ceux
            # où l'on regarde l'écran.
            if defi_dit:
                defi_dit = ""
                self.hote.retirer_annonce(CLE_MFA)

            if etat == cs.SAISIE_ID:
                if not assiste:
                    return self._rendre_la_main(
                        "la page demande l'identifiant", dits)
                if _trop_tot(depuis[cs.SAISIE_ID]):
                    # La page n'a pas encore eu le temps d'avancer : on attend,
                    # on ne soupçonne personne.
                    time.sleep(PAS_CONNEXION_S)
                    continue
                essais_id += 1
                if essais_id > ESSAIS_MAX:
                    return self._rendre_la_main(
                        "l'identifiant a été refusé deux fois — termine dans "
                        "la fenêtre", dits)
                _t0 = time.time()
                compte = self._adresse(refuse=essais_id > 1)
                fin += time.time() - _t0
                if not compte:
                    # RENONCER EST UNE RÉPONSE (invariant 9) : on rend la main
                    # plutôt que de redemander en boucle.
                    return self._rendre_la_main(
                        "aucune adresse fournie", dits)
                ok, dit = self.console.saisir(cs.SAISIE_ID, compte)
                self.hote.journal().info("🔐 identifiant : %s", dit)
                if not ok:
                    return self._rendre_la_main(dit, dits)
                depuis[cs.SAISIE_ID] = time.monotonic()
                time.sleep(PAS_CONNEXION_S)
                continue

            if etat == cs.SAISIE_MDP:
                if not assiste:
                    return self._rendre_la_main(
                        "la page demande le mot de passe", dits)
                if _trop_tot(depuis[cs.SAISIE_MDP]):
                    time.sleep(PAS_CONNEXION_S)
                    continue
                essais_mdp += 1
                if mdp_tape:
                    # REVENU SUR LE MÊME ÉCRAN : ce qu'on a tapé a été refusé.
                    # Le corps ne le resservira pas du coffre, et demandera.
                    mdp_tape = False
                    self.hote.secret_refuse("mot_de_passe")
                if essais_mdp > ESSAIS_MAX:
                    return self._rendre_la_main(
                        "le mot de passe a été refusé deux fois — termine "
                        "dans la fenêtre", dits)
                _t0 = time.time()
                mdp = self.hote.secret(
                    "mot_de_passe",
                    ("Il vient d'être refusé par Microsoft. Retape-le, ou "
                     "ferme cette fenêtre pour te connecter à la main."
                     if essais_mdp > 1 else
                     "La page de connexion Microsoft le réclame pour ouvrir "
                     "la console Copilot. Il n'est pas enregistré et sera "
                     "redemandé la prochaine fois."))
                fin += time.time() - _t0
                if not mdp:
                    # RENONCER EST UNE RÉPONSE (invariant 9). On ne redemande
                    # pas en boucle : on rend la main, et l'utilisateur se
                    # connecte à la main s'il le préfère.
                    return self._rendre_la_main(
                        "mot de passe non fourni", dits)
                ok, dit = self.console.saisir(cs.SAISIE_MDP, mdp)
                # `mdp` cesse d'être référencé ici. Il n'est ni journalisé, ni
                # rangé dans un attribut, ni renvoyé (§ 11.3).
                del mdp
                self.hote.journal().info("🔐 mot de passe : %s", dit)
                if not ok:
                    return self._rendre_la_main(dit, dits)
                mdp_tape = True
                depuis[cs.SAISIE_MDP] = time.monotonic()
                time.sleep(PAS_CONNEXION_S)
                continue

            # INCONNU, HORS_LIGNE — VPN, ADFS, portail captif, écran inédit.
            vu += 1
            if vu >= 3:
                return self._rendre_la_main(detail or etat, dits)
            time.sleep(PAS_CONNEXION_S)

        return self._rendre_la_main(
            "la connexion n'a pas abouti dans le temps imparti", dits)

    def _adresse(self, refuse: bool = False) -> str:
        """L'adresse de connexion : celle qui est réglée, ou celle qu'on DEMANDE.

        `login`, `identifiant` et `adresse courriel` sont la même chose, et
        c'est un seul champ.

        **`refuse=True` REDEMANDE, même si le réglage est rempli.** Sans cela,
        une adresse fausse boucle : la page la refuse, revient sur le même
        écran, on relit le même réglage et on le retape jusqu'à l'expiration.
        L'utilisateur voyait une console s'obstiner sans qu'un mot lui dise
        qu'il s'était peut-être trompé d'une lettre. On lui repropose ce qui
        vient d'être refusé — il n'a que la faute à corriger.

        **On la demande, on ne rend pas la main.** La première version ouvrait
        la fenêtre Edge dès que le réglage était vide, au motif qu'on ne devine
        pas une adresse — c'est vrai, et c'est justement pourquoi il faut la
        DEMANDER. Jeter un navigateur à la figure de quelqu'un pour lui faire
        taper ce qu'une ligne de saisie aurait recueilli, c'est le geste que le
        § 7.5 cherche à éviter dans l'autre sens.

        **Et elle est RETENUE.** Sans `maj_parametre`, on la redemanderait à
        chaque démarrage — ce qui revient à ne l'avoir jamais demandée. C'est
        déjà ce que fait `_resoudre_compte` pour le sélecteur de compte.
        """
        connu = str(self.hote.reglage("compte", "") or "").strip()
        if connu and not refuse:
            return connu
        saisie = self.hote.demander_texte(
            "compte",
            (f"« {connu} » vient d'être refusé par Microsoft. Corrige-le, ou "
             "ferme cette fenêtre pour te connecter à la main." if refuse
             else "La page de connexion Microsoft demande ton identifiant. "
                  "C'est ton adresse professionnelle — elle sera retenue pour "
                  "les prochaines fois."),
            defaut=connu)
        saisie = str(saisie or "").strip()
        if not saisie:
            return ""
        self.hote.maj_parametre("compte", saisie)
        return saisie

    def _rendre_la_main(self, pourquoi: str, dits: list) -> str:
        """Rouvre la console EN FENÊTRE et laisse l'utilisateur finir.

        C'est le geste qui manquait. Le connecteur savait dire « coche Fenêtre
        visible » ; il ne savait pas le faire, et en fenêtre invisible
        l'utilisateur n'avait aucun moyen d'obéir au conseil qu'on lui donnait.

        **Mais c'est un geste POUR QUELQU'UN.** Sans personne devant l'écran,
        ce n'est plus un secours : c'est un navigateur laissé seul, au premier
        plan, sur une page d'authentification Microsoft. On vérifie donc qu'il
        y a encore une session vivante avant d'ouvrir quoi que ce soit.
        """
        if self._coupe.is_set() or not self.hote.session_vivante():
            self.hote.journal().info(
                "🔐 %s — mais la session n'est plus vivante : la console reste "
                "MASQUÉE. Ouvrir une fenêtre sur un poste que personne ne "
                "regarde n'aide personne et laisse une page de connexion "
                "Microsoft à l'écran.", pourquoi)
            dits.append(f"{pourquoi} — console laissée masquée, "
                        "la session n'est plus vivante")
            return " ; ".join(dits)
        self.hote.journal().warning(
            "🔐 %s — la console se rouvre en fenêtre : connecte-toi, elle "
            "retiendra la session.", pourquoi)
        if self.console is not None and getattr(self.console, "visible", False):
            # Déjà visible : la rouvrir ne changerait rien et coûterait la page
            # en cours, c'est-à-dire l'écran où l'utilisateur est en train de
            # taper.
            dits.append(f"{pourquoi} — à finir dans la fenêtre")
            return " ; ".join(dits)
        fabrique = self.__class__._CONSOLE or _ouvrir_console
        try:
            self.console.fermer()
        except Exception:                                     # noqa: BLE001
            pass
        try:
            self.console = fabrique(
                profil=self._profil(),
                compte=str(self.hote.reglage("compte", "") or ""),
                visible=True)
            ok, motif = self.console.ouvrir()
        except Exception as e:                                # noqa: BLE001
            dits.append(f"{pourquoi} — et la fenêtre n'a pas pu s'ouvrir : {e}")
            return " ; ".join(dits)
        dits.append(f"{pourquoi} — fenêtre ouverte ({motif})"
                    if ok else f"{pourquoi} — {motif}")
        return " ; ".join(dits)

    # ------------------------------------------------------------------
    # § 7.5 — QUI se connecte
    # ------------------------------------------------------------------
    def _resoudre_compte(self) -> str:
        """Choisit le compte : celui qui est réglé, ou celui qu'on DEMANDE.

        C'est la panne qu'on ne devine pas : la console s'ouvre, navigue, et
        reste plantée sur « Choisir un compte ». Il n'y a alors ni zone de
        saisie ni bouton de conversation temporaire — donc le verrou § 7.3
        désarme le canal, et l'on croit à une page changée ou à un connecteur
        cassé. Elle attendait seulement qu'on lui dise qui l'on est.

        La question se pose DANS l'application plutôt qu'en jetant une fenêtre
        Edge à la figure de quelqu'un : le réglage « fenêtre visible » ne parle
        que de VOIR le navigateur, jamais de le piloter à la main.

        **La comparaison ignore la CASSE.** Relevé sur la page : l'attribut
        `data-test-id` porte l'adresse en minuscules quand le texte affiché
        garde la sienne. Une égalité stricte refusait un réglage juste, et
        c'est le genre d'écart qu'on passe une heure à ne pas voir.

        **Et la réponse est RETENUE** (`maj_parametre`), sinon on la redemande
        à chaque démarrage — ce qui revient à ne l'avoir jamais demandée.

        Rend ce qu'il faut dire, ou "" quand il n'y avait rien à faire. Ne lève
        jamais : ne pas savoir choisir un compte n'est pas une raison de faire
        tomber le connecteur, l'utilisateur peut encore se connecter à la main.
        """
        voulu = str(self.hote.reglage("compte", "") or "").strip()
        try:
            comptes = self.console.attendre_les_comptes()
        except Exception as e:                                # noqa: BLE001
            self.hote.journal().debug("👤 relevé des comptes : %s", e)
            return ""
        if not comptes:
            # Pas de sélecteur : soit la session est déjà ouverte, soit nous
            # sommes ailleurs. Dans les deux cas il n'y a personne à choisir.
            return ""
        self.hote.journal().info("👤 sélecteur de compte détecté : %s",
                                 ", ".join(comptes))

        # UN COMPTE RÉGLÉ SERT VRAIMENT. Il était lu, passé à la console… et
        # rangé dans un attribut que personne ne relisait : le réglage
        # s'affichait, se sauvegardait, et la console restait plantée sur
        # « Choisir un compte » comme s'il était vide. Le renseigner n'évitait
        # même pas la question.
        if voulu:
            # LA CASSE NE COMPTE PAS, et ce n'est pas une politesse : relevé
            # sur la page, l'attribut `data-test-id` porte l'adresse EN
            # MINUSCULES quand le texte affiché garde la sienne
            # (« jdupont@… » contre « JDupont@… »). Comparer tel quel ne
            # trouvait rien, et l'on aurait accusé le réglage.
            trouve = next((c for c in comptes
                           if c.lower() == voulu.lower()), None)
            if trouve is None:
                return (f"« {voulu} » n'est pas proposé par la page, qui offre "
                        f"{', '.join(comptes)} — corrige le réglage, ou "
                        f"vide-le pour qu'on te repose la question")
            ok, dit = self.console.cliquer_compte(trouve)
            return dit
        # UN SEUL COMPTE PROPOSÉ ⇒ pas de question. Demander « lequel ? » quand
        # il n'y a qu'une réponse possible n'est pas une précaution, c'est un
        # clic imposé — et la seule chose qu'on apprendrait de la réponse, on
        # la sait déjà. On le retient quand même.
        choix = comptes[0] if len(comptes) == 1 else None
        if choix is None:
            # `arbitrer` rend L'OPTION CHOISIE, une chaîne — ou `None`, qui
            # veut dire interrompu ou expiré, jamais un choix par défaut.
            choix = self.hote.arbitrer(
                titre="Quel compte Microsoft 365 ?",
                message="La console attend de savoir avec quel compte ouvrir "
                        "la session. Elle le retiendra pour les prochaines "
                        "fois.",
                options=list(comptes), type="radio")
        # La comparaison est INSENSIBLE À LA CASSE ici aussi : `arbitrer` rend
        # l'option telle qu'on la lui a donnée, mais un jour quelqu'un
        # normalisera les options en passant, et une égalité stricte
        # refuserait alors le choix que l'utilisateur vient de faire.
        choix = next((c for c in comptes
                      if c.lower() == str(choix or "").strip().lower()), None)
        if not choix:
            # RENONCER EST UNE RÉPONSE. On n'en choisit pas un à sa place : se
            # connecter avec le mauvais compte sur un poste hospitalier ne se
            # défait pas d'un clic.
            return "aucun compte choisi — la console reste sur la connexion"
        ok, dit = self.console.cliquer_compte(choix)
        if not ok:
            return dit
        # Il est RETENU : au réglage ET dans le fichier, par le seul chemin
        # qu'un module a le droit d'emprunter (§ 6.4).
        self.hote.maj_parametre("compte", choix)
        return dit

    def _profil(self) -> Path:
        brut = str(self.hote.reglage("profil", "profils_navigateur/copilot"))
        p = Path(brut)
        return p if p.is_absolute() else (self.hote.workspace().parent / p)

    def fermer(self) -> None:
        self._coupe.set()
        # LA GARANTIE MEURT AVEC LA CONSOLE. Elle restait à sa dernière valeur :
        # une session refermée gardait « sans trace = vrai » mesuré sur une page
        # qui n'existe plus, et la suivante rouvrait son canal d'outils sur la
        # foi d'une mesure périmée (§ 7.3).
        self._sans_trace = None
        self._motif_trace = "la console a été refermée"
        console, self.console = self.console, None
        if console is not None:
            try:
                console.fermer()
            except Exception:                                 # noqa: BLE001
                pass

    def etat(self) -> dict:
        return {"ouverte": self.console is not None,
                "sans_trace": self._sans_trace,
                "outils": len(self._outils),
                # L'ASSISTANT EN COURS, pour la barre d'état : « copilot ·
                # Prompt Coach réfléchit… ». Ce qu'on A, pas ce qu'on a réglé.
                "assistant": self._assistant_nom}

    # ------------------------------------------------------------------
    # § 7.3 — le verrou
    # ------------------------------------------------------------------
    def _verrouiller_la_trace(self) -> None:
        """Bascule la conversation temporaire, et RETIENT le résultat.

        On le mesure une fois, à l'ouverture, et `garanties()` le rend. Le
        remesurer à chaque appel rouvrirait un menu dans la console pendant
        qu'on discute.
        """
        exige = bool(self.hote.reglage("sans_trace_exige", True))
        if self._assistant_href:
            # AVEC UN ASSISTANT, LA CONVERSATION TEMPORAIRE N'EXISTE PAS —
            # mesuré le 25 septembre 2026, et dit par l'utilisateur : « quand
            # on utilise un assistant on ne peut pas demander une session
            # anonyme ». On ne cherche pas une bascule qui n'est pas là ; on
            # DIT que les échanges restent dans l'historique, et le § 7.3
            # fait le reste : exigée, la garantie tombe et le canal d'outils
            # reste fermé — c'est à l'utilisateur de décocher l'exigence s'il
            # veut les outils avec cet assistant.
            self._sans_trace = False
            self._motif_trace = (
                f"avec l'assistant « {self._assistant_nom} », la conversation "
                f"temporaire n'existe pas — les échanges restent dans "
                f"l'historique M365"
                + (" ; « Exiger une conversation temporaire » est coché, le "
                   "canal d'outils reste donc fermé (§ 7.3) — décoche-le pour "
                   "l'ouvrir avec cet assistant" if exige else ""))
            self.hote.journal().warning("🔒 %s", self._motif_trace)
            return
        if not exige:
            # L'utilisateur a décoché : on ne ment pas pour autant. « Non
            # exigé » n'est pas « garanti ».
            self._sans_trace, self._motif_trace = False, (
                "la conversation temporaire n'est pas exigée — les échanges "
                "restent dans l'historique M365")
            return
        try:
            ok, motif = self.console.conversation_temporaire(True)
        except Exception as e:                                # noqa: BLE001
            ok, motif = False, f"la bascule a échoué : {e}"
        self._sans_trace, self._motif_trace = bool(ok), motif
        if ok:
            logger.info("🔒 conversation temporaire active — %s", motif)
        else:
            logger.warning("🔒 conversation temporaire IMPOSSIBLE — %s", motif)

    def garanties(self) -> dict:
        """Un FAIT déclaré, pas une question posée (§ 7.3).

        Le corps en tire une conséquence qui ne se négocie pas : sans absence
        de trace, `declarer_outils()` n'est pas appelé, la passerelle est
        détruite, et le fil le dit. Ne pas envoyer le catalogue ne suffirait
        pas — une trame trouvée dans une réponse resterait exécutable.
        """
        return {"sans_trace": bool(self._sans_trace),
                "motif": self._motif_trace}

    def capacites_media(self) -> dict:
        """La console prend les images en mémoire, les fichiers par un chemin.

        « chemin » porte son avertissement (§ 7.4) : c'est le CONNECTEUR qui
        matérialise, au dernier moment, et le corps garde ses octets.
        """
        return {"texte": "natif", "image": "natif", "fichier": "chemin"}

    def limites(self) -> dict:
        return {"pieces_par_message":
                int(self.hote.reglage("pieces_par_message", 3) or 3)}

    # ------------------------------------------------------------------
    def declarer_outils(self, outils: list[dict]) -> tuple[bool, str]:
        """Une CONVERSATION, pas un enregistrement — et elle peut échouer."""
        if self.console is None:
            return False, "la console n'est pas ouverte"
        self._outils = list(outils or [])
        if not self._outils:
            # On ne marque PAS l'amorce : rien n'est parti, donc la consigne
            # de style n'est pas encore arrivée. La confondre avec « on a
            # appelé declarer_outils » faisait sauter la consigne du premier
            # vrai message — elle n'était alors envoyée JAMAIS, et l'agent
            # répondait en markdown à une chaîne vocale.
            return True, "aucun outil — conversation seule"
        try:
            # ON COMPTE AVANT D'ENVOYER, et l'on attend que la réponse ait
            # PARU. C'est ici que naissait le décalage d'un tour : la
            # déclaration repartait avant que Copilot ait ouvert la bouche, et
            # le premier vrai message lisait ensuite la réponse au catalogue
            # comme si elle était la sienne — puis chaque tour restait en
            # retard d'un, indéfiniment.
            avant = self.console.compter_reponses()
            # ET LE TEXTE DU DERNIER BLOC, qui est le repère qui ne ment pas.
            # Le compte peut valoir `None` — sélecteur qui ne trouve rien — et
            # l'attente n'aurait alors plus rien à quoi se raccrocher.
            avant_texte = self._texte_bloc()
            parti, motif = self.console.envoyer(pt.consigne(self._outils))
            if not parti:
                return False, f"le catalogue n'est pas parti : {motif}"
            # ET L'ATTENTE DOIT ABOUTIR. Expirer en silence remettrait le
            # compte des blocs faux d'un, et chaque tour de la session lirait
            # ensuite la réponse du tour précédent — le catalogue d'abord, puis
            # de proche en proche. Un envoi sans réponse n'est pas un envoi
            # lent : c'est un canal dont on ne peut plus rien croire.
            if not self._attendre_la_fin(avant, delai=DELAI_AMORCE_S,
                                         avant_texte=avant_texte):
                return False, (
                    f"le catalogue est parti, mais Copilot n'a pas répondu en "
                    f"{DELAI_AMORCE_S:.0f} s — sans sa réponse, tous les tours "
                    "suivants liraient celle d'avant")
            # ET SA RÉPONSE EST CONSOMMÉE ICI, tout de suite.
            #
            # Le catalogue est un message TECHNIQUE : ce que Copilot y répond
            # — « Compris, j'utiliserai les outils… » — ne s'adresse pas à
            # l'utilisateur et ne doit JAMAIS être prononcé. Compter au bon
            # moment ne suffit pas à le garantir : un comptage peut se tromper,
            # une page peut publier en retard. En avançant le repère dès que la
            # réponse a paru, elle devient inatteignable pour la lecture d'un
            # tour — quoi qu'il arrive ensuite.
            #
            # Entendu en séance : la synthèse a prononcé la réponse au
            # catalogue. C'est un message d'amorçage lu à voix haute.
            #
            # ET ON ATTEND QU'ELLE SOIT FINIE D'ÉCRIRE, pas seulement parue.
            # `_attendre_la_fin` rend la main dès que le bloc a changé et que
            # la console s'est tue un instant — or elle se tait entre deux
            # phrases. On repartait donc avec une réponse à moitié publiée.
            self._poser_la_page()
            self._reponses_avant = self.console.compter_reponses()
            # ET ON RETIENT CE QU'ON VIENT DE CONSOMMER.
            #
            # C'est ce qui manquait, et le symptôme s'est entendu : au premier
            # tour, la synthèse a prononcé « Compris : j'utiliserai uniquement
            # les actions du catalogue… » collé à la vraie réponse.
            #
            # `_dernier_bloc` n'était posé que par `_lire`. Au premier tour il
            # valait donc "" , et la lecture repartait d'une relecture de la
            # page — sur laquelle la réponse au catalogue s'écrivait peut-être
            # encore. Ce qu'on a consommé ici, on le SAIT : c'est nous qui
            # venons de l'attendre.
            self._dernier_bloc = self._texte_bloc()
        except Exception as e:                                # noqa: BLE001
            # L'utilisateur croirait Copilot outillé alors qu'il n'a rien reçu.
            return False, f"le catalogue n'est pas passé : {e}"
        self._amorce = True
        return True, f"{len(self._outils)} outil(s) déclarés en {1} message"

    def envoyer(self, tour: ct.Tour) -> Iterator[ct.Evenement]:
        self._coupe.clear()
        if self.console is None:
            yield ct.Fin("la console n'est pas ouverte")
            return
        try:
            # LA SESSION A PU EXPIRER DEPUIS LE DERNIER TOUR. On le regarde
            # AVANT de compter quoi que ce soit : une page de connexion se
            # compte à zéro, et l'on enverrait dans le vide.
            self._reprendre_si_deconnecte()
            # Les restes d'un envoi raté ne partent pas avec celui-ci — voir
            # `repondre_outils`.
            self._detacher_tout()
            for piece in tour.pieces or ():
                # UNE PIÈCE DE TEXTE VOYAGE DANS LE MESSAGE, PAS EN PIÈCE
                # JOINTE. `_message` l'y inline déjà, avec son préambule ; la
                # joindre en plus échouait — « ni octets ni chemin » — et
                # faisait tomber le tour entier. Rapporté en séance sur un
                # chemin copié depuis l'explorateur et ramassé au
                # presse-papier : « le message ne part pas ».
                if piece.genre == ct.TEXTE:
                    continue
                ok, motif = self._joindre(piece)
                if not ok:
                    # ON N'ENVOIE PAS UN MESSAGE AMPUTÉ DE SA PIÈCE.
                    #
                    # Le texte parle de la capture — « regarde cet écran » — et
                    # sans elle le modèle répond quand même, sur rien. Une
                    # réponse assurée à une question qu'il n'a pas vue coûte
                    # plus cher qu'un tour qui ne part pas : celui-ci se
                    # constate et se refait, l'autre s'ignore.
                    #
                    # ET CE QUI ÉTAIT DÉJÀ ACCROCHÉ SE DÉTACHE : sinon ces
                    # pièces partent avec le message suivant.
                    self._detacher_tout()
                    yield ct.Fin(
                        f"la pièce « {piece.nom or 'sans nom'} » n'est pas "
                        f"passée : {motif} — le message ne part pas, il serait "
                        f"sans elle")
                    return
            # QUOI QU'IL SE SOIT PASSÉ AVANT, ON RECALE LE COMPTEUR ICI.
            #
            # Recompter juste avant d'envoyer ne suffit pas — c'était déjà le
            # cas, et c'est pourtant là que le décalage naissait : on comptait
            # une page où la réponse précédente n'avait pas ENCORE paru, donc
            # le compte était trop bas d'un, et la lecture prenait cette
            # réponse-là pour la nôtre.
            #
            # On laisse donc la page se poser d'abord, puis on compte. C'est le
            # filet : même si un amorçage a expiré, même si une correction de
            # trame est partie sans réponse, le tour de l'utilisateur repart
            # d'un compte JUSTE. Une session qui lit la réponse d'avant est
            # inutilisable, et rien dans l'échange ne le dit.
            self._poser_la_page()
            self._reponses_avant = self.console.compter_reponses()
            # LE REPÈRE DU « DÉJÀ DIT » SE PREND AVANT L'ENVOI, JAMAIS APRÈS.
            #
            # `_lire` le relisait sur la page une fois le message parti. Tant
            # que la page rendait « la dernière bulle », c'était la réponse
            # précédente — l'intention. Depuis qu'elle rend LA RÉPONSE DE
            # NOTRE ÉCHANGE (voir `console.reponse`), relire après l'envoi
            # donnait le DÉBUT DE NOTRE PROPRE RÉPONSE quand Copilot est
            # rapide, et l'on sautait ses premiers mots comme déjà prononcés.
            # Le banc l'a pris sur le fait : un tour entier rendu vide.
            #
            # Ce qu'on a consommé, on le SAIT ; quand on ne le sait pas
            # — premier tour, page recalée —, la page d'avant l'envoi est le
            # seul moment où « le dernier bloc » désigne encore le tour d'avant.
            if not self._dernier_bloc:
                self._dernier_bloc = self._texte_bloc()
            parti, motif = self.console.envoyer(_message(tour,
                                                         amorce=self._amorce))
            if not parti:
                # ON NE PART PAS ATTENDRE UNE RÉPONSE À UN MESSAGE JAMAIS
                # ENVOYÉ. Sans ce verdict, on scrutait la page quatre-vingt-dix
                # secondes et le tour rendait vide, sans qu'aucune ligne ne
                # dise que rien n'était parti.
                #
                # ET L'ON SE RECALE AVANT DE RENDRE LA MAIN : le champ porte
                # peut-être encore notre texte, la page a peut-être bougé. Sans
                # cela, le tour SUIVANT partirait d'un compte faux et lirait la
                # réponse d'avant — un incident deviendrait une session perdue.
                self._se_recaler("envoi refusé par la console")
                yield ct.Fin(f"le message n'est pas parti : {motif}")
                return
            self._attend_reponse = True
            # L'amorce ne vaut que si la consigne avait quelque chose à dire :
            # sans elle, le prochain tour doit encore pouvoir la porter.
            self._amorce = self._amorce or bool(tour.consigne_systeme)
        except Exception as e:                                # noqa: BLE001
            yield ct.Fin(f"le message n'est pas parti : "
                         f"{_cause(e, self.console)}")
            return
        yield from self._lire()

    def repondre_outils(self, resultats) -> Iterator[ct.Evenement]:
        """Les résultats GROUPÉS — 11 à 16 s l'aller-retour, mesurés."""
        if self.console is None:
            yield ct.Fin("la console n'est pas ouverte")
            return
        borne = int(self.hote.reglage("pieces_par_message", 3) or 3)
        try:
            self._reprendre_si_deconnecte()
            # LA LISTE EST FIGÉE UNE FOIS. `resultats` peut être un
            # générateur : `pt.lot(list(resultats))` le consommait, puis
            # `len(list(resultats))` valait ZÉRO au tour suivant — l'attente
            # entre deux messages n'avait donc jamais lieu, et l'on enchaînait
            # les envois sur une console qui écrivait encore.
            resultats = list(resultats)
            combien = (len(resultats) + borne - 1) // borne
            # RIEN D'UN ENVOI PRÉCÉDENT NE PART AVEC CELUI-CI. Les pièces d'un
            # message qui n'est pas parti restent ACCROCHÉES au composeur, et
            # la console les envoie avec le suivant, quel qu'il soit. Vu en
            # séance le 23 septembre 2026 : trois captures d'écran parties
            # avec une phrase de l'utilisateur qui ne parlait pas d'écran.
            self._detacher_tout()
            # LES PIÈCES D'ABORD, LE TEXTE ENSUITE — et c'est le défaut le
            # plus coûteux qu'ait porté ce fichier.
            #
            # On n'attachait RIEN ici. `_joindre` n'était appelé que dans
            # `envoyer(tour)`, pour les pièces de l'utilisateur ; celles que
            # rendent les OUTILS — une capture d'écran, un fichier lu —
            # restaient sur place. Le cadre annonçait « écran joint » et
            # l'image ne partait pas.
            #
            # Le modèle le disait lui-même, et on ne l'écoutait pas :
            #
            #     « Je n'ai reçu que l'indication qu'un écran est joint,
            #       pas son contenu visuel ; je redemande la capture. »
            #
            # Il redemandait, on lui renvoyait la même promesse vide, et le
            # tour tournait en rond jusqu'au plafond de relances.
            #
            # ET LE TEXTE SE COMPOSE APRÈS LES PIÈCES, parce qu'il doit DIRE
            # ce qui n'est pas parti — voir `_porter`. C'est `pt.lot` qui
            # appelle `_porter` au moment où chaque message se compose : les
            # pièces se posent sur le composeur pour CE message, pas pour les
            # suivants.
            for rang, (message, _pieces) in enumerate(
                    pt.lot(resultats, max_par_message=borne,
                           porter=self._porter)):
                # ON COMPTE AVANT CHAQUE ENVOI. Retenir le compte d'avant le
                # PREMIER message ferait lire, à la fin, la réponse au premier
                # au lieu de celle au dernier — le même décalage d'un tour que
                # celui de la déclaration du catalogue.
                self._reponses_avant = self.console.compter_reponses()
                avant_texte = self._texte_bloc()
                parti, motif = self.console.envoyer(message)
                if not parti:
                    # LE MODÈLE ATTEND SON RÉSULTAT (invariant 4) : ne pas le
                    # lui dire le ferait enchaîner en supposant que l'outil a
                    # marché, et décrire de mémoire ce qu'il n'a jamais reçu.
                    self._se_recaler("résultat d'outil refusé par la console")
                    yield ct.Fin(f"le résultat de l'outil n'est pas parti : "
                                 f"{motif}")
                    return
                if rang < combien - 1:
                    # Chaque message d'un lot attend SA réponse avant que le
                    # suivant parte : sans cela le compte du dernier serait
                    # faux, et c'est lui qui sert à lire.
                    if not self._attendre_la_fin(self._reponses_avant,
                                                 avant_texte=avant_texte):
                        logger.warning(
                            "🧠 message %d/%d du lot sans réponse — la lecture "
                            "finale pourrait porter sur le mauvais bloc",
                            rang + 1, combien)
        except Exception as e:                                # noqa: BLE001
            yield ct.Fin(f"les résultats ne sont pas passés : {e}")
            return
        yield from self._lire()

    def _porter(self, res: ct.Resultat) -> ct.Resultat:
        """Un résultat PRÊT À PARTIR : ses pièces de texte DANS le compte
        rendu, ses images et fichiers JOINTS, et ce qui n'a pas pu l'être DIT.

        Vu en séance le 23 septembre 2026. `poste.fenetre_active` rend l'état
        des fenêtres en pièce de TEXTE — ni octets ni chemin, comme le
        presse-papier ou la liste du coffre — et `_joindre`, qui ne sait
        porter qu'une image ou un fichier, la refusait. Sur ce refus, le lot
        ENTIER ne partait pas ; les trois captures d'écran déjà accrochées au
        composeur sont parties avec la phrase suivante de l'utilisateur ; et
        le modèle, qui n'avait reçu aucun de ses deux résultats, a conclu la
        chaîne d'appels là — en le disant, d'ailleurs.

        Un résultat d'outil se DOIT au modèle (invariant 4) : rien de ce qui
        touche à ses pièces ne doit l'empêcher de partir. Une pièce de texte
        est du texte, elle part dans le compte rendu, sous son préambule ;
        une pièce qui ne se joint pas est NOMMÉE dans le compte rendu, avec
        son motif, et le reste part. Le modèle sait alors exactement ce qu'il
        a reçu et ce qu'il n'a pas reçu — c'est tout ce qu'il lui faut pour
        enchaîner, ou redemander.
        """
        lignes = [res.texte or ""]
        portees = []
        for piece in res.pieces or ():
            if piece.genre == ct.TEXTE:
                if piece.texte:
                    lignes.append(f"{piece.preambule or '[' + (piece.nom or 'pièce') + ']'}"
                                  f"\n{piece.texte}")
                continue
            ok, dit = self._joindre(piece)
            if ok:
                portees.append(piece)
                continue
            logger.warning("🧠 pièce « %s » non transmise : %s — le résultat "
                           "part sans elle, et le dit", piece.nom or "sans nom",
                           dit)
            lignes.append(f"[pièce « {piece.nom or 'sans nom'} » NON "
                          f"transmise : {dit}]")
        return ct.Resultat(ok=res.ok, texte="\n".join(l for l in lignes if l),
                           pieces=portees,
                           productions=list(res.productions or ()),
                           motif=res.motif)

    def _detacher_tout(self) -> None:
        """Purge le composeur des pièces d'un envoi qui n'est pas parti."""
        try:
            combien = int(self.console.detacher_tout() or 0)
        except Exception as e:                                # noqa: BLE001
            logger.debug("🧠 purge du composeur impossible : %s", e)
            return
        if combien:
            logger.info("🧠 %d pièce(s) d'un envoi précédent détachée(s) du "
                        "composeur — elles seraient parties avec ce message",
                        combien)

    def coller_media(self, genre: str, octets: bytes,
                     nom: str) -> tuple[bool, str]:
        """Ni fichier écrit, ni presse-papier du poste touché (§ 7.4)."""
        if self.console is None:
            return False, "la console n'est pas ouverte"
        if genre != ct.IMAGE:
            return False, f"la console ne colle que des images, pas « {genre} »"
        try:
            return self.console.coller(octets, nom, "image/png")
        except Exception as e:                                # noqa: BLE001
            return False, f"le collage a échoué : {e}"

    def interrompre_tour(self) -> None:
        """Arrêter la génération. **NE BLOQUE PAS. Jamais.**

        C'est un contrat de fil, pas une préférence (REPRISE § 4.4).
        `_reprise_de_parole` tourne sur le FIL TK et l'envoi anticipé l'appelle
        à CHAQUE reprise de parole — plusieurs fois par phrase. Or l'arrêt de
        Copilot n'est pas un `interrupt()` : c'est un clic sur un bouton qui
        n'existe pas encore, donc jusqu'à huit secondes de page. Les attendre
        ici figerait l'interface, donc la pompe des questions, donc la porte :
        un interblocage, et non une lenteur.

        Deux gestes, et c'est leur ORDRE qui compte :

          ① le drapeau de coupe, TOUT DE SUITE. Il ne coûte rien, et c'est LUI
             qui fait sortir la boucle de lecture — l'arrêt de la page ne fait
             qu'épargner les jetons de sortie ;
          ② le clic, sur un fil à lui, dont le verdict part au journal.

        **Et l'on ne martèle pas la console.** Trois reprises dans la même
        phrase, c'est trois demandes d'arrêt ; tant qu'un arrêt est en route,
        la suivante ne relance rien — le bouton est déjà en train d'être
        cliqué, et trois salves sur la même page ne l'arrêteraient pas mieux.
        """
        self._coupe.set()
        console = self.console
        if console is None:
            return
        fil = getattr(self, "_fil_arret", None)
        if fil is not None and fil.is_alive():
            logger.debug("⏹ un arrêt est déjà en route — on n'en relance pas")
            return
        self._fil_arret = threading.Thread(
            target=self._arreter_la_console, args=(console,),
            name="copilot-arret", daemon=True)
        self._fil_arret.start()

    def _arreter_la_console(self, console) -> None:
        """Le clic, sur son propre fil. Ne lève jamais : un arrêt qui tombe ne
        doit pas emporter le fil avec lui, et le tour est DÉJÀ coupé par le
        drapeau."""
        try:
            verdict = console.interrompre()
        except Exception as e:                                # noqa: BLE001
            logger.warning("⏹ l'arrêt de la console a levé : %s", e)
            return
        # LE VERDICT SE DIT, MÊME QUAND IL EST BON. C'est le seul endroit d'où
        # l'on saura, après coup, si la vraie console rend « persiste » neuf
        # fois sur dix — auquel cas la capacité `envoi_anticipe` est à retirer
        # du manifeste, et pas à expliquer.
        logger.info("⏹ arrêt de la génération : %s", verdict)

    def rejouable_a_vide(self) -> bool:
        """Peut-on rejouer le tour qui vient de rendre vide ? — § 5, idée ①.

        **Le contrat pose la question au transport ; la bonne réponse dépend de
        ce qui S'EST PASSÉ.** Ce connecteur ne répondait pas du tout, donc le
        défaut valait : `False`, jamais rejoué. La raison écrite chez
        l'orchestrateur est juste — « le message est DÉJÀ dans la conversation :
        rejouer le retaperait, et l'utilisateur verrait sa question posée deux
        fois » — mais elle ne vaut que si le message est arrivé.

        Relevé en séance, trois tours de suite :

            🧠 tour VIDE [sortie=aucune apparition · avant=4 · vu=4 · …]

        Quatre réponses avant, quatre après : **rien n'est arrivé**, il n'y a
        donc rien à doubler. Refuser de rejouer là, c'était refuser la seule
        relance sans risque — et laisser l'utilisateur redire sa phrase à la
        main, ce qui produit exactement le doublon qu'on voulait éviter.

        On ne dit donc oui que sur une PREUVE, et il en faut trois ensemble :

          • le tour est sorti sur « aucune apparition » — pas sur un délai, pas
            sur une coupure, pas sur un bloc inchangé ;
          • le compteur de réponses a été LU et n'a pas bougé — `None` veut dire
            « la page ne se compte plus », et l'on ne rejoue pas à l'aveugle ;
          • la génération n'a jamais été observée en cours — sinon Copilot
            écrivait, et son texte peut encore paraître.

        Au moindre doute, `False` : une question posée deux fois se voit, et
        deux salves d'outils pour une seule demande se paient.
        """
        return bool(getattr(self, "_rien_nest_parti", False))

    def reconnecter(self) -> tuple[bool, str]:
        self.fermer()
        return self.demarrer()

    def rafraichir(self, cle: str):
        """Deux axes INDÉPENDANTS : l'un peut être introuvable sans faire
        perdre l'autre (§ 6.5). Et un relevé qui échoue s'ANNONCE."""
        if cle == "assistant":
            # LA PAGE SI ELLE EST OUVERTE, LA MÉMOIRE SINON : l'onglet se règle
            # aussi avant le ▶, sur ce qu'on a relevé la dernière fois.
            return self._choix_d_assistants()
        if self.console is None:
            return None
        libelle = {"modele": LIBELLE_MODELE, "vitesse": LIBELLE_VITESSE
                   }.get(cle)
        if libelle is None:
            return None
        try:
            options = self.console.axes(libelle) or []
        except Exception as e:                                # noqa: BLE001
            logger.info("🧠 relevé de « %s » impossible : %s", cle, e)
            return [], ""
        courant = str(self.hote.reglage(cle, "") or "")
        return options, (courant if courant in options else
                         (options[0] if options else ""))

    # ------------------------------------------------------------------
    def _joindre(self, piece: ct.Piece) -> tuple[bool, str]:
        """La matérialisation est le DERNIER geste, et elle est à NOUS (§ 7.4).

        Le corps transporte des octets ; si notre transport exige un fichier,
        c'est nous qui l'écrivons — dans le volatil, jamais dans workspace.

        **ELLE REND SON VERDICT, ET IL EST LU.** Les deux voies rendaient déjà
        `(ok, motif)` ; on les appelait sans regarder. Une pièce qui ne se
        rattachait pas partait donc en silence : le message s'envoyait sans
        elle, et le modèle répondait sur une capture qu'il n'avait jamais
        reçue. Constaté en séance — « même en faisant une capture à la main,
        Copilot me dit qu'il ne reçoit rien ».
        """
        if piece.genre == ct.IMAGE and piece.octets is not None:
            return self.coller_media(ct.IMAGE, piece.octets,
                                     piece.nom or "image.png")
        chemin = piece.chemin
        if chemin is None and piece.octets is not None:
            from core.volatil import deposer
            chemin = str(deposer(piece.octets, piece.nom or "piece",
                                 dossier=self.hote.volatil()))
        if not chemin:
            return False, "la pièce n'a ni octets ni chemin"
        return self.console.joindre([chemin])

    def _lire(self) -> Iterator[ct.Evenement]:
        """Suit la RÉPONSE NEUVE au fil de l'eau, et en tire des événements.

        **On attend qu'un bloc de plus apparaisse.** `reponse()` rend le
        dernier bloc de la page — et tant que Copilot n'a pas commencé à
        écrire, ce dernier bloc est la réponse PRÉCÉDENTE. En repartant de
        `vu = ""` à chaque tour, on la trouvait « plus longue que rien », on la
        poussait au débit, et l'assistant reprononçait intégralement ce qu'il
        venait de dire, avant de répondre à la question posée. À chaque tour,
        et de plus en plus long.

        Deux gardes, parce que la première peut ne pas s'appliquer : si l'on
        sait compter les blocs, on attend le suivant ; sinon on part du texte
        DÉJÀ présent, ce qui protège du même défaut d'une autre manière.
        """
        debit = fp.Debit(pt.MARQUES)
        avant = self._reponses_avant
        # `None` = on n'a pas su compter. On se rabat alors sur le SECOND
        # garde-fou : partir du texte déjà présent, pour ne prononcer que ce
        # qui s'y ajoute. Moins sûr — la page peut remplacer le bloc au lieu
        # d'en ajouter un — mais infiniment mieux que tout redire.
        # LE BLOC TEL QU'IL EST AVANT QU'ON PARLE, toujours relevé. C'est le
        # repère du repli, et il ne coûte qu'une lecture : sans lui, le jour où
        # le comptage lâche, on n'a plus RIEN à quoi comparer.
        # LE REPÈRE VIENT DE CE QU'ON A CONSOMMÉ, jamais d'une relecture ICI.
        # Relire la page après l'envoi rendait, depuis la lecture par échange,
        # le début de NOTRE réponse — et on la sautait. Le repère est posé par
        # `envoyer` AVANT le départ du message, quand « le dernier bloc »
        # désigne encore le tour d'avant.
        depart_texte = self._dernier_bloc
        neuve = avant is None
        vu = ""
        # SANS COMPTEUR, ON GUETTE UN CHANGEMENT — pas une croissance.
        #
        # C'est le piège que l'ancien repli n'évitait pas : il partait du texte
        # déjà présent et n'émettait que ce qui s'y AJOUTAIT. Or une réponse
        # neuve ouvre un bloc NEUF, donc court, et `reponse()` rend le dernier
        # bloc : le nouveau est plus COURT que l'ancien, la garde de longueur
        # reste fausse pour toujours, et le tour repart vide.
        #
        # Comparer par l'inégalité règle les deux cas d'un coup : un bloc neuf
        # diffère, un bloc prolongé aussi.
        attend_changement = neuve
        degrade = False
        inactif = 0
        fin = time.monotonic() + DELAI_REPONSE_S
        # DEUX PATIENCES, ET C'ÉTAIT LÀ LE DÉFAUT : une pour que la réponse
        # COMMENCE, une pour qu'elle FINISSE. La même — trois sondages, une
        # seconde deux — servait aux deux, et l'on cessait d'attendre un
        # Copilot qui n'avait simplement pas encore ouvert la bouche.
        limite_apparition = time.monotonic() + DELAI_APPARITION_S
        # DE QUOI EXPLIQUER UN TOUR VIDE. « (le cerveau n'a rien rendu) » sans
        # rien d'autre ne se diagnostique pas : on ne sait pas si la page n'a
        # pas répondu, si le comptage a échoué, ou si le texte n'a simplement
        # pas grandi. Trois hypothèses, aucun moyen de trancher — et l'on
        # corrige au hasard. Ces quatre valeurs suffisent à décider.
        vus = {"combien": None, "texte": 0, "encore": None, "tours": 0}
        # S'est-on déjà recalé sur un compte en baisse ? Une seule fois par
        # tour — voir la branche `combien < avant`.
        recale = False
        sortie = "délai total"
        emis = False
        # LE MODÈLE FIGÉ — voir `DELAI_FIGE_S`. Ce que la page montrait au
        # dernier sondage où quelque chose a bougé, et depuis quand.
        empreinte_vue, fige_depuis = "", time.monotonic()
        # Le texte vu au sondage précédent, tant que rien n'a encore été dit.
        # Il sert à confirmer la première phrase — voir plus bas.
        candidat = ""
        # Ce qui est VRAIMENT arrivé pendant ce tour. C'est là-dessus qu'on
        # cherche les appels d'outils, jamais sur tout le bloc lu.
        arrive = ""
        depart = time.monotonic()
        while time.monotonic() < fin:
            vus["tours"] += 1
            if self._coupe.is_set():
                sortie = "coupé"
                break
            try:
                if not neuve:
                    combien = self.console.compter_reponses()
                    vus["combien"] = combien
                    if combien is None:
                        # « JE NE SAIS PAS » N'EST PAS « NON », et c'est la
                        # faute que je venais d'introduire ici. `None` veut
                        # dire que le comptage a échoué — pas que Copilot se
                        # tait. En le traitant comme une absence de réponse, on
                        # attendait quatre-vingt-dix secondes une page qui
                        # avait déjà répondu, puis on repartait vide. Le tour
                        # suivant lisait cette réponse-là, et le décalage
                        # s'installait pour la session.
                        #
                        # `_attendre_la_fin` traitait DÉJÀ ce même `None`
                        # comme un repli — d'où un catalogue qui « réussissait »
                        # sans qu'aucune réponse ait été vue. Deux lectures
                        # opposées de la même valeur dans le même fichier.
                        #
                        # On se rabat donc sur ce qu'on sait faire sans
                        # compter : reconnaître que le dernier bloc a CHANGÉ.
                        if not degrade:
                            degrade = True
                            logger.warning(
                                "🧠 la page ne se compte plus — on suit le "
                                "dernier bloc au changement. Moins sûr, mais "
                                "infiniment mieux que d'attendre une réponse "
                                "déjà arrivée")
                        neuve, inactif, vu = True, 0, ""
                        attend_changement = True
                        self._attend_reponse = False
                        continue
                    if combien < avant and not recale:
                        # LE COMPTE A BAISSÉ : CE N'EST PAS UN SILENCE.
                        #
                        # Une conversation ne perd pas de réponses. Un compte
                        # inférieur à celui qu'on avait prouve que notre
                        # croyance ne décrit plus cette page — elle a été
                        # rechargée, re-rendue, ou le sélecteur ne reconnaît
                        # plus les mêmes blocs. Relevé en séance, juste après
                        # un tour portant trois captures d'écran :
                        #
                        #   tour 1 : avant=4 · vu=4
                        #   tour 2 : avant=4 · vu=3
                        #
                        # Attendre quatre-vingt-dix secondes dans cet état,
                        # c'est attendre une réponse qu'on ne saurait de toute
                        # façon pas reconnaître : le seuil qu'on surveille est
                        # faux. On se recale sur ce que la page dit MAINTENANT,
                        # et l'on repart avec un seuil vrai.
                        #
                        # UNE SEULE FOIS par tour : si le compte rebaisse après
                        # recalage, c'est la page qui bouge sous nous, et
                        # boucler ne ferait qu'y ajouter du bruit.
                        recale = True
                        logger.warning(
                            "🧠 le compte de réponses a BAISSÉ (%d → %d) — "
                            "notre croyance ne décrit plus cette page ; on se "
                            "recale au lieu d'attendre une réponse qu'on ne "
                            "saurait pas reconnaître", avant, combien)
                        self._se_recaler("compte en baisse")
                        avant = self._reponses_avant
                        limite_apparition = (time.monotonic()
                                             + DELAI_APPARITION_S)
                        time.sleep(PAS_S)
                        continue
                    if combien <= avant:
                        # Rien de neuf : Copilot n'a pas encore ouvert la
                        # bouche. On ne lit surtout pas le bloc d'avant — et
                        # l'on ne renonce pas non plus pour autant. Qu'il ne
                        # SOIT PAS en train d'écrire ne prouve rien tant qu'il
                        # n'a pas eu le temps de commencer.
                        #
                        # MAIS QU'IL LE SOIT PROUVE QU'IL FAUT ATTENDRE, et
                        # cette moitié-là manquait. On sortait sur « aucune
                        # apparition » sans jamais demander si la page était en
                        # train de générer : une réponse lente — trois captures
                        # d'écran à digérer — se faisait abandonner à la
                        # quatre-vingt-dixième seconde alors qu'elle arrivait.
                        #
                        # ET LE RAPPORT DE PANNE AVAIT UN TROU EXACTEMENT LÀ.
                        # `en_cours` n'était renseigné nulle part dans cette
                        # branche : les trois relevés de séance portent tous
                        # « en_cours=None », c'est-à-dire « jamais mesuré », au
                        # seul endroit où ce chiffre départage « Copilot n'a
                        # rien reçu » de « Copilot écrit et le compteur ne le
                        # voit pas encore ». Un diagnostic qui ne remplit pas
                        # son champ le plus utile n'est pas un diagnostic.
                        try:
                            genere = self.console.en_cours()
                        except Exception as e:                # noqa: BLE001
                            logger.debug("🧠 état de génération illisible : %s",
                                         e)
                            genere = None
                        vus["encore"] = genere
                        if genere:
                            # On REPOUSSE l'échéance d'apparition tant que la
                            # page travaille — sans toucher au délai total, qui
                            # reste la borne dure.
                            limite_apparition = max(
                                limite_apparition,
                                time.monotonic() + DELAI_APPARITION_S)
                            # ET UN MODÈLE FIGÉ SE VOIT ICI AUSSI. Vu en séance
                            # réelle : « en_cours=True · 361 sondages · délai
                            # total » — trois minutes à repousser l'échéance
                            # pour un bouton d'arrêt qui ne s'éteignait plus,
                            # sans que rien ne bouge. Le détecteur ne vivait
                            # que dans la branche de lecture, que ce tour n'a
                            # jamais atteinte.
                            empreinte = self._empreinte()
                            if empreinte and empreinte == empreinte_vue:
                                if (time.monotonic() - fige_depuis
                                        >= DELAI_FIGE_S):
                                    logger.warning(
                                        "🧠 Copilot est FIGÉ avant même de "
                                        "répondre : bouton d'arrêt allumé, "
                                        "rien n'a bougé depuis %.0f s — on "
                                        "interrompt", DELAI_FIGE_S)
                                    self.console.interrompre()
                                    self._attend_reponse = False
                                    sortie = "figé"
                                    break
                            else:
                                empreinte_vue = empreinte
                                fige_depuis = time.monotonic()
                        else:
                            fige_depuis = time.monotonic()
                        if time.monotonic() >= limite_apparition:
                            logger.warning(
                                "🧠 aucun échange n'a paru en %.0f s — le "
                                "message n'a pas été pris, le tour repart "
                                "vide et le corps peut le rejouer",
                                DELAI_APPARITION_S)
                            sortie = "aucune apparition"
                            # RIEN N'EST EN SOUFFRANCE : l'échange ne paraît
                            # qu'à l'envoi, et il n'a pas paru. Laisser ce
                            # drapeau levé ferait attendre au tour suivant,
                            # dans `_poser_la_page`, une réponse à un message
                            # que la page n'a jamais reçu.
                            self._attend_reponse = False
                            break
                        time.sleep(PAS_S)
                        continue
                    neuve, inactif = True, 0
                    # LA RÉPONSE A PARU : l'envoi n'est plus en souffrance, et
                    # le prochain `_poser_la_page` n'a plus rien à attendre.
                    self._attend_reponse = False
                texte = self.console.reponse() or ""
                encore = self.console.en_cours()
                vus["texte"], vus["encore"] = len(texte), encore
                # LE MODÈLE FIGÉ. Bouton d'arrêt allumé, et pourtant rien ne
                # bouge depuis `DELAI_FIGE_S` : on interrompt, on le dit, on
                # rend la main. Sans cela, l'utilisateur attend trois minutes
                # devant une console qui n'écrit plus — et le message suivant
                # tombe dans une génération fantôme, où Entrée ne soumet rien.
                if encore:
                    empreinte = self._empreinte()
                    if empreinte and empreinte == empreinte_vue:
                        if time.monotonic() - fige_depuis >= DELAI_FIGE_S:
                            logger.warning(
                                "🧠 Copilot est FIGÉ : le bouton d'arrêt est "
                                "allumé mais rien n'a bougé depuis %.0f s — on "
                                "interrompt la génération pour rendre la "
                                "console à l'utilisateur", DELAI_FIGE_S)
                            self.console.interrompre()
                            sortie = "figé"
                            break
                    else:
                        empreinte_vue, fige_depuis = empreinte, time.monotonic()
                else:
                    fige_depuis = time.monotonic()
            except Exception as e:                            # noqa: BLE001
                yield ct.Fin(f"la console a lâché : {e}")
                return
            if attend_changement:
                if not texte or texte == depart_texte:
                    # Le dernier bloc est encore CELUI D'AVANT. On ne le lit
                    # surtout pas : c'est ainsi que l'assistant reprononçait
                    # intégralement le tour précédent, de plus en plus long.
                    if time.monotonic() >= limite_apparition:
                        logger.warning(
                            "🧠 le dernier bloc n'a pas changé en %.0f s — le "
                            "tour repart vide", DELAI_APPARITION_S)
                        sortie = "bloc inchangé"
                        break
                    time.sleep(PAS_S)
                    continue
                # LE BLOC A CHANGÉ. Reste à savoir de QUELLE façon, et c'est
                # là que se jouait le pire symptôme : « on récupère à chaque
                # fois tous les échanges déjà dits, cumulés ».
                #
                # Deux formes, et une seule est un bloc neuf :
                #
                #   • il ne PROLONGE pas ce qu'on avait — c'est une bulle
                #     neuve, courte, et on la dit en entier ;
                #   • il COMMENCE par ce qu'on avait — ce n'est pas une
                #     réponse neuve, c'est un CONTENEUR qui a grandi, et tout
                #     ce qu'il porte devant a déjà été prononcé.
                #
                # Repartir de zéro dans le second cas faisait reprononcer
                # l'intégralité de la conversation, à chaque tour, de plus en
                # plus long. On repart donc de ce qu'on avait déjà lu.
                attend_changement, inactif = False, 0
                self._attend_reponse = False
            if not vu and texte:
                # LA PREMIÈRE PHRASE SE CONFIRME AVANT DE SE DIRE.
                #
                # Relevé sur la vraie page, sonde à l'appui : entre l'envoi et
                # la réponse, la console affiche une bulle d'ATTENTE qui répond
                # au même sélecteur —
                #
                #   t+1,2 s  len=34  « Copilot said: ⏎ Jeter un coup d'œil… »
                #   t+1,7 s  len=0   «  »              ← elle s'efface
                #   t+2,1 s  len=8   « bonjour. »      ← la vraie réponse
                #
                # Émettre au premier coup d'œil faisait donc prononcer
                # « Copilot said, jeter un coup d'œil » avant la réponse. Et
                # prononcer est irréversible : on ne rattrape pas une phrase
                # dite.
                #
                # On ne filtre PAS par mots-clés — ce serait dépendre d'une
                # langue et d'un libellé qui changeront. On exige que le texte
                # SURVIVE à un second sondage, en s'étant au moins prolongé.
                # Une bulle d'attente ne survit pas ; une vraie réponse
                # s'allonge. Le coût est de quatre dixièmes sur la première
                # phrase, et de rien du tout sur les suivantes.
                if not (candidat and texte.startswith(candidat)):
                    candidat = texte
                    inactif = 0
                    time.sleep(PAS_S)
                    continue
                # ET ON NE REDIT PAS CE QU'ON A DÉJÀ DIT.
                #
                # C'est LA garde de l'accumulation, et elle se pose ICI —
                # juste avant la première phrase — parce que c'est le seul
                # endroit par lequel tous les chemins passent. Je l'avais mise
                # dans la branche « le bloc a changé », que le chemin nominal
                # n'emprunte pas : elle ne servait donc jamais.
                #
                # Le bloc lu N'EST PAS une réponse isolée. Constaté à l'écran :
                # au deuxième tour, la synthèse a commencé par relire la
                # réponse du premier, puis au troisième les deux premières, et
                # ainsi de suite. L'utilisateur l'a dit à Copilot lui-même, qui
                # a répondu : « c'est probablement le composant qui récupère
                # mes réponses pour la lecture qui réinjecte l'historique. »
                #
                # Si le texte COMMENCE par ce qu'on a consommé au tour d'avant,
                # ce préfixe a déjà été prononcé — on repart de là.
                #
                # SEULEMENT SANS COMPTEUR, c'est-à-dire quand on lit la
                # dernière bulle de toute la page. Par l'échange, le texte lu
                # est CELUI DE NOTRE RÉPONSE et rien d'autre : une réponse qui
                # commencerait par les mêmes mots que la précédente —
                # « Bonjour. » puis « Bonjour. Comment vas-tu ? » — se verrait
                # amputer de son début pour une ressemblance qui n'est pas une
                # répétition.
                if ((avant is None or degrade) and depart_texte
                        and texte.startswith(depart_texte)):
                    vu = depart_texte
                    logger.info(
                        "🧠 le bloc lu contient ce qu'on avait déjà dit "
                        "(%d caractères) — on ne prononce que la suite",
                        len(depart_texte))
            # CE QU'IL RESTE À DIRE, SUR UN TEXTE QUI BOUGE.
            #
            # `texte[len(vu):]` supposait que la réponse ne fait que
            # s'allonger. Copilot la RÉVISE en l'écrivant : une reformulation
            # plus haut, et l'index ne désigne plus le même endroit. Ce que ça
            # donne à l'oreille — l'archive l'avait mesuré et corrigé —, c'est
            # « Bonjour tout le monde. » suivi de « t vas-tu ? ».
            # LES MARQUES LUI SONT PASSÉES, et c'est indispensable : sans
            # elles, son recul tombe dans une trame — « "jsonrpc": » porte deux
            # fins de phrase — et le morceau rendu commence après, sans sa
            # marque d'ouverture. On entendait alors « ""}}}TOOLCALL>>> ».
            vu, neuf = fp.reste_a_dire(vu, texte, pt.MARQUES)
            if neuf:
                # CE QUI EST ARRIVÉ CE TOUR-CI, et rien d'autre. Les appels
                # d'outils s'extraient de LÀ, jamais de `vu` : quand le bloc lu
                # est un conteneur qui s'allonge, `vu` porte aussi ce qui
                # précède — et une trame d'un tour passé y serait retrouvée,
                # donc RÉEXÉCUTÉE. Un outil qu'on relance sans que personne
                # l'ait demandé est la faute la plus coûteuse de ce fichier.
                arrive += neuf
                for phrase in debit.pousser(neuf):
                    emis = True
                    yield ct.Parole(phrase)
                vu = texte
                inactif = 0
                time.sleep(PAS_S)
                continue
            if encore:
                inactif = 0
                time.sleep(PAS_S)
                continue
            # La console n'écrit pas et rien n'a bougé. On laisse UNE GRÂCE —
            # elle n'a pas toujours commencé quand on regarde la première fois
            # — puis on conclut. Attendre les trois minutes du délai parce que
            # la réponse est VIDE serait prendre un silence pour une panne :
            # une console qui ne génère plus ne dira rien de plus, et
            # l'orchestrateur a mieux à faire que de tenir un fil pendu.
            inactif += 1
            if inactif >= GRACE:
                sortie = "inactivité"
                break
            time.sleep(PAS_S)

        # ET L'ON RETIENT CE QU'ON A CONSOMMÉ, pour que le tour suivant sache
        # où il en est sans avoir à interroger la page.
        if vu:
            self._dernier_bloc = vu

        reste = debit.reste()
        if reste:
            emis = True
            yield ct.Parole(reste)

        if not emis and not vu:
            # UN TOUR VIDE SE DIAGNOSTIQUE, ou il se répète. Les quatre valeurs
            # qui suivent séparent les trois pannes possibles, qu'on ne pouvait
            # pas distinguer autrement :
            #
            #   • `combien=None` — la page ne se compte pas : on est passé en
            #     mode « on lit ce qui s'ajoute », et un bloc NEUF plus court
            #     que le précédent ne s'ajoute jamais ;
            #   • `combien` ≤ `avant` avec « aucune apparition » — Copilot n'a
            #     rien écrit du tout ;
            #   • `texte=0` — le bloc existe et il est vide, donc le sélecteur
            #     ne désigne pas ce qu'on croit.
            logger.warning(
                "🧠 tour VIDE en %.1f s [sortie=%s · avant=%r · vu=%r · "
                "len(texte)=%d · en_cours=%r · %d sondages · neuve=%r] — "
                "aucun de ces chiffres n'est normal, et c'est par eux que la "
                "panne se nomme",
                time.monotonic() - depart, sortie, avant, vus["combien"],
                vus["texte"], vus["encore"], vus["tours"], neuve)
            # ET L'ON REPART DU RÉEL. Un tour vide laisse la croyance dans
            # l'état où la panne l'a mise ; la garder ferait lire au tour
            # suivant une réponse qui n'est pas la sienne, puis à celui d'après
            # aussi. Un incident isolé se répare ; un incident qui décale tout
            # ce qui suit oblige à recommencer la session.
            self._se_recaler("tour vide")
            # LA PREUVE QUE RIEN N'EST PARTI — voir `rejouable_a_vide`. Elle se
            # prend ICI, où l'on tient encore les chiffres du tour ; ailleurs il
            # faudrait les retenir, et un état qu'on recopie est un état qui
            # ment un jour.
            self._rien_nest_parti = bool(
                sortie == "aucune apparition"
                and vus["combien"] is not None and vus["combien"] <= avant
                and not vus["encore"])
            # DEUX TOURS VIDES D'AFFILÉE : CE N'EST PLUS UN INCIDENT.
            #
            # Un tour vide isolé arrive — une réponse lente, un sondage
            # malchanceux. Le second dit autre chose : la page ne rend plus rien
            # de ce qu'on lui envoie, et le compteur reste cloué (`avant=4 ·
            # vu=4`, trois fois de suite dans le relevé de séance). Rien ne se
            # débloquera tout seul, et l'utilisateur ne peut que redire sa
            # phrase — qui repartira dans le même mur.
            #
            # **On ne recale pas d'office**, et c'est délibéré :
            # `nouvelle_discussion()` JETTE tout ce que Copilot a compris de
            # l'échange. Choisir cela à la place de quelqu'un, sur une
            # présomption, coûterait plus que la panne. On NOMME donc le geste,
            # une seule fois, au moment où il devient le bon — § 1.1③ : « c'est
            # la seule manœuvre correcte ; il ne lui manque qu'un déclencheur ».
            self._vides_daffilee = getattr(self, "_vides_daffilee", 0) + 1
            if self._vides_daffilee >= 2:
                logger.warning(
                    "🧠 deux tours vides d'affilée — la console ne rend plus "
                    "rien de ce qu'on lui envoie. 🔄 Nouvelle discussion "
                    "recharge la page ET redéclare le catalogue ; c'est la "
                    "seule manœuvre qui recale vraiment (un rafraîchissement "
                    "perdrait l'historique sans recaler l'amorce)")
            # ET IL SE NOMME AU CORPS, PAS SEULEMENT AU JOURNAL. Le diagnostic
            # ci-dessus est écrit pour un humain qui relit ; le corps, lui, a
            # besoin d'un fait sur lequel décider. Sans code, un tour vide
            # rendait la main comme un tour ordinaire — et l'application
            # paraissait avoir répondu.
            vide = True
        else:
            vide = False
            # ET UN TOUR QUI ABOUTIT N'EST PLUS REJOUABLE : la preuve du tour
            # d'avant ne vaut que pour lui. La laisser posée ferait rejouer un
            # tour qui, lui, était bien arrivé.
            self._rien_nest_parti = False
            # UN TOUR QUI ABOUTIT EFFACE LE COMPTE. Sans cela, deux tours vides
            # séparés par dix échanges réussis déclencheraient l'avertissement,
            # qui ne voudrait plus rien dire — et un avertissement qu'on lit
            # pour rien est un avertissement qu'on ne lit plus.
            self._vides_daffilee = 0

        # ---- `arrive`, ET RIEN D'AUTRE. Le repli valait réexécution. --------
        #
        # C'était `pt.appels(arrive or vu, …)`, en contradiction directe avec ce
        # que ce fichier écrit vingt lignes plus haut : « les appels d'outils
        # s'extraient de LÀ, jamais de `vu` … une trame d'un tour passé y serait
        # retrouvée, donc RÉEXÉCUTÉE. Un outil qu'on relance sans que personne
        # l'ait demandé est la faute la plus coûteuse de ce fichier. »
        #
        # **ET LE REPLI NE POUVAIT SERVIR QUE DANS LE MAUVAIS CAS.** `arrive`
        # n'est vide que si `reste_a_dire` n'a jamais rien rendu de neuf,
        # c'est-à-dire si le bloc n'a pas bougé de tout le tour. `vu` ne porte
        # alors QUE du texte antérieur : il n'y a rien à y récupérer qui
        # appartienne à ce tour-ci, et tout ce qu'on y trouve appartient à un
        # autre. Le repli ne pouvait donc rien sauver, et pouvait rejouer un
        # envoi de courriel ou une frappe.
        #
        # Un tour sans rien de neuf est un tour VIDE, et il se nomme comme tel
        # quelques lignes plus bas — le corps sait le rejouer. C'est la bonne
        # réponse ; en fabriquer des appels n'en était pas une.
        appels, fautives = pt.appels(arrive, lambda: next(self._ids))
        # LE VERROU DU § 7.3 SE TIENT ICI AUSSI, PAS SEULEMENT À L'OUVERTURE.
        #
        # Le corps ne relit `garanties()` qu'en ouvrant le canal. Or la
        # garantie peut TOMBER en pleine séance : une session expirée puis
        # retraversée rend une page neuve dont la bascule est éteinte, et si
        # elle ne se rallume pas, la conversation est traçable — mais le canal
        # du corps, lui, est toujours ouvert. Une trame trouvée dans une
        # réponse s'exécuterait. On ne la rend donc pas : le connecteur est le
        # seul à savoir, à cet instant, ce que vaut sa promesse.
        if appels and not self._sans_trace and bool(
                self.hote.reglage("sans_trace_exige", True)):
            logger.warning(
                "🔒 %d appel(s) d'outil IGNORÉ(S) : la conversation n'est plus "
                "sans trace (%s) — le canal doit rester fermé (§ 7.3)",
                len(appels), self._motif_trace)
            appels, fautives = [], []
        # UNE ZONE QUI A DONNÉ UN APPEL VALIDE NE SE CORRIGE PAS.
        #
        # Depuis que l'extraction découpe une zone en plusieurs valeurs, un
        # déchet collé devant un appel juste rend LES DEUX : l'appel et une
        # trame fautive. Envoyer la correction quand même faisait dire à
        # Copilot que son appel était illisible alors qu'il venait d'être
        # exécuté — et il le rejouait. C'est une régression que le découpage a
        # introduite, et elle se referme ici : quand quelque chose de valide
        # est sorti du tour, on se tait et on exécute.
        if appels and fautives:
            logger.info("🧠 %d trame(s) illisible(s) ignorée(s) : le tour "
                        "porte déjà %d appel(s) valide(s) — corriger ferait "
                        "rejouer ce qui vient d'être exécuté",
                        len(fautives), len(appels))
            fautives = []
        if fautives and not appels:
            # UNE SEULE correction par tour, et l'on RELIT sa réponse.
            #
            # C'est le défaut qui bloquait tout : la correction partait,
            # Copilot réécrivait son appel correctement — et personne ne lisait
            # jamais cette réponse. Le repère avançait par-dessus, le tour se
            # fermait sans appel, et l'utilisateur voyait un assistant qui ne
            # fait jamais rien de ce qu'on lui demande.
            #
            # Une seule, parce que deux modèles qui se corrigent mutuellement
            # tournent jusqu'au délai : chaque cycle coûte jusqu'à cent
            # quarante secondes pendant lesquelles le tour ne rend rien.
            for a in self._corriger_et_relire(fautives[0]):
                appels.append(a)
        for a in appels:
            yield a
        if self._coupe.is_set():
            yield ct.Fin("interrompu", code=ct.CODE_COUPE)
        elif vide and not appels:
            # LE MOTIF DIT QUOI FAIRE, parce qu'il est lu par quelqu'un. « Copilot
            # n'a rien écrit » laisse l'utilisateur devant une console muette
            # sans un geste à faire ; « figé, interrompu, redemande » et
            # « deux fois de suite, 🔄 » sont deux situations différentes et
            # deux gestes différents.
            if sortie == "figé":
                motif = (f"Copilot s'est figé : rien n'a bougé pendant "
                         f"{DELAI_FIGE_S:.0f} s — génération interrompue, la "
                         "console est prête, redemande")
            elif getattr(self, "_vides_daffilee", 0) >= 2:
                motif = ("Copilot n'a rien écrit, deux fois de suite — la "
                         "console ne rend plus rien : 🔄 Nouvelle discussion "
                         "la relance")
            else:
                motif = "Copilot n'a rien écrit"
            yield ct.Fin(motif, code=ct.CODE_VIDE)
        elif sortie == "figé":
            # Quelque chose a été dit, puis plus rien : la réponse est
            # TRONQUÉE, et le corps doit le savoir — ce n'est ni une fin
            # ordinaire, ni un vide.
            yield ct.Fin(f"Copilot s'est figé après avoir commencé — rien n'a "
                         f"bougé pendant {DELAI_FIGE_S:.0f} s, génération "
                         "interrompue, la réponse est tronquée",
                         code=ct.CODE_TRONQUE)
        else:
            yield ct.Fin("")

    def _empreinte(self) -> str:
        """Ce que la console dit avoir de MOUVANT — "" quand elle ne sait pas.

        Une console qui n'offre pas ce relevé (le double du banc, une version
        d'avant) rend "", et "" ne se compare jamais : le détecteur de modèle
        figé se tait alors, plutôt que d'interrompre sur un silence qui n'en
        est pas un.
        """
        try:
            return str(self.console.empreinte() or "")
        except Exception:                                     # noqa: BLE001
            return ""

    def _corriger_et_relire(self, fautive) -> list:
        """Dit à Copilot que sa trame est illisible, et LIT sa réécriture.

        Ce qu'on n'a pas su lire se dit, sinon Copilot croit son appel exécuté
        (invariant 4). Mais le dire ne suffisait pas : sa réponse — celle qui
        porte l'appel réécrit — n'était jamais relue, et le tour se fermait
        sans rien. On corrigeait donc pour rien, deux fois par tour, à cent
        quarante secondes la correction.
        """
        logger.info("🧠 trame illisible : %s", fautive.erreur)
        try:
            avant = self.console.compter_reponses()
            avant_texte = self._texte_bloc()
            parti, motif = self.console.envoyer(pt.erreur_texte(fautive))
            if not parti:
                logger.warning("🧠 la correction n'est pas partie : %s", motif)
                # `[]`, PAS `None` — l'appelant ITÈRE ce retour.
                #
                # Les trois autres sorties de cette fonction rendent une liste ;
                # celle-ci rendait `None`, et `for a in self._corriger_et_relire(…)`
                # levait alors `TypeError: 'NoneType' object is not iterable`.
                # L'exception naissait HORS de tout `try` : le flux se terminait
                # sans `Fin`, donc sans motif et sans code, et l'orchestrateur
                # ne pouvait rien décider — pas même rejouer.
                #
                # Le cas n'a rien de théorique : il se produit exactement quand
                # la console refuse d'envoyer, c'est-à-dire dans la panne qu'on
                # vient de passer des jours à corriger. Quatre sorties dont une
                # seule diffère, c'est la divergence habituelle : elle ne se
                # voit pas tant qu'on ne prend pas cette branche-là.
                return []
            if not self._attendre_la_fin(avant, delai=DELAI_AMORCE_S,
                                         avant_texte=avant_texte):
                logger.warning("🧠 la correction est partie sans réponse")
                self._reponses_avant = self.console.compter_reponses()
                return []
            reecrit = self.console.reponse() or ""
            # LE REPÈRE AVANCE APRÈS LA LECTURE, jamais avant : l'inverse
            # sautait par-dessus la réponse qu'on venait de demander.
            self._reponses_avant = self.console.compter_reponses()
        except Exception as e:                                # noqa: BLE001
            logger.warning("🧠 correction de trame impossible : %s", e)
            return []
        bons, encore = pt.appels(reecrit, lambda: next(self._ids))
        if bons:
            logger.info("🧠 appel réécrit et repris : %s",
                        ", ".join(a.nom for a in bons))
        elif encore:
            # ON NE CORRIGE PAS LA CORRECTION. Deux essais suffisent à savoir
            # que le modèle n'y arrivera pas, et la boucle coûte plus cher que
            # l'appel perdu.
            logger.warning("🧠 la trame réécrite est encore illisible (%s) — "
                           "on en reste là pour ce tour", encore[0].erreur)
        return bons

    def _poser_la_page(self, delai: float = 20.0) -> int:
        """Laisse retomber ce qui est encore en route, et rend le compte JUSTE.

        Appelée avant chaque message de l'utilisateur. Elle ne coûte rien dans
        le cas normal — la page est déjà posée, la boucle sort au premier
        sondage — et elle rattrape tous les cas où un envoi précédent n'a pas
        obtenu sa réponse : un amorçage expiré, une correction de trame, une
        génération encore en cours.

        Sans elle, le recomptage d'avant l'envoi comptait une page où la
        réponse précédente n'avait pas encore paru : trop bas d'un, et le tour
        suivant lisait cette réponse-là. Recompter ne suffit que si l'on a
        d'abord laissé paraître ce qui devait paraître.
        """
        # UNE PAGE OÙ COPILOT N'A PAS ENCORE COMMENCÉ EST PARFAITEMENT STABLE,
        # et c'est par là que le décalage revenait malgré ce recalage. Quand le
        # tour précédent est reparti sans avoir vu sa réponse, la stabilité ne
        # prouve rien : il faut attendre que le compte AUGMENTE, sinon on
        # compte trop bas d'un et le message qu'on s'apprête à envoyer se fera
        # attribuer la réponse d'avant.
        if self._attend_reponse:
            attendu = self._reponses_avant
            delai = max(delai, DELAI_APPARITION_S)
            logger.info("🧠 le tour précédent est reparti sans sa réponse — on "
                        "l'attend avant d'envoyer, sinon elle serait lue comme "
                        "celle du message qui part")
        else:
            attendu = None
        fin = time.monotonic() + delai
        stable = 0
        dernier = None
        while time.monotonic() < fin:
            try:
                combien = self.console.compter_reponses()
                en_retard = (attendu is not None and isinstance(combien, int)
                             and combien <= attendu)
                if self.console.en_cours() or en_retard:
                    stable = 0
                elif combien == dernier:
                    stable += 1
                    if stable >= GRACE:
                        self._attend_reponse = False
                        return combien if combien is not None else 0
                else:
                    stable = 1
                dernier = combien
            except Exception:                                 # noqa: BLE001
                self._attend_reponse = False
                return 0
            time.sleep(PAS_S)
        logger.info("🧠 la page ne s'est pas posée en %.0f s — on compte ce "
                    "qu'on voit", delai)
        # ON NE RESTE PAS EN ATTENTE INDÉFINIMENT. Garder le drapeau ferait
        # rallonger chaque tour suivant d'une attente qui n'aboutira jamais :
        # la réponse ne viendra plus, et l'on doit repartir du réel.
        self._attend_reponse = False
        return dernier if isinstance(dernier, int) else 0

    def _se_recaler(self, motif: str) -> None:
        """Reconstruit ce qu'on CROIT de la page, à partir de la page.

        **LA RÉSILIENCE TIENT ENTIÈREMENT ICI**, et il faut voir pourquoi.

        Quatre variables décrivent notre croyance : combien de réponses la page
        portait avant notre message, quel texte portait le dernier bloc, si
        l'on attend encore une réponse, si le catalogue a déjà été amorcé. Rien
        de tout cela n'est un fait — ce sont des souvenirs, et un tour qui
        échoue les laisse faux.

        Or un souvenir faux ne se corrige pas tout seul : le compte trop bas
        d'un fait lire, au tour suivant, la réponse PRÉCÉDENTE — et celle
        d'après aussi, indéfiniment. Un seul incident et toute la session est
        décalée. C'est ce que veut dire « au moindre loupé il faut tout
        recommencer », et ce n'est pas une fatalité : la page, elle, dit la
        vérité. Il suffit de la relire.

        On ne touche PAS à `_amorce` : le catalogue déclaré à Copilot est dans
        sa conversation, pas dans notre croyance. Le redéclarer sans raison
        coûterait un tour complet et brouillerait le compte qu'on vient de
        rétablir. Seule une discussion NEUVE le remet à zéro.
        """
        # UNE RÉFÉRENCE LOCALE, ET C'EST TOUTE LA CORRECTION.
        #
        # La garde `if self.console is None` était là, et elle n'a pas suffi :
        # l'arrêt de session repose `self.console = None` depuis le fil de
        # l'interface pendant qu'un tour vole encore ici. Entre le test et
        # l'appel, l'attribut change — et l'utilisateur reçoit une trace Python
        # au lieu d'une cause. Relevé en séance, deux fois de suite :
        #
        #   🧠 copilot refermé avec la session
        #   🧠 recalage impossible (tour vide) : 'NoneType' object has no
        #      attribute 'compter_reponses'
        #
        # Lue d'ici, la console ne peut plus disparaître : au pire on parle à
        # une console fermée, ce qui lève une erreur qui SE NOMME et que le
        # `except` d'en bas rapporte comme telle.
        console = self.console
        if console is None:
            return
        try:
            self._poser_la_page()
            combien = console.compter_reponses()
            # `None` VEUT DIRE « JE N'AI PAS SU COMPTER », PAS « ZÉRO ».
            #
            # Les confondre — un `or 0` suffit — remplace une croyance
            # peut-être fausse par une croyance fausse à COUP SÛR, et la
            # remet à zéro sur une page qui porte dix blocs. Le tour suivant
            # relirait alors toute la conversation comme si elle venait
            # d'arriver. On ne recale que ce qu'on a su lire.
            if isinstance(combien, int):
                self._reponses_avant = combien
            texte = self._texte_bloc()
            if texte:
                self._dernier_bloc = texte
            self._attend_reponse = False
            logger.info("🧠 recalé sur la page (%s) — %s bloc(s) vus%s",
                        motif, self._reponses_avant,
                        "" if isinstance(combien, int)
                        else " (le compte n'a pas pu être relu, on garde "
                             "celui qu'on avait)")
        except Exception as e:                                # noqa: BLE001
            # ON NE FAIT PAS PIRE. Un recalage qui échoue laisse la croyance
            # telle quelle : elle est peut-être fausse, mais l'écraser avec des
            # chiffres qu'on n'a pas su lire la rendrait fausse à coup sûr.
            #
            # ET LA CAUSE LA PLUS FRÉQUENTE SE NOMME. « la console a été fermée
            # pendant le tour » se lit ; une trace Python fait chercher un
            # défaut là où il n'y a qu'une session qu'on vient d'arrêter.
            logger.warning("🧠 recalage impossible (%s) : %s", motif,
                           _cause(e, self.console))

    def nouvelle_discussion(self) -> tuple[bool, str]:
        """Repart d'une conversation VIDE — § 7.1. Sans rouvrir le navigateur.

        Ce n'est pas `reconnecter()`, qui referme Edge et fait repayer
        l'authentification et la double vérification. Ici la session reste
        ouverte : seule la conversation est neuve.

        **ET LE CATALOGUE REPART AVEC ELLE.** Les outils ont été déclarés DANS
        la conversation qu'on vient de quitter ; dans la neuve, Copilot ne les
        connaît pas. Ne pas les redéclarer donnerait un agent qui croit
        disposer d'outils dont son interlocuteur n'a jamais entendu parler —
        et chaque appel reviendrait en texte mort.
        """
        if self.console is None:
            return False, "la console n'est pas ouverte"
        self._coupe.clear()
        # L'ASSISTANT RÉGLÉ S'APPLIQUE À LA DISCUSSION NEUVE — y compris s'il
        # vient de changer dans l'onglet : c'est ainsi qu'on bascule sans
        # rouvrir le navigateur. « aucun » ramène à l'accueil, comme avant.
        try:
            ok, motif = self._prendre_l_assistant(neuve=True)
        except Exception as e:                                # noqa: BLE001
            return False, f"la discussion neuve a échoué : {e}"
        if not ok:
            return False, motif
        self._amorce = False
        self._reponses_avant = 0
        self._dernier_bloc = ""
        self._attend_reponse = False
        self._livres = set()
        # LE VERROU SE REPOSE SUR LA PAGE NEUVE — et c'est ce qui manquait.
        #
        # Mesuré le 21 septembre 2026 : revenir à l'accueil REMET la bascule
        # « Conversation temporaire » à éteint (`aria-pressed` relu à `false`
        # 1,5 s après le retour). Sans ce geste, la discussion neuve partait
        # dans l'historique M365 pendant que `garanties()` continuait de
        # rendre la mesure prise à l'ouverture. Un message d'essai s'est
        # retrouvé dans l'historique de l'utilisateur, titre « Réponds
        # simplement : ok. », relevé dans la barre latérale de la console.
        #
        # Et si la bascule ne se rallume pas, on NE REDÉCLARE PAS : le
        # catalogue dans une conversation traçable, c'est exactement ce que le
        # § 7.3 interdit. On le dit, et le corps désarme le canal sur ce
        # refus.
        self._verrouiller_la_trace()
        if (bool(self.hote.reglage("sans_trace_exige", True))
                and not self._sans_trace):
            if self._assistant_href:
                # CHEZ UN ASSISTANT, CE N'EST PAS UN ÉCHEC : la conversation
                # est neuve et utilisable, c'est le canal d'outils qui reste
                # fermé — comme à l'ouverture. On le DIT, le catalogue n'est
                # pas redéclaré, et la garde de `_lire` ignore les appels.
                return True, (f"discussion neuve avec l'assistant — catalogue "
                              f"NON redéclaré : {self._motif_trace}")
            return False, ("discussion neuve, mais la conversation temporaire "
                           f"n'a pas pu être rétablie — {self._motif_trace}. "
                           "Le catalogue n'est PAS redéclaré et le canal "
                           "d'outils doit rester fermé (§ 7.3)")
        if not self._outils:
            return True, "discussion neuve"
        ok, dit = self.declarer_outils(self._outils)
        if not ok:
            return False, f"discussion neuve, mais {dit}"
        return True, f"discussion neuve — {dit}"

    def _reprendre_si_deconnecte(self) -> str:
        """La session M365 est retombée sur la connexion EN PLEINE SÉANCE.

        Le connecteur savait franchir la connexion à l'ouverture, et seulement
        là. Une session qui expire au milieu d'un après-midi — c'est le cas
        ordinaire d'un profil sans « Rester connecté » — rendait ensuite un
        tour vide par message, avec pour tout diagnostic « aucune zone de
        saisie trouvée », jusqu'à ce que l'utilisateur arrête et relance tout.
        Un modèle qui ne répond plus et une session qui a expiré ne se
        réparent pas pareil ; ici on sait lequel des deux c'est.

        On retraverse donc, avec les mêmes gestes qu'à l'ouverture — et ce
        qu'on ne sait pas franchir se rend à l'humain, en fenêtre, comme là-bas.
        La page qui en sort est NEUVE : tout ce qu'on croyait d'elle est faux,
        et le catalogue n'y est pas. On repose le verrou, on recompte de zéro,
        et l'on redéclare — si le verrou tient, et seulement alors.

        Rend ce qu'il faut dire, "" quand il n'y avait rien à faire.
        """
        try:
            perdue = bool(self.console.sur_page_de_connexion())
        except Exception:                                     # noqa: BLE001
            return ""
        if not perdue:
            return ""
        self.hote.journal().warning(
            "🔐 la console est retombée sur la page de connexion en pleine "
            "séance — on la retraverse plutôt que de rendre un tour vide")
        dits = [d for d in (self._franchir_la_connexion(),
                            self._resoudre_compte()) if d]
        # Même ordre qu'à l'ouverture : un compte cliqué, et l'on laisse la
        # page arriver avant de poser le verrou dessus.
        if dits and "choisi" in dits[-1]:
            apres = self._franchir_la_connexion(apres_compte=True)
            if apres:
                dits.append(apres)
        # LA PAGE REVENUE EST L'ACCUEIL : l'assistant réglé se reprend, comme
        # à l'ouverture, avant le verrou.
        _, assistant = self._prendre_l_assistant()
        if assistant:
            dits.append(assistant)
        self._verrouiller_la_trace()
        self._amorce = False
        self._reponses_avant = 0
        self._dernier_bloc = ""
        self._attend_reponse = False
        self._livres = set()
        if self._outils:
            if self._sans_trace or not bool(
                    self.hote.reglage("sans_trace_exige", True)):
                ok, dit = self.declarer_outils(self._outils)
                dits.append(dit if ok else f"catalogue : {dit}")
            else:
                dits.append("catalogue NON redéclaré — conversation "
                            "temporaire impossible, les appels d'outils "
                            "seront ignorés (§ 7.3)")
        dit = " ; ".join(dits)
        self.hote.journal().info("🔐 séance reprise — %s", dit or "rien à dire")
        return dit

    # Ce qu'on laisse à un fichier ANNONCÉ pour paraître dans la page. Mesuré
    # en séance : Copilot écrit « je viens de créer le fichier … » et le lien
    # de téléchargement ne paraît qu'après la fin du texte — relevé à
    # l'instant où le texte finit, il manquait. Huit secondes, par pas d'une :
    # un fichier qui met plus longtemps sera ramassé au tour suivant, puisque
    # le relevé porte sur tous les échanges présents.
    LIVRABLE_PATIENCE_S = 8.0
    LIVRABLE_PAS_S = 1.0

    def _relever_livrables(self) -> list:
        try:
            return [l for l in (self.console.livrables() or ())
                    if isinstance(l, dict)]
        except Exception:                                     # noqa: BLE001
            return []

    @staticmethod
    def _cle_livrable(l: dict) -> str:
        """Ce qui identifie un livrable d'un tour à l'autre : l'adresse quand
        il y en a une (un `blob:` est unique par fichier), sinon l'échange et
        le nom de la carte."""
        href = str(l.get("href") or "").strip()
        if href:
            return href
        return (f"carte:{l.get('index')}:"
                f"{str(l.get('nom') or l.get('texte') or '').strip()}")

    def livrables(self, reponse) -> list:
        """Les fichiers que la conversation montre et qu'on n'a pas encore
        rendus — et ceux que la réponse ANNONCE sans les montrer.

        Un document généré par Copilot ne se télécharge pas : la console le
        pose dans le OneDrive de l'utilisateur et n'en montre qu'une CARTE —
        nom, « Enregistré dans l'espace OneDrive de … », deux boutons sans
        adresse (mesuré le 21 septembre 2026). Un lien SharePoint, lui, porte
        son URL. Un `blob:` se lit dans la page et rend ses octets. Dans tous
        les cas, ce qu'on rend est ce que la page en dit, pour que le corps
        l'écrive dans le fil : la voix ne relit pas une adresse, et une carte
        que personne n'a lue est un fichier perdu.

        Constaté en séance le 23 septembre 2026 : « je viens de créer
        /mnt/data/testorchestrateur.md » — et rien dans la page, parce que la
        publication en pièce jointe avait échoué côté Copilot. Le fil ne
        disait rien. On le DIT désormais, avec le recours.
        """
        if self.console is None:
            return []
        texte_reponse = str(getattr(reponse, "texte", "") or "")
        releves = [l for l in self._relever_livrables()
                   if self._cle_livrable(l) not in self._livres]
        if not releves and _annonce_un_fichier(texte_reponse):
            fin = time.monotonic() + max(0.0, float(self.LIVRABLE_PATIENCE_S))
            while time.monotonic() < fin and not self._coupe.is_set():
                time.sleep(max(0.05, float(self.LIVRABLE_PAS_S)))
                releves = [l for l in self._relever_livrables()
                           if self._cle_livrable(l) not in self._livres]
                if releves:
                    break
        pieces = []
        for l in releves:
            self._livres.add(self._cle_livrable(l))
            href = str(l.get("href") or "").strip()
            texte = str(l.get("texte") or "").strip()
            nom = str(l.get("nom") or "").strip()
            octets = l.get("octets")
            if isinstance(octets, (bytes, bytearray)) and octets:
                # UN BLOB LU DANS LA PAGE EST UN FICHIER, avec ses octets :
                # c'est le seul des trois cas où l'on tient le contenu, et
                # c'est lui que le corps peut DÉPOSER (§ 10). Le nom vient de
                # l'attribut `download`, extension comprise — le libellé, lui,
                # est une phrase.
                pieces.append(ct.Piece(genre=ct.FICHIER,
                                       nom=nom or texte or "livrable",
                                       octets=bytes(octets), origine="livrable",
                                       preambule="[livrable]"))
                continue
            if href.lower().startswith("blob:"):
                # UN BLOB QU'ON N'A PAS SU LIRE ne se donne pas en lien : suivi
                # depuis le fil, il rend 404 — c'est le constat de Copilot
                # lui-même. On dit ce qui s'est passé, et le recours.
                erreur = str(l.get("erreur") or "lecture impossible")
                pieces.append(ct.Piece(
                    genre=ct.TEXTE, nom=nom or texte[:80] or "livrable",
                    texte=(f"« {nom or texte} » n'a pas pu être lu dans la "
                           f"page ({erreur}) — redemande son contenu "
                           "directement dans la réponse"),
                    origine="livrable", preambule="[livrable]"))
                continue
            if href.lower().startswith("sandbox:"):
                # LE BAC À SABLE DU MODÈLE : ni Graph, ni la page, ni un clic
                # n'y atteignent. Le seul recours est conversationnel.
                pieces.append(ct.Piece(
                    genre=ct.TEXTE, nom=nom or texte[:80] or "livrable",
                    texte=(f"« {nom or texte} » est resté dans le bac à sable "
                           "de Copilot : le lien affiché n'est pas une "
                           "adresse. Redemande le fichier en pièce jointe, ou "
                           "son contenu dans la réponse"),
                    origine="livrable", preambule="[livrable]"))
                continue
            if not (href or texte):
                continue
            pieces.append(ct.Piece(genre=ct.TEXTE, nom=nom or texte[:80],
                                   texte=href or texte, origine="livrable",
                                   preambule="[livrable]"))
        # CE QUE LE TEXTE ANNONCE ET QUE LA PAGE NE MONTRE PAS. Un chemin de
        # bac à sable écrit en clair n'est pas un lien : le fichier existe
        # chez Copilot et nulle part ailleurs. On le dit une fois, avec le
        # recours — c'est ce qui manquait au fil le 23 septembre.
        montres = {str(l.get("nom") or "").strip() for l in releves}
        for nom in _fichiers_du_bac_a_sable(texte_reponse):
            cle = f"sandbox:{nom}"
            if cle in self._livres or nom in montres:
                continue
            self._livres.add(cle)
            pieces.append(ct.Piece(
                genre=ct.TEXTE, nom=nom,
                texte=(f"« {nom} » est resté dans le bac à sable de Copilot : "
                       f"aucun lien de téléchargement n'a paru dans la page. "
                       f"Redemande-le « en pièce jointe téléchargeable »"),
                origine="livrable", preambule="[livrable]"))
        return pieces

    def _texte_bloc(self) -> str:
        """Le texte du dernier bloc de réponse. "" si l'on n'a pas pu lire.

        C'EST LE REPÈRE QUI NE MENT PAS. Le comptage des blocs, lui, dépend
        d'un sélecteur qui peut ne rien trouver — et il rend alors `None`, ce
        qui débranche silencieusement tout ce qui repose dessus. Le TEXTE,
        lui, ou bien il a changé, ou bien il n'a pas changé.
        """
        try:
            return self.console.reponse() or ""
        except Exception:                                     # noqa: BLE001
            return ""

    def _attendre_la_fin(self, avant: Optional[int] = None,
                         delai: float = 60.0,
                         avant_texte: Optional[str] = None) -> bool:
        """Attend que la réponse ait PARU, puis qu'elle soit finie.

        **Rend VRAI seulement si la réponse a paru.** Le retour existe parce
        que l'attente peut expirer, et qu'expirer en silence ramène le défaut
        qu'elle corrige : on repart en croyant la page à jour, le compte des
        blocs est faux d'un, et chaque tour suivant lit la réponse du
        précédent. Un envoi sans réponse n'est pas un envoi lent, c'est un
        envoi qui a échoué — et l'appelant doit pouvoir le dire.

        **Les deux temps, et le premier manquait.** La version d'avant rendait
        la main dès que `en_cours()` était faux — c'est-à-dire tout de suite,
        puisque Copilot n'a pas encore commencé à écrire une seconde après
        l'envoi. `declarer_outils` repartait donc avant que sa réponse ait
        paru ; le tour suivant comptait les blocs sur une page où elle
        n'était pas encore, et lisait ensuite CETTE réponse-là comme la sienne.

        Le décalage d'un tour s'installait à la déclaration du catalogue et ne
        se rattrapait jamais : on demandait la couleur d'une pomme et l'on
        recevait la réponse à la question d'avant, indéfiniment. Mesuré en
        séance, journal à l'appui.

        **LE TEXTE D'ABORD, LE COMPTE ENSUITE.** C'est la leçon de l'archive,
        qui ne comptait PAS les blocs : elle retenait le texte de la dernière
        réponse avant l'envoi et guettait qu'il CHANGE.

            prev_reply = self._last_reply_text()
            new = cur if (cur and cur != prev_reply) else ""

        Le comptage, lui, dépend d'un sélecteur qui peut ne rien trouver, et il
        rend alors `None`. Ce `None` faisait poser `parue = True` d'emblée : on
        n'attendait plus rien du tout, la grâce d'inactivité tombait en une
        seconde deux, et `declarer_outils` rendait la main AVANT que la réponse
        au catalogue ait paru. Elle paraissait ensuite — et le premier tour de
        l'utilisateur la lisait comme la sienne. Entendu en séance : la
        synthèse a prononcé « Compris : j'attendrai tes demandes… », qui est un
        message d'amorçage technique et ne s'adresse à personne.

        `avant_texte` est le dernier bloc AVANT l'envoi ; `avant` le nombre de
        blocs, s'il a pu être compté. Le second ne fait plus que corroborer.
        """
        fin = time.monotonic() + delai
        parue = avant_texte is None and avant is None
        inactif = 0
        while time.monotonic() < fin:
            try:
                if not parue:
                    # LE CHANGEMENT DE TEXTE, en premier et sans condition.
                    if avant_texte is not None:
                        texte = self._texte_bloc()
                        if texte and texte != avant_texte:
                            parue = True
                    if not parue and avant is not None:
                        # Le compte ne fait que CORROBORER. Un `None` ne
                        # conclut plus à rien : « je ne sais pas compter » ne
                        # veut pas dire « elle a répondu ».
                        combien = self.console.compter_reponses()
                        if combien is not None and combien > avant:
                            parue = True
                    if not parue:
                        time.sleep(PAS_S)
                        continue
                if self.console.en_cours():
                    inactif = 0
                else:
                    inactif += 1
                    if inactif >= GRACE:
                        return parue
            except Exception:                                 # noqa: BLE001
                # Une page qui ne répond plus n'a pas répondu : on ne prétend
                # pas le contraire.
                return False
            time.sleep(PAS_S)
        # LE DÉLAI EST PASSÉ SANS RIEN VOIR PARAÎTRE. On le DIT à l'appelant :
        # continuer comme si de rien n'était laisserait le compte des blocs
        # faux d'un, donc chaque tour suivant lisant la réponse du précédent.
        return parue


def _message(tour: ct.Tour, amorce: bool) -> str:
    """Le tour, en un message.

    Copilot n'accepte AUCUNE consigne système : elle part en tête du premier
    message, et une seule fois. La répéter à chaque tour consomme du contexte
    et finit par être ignorée — ce qui est pire que de ne pas l'envoyer, parce
    qu'on croit alors qu'elle s'applique.
    """
    morceaux = []
    if tour.consigne_systeme and not amorce:
        morceaux.append(tour.consigne_systeme)
    for p in tour.pieces or ():
        if p.genre == ct.TEXTE and p.texte:
            morceaux.append(f"{p.preambule or '[pièce]'}\n{p.texte}")
    if tour.texte:
        morceaux.append(tour.texte)
    return "\n\n".join(m for m in morceaux if m)


def _trop_tot(depuis: float) -> bool:
    """A-t-on tapé trop récemment pour conclure à un refus ?

    `depuis == 0.0` : on n'a encore rien tapé sur cet écran, il n'y a donc rien
    à laisser avancer — c'est le premier passage, on saisit.
    """
    return bool(depuis) and (time.monotonic() - depuis) < PATIENCE_ECRAN_S


def _ouvrir_console(*, profil, compte, visible):
    # UN IMPORT RELATIF, JAMAIS `from AIConnector.copilot…`.
    #
    # Constaté le 2026-09-29, paquet déposé sur un autre poste : « impossible
    # d'ouvrir Copilot, pas de playwright et non trouvé dans AIConnector ».
    # Playwright était bien là. C'est `AIConnector` qui ne s'importait pas PAR
    # SON NOM : le paquet ne le porte pas — les mods se déposent à côté de
    # l'exécutable — et le registre charge chaque mod par son DOSSIER, sous un
    # nom à lui (`_mod_ai_copilot`). Le dossier de l'installation n'est donc
    # dans aucun chemin d'import.
    #
    # Depuis le dépôt, la racine est dans `sys.path` et l'import absolu
    # passait : le défaut ne pouvait se voir que dans le paquet, sur le seul
    # geste qui ouvre la console. Le registre le dit depuis le début — « un
    # mod ne peut pas connaître le nom du dossier où on l'a déposé ».
    from .console import Console
    return Console(profil=profil, compte=compte, visible=visible)
