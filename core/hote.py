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

import contextlib
import logging
import threading
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from core import contrats as ct
from core import relance as rl
from core.porte.questions import ARBITRAGE, CONFIDENTIALITE, Question

logger = logging.getLogger("core.hote")


class HoteCorps:
    """Les services du corps. On n'en construit qu'un, et il prête des vues."""

    def __init__(self, *, config, registre, porte, file, sas,
                 interruption=None,
                 workspace: Optional[Path] = None,
                 volatil: Optional[Callable[[], Path]] = None,
                 ressources: Optional[Mapping[str, Callable]] = None,
                 sonnette=None,
                 capturer: Optional[Callable] = None,
                 montrer_zone: Optional[Callable] = None,
                 ecrire_presse: Optional[Callable] = None,
                 demander_secret: Optional[Callable] = None,
                 # Le sort d'un secret fourni — voir `Hote.secret_refuse` et
                 # `Hote.secret_valide`. Optionnels : un banc s'en passe.
                 secret_refuse: Optional[Callable] = None,
                 secret_valide: Optional[Callable] = None,
                 # UNE LISTE APPRISE À CHAUD SE MONTRE À L'ÉCRAN. `maj_options`
                 # écrivait le schéma en mémoire et l'onglet ne le relisait
                 # qu'au prochain montage : l'utilisateur ne voyait la liste
                 # qu'en la redemandant. Le corps reçoit
                 # `(chemin, options, courant)` et repeint la liste déroulante.
                 options_apprises: Optional[Callable] = None,
                 # ET UNE VALEUR APPRISE AUSSI (`maj_parametre`) : le champ
                 # affiché doit la montrer, sinon « Enregistrer » recopie
                 # l'ancienne par-dessus. `(chemin, valeur)`.
                 parametre_appris: Optional[Callable] = None,
                 annoncer: Optional[Callable] = None,
                 retirer_annonce: Optional[Callable] = None,
                 session_vivante: Optional[Callable] = None,
                 ouvrir_coffre: Optional[Callable] = None,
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
        # La file des demandes de parole (§ 3.6). Absente, `sonner()` refuse :
        # un corps qui ne sait pas rendre la parole ne doit pas laisser croire
        # à un module qu'il reviendra.
        self.sonnette = sonnette
        self._capturer = capturer
        self._montrer = montrer_zone
        self._ecrire_presse = ecrire_presse
        self._secret = demander_secret
        self._secret_refuse = secret_refuse
        self._secret_valide = secret_valide
        self._options_apprises = options_apprises
        self._parametre_appris = parametre_appris
        self._annonce = annoncer
        self._retirer_annonce = retirer_annonce
        self._session_vivante = session_vivante
        # LE COFFRE EST UNE RESSOURCE DU CORPS, comme l'écran. On reçoit de
        # quoi l'OUVRIR, pas un coffre déjà ouvert : l'ouverture demande le mot
        # de passe maître, et la demander au démarrage de chaque session — pour
        # un coffre dont on ne se servira peut-être pas — serait une question
        # posée pendant que l'utilisateur regarde ailleurs.
        self._ouvrir_coffre = ouvrir_coffre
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
        # CE QUE L'UTILISATEUR A RÉPONDU À LA PORTE SUR LE RETOUR DE L'APPEL
        # EN COURS — par fil, parce qu'un appel se fait sur le fil de
        # l'orchestrateur et qu'un travail de fond du même module ne doit pas
        # en hériter. Voir `porter_accord`.
        self._appel = threading.local()

    @contextlib.contextmanager
    def porter_accord(self, accord: Optional[bool]):
        """Le temps d'UN appel, sur CE fil : la réponse donnée à la porte
        vaut aussi pour ce que l'hôte fait remonter pendant l'appel.

        LA SECONDE QUESTION VENAIT D'ICI. La porte pose UNE question, qui
        règle l'appel ET son retour (« Oui », « Oui, masqué », « Toujours »),
        et l'orchestrateur porte cette réponse au sas quand le résultat
        revient. Mais une capture d'écran traverse le sas UNE PREMIÈRE FOIS
        chez `capturer_ecran`, pendant l'appel, pour que le module ne voie
        jamais l'image brute — et cette traversée-là ne savait rien de la
        réponse. Sous « imposer », elle reposait la question à trois branches
        que l'utilisateur venait de trancher. Rapporté tel quel : « je voulais
        que l'autorisation inclue l'option de confidentialisation, et là plus
        besoin de demander à embarquer les écrans ».

        `None` = personne n'a tranché à la porte (un droit réglé « autorisé »
        à la main, une voie sans question) : le sas demande, comme avant.
        """
        avant = getattr(self._appel, "accord", None)
        self._appel.accord = accord
        try:
            yield
        finally:
            self._appel.accord = avant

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

    def _risque_droit(self, cle: str) -> str:
        """La classe de risque DÉCLARÉE au manifeste pour ce droit.

        C'est elle qui décide si la voie impérative peut offrir « Toujours »
        (§ 3.3). Elle ne vaut pas autorisation : `SANS_BLANC_SEING` ferme
        réseau, exécution et destruction quoi qu'il arrive, et c'est la porte
        qui l'applique — ici on ne fait que TRANSPORTER ce que le manifeste
        dit.

        Un droit introuvable rend le défaut d'omission du catalogue, donc
        `destruction` : un mod ne gagne rien à déclarer un droit à demi. Le
        `Droit` porte déjà ce même défaut, si bien que les deux chemins —
        droit absent, champ omis — arrivent au même endroit.
        """
        d = self._entree.manifeste.droit(cle)
        return d.risque if d else ct.RISQUE_CATALOGUE_DEFAUT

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
            defaut_declare=self._defaut_droit(droit),
            risque_declare=self._risque_droit(droit), delai=delai)

    def autoriser_interne(self, outil: dict, arguments: Optional[dict] = None,
                          exigence: Optional[ct.Exigence] = None
                          ) -> tuple[bool, str]:
        """La passerelle du § 3.6 — la MÊME porte, pour les outils d'un SDK.

        Un connecteur y branche le rappel de permission de son SDK et ne fait
        rien d'autre. Ce qui se joue ici est **l'absence de différence** :
        l'utilisateur ne doit pas voir qu'un `Bash` vient du SDK Claude plutôt
        que d'un MCP — même dialogue, même journal, mêmes réglages, même canal
        vocal, même « Toujours » gradué par la classe de risque.

        Trois choses s'y font, et elles sont exactement celles que
        `Registre.outils()` fait pour un MCP. Les omettre reviendrait à
        remettre un catalogue nu à la porte, qui retomberait alors sur
        « demander » pour tout — et un droit réglé « interdit » s'ouvrirait à
        la première question (§ 3.3).

          1. **normaliser** — les défauts d'omission du § 3.3 s'appliquent, et
             `du_corps=False` refuse la revendication `sa_propre_autorisation` :
             seuls les outils du § 4.7 s'en dispensent, jamais ceux d'un SDK ;
          2. **porter les défauts déclarés** de chaque droit, pris au
             manifeste du connecteur ;
          3. **signaler les droits non déclarés** — la porte refuse alors, et
             c'est la règle du § 3.2 appliquée à un SDK comme à un mod.
        """
        try:
            n = ct.normaliser_outil(outil, deduit=False, du_corps=False)
        except Exception as e:                                # noqa: BLE001
            # Un OUTILS_INTERNES mal écrit est un défaut de CONNECTEUR : il
            # tombe seul, et l'appel répond quand même (invariant 4).
            self._journal.warning("🔐 outil interne illisible : %s", e)
            return False, f"outil interne illisible ({e}) — refusé"

        m = self._entree.manifeste
        n["droits_defaut"] = {d: (m.droit(d).defaut if m.droit(d)
                                  else ct.DEMANDER)
                              for d in n["droits"]}
        inconnus = [d for d in n["droits"] if m.droit(d) is None]
        if inconnus:
            # Au chargement on ne peut pas le voir : `OUTILS_INTERNES` est une
            # constante de classe, pas un manifeste. C'est donc ici, au moment
            # où ça compte, que le défaut se dit.
            self._journal.warning(
                "🔐 « %s » réclame un droit que le manifeste ne déclare pas : "
                "%s", n.get("nom", "?"), ", ".join(inconnus))
            n["droits_inconnus"] = inconnus

        d = self._corps.porte.autoriser(
            n, dict(arguments or {}), exigence=exigence,
            espace=self.espace, ident=self.ident,
            droits_declares=self._droits)
        return bool(d.accordee), d.motif

    def sonner(self, motif: str, texte: str, *, cle: str = "",
               apercu: str = "", delai: Optional[float] = None) -> bool:
        """Réclamer un TOUR — § 3.6. La porte décide, la sonnette met en file.

        Trois refus possibles, et ils ne veulent pas dire la même chose. Le
        module reçoit `False` dans les trois cas, mais le JOURNAL les
        distingue : sans quoi « il n'est jamais revenu » a trois causes et
        aucune n'est lisible.

          • le corps ne sait pas rendre la parole (aucune sonnette montée) ;
          • l'utilisateur a fermé le droit, ou n'a pas répondu ;
          • la file est pleine, ou l'événement avait déjà sonné.

        **Rien n'est prononcé ici.** On met en file ; le corps décroche quand
        il est libre. C'est ce qui garde la priorité à l'utilisateur : un
        module ne peut pas choisir le moment où il coupe la parole.
        """
        sonnette = getattr(self._corps, "sonnette", None)
        if sonnette is None:
            self._journal.info(
                "🔔 %s réclame la parole, mais ce corps ne sait pas la rendre "
                "— sonnerie ignorée", self.ident)
            return False

        rep = self._corps.porte.demander(
            rl.DROIT, apercu or motif, motif, espace=self.espace,
            ident=self.ident, droits_declares=self._droits,
            defaut_declare=self._defaut_droit(rl.DROIT),
            risque_declare=self._risque_droit(rl.DROIT), delai=delai)
        if rep is None or not rep.accorde:
            # `None` = interrompu ou expiré : ni accord, ni refus imputé à
            # l'utilisateur (invariant 9). Dans les deux cas on ne sonne pas.
            return False

        ok, pourquoi = sonnette.deposer(rl.Relance(
            source=self.ident, espace=self.espace, motif=motif, texte=texte,
            cle=cle))
        if not ok:
            self._journal.info("🔔 sonnerie de %s écartée : %s", self.ident,
                               pourquoi)
        return ok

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

    def annoncer(self, titre: str, message: str = "",
                 delai: Optional[float] = None, cle: str = "") -> None:
        """MONTRER quelque chose à l'écran, sans rien demander. **Ne bloque pas.**

        Distincte d'`arbitrer` par ce qu'elle ne fait pas : aucune option,
        aucune attente, aucun retour. Le fil qui annonce continue son travail —
        c'est la condition même de son utilité pour la double authentification,
        où il faut afficher un nombre ET continuer de surveiller la page.

        Distincte de `sonner` par le droit : sonner réclame un TOUR de parole
        et passe donc par la porte (§ 3.6). Annoncer n'interrompt personne et
        ne prend la parole nulle part : c'est une bulle qui se lit et s'efface.

        Sans corps capable d'afficher, elle JOURNALISE au niveau
        avertissement — le message ne doit pas disparaître parce que
        l'interface est absente, notamment au banc.
        """
        titre = _borner(titre, 200)
        message = _borner(message, 2000)
        if self._corps._annonce is None:
            self._journal.warning("📣 %s — %s", titre, message)
            return
        try:
            self._corps._annonce(self.ident, titre, message, delai,
                                 self._cle_annonce(cle))
        except Exception as e:                                # noqa: BLE001
            # Annoncer est un confort d'affichage : si l'écran tombe, le
            # module continue. Mais on garde la trace, sinon le message est
            # perdu deux fois.
            self._journal.warning("📣 %s — %s (bulle impossible : %s)",
                                  titre, message, e)

    def _cle_annonce(self, cle: str) -> str:
        """La clé d'annonce, PRÉFIXÉE PAR LE MODULE.

        Sans le préfixe, deux modules qui choisissent « connexion » se
        retireraient mutuellement leurs bulles — et celui qui perdrait la
        sienne n'aurait aucun moyen de comprendre pourquoi. C'est la même
        raison qui préfixe les outils par l'identifiant du mod (§ 11.1).

        **ESPACE COMPRIS**, et pas seulement le nom court. `ident` rend le nom
        court : un `ai.copilot` et un `mcp.copilot` produiraient tous deux
        « copilot:… » et se retireraient l'un l'autre. Le registre qualifie
        déjà par l'espace pour cette raison exacte, et le § 11.1 le dit —
        `ai.poste` et `mcp.poste` ne se marchent pas dessus.
        """
        cle = (cle or "").strip()
        return f"{self.espace}.{self.ident}:{cle}" if cle else ""

    def retirer_annonce(self, cle: str) -> None:
        """Ferme l'annonce de CE module portant cette clé. **Ne bloque pas.**

        Un module ne peut retirer que les SIENNES : la clé est préfixée par son
        identifiant, et il ne peut pas en forger une qui désigne le voisin.
        """
        plein = self._cle_annonce(cle)
        retirer = getattr(self._corps, "_retirer_annonce", None)
        if not plein or retirer is None:
            return
        try:
            retirer(plein)
        except Exception as e:                                # noqa: BLE001
            self._journal.info("📣 retrait de l'annonce « %s » : %s", cle, e)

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

    def secret_refuse(self, cle: str) -> None:
        """Ce secret vient d'être refusé là où il servait. Voir `Hote`."""
        if self._corps._secret_refuse is None:
            return
        try:
            self._corps._secret_refuse(self.ident, cle)
        except Exception as e:                                # noqa: BLE001
            self._journal.warning("🔑 refus de secret non transmis : %s", e)

    def secret_valide(self, cle: str) -> None:
        """Ce secret a marché. Voir `Hote`."""
        if self._corps._secret_valide is None:
            return
        try:
            self._corps._secret_valide(self.ident, cle)
        except Exception as e:                                # noqa: BLE001
            self._journal.warning("🔑 validation de secret non transmise : %s",
                                  e)

    def demander_texte(self, cle: str, motif: str = "",
                       defaut: str = "") -> Optional[str]:
        """Une valeur de RÉGLAGE que le module ne peut pas deviner.

        Distincte de `secret()`, et pour une raison de fond : un secret ne
        s'affiche pas et ne se retient pas ; ceci s'affiche, se pré-remplit
        avec ce qu'on sait déjà, et l'appelant le retient par
        `maj_parametre()`. Les confondre ferait soit un mot de passe visible,
        soit une adresse redemandée à chaque démarrage.

        `cle` doit désigner un champ du schéma du module, comme pour les
        secrets : ce qu'un mod peut réclamer est déclaré, donc lisible avant de
        l'installer. Un champ « secret » est refusé ici — il a sa méthode, qui
        masque.

        `None` = l'utilisateur a renoncé, jamais la chaîne vide.
        """
        champ = next((c for c in self._schema if c.get("cle") == cle), None)
        if champ is None:
            self._journal.warning(
                "✎ « %s » n'est pas un champ du schéma — refusé (défaut du "
                "module)", cle)
            return None
        if champ.get("type") == "secret":
            self._journal.warning(
                "✎ « %s » est un champ SECRET : il se demande par `secret()`, "
                "qui masque la saisie (§ 11.3)", cle)
            return None
        if self._corps._secret is None:
            return None
        try:
            return self._corps._secret(self.ident, cle,
                                       champ.get("libelle", cle), motif,
                                       False, defaut)
        except Exception as e:                                # noqa: BLE001
            self._journal.warning("✎ demande de saisie impossible : %s", e)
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

    def coffre(self):
        """Le coffre du corps, OUVERT — ou `None`. § 4.5.

        **Le mod ne connaît ni le chemin ni le maître**, et c'est tout l'objet
        de ce passage. Il ne peut donc pas désigner un autre fichier que celui
        que l'utilisateur a réglé, et le mot de passe maître n'est demandé
        qu'UNE fois pour toute l'application — pas une fois par mod qui s'y
        intéresse.

        `None` n'est pas une panne : aucun coffre réglé, ou l'utilisateur n'a
        pas voulu l'ouvrir. Les deux sont des réponses (invariant 9), et
        l'appelant les rend au modèle telles quelles.
        """
        if self._corps._ouvrir_coffre is None:
            return None
        try:
            return self._corps._ouvrir_coffre()
        except Exception as e:                                # noqa: BLE001
            # Un coffre qui ne s'ouvre pas ne fait pas tomber le mod : il rend
            # `None`, et le mod le DIT au modèle.
            self._journal.info("🔐 coffre indisponible : %s", e)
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
        # LA RÉPONSE DE LA PORTE, si l'on est dans un appel qui en a une —
        # voir `porter_accord`. Sans elle, cette traversée reposait la
        # question que l'autorisation venait de régler. ET LES ÉCRANS PASSENT
        # ENSEMBLE : trois écrans, une question — voir
        # `Sas.traverser_ensemble`.
        accord = getattr(self._appel, "accord", None)
        verdicts = self._corps.sas.traverser_ensemble(
            brutes, espace=self.espace, ident=self.ident, accord=accord)
        retenues = [v.piece for v in verdicts if v.retenue]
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
        le réglage ✍ du poste prime sur le droit du module (Règle 3).

        **QUATRE MODES, PAS UNE CASE.** C'était un booléen, et un booléen sur
        une capacité qu'on emploie souvent finit toujours du même côté : on
        laisse ouvert, parce que fermer coûte trop cher à l'usage. Entre les
        deux il manquait ce qui rend un poste tenable — « demande-moi » et
        surtout « fais-le, mais dis-le-moi ».

          • `interdit` — refus, et l'on dit OÙ se lève la barrière ;
          • `demander` — la porte pose la question, à chaque écriture ;
          • `prevenir` — ça s'écrit, et une bulle le dit. Rien n'attend ;
          • `autorise` — ça s'écrit, sans rien afficher.

        **IL RESSERRE, IL N'ÉLARGIT JAMAIS.** Réglé sur `autorise`, il ne
        rouvre pas un droit `ecrire_presse` que l'utilisateur a interdit : il
        cesse seulement d'ajouter sa propre barrière. C'est le sens de la
        Règle 3, et le confondre avec « le dernier réglage lu gagne » ferait
        d'un réglage de commodité une élévation de privilège.
        """
        # `coche_ancienne=True` : ce réglage ÉTAIT une case, et un fichier déjà
        # au format neuf ne repasse pas par la migration. Sans cela, un
        # `presse_ecrire: true` se lirait « illisible » donc « interdit », et
        # l'écriture se refermerait en silence au premier démarrage après la
        # mise à jour — chez celui, précisément, qui l'avait ouverte.
        mode = ct.decision(self._corps.config.lire("core.presse_ecrire",
                                                   ct.INTERDIT),
                           defaut=ct.INTERDIT, coche_ancienne=True)
        if mode == ct.INTERDIT:
            # ON DIT OÙ EST LE RÉGLAGE. « coupée par l'interrupteur ✍ »
            # nommait la cause sans donner le geste : l'utilisateur avait
            # accordé l'autorisation, voyait le refus arriver quand même, et
            # n'avait aucun moyen de savoir qu'une SECONDE barrière existait ni
            # où la lever. Un réglage dont on ignore l'emplacement ne se règle
            # jamais.
            return False, ("l'écriture au presse-papier est coupée par le "
                           "réglage ✍ du poste — il prime sur l'autorisation, "
                           "et se change dans l'onglet Poste, groupe "
                           "« Sources » : « Écriture au presse-papier »")
        if self._corps._ecrire_presse is None:
            return False, "ce poste ne sait pas écrire au presse-papier"
        apercu = _apercu_presse(contenu, genre)
        if mode == ct.DEMANDER:
            # `arbitrer` ET NON `demander_autorisation`, et c'est la seule
            # forme qui marche ici.
            #
            # `demander_autorisation` exige que le droit figure au manifeste de
            # l'appelant — c'est sa garantie, et elle est bonne : un mod ne
            # pose pas de questions qu'on ne peut ni prévoir ni éteindre. Mais
            # ce goulot-ci n'est pas celui d'un mod : le CORPS y passe aussi,
            # par son bouton 📋, et il ne déclare aucun droit `ecrire_presse`.
            # La demande serait alors refusée d'office — « ne figure pas à son
            # manifeste » — et le mode `demander` deviendrait un `interdit`
            # pour l'application elle-même, sans que rien ne l'annonce.
            rep = self.arbitrer(
                "✍ Écrire au presse-papier ?",
                f"{apercu}\n\nCe que le presse-papier contient sera REMPLACÉ.",
                ["Écrire", "Annuler"], defaut="Annuler")
            # `None` = expiré, interrompu, ou pas d'interface. Ni accord ni
            # refus (invariant 9) : on n'écrit pas, et on ne l'impute PAS à
            # l'utilisateur — le motif dit qui n'a pas répondu.
            if rep is None:
                return False, ("personne n'a répondu à la demande d'écriture "
                               "au presse-papier — rien n'a été écrit")
            if rep != "Écrire":
                return False, "écriture au presse-papier refusée"
        try:
            ok, motif = self._corps._ecrire_presse(contenu, genre)
        except Exception as e:                                # noqa: BLE001
            return False, f"l'écriture a échoué : {e}"
        # LA BULLE APRÈS COUP, ET SEULEMENT SI ÇA A MARCHÉ. Annoncer avant
        # ferait dire au poste qu'il a remplacé le presse-papier quand
        # l'écriture échoue derrière — la bulle deviendrait un mensonge, et
        # c'est la seule chose qu'une notification ne peut pas se permettre.
        if ok and mode == ct.PREVENIR:
            self.annoncer("✍ presse-papier remplacé", apercu,
                          cle="presse_ecrire")
        return ok, motif

    # =====================================================================
    # Écrire dans SON PROPRE paramétrage
    # =====================================================================
    def maj_parametre(self, cle: str, valeur) -> None:
        ok, motif = self._corps.registre.ecrire_parametre(self.ident, cle,
                                                          valeur)
        if not ok:
            self._journal.warning("⚙️  %s", motif)
            return
        if self._corps._parametre_appris is not None:
            try:
                self._corps._parametre_appris(
                    f"{self.espace}.{self.ident}.config.{cle}", valeur)
            except Exception as e:                            # noqa: BLE001
                self._journal.debug("⚙️  valeur non repeinte : %s", e)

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
        if self._corps._options_apprises is not None:
            try:
                self._corps._options_apprises(
                    f"{self.espace}.{self.ident}.config.{cle}",
                    list(champ["options"]), courant)
            except Exception as e:                            # noqa: BLE001
                self._journal.debug("⚙️  liste non repeinte : %s", e)

    # =====================================================================
    # Le reste
    # =====================================================================
    def journal(self):
        return self._journal

    def interrompu(self) -> str:
        """Le motif d'interruption, ou "". **Un TOUR, pas la session.**

        Le drapeau est unique dans l'application, et le barge-in le lève aussi
        bien que le ⏹ : ce que rend cette méthode ne distingue donc PAS « on
        t'a coupé la parole » de « on a tout arrêté ». Un travail de fond qui
        y renonce s'arrête sur une coupure de tour — et c'est exactement ce qui
        a fait abandonner une connexion Microsoft en pleine double
        authentification, emportant toute la séance.

        Pour « dois-je continuer un travail qui n'appartient à aucun tour ? »,
        la question est `session_vivante()`.
        """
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

    def session_vivante(self) -> bool:
        """La session tourne-t-elle encore ? — pour les travaux de FOND.

        **Vrai par défaut**, et ce n'est pas de l'optimisme : sans corps câblé
        — au banc, dans un outil — un module qui se croirait mort n'ouvrirait
        jamais rien. C'est l'arrêt qui doit être affirmé, pas la vie.
        """
        if self._corps._session_vivante is None:
            return True
        try:
            return bool(self._corps._session_vivante())
        except Exception:                                     # noqa: BLE001
            return True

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


# Ce qu'on montre du contenu qui part au presse-papier, dans la question comme
# dans la bulle. Assez pour reconnaître, pas assez pour recouvrir l'écran.
APERCU_PRESSE = 200


def _apercu_presse(contenu, genre: str) -> str:
    """De quoi RECONNAÎTRE ce qui va être écrit. **Jamais tout.**

    Approuver ce qu'on ne comprend pas n'est pas approuver (§ 2.3) : une
    question sans aperçu ferait cliquer « Écrire » sans savoir sur quoi. Mais
    l'inverse est un piège symétrique — dérouler un compte rendu entier dans
    une bulle recouvre l'écran de celui qu'on prétend informer, et l'on prend
    l'habitude de fermer sans lire.

    Ce qui n'est pas du texte se DÉCRIT plutôt que de se montrer : un `repr`
    d'octets n'apprend rien et peut être immense.
    """
    if genre != ct.TEXTE:
        taille = len(contenu) if hasattr(contenu, "__len__") else 0
        return f"{genre} — {taille} octet(s)"
    t = " ".join(str(contenu or "").split())
    return (f"« {_borner(t, APERCU_PRESSE)} » ({len(str(contenu or ''))} "
            f"signes)") if t else "(rien — le presse-papier serait vidé)"


__all__ = ["HoteCorps", "Vue", "MAX_OPTIONS", "MAX_LONGUEUR_OPTION",
           "MAX_MESSAGE"]
