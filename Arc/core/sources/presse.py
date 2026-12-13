#!/usr/bin/env python3
"""Le veilleur de presse-papier. § 4.5.

Le geste le plus fréquent de l'application : on copie, on parle, ça part.

**Le numéro de séquence porte tout le fichier.** Windows sait dire que le
presse-papier a changé sans qu'on lise ce qu'il contient — un entier qui
s'incrémente. C'est ce qui rend le mode `dernier` tenable sur un poste
sensible : tant que l'utilisateur n'a rien dit, **rien n'est lu**, et l'on sait
quand même s'il y aura quelque chose à lire. Un veilleur qui lirait pour
comparer aurait déjà tout lu.

Quatre politiques de ramassage, par type de contenu, et elles répondent à
**quand on lit** — pas à ce qu'il advient de ce qu'on a lu (§ 4.5) :

    jamais    on ne lit pas ce type, point.
    dernier   on ne lit QU'AU MOMENT où tu parles. Copier trois choses puis
              parler n'en envoie qu'une : le presse-papier est un état à une
              seule case, les deux premières n'existent plus. C'est le défaut,
              et c'est la propriété la plus forte — elle est gratuite.
    cumul     chaque changement est lu dès qu'il arrive et entre en file. Le
              badge en porte le compte, le retrait l'oublie. Prix réel : le
              presse-papier est lu à chaque changement, session ouverte.
    demander  à chaque changement, on propose d'embarquer CELUI-LÀ. La
              question porte toujours sur ce qu'on vient de faire, jamais sur
              « le précédent » — c'est ce qui la rend répondable sans effort.

Et la règle qui ferme la boucle : **le veilleur ne ramasse jamais un changement
que l'application vient de provoquer.** Sinon le collage que le modèle vient de
faire lui reviendrait au tour suivant comme s'il venait de l'utilisateur, et la
règle qui a produit le collage se relancerait sur son propre collage.

Les gestes Windows sont dans `Presse`, remplaçables au banc. Ce fichier-ci ne
s'éprouve qu'à cette condition : personne ne peut faire changer un vrai
presse-papier au bon moment dans un banc.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

from core import contrats as ct
from core import sas as sas_mod
from core.config import CUMUL, DEMANDER_RAMASSAGE, DERNIER, JAMAIS

logger = logging.getLogger("core.sources.presse")

# Assez court pour que « demander » porte sur ce qu'on vient de copier, assez
# long pour ne rien coûter : c'est la lecture d'un entier.
PERIODE_S = 0.4

CF_UNICODETEXT, CF_DIB, CF_HDROP = 13, 8, 15
ESSAIS, PAUSE_S = 6, 0.05


class Presse:
    """Les gestes sur le presse-papier de Windows.

    Séparé du `MCP/poste` qui en lit aussi : ce ne sont pas les mêmes métiers.
    Le mod lit du texte quand le modèle le demande ; le corps veille sur les
    trois types et marque ses propres écritures. Les fondre donnerait au mod le
    marquage, c'est-à-dire le moyen de se rendre invisible au veilleur.
    """

    def _ouvrir(self, u32) -> None:
        for _ in range(ESSAIS):
            if u32.OpenClipboard(None):
                return
            time.sleep(PAUSE_S)
        raise RuntimeError("une autre application tient le presse-papier")

    def sequence(self) -> int:
        """L'entier qui dit « ça a changé » SANS rien lire.

        `0` signifie « je ne sais pas » et non « rien n'a changé » : le
        veilleur ne conclut alors à aucun changement, ce qui est le repli
        prudent — mieux vaut ne pas ramasser que ramasser au hasard.
        """
        try:
            import ctypes
            return int(ctypes.windll.user32.GetClipboardSequenceNumber())
        except Exception as e:                                # noqa: BLE001
            logger.debug("📋 numéro de séquence illisible : %s", e)
            return 0

    def genre_disponible(self) -> str:
        """Le genre de ce que contient le presse-papier — SANS le lire.

        L'ordre n'est pas arbitraire : un fichier copié depuis l'explorateur
        expose aussi son nom en texte, et une image collée depuis un navigateur
        expose parfois du HTML. Le type le plus SPÉCIFIQUE gagne, sinon on
        ramasserait le nom d'un fichier en croyant ramasser le fichier — et la
        politique du genre `fichier`, éteinte par défaut, ne s'appliquerait pas.
        """
        try:
            import ctypes
            u32 = ctypes.windll.user32
            for fmt, genre in ((CF_HDROP, ct.FICHIER), (CF_DIB, ct.IMAGE),
                               (CF_UNICODETEXT, ct.TEXTE)):
                if u32.IsClipboardFormatAvailable(fmt):
                    return genre
        except Exception as e:                                # noqa: BLE001
            logger.debug("📋 formats illisibles : %s", e)
        return ""

    def ecrire(self, texte: str) -> None:
        """Remplace le contenu du presse-papier.

        Le tampon est alloué en `GMEM_MOVEABLE` et **on n'en reprend pas la
        propriété** : après `SetClipboardData`, il appartient au système. Le
        libérer nous-mêmes ferait coller n'importe quoi.
        """
        import ctypes
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        donnees = str(texte)
        octets = (len(donnees) + 1) * ctypes.sizeof(ctypes.c_wchar)
        self._ouvrir(u32)
        try:
            u32.EmptyClipboard()
            k32.GlobalAlloc.restype = ctypes.c_void_p
            tampon = k32.GlobalAlloc(0x0002, octets)          # GMEM_MOVEABLE
            if not tampon:
                raise RuntimeError("mémoire refusée par le système")
            k32.GlobalLock.restype = ctypes.c_void_p
            adresse = k32.GlobalLock(ctypes.c_void_p(tampon))
            ctypes.memmove(adresse, ctypes.create_unicode_buffer(donnees),
                           octets)
            k32.GlobalUnlock(ctypes.c_void_p(tampon))
            u32.SetClipboardData(CF_UNICODETEXT, ctypes.c_void_p(tampon))
        finally:
            u32.CloseClipboard()

    def lire(self, genre: str) -> Optional[ct.Piece]:
        """Le contenu, en RAM. `None` si rien d'utilisable."""
        try:
            if genre == ct.TEXTE:
                return self._texte()
            if genre == ct.IMAGE:
                return self._image()
            if genre == ct.FICHIER:
                return self._fichiers()
        except Exception as e:                                # noqa: BLE001
            logger.info("📋 lecture impossible : %s", e)
        return None

    # -- les trois lectures --------------------------------------------------
    def _texte(self) -> Optional[ct.Piece]:
        import ctypes
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        self._ouvrir(u32)
        try:
            poignee = u32.GetClipboardData(CF_UNICODETEXT)
            if not poignee:
                return None
            k32.GlobalLock.restype = ctypes.c_void_p
            adresse = k32.GlobalLock(ctypes.c_void_p(poignee))
            if not adresse:
                return None
            try:
                contenu = ctypes.c_wchar_p(adresse).value or ""
            finally:
                k32.GlobalUnlock(ctypes.c_void_p(poignee))
        finally:
            u32.CloseClipboard()
        if not contenu.strip():
            return None
        return ct.Piece(genre=ct.TEXTE, nom="presse-papier", texte=contenu,
                        origine="presse")

    def _image(self) -> Optional[ct.Piece]:
        """Le DIB du presse-papier, réencodé en PNG. Jamais un fichier.

        On reconstitue l'en-tête BMP que Windows n'inclut pas — le presse-papier
        porte le DIB sans ses quatorze octets de préambule, et Pillow attend un
        fichier BMP complet.
        """
        import ctypes
        import io
        try:
            from PIL import Image
        except ImportError:
            logger.warning("📋 image du presse-papier ignorée : Pillow n'est "
                           "pas installé")
            return None
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        self._ouvrir(u32)
        try:
            poignee = u32.GetClipboardData(CF_DIB)
            if not poignee:
                return None
            k32.GlobalSize.restype = ctypes.c_size_t
            k32.GlobalLock.restype = ctypes.c_void_p
            taille = int(k32.GlobalSize(ctypes.c_void_p(poignee)))
            adresse = k32.GlobalLock(ctypes.c_void_p(poignee))
            if not adresse or taille <= 0:
                return None
            try:
                dib = ctypes.string_at(adresse, taille)
            finally:
                k32.GlobalUnlock(ctypes.c_void_p(poignee))
        finally:
            u32.CloseClipboard()

        entete_taille = int.from_bytes(dib[:4], "little") or 40
        decalage = 14 + entete_taille
        bmp = (b"BM" + (14 + len(dib)).to_bytes(4, "little") + b"\0\0\0\0"
               + decalage.to_bytes(4, "little") + dib)
        try:
            img = Image.open(io.BytesIO(bmp))
            tampon = io.BytesIO()
            img.convert("RGB").save(tampon, format="PNG")
        except Exception as e:                                # noqa: BLE001
            logger.info("📋 image du presse-papier illisible : %s", e)
            return None
        octets = tampon.getvalue()
        if not octets:
            return None
        return ct.Piece(genre=ct.IMAGE, nom="presse-papier.png",
                        octets=octets, origine="presse")

    def _fichiers(self) -> Optional[ct.Piece]:
        """Le PREMIER fichier copié. Son chemin, pas son contenu.

        C'est l'unique pièce du corps qui voyage par `chemin` : on ne charge
        pas en mémoire un fichier dont on ignore la taille avant que le sas
        n'ait dit s'il a le droit de partir.
        """
        import ctypes
        u32, s32 = ctypes.windll.user32, ctypes.windll.shell32
        self._ouvrir(u32)
        try:
            poignee = u32.GetClipboardData(CF_HDROP)
            if not poignee:
                return None
            combien = s32.DragQueryFileW(ctypes.c_void_p(poignee), 0xFFFFFFFF,
                                         None, 0)
            if combien <= 0:
                return None
            tampon = ctypes.create_unicode_buffer(1024)
            s32.DragQueryFileW(ctypes.c_void_p(poignee), 0, tampon, 1024)
            chemin = tampon.value
        finally:
            u32.CloseClipboard()
        if not chemin:
            return None
        from pathlib import Path
        return ct.Piece(genre=ct.FICHIER, nom=Path(chemin).name,
                        chemin=chemin, origine="presse")


class Veilleur:
    """Il regarde changer, il ne juge pas.

    Ce qu'il ramasse traverse le sas comme n'importe quelle pièce :
    l'automatisme porte sur le **déclenchement**, jamais sur le **filtrage**.
    """

    def __init__(self, cfg, sas, deposer: Callable[[ct.Piece], object], *,
                 presse: Optional[Presse] = None,
                 periode_s: float = PERIODE_S,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self.sas = sas
        self._deposer = deposer
        self.presse = presse or Presse()
        self.periode_s = float(periode_s)
        self.journal = journal or logger
        # DEUX marques, et les confondre casse le mode `dernier`.
        #
        #   `_vu`      jusqu'où l'on a TRANCHÉ — ramassé, écarté, ou écrit
        #              soi-même. Au-delà, il reste quelque chose à faire.
        #   `_examine` jusqu'où l'on a REGARDÉ dans un battement. Elle évite
        #              de reconsulter les formats quarante fois par seconde
        #              pour un changement qui attend la parole.
        #
        # Avec une seule marque, le battement notait le changement comme vu et
        # `dernier` ne trouvait plus rien à lire au moment de parler : le mode
        # le plus protecteur devenait le mode qui n'envoie jamais rien.
        #
        # Au démarrage on adopte l'état courant SANS le lire : ce que
        # l'utilisateur avait copié avant d'ouvrir l'application ne le concerne
        # pas, et le ramasser serait le prendre par surprise.
        self._vu = self._examine = self.presse.sequence()
        self._fil: Optional[threading.Thread] = None
        self._arret = threading.Event()

    # -- la règle 2 : ne pas se ramasser soi-même ---------------------------
    def marquer(self) -> None:
        """À appeler APRÈS chaque écriture du corps au presse-papier.

        Sans cela, le collage que le modèle vient de faire reviendrait au tour
        suivant comme s'il venait de l'utilisateur — et la règle qui a produit
        le collage se relancerait sur son propre collage.
        """
        self._vu = self._examine = self.presse.sequence()

    def ecrire(self, contenu, genre: str = ct.TEXTE) -> tuple[bool, str]:
        """Écrire ET marquer, **dans le même geste**.

        C'est la seule façon que le marquage ne soit pas oublié. Deux appels
        séparés — écrire, puis marquer — se seraient dissociés le jour où
        quelqu'un ajoute un troisième chemin d'écriture, et le veilleur aurait
        ramassé le collage du modèle sans que rien ne le signale.
        """
        if genre != ct.TEXTE:
            return False, (f"le presse-papier ne reçoit que du texte ; "
                           f"« {genre} » se joint autrement")
        texte = contenu if isinstance(contenu, str) else str(contenu)
        try:
            self.presse.ecrire(texte)
        except Exception as e:                                # noqa: BLE001
            return False, f"le dépôt a échoué : {e}"
        self.marquer()
        self.journal.info("📋 %d caractères déposés au presse-papier "
                          "(marqués — le veilleur les ignore)", len(texte))
        return True, ""

    def ramassage(self, genre: str) -> str:
        brut = self.cfg.lire(f"core.presse.{genre}.ramassage", DERNIER)
        # Illisible ⇒ le plus protecteur. Un réglage abîmé ne doit pas ouvrir
        # une lecture continue du presse-papier.
        return brut if brut in (JAMAIS, DERNIER, DEMANDER_RAMASSAGE, CUMUL) \
            else JAMAIS

    # -- le battement --------------------------------------------------------
    def battre(self) -> Optional[ct.Piece]:
        """Un tour de veille. Rend la pièce déposée, ou `None`."""
        courant = self.presse.sequence()
        if not courant or courant in (self._vu, self._examine):
            return None
        self._examine = courant

        genre = self.presse.genre_disponible()
        if not genre:
            return None
        politique = self.ramassage(genre)
        if politique == JAMAIS:
            # Tranché : ce type ne se lit pas. On l'inscrit comme vu, sinon on
            # reconsulterait les formats à chaque battement pour rien.
            self._vu = courant
            return None
        if politique == DERNIER:
            # **On ne tranche PAS.** Le changement reste en attente de la
            # parole, et c'est toute la différence entre les deux modes — elle
            # se joue sur cette ligne, et sur le fait que `_vu` ne bouge pas.
            return None
        return self._ramasser(genre, politique, courant)

    def au_moment_de_parler(self) -> Optional[ct.Piece]:
        """Le mode `dernier` : on lit MAINTENANT, et seulement maintenant.

        À appeler avant de relever la file, sinon ce qui vient d'être lu
        partirait au tour d'après.
        """
        courant = self.presse.sequence()
        if not courant or courant == self._vu:
            return None
        genre = self.presse.genre_disponible()
        if not genre or self.ramassage(genre) != DERNIER:
            # Les autres politiques ont déjà tranché au battement ; relire ici
            # doublerait la pièce. On inscrit quand même, pour le cas où la
            # politique a changé en séance entre les deux.
            self._vu = courant
            return None
        return self._ramasser(genre, DERNIER, courant)

    def _ramasser(self, genre: str, politique: str,
                  sequence: int) -> Optional[ct.Piece]:
        # Tranché AVANT de lire : si la lecture échoue ou si le sas rejette, on
        # ne veut pas reproposer le même contenu au battement suivant.
        self._vu = sequence
        piece = self.presse.lire(genre)
        if piece is None:
            return None
        verdict = self.sas.traverser(piece, origine="presse",
                                     ramassage=politique)
        if not verdict.retenue:
            self.journal.info("📋 %s non embarqué — %s", genre, verdict.motif)
            return None
        self._deposer(verdict.piece)
        return verdict.piece

    # -- le fil --------------------------------------------------------------
    def demarrer(self) -> None:
        if self._fil is not None and self._fil.is_alive():
            return
        self._arret.clear()
        self._fil = threading.Thread(target=self._boucle, name="veilleur",
                                     daemon=True)
        self._fil.start()

    def arreter(self) -> None:
        self._arret.set()
        fil, self._fil = self._fil, None
        if fil is not None:
            fil.join(timeout=2.0)

    def _boucle(self) -> None:
        while not self._arret.wait(self.periode_s):
            try:
                self.battre()
            except Exception as e:                            # noqa: BLE001
                # Le veilleur tombe SEUL. Une exception ici arrêterait la
                # source la plus utilisée de l'application, en silence.
                self.journal.warning("📋 battement du veilleur : %s", e)


__all__ = ["Presse", "Veilleur", "PERIODE_S"]
