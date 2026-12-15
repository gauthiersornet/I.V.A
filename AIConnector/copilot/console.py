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

# ============================================================================
# LA CONVERSATION SE LIT PAR ÉCHANGES, PAS PAR BULLES
# ============================================================================
# RELEVÉ SUR LA VRAIE CONSOLE LE 21 SEPTEMBRE 2026 (m365.cloud.microsoft/chat,
# session ouverte, sonde MutationObserver posée AVANT l'envoi et relue après).
# Chaque question et sa réponse vivent dans UN conteneur :
#
#   div[data-testid="m365-chat-llm-web-ui-chat-message"][data-message-index="N"]
#     ├─ [data-testid="chatQuestion"] › [data-testid="chatOutput"]
#     │      ce qu'on a envoyé, EN ENTIER : 4 775 signes relus sur 4 774 envoyés
#     └─ [data-testid="copilot-message-reply-div"]        ← la réponse
#          ├─ h6#copilot-message-…-title  « Copilot said: »
#          ├─ … [data-testid="markdown-reply"]   (zéro, une, ou PLUSIEURS)
#          └─ [role="toolbar"] › [data-testid="CopyButtonTestId"]
#                 n'existe qu'une fois la réponse FINIE
#
# Ce conteneur a trois propriétés que la bulle `markdown-reply` n'a pas, et ce
# sont exactement celles qui manquaient :
#
#   • il PARAÎT À L'ENVOI — mesuré 100 à 360 ms après Entrée, AVANT que
#     Copilot ait écrit quoi que ce soit, et en même temps que le bouton
#     d'arrêt. Compter les conteneurs, c'est compter les messages PARTIS ;
#   • il est INDEXÉ, et l'index ne bouge pas : `data-message-index` va de 0 à
#     N dans l'ordre d'envoi, et repart de 0 sur une discussion neuve ;
#   • il ne DISPARAÎT PAS. La bulle `markdown-reply`, elle, s'efface une
#     fraction de seconde au début d'une réponse (mesuré : présente à
#     t+0,5 s, absente à t+0,7 s, de retour à t+1,7 s), et une seule réponse
#     peut en porter TROIS — deux vides et une pleine, relevé sur une réponse
#     qui produisait un fichier. C'est de là que venait le compte « 0, puis 2,
#     puis 1 » : on comptait des bulles qui naissent, meurent et se
#     dédoublent, et l'on prenait ce bruit pour des réponses.
#
# ET LE TEXTE D'UNE RÉPONSE N'EST PAS TOUJOURS DANS `markdown-reply`. Relevé
# sur « Le fichier « essai-iva.docx » généré a été enregistré automatiquement
# dans OneDrive. » : cette phrase vit dans un simple <div>, hors de toute
# bulle ; les trois `markdown-reply` de cet échange portaient « », « » et
# « essai-iva.docx ». Lire la bulle rendait donc une réponse VIDE sur une
# réponse pleine — un tour vide pour l'utilisateur, alors que Copilot venait
# de lui dire où était son document.
#
# On lit donc la zone de réponse ENTIÈRE, et l'on en retire ce qui n'est pas
# de la parole : le titre « Copilot said: », les boutons (« Raisonnement
# terminé dans 2 étapes », « Ouvrir l'aperçu »), la barre d'outils, les
# suggestions de suite, les sources. C'est `BRUIT`, et c'est une table comme
# les autres : elle changera avec la page, et rien d'autre ne changera.
ECHANGE = '[data-testid="m365-chat-llm-web-ui-chat-message"]'
QUESTION = '[data-testid="chatOutput"]'
# La zone de réponse d'un échange, du plus précis au plus large. Le dernier
# est l'article de Copilot LUI-MÊME — bordé par son `aria-labelledby`, jamais
# le conteneur de conversation qui a fait reprononcer tout l'historique.
REPLIQUE = ('[data-testid="copilot-message-reply-div"]',
            '[data-testid="copilot-message-div"]',
            '[role="article"][aria-labelledby^="copilot-message"]')
# Ce qui, dans la zone de réponse, n'est PAS de la parole.
#
# `narrator-announcement` EN TÊTE, et c'est la séance réelle qui l'a imposé :
# le premier passage du vrai connecteur a PRONONCÉ « Collecte des détails. »,
# « Veuillez patienter quelques secondes… », « Enquête en cours. », « Mise en
# file d'attente des éléments… » avant chaque réponse — deux fois chacun, avec
# leurs points de suspension animés. Relevé sur la page le 21 septembre 2026 :
# ces textes vivent dans un `div[aria-live="polite"][aria-atomic="true"]
# [data-testid="narrator-announcement"]`, posé DANS la zone de réponse pendant
# la première seconde, puis retiré. C'est une annonce pour le lecteur d'écran,
# pas une parole de Copilot ; la confirmation de première phrase de `mod._lire`
# (« le texte doit survivre à un second sondage ») ne l'arrêtait pas, parce
# qu'elle survit et grandit — d'un point.
BRUIT = ('[data-testid="narrator-announcement"]', '[aria-live]',
         'h1, h2, h3, h4, h5, h6', 'button', '[role="toolbar"]',
         '[data-testid="chat-suggestion"]', '[data-testid="foot-note-div"]',
         '[data-testid*="sources"]',
         # LES CITATIONS D'UN ASSISTANT QUI CHERCHE — mesuré le 25 septembre
         # 2026 sur AI Learning Advisor : « microsoft », « References »,
         # « Microsoft Learn : … » vivent dans des `fai-BebopCitation`, et
         # l'état de sa recherche (« Recherche de « … » ») dans un bloc
         # `role="status"`. Ni l'un ni l'autre n'est de la parole.
         '[class*="BebopCitation"]', '[role="status"]',
         '[class*="SearchStatus"]', '[class*="searchStatus"]')
# L'EN-TÊTE D'UNE RÉPONSE D'ASSISTANT — mesuré le 25 septembre 2026 avec
# « Prompt Coach » : la zone de réponse commence par `h6.fai-CopilotMessage__
# accessibleHeading` (« Prompt Coach said: », déjà du BRUIT par la règle des
# titres) puis par `div.fai-CopilotMessage__name` (« Prompt Coach »), le nom
# affiché au-dessus du texte. Il partait à la synthèse — rapporté : « le nom
# de l'assistant part dans la synthèse vocale ». Il se retire UNE fois, EN
# TÊTE du texte, et pas partout comme le bruit : « je suis bien configuré en
# mode Prompt Coach » doit garder son nom.
ENTETE = ('[class*="CopilotMessage__name"]',)
# LES LIGNES D'ÉTAT D'UN ASSISTANT QUI CHERCHE. Rapporté le 25 septembre 2026
# sur AI Learning Advisor : « Recherche de « Microsoft Learn AI skills plan » »
# est parti à la synthèse, collé au « Bonjour » qui suivait. L'élément n'a PAS
# pu être mesuré — l'étape n'a pas reparu sous le guet (`MutationObserver`)
# sur trois questions de recherche. On écarte donc la LIGNE par sa forme, en
# plus des sélecteurs de `BRUIT` posés à l'aveugle (`role="status"`,
# `SearchStatus`). Formes étroites, avec les guillemets ou « en cours » : une
# phrase de contenu qui commencerait par « Recherche de solutions » reste.
STATUTS = re.compile(
    r"^[ \t]*(Recherche (de|sur|dans) «[^\n]*»[^\n]*"
    r"|Recherche en cours[^\n]*"
    r"|Searching (for|the web|in)[^\n]*"
    r"|Lecture de «[^\n]*»[^\n]*)\n?",
    re.IGNORECASE | re.MULTILINE)


def _purger_statuts(texte: str) -> str:
    """Retire les lignes d'état de recherche. Idempotent, jamais de levée."""
    try:
        return STATUTS.sub("", texte or "").strip()
    except Exception:                                         # noqa: BLE001
        return texte or ""
# La preuve qu'une réponse est FINIE : sa barre d'outils. Mesuré : elle paraît
# à l'instant même où le bouton d'arrêt disparaît. Mais c'est un indice de
# plus, jamais le verdict : une réponse INTERROMPUE par le bouton d'arrêt ne
# l'obtient JAMAIS (mesuré : texte figé, barre absente, bouton d'arrêt parti),
# et la conclure « pas finie » la ferait attendre jusqu'au délai.
FINI = '[data-testid="CopyButtonTestId"]'
# LE REPLI, quand la page ne porte plus aucun conteneur d'échange : la bulle
# seule, relevée sur toute la page, comme avant ce relevé. Moins sûr — voir
# ci-dessus — mais infiniment mieux qu'une console aveugle le jour où
# Microsoft renomme un testid. `div[role="article"]` n'y figure PAS : sans
# borne, il désigne le conteneur de la conversation entière, et l'on relisait
# tout l'historique à chaque tour.
REPONSE = ('[data-testid="markdown-reply"]',
           '[data-testid="chat-message-assistant"]',
           '[data-content="ai-message"]')

# UN SEUL PASSAGE DANS LE DOM pour tout ce qu'on lit d'un échange. Compter
# d'un côté et lire de l'autre, en deux appels, c'est lire deux pages
# différentes quand la console se redessine entre les deux — c'est ainsi que
# le compte et le texte se contredisaient. Ici le compte, l'index, le texte
# nettoyé et l'état « fini » sortent du même instant.
#
# Le bruit se retire du TEXTE RENDU, pas d'un clone : `innerText` sur un nœud
# détaché perd les retours à la ligne entre paragraphes, et « bonjour.Autre
# phrase » ne se découpe plus en phrases. On retire donc, dans l'ordre, le
# texte de chaque nœud de bruit du texte de la zone.
JS_ECHANGES = """
([echange, repliques, bruit, fini, bulle, entetes]) => {
  const q = (racine, sel) => {
    try { return [...racine.querySelectorAll(sel)]; } catch (e) { return []; }
  };
  const ech = q(document, echange);
  const dernier = ech.length ? ech[ech.length - 1] : null;
  let zone = null;
  if (dernier) for (const sel of repliques) {
    try { zone = dernier.querySelector(sel); } catch (e) { zone = null; }
    if (zone) break;
  }
  const brut = zone ? (zone.innerText || "") : "";
  let texte = brut;
  // TOUTES les occurrences, pas la première : l'annonce du narrateur paraît
  // deux fois dans le texte rendu (mesuré), et n'en retirer qu'une la faisait
  // prononcer quand même.
  if (zone) for (const sel of bruit) for (const n of q(zone, sel)) {
    const s = (n.innerText || "").trim();
    if (!s) continue;
    texte = texte.split(s).join("");
  }
  // L'EN-TÊTE (le nom de l'assistant) se retire UNE fois, en tête — voir
  // `ENTETE` : le retirer partout mutilerait les phrases qui le citent.
  if (zone) for (const sel of (entetes || [])) for (const n of q(zone, sel)) {
    const s = (n.innerText || "").trim();
    if (!s) continue;
    const t = texte.replace(/^\\s+/, "");
    if (t.startsWith(s)) texte = t.slice(s.length);
  }
  // LES LIVRABLES : les ancres qui mènent quelque part, et les CARTES de
  // fichier — un document produit par Copilot n'est pas un lien, c'est une
  // carte OneDrive (icône « docx file icon », titre, « Enregistré dans
  // l'espace OneDrive de … ») dont les boutons n'ont pas d'adresse.
  //
  // SUR TOUS LES ÉCHANGES PRÉSENTS, pas seulement le dernier. Un fichier
  // paraît parfois APRÈS la fin du texte, ou dans un message à part : relevé
  // sur le seul dernier échange à la fin du tour, il était manqué — constaté
  // en séance, « un .md a été produit dans la conversation et n'est pas
  // redescendu ». Chaque lien porte l'index de son échange ; c'est le mod qui
  // dédoublonne d'un tour à l'autre. Les `sandbox:` sont relevés AUSSI : on
  // ne peut pas les lire, mais on peut dire qu'ils sont là.
  const liens = [];
  const zoneDe = (e) => {
    for (const sel of repliques) {
      try { const z = e.querySelector(sel); if (z) return z; } catch (err) {}
    }
    return null;
  };
  for (const e of ech) {
    const z = zoneDe(e);
    if (!z) continue;
    const idx = e.getAttribute("data-message-index");
    for (const a of q(z, "a[href]")) {
      const h = a.getAttribute("href") || "";
      if (!/^(https?:|blob:|sandbox:)/i.test(h) && !a.hasAttribute("download"))
        continue;
      liens.push({texte: (a.innerText || "").trim().slice(0, 160), href: h,
                  nom: a.getAttribute("download") || "", index: idx});
    }
    for (const img of q(z, 'img[alt$="file icon"]')) {
      const carte = img.closest('[role="group"]') || img.parentElement;
      const titre = carte ? carte.querySelector("[title]") : null;
      liens.push({texte: (carte ? carte.innerText : "").replace(/\\s+/g, " ")
                        .trim().slice(0, 160),
                  href: "", nom: titre ? (titre.getAttribute("title") || "") : "",
                  index: idx});
    }
  }
  // LE RANG DU DERNIER ÉCHANGE, et non le nombre de conteneurs. La liste est
  // VIRTUALISÉE : le DOM ne garde qu'une fenêtre des derniers échanges, et un
  // échange interrompu en est retiré au message suivant (mesuré : « 0,1,3 »
  // puis « 1,3,4 » puis « 3,5 »). Le nombre de conteneurs baisse donc ; le
  // plus grand `data-message-index`, lui, ne fait que croître.
  let rang = null;
  for (const e of ech) {
    const n = parseInt(e.getAttribute("data-message-index"), 10);
    if (!isNaN(n) && (rang === null || n > rang)) rang = n;
  }
  return {echanges: ech.length,
          rang,
          index: dernier ? dernier.getAttribute("data-message-index") : null,
          texte: texte.replace(/\\n{3,}/g, "\\n\\n").trim(),
          brut: brut.length,
          fini: !!(dernier && dernier.querySelector(fini)),
          bulles: q(document, bulle).length,
          liens};
}
"""


def _rang(releve: dict) -> int:
    """Combien de messages la page a REÇUS : le rang du dernier échange plus
    un — monotone, là où le nombre de conteneurs ne l'est pas. À défaut d'un
    rang lisible (un jour sans `data-message-index`), le nombre de conteneurs,
    qui vaut ce qu'il vaut."""
    rang = releve.get("rang")
    if isinstance(rang, int) and rang >= 0:
        return rang + 1
    return int(releve.get("echanges") or 0)
# Ce qu'on laisse à l'échange pour PARAÎTRE après que le champ s'est vidé.
# Mesuré 100 à 360 ms ; trois secondes sont larges, et ce délai ne se paie
# que dans le cas anormal.
ECHANGE_DELAI_S = 3.0

# UN FICHIER PRODUIT PAR COPILOT EST UN `blob:` — ET IL NE VIT QUE DANS LA PAGE.
#
# Mesuré le 23 septembre 2026 sur « crée un fichier Markdown … en pièce jointe
# téléchargeable » : la réponse porte
#
#     <a href="blob:https://m365.cloud.microsoft/017e9cef-…"
#        download="notes-phares.md" target="_blank">notes-phares.md</a>
#
# Une URL `blob:` désigne un objet de la mémoire du navigateur, rattaché à la
# page qui l'a créé : aucun autre onglet, aucune requête, aucun clic depuis le
# fil ne peut la résoudre — c'est le « 404 » que Copilot lui-même a relevé
# dans sa synthèse. Il faut la lire LÀ OÙ ELLE VIT, par un `fetch` exécuté
# dans la page, et rendre les octets. Repris de l'archive
# (`copilot_livrables.recuperer_blob`), qui l'avait mesuré avant nous.
#
# Par tranches : `String.fromCharCode(...tableau)` déborde la pile vers
# cent kilo-octets, et un livrable de deux mégaoctets ferait tomber l'onglet.
# Borné : au-delà de `BLOB_MAX`, on rend le lien et l'on dit la taille.
JS_BLOB = """
async ([url, max]) => {
  const r = await fetch(url);
  if (!r.ok) return {erreur: "HTTP " + r.status};
  const b = await r.blob();
  if (b.size > max) return {erreur: "trop gros : " + b.size + " octets"};
  const buf = new Uint8Array(await b.arrayBuffer());
  let s = "", pas = 0x8000;
  for (let i = 0; i < buf.length; i += pas)
    s += String.fromCharCode.apply(null, buf.subarray(i, i + pas));
  return {b64: btoa(s), taille: buf.length, type: b.type || ""};
}
"""
BLOB_MAX = 20 * 1024 * 1024
ENVOYER = ("Envoyer", "Send", "Envoyer le message", "Send message")

# LE BOUTON D'ARRÊT — c'est lui, et lui seul, qui répond à « la console
# écrit-elle encore ? ».
#
# RELEVÉ SUR LA VRAIE CONSOLE LE 21 SEPTEMBRE 2026, Playwright branché dessus,
# et il CORRIGE le relevé d'août. L'envoi et l'arrêt sont UN SEUL composant
# Fluent (`fai-SendButton`), qui change d'icône :
#
#     champ vide           → aucun bouton
#     texte dans le champ  → aria-label="Envoyer", enfants :
#                            .fai-SendButton__stopBackground + __sendIcon
#     génération en cours  → aria-label="Arrêter la génération", enfants :
#                            .fai-SendButton__stopBackground + __stopIcon
#
# `stopBackground` est le FOND ANIMÉ, et il est là DANS LES DEUX ÉTATS. Le
# sélecteur `button:has(.fai-SendButton__stopBackground)`, en tête de cette
# table depuis août, désignait donc le bouton d'ENVOI dès qu'un texte
# attendait dans le champ — un message que la console a refusé, une retape,
# une frappe de l'utilisateur dans la fenêtre visible — et `en_cours()`
# rendait VRAI sur une console au repos. Lu au code, ce que ça coûtait :
# `_poser_la_page` n'arrivait plus à se poser (vingt secondes perdues par
# tour) et `_attendre_la_fin` tenait jusqu'à son délai (quatre-vingt-dix
# secondes) — précisément dans les états où la session venait de trébucher.
# Le relevé d'août avait été pris pendant une génération, où le sélecteur
# est juste ; personne ne l'avait relu sur un champ plein.
#
# Ce qui distingue les deux états, c'est l'ICÔNE. `stopIcon` vient donc en
# premier — une classe Fluent, indépendante de la langue — et le libellé en
# CONTENANCE ensuite, pour le jour où la classe change. Jamais en égalité
# stricte : la page dit « Arrêter la génération », et les trois égalités
# d'avant (« Arrêter », « Stop », « Stop generating ») rendaient `en_cours()`
# faux en permanence.
#
# Et « génération » plutôt qu'« Arrêter » seul : la page porte aussi « Arrêter
# la dictée », et l'on prendrait un micro ouvert pour une réponse en cours.
#
# ET PAS `aria-busy`, QUI A ÉTÉ ESSAYÉ ET RETIRÉ LE MÊME JOUR. Pendant qu'elle
# écrit, la console pose bien `aria-busy="true"` sur l'article de Copilot, et
# le retire à la fin — mais elle le REMET sur les articles des réponses
# INTERROMPUES dès que la réponse suivante est finie, et les y laisse (mesuré :
# trois articles « busy » six secondes après un barge-in, deux encore une
# seconde plus tard, dont aucun n'était le nôtre). Avec cet indice en table,
# `en_cours()` restait vrai après tout barge-in, et le tour suivant ne se
# fermait plus que par le détecteur de modèle figé — quatre-vingt-quinze
# secondes pour dire « deuxième ». Un signe qui ne s'éteint pas n'est pas un
# signe.
ARRET = ('button:has(.fai-SendButton__stopIcon)',
         'button[aria-label*="génération" i]',
         'button[aria-label*="Stop generating" i]',
         'button[aria-label*="Stop responding" i]',
         'button[title*="génération" i]',
         '[data-testid*="stop" i]')
# ----------------------------------------------------------------------------
# L'ARRÊT, ET SES QUATRE VERDICTS — § 8.2 de `briefing_envoi_speculatif.md`
# ----------------------------------------------------------------------------
# Claude a un `interrupt()` natif : on le lance, et c'est fini. Ici l'arrêt est
# un CLIC sur un bouton de page web, avec deux incertitudes que le § 4.3 ne
# disait pas et que l'envoi anticipé rend décisives :
#
#   • **le bouton n'existe pas encore** quand la parole reprend. Une reprise à
#     1,5 s tombe souvent avant son apparition, et cliquer dans le vide ne
#     coupe rien — la réponse continue de s'écrire, et deux réponses finissent
#     par se répondre l'une à l'autre ;
#   • **le clic ne prouve pas l'arrêt.** Tant que `JS_BOUTON_ENVOI` rend
#     « génère », la console écrit encore. Poser la suite là, c'est le mélange
#     que tout ce chantier existe pour empêcher (garde 8.1.1).
#
# D'où un arrêt qui ATTEND, CLIQUE, puis CONFIRME — et qui dit lequel des
# quatre cas il a rencontré, parce qu'un geste sans effet doit s'annoncer comme
# tel, sinon on le refait.
ARRETE = "arrêté"            # le bouton a été cliqué, et la génération a cessé
SANS_BOUTON = "sans_bouton"  # aucune génération en cours : rien à arrêter
PERSISTE = "persiste"        # cliqué, et la console écrit encore
ILLISIBLE = "illisible"      # la page ne répond plus : on ne sait pas

# Ce qu'on laisse au bouton d'arrêt pour PARAÎTRE. Il suit l'apparition de la
# réponse, pas la frappe : à l'inverse de `BOUTON_DELAI_S`, cette attente-là se
# paie dans le cas NORMAL, et c'est pour cela qu'elle est courte. Au-delà, il
# n'y a probablement rien à arrêter.
ARRET_PARAIT_S = 3.0
# Et ce qu'on laisse à la génération pour CESSER après le clic.
ARRET_CESSE_S = 5.0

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
# Les boutons qui DÉTACHENT — les mêmes libellés, sans le testid de repli qui
# désignerait la vignette et non son bouton.
DETACHER = ('[aria-label^="Supprimer la pièce jointe"], '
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
ORIGINE = "https://m365.cloud.microsoft"

# LES ASSISTANTS (agents) — mesuré le 25 septembre 2026 sur la vraie console,
# avec « Prompt Coach » ajouté par l'utilisateur pour l'occasion :
#   • la barre latérale porte une section « Assistants » ; chaque assistant y
#     est un lien `a[href="/chat/agent/<id>.declarativeAgent"]` dont
#     l'`aria-label` est son nom. « Nouvel agent » (/agents/new) et « Plus
#     d'assistants » (/chat/agentstore) sont d'autres liens, hors du préfixe ;
#   • ouvrir ce lien ouvre une conversation NEUVE avec l'assistant ; dès le
#     premier message l'adresse devient `/chat/agent/<id>/conversation/<uuid>`
#     — l'assistant courant se lit donc dans le CHEMIN de l'adresse, pas sur
#     l'`aria-current` du lien (qui passe à la conversation) ;
#   • la page d'un assistant N'A PAS de bascule « Conversation temporaire »,
#     ni de sélecteur de modèle : les échanges restent dans l'historique M365,
#     et c'est au connecteur de le dire (§ 7.3) ;
#   • la zone de saisie s'appelle « Envoyer un message à <assistant> » — le
#     sélecteur générique `[role="textbox"][contenteditable]` la trouve ;
#   • les échanges se lisent EXACTEMENT comme dans le chat ordinaire (mêmes
#     conteneurs indexés, même bouton de fin) ;
#   • « Nouvelle conversation » (/chat) quitte l'assistant : une discussion
#     neuve AVEC lui, c'est rouvrir son lien.
#   • PIÈGE : les CONVERSATIONS tenues avec un agent, dans la section
#     « Conversations », portent aussi `/chat/agent/<id>/conversation/<uuid>`
#     — sous le TITRE de la conversation. Mesuré dans le second onglet :
#     « [vendredi 25 septembre 2026, il est 13h10 — …, non lu » relevé comme
#     un assistant. Tout lien qui contient `/conversation/` est une
#     conversation, pas un assistant : il est écarté.
AGENT_PREFIXE = "/chat/agent/"
JS_ASSISTANTS = """
() => [...document.querySelectorAll('a[href^="/chat/agent/"]')]
  .filter(a => !/\\/conversation\\//.test(a.getAttribute("href") || ""))
  .map(a => ({
    nom: (a.getAttribute("aria-label")
          || (a.innerText || "").split("\\n")[0] || "").trim(),
    href: (a.getAttribute("href") || "").split("?")[0]}))
"""

PASTILLE_DELAI_S = 15.0

# Au-delà, on ne retape pas touche à touche. Une phrase de conversation ou un
# résultat d'outil tiennent là-dedans ; un catalogue d'outils, non — et c'est
# précisément lui qui bloquerait la console le plus longtemps.
RETAPE_MAX = 1500
# Ce qu'on laisse à la page pour devenir VIVANTE avant de retenter un envoi
# long, ou après un rechargement. Le composeur existe avant que ses
# gestionnaires soient attachés ; mesuré au collage, revu à l'envoi du
# catalogue juste après une discussion neuve.
RESPIRATION_MS = 1500


# La barre de TÉLÉVERSEMENT d'une pièce — la seule `progressbar` hors de la
# liste des messages. Tant qu'elle est là, Entrée ne soumet rien (mesuré).
JS_TELEVERSEMENT = """
() => [...document.querySelectorAll('[role="progressbar"]')].some(
  p => p.getClientRects().length
       && !p.closest('[data-testid="MessageListContainer"]'))
"""


def _televersement_en_cours(page) -> bool:
    """Une pièce monte-t-elle encore ? Faux quand la page ne sait pas dire."""
    try:
        return page.evaluate(JS_TELEVERSEMENT) is True
    except Exception:                                         # noqa: BLE001
        return False


def _attendre_pastille(page, avant: int, quoi: str,
                       combien: int = 1) -> tuple[bool, str]:
    """Attend qu'une pièce de PLUS soit rattachée ET montée. Rend (ok, motif).

    **On compte, on ne teste pas la présence.** Le test valait « au moins
    une » : à la deuxième pièce d'un même message, la pastille de la première
    était déjà là et l'attente rendait la main aussitôt — sur une pièce qui
    n'était pas encore montée.

    **ET LA PASTILLE N'EST PAS LA PIÈCE MONTÉE.** Mesuré le 21 septembre
    2026 : la pastille paraît en quelques millisecondes, la barre de
    téléversement reste 1,5 à 2,5 s de plus, et Entrée ne soumet rien tant
    qu'elle est là. Rendre la main sur la pastille faisait presser Entrée
    dans le vide, puis retaper tout le message touche à touche — ce qu'on a
    vu sur le premier passage du vrai connecteur. On attend donc la barre,
    dans le même budget.
    """
    vise = avant + combien
    fin = time.time() + PASTILLE_DELAI_S
    while time.time() < fin:
        if page.locator(PASTILLE).count() >= vise:
            break
        page.wait_for_timeout(200)
    else:
        vu = page.locator(PASTILLE).count()
        return False, (f"la pièce n'a pas été rattachée en "
                       f"{PASTILLE_DELAI_S:.0f} s ({vu} pastille(s) au lieu "
                       f"de {vise})")
    while time.time() < fin:
        if not _televersement_en_cours(page):
            return True, quoi
        page.wait_for_timeout(150)
    # LA PASTILLE EST LÀ, LA BARRE AUSSI : on ne refuse pas une pièce
    # rattachée pour une barre qui traîne — l'envoi attendra encore le bouton,
    # et le départ tranchera.
    return True, f"{quoi} (la barre de téléversement n'a pas disparu)"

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
            # LE COMPTE D'ÉCHANGES AVANT LA FRAPPE. C'est lui qui prouvera le
            # départ mieux que le champ vidé — voir `_attendre_l_echange`.
            echanges_avant = _compter_echanges(self, page)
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
                _attendre_l_echange(self, page, echanges_avant)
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
                # ON RETENTE LA VOIE RAPIDE, UNE FOIS, APRÈS AVOIR LAISSÉ LA
                # PAGE RESPIRER. Vu en séance réelle le 21 septembre 2026 :
                # le catalogue (2 176 signes) envoyé juste après une discussion
                # neuve est resté dans le champ — bouton actif, focus sur le
                # composeur, pièces : 0 — et comme il est trop long pour la
                # retape, le tour se perdait tout net. Le même envoi, une
                # seconde plus tard, part sans difficulté : le composeur
                # existe avant d'être VIVANT, comme au collage. Une seconde
                # tentative coûte deux secondes ; ne rien retenter coûte le
                # catalogue, donc tous les outils de la session.
                self.journal.info(
                    "💬 l'envoi rapide n'a pas abouti (%s) — %d signes, trop "
                    "pour la retape : on laisse la page respirer et l'on "
                    "retente la voie rapide une fois", motif, len(texte))
                page.wait_for_timeout(RESPIRATION_MS)
                _attendre_la_generation(page)
                champ = _saisie(page)
                champ.click()
                _vider_la_saisie(page, champ)
                page.keyboard.insert_text(texte)
                porte3, _ = _confirmer_la_saisie(page, texte)
                if porte3:
                    _attendre_le_bouton(page)
                    page.keyboard.press("Enter")
                repris3, motif3 = _attendre_le_depart(page, porte3)
                self.journal.info(
                    "💬 la seconde voie rapide %s",
                    "a fonctionné — le message est parti" if repris3
                    else f"a échoué elle aussi : {motif3}")
                if repris3:
                    _attendre_l_echange(self, page, echanges_avant)
                    return True, ""
                return False, (f"{motif3} — deux fois ; et le message fait "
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
            if repris:
                _attendre_l_echange(self, page, echanges_avant)
            return repris, motif2
        return self.sur(geste, delai=90.0)

    def nouvelle_discussion(self, assistant: str = "") -> tuple[bool, str]:
        """Repart sur une conversation VIDE, sans fermer le navigateur.

        `assistant` : le chemin `/chat/agent/<id>` d'un assistant — la
        conversation neuve s'ouvre alors CHEZ LUI (rouvrir son lien est le
        seul geste qui le fasse ; « Nouvelle conversation » le quitte). Sans
        assistant, l'accueil, comme avant.

        On revient à l'accueil plutôt que de chercher un bouton « nouvelle
        discussion » : le bouton change de nom et de sélecteur à chaque
        déploiement, l'adresse non. Et la session reste ouverte — c'est tout
        l'intérêt par rapport à `reconnecter()`, qui referme Edge et fait
        repayer l'authentification.

        On attend que la zone de saisie soit là : une page qui charge encore
        n'est pas une discussion neuve, c'est une discussion qu'on ne peut pas
        encore compter.

        **ET LA PAGE NEUVE ARRIVE SANS SA BASCULE.** Mesuré le 21 septembre
        2026 : 1,5 s après le retour à l'accueil, la zone de saisie est là,
        zéro échange — et « Conversation temporaire » relue à `false`. Ce
        geste rend donc une conversation vide ET traçable ; c'est au
        connecteur de reposer le verrou (§ 7.3) avant d'y écrire quoi que ce
        soit, et il le fait. Un message d'essai envoyé sans ce geste s'est
        retrouvé dans l'historique M365 de l'utilisateur.
        """
        def geste(page):
            cible = (ORIGINE + assistant) if assistant else ACCUEIL
            page.goto(cible, wait_until="domcontentloaded", timeout=60000)
            fin = time.time() + 30.0
            while time.time() < fin:
                try:
                    _saisie(page)
                    break
                except Exception:                             # noqa: BLE001
                    page.wait_for_timeout(250)
            else:
                return False, ("la page d'accueil s'est ouverte mais aucune "
                               "zone de saisie n'est apparue en 30 s")
            if assistant:
                # PAS DE BASCULE À ATTENDRE chez un assistant : elle n'existe
                # pas (mesuré). On vérifie seulement qu'on est bien chez lui.
                ou = (page.url or "").split("?")[0]
                if not ou.startswith(cible):
                    return False, (f"la page n'est pas celle de l'assistant "
                                   f"({ou})")
                page.wait_for_timeout(RESPIRATION_MS)
                return True, "discussion neuve avec l'assistant"
            # LA ZONE DE SAISIE EXISTE AVANT D'ÊTRE VIVANTE. On attend aussi
            # l'en-tête — la bascule de conversation temporaire, que le
            # connecteur va cliquer tout de suite — puis on laisse la page
            # respirer : le catalogue envoyé dans la seconde qui suit le
            # rechargement est resté dans le champ, Entrée ignorée (séance
            # réelle du 21 septembre 2026). Borné : un tenant sans bascule ne
            # doit pas payer trente secondes.
            fin_entete = time.time() + 5.0
            while time.time() < fin_entete:
                if _premier_visible(page, [f'[aria-label="{l}"]'
                                           for l in TEMPORAIRE]):
                    break
                page.wait_for_timeout(150)
            page.wait_for_timeout(RESPIRATION_MS)
            return True, "discussion neuve"
        return self.sur(geste, delai=120.0)

    # ------------------------------------------------------------------
    # Les assistants — voir `JS_ASSISTANTS`
    # ------------------------------------------------------------------
    def assistants(self, fraiche: bool = False) -> list:
        """Les assistants que la barre latérale propose : `[{nom, href}]`.

        La barre peut être REPLIÉE (bouton `nav-toggle-button`,
        `aria-expanded="false"`) : ses liens ne sont alors pas rendus. On la
        déplie le temps du relevé plutôt que de conclure « aucun assistant »
        d'une page qui en cache. Vide quand on ne sait pas.

        **`fraiche` : DANS UN SECOND ONGLET, sans toucher à la conversation.**
        La page de la console est une application monopage : sa barre
        latérale ne réapprend pas les assistants ajoutés ailleurs tant qu'on
        ne la recharge pas — et la recharger perdrait la conversation
        temporaire en cours. Rapporté en séance : « ⟳ ne catche pas la mise à
        jour, et rafraîchir la page planterait la conf en cours ». On ouvre
        donc un onglet à côté, dans la même session Edge, on y charge
        l'accueil, on lit, on le referme. La page d'ouverture, elle, est
        fraîche par construction : `fraiche=False` y suffit.
        """
        def lire(page):
            try:
                brut = page.evaluate(JS_ASSISTANTS) or []
            except Exception:                                 # noqa: BLE001
                return []
            vus, noms = set(), []
            for a in brut:
                if not isinstance(a, dict):
                    continue
                href = str(a.get("href") or "")
                nom = str(a.get("nom") or "").strip()
                if not href.startswith(AGENT_PREFIXE) or not nom \
                        or href in vus:
                    continue
                vus.add(href)
                noms.append({"nom": nom, "href": href})
            return noms

        def lire_en_depliant(page):
            trouves = lire(page)
            if trouves:
                return trouves
            bascule = page.locator('[data-testid="nav-toggle-button"]'
                                   '[aria-expanded="false"]')
            if bascule.count():
                bascule.first.click()
                page.wait_for_timeout(600)
                trouves = lire(page)
            return trouves

        def geste(page):
            if not fraiche:
                return lire_en_depliant(page)
            onglet = page.context.new_page()
            try:
                onglet.goto(ACCUEIL, wait_until="domcontentloaded",
                            timeout=60000)
                # L'ONGLET NEUF REPASSE PAR LA CONNEXION — un aller-retour
                # SSO silencieux (mesuré : `login.microsoftonline.com/…
                # sso_nonce=…` puis retour sur /chat). On attend d'être
                # revenu chez Copilot, PUIS que la barre paraisse — au plus
                # vingt-cinq secondes. Un onglet resté sur la connexion rend
                # vide, et le mod retombe sur la liste retenue.
                fin = time.time() + 25.0
                trouves: list = []
                while time.time() < fin:
                    adresse = (onglet.url or "").lower()
                    if ORIGINE.split("//")[1] in adresse:
                        trouves = lire_en_depliant(onglet)
                        if trouves:
                            break
                    onglet.wait_for_timeout(400)
                return trouves
            finally:
                try:
                    onglet.close()
                except Exception:                             # noqa: BLE001
                    pass
        try:
            return list(self.sur(geste, delai=40.0 if fraiche else 20.0)
                        or [])
        except Exception as e:                                # noqa: BLE001
            self.journal.info("🧠 relevé des assistants impossible : %s", e)
            return []

    def assistant_courant(self) -> str:
        """Le chemin `/chat/agent/<id>` de l'assistant en cours, ou "" —
        lu dans l'ADRESSE, la seule chose qui ne bouge pas au premier
        message."""
        def geste(page):
            chemin = (page.url or "").split("?")[0]
            if chemin.startswith(ORIGINE):
                chemin = chemin[len(ORIGINE):]
            if not chemin.startswith(AGENT_PREFIXE):
                return ""
            return chemin.split("/conversation/")[0]
        try:
            return str(self.sur(geste, delai=10.0) or "")
        except Exception:                                     # noqa: BLE001
            return ""

    def choisir_assistant(self, href: str) -> tuple[bool, str]:
        """Ouvre une conversation neuve CHEZ cet assistant. Rend (ok, dit)."""
        if not str(href or "").startswith(AGENT_PREFIXE):
            return False, f"ce n'est pas un assistant : « {href} »"
        return self.nouvelle_discussion(assistant=href)

    def _releve(self, page) -> Optional[dict]:
        """Ce que le DERNIER échange porte, relevé d'un seul passage. `None`
        quand la page ne sait pas répondre — une page de papier, un DOM qui
        lève. Voir `JS_ECHANGES` : compter et lire dans le même instant est ce
        qui empêche le compte et le texte de se contredire."""
        try:
            r = page.evaluate(JS_ECHANGES, [ECHANGE, list(REPLIQUE),
                                            list(BRUIT), FINI, REPONSE[0],
                                            list(ENTETE)])
        except Exception:                                     # noqa: BLE001
            return None
        if not isinstance(r, dict):
            return None
        # Les lignes d'état d'une recherche s'écartent ICI, sur le texte
        # relevé — voir `STATUTS` : le sélecteur de leur élément n'est pas
        # connu, leur forme l'est.
        r["texte"] = _purger_statuts(str(r.get("texte") or ""))
        return r

    def reponse(self) -> str:
        """Le texte de la réponse du DERNIER ÉCHANGE. "" si rien encore.

        **Par l'échange, et non par la dernière bulle.** La bulle
        `markdown-reply` naît vide, s'efface une fraction de seconde, peut se
        dédoubler — et, sur une réponse qui produit un fichier, ne porte pas
        la phrase que Copilot adresse à l'utilisateur (voir la table
        `ECHANGE`). Tant que la réponse du dernier échange n'a pas paru, ce
        texte est VIDE : jamais la réponse précédente, qui est celle d'un
        autre échange. C'est ce qui rendait le tour d'avant prononçable au
        début de chaque tour, et cela ne l'est plus par construction.

        Le repli — aucun conteneur d'échange sur la page — relit la dernière
        bulle sur toute la page, comme avant ce relevé, et le journal le DIT :
        c'est par là que reviendrait tout décalage.
        """
        def geste(page):
            r = self._releve(page)
            if r is not None and r.get("echanges"):
                return r.get("texte") or ""
            sel = self._selecteur_reponse(page)
            if not sel:
                return ""
            blocs = page.locator(sel)
            return blocs.last.inner_text() if blocs.count() else ""
        return self.sur(geste)

    def fini(self) -> bool:
        """La réponse du dernier échange porte-t-elle sa barre d'outils ?

        Un indice de fin, jamais le verdict — voir `FINI` : une réponse
        interrompue ne l'obtient pas. Faux quand on ne sait pas.
        """
        def geste(page):
            r = self._releve(page)
            return bool(r and r.get("fini"))
        try:
            return bool(self.sur(geste, delai=10.0))
        except Exception:                                     # noqa: BLE001
            return False

    def empreinte(self) -> str:
        """Ce qui BOUGE dans le dernier échange, réduit à une chaîne comparable.

        Elle sert à reconnaître un modèle FIGÉ : le bouton d'arrêt reste
        allumé, et pourtant rien ne change — ni le texte, ni la longueur
        BRUTE de la zone (boutons compris : « Raisonnement… » qui avance est
        une activité, même s'il ne se prononce pas), ni l'état de fin. Deux
        empreintes égales à une minute d'intervalle disent que Copilot ne
        travaille plus, quoi que le bouton prétende. "" quand on ne sait pas
        — et deux « je ne sais pas » ne se ressemblent pas, ils s'ignorent.
        """
        def geste(page):
            r = self._releve(page)
            if not r:
                return ""
            return (f"{r.get('index')}:{r.get('echanges')}:{r.get('brut')}:"
                    f"{len(r.get('texte') or '')}:{int(bool(r.get('fini')))}")
        try:
            return str(self.sur(geste, delai=10.0) or "")
        except Exception:                                     # noqa: BLE001
            return ""

    def livrables(self) -> list:
        """Les liens et les cartes de fichier des échanges PRÉSENTS dans la
        page — et le CONTENU des `blob:`, lus dans la page.

        Une liste de `{"texte", "href", "nom", "index", "octets"?, "erreur"?}`.
        `index` est celui de l'échange qui porte le lien ; le mod s'en sert
        pour ne pas rendre deux fois le même. Trois natures, mesurées, et
        elles s'opposent :

          • un `blob:` avec `download` — un Markdown, un CSV, un texte : le
            fichier n'existe que dans la mémoire de la page, on le lit ICI
            (`JS_BLOB`) et l'on rend ses octets. Suivi ailleurs, le lien rend
            404 ;
          • un lien SharePoint — un document Office : il porte son adresse,
            et c'est elle qu'on rend ;
          • une carte OneDrive — sans `href` du tout (deux boutons « Ouvrir
            l'aperçu » / « Ouvrir le fichier ») : on rend son texte, le nom
            et « Enregistré dans l'espace OneDrive de … », tout ce que la
            page en dit.

        Vide quand on ne sait pas. Un blob qu'on ne sait pas lire garde son
        lien et porte `erreur`.
        """
        def geste(page):
            r = self._releve(page)
            liens = [dict(l) for l in (r or {}).get("liens") or []
                     if isinstance(l, dict)]
            for lien in liens:
                href = str(lien.get("href") or "")
                if not href.lower().startswith("blob:"):
                    continue
                try:
                    lu = page.evaluate(JS_BLOB, [href, BLOB_MAX])
                except Exception as e:                        # noqa: BLE001
                    lu = {"erreur": str(e)[:120]}
                if isinstance(lu, dict) and lu.get("b64"):
                    try:
                        lien["octets"] = base64.b64decode(lu["b64"])
                        lien["type"] = str(lu.get("type") or "")
                    except Exception as e:                    # noqa: BLE001
                        lien["erreur"] = f"blob illisible : {e}"
                else:
                    lien["erreur"] = str((lu or {}).get("erreur")
                                         if isinstance(lu, dict) else lu)[:160]
            return liens
        try:
            return list(self.sur(geste, delai=30.0) or [])
        except Exception:                                     # noqa: BLE001
            return []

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
        """Combien de messages la page a REÇUS. `None` quand on ne sait pas.

        C'est ce qui permet d'attendre la RÉPONSE NEUVE plutôt que de relire la
        dernière. Sans ce compte, chaque tour reprononçait l'intégralité du
        tour d'avant, et de plus en plus long.

        **On lit le RANG du dernier échange, plus les bulles de réponse — ni
        même le nombre de conteneurs.** Mesuré le 21 septembre 2026 (voir la
        table `ECHANGE`) : le conteneur paraît à l'envoi, avant le premier
        mot, et porte un `data-message-index` qui ne fait que croître. La
        bulle, elle, s'efface au début d'une réponse et se dédouble sur
        certaines — c'est elle qui faisait sauter ce compte de 0 à 2 puis à
        1. Et le NOMBRE de conteneurs baisse aussi : la liste est virtualisée,
        le DOM ne garde qu'une fenêtre des derniers échanges, et un échange
        interrompu en est retiré au message suivant — vu en séance réelle,
        « le compte de réponses a BAISSÉ (4 → 3) » et trente secondes de
        recalage pour un tour qui allait bien. Le rang, lui, ne peut pas
        être « trop bas d'un » après un incident : il suffit de le relire.

        **`None` et non `0`.** Rendre zéro dans les deux cas mettait « aucune
        réponse » et « je ne sais pas compter » sous la même valeur — deux
        choses différentes sous un même nom, l'invariant 8 sur un entier. Une
        conversation neuve porte légitimement zéro échange. Et une page qui
        porte des bulles mais AUCUN conteneur — le testid a changé — rend
        `None`, pas zéro : la lecture passe alors au repli, qui suit le texte
        au changement, plutôt que d'attendre un compte qui ne montera jamais.
        """
        def geste(page):
            r = self._releve(page)
            if r is None:
                raise RuntimeError("la page n'a pas répondu au relevé")
            if not r.get("echanges") and r.get("bulles"):
                return None
            return _rang(r)
        try:
            valeur = self.sur(geste, delai=20.0)
            return None if valeur is None else int(valeur)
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

    def detacher_tout(self) -> int:
        """Retire du composeur TOUTES les pièces accrochées. Rend combien.

        Ce sont celles d'un envoi qui n'est pas parti — une pièce qui n'a pas
        pu se joindre, un message refusé : elles restent accrochées, et la
        console les envoie avec le message SUIVANT, quel qu'il soit. Vu en
        séance le 23 septembre 2026 : trois captures d'écran parties avec une
        phrase de l'utilisateur qui ne parlait pas d'écran, et Copilot qui
        les commente. Le bouton de suppression de chaque pastille est le
        repère mesuré (voir `PASTILLE`) ; on clique jusqu'à ce qu'il n'y en
        ait plus, borné.
        """
        def geste(page):
            combien = 0
            for _ in range(20):
                boutons = page.locator(DETACHER)
                if not boutons.count():
                    break
                try:
                    boutons.first.click(timeout=2000)
                except Exception:                             # noqa: BLE001
                    break
                combien += 1
                page.wait_for_timeout(150)
            return combien
        try:
            return int(self.sur(geste, delai=20.0) or 0)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("💬 purge du composeur : %s", e)
            return 0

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

    def interrompre(self, *, parait_s: float = ARRET_PARAIT_S,
                    cesse_s: float = ARRET_CESSE_S) -> str:
        """Attendre le bouton, cliquer, CONFIRMER. Rend l'un des quatre verdicts.

        Le MÊME bouton que `en_cours()`, par la MÊME table : deux listes de
        libellés pour un seul bouton, c'est une occasion d'en réparer une et
        d'oublier l'autre — et l'on aurait alors un « Arrêter » d'interface qui
        ne coupe rien, sans que rien ne le dise.

        **PEUT BLOQUER PLUSIEURS SECONDES, et c'est assumé** : l'appelant est
        `Mod.interrompre_tour`, qui le lance sur un fil à lui. Ne jamais
        l'appeler depuis le fil d'interface (REPRISE § 4.4).

        Ne lève jamais. Une page qui ne répond plus rend `ILLISIBLE` : on ne
        prétend ni avoir arrêté, ni qu'il n'y avait rien à arrêter.
        """
        def geste(page):
            return _arreter(page, parait_s, cesse_s)
        try:
            return str(self.sur(geste, delai=parait_s + cesse_s + 10.0))
        except Exception as e:                                # noqa: BLE001
            # `getattr` ET PAS `self.journal` : cette méthode promet de ne
            # jamais lever, et une console montée sans son constructeur — ce
            # que font les bancs — n'a pas de journal. Lever ICI, dans la
            # branche qui rattrape les pannes, serait le comble.
            getattr(self, "journal", logger).debug("⏹ arrêt : %s", e)
            return ILLISIBLE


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
    // UNE PIÈCE QUI MONTE ENCORE REND LE BOUTON « INACTIF », QUOI QU'IL DISE.
    // Mesuré le 21 septembre 2026, image collée puis Entrée toutes les
    // 300 ms : le bouton se dit actif dès la frappe, une barre
    // `role="progressbar"` paraît avec la pastille, et Entrée ne soumet RIEN
    // tant qu'elle est là — 2,5 s ici. Le vrai connecteur s'y est pris :
    // Entrée dans le vide, cinq secondes, puis la retape. La barre du
    // téléversement est la seule qui vive hors de la liste des messages.
    const monte = [...document.querySelectorAll('[role="progressbar"]')].some(
      p => p.getClientRects().length
           && !p.closest('[data-testid="MessageListContainer"]'));
    if (monte) return "inactif";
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


def _arreter(page, parait_s: float, cesse_s: float) -> str:
    """Le geste d'arrêt, SUR LA PAGE. Trois temps, dans cet ordre.

    `JS_BOUTON_ENVOI` rend « génère » exactement tant que le bouton d'arrêt est
    visible : c'est donc le MÊME signal qui sert à l'attendre et à confirmer sa
    disparition. Un seul relevé, lu deux fois, plutôt que deux sondes qui
    pourraient diverger.
    """
    # ① ATTENDRE QU'IL Y AIT QUELQUE CHOSE À ARRÊTER.
    fin = time.time() + max(0.0, parait_s)
    vu = "absent"
    while True:
        try:
            vu = page.evaluate(JS_BOUTON_ENVOI, list(ARRET))
        except Exception:                                     # noqa: BLE001
            return ILLISIBLE
        if vu == "génère":
            break
        if time.time() >= fin:
            # Ni bouton, ni génération : soit elle n'a pas commencé, soit elle
            # est déjà finie. Dans les deux cas on ne clique sur RIEN — un
            # ordre d'arrêt dans une page qui n'attend plus rien se voit à
            # l'écran (§ `interrompre_la_generation`).
            return SANS_BOUTON
        page.wait_for_timeout(100)

    # ② CLIQUER.
    sel = _premier_visible(page, ARRET)
    if not sel:
        # Le relevé disait « génère » et le sélecteur ne se trouve plus : la
        # génération s'est terminée entre les deux. Rien à faire, et rien à
        # reprocher.
        return SANS_BOUTON
    try:
        page.locator(sel).first.click(timeout=2000)
    except Exception:                                         # noqa: BLE001
        return PERSISTE

    # ③ CONFIRMER — c'est la garde 8.1.1, et c'est elle qui autorise la suite.
    fin = time.time() + max(0.0, cesse_s)
    while time.time() < fin:
        page.wait_for_timeout(100)
        try:
            if page.evaluate(JS_BOUTON_ENVOI, list(ARRET)) != "génère":
                return ARRETE
        except Exception:                                     # noqa: BLE001
            return ILLISIBLE
    return PERSISTE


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


def _compter_echanges(console, page) -> Optional[int]:
    """Le nombre de conteneurs d'échange. `None` si la page ne sait pas.

    `None` n'est pas zéro : une page de papier — celle du banc — ou une page
    qui ne répond pas au relevé ne doit pas faire croire à une conversation
    vide, sinon `_attendre_l_echange` accuserait un envoi parfaitement bon.
    """
    r = console._releve(page)
    if r is None:
        return None
    return _rang(r)


def _attendre_l_echange(console, page, avant: Optional[int]) -> None:
    """Le champ s'est vidé ; l'échange est-il PARU ? On note, on ne tranche pas.

    Mesuré le 21 septembre 2026 : le conteneur de l'échange paraît 100 à
    360 ms après Entrée, avant le premier mot de Copilot. C'est une preuve de
    départ qui ne dépend d'aucun bouton — mais on ne l'érige pas en verdict :
    le champ vidé sur une référence pleine a déjà tranché, et refuser un envoi
    parce qu'un testid a changé transformerait un relevé en panne. Quand
    l'échange ne paraît pas, on le DIT : si le tour repart vide, c'est cette
    ligne qui l'explique.
    """
    if avant is None:
        return
    fin = time.time() + ECHANGE_DELAI_S
    while time.time() < fin:
        combien = _compter_echanges(console, page)
        if combien is not None and combien > avant:
            return
        page.wait_for_timeout(100)
    console.journal.warning(
        "💬 le champ s'est vidé mais aucun échange neuf n'a paru en %.0f s "
        "(%s avant, autant après) — on tient le message pour parti ; si le "
        "tour repart vide, c'est ici qu'il faut regarder", ECHANGE_DELAI_S,
        avant)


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
           "AGENT_PREFIXE", "JS_ASSISTANTS", "ORIGINE",
           "ECHANGE", "QUESTION", "REPLIQUE", "BRUIT", "FINI", "JS_ECHANGES",
           "JS_TELEVERSEMENT",
           "AUTH_HOTES", "RE_COURRIEL", "TUILES_COMPTE",
           "IDENTIFIANT", "MOT_DE_PASSE", "VALIDER", "KMSI_CASE", "DEFI_MFA",
           "RE_DEFI",
           "PRET", "COMPTE", "SAISIE_ID", "SAISIE_MDP", "MFA", "KMSI",
           "INCONNU", "HORS_LIGNE"]
