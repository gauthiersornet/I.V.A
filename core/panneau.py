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
"""Ce que l'interface doit MONTRER — dérivé, jamais écrit à la main. § 8.4, § 11.2.

L'interface Tk ne garde que le RENDU. Ce fichier calcule ce qu'elle rend, et il
le calcule à partir des seules sources qui font foi : le manifeste des modules,
leur `schema_config()`, le schéma du corps, et la configuration.

**Pourquoi ce détour plutôt que des widgets écrits à la main.** Le défaut
historique du projet tient en une phrase : un réglage déclaré à l'écran et
jamais collecté marchait en séance et mourait au redémarrage. Il a rendu la
validation vocale inatteignable pendant des semaines. Tant que l'écran est
écrit d'un côté et la collecte de l'autre, rien n'empêche les deux de diverger.
Ici, **les deux sortent de la même liste**, et l'invariant 1 du § 11.2 devient
structurel au lieu d'être une garde qu'on ajoute après coup.

Trois règles de dérivation, et chacune a son piège :

  • **une ligne d'autorisation par DROIT**, lus au manifeste — donc lisibles
    sans exécuter le mod (Règle 2) ;
  • **une ligne de politique par GENRE que ce mod PRODUIT RÉELLEMENT.**
    Proposer une politique d'image à qui n'en produit jamais serait un réglage
    qui ne peut pas se déclencher, donc une protection imaginaire
    (invariant 7) ;
  • **le corps déclare comme un mod.** `SCHEMA_CORPS` a la même forme qu'un
    `schema_config()`, et passe par le même code. Sans cela, `core.*` — l'espace
    où le défaut a eu lieu — serait le seul sans garde possible.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

from core import contrats as ct
from core import config as cf
from core import racine as rc
from core.manifeste import Droit

logger = logging.getLogger("core.panneau")

PERIPHERIQUES, POSTE, AGENTIQUE, MODELE = (cf.PERIPHERIQUES, cf.POSTE,
                                           cf.AGENTIQUE, cf.MODELE)

# L'ordre des onglets. Ce qu'on règle une fois — le micro — avant ce qu'on
# relit souvent, et les mods en dernier : ils n'existent pas toujours.
_RANG_ONGLET = {PERIPHERIQUES: 0, POSTE: 1, AGENTIQUE: 2, MODELE: 3}


@dataclass
class Champ:
    """Un réglage à rendre. Sa VALEUR est celle qui est écrite, pas un défaut
    supposé — sinon l'écran montrerait autre chose que le fichier."""
    cle: str
    type: str
    libelle: str
    valeur: Any = None
    options: list = field(default_factory=list)
    aide: str = ""
    regime: str = cf.REDEMARRAGE
    dynamique: bool = False
    attente: str = ""
    chemin: str = ""            # où l'écrire — calculé, jamais saisi
    # La DISPOSITION, déclarée avec le réglage. Ce n'est pas de la décoration :
    # seul celui qui écrit le champ sait si sa valeur tient dans une case ou
    # si c'est un nom d'appareil de cent caractères.
    large: bool = False
    mini: float = 0.0
    maxi: float = 1.0
    # Ce réglage désigne-t-il quelque chose qu'on peut ESSAYER sur-le-champ ?
    # Déclaré au champ, pas deviné au rendu : l'écran n'a pas à connaître la
    # liste des clés qui parlent à une carte son.
    essayable: bool = False
    # LA TABLE QUI ÉDITE LE CONTENU D'UN FICHIER dit LEQUEL — la clé de
    # configuration qui porte son chemin.
    #
    # C'est le coffre qui l'a imposé, et le défaut était rapporté en séance :
    # « si le fichier n'existe pas, je n'ai aucun moyen de cliquer un bouton
    # pour le créer ». Le geste EXISTAIT — il est derrière « Régler… », qui
    # propose de créer le coffre avant de l'ouvrir — mais rien à l'écran ne le
    # disait : « Régler… » se lit comme « éditer les comptes », pas comme
    # « fabriquer le coffre ». Un geste qu'on ne devine pas est un geste absent.
    fichier: str = ""
    # Ce que le BOUTON doit dire. Vide = le libellé ordinaire. Il change quand
    # le fichier n'est pas encore là : on ne règle pas ce qui n'existe pas.
    action: str = ""
    # LA VALEUR RÉGLÉE N'EST NULLE PART SUR LE DISQUE. Elle reste affichée — la
    # retirer serait la perdre — mais un déroulé FERMÉ montre alors un modèle
    # qui n'existe pas, exactement comme s'il était en place. L'écran doit le
    # marquer À CÔTÉ de la valeur : l'aide, sous le champ, ne saute pas aux
    # yeux de qui regarde la ligne. Posé par `dire_si_introuvable`.
    absent: bool = False
    # LA CASE EST GRISÉE PARCE QUE LE CERVEAU ACTIF NE SAIT PAS LE FAIRE.
    #
    # Ce n'est pas « absent du poste » : le réglage est parfaitement valable,
    # il garde sa valeur enregistrée, et il redeviendra réglable au prochain
    # changement de cerveau. Ce qu'il faut dire, c'est POURQUOI — une case
    # grisée sans motif est un bouton qui ne répond pas (§ 1 de `fenetre.py`).
    # Posé par `griser_sans_capacite`.
    grise: bool = False
    motif_grise: str = ""
    # LES CHOIX D'UN CHAMP DYNAMIQUE SANS SON MODULE. Un choix « dynamique »
    # se relève chez le module — qui n'existe pas avant le ▶ : l'onglet
    # n'offrait alors RIEN, pas même « aucun ». Rapporté : « je ne peux même
    # pas demander à ma liste de revenir sur de la discussion sans assistant
    # avant de lancer la session ». Le manifeste déclare donc ce qui se sait
    # sans lui : `options_fixes` (toujours là) et `options_depuis` (la clé
    # voisine qui retient le dernier relevé, séparé par « ; »).
    options_fixes: list = field(default_factory=list)
    options_depuis: str = ""

    @property
    def a_creer(self) -> bool:
        """Sa table est adossée à un fichier qui n'existe pas encore."""
        return bool(self.fichier) and bool(self.action)

    @property
    def secret(self) -> bool:
        return self.type == "secret"

    @property
    def structure(self) -> bool:
        """Une TABLE imbriquée — elle ne se saisit pas dans une ligne.

        `core.presse` (deux axes par genre) et `core.validations` (deux axes,
        quatre modes) sont des tables. Les rendre par un champ de texte comme
        les autres produisait leur `str()` à la collecte, et « Enregistrer »
        écrasait la table par sa représentation. Au rechargement, tout était
        silencieusement revenu aux défauts — la façon la plus discrète de
        perdre les réglages de confidentialité de quelqu'un.

        Elles ont donc leur propre éditeur, et le rendu générique ne les
        collecte pas.

        `memoire` est le même risque pour une autre raison : ce n'est pas un
        réglage mais le SOUVENIR d'un choix pris ailleurs — le dernier réglage
        du feutre, repris comme défaut à l'ouverture suivante. Il s'affiche, il
        ne se saisit pas, et surtout il ne se collecte pas.
        """
        return self.type in ("liste", "memoire")

    @property
    def en_attente(self) -> bool:
        """Un choix dynamique dont la liste n'a pas encore été relevée."""
        return self.dynamique and not self.options


@dataclass
class Ligne:
    """Une ligne d'autorisation ou de politique."""
    sorte: str                  # "droit" | "politique"
    cle: str
    libelle: str
    valeur: str = ""
    choix: list = field(default_factory=list)
    aide: str = ""
    risque: str = ""
    chemin: str = ""


@dataclass
class Bloc:
    """Un bloc repliable : un module, ou une famille du corps."""
    id: str
    titre: str
    onglet: str
    actif: bool = False
    etat: str = ""
    motif: str = ""
    droits: list = field(default_factory=list)
    politiques: list = field(default_factory=list)
    # Le grain le plus fin de la confidentialité (§ 5.3) : une case par outil
    # qui remonte quelque chose. La ligne de politique règle un GENRE pour tout
    # le mod ; ces cases-ci distinguent deux outils du même genre — le
    # presse-papier et le titre de la fenêtre active sont tous deux du
    # « texte », et l'on ne veut pas les surveiller pareil.
    outils_confidentiels: list = field(default_factory=list)
    champs: list = field(default_factory=list)
    # Les réglages FINS, dans un sous-repliable replié par défaut. Ce ne sont
    # pas des réglages de second rang : ce sont ceux qui se MESURENT. Les
    # mêler aux autres fait que l'on ne touche plus à rien, ce qui revient à
    # n'avoir aucun réglage.
    avances: list = field(default_factory=list)
    depend_de: list = field(default_factory=list)
    decochable: bool = True
    ouvert: bool = False

    @property
    def accessible(self) -> bool:
        """Le contenu d'un bloc ne se règle que si le mod est coché — § 8.4.

        Un bloc GRISÉ reste visible et dit pourquoi : c'est la différence entre
        « je ne le trouve pas » et « il ne peut pas tourner ici ».
        """
        return self.actif and self.etat not in ("grise", "en_panne")

    @property
    def tout_fin(self) -> bool:
        """Ce groupe n'a-t-il QUE des valeurs qui se mesurent ?

        « Écoute fine » est dans ce cas : douze réglages, tous avancés. Lui
        poser un sous-pli « ⚙ Réglages fins » donnait un repliable DANS un
        repliable — deux clics pour atteindre ce que le titre du groupe
        annonçait déjà, et une ligne qui répétait le nom du bloc. La roue monte
        alors au titre, et le contenu se pose d'un seul niveau.
        """
        return bool(self.avances) and not (self.champs or self.droits
                                           or self.politiques
                                           or self.outils_confidentiels)

    @property
    def vide(self) -> bool:
        return not (self.droits or self.politiques or self.champs
                    or self.avances or self.outils_confidentiels)


@dataclass
class Panneau:
    blocs: list = field(default_factory=list)
    avertissements: list = field(default_factory=list)

    def onglet(self, nom: str) -> list:
        return [b for b in self.blocs if b.onglet == nom]

    def onglets(self) -> tuple:
        """Les onglets qui ont quelque chose à montrer, dans l'ordre.

        **L'interface DOIT parcourir cette liste**, jamais la sienne. Une
        fenêtre qui énumère ses onglets en dur laisse orphelin tout onglet
        ajouté au schéma : ses champs s'affichent nulle part, donc ne sont
        jamais collectés, donc meurent au redémarrage. C'est le défaut de
        l'invariant 1 déplacé d'un cran — et il s'est produit dès le premier
        onglet ajouté.
        """
        vus = []
        for b in self.blocs:
            if b.onglet not in vus:
                vus.append(b.onglet)
        return tuple(sorted(vus, key=lambda o: _RANG_ONGLET.get(o, 9)))

    def bloc(self, ident: str) -> Optional[Bloc]:
        return next((b for b in self.blocs if b.id == ident), None)

    def champs(self) -> list:
        """TOUS les champs, avancés compris.

        Un réglage rangé dans un sous-repliable reste un réglage déclaré : le
        replier ne le dispense pas d'être collecté (§ 11.2, invariant 1).
        """
        # `outils_confidentiels` EN EST, et l'oublier serait le défaut classique
        # du § 11.2 : la case s'afficherait, se cocherait, et ne s'écrirait
        # jamais — elle marcherait en séance et mourrait au redémarrage.
        # `collecter()` étant générique, l'ajouter ici suffit à la faire vivre.
        return [c for b in self.blocs
                for c in (b.champs + b.avances + b.outils_confidentiels)]

    def lignes(self) -> list:
        return [l for b in self.blocs for l in (b.droits + b.politiques)]


# ============================================================================
# La dérivation
# ============================================================================
# LA LISTE VIENT DU CORPS, elle n'est plus recopiée ici.
#
# C'était `[ct.INTERDIT, ct.DEMANDER, ct.AUTORISE]` — une seconde énumération,
# dans l'ordre de l'échelle mais indépendante d'elle. Le jour où `prevenir` est
# entré au vocabulaire, cette liste ne l'aurait pas eu : le réglage aurait
# existé, la porte l'aurait appliqué, et **aucune liste déroulante n'aurait
# permis de le choisir**. Un mode inatteignable depuis l'interface est un mode
# qui n'existe pas — sauf pour qui édite le fichier à la main.
DECISIONS = list(ct.DECISIONS)


# CE QU'ON AJOUTE À L'AIDE quand la valeur réglée ne se trouve nulle part. Le
# marqueur sert à la RETIRER au relevé suivant : sans lui, chaque ⟳ empilerait
# un avertissement de plus, et le dernier ne vaudrait pas mieux que le premier.
MARQUE_INTROUVABLE = "⚠ introuvable :"
MARQUE_GRISEE = "🚫 indisponible :"


def dire_si_introuvable(champ: Champ, releves: Sequence,
                        racine=None) -> bool:
    """La valeur réglée est-elle POSÉE ? Sinon l'écran le dit. Rend l'absence.

    `injecter_valeur_courante` garde la valeur écrite dans la liste, et elle a
    raison — la perdre serait pire. Mais elle mettait ainsi sur le même rang
    deux situations que rien ne distinguait plus à l'écran :

      • un modèle rangé AILLEURS — `D:\\modeles\\whisper-large` — qu'aucun
        relevé ne voit et qui marche parfaitement ;
      • un modèle qui n'est NULLE PART, parce qu'on a déplacé l'installation,
        copié à côté de l'exécutable la moitié de `models/`, ou renommé un
        dossier.

    Mesuré sur le premier paquet : `models/whisper-fast-turbo` réglé, absent du
    disque, et la liste déroulante l'offrait comme les autres. Le moteur, lui,
    refuse au démarrage — `transcription.py` lève « le modèle Whisper est
    absent de … » — donc l'écran promettait ce que le chargement allait refuser.

    **L'appelant retire alors la valeur des choix ; elle reste AFFICHÉE.** Ce
    n'est pas la perte que la fonction voisine documente, et c'est mesuré : un
    `Combobox` en lecture seule montre et rend ce que porte sa variable — la
    liste ne contraint que ce qu'on peut PRENDRE (voir la mesure écrite dans
    `tests/etape1_config.py`). Le réglage survit donc à « Enregistrer » ; ce
    qu'on perd est seulement la possibilité de le RECHOISIR après en avoir
    changé, ce qui est exactement le bon inconfort pour un dossier absent.

    On ne décore pas l'entrée elle-même : c'est cette chaîne-là qui serait
    réécrite dans le fichier au premier « Enregistrer ».

    Le chemin relatif se résout comme partout ailleurs : contre la racine de la
    configuration, et à défaut contre celle de l'installation (§ 4.4).
    """
    valeur = champ.valeur
    base = champ.aide.split(f"\n\n{MARQUE_INTROUVABLE}")[0]
    absent = False
    if isinstance(valeur, str) and valeur.strip() and valeur != champ.attente \
            and valeur not in list(releves):
        chemin = Path(valeur)
        if chemin.is_absolute():
            # RANGÉ HORS DE L'INSTALLATION : le relevé ne balaie pas là-bas, et
            # son silence ne prouve rien. Son existence est tout ce qu'on peut
            # vérifier — et c'est le cas légitime du modèle posé sur un autre
            # disque.
            absent = not chemin.exists()
        else:
            # SOUS L'INSTALLATION : le relevé, lui, l'a balayée en entier. S'il
            # ne rend pas cette valeur, elle n'est pas utilisable — et
            # `exists()` ne suffit pas à le dire.
            #
            # Mesuré : `transcription()` n'offre un dossier que s'il contient un
            # `model.bin`. Un `models/whisper-fast-turbo` vide — une copie
            # interrompue, un dossier créé à la main — existe donc parfaitement
            # tout en étant inutilisable. Juger sur l'existence rendait ce
            # cas-là muet : la valeur s'affichait, la liste ne la proposait pas,
            # et rien n'expliquait l'écart.
            absent = True
    champ.aide = (f"{base}\n\n{MARQUE_INTROUVABLE} « {valeur} » est réglé mais "
                  "n'est posé nulle part sur ce poste — la liste ne propose "
                  "donc que ce qui est là. Le réglage est conservé tel quel ; "
                  "le moteur refusera de démarrer tant que ce dossier "
                  "manque.") if absent else base
    champ.absent = absent
    return absent


def injecter_valeur_courante(champ: Champ, options: Sequence) -> list:
    """La valeur ÉCRITE figure TOUJOURS dans sa liste — sinon elle se perd.

    Une liste déroulante en lecture seule ne montre que ce qu'elle contient. Un
    modèle rangé hors de l'installation — `D:\\modeles\\whisper-large` — n'est
    dans aucun relevé : le champ s'afficherait vide, « Enregistrer » écrirait
    "", et le réglage disparaîtrait sans qu'une ligne le dise. C'est très
    exactement la faute que `_relativiser()` de `core/config.py` documente pour
    la migration (§ 11.2) — la liste déroulante la refaisait par l'autre bout.

    Le même piège vaut pour un micro DÉBRANCHÉ depuis le dernier
    enregistrement : il n'est plus énuméré, et c'est pourtant son nom qu'il faut
    garder pour le retrouver au rebranchement — sans quoi le carnet de voix
    change de fichier et l'on croit avoir perdu ses empreintes (§ 4.2).

    Deux abstentions, et chacune évite de mentir :
      • une valeur VIDE ne dit pas « ceci », elle dit « rien de réglé » — il n'y
        a rien à préserver, et une ligne blanche de plus ne se lit pas ;
      • un relevé qui n'a RIEN trouvé ne devient pas une liste d'un seul
        élément. Le champ reste « en attente », donc saisissable, et c'est la
        seule porte de sortie de qui range ses modèles ailleurs.
    """
    liste = list(options)
    if not liste:
        return liste
    valeur = champ.valeur
    if isinstance(valeur, str) and valeur.strip() and valeur != champ.attente \
            and valeur not in liste:
        liste.append(valeur)
    return liste


def _relever_dynamiques(bloc, config=None) -> None:
    """Remplit les champs « choix » dynamiques du CORPS dès le montage.

    Les laisser vides obligeait à cliquer ⟳ avant de voir le moindre micro —
    et l'on ne clique pas sur un bouton dont on ignore qu'il faut le cliquer.
    L'archive listait les appareils d'emblée ; on fait pareil.

    DEUX releveurs, et le partage n'est pas arbitraire : ce qui se débranche
    appartient à `peripheriques`, ce qui est posé sur le disque à `modeles`.
    Chacun rend `None` pour ce qui n'est pas à lui — c'est ce qui permet de les
    enchaîner sans que l'un ne réponde à la place de l'autre. Un champ sans
    releveur reste en attente plutôt que de recevoir une liste vide, qui
    ressemblerait à « il n'y a rien sur ce poste ».
    """
    from core import modeles as md
    from core import peripheriques as per
    for champ in list(bloc.champs) + list(bloc.avances):
        if not champ.dynamique or champ.options:
            continue
        releve = per.rafraichir(champ.cle)
        # SUR LE DISQUE OU DÉBRANCHABLE — la question n'a de sens que pour le
        # premier. Un micro absent du relevé est un micro DÉBRANCHÉ : on garde
        # son nom pour le retrouver au rebranchement, et le chercher sur le
        # disque n'aurait aucun sens — « Microphone (PRO X Wireless) » n'est
        # pas un chemin, et l'avertissement serait un faux à chaque démarrage.
        du_disque = releve is None
        if releve is None:
            releve = md.rafraichir(champ.cle, config)
        if releve:
            # LA LISTE N'OFFRE QUE CE QUI EST POSÉ. Un modèle rangé ailleurs y
            # entre quand même — il EXISTE, on peut le choisir ; un modèle qui
            # n'est nulle part n'y entre pas, et l'aide dit pourquoi. Il reste
            # AFFICHÉ : la liste déroulante ne contraint que ce qu'on peut
            # prendre, pas ce que le champ montre, donc la valeur réglée n'est
            # pas perdue et « Enregistrer » ne la remplace pas par du vide.
            if du_disque and dire_si_introuvable(
                    champ, releve[0], getattr(config, "racine", None)):
                champ.options = list(releve[0])
            else:
                champ.options = injecter_valeur_courante(champ, releve[0])
            if not champ.valeur and releve[1]:
                champ.valeur = releve[1]


def construire(registre, config, *, droits_corps: Sequence[Droit] = (),
               ouvrir: str = "") -> Panneau:
    """Tout l'écran, dérivé. Ne lève jamais : un mod tordu grise son bloc.

    **TOUT EST REPLIÉ, et c'est la seule règle.** Elle a été essayée dans
    l'autre sens : un mod coché s'ouvrait de lui-même. Le résultat n'était pas
    plus lisible, il était moins prévisible — l'écran s'ouvrait différemment
    selon ce qui était branché ce jour-là, et les treize groupes du CORPS
    restaient repliés quoi qu'il arrive puisqu'ils n'ont pas de coche. Deux
    règles dans le même écran, dont une invisible.

    `ouvrir` nomme le SEUL bloc qu'on veut trouver déplié — celui qu'on vient
    de cocher, parce que c'est là qu'on regardait quand la reconstruction a eu
    lieu. Vide au démarrage : rien ne s'ouvre tout seul.
    """
    p = Panneau()
    p.blocs.extend(_blocs_corps(config))
    if droits_corps:
        p.blocs.append(_bloc_outils_du_corps(config, droits_corps))

    for ident, entree in _entrees(registre):
        try:
            p.blocs.append(_bloc_module(entree, config, ident))
        except Exception as e:                                # noqa: BLE001
            logger.warning("🖥️  %s : bloc impossible (%s)", ident, e)
            p.blocs.append(Bloc(id=ident, titre=ident,
                                onglet=AGENTIQUE, etat="grise",
                                motif=f"paramétrage illisible : {e}"))

    # LE SEUL PLI OUVERT, et il se pose ici plutôt que dans chaque fabricant :
    # un bloc du corps et un bloc de mod se déplient de la même façon, et la
    # règle ne doit pas être écrite à deux endroits (§ 6).
    if ouvrir:
        for b in p.blocs:
            if b.id == ouvrir:
                b.ouvert = True
                break

    griser_sans_capacite(p, registre)
    p.avertissements = _avertir(p, config)
    p.blocs.sort(key=lambda b: (_RANG_ONGLET.get(b.onglet, 9), b.titre))
    return p


def griser_sans_capacite(p: Panneau, registre) -> list:
    """Grise les cases dont le cerveau actif ne déclare pas la capacité.

    Rend la liste des clés grisées — c'est ce que le banc éprouve, et c'est
    aussi ce qu'un journal de démarrage peut dire en une ligne.

    **Lu au manifeste, jamais au nom du connecteur** (§ 4.5 du briefing de
    l'envoi anticipé), et lu même quand le mod n'a pas démarré : une case
    grisée doit l'être dès l'onglet, avant tout ▶.

    Ne lève jamais. Sans réponse du registre, on ne grise RIEN : griser par
    défaut rendrait la case inaccessible le jour où le registre tousse, et
    c'est le mauvais sens de l'erreur — une case cochée à tort se décoche, une
    case grisée à tort ne se coche plus.
    """
    try:
        capacites, cerveau = registre.capacites_du_cerveau()
    except Exception as e:                                    # noqa: BLE001
        logger.debug("🖥️  capacités du cerveau : %s", e)
        return []
    grises = []
    for champ in p.champs():
        entree = cf.CAPACITE_REQUISE.get(champ.cle)
        if not entree:
            continue
        capable = bool((capacites or {}).get(entree[0]))
        if capable:
            continue
        motif = cf.motif_sans_capacite(champ.cle, cerveau)
        champ.grise = True
        champ.motif_grise = motif
        if motif:
            champ.aide = f"{champ.aide}\n\n{MARQUE_GRISEE} {motif}".strip()
        grises.append(champ.cle)
    return grises


def _entrees(registre):
    try:
        return sorted(registre.entrees.items())
    except Exception:                                         # noqa: BLE001
        return []


def _blocs_corps(config) -> list:
    """Le corps se règle comme un mod, par le MÊME code — mais GROUPÉ.

    Un onglet de quarante lignes à plat ne se lit pas. Le groupe et le rang
    « avancé » sont déclarés au schéma, à côté du réglage : seul celui qui
    l'écrit sait s'il se règle une fois ou s'il se mesure.
    """
    par_groupe: dict[tuple[str, str], Bloc] = {}
    for c in cf.SCHEMA_CORPS:
        cle = (c.get("onglet", POSTE), c.get("groupe", "") or "Réglages")
        b = par_groupe.get(cle)
        if b is None:
            b = Bloc(id=f"core.{cle[0]}.{cle[1]}", titre=cle[1],
                     onglet=cle[0], actif=True, etat="actif",
                     decochable=False)
            par_groupe[cle] = b
        champ = _champ(c, config, f"core.{c['cle']}")
        (b.avances if c.get("avance") else b.champs).append(champ)
    blocs = list(par_groupe.values())
    for b in blocs:
        # La configuration est PASSÉE au relevé : c'est elle qui sait où
        # l'installation se trouve, et sous quel dossier l'utilisateur range
        # ses empreintes vocales. Sans elle, `modeles` déduit la racine de sa
        # propre place — ce qui vaut au premier démarrage, pas quand quelqu'un
        # a déplacé son `mes_voix`.
        _relever_dynamiques(b, config)
    return blocs


def _bloc_outils_du_corps(config, droits: Sequence[Droit]) -> Bloc:
    """Les droits des outils que le CORPS déclare au modèle — § 4.7.

    Ils s'affichent dans l'onglet POSTE, pas dans Agentique : ils ne dépendent
    d'aucun mod et ne se décochent pas avec lui.
    """
    b = Bloc(id="core.outils", titre="Ce que le modèle peut me demander",
             onglet=POSTE, actif=True, etat="actif", decochable=False)
    b.droits = [_ligne_droit(d, config, "mcp", "core") for d in droits]
    return b


def _bloc_module(entree, config, ident: str) -> Bloc:
    m = entree.manifeste
    onglet = MODELE if entree.espace == "ai" else AGENTIQUE
    b = Bloc(id=ident, titre=m.nom or ident, onglet=onglet,
             actif=bool(config.actif(entree.espace, entree.nom)),
             etat=entree.etat, motif=entree.motif)

    # Un bloc grisé montre son motif et RIEN d'autre : offrir des réglages à un
    # mod qui ne peut pas tourner, c'est promettre qu'ils serviront.
    if entree.etat in ("grise", "en_panne"):
        return b

    # UN SEUL CERVEAU À LA FOIS. L'onglet ne montre que le connecteur choisi ;
    # les autres n'exposent donc ni droit ni réglage — et surtout ils n'en
    # DÉCLARENT pas. Les déclarer sans les rendre ferait crier la collecte sur
    # quarante champs qui n'ont simplement pas de widget, alors que leur valeur
    # est intacte dans le fichier (§ 11.2, invariant 1).
    if entree.espace == "ai" and not b.actif:
        return b

    b.droits = [_ligne_droit(d, config, entree.espace, entree.nom)
                for d in m.droits]
    # SEULEMENT les genres réellement produits (invariant 7).
    b.politiques = [_ligne_politique(g, config, entree.espace, entree.nom)
                    for g in m.genres_produits()]
    # SEULEMENT les droits qui font REMONTER quelque chose. Un droit dont le
    # genre est « aucun » — taper au clavier, déposer dans le presse-papier —
    # ne renvoie rien au modèle : lui offrir une case à caviarder promettrait
    # une protection sans objet, et ferait douter de celles qui en ont un.
    b.outils_confidentiels = [
        _case_outil(d, config, entree.espace, entree.nom)
        for d in m.droits if d.genre in ct.GENRES]
    prefixe = f"{entree.espace}.{entree.nom}.config."
    for c in (entree.schema or m.config or []):
        champ = _champ(c, config, prefixe + c["cle"])
        (b.avances if c.get("avance") else b.champs).append(champ)
    return b


def _action_fichier(c: dict, config) -> str:
    """Ce que le bouton d'une table adossée à un fichier doit DIRE.

    Vide tant qu'il n'y a rien à signaler. Quand le fichier manque, le bouton
    cesse de promettre un réglage et propose ce qu'il fait vraiment : créer.

    **Le panneau regarde le disque, et c'est assumé.** Il le fait déjà pour les
    périphériques et les modèles (§ 6.5) : un écran qui décrit un état sans
    jamais le relever décrit ce qu'il croit, pas ce qui est.
    """
    cle = str(c.get("fichier", "") or "")
    if not cle:
        return ""
    brut = str(config.lire(f"core.{cle}", "") or "").strip()
    if not brut:
        # AUCUN FICHIER RÉGLÉ n'est pas la même chose qu'un fichier absent :
        # le premier se corrige en remplissant le champ juste au-dessus, le
        # second en cliquant. Les confondre enverrait créer un coffre à un
        # emplacement que personne n'a choisi.
        return ""
    chemin = Path(brut)
    if not chemin.is_absolute():
        chemin = Path(getattr(config, "racine", Path.cwd())) / chemin
    return "" if chemin.is_file() else "Créer…"


def options_declarees(champ: Champ, config) -> list:
    """Les choix qu'un champ dynamique porte SANS son module : ses
    `options_fixes`, puis ce que la clé voisine `options_depuis` retient
    (séparé par « ; »). Vide quand rien n'est déclaré."""
    out = [str(o) for o in (champ.options_fixes or []) if str(o)]
    if champ.options_depuis and champ.chemin:
        voisin = champ.chemin.rsplit(".", 1)[0] + "." + champ.options_depuis
        brut = str(config.lire(voisin, "") or "")
        for morceau in brut.split(";"):
            m = morceau.strip()
            if m and m not in out:
                out.append(m)
    return out


def _champ(c: dict, config, chemin: str) -> Champ:
    valeur = config.lire(chemin, c.get("defaut"))
    ch = Champ(cle=c.get("cle", ""), type=c.get("type", "texte"),
               libelle=c.get("libelle", c.get("cle", "")),
               # Un SECRET ne se lit pas : il n'est pas dans le fichier, et
               # afficher une valeur là où il n'y en a pas ferait croire
               # qu'on en tient une (§ 11.3).
               valeur=None if c.get("type") == "secret" else valeur,
               options=list(c.get("options") or []),
               aide=c.get("aide", ""),
               regime=c.get("regime", cf.REDEMARRAGE),
               dynamique=bool(c.get("dynamique")),
               attente=c.get("attente", ""),
               chemin=chemin,
               large=bool(c.get("large")),
               mini=float(c.get("mini", 0.0)),
               maxi=float(c.get("maxi", 1.0)),
               essayable=bool(c.get("essayable")),
               fichier=str(c.get("fichier", "") or ""),
               action=_action_fichier(c, config),
               options_fixes=list(c.get("options_fixes") or []),
               options_depuis=str(c.get("options_depuis", "") or ""))
    # UN CHOIX DYNAMIQUE SE MONTRE AVEC CE QU'IL SAIT DÉJÀ : sans module
    # chargé, ce qui est déclaré et ce qui a été retenu — plutôt qu'une
    # liste vide et un libellé d'attente jusqu'au ▶.
    if ch.dynamique and not ch.options:
        ch.options = options_declarees(ch, config)
    return ch


def _ligne_droit(d: Droit, config, espace: str, ident: str) -> Ligne:
    # `d.defaut` et non « demander » : l'écran doit montrer ce que la porte
    # APPLIQUE. Un droit né « interdit » qui s'afficherait « demander » ferait
    # croire à l'utilisateur qu'on va lui poser la question — et le jour où il
    # ne la voit pas venir, il chercherait la panne au mauvais endroit.
    return Ligne(sorte="droit", cle=d.cle, libelle=d.libelle,
                 valeur=config.droit(espace, ident, d.cle, d.defaut),
                 choix=list(DECISIONS), aide=_aide_droit(d.aide),
                 risque=d.risque,
                 chemin=f"{espace}.{ident}.droits.{d.cle}")


# CE QUE LES QUATRE MOTS VEULENT DIRE, ajouté à l'aide de CHAQUE droit.
#
# Ils étaient offerts nus dans une liste déroulante. Trois mots de code se
# devinent à peu près ; « prévenir » ne se devine pas du tout — rien dans le
# mot ne dit qu'il EXÉCUTE. Un utilisateur qui le choisirait en croyant qu'on
# lui demandera son avis ouvrirait une porte en pensant la fermer, et c'est la
# seule faute d'interface que ce fichier ne doit jamais commettre.
_DIT_DECISIONS = " · ".join(f"{v} — {dit}"
                            for v, dit in ct.DIT_DECISION.items())


def _aide_droit(aide: str) -> str:
    return f"{aide.rstrip()} — {_DIT_DECISIONS}" if aide else _DIT_DECISIONS


def _case_outil(d: Droit, config, espace: str, ident: str) -> Champ:
    """« Ce retour-là passe par le feutre » — une case, pas un sixième mode.

    Elle RELÈVE, elle n'abaisse pas : décochée, l'outil suit la politique de
    son genre ; cochée, il passe par le feutre quoi qu'elle dise — sauf si
    cette politique est DÉJÀ plus stricte, auquel cas c'est elle qui gagne. Le
    libellé le dit, parce qu'une case dont on ne sait pas si elle serre ou
    desserre ne se coche pas.
    """
    return Champ(cle=f"confidentialiser_{d.cle}", type="booleen",
                 libelle=f"Caviarder « {d.libelle} »",
                 valeur=config.confidentialiser_outil(espace, ident, d.cle),
                 aide=f"Ce que cet outil remonte en « {d.genre} » passera par "
                      "le feutre avant de partir au modèle, même si la "
                      "politique du genre est plus permissive. Décochée, elle "
                      "s'applique telle quelle.",
                 regime=cf.VIF,
                 chemin=f"{espace}.{ident}.confidentialiser_outil.{d.cle}")


def _ligne_politique(genre: str, config, espace: str, ident: str) -> Ligne:
    return Ligne(sorte="politique", cle=genre,
                 libelle=f"Ce qu'il remonte en « {genre} »",
                 valeur=config.politique(espace, ident, genre),
                 choix=list(cf.MODES_CONFIDENTIALITE),
                 aide="Ce qui arrive de ce mod, dans ce genre, avant de partir "
                      "au modèle.",
                 chemin=f"{espace}.{ident}.politiques.{genre}")


# ============================================================================
# Ce que le corps SEUL peut dire — § 12.1
# ============================================================================
def _avertir(p: Panneau, config) -> list[str]:
    """Les dépendances entre capacités. Aucun mod ne peut les connaître.

    Un module ignore les autres (Règle 3, conséquence 4). Le graphe des « cette
    case ne sert à rien sans celle-là » est donc détenu par le corps seul, et
    s'il ne le DIT pas, l'utilisateur coche une case inerte.
    """
    dits = []

    # UN BLOC DU CORPS N'EST PAS UN MOD, et c'est `decochable` qui les sépare.
    #
    # Le test comptait tout bloc actif de l'onglet — ce qui revenait au même
    # tant que ces onglets ne contenaient QUE des mods. Le jour où le corps y a
    # posé son premier bloc (la consigne permanente, dans Cerveau), il a compté
    # comme un cerveau branché : l'avertissement « des services cochés et aucun
    # cerveau » a cessé de sortir, en silence, alors que c'était vrai.
    #
    # Un bloc du corps est toujours actif — il n'a pas de case — donc le
    # confondre avec un mod coché rend la question « qui est branché ? »
    # définitivement fausse dès qu'on ajoute un réglage.
    actifs_ai = [b for b in p.onglet(MODELE) if b.actif and b.decochable]
    actifs_mcp = [b for b in p.onglet(AGENTIQUE) if b.actif and b.decochable]
    if actifs_mcp and not actifs_ai:
        dits.append("Des services sont cochés, mais aucun cerveau n'est "
                    "branché : ils n'ont personne à servir.")

    for b in p.blocs:
        if b.etat == "grise" and b.actif:
            dits.append(f"« {b.titre} » est coché mais ne peut pas tourner : "
                        f"{b.motif}")
        if b.accessible and b.vide and b.decochable:
            dits.append(f"« {b.titre} » n'expose ni droit ni réglage.")

    # Un droit ouvert sur un mod décoché ne se déclenchera jamais : le dire
    # vaut mieux que de laisser croire à une porte ouverte (invariant 7).
    for b in p.blocs:
        if b.decochable and not b.actif:
            # OUVERT VEUT DIRE « ÇA S'EXÉCUTE », pas « ça vaut autorise ».
            # L'égalité stricte laissait `prevenir` hors du compte : un droit
            # qui s'exécute et affiche une bulle est tout aussi ouvert, et
            # l'avertissement l'aurait passé sous silence — sur un mod décoché,
            # c'est-à-dire précisément là où l'utilisateur croit avoir tout
            # fermé.
            ouverts = [l.libelle for l in b.droits
                       if l.valeur in ct.DECISIONS_OUVERTES]
            if ouverts:
                dits.append(f"« {b.titre} » est décoché : ses droits ouverts "
                            f"({', '.join(ouverts[:3])}) ne s'appliquent pas.")

    # Le piège de la politique générale : elle n'agit QUE sur ce qui est resté
    # sur « défaut », et l'on croit avoir tout couvert. `absolue` seule passe
    # devant les réglages particuliers, donc elle seule n'a rien à signaler.
    #
    # Le test valait `politique == "confidentiel"` — une ÉGALITÉ, sur une liste
    # qui compte maintenant cinq valeurs. `proposer` et `imposer` héritent
    # exactement de la même façon et ne disaient rien (invariant 11).
    politique = config.lire("core.politique_generale", cf.AUTORISER)
    if politique in cf.POLITIQUES_GENERALES and politique != cf.ABSOLUE:
        for b in p.blocs:
            hors = [l.cle for l in b.politiques if l.valeur != cf.DEFAUT]
            if hors:
                dits.append(
                    f"Politique « {politique} » : elle ne touche PAS "
                    f"{', '.join(hors)} de « {b.titre} », réglés autrement.")
    return dits


# ============================================================================
# La collecte — l'autre moitié de l'invariant 1
# ============================================================================
def collecter(panneau: Panneau, valeurs: dict) -> tuple[dict, list[str]]:
    """Rend {chemin: valeur} à écrire, et ce qu'on n'a pas su lire.

    `valeurs` est ce que l'écran a saisi, indexé par le CHEMIN du champ — le
    même que celui posé à la construction. C'est ce qui rend « déclaré ⇒
    collecté » vrai par construction : les deux moitiés lisent la même liste,
    et un champ ajouté d'un côté apparaît de l'autre sans qu'on y pense.

    **Les secrets ne sont jamais rendus** (§ 11.3) : ils ne s'écrivent pas.
    """
    sortie, plaintes = {}, []
    for champ in panneau.champs():
        if champ.secret or champ.structure:
            # Ni l'un ni l'autre ne se collecte ici : le secret n'est jamais
            # écrit (§ 11.3), la table a son propre éditeur. Les faire passer
            # par la ligne générique écrasait la table par son `str()`.
            continue
        if champ.chemin not in valeurs:
            plaintes.append(f"{champ.chemin} est déclaré et n'a pas été "
                            "collecté — il marcherait en séance et mourrait au "
                            "redémarrage")
            continue
        v = valeurs[champ.chemin]
        if champ.dynamique and champ.attente and v == champ.attente:
            # Le libellé d'attente n'est pas une valeur : l'enregistrer ferait
            # chercher « (relevé à l'ouverture) » au démarrage suivant.
            continue
        v, plainte = _typer(champ, v)
        if plainte:
            # ON N'ÉCRIT PAS. Écrire une valeur illisible remplacerait un
            # réglage qui marchait par un qui ne marche pas, et le fichier
            # garderait la faute après la fermeture de la fenêtre.
            plaintes.append(plainte)
            continue
        sortie[champ.chemin] = v
    for ligne in panneau.lignes():
        if ligne.chemin in valeurs:
            sortie[ligne.chemin] = valeurs[ligne.chemin]
    return sortie, plaintes


_NOMBRES = {"entier": int, "decimal": float, "jauge": float}


def _typer(champ: Champ, v):
    """La valeur au TYPE DÉCLARÉ. Rend `(valeur, plainte)`.

    Un `tk.Entry` rend toujours du TEXTE. Sans cette conversion, « -55.0 »
    partait entre guillemets dans le fichier, et le seuil du micro devenait une
    chaîne : les lecteurs tolérants la reconvertissaient, les autres reprenaient
    le défaut en silence. Le réglage s'affichait juste et n'agissait pas —
    la troisième forme du défaut « déclaré ⇒ collecté ⇒ LU ».

    Un champ vidé rend `None` plutôt que `0` : « pas d'index forcé » et
    « index 0 » ne désignent pas le même micro.
    """
    fonte = _NOMBRES.get(champ.type)
    if fonte is None:
        return v, ""
    # `None` D'ABORD, avant tout `str()`. Sans cette ligne, « aucun index
    # forcé » — la valeur légitime de `input_device` — devenait la chaîne
    # « None », donc un nombre illisible, donc une plainte à chaque
    # enregistrement sur un écran parfaitement bien rempli. Une alarme qui
    # crie à tort est une alarme qu'on cesse de lire.
    if v is None:
        return None, ""
    texte = str(v).strip()
    if not texte:
        return None, ""
    try:
        # Par `float` d'abord : un curseur rend « 5.0 » là où l'on attend 5, et
        # `int("5.0")` lève.
        if fonte is int:
            return int(float(texte)), ""
        # UN CURSEUR REND DU BRUIT — `-54.99973297119141` pour un cran posé sur
        # -55. Écrit tel quel, il salit le fichier et rend illisible la seule
        # chose qu'on vient y vérifier : à quelle valeur on a réglé son seuil.
        v = float(texte)
        return (round(v, 1) if champ.type == "jauge" else v), ""
    except (TypeError, ValueError):
        return None, (f"{champ.chemin} : « {texte} » n'est pas un nombre — "
                      f"l'ancienne valeur est gardée")


def changements(config, aecrire: dict) -> dict:
    """Ce qui CHANGE vraiment — `{chemin: valeur}`, à lire AVANT d'écrire.

    Nommé à part parce que deux endroits en ont besoin et qu'ils doivent voir
    la même chose : `appliquer()` pour classer les régimes, et le corps pour
    savoir quels mods prévenir. Le recalculer de son côté ferait diverger les
    deux le jour où « changer » cessera de vouloir dire « différent ».
    """
    return {c: v for c, v in aecrire.items() if config.lire(c) != v}


def appliquer(config, aecrire: dict, panneau: Optional[Panneau] = None
              ) -> list[str]:
    """Écrit, et rend les régimes touchés — pour que l'écran DISE quoi relancer.

    Promettre à tort qu'un réglage s'applique en direct, c'est le laisser croire
    appliqué alors qu'il ne l'est pas (§ 11.2, invariant 3).

    **LE RÉGIME D'UN MOD EST CELUI QU'IL DÉCLARE.** Tout ce qui ne commençait
    pas par `core.` était compté « reconnexion », sans regarder le manifeste —
    or les mods en déclarent un, `manifeste.py` le valide, et `_champ()` le
    range dans le champ. Il était donc lu, vérifié, transporté… puis jeté au
    seul endroit qui s'en servait. `ai.copilot.config.modele` et
    `ai.claude.config.sonnerie` se déclarent `vif` et s'annonçaient comme
    exigeant un rebranchement : l'écran réclamait un geste inutile, ce qui use
    la confiance dans le message exactement autant qu'un message absent.

    Sans `panneau`, on retombe sur l'ancien défaut par prudence : mieux vaut
    réclamer une reconnexion superflue que promettre un effet qu'on n'a pas.
    C'est aussi ce qui laisse les appels à deux arguments se comporter comme
    avant.
    """
    declares = ({c.chemin: c.regime for c in panneau.champs()}
                if panneau is not None else {})
    touches = set()
    for chemin, v in changements(config, aecrire).items():
        config.ecrire(chemin, v)
        if chemin.startswith("core."):
            touches.add(cf.regime(chemin.split(".", 1)[1]))
        else:
            # Les droits et les politiques ne sont pas des champs déclarés :
            # ils ne figurent pas dans `champs()` et gardent donc le défaut
            # prudent.
            touches.add(declares.get(chemin) or cf.RECONNEXION)
    ordre = [cf.REDEMARRAGE, cf.RECONNEXION, cf.VIF]
    return [r for r in ordre if r in touches]


__all__ = ["Panneau", "Bloc", "Champ", "Ligne", "construire", "collecter",
           "appliquer", "changements", "injecter_valeur_courante",
           "options_declarees",
           "POSTE", "AGENTIQUE", "MODELE"]
