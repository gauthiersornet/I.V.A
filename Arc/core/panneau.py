#!/usr/bin/env python3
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
from typing import Any, Optional, Sequence

from core import contrats as ct
from core import config as cf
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
                                           or self.politiques)

    @property
    def vide(self) -> bool:
        return not (self.droits or self.politiques or self.champs
                    or self.avances)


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
        return [c for b in self.blocs for c in (b.champs + b.avances)]

    def lignes(self) -> list:
        return [l for b in self.blocs for l in (b.droits + b.politiques)]


# ============================================================================
# La dérivation
# ============================================================================
DECISIONS = [ct.INTERDIT, ct.DEMANDER, ct.AUTORISE]


def _relever_dynamiques(bloc) -> None:
    """Remplit les champs « choix » dynamiques du CORPS dès le montage.

    Les laisser vides obligeait à cliquer ⟳ avant de voir le moindre micro —
    et l'on ne clique pas sur un bouton dont on ignore qu'il faut le cliquer.
    L'archive listait les appareils d'emblée ; on fait pareil.
    """
    from core import peripheriques as per
    for champ in list(bloc.champs) + list(bloc.avances):
        if not champ.dynamique or champ.options:
            continue
        releve = per.rafraichir(champ.cle)
        if releve:
            champ.options = list(releve[0])
            if not champ.valeur and releve[1]:
                champ.valeur = releve[1]


def construire(registre, config, *, droits_corps: Sequence[Droit] = ()
               ) -> Panneau:
    """Tout l'écran, dérivé. Ne lève jamais : un mod tordu grise son bloc."""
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

    p.avertissements = _avertir(p, config)
    p.blocs.sort(key=lambda b: (_RANG_ONGLET.get(b.onglet, 9), b.titre))
    return p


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
        _relever_dynamiques(b)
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
    prefixe = f"{entree.espace}.{entree.nom}.config."
    for c in (entree.schema or m.config or []):
        champ = _champ(c, config, prefixe + c["cle"])
        (b.avances if c.get("avance") else b.champs).append(champ)
    # Un mod coché s'ouvre, un mod décoché reste replié : ce qu'on vient
    # régler est ce qu'on a activé.
    b.ouvert = b.accessible
    return b


def _champ(c: dict, config, chemin: str) -> Champ:
    valeur = config.lire(chemin, c.get("defaut"))
    return Champ(cle=c.get("cle", ""), type=c.get("type", "texte"),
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
                 maxi=float(c.get("maxi", 1.0)))


def _ligne_droit(d: Droit, config, espace: str, ident: str) -> Ligne:
    # `d.defaut` et non « demander » : l'écran doit montrer ce que la porte
    # APPLIQUE. Un droit né « interdit » qui s'afficherait « demander » ferait
    # croire à l'utilisateur qu'on va lui poser la question — et le jour où il
    # ne la voit pas venir, il chercherait la panne au mauvais endroit.
    return Ligne(sorte="droit", cle=d.cle, libelle=d.libelle,
                 valeur=config.droit(espace, ident, d.cle, d.defaut),
                 choix=list(DECISIONS), aide=d.aide, risque=d.risque,
                 chemin=f"{espace}.{ident}.droits.{d.cle}")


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

    actifs_ai = [b for b in p.onglet(MODELE) if b.actif]
    actifs_mcp = [b for b in p.onglet(AGENTIQUE) if b.actif]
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
            ouverts = [l.libelle for l in b.droits if l.valeur == ct.AUTORISE]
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


def appliquer(config, aecrire: dict) -> list[str]:
    """Écrit, et rend les régimes touchés — pour que l'écran DISE quoi relancer.

    Promettre à tort qu'un réglage s'applique en direct, c'est le laisser croire
    appliqué alors qu'il ne l'est pas (§ 11.2, invariant 3).
    """
    touches = set()
    for chemin, v in aecrire.items():
        avant = config.lire(chemin)
        if avant == v:
            continue
        config.ecrire(chemin, v)
        if chemin.startswith("core."):
            touches.add(cf.regime(chemin.split(".", 1)[1]))
        else:
            touches.add(cf.RECONNEXION)
    ordre = [cf.REDEMARRAGE, cf.RECONNEXION, cf.VIF]
    return [r for r in ordre if r in touches]


__all__ = ["Panneau", "Bloc", "Champ", "Ligne", "construire", "collecter",
           "appliquer", "POSTE", "AGENTIQUE", "MODELE"]
