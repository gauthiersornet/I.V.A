#!/usr/bin/env python3
"""
Pièces et cerveau abstrait — ce qui monte vers le principal, et par quel canal.

Étage 4 du plan, § F de la doctrine. Deux notions, et le reste en découle.

**La Pièce** est l'unité de contexte normalisée. Bouton 📥, raccourci,
glisser-déposer, décision du micro-LLM, collage attendu : tous produisent des
Pièces dans la MÊME file, vidée au même endroit, avec les mêmes filtres. Il n'y
a pas deux chemins à tenir d'accord (§ F.6). Et une Pièce n'existe qu'APRÈS les
filtres : le régime de confidentialité s'applique à sa création, pas à sa
matérialisation — en aval, plus aucun composant n'a à se demander si c'est
propre.

**Le cerveau** est derrière une abstraction parce que chaque backend sait des
choses différentes : Copilot téléverse, Claude agentique lit le disque, un GGUF
ne voit rien sans mmproj. Ni le micro-LLM ni l'interface ne savent *comment* un
backend intègre — ils produisent des Pièces, point.

Le mode de défaillance qu'on refuse : l'abandon silencieux. `integrer_contexte`
REND ce qu'il n'a pas su matérialiser, la file le garde, le badge ne bouge pas,
et une annonce le dit à voix haute. L'utilisateur ne doit jamais croire son
écran parti avec sa question (§ F.5).
"""

import logging
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from micro_socle import GENRES_PIECE, Piece

logger = logging.getLogger("micro_cerveau")

# Ce qu'un backend peut savoir recevoir. Volontairement calqué sur les genres
# de Pièce : la question « sait-il faire ? » se pose pièce par pièce.
CANAUX = GENRES_PIECE

# Deux agents en série, c'est deux fois le risque de faire la même chose. Ce
# préambule est la frontière : il dit au grand modèle ce qui A DÉJÀ été fait
# localement. Il devient un attribut de la Pièce (§ F.4) plutôt qu'une
# constante du pipeline, mais il n'est concaténé QU'UNE FOIS en tête du bloc.
PREAMBULE = (
    "--- Éléments déjà récupérés sur le poste de l'utilisateur ---\n"
    "Ils ont été collectés et filtrés localement AVANT cet envoi. "
    "Utilise-les tels quels : n'ouvre pas les fichiers correspondants, ne "
    "relance pas de recherche pour les retrouver, ne redemande pas leur "
    "contenu.\n\n")


# ----------------------------------------------------------------------------
# La file unique (§ F.6) et le panier de processus (§ K.1)
# ----------------------------------------------------------------------------
def horodate() -> str:
    return time.strftime("%H:%M:%S")


def piece_texte(contenu: str, origine: str, preambule: str = PREAMBULE) -> Piece:
    """Fabrique une Pièce texte. Le contenu est DÉJÀ filtré, par contrat."""
    return Piece(genre="texte", origine=origine, horodatage=horodate(),
                 contenu=contenu, preambule=preambule)


def piece_fichier(chemin, origine: str, genre: str = "document",
                  preambule: str = PREAMBULE) -> Piece:
    """Fabrique une Pièce image ou document. Le fichier est DÉJÀ filtré."""
    return Piece(genre=genre, origine=origine, horodatage=horodate(),
                 chemin=str(chemin), preambule=preambule)


class FilePieces:
    """La file du badge 📥 — un seul point de convergence, un seul verrou.

    Un point d'entrée unique, et donc un seul verrou à tenir : sans cela,
    chaque nouvel outil qui joint quelque chose serait une occasion d'oublier
    la protection, sur une file remplie depuis plusieurs fils.

    Les poignées (§ H.2) sont attribuées ICI, à l'entrée : c'est la file qui
    sait ce qu'elle contient, donc c'est elle qui nomme. La grammaire de
    l'appel suivant énumère ces noms-là, et rien d'autre.
    """

    def __init__(self):
        self._verrou = threading.Lock()
        self._pieces: List[Piece] = []
        self._compteur = 0

    def _nommer(self, piece: Piece) -> str:
        self._compteur += 1
        base = f"{piece.origine}_{piece.genre}"
        return f"{base}_{self._compteur}"

    def ajouter(self, piece: Piece) -> Piece:
        """Entre une Pièce et rend celle qui a été rangée (poignée comprise)."""
        with self._verrou:
            if not piece.poignee:
                piece = replace(piece, poignee=self._nommer(piece))
            self._pieces.append(piece)
            return piece

    def poignees(self) -> Tuple[str, ...]:
        """Ce que la grammaire du prochain appel a le droit d'énumérer."""
        with self._verrou:
            return tuple(p.poignee for p in self._pieces)

    def par_poignee(self, poignee: str) -> Optional[Piece]:
        with self._verrou:
            for p in self._pieces:
                if p.poignee == poignee:
                    return p
        return None

    def prelever(self) -> Tuple[Piece, ...]:
        """Vide la file ATOMIQUEMENT et rend ce qu'elle contenait.

        Échanger la liste sous verrou, plutôt que la parcourir puis l'effacer :
        entre les deux, un fil peut ajouter, et l'élément serait perdu sans que
        personne ne le sache.
        """
        with self._verrou:
            pieces, self._pieces = self._pieces, []
            return tuple(pieces)

    def rendre(self, pieces: Iterable[Piece]):
        """Remet en tête ce que le cerveau n'a pas su prendre (§ F.5).

        En tête, pas en queue : ces pièces attendaient déjà, elles ne doivent
        pas passer derrière ce qui est arrivé entre-temps.
        """
        pieces = list(pieces)
        if not pieces:
            return
        with self._verrou:
            self._pieces = pieces + self._pieces

    def en_attente(self) -> int:
        with self._verrou:
            return len(self._pieces)

    def oublier(self) -> int:
        with self._verrou:
            n, self._pieces = len(self._pieces), []
            return n


class Panier(FilePieces):
    """Le panier d'un processus (§ K.1) — distinct de la file du badge.

    Un processus accumule ses propres Pièces en cours de route ; elles partent
    au nœud de relais, pas avec la prochaine phrase de l'utilisateur. Confondre
    les deux ferait voyager un instantané d'interface avec une question sans
    rapport, et jeter le panier à l'abandon jetterait la file du badge avec.
    """

    def __init__(self, processus_id: str):
        super().__init__()
        self.processus_id = processus_id

    def _nommer(self, piece: Piece) -> str:
        self._compteur += 1
        return f"{self.processus_id}_{piece.genre}_{self._compteur}"


# ----------------------------------------------------------------------------
# Le contrat du cerveau (§ F.3)
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Integration:
    """Ce qu'une intégration produit — y compris ce qu'elle a échoué à faire."""
    prefixe: str = ""                    # bloc à coller AVANT la demande
    rendues: Tuple[Piece, ...] = ()      # non matérialisées : à remettre en file
    annonces: Tuple[str, ...] = ()       # à dire à voix haute (§ F.5)
    televersees: Tuple[str, ...] = ()    # chemins réellement confiés au backend

    @property
    def complete(self) -> bool:
        return not self.rendues


class CerveauVocal(ABC):
    """Ce que tout backend doit savoir dire de lui-même, et savoir faire.

    Deux méthodes, et la première existe pour que la seconde échoue rarement :
    connaître les capacités AVANT l'appel permet au micro-LLM de ne même pas
    proposer de joindre une image à un cerveau qui ne verra rien — la grammaire
    de la règle intersecte outils autorisés et capacités du backend (§ F.5).
    """

    nom = "cerveau"

    @abstractmethod
    def capacites(self) -> set:
        """{"texte"} au minimum ; + "image", "document" selon le backend."""

    def sait(self, genre: str) -> bool:
        return genre in self.capacites()

    def integrer_contexte(self, pieces: Sequence[Piece]) -> Integration:
        """Matérialise les pièces AVANT le prompt du tour.

        Squelette commun : on trie ce qui passe et ce qui ne passe pas, on
        concatène le préambule UNE SEULE FOIS en tête, et on laisse le backend
        décider du canal des fichiers. Aucune sous-classe n'a à réécrire la
        politique de refus — c'est ce qui garantit qu'aucune n'oubliera de
        rendre ce qu'elle n'a pas pris.
        """
        prises, rendues, annonces = [], [], []
        for p in pieces:
            (prises if self.sait(p.genre) else rendues).append(p)
        for p in rendues:
            annonces.append(self._annonce_refus(p))
            logger.warning("📎 %s : le cerveau « %s » ne sait pas recevoir de "
                           "%s — pièce conservée en file",
                           p.poignee or p.origine, self.nom, p.genre)

        textes = [p for p in prises if p.genre == "texte"]
        fichiers = [p for p in prises if p.genre != "texte"]
        blocs = [f"[{p.origine}] {p.contenu}" for p in textes]
        suite, televersees, refus = self._materialiser(fichiers)
        blocs += suite
        for p in refus:
            rendues.append(p)
            annonces.append(self._annonce_refus(p))

        prefixe = ""
        if blocs:
            preambule = next((p.preambule for p in prises if p.preambule),
                             PREAMBULE)
            prefixe = preambule + "\n\n".join(blocs)
        return Integration(prefixe=prefixe, rendues=tuple(rendues),
                           annonces=tuple(annonces),
                           televersees=tuple(televersees))

    def _materialiser(self, fichiers: Sequence[Piece]):
        """(blocs de texte, chemins téléversés, pièces refusées).

        Par défaut : rien ne passe. Une sous-classe qui oublie de l'écrire
        refuse proprement au lieu de perdre en silence.
        """
        return [], [], list(fichiers)

    def _annonce_refus(self, p: Piece) -> str:
        quoi = {"image": "l'image", "document": "le document"}.get(
            p.genre, "le contenu")
        return (f"Je ne peux pas transmettre {quoi} à ce cerveau — "
                f"{self._raison_refus()}.")

    def _raison_refus(self) -> str:
        return "il ne sait pas le recevoir"


class CerveauAucun(CerveauVocal):
    """Aucun cerveau : rien ne part, et on le dit (§ F.4, dernière ligne)."""

    nom = "aucun"

    def capacites(self) -> set:
        return set()

    def _raison_refus(self) -> str:
        return "aucun cerveau vocal n'est configuré"


class CerveauCopilot(CerveauVocal):
    """Copilot piloté dans Edge : il sait TÉLÉVERSER (`queue_files`).

    C'est le seul backend dont le canal de fichiers est un vrai téléversement.
    Le texte, lui, entre par la zone de saisie comme pré-prompt.
    """

    nom = "copilot"

    def __init__(self, llm):
        self.llm = llm

    def capacites(self) -> set:
        if not hasattr(self.llm, "queue_files"):
            return {"texte"}
        return {"texte", "image", "document"}

    def _materialiser(self, fichiers):
        if not fichiers:
            return [], [], []
        chemins = [p.chemin for p in fichiers if p.chemin]
        self.llm.queue_files(chemins)
        noms = ", ".join(Path(c).name for c in chemins)
        logger.info("📎 %d pièce(s) téléversée(s) : %s", len(chemins), noms)
        # Le prompt ANNONCE la pièce sans exposer le chemin : le fichier est
        # déjà parti par son canal, répéter son emplacement n'ajoute rien et
        # divulgue l'arborescence du poste.
        return ([f"Pièce jointe téléversée : {Path(c).name}" for c in chemins],
                chemins, [])


class CerveauClaude(CerveauVocal):
    """Claude via l'Agent SDK : il lit le disque, SI le mode agentique est là.

    Écart assumé avec le tableau § F.4, qui prête à Claude des pièces jointes
    natives : dans cette application, le canal réel est l'outil de lecture de
    fichiers du SDK. Sans mode agentique, Claude ne peut RIEN ouvrir — et le
    dire vaut mieux que promettre une pièce qui n'arrivera jamais.
    """

    nom = "claude"

    def __init__(self, agentique: bool = False):
        self.agentique = bool(agentique)

    def capacites(self) -> set:
        return {"texte", "image", "document"} if self.agentique else {"texte"}

    def _materialiser(self, fichiers):
        if not fichiers:
            return [], [], []
        chemins = [p.chemin for p in fichiers if p.chemin]
        logger.info("📎 %d fichier(s) signalé(s) par leur chemin", len(chemins))
        return (["Fichiers joints, à ouvrir avec l'outil de lecture :\n"
                 + "\n".join(f"- {c}" for c in chemins)], [], [])

    def _raison_refus(self) -> str:
        return ("le mode agentique est désactivé, il ne peut pas ouvrir de "
                "fichier ; active-le, ou choisis le régime « décrire »")


class CerveauLlamaCpp(CerveauVocal):
    """GGUF local : du texte toujours, des pixels seulement avec un mmproj."""

    nom = "llamacpp"

    def __init__(self, vision: bool = False):
        self.vision = bool(vision)

    def capacites(self) -> set:
        # Le document passe : c'est du texte extrait, pas un fichier binaire.
        caps = {"texte", "document"}
        if self.vision:
            caps.add("image")
        return caps

    def _materialiser(self, fichiers):
        blocs, pris, refus = [], [], []
        for p in fichiers:
            if p.genre == "image":
                # L'image part par le handler de vision du modèle, pas par le
                # prompt : on l'annonce et on laisse le chemin au backend.
                blocs.append(f"Image jointe : {Path(p.chemin).name}")
                pris.append(p.chemin)
                continue
            texte = _lire_texte(p.chemin)
            if texte is None:
                refus.append(p)
            else:
                blocs.append(f"[{p.origine}] {Path(p.chemin).name}\n{texte}")
        return blocs, pris, refus

    def _raison_refus(self) -> str:
        return "aucun projecteur de vision n'est chargé pour ce modèle"


class CerveauOpenAI(CerveauLlamaCpp):
    """Serveur compatible OpenAI : même partage, la vision dépend du serveur."""

    nom = "serveur"

    def __init__(self, multimodal: bool = False):
        super().__init__(vision=multimodal)

    def _raison_refus(self) -> str:
        return "le serveur déclaré n'est pas multimodal"


def _lire_texte(chemin, borne: int = 20000) -> Optional[str]:
    """Texte d'un document déjà filtré, ou None si on ne sait pas le lire."""
    try:
        import documents
        texte = documents.extract_text(str(chemin))
    except Exception as e:
        logger.debug("extraction de %s : %s", chemin, e)
        return None
    if not texte:
        return None
    return texte[:borne]


# ----------------------------------------------------------------------------
# Fabrique : du backend concret vers l'abstraction
# ----------------------------------------------------------------------------
def pour_backend(llm, cfg=None) -> CerveauVocal:
    """Enveloppe le cerveau du moteur dans son adaptateur.

    On interroge l'objet, pas la configuration : c'est ce qu'il SAIT FAIRE qui
    compte, et un réglage peut mentir sur un backend qui n'a pas démarré.
    """
    agentique = bool(getattr(cfg, "agent_mode", False))
    if llm is None:
        return CerveauAucun()
    if hasattr(llm, "queue_files"):
        return CerveauCopilot(llm)
    if type(llm).__name__ == "ClaudeLLM":
        return CerveauClaude(agentique)
    if type(llm).__name__ == "LocalChatLLM":
        vision = bool(getattr(llm, "vision", False))
        mode = getattr(llm, "mode", "python")
        return CerveauOpenAI(vision) if mode == "api" else CerveauLlamaCpp(vision)
    if type(llm).__name__ == "FakeLLM":
        return CerveauAucun()
    return CerveauClaude(agentique)
