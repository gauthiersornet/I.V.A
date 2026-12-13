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
"""L'arbitrage À LA VOIX — § 9.4, la moitié qui manquait.

La grille du § 9 savait choisir le canal « vocal » depuis le début : trois
conditions — une autorité désignée, une synthèse qui parle, un micro qui
écoute —, toutes vérifiées, et la question partait… à l'écran quand même. La
pompe acceptait un présentateur vocal, la fenêtre n'en donnait aucun, et elle
rendait les trois conditions fausses EN DUR. Un réglage qu'on tourne et que
rien ne lit : l'invariant 7 pris à l'envers, une fois de plus.

Ce module est ce présentateur. Deux moitiés, sans Tk ni audio, pour qu'un banc
les éprouve toutes les deux :

  • **la question, très courte.** « Demande de capture d'écran : oui,
    confidentialiser ou non ? » Rien de plus : l'aperçu, le motif et le rappel
    du « Toujours » restent À L'ÉCRAN, où la bulle s'affiche AUSSI. La voix ne
    remplace pas les yeux ; elle évite d'avoir à lâcher ce qu'on fait pour
    aller cliquer.

  • **la réponse, entendue avec tolérance.** Whisper rend « Non. », « N O N »,
    « Nooon », « ouais », « confidentialise » — et l'on ne demande à personne
    de prononcer le libellé d'un bouton. On cherche des CLASSES de réponse
    (oui, non, masqué, toujours) dans une forme normalisée du texte, puis on
    les traduit dans les options que la question offre VRAIMENT.

Ce que la voix N'obtient PAS : une option qui n'était pas offerte. « Toujours »
dit à une porte qui ne le propose pas vaut un « oui » — c'est le sens du mot,
sans le blanc-seing. « Masqué » dit à une question sans feutre ne vaut rien :
on redemande une fois, puis l'écran reste seul à attendre.

**Qui répond compte autant que ce qui est répondu.** Seule la voix désignée
autorité (`core/voix/roles.py`) accorde ; une autre voix qui dit « oui » est
entendue, ignorée, et la question reste posée — c'est le contrat écrit dans
l'onglet Vocal (`core/ui/voix.py`, `CONSENTEMENT`).
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from core.porte.questions import AUTORISATION, EMBARQUEMENT, Question

logger = logging.getLogger("core.voix.arbitrage")

# Les CLASSES de réponse. Une question n'en offre jamais que quelques-unes, et
# c'est par elles qu'une parole se traduit en option.
OUI, NON, MASQUE, TOUJOURS, TOUJOURS_MASQUE = (
    "oui", "non", "masque", "toujours", "toujours_masque")
# Ce qui se dit et ne veut RIEN dire — une négation d'une autre classe. « oui
# mais pas masqué » n'est pas un « masqué » ; « non, pas toujours » n'est pas
# un « toujours ». Ces tournures se retirent du texte avant qu'on y cherche.
NEUTRE = "neutre"

# CE QUE CHAQUE LIBELLÉ OFFERT VEUT DIRE. Les libellés viennent de la porte
# (`core/porte/porte.py`), du sas (`core/sas`), de la fenêtre. Ils sont
# recopiés ici PLUTÔT QU'IMPORTÉS : ce module n'a pas à connaître la porte, et
# le banc vérifie que les deux vocabulaires ne divergent pas.
CLASSE_DU_LIBELLE: dict[str, str] = {
    "Oui": OUI, "Non": NON, "Oui, masqué": MASQUE,
    "Toujours": TOUJOURS, "Toujours masqué": TOUJOURS_MASQUE,
    "Embarquer": OUI, "Confidentialiser": MASQUE, "Rejeter": NON,
    "Déposer": OUI, "Repartir": OUI, "Annuler": NON,
    "Ranger au coffre": OUI, "J'ai vu": OUI, "OK": OUI,
}

# CE QU'ON ENTEND, classe par classe — en forme normalisée (voir `normaliser`) :
# minuscules, sans accents, sans ponctuation. Les tournures à plusieurs mots
# passent AVANT les mots seuls et sont retirées du texte au passage : « pas
# d'accord » ne laisse pas traîner un « accord ».
MOTS: dict[str, tuple[str, ...]] = {
    NEUTRE: ("pas masque", "sans masque", "pas de masque", "pas masquer",
             "pas confidentiel", "pas confidentialiser", "pas confidentialise",
             "sans confidentialiser", "pas caviarde", "sans caviarder",
             "pas de feutre", "sans feutre", "pas floute", "pas flouter",
             "pas anonymise", "pas cache", "pas cacher",
             "pas toujours", "pas pour toujours", "pas a chaque fois"),
    NON: ("pas d accord", "pas daccord", "pas question", "hors de question",
          "surtout pas", "je refuse", "non", "no", "nan", "nah", "nope",
          "nom", "niet", "negatif", "refuse", "refuser", "refus", "jamais",
          "annule", "annuler", "stop", "rejette", "rejeter", "rejet",
          "interdit", "interdis"),
    MASQUE: ("masque", "masquer", "masquee", "masques", "confidentialise",
             "confidentialiser", "confidentialisee", "confidentiel",
             "confidentielle", "confidentialite", "caviarde", "caviarder",
             "caviardage", "feutre", "floute", "flouter", "cache", "cacher",
             "anonymise", "anonymiser", "anonymisee"),
    TOUJOURS: ("a chaque fois", "tout le temps", "pour toujours", "toujours",
               "always", "definitivement"),
    OUI: ("d accord", "bien sur", "vas y", "j accepte", "j autorise",
          "je valide", "c est bon", "tres bien", "oui", "ouais", "ouai", "we",
          "wep", "yep", "yes", "ok", "okay", "oke", "daccord", "dac",
          "accord", "affirmatif", "positif", "vasy", "go", "allez", "banco",
          "carrement", "volontiers", "accepte", "autorise", "autorises",
          "valide", "envoie", "envoyer", "envoi", "embarque", "embarquer",
          "depose", "deposer", "repartir", "repars", "range", "ranger",
          "approuve", "approuver", "certainement", "evidemment",
          "absolument", "parfait"),
}

# CE QU'ON DIT D'UNE OPTION, à haute voix. « Oui, masqué » se dit
# « confidentialiser » : c'est le mot de celui qui tient le poste, et le
# recognizer accepte les deux.
DIT_OPTION: dict[str, str] = {
    "Oui": "oui", "Non": "non", "Oui, masqué": "confidentialiser",
    "Toujours": "toujours", "Toujours masqué": "toujours confidentialiser",
    "Embarquer": "embarquer", "Confidentialiser": "confidentialiser",
    "Rejeter": "rejeter", "Déposer": "déposer", "Repartir": "repartir",
    "Annuler": "annuler", "Ranger au coffre": "ranger", "J'ai vu": "vu",
}

# L'ORDRE DANS LEQUEL ON LES DIT, et lesquelles on dit. Oui, masqué, non —
# « Toujours » et « Toujours masqué » restent à l'écran : les prononcer
# ferait une question de cinq membres, c'est-à-dire plus courte à lire qu'à
# entendre. Ils sont compris quand même si on les dit.
CLASSES_DITES = (OUI, MASQUE, NON)

# CE QU'ON DIT D'UN OUTIL. « voir_ecran » se lirait « voir tiret bas écran » ;
# et « Autoriser voir écran » n'est pas une phrase. Le nom d'un outil qui
# n'est pas ici se dit avec ses tirets changés en espaces — lisible, à défaut
# d'être joli.
DIT_OUTIL: dict[str, str] = {
    "voir_ecran": "capture d'écran", "voir_fenetre": "capture de fenêtre",
    "lire_presse": "lecture du presse-papier",
    "ecrire_presse": "écriture du presse-papier",
    "taper_texte": "frappe de texte", "taper_touches": "frappe de touches",
    "coffre_lister": "liste du coffre",
    "coffre_livrer": "livraison d'un secret",
    "coffre_ranger": "rangement au coffre",
    "lire_courriel": "lecture de courriel",
    "envoyer_courriel": "envoi de courriel",
    "naviguer": "navigation", "lire_page": "lecture de page",
    "voir_page": "capture de page", "agir_page": "action sur la page",
    "lire_fichier": "lecture de fichier",
    "ecrire_fichier": "écriture de fichier",
    "executer": "exécution de commande", "aller_sur_le_web": "accès au web",
    "deleguer": "délégation", "noter": "prise de note",
    "prendre_la_parole": "prise de parole",
    "interrompre_utilisateur": "prise de parole",
}

# Le sujet d'une question parlée ne dépasse pas cette longueur : au-delà on
# lit un titre, on ne pose plus une question.
SUJET_MAX = 60

# Une réponse qu'on n'a pas comprise se redemande UNE fois. Au-delà, l'écran
# — où la bulle est déjà — reste seul à attendre : redemander en boucle à
# quelqu'un qui ne répond pas ce qu'on attend, c'est le harceler.
RELANCES = 1

# La clé posée sur la bulle-miroir d'une question vocale, pour la retirer de
# l'écran quand la voix a répondu (voir `Zone.retirer`).
CLE = "vocal-"


# ============================================================================
# Entendre
# ============================================================================
def normaliser(texte: str) -> str:
    """« N-O-N ! » → « non ». Minuscules, sans accent, sans ponctuation.

    Trois tolérances, toutes constatées sur Whisper :
      • les lettres ISOLÉES qui se suivent se recollent — « n o n », « o k » ;
      • une lettre répétée trois fois ou plus s'écrase — « nooon », « ouiii » ;
      • toute ponctuation vaut espace — « d'accord » devient « d accord », et
        c'est sous cette forme que la table l'attend.

    Le résultat est ENTOURÉ d'espaces, pour que chaque mot se cherche entier :
    « non » ne doit pas se trouver dans « nonobstant ».
    """
    t = unicodedata.normalize("NFD", str(texte or "")).lower()
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9]+", " ", t)
    mots: list[str] = []
    isolees: list[str] = []

    def _vider():
        if len(isolees) >= 2:
            mots.append("".join(isolees))
        else:
            mots.extend(isolees)
        isolees.clear()

    for m in t.split():
        m = re.sub(r"(.)\1{2,}", r"\1", m)
        if len(m) == 1:
            isolees.append(m)
            continue
        _vider()
        mots.append(m)
    _vider()
    return " " + " ".join(mots) + " " if mots else ""


def classes(texte: str) -> set[str]:
    """Les classes de réponse qu'on entend dans un texte. Vide = rien."""
    t = normaliser(texte)
    if not t:
        return set()
    trouvees: set[str] = set()
    # Les tournures les plus longues d'abord, toutes classes confondues, et
    # chacune retirée du texte quand elle a été reconnue : c'est ce qui fait
    # que « pas d'accord » ne compte pas pour « accord », ni « pas masqué »
    # pour « masqué ».
    entrees = sorted(((m, c) for c, ms in MOTS.items() for m in ms),
                     key=lambda e: -len(e[0]))
    for mot, classe in entrees:
        cle = f" {mot} "
        if cle in t:
            t = t.replace(cle, " ")
            if classe != NEUTRE:
                trouvees.add(classe)
    return trouvees


def interpreter(texte: str, options: Sequence[str]) -> Optional[str]:
    """La parole traduite en UNE option offerte, ou `None` — pas compris.

    `None` n'est ni un oui ni un non : c'est « redemande, ou laisse l'écran ».
    Une réponse qui n'était pas offerte n'est pas devinée ; une réponse qui
    dit les deux (« oui non ») n'est pas tranchée.
    """
    offertes = [o for o in (options or ()) if o]
    t = normaliser(texte)
    if not t or not offertes:
        return None
    par_classe: dict[str, str] = {}
    for o in offertes:
        c = CLASSE_DU_LIBELLE.get(o)
        if c and c not in par_classe:
            par_classe[c] = o
    vues = classes(texte)

    if MASQUE in vues:
        if TOUJOURS in vues and TOUJOURS_MASQUE in par_classe:
            return par_classe[TOUJOURS_MASQUE]
        # « Masqué » sans feutre offert ne vaut rien : on ne transforme pas
        # une demande de protection en accord nu.
        return par_classe.get(MASQUE)
    if TOUJOURS in vues and NON not in vues:
        # « Toujours » là où il n'est pas offert vaut « oui » : le mot dit un
        # accord ; le blanc-seing, lui, ne s'obtient pas à la voix quand
        # l'écran ne l'offre pas non plus.
        return par_classe.get(TOUJOURS) or par_classe.get(OUI)
    if OUI in vues and NON in vues:
        return None
    if OUI in vues and OUI in par_classe:
        return par_classe[OUI]
    if NON in vues and NON in par_classe:
        return par_classe[NON]
    # Un libellé prononcé TEL QUEL, pour une option que la table ne connaît
    # pas (« Ouvrir », « Fermer »). Un seul, sinon on ne sait pas lequel.
    litteraux = [o for o in offertes if normaliser(o) and normaliser(o) in t]
    if len(litteraux) == 1:
        return litteraux[0]
    return None


# ============================================================================
# Dire
# ============================================================================
def _sujet(q: Question) -> str:
    """De quoi parle la question, en quelques mots. Jamais l'aperçu."""
    titre = (q.titre or "").strip()
    if q.genre == AUTORISATION:
        m = re.search(r"«\s*(.+?)\s*»", titre)
        if m:
            nom = m.group(1)
            return "Demande de " + DIT_OUTIL.get(nom, nom.replace("_", " "))
    if q.genre == EMBARQUEMENT:
        genre = titre.split("—")[-1].strip() or "pièce"
        m = re.match(r"\s*(\d+)\s+([^\s(]+)", q.apercu or "")
        if m and int(m.group(1)) > 1:
            return f"Envoyer {m.group(1)} {m.group(2)}s"
        return f"Envoyer {genre}"
    sujet = re.sub(r"[«»]", "", titre).replace("_", " ")
    sujet = re.sub(r"\s+", " ", sujet).strip().rstrip("?").strip()
    if len(sujet) > SUJET_MAX:
        coupe = sujet[:SUJET_MAX].rsplit(" ", 1)[0]
        sujet = coupe + "…"
    return sujet or "Une question"


def options_dites(q: Question) -> str:
    """« oui, confidentialiser ou non » — les options qu'on prononce."""
    offertes = [o for o in (q.options or ()) if o]
    dites: list[str] = []
    for classe in CLASSES_DITES:
        for o in offertes:
            if CLASSE_DU_LIBELLE.get(o) == classe:
                dites.append(DIT_OPTION.get(o, o.lower()))
                break
    for o in offertes:
        if o not in CLASSE_DU_LIBELLE and o not in dites:
            dites.append(DIT_OPTION.get(o, o.lower()))
    if not dites:
        dites = [DIT_OPTION.get(o, o.lower()) for o in offertes] or ["oui"]
    if len(dites) == 1:
        return dites[0]
    return ", ".join(dites[:-1]) + " ou " + dites[-1]


def question_courte(q: Question) -> str:
    """« Demande de capture d'écran : oui, confidentialiser ou non ? »"""
    return f"{_sujet(q)} : {options_dites(q)} ?"


# ============================================================================
# L'arbitre — la question vocale EN COURS, et ce qu'on entend
# ============================================================================
@dataclass
class Ecoute:
    """Ce que l'arbitre a fait d'une phrase entendue.

    `consommee` : la phrase était une réponse (ou une tentative) — elle NE
    PART PAS au modèle. `dit` : ce qu'il y a à écrire dans le fil, ou rien.
    """
    consommee: bool = False
    dit: str = ""


@dataclass
class _Pendante:
    question: Question
    repondre: Callable
    relances: int = 0
    tentatives: list = field(default_factory=list)


class Arbitre:
    """Tient LA question vocale en cours et juge ce qu'on entend.

    C'est le présentateur `vocal` de la pompe (`core/ui/pompe.py`). Il ne
    bloque jamais : il montre, il fait dire, il rend la main — et c'est
    `entendre()`, appelée à chaque phrase reconnue, qui répond plus tard.

    Il reçoit ses gestes plutôt que la fenêtre :
      • `dire(texte)`      — prononcer, sans bloquer ;
      • `montrer(q, rep)`  — la bulle-miroir à l'écran (le présentateur écran) ;
      • `retirer(cle)`     — la fermer quand la voix a répondu ;
      • `en_cours()`       — la question que la file présente, pour savoir si
                             celle qu'on tient est encore la sienne.
    """

    def __init__(self, *, dire: Callable[[str], None],
                 montrer: Optional[Callable] = None,
                 retirer: Optional[Callable[[str], int]] = None,
                 en_cours: Optional[Callable[[], Optional[Question]]] = None,
                 relances: int = RELANCES,
                 journal: Optional[logging.Logger] = None):
        self._dire = dire
        self._montrer = montrer
        self._retirer = retirer
        self._en_cours = en_cours
        self.relances = relances
        self.journal = journal or logger
        self._pendante: Optional[_Pendante] = None

    # -- lecture -------------------------------------------------------------
    @property
    def pendante(self) -> Optional[Question]:
        return self._pendante.question if self._pendante else None

    def oublier(self) -> None:
        """⏹ : plus rien n'attend une voix. La file, elle, a déjà résolu."""
        self._pendante = None

    # -- le contrat de la pompe ---------------------------------------------
    def presenter(self, question: Question, repondre: Callable) -> None:
        """Montre, fait dire, rend la main. **Ne bloque pas.**

        LA BULLE S'AFFICHE AUSSI, et ce n'est pas une redondance : c'est là
        que sont l'aperçu et le compte à rebours, et c'est le repli si la voix
        ne vient pas. Les deux voies répondent à la MÊME question par la même
        `repondre` ; la première qui répond gagne, la file refuse la seconde.
        """
        if not question.cle:
            question.cle = f"{CLE}{question.id}"

        def repondre_(choix, _q=question):
            p = self._pendante
            if p is not None and p.question is _q:
                self._pendante = None
            return repondre(choix)

        self._pendante = _Pendante(question, repondre_)
        if self._montrer is not None:
            try:
                self._montrer(question, repondre_)
            except Exception as e:                            # noqa: BLE001
                self.journal.warning("🔑 bulle-miroir impossible : %s", e)
        self._prononcer(question_courte(question))

    def _prononcer(self, texte: str) -> None:
        try:
            self._dire(texte)
        except Exception as e:                                # noqa: BLE001
            # Une question qu'on ne peut pas dire reste à l'écran ; ce n'est
            # pas une raison de la perdre.
            self.journal.warning("🔑 question vocale non prononcée : %s", e)

    # -- ce qu'on entend -----------------------------------------------------
    def entendre(self, texte: str, *, qui: str = "",
                 autorite: bool = False) -> Ecoute:
        """Une phrase reconnue. Rend ce qu'on en a fait.

        Ordre des gardes, et chacune protège quelque chose :
          1. rien ne pend → la phrase est une phrase, elle part au modèle ;
          2. la question a été résolue ailleurs (écran, expiration, ⏹) → on
             lâche ce qu'on tenait, et la phrase part au modèle ;
          3. la voix n'a pas l'autorité → si elle répondait, on l'IGNORE et on
             le dit ; sinon, c'est une phrase ordinaire ;
          4. l'autorité répond → l'option part à la file, la bulle se ferme ;
          5. l'autorité dit autre chose → on redemande une fois, puis l'écran
             reste seul.
        """
        p = self._pendante
        if p is None:
            return Ecoute()
        courante = None
        if self._en_cours is not None:
            try:
                courante = self._en_cours()
            except Exception:                                 # noqa: BLE001
                courante = None
            if courante is None or courante.id != p.question.id:
                self._pendante = None
                return Ecoute()
        choix = interpreter(texte, p.question.options)
        nom = qui or "cette voix"
        if not autorite:
            if choix is not None or classes(texte):
                return Ecoute(True, f"🔑 {nom} n'a pas l'autorité — sa "
                                    f"réponse ne compte pas, la question "
                                    f"reste posée")
            return Ecoute()
        if choix is not None:
            self._pendante = None
            ok = bool(p.repondre(choix))
            if self._retirer is not None:
                try:
                    self._retirer(p.question.cle)
                except Exception as e:                        # noqa: BLE001
                    self.journal.debug("🔑 bulle non retirée : %s", e)
            if not ok:
                return Ecoute(True, f"🔑 « {choix} » — trop tard, la question "
                                    f"n'attendait plus")
            return Ecoute(True, f"🔑 {nom} a répondu « {choix} »")
        p.tentatives.append(texte)
        if p.relances < self.relances:
            p.relances += 1
            self._prononcer(f"Pas compris. {options_dites(p.question)} ?")
            return Ecoute(True, f"🔑 pas compris « {texte} » — je redemande")
        self._pendante = None
        return Ecoute(True, "🔑 pas compris — la question reste à l'écran")


__all__ = ["Arbitre", "Ecoute", "CLASSE_DU_LIBELLE", "DIT_OPTION", "DIT_OUTIL",
           "MOTS", "RELANCES", "classes", "interpreter", "normaliser",
           "options_dites", "question_courte",
           "OUI", "NON", "MASQUE", "TOUJOURS", "TOUJOURS_MASQUE"]
