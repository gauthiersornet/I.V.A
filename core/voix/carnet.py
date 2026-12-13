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
"""Le CARNET des voix — un par microphone. § 4.2.

> **Une empreinte vocale dépend de la chaîne de capture.**

Ce n'est pas un détail d'implémentation, c'est la nature de la chose. Le même
locuteur, capté par un ReSpeaker en champ lointain et par un casque
WH-1000XM4 collé aux lèvres, produit deux vecteurs qui ne se ressemblent pas :
la bande passante, le gain, la réverbération et le traitement du pilote entrent
tous dans l'empreinte. Les comparer donnerait des similarités qui ont l'air
normales et ne veulent rien dire — la pire façon d'échouer, parce qu'aucune
exception ne la signale.

D'où **un carnet par micro**, nommé d'après le NOM de l'appareil et non son
index — l'index change d'un branchement à l'autre, le nom non
(`core/peripheriques.py` fait le même choix, pour la même raison).

**Les rôles vivent DANS le carnet**, et c'est la conséquence la moins évidente.
Un poste réel le montre : sur le ReSpeaker, une voix est désignée AUTORITÉ ; sur
le casque, il n'y en a aucune. C'est cohérent — si l'on ne sait pas reconnaître
quelqu'un sur ce micro-là, on ne doit pas lui accorder par héritage le droit
d'autoriser une action. Un rôle qui suivrait la personne d'un micro à l'autre
donnerait le pouvoir d'accorder sans le moyen de vérifier.

**Le modèle d'empreinte est ESTAMPILLÉ.** S'il change, le carnet est ignoré et
on le DIT. Des vecteurs d'un autre modèle ne sont pas comparables, et les lire
quand même produirait des verdicts d'identité tirés au sort.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path
from typing import Optional, Sequence

from core.voix import roles as rl

logger = logging.getLogger("core.voix.carnet")

PREFIXE = "signatures-"
HISTORIQUE = "signatures.npz"        # le carnet d'avant la séparation par micro
CLE_MODELE = "__model__"
CLE_ROLES = "__roles__"
CLE_IGNOREES = "__ignored__"         # forme antérieure, lue jamais réécrite
CLE_ASSISTANT = "__assistant__"
# CE QUE CHAQUE VOIX DÉLIVRE contre sa propre référence, mesuré à l'enrôlement.
# Un SCALAIRE par voix, et rien d'autre : on ne réentend pas une voix depuis un
# nombre. C'est l'échelle sur laquelle se place la barre de l'inconnu — sans
# elle, on la plaçait à mi-chemin de 1, c'est-à-dire sur une échelle imaginaire.
CLE_GENEROSITE = "__generosite__"


def etiquette(nom_micro: Optional[str]) -> str:
    """Le nom de fichier d'un micro. Le NOM, jamais l'index.

    Quarante caractères : les pilotes Windows produisent des noms à rallonge,
    et un nom de fichier trop long échoue à l'écriture sur certains chemins —
    au moment de SAUVEGARDER un enrôlement, c'est-à-dire au pire moment.
    """
    # Les accents sont RÉDUITS, pas supprimés : « Écran » et « Micro intégré »
    # sont des noms d'appareils ordinaires en français, et les jeter
    # caractère par caractère laissait une chaîne vide — donc l'étiquette
    # « defaut », donc DEUX micros différents partageant le même carnet, avec
    # des empreintes incomparables et aucun message pour le dire.
    plat = unicodedata.normalize("NFKD", nom_micro or "defaut")
    plat = "".join(c for c in plat if not unicodedata.combining(c))
    slug = re.sub(r"[^A-Za-z0-9]+", "-", plat).strip("-")
    return (slug[:40] or "defaut").lower()


def _apercu(chemin) -> tuple[str, int]:
    """(modèle, nombre de voix) d'un carnet, SANS le verrou du modèle.

    `Carnet.charger()` refuse un carnet écrit avec un autre modèle
    d'empreinte, et c'est juste : ses vecteurs ne se comparent pas aux nôtres.
    Mais pour PROPOSER, il faut d'abord savoir ce qu'un fichier contient — y
    compris quand il est incompatible, précisément pour ne pas le proposer.
    Passer par `charger()` rendait zéro voix pour tout le monde, donc aucune
    suggestion, y compris pour des carnets parfaitement utilisables.

    Ne lève jamais : un fichier illisible ne se propose simplement pas.
    """
    try:
        import numpy as np
        data = np.load(Path(chemin), allow_pickle=False)
    except Exception:                                         # noqa: BLE001
        return "", 0
    fichiers = list(data.files)
    estampille = str(data[CLE_MODELE]) if CLE_MODELE in fichiers else ""
    voix = [k for k in fichiers if not k.startswith("__")]
    return estampille, len(voix)


class Carnet:
    """Les empreintes et les rôles d'UN micro. Chargé, sauvé, jamais deviné."""

    def __init__(self, dossier, modele: str, micro: Optional[str] = None):
        self.dossier = Path(dossier)
        self.modele = modele
        self.micro = etiquette(micro) if micro is not None else None
        self.chemin = (self.dossier / f"{PREFIXE}{self.micro}.npz"
                       if self.micro else self.dossier / HISTORIQUE)
        # Le carnet d'avant la séparation par micro : on l'adopte UNE fois,
        # puis on écrit sous le nouveau nom.
        #
        # **Et seulement s'il n'existe encore AUCUN carnet par micro.** Sinon
        # chaque nouvel appareil branché hériterait d'empreintes prises sur un
        # micro qu'on ne sait plus nommer — exactement ce que ce fichier existe
        # pour empêcher. L'historique est un pont franchi une fois, pas un
        # filet pour tous les micros à venir.
        self._a_migrer: Optional[Path] = None
        ancien = self.dossier / HISTORIQUE
        if self.micro and not self.chemin.exists() and ancien.exists() \
                and not any(self.dossier.glob(f"{PREFIXE}*.npz")):
            self._a_migrer, self.chemin = self.chemin, ancien
        self.voix: dict = {}
        self.roles: dict = {}
        # {nom: générosité} — ce que chaque voix délivre contre sa propre
        # référence. Un scalaire, mesuré à l'enrôlement, jamais un vecteur.
        self.generosites: dict = {}
        # {signature de synthèse: vecteur} — plusieurs voix d'assistant
        # coexistent dans un même carnet, une par timbre entendu.
        self.assistants: dict = {}
        # Celle des carnets d'avant, écrite sans signature. On ne la jette pas :
        # elle vaut mieux que rien tant qu'on n'a pas appris la voix courante.
        self.assistant_sans_voix = None
        # La voix de synthèse ACTIVE. Posée par la chaîne au démarrage ; sans
        # elle, `assistant` retombe sur le repli sans signature.
        self.signature: str = ""
        self.motif = ""

    # ------------------------------------------------------------------
    @classmethod
    def disponibles(cls, dossier) -> list[tuple[str, Path]]:
        """[(micro, chemin)] des carnets déjà constitués — pour l'écran."""
        d = Path(dossier)
        if not d.is_dir():
            return []
        out = [(p.stem[len(PREFIXE):], p) for p in sorted(d.glob(f"{PREFIXE}*.npz"))]
        if (d / HISTORIQUE).exists():
            out.append(("(historique)", d / HISTORIQUE))
        return out

    @classmethod
    def suggerer(cls, dossier, micro: Optional[str],
                 modele: str = "") -> list[dict]:
        """Les carnets d'AUTRES micros qu'on pourrait reprendre, les meilleurs
        d'abord. `[]` quand il n'y a rien à proposer.

        **Ce n'est PAS une adoption automatique, et la nuance porte tout le
        poids.** Une empreinte vocale dépend du micro qui l'a prise : la même
        voix, captée par un réseau de micros à un mètre et par le micro
        intégré d'un portable, ne donne pas le même vecteur. Reprendre un
        carnet d'ailleurs peut donc ne reconnaître personne, ou pire,
        reconnaître de travers. C'est précisément ce que la séparation par
        micro existe pour empêcher.

        Mais ne RIEN proposer coûte plus cher que le risque : changer de micro
        faisait perdre l'autorité vocale d'un coup, sans qu'un mot dise que les
        empreintes étaient là, intactes, sous un autre nom — et l'utilisateur
        se retrouvait à tout réenrôler en croyant avoir tout perdu.

        On propose donc, on n'adopte pas. Deux critères, dans cet ordre :

          • **la PROXIMITÉ du nom.** « ReSpeaker 4 Mic Array (UAC1.0) » et
            « Microphone (ReSpeaker 4 Mic Array) » sont le même appareil vu par
            deux pilotes — c'est le cas le plus fréquent, et celui où reprendre
            le carnet est presque toujours juste ;
          • **la RICHESSE**, ensuite. À proximité égale, le carnet qui porte le
            plus de voix est celui qui fait gagner le plus de travail.
        """
        import difflib
        vise = etiquette(micro)
        out = []
        for nom, chemin in cls.disponibles(dossier):
            if nom == vise:
                continue
            estampille, combien = _apercu(chemin)
            # Un carnet VIDE ne se propose pas : il ne ferait gagner que la
            # peine de le choisir.
            if not combien:
                continue
            # UN AUTRE MODÈLE D'EMPREINTE NE SE PROPOSE PAS NON PLUS. Ses
            # vecteurs ne sont pas comparables aux nôtres — les reprendre
            # donnerait des similarités d'allure normale et des verdicts
            # d'identité tirés au sort. C'est la raison même pour laquelle
            # `charger()` les refuse ; la proposition ne va pas les contourner.
            if modele and estampille and estampille != modele:
                continue
            proximite = difflib.SequenceMatcher(None, vise, nom).ratio()
            out.append({"micro": nom, "chemin": Path(chemin),
                        "voix": combien, "proximite": round(proximite, 3),
                        "modele": estampille})
        # LA PROXIMITÉ DU NOM D'ABORD : « ReSpeaker 4 Mic Array (UAC1.0) » et
        # « Microphone (ReSpeaker 4 Mic Array) » sont le même appareil vu par
        # deux pilotes, et c'est le cas où reprendre est presque toujours
        # juste. La richesse ensuite, à proximité égale.
        out.sort(key=lambda c: (c["proximite"], c["voix"]), reverse=True)
        return out

    def charger(self) -> bool:
        """Rend faux si le carnet est absent, illisible, ou d'un AUTRE modèle.

        Les trois cas se distinguent par `motif` : « pas encore de carnet »
        appelle un enrôlement, « autre modèle » appelle un ré-enrôlement, et
        « illisible » appelle un regard sur le fichier.
        """
        if not self.chemin.exists():
            self.motif = (f"aucun carnet pour ce micro ({self.micro or 'défaut'})")
            return False
        try:
            import numpy as np
            data = np.load(self.chemin, allow_pickle=False)
        except ImportError:
            self.motif = "numpy n'est pas installé"
            return False
        except Exception as e:                                # noqa: BLE001
            self.motif = f"carnet illisible ({e})"
            logger.warning("📖 %s : %s", self.chemin.name, self.motif)
            return False

        fichiers = list(data.files)
        estampille = str(data[CLE_MODELE]) if CLE_MODELE in fichiers else ""
        if estampille != self.modele:
            # Des vecteurs d'un autre modèle ne sont PAS comparables. Les lire
            # quand même donnerait des similarités qui ont l'air normales et
            # des verdicts d'identité tirés au sort.
            qui = estampille or "un modèle inconnu"
            self.motif = (f"carnet écrit avec « {qui} », pas "
                          f"« {self.modele} » — les voix sont à réenrôler")
            logger.warning("📖 %s : %s", self.chemin.name, self.motif)
            return False

        # LES EMPREINTES D'ASSISTANT, UNE PAR VOIX DE SYNTHÈSE. Ce que le micro
        # entend de l'assistant dépend du moteur ET de la voix choisie : passer
        # de Kokoro à Piper produit un timbre entièrement différent. Une clé
        # unique les écrasait l'une l'autre, et l'assistant comparé à une
        # empreinte périmée ne se reconnaissait plus.
        #
        # L'ancienne clé sans signature est lue comme « on ne sait pas de
        # quelle voix » : elle sert de repli tant qu'aucune signature ne
        # correspond, plutôt que d'être jetée.
        self.assistants = {k[len(CLE_ASSISTANT) + 1:]: data[k]
                           for k in fichiers
                           if k.startswith(CLE_ASSISTANT + ":")}
        self.assistant_sans_voix = (data[CLE_ASSISTANT]
                                    if CLE_ASSISTANT in fichiers else None)
        self.voix = {k: data[k] for k in fichiers if not k.startswith("__")}
        # LA GÉNÉROSITÉ, un scalaire par voix. Absente d'un carnet écrit avant
        # sa création : la voix garde alors sa valeur de repli, et se ré-enrôle
        # quand on veut la mesure — quelques secondes qui se justifient
        # d'elles-mêmes.
        self.generosites = {}
        if CLE_GENEROSITE in fichiers:
            for item in data[CLE_GENEROSITE]:
                nom, _, valeur = str(item).rpartition("=")
                try:
                    if nom:
                        self.generosites[nom] = float(valeur)
                except ValueError:
                    continue
        self.roles = {}
        if CLE_IGNOREES in fichiers:                 # forme antérieure
            self.roles = {str(x): rl.IGNOREE for x in data[CLE_IGNOREES]}
        if CLE_ROLES in fichiers:
            for item in data[CLE_ROLES]:
                nom, _, role = str(item).rpartition("=")
                if nom and role:
                    self.roles[nom] = rl.lire(role)
        self.motif = ""
        if self._a_migrer is not None:
            logger.info("📖 carnet historique repris pour le micro « %s » — "
                        "il sera écrit sous son propre nom", self.micro)
        return True

    def enregistrer(self) -> tuple[bool, str]:
        """Écrit le carnet. La migration se fait ICI, au premier écrit."""
        try:
            import numpy as np
        except ImportError:
            return False, "numpy n'est pas installé"
        cible = self._a_migrer or self.chemin
        contenu = {CLE_MODELE: np.array(self.modele),
                   CLE_ROLES: np.array([f"{n}={r}" for n, r in
                                        self.roles.items()]),
                   CLE_GENEROSITE: np.array(
                       [f"{n}={g:.4f}" for n, g in
                        (self.generosites or {}).items() if g > 0])}
        # ON AJOUTE, ON N'ÉCRASE PAS. Revenir à une voix de synthèse déjà
        # apprise doit la retrouver telle quelle : l'aller-retour Kokoro ↔
        # Piper ne doit rien coûter.
        for sig, vecteur in (self.assistants or {}).items():
            if vecteur is not None:
                contenu[f"{CLE_ASSISTANT}:{sig}"] = vecteur
        if self.assistant_sans_voix is not None:
            contenu[CLE_ASSISTANT] = self.assistant_sans_voix
        contenu.update(self.voix)
        try:
            cible.parent.mkdir(parents=True, exist_ok=True)
            np.savez(cible, **contenu)
        except OSError as e:
            return False, f"le carnet n'a pas pu être écrit : {e}"
        if self._a_migrer is not None:
            self.chemin, self._a_migrer = cible, None
        return True, f"{len(self.voix)} voix enregistrée(s) dans {cible.name}"

    # ------------------------------------------------------------------
    def roles_du_micro(self) -> rl.Roles:
        """Les rôles, sous la forme que le reste de la chaîne attend.

        Une voix présente sans rôle déclaré vaut le DÉFAUT — elle parle, elle
        n'accorde pas. L'autorité, elle, est toujours écrite : on ne la déduit
        jamais (§ 4.2).
        """
        table = {nom: self.roles.get(nom, rl.DEFAUT) for nom in self.voix}
        return rl.Roles(table, journal=logger)

    def voisine(self, alpha: float = 2.0) -> dict[str, tuple[str, float]]:
        """Pour chaque voix, LA plus proche — et rien d'autre.

        **Une voisine, pas une matrice.** Ce qu'on a besoin de savoir tient en
        une ligne par voix : « celle-ci se confondra surtout avec celle-là ».
        Un tableau croisé dirait la même chose en n² cases, et personne ne le
        lirait — or c'est un avertissement, et un avertissement qu'on ne lit
        pas ne sert à rien.

        **Une proximité n'est pas un défaut à corriger, c'est un fait à
        connaître.** Deux voix proches seront confondues de temps en temps —
        aucun réglage n'y changera rien, c'est le signal qui ne les sépare pas.
        Ce qui se décide, en revanche, c'est ce qu'on accepte quand la
        confusion arrive : si l'une porte l'autorité et l'autre non, se
        tromper revient à prêter des droits. Personne d'autre que celui qui
        tient le carnet ne peut arbitrer cela.

        On le CALCULE plutôt que de le supposer : les vecteurs sont là, et
        `similarite` répond en une ligne.

        **Le critère est EXACTEMENT celui de la décision**, et il faut que ce
        soit le même : marquer d'après une formule et trancher d'après une
        autre signalerait des couples qu'on distingue très bien, et tairait
        ceux qu'on confond.

            séparation(A, B) = 1 − sim(A, B)
            écart exigé      = séparation(A, B) / α

        On signale un couple quand l'écart exigé tombe si bas que le bruit
        ordinaire de mesure suffit à le franchir : à ce moment-là, la décision
        ne repose plus sur ce qui distingue les deux voix, mais sur ce qui
        varie d'un échantillon à l'autre.

        C'est le point où le système atteint sa limite — et cette limite ne se
        règle pas, elle se DIT.

        Rend {nom: (voisine, similarité)} — et SEULEMENT les voix dont la
        voisine est assez proche pour qu'on les confonde. Les autres n'y
        figurent pas : signaler ce qui va bien noierait ce qui ne va pas.

        L'assistant y participe sous `__assistant__` quand son empreinte est
        connue. Le confondre avec quelqu'un a exactement les mêmes
        conséquences, dans l'autre sens : sa propre voix prendrait les droits
        d'une personne, ou l'inverse.
        """
        from core.voix.bargein import similarite

        lot = dict(self.voix)
        vecteur = self.assistant
        if vecteur is not None:
            lot[CLE_ASSISTANT] = vecteur
        noms = list(lot)
        sortie: dict[str, tuple[str, float]] = {}
        for a in noms:
            proches = [(similarite(lot[a], lot[b]), b) for b in noms if b != a]
            proches = [(s, b) for s, b in proches if s >= 0]
            if not proches:
                continue
            s, b = max(proches)
            # L'écart que ce couple-là exige pour être départagé. Plus les deux
            # voix se ressemblent, moins elles peuvent en produire — et sous un
            # certain point, ce qu'on exige est si faible que le bruit de
            # mesure suffit à le franchir.
            exigee = (1.0 - max(0.0, min(1.0, s))) / max(0.1, alpha)
            if exigee <= self.bruit_de_mesure:
                sortie[a] = (b, float(s))
        return sortie

    # CE QUE VAUT LE BRUIT D'UNE MESURE, en similarité. Deux empreintes de la
    # MÊME voix, prises sur deux fenêtres différentes, ne rendent pas le même
    # score : le timbre change d'un mot à l'autre, la distance au micro varie,
    # une syllabe sourde ressemble à tout le monde. Cet écart-là ne distingue
    # personne.
    #
    # Quand l'écart EXIGÉ pour départager deux voix descend à ce niveau, la
    # décision ne repose plus sur ce qui les sépare mais sur ce qui varie —
    # autant dire qu'on les confondra. 0,15 correspond à une ressemblance
    # mutuelle d'environ 0,70 (α = 2).
    bruit_de_mesure = 0.15

    def importer(self, autre: Path) -> tuple[bool, str]:
        """Recopie les voix d'un AUTRE micro — pour amorcer, pas pour servir.

        **Sans l'empreinte de l'Assistant** : la voix de synthèse dépend du
        couple haut-parleurs/micro, et la recopier ferait prendre l'écho pour
        un locuteur.

        **Et sans les rôles.** Un rôle donne le droit d'accorder ; l'hériter
        d'un micro sur lequel on ne sait pas vérifier reviendrait à donner le
        pouvoir sans le moyen de le contrôler. On repart de `defaut`, et
        l'utilisateur redésigne son autorité en connaissance de cause.
        """
        source = Carnet(autre.parent, self.modele)
        source.chemin = autre
        source._a_migrer = None
        if not source.charger():
            return False, source.motif
        self.voix.update(source.voix)
        return True, (f"{len(source.voix)} voix reprises de {autre.name} — "
                      "les rôles sont à redésigner sur CE micro")

    # ==================================================================
    # ON NE GARDE QUE LES VECTEURS
    # ==================================================================
    # Un enregistrement de voix est une donnée biométrique : il identifie une
    # personne, il ne se change pas comme un mot de passe, et il s'écoute. Un
    # vecteur de 256 flottants identifie aussi — c'est son métier — mais il ne
    # se réécoute PAS : on ne reconstruit pas la parole depuis l'empreinte.
    #
    # D'où la règle, et elle vaut pour tout ce paquet : **l'audio d'un
    # enrôlement ne touche jamais le disque.** On capte, on calcule, on jette.
    # Le carnet ne contient que des vecteurs, et c'est ce qui rend acceptable
    # de le laisser sur un poste hospitalier.

    def enroler(self, nom: str, vecteur, role: Optional[str] = None) -> None:
        """Retient l'EMPREINTE. Jamais l'audio — il ne nous est pas confié.

        L'appelant tient les échantillons le temps du calcul et les laisse
        mourir avec sa variable. Rien ici n'écrit de son, et rien n'en réclame.
        """
        self.voix[nom] = vecteur
        if role is not None:
            self.roles[nom] = rl.lire(role)

    def residus_audio(self) -> list:
        """Les enregistrements qui traînent encore dans le dossier des voix.

        Les versions antérieures importaient des `.wav` puis les LAISSAIENT
        là — le carnet faisait foi, mais la voix de chacun restait sur le
        disque, sauvegardée et indexée avec le reste. On les nomme.

        **On ne les efface pas d'office.** Détruire un fichier que
        l'utilisateur n'a pas demandé de détruire est exactement ce que ce
        projet refuse partout ailleurs ; on le lui montre, il tranche.
        """
        if not self.dossier.is_dir():
            return []
        return sorted(p for p in self.dossier.glob("*.wav"))

    def purger_audio(self) -> tuple[int, list]:
        """Efface les enregistrements. **Sur geste explicite, jamais seul.**

        Rend (effacés, ce qui a résisté). Les vecteurs restent : c'est eux qui
        servent, et l'audio n'apportait rien de plus qu'un risque.
        """
        efface, resistants = 0, []
        for p in self.residus_audio():
            try:
                p.unlink()
                efface += 1
            except OSError as e:
                resistants.append((p.name, str(e)))
        if efface:
            logger.info("🔑 %d enregistrement(s) de voix effacé(s) — seuls les "
                        "vecteurs restent, et ils ne se réécoutent pas", efface)
        return efface, resistants

    def oublier(self, nom: str) -> bool:
        """Retire UNE voix, son vecteur et son rôle. Rend faux si elle n'y était pas.

        Le retour a été ajouté après coup : l'écran de retrait ne pouvait pas
        distinguer « retiré » de « n'y était pas », et disait « retiré » dans
        les deux cas.
        """
        parti = self.voix.pop(nom, None) is not None
        if self.roles.pop(nom, None) is not None:
            parti = True
        return parti

    def autorite(self) -> Optional[str]:
        for nom, r in self.roles.items():
            if r == rl.AUTORITE and nom in self.voix:
                return nom
        return None

    # ------------------------------------------------------------------
    @property
    def assistant(self):
        """L'empreinte de la voix de synthèse ACTIVE, ou le repli, ou `None`.

        Le reste de la chaîne ne connaît que cet attribut : la signature
        n'existe que dans ce fichier, et l'on peut donc ajouter des timbres
        sans que personne ait à s'en apercevoir.
        """
        if self.signature and self.signature in self.assistants:
            return self.assistants[self.signature]
        # PAS DE REPLI SUR UNE AUTRE SIGNATURE CONNUE. Comparer la voix de
        # Kokoro à l'empreinte de Piper ne rend pas un verdict prudent : il
        # rend un verdict FAUX, et c'est ainsi que l'assistant se prend pour
        # l'utilisateur. Le repli sans signature, lui, reste — il vient d'un
        # carnet d'avant, où une seule voix existait.
        if self.signature:
            return None
        return self.assistant_sans_voix

    @assistant.setter
    def assistant(self, vecteur) -> None:
        """Ranger une empreinte SOUS la signature courante."""
        if vecteur is None:
            if self.signature:
                self.assistants.pop(self.signature, None)
            else:
                self.assistant_sans_voix = None
            return
        if self.signature:
            self.assistants[self.signature] = vecteur
        else:
            self.assistant_sans_voix = vecteur

    def oublier_assistant(self, signature: str = "") -> bool:
        """Retire l'empreinte d'une voix de synthèse — celle en cours par défaut.

        Elle se réapprend toute seule : dès que l'assistant reparle et qu'on
        entend une voix qui n'est dans le carnet, c'est la sienne.
        """
        sig = signature or self.signature
        if sig:
            return self.assistants.pop(sig, None) is not None
        parti = self.assistant_sans_voix is not None
        self.assistant_sans_voix = None
        return parti

    def reprendre(self, source) -> tuple[bool, str]:
        """Reprend un carnet voisin, ET L'ÉCRIT sous notre nom.

        Mince couche au-dessus d'`importer`, qui fait déjà le bon travail et le
        fait mieux : ni l'empreinte de l'assistant — elle dépend du couple
        haut-parleurs/micro — ni les RÔLES. J'avais d'abord recopié les rôles
        ; c'était une régression de sécurité, et `importer` porte l'argument
        qui la réfute : hériter du droit d'accorder sur un micro où l'on ne
        sait pas encore vérifier, c'est donner le pouvoir sans le contrôle.

        Ce que cette méthode ajoute : l'écriture immédiate sous notre propre
        nom. Le fichier d'origine n'est pas touché — rebrancher l'ancien micro
        doit le retrouver intact.
        """
        chemin = Path(source)
        ok, dit = self.importer(chemin)
        if not ok:
            return False, dit
        if not len(self.voix):
            return False, "ce carnet ne porte aucune voix"
        ecrit, motif = self.enregistrer()
        if not ecrit:
            return False, motif
        return True, (f"{len(self.voix)} voix reprises de « {chemin.stem} » — "
                      "les rôles sont à redésigner sur CE micro, et les "
                      "empreintes viennent d'un autre appareil : si l'on te "
                      "reconnaît mal, réenrôle-toi")

    def __len__(self) -> int:
        return len(self.voix)

    def __repr__(self) -> str:
        return (f"<Carnet {self.micro or 'défaut'} : {len(self.voix)} voix, "
                f"autorité={self.autorite()}>")


def pour_le_micro(dossier, modele: str, micro: Optional[str]
                  ) -> tuple[Carnet, str]:
    """Le carnet du micro courant, et ce qu'il faut DIRE à l'utilisateur.

    C'est ici que se joue le changement de micro. Sans carnet pour l'appareil
    branché, il n'y a **aucune autorité** — donc le canal vocal des
    autorisations ne s'ouvre pas (§ 9.4). Ce n'est pas un doute qui se relance
    à chaque question : c'est un état qui se dit une fois, et qui se corrige en
    enrôlant sa voix sur ce micro-là.
    """
    c = Carnet(dossier, modele, micro)
    if c.charger():
        if c.autorite() is None:
            return c, (f"aucune voix n'a autorité sur « {c.micro} » — les "
                       "questions d'autorisation partiront à l'écran")
        return c, ""
    # LES CANDIDATS SONT CLASSÉS, pas seulement énumérés. La version d'avant
    # listait les autres carnets et concluait « il faudra réenrôler » : c'était
    # exact et inutilisable. Changer de micro faisait perdre l'autorité d'un
    # coup, et rien ne disait lequel des trois carnets reprendre — ni qu'on
    # pouvait le reprendre du tout.
    autres = Carnet.suggerer(dossier, micro, modele)
    conseil = ""
    if autres:
        # LES DEUX MOITIÉS, et il faut les deux. Proposer sans avertir ferait
        # reprendre des empreintes prises ailleurs en croyant récupérer son
        # autorité ; avertir sans proposer — ce que faisait la version d'avant
        # — laissait réenrôler tout un carnet qui existait déjà à côté.
        conseil = (" — on peut reprendre un carnet existant : "
                   + ", ".join(f"« {a['micro']} » ({a['voix']} voix)"
                               for a in autres[:3])
                   + ". Les empreintes viennent d'un autre micro : si l'on te "
                     "reconnaît mal, il faudra réenrôler")
    return c, (c.motif + conseil)


__all__ = ["Carnet", "etiquette", "pour_le_micro", "PREFIXE", "HISTORIQUE",
           "CLE_MODELE", "CLE_ROLES", "CLE_ASSISTANT"]
