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
"""Le COFFRE — un KeePass, et ce que le modèle n'en verra jamais.

**IL APPARTIENT AU CORPS, comme le presse-papier et l'écran.** Il vivait
d'abord dans `MCP/poste`, et c'était une erreur de couche : le corps en a
besoin pour lui-même — le mot de passe de la session Microsoft qu'un connecteur
réclame à chaque démarrage — et le corps n'importe jamais un mod. Le mod, lui,
y accède par ses droits, exactement comme il accède à l'écran.

C'est la même répartition que pour le presse-papier : la ressource est au
corps, la capacité est déclarée au manifeste, et la porte tranche.

Un fichier `.kdbx`, le format de KeePass. Ce choix a une conséquence qui vaut
d'être dite : **le coffre s'ouvre aussi dans KeePassXC.** L'utilisateur n'est
prisonnier ni de cette application ni de moi — il peut lire, réparer,
sauvegarder son coffre avec un outil qu'il connaît déjà, et le jour où ce
programme disparaît, ses mots de passe sont toujours là.

**LA RÈGLE QUI TIENT TOUT LE FICHIER : le mot de passe ne remonte JAMAIS au
modèle.** Ni en résultat d'outil, ni en pièce, ni en aperçu, ni en journal. Le
modèle apprend qu'un compte existe et qu'il porte tel identifiant ; il peut
demander qu'on le TAPE ou qu'on le COPIE, et c'est le poste qui exécute. La
différence n'est pas de degré : dans un cas le secret traverse le réseau et
s'inscrit dans l'historique d'une conversation hébergée, dans l'autre il ne
quitte pas la machine.

C'est aussi pourquoi il n'existe **aucun** outil « lis-moi ce mot de passe ».
Ce n'est pas un oubli qu'on comblera : c'est la propriété du coffre.

Le mot de passe MAÎTRE, lui, vit en mémoire vive pour la durée de la session —
jamais EN CLAIR sur le disque, jamais dans la configuration. `oublier()` le
retire, et l'arrêt de session le fait aussi. Le mode « session » (voir plus
bas) le confie SCELLÉ à Windows, et c'est la seule exception — dite à qui la
choisit.
"""

from __future__ import annotations

import logging
import secrets
import sys
import threading
from pathlib import Path
from typing import Optional

logger = logging.getLogger("core.coffre")

# ============================================================================
# ENGENDRER PLUTÔT QUE TRANSCRIRE — le principe fondateur de l'application
# ============================================================================
# **Ce que le modèle n'a jamais eu, il ne peut ni le divulguer ni l'inventer.**
#
# Deux dangers d'un seul geste, et la même parade pour les deux. Si le modèle
# fournit le mot de passe, il l'a — donc il a traversé le réseau, il s'est
# inscrit dans l'historique d'une conversation hébergée, et il pourra
# reparaître ailleurs. Et s'il le REDONNE plus tard, rien ne garantit qu'il le
# redonne juste : un caractère de travers dans une recopie, et l'on cherche
# pendant une heure pourquoi un compte se verrouille.
#
# La parade est la même : **le modèle DÉSIGNE, le corps SUBSTITUE.** Il demande
# « range un mot de passe pour Intranet », le corps l'engendre, le range, et
# saura le taper le moment venu. Le modèle n'a manipulé qu'un titre.
#
# L'exception existe — un service peut imposer un mot de passe précis — mais
# elle ne se prend pas en silence : voir `coffre_ranger`, l'aperçu le DIT en
# toutes lettres, parce qu'accepter cela change ce que le modèle sait de vous.

LETTRES = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
CHIFFRES = "0123456789"

# LES SYMBOLES « PRATIQUES », ET LE MOT EST DE L'UTILISATEUR. Ceux qui se
# tapent sans clavier exotique et que les formulaires acceptent en général.
# On écarte l'espace, le guillemet, l'apostrophe et l'antislash : ils cassent
# les champs qui échappent mal, et un mot de passe qu'on ne peut pas saisir
# n'est pas un mot de passe.
#
# ON N'ÉCARTE PAS les caractères confondables — l et 1, O et 0. La règle
# habituelle vient des mots de passe qu'on LIT et qu'on RECOPIE ; celui-ci ne
# se lit jamais à voix haute et se tape par la machine. Amputer l'alphabet
# coûterait de l'entropie pour un confort dont personne n'a l'usage ici.
SYMBOLES = "*/-?!@#$%+=_.:;()[]{}<>~^&"

LONGUEUR_DEFAUT = 24

# Ce qu'on accorde à un secret déposé au presse-papier. Assez pour un
# Ctrl+V — souvent deux, quand la page redemande —, assez peu pour qu'un
# poste laissé sans surveillance ne garde pas un mot de passe collable.
DELAI_PRESSE_S = 45.0

# Le groupe où l'on range ce qu'on crée. KeePass en a toujours un à la racine ;
# on n'en fabrique pas de nouveau, pour que le coffre reste lisible dans
# KeePassXC exactement comme l'utilisateur l'a organisé.
GROUPE_DEFAUT = ""


def engendrer(longueur: int = LONGUEUR_DEFAUT, *, lettres: bool = True,
              chiffres: bool = True, symboles: bool = True) -> str:
    """Un mot de passe que PERSONNE n'a choisi. Voir l'en-tête du fichier.

    `secrets`, jamais `random` : le second est un générateur reproductible fait
    pour les simulations, et sa graine se devine. La distinction ne se voit pas
    à la lecture du mot de passe produit — c'est bien le problème.

    **CHAQUE CLASSE DEMANDÉE EST GARANTIE PRÉSENTE.** Tirer au hasard dans
    l'alphabet réuni produit, une fois sur quelques dizaines, un mot sans aucun
    chiffre : le formulaire le refuse, l'utilisateur ne comprend pas pourquoi,
    et le défaut ne se reproduit pas quand on le cherche. On impose donc un
    caractère de chaque classe, puis on complète, puis on BAT le tout — sans ce
    dernier mélange, les premiers caractères trahiraient l'ordre des classes.

    Une longueur trop courte pour porter une classe de chaque est RELEVÉE, pas
    refusée : refuser rendrait la main sans mot de passe pour un réglage que
    l'utilisateur croyait valide.
    """
    classes = [alpha for alpha, voulu in
               ((LETTRES, lettres), (CHIFFRES, chiffres), (SYMBOLES, symboles))
               if voulu]
    if not classes:
        classes = [LETTRES]
    longueur = max(len(classes), min(int(longueur or LONGUEUR_DEFAUT), 128))
    tout = "".join(classes)
    mot = [secrets.choice(a) for a in classes]
    mot += [secrets.choice(tout) for _ in range(longueur - len(mot))]
    # `SystemRandom.shuffle` et non `random.shuffle` : le mélange doit être
    # aussi imprévisible que le tirage, sinon la position des classes se déduit.
    secrets.SystemRandom().shuffle(mot)
    return "".join(mot)


def decrire(longueur: int, lettres: bool, chiffres: bool,
            symboles: bool) -> str:
    """Ce qu'on MONTRE de ce qu'on va engendrer — sa forme, jamais sa valeur.

    L'utilisateur doit pouvoir juger ce qu'il approuve. « Un mot de passe » ne
    dit rien ; « 24 signes, lettres, chiffres et symboles » se juge en une
    seconde contre les exigences d'un formulaire.
    """
    quoi = [nom for nom, voulu in (("lettres", lettres), ("chiffres", chiffres),
                                   ("symboles", symboles)) if voulu]
    return (f"{longueur} signes — "
            + (", ".join(quoi) if quoi else "lettres")
            + " — engendré par l'application, personne ne le choisit")


# ============================================================================
# LE FICHIER CLÉ — le second facteur, et sa contrepartie
# ============================================================================
# KeePass accepte n'importe quel fichier comme clé : c'est son CONTENU qui est
# mêlé au mot de passe maître. On en engendre donc un de 64 octets tirés au
# hasard — assez pour que le deviner soit hors de question, assez peu pour
# tenir sur une clé USB ou dans un coffre-fort de banque.
#
# **LA CONTREPARTIE DOIT ÊTRE DITE, ET ELLE EST SÉVÈRE.** Avec un fichier clé,
# il faut DEUX choses pour ouvrir le coffre — et donc perdre l'une des deux
# suffit à tout perdre. Posé à côté du .kdbx, il double la protection contre
# quelqu'un qui vole le seul fichier, et il ne protège de rien contre celui qui
# copie le dossier. Il n'est vraiment un second facteur que rangé AILLEURS.
OCTETS_CLE = 64


def engendrer_cle(chemin: Path) -> tuple[bool, str]:
    """Écrit un fichier clé de 64 octets aléatoires. **N'écrase jamais.**

    Écraser un fichier clé, c'est rendre illisible tout coffre qui s'en sert —
    y compris ceux dont on ne se souvient pas. On refuse, et l'on dit lequel.
    """
    chemin = Path(chemin)
    if chemin.exists():
        return False, (f"« {chemin.name} » existe déjà — on n'écrase pas un "
                       f"fichier clé : tout coffre qui s'en sert deviendrait "
                       f"illisible")
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(secrets.token_bytes(OCTETS_CLE))
    except Exception as e:                                    # noqa: BLE001
        return False, f"écriture impossible : {type(e).__name__}"
    return True, f"fichier clé créé — « {chemin} »"


# ============================================================================
# LE MAÎTRE SCELLÉ DANS LA SESSION WINDOWS — le mode « session »
# ============================================================================
# Un maître qu'on ne tape qu'une fois par session est un maître qu'on oublie :
# demandé en séance, « ça éviterait à l'utilisateur de garder un master qu'il
# va vite oublier ». On ne le CALCULE pas depuis la session — un maître dérivé
# du nom d'utilisateur ou du SID se recalcule par quiconque connaît la recette,
# et la recette serait dans ce fichier. On le laisse GARDER par Windows : DPAPI
# (`CryptProtectData`) scelle des octets avec le secret d'ouverture de session
# de l'utilisateur, et seul du code qui tourne dans CETTE session, sur CE
# poste, les descelle.
#
# CE QUE ÇA CHANGE À LA RÈGLE DE L'EN-TÊTE : « jamais sur le disque » devient
# « jamais EN CLAIR sur le disque ». Et ce que ça coûte, dit à qui coche :
#   • quiconque exécute du code dans la session Windows ouvre le coffre — un
#     poste partagé, un compte générique, une session laissée ouverte. Là,
#     « demander » reste le bon réglage, et c'est pourquoi il reste le défaut ;
#   • le scellé ne voyage pas : autre poste, réinstallation, mot de passe
#     Windows réinitialisé par un administrateur sans sauvegarde DPAPI, et le
#     coffre ne s'ouvre plus. D'où le maître MONTRÉ une fois à la création,
#     à noter ailleurs — sans quoi « il s'ouvre aussi dans KeePassXC » ne
#     tiendrait plus.
#
# L'ENTROPIE est une constante de l'application, pas un secret — elle est ici.
# C'est une cloison contre l'outil générique qui descellerait tout blob DPAPI
# de la session, pas contre un programme écrit pour ce coffre.
DEMANDER, SESSION = "demander", "session"
OUVERTURES = (DEMANDER, SESSION)
# « coffre.kdbx.session » : il porte le nom du coffre et vit à côté de lui.
SUFFIXE_SCELLE = ".session"
_ENTROPIE = b"IVA-coffre-maitre-scelle-v1"
_UI_INTERDITE = 0x01                      # CRYPTPROTECT_UI_FORBIDDEN
# La longueur d'un maître que PERSONNE ne tape : long, parce que cela ne coûte
# rien à qui ne le saisit jamais — et il ouvre le même coffre dans KeePassXC.
LONGUEUR_MAITRE = 32


def chemin_du_scelle(fichier) -> Path:
    """Le fichier scellé d'un coffre — à côté de lui, sous son nom."""
    return Path(str(fichier) + SUFFIXE_SCELLE)


def scelle_disponible() -> tuple[bool, str]:
    """DPAPI n'existe que sous Windows. Ailleurs on le dit, on ne devine pas."""
    if sys.platform != "win32":
        return False, "le scellé de session n'existe que sous Windows (DPAPI)"
    return True, ""


def _dpapi(donnees: bytes, proteger: bool) -> bytes:
    """`CryptProtectData` / `CryptUnprotectData`, par ctypes — aucune
    dépendance de plus dans le paquet. Lève `OSError` si Windows refuse."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(octets: bytes):
        tampon = ctypes.create_string_buffer(octets, len(octets))
        return (Blob(len(octets),
                     ctypes.cast(tampon, ctypes.POINTER(ctypes.c_char))),
                tampon)                       # le tampon doit survivre à l'appel

    entree, _garde_entree = blob(donnees)
    entropie, _garde_entropie = blob(_ENTROPIE)
    sortie = Blob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if proteger:
        ok = crypt32.CryptProtectData(
            ctypes.byref(entree), "I.V.A. coffre", ctypes.byref(entropie),
            None, None, _UI_INTERDITE, ctypes.byref(sortie))
    else:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(entree), None, ctypes.byref(entropie),
            None, None, _UI_INTERDITE, ctypes.byref(sortie))
    if not ok:
        raise OSError(ctypes.get_last_error(), "DPAPI a refusé")
    try:
        return ctypes.string_at(sortie.pbData, sortie.cbData)
    finally:
        kernel32.LocalFree(sortie.pbData)


def sceller_maitre(maitre: str, fichier) -> tuple[bool, str]:
    """Scelle le maître dans la session Windows, à côté du coffre.

    ÉCRASE un scellé précédent, et c'est voulu : il n'y a qu'un maître par
    coffre, et le nouveau est celui qui vient d'ouvrir. Rend `(ok, dit)` ;
    jamais le maître, ni dans le retour ni au journal.
    """
    ok, motif = scelle_disponible()
    if not ok:
        return False, motif
    if not maitre:
        return False, "rien à sceller"
    chemin = chemin_du_scelle(fichier)
    try:
        scelle = _dpapi(maitre.encode("utf-8"), True)
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(scelle)
    except Exception as e:                                    # noqa: BLE001
        logger.info("🔐 scellé impossible (%s)", type(e).__name__)
        return False, f"scellé impossible : {type(e).__name__}"
    return True, f"maître scellé dans ta session Windows — « {chemin.name} »"


def desceller_maitre(fichier) -> tuple[Optional[str], str]:
    """Le maître scellé, ou `None` et pourquoi.

    **Le motif ne distingue pas « autre session » de « fichier abîmé »**, pour
    la même raison qu'à `Coffre.ouvrir` : le dire apprendrait à qui tient le
    fichier ce qu'il lui manque. Le journal garde le type d'erreur, jamais
    le contenu.
    """
    chemin = chemin_du_scelle(fichier)
    if not chemin.is_file():
        return None, f"aucun scellé de session (« {chemin.name} »)"
    ok, motif = scelle_disponible()
    if not ok:
        return None, motif
    try:
        return _dpapi(chemin.read_bytes(), False).decode("utf-8"), ""
    except Exception as e:                                    # noqa: BLE001
        logger.info("🔐 scellé refusé (%s)", type(e).__name__)
        return None, ("le scellé ne s'ouvre pas dans cette session Windows — "
                      "autre compte, autre poste, mot de passe Windows "
                      "réinitialisé, ou fichier abîmé")


# Le nombre de copies de sûreté gardées à côté du coffre. Trois : assez pour
# revenir en arrière après une écriture malheureuse, assez peu pour ne pas
# semer des coffres entiers dans un dossier qu'on sauvegarde ailleurs.
#
# ELLES NE PROTÈGENT PAS D'UN MAÎTRE OUBLIÉ — elles portent le même. Elles
# protègent d'un fichier abîmé, d'une écriture interrompue, d'une suppression
# de compte qu'on regrette. Ce n'est pas la même peur, et les confondre ferait
# croire à une issue qui n'existe pas.
COPIES = 3


class CoffreIndisponible(Exception):
    """Le coffre ne s'ouvre pas, ou n'existe pas. **Ce n'est pas un refus de
    l'humain** (invariant 9) : l'appelant le traduit en panne."""


class Coffre:
    """Le `.kdbx` ouvert, et le maître gardé en mémoire vive.

    Une seule instance par session : `MCP/poste` la tient. Deux instances
    liraient deux fois le même fichier et l'écriture de l'une écraserait
    l'autre — un coffre n'est pas un cache, c'est un état.
    """

    def __init__(self, fichier: Path, cle: Optional[Path] = None,
                 delai_presse: float = DELAI_PRESSE_S,
                 longueur: int = LONGUEUR_DEFAUT, lettres: bool = True,
                 chiffres: bool = True, symboles: bool = True,
                 journal: Optional[logging.Logger] = None):
        self.fichier = Path(fichier)
        self.cle = Path(cle) if cle else None
        # LA POLITIQUE D'ENGENDREMENT VOYAGE AVEC LE COFFRE, comme la durée du
        # scellé : elle est réglée par l'utilisateur dans la configuration du
        # CORPS, et le mod la lit sur l'objet qu'on lui tend. Il n'a donc aucun
        # moyen d'engendrer selon une politique plus faible que la sienne.
        self.longueur = longueur
        self.avec_lettres = bool(lettres)
        self.avec_chiffres = bool(chiffres)
        self.avec_symboles = bool(symboles)
        # LA DURÉE DU SCELLÉ VOYAGE AVEC LE COFFRE. Elle est réglée par
        # l'utilisateur dans la configuration du CORPS ; le mod la lit sur
        # l'objet qu'on lui tend, plutôt que d'aller la chercher dans ses
        # propres réglages — où elle n'a plus rien à faire depuis que le
        # coffre appartient au corps.
        #
        # BORNÉE DES DEUX CÔTÉS. Zéro effacerait le secret avant qu'on ait pu
        # le coller — le réglage deviendrait un piège ; et un scellé de dix
        # minutes couperait la lecture du presse-papier bien après que le mot
        # de passe a servi, sans que personne fasse le lien.
        try:
            self.delai_presse = max(5.0, min(float(delai_presse), 300.0))
        except (TypeError, ValueError):
            self.delai_presse = DELAI_PRESSE_S
        self.journal = journal or logger
        self._verrou = threading.Lock()
        # LE MAÎTRE EN MÉMOIRE VIVE, ET RIEN D'AUTRE. Pas d'attribut qui
        # porterait un secret déchiffré, pas de cache d'entrées : `pykeepass`
        # garde le coffre ouvert, et l'on ne recopie pas ce qu'il tient déjà.
        self._maitre: Optional[str] = None
        self._kp = None

    # ------------------------------------------------------------------
    @property
    def ouvert(self) -> bool:
        return self._kp is not None

    @property
    def existe(self) -> bool:
        return self.fichier.is_file()

    def oublier(self) -> None:
        """Referme et oublie le maître. **À l'arrêt de session, toujours.**"""
        with self._verrou:
            self._kp = None
            self._maitre = None

    def ouvrir(self, maitre: str) -> tuple[bool, str]:
        """Ouvre le coffre avec ce maître. Rend `(ok, ce qu'on en dit)`.

        **Le motif ne distingue pas « mauvais mot de passe » de « fichier
        illisible », et c'est volontaire** : les distinguer apprendrait à qui
        tient le fichier lequel des deux essayer ensuite. Le journal, lui, en
        garde le type — sans jamais le maître.
        """
        with self._verrou:
            try:
                from pykeepass import PyKeePass
            except Exception as e:                            # noqa: BLE001
                raise CoffreIndisponible(
                    f"pykeepass n'est pas installé : {e}") from None
            if not self.fichier.is_file():
                raise CoffreIndisponible(
                    f"aucun coffre à « {self.fichier} »")
            try:
                self._kp = PyKeePass(
                    str(self.fichier), password=maitre or None,
                    keyfile=str(self.cle) if self.cle else None)
            except Exception as e:                            # noqa: BLE001
                self._kp = self._maitre = None
                self.journal.info("🔐 ouverture refusée (%s)",
                                  type(e).__name__)
                return False, ("le coffre n'a pas voulu s'ouvrir — mot de "
                               "passe maître, fichier clé, ou fichier abîmé")
            self._maitre = maitre
            return True, f"coffre ouvert — {len(self._kp.entries)} compte(s)"

    def creer(self, maitre: str) -> tuple[bool, str]:
        """Crée un coffre VIDE. Refuse d'écraser un fichier existant.

        Écraser serait la perte la plus complète que cette application puisse
        causer : tous les mots de passe d'un coup, sans corbeille et sans
        retour. On refuse, et l'on dit où regarder.
        """
        with self._verrou:
            if self.fichier.exists():
                return False, (f"« {self.fichier} » existe déjà — on n'écrase "
                               f"pas un coffre")
            try:
                from pykeepass import create_database
                self.fichier.parent.mkdir(parents=True, exist_ok=True)
                self._kp = create_database(
                    str(self.fichier), password=maitre or None,
                    keyfile=str(self.cle) if self.cle else None)
                self._kp.save()
            except Exception as e:                            # noqa: BLE001
                self._kp = self._maitre = None
                raise CoffreIndisponible(
                    f"création impossible : {type(e).__name__}") from None
            self._maitre = maitre
            return True, f"coffre créé — « {self.fichier} »"

    # ------------------------------------------------------------------
    def _exige(self):
        if self._kp is None:
            raise CoffreIndisponible("le coffre n'est pas ouvert")
        return self._kp

    def _copier_avant_ecriture(self) -> None:
        """Une copie de sûreté AVANT chaque écriture. Ne lève jamais.

        Une écriture interrompue — la machine s'éteint, le disque se remplit —
        laisse un `.kdbx` tronqué, et un `.kdbx` tronqué ne s'ouvre plus du
        tout : on perd la totalité des comptes pour un octet manquant. La copie
        coûte quelques millisecondes et le prix d'un fichier.

        Elle ne lève pas : un coffre qu'on ne peut pas copier doit quand même
        pouvoir s'écrire. Refuser l'écriture faute de pouvoir la sauvegarder
        transformerait une précaution en panne.
        """
        import shutil
        if not self.fichier.is_file():
            return
        try:
            for n in range(COPIES - 1, 0, -1):
                vieille = self.fichier.with_suffix(f".kdbx.bak{n}")
                if vieille.is_file():
                    shutil.copy2(vieille,
                                 self.fichier.with_suffix(f".kdbx.bak{n + 1}"))
            shutil.copy2(self.fichier, self.fichier.with_suffix(".kdbx.bak1"))
        except Exception as e:                                # noqa: BLE001
            self.journal.info("🔐 copie de sûreté impossible (%s) — on écrit "
                              "quand même", e)

    def comptes(self) -> list[dict]:
        """La LISTE — titre, identifiant, adresse, groupe. **Jamais le mot.**

        C'est tout ce que le modèle obtient du coffre, et c'est assez pour
        qu'il serve : savoir qu'un compte « Intranet » existe au nom de
        quelqu'un lui permet de proposer de le taper. Le reste ne le regarde
        pas.
        """
        with self._verrou:
            kp = self._exige()
            fiches = []
            for e in kp.entries:
                fiches.append({
                    "titre": e.title or "(sans titre)",
                    "identifiant": e.username or "",
                    "adresse": e.url or "",
                    "groupe": (e.group.name if e.group else ""),
                    "description": (e.notes or ""),
                    # LE COMPTE A-T-IL UN MOT DE PASSE ? Oui ou non — jamais
                    # sa longueur. Une longueur est une information sur le
                    # secret, et l'on n'en donne aucune.
                    "a_un_mot_de_passe": bool(e.password),
                })
            return fiches

    def _entree(self, titre: str, identifiant: str = ""):
        kp = self._exige()
        titre = (titre or "").strip()
        identifiant = (identifiant or "").strip()
        candidats = [e for e in kp.entries
                     if (e.title or "").strip().lower() == titre.lower()]
        if identifiant:
            candidats = [e for e in candidats
                         if (e.username or "").strip().lower()
                         == identifiant.lower()]
        return candidats

    def secret(self, titre: str, identifiant: str = "") -> tuple[str, str]:
        """Le mot de passe, **pour le POSTE seulement**. Rend `(mot, motif)`.

        Elle est privée au sens de l'usage, pas du langage : `MCP/poste`
        l'appelle pour TAPER ou pour COPIER, et ce qu'elle rend ne remonte
        jamais dans un `Resultat`. Un appelant qui le mettrait dans un compte
        rendu enverrait le secret au modèle, et il n'y a pas de garde
        technique contre cela — il y a cette phrase, et le banc qui la vérifie.

        **L'ambiguïté est une ERREUR, pas un choix par défaut.** Deux comptes
        du même titre et l'on refuse : taper le mauvais mot de passe trois fois
        verrouille le compte, et personne ne saurait pourquoi.
        """
        with self._verrou:
            trouves = self._entree(titre, identifiant)
            if not trouves:
                return "", (f"aucun compte « {titre} »"
                            + (f" pour « {identifiant} »" if identifiant
                               else "")
                            + " — demande la liste des comptes")
            if len(trouves) > 1:
                noms = ", ".join(f"« {e.username or '?'} »" for e in trouves)
                return "", (f"{len(trouves)} comptes portent le titre "
                            f"« {titre} » ({noms}) — précise l'identifiant")
            mot = trouves[0].password or ""
            if not mot:
                return "", f"le compte « {titre} » ne porte aucun mot de passe"
            return mot, ""

    def engendrer(self) -> str:
        """Un mot de passe selon LA POLITIQUE DE L'UTILISATEUR.

        Elle est portée par le coffre — donc réglée dans le corps —, et non
        passée en argument par l'appelant : un mod qui choisirait la longueur
        pourrait engendrer un mot de passe de quatre signes, et rien à l'écran
        ne le dirait avant qu'il soit trop tard.
        """
        return engendrer(self.longueur, lettres=self.avec_lettres,
                         chiffres=self.avec_chiffres,
                         symboles=self.avec_symboles)

    def forme(self) -> str:
        """La description de ce que `engendrer()` produirait. Jamais la valeur."""
        return decrire(self.longueur, self.avec_lettres, self.avec_chiffres,
                       self.avec_symboles)

    def identifiant(self, titre: str, identifiant: str = "") -> str:
        """L'identifiant du compte — celui-là n'est PAS un secret."""
        with self._verrou:
            trouves = self._entree(titre, identifiant)
            return (trouves[0].username or "") if len(trouves) == 1 else ""

    def ajouter(self, titre: str, identifiant: str, mot: str,
                adresse: str = "", description: str = "",
                origine: str = "", remplacer: bool = False) -> tuple[bool, str]:
        """Range un compte de plus. **Écraser demande de le dire.**

        Un titre déjà pris avec le même identifiant n'est pas un doublon
        anodin : c'est probablement le même compte dont le mot de passe a
        changé. On refuse quand même, et l'on nomme ce qui existe — remplacer
        en silence perdrait l'ancien sans qu'on puisse y revenir.

        `remplacer=True` est ce « dire » : le mot de passe de l'entrée existante
        est mis à jour — c'est le cas d'une entrée que la page de connexion
        vient de REFUSER et d'une saisie qu'elle vient d'ACCEPTER. KeePass
        garde l'ancien dans l'historique de l'entrée, et la copie de sûreté
        est faite avant.
        """
        with self._verrou:
            kp = self._exige()
            titre = (titre or "").strip()
            if not titre:
                return False, "un compte sans titre ne se retrouve pas"
            if not mot:
                return False, "aucun mot de passe à ranger"
            existantes = self._entree(titre, identifiant)
            if existantes and remplacer:
                if len(existantes) > 1:
                    # L'AMBIGUÏTÉ EST UNE ERREUR, comme à `secret` : mettre à
                    # jour « l'une des deux » périmerait peut-être la bonne.
                    return False, (f"{len(existantes)} comptes « {titre} » — "
                                   f"lequel ? tranche dans KeePassXC")
                existante = existantes[0]
                self._copier_avant_ecriture()
                try:
                    # L'historique de l'entrée, quand cette version de
                    # pykeepass sait le tenir ; sinon la copie de sûreté du
                    # fichier tient lieu de retour en arrière.
                    garder = getattr(existante, "save_history", None)
                    if callable(garder):
                        try:
                            garder()
                        except Exception:                     # noqa: BLE001
                            pass
                    existante.password = mot
                    kp.save()
                except Exception as e:                        # noqa: BLE001
                    raise CoffreIndisponible(
                        f"mise à jour impossible : {type(e).__name__}") from None
                self.journal.info("🔐 compte « %s » mis à jour au coffre",
                                  titre)
                return True, f"« {titre} » mis à jour au coffre"
            if existantes:
                return False, (f"« {titre} » existe déjà pour "
                               f"« {identifiant or '(sans identifiant)'} » — "
                               f"change le titre, ou modifie-le dans KeePassXC")
            # L'ORIGINE DU MOT DE PASSE S'ÉCRIT DANS LA FICHE, et elle y reste.
            #
            # « engendré par l'application » ou « IMPOSÉ PAR LE MODÈLE » : la
            # différence décide si un tiers a connu ce secret. Elle est vraie
            # au moment du rangement et le reste ensuite ; l'aperçu, lui, passe
            # et s'oublie. Six mois plus tard, devant KeePassXC, c'est cette
            # ligne qui répond à « celui-là, le modèle l'a-t-il vu ? ».
            notes = (description or "").strip()
            if origine:
                notes = (notes + "\n\n" if notes else "") + f"[{origine}]"
            self._copier_avant_ecriture()
            try:
                kp.add_entry(kp.root_group, titre, identifiant or "", mot,
                             url=adresse or "", notes=notes)
                kp.save()
            except Exception as e:                            # noqa: BLE001
                raise CoffreIndisponible(
                    f"écriture impossible : {type(e).__name__}") from None
            # LE JOURNAL DIT LE TITRE, JAMAIS LE MOT. Une trace de journal
            # finit dans un fichier, une capture d'écran, un ticket.
            self.journal.info("🔐 compte « %s » rangé au coffre", titre)
            return True, f"« {titre} » rangé au coffre"


__all__ = ["Coffre", "CoffreIndisponible", "DELAI_PRESSE_S",
           "DEMANDER", "SESSION", "OUVERTURES", "LONGUEUR_MAITRE",
           "chemin_du_scelle", "scelle_disponible", "sceller_maitre",
           "desceller_maitre"]
