#!/usr/bin/env python3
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
from typing import Optional

from core import contrats as ct

from . import clavier, presse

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
    """Les six outils du poste."""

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
        # Le titre est une DONNÉE du poste, pas un compte rendu : au CHU il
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
