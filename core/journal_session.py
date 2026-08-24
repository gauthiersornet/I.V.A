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
"""LE JOURNAL DE SESSION — ce qui est parti, et ce qu'on ne peut pas voir.

**Pouvoir répondre à « qu'est-ce qui est parti au modèle ? »** a, sur un poste
hospitalier, une valeur qui dépasse le confort. Mais le même journal écrirait
sur le disque des noms de patients — et un fichier qui les contient est un
risque, pas une preuve.

Tout ce fichier tient dans cette tension, et dans une phrase :

    **un journal qui promet plus qu'il ne voit est pire que pas de journal.**

---- CE QU'IL NE PEUT PAS VOIR, ET QUI EST ÉCRIT ICI ----------------------

L'idée d'origine — « tout ce que le modèle voit est journalisé » — N'EST PAS
TENABLE dans cette architecture, et le relevé l'a montré site par site :

  • **Claude** : les résultats de `Read`, `Bash`, `WebFetch`, `Task` entrent
    dans le contexte du modèle À L'INTÉRIEUR du SDK. Le corps n'en voit pas un
    octet — c'est la contrepartie assumée de `hors_sas`. Un sous-agent `Task` y
    tient une conversation entière dont rien ne remonte.
  • **Copilot** : le modèle lit la PAGE, qui porte tout l'historique de la
    conversation et ce que le tenant y ajoute. On sait ce qu'on écrit ; on ne
    sait pas ce qu'il lit.
  • **Le cerveau local** : un seul `envoyer()` du corps vaut jusqu'à sept
    soumissions de prompt, chacune remettant toute l'histoire.
  • **Les trois** fabriquent des messages que le corps n'a pas demandés :
    consignes, corrections de trame illisible, annonces de troncature,
    préambules. Dix-sept sites recensés.

D'où la règle de ce module : **il journalise ce que le CORPS a envoyé et
décidé**, il le dit comme tel, et `couverture()` NOMME les angles morts. Un
journal qui se tait sur ce qu'il ignore laisse croire à un examen complet.

---- CE QU'IL ÉCRIT, ET CE QU'IL REFUSE D'ÉCRIRE --------------------------

**Les métadonnées, toujours. Le contenu, jamais sans qu'on le demande.**

« Une image de 240 Ko venue d'une capture, à 14:32 » n'identifie personne, et
suffit à reconstituer le déroulé d'une séance. Le contenu, lui, est la donnée
elle-même : il ne s'écrit que si `contenu=True`, et c'est un choix qui se prend
en connaissance de cause.

**Le NOM d'un fichier est du CONTENU.** « DUPONT_bilan.pdf » nomme un patient
aussi sûrement que son dossier. En mode métadonnées on garde l'extension et la
taille — de quoi dire « un PDF de 1,2 Mo », jamais lequel.

**L'EMPREINTE remplace le contenu pour ce qui compte.** Un condensé permet de
prouver, plus tard, que le fichier qu'on produit est bien celui qui est parti —
sans l'avoir gardé. C'est la seule chose qu'un audit demande vraiment.

**Les arguments d'un outil se réduisent à leurs CLÉS.** `courriel.envoyer` avec
`{a, corps}` dit ce qui a été fait ; `{a: "dr.dupont@…"}` le dit trop.

Et jamais, sous aucun réglage, un secret : ils ne passent pas par ici, et
`sans_secret()` est là pour que ça reste vrai le jour où quelqu'un le croira.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("core.journal_session")

# Ce qu'on écrit dans chaque ligne, quoi qu'il arrive.
VERSION = 1

# Les clés d'argument dont la VALEUR ne s'écrit jamais, même sous `contenu`.
# Ce n'est pas une liste de sécurité — les secrets ne passent pas par ici — mais
# un garde-fou pour le jour où quelqu'un fera passer un mot de passe par un
# argument d'outil en pensant que c'est sans conséquence.
CLES_SECRETES = ("mot_de_passe", "motdepasse", "password", "secret", "jeton",
                 "token", "cle", "key", "maitre")


def sans_secret(cle: str) -> bool:
    """Cette clé d'argument peut-elle voir sa valeur écrite ? § 11.3."""
    bas = str(cle).lower()
    return not any(s in bas for s in CLES_SECRETES)


def empreinte(donnee: Any) -> str:
    """Un condensé court. `""` si la donnée n'en a pas.

    Il remplace le contenu pour ce qui compte : prouver plus tard que ce qu'on
    présente est bien ce qui est parti, sans l'avoir gardé.
    """
    if donnee is None:
        return ""
    if isinstance(donnee, str):
        donnee = donnee.encode("utf-8", "replace")
    if not isinstance(donnee, (bytes, bytearray)):
        return ""
    return hashlib.sha256(bytes(donnee)).hexdigest()[:16]


def resume_piece(piece, *, contenu: bool = False) -> dict:
    """Une pièce, réduite à ce qu'on a le droit d'écrire.

    **Le `nom` est du contenu**, et c'est le point qu'on rate : « DUPONT_bilan
    .pdf » nomme un patient aussi sûrement que son dossier. On garde
    l'extension, qui dit la nature sans dire laquelle.
    """
    octets = getattr(piece, "octets", None)
    texte = getattr(piece, "texte", None)
    nom = str(getattr(piece, "nom", "") or "")
    corps = octets if octets is not None else texte
    out = {
        "genre": getattr(piece, "genre", ""),
        "origine": getattr(piece, "origine", ""),
        "taille": (len(octets) if octets is not None
                   else (len(texte) if texte else 0)),
        "extension": (Path(nom).suffix.lower() if nom else ""),
        "empreinte": empreinte(corps),
        "filtree": bool(getattr(piece, "filtree", False)),
    }
    if getattr(piece, "remplace", ""):
        out["remplace"] = piece.remplace
    if contenu:
        # LE MODE COMPLET, et il porte son nom : c'est la donnée elle-même.
        out["nom"] = nom
        if texte:
            out["texte"] = texte
    return out


def resume_appel(appel, *, contenu: bool = False) -> dict:
    """Un appel d'outil : son nom, et les CLÉS de ses arguments.

    Les clés disent ce qui a été fait — `courriel.envoyer{a, corps}` — sans dire
    à qui. Sous `contenu`, les valeurs suivent, sauf celles dont la clé sent le
    secret : celles-là ne s'écrivent sous aucun réglage.
    """
    args = getattr(appel, "arguments", None) or {}
    out = {"id": str(getattr(appel, "id", "")),
           "outil": str(getattr(appel, "nom", "")),
           "arguments": sorted(str(k) for k in args)}
    if contenu:
        out["valeurs"] = {str(k): (v if sans_secret(k) else "(masqué)")
                          for k, v in args.items()}
    return out


class JournalSession:
    """Un fichier par session, une ligne par fait, ajouté et jamais réécrit.

    **Append-only n'est pas une élégance : c'est la propriété qui fait la
    valeur.** Un journal qu'on peut réécrire ne prouve rien, et il ne prouve
    rien précisément le jour où l'on aurait besoin qu'il prouve quelque chose.

    Il ne lève jamais. Un journal qui fait tomber la séance qu'il observe est
    une panne ajoutée à un outil de diagnostic — et l'on finirait par le
    décocher, ce qui est la seule façon sûre de n'avoir aucune trace.
    """

    def __init__(self, dossier, *, contenu: bool = False, horloge=None,
                 journal: Optional[logging.Logger] = None):
        self.dossier = Path(dossier)
        self.contenu = bool(contenu)
        self._horloge = horloge or _maintenant
        self.journal = journal or logger
        self._chemin: Optional[Path] = None
        self._verrou = threading.Lock()
        self.lignes = 0
        self.motif_muet = ""

    # ------------------------------------------------------------------
    @property
    def ouvert(self) -> bool:
        return self._chemin is not None

    @property
    def chemin(self) -> Optional[Path]:
        return self._chemin

    def ouvrir(self, cerveau: str = "",
               angles: Optional[dict] = None) -> Optional[Path]:
        """Commence une session. Rend le fichier, ou `None` s'il n'a pas pu.

        `None` n'est pas une panne : c'est une réponse. Le corps continue, et
        `motif_muet` dit pourquoi il n'y aura pas de trace — sans quoi l'absence
        de journal serait indiscernable d'une séance où rien ne s'est passé.
        """
        try:
            self.dossier.mkdir(parents=True, exist_ok=True)
            depart = self._horloge()
            self._chemin = self.dossier / f"session-{depart}.jsonl"
            self.motif_muet = ""
        except Exception as e:                                # noqa: BLE001
            self._chemin = None
            self.motif_muet = f"le dossier de journal est inutilisable : {e}"
            self.journal.warning("📓 %s", self.motif_muet)
            return None
        self.tracer("session", cerveau=cerveau, contenu=self.contenu,
                    couverture=couverture(cerveau, angles))
        return self._chemin

    def tracer(self, quoi: str, **champs) -> bool:
        """Ajoute une ligne. Rend `False` si elle n'a pas pu être écrite."""
        if self._chemin is None:
            return False
        ligne = {"v": VERSION, "t": self._horloge(), "quoi": quoi}
        ligne.update(champs)
        try:
            texte = json.dumps(ligne, ensure_ascii=False, default=str)
        except Exception as e:                                # noqa: BLE001
            # ON ÉCRIT QU'ON N'A PAS SU ÉCRIRE. Sauter la ligne en silence
            # ferait un journal qui a l'air complet et ne l'est pas — le seul
            # défaut qu'un journal n'a pas le droit d'avoir.
            texte = json.dumps({"v": VERSION, "t": self._horloge(),
                                "quoi": "illisible", "sur": quoi,
                                "motif": str(e)}, ensure_ascii=False)
        with self._verrou:
            try:
                with self._chemin.open("a", encoding="utf-8") as f:
                    f.write(texte + "\n")
                self.lignes += 1
                return True
            except Exception as e:                            # noqa: BLE001
                self.motif_muet = f"écriture impossible : {e}"
                self.journal.warning("📓 %s", self.motif_muet)
                return False

    # -- les faits qu'on sait nommer ------------------------------------
    def tour(self, tour, *, cerveau: str = "") -> bool:
        return self.tracer(
            "tour", cerveau=cerveau,
            texte=(tour.texte if self.contenu else ""),
            signes=len(tour.texte or ""),
            consigne=bool(getattr(tour, "consigne_systeme", "")),
            pieces=[resume_piece(p, contenu=self.contenu)
                    for p in (tour.pieces or ())])

    def appel(self, appel) -> bool:
        return self.tracer("appel", **resume_appel(appel, contenu=self.contenu))

    def resultat(self, ident: str, res) -> bool:
        return self.tracer(
            "resultat", id=str(ident), ok=bool(getattr(res, "ok", False)),
            motif=str(getattr(res, "motif", "") or ""),
            signes=len(getattr(res, "texte", "") or ""),
            texte=(getattr(res, "texte", "") if self.contenu else ""),
            pieces=[resume_piece(p, contenu=self.contenu)
                    for p in (getattr(res, "pieces", None) or ())])

    def refus(self, quoi: str, motif: str) -> bool:
        """Un refus est un FAIT du corps, et il se journalise comme le reste.

        C'est même le plus utile : « pourquoi cela n'est-il pas parti » est la
        question qu'on pose après coup, bien plus souvent que l'inverse.
        """
        return self.tracer("refus", sur=quoi, motif=motif)

    def fermer(self, motif: str = "") -> None:
        if self._chemin is not None:
            self.tracer("fin", motif=motif)
        self._chemin = None


def _maintenant() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y%m%d-%H%M%S")


# ============================================================================
# LA COUVERTURE — ce que ce journal NE VOIT PAS, nommé
# ============================================================================
# Un journal qui se tait sur ses angles morts laisse croire à un examen complet.
# Ces phrases sont donc écrites DANS le fichier, en tête de session : qui le
# relira dans six mois n'aura pas à retrouver ce commentaire.
#
# **ELLES VIENNENT DES MANIFESTES, PAS D'ICI — et c'est le point.** Le corps a
# tenu un temps la table des angles morts, indexée par identifiant de mod. Elle
# se lisait bien tant qu'on connaissait les trois connecteurs écrits ; un
# quatrième, ajouté sans y toucher, aurait produit un journal qui ne déclare
# AUCUN angle mort — c'est-à-dire exactement ce que le commentaire ci-dessus
# interdit, et sans que rien ne le signale. Un angle mort est d'ailleurs une
# propriété du moteur, que seul son connecteur connaît : le corps ne peut que
# la rapporter.
#
# Le silence est donc devenu BRUYANT : un mod qui ne déclare rien se voit
# imprimer qu'il n'a rien déclaré, plutôt que de laisser croire à une
# couverture entière.
NON_DECLARE = (
    "Le connecteur « {} » ne déclare aucun angle mort dans son manifeste. "
    "Cette absence n'est PAS une garantie de couverture complète : elle dit "
    "seulement que personne ne s'est prononcé.")

COMMUN = (
    "Ce journal est celui du CORPS : il dit ce que le corps a envoyé et "
    "décidé. Chaque connecteur ajoute par-dessus sa propre consigne et ses "
    "propres enveloppes, qui ne figurent pas ici.",
)


def couverture(cerveau: str = "", angles: Optional[dict] = None) -> dict:
    """Ce que le journal voit, et ce qu'il ne voit pas. Écrit dans le fichier.

    `angles` est ce que les mods DÉCLARENT — `{identifiant: [phrases]}`, tel
    que le registre l'a lu dans les manifestes. Le corps n'en tient plus la
    liste : il ne connaît aucun connecteur par son nom.

    Sans cerveau nommé, rend TOUS les angles morts déclarés : c'est ce qu'on
    veut à l'écran, quand personne n'est encore branché.
    """
    nom = str(cerveau or "").lower()
    declares = {str(c).lower(): [str(p) for p in (phrases or [])]
                for c, phrases in (angles or {}).items()}
    aveugle = list(COMMUN)
    if nom:
        # RIEN DE DÉCLARÉ SE DIT. C'est la moitié qui manquait : se taire ici
        # revenait à signer une couverture qu'on n'a pas vérifiée.
        aveugle += declares.get(nom) or [NON_DECLARE.format(nom)]
    else:
        for c, phrases in sorted(declares.items()):
            aveugle += [f"[{c}] {p}" for p in phrases]
    return {"voit": ["les tours envoyés par le corps",
                     "les appels d'outils et leurs résultats",
                     "les refus, et leur motif"],
            "ne_voit_pas": aveugle}


__all__ = ["JournalSession", "couverture", "empreinte", "resume_piece",
           "resume_appel", "sans_secret", "NON_DECLARE", "VERSION"]
