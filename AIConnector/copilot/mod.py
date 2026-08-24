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
DELAI_APPARITION_S = 90.0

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
            return False, (f"playwright n'est pas installé ({e}) — la "
                           "dépendance est VÉRIFIÉE, jamais installée en "
                           "silence")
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
        self._verrouiller_la_trace()
        dits = [d for d in (motif, franchi, dit) if d]
        return True, " — ".join(dits)

    # ------------------------------------------------------------------
    # Franchir la connexion Microsoft — § 7.5
    # ------------------------------------------------------------------
    def _franchir_la_connexion(self, delai: float = 240.0) -> str:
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
        from AIConnector.copilot import console as cs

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

            if etat == cs.PRET:
                return " ; ".join(dits)

            if etat == cs.COMPTE:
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
                "outils": len(self._outils)}

    # ------------------------------------------------------------------
    # § 7.3 — le verrou
    # ------------------------------------------------------------------
    def _verrouiller_la_trace(self) -> None:
        """Bascule la conversation temporaire, et RETIENT le résultat.

        On le mesure une fois, à l'ouverture, et `garanties()` le rend. Le
        remesurer à chaque appel rouvrirait un menu dans la console pendant
        qu'on discute.
        """
        if not bool(self.hote.reglage("sans_trace_exige", True)):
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
            for piece in tour.pieces or ():
                ok, motif = self._joindre(piece)
                if not ok:
                    # ON N'ENVOIE PAS UN MESSAGE AMPUTÉ DE SA PIÈCE.
                    #
                    # Le texte parle de la capture — « regarde cet écran » — et
                    # sans elle le modèle répond quand même, sur rien. Une
                    # réponse assurée à une question qu'il n'a pas vue coûte
                    # plus cher qu'un tour qui ne part pas : celui-ci se
                    # constate et se refait, l'autre s'ignore.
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
            yield ct.Fin(f"le message n'est pas parti : {e}")
            return
        yield from self._lire()

    def repondre_outils(self, resultats) -> Iterator[ct.Evenement]:
        """Les résultats GROUPÉS — 11 à 16 s l'aller-retour, mesurés."""
        if self.console is None:
            yield ct.Fin("la console n'est pas ouverte")
            return
        borne = int(self.hote.reglage("pieces_par_message", 3) or 3)
        try:
            # LA LISTE EST FIGÉE UNE FOIS. `resultats` peut être un
            # générateur : `pt.lot(list(resultats))` le consommait, puis
            # `len(list(resultats))` valait ZÉRO au tour suivant — l'attente
            # entre deux messages n'avait donc jamais lieu, et l'on enchaînait
            # les envois sur une console qui écrivait encore.
            messages = list(pt.lot(list(resultats), max_par_message=borne))
            for rang, (message, pieces) in enumerate(messages):
                # LES PIÈCES D'ABORD, LE TEXTE ENSUITE — et c'est le défaut le
                # plus coûteux qu'ait porté ce fichier.
                #
                # On n'attachait RIEN ici. `_joindre` n'était appelé que dans
                # `envoyer(tour)`, pour les pièces de l'utilisateur ; celles
                # que rendent les OUTILS — une capture d'écran, un fichier lu —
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
                for piece in pieces:
                    ok, dit = self._joindre(piece)
                    if not ok:
                        self._se_recaler("pièce de résultat non rattachée")
                        yield ct.Fin(
                            f"le résultat de l'outil porte une pièce qui n'a "
                            f"pas pu être jointe : {dit} — le message ne part "
                            f"pas, il annoncerait une image absente")
                        return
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
                if rang < len(messages) - 1:
                    # Chaque message d'un lot attend SA réponse avant que le
                    # suivant parte : sans cela le compte du dernier serait
                    # faux, et c'est lui qui sert à lire.
                    if not self._attendre_la_fin(self._reponses_avant,
                                                 avant_texte=avant_texte):
                        logger.warning(
                            "🧠 message %d/%d du lot sans réponse — la lecture "
                            "finale pourrait porter sur le mauvais bloc",
                            rang + 1, len(messages))
        except Exception as e:                                # noqa: BLE001
            yield ct.Fin(f"les résultats ne sont pas passés : {e}")
            return
        yield from self._lire()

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
        self._coupe.set()
        if self.console is not None:
            self.console.interrompre()

    def reconnecter(self) -> tuple[bool, str]:
        self.fermer()
        return self.demarrer()

    def rafraichir(self, cle: str):
        """Deux axes INDÉPENDANTS : l'un peut être introuvable sans faire
        perdre l'autre (§ 6.5). Et un relevé qui échoue s'ANNONCE."""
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
        # LE REPÈRE VIENT D'ABORD DE CE QU'ON A CONSOMMÉ, pas de la page. Relire
        # la page suppose que la réponse d'avant y est déjà publiée — et quand
        # elle ne l'est pas, on prend pour « déjà dit » un texte qui ne l'est
        # pas, donc on redit tout.
        depart_texte = self._dernier_bloc or self._texte_bloc()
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
        sortie = "délai total"
        emis = False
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
                    if combien <= avant:
                        # Rien de neuf : Copilot n'a pas encore ouvert la
                        # bouche. On ne lit surtout pas le bloc d'avant — et
                        # l'on ne renonce pas non plus pour autant. Qu'il ne
                        # SOIT PAS en train d'écrire ne prouve rien tant qu'il
                        # n'a pas eu le temps de commencer.
                        if time.monotonic() >= limite_apparition:
                            logger.warning(
                                "🧠 aucune réponse en %.0f s — le tour repart "
                                "vide, et le compteur est recalé pour que le "
                                "suivant ne lise pas celle-ci",
                                DELAI_APPARITION_S)
                            sortie = "aucune apparition"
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
                if depart_texte and texte.startswith(depart_texte):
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
            # ET IL SE NOMME AU CORPS, PAS SEULEMENT AU JOURNAL. Le diagnostic
            # ci-dessus est écrit pour un humain qui relit ; le corps, lui, a
            # besoin d'un fait sur lequel décider. Sans code, un tour vide
            # rendait la main comme un tour ordinaire — et l'application
            # paraissait avoir répondu.
            vide = True
        else:
            vide = False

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
            yield ct.Fin("Copilot n'a rien écrit", code=ct.CODE_VIDE)
        else:
            yield ct.Fin("")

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
        if self.console is None:
            return
        try:
            self._poser_la_page()
            combien = self.console.compter_reponses()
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
            logger.warning("🧠 recalage impossible (%s) : %s", motif, e)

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
        try:
            ok, motif = self.console.nouvelle_discussion()
        except Exception as e:                                # noqa: BLE001
            return False, f"la discussion neuve a échoué : {e}"
        if not ok:
            return False, motif
        self._amorce = False
        self._reponses_avant = 0
        self._dernier_bloc = ""
        self._attend_reponse = False
        if not self._outils:
            return True, "discussion neuve"
        ok, dit = self.declarer_outils(self._outils)
        if not ok:
            return False, f"discussion neuve, mais {dit}"
        return True, f"discussion neuve — {dit}"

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
    from AIConnector.copilot.console import Console
    return Console(profil=profil, compte=compte, visible=visible)
