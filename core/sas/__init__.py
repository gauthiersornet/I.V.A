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
from typing import Any, Callable, Optional, Sequence

from core import contrats as ct
from core.config import (ABSOLUE, AUTORISER, CONFIDENTIALISER, CRANS, DEFAUT,
                         DESACTIVE, IMPOSER, MODES_CONFIDENTIALITE,
                         POLITIQUES_GENERALES, PROPOSER)
# LE DÉLAI SE LIT À UN SEUL ENDROIT. Le relire ici à la main ferait deux
# lectures du même réglage, donc deux occasions de diverger — et la seconde ne
# se verrait que par une question qui n'expire pas quand l'autre expire.
from core.porte import validation as vd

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

    def __post_init__(self):
        # UN VERDICT QUI PORTE UNE PIÈCE EST, PAR DÉFINITION, UNE PIÈCE QUI A
        # TRAVERSÉ. On pose la marque ICI et non aux trois endroits qui
        # retiennent : trois marquages, c'est trois occasions d'en oublier un,
        # et l'oubli ne se verrait que par une question de trop posée à
        # l'utilisateur — c'est-à-dire trop tard et trop loin de la cause.
        if self.piece is not None and not self.piece.filtree:
            try:
                object.__setattr__(self.piece, "filtree", True)
            except Exception:                                 # noqa: BLE001
                # Une pièce d'un autre type que le nôtre : on ne marque pas, et
                # le second passage reposera la question. C'est le comportement
                # d'avant — dégradé, jamais dangereux.
                pass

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

    def niveau(self, genre: str, espace: str = "", ident: str = "",
               droits: Sequence[str] = ()) -> str:
        """Le mode qui S'APPLIQUE, tout composé.

        `droits` est le grain le plus fin (§ 5.3) — ce sont les droits de
        l'outil appelé, et c'est bien le DROIT qui porte le grain : un outil
        déclare les siens, et c'est le droit qui déclare son genre au
        manifeste. Une case cochée pour l'un d'eux RELÈVE le mode à
        `confidentialiser`.

        **Elle ne l'abaisse jamais.** Un genre réglé sur `imposer` — plus
        strict — le reste. C'est la même règle que « convertir ne desserre
        jamais » quelques lignes plus bas, et volontairement la même : deux
        règles de composition dans un seul fichier finiraient par se
        contredire.

        **Il suffit d'UN droit coché.** Un outil qui en porte plusieurs remonte
        ce que chacun autorise ; exiger qu'ils soient tous cochés ferait qu'une
        case cochée ne protège pas, ce qui est exactement l'inverse de ce
        qu'elle promet à qui la coche.
        """
        mode = niveau_effectif(
            self.mode_du_genre(genre, espace, ident),
            self.cfg.lire("core.politique_generale", DEFAUT),
            self.cfg.lire("core.cran", "off"))
        if not (droits and espace and ident):
            return mode
        if _rang(mode) <= _rang(CONFIDENTIALISER):
            # Déjà aussi strict, ou plus : la case n'a rien à relever.
            return mode
        for droit in droits:
            try:
                coche = self.cfg.confidentialiser_outil(espace, ident, droit)
            except Exception:                                 # noqa: BLE001
                # Une configuration qu'on ne sait pas lire ne desserre rien.
                coche = True
            if coche:
                self.journal.info(
                    "🛡️  « %s » est coché pour %s.%s : on relève « %s » à "
                    "« %s »", droit, espace, ident, mode, CONFIDENTIALISER)
                return CONFIDENTIALISER
        return mode

    # -- la traversée --------------------------------------------------------
    def interrogerait(self, genre: str, espace: str = "",
                      ident: str = "", droits: Sequence[str] = ()) -> bool:
        """Ce genre, remontant d'ici, ferait-il poser une question ?

        C'est ce que la PORTE demande avant l'appel, pour offrir « masqué »
        dans la même fenêtre plutôt que d'ouvrir une seconde question quand le
        résultat revient.

        **Le sas répond, parce que c'est lui qui sait.** La composition d'un
        mode — la politique générale, le cran, le mode du genre, la conversion
        — vit dans `niveau_effectif`, et nulle part ailleurs. Rendre le MODE à
        la porte l'obligerait à savoir lesquels interrogent : une seconde copie
        de la règle, à côté de celle qui décide.

        Ne lève jamais : au doute, `False` — la porte n'offre alors rien, et
        l'on retombe sur la question d'aujourd'hui plutôt que de promettre un
        masquage qu'on ne saurait pas appliquer.
        """
        try:
            return self.niveau(genre, espace, ident, droits) in (IMPOSER,
                                                                 PROPOSER)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🛡️  mode indisponible pour « %s » : %s",
                               genre, e)
            return False

    def reglages_pour_confidentialiser(self, espace: str,
                                       ident: str) -> dict:
        """Les réglages à poser pour que TOUT ce que ce mod remonte soit masqué.

        `{chemin: valeur}`, prêt pour `Memoire.retenir` — donc réversible d'un
        clic et jamais écrit sur le disque sans « Enregistrer ».

        **Tous les genres, et c'est la demande telle qu'elle a été formulée :**
        « enregistrer une confidentialisation pour toute remontée d'infos,
        quelle qu'en soit la nature ». Masquer le texte en laissant passer les
        images serait une protection qu'on croit avoir.

        **Le sas répond, parce que c'est son vocabulaire.** `confidentialiser`
        est un mot de la grille de confidentialité ; la porte n'a pas à le
        connaître, et ce fichier ne peut de toute façon pas être importé par
        elle (`core.config` importe déjà `core.porte.validation`). Même raison
        que `interrogerait`.
        """
        return {f"{espace}.{ident}.politiques.{genre}": CONFIDENTIALISER
                for genre in ct.GENRES}

    def traverser(self, piece: ct.Piece, *, espace: str = "", ident: str = "",
                  ramassage: str = "",
                  accord: Optional[bool] = None,
                  droits: Sequence[str] = ()) -> Verdict:
        """Fait passer UNE pièce. Rend un verdict, jamais une exception.

        `ramassage` est l'axe du § 4.5 — QUAND le veilleur lit. Il entre ici
        et non chez l'appelant, parce que sa composition avec le mode est une
        composition, et que toutes les compositions vivent dans ce fichier. Le
        laisser dehors ferait un second endroit où l'on décide de ce qui passe.

        **UNE PIÈCE DÉJÀ FILTRÉE NE REPASSE PAS.** Une capture traverse deux
        fois sur le chemin normal — chez `Hote.capturer_ecran` d'abord, pour
        que le module ne voie jamais l'image brute, puis chez l'orchestrateur,
        qui filtre toute pièce de résultat. Les deux passages ont leur raison ;
        les deux QUESTIONS n'en ont qu'une. Sous `imposer`, l'utilisateur en
        recevait deux pour une seule image.

        On ne rouvre pas une décision prise par le même sas, sous la même
        politique, sur la même pièce. Redemander ne protège personne : cela use
        la patience de celui qui répond, jusqu'à ce qu'il réponde sans lire.

        **`accord` — LA MÊME RÈGLE, D'UN CRAN PLUS TÔT.** C'est la réponse déjà
        donnée à la porte, quand elle a demandé l'autorisation de l'appel :
        `False` = « le retour part tel quel », `True` = « le retour part
        masqué », `None` = personne n'a encore tranché, on demande comme avant.

        Le grief est le même que celui de la double traversée, pris un cran
        plus haut : une action de l'agent coûtait DEUX fenêtres — « autorises-tu
        cet appel ? », puis « autorises-tu ce résultat ? ». Un garde-fou
        sollicité vingt fois par séance finit par être cliqué sans être lu, et
        la sécurité réelle baisse à mesure que le nombre de questions monte.

        **Ce que `accord` ne peut PAS faire, et c'est tout l'argument.** Il est
        consulté À LA FIN, après `desactive`, après `autoriser`, après
        `confidentialiser` — donc après que `niveau_effectif` a composé la
        politique générale, le cran et le mode du genre. Un « oui, tel quel »
        donné à la porte ne rouvre pas un genre réglé `desactive`, ne défait
        pas une politique `absolue`, et ne dispense pas d'un `confidentialiser`
        imposé. Il ne remplace QUE la question à trois branches, c'est-à-dire
        exactement ce que l'utilisateur venait de trancher.
        """
        if getattr(piece, "filtree", False):
            return Verdict(piece, self.mode_du_genre(piece.genre, espace,
                                                     ident),
                           motif="déjà passée au sas")
        genre_entre = piece.genre
        piece = self._extraire_si_lisible(piece)
        genre = piece.genre
        mode = self.niveau(genre, espace, ident, droits)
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
            avant = self.niveau(genre_entre, espace, ident, droits)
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

        # imposer / proposer : la question à trois branches — sauf si elle a
        # DÉJÀ été posée à la porte, dans la même fenêtre que l'autorisation.
        #
        # On journalise, parce qu'un chemin qui saute une question doit se
        # lire : sans cette ligne, « pourquoi n'ai-je pas été consulté ? » n'a
        # aucune réponse dans le fil.
        if accord is not None:
            if accord:
                self.journal.info(
                    "🛡️  « %s » : masqué — tranché à l'autorisation, on ne "
                    "repose pas la question", genre)
                return self._par_outil(piece, mode)
            self.journal.info(
                "🛡️  « %s » : tel quel — tranché à l'autorisation, on ne "
                "repose pas la question", genre)
            return Verdict(piece, mode)

        #
        # ---- LA PROVENANCE VIENT DE LA PIÈCE, ET DE NULLE PART D'AUTRE -----
        #
        # Il y avait ici un paramètre `origine=` qui écrasait `piece.origine`.
        # Mesuré sur les CINQ appelants : tous passaient exactement ce que la
        # pièce disait déjà — « capture » sur des captures, « presse » sur du
        # presse-papier, et jusqu'à `origine=piece.origine` chez
        # l'orchestrateur. Deux façons de dire un seul fait, dont aucune n'était
        # jamais en désaccord avec l'autre — c'est-à-dire une divergence qui
        # n'attendait que le premier appelant distrait.
        #
        # **ET CE QUE `Piece.origine` DÉSIGNE EST LA PROVENANCE, rien d'autre.**
        # Ce n'est pas une ligne de la grille de confidentialité : celle-là a
        # son propre vocabulaire, fermé, et se lit chez la porte à partir du
        # méta déclaré par l'OUTIL (`porte.py` → `vd.origine_de`). Confondre
        # les deux est ce qui m'a fait conclure à tort qu'un réglage ne
        # s'appliquait pas.
        return self._par_question(piece, mode)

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
                        remplace=piece.remplace,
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

    def traverser_ensemble(self, pieces, *, espace: str = "", ident: str = "",
                           accord: Optional[bool] = None,
                           droits: Sequence[str] = ()) -> list:
        """Les pièces d'UNE action, et UNE question pour toutes. Rend un
        verdict par pièce, dans l'ordre.

        Demandé en ces mots, le 23 septembre 2026 : « l'embarquement doit
        concerner les 3 écrans à la fois … il faut intelligemment demander à
        l'utilisateur d'arbitrer une fois pour plusieurs choses, sinon il n'en
        finit pas et va arbitrer à la serpe et laisser passer des énormités ».
        Trois écrans faisaient trois questions à trois branches, l'une derrière
        l'autre, et l'on répondait à la troisième ce qu'on avait répondu à la
        première sans plus la lire.

        Ce qui change, et rien d'autre : quand PLUSIEURS pièces de la même
        action feraient chacune poser la question, on la pose UNE fois, avec
        les trois noms dans l'aperçu, et la réponse vaut pour toutes —
        « Embarquer » les laisse partir telles quelles, « Confidentialiser »
        ouvre le feutre pièce PAR pièce (c'est lui qui arbitre écran par
        écran), « Rejeter » n'en transmet aucune. Tout le reste passe par
        `traverser`, pièce par pièce, comme avant : `desactive`,
        `autoriser`, `confidentialiser`, une pièce déjà filtrée, ou une
        réponse déjà donnée à la porte (`accord`).
        """
        pieces = list(pieces or ())
        if accord is not None or len(pieces) < 2:
            return [self.traverser(p, espace=espace, ident=ident,
                                   accord=accord, droits=droits)
                    for p in pieces]
        modes = {}
        for p in pieces:
            if getattr(p, "filtree", False):
                continue
            try:
                m = self.niveau(p.genre, espace, ident, droits)
            except Exception:                                 # noqa: BLE001
                continue
            if m in (IMPOSER, PROPOSER):
                modes[id(p)] = m
        if len(modes) < 2:
            return [self.traverser(p, espace=espace, ident=ident,
                                   accord=accord, droits=droits)
                    for p in pieces]
        # LE PLUS STRICT DES DEUX MODES DÉCIDE DU DÉFAUT ET DU DÉLAI : un
        # « imposer » parmi les pièces ne se dilue pas dans les « proposer ».
        mode = IMPOSER if IMPOSER in modes.values() else PROPOSER
        groupe = [p for p in pieces if id(p) in modes]
        genres = {p.genre for p in groupe}
        genre = next(iter(genres)) if len(genres) == 1 else "pièces"
        apercu = (f"{len(groupe)} {genre}(s) de la même action — "
                  + " · ".join(_apercu(p, borne=80) for p in groupe))
        self.journal.info("🛡️  %d pièces d'une même action : UNE question "
                          "pour toutes, pas %d", len(groupe), len(groupe))
        choix = self._poser_embarquement(genre, apercu, mode,
                                         groupe[0].origine)
        if choix == REJETER:
            rejet = Verdict(None, mode, motif="rejeté par l'utilisateur",
                            decide=True)
            return [rejet if id(p) in modes
                    else self.traverser(p, espace=espace, ident=ident,
                                        droits=droits)
                    for p in pieces]
        if choix is None:
            sans = Verdict(None, mode,
                           motif="sans réponse — rien n'a été transmis")
            return [sans if id(p) in modes
                    else self.traverser(p, espace=espace, ident=ident,
                                        droits=droits)
                    for p in pieces]
        # « Embarquer » ou « Confidentialiser » : la réponse devient l'ACCORD
        # de chaque pièce, et `traverser` fait le reste — le feutre s'ouvre
        # alors pièce par pièce, sans reposer la question.
        accord_groupe = choix == CONFIDENTIALISER_BRANCHE
        return [self.traverser(p, espace=espace, ident=ident,
                               accord=accord_groupe if id(p) in modes else None,
                               droits=droits)
                for p in pieces]

    def _poser_embarquement(self, genre: str, apercu: str, mode: str,
                            provenance: str = ""):
        """La question à trois branches, telle qu'elle se pose — pour une
        pièce ou pour un ensemble. Rend la branche, ou `None`."""
        outil_dispo = self._outil is not None
        branches = [EMBARQUER] + ([CONFIDENTIALISER_BRANCHE] if outil_dispo
                                  else []) + [REJETER]
        if mode == PROPOSER:
            defaut, delai = EMBARQUER, DELAI_PROPOSER_S
        else:
            defaut, delai = REJETER, vd.delai_de(self.cfg) * 2.0
        if self._question is None:
            return None
        return self._question(genre=genre, apercu=apercu, branches=branches,
                              defaut=defaut, delai=delai,
                              provenance=provenance)

    def _par_question(self, piece: ct.Piece, mode: str) -> Verdict:
        outil_dispo = self._outil is not None
        branches = [EMBARQUER] + ([CONFIDENTIALISER_BRANCHE] if outil_dispo
                                  else []) + [REJETER]
        if mode == PROPOSER:
            # PROPOSER OFFRE, IL NE RETIENT PAS. Le silence EMBARQUE.
            #
            # Le défaut était protecteur — la version caviardée, ou le rejet.
            # C'était confondre `proposer` avec un `imposer` pressé : quelqu'un
            # qui règle « proposer » dit qu'il veut voir passer, avec le feutre
            # À PORTÉE ; pas que son silence doive caviarder à sa place. Les
            # deux modes existent justement pour n'être pas le même.
            #
            # Le mode strict n'a pas bougé d'un pouce : qui veut que le silence
            # protège règle `imposer`, et c'est ce qu'il obtient — refus.
            defaut = EMBARQUER
            delai = DELAI_PROPOSER_S
        else:
            # IMPOSER ATTEND, MAIS PAS ÉTERNELLEMENT — ET IL REFUSE.
            #
            # Il ne portait ni défaut ni délai. Deux conséquences : la bulle
            # n'affichait AUCUN compte à rebours — relevé en séance, « tes
            # notifs n'ont pas de timeout » — et l'échéance de dernier ressort
            # rendait `None`, c'est-à-dire « personne n'a répondu », un état
            # qu'il fallait interpréter. On le dit maintenant : c'est un REFUS.
            #
            # Le délai est le DOUBLE de celui d'une question ordinaire, et
            # c'est dérivé, pas inventé : une autorisation demande de trancher
            # sur un droit qu'on nomme ; un embarquement demande d'EXAMINER ce
            # qu'on s'apprête à envoyer — une image, un extrait. Lire prend
            # plus longtemps que décider.
            defaut = REJETER
            delai = vd.delai_de(self.cfg) * 2.0

        if self._question is None:
            # Pas de canal pour demander : on ne peut pas transformer une
            # question en accord.
            return Verdict(None, mode, motif="personne ne peut répondre à la "
                                             "question d'embarquement")

        choix = self._question(genre=piece.genre, apercu=_apercu(piece),
                               branches=branches, defaut=defaut, delai=delai,
                               provenance=piece.origine)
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
                            remplace=piece.remplace,
                            preambule=piece.preambule)
        if isinstance(contenu, bytes):
            return ct.Piece(genre=piece.genre, nom=piece.nom, octets=contenu,
                            origine=piece.origine, identifiant=piece.identifiant,
                            remplace=piece.remplace,
                            preambule=piece.preambule)
        return ct.Piece(genre=piece.genre, nom=piece.nom, chemin=str(contenu),
                        origine=piece.origine, identifiant=piece.identifiant,
                        remplace=piece.remplace,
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
