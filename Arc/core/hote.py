#!/usr/bin/env python3
"""`Hote` — la façade que le corps PRÊTE. § 6.4.

Une **façade de capacités** (§ 3.5) : l'objet restreint qu'on met en main d'un
module. Il ne contient QUE ce que ce module a le droit de demander, et il ne
peut pas obtenir plus que ce qu'on lui a donné.

Le point qui fait tout tenir : **chaque module reçoit SA vue**, liée à son
identité et à son manifeste. Un mod n'a donc pas à dire qui il est — il ne peut
pas se tromper, ni mentir. Toutes les vérifications du § 3.2 (« le droit
doit être déclaré »), du § 6.4 (« un module n'écrit que dans SA
configuration ») et du § 8.6 (« il ne lit pas la configuration d'un voisin »)
deviennent structurelles au lieu d'être des contrôles qu'on pourrait oublier.

    HoteCorps            les services du corps, montés une fois
       └── .pour(entree) → Vue      ce qu'un module tient en main

Tout ce que le corps ne sait pas encore faire lui est INJECTÉ — la capture, le
tracé d'une zone, le presse-papier, les outils de confidentialité. Un service
absent n'est jamais une panne : le module reçoit un refus qui DIT que le corps
ne sait pas faire, ce qui n'est ni un accord ni une erreur du module.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from core import contrats as ct
from core.porte.questions import ARBITRAGE, CONFIDENTIALITE, Question

logger = logging.getLogger("core.hote")


class HoteCorps:
    """Les services du corps. On n'en construit qu'un, et il prête des vues."""

    def __init__(self, *, config, registre, porte, file, sas,
                 interruption=None,
                 workspace: Optional[Path] = None,
                 volatil: Optional[Callable[[], Path]] = None,
                 ressources: Optional[Mapping[str, Callable]] = None,
                 capturer: Optional[Callable] = None,
                 montrer_zone: Optional[Callable] = None,
                 ecrire_presse: Optional[Callable] = None,
                 demander_secret: Optional[Callable] = None,
                 journal: Optional[logging.Logger] = None):
        self.config = config
        self.registre = registre
        self.porte = porte
        self.file = file
        self.sas = sas
        self.interruption = interruption
        self._workspace = Path(workspace) if workspace else Path("workspace")
        self._volatil = volatil
        # Les ressources vivantes que le corps DÉTIENT — le navigateur, le
        # presse-papier. Prêtées à la demande, jamais mémorisées par le mod.
        self._ressources = dict(ressources or {})
        self._capturer = capturer
        self._montrer = montrer_zone
        self._ecrire_presse = ecrire_presse
        self._secret = demander_secret
        self.journal = journal or logger

    def pour(self, entree) -> "Vue":
        """La vue d'UN module. C'est elle qu'on met en main, jamais `self`."""
        return Vue(self, entree)


class Vue(ct.Hote):
    """Ce qu'un module tient en main. Lié à son identité, sans échappatoire."""

    def __init__(self, corps: HoteCorps, entree):
        self._corps = corps
        self._entree = entree
        self._journal = logging.getLogger(
            f"mod.{entree.espace}.{entree.nom}")

    # -- identité, non falsifiable ------------------------------------------
    @property
    def ident(self) -> str:
        return self._entree.nom

    @property
    def espace(self) -> str:
        return self._entree.espace

    @property
    def _droits(self) -> tuple[str, ...]:
        return tuple(d.cle for d in self._entree.manifeste.droits)

    def _defaut_droit(self, cle: str) -> str:
        """La décision de DÉPART déclarée au manifeste pour ce droit.

        La voie impérative doit la respecter comme la voie systématique : sinon
        un droit né « interdit » s'ouvrirait dès que le mod le demanderait
        lui-même, et les deux voies ne diraient plus la même chose.
        """
        d = self._entree.manifeste.droit(cle)
        return d.defaut if d else ct.DEMANDER

    @property
    def _schema(self) -> list[dict]:
        return list(self._entree.schema or [])

    # =====================================================================
    # Demander à l'humain
    # =====================================================================
    def demander_autorisation(self, droit: str, apercu: str, motif: str = "",
                              delai: Optional[float] = None
                              ) -> Optional[ct.Reponse]:
        """La voie impérative — § 3.2. Le module ne dit pas qui il est."""
        return self._corps.porte.demander(
            droit, apercu, motif, espace=self.espace, ident=self.ident,
            droits_declares=self._droits,
            defaut_declare=self._defaut_droit(droit), delai=delai)

    def arbitrer(self, titre: str, message: str, options: Sequence[str],
                 type: str = "ok", disposition: str = "auto",
                 autre: bool = False, defaut=None,
                 delai: Optional[float] = None):
        """Une question à choix. `None` = pas de réponse, JAMAIS un accord."""
        propres = _bornes(options, self._journal)
        if not propres and type != "ok":
            return None
        q = Question(genre=ARBITRAGE, titre=_borner(titre, 200),
                     message=_borner(message, 2000), options=propres,
                     defaut=defaut if defaut in propres else None,
                     module=self.ident, demandeur="llm", origine="agent",
                     delai=delai)
        return self._corps.file.poser(q)

    def confidentialiser(self, genre: str, contenu):
        """Le feutre, le recadrage ou la confirmation — § 5.2.

        Trois issues : le contenu retenu, `None` (rejeté), et `SANS_OUTIL`.
        La troisième n'est ni l'une ni l'autre, et les fondre produit les deux
        fautes symétriques du § 5.2.
        """
        outil = getattr(self._corps.sas, "_outil", None)
        if outil is None:
            return ct.SANS_OUTIL
        try:
            return outil(genre, contenu)
        except Exception as e:                                # noqa: BLE001
            # Une PANNE n'est pas un REFUS : l'une se répare, l'autre se
            # respecte. On rend « pas d'outil », et c'est l'appelant qui
            # applique le repli de son genre.
            self._journal.warning("🛡️  outil de confidentialité : %s", e)
            return ct.SANS_OUTIL

    def secret(self, cle: str, motif: str = "") -> Optional[str]:
        """Demandé à l'usage, gardé le temps de l'appel, JAMAIS écrit — § 11.3.

        `cle` doit être un champ de type « secret » du schéma du module, par
        symétrie avec la règle du § 3.2 sur les droits : ce qu'un mod peut
        réclamer est déclaré, donc lisible avant de l'installer.
        """
        champ = next((c for c in self._schema if c.get("cle") == cle), None)
        if champ is None or champ.get("type") != "secret":
            self._journal.warning(
                "🔑 « %s » n'est pas un champ « secret » du schéma — refusé "
                "(défaut du module)", cle)
            return None
        if self._corps._secret is None:
            return None
        try:
            # `None` = renoncement de l'utilisateur, pas une panne.
            return self._corps._secret(self.ident, cle,
                                       champ.get("libelle", cle), motif)
        except Exception as e:                                # noqa: BLE001
            self._journal.warning("🔑 demande de secret impossible : %s", e)
            return None

    # =====================================================================
    # Ce que le corps SAIT faire, et qu'un module ne refait pas
    # =====================================================================
    def ressource(self, cle: str):
        """L'objet vivant que le corps détient. Relu à CHAQUE appel.

        Il doit être DÉCLARÉ au manifeste, comme un droit — sinon un mod
        pourrait mettre la main sur le navigateur métier sans que personne
        l'ait vu avant de l'installer (§ 6.2).

        `None` quand il n'est pas ouvert, et le module le DIT plutôt que
        d'ouvrir quoi que ce soit (§ 13.2).
        """
        if cle not in (self._entree.manifeste.ressources or ()):
            self._journal.warning(
                "🔧 « %s » n'est pas déclarée au manifeste — refusée", cle)
            return None
        fabrique = self._corps._ressources.get(cle)
        if fabrique is None:
            return None
        try:
            return fabrique()
        except Exception as e:                                # noqa: BLE001
            self._journal.warning("🔧 ressource « %s » : %s", cle, e)
            return None

    def capturer_ecran(self, ecrans: str = "") -> Optional[list[ct.Piece]]:
        """Déjà passé au sas. `None` = refusé. **Jamais un chemin nu.**"""
        if self._corps._capturer is None:
            return None
        try:
            brutes = self._corps._capturer(ecrans) or []
        except Exception as e:                                # noqa: BLE001
            self._journal.warning("📸 capture impossible : %s", e)
            return None
        retenues = []
        for piece in brutes:
            v = self._corps.sas.traverser(piece, espace=self.espace,
                                          ident=self.ident, origine="capture")
            if v.retenue:
                retenues.append(v.piece)
        return retenues or None

    def montrer_zone(self, x, y, largeur, hauteur, libelle: str = "",
                     ecran=None, duree: Optional[float] = None
                     ) -> tuple[bool, str]:
        """Trace une zone. Les coordonnées sont dans le repère de l'IMAGE
        remontée ; la conversion vers l'écran appartient au corps (§ 6.4)."""
        if self._corps._montrer is None:
            return False, "ce poste ne sait pas encadrer une zone d'écran"
        try:
            return self._corps._montrer(x, y, largeur, hauteur, libelle, ecran,
                                        duree)
        except Exception as e:                                # noqa: BLE001
            return False, f"le tracé a échoué : {e}"

    def ecrire_presse(self, contenu, genre: str = ct.TEXTE
                      ) -> tuple[bool, str]:
        """LE SEUL chemin d'écriture au presse-papier — § 4.5.

        Le corps MARQUE l'écriture pour que le veilleur l'ignore : sans cela,
        la règle qui a produit le collage se relance sur son propre collage. Et
        l'interrupteur ✍ prime sur le droit du module (Règle 3).
        """
        if not self._corps.config.lire("core.presse_ecrire", False):
            return False, ("l'écriture au presse-papier est coupée par "
                           "l'interrupteur ✍ du poste")
        if self._corps._ecrire_presse is None:
            return False, "ce poste ne sait pas écrire au presse-papier"
        try:
            return self._corps._ecrire_presse(contenu, genre)
        except Exception as e:                                # noqa: BLE001
            return False, f"l'écriture a échoué : {e}"

    # =====================================================================
    # Écrire dans SON PROPRE paramétrage
    # =====================================================================
    def maj_parametre(self, cle: str, valeur) -> None:
        ok, motif = self._corps.registre.ecrire_parametre(self.ident, cle,
                                                          valeur)
        if not ok:
            self._journal.warning("⚙️  %s", motif)

    def maj_options(self, cle: str, options: list, courant=None) -> None:
        """Pousse une liste de choix apprise à chaud — § 6.5.

        **Le libellé d'attente n'est pas une valeur.** Une liste vide ne
        s'enregistre pas : elle ferait chercher « (relevé à l'ouverture) » dans
        la console au démarrage suivant, et échouer en accusant l'utilisateur
        d'un choix qu'il n'a pas fait.
        """
        champ = next((c for c in self._schema if c.get("cle") == cle), None)
        if champ is None:
            self._journal.warning("⚙️  « %s » n'est pas au schéma — refusé", cle)
            return
        champ["options"] = list(options or [])
        if courant is not None and courant in champ["options"]:
            self.maj_parametre(cle, courant)

    # =====================================================================
    # Le reste
    # =====================================================================
    def journal(self):
        return self._journal

    def interrompu(self) -> str:
        """Le motif, ou "". Il DIT lequel des deux niveaux (§ 4.2)."""
        i = self._corps.interruption
        if i is not None:
            try:
                return i.leve()
            except Exception:                                 # noqa: BLE001
                pass
        try:
            return self._corps.file.interrompu()
        except Exception:                                     # noqa: BLE001
            return ""

    def reglage(self, cle: str, defaut=None):
        """La valeur COURANTE de SON paramétrage — jamais celui d'un voisin.

        Le préfixe est posé d'office. Un mod ne peut donc pas lire
        `mcp.courriel.config.compte` en demandant gentiment, et il n'a pas
        besoin de savoir sous quel nom il est rangé.
        """
        if "." in cle:
            self._journal.warning(
                "⚙️  « %s » : une clé de module est plate — un chemin pointé "
                "sortirait de sa configuration", cle)
            return defaut
        # Trois sources, dans cet ordre : ce qui est ÉCRIT, puis le défaut
        # DÉCLARÉ au schéma, puis celui de l'appelant.
        #
        # Le deuxième étage n'est pas un luxe. Sans lui, un module devrait
        # répéter ses défauts à chaque appel — `reglage("borne", 2000)` — en
        # plus de les déclarer au schéma. Deux endroits pour la même valeur
        # finissent toujours par ne pas dire la même chose, et c'est celui que
        # l'écran montre qui aurait raison contre celui que le code applique.
        MANQUE = object()
        v = self._corps.config.lire(
            f"{self.espace}.{self.ident}.config.{cle}", MANQUE)
        if v is not MANQUE:
            return v
        champ = next((c for c in self._schema if c.get("cle") == cle), None)
        if champ is not None and champ.get("defaut") is not None:
            return champ["defaut"]
        return defaut

    def workspace(self) -> Path:
        """Ce que l'utilisateur GARDE."""
        return self._corps._workspace

    def volatil(self) -> Path:
        """La session : purgé à l'arrêt. **Rien de cela ne vit dans
        `workspace/`** (§ 4.4)."""
        if self._corps._volatil is None:
            return self._corps._workspace
        return self._corps._volatil()


# ============================================================================
# Les bornes de l'arbitrage — § 13.2
# ============================================================================
# Elles restent au CORPS : ce qui arrive ici vient d'un modèle, et un modèle
# propose volontiers quarante options de trois cents caractères. La tolérance
# de FORME (un tableau reçu en chaîne, des options collées) appartient au
# connecteur, pas ici : le corps reçoit une liste déjà normalisée.
MAX_OPTIONS = 10
MAX_LONGUEUR_OPTION = 120
MAX_MESSAGE = 2000


def _bornes(options, journal) -> list[str]:
    """Une liste d'options propre : bornée, sans doublon, sans vide."""
    if isinstance(options, str) or not isinstance(options, (list, tuple)):
        journal.warning("❓ les options doivent être une liste — reçu %r",
                        type(options).__name__)
        return []
    propres, vues = [], set()
    for o in options:
        t = _borner(str(o).strip(), MAX_LONGUEUR_OPTION)
        if not t or t in vues:
            # Deux options identiques donneraient deux boutons qui font la
            # même chose, et la réponse ne dirait pas lequel a été cliqué.
            continue
        vues.add(t)
        propres.append(t)
        if len(propres) >= MAX_OPTIONS:
            break
    return propres


def _borner(t: str, n: int) -> str:
    t = str(t)
    return t if len(t) <= n else t[: n - 1] + "…"


__all__ = ["HoteCorps", "Vue", "MAX_OPTIONS", "MAX_LONGUEUR_OPTION",
           "MAX_MESSAGE"]
