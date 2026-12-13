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
"""Le cerveau CLAUDE — le Claude Agent SDK. § 3.6, § 7.

Les deux autres connecteurs doivent fabriquer l'agentique : Copilot en écrivant
un catalogue dans une console et en relisant les trames, le cerveau local en
cadrant un protocole textuel. **Celui-ci n'a rien à fabriquer.** Le SDK tient
déjà la boucle, ses propres outils et son appel de fonction. Ce qu'il faut
écrire n'est donc pas un agent : c'est le **raccordement** d'un agent existant
à la politique du corps.

D'où trois pièces, et rien d'autre.

**Un pont** (`pont.py`) — le SDK est asynchrone et vivant, le corps est
synchrone et peut bloquer sur un humain.

**Une porte pour les outils DU SDK.** `Read`, `Bash`, `WebFetch`, `Task` : le
corps ne les a pas déclarés et aucun MCP ne les fournit. Ils passent par le
hook `PreToolUse`, qui les fait remonter à `hote.autoriser_interne()`.

> Le rappel `can_use_tool` du SDK aurait été le choix évident, et c'est un
> piège : il n'est PAS appelé pour les outils que le CLI juge déjà permis —
> `Read`, `Glob`, `Grep` passent seuls en mode `default`. C'est exactement la
> liste d'auto-accord que le § 3.6 règle 2 interdit de reconstruire, et elle
> serait rebâtie sans qu'une ligne de code la nomme. Le hook, lui, voit TOUS
> les appels.

**Un serveur MCP en processus pour les outils DU CORPS.** Nos MCP sont remis au
SDK comme un serveur ordinaire ; son gestionnaire ne fait qu'une chose : garer
l'appel et attendre. C'est l'orchestrateur qui autorise, exécute et filtre —
donc le sas s'applique, le piétinement se compte, les pièces rejetées
s'amendent. Un outil du corps garde SA politique alors qu'il est appelé de
l'intérieur d'un SDK, et c'est tout l'enjeu.

**La différence qui reste, et qu'on ne peut pas effacer** (§ 2.1) : le résultat
d'un outil interne entre dans le contexte du modèle À L'INTÉRIEUR du SDK. Le
corps n'en voit pas un octet, aucun sas ne s'applique — d'où `hors_sas: True`
sur chacun, et la mention que l'onglet affiche.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any, Iterator, Optional

from core import contrats as ct
from core.registre import SEPARATEUR
from core.voix import filtre_parole as fp

from . import pont

logger = logging.getLogger("mod.ai.claude")

# Le nom du serveur MCP en processus. Il fabrique le préfixe sous lequel le SDK
# voit nos outils : « mcp__corps__poste_saisir ».
SERVEUR = "corps"
PREFIXE = f"mcp__{SERVEUR}__"

# Ce qu'on laisse à un humain pour répondre à la porte, vu du CLI. Généreux :
# la porte a son propre délai (§ 9) et rend un refus quand il expire ; celui-ci
# ne doit surtout pas tomber le premier, sinon le CLI conclut à notre place.
DELAI_HOOK_S = 900.0

SYSTEME = ("Tu es un assistant vocal francophone. Tes réponses sont PRONONCÉES : "
           "pas d'URL, pas de markdown, pas de liste à puces, pas de tableau — "
           "des phrases courtes et naturelles. Avant une action longue, "
           "annonce-la en une phrase.")

# Les caractères qu'un nom d'outil MCP accepte. Les nôtres portent un point
# (« poste.saisir ») : il faut le traduire, et garder la correspondance.
_INTERDITS = re.compile(r"[^A-Za-z0-9_-]")

# Ce qu'une ligne de commande peut contenir de franchement destructeur. La
# liste n'est pas une sécurité — elle ne le serait pas — mais elle RELÈVE le
# risque, ce qui suffit à faire tomber le « Toujours » et à poser la question
# même quand l'utilisateur avait ouvert `executer`.
_DESTRUCTEUR = re.compile(
    r"\brm\s+(-\w*\s+)*-\w*[rf]|\bdel\s+/[sq]|\bformat\s|\bmkfs|\bdd\s+if=|"
    r"\bshutdown\b|\breboot\b|\brmdir\s+/s|Remove-Item[^|]*-Recurse|"
    r"\bcurl\b[^|]*\|\s*(ba)?sh|\bwget\b[^|]*\|\s*(ba)?sh|"
    r"\bgit\s+push\b[^|]*--force|\bDROP\s+(TABLE|DATABASE)\b",
    re.IGNORECASE)


class Mod(ct.ConnecteurIA):
    """Le connecteur. Il ne tranche jamais : il fait suivre (§ 3.6)."""

    ID = "claude"

    # § 3.6 — une liste de MÉTA, jamais de noms nus. Elle doit couvrir TOUS les
    # outils du SDK : un outil non déclaré échappe à tout réglage, donc il est
    # refusé, et le hook le dit plutôt que de le laisser passer.
    #
    # `hors_sas: True` partout, et ce n'est pas un détail de forme : le
    # résultat de ces outils n'atteint jamais le corps. L'onglet l'affiche.
    OUTILS_INTERNES: list[dict] = [
        {"nom": "Read", "risque": ct.LECTURE, "portee": ct.LOCALE,
         "droits": ["lire_fichier"], "genre_retour": ct.AUCUN,
         "hors_sas": True, "origine": "fichiers",
         "description": "Lire un fichier du poste."},
        {"nom": "Glob", "risque": ct.LECTURE, "portee": ct.LOCALE,
         "droits": ["lire_fichier"], "genre_retour": ct.AUCUN,
         "hors_sas": True, "origine": "fichiers",
         "description": "Lister des fichiers par motif."},
        {"nom": "Grep", "risque": ct.LECTURE, "portee": ct.LOCALE,
         "droits": ["lire_fichier"], "genre_retour": ct.AUCUN,
         "hors_sas": True, "origine": "fichiers",
         "description": "Chercher un motif dans des fichiers."},
        {"nom": "Write", "risque": ct.ECRITURE, "portee": ct.LOCALE,
         "droits": ["ecrire_fichier"], "genre_retour": ct.AUCUN,
         "hors_sas": True, "origine": "fichiers", "exige_apercu": True,
         "description": "Créer ou remplacer un fichier."},
        {"nom": "Edit", "risque": ct.ECRITURE, "portee": ct.LOCALE,
         "droits": ["ecrire_fichier"], "genre_retour": ct.AUCUN,
         "hors_sas": True, "origine": "fichiers", "exige_apercu": True,
         "description": "Modifier un fichier existant."},
        {"nom": "NotebookEdit", "risque": ct.ECRITURE, "portee": ct.LOCALE,
         "droits": ["ecrire_fichier"], "genre_retour": ct.AUCUN,
         "hors_sas": True, "origine": "fichiers", "exige_apercu": True,
         "description": "Modifier un carnet Jupyter."},
        # `accord_humain` : la classe « execution » interdit déjà le blanc-seing
        # (§ 3.3), mais le déclarer ici le dit aussi quand l'utilisateur a réglé
        # `executer` sur « autorisé » — la porte redemande quand même.
        {"nom": "Bash", "risque": ct.EXECUTION, "portee": ct.LOCALE,
         "droits": ["executer"], "genre_retour": ct.AUCUN, "hors_sas": True,
         "origine": "commande", "accord_humain": True, "memorisable": False,
         "exige_apercu": True,
         "description": "Exécuter une commande sur le poste."},
        {"nom": "BashOutput", "risque": ct.LECTURE, "portee": ct.LOCALE,
         "droits": ["executer"], "genre_retour": ct.AUCUN, "hors_sas": True,
         "origine": "commande",
         "description": "Relire la sortie d'une commande lancée en fond."},
        {"nom": "KillShell", "risque": ct.EXECUTION, "portee": ct.LOCALE,
         "droits": ["executer"], "genre_retour": ct.AUCUN, "hors_sas": True,
         "origine": "commande", "memorisable": False,
         "description": "Arrêter une commande lancée en fond."},
        {"nom": "WebSearch", "risque": ct.RESEAU, "portee": ct.SORTANTE,
         "droits": ["aller_sur_le_web"], "genre_retour": ct.AUCUN,
         "hors_sas": True, "origine": "navigation",
         "description": "Chercher sur le web."},
        {"nom": "WebFetch", "risque": ct.RESEAU, "portee": ct.SORTANTE,
         "droits": ["aller_sur_le_web"], "genre_retour": ct.AUCUN,
         "hors_sas": True, "origine": "navigation", "exige_apercu": True,
         "description": "Lire une page web."},
        # DEUX NOMS POUR LA MÊME DÉLÉGATION, et ce n'est pas une ceinture avec
        # des bretelles. Le CLI a renommé cet outil `Task` → `Agent` (le SDK
        # écrit « invokable via the Agent tool »), et la règle 1 du § 3.6
        # REFUSE tout outil non déclaré — à juste titre, puisqu'un outil sans
        # ligne dans l'onglet échapperait à tout réglage.
        #
        # Le renommage a donc rendu la délégation impossible, avec un motif
        # qui accusait le modèle d'employer un outil inconnu là où c'est notre
        # liste qui avait vieilli. Déclarer les deux fait que la version du CLI
        # cesse de décider si l'on sait déléguer — et le jour où `Task`
        # disparaît vraiment, il ne reste qu'une ligne morte, pas une panne.
        {"nom": "Agent", "risque": ct.EXECUTION, "portee": ct.LOCALE,
         "droits": ["deleguer"], "genre_retour": ct.AUCUN, "hors_sas": True,
         "origine": "agent", "accord_humain": True, "memorisable": False,
         "exige_apercu": True,
         "description": "Confier un travail à un sous-agent, qui lancera ses "
                        "propres outils — chacun repassera par cette porte."},
        {"nom": "Task", "risque": ct.EXECUTION, "portee": ct.LOCALE,
         "droits": ["deleguer"], "genre_retour": ct.AUCUN, "hors_sas": True,
         "origine": "agent", "accord_humain": True, "memorisable": False,
         "exige_apercu": True,
         "description": "L'ancien nom de « Agent ». Gardé pour les CLI qui "
                        "l'emploient encore ; même droit, même porte."},
        {"nom": "TodoWrite", "risque": ct.LECTURE, "portee": ct.LOCALE,
         "droits": ["noter"], "genre_retour": ct.AUCUN, "hors_sas": True,
         "origine": "agent",
         "description": "Tenir sa liste de tâches, sans effet hors du SDK."},
    ]

    # Le banc remplace la fabrique du client pour éprouver tout le raccordement
    # sans lancer le CLI ni parler au réseau. Ce n'est pas un contournement :
    # c'est la seule façon d'avoir des critères qui tournent en une seconde.
    _FABRIQUE = None

    def __init__(self, config, hote):
        super().__init__(config, hote)
        self._boucle: Optional[pont.Boucle] = None
        self._canal: Optional[pont.Canal] = None
        self._client = None
        # Le lecteur est PERMANENT, pas par tour (voir `_lire_toujours`).
        self._lecture = None
        # Un tour est-il en vol ? C'est ce qui sépare une parole du modèle —
        # qui appartient au tour — d'une fin de travail de fond, qui arrive
        # quand plus personne n'écoute et qui doit SONNER.
        self._en_tour = threading.Event()
        self._taches: dict[str, str] = {}
        self._ids = itertools.count(1)
        self._outils: list[dict] = []
        self._vers_corps: dict[str, str] = {}     # nom SDK → nom du corps
        self._debit = fp.Debit()
        self._vu_delta = False
        self._consigne = ""
        self._transcription = ""
        self._session = ""
        self._isole = False
        self._cle_api = ""
        self._verrou = threading.Lock()

    # ------------------------------------------------------------------
    @classmethod
    def schema_config(cls):
        # Le manifeste porte déjà le schéma. Le répéter ici garantirait qu'un
        # jour les deux ne disent plus la même chose (invariant 8).
        return []

    # ------------------------------------------------------------------
    # Démarrage
    # ------------------------------------------------------------------
    def demarrer(self) -> tuple[bool, str]:
        """Vérifie, prépare, et n'ouvre RIEN encore.

        La session s'ouvre à `declarer_outils()` — ou au premier tour si le
        canal est resté fermé. Ouvrir ici obligerait à rouvrir juste après,
        puisque le catalogue d'outils se remet au SDK à la connexion.
        """
        try:
            import claude_agent_sdk                            # noqa: F401
        except ImportError as e:
            return False, (f"claude-agent-sdk n'est pas installé ({e}) — la "
                           "dépendance est VÉRIFIÉE, jamais installée en "
                           "silence")

        ok, motif = self._authentifier()
        if not ok:
            return False, motif

        dossier = self._dossier()
        try:
            dossier.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return False, f"le dossier de travail « {dossier} » : {e}"

        self._boucle = pont.Boucle()
        self._canal = pont.Canal(self._boucle, logger)
        return True, f"{motif} — dossier de travail : {dossier}"

    def _authentifier(self) -> tuple[bool, str]:
        """Deux voies, et la clé n'est JAMAIS écrite (§ 11.3)."""
        voie = str(self.hote.reglage("auth", "abonnement") or "abonnement")
        if voie == "cle_api":
            cle = self.hote.secret("cle_api",
                                   "pour parler à l'API Anthropic")
            if not cle:
                # Renoncement de l'utilisateur : ce n'est pas une panne, et le
                # dire ainsi lui évite de chercher un défaut qui n'existe pas.
                return False, ("aucune clé API fournie — choisis "
                               "« abonnement » ou renseigne la clé")
            self._cle_api = cle
            return True, "authentifié par clé API (facturé au jeton)"
        self._cle_api = ""
        if os.environ.get("ANTHROPIC_API_KEY"):
            # Le réglage dit « abonnement » et l'environnement dit le
            # contraire. On ne tranche pas en silence : la facture, elle, ne
            # sera pas silencieuse.
            logger.warning(
                "🔑 ANTHROPIC_API_KEY est présent dans l'environnement alors "
                "que l'authentification est réglée sur « abonnement » — le "
                "CLI facturera l'API. Retire la variable, ou règle "
                "l'authentification sur « clé API » pour l'assumer.")
        return True, "authentifié par la session `claude login` (abonnement)"

    def _dossier(self) -> Path:
        brut = str(self.hote.reglage("dossier", "agent_workspace")
                   or "agent_workspace")
        p = Path(brut)
        if not p.is_absolute():
            p = Path(self.hote.workspace()).parent / p
        return p

    # ------------------------------------------------------------------
    # Ce que le connecteur DÉCLARE
    # ------------------------------------------------------------------
    def garanties(self) -> dict:
        """Un FAIT, pas une question (§ 7.3) — et un fait qu'on peut montrer.

        La case décochée n'est pas une panne : le cerveau reste utilisable en
        conversation seule. C'est le canal d'OUTILS qui se ferme, et le corps
        détruit la passerelle avec — sinon une trame trouvée dans une réponse
        resterait exécutable alors que le canal n'a jamais été ouvert.
        """
        exige = ct.coche(self.hote.reglage("sans_trace_exige", True))
        if exige is None:
            exige = True
        if not exige:
            return {"sans_trace": False, "local": False,
                    "motif": "la case « exiger une session sans trace » est "
                             "décochée — la session emprunte les réglages du "
                             "poste et sa transcription reste sur le disque"}
        if self._client is not None and not self._isole:
            return {"sans_trace": False, "local": False,
                    "motif": "la session ouverte n'a pas pu être isolée"}
        return {"sans_trace": True, "local": False,
                "motif": "session isolée : aucun réglage du poste chargé, "
                         "aucun serveur MCP tiers, aucune reprise de "
                         "conversation, transcription supprimée à la fermeture"}

    def capacites_media(self) -> dict:
        """Texte et images en blocs de contenu ; les fichiers, non.

        `fichier: "non"` est un choix, pas une limite du SDK. Rendre un CHEMIN
        à un modèle outillé de `Read` lui rend le fichier réouvrable **hors du
        sas** (§ 7.4) : la pièce aurait traversé la politique, et sa source
        resterait lisible à côté. Le corps convertit — PDF → texte — et ce
        qu'il produit repasse au sas au titre de son nouveau genre.
        """
        return {"texte": "natif", "image": "natif", "fichier": "non"}

    def limites(self) -> dict:
        return {"images_par_tour": 20,
                "tours_sdk": self._entier("tours_max", 30)}

    def etat(self) -> dict:
        return {"connecte": self._client is not None,
                "isole": self._isole,
                "en_tour": self._en_tour.is_set(),
                "taches_en_fond": len(self._taches),
                "sonnerie": self._sonnerie(),
                "outils_du_corps": len(self._outils),
                "session": self._session}

    # ------------------------------------------------------------------
    # Le canal d'outils
    # ------------------------------------------------------------------
    def declarer_outils(self, outils: list[dict]) -> tuple[bool, str]:
        """Chez un SDK, déclarer c'est OUVRIR la session avec le catalogue.

        Pas de conversation à mener comme chez Copilot : le catalogue part en
        une fois, dans les options. Mais l'échec reste possible — le CLI peut
        ne pas démarrer — et il se dit, parce que le corps n'ouvre la porte des
        outils qu'en cas de succès (§ 7.1).
        """
        self._outils = list(outils or [])
        ok, motif = self._reconnecter()
        if not ok:
            self._outils = []
            return False, motif
        if not self._outils:
            return True, "aucun outil du corps — le SDK garde les siens"
        return True, (f"{len(self._outils)} outil(s) du corps remis au SDK, "
                      f"{len(self.OUTILS_INTERNES)} outil(s) internes sous "
                      "la porte")

    def reconnecter(self) -> tuple[bool, str]:
        return self._reconnecter()

    def _reconnecter(self) -> tuple[bool, str]:
        self._fermer_client()
        return self._ouvrir()

    def _assurer(self) -> tuple[bool, str]:
        if self._client is not None:
            return True, ""
        # Le canal est resté fermé (garantie refusée, § 7.3) : le cerveau doit
        # rester utilisable en conversation seule, donc on ouvre sans outils.
        return self._ouvrir()

    def _ouvrir(self) -> tuple[bool, str]:
        if self._boucle is None:
            return False, "le connecteur n'a pas démarré"
        try:
            options = self._options()
        except Exception as e:                                # noqa: BLE001
            return False, f"options illisibles : {e}"
        fabrique = self.__class__._FABRIQUE or _client_sdk
        # AVANT le premier lancement : le SDK lance `claude.exe` deux fois (la
        # vérification de version, puis la session), et les deux passent par
        # le même appel.
        pose, motif = _lancer_sans_fenetre()
        if not pose and os.name == "nt":
            logger.warning("🪟 le lancement « sans fenêtre » n'a pas pu être "
                           "posé (%s) : depuis l'exécutable fenêtré, une "
                           "console s'ouvrira pour `claude.exe` — la fermer "
                           "coupe la session", motif)
        try:
            client = fabrique(options)
            self._boucle.executer(client.connect(), delai=120)
        except Exception as e:                                # noqa: BLE001
            return False, (f"la session Claude n'a pas pu s'ouvrir : {e} — "
                           "vérifie `claude login`, ou la clé API")
        self._client = client
        # Le lecteur démarre AVEC la session et ne s'arrête qu'avec elle.
        # Un lecteur par tour — `receive_response()`, qui s'arrête au
        # `ResultMessage` — laisserait sans lecteur tout ce qui arrive ENTRE
        # deux tours : c'est-à-dire précisément la fin des travaux de fond,
        # donc tout l'intérêt de la sonnerie. Pire, ces messages non lus
        # seraient rendus en tête du tour SUIVANT, comme s'ils venaient de se
        # produire.
        self._lecture = self._boucle.lancer(self._lire_toujours())
        return True, "session ouverte"

    # ------------------------------------------------------------------
    def _options(self):
        """Les `ClaudeAgentOptions`. C'est ici que l'isolation se décide."""
        from claude_agent_sdk import ClaudeAgentOptions, HookMatcher

        exige = ct.coche(self.hote.reglage("sans_trace_exige", True))
        self._isole = True if exige is None else bool(exige)

        serveurs = {}
        if self._outils:
            serveurs[SERVEUR] = self._serveur()

        opts: dict[str, Any] = {
            "cwd": str(self._dossier()),
            "system_prompt": self._consigne or SYSTEME,
            "mcp_servers": serveurs,
            # Tous les outils du SDK sont OFFERTS — il n'y a aucune raison
            # d'en priver le modèle. Ce qui change, c'est que pas un ne
            # s'exécute sans passer par la porte du corps.
            "tools": [o["nom"] for o in self.OUTILS_INTERNES],
            # Vide, et ce vide est la règle 2 du § 3.6 : la moindre entrée ici
            # serait un outil qui s'exécute sans que l'onglet Cerveau ait son
            # mot à dire.
            "allowed_tools": [],
            "permission_mode": "default",
            "include_partial_messages": True,
            "hooks": {
                "PreToolUse": [HookMatcher(hooks=[self._avant_outil],
                                           timeout=DELAI_HOOK_S)],
                "UserPromptSubmit": [HookMatcher(hooks=[self._au_depart])],
                "Notification": [HookMatcher(hooks=[self._notifier])],
            },
        }

        modele = str(self.hote.reglage("modele", "") or "").strip()
        if modele:
            opts["model"] = modele
        effort = str(self.hote.reglage("effort", "medium") or "").strip()
        if effort and effort != "auto":
            opts["effort"] = effort
        reflexion = str(self.hote.reglage("reflexion", "auto") or "").strip()
        if reflexion in ("adaptive", "disabled"):
            opts["thinking"] = {"type": reflexion}
        tours = self._entier("tours_max", 30)
        if tours > 0:
            opts["max_turns"] = tours
        budget = self._decimal("budget_usd", 0.0)
        if budget > 0:
            opts["max_budget_usd"] = budget

        if self._isole:
            # Trois verrous, et chacun ferme une porte différente : les
            # réglages du poste (qui peuvent porter des règles d'auto-accord),
            # les serveurs MCP tiers du projet, et la reprise d'une
            # conversation antérieure.
            opts["setting_sources"] = []
            opts["strict_mcp_config"] = True
            opts["continue_conversation"] = False
            opts["skills"] = []

        if self._cle_api:
            # Dans l'environnement du SOUS-PROCESSUS, jamais dans le nôtre :
            # une clé posée sur `os.environ` fuiterait vers tout ce que ce
            # programme lance ensuite.
            opts["env"] = {"ANTHROPIC_API_KEY": self._cle_api}

        return ClaudeAgentOptions(**opts)

    def _serveur(self):
        """Nos MCP, vus du SDK comme un serveur en processus."""
        from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server

        self._vers_corps = {}
        outils = []
        for o in self._outils:
            nom_corps = o.get("nom") or ""
            if not nom_corps:
                continue
            nom_sdk = _nom_sdk(nom_corps, self._vers_corps)
            self._vers_corps[nom_sdk] = nom_corps
            outils.append(SdkMcpTool(
                name=nom_sdk,
                description=o.get("description") or nom_corps,
                input_schema=_schema(o.get("schema")),
                handler=self._gestionnaire(nom_corps)))
        return create_sdk_mcp_server(name=SERVEUR, version="1.0.0",
                                     tools=outils)

    def _gestionnaire(self, nom_corps: str):
        """Le gestionnaire d'UN outil du corps. Il ne fait qu'attendre.

        Il n'autorise pas, n'exécute pas, ne filtre pas : c'est l'orchestrateur
        qui fait les trois, avec la porte et le sas. Ici on gare l'appel, et
        l'on rend au SDK ce que le corps a bien voulu laisser remonter.
        """
        async def _appeler(arguments: dict) -> dict:
            appel = ct.AppelOutil(id=str(next(self._ids)), nom=nom_corps,
                                  arguments=dict(arguments or {}))
            try:
                resultat = await self._canal.garer(appel)
            except asyncio.CancelledError:
                raise
            except Exception as e:                            # noqa: BLE001
                return {"content": [{"type": "text",
                                     "text": f"« {nom_corps} » : {e}"}],
                        "is_error": True}
            return _reponse_mcp(resultat)
        return _appeler

    # ------------------------------------------------------------------
    # Les hooks — la passerelle du § 3.6
    # ------------------------------------------------------------------
    async def _au_depart(self, entree, tool_use_id, contexte) -> dict:
        """Ne décide rien : relève le chemin de la transcription.

        C'est le seul événement garanti à chaque tour, y compris quand aucun
        outil n'est employé. Sans lui, une session sans outil ne laisserait
        aucune trace de sa trace, et il n'y aurait rien à supprimer.
        """
        self._transcription = (entree.get("transcript_path")
                               or self._transcription)
        self._session = entree.get("session_id") or self._session
        return {}

    async def _avant_outil(self, entree, tool_use_id, contexte) -> dict:
        """TOUS les appels passent ici, et aucun n'est tranché ici."""
        nom = str(entree.get("tool_name") or "")
        arguments = entree.get("tool_input") or {}
        self._transcription = (entree.get("transcript_path")
                               or self._transcription)

        if nom.startswith(PREFIXE):
            # Un outil du CORPS. La porte s'applique dans l'orchestrateur,
            # après `evaluer()` et avant le sas — demander ici poserait deux
            # fois la même question pour un seul appel.
            return _decider("allow", "")

        meta = self._interne(nom)
        if meta is None:
            # Règle 1 du § 3.6. Un outil que nous n'avons pas déclaré n'a ni
            # risque, ni droit, ni ligne dans l'onglet : le laisser passer
            # reviendrait à l'exécuter hors de toute politique.
            motif = (f"« {nom} » n'est pas déclaré aux outils internes de ce "
                     "connecteur : il échapperait à tout réglage")
            logger.warning("🔐 %s", motif)
            return _decider("deny", motif)

        try:
            exigence = self.risque_interne(nom, dict(arguments))
        except Exception as e:                                # noqa: BLE001
            # Un `risque_interne()` qui lève ne DESSERRE rien : on continue
            # sans son avis, et la porte applique le réglage seule.
            logger.warning("🔐 risque_interne(%s) a levé : %s", nom, e)
            exigence = None

        boucle = asyncio.get_running_loop()
        try:
            ok, motif = await boucle.run_in_executor(
                None, self.hote.autoriser_interne, meta, dict(arguments),
                exigence)
        except Exception as e:                                # noqa: BLE001
            logger.warning("🔐 la passerelle a levé sur « %s » : %s", nom, e)
            return _decider("deny", f"autorisation impossible : {e}")

        logger.info("🔐 %s : %s", nom, "autorisé" if ok else f"REFUSÉ — {motif}")
        return _decider("allow" if ok else "deny", motif)

    def risque_interne(self, nom: str, arguments: dict) -> Optional[ct.Exigence]:
        """L'`evaluer()` des outils du SDK — § 3.6.

        Deux choses s'y font, et la première compte autant que la seconde.

        **L'aperçu.** Sans lui la porte REFUSE, et elle a raison : approuver ce
        qu'on ne comprend pas n'est pas approuver (§ 2.3). « Autoriser Bash ? »
        ne veut rien dire ; « Autoriser Bash ? `rm -rf build` » veut dire
        quelque chose.

        **Le relèvement.** Une ligne de commande franchement destructrice
        relève le risque à `destruction`, ce qui suffit à faire tomber tout
        blanc-seing et à reposer la question même quand `executer` était
        ouvert. Ce n'est pas une sécurité — un filtre de motifs ne l'est
        jamais — c'est un GARDE-FOU qui rend la question au bon moment.
        """
        args = dict(arguments or {})
        apercu = _apercu(nom, args)
        if nom in ("Bash", "KillShell"):
            commande = str(args.get("command") or args.get("shell_id") or "")
            if _DESTRUCTEUR.search(commande):
                return ct.Exigence(
                    risque=ct.DESTRUCTION, accord_humain=True,
                    memorisable=False, apercu=apercu,
                    motif="cette commande peut détruire des données de façon "
                          "irréversible")
            return ct.Exigence(apercu=apercu, accord_humain=True,
                               memorisable=False)
        if nom in ("Write", "Edit", "NotebookEdit"):
            chemin = str(args.get("file_path") or "")
            if chemin and not self._sous_le_dossier(chemin):
                return ct.Exigence(
                    risque=ct.DESTRUCTION, accord_humain=True,
                    memorisable=False, apercu=apercu,
                    motif="ce fichier est HORS du dossier de travail")
            return ct.Exigence(apercu=apercu)
        if nom == "Read" and not self._sous_le_dossier(
                str(args.get("file_path") or "")):
            return ct.Exigence(accord_humain=True, apercu=apercu,
                               motif="ce fichier est hors du dossier de travail")
        return ct.Exigence(apercu=apercu) if apercu else None

    def _sous_le_dossier(self, chemin: str) -> bool:
        if not chemin:
            return True
        try:
            cible = Path(chemin).resolve()
            racine = self._dossier().resolve()
        except (OSError, ValueError):
            return False
        return cible == racine or racine in cible.parents

    def _interne(self, nom: str) -> Optional[dict]:
        return next((dict(o) for o in self.OUTILS_INTERNES
                     if o.get("nom") == nom), None)

    # ------------------------------------------------------------------
    # Le tour
    # ------------------------------------------------------------------
    def envoyer(self, tour: ct.Tour) -> Iterator[ct.Evenement]:
        ok, motif = self._assurer()
        if not ok:
            return iter([ct.Fin(motif)])

        self._canal.vider()
        self._canal.liberer("nouveau tour")
        self._debit = fp.Debit()
        self._vu_delta = False

        charge = self._charge(tour)
        self._en_tour.set()
        try:
            self._boucle.executer(self._client.query(charge), delai=60)
        except Exception as e:                                # noqa: BLE001
            self._en_tour.clear()
            return iter([ct.Fin(f"l'envoi a échoué : {e}")])
        # Aucune tâche n'est lancée : le lecteur tourne déjà depuis
        # l'ouverture de la session. Ce qui change, c'est qu'un tour est
        # désormais en vol, donc que la parole du modèle a un destinataire.
        return self._canal.evenements()

    def repondre_outils(self, resultats) -> Iterator[ct.Evenement]:
        """Dégare la salve. **Renvoyer un résultat PRODUIT la suite** (§ 7.1).

        Aucune tâche neuve n'est lancée : le tour du SDK n'a jamais cessé — il
        attendait, sur les futurs qu'on résout ici.
        """
        for ident, resultat in resultats or ():
            self._canal.repondre(str(ident), resultat)
        return self._canal.evenements()

    def interrompre_tour(self) -> None:
        """Barge-in — RÉVERSIBLE. La session reste ouverte (§ 7.1)."""
        if self._client is None or self._boucle is None:
            return
        try:
            self._boucle.lancer(self._client.interrupt())
        except Exception as e:                                # noqa: BLE001
            logger.debug("⏹ interruption : %s", e)
        # Libérer AVANT d'annoncer la fin : un gestionnaire resté sur un futur
        # sans issue garderait le tour du SDK ouvert, et le ⏹ n'aurait pas
        # d'effet visible.
        self._canal.liberer("interrompu")
        self._canal.finir("interrompu")
        self._en_tour.clear()

    async def _lire_toujours(self) -> None:
        """Le flux du SDK, du début à la fin de la SESSION — pas du tour.

        `receive_messages()` et non `receive_response()` : le second s'arrête
        au `ResultMessage`, c'est-à-dire exactement là où commence ce qui nous
        intéresse ici. Un sous-agent lancé au tour précédent rend sa copie
        quand plus personne n'écoute ; sans lecteur permanent, ce message
        n'aurait aucun destinataire et ressortirait en tête du tour suivant.
        """
        try:
            async for message in self._client.receive_messages():
                try:
                    self._lire(message)
                except Exception as e:                        # noqa: BLE001
                    # Un message qu'on ne sait pas lire ne tue pas le lecteur :
                    # sinon un champ inattendu du CLI ferait perdre la session
                    # entière, et le cerveau paraîtrait muet.
                    logger.warning("🧠 message illisible (%s) : %s",
                                   type(message).__name__, e)
        except asyncio.CancelledError:
            raise
        except Exception as e:                                # noqa: BLE001
            logger.warning("🧠 le flux du SDK a levé : %s", e)
            self._canal.liberer(f"le flux a échoué : {e}")
            if self._en_tour.is_set():
                self._en_tour.clear()
                self._canal.finir(f"le flux du SDK a échoué : {e}")
        finally:
            # ---- LE CANAL SE FERME QUOI QU'IL ARRIVE --------------------
            #
            # **En face, l'attente est SANS DÉLAI.** `Canal.evenements()` fait
            # `self._file.get(timeout=grace if salve else None)` : tant
            # qu'aucun appel n'est garé, `timeout=None`, et le corps attend
            # pour toujours ce que personne ne postera plus.
            #
            # Trois sorties de ce lecteur fermaient le canal ; deux ne le
            # faisaient pas, et les deux arrivent :
            #
            #   • l'ANNULATION — `except asyncio.CancelledError: raise`, qui
            #     relève sans rien fermer. Elle se produit à chaque fermeture
            #     de session et à chaque arrêt de la boucle d'événements ;
            #   • la FIN PROPRE du flux — `receive_messages()` qui s'épuise
            #     sans avoir livré de `ResultMessage`. Le `Fin` nominal naît
            #     de la LECTURE de ce message : pas de message, pas de `Fin`.
            #
            # Dans les deux cas le tour ne se terminait jamais — pas une
            # erreur, pas un délai : un silence. La même classe de défaut que
            # partout ailleurs ici, une branche sur quatre qui diffère.
            #
            # La garde `is_set()` rend ceci inoffensif quand le canal a déjà
            # été fermé plus haut, et muet quand aucun tour n'est en vol : ce
            # lecteur est PERMANENT, il vit entre les tours.
            if self._en_tour.is_set():
                self._en_tour.clear()
                self._canal.liberer("le lecteur du SDK s'est arrêté")
                self._canal.finir("le lecteur du SDK s'est arrêté sans "
                                  "conclure le tour")

    def _lire(self, message) -> None:
        from claude_agent_sdk import (AssistantMessage, ResultMessage,
                                      StreamEvent, TaskNotificationMessage,
                                      TaskStartedMessage, TaskUpdatedMessage,
                                      TERMINAL_TASK_STATUSES, TextBlock,
                                      ToolUseBlock)

        # -- ce qui se passe HORS du tour : la sonnerie ----------------------
        # Testé d'abord, et sans regarder `_en_tour` : retenir la description
        # d'une tâche qui démarre pendant un tour est ce qui permet d'annoncer
        # sa fin en français plutôt qu'avec un identifiant.
        if isinstance(message, TaskStartedMessage):
            self._taches[message.task_id] = message.description or ""
            return
        if isinstance(message, TaskNotificationMessage):
            self._fin_de_tache(message.task_id, message.status,
                               message.summary or "")
            return
        if isinstance(message, TaskUpdatedMessage):
            statut = str((message.patch or {}).get("status")
                         or message.status or "")
            if statut in TERMINAL_TASK_STATUSES:
                # Le SDK prévient lui-même qu'une tâche de fond peut ne
                # signaler sa fin QUE par ici. Écouter les deux voies et
                # dédoublonner sur l'identifiant est la seule façon de ne rien
                # perdre sans sonner deux fois.
                self._fin_de_tache(message.task_id, statut, "")
            return

        if not self._en_tour.is_set():
            # Hors tour, une parole du modèle n'a pas de destinataire : la
            # mettre en file la ferait prononcer en tête du tour suivant,
            # c'est-à-dire hors de son contexte.
            return

        if isinstance(message, StreamEvent):
            texte = _delta(message.event)
            if texte:
                self._vu_delta = True
                for phrase in self._debit.pousser(texte):
                    self._canal.dire(phrase)
            return

        if isinstance(message, AssistantMessage):
            reste = self._debit.reste()
            if reste:
                self._canal.dire(reste)
            if not self._vu_delta:
                # Pas de flux partiel — le CLI ne l'a pas donné, ou le message
                # est arrivé d'un coup. On rend quand même la parole, sinon un
                # tour entier serait muet.
                #
                # Le `reste()` est APRÈS la boucle, pas dedans : vider le
                # tampon entre deux blocs couperait une phrase que le bloc
                # suivant terminait, et la synthèse prononcerait une moitié de
                # phrase suivie de son autre moitié.
                for bloc in message.content:
                    if isinstance(bloc, TextBlock) and bloc.text:
                        for phrase in self._debit.pousser(bloc.text):
                            self._canal.dire(phrase)
                fin = self._debit.reste()
                if fin:
                    self._canal.dire(fin)
            self._vu_delta = False
            # Le compte des appels au CORPS, annoncé AVANT que leurs
            # gestionnaires ne se garent : c'est lui qui rend la salve
            # déterministe (§ 7.1 — un SDK boucle, mais il ne doit pas boucler
            # une fois par outil quand le modèle en a demandé trois).
            attendus = sum(1 for b in message.content
                           if isinstance(b, ToolUseBlock)
                           and str(b.name).startswith(PREFIXE))
            self._canal.annoncer(attendus)
            return

        if isinstance(message, ResultMessage):
            self._session = message.session_id or self._session
            motif = ""
            if message.is_error:
                motif = (message.result or message.subtype
                         or "le tour a échoué")
            # AVANT `finir()` : le corps peut redemander un tour aussitôt, et
            # le trouver encore « en vol » lui ferait jeter ce qu'il envoie.
            self._en_tour.clear()
            self._canal.finir(motif)

    # ------------------------------------------------------------------
    # La sonnerie — § 3.6, quand le modèle veut REVENIR
    # ------------------------------------------------------------------
    def _fin_de_tache(self, tache: str, statut: str, resume: str) -> None:
        """Un travail de fond s'est terminé. On SONNE, on ne parle pas.

        C'est ce qui rend tenable « je lance ça et je reviens vers toi ».
        Sans cela, le modèle fait une promesse que rien dans le corps ne peut
        honorer : la boucle ne tourne que si l'utilisateur parle, et il finit
        par ne plus croire ce qu'on lui annonce.

        **Pendant un tour, on ne sonne pas.** Le CLI remet lui-même la fin de
        la tâche au modèle, qui en parlera dans la réponse qu'il est en train
        d'écrire. Sonner en plus donnerait deux fois le même résultat.
        """
        quoi = self._taches.pop(tache, "") or resume
        if self._en_tour.is_set():
            logger.info("🔔 tâche « %s » terminée pendant un tour — le modèle "
                        "en parlera lui-même", (quoi or tache)[:60])
            return
        if self._sonnerie() == "jamais":
            return
        fini = {"completed": "est terminée", "failed": "a échoué",
                "stopped": "a été arrêtée",
                "killed": "a été arrêtée"}.get(statut, f"est {statut}")
        court = (quoi or "un travail de fond").strip()[:120]
        self._sonner(
            motif=f"la tâche « {court} » {fini}",
            texte=("(Ce n'est pas l'utilisateur qui parle. Ton travail de fond "
                   f"« {court} » {fini}"
                   + (f" — résumé : {resume.strip()[:600]}" if resume else "")
                   + ". Donne-lui le résultat de vive voix, en une ou deux "
                     "phrases, sans relire le détail.)"),
            cle=f"tache:{tache}")

    async def _notifier(self, entree, tool_use_id, contexte) -> dict:
        """Le hook `Notification` du SDK. Bavard : réglable, et fermé par défaut."""
        self._transcription = (entree.get("transcript_path")
                               or self._transcription)
        if self._en_tour.is_set() or self._sonnerie() != "taches_et_notifications":
            return {}
        message = str(entree.get("message") or "").strip()
        titre = str(entree.get("title") or "").strip()
        genre = str(entree.get("notification_type") or "")
        if not message and not titre:
            return {}
        court = (titre or message)[:120]
        # `_sonner` part déjà sur son propre fil : l'envelopper en plus dans un
        # exécuteur ne ferait qu'ajouter un fil pour en attendre un autre.
        self._sonner(
            motif=f"il signale : {court}",
            texte=("(Ce n'est pas l'utilisateur qui parle. Ton harnais "
                   f"signale : {titre + ' — ' if titre else ''}{message}. "
                   "Dis-lui en une phrase ce que cela change, ou tais-toi si "
                   "cela ne le concerne pas.)"),
            cle=f"notif:{genre}:{court}")
        return {}

    def _sonner(self, motif: str, texte: str, cle: str) -> bool:
        """Fait suivre à la passerelle du corps. **Ne bloque jamais la boucle.**

        `hote.sonner()` peut afficher une question et attendre un humain. Sur
        le fil de la boucle du SDK, cette attente gèlerait la lecture du
        sous-processus : le tuyau se remplirait pendant qu'on regarde une
        fenêtre. D'où le fil séparé, comme pour la porte des outils internes.
        """
        def _faire():
            try:
                return self.hote.sonner(motif, texte, cle=cle, apercu=texte)
            except Exception as e:                            # noqa: BLE001
                logger.warning("🔔 la sonnerie a levé : %s", e)
                return False

        fil = threading.Thread(target=_faire, name="claude-sonnerie",
                               daemon=True)
        fil.start()
        return True

    def _sonnerie(self) -> str:
        return str(self.hote.reglage("sonnerie", "taches") or "taches")

    def _charge(self, tour: ct.Tour):
        """Le tour, tel que le SDK le prend. Texte nu, ou blocs de contenu.

        Les pièces sont DÉJÀ passées au sas (§ 7.1) : rien n'est filtré ici.
        """
        consigne = tour.consigne_systeme or ""
        prefixe = ""
        if consigne and consigne != self._consigne:
            # Le SDK pose la consigne à L'OUVERTURE de la session, et
            # `self._consigne` retient ce qui lui a déjà été remis. Elle en
            # diffère dans deux cas : le premier tour — la session s'est
            # ouverte sur notre consigne par défaut, pas sur celle du corps —
            # et un changement en séance. Dans les deux, on la glisse en tête
            # du message : elle mord TOUT DE SUITE, et une seule fois.
            #
            # Le premier cas est celui qu'on oublie. Ne traiter que le second
            # — « si j'en avais déjà une » — perdait silencieusement la
            # consigne du corps pour toute la session : le modèle parlait
            # comme il l'entendait, et le réglage de voix paraissait mort.
            prefixe = consigne + "\n\n"
            self._consigne = consigne

        blocs: list[dict] = []
        textes: list[str] = []
        for piece in tour.pieces or ():
            if piece.genre == ct.TEXTE and piece.texte:
                entete = piece.preambule or f"[{piece.origine or 'pièce'}]"
                textes.append(f"{entete}\n{piece.texte}")
            elif piece.genre == ct.IMAGE:
                bloc = _bloc_image(piece)
                if bloc is not None:
                    blocs.append(bloc)
                else:
                    textes.append(f"[image « {piece.nom} » — illisible, "
                                  "n'en tiens pas compte]")
            else:
                # `capacites_media()` a déclaré `fichier: "non"` : le corps
                # aurait dû convertir ou l'annoncer. Si elle arrive quand même,
                # on le DIT plutôt que de faire semblant.
                textes.append(f"[{piece.genre} « {piece.nom} » — non transmis]")

        if tour.texte:
            textes.append(tour.texte)
        corps = prefixe + "\n\n".join(t for t in textes if t)

        if not blocs:
            return corps or prefixe or ""
        return _flux_utilisateur(
            [{"type": "text", "text": corps or "(pièce jointe)"}] + blocs)

    # ------------------------------------------------------------------
    # Fin de partie
    # ------------------------------------------------------------------
    def appliquer(self, cle: str, valeur) -> tuple[bool, str]:
        """Ce qui mord tout de suite, et ce qui attend la reconnexion.

        Le dire est le seul moyen de tenir l'invariant 2 du § 11.2 : un champ
        qui s'affiche, s'enregistre et n'agit pas est pire qu'un champ absent.
        """
        if cle in ("modele", "effort", "reflexion", "tours_max", "budget_usd",
                   "auth", "cle_api", "dossier", "sans_trace_exige"):
            if self._client is None:
                return True, ""
            return False, ("ce réglage part avec l'ouverture de la session — "
                           "reconnecte le cerveau pour qu'il morde")
        return True, ""

    def fermer(self) -> None:
        """Définitif, jamais annulé (§ 6.3) — et il EFFACE la trace."""
        if self._canal is not None:
            self._canal.liberer("session fermée")
            self._canal.finir("session fermée")
        self._fermer_client()
        self._purger_transcription()
        if self._boucle is not None:
            self._boucle.fermer()
            self._boucle = None
        self._cle_api = ""

    def _fermer_client(self) -> None:
        client, self._client = self._client, None
        lecture, self._lecture = self._lecture, None
        self._en_tour.clear()
        if lecture is not None:
            # Le lecteur AVANT le client : le laisser tourner sur un transport
            # qu'on ferme lui ferait lever, et cette levée passerait pour une
            # panne de session alors qu'on ferme volontairement.
            lecture.cancel()
        if client is None or self._boucle is None:
            return
        try:
            self._boucle.executer(client.disconnect(), delai=10)
        except Exception as e:                                # noqa: BLE001
            logger.debug("🧠 fermeture du client : %s", e)

    def _purger_transcription(self) -> None:
        """La transcription locale, quand on a promis une session sans trace.

        C'est la partie MESURABLE de la promesse : le CLI écrit son journal de
        session sur le disque, et une garantie qu'on ne peut pas montrer n'en
        est pas une. Ce que fait le fournisseur de son côté ne nous appartient
        pas et ne se déclare pas ici.
        """
        if not self._isole or not self._transcription:
            return
        chemin = Path(self._transcription)
        try:
            if chemin.is_file():
                chemin.unlink()
                logger.info("🧹 transcription de session supprimée : %s",
                            chemin.name)
        except OSError as e:
            # On ne PROMET plus ce qu'on n'a pas tenu.
            self._isole = False
            logger.warning("🧹 la transcription n'a pas pu être supprimée "
                           "(%s) — la session a laissé une trace", e)
        finally:
            self._transcription = ""

    # ------------------------------------------------------------------
    def _entier(self, cle: str, defaut: int) -> int:
        try:
            return int(self.hote.reglage(cle, defaut) or defaut)
        except (TypeError, ValueError):
            return defaut

    def _decimal(self, cle: str, defaut: float) -> float:
        try:
            return float(self.hote.reglage(cle, defaut) or defaut)
        except (TypeError, ValueError):
            return defaut


# ============================================================================
# Ce qui n'a pas besoin de l'objet
# ============================================================================
def _client_sdk(options):
    """La vraie fabrique. Isolée pour que le banc puisse s'en passer."""
    from claude_agent_sdk import ClaudeSDKClient
    return ClaudeSDKClient(options=options)


# `CREATE_NO_WINDOW`, par sa valeur : `subprocess` ne porte la constante que
# sous Windows, et ce module se lit aussi ailleurs.
SANS_FENETRE = 0x08000000


class _LanceurSansFenetre:
    """`anyio`, tel que le transport du SDK le voit — à UN appel près.

    **Constaté le 2026-09-28, depuis `IVA.exe` :** le cerveau Claude ouvre une
    fenêtre de terminal, Copilot non. `claude.exe` est un programme CONSOLE
    (sous-système 3, lu dans son en-tête) ; lancé par un parent qui a une
    console — un terminal, `IVA-diagnostic.exe` — il en hérite et rien ne
    paraît. Lancé par `IVA.exe`, fenêtré donc sans console, Windows lui en
    OUVRE une. Et cette fenêtre n'est pas qu'un désagrément : la fermer
    termine le processus qui y est attaché, donc la session.

    Playwright pose `SW_HIDE` sur son pilote, `MCP/fichiers` pose
    `CREATE_NO_WINDOW` sur son PowerShell. Le SDK, lui, appelle
    `anyio.open_process` sans rien, et n'offre aucune option pour le lui faire
    dire — alors qu'`anyio` sait recevoir le drapeau.

    **`CREATE_NO_WINDOW` et non `DETACHED_PROCESS`** : le premier donne au
    processus une console SANS fenêtre, dont ses propres enfants héritent
    (les commandes que Claude lance) ; le second le laisse sans console du
    tout, et chacun de ses enfants console en rouvrirait une.

    Un mandataire posé sur le SEUL module du transport, pas une retouche
    d'`anyio` : ce que le reste du programme lance ne change pas.
    """

    def __init__(self, vrai):
        self._vrai = vrai

    def __getattr__(self, nom):
        return getattr(self._vrai, nom)

    async def open_process(self, *args, **kwargs):
        # ON AJOUTE, on ne remplace pas : un drapeau que le SDK poserait un
        # jour de lui-même doit survivre.
        kwargs["creationflags"] = (int(kwargs.get("creationflags") or 0)
                                   | SANS_FENETRE)
        return await self._vrai.open_process(*args, **kwargs)


def _lancer_sans_fenetre(transport=None) -> tuple[bool, str]:
    """Fait porter « sans fenêtre » aux lancements du SDK. `(posé, motif)`.

    **Ne lève jamais, et ne casse rien quand il échoue.** C'est une retouche
    d'un module PRIVÉ du SDK : le jour où il change de forme, le connecteur
    doit continuer d'ouvrir sa session — avec la fenêtre, et en le disant —
    plutôt que de tomber pour un confort d'affichage.

    `transport` n'est là que pour le banc ; en service, c'est le vrai.
    """
    if transport is None:
        if os.name != "nt":
            return False, "hors Windows, rien à poser"
        try:
            from claude_agent_sdk._internal.transport import (
                subprocess_cli as transport)
        except Exception as e:                                # noqa: BLE001
            return False, f"le transport du SDK est introuvable : {e}"
    vu = getattr(transport, "anyio", None)
    if isinstance(vu, _LanceurSansFenetre):
        return True, "déjà posé"
    if vu is None or not callable(getattr(vu, "open_process", None)):
        return False, ("le transport du SDK ne lance plus par "
                       "`anyio.open_process`")
    try:
        transport.anyio = _LanceurSansFenetre(vu)
    except Exception as e:                                    # noqa: BLE001
        return False, f"le transport du SDK refuse la retouche : {e}"
    return True, "posé"


def _nom_sdk(nom_corps: str, deja: dict) -> str:
    """« poste.saisir » → « poste_saisir », sans jamais deux fois le même.

    Un nom d'outil MCP n'accepte pas le point qui sépare nos modules. Le
    traduire sans garder la correspondance ferait qu'un appel revienne sous un
    nom que le registre ne connaît pas — l'outil paraîtrait absent.
    """
    base = _INTERDITS.sub("_", nom_corps).strip("_") or "outil"
    nom, n = base, 2
    while nom in deja:
        nom, n = f"{base}_{n}", n + 1
    return nom


def _schema(brut) -> dict:
    """Le schéma d'entrée, sous une forme que le SDK accepte toujours.

    **La conversion est celle du CORPS, pas une seconde.** `ct.schema_json`
    traduit déjà la forme courte des mods — `{"texte": {"type": "chaine"}}` —
    en JSON Schema, types compris. La version qui vivait ici recopiait cette
    forme telle quelle sous `properties` : « chaine » n'est pas un type JSON
    Schema, et l'API refusait la déclaration entière d'un coup —
    `tools.13.custom.input_schema: JSON schema is invalid`. Les treize premiers
    outils sont ceux du SDK ; le quatorzième était le premier des nôtres.

    Le tour ne partait donc JAMAIS, et le motif ne nommait pas le fautif : on
    lisait un numéro d'outil, pas un mod. Les deux autres connecteurs passaient
    déjà par `schema_json` — celui-ci était le seul à s'en écarter, ce qui est
    précisément pourquoi le défaut ne se voyait que sur Claude.

    Ne reste ici que le plancher propre au SDK : il exige un objet déclaré là
    où le corps, lui, rend `{}` pour un outil sans argument.
    """
    s = ct.schema_json(brut if isinstance(brut, dict) else {})
    if s.get("properties") is None:
        return {"type": "object", "properties": {}}
    return s


def _decider(quoi: str, motif: str) -> dict:
    sortie = {"hookEventName": "PreToolUse", "permissionDecision": quoi}
    if motif:
        sortie["permissionDecisionReason"] = motif
    return {"hookSpecificOutput": sortie}


def _delta(evenement) -> str:
    """Le morceau de texte d'un événement de flux, s'il y en a un."""
    if not isinstance(evenement, dict):
        return ""
    if evenement.get("type") != "content_block_delta":
        return ""
    delta = evenement.get("delta") or {}
    if delta.get("type") != "text_delta":
        return ""
    return str(delta.get("text") or "")


def _apercu(nom: str, args: dict) -> str:
    """Ce que l'humain LIT avant de répondre. Jamais le dictionnaire nu."""
    for cle in ("command", "file_path", "url", "pattern", "query",
                "description", "prompt", "notebook_path"):
        valeur = args.get(cle)
        if valeur:
            return f"{nom} — {str(valeur)[:400]}"
    return f"{nom}" if not args else f"{nom} — {str(args)[:400]}"


def _bloc_image(piece: ct.Piece) -> Optional[dict]:
    """Une pièce image, en bloc de contenu. **Les octets d'abord** (§ 7.4)."""
    octets = piece.octets
    if not octets and piece.chemin:
        try:
            octets = Path(piece.chemin).read_bytes()
        except OSError:
            return None
    if not octets:
        return None
    import base64
    return {"type": "image",
            "source": {"type": "base64",
                       "media_type": _type_image(piece.nom),
                       "data": base64.b64encode(octets).decode("ascii")}}


def _type_image(nom: str) -> str:
    suffixe = Path(nom or "").suffix.lower()
    return {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".gif": "image/gif", ".webp": "image/webp"}.get(suffixe,
                                                            "image/png")


def _flux_utilisateur(blocs: list[dict]):
    """Le SDK prend une chaîne, ou un flux de messages. Les images ⇒ le flux."""
    async def _flux():
        yield {"type": "user",
               "message": {"role": "user", "content": blocs},
               "parent_tool_use_id": None}
    return _flux()


def _reponse_mcp(resultat: ct.Resultat) -> dict:
    """Un `Resultat` du corps, tel que le SDK le rend au modèle.

    **Un appel répond toujours** (invariant 4), refus compris : sans réponse,
    le modèle enchaîne en supposant que l'appel a eu lieu.
    """
    contenus: list[dict] = []
    texte = resultat.texte or ""
    if not resultat.ok:
        texte = (texte + "\n" if texte else "") + (resultat.motif or "refusé")
    if texte:
        contenus.append({"type": "text", "text": texte})
    for piece in resultat.pieces or ():
        if piece.genre == ct.TEXTE and piece.texte:
            entete = piece.preambule or f"[{piece.origine or 'pièce'}]"
            contenus.append({"type": "text",
                             "text": f"{entete}\n{piece.texte}"})
        elif piece.genre == ct.IMAGE:
            bloc = _bloc_image(piece)
            if bloc is not None:
                contenus.append({"type": "image",
                                 "data": bloc["source"]["data"],
                                 "mimeType": bloc["source"]["media_type"]})
    if not contenus:
        contenus.append({"type": "text", "text": "(sans contenu)"})
    return {"content": contenus, "is_error": not resultat.ok}


__all__ = ["Mod", "SERVEUR", "PREFIXE"]
