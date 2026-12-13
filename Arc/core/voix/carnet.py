#!/usr/bin/env python3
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
        self.assistant = None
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

        self.assistant = data[CLE_ASSISTANT] if CLE_ASSISTANT in fichiers else None
        self.voix = {k: data[k] for k in fichiers if not k.startswith("__")}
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
                                        self.roles.items()])}
        if self.assistant is not None:
            contenu[CLE_ASSISTANT] = self.assistant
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

    def oublier(self, nom: str) -> None:
        self.voix.pop(nom, None)
        self.roles.pop(nom, None)

    def autorite(self) -> Optional[str]:
        for nom, r in self.roles.items():
            if r == rl.AUTORITE and nom in self.voix:
                return nom
        return None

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
    autres = [(m, p) for m, p in Carnet.disponibles(dossier)
              if m != c.micro]
    conseil = ""
    if autres:
        # Le conseil n'est pas une invitation à copier : c'est pour dire
        # d'où l'on POURRAIT repartir. La recopie n'emporte pas les rôles.
        conseil = (" — un carnet existe pour "
                   + ", ".join(f"« {m} »" for m, _ in autres[:3])
                   + ", mais les empreintes d'un autre micro ne sont pas "
                     "comparables : il faudra réenrôler")
    return c, (c.motif + conseil)


__all__ = ["Carnet", "etiquette", "pour_le_micro", "PREFIXE", "HISTORIQUE",
           "CLE_MODELE", "CLE_ROLES", "CLE_ASSISTANT"]
