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
"""MCP/navigateur — un navigateur que le modèle pilote lui-même.

Six outils : ouvrir une adresse, lire la page, la voir, cliquer, remplir,
demander où l'on en est. C'est le pendant web de `MCP/poste` : là où le poste
donne l'écran et le clavier de la machine, celui-ci donne un navigateur.

**IL A SON PROPRE NAVIGATEUR — voir `pilote.py`, et c'est la raison d'être de
ce mod plutôt qu'un branchement sur celui du cerveau.** Le connecteur Copilot
tient un Edge ouvert sur une conversation ; ouvrir une adresse dans celui-là
emporterait la conversation en cours, et le cerveau se déroulerait lui-même au
premier `page_ouvrir`. Deux profils, deux processus, aucune référence croisée.

Ce que ce fichier garde pour lui, et qui ne peut vivre nulle part ailleurs :

  • **le refus des adresses locales.** `file://` ferait du navigateur un
    lecteur de disque : le modèle demanderait `file:///C:/Users/…` et lirait
    ce qu'aucun droit du poste ne lui accorde. Le sas verrait passer du texte
    « venu du web » sans rien savoir de son origine réelle. Le seul endroit
    où cette porte peut se fermer est celui qui connaît l'adresse ;
  • **l'aperçu qui NOMME LE SITE.** Accorder un clic sans savoir sur quelle
    page, c'est accorder à l'aveugle : le même « Confirmer » achète un billet
    ou vide un panier selon l'hôte où il se trouve.
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import urlparse, urlunparse

from core import contrats as ct

from .pilote import NavigateurFerme, Pilote

logger = logging.getLogger("mod.mcp.navigateur")

# Ce qu'on montre à l'utilisateur quand il approuve. Au-delà, il ne lit plus,
# il clique — et approuver ce qu'on n'a pas lu n'est pas approuver (§ 2.3).
BORNE_APERCU = 400

# Les seuls schémas qu'on ouvre. La liste est BLANCHE, pas noire : une liste
# noire oublie toujours un schéma — `about:`, `blob:`, `view-source:`,
# `edge:`… — et il suffit d'un oubli pour que la porte ne serve plus à rien.
SCHEMAS = ("http", "https")


def _texte(arguments: dict, cle: str) -> str:
    v = arguments.get(cle, "")
    return v if isinstance(v, str) else str(v or "")


def _apercu(valeur: str) -> str:
    v = str(valeur)
    return v if len(v) <= BORNE_APERCU else v[:BORNE_APERCU] + " […]"


def _normaliser(url: str) -> tuple[str, str]:
    """Rend `(adresse, motif_de_refus)`. Le refus prime.

    Une adresse sans schéma — « example.com » — est le cas courant quand un
    modèle recopie ce qu'un humain écrit. On la complète en `https://` plutôt
    que de refuser : refuser apprendrait au modèle à préfixer `http://`, ce qui
    serait exactement le mauvais réflexe.
    """
    url = (url or "").strip()
    if not url:
        return "", "aucune adresse"
    p = urlparse(url)
    if not p.scheme:
        p = urlparse("https://" + url)
    if p.scheme not in SCHEMAS:
        return "", (f"« {p.scheme}: » n'est pas une adresse web. Seuls "
                    f"{' et '.join(SCHEMAS)} sont ouverts — une adresse locale "
                    "ferait de ce navigateur un lecteur du disque, en dehors "
                    "de tout droit du poste.")
    if not p.netloc:
        return "", f"« {url} » ne nomme aucun site"
    return urlunparse(p), ""


def _hote(url: str) -> str:
    try:
        return urlparse(url or "").netloc or "(page vierge)"
    except Exception:                                         # noqa: BLE001
        return "(adresse illisible)"


def _viser(page, quoi: str):
    """Le locator pour `quoi` — un sélecteur CSS, ou un texte visible.

    Deux façons de désigner, parce que le modèle emploie les deux : il connaît
    le CSS quand il a lu la page, et il ne connaît que le libellé quand il a vu
    une capture. Exiger l'un des deux le ferait échouer une fois sur deux, et
    deviner mal serait pire que de le dire.
    """
    quoi = (quoi or "").strip()
    if not quoi:
        return None
    if quoi[0] in "#.[" or quoi.startswith(("css=", "xpath=", "//")):
        return page.locator(quoi.removeprefix("css="))
    # `get_by_text` d'abord — c'est ce qu'un humain lit. Puis les RÔLES, et
    # ils sont trois, pas un.
    #
    # Il n'y avait que `button` ici, et c'était un angle mort : sur une page
    # d'essai, un lien parfaitement visible restait introuvable parce qu'un
    # lien n'est pas un bouton. Le modèle recevait « rien qui corresponde »
    # sur un élément qu'il voyait dans la capture — de quoi le faire douter de
    # sa propre lecture plutôt que de notre recherche.
    #
    # Les rôles rattrapent ce que le texte ne voit pas : un élément dont le
    # libellé vit dans un `aria-label` — une icône, une croix de fermeture —
    # n'a AUCUN texte à trouver.
    cible = page.get_by_text(quoi, exact=False)
    if cible.count():
        return cible
    for role in ("link", "button", "textbox"):
        cible = page.get_by_role(role, name=quoi)
        if cible.count():
            return cible
    # Le dernier recours pour un CHAMP : son étiquette ou son texte d'invite.
    # Un formulaire bien fait n'expose son nom que par là.
    for essai in (page.get_by_label(quoi), page.get_by_placeholder(quoi)):
        if essai.count():
            return essai
    return cible


class Mod(ct.ServiceMCP):
    """Les six outils du navigateur."""

    ID = "navigateur"

    def __init__(self, config: dict, hote: ct.Hote):
        super().__init__(config, hote)
        self._pilote: Pilote | None = None

    # =====================================================================
    # Le catalogue — § 3.3
    # =====================================================================
    def outils(self) -> list[dict]:
        return [
            {
                "nom": "page_ouvrir",
                "description":
                    "Ouvre une adresse web dans TON navigateur — celui de "
                    "l'agent, distinct de celui de l'utilisateur. Rend le "
                    "titre et l'adresse effective (les redirections comprises). "
                    "N'affiche rien de la page : appelle « page_lire » ou "
                    "« page_voir » ensuite.",
                "risque": ct.RESEAU, "portee": ct.SORTANTE,
                "droits": ["naviguer"],
                "genre_retour": ct.AUCUN,
                "exige_apercu": True,
                "schema": {"url": {"type": "chaine",
                                   "description": "l'adresse à ouvrir"}},
            },
            {
                "nom": "page_lire",
                "description":
                    "Le texte lisible de la page ouverte. C'est ce qu'un "
                    "humain y lirait, sans le balisage ni les scripts.",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["lire_page"],
                "genre_retour": ct.TEXTE, "origine": "navigateur",
                "schema": {},
            },
            {
                "nom": "page_voir",
                "description":
                    "Une capture de la page ouverte. À employer quand le texte "
                    "seul ne suffit pas : un graphique, une mise en page, un "
                    "plan, un tableau dont la structure porte le sens.",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["voir_page"],
                "genre_retour": ct.IMAGE, "origine": "navigateur",
                "schema": {"entiere": {
                    "type": "chaine",
                    "description": "« oui » pour la page entière au lieu de "
                                   "la seule partie visible"}},
            },
            {
                "nom": "page_etat",
                "description":
                    "Où en est le navigateur : adresse, titre, et si une page "
                    "est ouverte. Ne remonte aucun contenu.",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["lire_page"],
                "genre_retour": ct.AUCUN,
                "schema": {},
            },
            {
                "nom": "page_cliquer",
                "description":
                    "Clique sur un élément de la page ouverte. « quoi » est "
                    "soit le TEXTE visible du lien ou du bouton, soit un "
                    "sélecteur CSS si tu viens de lire la page. ATTENTION : "
                    "un clic agit sur le site — il peut valider, publier, "
                    "commander.",
                "risque": ct.ECRITURE, "portee": ct.SORTANTE,
                "droits": ["agir_page"],
                "genre_retour": ct.AUCUN,
                # UN CLIC NE SE DONNE JAMAIS EN BLANC-SEING. « Toujours
                # autoriser » sur un outil dont l'effet dépend entièrement de
                # la page où l'on se trouve, ce serait accorder pour toutes
                # les pages à venir en ayant lu une seule.
                "memorisable": False,
                "exige_apercu": True,
                "schema": {"quoi": {
                    "type": "chaine",
                    "description": "le texte visible, ou un sélecteur CSS"}},
            },
            {
                "nom": "page_remplir",
                "description":
                    "Écrit une valeur dans un champ de la page ouverte. "
                    "« champ » se désigne comme pour « page_cliquer ». Ne "
                    "valide pas : appelle « page_cliquer » ensuite.",
                "risque": ct.ECRITURE, "portee": ct.SORTANTE,
                "droits": ["agir_page"],
                "genre_entrant": ct.TEXTE, "origine": "navigateur",
                "genre_retour": ct.AUCUN,
                "memorisable": False,
                "exige_apercu": True,
                "schema": {
                    "champ": {"type": "chaine",
                              "description": "le champ à remplir"},
                    "valeur": {"type": "chaine",
                               "description": "ce qu'on y écrit"}},
            },
        ]

    # =====================================================================
    # Ce que le module dit d'un appel PRÉCIS — § 3.4
    # =====================================================================
    def evaluer(self, nom: str, arguments: dict):
        """Il RELÈVE, il n'abaisse jamais.

        Deux choses se décident ici et nulle part ailleurs : le refus d'une
        adresse qui n'est pas du web, et l'aperçu qui NOMME LE SITE. Le second
        n'est pas un confort : « cliquer sur Confirmer » ne veut rien dire tant
        qu'on ignore chez qui.
        """
        arguments = arguments or {}

        if nom == "page_ouvrir":
            url, refus = _normaliser(_texte(arguments, "url"))
            if refus:
                return ct.Exigence(refus=refus)
            return ct.Exigence(apercu=f"Ouvrir « {_apercu(url)} »\n"
                                      f"→ site : {_hote(url)}")

        if nom in ("page_cliquer", "page_remplir"):
            ou = self._ou_suis_je()
            if not ou:
                # On refuse ICI plutôt que d'aller cliquer dans le vide : le
                # motif dit quoi faire, là où « élément introuvable » enverrait
                # chercher un sélecteur pour une page qui n'existe pas.
                return ct.Exigence(refus=("aucune page n'est ouverte — appelle "
                                          "« page_ouvrir » d'abord"))
            # `.strip()` ET PAS SEULEMENT LA VÉRACITÉ. Une chaîne d'espaces est
            # vraie au sens booléen : « cliquer sur "   " » passait la garde,
            # allait chercher un élément dont le texte est un blanc, et rendait
            # « rien qui corresponde » — un refus tardif, au mauvais endroit,
            # avec le mauvais motif. `_viser` le rejette de son côté, mais la
            # question aurait déjà été posée à l'utilisateur.
            if nom == "page_cliquer":
                quoi = _texte(arguments, "quoi").strip()
                if not quoi:
                    return ct.Exigence(refus="rien à cliquer")
                return ct.Exigence(apercu=f"Cliquer sur « {_apercu(quoi)} »\n"
                                          f"→ sur le site : {ou}")
            champ = _texte(arguments, "champ").strip()
            valeur = _texte(arguments, "valeur")
            if not champ:
                return ct.Exigence(refus="aucun champ à remplir")
            borne = int(self.hote.reglage("borne_texte", 20000) or 20000)
            if len(valeur) > borne:
                return ct.Exigence(refus=(f"{len(valeur)} caractères pour un "
                                          f"champ, la borne est à {borne}"))
            return ct.Exigence(apercu=(f"Écrire dans « {_apercu(champ)} » :\n"
                                       f"{_apercu(valeur)}\n"
                                       f"→ sur le site : {ou}"))
        return None

    def _ou_suis_je(self) -> str:
        """Le site où l'on se trouve, ou "" si aucune page. **Ne lève pas.**

        Appelé depuis `evaluer()`, donc AVANT la porte : il ne doit ni ouvrir
        le navigateur, ni attendre. Un pilote fermé rend "" — ce que l'appelant
        traduit en « ouvre une page d'abord », qui est la vérité.
        """
        p = self._pilote
        if p is None or not p.ouvert or p.page is None:
            return ""
        try:
            return _hote(p.page.url)
        except Exception:                                     # noqa: BLE001
            return ""

    # =====================================================================
    # Agir
    # =====================================================================
    def appeler(self, nom: str, arguments: dict) -> ct.Resultat:
        arguments = arguments or {}
        try:
            if nom == "page_ouvrir":
                return self._ouvrir(_texte(arguments, "url"))
            if nom == "page_lire":
                return self._lire()
            if nom == "page_voir":
                return self._voir(_texte(arguments, "entiere"))
            if nom == "page_etat":
                return self._etat()
            if nom == "page_cliquer":
                return self._cliquer(_texte(arguments, "quoi"))
            if nom == "page_remplir":
                return self._remplir(_texte(arguments, "champ"),
                                     _texte(arguments, "valeur"))
        except NavigateurFerme as e:
            # QUELQU'UN A FERMÉ LA FENÊTRE. Ce n'est pas une panne non plus :
            # le navigateur se rouvre de lui-même, et le modèle apprend ici ce
            # qu'il lui reste à faire — rouvrir sa page.
            return ct.Resultat.refus(str(e))
        except TimeoutError as e:
            # UNE LENTEUR N'EST PAS UNE PANNE, et le modèle doit pouvoir
            # décider quoi faire : réessayer, changer d'adresse, renoncer.
            return ct.Resultat.refus(str(e))
        except Exception as e:                                # noqa: BLE001
            logger.warning("🌐 %s : %s", nom, e)
            return ct.Resultat(ok=False, motif=f"{nom} a échoué : {e}")
        return ct.Resultat.refus(f"« {nom} » n'est pas un outil du navigateur")

    # -- le pilote ----------------------------------------------------------
    def _p(self) -> Pilote:
        """Le pilote, construit à la PREMIÈRE demande.

        Les réglages se relisent chez l'hôte à cet instant — pas à la
        construction du mod : un `hote.reglage()` figé au chargement garderait
        la valeur du jour où la session s'est ouverte (§ 6.3).
        """
        if self._pilote is None:
            profil = str(self.hote.reglage("profil",
                                           "profils_navigateur/agent")
                         or "profils_navigateur/agent")
            chemin = Path(profil)
            if not chemin.is_absolute():
                chemin = self.hote.workspace() / chemin
            self._pilote = Pilote(profil=chemin,
                                  visible=bool(self.hote.reglage("visible",
                                                                 True)),
                                  journal=logger)
        return self._pilote

    def _delai(self) -> float:
        try:
            return max(1.0, float(self.hote.reglage("delai_s", 30.0) or 30.0))
        except (TypeError, ValueError):
            return 30.0

    # -- les gestes ---------------------------------------------------------
    def _ouvrir(self, url: str) -> ct.Resultat:
        adresse, refus = _normaliser(url)
        if refus:
            # REJUGÉE ICI AUSSI. `evaluer()` a pu être court-circuité par un
            # appelant qui ne l'implémente pas, et la liste blanche des
            # schémas est la seule chose entre le modèle et `file:///`.
            return ct.Resultat.refus(refus)

        def geste(page):
            page.goto(adresse, wait_until="domcontentloaded",
                      timeout=int(self._delai() * 1000))
            return page.url, (page.title() or "")

        # `page_neuve` : ouvrir une adresse ne doit rien à la page d'avant.
        # Si la fenêtre a été fermée entre-temps, le pilote la rouvre et l'on
        # y va — c'est le seul geste qui puisse sortir du blocage.
        finale, titre = self._p().sur(geste, delai=self._delai() + 5.0,
                                      page_neuve=True)
        # L'ADRESSE EFFECTIVE, PAS CELLE QU'ON A DEMANDÉE. Une redirection
        # vers une page de connexion est l'événement le plus courant du web,
        # et rendre l'adresse demandée ferait raisonner le modèle sur une page
        # où il n'est pas.
        dit = f"page ouverte : {titre or '(sans titre)'} — {finale}"
        if finale.rstrip("/") != adresse.rstrip("/"):
            dit += f"  [redirigé depuis {adresse}]"
        return ct.Resultat(ok=True, texte=dit)

    def _lire(self) -> ct.Resultat:
        borne = int(self.hote.reglage("borne_texte", 20000) or 20000)

        def geste(page):
            return page.url, (page.title() or ""), page.inner_text("body")

        url, titre, corps = self._p().sur(geste, delai=self._delai())
        corps = (corps or "").strip()
        if not corps:
            return ct.Resultat.refus(
                "la page ne porte aucun texte lisible — essaie « page_voir »")
        tronque = len(corps) > borne
        if tronque:
            corps = corps[:borne]
        # LE CONTENU REMONTE EN PIÈCE, JAMAIS EN COMPTE RENDU. C'est la règle
        # du § 8.2 : `texte` dit ce qui s'est passé, la donnée passe par le
        # sas. La contourner ici ferait du navigateur le trou par lequel
        # n'importe quelle page arrive au modèle sans filtre.
        piece = ct.Piece(genre=ct.TEXTE,
                         nom=f"{_hote(url)} — {titre or 'page'}",
                         texte=corps, origine="navigateur")
        return ct.Resultat(
            ok=True, pieces=[piece],
            texte=(f"{len(corps)} caractères lus sur {_hote(url)}"
                   + (f" (tronqué à {borne})" if tronque else "")))

    def _voir(self, entiere: str) -> ct.Resultat:
        pleine = (entiere or "").strip().lower() in ("oui", "true", "1", "yes")

        def geste(page):
            return page.url, page.screenshot(full_page=pleine, type="png")

        url, octets = self._p().sur(geste, delai=self._delai() + 10.0)
        if not octets:
            return ct.Resultat.refus("la capture n'a rien rendu")
        piece = ct.Piece(genre=ct.IMAGE, nom=f"{_hote(url)}.png",
                         octets=octets, origine="navigateur")
        return ct.Resultat(ok=True, pieces=[piece],
                           texte=f"capture de {_hote(url)} jointe à ce message")

    def _etat(self) -> ct.Resultat:
        p = self._pilote
        if p is None or not p.ouvert:
            return ct.Resultat(
                ok=True, texte="aucun navigateur ouvert — « page_ouvrir » "
                               "l'ouvrira")

        def geste(page):
            return page.url, (page.title() or "")

        try:
            # `relancer=False` : demander l'état ne doit pas faire surgir une
            # fenêtre que quelqu'un vient de fermer.
            url, titre = p.sur(geste, delai=self._delai(), relancer=False)
        except NavigateurFerme:
            return ct.Resultat(
                ok=True, texte="le navigateur a été fermé — « page_ouvrir » "
                               "le rouvrira")
        return ct.Resultat(ok=True,
                           texte=f"page ouverte : {titre or '(sans titre)'} — "
                                 f"{url}")

    def _cliquer(self, quoi: str) -> ct.Resultat:
        delai = self._delai()

        def geste(page):
            cible = _viser(page, quoi)
            if cible is None or not cible.count():
                return None, page.url
            avant = page.url
            cible.first.click(timeout=int(delai * 1000))
            # ON LAISSE LA PAGE RÉAGIR. Rendre la main tout de suite ferait
            # lire, au geste suivant, la page d'AVANT le clic — et le modèle
            # conclurait que le clic n'a rien fait.
            page.wait_for_timeout(800)
            return True, (avant, page.url, page.title() or "")

        fait, ou = self._p().sur(geste, delai=delai + 10.0)
        if fait is None:
            return ct.Resultat.refus(
                f"rien qui corresponde à « {_apercu(quoi)} » sur cette page — "
                "relis-la avec « page_lire » pour voir ce qui s'y trouve")
        avant, apres, titre = ou
        if apres != avant:
            return ct.Resultat(
                ok=True, texte=f"cliqué — la page a changé : "
                               f"{titre or '(sans titre)'} — {apres}")
        return ct.Resultat(ok=True,
                           texte=f"cliqué sur « {_apercu(quoi)} » — l'adresse "
                                 f"n'a pas changé")

    def _remplir(self, champ: str, valeur: str) -> ct.Resultat:
        delai = self._delai()

        def geste(page):
            cible = _viser(page, champ)
            if cible is None or not cible.count():
                return False
            cible.first.fill(valeur, timeout=int(delai * 1000))
            return True

        if not self._p().sur(geste, delai=delai + 5.0):
            return ct.Resultat.refus(
                f"aucun champ « {_apercu(champ)} » sur cette page")
        return ct.Resultat(ok=True,
                           texte=f"{len(valeur)} caractères écrits dans "
                                 f"« {_apercu(champ)} » — rien n'est validé, "
                                 f"clique pour soumettre")

    # =====================================================================
    # Le cycle de vie
    # =====================================================================
    def demarrer(self) -> tuple[bool, str]:
        """**On n'ouvre PAS le navigateur ici.**

        Un mod coché ouvrirait Edge à chaque démarrage de session pour un
        service dont on ne se servira peut-être pas : plusieurs secondes de
        chargement, et une fenêtre qui apparaît sans que personne l'ait
        demandée. Le pilote s'ouvre au premier geste, et se dit alors.
        """
        return True, "navigateur prêt — il s'ouvrira au premier usage"

    def fermer(self) -> None:
        if self._pilote is not None:
            self._pilote.fermer()
            self._pilote = None

    def etat(self) -> dict:
        p = self._pilote
        return {"ouvert": bool(p is not None and p.ouvert),
                "page": self._ou_suis_je() or "—"}


__all__ = ["Mod"]
