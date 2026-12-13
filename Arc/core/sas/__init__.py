#!/usr/bin/env python3
"""Le sas — ce qui REMONTE. § 4.4, § 5.

Point d'étranglement unique du sens montant, pour tout ce que le corps
transporte : les sources de l'utilisateur et les résultats des MCP, de rang
égal, par la même mécanique (§ 5.3).

Trois choses vivent ici, et une seule fois chacune :

  • **`niveau_effectif`** — la composition des trois étages. L'archive en
    offrait QUATRE versions concurrentes, dont trois perdaient `desactive` ;
    une seule décide désormais, et son ordre est écrit ;
  • **la traversée** — extraction, politique, outil, repli ;
  • **le repli par genre** quand aucun outil n'est branché (§ 5.2), parce que
    « pas d'outil » n'est ni un refus ni un succès.

Ce qui n'est PAS ici : la matérialisation sur disque. Le corps transporte des
octets ; c'est le connecteur qui matérialise, au dernier moment, si son
transport l'exige (§ 7.4).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from core import contrats as ct
from core.config import (ABSOLUE, AUTORISER, CONFIDENTIALISER, CRANS, DEFAUT,
                         DESACTIVE, IMPOSER, MODES_CONFIDENTIALITE,
                         POLITIQUES_GENERALES, PROPOSER)

logger = logging.getLogger("core.sas")

# Du plus STRICT au plus permissif. L'ordre est le cœur du fichier.
#
# `confidentialiser` est plus strict qu'`imposer`, et ce n'est pas une
# intuition : `imposer` pose une question dont une branche est « embarquer tel
# quel », donc le plancher n'était qu'une invitation à réfléchir.
# `confidentialiser` passe par l'OUTIL, sans branche pour l'éviter — c'est
# l'outil qui valide, modifie ou rejette.
_RANG_MODE = {
    DESACTIVE: 0,          # rien ne remonte
    CONFIDENTIALISER: 1,   # l'outil, obligatoire
    IMPOSER: 2,            # question sans échéance, trois branches
    PROPOSER: 3,           # question qui se valide seule après le délai
    AUTORISER: 4,          # passe
}

# Le cran est un PLANCHER : le résultat ne peut pas être plus permissif.
PLANCHER_CRAN = {"off": AUTORISER, "rgpd": IMPOSER, "sante": CONFIDENTIALISER}

# `proposer` se valide seul après ce délai, sur un défaut PROTECTEUR. Court, à
# dessein : un long délai transformerait `proposer` en « imposer lent »,
# c'est-à-dire supprimerait le mode.
DELAI_PROPOSER_S = 3.0

EMBARQUER, CONFIDENTIALISER_BRANCHE, REJETER = (
    "Embarquer", "Confidentialiser", "Rejeter")
BRANCHES = (EMBARQUER, CONFIDENTIALISER_BRANCHE, REJETER)


def _rang(mode: str) -> int:
    """Un mode illisible vaut le plus strict connu — invariant 1."""
    return _RANG_MODE.get(mode, _RANG_MODE[CONFIDENTIALISER])


def niveau_effectif(mode: str, politique: str, cran: str = "off") -> str:
    """Le mode qui décide vraiment. **Le seul endroit où cela se compose.**

    L'ordre, et sa subtilité :

      1. **`desactive` gagne sur tout.** Ni la politique absolue, ni le cran ne
         le relèvent — forcer le caviardage d'un type qu'on ne lit pas le
         ROUVRIRAIT ;
      2. la **politique absolue** passe devant les réglages particuliers ;
      3. le **cran** est un plancher ;
      4. le **mode particulier** du genre.

    `defaut` DÉLÈGUE à la politique générale : sans lui, une politique générale
    n'aurait rien sur quoi agir. **Et la politique générale NOMME le mode
    délégué** — `proposer`, `imposer`, `confidentialiser`… Elle valait
    « défaut » elle-même, ce qui ne voulait rien dire : elle est la racine, tout
    hérite d'elle, et l'on ne pouvait pas lire ce qu'elle produisait.
    """
    if mode not in MODES_CONFIDENTIALITE:
        logger.warning("🛡️  mode illisible « %s » → confidentialiser", mode)
        mode = CONFIDENTIALISER
    if politique not in POLITIQUES_GENERALES:
        # Illisible ⇒ le plus protecteur. `absolue` ne coupe rien — `desactive`
        # lui résiste — donc on peut se le permettre sans rien perdre.
        logger.warning("🛡️  politique illisible « %s » → absolue", politique)
        politique = ABSOLUE
    if cran not in CRANS:
        logger.warning("🛡️  cran illisible « %s » → sante", cran)
        cran = "sante"

    # 1. Il gagne sur tout, et c'est ce qui rend le réglage honnête.
    if mode == DESACTIVE:
        return DESACTIVE

    # 2. et 4. La politique EST le mode dont on hérite — sauf `absolue`, qui
    # n'hérite de rien : elle passe devant, y compris devant un genre réglé à
    # la main. C'est le seul cas où le réglage particulier est ignoré, et le
    # seul où l'écran n'a rien à signaler.
    if politique == ABSOLUE:
        effectif = CONFIDENTIALISER
    else:
        # Un genre réglé À LA MAIN garde son mode : la politique ne touche que
        # ce qui a dit « défaut ». C'est le piège du réglage — on croit avoir
        # tout couvert — et `types_hors_politique()` existe pour le nommer.
        effectif = politique if mode == DEFAUT else mode

    # 3. Le plancher.
    plancher = PLANCHER_CRAN[cran]
    if _rang(plancher) < _rang(effectif):
        effectif = plancher
    return effectif


def types_hors_politique(modes_par_genre: dict, politique: str) -> tuple[str, ...]:
    """Les genres que la politique générale ne touche PAS. § 4.4.

    À dire à l'écran : une politique générale n'agit que sur ce qui est resté
    sur « défaut ». Les genres réglés à la main gardent leur mode, et
    l'utilisateur croit avoir tout couvert.

    **`absolue` est la seule qui ne laisse rien derrière** : elle passe devant
    les réglages particuliers, donc il n'y a rien à signaler. Le test valait
    `politique != "confidentiel"` — une égalité, sur une liste qui vient de
    passer de trois valeurs à cinq : `proposer` et `imposer` héritent
    exactement de la même façon et n'auraient rien dit (invariant 11).
    """
    if politique == ABSOLUE or politique not in POLITIQUES_GENERALES:
        return ()
    return tuple(g for g, m in modes_par_genre.items()
                 if m in MODES_CONFIDENTIALITE and m != DEFAUT)


def relever_pour_ramassage(mode: str, ramassage: str) -> str:
    """Le ramassage `demander` est sur un AUTRE AXE, et il doit être entendu.

    « Demander avant de ramasser » et « autoriser ce qui a été ramassé » se
    composeraient en un embarquement silencieux : le plus permissif gagnerait
    alors que l'utilisateur a demandé qu'on lui pose la question. On relève à
    `imposer` — une question sans échéance, puisque c'est une question qu'il a
    réclamée. *(Piège réel, corrigé dans l'archive.)*
    """
    if ramassage == "demander" and _rang(mode) > _rang(IMPOSER):
        return IMPOSER
    return mode


# ============================================================================
# Le verdict
# ============================================================================
@dataclass
class Verdict:
    """Ce que le sas a décidé d'une pièce, et pourquoi."""
    piece: Optional[ct.Piece] = None
    mode: str = ""
    caviardee: bool = False
    motif: str = ""
    # Vrai quand rien ne remonte parce que c'est RÉGLÉ ainsi, et non parce que
    # quelque chose a échoué. Un refus n'est pas une panne (invariant 3), et le
    # LLM doit pouvoir faire la différence.
    decide: bool = False

    @property
    def retenue(self) -> bool:
        return self.piece is not None

    def pour_le_modele(self) -> str:
        """Ce qu'on dit au LLM quand la pièce ne passe pas (invariant 4)."""
        if self.retenue:
            return ""
        if self.decide:
            return f"non transmis — {self.motif}"
        return f"non transmis — {self.motif}" if self.motif else "non transmis"


# ============================================================================
# Le sas
# ============================================================================
class Sas:
    """Tout ce qui remonte passe par là. Une seule fois, au même endroit."""

    def __init__(self, cfg, *,
                 confidentialiser: Optional[Callable] = None,
                 questionner: Optional[Callable] = None,
                 extraire: Optional[Callable] = None,
                 filtre_mecanique: Optional[Callable] = None,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        # `confidentialiser(genre, contenu)` → contenu | None | SANS_OUTIL
        self._outil = confidentialiser
        # `questionner(genre, apercu, branches, defaut, delai, origine)` → str|None
        self._question = questionner
        # `extraire(piece)` → str | None — le texte d'un fichier, s'il en a un
        self._extraire = extraire
        # `filtre_mecanique(texte)` → texte — le repli du genre `texte` (§ 5.2)
        self._mecanique = filtre_mecanique
        self.journal = journal or logger

    # -- la politique --------------------------------------------------------
    def mode_du_genre(self, genre: str, espace: str = "", ident: str = "") -> str:
        """Le mode réglé pour ce genre, chez ce producteur.

        Deux tables se règlent — les types du presse-papier dans l'onglet
        Poste, les genres de chaque MCP dans son bloc — mais **une seule
        mécanique de résolution** (§ 5.3).
        """
        if espace and ident:
            brut = self.cfg.politique(espace, ident, genre)
        else:
            brut = (self.cfg.lire(f"core.presse.{genre}.mode", DEFAUT)
                    if genre in ct.GENRES else DEFAUT)
        return brut if brut in MODES_CONFIDENTIALITE else CONFIDENTIALISER

    def niveau(self, genre: str, espace: str = "", ident: str = "") -> str:
        return niveau_effectif(
            self.mode_du_genre(genre, espace, ident),
            self.cfg.lire("core.politique_generale", DEFAUT),
            self.cfg.lire("core.cran", "off"))

    # -- la traversée --------------------------------------------------------
    def traverser(self, piece: ct.Piece, *, espace: str = "", ident: str = "",
                  origine: str = "", ramassage: str = "") -> Verdict:
        """Fait passer UNE pièce. Rend un verdict, jamais une exception.

        `ramassage` est l'axe du § 4.5 — QUAND le veilleur lit. Il entre ici
        et non chez l'appelant, parce que sa composition avec le mode est une
        composition, et que toutes les compositions vivent dans ce fichier. Le
        laisser dehors ferait un second endroit où l'on décide de ce qui passe.
        """
        genre_entre = piece.genre
        piece = self._extraire_si_lisible(piece)
        genre = piece.genre
        mode = self.niveau(genre, espace, ident)
        if ramassage:
            releve = relever_pour_ramassage(mode, ramassage)
            if releve != mode:
                self.journal.info(
                    "🛡️  ramassage « %s » : on relève « %s » à « %s » — une "
                    "question réclamée ne se compose pas en silence",
                    ramassage, mode, releve)
                mode = releve

        if genre != genre_entre:
            # **Convertir ne desserre JAMAIS** — § 5.1. Le plus strict des deux
            # modes s'applique : celui du genre d'origine et celui du genre
            # d'arrivée.
            #
            # Sans cette ligne, quelqu'un qui a serré `fichier` sur `imposer`
            # — précisément parce qu'il ne sait pas ce que contiennent les
            # fichiers — verrait un PDF remonter sans question dès lors que son
            # réglage `texte` est plus souple. La conversion améliore ce qu'on
            # peut FAIRE (le feutre devient possible) ; elle ne change pas ce
            # que l'utilisateur a demandé de SURVEILLER.
            avant = self.niveau(genre_entre, espace, ident)
            if _rang(avant) < _rang(mode):
                self.journal.info(
                    "🛡️  %s → %s : on garde le mode le plus strict (« %s » "
                    "plutôt que « %s ») — convertir ne desserre pas",
                    genre_entre, genre, avant, mode)
                mode = avant

        if mode == DESACTIVE:
            # Une DÉCISION, pas une panne : « ce genre ne remonte pas » se
            # respecte, et le LLM ne doit pas réessayer.
            return Verdict(None, mode, motif=f"le genre « {genre} » ne remonte "
                                             "pas, c'est réglé ainsi",
                           decide=True)

        if mode == AUTORISER:
            return Verdict(piece, mode)

        if mode == CONFIDENTIALISER:
            return self._par_outil(piece, mode)

        # imposer / proposer : la question à trois branches.
        return self._par_question(piece, mode, origine or piece.origine)

    def _extraire_si_lisible(self, piece: ct.Piece) -> ct.Piece:
        """Un fichier dont on SAIT lire le texte DEVIENT du texte — § 5.1.

        C'est ce qui rend la justification du genre `fichier` enfin vraie. Elle
        était fausse : le corps extrayait déjà le texte des fichiers déposés et
        le filtrait, tout en disant « personne n'a vu son contenu ».
        """
        if piece.genre != ct.FICHIER or self._extraire is None:
            return piece
        try:
            texte = self._extraire(piece)
        except Exception as e:                            # noqa: BLE001
            self.journal.info("🛡️  extraction impossible (%s) : reste un "
                              "fichier", e)
            return piece
        if not texte:
            return piece
        return ct.Piece(genre=ct.TEXTE, nom=piece.nom, texte=texte,
                        origine=piece.origine or "depot",
                        identifiant=piece.identifiant,
                        preambule=piece.preambule or
                        f"texte extrait de « {piece.nom} »")

    def _par_outil(self, piece: ct.Piece, mode: str) -> Verdict:
        contenu = piece.texte if piece.genre == ct.TEXTE else \
            (piece.octets if piece.octets is not None else piece.chemin)
        rendu = ct.SANS_OUTIL if self._outil is None else \
            self._appeler_outil(piece.genre, contenu)

        if rendu is ct.SANS_OUTIL:
            return self._repli(piece, mode)
        if rendu is None:
            return Verdict(None, mode, motif="rejeté à l'outil de "
                                             "confidentialité", decide=True)
        # `caviardee` dit ce qui S'EST PASSÉ, pas par où c'est passé. Une
        # confirmation de fichier rend le contenu tel quel : l'annoncer
        # « caviardée » ferait croire à une protection qui n'a pas eu lieu, et
        # c'est exactement le genre de petit mensonge qui décrédibilise le
        # reste du journal.
        return Verdict(self._rejouer(piece, rendu), mode,
                       caviardee=(rendu != contenu))

    def _appeler_outil(self, genre: str, contenu) -> Any:
        try:
            return self._outil(genre, contenu)
        except Exception as e:                            # noqa: BLE001
            # Une PANNE de l'outil n'est pas un REFUS : l'une se répare,
            # l'autre se respecte. On la traite comme « aucun outil », donc on
            # applique le repli du genre plutôt que d'inventer un verdict.
            self.journal.warning("🛡️  l'outil de confidentialité a échoué "
                                 "(%s) — on applique le repli", e)
            return ct.SANS_OUTIL

    def _repli(self, piece: ct.Piece, mode: str) -> Verdict:
        """Aucun outil branché — § 5.2. Le repli est PAR GENRE."""
        if piece.genre == ct.TEXTE:
            if self._mecanique is None:
                return Verdict(None, mode, motif="aucun filtre de texte "
                                                 "disponible", decide=False)
            filtre = self._mecanique(piece.texte or "")
            self.journal.info("🛡️  aucun outil : filtre mécanique appliqué, "
                              "et on le DIT")
            return Verdict(self._rejouer(piece, filtre), mode, caviardee=True,
                           motif="filtré mécaniquement, faute d'outil")
        # Image : le repli mécanique est SANS EFFET faute de modèle de vision.
        # Fichier : la confirmation était le seul contrôle qui existait.
        return Verdict(None, mode,
                       motif=f"aucun outil de confidentialité pour le genre "
                             f"« {piece.genre} » — rien ne part")

    def _par_question(self, piece: ct.Piece, mode: str,
                      origine: str) -> Verdict:
        outil_dispo = self._outil is not None
        branches = [EMBARQUER] + ([CONFIDENTIALISER_BRANCHE] if outil_dispo
                                  else []) + [REJETER]
        if mode == PROPOSER:
            # Le silence retient un défaut PROTECTEUR — la version caviardée
            # quand elle est offerte (§ 4.5). Ce n'est pas une entorse au
            # « le silence ne vaut jamais accord » : cette règle-là vaut pour
            # une AUTORISATION, pas pour un embarquement.
            defaut = CONFIDENTIALISER_BRANCHE if outil_dispo else REJETER
            delai = DELAI_PROPOSER_S
        else:
            # `imposer` : rien ne part tant qu'on n'a pas répondu.
            defaut, delai = None, None

        if self._question is None:
            # Pas de canal pour demander : on ne peut pas transformer une
            # question en accord.
            return Verdict(None, mode, motif="personne ne peut répondre à la "
                                             "question d'embarquement")

        choix = self._question(genre=piece.genre, apercu=_apercu(piece),
                               branches=branches, defaut=defaut, delai=delai,
                               origine=origine)
        if choix == EMBARQUER:
            return Verdict(piece, mode)
        if choix == CONFIDENTIALISER_BRANCHE:
            return self._par_outil(piece, mode)
        if choix == REJETER:
            return Verdict(None, mode, motif="rejeté par l'utilisateur",
                           decide=True)
        # None : interrompu ou expiré sans défaut. Ni accord, ni refus imputé
        # à l'utilisateur (invariant 9).
        return Verdict(None, mode, motif="sans réponse — rien n'a été transmis")

    @staticmethod
    def _rejouer(piece: ct.Piece, contenu) -> ct.Piece:
        """La pièce, avec son contenu remplacé par ce que l'outil a rendu."""
        if piece.genre == ct.TEXTE:
            return ct.Piece(genre=ct.TEXTE, nom=piece.nom, texte=str(contenu),
                            origine=piece.origine, identifiant=piece.identifiant,
                            preambule=piece.preambule)
        if isinstance(contenu, bytes):
            return ct.Piece(genre=piece.genre, nom=piece.nom, octets=contenu,
                            origine=piece.origine, identifiant=piece.identifiant,
                            preambule=piece.preambule)
        return ct.Piece(genre=piece.genre, nom=piece.nom, chemin=str(contenu),
                        origine=piece.origine, identifiant=piece.identifiant,
                        preambule=piece.preambule)


def _apercu(piece: ct.Piece, borne: int = 300) -> str:
    """CE QUE L'UTILISATEUR VA LIRE — § 2.3. Approuver ce qu'on ne comprend
    pas n'est pas approuver."""
    if piece.genre == ct.TEXTE:
        t = (piece.texte or "").strip()
        return t[:borne] + ("…" if len(t) > borne else "")
    taille = len(piece.octets) if piece.octets else 0
    quoi = piece.nom or piece.genre
    return f"{quoi} ({taille} octets)" if taille else quoi


__all__ = ["Sas", "Verdict", "niveau_effectif", "types_hors_politique",
           "relever_pour_ramassage", "PLANCHER_CRAN", "DELAI_PROPOSER_S",
           "EMBARQUER", "CONFIDENTIALISER_BRANCHE", "REJETER", "BRANCHES"]
