#!/usr/bin/env python3
"""La porte — le moniteur de référence. § 3.5, § 12.

Un point unique, incontournable, non falsifiable, par lequel passe TOUTE
demande — celles d'un MCP, celles d'un connecteur, celles du corps. Si une
seconde porte existe, l'utilisateur en réglera une en croyant régler les deux.

Deux moments, une seule porte (§ 3.5) :

    ① avant l'appel        le CORPS demande, systématiquement
    ② pendant l'exécution  le MODULE demande, quand il juge ce geste digne

Et la règle qui ferme la boucle (§ 3.2) : **même une demande impérative doit
correspondre à un droit DÉCLARÉ.** Sans elle, un mod poserait des questions que
l'utilisateur ne peut ni prévoir ni éteindre, et la seule défense serait de le
désinstaller.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

from core import contrats as ct
from core.porte import validation as vd
from core.porte.questions import (AUTORISATION, ECRAN, FileQuestions, Question,
                                  VOCAL)

logger = logging.getLogger("core.porte")

OUI, NON, TOUJOURS = "Oui", "Non", "Toujours"


# ============================================================================
# « Toujours autoriser », et son invalidation
# ============================================================================
@dataclass
class Accord:
    """Un « toujours » en cours, et de quoi le REPRENDRE.

    `usages` n'est pas une statistique : c'est ce qui rend le blanc-seing
    visible. « Accordé une fois, employé trente-sept fois » se lit d'un coup
    d'œil, et c'est cette ligne-là qui fait cliquer sur « Retirer ».
    """
    cle: str
    outil: str = ""
    module: str = ""
    pose_a: float = 0.0
    usages: int = 0

    @property
    def libelle(self) -> str:
        return self.outil or self.cle


class Memoire:
    """Ce que l'utilisateur a accordé pour la session — et rien de plus.

    Quatre règles, dont les deux dernières sont celles qu'on oublie :

      1. **elle ne survit pas à la session** — un blanc-seing donné un jour ne
         vaut pas pour le lendemain ;
      2. **elle ne couvre jamais un risque sans blanc-seing** — c'est
         `composer()` qui le garantit, en amont, et non un test ici : la règle
         appartient à un seul endroit ;
      3. **changer un réglage l'invalide.** Un utilisateur qui durcit sa
         politique s'attend à ce que cela morde tout de suite ; garder les
         accords d'avant lui laisserait croire qu'il a serré alors qu'il n'a
         rien serré ;
      4. **elle se REPREND, un par un.** Dans une même session on accorde un
         « toujours » pour enchaîner vingt manipulations, puis on veut revenir
         à la question systématique — sans redémarrer, et sans perdre les
         autres accords. Un blanc-seing qu'on ne peut pas retirer n'est pas un
         raccourci, c'est une porte qu'on a ouverte et qu'on ne retrouve plus.

    Elle prévient à chaque changement (`sur_changement`), parce qu'un accord
    qui ne se VOIT pas est un accord qu'on oublie ouvert : c'est le compte
    affiché qui fait qu'on y revient. L'avis porte un mot — `retenu`,
    `retire`, `usage` — et pas seulement « quelque chose a bougé » : l'écran
    veut annoncer un blanc-seing qu'on vient d'ouvrir, sans bavarder à chacun
    de ses emplois.
    """

    def __init__(self, journal: Optional[logging.Logger] = None,
                 sur_changement: Optional[Callable[..., None]] = None,
                 horloge: Callable[[], float] = time.monotonic):
        self._accords: dict[str, Accord] = {}
        self.journal = journal or logger
        self._prevenir = sur_changement
        self._horloge = horloge

    def retenir(self, cle: str, par: str = "", outil: str = "") -> None:
        self._accords[cle] = Accord(cle=cle, outil=outil or cle, module=par,
                                    pose_a=self._horloge())
        self.journal.info("🔓 « toujours » retenu pour %s — retirable à tout "
                          "moment", cle)
        self._dire("retenu", self._accords[cle])

    def connait(self, cle: str) -> bool:
        """Et COMPTE l'usage : c'est ce compteur qui rend le blanc-seing
        lisible quand on ouvre la liste."""
        a = self._accords.get(cle)
        if a is None:
            return False
        a.usages += 1
        self._dire("usage", a)
        return True

    def accords(self) -> list[Accord]:
        """Une COPIE, du plus ancien au plus récent."""
        return sorted(self._accords.values(), key=lambda a: a.pose_a)

    def oublier(self, cle: str) -> Optional[Accord]:
        """Reprendre UN accord. Les autres restent."""
        a = self._accords.pop(cle, None)
        if a is not None:
            self.journal.info("🔓 « toujours » retiré pour %s — la question "
                              "revient", cle)
            self._dire("retire", a)
        return a

    def oublier_tout(self, motif: str) -> int:
        n = len(self._accords)
        self._accords.clear()
        if n:
            self.journal.info("🔓 %d accord(s) « toujours » oublié(s) : %s",
                              n, motif)
            self._dire("retire", None)
        return n

    def _dire(self, evenement: str = "", accord=None) -> None:
        if self._prevenir is None:
            return
        try:
            self._prevenir(evenement, accord)
        except Exception as e:                                # noqa: BLE001
            # Prévenir est un CONFORT. Si l'interface tombe, la porte continue
            # de garder : une panne d'affichage ne doit pas casser le contrôle.
            self.journal.debug("🔓 avis de changement : %s", e)

    def __len__(self) -> int:
        return len(self._accords)


# ============================================================================
# Ce que la porte rend
# ============================================================================
@dataclass
class Decision:
    accordee: bool = False
    motif: str = ""
    demandee: bool = False        # a-t-on dérangé l'humain ?
    memorisee: bool = False
    canal: str = ""
    caviarder: Optional[bool] = None
    risque: str = ""

    def resultat_refus(self) -> ct.Resultat:
        """Un appel d'outil répond TOUJOURS, même refusé (invariant 4)."""
        return ct.Resultat.refus(self.motif or "refusé")


# ============================================================================
# La porte
# ============================================================================
class Porte:
    """Le moniteur de référence. Rien ne s'exécute sans passer par `autoriser`."""

    def __init__(self, cfg, file: FileQuestions, *,
                 memoire: Optional[Memoire] = None,
                 contexte_vocal: Optional[Callable[[], dict]] = None,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self.file = file
        # `is not None`, et SURTOUT PAS `or` : `Memoire` définit `__len__`,
        # donc une mémoire VIDE est falsy — c'est-à-dire le cas normal au
        # démarrage. Le `or` la remplaçait silencieusement par une autre, et
        # l'appelant tenait alors une mémoire que la porte n'employait pas :
        # l'écran affichait « aucun blanc-seing » pendant que la porte en
        # accordait. Le défaut ne se voit qu'au premier accord, et il se lit
        # comme une panne de l'écran.
        self.memoire = memoire if memoire is not None else Memoire(journal)
        # Rend {"autorite": bool, "peut_parler": bool, "micro_vivant": bool}.
        # Injecté, parce que la porte doit se prouver SANS chaîne vocale.
        self._vocal = contexte_vocal or (lambda: {})
        self.journal = journal or logger

    # -- ① le passage systématique, avant l'appel ----------------------------
    def autoriser(self, outil: dict, arguments: Optional[dict] = None, *,
                  exigence: Optional[ct.Exigence] = None,
                  espace: str = "mcp", ident: str = "core",
                  droits_declares: Sequence[str] = ()) -> Decision:
        """Le corps demande, systématiquement. § 3.5 ①.

        `outil` porte les méta du § 3.3 — c'est ce qui dispense le corps de
        deviner. `exigence` est ce que le module a dit de CET appel-ci.
        """
        nom = outil.get("nom", "?")

        # Une question posée à l'utilisateur est SA PROPRE autorisation
        # (§ 3.2) : la faire précéder d'une porte afficherait une fenêtre
        # demandant la permission d'ouvrir la seconde.
        if outil.get("sa_propre_autorisation"):
            return Decision(True, "", risque=outil.get("risque", ct.LECTURE))

        # Un droit non déclaré ne peut pas être consommé. Le registre l'a déjà
        # signalé au chargement ; ici on refuse, parce que c'est le moment où
        # ça compte.
        inconnus = outil.get("droits_inconnus") or []
        if inconnus:
            motif = (f"« {nom} » réclame un droit que son manifeste ne déclare "
                     f"pas : {', '.join(inconnus)}")
            self.journal.warning("🔒 %s", motif)
            return Decision(False, motif, risque=outil.get("risque", ""))

        # Sans aperçu, le corps refuse : approuver ce qu'on ne comprend pas
        # n'est pas approuver (§ 2.3).
        apercu = (exigence.apercu if exigence and exigence.apercu
                  else _apercu_par_defaut(nom, arguments))
        if outil.get("exige_apercu") and not (exigence and exigence.apercu):
            motif = (f"« {nom} » exige un aperçu et le module n'en a pas "
                     "fourni — l'appel est refusé")
            self.journal.warning("🔒 %s", motif)
            return Decision(False, motif, risque=outil.get("risque", ""))

        decision_corps = self._decision_utilisateur(
            espace, ident, outil.get("droits") or [],
            outil.get("droits_defaut") or {})
        d, memorisable, refus = ct.composer(
            decision_corps, exigence,
            outil.get("risque", ct.RISQUE_CATALOGUE_DEFAUT),
            bool(outil.get("memorisable", True)))

        if d == ct.INTERDIT:
            motif = refus or (exigence.motif if exigence and refus else "") or \
                f"« {nom} » est interdit par ton réglage"
            return Decision(False, motif, risque=outil.get("risque", ""))
        if d == ct.AUTORISE:
            return Decision(True, risque=outil.get("risque", ""))

        cle = f"{espace}.{ident}.{nom}"
        if memorisable and self.memoire.connait(cle):
            return Decision(True, "accordé par un « toujours » de cette "
                                  "session", memorisee=True,
                            risque=outil.get("risque", ""))

        offertes = [OUI, NON] + ([TOUJOURS] if memorisable else [])
        # On l'annonce AU MOMENT du choix. Écrit ailleurs — dans une aide, dans
        # un onglet —, personne ne le lit ; et l'on hésite alors à cliquer
        # « Toujours » en croyant s'engager pour de bon, ou l'on clique sans
        # savoir qu'on pourra revenir.
        rappel = ("\n\n« Toujours » ne vaut que pour cette session, et tu "
                  "peux le retirer à tout moment." if memorisable else "")
        rep = self._poser(
            titre=f"Autoriser « {nom} » ?",
            message=((exigence.motif if exigence else "") or
                     outil.get("description", "")) + rappel,
            apercu=apercu, origine=vd.origine_de(outil.get("origine", nom)),
            module=ident, memorisable=memorisable,
            genre=AUTORISATION)

        if rep is None:
            # Ni accord, ni refus imputé à l'utilisateur (invariant 9).
            motif = self.file.interrompu() or "sans réponse"
            return Decision(False, f"« {nom} » : {motif}", demandee=True,
                            risque=outil.get("risque", ""))
        if rep not in offertes:
            # Une réponse qui n'était pas OFFERTE n'est pas une réponse. La
            # faire tomber dans la branche « refusé » imputerait à l'utilisateur
            # un refus qu'il n'a pas prononcé (invariant 9) — et masquerait un
            # défaut d'interface derrière un comportement qui a l'air normal.
            # L'appel est refusé, parce qu'on ne conclut rien d'une réponse
            # qu'on ne comprend pas ; mais le motif dit d'où vient le problème.
            self.journal.warning(
                "🔒 réponse inattendue « %s » pour « %s » — offertes : %s. "
                "C'est un défaut de l'interface, pas un choix de l'utilisateur",
                rep, nom, ", ".join(offertes))
            return Decision(False, f"« {nom} » : réponse inattendue de "
                                   f"l'interface (« {rep} »)", demandee=True,
                            risque=outil.get("risque", ""))
        if rep == TOUJOURS:
            self.memoire.retenir(cle, par=ident, outil=nom)
            return Decision(True, demandee=True, memorisee=True,
                            risque=outil.get("risque", ""))
        if rep == OUI:
            return Decision(True, demandee=True, risque=outil.get("risque", ""))
        return Decision(False, f"« {nom} » refusé par l'utilisateur",
                        demandee=True, risque=outil.get("risque", ""))

    # -- ② la voie impérative, pendant l'exécution ---------------------------
    def demander(self, droit: str, apercu: str, motif: str = "", *,
                 espace: str = "mcp", ident: str = "core",
                 droits_declares: Sequence[str] = (),
                 defaut_declare: str = "",
                 delai: Optional[float] = None) -> Optional[ct.Reponse]:
        """Ce que `Hote.demander_autorisation` appelle. § 3.2.

        `None` = interrompu ou expiré : ni accord, ni refus (invariant 9).
        """
        if droit not in droits_declares:
            # Un défaut du MOD, journalisé comme tel. Sans cette règle, un mod
            # poserait des questions qu'on ne peut ni prévoir ni éteindre.
            self.journal.warning(
                "🔒 %s demande « %s », qui ne figure pas à son manifeste — "
                "refusé (défaut du module)", ident, droit)
            return ct.Reponse(accorde=False)

        d = self.cfg.droit(espace, ident, droit, defaut_declare or ct.DEMANDER)
        if d == ct.INTERDIT:
            # Le réglage s'applique aux DEUX voies : il échoue sans rien
            # afficher. Le module n'a pas à le savoir — il demande, il reçoit.
            return ct.Reponse(accorde=False)
        if d == ct.AUTORISE:
            return ct.Reponse(accorde=True)

        rep = self._poser(titre=f"« {ident} » demande : {droit}",
                          message=motif, apercu=apercu,
                          origine=vd.origine_de(droit), module=ident,
                          memorisable=False, genre=AUTORISATION, delai=delai)
        if rep is None:
            return None
        if rep not in (OUI, NON, TOUJOURS):
            # Même raison qu'au passage systématique : une réponse qu'on ne
            # comprend pas ne devient pas un refus de l'utilisateur.
            self.journal.warning(
                "🔒 réponse inattendue « %s » à la demande « %s » de %s",
                rep, droit, ident)
            return None
        return ct.Reponse(accorde=(rep in (OUI, TOUJOURS)))

    # -- l'interruption ------------------------------------------------------
    def interrompre(self, motif: str, definitif: bool = False) -> int:
        return self.file.interrompre(motif, definitif)

    def interrompu(self) -> str:
        return self.file.interrompu()

    def reglages_ont_change(self, quoi: str = "la politique") -> None:
        """À appeler quand un réglage de sécurité bouge — § invalidation.

        Durcir en séance doit mordre tout de suite ; garder les accords d'avant
        laisserait croire qu'on a serré alors qu'on n'a rien serré.
        """
        self.memoire.oublier_tout(f"{quoi} a changé")

    # -- interne -------------------------------------------------------------
    def _decision_utilisateur(self, espace: str, ident: str,
                              droits: Sequence[str],
                              defauts: Optional[dict] = None) -> str:
        """La plus STRICTE des décisions des droits que cet outil consomme.

        Un outil qui consomme deux droits n'est ouvert que si les deux le sont.
        Retenir le plus permissif ferait qu'un droit fermé n'aurait aucun
        effet dès qu'un autre est ouvert.
        """
        if not droits:
            # Aucun droit déclaré : rien à quoi se référer, donc on demande.
            # L'omission ne vaut pas accord (invariant 5).
            return ct.DEMANDER
        pire = ct.AUTORISE
        defauts = defauts or {}
        for cle in droits:
            # Le défaut DÉCLARÉ au manifeste, pas « demander » pour tout : un
            # droit qui exécute naît fermé tant que l'utilisateur n'a rien dit.
            d = self.cfg.droit(espace, ident, cle,
                               defauts.get(cle, ct.DEMANDER))
            if _rang(d) < _rang(pire):
                pire = d
        return pire

    def _poser(self, *, titre: str, message: str, apercu: str, origine: str,
               module: str, memorisable: bool, genre: str,
               delai: Optional[float] = None) -> Optional[str]:
        mode = vd.mode_pour(self.cfg.lire("core.validations"),
                            vd.LLM, origine)
        canal, repli = vd.canal(mode, **_vocal_ou_rien(self._vocal))
        if repli:
            self.journal.info("🔒 %s", repli)

        options = [OUI, NON] + ([TOUJOURS] if memorisable else [])
        q = Question(genre=genre, titre=titre, message=message, apercu=apercu,
                     options=options, defaut=None, origine=origine,
                     demandeur=vd.LLM, module=module, canal=canal,
                     delai=delai if delai is not None else vd.DELAI_REPONSE_S,
                     memorisable=memorisable)
        # Le fil distingue « le corps a demandé » de « <mod> a demandé » : sans
        # quoi un mod bavard passe pour une application bavarde, et l'on
        # cherche le réglage au mauvais endroit (§ 3.5).
        self.journal.info("🔒 %s a demandé : %s",
                          "le corps" if module == "core" else module, titre)
        return self.file.poser(q)


_RANG = {ct.INTERDIT: 0, ct.DEMANDER: 1, ct.AUTORISE: 2}


def _rang(d: str) -> int:
    return _RANG.get(d, 0)


def _vocal_ou_rien(f: Callable[[], dict]) -> dict:
    """Un contexte vocal illisible vaut « pas de voix » — donc l'écran."""
    try:
        c = f() or {}
    except Exception:                                     # noqa: BLE001
        c = {}
    return {"autorite": bool(c.get("autorite")),
            "peut_parler": bool(c.get("peut_parler")),
            "micro_vivant": bool(c.get("micro_vivant"))}


def _apercu_par_defaut(nom: str, arguments: Optional[dict]) -> str:
    """Faute de mieux. Ce n'est PAS un bon aperçu, et c'est voulu qu'il le
    paraisse : une trame brute n'apprend rien, et un outil qui compte sur elle
    devrait déclarer `exige_apercu` et rendre le sien (§ 2.3)."""
    if not arguments:
        return nom
    args = ", ".join(f"{k}={v!r}" for k, v in arguments.items())
    return f"{nom}({args})"[:300]


__all__ = ["Porte", "Decision", "Memoire", "OUI", "NON", "TOUJOURS"]
