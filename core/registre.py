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
"""Le registre — découvrir, charger, activer, isoler. § 4.8, § 6.1, § 8.5.

Un mod ne s'installe pas, il se DÉPOSE : on copie un dossier, il apparaît dans
l'onglet. Tout ce fichier découle de là.

L'ordre est le point. On lit d'abord le manifeste, **sans rien importer** : la
compatibilité, les dépendances et les droits se jugent avant d'exécuter la
moindre ligne du mod. Un chargeur qui doit importer pour savoir s'il peut
importer n'a aucun moyen de refuser proprement (§ 6.2).

Cinq états, et ils ne disent pas la même chose :

    decouvert   le manifeste est lu, rien n'est chargé
    grise       on refuse de le charger, et on sait dire pourquoi
                (plateforme, corps trop ancien, dépendance absente,
                 manifeste invalide)
    inactif     chargeable, mais l'utilisateur ne l'a pas coché
    actif       chargé, démarré, ses outils sont au catalogue
    en_panne    il a levé — il tombe SEUL, et le fil le dit

`grise` et `en_panne` sont distincts à dessein : l'un se corrige en installant
quelque chose, l'autre en corrigeant du code. Les confondre ferait chercher le
remède du mauvais côté.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

from core import contrats as ct
from core import manifeste as mf
from core.config import Config

logger = logging.getLogger("core.registre")

DECOUVERT, GRISE, INACTIF, ACTIF, EN_PANNE = (
    "decouvert", "grise", "inactif", "actif", "en_panne")

VERSION_CORPS = "2.0"

# Le séparateur d'espace de noms des outils. Le même depuis toujours ; le
# changer renommerait tous les outils déjà réglés.
SEPARATEUR = "."

# Les entrées possibles d'un mod, dans l'ordre où on les cherche (§ 6.1). Le
# fichier isolé reste accepté : un MCP de quarante lignes ne mérite pas trois
# fichiers, et refuser le cas simple ferait écrire des mods hors du système.
ENTREES = ("mod.py", "__init__.py")


# ============================================================================
# Les outils du corps — § 4.7
# ============================================================================
# Sans eux, `utilisateur.demander` n'aurait aucun canal pour être publié au
# modèle ni aucune ligne de réglage, et le modèle perdrait la capacité de poser
# une question — précisément ce que le § 13.2 dit vouloir protéger.
#
# Leurs droits s'affichent dans l'onglet POSTE, pas dans l'onglet Agentique :
# ils ne dépendent d'aucun mod et ne se décochent pas avec lui.
OUTILS_CORPS: list[dict] = [
    {
        "nom": "utilisateur.demander",
        "description": "Pose une question à l'utilisateur et rend sa réponse.",
        "risque": ct.LECTURE,
        "portee": ct.LOCALE,
        "droits": ["interrompre_utilisateur"],
        "genre_retour": ct.TEXTE,
        "genre_entrant": ct.AUCUN,
        # Une question posée à l'utilisateur est SA PROPRE autorisation
        # (§ 3.2) : la faire précéder d'une porte afficherait une première
        # fenêtre demandant la permission d'ouvrir la seconde.
        "sa_propre_autorisation": True,
        "memorisable": True,
    },
]

DROITS_CORPS: list[mf.Droit] = [
    mf.Droit(cle="interrompre_utilisateur",
             libelle="Me poser une question",
             genre=ct.AUCUN, risque=ct.LECTURE,
             aide="Le modèle peut t'interrompre pour arbitrer. Se règle une "
                  "fois, pas appel par appel."),
]


# ============================================================================
# Une entrée du registre
# ============================================================================
@dataclass
class Entree:
    manifeste: mf.Manifeste
    etat: str = DECOUVERT
    motif: str = ""
    instance: Optional[ct.Module] = None
    schema: list[dict] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.manifeste.id

    @property
    def nom(self) -> str:
        """Le nom sous lequel sa CONFIGURATION est rangée — § 11.1.

        Trois noms cohabitent, et les confondre coûte cher :

          • la CLÉ du registre — pour DÉSIGNER. Qualifiée `ai.<id>` le jour où
            deux espaces portent le même nom court ;
          • le NOM DE CONFIGURATION — pour STOCKER, sous `<espace>.<nom>`.
            L'espace sépare déjà, donc il n'est jamais qualifié ;
          • l'ID — pour PRÉFIXER LES OUTILS, et lui seul.

        Un manifeste dont l'id a été refusé n'a plus d'id ; il a toujours un
        dossier, et c'est là que l'utilisateur ira cocher sa case.
        """
        m = self.manifeste
        if m.valide and m.id:
            return m.id
        return m.racine.name if m.racine else (m.id or "")

    @property
    def espace(self) -> str:
        return self.manifeste.espace

    def __repr__(self):
        return f"<{self.espace}.{self.id} {self.etat}" + \
               (f" : {self.motif}>" if self.motif else ">")


# ============================================================================
# Le registre
# ============================================================================
class Registre:
    """Découvre les mods d'un ou plusieurs dossiers et les tient à jour."""

    def __init__(self, dossiers: dict[str, Path], cfg: Config,
                 hote: Optional[ct.Hote] = None,
                 version_corps: str = VERSION_CORPS,
                 plateforme: str = ""):
        # {"mcp": Path("MCP"), "ai": Path("AIConnector")}
        self.dossiers = {k: Path(v) for k, v in dossiers.items()}
        self.cfg = cfg
        self.hote = hote
        self.version_corps = version_corps
        self.plateforme = plateforme or sys.platform
        self.entrees: dict[str, Entree] = {}

    # -- 1. découvrir, SANS importer ----------------------------------------
    def decouvrir(self) -> list[Entree]:
        """Lit les manifestes. **Aucun `import` n'a lieu ici.**"""
        self.entrees.clear()

        # Premier passage : on ramasse, on ne range pas encore. Le rangement
        # dépend de ce qu'on aura trouvé AILLEURS (voir juste en dessous), donc
        # il ne peut pas se décider dossier par dossier.
        trouves: list[tuple[str, Path, mf.Manifeste]] = []
        for espace, dossier in self.dossiers.items():
            if not dossier.is_dir():
                continue
            for chemin in sorted(dossier.iterdir()):
                m = self._manifeste_de(chemin)
                if m is None:
                    continue
                if m.type and m.espace != espace:
                    m.erreurs.append(
                        f"déposé dans {dossier.name}/ alors que son type "
                        f"« {m.type} » appartient à l'espace « {m.espace} »")
                trouves.append((espace, chemin, m))

        # Un id porté dans les DEUX espaces n'est pas un conflit : le § 11.1
        # leur donne deux préfixes, `ai.poste` et `mcp.poste` ne se marchent
        # pas dessus. C'est son NOM COURT qui devient ambigu — et laisser le
        # nom court désigner l'un des deux faisait trancher l'ordre du
        # dictionnaire passé par l'appelant, donc rien. Le nom court disparaît
        # alors, et les deux se nomment en entier.
        espaces_par_id: dict[str, set[str]] = {}
        for _, _, m in trouves:
            if m.valide and m.id:
                espaces_par_id.setdefault(m.id, set()).add(m.espace)
        ambigus = {i for i, e in espaces_par_id.items() if len(e) > 1}
        if ambigus:
            logger.info("🧩 %s : porté dans les deux espaces — à nommer "
                        "« ai.<id> » ou « mcp.<id> »", ", ".join(sorted(ambigus)))

        for espace, chemin, m in trouves:
            if m.valide and m.id:
                cle = f"{m.espace}.{m.id}" if m.id in ambigus else m.id
            else:
                # Un manifeste invalide est rangé sous le nom de son DOSSIER,
                # pas sous l'id qu'il prétend porter : cet id-là vient d'être
                # refusé, et l'utilisateur cherchera le mod là où il l'a
                # déposé.
                cle = chemin.name
            if cle in self.entrees:
                # Le SECOND est refusé, et c'est lui qu'on grise — sous le nom
                # de son dossier, là où l'utilisateur l'a déposé et où il ira
                # le chercher. Noter le défaut sur le premier accuserait
                # l'innocent et rendrait son manifeste invalide alors qu'il
                # reste chargeable ; le laisser tomber sans trace ferait
                # chercher dans l'onglet un mod qui n'y figure pas.
                #
                # On n'arrive ici que pour un doublon DANS LE MÊME espace : le
                # même id porté par les deux espaces a reçu, plus haut, une clé
                # qualifiée pour chacun.
                m.erreurs.append(
                    f"un autre mod porte déjà l'id « {cle} » — celui-ci "
                    "est refusé : l'id sert de préfixe de configuration "
                    "et d'outil, deux mods ne peuvent pas le partager")
                self.entrees[self._refuge(chemin.name)] = Entree(
                    m, GRISE, " ; ".join(m.erreurs))
                continue
            self.entrees[cle] = self._juger(m)
        return list(self.entrees.values())

    def _refuge(self, nom: str) -> str:
        """Une clé libre pour un mod refusé — il doit rester VISIBLE."""
        cle, n = nom, 2
        while cle in self.entrees:
            cle, n = f"{nom}~{n}", n + 1
        return cle

    def _cle(self, ident: str) -> Optional[str]:
        """Résout un nom en clé de registre. None si inconnu OU ambigu.

        Le nom court reste la façon normale de désigner un mod — il n'y en a
        qu'un, presque toujours. Il ne cesse de suffire que le jour où deux
        espaces le portent, et ce jour-là il vaut mieux ne rien faire que de
        faire la mauvaise moitié du travail.
        """
        if ident in self.entrees:
            return ident
        candidats = [k for k in self.entrees if k.rpartition(".")[2] == ident]
        return candidats[0] if len(candidats) == 1 else None

    def _entree(self, ident: str) -> tuple[Optional[Entree], str]:
        cle = self._cle(ident)
        if cle is not None:
            return self.entrees[cle], ""
        homonymes = sorted(k for k in self.entrees
                           if k.rpartition(".")[2] == ident)
        if homonymes:
            return None, (f"« {ident} » désigne deux modules — précise : "
                          + " ou ".join(f"« {h} »" for h in homonymes))
        return None, f"aucun module « {ident} »"

    def _manifeste_de(self, chemin: Path) -> Optional[mf.Manifeste]:
        # Ni dossier technique, ni fichier privé. `__pycache__` naît TOUT SEUL
        # dans MCP/ dès qu'un fichier isolé est chargé : sans ce filtre, chaque
        # poste finirait par afficher une ligne grisée « aucun manifeste.json »
        # que personne ne peut corriger — et qui apprend à ignorer le gris,
        # c'est-à-dire à ignorer les vrais motifs.
        if chemin.name.startswith(("_", ".")):
            return None
        if chemin.is_dir():
            return mf.lire(chemin / "manifeste.json")
        if chemin.suffix == ".py":
            # Le fichier isolé n'a pas de manifeste sur le disque : on en
            # SYNTHÉTISE un, minimal, et il n'obtient AUCUN droit. Un mod qui
            # veut des droits écrit un manifeste — c'est le prix de la
            # Règle 2, et il est modique.
            #
            # `racine=chemin` — LE FICHIER, pas son dossier. En pointant le
            # dossier, `_classe()` y cherchait d'abord `mod.py` puis
            # `__init__.py` : le jour où quelqu'un dépose un `MCP/__init__.py`
            # (ce que fait n'importe quel outillage Python), TOUS les fichiers
            # isolés du dossier chargeaient ce fichier-là. Au mieux ils
            # mouraient tous ensemble sur « aucune classe de module trouvée » ;
            # au pire deux mods isolés se voyaient attribuer la MÊME classe, et
            # l'un répondait sous le nom de l'autre.
            #
            # Le nom du fichier DEVIENT l'identifiant : il subit donc le même
            # examen qu'un « id » de manifeste. Sans lui, `MCP/mon.outil.py`
            # obtenait l'identifiant « mon.outil », et `mcp.mon.outil.actif`
            # allait s'écrire dans la section d'un module « mon » — la seule
            # chose que `_ID_VALIDE` existe pour empêcher, contournée par la
            # porte de service.
            if not mf.id_valide(chemin.stem):
                return mf.Manifeste(
                    id="", nom=chemin.stem, type=mf.TYPE_MCP, racine=chemin,
                    version="0.0.0",
                    erreurs=[f"« {chemin.name} » : le nom du fichier sert "
                             "d'identifiant et doit valoir "
                             "[a-z][a-z0-9_]{0,31} — il sert de préfixe de "
                             "configuration et d'outil"])
            return mf.Manifeste(id=chemin.stem, nom=chemin.stem,
                                type=mf.TYPE_MCP, racine=chemin,
                                version="0.0.0")
        return None

    def _juger(self, m: mf.Manifeste) -> Entree:
        """Décide si l'on peut seulement envisager de charger — sans charger."""
        if not m.valide:
            return Entree(m, GRISE, " ; ".join(m.erreurs))
        ok, motif = m.compatible(self.version_corps, self.plateforme)
        if not ok:
            return Entree(m, GRISE, motif)
        manquantes = self._dependances_absentes(m)
        if manquantes:
            # VÉRIFIÉES, jamais installées en silence. Installer des paquets à
            # l'insu de l'utilisateur sur un poste hospitalier n'est pas
            # envisageable (§ 15).
            return Entree(m, GRISE,
                          "dépendance(s) absente(s) : " + ", ".join(manquantes))
        actif = self.cfg.actif(m.espace, m.id)
        return Entree(m, INACTIF if not actif else DECOUVERT)

    @staticmethod
    def _dependances_absentes(m: mf.Manifeste) -> list[str]:
        # LE CACHE D'IMPORT SE VIDE D'ABORD. Python garde en mémoire le contenu
        # des dossiers qu'il a déjà parcourus : un paquet installé PENDANT que
        # l'application tourne — le cas même de « Relire les connecteurs », qu'on
        # clique juste après un `pip install` — pouvait rester introuvable, et
        # l'écran répétait « dépendance absente » sur une dépendance présente.
        # C'est le cas que la documentation d'`importlib` décrit mot pour mot.
        importlib.invalidate_caches()
        absentes = []
        for dep in m.dependances:
            nom = dep.split("==")[0].split(">=")[0].split("[")[0].strip()
            if not nom:
                continue
            try:
                trouve = importlib.util.find_spec(nom) is not None
            except (ImportError, ValueError):
                trouve = False
            if not trouve:
                absentes.append(dep)
        return absentes

    # -- 2. activer ---------------------------------------------------------
    def activer(self, ident: str) -> tuple[bool, str]:
        """Importe, construit, démarre. Isole toute panne.

        **Un mod qui plante tombe seul.** Aucune exception ne remonte d'ici :
        elle deviendrait la panne de la session, alors que c'est la panne d'un
        module — et l'utilisateur chercherait le remède au mauvais endroit.
        """
        e, motif = self._entree(ident)
        if e is None:
            return False, motif
        if e.etat == GRISE:
            return False, e.motif
        if e.etat == ACTIF:
            return True, ""

        m = e.manifeste
        if m.externe:
            # Un serveur adopté ne s'importe pas : il se monte. Le montage
            # appartient à l'étape 7 ; ici on retient sa ligne de commande,
            # ce qui suffit à prouver que le paramétrage l'atteint (§ 8.5).
            e.etat, e.motif, e.instance = ACTIF, "", None
            e.schema = list(m.config)
            self.cfg.ecrire(f"{m.espace}.{e.nom}.actif", True)
            return True, ""

        # `BaseException`, et non `Exception` : `sys.exit()` à l'import d'un mod
        # — une ligne qu'un auteur négligent écrit sans y penser — lève
        # `SystemExit`, qui n'hérite PAS d'`Exception`. Elle traversait donc les
        # quatre rattrapages ci-dessous, remontait à l'appelant et arrêtait
        # l'application entière, sans un mot sur le mod responsable : l'exact
        # contraire de « il tombe seul ». Un mod hostile obtenait le même effet
        # en levant sa propre classe dérivée de `BaseException`.
        #
        # `KeyboardInterrupt` est la seule qu'on relance : c'est l'utilisateur
        # qui parle, pas le mod, et l'avaler ferait d'un ⏹ un mod « en panne ».
        try:
            classe = self._classe(m)
        except KeyboardInterrupt:
            raise
        except BaseException as ex:
            return self._panne(e, "chargement", ex)
        if classe is None:
            e.etat, e.motif = GRISE, "aucune classe de module trouvée"
            return False, e.motif

        # Deux sources, et les DEUX comptent. Le manifeste se lit sans rien
        # importer — c'est lui qui permet d'afficher les réglages d'un mod
        # décoché ; `schema_config()` sert à ce qui ne s'écrit pas en JSON, un
        # champ « choix » dont les options se relèvent à chaud. N'en lire
        # qu'une ferait qu'un champ déclaré au manifeste s'afficherait sans
        # jamais être collecté — le défaut qui a rendu la validation vocale
        # inatteignable, sous un autre costume.
        try:
            en_code = list(classe.schema_config() or [])
        except KeyboardInterrupt:
            raise
        except BaseException as ex:
            return self._panne(e, "schema_config", ex)
        cles_code = {c.get("cle") for c in en_code if isinstance(c, dict)}
        e.schema = [c for c in m.config
                    if isinstance(c, dict) and c.get("cle") not in cles_code]
        e.schema += en_code                       # le code affine, il n'efface pas

        # L'instantané remis au module porte ses défauts DÉCLARÉS sous ce qui
        # est écrit. Sans cela, un mod fraîchement déposé recevrait un
        # dictionnaire vide alors que son schéma annonce des valeurs, et il
        # devrait les répéter dans son code — deux endroits pour la même
        # valeur, donc deux valeurs, un jour.
        instantane = {c["cle"]: c["defaut"] for c in e.schema
                      if isinstance(c, dict) and c.get("cle")
                      and c.get("defaut") is not None
                      and c.get("type") != "secret"}
        instantane.update(self.cfg.config_module(m.espace, e.nom))
        try:
            instance = classe(instantane, self._vue(e))
        except KeyboardInterrupt:
            raise
        except BaseException as ex:
            return self._panne(e, "construction", ex)

        try:
            ok, motif = instance.demarrer()
        except KeyboardInterrupt:
            raise
        except BaseException as ex:
            return self._panne(e, "demarrer", ex)

        if not ok:
            # Il ne devient PAS actif, donc ses outils n'entrent pas au
            # catalogue. Griser dans l'onglet n'est pas ne pas déclarer : un
            # mod déclaré et mort rend sept outils qui échouent tous, dont le
            # modèle conclut à une panne réseau (§ 6.3).
            e.etat, e.motif, e.instance = GRISE, motif or "démarrage refusé", None
            logger.warning("🧩 %s n'a pas démarré : %s", m.id, e.motif)
            return False, e.motif

        e.instance, e.etat, e.motif = instance, ACTIF, ""
        self.cfg.ecrire(f"{m.espace}.{e.nom}.actif", True)
        logger.info("🧩 %s actif (%s)", m.id, m.version)
        # ET CE QU'IL A À DIRE REMONTE. On rendait `""` : un mod qui démarre
        # ET a quelque chose à signaler — « le compte réglé n'est pas proposé
        # par la page, qui offre celui-ci et celui-là » — était réduit au
        # silence par le seul fait d'avoir réussi. On cherchait ensuite la
        # panne dans la page, faute d'avoir lu la phrase qui nommait le
        # réglage.
        return True, motif or ""

    def _vue(self, e: Entree):
        """La façade prêtée à CE module — jamais l'objet partagé. § 6.4.

        `HoteCorps` porte les services du corps ; ce qu'on met en main d'un mod
        est une VUE liée à son identité et à son manifeste. Passer l'objet
        partagé donnerait à chaque module la façade de tous les autres : il
        pourrait dire qui il est, donc mentir, et les trois gardes du § 6.4 —
        « il n'écrit que chez lui », « il ne lit pas le voisin », « le droit
        doit être déclaré » — n'auraient plus rien sur quoi s'appuyer.

        Un hôte sans `pour()` est un double de banc : on le passe tel quel.
        """
        pour = getattr(self.hote, "pour", None)
        return pour(e) if callable(pour) else self.hote

    def _panne(self, e: Entree, ou: str, ex: BaseException) -> tuple[bool, str]:
        motif = f"{ou} : {type(ex).__name__} — {ex}"
        e.etat, e.motif, e.instance = EN_PANNE, motif, None
        logger.error("🧩 %s est tombé (%s)\n%s", e.id, ou,
                     "".join(traceback.format_exception_only(type(ex), ex)))
        return False, motif

    def desactiver(self, ident: str) -> None:
        e, _ = self._entree(ident)
        if e is None:
            return
        if e.instance is not None:
            try:
                e.instance.fermer()
            except KeyboardInterrupt:
                raise
            except BaseException as ex:                   # noqa: BLE001
                # Un `fermer()` qui lève ne doit pas empêcher de le REFERMER :
                # on note, on oublie l'instance, on décoche. Et `BaseException`
                # pour la même raison qu'à l'activation — `sys.exit()` dans un
                # `fermer()` emportait l'arrêt de l'application.
                logger.warning("🧩 %s a levé en se fermant : %s", ident, ex)
        e.instance, e.etat = None, INACTIF
        self.cfg.ecrire(f"{e.espace}.{e.nom}.actif", False)

    def activer_les_coches(self, espaces: Optional[Sequence[str]] = None
                           ) -> dict[str, str]:
        """Active ce que l'utilisateur a coché. Rend les échecs.

        `espaces` restreint aux espaces nommés — et ce n'est pas un raffinement.
        Un connecteur `ai` DÉMARRE UN NAVIGATEUR : l'activer au montage de la
        fenêtre ouvrait Edge avant que l'interface n'existe, et le sélecteur de
        compte Microsoft posait sa question sur le fil d'interface, c'est-à-dire
        sur celui qui doit l'afficher. La fenêtre se figeait avant d'être là.

        Un cerveau s'ouvre au ▶ Démarrer, avec la session, sur un fil de
        travail — comme les moteurs de la voix. Quelqu'un venu régler son micro
        n'a pas à voir une console s'ouvrir.
        """
        echecs = {}
        for ident, e in self.entrees.items():
            if espaces is not None and e.espace not in espaces:
                continue
            # `e.id`, jamais la clé du registre : celle-ci est qualifiée quand
            # deux espaces portent le même nom, et la configuration, elle, est
            # déjà rangée PAR espace (§ 11.1). Interroger `mcp.<espace>.<id>`
            # rendrait toujours faux, donc décocherait tout en silence.
            if not self.cfg.actif(e.espace, e.nom):
                if e.etat == ACTIF:
                    # Décoché en séance : on le REFERME. Le marquer inactif
                    # sans appeler `fermer()` laisserait tourner ses crochets,
                    # ses poignées et son sous-processus pendant que l'onglet
                    # le dit éteint — un réglage qui s'affiche et n'agit pas.
                    self.desactiver(ident)
                elif e.etat != GRISE:
                    e.etat = INACTIF
                continue
            ok, motif = self.activer(ident)
            if not ok:
                echecs[ident] = motif
        return echecs

    def _classe(self, m: mf.Manifeste) -> Optional[type]:
        """Importe le mod et rend SA classe d'entrée."""
        racine = m.racine or Path(".")
        candidats = [racine / nom for nom in ENTREES]
        candidats.append(racine / f"{m.id}.py")
        if racine.is_file():
            candidats.insert(0, racine)
        fichier = next((c for c in candidats if c.is_file()), None)
        if fichier is None:
            # Et RIEN d'autre. Le repli précédent allait chercher
            # `<dossier parent>/<id>.py`, c'est-à-dire HORS du répertoire du
            # mod : `MCP/paisible/manifeste.json` déclarant `id: "poste"` et
            # dépourvu d'entrée exécutait `MCP/poste.py`, le code d'un voisin,
            # sous sa propre identité et sa propre configuration. On installe
            # en déposant UN dossier (§ 6.1) ; ce qu'il contient est ce qu'on a
            # accepté d'exécuter, et le reste ne l'est pas. Le fichier isolé,
            # lui, passe par `racine.is_file()` ci-dessus.
            return None
        nom_module = f"_mod_{m.espace}_{m.id}"
        # Le dossier du mod devient un PAQUET. Sans cela, `from . import
        # clavier` lève « attempted relative import with no known parent
        # package » : un mod ne pourrait pas se découper en plusieurs fichiers
        # alors que le § 6.1 l'y invite, et il devrait écrire un chemin absolu
        # — donc connaître le nom du dossier où on l'a déposé, ce qu'il ne
        # peut pas savoir, puisqu'on l'installe en le déposant.
        #
        # Les sous-modules sont cherchés dans SON dossier et nulle part
        # ailleurs : un mod n'importe pas son voisin par ce chemin.
        paquet = [str(racine)] if not racine.is_file() else None
        spec = importlib.util.spec_from_file_location(
            nom_module, fichier, submodule_search_locations=paquet)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        sys.modules[nom_module] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            # Un mod qui lève en s'exécutant ne laisse pas un module à moitié
            # construit dans la table des imports : celui qui l'importerait
            # ensuite croirait tenir un mod chargé. Il tombe seul, y compris
            # de la table.
            sys.modules.pop(nom_module, None)
            raise
        base = ct.ConnecteurIA if m.type == mf.TYPE_AI else ct.ServiceMCP
        # `Module` explicite d'abord : un mod peut vouloir le nommer.
        for attr in ("Mod", "Module", "Service", "Connecteur"):
            c = getattr(module, attr, None)
            if isinstance(c, type) and issubclass(c, base):
                return c
        for c in vars(module).values():
            if isinstance(c, type) and issubclass(c, base) and \
                    c not in (base, ct.Module):
                return c
        return None

    # -- 3. ce que le corps en tire -----------------------------------------
    def module(self, ident: str) -> Optional[ct.Module]:
        e, _ = self._entree(ident)
        return e.instance if e and e.etat == ACTIF else None

    def cerveau(self) -> tuple[Optional[ct.Module], str]:
        """Le connecteur `ai` BRANCHÉ, et ce qu'il faut dire s'il n'y en a pas.

        Il n'existait pas, et son absence se voyait à l'usage : on cochait un
        connecteur, il s'activait, et rien ne lui était jamais envoyé — parce
        que personne, nulle part, ne savait répondre à « quel est le cerveau ? ».
        `ai.actif` n'était lu que pour écrire un libellé dans la barre d'état.

        **Le nom de CONFIGURATION, pas la clé du registre** (§ 11.1) : la clé
        est qualifiée `ai.<id>` le jour où les deux espaces portent le même nom
        court, et interroger le registre avec le nom court rendrait alors None
        sans que rien ne le dise.

        Rend `(None, motif)` plutôt que `None` seul : « aucun cerveau branché »,
        « il n'a pas démarré » et « il n'y en a aucun d'installé » ne se
        corrigent pas au même endroit, et l'utilisateur doit lire lequel.
        """
        entrees_ai = [(cle, e) for cle, e in self.entrees.items()
                      if e.espace == "ai"]
        if not entrees_ai:
            return None, ("aucun connecteur n'a été trouvé dans AIConnector/ — "
                          "il n'y a aucun cerveau à brancher")
        nom = str(self.cfg.lire("ai.actif", "") or "").strip()
        if not nom:
            return None, ("aucun cerveau n'est branché — choisis-en un dans "
                          "l'onglet 🧠 Cerveau")
        cle = next((c for c, e in entrees_ai if e.nom == nom), None)
        if cle is None:
            return None, (f"« {nom} » est réglé comme cerveau mais ne se "
                          f"trouve plus dans AIConnector/")
        instance = self.module(cle)
        if instance is None:
            e = self.entrees[cle]
            return None, (f"« {nom} » est choisi mais n'a pas démarré : "
                          f"{e.motif or e.etat}")
        return instance, ""

    def capacites_du_cerveau(self) -> tuple[dict, str]:
        """Ce que le cerveau actif DÉCLARE savoir faire, et son nom.

        Rend `({}, "")` quand il n'y en a pas : « aucun cerveau » n'est pas
        « un cerveau sans capacité », et l'appelant doit pouvoir le distinguer
        par le nom, qui est alors vide.

        **Le manifeste se lit, même quand le mod n'a pas démarré.** C'est
        voulu : une case grisée doit l'être dès l'onglet, avant tout ▶, et le
        manifeste est lu bien avant qu'un seul `import` n'ait eu lieu (§ 1 de
        ce fichier). Demander l'instance ferait griser toutes les capacités du
        monde tant que la session n'est pas lancée.
        """
        nom = str(self.cfg.lire("ai.actif", "") or "").strip()
        if not nom:
            return {}, ""
        for _cle, e in self.entrees.items():
            if e.espace == "ai" and e.nom == nom:
                return dict(getattr(e.manifeste, "capacites", {}) or {}), nom
        return {}, nom

    def actifs(self) -> list[Entree]:
        return [e for e in self.entrees.values() if e.etat == ACTIF]

    def etats(self) -> dict[str, tuple[str, str]]:
        return {i: (e.etat, e.motif) for i, e in self.entrees.items()}

    def droits(self) -> dict[str, list[mf.Droit]]:
        """Ce que l'onglet affiche : une ligne par droit, par module.

        Le corps y figure sous la clé « core » — ses droits vont dans l'onglet
        Poste, pas Agentique, mais ils existent et se règlent (§ 4.7).
        """
        out: dict[str, list[mf.Droit]] = {"core": list(DROITS_CORPS)}
        for ident, e in self.entrees.items():
            if e.etat in (ACTIF, INACTIF):
                out[ident] = list(e.manifeste.droits)
        return out

    def angles_morts(self) -> dict[str, list[str]]:
        """Ce que chaque mod déclare qu'on ne verra pas de lui — pour le journal.

        **La clé est l'identifiant du MANIFESTE, pas celui de l'entrée.** Le
        registre qualifie ses clés pour départager un `ai.copilot` d'un
        `mcp.copilot` (§ 8.5) ; le journal, lui, ne connaît que le `ID` que le
        connecteur porte. Rendre la clé qualifiée ferait chercher « copilot »
        dans une table qui n'offre que « ai.copilot » — et le journal
        conclurait qu'aucun angle mort n'est déclaré, ce qui est la seule
        erreur que cette table existe pour empêcher.

        Un mod SANS angle mort déclaré n'apparaît pas : c'est `couverture()`
        qui décide quoi en dire, et elle le dit à voix haute.
        """
        out: dict[str, list[str]] = {}
        for e in self.entrees.values():
            if e.etat in (ACTIF, INACTIF) and e.manifeste.angles_morts:
                out[e.manifeste.id] = list(e.manifeste.angles_morts)
        return out

    def outils(self) -> list[dict]:
        """Le catalogue unique — § 4.7.

        Trois sources agrégées : le CORPS, puis chaque MCP actif. Les
        `OUTILS_INTERNES` d'un connecteur ne passent pas par ici : ils sont
        déjà chez lui et le corps ne les déclare pas (§ 3.6).

        Chaque outil ressort NORMALISÉ (§ 3.3), avec le bon défaut d'omission :
        `destruction` pour ce que nous écrivons, `execution` pour ce qu'on
        déduit d'un serveur adopté.
        """
        catalogue: list[dict] = []
        vus: set[str] = set()

        for o in OUTILS_CORPS:
            # `du_corps=True` : seuls ces outils-là ont le droit de porter
            # `sa_propre_autorisation` (§ 3.2). Le même appel, sur le catalogue
            # d'un mod, refuse la revendication et écarte l'outil.
            n = ct.normaliser_outil(o, deduit=False, du_corps=True)
            n["source"] = "core"
            catalogue.append(n)
            vus.add(n["nom"])

        for _, e in self.entrees.items():
            if e.etat != ACTIF:
                continue
            m = e.manifeste
            if m.type == mf.TYPE_AI:
                continue
            # `e.id`, jamais la clé du registre : un outil s'appelle
            # « poste.saisir », et il garderait ce nom-là même le jour où un
            # connecteur homonyme force la clé à devenir « mcp.poste ». Le nom
            # d'un outil est ce que l'utilisateur a réglé ; il ne bouge pas
            # parce qu'un voisin est arrivé.
            ident = e.id
            bruts = self._outils_de(e)
            for o in bruts:
                # L'isolation vaut outil par outil, pas seulement mod par mod.
                # Ne rattraper que `ValueError` laissait un `AttributeError`
                # — un `nom` qui n'était pas une chaîne — sortir de `outils()`
                # et emporter le catalogue ENTIER : le corps perdait jusqu'à
                # `utilisateur.demander`, et le modèle se retrouvait sans
                # aucun outil à cause d'un seul mod mal écrit.
                try:
                    n = ct.normaliser_outil(o, deduit=m.externe)
                    nom = n["nom"]
                    if not nom.startswith(f"{ident}{SEPARATEUR}"):
                        nom = f"{ident}{SEPARATEUR}{nom}"
                except Exception as ex:                   # noqa: BLE001
                    logger.warning("🧩 %s : outil ignoré — %s", ident, ex)
                    continue
                if nom in vus:
                    logger.warning("🧩 %s : « %s » est déjà au catalogue — "
                                   "ignoré", ident, nom)
                    continue
                n["nom"], n["source"] = nom, ident
                # Un droit non déclaré au manifeste ne peut pas être demandé
                # (§ 3.2) : autant le dire au chargement plutôt qu'à l'appel.
                # Le DÉFAUT de chaque droit voyage avec l'outil : sans lui,
                # la porte retomberait sur « demander » pour tout, et un droit
                # déclaré « interdit » au manifeste s'ouvrirait à la première
                # question.
                n["droits_defaut"] = {d: (m.droit(d).defaut if m.droit(d)
                                          else ct.DEMANDER)
                                      for d in n["droits"]}
                inconnus = [d for d in n["droits"] if m.droit(d) is None]
                if inconnus:
                    logger.warning("🧩 %s réclame un droit non déclaré : %s",
                                   nom, ", ".join(inconnus))
                    n["droits_inconnus"] = inconnus
                catalogue.append(n)
                vus.add(nom)
        return catalogue

    def _outils_de(self, e: Entree) -> list[dict]:
        if e.manifeste.externe:
            # L'étape 7 les relèvera du serveur monté. Ici, rien : un serveur
            # adopté non monté n'a pas d'outils, et prétendre le contraire
            # ferait déclarer au modèle ce qui n'existe pas.
            return []
        if e.instance is None or not hasattr(e.instance, "outils"):
            return []
        try:
            return list(e.instance.outils() or [])
        except KeyboardInterrupt:
            raise
        except BaseException as ex:                       # noqa: BLE001
            # `BaseException` : un `outils()` qui lève `SystemExit` — ou une
            # exception maison qui n'hérite pas d'`Exception` — emportait le
            # CATALOGUE ENTIER, donc tous les outils de tous les mods, pour la
            # faute d'un seul. Il tombe seul, ici comme à l'activation.
            self._panne(e, "outils", ex)
            return []

    def schema(self, ident: str) -> list[dict]:
        e, _ = self._entree(ident)
        return list(e.schema) if e else []

    def ecrire_parametre(self, ident: str, cle: str, valeur
                         ) -> tuple[bool, str]:
        """Ce que `Hote.maj_parametre` appelle. Les trois gardes du § 6.4."""
        e, motif = self._entree(ident)
        if e is None:
            return False, motif
        # `e.id` : la configuration est rangée sous l'id du mod, pas sous la
        # clé du registre. Écrire sous « mcp.mcp.poste.config » rangerait le
        # réglage là où personne ne le relit — un champ qu'on remplit et qui
        # n'agit pas (§ 11.2, invariant 2).
        return self.cfg.ecrire_module(e.espace, e.nom, cle, valeur, e.schema)


__all__ = ["Registre", "Entree", "OUTILS_CORPS", "DROITS_CORPS", "SEPARATEUR",
           "DECOUVERT", "GRISE", "INACTIF", "ACTIF", "EN_PANNE",
           "VERSION_CORPS"]
