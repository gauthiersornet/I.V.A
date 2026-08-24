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
"""MCP/poste — le presse-papier, l'écran et le clavier de la machine locale.

Repris de `archive/serveur_poste.py`, **moins** trois choses qui ne lui
appartenaient plus :

  • sa table `deny / ask / allow` — c'est la porte, et un droit du manifeste
    croisé avec un réglage (§ 12) ;
  • sa boucle de filtrage et de jonction — c'est le sas (§ 13.4) ;
  • ses politiques et son cran — le corps les compose en un seul endroit.

Ce qui RESTE ici, et qui ne peut rester nulle part ailleurs : **la garde de
fenêtre**. Le corps ouvre la porte, le module décide du geste (§ 2.2). Personne
d'autre que ce mod ne sait qu'une frappe destinée à une fenêtre partie au
second plan atterrit dans une autre application.

La garde se lit dans les deux sens. La fenêtre visée n'est pas notre variable :
c'est une RESSOURCE du corps — **là où l'utilisateur travaillait**, c'est-à-dire
la dernière fenêtre passée au premier plan qui n'était pas celle de
l'application (§ 12, « Où l'agent tape-t-il ? — utilisateur seul »). Le mod la
lit, la fait respecter, et ne peut pas la choisir.

Il n'y a plus de fenêtre à DÉSIGNER : le geste coûtait plus que la frappe ne
faisait gagner, et un outil qu'on n'emploie pas ne protège personne. Ce qui
protège maintenant est ailleurs, et il faut le dire ici parce que ce fichier
pose la question : **l'aperçu soumis à la porte NOMME la fenêtre** où le texte
va partir. Accorder sans lire où, ce serait accorder à l'aveugle.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Optional

from core import contrats as ct

from . import clavier, coffre as cfr, presse

logger = logging.getLogger("mod.mcp.poste")

# Un pas de vérification court : il rend l'attente INTERRUPTIBLE. Attendre une
# seconde d'un coup ferait qu'un ⏹ pendant ce temps-là n'arrête rien, et la
# frappe partirait après que l'utilisateur a demandé l'arrêt.
PAS_S = 0.05

# Ce qu'on montre à l'utilisateur quand on lui demande d'approuver une frappe.
# Au-delà, il ne lit plus, il clique — et approuver ce qu'on n'a pas lu n'est
# pas approuver (§ 2.3).
BORNE_APERCU = 400


def _texte(arguments: dict, cle: str) -> str:
    v = arguments.get(cle, "")
    return v if isinstance(v, str) else str(v or "")


def _apercu(valeur: str) -> str:
    v = str(valeur)
    return v if len(v) <= BORNE_APERCU else v[:BORNE_APERCU] + " […]"


class Poste(ct.ServiceMCP):
    """Les dix outils du poste — six gestes, et quatre pour le coffre."""

    ID = "poste"


    # =====================================================================
    # Le catalogue — § 3.3
    # =====================================================================
    def outils(self) -> list[dict]:
        return [
            {
                "nom": "fenetre_active",
                "description":
                    "Le titre de la fenêtre au premier plan, et celle où "
                    "l'utilisateur travaillait — c'est cette dernière qui "
                    "reçoit tes frappes. Consulte-la avant toute frappe.",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["voir_fenetre"],
                "genre_retour": ct.TEXTE, "origine": "frappe",
                "schema": {},
            },
            {
                "nom": "presse_papier_lire",
                "description":
                    "Le contenu texte du presse-papier de l'utilisateur. Il "
                    "traverse le filtre de confidentialité du poste avant de "
                    "t'être transmis ; si le filtre ne peut pas s'appliquer, "
                    "rien ne t'est transmis.",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["lire_presse"],
                "genre_retour": ct.TEXTE, "origine": "presse",
                "schema": {},
            },
            # Les deux outils de LIVRAISON. C'est leur vraie raison d'être, et
            # le dire ainsi les fait mieux employer qu'un « tape du texte »
            # générique : l'utilisateur LIT notre conversation à l'écran mais
            # ne peut rien en extraire. Sans eux, il recopie à la main.
            {
                "nom": "presse_papier_ecrire",
                "description":
                    "Dépose un texte dans le presse-papier de l'utilisateur, "
                    "prêt à coller. C'est ton moyen de lui LIVRER un contenu "
                    "qu'il ne peut pas extraire de notre conversation — une "
                    "requête, un identifiant, un extrait. ATTENTION : écrase "
                    "ce qu'il y gardait.",
                "risque": ct.ECRITURE, "portee": ct.LOCALE,
                "droits": ["ecrire_presse"],
                "genre_entrant": ct.TEXTE, "origine": "presse",
                "exige_apercu": True,
                "schema": {"texte": {"type": "chaine",
                                     "description": "le texte à déposer"}},
            },
            {
                "nom": "saisir",
                "description":
                    "Écrit un texte directement dans le champ où travaille "
                    "l'utilisateur — quand il te demande de remplir quelque "
                    "chose « ici ». C'est LA FENÊTRE OÙ IL TRAVAILLAIT qui "
                    "reçoit, jamais celle qui est devant au moment du geste : "
                    "si elle ne peut pas revenir au premier plan, rien n'est "
                    "tapé et tu en es informé.",
                "risque": ct.ECRITURE, "portee": ct.LOCALE,
                "droits": ["taper_texte"],
                "genre_entrant": ct.TEXTE, "origine": "frappe",
                "exige_apercu": True,
                "schema": {"texte": {"type": "chaine",
                                     "description": "le texte à écrire"}},
            },
            {
                "nom": "ecran_voir",
                "description":
                    "Capture l'écran de l'utilisateur et te la joint, pour que "
                    "tu voies ce qu'il voit. L'image traverse le filtre de "
                    "confidentialité du poste ; si le filtre ne peut pas "
                    "s'appliquer, rien ne t'est transmis. L'utilisateur peut "
                    "aussi choisir de te l'envoyer caviardée.\n"
                    "Plusieurs moniteurs : tu reçois UNE IMAGE PAR ÉCRAN, "
                    "chacune nommée « ecran-…-<numéro>-… ». L'écran 1 est "
                    "toujours le principal. Laisse « ecrans » vide la première "
                    "fois pour tous les voir, puis redemande seulement celui "
                    "qui portait la réponse — « 2 », ou « 1,3 » pour "
                    "plusieurs. Moins d'images, et les bonnes.",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["voir_ecran"],
                "genre_retour": ct.IMAGE, "origine": "capture",
                "schema": {"ecrans": {
                    "type": "chaine",
                    "description": "le ou les numéros d'écran voulus, par "
                                   "exemple « 2 » ou « 1,3 » ; vide = tous"}},
            },
            {
                "nom": "touches",
                "description":
                    "Frappe une combinaison de touches (« tab », « entree », "
                    "« ctrl+a »…) dans la fenêtre où travaille l'utilisateur. Ensemble fermé : "
                    "tout ce qui change de fenêtre, ferme une session ou ouvre "
                    "une porte système est refusé.",
                "risque": ct.EXECUTION, "portee": ct.LOCALE,
                "droits": ["taper_touches"],
                "origine": "frappe", "exige_apercu": True,
                "schema": {"combinaison": {
                    "type": "chaine",
                    "description": "par exemple « ctrl+a » ou « tab »"}},
            },
            # ---- LE COFFRE ------------------------------------------------
            # QUATRE OUTILS, ET AUCUN QUI LISE UN MOT DE PASSE. Ce n'est pas
            # un manque qu'on comblera : c'est la propriété du coffre. Le
            # modèle sait QUELS comptes existent et peut demander qu'on en
            # livre un ; le secret ne quitte pas la machine, il ne traverse
            # pas le réseau, il ne s'inscrit pas dans l'historique d'une
            # conversation hébergée.
            {
                "nom": "coffre_comptes",
                "description":
                    "La liste des comptes du coffre de l'utilisateur : titre, "
                    "identifiant, adresse. **Aucun mot de passe ne t'est "
                    "jamais donné**, ni sa longueur — tu ne peux pas les lire, "
                    "et il n'existe pas d'outil pour cela. Sers-t'en pour "
                    "savoir quel compte proposer de taper ou de copier.",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["coffre_lister"],
                "genre_retour": ct.TEXTE, "origine": "coffre",
                "schema": {},
            },
            {
                "nom": "coffre_taper",
                "description":
                    "Fait TAPER le mot de passe d'un compte par le poste, dans "
                    "la fenêtre où travaille l'utilisateur — un champ de "
                    "connexion, par exemple. Tu ne vois pas ce qui est tapé. "
                    "Désigne le compte par son titre ; ajoute l'identifiant si "
                    "deux comptes portent le même titre.",
                "risque": ct.EXECUTION, "portee": ct.LOCALE,
                "droits": ["coffre_livrer"],
                "origine": "frappe", "exige_apercu": True,
                "schema": {
                    "titre": {"type": "chaine",
                              "description": "le titre du compte"},
                    "identifiant": {"type": "chaine",
                                    "description": "à préciser si le titre "
                                                   "est ambigu"}},
            },
            {
                "nom": "coffre_copier",
                "description":
                    "Dépose le mot de passe d'un compte dans le presse-papier "
                    "de l'utilisateur, pour qu'il le colle lui-même. Le dépôt "
                    "est ÉPHÉMÈRE, et pendant ce temps tu ne peux plus lire le "
                    "presse-papier — c'est la contrepartie, et elle n'est pas "
                    "négociable. Préfère « coffre_taper » quand le champ est "
                    "sous la main.",
                "risque": ct.EXECUTION, "portee": ct.LOCALE,
                "droits": ["coffre_livrer"],
                "origine": "presse", "exige_apercu": True,
                "schema": {
                    "titre": {"type": "chaine",
                              "description": "le titre du compte"},
                    "identifiant": {"type": "chaine",
                                    "description": "à préciser si le titre "
                                                   "est ambigu"}},
            },
            {
                "nom": "coffre_ranger",
                "description":
                    "Range un nouveau compte au coffre. **N'indique PAS de mot "
                    "de passe** : par défaut, l'application en engendre un "
                    "au hasard, le range, et saura le taper le moment venu — "
                    "tu n'as pas à le connaître, et ne pas le connaître est le "
                    "but. Un mot de passe que tu n'as jamais eu ne peut ni "
                    "fuir ni être mal recopié.\n"
                    "N'emploie « mot_de_passe » QUE si le service en impose un "
                    "précis, que l'utilisateur t'a donné. L'utilisateur en "
                    "sera averti explicitement, parce que cela veut dire que "
                    "tu l'as connu.",
                "risque": ct.ECRITURE, "portee": ct.LOCALE,
                "droits": ["coffre_ranger"],
                "origine": "coffre", "exige_apercu": True,
                # JAMAIS DE BLANC-SEING SUR LE RANGEMENT. Il porte désormais un
                # chemin par lequel le modèle peut IMPOSER un secret ; accorder
                # « toujours » ouvrirait ce chemin sans nouvelle question.
                "memorisable": False,
                "schema": {
                    "titre": {"type": "chaine",
                              "description": "le nom du compte, par exemple "
                                             "« Intranet »"},
                    "identifiant": {"type": "chaine",
                                    "description": "l'identifiant / login, "
                                                   "s'il est connu"},
                    "adresse": {"type": "chaine",
                                "description": "l'adresse du service, si "
                                               "elle est connue"},
                    "description": {"type": "chaine",
                                    "description": "une note libre : à quoi "
                                                   "sert ce compte"},
                    "mot_de_passe": {
                        "type": "chaine",
                        "description": "À LAISSER VIDE dans presque tous les "
                                       "cas — vide, l'application engendre le "
                                       "mot de passe et tu ne le vois jamais"}},
            },
        ]

    # =====================================================================
    # Ce que le mod dit de CET appel-ci — § 3.4
    # =====================================================================
    def evaluer(self, nom: str, arguments: dict) -> Optional[ct.Exigence]:
        """Refuser ici plutôt que dans `appeler` a un but précis : **ne pas
        déranger l'utilisateur pour un appel qui échouera de toute façon.**

        Une combinaison interdite, un texte trop long, une fenêtre qui n'a
        jamais été désignée — poser la question puis refuser apprendrait à
        cliquer sans lire.

        Ce n'est PAS la garde. La garde est dans `appeler`, parce qu'entre la
        question et la frappe l'utilisateur a pu changer de fenêtre.
        """
        arguments = arguments or {}

        if nom == "touches":
            combinaison = _texte(arguments, "combinaison")
            ok, motif = clavier.jugeable(combinaison)
            if not ok:
                return ct.Exigence(refus=motif)
            return self._exigence_frappe(
                f"Frapper « {clavier.normaliser(combinaison)} »")

        if nom == "saisir":
            texte = _texte(arguments, "texte")
            if not texte:
                return ct.Exigence(refus="aucun texte à écrire")
            borne = int(self.hote.reglage("borne_saisie", 2000) or 2000)
            if len(texte) > borne:
                return ct.Exigence(refus=(
                    f"{len(texte)} caractères pour une seule frappe, la borne "
                    f"est à {borne} — découpe en plusieurs appels. Une frappe "
                    "interminable ne s'interrompt pas."))
            return self._exigence_frappe(_apercu(texte))

        if nom == "presse_papier_ecrire":
            texte = _texte(arguments, "texte")
            if not texte:
                return ct.Exigence(refus="aucun texte à déposer")
            borne = int(self.hote.reglage("borne_presse", 20000) or 20000)
            if len(texte) > borne:
                return ct.Exigence(refus=(
                    f"{len(texte)} caractères, la borne du presse-papier est "
                    f"à {borne}"))
            return ct.Exigence(apercu=_apercu(texte))

        if nom == "ecran_voir":
            ecrans = _texte(arguments, "ecrans").strip()
            return ct.Exigence(apercu=(f"écran(s) {ecrans}" if ecrans
                                       else "tous les écrans"))

        # ---- LE COFFRE ----------------------------------------------------
        # L'APERÇU NOMME LE COMPTE, JAMAIS LE SECRET. Il n'y a rien à cacher
        # dans un titre, et tout à cacher dans ce qu'il ouvre : « taper le mot
        # de passe de Intranet dans Edge » se lit et se juge ; l'afficher pour
        # qu'on l'approuve reviendrait à le montrer pour le protéger.
        # ON NE VÉRIFIE PAS ICI QUE LE COFFRE S'OUVRE, et c'est délibéré :
        # l'ouvrir demande le mot de passe MAÎTRE, et `evaluer()` court AVANT
        # la question de la porte. On demanderait donc le maître pour un appel
        # que l'utilisateur s'apprête peut-être à refuser — l'ordre serait
        # exactement à l'envers. L'autorisation d'abord, le maître ensuite.
        if nom in ("coffre_taper", "coffre_copier"):
            titre = _texte(arguments, "titre").strip()
            if not titre:
                return ct.Exigence(refus="quel compte ? donne son titre — "
                                         "« coffre_comptes » les liste")
            qui = _texte(arguments, "identifiant").strip()
            quoi = f"« {titre} »" + (f" ({qui})" if qui else "")
            if nom == "coffre_taper":
                return self._exigence_frappe(
                    f"TAPER le mot de passe du compte {quoi}")
            return ct.Exigence(apercu=(
                f"COPIER le mot de passe du compte {quoi} au presse-papier.\n"
                f"→ il n'y restera qu'un temps, et pendant ce temps "
                f"l'application refusera de lire le presse-papier — le modèle "
                f"comme le ramassage automatique."))

        if nom == "coffre_ranger":
            titre = _texte(arguments, "titre").strip()
            if not titre:
                return ct.Exigence(refus="un compte sans titre ne se retrouve "
                                         "pas")
            qui = _texte(arguments, "identifiant").strip()
            ou = _texte(arguments, "adresse").strip()
            quoi = _texte(arguments, "description").strip()
            impose = _texte(arguments, "mot_de_passe")
            lignes = [f"Ranger un compte au coffre :",
                      f"  titre       : {titre}",
                      f"  identifiant : {qui or '(à saisir)'}",
                      f"  adresse     : {ou or '—'}",
                      f"  description : {quoi or '—'}"]
            if impose:
                # ON LE DIT EN TOUTES LETTRES, ET C'EST LE POINT DE TOUT
                # L'OUTIL. Le modèle a fourni le secret : il l'a donc connu, il
                # a traversé le réseau, et il figure dans l'historique d'une
                # conversation hébergée. Ce n'est pas forcément une faute — un
                # service peut imposer un mot de passe — mais c'est un fait qui
                # change ce qu'on accorde, et il ne doit pas se glisser dans
                # une ligne qu'on survole.
                lignes.append("")
                lignes.append("⚠ LE MODÈLE A IMPOSÉ CE MOT DE PASSE.")
                lignes.append("   Il le connaît donc, et il a circulé jusqu'à "
                              "lui.")
                lignes.append("   Sans cela, l'application en aurait engendré "
                              "un que personne n'aurait vu.")
            else:
                # ON NE LIT PAS LA POLITIQUE ICI. La connaître exigerait le
                # coffre, donc le mot de passe maître — et `evaluer()` court
                # AVANT la question de la porte : on demanderait le maître pour
                # un appel que l'utilisateur s'apprête peut-être à refuser.
                #
                # Ce que l'aperçu doit porter n'est pas la longueur, c'est le
                # FAIT : personne ne choisit ce mot de passe, et le modèle ne
                # le connaîtra pas. La forme exacte se dit au compte rendu, une
                # fois l'entrée créée.
                lignes.append("")
                lignes.append("→ mot de passe ENGENDRÉ par l'application, "
                              "selon tes réglages.")
                lignes.append("   Personne ne le choisit, et le modèle ne le "
                              "connaîtra jamais.")
            return ct.Exigence(apercu="\n".join(lignes))
        return None

    def _exigence_frappe(self, apercu: str) -> ct.Exigence:
        """L'exigence commune aux deux outils qui TAPENT.

        **L'aperçu NOMME la fenêtre**, et ce n'est plus un confort. Tant qu'il
        fallait désigner la fenêtre à l'avance, la désignation était la
        protection ; maintenant que c'est le focus qui décide, la seule qui
        reste est la question de la porte. Accorder « écrire ce texte » sans
        lire où il va partir, ce serait accorder à l'aveugle — et sur ce poste,
        la fenêtre d'à côté est le dossier de quelqu'un d'autre.

        Sans rien où taper, on refuse ici : le motif dit quoi faire plutôt que
        « refusé ».
        """
        cible = self._cible()
        if cible is None:
            return ct.Exigence(refus=(
                "on ne sait pas où l'utilisateur travaille — demande-lui de "
                "cliquer dans la fenêtre où tu dois écrire, puis recommence"))
        return ct.Exigence(apercu=f"{apercu}\n→ à écrire dans « {cible} »")

    # =====================================================================
    # Agir
    # =====================================================================
    def appeler(self, nom: str, arguments: dict) -> ct.Resultat:
        arguments = arguments or {}
        try:
            if nom == "fenetre_active":
                return self._fenetre_active()
            if nom == "presse_papier_lire":
                return self._presse_lire()
            if nom == "presse_papier_ecrire":
                return self._presse_ecrire(_texte(arguments, "texte"))
            if nom == "ecran_voir":
                return self._ecran(_texte(arguments, "ecrans"))
            if nom == "saisir":
                return self._saisir(_texte(arguments, "texte"))
            if nom == "touches":
                return self._touches(_texte(arguments, "combinaison"))
            if nom == "coffre_comptes":
                return self._coffre_comptes()
            if nom == "coffre_taper":
                return self._coffre_livrer(
                    _texte(arguments, "titre"),
                    _texte(arguments, "identifiant"), taper=True)
            if nom == "coffre_copier":
                return self._coffre_livrer(
                    _texte(arguments, "titre"),
                    _texte(arguments, "identifiant"), taper=False)
            if nom == "coffre_ranger":
                return self._coffre_ranger(
                    _texte(arguments, "titre"),
                    _texte(arguments, "identifiant"),
                    _texte(arguments, "adresse"),
                    _texte(arguments, "description"),
                    _texte(arguments, "mot_de_passe"))
        except cfr.CoffreIndisponible as e:
            # UN COFFRE QUI NE S'OUVRE PAS N'EST PAS UN REFUS DE L'HUMAIN
            # (invariant 9) : le modèle doit pouvoir proposer autre chose, et
            # l'utilisateur ne doit pas lire qu'il a refusé ce qu'on ne lui a
            # pas demandé.
            return ct.Resultat(ok=False, motif=str(e))
        except presse.PresseIndisponible as e:
            return ct.Resultat.refus(str(e))
        except Exception as e:                                # noqa: BLE001
            logger.warning("🖥 %s : %s", nom, e)
            return ct.Resultat(ok=False, motif=f"{nom} a échoué : {e}")
        return ct.Resultat.refus(f"« {nom} » n'est pas un outil du poste")

    # -- lire ---------------------------------------------------------------
    def _fenetre_active(self) -> ct.Resultat:
        devant = clavier.fenetre_active()
        cible = self._cible()
        lignes = [f"Au premier plan : {devant if devant else 'inconnue'}"]
        lignes.append(
            f"Où l'utilisateur travaille : {cible}" if cible else
            "On ne sait pas où l'utilisateur travaille — tu ne peux pas taper.")
        # Le titre est une DONNÉE du poste, pas un compte rendu : en établissement de santé il
        # nomme volontiers ce qui est ouvert. Il remonte en pièce, donc par le
        # sas, comme le presse-papier (§ 8.2).
        return ct.Resultat(
            ok=True, texte="état des fenêtres joint",
            pieces=[ct.Piece(genre=ct.TEXTE, nom="fenetres",
                             texte="\n".join(lignes), origine="frappe")])

    def _presse_lire(self) -> ct.Resultat:
        contenu = presse.lire()
        if not contenu:
            # Vide n'est pas une panne : c'est une information, et la rendre
            # en `refus` ferait croire à un droit manquant.
            return ct.Resultat(ok=True, texte="le presse-papier est vide")
        borne = int(self.hote.reglage("borne_presse", 20000) or 20000)
        tronque = len(contenu) > borne
        if tronque:
            contenu = contenu[:borne]
        return ct.Resultat(
            ok=True,
            texte=("presse-papier joint" +
                   (f" (tronqué à {borne} caractères)" if tronque else "")),
            pieces=[ct.Piece(genre=ct.TEXTE, nom="presse-papier",
                             texte=contenu, origine="presse")])

    def _ecran(self, ecrans: str) -> ct.Resultat:
        # Le corps capture ET fait traverser le sas. Le mod ne voit jamais
        # l'image brute : il ne pourrait ni la filtrer, ni décider de sa place.
        pieces = self.hote.capturer_ecran(ecrans.strip())
        if pieces is None:
            return ct.Resultat.refus(
                "la capture a été refusée ou n'a rien laissé passer")
        if not pieces:
            return ct.Resultat(ok=True, texte="aucun écran à joindre")
        return ct.Resultat(
            ok=True, pieces=list(pieces),
            texte=(f"{len(pieces)} écran(s) joint(s)" if len(pieces) > 1
                   else "écran joint"))

    # -- agir ---------------------------------------------------------------
    def _presse_ecrire(self, texte: str) -> ct.Resultat:
        ok, motif = self.hote.ecrire_presse(texte, ct.TEXTE)
        if not ok:
            return ct.Resultat.refus(motif or "dépôt refusé")
        return ct.Resultat(
            ok=True,
            texte=f"{len(texte)} caractères déposés — l'utilisateur n'a plus "
                  "qu'à coller")

    def _saisir(self, texte: str) -> ct.Resultat:
        pret, refus = self._preparer()
        if refus:
            return refus
        tapes = clavier.taper(texte)
        if tapes < len(texte):
            return ct.Resultat(
                ok=False,
                motif=f"{tapes} caractères sur {len(texte)} ont été écrits "
                      f"dans « {pret} » — vérifie avec l'utilisateur avant de "
                      "recommencer, tu écrirais deux fois")
        return ct.Resultat(ok=True,
                           texte=f"{tapes} caractères écrits dans « {pret} »")

    def _touches(self, combinaison: str) -> ct.Resultat:
        # Rejugée ICI aussi. `evaluer` a pu être court-circuité par un appelant
        # qui ne l'implémente pas, et l'ensemble fermé est la seule protection
        # entre le modèle et `alt+f4`.
        ok, motif = clavier.jugeable(combinaison)
        if not ok:
            return ct.Resultat.refus(motif)
        pret, refus = self._preparer()
        if refus:
            return refus
        c = clavier.normaliser(combinaison)
        clavier.frapper(c)
        return ct.Resultat(ok=True, texte=f"« {c} » frappée dans « {pret} »")

    # =====================================================================
    # Le coffre — § 4.5, et la règle qui le gouverne
    # =====================================================================
    # **AUCUNE DE CES MÉTHODES NE MET UN MOT DE PASSE DANS UN `Resultat`.**
    #
    # Il n'y a pas de garde technique contre cela — un `Resultat` accepte
    # n'importe quelle chaîne. Il y a cette phrase, la revue qui la lit, et le
    # banc qui l'éprouve : `coffre.secret()` ne doit apparaître que dans une
    # frappe ou dans un dépôt au presse-papier, jamais dans un `texte` ni dans
    # une `Piece`.
    def _coffre_ouvert(self) -> cfr.Coffre:
        """Le coffre du CORPS, ouvert. Le mod n'en connaît ni le chemin ni le
        maître — voir `Hote.coffre()`.

        Il le demandait autrefois à ses propres réglages et l'ouvrait lui-même.
        Deux conséquences, toutes deux mauvaises : un mod pouvait désigner un
        autre fichier que celui réglé par l'utilisateur, et chaque mod qui s'y
        serait intéressé aurait redemandé le mot de passe maître pour son
        compte. Le corps l'ouvre une fois, pour tout le monde.
        """
        coffre = self.hote.coffre()
        if coffre is None:
            raise cfr.CoffreIndisponible(
                "aucun coffre n'est ouvert — soit il n'en est pas réglé dans "
                "l'onglet Poste, soit l'utilisateur n'a pas voulu l'ouvrir")
        return coffre

    def _coffre_comptes(self) -> ct.Resultat:
        fiches = self._coffre_ouvert().comptes()
        if not fiches:
            return ct.Resultat(ok=True, texte="le coffre ne contient aucun "
                                              "compte")
        lignes = []
        for f in fiches:
            lignes.append(
                f"• {f['titre']}"
                + (f"  ·  identifiant : {f['identifiant']}"
                   if f["identifiant"] else "  ·  (sans identifiant)")
                + (f"  ·  {f['adresse']}" if f["adresse"] else "")
                + ("" if f["a_un_mot_de_passe"] else "  ·  (sans mot de passe)"))
        # LA LISTE REMONTE EN PIÈCE, comme toute donnée du poste : des titres
        # de comptes disent ce qu'on utilise, où l'on travaille, chez qui l'on
        # a un dossier. Ce n'est pas un compte rendu, c'est du contenu.
        piece = ct.Piece(genre=ct.TEXTE, nom=f"{len(fiches)} compte(s)",
                         texte="\n".join(lignes), origine="coffre")
        return ct.Resultat(ok=True, pieces=[piece],
                           texte=(f"{len(fiches)} compte(s) au coffre — la "
                                  f"liste est jointe. Les mots de passe n'en "
                                  f"font pas partie et ne peuvent pas en "
                                  f"faire partie."))

    def _coffre_livrer(self, titre: str, identifiant: str,
                       taper: bool) -> ct.Resultat:
        """TAPER ou COPIER. Le secret ne remonte dans aucun des deux cas."""
        coffre = self._coffre_ouvert()
        titre = (titre or "").strip()
        mot, motif = coffre.secret(titre, identifiant)
        if motif:
            return ct.Resultat.refus(motif)

        if taper:
            # LA GARDE DE FENÊTRE REJOUE ICI, et c'est indispensable : entre
            # la question et la frappe, l'utilisateur a pu changer de fenêtre.
            # Un mot de passe tapé dans la mauvaise fenêtre, c'est un mot de
            # passe publié — dans un message, un ticket, une barre d'adresse.
            pret, refus = self._preparer()
            if refus:
                return refus
            tapes = clavier.taper(mot)
            if tapes < len(mot):
                return ct.Resultat(
                    ok=False,
                    motif=(f"la frappe s'est arrêtée avant la fin dans "
                           f"« {pret} » — le champ contient un mot de passe "
                           f"INCOMPLET. Demande à l'utilisateur de le vider "
                           f"avant de recommencer."))
            # ON NE DIT PAS COMBIEN DE CARACTÈRES. La longueur d'un mot de
            # passe est une information sur le mot de passe, et le compte rendu
            # part au modèle.
            return ct.Resultat(ok=True,
                               texte=f"mot de passe de « {titre} » tapé dans "
                                     f"« {pret} »")

        delai = coffre.delai_presse
        # LE SCELLÉ D'ABORD, LE DÉPÔT ENSUITE. L'ordre n'est pas cosmétique :
        # entre les deux gestes il s'écoule quelques millisecondes, et le
        # veilleur bat toutes les 400 ms. Déposer avant de sceller ouvrirait
        # une fenêtre — étroite, mais réelle — où le mot de passe est lisible.
        presse_corps = self._presse_du_corps()
        if presse_corps is not None:
            presse_corps.sceller(delai, f"mot de passe de « {titre} »")
        ok, motif = self.hote.ecrire_presse(mot, ct.TEXTE)
        if not ok:
            if presse_corps is not None:
                presse_corps.descelle()
            return ct.Resultat.refus(motif or "dépôt refusé")
        if presse_corps is None:
            # ON REFUSE PLUTÔT QUE DE DÉPOSER SANS PROTECTION. Un mot de passe
            # au presse-papier sans scellé, c'est le pire des deux mondes :
            # l'utilisateur croit la précaution active, et le ramassage
            # automatique l'enverra au modèle à sa prochaine phrase.
            self.hote.ecrire_presse("", ct.TEXTE)
            return ct.Resultat.refus(
                "impossible de sceller le presse-papier — rien n'a été déposé")
        return ct.Resultat(
            ok=True,
            texte=(f"mot de passe de « {titre} » déposé au presse-papier de "
                   f"l'utilisateur pour {delai:.0f} s. Pendant ce temps tu ne "
                   f"peux pas lire le presse-papier — n'essaie pas."))

    @staticmethod
    def _presse_du_corps():
        """La classe `Presse` du corps, qui porte le scellé. `None` si absente.

        Le mod ne l'instancie pas : le scellé est de CLASSE, parce qu'il y a
        deux presse-papiers logiques dans l'application pour un seul dans
        Windows.
        """
        try:
            from core.sources.presse import Presse
            return Presse
        except Exception as e:                                # noqa: BLE001
            logger.warning("🔐 scellé indisponible : %s", e)
            return None

    def _coffre_ranger(self, titre: str, identifiant: str, adresse: str,
                       description: str = "",
                       impose: str = "") -> ct.Resultat:
        """Range un compte — **et par défaut, PERSONNE ne choisit le secret.**

        Trois provenances possibles, et elles ne se valent pas :

          ① ENGENDRÉ par l'application — le cas normal, et le seul où le
            secret n'a jamais existé ailleurs que dans le coffre ;
          ② SAISI par l'utilisateur — quand il en a déjà un ;
          ③ IMPOSÉ par le modèle — il l'a donc connu, il a traversé le réseau,
            il figure dans l'historique d'une conversation hébergée.

        Le troisième n'est pas interdit : un service peut imposer un mot de
        passe. Mais il est DIT, dans l'aperçu et dans la fiche du coffre, parce
        que six mois plus tard c'est la seule façon de répondre à « celui-là,
        le modèle l'a-t-il vu ? ».
        """
        coffre = self._coffre_ouvert()
        titre = (titre or "").strip()
        identifiant = (identifiant or "").strip()
        if not identifiant:
            identifiant = self.hote.demander_texte(
                "coffre_identifiant",
                f"L'identifiant du compte « {titre} » — le modèle ne l'a pas "
                f"précisé.", "") or ""

        if impose:
            mot, origine, dit_origine = (
                impose, "mot de passe IMPOSÉ PAR LE MODÈLE — il l'a connu",
                "⚠ mot de passe imposé par toi : tu le connais, il a circulé")
        else:
            # ON DEMANDE QUAND MÊME, et c'est un choix de confort plutôt que de
            # sécurité : l'utilisateur a souvent DÉJÀ un mot de passe pour le
            # service, et l'engendrer d'office l'obligerait à le remplacer. Le
            # défaut, lui, est l'engendrement — celui qui ne demande rien.
            saisi = self.hote.secret(
                "coffre_nouveau",
                f"Le mot de passe à ranger sous « {titre} »"
                + (f" pour « {identifiant} »" if identifiant else "")
                + ".\n\nLAISSE VIDE pour que l'application en engendre un "
                  "que personne ne verra — c'est le meilleur choix quand le "
                  "compte n'existe pas encore.")
            if saisi:
                mot, origine = saisi, "mot de passe saisi par l'utilisateur"
                dit_origine = "saisi par toi"
            else:
                mot = coffre.engendrer()
                origine = "mot de passe engendré par l'application"
                dit_origine = f"engendré ({coffre.forme()})"

        ok, dit = coffre.ajouter(titre, identifiant, mot,
                                 (adresse or "").strip(),
                                 (description or "").strip(), origine)
        if not ok:
            return ct.Resultat.refus(dit)
        # LE COMPTE REND L'ORIGINE, JAMAIS LA VALEUR. Le modèle doit savoir
        # qu'un mot de passe existe et d'où il vient — pour proposer de le
        # taper ensuite — et rien de plus.
        return ct.Resultat(ok=True, texte=f"{dit} — {dit_origine}")

    # `fermer()` NE REFERME PLUS LE COFFRE, et c'est juste : il ne lui
    # appartient pas. Le corps l'ouvre et l'oublie avec la session ; un mod qui
    # le refermerait le retirerait aussi aux autres, et à l'application
    # elle-même.

    # =====================================================================
    # La garde de fenêtre
    # =====================================================================
    def _cible(self):
        """OÙ TRAVAILLE L'UTILISATEUR, relu à chaque appel.

        Le corps la tient : c'est la dernière fenêtre passée au premier plan
        qui n'était pas la sienne. Jamais mémorisée ici — la garder ferait
        taper dans une fenêtre fermée ou changée depuis. `None` quand on ne
        sait pas, et le mod le DIT plutôt que d'en choisir une (§ 13.2).
        """
        brute = self.hote.ressource("cible")
        if brute is None:
            return None
        if isinstance(brute, dict):
            poignee = brute.get("handle") or brute.get("poignee")
            if not poignee:
                return None
            return clavier.Fenetre(handle=int(poignee),
                                   titre=str(brute.get("titre", "")))
        poignee = getattr(brute, "handle", None)
        if not poignee:
            return None
        return clavier.Fenetre(handle=int(poignee),
                               titre=str(getattr(brute, "titre", "") or ""))

    def _preparer(self):
        """Rend `(cible, None)` si l'on peut frapper, `(None, Resultat)` sinon.

        Trois temps, et l'ordre compte :

          ① sait-on seulement où l'utilisateur travaillait ?
          ② la porte VIENT de prendre le focus pour poser sa question : on le
             rend — sans quoi la frappe partirait dans notre propre fenêtre.
             Ce temps-là n'est plus une précaution, c'est le cas NORMAL depuis
             que le focus désigne : au moment du geste, c'est notre bulle qui
             est devant ;
          ③ **on revérifie.** C'est cette troisième étape qui est la garde. Les
             deux premières ne font que rendre le cas normal possible.
        """
        cible = self._cible()
        if cible is None:
            return None, ct.Resultat.refus(
                "on ne sait pas où l'utilisateur travaille — rien n'a été "
                "tapé. Demande-lui de cliquer dans la fenêtre visée.")

        devant = clavier.fenetre_active()
        if devant is None or devant.handle != cible.handle:
            clavier.rendre_focus(cible)
            devant = self._attendre(cible)

        motif = self.hote.interrompu()
        if motif:
            # Le barge-in doit mordre JUSTE AVANT le geste, pas seulement
            # avant l'attente : c'est pendant l'attente qu'on l'appuie.
            return None, ct.Resultat.refus(f"interrompu — rien n'a été tapé "
                                           f"({motif})")

        if devant is None:
            return None, ct.Resultat.refus(
                "impossible de savoir quelle fenêtre est au premier plan — "
                "rien n'a été tapé")
        if devant.handle != cible.handle:
            return None, ct.Resultat.refus(
                f"« {cible} » n'a pas pu revenir au premier plan — c'est "
                f"« {devant} » qui l'est. Rien n'a été tapé. Demande à "
                "l'utilisateur de cliquer dans la fenêtre où tu dois écrire.")
        return cible, None

    def _attendre(self, cible):
        """Attend que la fenêtre désignée revienne devant, par petits pas.

        Le délai n'est pas une politesse : après une question, Windows met un
        instant à rendre le premier plan, et vérifier tout de suite refuserait
        une frappe parfaitement légitime.
        """
        delai = float(self.hote.reglage("delai_focus", 1.0) or 1.0)
        fin = time.monotonic() + max(0.0, delai)
        devant = clavier.fenetre_active()
        while time.monotonic() < fin:
            if devant is not None and devant.handle == cible.handle:
                return devant
            if self.hote.interrompu():
                return devant
            time.sleep(PAS_S)
            devant = clavier.fenetre_active()
        return devant
