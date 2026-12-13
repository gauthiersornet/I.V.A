#!/usr/bin/env python3
"""
Le pilote : ce qui fait tourner le micro-LLM v2 dans l'application.

C'est la pièce qui manquait entre les étages. Le socle valide, la palette
remplit, la grammaire borne, les Pièces montent, le moteur déroule les plans,
les files ordonnent — mais rien n'assemblait tout ça. Le pilote le fait, et il
le fait **sans connaître ni Tk ni l'audio** : il parle à un HÔTE (l'interface)
par une poignée de méthodes, ce qui le rend jouable au banc.

Deux responsabilités, et pas une de plus :

  • **le routage** — un événement entre par la file amont, il est confronté aux
    règles actives puis aux processus armables, et il en ressort soit traité
    localement, soit sous forme de Travail pour le cerveau principal ;
  • **le registre des processus en cours** — pour que le moniteur les montre
    et que le ⏹ puisse les couper.

Ce qu'il ne fait PAS : exécuter les outils. Joindre un presse-papier, taper au
clavier, capturer un écran, ce sont des gestes de l'application — l'hôte les
exécute, le pilote décide seulement quand.
"""

import logging
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import micro_banc as mb
import micro_files as mf
import micro_grammaire as mg
import micro_moteur as mm
import micro_palette as mpal
from micro_cerveau import FilePieces
import micro_socle as ms
from micro_socle import Socle

logger = logging.getLogger("micro_pilote")


class Hote:
    """Ce que le pilote attend de l'application. Défauts inoffensifs.

    Un hôte partiel ne plante pas : il produit un micro-LLM qui n'a rien à
    percevoir et rien à faire, donc des règles qui transmettent. C'est le bon
    mode de défaillance pour une couche qui s'insère dans une boucle vocale.
    """

    def variables(self) -> Mapping:
        """Le brut de la palette : ce que l'interface et le moteur savent."""
        return {}

    def hors_bande(self) -> Optional[str]:
        return None

    def poignees(self) -> Mapping[str, Sequence]:
        return {}

    def capacites_backend(self) -> Optional[Sequence[str]]:
        return None

    def executer(self, outil: str, arguments: Mapping, etat=None) -> Tuple:
        """(ok, résultat) ou (ok, résultat, branche). L'hôte AGIT, pas nous."""
        return False, f"« {outil} » n'est pas exécutable ici"

    def consulter(self, etat) -> Tuple[str, Sequence[str]]:
        return "", ()

    def attendre(self, etat, timeout: float) -> Optional[Mapping]:
        return None

    def dire(self, texte: str):
        logger.info("🔊 %s", texte)

    def demander(self, texte: str):
        self.dire(texte)


class _MondeHote(mm.Monde):
    """Adapte l'hôte au contrat du moteur (§ étage 5)."""

    def __init__(self, hote: Hote, pilote: "Pilote"):
        self.hote, self.pilote = hote, pilote

    def hors_bande(self):
        return self.hote.hors_bande()

    def variables(self):
        """Le cadre (interface) PLUS ce qui vient d'arriver (l'événement).

        Sans la charge de l'événement, un plan déclenché sur
        « prompt_utilisateur » verrait « {{user_prompt}} » vide : il
        arbitrerait sur rien, poliment et faux.
        """
        base = dict(self.hote.variables())
        ev = self.pilote.evenement_courant
        if ev is not None:
            base.update(ev.charge)
        return base

    def poignees(self):
        p = dict(self.hote.poignees())
        p.setdefault("pieces", list(self.pilote.pieces.poignees()))
        return p

    def capacites_backend(self):
        return self.hote.capacites_backend()

    def outils_ui(self):
        return self.pilote.socle.outils

    def executer(self, etat, action, arguments):
        return self.hote.executer(action, arguments, etat)

    def consulter(self, etat):
        return self.hote.consulter(etat)

    def attendre(self, etat, timeout):
        """Par défaut : l'information viendra d'un ÉVÉNEMENT ultérieur.

        Un processus qui attend une parole ne doit pas bloquer la boucle
        vocale — il se gèle, et le prochain tour le réveille. L'hôte peut
        rendre autre chose s'il sait déjà (une réponse déjà arrivée).
        """
        recu = self.hote.attendre(etat, timeout)
        return mm.PLUS_TARD if recu is None else recu

    def dire(self, texte):
        self.hote.dire(texte)

    def demander(self, texte):
        self.hote.demander(texte)


class Pilote:
    """Assemble socle, files, modèle et processus. Une instance par session."""

    def __init__(self, socle: Socle, hote: Optional[Hote] = None,
                 modele=None, borne_file: int = mf.BORNE_DEFAUT):
        self.socle = socle
        self.hote = hote or Hote()
        self.modele = modele
        self.pieces = FilePieces()
        self.file_evenements = mf.FileEvenements(borne=borne_file)
        self.file_travaux = mf.FileTravaux()
        self.processus_en_cours: Dict[str, mm.Executeur] = {}
        self.gels: Dict[str, mm.Gel] = {}
        self.appels = 0                       # coût mesuré, pas supposé
        self.evenement_courant: Optional[mf.Evenement] = None

    # -- entrée --------------------------------------------------------------
    def deposer(self, nature: str, type_: str, **charge) -> Tuple[bool, str]:
        """Fait entrer un événement par la file AMONT, et rien d'autre.

        Le seul chemin. Un composant qui voudrait « juste faire passer » une
        demande au principal contournerait le routage — et l'invariant § L.3
        avec lui.
        """
        return self.file_evenements.deposer(
            mf.Evenement(nature=nature, type=type_, charge=charge))

    def tourner(self, maxi: int = 1) -> int:
        return mf.Routage(self.file_evenements, self.file_travaux,
                          self.router).tourner(maxi)

    # -- routage -------------------------------------------------------------
    def router(self, ev: mf.Evenement) -> Optional[mf.Travail]:
        """Un événement → traité localement (None) ou Travail pour le principal.

        Un processus EN ATTENTE a la priorité sur les règles : pendant une
        dictée, « regarde mon presse-papier » est du CONTENU, pas une
        instruction (§ D.5). Router ce tour vers les règles nominales
        déclencherait une montée que personne n'a demandée.
        """
        pris = self._servir_processus(ev)
        if pris is not None:
            return pris
        # Un processus se déclenche sur SON déclencheur (§ B.2), pas sur un
        # champ d'une règle : c'est le plan qui dit quand il s'arme. Le premier
        # qui prend la main consomme le tour — sinon on paierait un appel par
        # plan armable, à chaque phrase.
        for proc in self.socle.processus_actifs():
            if (proc.declencheur or {}).get("evenement") != ev.type:
                continue
            issue = self._jouer(proc, evenement=ev)
            if self._a_agi(issue):
                return self._suite(issue, ev)
        tranche = self._trancher_en_code(ev)
        if tranche is not None:
            return tranche
        for regle in self.socle.actives():
            if regle.evenement != ev.type:
                continue
            if regle.cerveaux and self._cerveau() not in regle.cerveaux:
                continue
            if not ms.filtre_passe(regle.filtre, ev.charge):
                continue
            action, arguments = self._arbitrer(regle, ev)
            if action is None:
                continue
            if self._lancer_processus_si_besoin(regle, ev):
                return None
            if action != "flux.transmettre":
                ok, resultat = self._executer(action, arguments)
                logger.info("🔧 %s → %s (%s)", regle.id, action, resultat)
                if not ok:
                    continue
                # Une règle qui a AGI a répondu pour cet événement : on ne
                # laisse pas les suivantes rejouer le même tour.
                break
        return self._travail(ev)

    def _trancher_en_code(self, ev) -> Optional[mf.Travail]:
        """Ce que le code décide seul, sans jamais réveiller le modèle (§ Q.1).

        Une autorisation dont la classe de risque et la localité suffisent à
        conclure ne coûte donc AUCUN appel — et ne peut plus être accordée à
        tort.
        """
        if ev.type != "permission_demandee":
            return None
        risque = mpal.risque_outil(str(ev.charge.get("outil", "")))
        decision = ms.politique_autorisation(
            risque, ev.charge.get("cible_dans_workspace"))
        if decision is None:
            return None                     # il reste à arbitrer : aux règles
        ok, resultat = self._executer("flux.permission",
                                      {"decision": decision})
        logger.info("🔒 %s [%s] → %s (décidé en code)",
                    ev.charge.get("outil"), risque, decision)
        return self._travail(ev)

    def decider_permission(self, outil: str, arguments: str,
                           user_prompt: str = "",
                           workspace: str = "") -> Tuple[str, str]:
        """(décision, motif) pour une autorisation réclamée par le principal.

        Synchrone, parce que l'appelant attend : le SDK est bloqué sur cette
        réponse. La table § Q.1 tranche seule dans la grande majorité des cas —
        aucun appel modèle, quelques microsecondes — et le modèle n'est
        consulté que pour l'écriture locale, la seule zone de jugement.
        Toute défaillance rend « demander » : l'utilisateur reprend la main,
        jamais un accord implicite (§ A.3-3).
        """
        risque = mpal.risque_outil(outil)
        dedans = mpal.cible_dans_workspace(arguments, workspace)
        decision = ms.politique_autorisation(risque, dedans)
        if decision is not None:
            return decision, f"{risque}, {'local' if dedans else 'hors dossier'}"
        regle = next((r for r in self.socle.actives()
                      if r.evenement == "permission_demandee"), None)
        if regle is None or self.modele is None:
            return "demander", "aucun arbitre disponible"
        ev = mf.Evenement(nature="parole", type="permission_demandee",
                          charge={"outil": outil, "arguments": arguments,
                                  "outil_risque": risque,
                                  "cible_dans_workspace": dedans,
                                  "user_prompt": user_prompt})
        action, args = self._arbitrer(regle, ev)
        if action != "flux.permission":
            return "demander", "sortie inattendue de l'arbitre"
        return str(args.get("decision", "demander")), "arbitré"

    def _servir_processus(self, ev) -> Optional[mf.Travail]:
        """Un processus attend-il justement ce GENRE d'événement ?

        Le mot « justement » compte : un plan gelé sur une attente de parole ne
        doit pas être réveillé par une demande d'autorisation. Sans ce
        filtrage, une dictée en cours consommait le premier événement venu,
        quel qu'il soit — et le rendait invisible aux règles.
        """
        for ident, gel in list(self.gels.items()):
            proc = self.socle.processus.get(ident)
            if proc is None:
                continue
            attendu = (proc.declencheur or {}).get("evenement")
            if attendu and attendu != ev.type:
                continue
            self.gels.pop(ident, None)
            issue = self._jouer(proc, gel=gel, evenement=ev)
            return self._suite(issue, ev)
        return None

    @staticmethod
    def _a_agi(issue) -> bool:
        """Le processus a-t-il fait autre chose que laisser passer ?

        Un plan qui se contente de « flux.transmettre » n'a pas pris le tour :
        il l'a examiné et rendu. Le laisser consommer l'événement empêcherait
        les règles — et les plans suivants — de faire leur travail.
        """
        if issue.gel is not None:
            return True
        # On ne regarde QUE les nœuds de décision : le nom d'un nœud d'action
        # (« relayer », « fini ») n'est pas un outil, et le compter ferait
        # passer pour agissant un plan qui n'a fait que laisser filer.
        choix = {t.action for t in issue.journal
                 if t.type == "decision" and t.action}
        return bool(choix - {"flux.transmettre", "fin"})

    def _lancer_processus_si_besoin(self, regle, ev) -> bool:
        proc = self.socle.processus.get(regle.processus) if regle.processus \
            else None
        if proc is None or proc.inerte or not proc.actif:
            return False
        self._suite(self._jouer(proc, evenement=ev), ev)
        return True

    def _jouer(self, proc, gel=None, evenement=None) -> mm.Issue:
        self.evenement_courant = evenement
        monde = _MondeHote(self.hote, self)
        ex = mm.Executeur(proc, monde, self._modele_compte(),
                          voix_etapes=self.socle.voix_etapes)
        self.processus_en_cours[proc.id] = ex
        try:
            return ex.jouer(gel)
        finally:
            self.processus_en_cours.pop(proc.id, None)
            self.evenement_courant = None

    def _suite(self, issue: mm.Issue, ev) -> Optional[mf.Travail]:
        """Ce qu'un processus laisse derrière lui : un gel, ou une note.

        Tout le reste du contexte est jeté (§ J.4). La note, elle, voyage —
        c'est le seul fil, et c'est le plan qui l'écrit, pas le modèle.
        """
        if issue.gel is not None:
            self.gels[issue.processus or ev.type] = issue.gel
            return None
        if issue.note:
            self.deposer("parole", ev.type, **dict(ev.charge,
                                                   note_processus=issue.note))
        return None

    # -- l'appel au micro-LLM ------------------------------------------------
    def _arbitrer(self, regle, ev) -> Tuple[Optional[str], Mapping]:
        """Une règle, un appel, une directive. Rien de plus (§ A.4)."""
        if self.modele is None:
            return None, {}
        ctx = mg.Contexte(
            attendu=list(regle.outils),
            capacites_backend=self.hote.capacites_backend(),
            outils_ui=self.socle.outils,
            cerveau_actif=self._cerveau(), cerveaux_regle=list(regle.cerveaux),
            **self._sources())
        try:
            gbnf = mg.grammaire_pour(ctx)
        except mg.GrammaireInexprimable as e:
            logger.info("🔧 %s : rien d'exprimable (%s)", regle.id, e)
            return None, {}

        brut = dict(self.hote.variables())
        brut.update(ev.charge)
        valeurs, manquantes = mpal.remplir(regle.evenement, brut)
        if manquantes:
            logger.debug("🔧 %s : %s non publiée(s)", regle.id,
                         ", ".join(manquantes))
        systeme, _ = mpal.assembler(regle.systeme, valeurs)
        prompt, _ = mpal.assembler(regle.prompt, valeurs)

        self.appels += 1
        sortie = self.modele.appeler(systeme, prompt, gbnf=gbnf,
                                     max_tokens=regle.max_tokens,
                                     temperature=regle.temperature)
        if not mg.accepte(gbnf, sortie or ""):
            logger.warning("🔧 %s : sortie hors grammaire → fallback « %s »",
                           regle.id, regle.fallback)
            return self._repli(regle)
        import json
        d = json.loads(sortie)
        return d.get("outil"), d.get("arguments", {}) or {}

    def _repli(self, regle) -> Tuple[Optional[str], Mapping]:
        """Clause A.3-3 : toute défaillance retombe sur un comportement ÉCRIT."""
        if regle.fallback in ("rien", "utilisateur"):
            return None, {}
        return regle.fallback, {}

    def _executer(self, action, arguments) -> Tuple[bool, str]:
        ok, resultat, _b = mm._issue_execution(
            self.hote.executer(action, arguments))
        return ok, resultat

    def _modele_compte(self):
        """Enveloppe le modèle pour compter les appels du moteur aussi."""
        pilote, modele = self, self.modele
        if modele is None:
            return None

        class _Compte:
            def appeler(self, systeme, prompt, **kw):
                pilote.appels += 1
                return modele.appeler(systeme, prompt, **kw)
        return _Compte()

    # -- petites choses ------------------------------------------------------
    def _cerveau(self) -> str:
        return str(self.hote.variables().get("cerveau", "") or "")

    def _sources(self) -> dict:
        p = dict(self.hote.poignees())
        p.setdefault("pieces", list(self.pieces.poignees()))
        return {k: list(v) for k, v in p.items()
                if k in ("pieces", "fichiers", "champs", "sujets",
                         "evenements", "elements", "blocs")}

    def _travail(self, ev) -> Optional[mf.Travail]:
        """L'événement mérite-t-il de descendre au principal ?"""
        if ev.type not in ("prompt_utilisateur",):
            return None
        texte = str(ev.charge.get("user_prompt", "") or "").strip()
        if not texte:
            return None
        note = ev.charge.get("note_processus", "")
        return mf.Travail(prompt=(f"{note}\n\n{texte}" if note else texte),
                          origine="routage",
                          pieces_integrees=self.pieces.en_attente())

    def couper(self, ident: str) -> bool:
        ex = self.processus_en_cours.get(ident)
        if ex is None:
            return False
        ex.suspendre()
        return True

    def etat(self) -> dict:
        return {"amont": len(self.file_evenements),
                "aval": self.file_travaux.profondeur(),
                "processus": sorted(self.processus_en_cours),
                "pieces": self.pieces.en_attente(),
                "appels": self.appels}
