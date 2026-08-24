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
"""Les GESTES dans la console Copilot — la seule partie qui touche Edge.

Elle est séparée du connecteur pour une raison précise : **ces gestes ne se
prouvent qu'en séance réelle**, contre une page qui change sans prévenir, alors
que la logique du connecteur — le protocole, le débit, le verrou de la session
sans trace — se prouve au banc en une seconde. Les mêler ferait qu'aucun des
deux ne s'éprouve.

Deux lois de Playwright, apprises à leurs dépens :

  • **l'API synchrone est liée au fil qui l'a créée.** L'appeler depuis le fil
    d'interface ne rend pas un résultat faux : elle LÈVE. D'où le fil de
    travail unique, et une file de commandes pour lui parler ;
  • **un état Fluent s'applique APRÈS son cycle de rendu.** Relire l'attribut
    juste après le clic voit encore l'ancienne valeur, et l'on rebascule un
    bouton qu'on venait d'allumer. On relocalise et l'on attend.

Tout ce qui dépend de la page — les sélecteurs, les libellés — est ICI, dans
des tables. La console changera ; ce fichier changera avec elle, et rien
d'autre.
"""

from __future__ import annotations

import base64
import logging
import queue
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger("mod.ai.copilot.console")

# Ce qui dépend de la page. À recalibrer quand elle change — et nulle part
# ailleurs.
# RELEVÉ SUR LA VRAIE PAGE (m365.cloud.microsoft/chat/, session ouverte, le
# 10 août 2026). La zone de saisie est un **SPAN** :
#
#   span#m365-chat-editor-target-element[role="textbox"]
#        [aria-label="Message Copilot"][contenteditable="true"]
#
# D'où l'échec des trois sélecteurs d'avant, tous les trois à zéro :
# `textarea[data-testid="chat-input"]`, `div[contenteditable="true"]` et
# `textarea`. On cherchait la bonne chose sous la mauvaise balise, et le
# message — « aucune zone de saisie trouvée » — se lisait comme une panne de
# connexion alors que la page était la bonne.
#
# L'id d'abord, le rôle ensuite : `role="textbox"` survivrait à un changement
# d'identifiant, et l'inverse est vrai aussi. Les anciens restent en dernier —
# ils ne coûtent rien et couvrent un retour en arrière de la page.
SAISIE = ('#m365-chat-editor-target-element',
          '[role="textbox"][contenteditable="true"]',
          'span[contenteditable="true"]',
          'div[contenteditable="true"]',
          'textarea[data-testid="chat-input"]', 'textarea')

# Le CONTENU d'une réponse porte le `data-testid` stable « markdown-reply » —
# les classes Fluent, elles, sont obfusquées et changent à chaque déploiement.
# On lit son texte propre : pas d'écho de notre propre message, pas de
# marque-page, pas de phrase de non-responsabilité, pas de suggestions.
REPONSE = ('[data-testid="markdown-reply"]',
           '[data-testid="chat-message-assistant"]',
           '[data-content="ai-message"]')

# `div[role="article"]` EN A ÉTÉ RETIRÉ, et il faut dire pourquoi.
#
# Il y figurait comme dernier repli. Le journal, une fois qu'il a nommé le
# sélecteur employé, a montré qu'il ALTERNAIT avec le premier :
#
#     💬 les réponses se lisent par « div[role="article"] » — un REPLI
#     💬 les réponses se lisent par « [data-testid="markdown-reply"] »
#
# L'explication tient en une phrase : `markdown-reply` n'existe qu'une fois la
# réponse RENDUE. Juste après l'envoi, il n'y a que l'article — et l'article
# n'est pas un message, c'est le CONTENEUR DE LA CONVERSATION. On lisait donc
# tout l'historique, et la synthèse reprononçait les réponses précédentes avant
# la nouvelle, de plus en plus long à chaque tour.
#
# Constaté à l'écran, et Copilot lui-même l'a diagnostiqué quand on le lui a
# décrit : « c'est probablement le composant qui récupère mes réponses pour la
# lecture qui réinjecte l'historique complet. »
#
# Un repli qui rend AUTRE CHOSE que ce qu'on demande est pire que pas de repli :
# il ne se voit pas, et il se voit d'autant moins qu'il ne sert qu'une seconde
# sur dix. On préfère ne rien lire pendant cette seconde-là — l'attente
# d'apparition est faite pour ça.
#
# On n'ajoutera un repli qu'après avoir RELEVÉ, sur la vraie page, un sélecteur
# qui désigne vraiment un MESSAGE — pas une supposition sur ce que la console
# expose aujourd'hui.
ENVOYER = ("Envoyer", "Send", "Envoyer le message", "Send message")

# LE BOUTON D'ARRÊT — c'est lui, et lui seul, qui répond à « la console
# écrit-elle encore ? ».
#
# RELEVÉ SUR LA VRAIE PAGE : les instantanés d'accessibilité conservés dans
# `.playwright-mcp/` portent tous, pendant la génération :
#
#     - button "Arrêter la génération"
#
# — jamais « Arrêter » tout court. Or les trois libellés d'avant étaient
# éprouvés en ÉGALITÉ STRICTE : `[aria-label="Arrêter"]`, `[aria-label="Stop"]`,
# `[aria-label="Stop generating"]`. Aucun ne pouvait correspondre. `en_cours()`
# rendait donc FAUX en permanence, la garde qui retient la boucle de lecture ne
# jouait jamais, et l'on concluait à l'inactivité au bout de trois sondages —
# une seconde deux — sur une réponse qui n'avait pas encore paru. Le tour
# repartait vide, et le tour SUIVANT lisait cette réponse-là : « tout est
# décalé et cumulé ».
#
# C'étaient les SEULS sélecteurs du module sans relevé daté, et c'étaient les
# seuls faux. L'archive, elle, les avait justes depuis le début
# (`copilot_playwright.py`, lignes 1299-1315) : la classe Fluent d'abord, le
# libellé en CONTENANCE ensuite. On la reprend telle quelle.
#
# Et « génération » plutôt qu'« Arrêter » seul : la page porte aussi « Arrêter
# la dictée », et l'on prendrait un micro ouvert pour une réponse en cours.
ARRET = ('button:has(.fai-SendButton__stopBackground)',
         '.fai-SendButton__stopBackground',
         'button[aria-label*="génération" i]',
         'button[aria-label*="Stop generating" i]',
         'button[aria-label*="Stop responding" i]',
         'button[title*="génération" i]',
         '[data-testid*="stop" i]')
TEMPORAIRE = ("Conversation temporaire", "Temporary chat", "Chat temporaire")
FICHIER = 'input[type="file"]'
# CE QU'ON COMPTE, C'EST LE BOUTON DE SUPPRESSION — et c'est délibéré depuis
# qu'on l'a mesuré. Relevé sur la vraie console le 18 août, après avoir joint
# `connexion.png` :
#
#     aria-label="Pièces jointes"                          ← le CONTENEUR
#     aria-label="connexion.png"                           ← la VIGNETTE
#     aria-label="Supprimer la pièce jointe connexion.png"  ← ce qu'on attrape
#
# Le conteneur est au pluriel — « Pièces jointes » — donc `*="ièce jointe"` ne
# le touche pas ; la vignette porte le nom du fichier et rien d'autre. Il ne
# reste que le bouton de suppression, et c'est en réalité LE BON REPÈRE : il y
# en a exactement UN PAR PIÈCE, là où le conteneur resterait à un quel que soit
# le nombre de fichiers. Le comptage relatif de `_attendre_pastille` en dépend.
#
# On l'écrit donc en clair. Le sélecteur marchait déjà, mais par accident : le
# premier qui aurait voulu le « corriger » vers le conteneur aurait cassé le
# comptage sans que rien ne le dise. `data-testid="attachment"` reste en tête
# au cas où la console en poserait un — elle n'en pose aucun aujourd'hui.
PASTILLE = ('[data-testid="attachment"], '
            '[aria-label^="Supprimer la pièce jointe"], '
            '[aria-label^="Remove attachment"]')
# Le temps qu'on laisse à la console pour rattacher une pièce. Une capture
# d'écran pèse quelques centaines de kilo-octets et le téléversement passe par
# le réseau : quinze secondes sont larges, et les dépasser veut dire que la
# pièce n'arrivera pas — pas qu'elle est lente.
# L'ENTRÉE DE LA CONSOLE, et le chemin d'une discussion NEUVE. Une seule
# adresse pour les deux : y revenir rend une conversation vide, sans fermer le
# navigateur ni perdre la session — c'est exactement ce qu'il faut pour
# repartir après un incident.
ACCUEIL = "https://m365.cloud.microsoft/chat/"

PASTILLE_DELAI_S = 15.0

# Au-delà, on ne retape pas touche à touche. Une phrase de conversation ou un
# résultat d'outil tiennent là-dedans ; un catalogue d'outils, non — et c'est
# précisément lui qui bloquerait la console le plus longtemps.
RETAPE_MAX = 1500


def _attendre_pastille(page, avant: int, quoi: str,
                       combien: int = 1) -> tuple[bool, str]:
    """Attend qu'une pièce de PLUS soit rattachée. Rend (ok, motif).

    **On compte, on ne teste pas la présence.** Le test valait « au moins
    une » : à la deuxième pièce d'un même message, la pastille de la première
    était déjà là et l'attente rendait la main aussitôt — sur une pièce qui
    n'était pas encore montée.
    """
    vise = avant + combien
    fin = time.time() + PASTILLE_DELAI_S
    while time.time() < fin:
        if page.locator(PASTILLE).count() >= vise:
            return True, quoi
        page.wait_for_timeout(200)
    vu = page.locator(PASTILLE).count()
    return False, (f"la pièce n'a pas été rattachée en "
                   f"{PASTILLE_DELAI_S:.0f} s ({vu} pastille(s) au lieu de "
                   f"{vise})")

# ============================================================================
# LE SÉLECTEUR DE COMPTE MICROSOFT — repris de l'archive, mesures comprises
# ============================================================================
# Sans compte réglé, la console reste plantée sur « Choisir un compte » : pas de
# zone de saisie, pas de bouton de conversation temporaire, donc canal désarmé.
# Et comme elle tourne invisible, rien ne le dit — on lit « la page a peut-être
# changé » et l'on part recalibrer des sélecteurs pour une page qui demandait
# seulement qui l'on est.
#
# L'archive posait la question DANS L'APPLICATION plutôt que de jeter une
# fenêtre Edge à la figure de l'utilisateur, et retenait la réponse.

# Les domaines où l'on se CONNECTE. Tant qu'on y est, un champ de saisie est un
# champ de login, jamais la saisie de Copilot.
AUTH_HOTES = ("login.microsoftonline.com", "login.live.com",
              "login.microsoft.com", "msauth", "adfs")

# Motif d'adresse volontairement LARGE : on ne cherche pas à valider un
# courriel, seulement à repérer ce qui en a la forme dans une page qu'on ne
# contrôle pas et dont le balisage change sans prévenir.
RE_COURRIEL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

# RELEVÉ SUR LA VRAIE PAGE (login.microsoftonline.com, « Choisir un compte »,
# deux comptes professionnels). Par ordre de précision ; le premier qui donne
# quelque chose gagne, et le dernier recours est le texte entier de la page
# passé au motif d'adresse.
#
#   • `[data-test-id*="@"]` — LE bon. Exactement une entrée par compte, et rien
#     d'autre : la tuile « Utiliser un autre compte » n'a pas d'attribut ;
#   • `#tilesHolder [role="button"]` et `.table` ramènent la même chose PLUS
#     « Utiliser un autre compte » — sans conséquence, ce libellé ne contient
#     pas d'adresse et le motif l'écarte ;
#   • `.tile-container` est l'enveloppe, sans rôle.
#
# Mesuré aussi : ce ne sont PAS des `<button>`. La page n'en contient aucun —
# ce sont des `div[role="button"]`. Chercher par rôle ou par balise n'aurait
# rien trouvé.
TUILES_COMPTE = ('[data-test-id*="@"]', '#tilesHolder [role="button"]',
                 '#tilesHolder .table', '.tile-container')

# ============================================================================
# LA TRAVERSÉE DE LA CONNEXION — relevée en séance, jamais devinée (§ 7.2)
# ============================================================================
# Relevé le 12 août 2026 sur login.microsoftonline.com, tenant d'un établissement de santé,
# hors VPN. Les quatre écrans traversés, dans l'ordre :
#
#   1. « Se connecter »              → #i0116 (email)    + #idSIButton9 « Suivant »
#   2. « Entrez le mot de passe »    → #i0118 (password) + #idSIButton9 « Se connecter »
#   3. « Approuver la demande… »     → AUCUN champ, un nombre affiché seul
#   4. « Rester connecté ? »         → #KmsiCheckboxField + #idSIButton9 « Oui »
#
# LE BOUTON DE VALIDATION NE CHANGE PAS D'IDENTIFIANT d'un écran à l'autre :
# c'est `#idSIButton9` aux quatre étapes, seul son libellé bouge (« Suivant »,
# « Se connecter », « Oui »). Se fier au libellé aurait demandé une table par
# langue ; l'identifiant en dispense.
IDENTIFIANT = ('#i0116', 'input[name="loginfmt"][type="email"]',
               'input[type="email"]')
MOT_DE_PASSE = ('#i0118', 'input[name="passwd"]', 'input[type="password"]')
VALIDER = ('#idSIButton9', 'input[type="submit"]', 'button[type="submit"]')

# « Rester connecté ? » — l'écran KMSI. C'est LUI qui rend la session durable
# dans le profil, et personne ne le connaissait : sans ce clic, le profil ne
# retient qu'une session de navigateur, et la promesse du § 7.5 — « c'est le
# profil Edge qui garde la session » — ne tient pas trois jours. En fenêtre
# invisible, la console restait plantée là sans que rien ne le dise.
KMSI_CASE = ('#KmsiCheckboxField', 'input[name="DontShowAgain"]')

# Le défi de la double authentification, quand le tenant fait de la
# CORRESPONDANCE DE NOMBRE : la page n'offre aucun champ, elle affiche un
# nombre que l'utilisateur retape sur son téléphone. Il n'y a donc RIEN à
# saisir ici, et rien à demander à l'utilisateur — seulement à lui montrer.
#
# L'identifiant `#idRichContext_DisplaySign` est celui que Microsoft emploie ;
# il n'a pas été confirmé sur ce tenant, d'où le repli par motif. Le repli est
# volontairement borné au conteneur riche plutôt qu'à la page entière : un
# `^\d{2,3}$` lâché sur tout le document attraperait n'importe quel nombre.
DEFI_MFA = ('#idRichContext_DisplaySign', '[data-testid="displaySign"]',
            '#idDiv_RemoteNGC_DisplaySign')
RE_DEFI = re.compile(r"^\d{2,3}$")

# Les états de la traversée. `INCONNU` n'est pas un échec : c'est le cas du
# VPN, de l'authentification intégrée et de l'ADFS d'établissement, où la page
# n'a rien à voir avec ce qu'on a relevé. On rend la main à l'humain plutôt que
# de cliquer au hasard dans un formulaire d'authentification.
PRET, COMPTE, SAISIE_ID = "pret", "compte", "identifiant"
SAISIE_MDP, MFA, KMSI = "mot_de_passe", "mfa", "kmsi"
INCONNU, HORS_LIGNE = "inconnu", "hors_ligne"

# Le JS qui colle une image SANS fichier ni presse-papier. C'est la voie que
# l'archive a trouvée, et sa vertu tient en deux points : aucun fichier n'est
# écrit sur le disque, et le presse-papier du POSTE reste intact — sans quoi
# l'agent écraserait ce que l'utilisateur venait de copier.
# LA CIBLE SE CHERCHE AVEC `SAISIE`, ET PAS AVEC UNE SECONDE LISTE.
#
# Ce script portait la sienne — `textarea, div[contenteditable="true"]` — et
# les deux ont divergé le jour où la console a changé de balise. Mesuré sur la
# vraie page le 18 août :
#
#     div[contenteditable="true"]   → 0
#     span[contenteditable="true"]  → 1
#     textarea                      → 0
#
# Le champ est un SPAN. Le collage ne trouvait donc rien, rendait « aucune zone
# de saisie », et l'image ne partait jamais — pendant que `_saisie`, elle,
# trouvait le champ sans difficulté pour y taper le texte. D'où des messages
# qui annonçaient une capture que Copilot n'a jamais reçue.
#
# La liste est maintenant PASSÉE EN ARGUMENT, depuis `SAISIE`. Deux listes pour
# le même champ, c'est une divergence qui attend son heure ; une seule ne peut
# pas se tromper à moitié.
# ET L'ON RAPPORTE SI QUELQU'UN A PRIS LE COLLAGE.
#
# `dispatchEvent` rend `false` quand un gestionnaire a appelé
# `preventDefault()` — c'est-à-dire quand l'application de la page a INTERCEPTÉ
# le collage. Ce booléen était jeté, et c'est lui qui manquait : sans lui, un
# collage tombé dans le vide ne se distingue pas d'un collage lent, et l'on
# attend quinze secondes une pastille qui ne viendra jamais.
#
# Mesuré sur la vraie console, juste après une authentification : le composeur
# EXISTE dans le DOM — `querySelector` le trouve — mais son gestionnaire de
# collage n'est pas encore attaché. L'élément est là, la page n'est pas encore
# vivante. Le collage part, personne ne l'écoute, zéro pastille, et Copilot
# répond « je ne vois aucune image jointe ».
_INTACT = "personne n'a pris le collage"
JS_COLLER = """
([b64, nom, mime, selecteurs]) => {
  let cible = null;
  for (const sel of selecteurs) {
    const e = document.querySelector(sel);
    if (e) { cible = e; break; }
  }
  if (!cible) return "aucune zone de saisie";
  const bin = atob(b64);
  const octets = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) octets[i] = bin.charCodeAt(i);
  const fichier = new File([octets], nom, {type: mime});
  const dt = new DataTransfer();
  dt.items.add(fichier);
  cible.focus();
  const pris = !cible.dispatchEvent(new ClipboardEvent('paste',
      {clipboardData: dt, bubbles: true, cancelable: true}));
  return pris ? "" : "PERSONNE";
}
"""

# Combien de fois on retente un collage que personne n'a pris, et l'attente
# entre deux essais. La page se met en route en une seconde ou deux ; au-delà,
# ce n'est plus de l'hydratation.
COLLAGE_ESSAIS, COLLAGE_PAUSE_MS = 4, 1200

_SENTINELLE = object()


class Console:
    """Un fil de travail qui possède Playwright, et une file pour lui parler.

    Rien d'autre ne touche la page. `sur(geste)` dépose un travail et attend
    son résultat — l'attente est bornée, parce qu'une page qui ne répond plus
    ne doit pas pendre l'appelant (invariant 10).
    """

    def __init__(self, *, profil: Path, compte: str = "", visible: bool = False,
                 journal: Optional[logging.Logger] = None):
        self.profil = Path(profil)
        self.compte = compte
        self.visible = visible
        self.journal = journal or logger
        self._travaux: "queue.Queue" = queue.Queue()
        self._fil: Optional[threading.Thread] = None
        self._prete = threading.Event()
        self._motif = ""
        # On ne se plaint qu'UNE fois d'un comptage qui ne marche plus : à
        # quatre sondages par seconde, le répéter noierait le journal sous la
        # même ligne et cacherait tout le reste.
        self._comptage_muet = False
        # Le sélecteur de réponse RETENU pour cette page. Vide = pas encore
        # résolu. Voir `_selecteur_reponse` : le rechoisir à chaque appel
        # faisait lire tantôt une bulle, tantôt toute la conversation.
        self._sel_reponse = ""
        self.page = None

    # ------------------------------------------------------------------
    def ouvrir(self, delai: float = 90.0) -> tuple[bool, str]:
        """Lance le fil, ouvre Edge. Rend (ok, motif)."""
        if self._fil is not None:
            return True, "déjà ouverte"
        self._fil = threading.Thread(target=self._boucle, daemon=True)
        self._fil.start()
        if not self._prete.wait(delai):
            return False, "la console n'a pas répondu à temps"
        return (not self._motif), self._motif or "console ouverte"

    def _boucle(self) -> None:
        """LE fil qui possède Playwright. Tout passe par lui."""
        pw = navigateur = None
        try:
            from playwright.sync_api import sync_playwright
            pw = sync_playwright().start()
            self.profil.mkdir(parents=True, exist_ok=True)
            navigateur = pw.chromium.launch_persistent_context(
                user_data_dir=str(self.profil), channel="msedge",
                headless=not self.visible,
                args=["--disable-blink-features=AutomationControlled"])
            self.page = (navigateur.pages[0] if navigateur.pages
                         else navigateur.new_page())
            self.page.goto(ACCUEIL, wait_until="domcontentloaded",
                           timeout=60000)
        except Exception as e:                                # noqa: BLE001
            self._motif = f"Edge n'a pas pu s'ouvrir : {e}"
            self.journal.warning("🌐 %s", self._motif)
            self._prete.set()
            return
        self._prete.set()

        while True:
            travail, sortie = self._travaux.get()
            if travail is _SENTINELLE:
                break
            try:
                sortie.put((True, travail(self.page)))
            except Exception as e:                            # noqa: BLE001
                sortie.put((False, e))
        for quoi in (navigateur, pw):
            try:
                (quoi.close if hasattr(quoi, "close") else quoi.stop)()
            except Exception:                                 # noqa: BLE001
                pass

    def sur(self, geste: Callable, delai: float = 30.0) -> Any:
        """Exécute `geste(page)` SUR LE FIL de la console, et rend son résultat.

        L'API synchrone de Playwright est liée au fil qui l'a créée : appeler
        depuis ailleurs LÈVE. C'est la raison d'être de cette file.
        """
        if self._fil is None or not self._fil.is_alive():
            raise RuntimeError("la console n'est pas ouverte")
        sortie: "queue.Queue" = queue.Queue()
        self._travaux.put((geste, sortie))
        try:
            ok, valeur = sortie.get(timeout=delai)
        except queue.Empty:
            raise TimeoutError(f"la console n'a pas répondu en {delai:.0f} s")
        if not ok:
            raise valeur
        return valeur

    def fermer(self) -> None:
        if self._fil is None:
            return
        self._travaux.put((_SENTINELLE, None))
        self._fil.join(10)
        self._fil = None

    # ------------------------------------------------------------------
    # Les gestes. Chacun est une fonction de `page` — jamais d'état caché.
    # ------------------------------------------------------------------
    def conversation_temporaire(self, actif: bool = True) -> tuple[bool, str]:
        """Bascule le mode « conversation temporaire ». **Échoue bruyamment.**

        C'est la garantie qui compte le plus sur un poste hospitalier : sans
        elle, chaque presse-papier remonté et chaque capture restent dans
        l'historique M365 — des mois plus tard, dans une conversation que
        personne ne relira mais que tout le monde peut rouvrir.

        Si le bouton est introuvable, on REFUSE plutôt que de laisser croire.
        Un utilisateur qui croit la session éphémère envoie des données qu'il
        n'aurait pas envoyées.
        """
        def geste(page):
            for libelle in TEMPORAIRE:
                boutons = page.locator(f'[aria-label="{libelle}"]')
                if boutons.count() == 0:
                    continue
                el = boutons.first
                etat = _etat(el)
                if etat is actif:
                    return True, f"« {libelle} » déjà {'activée' if actif else 'éteinte'}"
                el.click()
                # Fluent applique l'état APRÈS son cycle de rendu : relire tout
                # de suite verrait encore l'ancienne valeur, et l'on
                # rebasculerait un bouton qu'on venait d'allumer.
                fin = time.time() + 3.0
                while time.time() < fin:
                    page.wait_for_timeout(150)
                    frais = page.locator(f'[aria-label="{libelle}"]')
                    if frais.count() and _etat(frais.first) is actif:
                        return True, f"« {libelle} » basculée"
                return False, (f"« {libelle} » n'a pas changé d'état en 3 s")
            return False, ("aucun bouton de conversation temporaire trouvé — "
                           + _ou_suis_je(page))
        return self.sur(geste)

    # ------------------------------------------------------------------
    # Le compte Microsoft — § 7.5
    # ------------------------------------------------------------------
    def sur_page_de_connexion(self) -> bool:
        def geste(page):
            return any(h in (page.url or "").lower() for h in AUTH_HOTES)
        try:
            return bool(self.sur(geste, delai=10.0))
        except Exception:                                     # noqa: BLE001
            return False

    # ------------------------------------------------------------------
    # La traversée de la connexion — une LECTURE, puis un geste
    # ------------------------------------------------------------------
    def etat_connexion(self) -> tuple[str, str]:
        """Où en est la page. Rend `(état, détail)`. Ne clique sur rien.

        **Une machine à états, jamais une séquence.** Rejouer « identifiant,
        puis mot de passe, puis MFA » suppose un chemin unique ; or il dépend
        du réseau. Sur le VPN de l'établissement, l'authentification intégrée
        peut mener droit à la conversation sans un seul écran, ou passer par un
        ADFS local dont on ne sait rien. On relit donc la page à chaque tour et
        l'on agit sur ce qu'on y voit — ce qui rend la traversée juste dans les
        deux réseaux sans avoir à les distinguer.

        L'ordre des épreuves compte : `PRET` d'abord, parce qu'une page de
        conversation peut porter des champs cachés qui feraient croire à un
        formulaire de connexion.
        """
        def geste(page):
            url = (page.url or "").lower()
            for sel in SAISIE:
                try:
                    if page.locator(sel).count():
                        return PRET, ""
                except Exception:                             # noqa: BLE001
                    continue
            if not any(h in url for h in AUTH_HOTES):
                # Ni la conversation ni un hôte d'authentification : page
                # d'erreur, portail captif, réseau coupé. On ne devine pas.
                return HORS_LIGNE, (page.url or "?")[:120]
            if _premier_visible(page, KMSI_CASE):
                return KMSI, ""
            defi = _lire_defi(page)
            if defi:
                return MFA, defi
            # L'IDENTIFIANT D'ABORD, ET L'ORDRE EST LE FOND DU SUJET. La page
            # Microsoft porte les DEUX champs dès le premier écran :
            #
            #   écran « Se connecter »      → #i0116 (email) ET #i0118 (password)
            #   écran « Entrez le mot de passe » → name=loginfmt SANS id, ET #i0118
            #
            # Éprouver le mot de passe en premier faisait donc réclamer le mot
            # de passe à l'écran qui demandait l'adresse — on ouvrait la
            # fenêtre de saisie du secret au mauvais moment, et la connexion ne
            # pouvait pas aboutir.
            #
            # L'inversion est sûre des deux côtés parce qu'au second écran le
            # champ d'adresse PERD son identifiant et devient un `type=text` :
            # aucun des trois sélecteurs d'`IDENTIFIANT` ne l'attrape, et l'on
            # tombe bien sur le mot de passe.
            if _premier_visible(page, IDENTIFIANT):
                return SAISIE_ID, ""
            if _premier_visible(page, MOT_DE_PASSE):
                return SAISIE_MDP, ""
            for sel in TUILES_COMPTE:
                try:
                    if page.locator(sel).count():
                        return COMPTE, ""
                except Exception:                             # noqa: BLE001
                    continue
            return INCONNU, _ou_suis_je(page)
        try:
            return self.sur(geste, delai=25.0)
        except Exception as e:                                # noqa: BLE001
            return INCONNU, f"la page n'a pas répondu : {e}"

    def saisir(self, quoi: str, valeur: str) -> tuple[bool, str]:
        """Écrit dans le champ d'identifiant ou de mot de passe, puis valide.

        `quoi` vaut SAISIE_ID ou SAISIE_MDP — pas un sélecteur : un module ne
        choisit pas où il tape. **La valeur n'apparaît dans aucun message de
        retour ni dans aucun journal**, y compris en cas d'échec.
        """
        table = IDENTIFIANT if quoi == SAISIE_ID else MOT_DE_PASSE
        quoi_dit = "l'identifiant" if quoi == SAISIE_ID else "le mot de passe"

        def geste(page):
            sel = _premier_visible(page, table)
            if not sel:
                return False, f"aucun champ pour {quoi_dit}"
            page.fill(sel, valeur)
            bouton = _premier_visible(page, VALIDER)
            if not bouton:
                return False, f"{quoi_dit} saisi, mais aucun bouton pour valider"
            page.locator(bouton).first.click()
            return True, f"{quoi_dit} envoyé"
        try:
            return self.sur(geste, delai=30.0)
        except Exception as e:                                # noqa: BLE001
            # Le message d'exception de Playwright cite le SÉLECTEUR, jamais la
            # valeur remplie — mais on ne le renvoie pas tel quel pour autant.
            return False, f"la saisie de {quoi_dit} a échoué ({type(e).__name__})"

    def repondre_kmsi(self, rester: bool = True) -> tuple[bool, str]:
        """« Rester connecté ? » — le clic qui rend la session DURABLE.

        La case « Ne plus afficher ce message » est cochée AVANT de valider :
        après, la page est partie et la cocher ne servirait à rien.
        """
        def geste(page):
            case = _premier_visible(page, KMSI_CASE)
            if not case:
                return False, "l'écran « Rester connecté ? » n'est plus là"
            if rester:
                try:
                    boite = page.locator(case).first
                    if not boite.is_checked():
                        boite.check()
                except Exception:                             # noqa: BLE001
                    # Ne pas cocher n'empêche pas de répondre : on perd le
                    # confort, jamais la session.
                    pass
            bouton = _premier_visible(page, VALIDER if rester else ("#idBtn_Back",))
            if not bouton:
                return False, "aucun bouton sur « Rester connecté ? »"
            page.locator(bouton).first.click()
            return True, ("session rendue durable dans le profil" if rester
                          else "session limitée à ce navigateur")
        try:
            return self.sur(geste, delai=25.0)
        except Exception as e:                                # noqa: BLE001
            return False, f"« Rester connecté ? » : {e}"

    def comptes_proposes(self) -> list:
        """Les adresses que le sélecteur de compte affiche. `[]` si autre chose.

        Lu SANS jamais montrer la fenêtre : c'est tout l'intérêt. On ne se fie
        pas à un balisage précis — la page d'authentification Microsoft change
        sans prévenir, et un sélecteur qui casse ferait retomber en fenêtre
        visible sans qu'on comprenne pourquoi. On tente donc plusieurs
        conteneurs, puis le texte entier de la page.
        """
        def geste(page):
            if not any(h in (page.url or "").lower() for h in AUTH_HOTES):
                return []
            textes = []
            for sel in TUILES_COMPTE:
                try:
                    for el in page.query_selector_all(sel):
                        t = (el.inner_text() or "").strip()
                        if t:
                            textes.append(t)
                except Exception:                             # noqa: BLE001
                    continue
                if textes:
                    break
            if not textes:
                try:
                    textes = [page.inner_text("body") or ""]
                except Exception:                             # noqa: BLE001
                    return []
            vus, comptes = set(), []
            for bloc in textes:
                for m in RE_COURRIEL.findall(bloc):
                    if m.lower() not in vus:
                        vus.add(m.lower())
                        comptes.append(m)
            return comptes

        try:
            return list(self.sur(geste, delai=20.0) or [])
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("👤 relevé des comptes : %s", e)
            return []

    def attendre_les_comptes(self, delai: float = 20.0) -> list:
        """Sonde jusqu'à ce que les tuiles paraissent. `[]` au bout du délai.

        RIEN LU N'EST PAS RIEN À LIRE : on arrive ici juste après un
        `goto(domcontentloaded)`, et les tuiles d'une application monopage ne
        sont pas encore rendues. Conclure au premier sondage ferait dire « la
        page a changé » d'une page qui allait s'afficher.
        """
        fin = time.time() + delai
        while time.time() < fin:
            comptes = self.comptes_proposes()
            if comptes:
                return comptes
            time.sleep(0.5)
        return []

    def cliquer_compte(self, courriel: str) -> tuple[bool, str]:
        """Clique la tuile du compte. Par l'attribut d'abord, par le texte après.

        L'attribut `data-test-id` porte l'adresse EN MINUSCULES quand le texte
        affiché garde sa casse (« jdupont@… » contre « JDupont@… ») : relevé
        sur la page, et c'est le genre d'écart qu'on ne devine pas. D'où les
        trois formes — le drapeau `i` a échoué sous observation là où la forme
        minuscule exacte passait, sans qu'on sache si c'est la version du
        moteur ou le moment du chargement. On ne s'en remet donc pas à lui seul.
        """
        def geste(page):
            # Les adresses ne contiennent pas de guillemet ; on écarte quand
            # même ce qui en contiendrait plutôt que de fabriquer un sélecteur
            # cassé.
            if '"' not in courriel:
                for sel in (f'[data-test-id="{courriel.lower()}"]',
                            f'[data-test-id="{courriel}"]',
                            f'[data-test-id="{courriel}" i]'):
                    try:
                        tuile = page.locator(sel).first
                        if tuile.count() > 0:
                            tuile.click(timeout=3000)
                            return sel
                    except Exception as e:                    # noqa: BLE001
                        self.journal.debug("👤 clic par « %s » : %s", sel, e)
            page.get_by_text(courriel, exact=False).first.click(timeout=3000)
            return "par le texte"

        try:
            par = self.sur(geste, delai=20.0)
        except Exception as e:                                # noqa: BLE001
            return False, f"la tuile « {courriel} » n'a pas pu être cliquée : {e}"
        self.journal.info("👤 compte choisi dans l'application : %s (%s)",
                          courriel, par)
        return True, f"compte « {courriel} » choisi"

    def envoyer(self, texte: str) -> tuple[bool, str]:
        """Tape le message et l'envoie. Rend `(parti, motif)`.

        **ON VÉRIFIE QUE ÇA EST PARTI, ON NE LE SUPPOSE PAS.** On tapait, on
        pressait Entrée, et l'on rendait la main sans regarder. Quand la touche
        ne soumettait pas — un envoi désactivé le temps qu'une pièce monte, un
        champ qui a perdu le focus, une console qui repose son éditeur — le
        message restait DANS LA ZONE DE SAISIE. Rien ne le disait : on partait
        attendre une réponse à un message jamais envoyé, quatre-vingt-dix
        secondes, puis le tour rendait vide.

        Relevé en séance, après une salve d'outils :

            🧠 tour VIDE en 90.2 s [avant=4 · vu=4 · 223 sondages]

        Quatre réponses avant, quatre après : rien n'était parti. Et Copilot
        n'a jamais reçu le résultat de l'appel qu'il avait demandé — ni bon, ni
        refusé.

        Le signe qu'on lit est le seul qui ne dépende d'aucun sélecteur de
        bouton : **la zone de saisie s'est vidée**. Une console qui accepte un
        message le retire toujours du champ.
        """
        def geste(page):
            # ON ÉCRIT PAR LE CLAVIER — ET IL FAUT DIRE POURQUOI, PARCE QUE LA
            # RAISON QUE J'AVAIS ÉCRITE ICI ÉTAIT FAUSSE.
            #
            # J'avais accusé `fill()` : sur un `span[contenteditable]`, il
            # poserait le texte dans le DOM sans déclencher les événements que
            # l'application écoute, laissant son bouton d'envoi inerte. C'est
            # une explication séduisante, et elle est DÉMENTIE. Mesuré sur la
            # vraie console, le 18 août, avec Playwright branché dessus :
            #
            #     fill()       → 1 bouton « Envoyer », ACTIF
            #     insert_text  → 1 bouton « Envoyer », ACTIF
            #
            # Et le cadre de protocole exact qui avait échoué en séance — 158
            # signes, une seule ligne — est parti sans difficulté par `fill` :
            # champ vidé en moins d'une seconde et demie, réponse en cinq.
            #
            # LA CAUSE DE L'ÉCHEC RESTE INCONNUE. Ce qu'on sait : ce n'est ni
            # la méthode de saisie, ni la longueur, ni la forme du message.
            # C'est donc l'ÉTAT de la page à ce moment-là, et c'est ce que
            # `_attendre_le_depart` relève désormais quand ça recommence.
            #
            # On garde `insert_text` : mesuré équivalent, il émet un vrai
            # `beforeinput`/`input` et pose tout le texte d'un coup là où
            # `type()` le fait signe par signe. Ce n'est pas un correctif —
            # c'est simplement la voie la plus proche d'une frappe humaine,
            # et il n'y a aucune raison de préférer l'autre.
            # ON NOTE LES PIÈCES ATTACHÉES **AVANT** D'ENVOYER, ET SUR TOUS
            # LES ENVOIS — y compris ceux qui marchent.
            #
            # `_pourquoi_bloque` les compte déjà, mais seulement quand l'envoi
            # a échoué : un « pièces : 1 » isolé ne prouve rien, faute de savoir
            # combien d'envois RÉUSSIS en portaient aussi. C'est le défaut de
            # tous les relevés qui ne s'écrivent qu'en cas de panne : ils
            # donnent une coïncidence pour une cause.
            #
            # Le relevé est silencieux quand il n'y a rien à joindre, donc sans
            # bruit : la grande majorité des envois ne portent aucune pièce.
            jointes = page.locator(PASTILLE).count()
            if jointes:
                self.journal.info("💬 envoi de %d signes avec %d pièce(s) "
                                  "attachée(s)", len(texte), jointes)
            # AVANT LA FRAPPE, LA SEULE QUESTION EST « LA CONSOLE ÉCRIT-ELLE
            # ENCORE ? ». Le bouton d'arrêt occupe l'emplacement Fluent de
            # l'envoi, et la touche Entrée ne soumet rien pendant une
            # génération.
            #
            # On n'attend PAS le bouton d'envoi ici, et c'est le correctif du
            # 23 août : il n'existe pas tant que le composeur est vide. Il était
            # attendu à cet endroit, donc jamais trouvé, donc cinq secondes
            # perdues à chaque message pour un relevé qui ne relevait rien.
            debut = time.time()
            avant = _attendre_la_generation(page)
            attendu = time.time() - debut
            if attendu > 0.3:
                self.journal.info(
                    "💬 %.1f s d'attente avant d'écrire — %s", attendu,
                    RAISON_BOUTON.get(avant, "état inattendu"))
            champ = _saisie(page)
            champ.click()
            _vider_la_saisie(page, champ)
            page.keyboard.insert_text(texte)
            # LA RÉFÉRENCE, AVANT ENTRÉE — sans elle, le champ vide qu'on
            # lira tout à l'heure ne veut rien dire. Voir
            # `_confirmer_la_saisie` : c'est le défaut qui a coûté le tour
            # vide du 23 août.
            porte, ecart = _confirmer_la_saisie(page, texte)
            if not porte:
                # ET ON NE PRESSE PAS ENTRÉE DANS LE VIDE. La touche ne
                # soumettrait rien ici — mais le focus est ailleurs, et
                # « ailleurs » peut être un bouton de la page.
                self.journal.warning(
                    "💬 la zone de saisie est VIDE après l'insertion de %d "
                    "signes — la frappe n'a pas atterri", len(texte))
            else:
                if ecart:
                    self.journal.info("💬 %s — on envoie quand même, le "
                                      "départ tranchera", ecart)
                # ET C'EST ICI QUE LE BOUTON A UN SENS : le texte est posé,
                # donc la console DOIT montrer un bouton. Mesuré à 41 ms.
                etat = _attendre_le_bouton(page)
                if etat != "actif":
                    self.journal.info(
                        "💬 %d signes dans le champ, et pourtant : %s — on "
                        "presse Entrée quand même, le départ tranchera",
                        len(texte), RAISON_BOUTON.get(etat, "état inattendu"))
                page.keyboard.press("Enter")
            parti, motif = _attendre_le_depart(page, porte)
            if parti:
                return True, ""
            # DERNIER RECOURS : la frappe touche à touche. Ce n'est PAS un
            # correctif visant une cause connue — la cause ne l'est pas — mais
            # une seconde tentative par le chemin le plus lent et le plus
            # proche d'un humain. Elle coûte quelques secondes et récupère
            # peut-être un tour ; ne rien retenter le perd à coup sûr.
            # On ne l'essaie qu'ici, une fois la voie rapide démentie par le
            # champ resté plein — l'inverse ferait payer la lenteur à chaque
            # message pour un défaut qui n'arrive pas toujours.
            #
            # ET PAS SUR N'IMPORTE QUELLE LONGUEUR. Un catalogue d'outils fait
            # plusieurs milliers de signes ; les taper un par un à travers le
            # protocole du navigateur prend des dizaines de secondes, pendant
            # lesquelles la console ne fait RIEN D'AUTRE — elle n'a qu'un fil.
            # Tout le reste attend derrière, et l'application paraît enrayée
            # alors qu'elle recopie patiemment un message.
            if len(texte) > RETAPE_MAX:
                return False, (f"{motif} — et le message fait "
                               f"{len(texte)} signes, trop pour être retapé "
                               f"touche à touche sans bloquer la console")
            # ET CETTE LIGNE NE PRÉJUGE PLUS. Elle disait « le champ n'a pas
            # lâché » quel que soit le motif — or depuis qu'on relève la
            # référence, l'échec le plus fréquent est l'inverse : un champ
            # JAMAIS REMPLI. Deux pannes opposées sous une même phrase, c'est
            # le § 4.1 pris par l'autre bout.
            self.journal.info("💬 l'envoi rapide n'a pas abouti (%s) — on "
                              "retape touche à touche", motif)
            champ = _saisie(page)
            champ.click()
            _vider_la_saisie(page, champ)
            page.keyboard.type(texte)
            # MÊME RÉFÉRENCE POUR LA RETAPE. C'est ici qu'elle compte le plus :
            # la voie lente ne sert QUE dans les états où la frappe se perd, et
            # sans relevé elle rendrait le même faux vert que la voie rapide.
            porte2, _ = _confirmer_la_saisie(page, texte)
            if porte2:
                _attendre_le_bouton(page)
                page.keyboard.press("Enter")
            repris, motif2 = _attendre_le_depart(page, porte2)
            # ET L'ON DIT SI LE RATTRAPAGE A MARCHÉ. Sans cette ligne, le
            # journal s'arrête sur « on retape touche à touche » et l'on ne
            # sait jamais si le message est finalement parti : on lit l'échec
            # de la première tentative et l'on croit avoir lu celui du tour.
            self.journal.info(
                "💬 la retape touche à touche %s",
                "a fonctionné — le message est parti" if repris
                else f"a échoué elle aussi : {motif2}")
            return repris, motif2
        return self.sur(geste, delai=90.0)

    def nouvelle_discussion(self) -> tuple[bool, str]:
        """Repart sur une conversation VIDE, sans fermer le navigateur.

        On revient à l'accueil plutôt que de chercher un bouton « nouvelle
        discussion » : le bouton change de nom et de sélecteur à chaque
        déploiement, l'adresse non. Et la session reste ouverte — c'est tout
        l'intérêt par rapport à `reconnecter()`, qui referme Edge et fait
        repayer l'authentification.

        On attend que la zone de saisie soit là : une page qui charge encore
        n'est pas une discussion neuve, c'est une discussion qu'on ne peut pas
        encore compter.
        """
        def geste(page):
            page.goto(ACCUEIL, wait_until="domcontentloaded", timeout=60000)
            fin = time.time() + 30.0
            while time.time() < fin:
                try:
                    _saisie(page)
                    return True, "discussion neuve"
                except Exception:                             # noqa: BLE001
                    page.wait_for_timeout(250)
            return False, ("la page d'accueil s'est ouverte mais aucune zone "
                           "de saisie n'est apparue en 30 s")
        return self.sur(geste, delai=120.0)

    def reponse(self) -> str:
        """Le texte de la dernière réponse. "" si rien encore.

        **LE MÊME SÉLECTEUR QUE `compter_reponses`, et retenu une fois pour
        toutes.** Chacune des deux choisissait le sien, à chaque appel, en
        prenant « le premier de la table qui trouve quelque chose ». Or la
        table descend du plus précis au plus large, et le plus précis
        n'est pas toujours là : entre l'envoi et la réponse, `markdown-reply`
        est absent une fraction de seconde, et l'on tombait sur un conteneur
        de repli.

        Deux conséquences, toutes deux constatées :

        • le compte sautait — mesuré 0, puis 2, puis 1 — parce qu'il ne
          comptait pas la même chose d'un sondage à l'autre ;
        • le texte rendu pouvait être TOUTE LA CONVERSATION, et l'assistant
          reprononçait alors l'intégralité des échanges, cumulés.

        On résout donc UNE fois, on retient, et les deux méthodes lisent le
        même. Si ce sélecteur disparaît pour de bon, on rouvre le choix — mais
        jamais au milieu d'une réponse.
        """
        def geste(page):
            sel = self._selecteur_reponse(page)
            if not sel:
                return ""
            blocs = page.locator(sel)
            return blocs.last.inner_text() if blocs.count() else ""
        return self.sur(geste)

    def _selecteur_reponse(self, page) -> str:
        """Celui qui désigne les réponses sur CETTE page. Retenu.

        Le premier de la table qui trouve quelque chose — mais une seule fois.
        Rechoisir à chaque appel faisait alterner entre un sélecteur de bulle
        et un conteneur de conversation, sans que rien ne le dise.
        """
        # ON REPART TOUJOURS DU PLUS PRÉCIS. J'avais d'abord RETENU le premier
        # sélecteur qui répondait, pour que le compte et le texte soient
        # d'accord — et c'était pire : juste après l'envoi, le seul présent est
        # le conteneur LARGE, puisque la bulle de réponse n'existe pas encore.
        # On s'accrochait donc au plus mauvais, au pire moment, et pour tout le
        # reste de la session. C'est de là que venaient l'étiquette « Copilot
        # said: » et la bulle « En cours de traitement… » dans ce qui partait
        # en synthèse.
        retenu = getattr(self, "_sel_reponse", "")
        for sel in REPONSE:
            try:
                if page.locator(sel).count():
                    if sel != retenu:
                        self._sel_reponse = sel
                        # ON DIT LEQUEL RÉPOND. Quand la lecture rapporte
                        # toute la conversation au lieu d'une réponse, c'est
                        # cette ligne qui le prouve — et sans elle on cherche
                        # le défaut dans la lecture alors qu'il est dans le
                        # choix du sélecteur.
                        self.journal.info(
                            "💬 les réponses se lisent par « %s »%s", sel,
                            "" if sel == REPONSE[0] else
                            " — un REPLI, moins précis que "
                            f"« {REPONSE[0]} » : si l'assistant reprononce "
                            "d'anciens échanges, c'est par là")
                    return sel
            except Exception:                                 # noqa: BLE001
                continue
        return ""

    def compter_reponses(self) -> Optional[int]:
        """Combien de réponses la page porte. `None` quand on ne sait pas.

        C'est ce qui permet d'attendre la RÉPONSE NEUVE plutôt que de relire la
        dernière — qui est encore la précédente tant que Copilot n'a pas
        commencé à écrire. Sans ce compte, chaque tour reprononçait
        l'intégralité du tour d'avant, et de plus en plus long.

        **`None` et non `0`.** Rendre zéro dans les deux cas mettait « aucune
        réponse » et « je ne sais pas compter » sous la même valeur — deux
        choses différentes sous un même nom, l'invariant 8 sur un entier. Une
        conversation neuve porte légitimement zéro réponse, et l'appelant qui
        lisait cela pour « on ne sait pas » repartait lire le bloc d'avant.
        """
        def geste(page):
            sel = self._selecteur_reponse(page)
            return page.locator(sel).count() if sel else 0
        try:
            return int(self.sur(geste, delai=20.0) or 0)
        except Exception as e:                                # noqa: BLE001
            # PAS EN `debug`. Ce `None` débranche le mécanisme entier — c'est
            # sur ce compte que repose la distinction entre « la réponse d'
            # avant » et « la mienne ». Muet, l'appelant se rabat sur un repli
            # moins sûr sans que personne sache pourquoi, et l'on cherche la
            # panne dans la lecture alors qu'elle est dans le comptage. On ne
            # le dit qu'UNE FOIS : à quatre sondages par seconde, le répéter
            # noierait le journal.
            if not self._comptage_muet:
                self._comptage_muet = True
                self.journal.warning(
                    "💬 la page ne se laisse plus compter (%s) — la lecture "
                    "passe en repli, et c'est de là que viendra tout décalage "
                    "de réponse", e)
            return None

    def en_cours(self) -> bool:
        """La console est-elle encore en train d'écrire ?

        **VISIBLE, et pas seulement présent.** Le bouton d'envoi et le bouton
        d'arrêt occupent le même emplacement Fluent : un nœud d'arrêt laissé
        dans le document mais masqué ferait tenir chaque tour jusqu'au bout des
        trois minutes.
        """
        def geste(page):
            return bool(_premier_visible(page, ARRET))
        return self.sur(geste)

    def coller(self, octets: bytes, nom: str, mime: str) -> tuple[bool, str]:
        """Colle une image SANS fichier ni presse-papier.

        On attend la PASTILLE avant de rendre la main : le collage est traité
        par l'application de la page, de façon asynchrone. Rendre trop tôt
        ferait envoyer le message avant que la pièce n'y soit rattachée.
        """
        b64 = base64.b64encode(octets).decode("ascii")

        def geste(page):
            avant = page.locator(PASTILLE).count()
            for essai in range(COLLAGE_ESSAIS):
                erreur = page.evaluate(JS_COLLER,
                                       [b64, nom, mime, list(SAISIE)])
                if erreur != "PERSONNE":
                    if erreur:
                        return False, erreur
                    break
                # PERSONNE N'A PRIS LE COLLAGE : la page n'est pas encore
                # vivante. On réessaie plutôt que d'aller attendre quinze
                # secondes une pastille qui ne viendra pas.
                if essai < COLLAGE_ESSAIS - 1:
                    self.journal.info(
                        "🖼 collage non intercepté (essai %d/%d) — la page "
                        "n'est pas encore vivante, on réessaie",
                        essai + 1, COLLAGE_ESSAIS)
                    page.wait_for_timeout(COLLAGE_PAUSE_MS)
            else:
                # ON COLLE QUAND MÊME, ET C'EST DÉLIBÉRÉ. `preventDefault` est
                # un indice très sûr — mesuré — mais ce n'est qu'un indice :
                # une version de la console qui traiterait le collage sans
                # l'annuler ferait refuser un collage parfaitement bon. On se
                # sert du signal pour RETENTER TÔT, jamais pour renoncer. Une
                # supposition fausse coûte alors quelques secondes, pas la
                # fonction.
                self.journal.warning(
                    "🖼 collage jamais intercepté après %d essais — on tente "
                    "quand même et l'on s'en remet à la pastille",
                    COLLAGE_ESSAIS)
            return _attendre_pastille(page, avant, "image collée en mémoire")
        return self.sur(geste, delai=30.0 + COLLAGE_ESSAIS * 2)

    def joindre(self, chemins: list) -> tuple[bool, str]:
        """Remplit le champ de fichier caché — pas de dialogue système.

        **ON ATTEND LA PASTILLE ICI AUSSI**, exactement comme au collage, et
        pour la même raison : `set_input_files` rend la main dès que le champ
        est rempli, mais la console TÉLÉVERSE ensuite, de façon asynchrone.
        Rendre tout de suite laissait envoyer le message pendant le
        téléversement — Copilot recevait le texte sans le fichier, et
        répondait qu'il n'avait rien reçu.

        Le collage attendait déjà ; le dépôt par chemin, non. Deux chemins pour
        la même chose, et un seul des deux tenait la promesse.
        """
        def geste(page):
            avant = page.locator(PASTILLE).count()
            page.locator(FICHIER).last.set_input_files(
                [str(c) for c in chemins], timeout=5000)
            return _attendre_pastille(
                page, avant, f"{len(chemins)} fichier(s) joint(s)",
                combien=len(chemins))
        return self.sur(geste, delai=30.0)

    def axes(self, libelle_menu: str) -> list:
        """Les options d'un axe de la console — modèle, vitesse.

        Deux axes INDÉPENDANTS : relever l'un ne doit pas faire perdre l'autre
        (§ 6.5). D'où un relevé par axe plutôt qu'un seul qui rendrait tout.
        """
        def geste(page):
            menu = page.locator(f'[aria-label="{libelle_menu}"]')
            if not menu.count():
                return []
            menu.first.click()
            page.wait_for_timeout(400)
            items = page.locator('[role="menuitem"], [role="option"]')
            noms = [items.nth(i).inner_text().strip()
                    for i in range(items.count())]
            page.keyboard.press("Escape")
            return [n for n in noms if n]
        return self.sur(geste)

    def interrompre(self) -> None:
        """Le MÊME bouton que `en_cours()`, par la MÊME table.

        Deux listes de libellés pour un seul bouton, c'est une occasion d'en
        réparer une et d'oublier l'autre — et l'on aurait alors un « Arrêter »
        d'interface qui ne coupe rien, sans que rien ne le dise.
        """
        def geste(page):
            sel = _premier_visible(page, ARRET)
            if sel:
                page.locator(sel).first.click(timeout=2000)
        try:
            self.sur(geste, delai=5.0)
        except Exception:                                     # noqa: BLE001
            pass


def _etat(el) -> Optional[bool]:
    """L'état d'une bascule Fluent. `None` quand on ne sait pas.

    Deux attributs selon le composant retenu, essayés dans cet ordre plutôt
    qu'un supposé : se tromper rend `None`, qu'on lisait comme « éteint » — et
    un bouton déjà allumé se faisait alors éteindre.
    """
    for attr in ("aria-pressed", "aria-checked"):
        v = el.get_attribute(attr)
        if v is not None:
            return v.lower() == "true"
    return None


def _saisie(page):
    for sel in SAISIE:
        champ = page.locator(sel)
        if champ.count():
            return champ.last
    # ON DIT OÙ L'ON EST. « Aucune zone de saisie trouvée » se lit comme un
    # sélecteur périmé, et l'on part recalibrer la page — alors que neuf fois
    # sur dix la console attend simplement qu'on se connecte. Les deux erreurs
    # portaient le même texte et ne se corrigent pas au même endroit.
    raise RuntimeError("aucune zone de saisie trouvée — " + _ou_suis_je(page))


# Le temps qu'on laisse au champ pour se vider. Une console qui accepte le
# message le retire tout de suite ; au-delà, ce n'est pas de la lenteur, c'est
# un refus — et l'attendre plus longtemps ne fait que retarder ce qu'on sait.
DEPART_DELAI_S = 5.0


def _vider_la_saisie(page, champ) -> None:
    """Vide le champ PAR LE CLAVIER — pour la même raison qu'on y écrit ainsi.

    Un `fill("")` retirerait le texte du DOM sans que la page le sache, et
    l'on repartirait avec une application qui croit son champ encore plein.
    « Tout sélectionner » puis « Supprimer » sont deux vraies touches.
    """
    try:
        champ.press("Control+a")
        page.keyboard.press("Delete")
    except Exception:                                         # noqa: BLE001
        # Le champ vient d'apparaître ou de changer d'identité : il n'y a rien
        # à vider, et l'insertion qui suit fera le travail.
        pass


# CE QUE REND CE RELEVÉ : « actif », « inactif », « génère » ou « absent ».
#
# LA QUATRIÈME VALEUR EST NEUVE, ET C'EST ELLE QUI MANQUAIT. L'ancienne version
# rendait « absent » dès qu'aucun bouton ne portait *envoyer/send*, et le
# journal en imprimait une seule cause — « la page se remontait ». Or
# `en_cours()` l'écrit deux cents lignes plus bas, et c'est mesuré :
#
#     Le bouton d'envoi et le bouton d'arrêt occupent le MÊME emplacement
#     Fluent.
#
# « Absent » est donc l'état NORMAL pendant que la console écrit. Un relevé qui
# range sous un même mot « le composeur se remonte pour une demi-seconde » et
# « la console génère depuis une minute » ne peut rien diagnostiquer — et il
# affirmait la première, qui est la seule des deux à ne demander aucun geste.
#
# La table d'arrêt est PASSÉE EN ARGUMENT, jamais recopiée ici : `interrompre`
# le dit déjà pour elle-même — deux listes pour un seul bouton, c'est une
# occasion d'en réparer une et d'oublier l'autre.
#
# VISIBLE, et pas seulement présent, pour la raison de `_premier_visible` : un
# nœud d'arrêt laissé dans le document mais masqué ferait conclure à une
# génération éternelle, et l'on n'enverrait plus jamais rien.
JS_BOUTON_ENVOI = """
(arret) => {
  const b = [...document.querySelectorAll('button')].filter(x => {
    const l = (x.getAttribute('aria-label') || x.title || '').toLowerCase();
    return l.includes('envoyer') || l.includes('send');
  });
  if (b.length) {
    return b.some(x => !(x.disabled || x.getAttribute('aria-disabled') === 'true'))
           ? "actif" : "inactif";
  }
  for (const sel of arret) {
    let n = null;
    try { n = document.querySelector(sel); } catch (e) { continue; }
    if (n && n.getClientRects().length) return "génère";
  }
  return "absent";
}
"""

# Ce qu'on laisse au bouton d'envoi pour exister et s'activer **UNE FOIS LE
# TEXTE POSÉ**. Mesuré sur la vraie console le 23 août : 41 MILLISECONDES entre
# `insert_text` et « actif ». Cinq secondes sont donc immensément larges — et
# c'est voulu : ce délai ne se paie que dans le cas anormal, puisqu'on sort dès
# que le bouton est actif.
BOUTON_DELAI_S = 5.0

# ET LA GÉNÉRATION A SON PROPRE BUDGET, parce qu'elle a sa propre cure.
#
# Une console qui écrit n'est pas une console en panne : elle finira, et le
# bouton d'envoi reprendra sa place. Lui appliquer les cinq secondes du
# remontage revenait à presser Entrée dans une génération en cours — la touche
# ne soumet rien, et l'on partait attendre une réponse à un message resté là.
#
# `_poser_la_page` (mod.py) attend déjà que le compte se stabilise avant
# d'envoyer ; ce délai-ci n'est que le filet des cas qui débordent son budget.
# Il est LONG, et c'est délibéré : la console n'a qu'un fil, mais attendre
# quarante-cinq secondes coûte un tour lent, là où envoyer dans le vide coûte
# le tour tout entier.
GENERATION_DELAI_S = 45.0

# CE QUE CHAQUE ÉTAT VEUT DIRE — ET RIEN DE PLUS QUE CE QU'ON SAIT.
#
# La ligne de journal disait « la page se remontait » quel que soit l'état vu.
# Et « absent » était pris pour une anomalie alors que c'est l'état ORDINAIRE
# d'un composeur vide — voir la table de mesure ci-dessous.
RAISON_BOUTON = {
    "actif": "le bouton d'envoi est prêt",
    "inactif": "le bouton est là mais désactivé — pièce en cours de "
               "téléversement, ou saisie pas encore prise en compte",
    "génère": "la console écrivait encore : le bouton d'arrêt occupait la "
              "place de l'envoi",
    "absent": "aucun bouton d'envoi — c'est l'état NORMAL d'un composeur vide",
    "illisible": "la page n'a pas répondu au relevé",
}


# ============================================================================
# LE BOUTON D'ENVOI SUIT LE CONTENU DU CHAMP — ET TOUT DÉCOULE DE LÀ
# ============================================================================
# MESURÉ sur la vraie console le 23 août 2026, en tapant sans envoyer :
#
#     composeur VIDE        → bouton « absent »
#     9 signes insérés      → le bouton EXISTE, « actif » en 0,041 s
#     composeur revidé      → bouton « absent »
#
# **M365 ne rend aucun bouton d'envoi tant que le composeur est vide.** Ce
# n'est pas une panne, ce n'est pas un remontage : c'est le repos.
#
# D'où le défaut, et il était structurel : `_attendre_le_bouton` était appelée
# AVANT la frappe. Elle attendait donc un bouton qui ne PEUT PAS exister à cet
# instant, brûlait ses cinq secondes à chaque envoi, et concluait « absent » —
# ce que le journal d'août portait à chaque message :
#
#     💬 bouton d'envoi absent après 5.0 s d'attente
#
# Cinq secondes perdues par message, et un relevé qui ne relevait rien. La
# mesure d'origine — « + 0,0 s aucun bouton, + 0,5 s ACTIF » — avait été prise
# juste après un COLLAGE : une pièce attachée rend le composeur non vide, donc
# le bouton apparaît. On l'avait généralisée au cas du composeur vide, où elle
# ne vaut pas.
#
# La séparation est donc celle-ci, et elle suit ce que la page fait :
#
#   • AVANT la frappe, la seule question est « la console écrit-elle
#     encore ? » — parce que la touche Entrée ne soumet rien pendant une
#     génération. C'est `_attendre_la_generation` ;
#   • APRÈS la frappe, le bouton devient un vrai signe : le texte est là, donc
#     le bouton doit être là. C'est `_attendre_le_bouton`, et c'est le seul
#     endroit où sa réponse a un sens.
# ============================================================================


def _attendre_la_generation(page) -> str:
    """Attend que la console ait FINI d'écrire. Rend ce qu'on a vu en dernier.

    Le bouton d'envoi et le bouton d'arrêt occupent le même emplacement Fluent
    (voir `en_cours`) : pendant une génération il n'y a pas de bouton d'envoi,
    et presser Entrée ne soumet rien. On attend donc — c'est la seule des
    causes qui se soigne en patientant, et elle dure ce qu'elle dure.

    On n'ÉCHOUE PAS sur ce délai. Une console qui n'exposerait aucun bouton
    d'arrêt sous ce nom doit continuer de marcher : on attend, on note, on
    tente quand même.

    **REND « génère » DÈS QU'ON A DÛ ATTENDRE**, et pas l'état de sortie. Le
    reproche fait à `_pourquoi_bloque` vaut ici mot pour mot : un relevé pris à
    la sortie de l'attente dit « le bouton est prêt » — parfaitement vrai, et
    parfaitement inutile, parce qu'il ne décrit plus l'instant qui a fait
    attendre. Le banc l'a repris en flagrant délit.
    """
    depart = time.time()
    fin = depart + GENERATION_DELAI_S
    vu, patiente = "absent", False
    while time.time() < fin:
        try:
            vu = page.evaluate(JS_BOUTON_ENVOI, list(ARRET))
        except Exception:                                     # noqa: BLE001
            return "illisible"
        if vu != "génère":
            return "génère" if patiente else vu
        patiente = True
        page.wait_for_timeout(150)
    return vu


def _attendre_le_bouton(page) -> str:
    """**LE TEXTE ÉTANT POSÉ**, attend que le bouton d'envoi soit ACTIF.

    **NE S'APPELLE QU'APRÈS LA FRAPPE**, et c'est tout le correctif : le bouton
    suit le contenu du champ (voir la table de mesure au-dessus de
    `_attendre_la_generation`). Avant la frappe il est ABSENT par construction,
    et l'attendre là brûlait cinq secondes par message pour ne rien apprendre.

    Ici, il est un vrai signe : le texte est dans le composeur, donc la console
    doit montrer un bouton. Mesuré, 41 ms après `insert_text`. S'il tarde, c'est
    que la console n'a pas encore pris la saisie en compte, ou qu'une pièce
    monte encore — et presser Entrée maintenant ne soumettrait rien.

    On n'ÉCHOUE PAS dessus : le bouton reste un indice, jamais un verdict. La
    preuve d'envoi est le champ qui se vide (`_attendre_le_depart`), et c'est
    elle qui tranche. On attend, on note, on tente.
    """
    fin = time.time() + BOUTON_DELAI_S
    etat = "absent"
    while time.time() < fin:
        try:
            etat = page.evaluate(JS_BOUTON_ENVOI, list(ARRET))
        except Exception:                                     # noqa: BLE001
            return "illisible"
        if etat == "actif":
            return etat
        page.wait_for_timeout(50)
    return etat


def _norme(texte: str) -> str:
    """Le texte réduit à ce qui se compare d'un champ à l'autre.

    `inner_text()` d'un `contenteditable` ne rend pas ce qu'on y a inséré au
    signe près : les retours deviennent des `<br>` puis des `\\n`, l'éditeur
    ajoute ou retire un blanc de queue. Comparer brut ferait échouer des envois
    parfaitement bons — et un critère qui refuse le cas normal est pire que
    celui qu'il remplace.
    """
    return " ".join((texte or "").split())


def _confirmer_la_saisie(page, texte: str) -> tuple[bool, str]:
    """LE TEXTE EST-IL VRAIMENT DANS LE CHAMP ? Rend `(porte, ecart)`.

    **C'EST LA RÉFÉRENCE QUI MANQUAIT**, et son absence est la cause du tour
    vide relevé en séance :

        💬 bouton d'envoi absent après 5.0 s d'attente
        🧠 tour VIDE en 35.1 s [sortie=coupé · avant=4 · vu=4 · len(texte)=0]

    `avant=4 · vu=4` : le compte de réponses n'a jamais bougé, donc rien n'est
    jamais parti. Et pourtant la boucle de lecture a tourné trente-cinq
    secondes — ce qui, par `mod.py`, ne se produit QUE si l'envoi s'est déclaré
    réussi. `envoyer` a donc affirmé un départ qui n'a pas eu lieu.

    Le chemin est celui-ci : `page.keyboard.insert_text` écrit dans CE QUI A LE
    FOCUS. Si le composeur se remonte entre le clic et l'insertion, le focus
    retombe sur le document, le texte ne va nulle part, Entrée ne soumet rien —
    et le champ neuf est vide. `_attendre_le_depart` lisait cette vacuité comme
    une preuve d'envoi, alors qu'elle est la signature d'un message JAMAIS
    TAPÉ. Les deux états sont indiscernables sans ce relevé-ci.

    **TROIS VERDICTS, ET UN SEUL EST UN ÉCHEC CERTAIN** — parce qu'un critère
    trop strict casserait tous les envois pour réparer ceux qui échouent :

      • champ vide → certain : rien n'a été tapé, il n'y a rien à envoyer ;
      • champ qui porte notre texte → la référence est établie, `ecart` est "" ;
      • champ qui porte AUTRE CHOSE → on le NOMME dans `ecart` et l'on tente
        quand même : nous lisons peut-être mal un éditeur qui décore ce qu'il
        reçoit, et `_attendre_le_depart` tranchera sur une référence non vide.
    """
    try:
        vu = _saisie(page).inner_text() or ""
    except Exception:                                         # noqa: BLE001
        # On ne sait pas LIRE le champ. Ce n'est pas « il est vide » — les deux
        # se confondraient à nouveau, et du mauvais côté : on refuserait des
        # envois valides sur une page qu'on lit mal. Bénéfice du doute.
        return True, ""
    if not _norme(vu):
        return False, ""
    if _norme(texte) not in _norme(vu):
        return True, (f"le champ porte {len(vu)} signes là où l'on en a "
                      f"inséré {len(texte)}")
    return True, ""


def _attendre_le_depart(page, avait: bool) -> tuple[bool, str]:
    """La zone de saisie s'est-elle vidée ? Preuve d'envoi — SI elle était pleine.

    On ne cherche PAS le bouton d'envoi ni un accusé quelconque : les deux
    dépendent de sélecteurs que la console change sans prévenir. Le champ vide,
    lui, est une propriété du comportement et non de l'habillage.

    **MAIS IL NE PROUVE RIEN TOUT SEUL.** Un champ vide après Entrée a deux
    causes, et l'ancienne version les confondait : le message est parti, ou le
    message n'y a jamais été mis. `avait` est la référence — voir
    `_confirmer_la_saisie` — et sans elle ce relevé se tait plutôt que
    d'affirmer. C'est le piège § 4.1 de `REPRISE.md` : un critère vert qui
    affirme une fausse raison est pire qu'un critère absent, parce qu'il sert
    de preuve.

    **LE CHAMP DISPARU N'EST PLUS UN SUCCÈS.** Il rendait « parti » sur le
    raisonnement « il n'y a plus rien qui retienne le message » — une
    inférence, pas une observation, et fausse précisément quand le composeur se
    remonte. On continue de sonder : un composeur qui se remonte revient, et
    l'on conclura sur ce qu'il portera. S'il ne revient pas, c'est un échec, et
    la retape le dira bruyamment plutôt que de laisser croire.
    """
    if not avait:
        return False, ("le texte n'était pas dans la zone de saisie avant "
                       "Entrée — un champ vide ne prouve alors AUCUN envoi, "
                       "c'est la signature d'une frappe qui n'a pas atterri")
    fin = time.time() + DEPART_DELAI_S
    reste, disparu = "", False
    while time.time() < fin:
        try:
            reste = (_saisie(page).inner_text() or "").strip()
            disparu = False
        except Exception:                                     # noqa: BLE001
            disparu = True
            page.wait_for_timeout(150)
            continue
        if not reste:
            return True, ""
        page.wait_for_timeout(150)
    if disparu:
        return False, ("la zone de saisie a disparu de la page et n'est pas "
                       f"revenue en {DEPART_DELAI_S:.0f} s — rien ne prouve "
                       "que le message soit parti")
    return False, (f"le message est resté dans la zone de saisie après "
                   f"{DEPART_DELAI_S:.0f} s ({len(reste)} caractères) — "
                   f"{_pourquoi_bloque(page)}")


def _pourquoi_bloque(page) -> str:
    """L'ÉTAT DE LA PAGE au moment où l'envoi n'a pas eu lieu.

    LA CAUSE EST INCONNUE, ET CE RELEVÉ EST LA SEULE FAÇON DE LA TROUVER.

    Mesuré le 18 août sur la vraie console : ni la méthode de saisie, ni la
    longueur, ni la forme du message n'expliquent l'échec — `fill()` comme
    `insert_text` activent le bouton d'envoi, et le cadre de protocole exact
    qui avait échoué en séance part sans difficulté. Ce qui reste, c'est
    l'état de la page à cet instant-là, et il ne se devine pas : il se
    relève.

    Trois questions, celles qui séparent les hypothèses restantes :

      • le bouton d'envoi est-il là, et ACTIF ? S'il est actif, ce n'est pas
        l'application qui refuse — c'est la touche qui n'arrive pas ;
      • une boîte de dialogue s'est-elle ouverte par-dessus ? Elle volerait le
        clavier sans rien changer au champ ;
      • une pièce jointe est-elle en cours de téléversement ? La console
        désactive l'envoi le temps qu'elle monte.

    Ne lève jamais : un diagnostic qui tombe en panne au moment d'expliquer
    une panne ne vaut rien.
    """
    try:
        return page.evaluate("""() => {
            const env = Array.from(document.querySelectorAll('button')).filter(
                b => /envoy|send/i.test((b.getAttribute('aria-label')||'')
                     + (b.getAttribute('data-testid')||'')
                     + (b.className||'').toString()));
            const actifs = env.filter(
                b => !b.disabled && b.getAttribute('aria-disabled') !== 'true');
            const modales = document.querySelectorAll(
                '[role="dialog"], [role="alertdialog"], [aria-modal="true"]');
            const focus = document.activeElement;
            return 'bouton d\\'envoi : ' + env.length + ' dont ' + actifs.length
                 + ' actif(s) · dialogue(s) ouvert(s) : ' + modales.length
                 + ' · focus sur : ' + (focus ? (focus.id || focus.tagName) : '?')
                 + ' · pièces : ' + document.querySelectorAll(
                       '[data-testid="attachment"], [aria-label*="ièce jointe"]'
                   ).length
                 + ' · adresse : ' + location.pathname;
        }""")
    except Exception as e:                                    # noqa: BLE001
        return f"et l'état de la page n'a pas pu être relevé ({e})"


def _premier_visible(page, selecteurs) -> str:
    """Le premier sélecteur de la table qui désigne un élément VISIBLE.

    Visible, et pas seulement présent : la page d'authentification Microsoft
    garde `#i0116` et `#i0118` dans le document aux deux étapes, et n'affiche
    que celui de l'étape en cours. Compter les présences ferait conclure
    « il y a un champ de mot de passe » sur l'écran de l'identifiant, et l'on
    taperait le secret dans le formulaire d'avant.
    """
    for sel in selecteurs:
        try:
            el = page.locator(sel).first
            if el.count() and el.is_visible():
                return sel
        except Exception:                                     # noqa: BLE001
            continue
    return ""


def _lire_defi(page) -> str:
    """Le nombre de la correspondance MFA, ou "". Ne lève jamais.

    Les identifiants connus d'abord ; à défaut, on cherche un nombre de deux ou
    trois chiffres DANS le conteneur d'authentification, jamais dans la page
    entière — un `^\\d{2,3}$` lâché partout attraperait le premier badge venu.
    """
    for sel in DEFI_MFA:
        try:
            el = page.locator(sel).first
            if el.count() and el.is_visible():
                texte = (el.inner_text() or "").strip()
                if RE_DEFI.match(texte):
                    return texte
        except Exception:                                     # noqa: BLE001
            continue
    for contenant in ("#idDiv_RemoteNGC_PollingDescription",
                      "#idRichContext_Container", "#idDiv_SAOTCAS_Description",
                      "[role='main']"):
        try:
            zone = page.locator(contenant).first
            if not zone.count():
                continue
            for brut in (zone.inner_text() or "").split():
                if RE_DEFI.match(brut.strip()):
                    return brut.strip()
        except Exception:                                     # noqa: BLE001
            continue
    return ""


def _ou_suis_je(page) -> str:
    """L'adresse, et le verdict qui va avec. Ne lève jamais."""
    try:
        adresse = page.url or "?"
    except Exception:                                         # noqa: BLE001
        return "et la page ne dit même pas son adresse"
    if any(m in adresse.lower()
           for m in ("login", "signin", "sign-in", "oauth", "authorize")):
        return (f"la console est sur la page de CONNEXION ({adresse}). "
                "Coche « Fenêtre visible » dans l'onglet Cerveau et "
                "connecte-toi une fois : le profil Edge retiendra la session.")
    return (f"la console est sur {adresse} — la page a peut-être changé. "
            "Les sélecteurs de ce module sont datés de leur relevé ; il faut "
            "les reprendre sur la page en fenêtre visible.")


__all__ = ["Console", "SAISIE", "REPONSE", "ARRET", "TEMPORAIRE", "JS_COLLER",
           "AUTH_HOTES", "RE_COURRIEL", "TUILES_COMPTE",
           "IDENTIFIANT", "MOT_DE_PASSE", "VALIDER", "KMSI_CASE", "DEFI_MFA",
           "RE_DEFI",
           "PRET", "COMPTE", "SAISIE_ID", "SAISIE_MDP", "MFA", "KMSI",
           "INCONNU", "HORS_LIGNE"]
