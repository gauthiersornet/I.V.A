#!/usr/bin/env python3
"""Le connecteur COPILOT — un cerveau qui n'a pas d'appel de fonction. § 7.

Copilot ne sait pas appeler un outil. Il faut lui ÉCRIRE une consigne, puis
RELIRE ses réponses pour y trouver ce qui ressemble à un appel. Ce savoir-faire
est mutualisé (`core/outils/protocole_textuel.py`, § 7.2) ; ce fichier le
branche, et porte ce qui est propre à Copilot :

  • **le verrou de la session sans trace** (§ 7.3). Sur un poste hospitalier
    c'est la garantie qui compte le plus. Elle se MESURE dans une console qu'un
    tiers contrôle — d'où un fait déclaré, pas une promesse ;
  • **déclarer les outils coûte des TOURS.** Ce n'est pas un enregistrement,
    c'est une conversation : le catalogue part en messages, chacun un tour
    complet qui peut échouer. D'où `(ok, motif)` et non `None` (§ 7.1) ;
  • **les résultats se GROUPENT.** Un aller-retour coûte 11 à 16 secondes
    mesurées : grouper est le contrat, pas une optimisation ;
  • **l'`id` d'un appel vient d'ici.** Copilot écrit volontiers « 1 » pour tous
    les appels d'une salve, et l'on rendrait trois résultats à la même
    question.

Les GESTES dans la page sont dans `console.py` — ils ne se prouvent qu'en
séance réelle, contre une console qui change sans prévenir. Tout ce fichier-ci
se prouve au banc.
"""

from __future__ import annotations

import itertools
import logging
import threading
import time
from pathlib import Path
from typing import Iterator, Optional

from core import contrats as ct
from core.outils import protocole_textuel as pt
from core.voix import filtre_parole as fp

logger = logging.getLogger("mod.ai.copilot")

# Ce que Copilot n'accepte pas : une consigne système. Elle part donc en tête
# du PREMIER message, et une seule fois — la répéter à chaque tour consomme du
# contexte et finit par être ignorée.
LIBELLE_MODELE = "Modèle"
LIBELLE_VITESSE = "Mode de réponse"

# Combien de temps on laisse la console écrire avant de conclure qu'elle a
# fini. Mesuré : un tour va de 11 à 16 secondes, une réponse longue davantage.
DELAI_REPONSE_S = 180.0
PAS_S = 0.4
# Combien de scrutations sans rien avant de conclure que la console a fini.
# Trois : elle n'a pas toujours commencé quand on regarde la première fois, et
# conclure au premier tour prendrait un démarrage lent pour une absence de
# réponse.
GRACE = 3


class Mod(ct.ConnecteurIA):
    ID = "copilot"

    # Le banc remplace la console pour éprouver tout le reste sans ouvrir Edge.
    _CONSOLE = None

    def __init__(self, config, hote):
        super().__init__(config, hote)
        self.console = None
        self._ids = itertools.count(1)
        self._coupe = threading.Event()
        self._outils: list[dict] = []
        self._amorce = False
        # Combien de réponses la page portait AVANT notre message. Sans ce
        # compte, `_lire` relisait le dernier bloc — c'est-à-dire la réponse
        # PRÉCÉDENTE — et l'assistant reprononçait tout ce qu'il venait de dire
        # avant de répondre à la question posée. À chaque tour, et de plus en
        # plus long.
        self._reponses_avant = 0
        self._sans_trace = None
        self._motif_trace = "la console n'a pas été ouverte"

    @classmethod
    def schema_config(cls):
        return []          # le manifeste le porte — une seule source

    # ------------------------------------------------------------------
    def demarrer(self) -> tuple[bool, str]:
        fabrique = self.__class__._CONSOLE or _ouvrir_console
        try:
            self.console = fabrique(
                profil=self._profil(),
                compte=str(self.hote.reglage("compte", "") or ""),
                visible=bool(self.hote.reglage("fenetre", False)))
        except ImportError as e:
            return False, (f"playwright n'est pas installé ({e}) — la "
                           "dépendance est VÉRIFIÉE, jamais installée en "
                           "silence")
        except Exception as e:                                # noqa: BLE001
            return False, f"la console n'a pas pu s'ouvrir : {e}"

        ok, motif = self.console.ouvrir()
        if not ok:
            return False, motif
        dit = self._resoudre_compte()
        self._verrouiller_la_trace()
        return True, (f"{motif} — {dit}" if dit else motif)

    # ------------------------------------------------------------------
    # § 7.5 — QUI se connecte
    # ------------------------------------------------------------------
    def _resoudre_compte(self) -> str:
        """Choisit le compte : celui qui est réglé, ou celui qu'on DEMANDE.

        C'est la panne qu'on ne devine pas : la console s'ouvre, navigue, et
        reste plantée sur « Choisir un compte ». Il n'y a alors ni zone de
        saisie ni bouton de conversation temporaire — donc le verrou § 7.3
        désarme le canal, et l'on croit à une page changée ou à un connecteur
        cassé. Elle attendait seulement qu'on lui dise qui l'on est.

        La question se pose DANS l'application plutôt qu'en jetant une fenêtre
        Edge à la figure de quelqu'un : le réglage « fenêtre visible » ne parle
        que de VOIR le navigateur, jamais de le piloter à la main.

        **La comparaison ignore la CASSE.** Relevé sur la page : l'attribut
        `data-test-id` porte l'adresse en minuscules quand le texte affiché
        garde la sienne. Une égalité stricte refusait un réglage juste, et
        c'est le genre d'écart qu'on passe une heure à ne pas voir.

        **Et la réponse est RETENUE** (`maj_parametre`), sinon on la redemande
        à chaque démarrage — ce qui revient à ne l'avoir jamais demandée.

        Rend ce qu'il faut dire, ou "" quand il n'y avait rien à faire. Ne lève
        jamais : ne pas savoir choisir un compte n'est pas une raison de faire
        tomber le connecteur, l'utilisateur peut encore se connecter à la main.
        """
        voulu = str(self.hote.reglage("compte", "") or "").strip()
        try:
            comptes = self.console.attendre_les_comptes()
        except Exception as e:                                # noqa: BLE001
            self.hote.journal().debug("👤 relevé des comptes : %s", e)
            return ""
        if not comptes:
            # Pas de sélecteur : soit la session est déjà ouverte, soit nous
            # sommes ailleurs. Dans les deux cas il n'y a personne à choisir.
            return ""
        self.hote.journal().info("👤 sélecteur de compte détecté : %s",
                                 ", ".join(comptes))

        # UN COMPTE RÉGLÉ SERT VRAIMENT. Il était lu, passé à la console… et
        # rangé dans un attribut que personne ne relisait : le réglage
        # s'affichait, se sauvegardait, et la console restait plantée sur
        # « Choisir un compte » comme s'il était vide. Le renseigner n'évitait
        # même pas la question.
        if voulu:
            # LA CASSE NE COMPTE PAS, et ce n'est pas une politesse : relevé
            # sur la page, l'attribut `data-test-id` porte l'adresse EN
            # MINUSCULES quand le texte affiché garde la sienne
            # (« pnex0000@… » contre « PNex0000@… »). Comparer tel quel ne
            # trouvait rien, et l'on aurait accusé le réglage.
            trouve = next((c for c in comptes
                           if c.lower() == voulu.lower()), None)
            if trouve is None:
                return (f"« {voulu} » n'est pas proposé par la page, qui offre "
                        f"{', '.join(comptes)} — corrige le réglage, ou "
                        f"vide-le pour qu'on te repose la question")
            ok, dit = self.console.cliquer_compte(trouve)
            return dit
        # UN SEUL COMPTE PROPOSÉ ⇒ pas de question. Demander « lequel ? » quand
        # il n'y a qu'une réponse possible n'est pas une précaution, c'est un
        # clic imposé — et la seule chose qu'on apprendrait de la réponse, on
        # la sait déjà. On le retient quand même.
        choix = comptes[0] if len(comptes) == 1 else None
        if choix is None:
            # `arbitrer` rend L'OPTION CHOISIE, une chaîne — ou `None`, qui
            # veut dire interrompu ou expiré, jamais un choix par défaut.
            choix = self.hote.arbitrer(
                titre="Quel compte Microsoft 365 ?",
                message="La console attend de savoir avec quel compte ouvrir "
                        "la session. Elle le retiendra pour les prochaines "
                        "fois.",
                options=list(comptes), type="radio")
        # La comparaison est INSENSIBLE À LA CASSE ici aussi : `arbitrer` rend
        # l'option telle qu'on la lui a donnée, mais un jour quelqu'un
        # normalisera les options en passant, et une égalité stricte
        # refuserait alors le choix que l'utilisateur vient de faire.
        choix = next((c for c in comptes
                      if c.lower() == str(choix or "").strip().lower()), None)
        if not choix:
            # RENONCER EST UNE RÉPONSE. On n'en choisit pas un à sa place : se
            # connecter avec le mauvais compte sur un poste hospitalier ne se
            # défait pas d'un clic.
            return "aucun compte choisi — la console reste sur la connexion"
        ok, dit = self.console.cliquer_compte(choix)
        if not ok:
            return dit
        # Il est RETENU : au réglage ET dans le fichier, par le seul chemin
        # qu'un module a le droit d'emprunter (§ 6.4).
        self.hote.maj_parametre("compte", choix)
        return dit

    def _profil(self) -> Path:
        brut = str(self.hote.reglage("profil", "profils_navigateur/copilot"))
        p = Path(brut)
        return p if p.is_absolute() else (self.hote.workspace().parent / p)

    def fermer(self) -> None:
        self._coupe.set()
        # LA GARANTIE MEURT AVEC LA CONSOLE. Elle restait à sa dernière valeur :
        # une session refermée gardait « sans trace = vrai » mesuré sur une page
        # qui n'existe plus, et la suivante rouvrait son canal d'outils sur la
        # foi d'une mesure périmée (§ 7.3).
        self._sans_trace = None
        self._motif_trace = "la console a été refermée"
        console, self.console = self.console, None
        if console is not None:
            try:
                console.fermer()
            except Exception:                                 # noqa: BLE001
                pass

    def etat(self) -> dict:
        return {"ouverte": self.console is not None,
                "sans_trace": self._sans_trace,
                "outils": len(self._outils)}

    # ------------------------------------------------------------------
    # § 7.3 — le verrou
    # ------------------------------------------------------------------
    def _verrouiller_la_trace(self) -> None:
        """Bascule la conversation temporaire, et RETIENT le résultat.

        On le mesure une fois, à l'ouverture, et `garanties()` le rend. Le
        remesurer à chaque appel rouvrirait un menu dans la console pendant
        qu'on discute.
        """
        if not bool(self.hote.reglage("sans_trace_exige", True)):
            # L'utilisateur a décoché : on ne ment pas pour autant. « Non
            # exigé » n'est pas « garanti ».
            self._sans_trace, self._motif_trace = False, (
                "la conversation temporaire n'est pas exigée — les échanges "
                "restent dans l'historique M365")
            return
        try:
            ok, motif = self.console.conversation_temporaire(True)
        except Exception as e:                                # noqa: BLE001
            ok, motif = False, f"la bascule a échoué : {e}"
        self._sans_trace, self._motif_trace = bool(ok), motif
        if ok:
            logger.info("🔒 conversation temporaire active — %s", motif)
        else:
            logger.warning("🔒 conversation temporaire IMPOSSIBLE — %s", motif)

    def garanties(self) -> dict:
        """Un FAIT déclaré, pas une question posée (§ 7.3).

        Le corps en tire une conséquence qui ne se négocie pas : sans absence
        de trace, `declarer_outils()` n'est pas appelé, la passerelle est
        détruite, et le fil le dit. Ne pas envoyer le catalogue ne suffirait
        pas — une trame trouvée dans une réponse resterait exécutable.
        """
        return {"sans_trace": bool(self._sans_trace),
                "motif": self._motif_trace}

    def capacites_media(self) -> dict:
        """La console prend les images en mémoire, les fichiers par un chemin.

        « chemin » porte son avertissement (§ 7.4) : c'est le CONNECTEUR qui
        matérialise, au dernier moment, et le corps garde ses octets.
        """
        return {"texte": "natif", "image": "natif", "fichier": "chemin"}

    def limites(self) -> dict:
        return {"pieces_par_message":
                int(self.hote.reglage("pieces_par_message", 3) or 3)}

    # ------------------------------------------------------------------
    def declarer_outils(self, outils: list[dict]) -> tuple[bool, str]:
        """Une CONVERSATION, pas un enregistrement — et elle peut échouer."""
        if self.console is None:
            return False, "la console n'est pas ouverte"
        self._outils = list(outils or [])
        if not self._outils:
            # On ne marque PAS l'amorce : rien n'est parti, donc la consigne
            # de style n'est pas encore arrivée. La confondre avec « on a
            # appelé declarer_outils » faisait sauter la consigne du premier
            # vrai message — elle n'était alors envoyée JAMAIS, et l'agent
            # répondait en markdown à une chaîne vocale.
            return True, "aucun outil — conversation seule"
        try:
            self.console.envoyer(pt.consigne(self._outils))
            self._attendre_la_fin()
        except Exception as e:                                # noqa: BLE001
            # L'utilisateur croirait Copilot outillé alors qu'il n'a rien reçu.
            return False, f"le catalogue n'est pas passé : {e}"
        self._amorce = True
        return True, f"{len(self._outils)} outil(s) déclarés en {1} message"

    def envoyer(self, tour: ct.Tour) -> Iterator[ct.Evenement]:
        self._coupe.clear()
        if self.console is None:
            yield ct.Fin("la console n'est pas ouverte")
            return
        try:
            for piece in tour.pieces or ():
                self._joindre(piece)
            self._reponses_avant = self.console.compter_reponses()
            self.console.envoyer(_message(tour, amorce=self._amorce))
            # L'amorce ne vaut que si la consigne avait quelque chose à dire :
            # sans elle, le prochain tour doit encore pouvoir la porter.
            self._amorce = self._amorce or bool(tour.consigne_systeme)
        except Exception as e:                                # noqa: BLE001
            yield ct.Fin(f"le message n'est pas parti : {e}")
            return
        yield from self._lire()

    def repondre_outils(self, resultats) -> Iterator[ct.Evenement]:
        """Les résultats GROUPÉS — 11 à 16 s l'aller-retour, mesurés."""
        if self.console is None:
            yield ct.Fin("la console n'est pas ouverte")
            return
        borne = int(self.hote.reglage("pieces_par_message", 3) or 3)
        try:
            self._reponses_avant = self.console.compter_reponses()
            for message in pt.lot(list(resultats), max_par_message=borne):
                self.console.envoyer(message)
                if len(list(resultats)) > borne:
                    self._attendre_la_fin()
        except Exception as e:                                # noqa: BLE001
            yield ct.Fin(f"les résultats ne sont pas passés : {e}")
            return
        yield from self._lire()

    def coller_media(self, genre: str, octets: bytes,
                     nom: str) -> tuple[bool, str]:
        """Ni fichier écrit, ni presse-papier du poste touché (§ 7.4)."""
        if self.console is None:
            return False, "la console n'est pas ouverte"
        if genre != ct.IMAGE:
            return False, f"la console ne colle que des images, pas « {genre} »"
        try:
            return self.console.coller(octets, nom, "image/png")
        except Exception as e:                                # noqa: BLE001
            return False, f"le collage a échoué : {e}"

    def interrompre_tour(self) -> None:
        self._coupe.set()
        if self.console is not None:
            self.console.interrompre()

    def reconnecter(self) -> tuple[bool, str]:
        self.fermer()
        return self.demarrer()

    def rafraichir(self, cle: str):
        """Deux axes INDÉPENDANTS : l'un peut être introuvable sans faire
        perdre l'autre (§ 6.5). Et un relevé qui échoue s'ANNONCE."""
        if self.console is None:
            return None
        libelle = {"modele": LIBELLE_MODELE, "vitesse": LIBELLE_VITESSE
                   }.get(cle)
        if libelle is None:
            return None
        try:
            options = self.console.axes(libelle) or []
        except Exception as e:                                # noqa: BLE001
            logger.info("🧠 relevé de « %s » impossible : %s", cle, e)
            return [], ""
        courant = str(self.hote.reglage(cle, "") or "")
        return options, (courant if courant in options else
                         (options[0] if options else ""))

    # ------------------------------------------------------------------
    def _joindre(self, piece: ct.Piece) -> None:
        """La matérialisation est le DERNIER geste, et elle est à NOUS (§ 7.4).

        Le corps transporte des octets ; si notre transport exige un fichier,
        c'est nous qui l'écrivons — dans le volatil, jamais dans workspace.
        """
        if piece.genre == ct.IMAGE and piece.octets is not None:
            self.coller_media(ct.IMAGE, piece.octets, piece.nom or "image.png")
            return
        chemin = piece.chemin
        if chemin is None and piece.octets is not None:
            from core.volatil import deposer
            chemin = str(deposer(piece.octets, piece.nom or "piece",
                                 dossier=self.hote.volatil()))
        if chemin:
            self.console.joindre([chemin])

    def _lire(self) -> Iterator[ct.Evenement]:
        """Suit la RÉPONSE NEUVE au fil de l'eau, et en tire des événements.

        **On attend qu'un bloc de plus apparaisse.** `reponse()` rend le
        dernier bloc de la page — et tant que Copilot n'a pas commencé à
        écrire, ce dernier bloc est la réponse PRÉCÉDENTE. En repartant de
        `vu = ""` à chaque tour, on la trouvait « plus longue que rien », on la
        poussait au débit, et l'assistant reprononçait intégralement ce qu'il
        venait de dire, avant de répondre à la question posée. À chaque tour,
        et de plus en plus long.

        Deux gardes, parce que la première peut ne pas s'appliquer : si l'on
        sait compter les blocs, on attend le suivant ; sinon on part du texte
        DÉJÀ présent, ce qui protège du même défaut d'une autre manière.
        """
        debit = fp.Debit(pt.MARQUES)
        avant = self._reponses_avant
        # `None` = on n'a pas su compter. On se rabat alors sur le SECOND
        # garde-fou : partir du texte déjà présent, pour ne prononcer que ce
        # qui s'y ajoute. Moins sûr — la page peut remplacer le bloc au lieu
        # d'en ajouter un — mais infiniment mieux que tout redire.
        neuve = avant is None
        try:
            vu = (self.console.reponse() or "") if neuve else ""
        except Exception:                                     # noqa: BLE001
            vu = ""
        inactif = 0
        fin = time.monotonic() + DELAI_REPONSE_S
        while time.monotonic() < fin:
            if self._coupe.is_set():
                break
            try:
                if not neuve:
                    combien = self.console.compter_reponses()
                    if combien is None or combien <= avant:
                        # Rien de neuf : Copilot n'a pas encore ouvert la
                        # bouche. On ne lit surtout pas le bloc d'avant.
                        if not self.console.en_cours():
                            inactif += 1
                            if inactif >= GRACE:
                                break
                        time.sleep(PAS_S)
                        continue
                    neuve, inactif = True, 0
                texte = self.console.reponse() or ""
                encore = self.console.en_cours()
            except Exception as e:                            # noqa: BLE001
                yield ct.Fin(f"la console a lâché : {e}")
                return
            if len(texte) > len(vu):
                for phrase in debit.pousser(texte[len(vu):]):
                    yield ct.Parole(phrase)
                vu = texte
                inactif = 0
                time.sleep(PAS_S)
                continue
            if encore:
                inactif = 0
                time.sleep(PAS_S)
                continue
            # La console n'écrit pas et rien n'a bougé. On laisse UNE GRÂCE —
            # elle n'a pas toujours commencé quand on regarde la première fois
            # — puis on conclut. Attendre les trois minutes du délai parce que
            # la réponse est VIDE serait prendre un silence pour une panne :
            # une console qui ne génère plus ne dira rien de plus, et
            # l'orchestrateur a mieux à faire que de tenir un fil pendu.
            inactif += 1
            if inactif >= GRACE:
                break
            time.sleep(PAS_S)

        reste = debit.reste()
        if reste:
            yield ct.Parole(reste)

        appels, fautives = pt.appels(vu, lambda: next(self._ids))
        for t in fautives:
            # Ce qu'on n'a pas su lire se DIT, sinon Copilot croit que son
            # appel a eu lieu (invariant 4).
            logger.info("🧠 trame illisible : %s", t.erreur)
            try:
                self.console.envoyer(pt.erreur_texte(t))
            except Exception:                                 # noqa: BLE001
                pass
        for a in appels:
            yield a
        yield ct.Fin("interrompu" if self._coupe.is_set() else "")

    def _attendre_la_fin(self, delai: float = 60.0) -> None:
        fin = time.monotonic() + delai
        while time.monotonic() < fin:
            try:
                if not self.console.en_cours():
                    return
            except Exception:                                 # noqa: BLE001
                return
            time.sleep(PAS_S)


def _message(tour: ct.Tour, amorce: bool) -> str:
    """Le tour, en un message.

    Copilot n'accepte AUCUNE consigne système : elle part en tête du premier
    message, et une seule fois. La répéter à chaque tour consomme du contexte
    et finit par être ignorée — ce qui est pire que de ne pas l'envoyer, parce
    qu'on croit alors qu'elle s'applique.
    """
    morceaux = []
    if tour.consigne_systeme and not amorce:
        morceaux.append(tour.consigne_systeme)
    for p in tour.pieces or ():
        if p.genre == ct.TEXTE and p.texte:
            morceaux.append(f"{p.preambule or '[pièce]'}\n{p.texte}")
    if tour.texte:
        morceaux.append(tour.texte)
    return "\n\n".join(m for m in morceaux if m)


def _ouvrir_console(*, profil, compte, visible):
    from AIConnector.copilot.console import Console
    return Console(profil=profil, compte=compte, visible=visible)
