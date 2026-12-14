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

from dataclasses import dataclass

from core import contrats as ct
from core import journal_session as js
from core import sas as sas_mod
from core.config import CUMUL, DEMANDER_RAMASSAGE, DERNIER, JAMAIS

logger = logging.getLogger("core.sources.presse")

# Assez court pour que « demander » porte sur ce qu'on vient de copier, assez
# long pour ne rien coûter : c'est la lecture d'un entier.
PERIODE_S = 0.4

CF_UNICODETEXT, CF_DIB, CF_HDROP = 13, 8, 15
ESSAIS, PAUSE_S = 6, 0.05

# ============================================================================
# LA MESURE DES DOUBLES — § 1 de `docs/briefing_notifications_et_embarquement.md`
# ============================================================================
# **UNE HYPOTHÈSE, PAS UN DÉFAUT.** Certaines applications — Office,
# l'historique du presse-papier — feraient avancer le numéro de séquence
# PLUSIEURS FOIS pour une seule copie. Deux séquences, un même contenu, deux
# questions. On l'a entendu dire ; on ne l'a jamais mesuré. Corriger sans
# mesurer, ici, reviendrait à poser un dédoublonnage par contenu — donc à LIRE
# le presse-papier pour savoir s'il faut le lire, ce qui ruinerait la seule
# promesse forte du mode `dernier`.
#
# On pose donc l'instrument avant le remède : à chaque battement qui voit une
# séquence NEUVE, une ligne — la séquence, le genre, l'empreinte. Deux lignes
# de même empreinte à moins d'une seconde confirment l'hypothèse.
#
# **JAMAIS LE CONTENU, ET C'EST LA RAISON D'ÊTRE DE L'EMPREINTE.** Une mesure
# posée pour épargner des questions de confidentialité, et qui journaliserait
# ce qu'elle mesure, serait la pire des deux : la fuite, plus la bonne
# conscience. L'empreinte dit « c'est le même » sans dire quoi.

# Ce qu'un battement a fait de ce qu'il a vu. Un rejet compte autant qu'un
# dépôt : chercher les doubles sur les seules pièces passées en perdrait la
# moitié — et c'est précisément dans les refus qu'on soupçonne le double.
VU_SCELLE = "scellé"
VU_SANS_GENRE = "aucun format lisible"
VU_JAMAIS = "ce type ne se lit pas"
VU_ILLISIBLE = "illisible"
VU_DEJA = "déjà tranché au battement"
VU_REFUSE = "non embarqué"
VU_DEPOSE = "déposé"

# Combien de battements on garde. Une séance de huit heures ne doit pas garder
# tout ce qu'elle a vu passer : on cherche un double, et un double se lit
# MAINTENANT. Deux cents, c'est-à-dire bien plus que ce qu'un œil relirait.
MEMOIRE_BATTEMENTS = 200

# « À moins d'une seconde », mot pour mot du § 1. En dessous, deux lignes de
# même empreinte sont une copie vue deux fois ; au-dessus, c'est quelqu'un qui
# recopie — et le signaler ferait corriger ce qui marche.
FENETRE_DOUBLE_S = 1.0


@dataclass
class Battement:
    """Un changement du presse-papier, vu de la mesure. **Sans le contenu.**

    `sequence` est le numéro de Windows, celui qu'on soupçonne de doubler.
    `empreinte` remplace le contenu pour ce qui compte : dire que c'est le
    même, sans dire quoi. Elle est vide tant qu'on n'a pas lu — et sous
    `jamais`, on ne lit pas.
    """
    sequence: int
    t: float
    genre: str = ""
    ramassage: str = ""
    empreinte: str = ""
    issue: str = ""


class Presse:
    """Les gestes sur le presse-papier de Windows.

    Séparé du `MCP/poste` qui en lit aussi : ce ne sont pas les mêmes métiers.
    Le mod lit du texte quand le modèle le demande ; le corps veille sur les
    trois types et marque ses propres écritures. Les fondre donnerait au mod le
    marquage, c'est-à-dire le moyen de se rendre invisible au veilleur.

    **LE SCELLÉ EST ICI, ET NULLE PART AILLEURS.** Voir `sceller` : quand le
    coffre dépose un mot de passe au tampon, TOUTE lecture est refusée jusqu'à
    son expiration — l'outil du modèle, le veilleur du corps, le bouton 📋.
    Poser l'interdit sur les seuls outils laisserait grand ouvert le chemin le
    plus automatique de l'application.
    """

    # LE SCELLÉ EST DE CLASSE, PAS D'INSTANCE, et c'est délibéré.
    #
    # Il y a DEUX `Presse` vivantes dans une séance : celle du veilleur du
    # corps et celle de `MCP/poste`. Le paragraphe ci-dessus le dit — « séparé
    # du mod qui en lit aussi ». Un scellé rangé dans l'instance ne fermerait
    # donc qu'une des deux portes, et ce serait celle qu'on a pensé à fermer.
    #
    # Le presse-papier de Windows, lui, est unique. Ce qui le protège doit
    # l'être aussi.
    _scelle_jusqu_a: float = 0.0
    _scelle_motif: str = ""
    _verrou_scelle = threading.Lock()

    @classmethod
    def sceller(cls, secondes: float, motif: str = "") -> None:
        """Interdit toute LECTURE du presse-papier pendant `secondes`.

        Appelé par le coffre juste après y avoir déposé un mot de passe. Le
        collage par l'utilisateur n'est pas concerné : Windows sert le Ctrl+V
        sans nous demander notre avis, et c'est très bien — le scellé protège
        de ce que l'APPLICATION lit, pas de ce que l'utilisateur fait.

        Un scellé déjà posé ne se raccourcit jamais : deux dépôts rapprochés
        gardent la fin la plus tardive. Le raccourcir ferait qu'un second
        secret, plus vite expiré, découvre le premier.
        """
        fin = time.monotonic() + max(0.0, float(secondes))
        with cls._verrou_scelle:
            if fin > cls._scelle_jusqu_a:
                cls._scelle_jusqu_a = fin
                cls._scelle_motif = motif or "un secret est au presse-papier"

    @classmethod
    def descelle(cls) -> None:
        """Lève le scellé — quand le coffre a effacé ce qu'il avait déposé."""
        with cls._verrou_scelle:
            cls._scelle_jusqu_a, cls._scelle_motif = 0.0, ""

    @classmethod
    def scelle(cls) -> str:
        """Le motif tant que le scellé tient, "" sinon. **Ne lève jamais.**"""
        with cls._verrou_scelle:
            if cls._scelle_jusqu_a and time.monotonic() < cls._scelle_jusqu_a:
                reste = cls._scelle_jusqu_a - time.monotonic()
                return f"{cls._scelle_motif} — encore {reste:.0f} s"
            cls._scelle_jusqu_a, cls._scelle_motif = 0.0, ""
            return ""

    def _ouvrir(self, u32) -> None:
        for _ in range(ESSAIS):
            if u32.OpenClipboard(None):
                return
            time.sleep(PAUSE_S)
        raise RuntimeError("une autre application tient le presse-papier")

    @staticmethod
    def _poignee(u32, format_):
        """La poignée du presse-papier, **ENTIÈRE**. `0` s'il n'y en a pas.

        SANS CETTE MÉTHODE, LES TROIS LECTURES RENDENT « RIEN ». `ctypes` donne
        à toute fonction non déclarée un `restype` de `c_int` — quatre octets,
        signés. Or `GetClipboardData` rend un HANDLE, qui vaut huit octets sur
        un Python 64 bits : les quatre de poids fort sont perdus.

        Mesuré sur ce poste le 23 août 2026, presse-papier contenant 74 signes :

            poignée réelle     0x00000171ae095a90
            tronquée en c_int  0xffffffffae095a90   (-1375118704)
            GlobalLock         → NULL → la lecture rend `None`

        La poignée tronquée n'est PAS nulle : elle passe la garde
        `if not poignee` et ne meurt qu'au `GlobalLock`, sans erreur, sur un
        chemin qui rend « rien d'utilisable ». D'où un défaut muet — et
        INTERMITTENT, la poignée étant allouée par l'application SOURCE : elle
        survit à la troncature dans le cas rare où elle tient sous 4 Gio.

        **ET LE DÉFAUT TOUCHAIT LES TROIS FORMATS.** `GlobalLock`, `GlobalSize`
        et `GlobalAlloc` avaient tous leur `restype` ; seul celui qui donne la
        poignée ne l'avait pas, aux quatre endroits qui la prennent. La classe
        « une branche sur quatre qui diffère », § 4.3 de `REPRISE.md` — sauf
        qu'ici les quatre étaient fausses et qu'aucune ne s'en plaignait.

        `genre_disponible()` répondait pourtant TEXTE : le veilleur annonçait
        du contenu, puis la lecture rendait `None`. Une copie de l'utilisateur
        disparaissait entre les deux.

        Une copie de cette méthode vit dans `MCP/poste/presse.py` — les deux
        fichiers sont séparés à dessein, mais ce défaut-ci était dans les deux.
        """
        import ctypes
        u32.GetClipboardData.restype = ctypes.c_void_p
        return u32.GetClipboardData(format_) or 0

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
        """Le contenu, en RAM. `None` si rien d'utilisable — ou si SCELLÉ.

        **C'est le goulot unique**, et c'est pour cela que l'interdit est ici :
        le veilleur, l'outil du modèle et le bouton 📋 passent tous les trois
        par cette méthode. Le placer chez chacun d'eux serait trois fois la
        même règle, donc trois occasions d'en oublier une — et celle qu'on
        oublierait serait la plus automatique.
        """
        scelle = self.scelle()
        if scelle:
            logger.info("🔐 lecture du presse-papier refusée : %s", scelle)
            return None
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
            poignee = self._poignee(u32, CF_UNICODETEXT)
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
            poignee = self._poignee(u32, CF_DIB)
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
            poignee = self._poignee(u32, CF_HDROP)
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
                 # L'HORLOGE S'INJECTE POUR LA MESURE, et pour elle seule. Un
                 # double se définit par un DÉLAI — « moins d'une seconde » —
                 # et un banc qui l'éprouverait sur l'horloge du poste
                 # mesurerait la charge de la machine plutôt que le défaut.
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self.sas = sas
        self._deposer = deposer
        self.presse = presse or Presse()
        self.periode_s = float(periode_s)
        self._horloge = horloge
        self.journal = journal or logger
        # LE RELEVÉ DES BATTEMENTS — § 1, la mesure des doubles. Borné, et sous
        # verrou : il s'écrit depuis le fil du veilleur et se relit depuis le
        # fil d'interface.
        self._battements: list[Battement] = []
        self._verrou_mesure = threading.Lock()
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

    # -- la mesure des doubles ----------------------------------------------
    def _ouvrir_releve(self, sequence: int) -> Battement:
        """La ligne de CE battement-ci. Elle se remplit en chemin."""
        return Battement(sequence=int(sequence), t=float(self._horloge()))

    def _classer(self, releve: Battement) -> None:
        """La ligne part au journal et au relevé. **Ne lève jamais.**

        Appelée depuis un `finally` : un battement qui tombe en panne laisse
        quand même sa trace. C'est même là qu'elle sert le plus — une mesure
        qui ne garde que les battements réussis ne dit rien des autres.
        """
        try:
            with self._verrou_mesure:
                avant = self._battements[-1] if self._battements else None
                self._battements.append(releve)
                if len(self._battements) > MEMOIRE_BATTEMENTS:
                    del self._battements[:-MEMOIRE_BATTEMENTS]
            # LA LIGNE, ET RIEN QUE LA LIGNE : séquence, genre, empreinte,
            # issue. Pas d'aperçu, pas de nom, pas de taille — une taille
            # distingue déjà deux documents.
            self.journal.info(
                "📋 battement — séquence %s, %s%s, %s%s", releve.sequence,
                releve.genre or "aucun format",
                f" ({releve.ramassage})" if releve.ramassage else "",
                releve.issue or "?",
                f", empreinte {releve.empreinte}" if releve.empreinte else "")
            # LA CONFIRMATION SE DIT ICI, UNE FOIS — au moment où le double se
            # FORME, pas à chaque fois qu'on relit le relevé. `doubles()` est
            # consulté depuis l'interface, autant de fois qu'elle se repeint :
            # y écrire une ligne ferait raconter cent fois un défaut qui n'a eu
            # lieu qu'une.
            if self._double(avant, releve, FENETRE_DOUBLE_S):
                self.journal.info(
                    "📋 DOUBLE confirmé — séquences %s et %s, même empreinte "
                    "%s, %.0f ms d'écart : une seule copie, deux changements",
                    avant.sequence, releve.sequence, releve.empreinte,
                    (releve.t - avant.t) * 1000.0)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("📋 relevé du battement : %s", e)

    @staticmethod
    def _double(avant: Optional[Battement], apres: Optional[Battement],
                fenetre_s: float) -> bool:
        """Ces deux battements-là sont-ils UNE copie vue deux fois ?

        Même empreinte, séquences différentes, moins de `fenetre_s` d'écart.
        Sans empreinte on ne sait pas — et ne pas savoir ne se compte pas.
        """
        if avant is None or apres is None:
            return False
        if not avant.empreinte or avant.empreinte != apres.empreinte:
            return False
        if avant.sequence == apres.sequence:
            return False
        return (apres.t - avant.t) < float(fenetre_s)

    def battements(self) -> list:
        """Une COPIE du relevé. L'interface ne modifie pas ce qu'un autre fil
        écrit — et surtout, relire NE LIT PAS le presse-papier."""
        with self._verrou_mesure:
            return list(self._battements)

    def doubles(self, fenetre_s: float = FENETRE_DOUBLE_S) -> list:
        """Les doubles CONFIRMÉS : deux battements voisins, même empreinte,
        séquences différentes, à moins de `fenetre_s`. § 1.

        On ne compare que des VOISINS. Deux copies identiques séparées par une
        troisième ne sont pas un double de séquence : c'est quelqu'un qui a
        recopié. Chercher sur toute la mémoire ferait du bruit, et le bruit
        d'une mesure se prend pour son résultat.

        **N'ÉCRIT RIEN.** L'interface la consulte à chaque repeinte ; la
        confirmation se dit au journal UNE fois, là où le double se forme —
        voir `_classer`.
        """
        releves = self.battements()
        return [(a, b) for a, b in zip(releves, releves[1:])
                if self._double(a, b, fenetre_s)]

    # -- le battement --------------------------------------------------------
    def battre(self) -> Optional[ct.Piece]:
        """Un tour de veille. Rend la pièce déposée, ou `None`."""
        courant = self.presse.sequence()
        if not courant or courant in (self._vu, self._examine):
            return None
        self._examine = courant
        releve = self._ouvrir_releve(courant)
        try:
            return self._battre_vu(courant, releve)
        finally:
            self._classer(releve)

    def _battre_vu(self, courant: int,
                   releve: Battement) -> Optional[ct.Piece]:
        """Le battement proprement dit. `releve` se remplit en chemin —
        AUCUNE décision ne dépend de lui : il observe, il n'arbitre pas."""
        # SOUS SCELLÉ, ON TRANCHE : « vu, et jamais ramassé ».
        #
        # Se contenter de passer son tour laisserait `_vu` en arrière, et le
        # secret serait ramassé À L'EXPIRATION DU SCELLÉ — c'est-à-dire un peu
        # plus tard, sans que rien ne le relie au dépôt. Le scellé n'aurait pas
        # protégé, il aurait retardé.
        #
        # En temps normal ce chemin ne sert pas : le coffre écrit par
        # `Veilleur.ecrire`, qui marque déjà. Il est le filet sous le jour où
        # un troisième chemin d'écriture apparaîtra.
        scelle = self.presse.scelle()
        if scelle:
            self._vu = courant
            releve.issue = VU_SCELLE
            self.journal.info("🔐 changement du presse-papier NON ramassé : %s",
                              scelle)
            return None

        genre = self.presse.genre_disponible()
        releve.genre = genre
        if not genre:
            releve.issue = VU_SANS_GENRE
            return None
        politique = self.ramassage(genre)
        releve.ramassage = politique
        if politique == JAMAIS:
            # Tranché : ce type ne se lit pas. On l'inscrit comme vu, sinon on
            # reconsulterait les formats à chaque battement pour rien.
            self._vu = courant
            releve.issue = VU_JAMAIS
            return None
        # ---- LA QUESTION SE POSE À LA PRISE EN COMPTE, JAMAIS À L'ENVOI ----
        #
        # `dernier` attendait la parole pour lire ET pour demander. La question
        # arrivait donc PENDANT qu'on parlait au modèle — c'est-à-dire au seul
        # moment où l'on ne peut pas la lire. Elle expirait, l'expiration vaut
        # refus, et le presse-papier ne partait jamais : le mode le plus
        # protecteur devenait le mode qui refuse tout, en silence.
        #
        # **CE QUE ÇA COÛTE, ET C'EST ASSUMÉ.** `dernier` promettait « on ne lit
        # rien tant que tu ne parles pas » — la propriété la plus forte du
        # fichier. Demander tôt oblige à lire tôt : on ne peut pas demander
        # « laisses-tu partir ceci ? » sans avoir lu ceci. La promesse change
        # donc de nature, et il faut le dire plutôt que de la laisser croire.
        #
        # CE QUI SÉPARE ENCORE LES DEUX MODES : ce qu'ils CONSERVENT, plus ce
        # qu'ils lisent. `dernier` marque sa pièce comme un INSTANTANÉ — la
        # suivante périme la précédente dans la file (`Piece.remplace`) — là où
        # `cumul` les empile. Copier trois choses puis parler envoie donc
        # toujours la dernière sous `dernier`, et les trois sous `cumul`.
        return self._ramasser(genre, politique, courant, releve)

    def en_attente(self) -> bool:
        """Y a-t-il quelque chose que la parole ferait partir ? **SANS LIRE.**

        La question se pose depuis le fil d'interface, avant de décider s'il
        faut un fil de travail pour ramasser — et `au_moment_de_parler` peut
        POSER UNE QUESTION au sas, ce que le fil Tk ne peut pas attendre sans
        se geler lui-même (contrat de fil, § 3.5).

        Elle respecte la règle du fichier : on consulte le numéro de séquence
        et les formats DISPONIBLES, jamais le contenu. Lire pour savoir s'il
        faut lire aurait déjà tout lu, et ruinerait le mode `dernier` — le seul
        qui promette qu'un poste sensible ne voit pas son presse-papier
        parcouru en continu.
        """
        if self.presse.scelle():
            return False
        courant = self.presse.sequence()
        if not courant or courant == self._vu:
            return False
        genre = self.presse.genre_disponible()
        return bool(genre) and self.ramassage(genre) == DERNIER

    def au_moment_de_parler(self) -> Optional[ct.Piece]:
        """Le mode `dernier` : on lit MAINTENANT, et seulement maintenant.

        À appeler avant de relever la file, sinon ce qui vient d'être lu
        partirait au tour d'après.
        """
        courant = self.presse.sequence()
        if not courant or courant == self._vu:
            return None
        releve = self._ouvrir_releve(courant)
        try:
            return self._au_moment_de_parler_vu(courant, releve)
        finally:
            self._classer(releve)

    def _au_moment_de_parler_vu(self, courant: int,
                                releve: Battement) -> Optional[ct.Piece]:
        """CE CHEMIN-LÀ COMPTE AUSSI DANS LA MESURE. Il ne sert qu'au cas où la
        politique a changé en séance entre le battement et la parole — mais
        c'est justement un cas où l'on soupçonne de perdre une copie, et une
        mesure aveugle à un chemin ne dit rien de ce chemin."""
        # SOUS SCELLÉ, ON TRANCHE — même raison qu'au battement : passer son
        # tour ferait partir le secret au tour d'après.
        scelle = self.presse.scelle()
        if scelle:
            self._vu = courant
            releve.issue = VU_SCELLE
            self.journal.info("🔐 presse-papier NON embarqué : %s", scelle)
            return None
        genre = self.presse.genre_disponible()
        releve.genre = genre
        if not genre or self.ramassage(genre) != DERNIER:
            # Les autres politiques ont déjà tranché au battement ; relire ici
            # doublerait la pièce. On inscrit quand même, pour le cas où la
            # politique a changé en séance entre les deux.
            self._vu = courant
            releve.ramassage = self.ramassage(genre) if genre else ""
            # PAS « ce type ne se lit pas » : ici, le battement a déjà tranché.
            # Deux issues qui se ressemblent mais ne disent pas la même chose
            # feraient lire un refus là où il n'y a qu'un doublon de chemin.
            releve.issue = VU_SANS_GENRE if not genre else VU_DEJA
            return None
        releve.ramassage = DERNIER
        return self._ramasser(genre, DERNIER, courant, releve)

    def _ramasser(self, genre: str, politique: str, sequence: int,
                  releve: Optional[Battement] = None) -> Optional[ct.Piece]:
        # Tranché AVANT de lire : si la lecture échoue ou si le sas rejette, on
        # ne veut pas reproposer le même contenu au battement suivant.
        self._vu = sequence
        piece = self.presse.lire(genre)
        if piece is None:
            if releve is not None:
                releve.issue = VU_ILLISIBLE
            return None
        # L'EMPREINTE SE PREND ICI, SUR CE QU'ON VIENT DE LIRE — pas une
        # lecture de plus. Mesurer les doubles ne doit rien coûter à la
        # promesse de `dernier` : si l'instrument ajoutait une lecture, il
        # détruirait précisément ce qu'il est venu épargner.
        if releve is not None:
            try:
                releve.empreinte = js.empreinte(
                    piece.octets if piece.octets is not None else piece.texte)
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("📋 empreinte du battement : %s", e)
        if politique == DERNIER:
            # L'INSTANTANÉ, POSÉ PAR LE PRODUCTEUR. C'est lui seul qui sait ce
            # qui, chez lui, se remplace — et sous `dernier`, une copie périme
            # la précédente. `cumul` ne le pose pas : accumuler EST ce que ce
            # mode promet.
            piece = ct.Piece(genre=piece.genre, nom=piece.nom,
                             octets=piece.octets, chemin=piece.chemin,
                             texte=piece.texte, origine=piece.origine,
                             identifiant=piece.identifiant,
                             preambule=piece.preambule,
                             remplace=f"presse:{genre}")
        verdict = self.sas.traverser(piece, ramassage=politique)
        if not verdict.retenue:
            if releve is not None:
                releve.issue = VU_REFUSE
            self.journal.info("📋 %s non embarqué — %s", genre, verdict.motif)
            return None
        self._deposer(verdict.piece)
        if releve is not None:
            releve.issue = VU_DEPOSE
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


__all__ = ["Presse", "Veilleur", "Battement", "PERIODE_S",
           "MEMOIRE_BATTEMENTS", "FENETRE_DOUBLE_S"]
