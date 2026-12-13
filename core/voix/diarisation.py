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
"""QUI PARLE — le suivi de locuteur, fenêtre par fenêtre. § 4.2.

Un embedding brut change d'avis à chaque fenêtre : le même locuteur ressort
« inconnu » une fois sur cinq, et deux personnes qui se répondent se
transforment en quatre. La reconnaissance seule ne suffit donc pas — il faut un
SUIVI, et il repose sur trois idées qui se compensent.

**① L'inertie.** Celui qui parle est le plus probable de continuer, et cette
prime DÉCROÎT avec le silence qui précède : au milieu d'une phrase elle est
pleine, après une pause elle s'estompe, après un long silence elle a disparu —
parce qu'un long silence est précisément le moment où quelqu'un d'autre prend
la parole. Une prime constante collerait le premier locuteur à tout l'échange.

**② La continuité d'échange.** Celui qui parlait au tour PRÉCÉDENT garde une
prime plus faible mais constante : une conversation change rarement de bouche
d'un énoncé à l'autre.

**③ Le vote.** En cas de doute on n'acte RIEN : il faut plusieurs fenêtres
concordantes pour changer de locuteur — sauf écart franc, où l'évidence
dispense du vote. Supposer QUELQU'UN D'AUTRE demande autant de preuves : une
voix inconnue le reste jusqu'à ce que plusieurs fenêtres le confirment.

Et une voix qui ne ressemble à personne n'est pas ignorée : elle reçoit une
identité PROVISOIRE qui la suit dans l'échange. Un nouvel arrivant participe
donc avant d'être enrôlé — et **il n'a aucun rôle**, donc aucune autorité : ce
que l'échelle des voix garantit déjà, mais qu'il vaut mieux dire ici aussi.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional, Sequence

from core.voix import moteurs as mt
from core.voix.bargein import similarite

logger = logging.getLogger("core.voix.diarisation")

# Le préfixe d'une identité provisoire. Il se voit : personne ne doit croire
# qu'« Inconnu 2 » est un nom enrôlé.
INCONNU = "Inconnu"

# L'ASSISTANT EST UN CANDIDAT COMME LES AUTRES. C'est le nom réservé sous
# lequel sa voix entre dans le contraste — le même que celui du carnet, pour
# qu'il n'y ait qu'un mot pour une chose.
#
# Il n'y était pas, et c'est toute l'histoire de ce défaut. `Carnet.charger`
# écarte les clés `__…` de `voix` : la voix de synthèse vivait donc à part,
# dans la référence d'écho du barge-in, et le contraste se jouait sur un
# ensemble de candidats dont l'assistant était ABSENT. Sa propre réponse
# revenait au micro, on la comparait à l'utilisateur — seul en lice — et on la
# lui attribuait avec tous ses droits. La réponse repartait au modèle comme une
# question, et l'agent s'écoutait lui-même.
#
# Une fois dans le lot, il n'y a plus rien de particulier à faire : s'il gagne
# le contraste, c'est nous, et l'on écarte. Le seuil d'inconnu (0,45) garde son
# métier — décider que RIEN ne ressemble — et ne s'en mêle pas.
ASSISTANT = "__assistant__"


def _entier(cfg, cle: str, defaut: int) -> int:
    try:
        return int(cfg.lire(f"core.{cle}", defaut))
    except (TypeError, ValueError):
        return defaut


def _decimal(cfg, cle: str, defaut: float) -> float:
    try:
        return float(cfg.lire(f"core.{cle}", defaut))
    except (TypeError, ValueError):
        return defaut


def _coche(cfg, cle: str, defaut: bool) -> bool:
    """Une case du corps. Illisible ⇒ le défaut, jamais une exception ici."""
    v = cfg.lire(f"core.{cle}", defaut)
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "vrai", "oui", "on")
    return bool(v)


@dataclass
class Voisin:
    """Une voix du segment : ses secondes à elle seule, et à qui elle ressemble.

    Un « voisin » est un locuteur LOCAL — celui que la segmentation a isolé
    dans ce segment-là. Il n'a pas encore de nom, et il peut très bien n'en
    jamais recevoir.
    """
    local: int = -1
    secondes: float = 0.0
    scores: dict = field(default_factory=dict)
    nom: Optional[str] = None
    ecart: float = 0.0
    # A-T-ON TRANCHÉ, OU CÉDÉ ? Un nom peut sortir d'un écart franc — on sait —
    # ou d'un départage faute de mieux — on ne sait pas, et l'appelant doit
    # pouvoir faire la différence.
    #
    # Je l'encodais dans le SIGNE de l'écart, et c'était deux choses sous un
    # même nom : personne ne lisait le signe, et un doute repartait comme une
    # certitude vers ce qui distribue des droits.
    doute: bool = False
    motif: str = ""

    @property
    def similarite(self) -> float:
        return self.scores.get(self.nom, -1.0) if self.nom else -1.0


@dataclass
class Attribution:
    """À qui l'on attribue cette fenêtre, et à quel point on y croit."""
    nom: Optional[str] = None
    similarite: float = -1.0
    provisoire: bool = False
    change: bool = False
    motif: str = ""
    # NOTRE PROPRE VOIX. Un drapeau et non un nom parmi les autres : l'appelant
    # doit pouvoir ÉCARTER sans risquer de confondre l'assistant avec un
    # locuteur muet, qui, lui, existe et a des droits.
    echo: bool = False


class Suivi:
    """Le locuteur courant, et ce qu'il faut pour en changer."""

    def __init__(self, cfg, *, empreinteur=None,
                 voix: Optional[Mapping[str, Sequence[float]]] = None,
                 generosites: Optional[Mapping[str, float]] = None,
                 assistant: Optional[Sequence[float]] = None,
                 source_assistant: Optional[Callable[[], Any]] = None,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self._empreinteur = empreinteur
        # Les vecteurs du carnet DU MICRO courant. Relus par l'appelant quand
        # le carnet change : les recopier ici les figerait au démarrage.
        self.voix = dict(voix or {})
        # {nom: générosité} — mesuré à l'enrôlement, relu du carnet. Ce qui
        # manque prend le repli déclaré : voir `generosite`.
        self.generosites = dict(generosites or {})
        # Et la NÔTRE, apprise depuis ce que le micro entend. Rangée à part de
        # `voix` parce qu'elle n'a pas de rôle et ne s'enrôle pas — mais elle
        # entre dans le CONTRASTE, à égalité avec les autres.
        self._assistant = (list(assistant) if assistant is not None
                           and len(assistant) else None)
        # UNE SOURCE PLUTÔT QU'UNE COPIE, quand l'appelant en tient une.
        #
        # C'est le défaut corrigé ici, et il coûtait cher. La voix de synthèse
        # s'apprend EN SÉANCE — au premier passage de l'assistant par le
        # haut-parleur, quand le carnet n'en a pas encore pour ce timbre. Elle
        # était alors posée dans l'écho, et l'écho seul : la copie prise ici au
        # démarrage restait `None` pour toute la session.
        #
        # Conséquence mesurée : l'assistant ne concourait pas dans le
        # classement, sa propre voix se raccrochait à l'humain le plus proche,
        # et l'application transcrivait puis ENVOYAIT AU MODÈLE ce qu'elle
        # venait de dire, au nom de l'utilisateur. Deux mémoires d'une même
        # voix finissent toujours par diverger ; on n'en garde donc qu'une, et
        # l'autre la consulte.
        self._source_assistant = source_assistant
        self._horloge = horloge
        self.journal = journal or logger
        self.courant: Optional[str] = None
        self.precedent: Optional[str] = None
        self._candidat: Optional[str] = None
        self._votes = 0
        self._inconnus = 0
        self._votes_inconnu = 0
        self._derniere_parole = 0.0

    # -- la voix de l'assistant ----------------------------------------------
    @property
    def assistant(self):
        """L'empreinte de notre propre voix — LUE, jamais recopiée.

        Quand une source est branchée, elle fait autorité et l'attribut local
        n'est qu'un repli pour qui construit un `Suivi` seul (les bancs).
        """
        if self._source_assistant is not None:
            v = self._source_assistant()
            if v is not None and len(v):
                return v
            # Une source qui ne sait pas encore ne doit pas EFFACER ce qu'on
            # nous avait donné au démarrage : le carnet en tient parfois une
            # que la séance n'a pas encore réapprise.
        return self._assistant

    @assistant.setter
    def assistant(self, vecteur) -> None:
        self._assistant = (list(vecteur) if vecteur is not None
                           and len(vecteur) else None)

    # -- les réglages --------------------------------------------------------
    @property
    def seuil(self) -> float:
        return _decimal(self.cfg, "user_similarity_min", 0.45)

    @property
    def inertie(self) -> float:
        return _decimal(self.cfg, "speaker_inertia", 0.12)

    @property
    def tau_s(self) -> float:
        return max(0.05, _decimal(self.cfg, "speaker_inertia_tau_s", 1.5))

    @property
    def continuite(self) -> float:
        return _decimal(self.cfg, "speaker_carryover", 0.10)

    @property
    def votes_requis(self) -> int:
        return max(1, _entier(self.cfg, "speaker_switch_votes", 2))

    @property
    def marge(self) -> float:
        return _decimal(self.cfg, "speaker_switch_margin", 0.10)

    @property
    def votes_inconnu_requis(self) -> int:
        return max(1, _entier(self.cfg, "new_voice_votes", 3))

    @property
    def seuil_inconnu(self) -> float:
        return _decimal(self.cfg, "new_voice_max_similarity", 0.15)

    @property
    def contraste_paire(self) -> float:
        """`α` — de combien on se contente de ce que la paire peut offrir.

        L'écart exigé vaut `(1 − sim(A,B)) / α`. À α = 1 on exige toute la
        séparation, ce qui ne conclut presque jamais ; plus α monte, plus on
        se contente d'une fraction. Deux : il faut la moitié de ce qui sépare
        les deux voix.
        """
        return max(0.1, _decimal(self.cfg, "speaker_pair_contrast", 2.0))

    @property
    def confiance_minimale(self) -> float:
        return min(1.0, max(0.0, _decimal(self.cfg, "segment_min_confidence",
                                          0.6)))

    # -- ÉLIRE LE LOCUTEUR D'UNE PHRASE ENTIÈRE ------------------------------
    def reference(self, nom: Optional[str]):
        """Le vecteur d'une voix — carnet ou assistant. `None` si inconnue."""
        if nom is None:
            return None
        if nom == ASSISTANT:
            return self.assistant
        return self.voix.get(nom)

    def score_inconnu(self, nom: Optional[str]) -> float:
        """Ce qu'un ÉTRANGER obtient contre cette voix-là.

        **L'inconnu n'a pas d'empreinte, mais il a un score attendu — et on
        l'avait déjà mesuré sans le voir.**

        Les similarités MUTUELLES du carnet sont des scores d'imposteur :
        `sim(A, B)` pour `A ≠ B`, c'est exactement « une autre personne, à
        travers cette chaîne de capture ». Le carnet porte donc, sans qu'on ait
        rien à enregistrer de plus, la mesure de ce à quoi ressemble un
        étranger.

        On prend le **maximum**, pas la moyenne, et c'est un choix de coût
        assumé : l'erreur chère est le FAUX ACCEPT — un passant qui reçoit les
        droits d'un habitué. On fait donc scorer l'inconnu haut, quitte à
        douter plus souvent.

        **Ce qui reste, et qu'aucune mesure ne réglera :** un étranger peut
        ressembler à A plus que quiconque du carnet. Résiduel assumé, borné par
        l'accumulation et par les rôles.

        **Carnet d'une seule voix** : aucune paire à mesurer, donc rien à
        déduire. On retombe sur `new_voice_max_similarity` — arbitraire assumée,
        et c'est son dernier emploi.

        **INTERDIT de raffiner ce score en gardant les vecteurs des voix
        rejetées.** Ce serait bâtir un modèle des gens qui passent — donc
        découvrir des identités que personne n'a consenti à donner (§ 11).
        """
        ref = self.reference(nom)
        if ref is None:
            return self.seuil_inconnu
        autres = [v for n, v in self.voix.items() if n != nom]
        if nom == ASSISTANT:
            autres = list(self.voix.values())
        elif self.assistant is not None:
            # La voix de synthèse compte comme « quelqu'un d'autre » : si elle
            # ressemble à A, un étranger le peut aussi.
            autres = autres + [self.assistant]

        # LE POOL D'IMPOSTEURS EXCLUT LES COLLISIONS DÉCLARÉES.
        #
        # Prendre le maximum de TOUTES les paires double-comptait un risque
        # déjà traité ailleurs. Une paire au-dessus de la générosité n'est pas
        # « un étranger typique » : c'est une COLLISION, elle a son propre duel
        # (§ règle de paire) et son résiduel est déjà déclaré par le carnet.
        #
        # L'importer dans le modèle de l'étranger rendait la chose incohérente :
        # distinguer A d'un étranger ABSTRAIT devenait plus dur que le
        # distinguer du B CONCRET qui lui ressemble le plus. Deux jumeaux au
        # carnet ne rendent pas tous les passants semblables à A.
        #
        # La frontière du pool est donc `s_gen` — dérivée, pas réglée.
        gen = self.generosite(nom)
        pool = [s for s in (similarite(ref, v) for v in autres)
                if 0.0 <= s < gen]
        if not pool:
            # Pool vide — carnet d'une seule voix, ou carnet jumeau dont toutes
            # les paires sont des collisions. Rien à déduire : on retombe sur
            # la constante, arbitraire assumée, et c'est son dernier emploi.
            return self.seuil_inconnu
        return max(pool)

    def generosite(self, nom: Optional[str]) -> float:
        """Ce que cette voix DÉLIVRE contre sa propre référence.

        Mesurée à l'enrôlement sur les sous-fenêtres de l'audio (décile bas),
        et rangée au carnet comme un simple scalaire.

        **Sans elle, la barre de l'inconnu était placée sur une échelle
        imaginaire.** On la calculait à mi-chemin de 1, comme si une voix
        authentique tendait vers 1 — alors qu'à travers une vraie chaîne de
        capture elle vit plutôt entre 0,5 et 0,75. La barre devenait
        inatteignable, et le système muet.

        **Trois origines, et l'ordre compte** — c'est l'échelle du projet :
        mesuré, puis dérivé, puis arbitraire.

        1. **MESURÉE** pour cette voix-là, à son enrôlement. Rien ne vaut mieux.
        2. **EXTRAPOLÉE** des autres voix du MÊME carnet, quand celle-ci n'a
           pas été mesurée. C'est légitime, et pas un pis-aller déguisé : la
           moitié de ce que mesure `s_gen` est la CHAÎNE — le micro, la pièce,
           la distance — et ces voix-là la partagent. Ce qui reste d'individuel
           est la stabilité du timbre. Une moyenne prise sur la même chaîne
           vaut donc bien mieux qu'une constante posée à l'aveugle.
        3. **DÉCLARÉE**, faute de la moindre mesure sur ce carnet. Arbitraire
           assumée, et c'est son dernier emploi.

        Le carnet dit laquelle s'applique (`inspecter_carnet.py`), parce qu'une
        valeur extrapolée ne doit jamais passer pour une valeur mesurée.
        """
        table = getattr(self, "generosites", None) or {}
        valeur = table.get(nom)
        if valeur is not None and 0.0 < float(valeur) <= 1.0:
            return float(valeur)
        mesurees = [float(v) for v in table.values() if 0.0 < float(v) <= 1.0]
        if mesurees:
            return sum(mesurees) / len(mesurees)
        return _decimal(self.cfg, "generosite_defaut", 0.65)

    def bat_l_inconnu(self, nom: Optional[str], score: float) -> bool:
        """Cette voix devance-t-elle l'INCONNU d'assez loin ?

        Même forme que le duel entre deux voix du carnet — l'inconnu concourt
        sans privilège ni handicap — mais sur la BONNE ÉCHELLE :

            gain  = sim(nom, V) − s_unk(nom)
            exigé = (s_gen(nom) − s_unk(nom)) / α

        soit une barre à mi-chemin entre ce qu'un étranger obtient et ce que la
        personne délivre vraiment.

        **Le duel de paire échappait à ce piège**, et c'est ce qui l'a masqué :
        il compare deux mesures sur le MÊME extrait, donc le bruit commun
        s'annule et le niveau absolu ne compte pas. Ici on compare une mesure à
        une constante — le niveau compte, et l'ignorer plaçait la barre à
        mi-chemin de 1.
        """
        s_unk = max(0.0, min(1.0, self.score_inconnu(nom)))
        s_gen = max(0.0, min(1.0, self.generosite(nom)))
        alpha = max(0.1, self.contraste_paire)
        if s_gen <= s_unk:
            # La personne délivre moins qu'un étranger n'obtient : plus rien ne
            # les sépare. On ne nomme pas — et c'est le carnet, pas un
            # coefficient, qui doit dire pourquoi (`Carnet.voisine`).
            return False
        return (score - s_unk) + 1e-9 >= (s_gen - s_unk) / alpha

    def marge_entre(self, a: Optional[str], b: Optional[str]) -> float:
        """L'écart qu'il FAUT entre deux voix pour qu'il veuille dire quelque
        chose. Il dépend de la PAIRE, jamais de la seule échelle.

            séparation(A, B) = 1 − sim(A, B)
            écart exigé      = séparation(A, B) / α

        **La marge est proportionnelle à CE QUE LA PAIRE PEUT PRODUIRE**, et
        c'est la seule forme qui tienne. J'avais écrit l'inverse — exiger
        d'autant plus que deux voix se ressemblent — au motif qu'un petit écart
        y est du bruit. C'est vrai, et c'est sans issue : entre deux voix quasi
        identiques, aucun grand écart n'est ATTEIGNABLE. En exiger un ne rend
        pas le système plus sûr, il l'empêche de conclure.

        Le raisonnement juste est celui du signal disponible :

        • deux voix que tout sépare peuvent produire un écart franc — l'exiger
          ne coûte rien et écarte le bruit d'autant mieux ;
        • deux voix proches n'en produiront jamais — on demande alors le peu
          qu'elles offrent, en espérant que le bruit soit plus faible encore.

        Le risque résiduel entre voix proches n'est donc pas un défaut à
        corriger : c'est **la limite du système**. Elle ne se règle pas par un
        coefficient, elle se DIT — `Carnet.voisine()` marque les voix qu'on
        confondra, et celui qui tient le carnet arbitre ce qu'il accepte quand
        la confusion arrive.

        Exemple de référence : `sim(A,B) = 0,40` ⇒ séparation 0,60 ⇒ exigé
        0,30. Un échantillon à `sim(A,V)=0,40` et `sim(B,V)=0,60` n'offre que
        0,20 : c'est un DOUTE, malgré l'avance de B.
        """
        ra, rb = self.reference(a), self.reference(b)
        alpha = max(0.1, self.contraste_paire)
        # L'ÉCHELLE EST CELLE QU'ON MESURE, PAS CELLE QU'ON IMAGINE.
        #
        # `1 − sim` vaut 1 quand deux voix sont orthogonales. Mais UNE VOIX NE
        # MARQUE JAMAIS 1 CONTRE SA PROPRE RÉFÉRENCE : la générosité mesurée de
        # Gauthier est de 0,59. Le haut de l'échelle utilisable, c'est elle —
        # pas l'unité.
        #
        # Sans ce facteur, la marge se calcule sur une amplitude que le système
        # ne peut pas produire. Mesuré en séance, et deux fois dans le même
        # tour :
        #
        #   sim(__assistant__, Lucas) ≈ 0,02  ⇒  séparation 0,98
        #   écart exigé = 0,98 / 2            =  0,49
        #   observé : __assistant__ 0,52 contre Lucas 0,09  ⇒  0,43
        #   → « trop proches pour trancher », et rien n'est attribué.
        #
        # 0,43 d'écart entre 0,52 et 0,09 n'est pas une hésitation, c'est un
        # verdict. On exigeait 0,49 sur une amplitude utile de 0,59 — soit
        # 83 % de tout ce que la mesure sait rendre, ce qu'aucune paire ne
        # franchit. La règle du contraste était juste ; c'est sa RÈGLE À
        # MESURER qui était fausse.
        #
        # `bat_l_inconnu` raisonnait déjà sur la générosité. Les deux décisions
        # se prenaient donc sur deux échelles différentes, et une seule était
        # celle du réel.
        #
        # LA PLUS PETITE DES DEUX, parce qu'une paire ne produit que ce que la
        # plus avare de ses voix délivre.
        portee = min(self.generosite(a), self.generosite(b))
        if ra is None or rb is None:
            # Rien à quoi comparer : on exige le maximum, faute de savoir de
            # quoi cette paire est capable. C'est un chemin défensif — les
            # appelants ne demandent la marge que d'un vrai couple.
            return portee / alpha
        separation = 1.0 - max(0.0, min(1.0, similarite(ra, rb)))
        return portee * separation / alpha

    def doute_entre(self, gain: float, a: Optional[str],
                    b: Optional[str]) -> bool:
        """L'écart observé est-il trop mince pour départager A et B ?

        **Une seule porte pour cette question**, parce qu'elle se pose à trois
        endroits et qu'elle doit y répondre pareil.

        La comparaison porte une tolérance minuscule, et elle n'est pas
        cosmétique : les scores viennent de soustractions de flottants, et
        `0,70 − 0,40` vaut `0,299999999999999_93` là où `0,65 − 0,35` vaut
        `0,300000000000000_04`. Deux gains identiques sur le papier tombaient
        de part et d'autre de la même exigence — l'un tranchait, l'autre
        doutait. Sur une frontière, c'est le pire endroit où laisser décider
        le dernier bit.
        """
        return gain + 1e-9 < self.marge_entre(a, b)

    def nommer(self, vecteur, *, pendant_tts: bool = False,
               sans_assistant: bool = False) -> Voisin:
        """Met un nom sur une voix du segment. **Sans aucun effet de bord.**

        On ne passe surtout pas par `fenetre()` : elle tient des votes, une
        inertie et un locuteur courant, faits pour un flux temps réel. Nommer
        une voix déjà isolée par la segmentation est une autre question, et la
        mêler à l'état du suivi ferait basculer le locuteur de la CONVERSATION
        au rythme des voix de passage.

        Le contraste se joue contre le carnet ET contre l'assistant — absent du
        lot, il ressemblerait forcément à quelqu'un du carnet, et sa réponse
        repartirait au modèle sous le nom de cette personne.

        `sans_assistant` : l'assistant NE CONCOURT PAS, parce que sa voix ne
        PEUT PAS être dans ce son — sortie au casque, ou synthèse muette
        pendant toute la capture. Le laisser au tournoi dans ces cas-là, c'est
        offrir à l'écho une chance de gagner une phrase où il n'était pas : la
        parole de l'utilisateur partait alors à la corbeille sous le motif
        « c'était ma propre voix ». C'est l'appelant qui sait si l'écho est
        possible ; ici on ne fait qu'obéir.
        """
        v = Voisin()
        if vecteur is None:
            return v
        v.scores = {n: similarite(vecteur, r) for n, r in self.voix.items()}
        if self.assistant is not None and not sans_assistant:
            v.scores[ASSISTANT] = similarite(vecteur, self.assistant)
        if not v.scores:
            return v
        classes = sorted(v.scores, key=lambda n: v.scores[n], reverse=True)
        chef = classes[0]
        second = classes[1] if len(classes) > 1 else None
        v.ecart = v.scores[chef] - (v.scores[second] if second else 0.0)

        # L'INCONNU CONCOURT — comme un candidat, plus comme un seuil.
        #
        # C'était un plancher absolu : « sous 0,15, personne de connu ne
        # ressemble ». Un chiffre qui ne savait rien de CE carnet-là, et qui se
        # trompait donc dans les deux sens — trop bas pour un carnet de voix
        # proches, trop haut pour des timbres que tout sépare.
        #
        # L'inconnu a pourtant un score attendu, et il était déjà mesuré : les
        # ressemblances MUTUELLES du carnet sont des scores d'imposteur (voir
        # `score_inconnu`). Il entre donc au tournoi avec la même règle que les
        # autres — le meneur doit le battre d'un écart proportionnel à ce qui
        # les sépare.
        #
        # Sur un poste en open space, c'est le duel qui compte le plus : la
        # plupart des voix entendues ne sont dans aucun carnet.
        if not self.bat_l_inconnu(chef, v.scores[chef]):
            # PERSONNE DE CONNU NE DEVANCE ASSEZ L'INCONNU. On ne nomme pas.
            return v

        # LE DURCISSEMENT PENDANT LA LECTURE reste, et pour la même raison :
        # ce que le micro capte alors porte notre voix en plus de celle qu'on
        # mesure. Traiter un signal mêlé et un signal propre à l'identique,
        # c'est accorder au bruit la valeur d'une mesure.
        if pendant_tts and chef != ASSISTANT:
            durci = max(1.0, _decimal(self.cfg, "echo_durcissement", 1.3))
            if v.scores[chef] < self.seuil_inconnu * durci:
                return v
        v.nom = chef
        # LA MARGE DÉPEND DE LA PAIRE, et c'est la CONTINUITÉ qui départage
        # quand elle manque. Entre deux voix déjà proches l'une de l'autre,
        # l'écart qui les sépare veut dire moins ; l'exiger à l'identique
        # reviendrait à trancher au bruit entre deux personnes qu'on risque
        # justement de confondre.
        #
        # Alors on ne tire pas à pile ou face : de deux candidats qu'on ne sait
        # pas séparer, celui qui MENAIT déjà la conversation est le plus
        # probable. C'est la seule information qui reste quand l'acoustique
        # n'en donne plus, et elle ne coûte rien.
        if second is not None and self.doute_entre(v.ecart, chef, second):
            if self.courant in (chef, second):
                # LA CONTINUITÉ TRANCHE, et c'est une vraie décision : de deux
                # candidats qu'on ne sait pas séparer, celui qui menait déjà la
                # conversation est le plus probable.
                v.nom = self.courant
                v.motif = (f"{chef} et {second} trop proches ({v.ecart:+.2f}) "
                           f"— {self.courant} menait, on lui laisse la parole")
            else:
                # PERSONNE NE MENAIT : le doute reste entier. Le nom qu'on
                # laisse est INDICATIF — il dit qui était devant, pas qui
                # parle — et `doute` interdit de s'en servir pour accorder
                # quoi que ce soit.
                v.doute = True
                v.motif = (f"{chef} ({v.scores[chef]:.2f}) et {second} "
                           f"({v.scores[second]:.2f}) trop proches pour "
                           f"trancher")
        return v

    # -- LES TROIS CASES DE « QUI PARLE », qui n'étaient lues par personne ----
    #
    # Déclarées au schéma, collectées, écrites dans le fichier — et sans le
    # moindre lecteur. On les cochait, on les décochait, et rien ne changeait :
    # « Accueillir une voix nouvelle » décoché fabriquait quand même des
    # « Inconnu 1 », et « Reconnaître les voix » décoché reconnaissait toujours.
    # C'est la troisième forme du défaut qui a coûté des semaines à ce projet —
    # « déclaré ⇒ collecté » était vrai, « collecté ⇒ LU » ne l'était pas.
    @property
    def reconnait(self) -> bool:
        """« Reconnaître les voix ». Décochée, on présume un seul utilisateur."""
        return _coche(self.cfg, "use_speaker_gate", True)

    @property
    def distingue(self) -> bool:
        """« Distinguer qui parle ». Décochée, le locuteur ne change plus en
        cours de séance : on a dit qu'il n'y en avait qu'un."""
        return _coche(self.cfg, "diarize", True)

    @property
    def accueille(self) -> bool:
        """« Accueillir une voix nouvelle ». Décochée, on n'INVENTE pas de
        locuteur : une fenêtre qu'on ne sait pas attribuer reste au locuteur
        courant, au lieu de devenir « Inconnu 1 »."""
        return _coche(self.cfg, "auto_detect_speakers", False)

    # -- les primes ----------------------------------------------------------
    def prime(self, nom: Optional[str], silence_s: float) -> float:
        """L'avantage donné à un nom, au vu de ce qui vient de se passer."""
        if nom is None:
            return 0.0
        p = 0.0
        if nom == self.courant:
            # DÉCROISSANTE avec le silence : au milieu d'une phrase elle est
            # pleine, après un long silence elle a disparu — parce qu'un long
            # silence est précisément le moment où quelqu'un d'autre prend la
            # parole.
            p += self.inertie * math.exp(-max(0.0, silence_s) / self.tau_s)
        if nom == self.precedent:
            p += self.continuite
        return p

    # -- le cœur -------------------------------------------------------------
    def fenetre(self, audio, *, silence_s: float = 0.0,
                sans_assistant: bool = False) -> Attribution:
        """Attribue une fenêtre de parole. Ne lève jamais.

        `sans_assistant` : voir `nommer` — l'écho est impossible dans ce son,
        l'assistant ne concourt donc pas.
        """
        try:
            return self._fenetre(audio, silence_s, sans_assistant)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🗣 attribution impossible : %s", e)
            return Attribution(nom=self.courant, motif="panne")

    def _fenetre(self, audio, silence_s: float,
                 sans_assistant: bool = False) -> Attribution:
        if self._empreinteur is None:
            return Attribution(nom=self.courant, motif="aucun modèle")
        v = self._empreinteur.empreinte(audio)
        if v is None:
            # Trop court, ou le modèle n'a pas su. On GARDE le locuteur
            # courant : changer sur une non-mesure serait pire que ne rien
            # faire.
            return Attribution(nom=self.courant, motif="empreinte indisponible")

        scores = {nom: similarite(v, ref) for nom, ref in self.voix.items()}
        # L'ASSISTANT CONCOURT. Aucune prime pour lui : l'inertie et la
        # continuité récompensent celui qui MÈNE la conversation, et lui ne la
        # mène pas — la lui donner ferait gagner l'écho sur le locuteur qui
        # vient de parler par-dessus.
        if self.assistant is not None and not sans_assistant:
            scores[ASSISTANT] = similarite(v, self.assistant)
        primes = {nom: self.prime(nom, silence_s) for nom in scores}
        primes[ASSISTANT] = 0.0
        classes = sorted(scores, key=lambda n: scores[n] + primes[n],
                         reverse=True)
        meilleur = classes[0] if classes else None
        note = (scores[meilleur] + primes[meilleur]) if meilleur else -1.0

        if meilleur == ASSISTANT:
            # C'EST NOUS, et il n'y a rien de plus à décider : notre voix
            # ressemble plus à notre voix qu'à celle de quiconque. Aucun seuil
            # n'entre ici — `user_similarity_min` sert à dire que RIEN ne
            # ressemble, ce qui n'est justement pas le cas.
            #
            # On ne touche NI au locuteur courant NI aux votes : notre écho
            # n'est pas un tour de parole, et le laisser bousculer le suivi
            # ferait perdre le fil de qui parlait avant qu'on réponde.
            return Attribution(nom=None, echo=True, similarite=scores[meilleur],
                               motif="notre propre voix")

        # ON RACCROCHE À LA PLUS PROCHE — la reconnaissance se fait PAR
        # CONTRASTE, et le seul seuil qui refuse est celui de CRÉATION d'une
        # voix. L'archive l'écrivait dans son propre libellé : « en dessous =
        # NOUVELLE voix (sinon on raccroche au plus proche) », et
        # `new_voice_max_similarity` vaut 0,15 quand `user_similarity_min`
        # vaut 0,45.
        #
        # J'avais porté `note < self.seuil` — 0,45 — comme porte d'entrée. Tout
        # ce qui tombait entre 0,15 et 0,45 devenait donc « Inconnu 1 », c'est-
        # à-dire une voix sans aucun droit : la personne enrôlée au carnet, un
        # peu fatiguée ou un peu loin du micro, se voyait refuser la parole par
        # sa propre application. Une même personne varie beaucoup — intonation,
        # distance, fatigue — et elle ne doit pas se dédoubler.
        if meilleur is None or note < self.seuil_inconnu:
            return self._personne(scores)

        # Sous `user_similarity_min`, on attribue QUAND MÊME, et on le DIT :
        # c'est un signe qu'il faudrait réenrôler, pas un motif de refus.
        atypique = ("" if scores[meilleur] >= self.seuil
                    else f"voix atypique ({scores[meilleur]:.2f} < "
                         f"{self.seuil:.2f}) — rattachée à {meilleur}")
        if atypique:
            self.journal.info("🗣 %s", atypique)

        self._votes_inconnu = 0
        if not self.distingue and self.courant is not None:
            # « Distinguer qui parle » décoché : on a dit qu'il n'y avait qu'un
            # locuteur. Basculer quand même ferait mentir la case, et la
            # personne qui l'a décochée verrait son nom changer en séance.
            return Attribution(nom=self.courant,
                               similarite=scores.get(self.courant, -1.0),
                               motif="un seul locuteur (case décochée)")
        if meilleur == self.courant or self.courant is None:
            self._candidat, self._votes = None, 0
            change = self.courant is None
            self.courant = meilleur
            return Attribution(nom=meilleur, similarite=scores[meilleur],
                               change=change, motif=atypique)

        # Un CHALLENGER. Écart franc ⇒ on bascule ; sinon il faut confirmer.
        ecart = note - (scores.get(self.courant, -1.0)
                        + primes.get(self.courant, 0.0))
        if self._candidat != meilleur:
            self._candidat, self._votes = meilleur, 0
        self._votes += 1
        if ecart >= self.marge or self._votes >= self.votes_requis:
            self.precedent, self.courant = self.courant, meilleur
            self._candidat, self._votes = None, 0
            self.journal.info("🗣 changement de locuteur : %s (écart %+.2f)",
                              meilleur, ecart)
            return Attribution(nom=meilleur, similarite=scores[meilleur],
                               change=True)
        return Attribution(nom=self.courant, similarite=scores.get(
            self.courant, -1.0), motif=f"doute ({meilleur}, écart {ecart:+.2f})")

    def _personne(self, scores: dict) -> Attribution:
        """RIEN de connu ne ressemble, même de loin.

        On n'arrive ici qu'en dessous de `new_voice_max_similarity` : au-dessus,
        on raccroche à la voix la plus proche. Déclarer une voix inédite est la
        décision la plus lourde de ce fichier — elle prive quelqu'un de la
        parole tant qu'il n'est pas enrôlé — et elle demande donc autant de
        preuves que de changer de locuteur connu, sur PLUSIEURS fenêtres
        d'affilée. Une seule fenêtre bruitée ne doit jamais inventer quelqu'un.
        """
        meilleur = max(scores.values(), default=-1.0)
        if not self.accueille:
            # ON N'INVENTE PAS DE LOCUTEUR. La case dit « accueillir une voix
            # nouvelle » : décochée, une fenêtre qu'on ne sait pas attribuer
            # reste au locuteur courant plutôt que de devenir « Inconnu 1 » —
            # ce que l'application faisait quand même, case décochée.
            self._votes_inconnu = 0
            return Attribution(nom=self.courant, similarite=meilleur,
                               motif="voix non reconnue — l'accueil des voix "
                                     "nouvelles est décoché")
        if meilleur > self.seuil_inconnu:
            # LE FILET, et il ne devrait presque jamais servir : `_fenetre`
            # juge sur le score PRIMÉ du meilleur, ici on regarde le score BRUT
            # le plus haut, toutes voix confondues. Une voix sans prime peut
            # dépasser 0,15 quand le favori primé n'y arrive pas. Trop proche
            # de quelqu'un pour être un nouveau : on n'acte rien.
            self._votes_inconnu = 0
            return Attribution(nom=self.courant, similarite=meilleur,
                               motif="trop incertain")
        self._votes_inconnu += 1
        if self._votes_inconnu < self.votes_inconnu_requis:
            return Attribution(nom=self.courant,
                               motif=f"peut-être quelqu'un d'autre "
                                     f"({self._votes_inconnu}/"
                                     f"{self.votes_inconnu_requis})")
        self._votes_inconnu = 0
        self._inconnus += 1
        nom = f"{INCONNU} {self._inconnus}"
        self.precedent, self.courant = self.courant, nom
        self.journal.info("🗣 une voix inconnue prend la parole : %s — elle "
                          "n'a AUCUN rôle tant qu'elle n'est pas enrôlée", nom)
        return Attribution(nom=nom, provisoire=True, change=True)

    # -- l'échange -----------------------------------------------------------
    def ouvrir_tour(self) -> None:
        """Un tour se termine : le courant devient le précédent.

        C'est ce qui donne son sens à la prime de continuité — sans ce
        passage, « précédent » désignerait toujours le même et la prime ne
        suivrait pas la conversation.
        """
        if self.courant is not None:
            self.precedent = self.courant
        self._candidat, self._votes, self._votes_inconnu = None, 0, 0

    def oublier(self) -> None:
        """Remise à zéro complète — changement de micro, ou de carnet."""
        self.courant = self.precedent = self._candidat = None
        self._votes = self._votes_inconnu = self._inconnus = 0


__all__ = ["Suivi", "Attribution", "INCONNU", "ASSISTANT"]
