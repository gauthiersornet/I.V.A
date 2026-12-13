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
"""MCP/fichiers — retrouver un fichier du poste, le JOINDRE à la conversation,
et lancer une commande PowerShell.

Demandé en séance : « il faut que le MCP permette à Copilot de remonter des
fichiers ; si un PowerShell permet de localiser des fichiers, il faut que
Copilot puisse demander à l'orchestrateur de remonter des fichiers qui vont
être passés dans le chat » — puis : « il faut que Copilot puisse, comme
Claude, lancer des commandes », « et Copilot doit pouvoir uploader des
fichiers ».

Trois outils, et une seule idée : **le modèle désigne, le corps substitue.**
Il demande « rapport*.docx », le poste cherche ; il désigne un chemin, le poste
le joint — après le sas, après la question, jamais avant. Le modèle ne lit
jamais le disque lui-même : il obtient une liste, puis une pièce.

Ce qui le distingue des outils `Bash` du connecteur Claude : ceux-là sont
INTERNES au SDK et hors sas — Copilot ne les voit pas. Ici, tout passe par le
corps, exactement comme pour Claude : la commande est MONTRÉE et DEMANDÉE à
chaque fois (classe « exécution », aucun « Toujours »), une commande
destructrice est marquée comme telle et relève sa classe, et la sortie
traverse le filtre de confidentialité avant de partir. La seule chose refusée
d'office est ce qu'on ne peut pas LIRE avant de l'approuver — une commande
encodée, un bloc base64 : on n'approuve pas ce qu'on ne voit pas.
"""

from __future__ import annotations

import fnmatch
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from core import contrats as ct

logger = logging.getLogger("mod.mcp.fichiers")

# Ce qu'une recherche parcourt au plus, en secondes. Un profil entier se
# parcourt en quelques secondes ; au-delà, on rend ce qu'on a, et on le dit.
DUREE_RECHERCHE_S = 10.0
# Une commande PowerShell plus longue que cela n'est plus une commande qu'on
# lit avant de l'approuver.
BORNE_COMMANDE = 2000
# Ce qu'on montre d'un chemin ou d'une commande dans un aperçu.
BORNE_APERCU = 400

# CE QU'ON NE LISTE NI NE JOINT JAMAIS, quelle que soit la racine réglée : le
# coffre et ses clés, les clés privées, les profils de navigateur (cookies,
# jetons de session), les fichiers d'environnement. Élargir les dossiers
# autorisés ne rouvre pas cette liste — elle protège de ce qu'on ne pense pas
# à exclure le jour où l'on ajoute « ~ ».
EXCLUS_NOMS = ("*.kdbx", "*.kdbx.*", "*.clé", "*.cle", "coffre.*", "id_rsa*",
               "id_ed25519*", "id_ecdsa*", "*.pem", "*.key", "*.pfx", "*.p12",
               "*.ppk", ".env", "*.env", ".netrc", "*.token", "*.secret")
EXCLUS_DOSSIERS = ("AppData", "Application Data", ".ssh", ".gnupg", ".aws",
                   ".azure", ".config", "profils_navigateur", "node_modules",
                   ".git", "__pycache__", "venv", ".venv", "$Recycle.Bin",
                   "System Volume Information")

# CE QU'ON NE LANCE PAS PARCE QU'ON NE PEUT PAS LE LIRE. Une commande encodée
# ou un bloc base64 se lance sans qu'on sache ce qu'il fait : l'aperçu ne
# dirait rien, et approuver ce qu'on n'a pas lu n'est pas approuver (§ 2.3).
# C'est la SEULE cause de refus d'office — tout le reste est montré, demandé.
_ILLISIBLE = re.compile(
    r"-e(c|nc|ncodedcommand)?\s+[A-Za-z0-9+/=]{16,}|FromBase64String|"
    r"[A-Za-z0-9+/]{120,}={0,2}",
    re.IGNORECASE)

# CE QUI RELÈVE LE RISQUE — la même idée que chez le connecteur Claude
# (`_DESTRUCTEUR`) : la liste n'est pas une sécurité, elle ne le serait pas ;
# elle fait passer l'appel en classe « destruction », marque l'aperçu d'un
# ⚠ que l'utilisateur lit avant de répondre, et retire tout blanc-seing. Ce
# qui supprime, formate, éteint, touche au registre, aux services, aux
# tâches, aux comptes, à l'antivirus ; ce qui télécharge et exécute.
_DESTRUCTEUR = re.compile(
    r"Remove-Item|Clear-Content|Clear-RecycleBin|"
    r"(?<![\w-])(rm|del|erase|rmdir|rd)\s|"
    r"Format-Volume|Clear-Disk|Remove-Partition|Initialize-Disk|"
    r"(?<![\w-])diskpart\b|"
    r"Stop-Computer|Restart-Computer|(?<![\w-])(shutdown|logoff)\b|"
    r"Stop-Process|Stop-Service|Set-Service|Remove-Service|"
    r"Invoke-Expression|(?<![\w-])iex\b|Add-Type\b|\[System\.Reflection|"
    r"Invoke-WebRequest[^|]*\|\s*(iex|Invoke-Expression)|"
    r"(?<![\w-])(curl|wget|iwr|irm)\b[^|]*\|\s*(iex|Invoke-Expression|(ba)?sh)|"
    r"Set-ExecutionPolicy|Set-ItemProperty[^|]*HK|New-ItemProperty[^|]*HK|"
    r"Remove-ItemProperty|(?<![\w-])reg\s+(add|delete|import)\b|"
    r"(?<![\w-])schtasks\b|Register-ScheduledTask|New-Service|"
    r"(?<![\w-])sc\s+(create|delete|config)\b|"
    r"(?<![\w-])net\s+(user|localgroup|share)\b|"
    r"Add-MpPreference|Set-MpPreference|\bgit\s+push\b[^|]*--force|"
    r"\bDROP\s+(TABLE|DATABASE)\b",
    re.IGNORECASE)


def _texte(arguments: dict, cle: str) -> str:
    v = arguments.get(cle, "")
    return v if isinstance(v, str) else str(v or "")


def _apercu(valeur: str) -> str:
    v = str(valeur)
    return v if len(v) <= BORNE_APERCU else v[:BORNE_APERCU] + " […]"


def _taille(octets: int) -> str:
    for unite in ("o", "Ko", "Mo", "Go"):
        if octets < 1024 or unite == "Go":
            return f"{octets:.0f} {unite}" if unite == "o" else f"{octets:.1f} {unite}"
        octets /= 1024.0
    return f"{octets:.1f} Go"


def _date(horodatage: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(horodatage))


def exclu(chemin: Path, racine: Optional[Path] = None) -> bool:
    """Ce fichier — ou l'un de ses dossiers — est-il de ceux qu'on ne montre
    jamais ? Se juge sur le NOM, pas sur le contenu : c'est ce qu'on a avant
    d'ouvrir.

    LES DOSSIERS EXCLUS SE JUGENT SOUS LA RACINE, pas au-dessus. Un dossier
    que l'utilisateur a autorisé est autorisé, même s'il vit sous `AppData`
    ou `.config` : c'est ce qu'il a dit. Ce qu'on refuse, c'est de DESCENDRE
    dans un `AppData` ou un `.ssh` rencontré en chemin depuis une racine qui
    ne le nommait pas. Sans racine connue, tout le chemin est jugé.
    """
    nom = chemin.name
    if any(fnmatch.fnmatch(nom, m) for m in EXCLUS_NOMS):
        return True
    parts = chemin.parts[:-1]
    if racine is not None:
        try:
            parts = chemin.relative_to(racine).parts[:-1]
        except ValueError:
            pass
    return any(p in EXCLUS_DOSSIERS for p in parts)


def commande_illisible(commande: str) -> str:
    """Le fragment qu'on ne peut pas lire, ou "". Le motif NOMME ce qui a été
    vu : refuser sans dire quoi apprendrait au modèle à contourner."""
    m = _ILLISIBLE.search(commande or "")
    return (m.group(0)[:40] + "…" if len(m.group(0)) > 40
            else m.group(0)).strip() if m else ""


def commande_destructrice(commande: str) -> str:
    """Le fragment qui relève le risque, ou "". Pas un refus : un ⚠."""
    m = _DESTRUCTEUR.search(commande or "")
    return m.group(0).strip() if m else ""


class Fichiers(ct.ServiceMCP):
    """Trois outils : chercher, joindre, PowerShell."""

    ID = "fichiers"

    # =====================================================================
    # Le catalogue — § 3.3
    # =====================================================================
    def outils(self) -> list[dict]:
        return [
            {
                "nom": "fichiers_chercher",
                "description":
                    "Cherche des fichiers du poste par leur nom, dans les "
                    "dossiers que l'utilisateur a autorisés. Rend chemin, "
                    "taille et date — jamais le contenu. Sers-t'en AVANT "
                    "« fichier_remonter » : c'est le chemin rendu ici que tu "
                    "lui donnes. Motif à la façon du shell : « rapport*.docx », "
                    "« *.pdf », « budget 2026* ».",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["chercher_fichiers"],
                "genre_retour": ct.TEXTE, "origine": "fichiers",
                "schema": {
                    "motif": {"type": "chaine",
                              "description": "un nom ou un motif, par exemple "
                                             "« rapport*.docx » ou « *.pdf »"},
                    "dossier": {"type": "chaine",
                                "description": "où chercher — vide = tous les "
                                               "dossiers autorisés"},
                    "recents": {"type": "chaine",
                                "description": "« oui » pour trier du plus "
                                               "récent au plus ancien"}},
            },
            {
                "nom": "fichier_remonter",
                "description":
                    "Joint un fichier du poste à notre conversation, pour que "
                    "tu puisses le lire. Donne le chemin COMPLET, tel que "
                    "« fichiers_chercher » l'a rendu. L'utilisateur voit le "
                    "fichier avant qu'il parte et peut le retenir ou le "
                    "caviarder ; s'il est retenu, tu en es informé. Un "
                    "fichier hors des dossiers autorisés, ou trop gros, est "
                    "refusé.",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["remonter_fichier"],
                "genre_retour": ct.FICHIER, "origine": "fichiers",
                "exige_apercu": True,
                "schema": {"chemin": {
                    "type": "chaine",
                    "description": "le chemin complet du fichier"}},
            },
            {
                "nom": "powershell",
                "description":
                    "Lance UNE commande PowerShell sur le poste et te rend sa "
                    "sortie — lister, chercher, lire, mais aussi copier, "
                    "convertir, écrire dans l'espace de travail. La commande "
                    "est montrée à l'utilisateur et demandée à CHAQUE fois ; "
                    "ce qui supprime ou touche au système lui est signalé "
                    "comme destructeur. Une commande encodée est refusée : "
                    "on n'approuve pas ce qu'on ne peut pas lire. Préfère "
                    "« fichiers_chercher » quand un nom suffit, et "
                    "« fichier_remonter » pour me donner un fichier.",
                "risque": ct.EXECUTION, "portee": ct.LOCALE,
                "droits": ["executer_powershell"],
                "genre_retour": ct.TEXTE, "origine": "commande",
                "exige_apercu": True,
                # JAMAIS DE BLANC-SEING sur ce qui exécute : la classe le
                # garantit déjà (§ `SANS_BLANC_SEING`), on le redit ici pour
                # qu'un lecteur du catalogue le voie sans ouvrir le corps.
                "memorisable": False, "accord_humain": True,
                "schema": {"commande": {
                    "type": "chaine",
                    "description": "la ligne PowerShell, une seule"}},
            },
        ]

    # =====================================================================
    # Les dossiers autorisés
    # =====================================================================
    def _racines(self) -> list[Path]:
        """L'espace de travail, TOUJOURS, plus ce que l'utilisateur a réglé.
        Un dossier réglé qui n'existe pas est ignoré — pas une panne."""
        racines: list[Path] = []
        try:
            racines.append(Path(self.hote.workspace()).resolve())
        except Exception as e:                                # noqa: BLE001
            self.hote.journal.debug("📁 espace de travail illisible : %s", e)
        brut = str(self.hote.reglage("dossiers", "") or "")
        for morceau in brut.replace("\n", ";").split(";"):
            morceau = morceau.strip().strip('"')
            if not morceau:
                continue
            try:
                p = Path(os.path.expandvars(morceau)).expanduser().resolve()
            except (OSError, ValueError, RuntimeError):
                continue
            if p.is_dir() and p not in racines:
                racines.append(p)
        return racines

    def _racine_de(self, chemin: Path, racines: Optional[list[Path]] = None
                   ) -> Optional[Path]:
        """La racine autorisée qui contient ce chemin, ou `None`."""
        racines = self._racines() if racines is None else racines
        try:
            p = chemin.resolve()
        except (OSError, ValueError, RuntimeError):
            return None
        for r in racines:
            if p == r or r in p.parents:
                return r
        return None

    def _dedans(self, chemin: Path, racines: Optional[list[Path]] = None
                ) -> bool:
        return self._racine_de(chemin, racines) is not None

    def _exclu(self, chemin: Path, racines: Optional[list[Path]] = None
               ) -> bool:
        """Exclu SOUS sa racine autorisée ; hors de toute racine, exclu."""
        r = self._racine_de(chemin, racines)
        return True if r is None else exclu(chemin, r)

    def _resoudre(self, brut: str) -> Optional[Path]:
        brut = (brut or "").strip().strip('"').strip("'")
        if not brut:
            return None
        try:
            return Path(os.path.expandvars(brut)).expanduser().resolve()
        except (OSError, ValueError, RuntimeError):
            return None

    def _taille_max(self) -> int:
        try:
            mo = int(self.hote.reglage("taille_max_mo", 20) or 20)
        except (TypeError, ValueError):
            mo = 20
        return max(1, mo) * 1024 * 1024

    # =====================================================================
    # Ce que le mod dit de CET appel-ci — § 3.4
    # =====================================================================
    def evaluer(self, nom: str, arguments: dict) -> Optional[ct.Exigence]:
        """Refuser ICI ce qui échouera de toute façon, pour ne pas poser une
        question dont la réponse ne changerait rien (§ 3.4)."""
        arguments = arguments or {}

        if nom == "fichiers_chercher":
            motif = _texte(arguments, "motif").strip()
            if not motif:
                return ct.Exigence(refus="quel nom ? donne un motif — "
                                         "« rapport*.docx », « *.pdf »")
            dossier = _texte(arguments, "dossier").strip()
            if dossier:
                p = self._resoudre(dossier)
                racines = self._racines()
                if p is None or not p.is_dir():
                    return ct.Exigence(refus=f"« {_apercu(dossier)} » n'est "
                                             f"pas un dossier du poste")
                if not self._dedans(p, racines):
                    return ct.Exigence(refus=self._hors_racines(p, racines))
                ou = str(p)
            else:
                ou = "les dossiers autorisés"
            return ct.Exigence(apercu=f"Chercher « {_apercu(motif)} » dans "
                                      f"{_apercu(ou)}")

        if nom == "fichier_remonter":
            brut = _texte(arguments, "chemin")
            p = self._resoudre(brut)
            if p is None:
                return ct.Exigence(refus="quel fichier ? donne son chemin "
                                         "complet — « fichiers_chercher » "
                                         "le rend")
            racines = self._racines()
            if not self._dedans(p, racines):
                return ct.Exigence(refus=self._hors_racines(p, racines))
            if self._exclu(p, racines):
                return ct.Exigence(refus=f"« {p.name} » ne se joint jamais : "
                                         f"coffre, clés, profils et secrets "
                                         f"restent sur le poste")
            if not p.is_file():
                return ct.Exigence(refus=f"« {_apercu(str(p))} » n'existe pas, "
                                         f"ou n'est pas un fichier")
            try:
                octets = p.stat().st_size
            except OSError as e:
                return ct.Exigence(refus=f"« {p.name} » illisible : "
                                         f"{type(e).__name__}")
            if octets > self._taille_max():
                return ct.Exigence(refus=(
                    f"« {p.name} » fait {_taille(octets)}, la borne est à "
                    f"{_taille(self._taille_max())} — demande un extrait, ou "
                    f"un autre fichier"))
            return ct.Exigence(apercu=(
                f"Joindre « {p.name} » ({_taille(octets)}) à la conversation\n"
                f"   {_apercu(str(p))}\n"
                f"→ il partira vers le modèle, c'est-à-dire vers une "
                f"conversation hébergée"))

        if nom == "powershell":
            commande = _texte(arguments, "commande").strip()
            if not commande:
                return ct.Exigence(refus="aucune commande")
            if len(commande) > BORNE_COMMANDE:
                return ct.Exigence(refus=(
                    f"{len(commande)} caractères : une commande qu'on ne peut "
                    f"pas lire avant de l'approuver ne se lance pas — la borne "
                    f"est à {BORNE_COMMANDE}"))
            vu = commande_illisible(commande)
            if vu:
                return ct.Exigence(refus=(
                    f"refusé : « {vu} » — une commande encodée ne se lit pas "
                    f"avant d'être approuvée, donc ne se lance pas. Écris-la "
                    f"en clair."))
            if shutil.which("powershell") is None and shutil.which("pwsh") is None:
                return ct.Exigence(refus="aucun PowerShell sur ce poste")
            try:
                delai = float(self.hote.reglage("delai_s", 60.0) or 60.0)
            except (TypeError, ValueError):
                delai = 60.0
            try:
                ou = str(Path(self.hote.workspace()))
            except Exception:                                 # noqa: BLE001
                ou = "l'espace de travail"
            apercu = (f"PowerShell, {delai:.0f} s au plus, dans « {ou} » :\n"
                      f"{_apercu(commande)}")
            danger = commande_destructrice(commande)
            if danger:
                # LA CLASSE MONTE, L'APERÇU LE DIT. La porte ne peut que
                # relever ce qu'un module déclare (§ 3.4) — c'est exactement
                # ce qu'on veut : la question se pose, sans « Toujours », et
                # celui qui répond lit d'abord le ⚠.
                return ct.Exigence(
                    risque=ct.DESTRUCTION, memorisable=False,
                    apercu=(f"⚠ DESTRUCTEUR — « {danger} » : supprime, "
                            f"éteint, ou touche au système. Lis deux fois.\n"
                            + apercu))
            return ct.Exigence(apercu=apercu)
        return None

    def _hors_racines(self, p: Path, racines: list[Path]) -> str:
        return (f"« {_apercu(str(p))} » est hors des dossiers autorisés — "
                + (", ".join(str(r) for r in racines) if racines
                   else "aucun n'est réglé")
                + ". L'utilisateur peut en ajouter dans les réglages du mod "
                  "« Fichiers du poste ».")

    # =====================================================================
    # Agir
    # =====================================================================
    def appeler(self, nom: str, arguments: dict) -> ct.Resultat:
        arguments = arguments or {}
        if nom == "fichiers_chercher":
            return self._chercher(_texte(arguments, "motif"),
                                  _texte(arguments, "dossier"),
                                  _texte(arguments, "recents"))
        if nom == "fichier_remonter":
            return self._remonter(_texte(arguments, "chemin"))
        if nom == "powershell":
            return self._powershell(_texte(arguments, "commande"))
        return ct.Resultat.refus(f"outil inconnu : {nom}")

    # -- chercher -----------------------------------------------------------
    def _chercher(self, motif: str, dossier: str, recents: str) -> ct.Resultat:
        motif = (motif or "").strip()
        if not motif:
            return ct.Resultat.refus("aucun motif")
        # Un nom sans joker se cherche « contenant » : « budget » trouve
        # « budget 2026.xlsx ». C'est ce qu'on veut dire quand on dit un nom.
        if not any(c in motif for c in "*?["):
            motif = f"*{motif}*"
        racines = self._racines()
        if dossier.strip():
            p = self._resoudre(dossier)
            if p is None or not p.is_dir() or not self._dedans(p, racines):
                return ct.Resultat.refus("dossier hors des dossiers autorisés")
            racines = [p]
        if not racines:
            return ct.Resultat.refus("aucun dossier autorisé n'existe sur ce "
                                     "poste")
        try:
            borne = max(1, int(self.hote.reglage("borne_liste", 200) or 200))
        except (TypeError, ValueError):
            borne = 200
        trouves: list[tuple[Path, int, float]] = []
        depart = time.monotonic()
        tronque = False
        motif_bas = motif.lower()
        for racine in racines:
            for dossier_courant, sous_dossiers, fichiers in os.walk(racine):
                # ON ÉLAGUE EN MARCHANT : les dossiers exclus ne sont ni
                # descendus ni listés, et c'est ce qui rend « ~ » possible.
                sous_dossiers[:] = [d for d in sous_dossiers
                                    if d not in EXCLUS_DOSSIERS
                                    and not d.startswith("$")]
                for f in fichiers:
                    if not fnmatch.fnmatch(f.lower(), motif_bas):
                        continue
                    chemin = Path(dossier_courant) / f
                    if exclu(chemin, racine):
                        continue
                    try:
                        st = chemin.stat()
                    except OSError:
                        continue
                    trouves.append((chemin, st.st_size, st.st_mtime))
                    if len(trouves) >= borne:
                        tronque = True
                        break
                if tronque or time.monotonic() - depart > DUREE_RECHERCHE_S:
                    tronque = True
                    break
                if self.hote.interrompu():
                    return ct.Resultat.refus("interrompu")
            if tronque:
                break
        if (recents or "").strip().lower() in ("oui", "true", "1", "vrai"):
            trouves.sort(key=lambda t: -t[2])
        else:
            trouves.sort(key=lambda t: str(t[0]).lower())
        if not trouves:
            return ct.Resultat(ok=True, texte=(
                f"aucun fichier ne correspond à « {motif} » dans "
                f"{len(racines)} dossier(s) autorisé(s)"))
        lignes = [f"{c} — {_taille(t)} — {_date(m)}" for c, t, m in trouves]
        piece = ct.Piece(genre=ct.TEXTE, nom="fichiers trouvés",
                         texte="\n".join(lignes), origine="fichiers",
                         preambule="[fichiers trouvés]")
        return ct.Resultat(
            ok=True,
            texte=(f"{len(trouves)} fichier(s) trouvé(s)"
                   + (" — liste TRONQUÉE, précise le motif ou le dossier"
                      if tronque else "")),
            pieces=[piece])

    # -- joindre ------------------------------------------------------------
    def _remonter(self, brut: str) -> ct.Resultat:
        p = self._resoudre(brut)
        if p is None or not p.is_file():
            return ct.Resultat.refus("fichier introuvable")
        if self._exclu(p):
            # `evaluer` l'a déjà dit ; ici c'est la GARDE, pour l'appelant qui
            # n'aurait pas évalué. Hors racine OU exclu : le même refus.
            return ct.Resultat.refus("fichier hors des dossiers autorisés, "
                                     "ou jamais joint")
        try:
            octets = p.stat().st_size
        except OSError as e:
            return ct.Resultat.refus(f"illisible : {type(e).__name__}")
        if octets > self._taille_max():
            return ct.Resultat.refus("fichier trop gros")
        # LE CHEMIN, PAS LES OCTETS : c'est le repli prévu par `Piece` pour ce
        # qui ne tient pas en mémoire, et le fichier est déjà sur le disque —
        # le recopier n'apporterait rien. Le connecteur sait joindre un chemin.
        piece = ct.Piece(genre=ct.FICHIER, nom=p.name, chemin=str(p),
                         origine="fichiers", preambule=f"[fichier] {p.name}")
        return ct.Resultat(ok=True,
                           texte=f"« {p.name} » ({_taille(octets)}) joint",
                           pieces=[piece])

    # -- PowerShell ---------------------------------------------------------
    def _powershell(self, commande: str) -> ct.Resultat:
        commande = (commande or "").strip()
        if not commande:
            return ct.Resultat.refus("aucune commande")
        vu = commande_illisible(commande)
        if vu:
            # LA GARDE, même si `evaluer` a déjà refusé : entre les deux, rien
            # n'a changé, mais l'appelant qui n'évalue pas ne doit pas passer.
            return ct.Resultat.refus(f"refusé : « {vu} » — commande illisible")
        exe = shutil.which("pwsh") or shutil.which("powershell")
        if exe is None:
            return ct.Resultat.refus("aucun PowerShell sur ce poste")
        try:
            delai = float(self.hote.reglage("delai_s", 60.0) or 60.0)
        except (TypeError, ValueError):
            delai = 60.0
        delai = max(1.0, min(delai, 600.0))
        try:
            borne = max(200, int(self.hote.reglage("borne_sortie", 20000)
                                 or 20000))
        except (TypeError, ValueError):
            borne = 20000
        try:
            cwd = str(Path(self.hote.workspace()))
        except Exception:                                     # noqa: BLE001
            cwd = None
        # UTF-8 IMPOSÉ, sans quoi Windows PowerShell 5.1 rend la page de code
        # de la console et les accents des noms de fichiers arrivent cassés
        # — c'est-à-dire des chemins que le modèle ne peut plus redonner.
        prologue = ("$ProgressPreference='SilentlyContinue'; "
                    "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
                    "$OutputEncoding=[System.Text.Encoding]::UTF8; ")
        args = [exe, "-NoProfile", "-NonInteractive", "-NoLogo",
                "-ExecutionPolicy", "Bypass", "-Command",
                prologue + commande]
        drapeaux = getattr(subprocess, "CREATE_NO_WINDOW", 0) \
            if sys.platform == "win32" else 0
        depart = time.monotonic()
        try:
            fini = subprocess.run(args, cwd=cwd, capture_output=True,
                                  timeout=delai, stdin=subprocess.DEVNULL,
                                  creationflags=drapeaux)
        except subprocess.TimeoutExpired:
            return ct.Resultat.refus(
                f"délai de {delai:.0f} s dépassé — la commande a été "
                f"arrêtée ; réduis ce qu'elle parcourt")
        except OSError as e:
            return ct.Resultat.refus(f"PowerShell n'a pas démarré : "
                                     f"{type(e).__name__}")
        duree = time.monotonic() - depart
        sortie = (fini.stdout or b"").decode("utf-8", errors="replace")
        erreurs = (fini.stderr or b"").decode("utf-8", errors="replace")
        texte = sortie.strip()
        if erreurs.strip():
            texte = (texte + "\n" if texte else "") + "[erreurs]\n" \
                + erreurs.strip()
        tronque = len(texte) > borne
        if tronque:
            texte = texte[:borne] + "\n[… sortie tronquée]"
        compte = (f"code {fini.returncode}, {duree:.1f} s, "
                  f"{len(texte)} caractères"
                  + (" — sortie TRONQUÉE" if tronque else ""))
        if not texte:
            return ct.Resultat(ok=fini.returncode == 0,
                               texte=compte + " — aucune sortie",
                               motif="" if fini.returncode == 0
                               else f"code de retour {fini.returncode}")
        piece = ct.Piece(genre=ct.TEXTE, nom="sortie PowerShell", texte=texte,
                         origine="commande", preambule="[sortie PowerShell]")
        return ct.Resultat(ok=True, texte=compte, pieces=[piece])


__all__ = ["Fichiers", "commande_illisible", "commande_destructrice", "exclu",
           "EXCLUS_NOMS", "EXCLUS_DOSSIERS"]
