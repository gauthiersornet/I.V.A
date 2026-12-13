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
"""Acceptation du CONNECTEUR CLAUDE — étape 6.

Le Claude Agent SDK est déjà agentique : il n'y a pas d'agent à écrire ici,
seulement un RACCORDEMENT. Ce banc éprouve donc le raccordement, et il le fait
**sans lancer le CLI ni parler au réseau** — la fabrique du client est
remplaçable, et tout le reste est du code ordinaire qui se vérifie en une
seconde. Un banc qui met deux minutes à tourner est un banc qu'on ne lance plus.

Quatre choses s'y jouent, et chacune répond à une panne qu'on peut nommer.

  • **Aucune liste d'auto-accord** (§ 3.6, règle 2). L'archive en portait une —
    `{Read, Glob, Grep, WebSearch, WebFetch}` accordés sans passer par la porte.
    On vérifie ici que `allowed_tools` reste VIDE et que le gardiennage passe
    par le hook `PreToolUse`, seul point que le CLI ne court-circuite pas.

  • **Un outil non déclaré est refusé** (règle 1). Sans cela il échapperait à
    tout réglage, et l'onglet Cerveau serait décoratif pour cet outil-là.

  • **Nos MCP gardent LEUR politique** alors qu'ils sont appelés de l'intérieur
    d'un SDK. L'aller-retour complet est joué : le gestionnaire gare l'appel,
    l'orchestrateur répond, le SDK reprend.

  • **La garantie du § 7.3 se MESURE.** Décochée, elle rend `False` avec son
    motif — et le corps ferme alors le canal d'outils.

    python tests/etape6_claude.py
"""

import asyncio
import collections
import importlib.util
import json
import logging
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import contrats as ct
from core.hote import HoteCorps
from core.porte.porte import Porte
from core.porte.questions import FileQuestions
from core import relance as rl
from core.registre import Registre
from core.sas import Sas

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu!r}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


def attendre_que(predicat, delai=3.0, pas=0.005):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if predicat():
            return True
        time.sleep(pas)
    return predicat()


MUET = logging.getLogger("banc.claude.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent


# ============================================================================
# Un SDK factice : il rend ce qu'on lui dicte, et il ATTEND ses outils.
# ============================================================================
def _flux_texte(texte):
    from claude_agent_sdk import StreamEvent
    return StreamEvent(uuid="u", session_id="s1",
                       event={"type": "content_block_delta",
                              "delta": {"type": "text_delta", "text": texte}})


def _assistant(*blocs):
    from claude_agent_sdk import AssistantMessage
    return AssistantMessage(content=list(blocs), model="factice")


def _fin(erreur=False, resultat=None):
    from claude_agent_sdk import ResultMessage
    return ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1,
                         is_error=erreur, num_turns=1, session_id="s1",
                         result=resultat)


class FauxClient:
    """Le SDK, en cinq méthodes — et un flux PERMANENT, comme le vrai.

    `receive_messages()` ne s'arrête jamais : c'est ce qui permet à une fin de
    travail de fond d'arriver ENTRE deux tours, là où `receive_response()`
    aurait déjà rendu la main.
    """

    dernier = None

    def __init__(self, options):
        self.options = options
        self.mod = None
        self.scenario = "outil"
        self.envois, self.recu = [], []
        self.interruptions, self.ferme = 0, False
        self._etapes = collections.deque()
        self._verrou = threading.Lock()
        FauxClient.dernier = self

    async def connect(self):
        return None

    async def disconnect(self):
        self.ferme = True

    async def interrupt(self):
        self.interruptions += 1

    async def query(self, prompt):
        self.envois.append(prompt)
        self._pousser(self._programme(self.scenario))

    def emettre(self, *messages):
        """Ce que le CLI émet SANS qu'on lui ait rien demandé — depuis le banc."""
        self._pousser(list(messages))

    def _pousser(self, etapes):
        with self._verrou:
            self._etapes.extend(etapes)

    def _prendre(self):
        with self._verrou:
            return self._etapes.popleft() if self._etapes else None

    async def receive_messages(self):
        while True:
            etape = self._prendre()
            if etape is None:
                await asyncio.sleep(0.002)
                continue
            if callable(etape):
                # Une étape ACTIVE : le SDK invoque un gestionnaire d'outil et
                # ATTEND sa réponse. C'est cette suspension-là que le pont doit
                # savoir traverser.
                await etape(self)
                continue
            yield etape

    def _programme(self, scenario):
        from claude_agent_sdk import TextBlock, ToolUseBlock
        from AIConnector.claude.mod import PREFIXE

        if scenario == "muet":
            return [_flux_texte("Bonjour à toi."),
                    _assistant(TextBlock(text="Bonjour à toi.")), _fin()]
        if scenario == "sans_flux":
            # Pas de message partiel : le tour ne doit pas être muet pour
            # autant. C'est le repli du § 7.2.
            return [_assistant(TextBlock(text="Réponse sans flux partiel.")),
                    _fin()]

        async def _outil(faux):
            faux.recu.append(await faux.mod._gestionnaire("poste.fenetre")({}))

        return [_flux_texte("Je regarde. "),
                _assistant(TextBlock(text="Je regarde. "),
                           ToolUseBlock(id="t1",
                                        name=PREFIXE + "poste_fenetre",
                                        input={})),
                _outil,
                _flux_texte("C'est le bloc-notes."),
                _assistant(TextBlock(text="C'est le bloc-notes.")),
                _fin()]


def monter(reglages=None, outils=()):
    """Un connecteur Claude complet, sur un SDK factice."""
    c = cf.Config(racine=RACINE)
    c.ecrire("ai.claude.actif", True)
    c.ecrire("ai.claude.config.dossier", str(RACINE / "agent_workspace"))
    for cle, v in (reglages or {}).items():
        if cle.startswith("droits."):
            c.ecrire(f"ai.claude.{cle}", v)
        else:
            c.ecrire(f"ai.claude.config.{cle}", v)
    f = FileQuestions(pas=0.005)
    reg = Registre({"ai": RACINE / "AIConnector"}, c)
    sonnette = rl.Sonnette(journal=MUET)
    hote = HoteCorps(config=c, registre=reg, porte=Porte(c, f, journal=MUET),
                     file=f, sas=Sas(c, journal=MUET), sonnette=sonnette,
                     workspace=RACINE / "workspace", journal=MUET)
    reg.hote = hote
    reg.decouvrir()

    # On laisse le REGISTRE importer, et l'on ne remplace que la fabrique du
    # client. Le charger soi-même par son chemin casserait le `from . import
    # pont` : c'est le registre qui fait du dossier d'un mod un PAQUET (§ 6.1),
    # et un banc qui contourne cela n'éprouve plus ce qui tourne vraiment.
    ok, motif = reg.activer("claude")
    module = sys.modules.get("_mod_ai_claude")
    if module is not None:
        module.Mod._FABRIQUE = FauxClient
    mod = reg.module("claude")
    if mod is not None and outils:
        mod.declarer_outils(list(outils))
        if FauxClient.dernier is not None:
            FauxClient.dernier.mod = mod
    return mod, (ok, motif, c, reg, f, module, sonnette)


OUTIL_FENETRE = {
    "nom": "poste.fenetre",
    "description": "Le titre de la fenêtre au premier plan.",
    "risque": ct.LECTURE, "portee": ct.LOCALE, "droits": [],
    "genre_retour": ct.TEXTE, "schema": {},
    "source": "poste",
}


# ============================================================================
print("— A. Le manifeste, lu SANS importer —")
# ============================================================================
brut = json.loads((RACINE / "AIConnector/claude/manifeste.json"
                   ).read_text(encoding="utf-8"))
egal("il se déclare connecteur", brut["type"], "ai")
egal("… et nomme sa dépendance, VÉRIFIÉE et jamais installée en silence",
     brut["dependances"], ["claude_agent_sdk"])
cas("claude-agent-sdk est présent sur ce poste",
    importlib.util.find_spec("claude_agent_sdk") is not None)
cas("il réclame des droits — contrairement au cerveau local, ce SDK AGIT sur "
    "la machine, et chaque geste doit être réglable", len(brut["droits"]) >= 5)
cas("… et AUCUN ne naît fermé : rien n'est interdit d'avance, tout passe par "
    "la porte", all(d.get("defaut", "demander") == "demander"
                    for d in brut["droits"]))
regimes = {c["cle"]: c.get("regime") for c in brut["config"]}
# Invariant 2 du § 11.2 : un réglage déclaré `vif` doit MORDRE à chaud. Tout
# ce qui part dans les options du SDK ne mord qu'à la reconnexion, et le
# déclarer `vif` promettrait un effet qu'on ne tient pas.
A_LOUVERTURE = {"auth", "cle_api", "modele", "effort", "reflexion",
                "sans_trace_exige", "dossier", "tours_max", "budget_usd"}
cas("ce qui part avec l'ouverture de la session est déclaré « reconnexion » — "
    "le promettre vif serait un réglage qui s'affiche et n'agit pas",
    all(regimes.get(k) == "reconnexion" for k in A_LOUVERTURE),
    detail=str({k: regimes.get(k) for k in A_LOUVERTURE}))
egal("… et « sonnerie », relu à chaque signal, est déclaré vif",
     regimes.get("sonnerie"), "vif")
cas("la clé API est un champ « secret » — donc jamais écrite (§ 11.3)",
    next(c["type"] for c in brut["config"] if c["cle"] == "cle_api") == "secret")

# ============================================================================
print()
print("— B. § 3.6 règle 1 : les OUTILS_INTERNES couvrent TOUT le SDK —")
# ============================================================================
mod, reste = monter()
ok, motif, c, reg, f, module, sonnette = reste
cas("le connecteur démarre", ok, detail=motif)

internes = {o["nom"]: o for o in module.Mod.OUTILS_INTERNES}
cas("les outils du SDK sont déclarés en MÉTA, jamais en noms nus",
    all(isinstance(o, dict) and "risque" in o and "droits" in o
        for o in internes.values()))
declares = {d["cle"] for d in brut["droits"]}
reclames = {d for o in internes.values() for d in o["droits"]}
cas("… et chaque droit qu'ils réclament est DÉCLARÉ au manifeste (§ 3.2) — "
    "sinon la porte refuserait à l'appel", reclames <= declares,
    detail=f"orphelins : {sorted(reclames - declares)}")
cas("tous portent `hors_sas` : leur résultat entre dans le modèle sans "
    "passer par le sas, et l'onglet doit le DIRE (§ 2.1)",
    all(o.get("hors_sas") for o in internes.values()))
cas("`Bash` naît avec accord humain et sans blanc-seing possible",
    internes["Bash"].get("accord_humain")
    and ct.normaliser_outil(internes["Bash"])["memorisable"] is False)
cas("… `Task` aussi : un sous-agent lance SES outils, chacun repassant ici",
    internes["Task"].get("accord_humain"))

# LA DÉLÉGATION SE DÉCLARE SOUS SES DEUX NOMS. Le CLI a renommé cet outil
# `Task` → `Agent`, et la règle 1 refuse tout outil non déclaré : le renommage
# a donc rendu la délégation impossible, avec un motif qui accusait le modèle
# d'employer un outil inconnu là où c'est notre liste qui avait vieilli. Le
# défaut est SILENCIEUX pour qui lit le code — la ligne `Task` est toujours là,
# parfaitement correcte, et rien ne dit qu'elle ne désigne plus rien.
for _nom in ("Agent", "Task"):
    cas(f"« {_nom} » est déclaré : la version du CLI ne décide pas si l'on "
        f"sait déléguer", _nom in internes,
        detail=f"déclarés : {sorted(internes)}")
egal("… et les deux réclament le MÊME droit, sinon l'un des deux "
     "s'autoriserait sans que l'onglet le montre",
     internes["Agent"]["droits"], internes["Task"]["droits"])
cas("… et les deux exigent l'accord humain : un sous-agent ne se mémorise "
    "pas, quel que soit le nom qu'il porte",
    all(internes[n].get("accord_humain")
        and ct.normaliser_outil(internes[n])["memorisable"] is False
        for n in ("Agent", "Task")))
egal("`WebFetch` est de portée SORTANTE — il fait quitter le poste",
     internes["WebFetch"]["portee"], ct.SORTANTE)

# ============================================================================
print()
print("— C. Aucune liste d'auto-accord (§ 3.6, règle 2) —")
# ============================================================================
mod2, reste2 = monter(outils=[OUTIL_FENETRE])
_, motif2, c2, reg2, f2, module2, sonnette2 = reste2
opts = FauxClient.dernier.options
cas("la session s'ouvre avec le catalogue", FauxClient.dernier is not None)
egal("`allowed_tools` est VIDE — pas un outil ne s'exécute sans la porte",
     list(opts.allowed_tools), [])
egal("… et le mode de permission reste `default`", opts.permission_mode,
     "default")
cas("TOUS les outils du SDK sont offerts au modèle : on ne l'en prive pas, "
    "on les fait passer par la porte",
    set(opts.tools) == set(internes.keys()), detail=str(opts.tools))
cas("le gardiennage passe par le hook `PreToolUse` — le seul point que le CLI "
    "ne court-circuite pas", "PreToolUse" in (opts.hooks or {}))
cas("… et un hook au départ du tour relève la transcription, pour pouvoir "
    "l'effacer même quand aucun outil n'a servi",
    "UserPromptSubmit" in (opts.hooks or {}))
cas("nos MCP sont remis au SDK comme un serveur en processus",
    "corps" in (opts.mcp_servers or {}))

# ============================================================================
print()
print("— D. La garantie du § 7.3 se MESURE —")
# ============================================================================
g = mod2.garanties()
egal("case cochée : la session est isolée, donc sans trace",
     g["sans_trace"], True)
cas("… et le motif DIT ce qui a été isolé, plutôt que d'affirmer",
    "isolée" in g.get("motif", ""), detail=g.get("motif", ""))
egal("aucun réglage du poste n'est chargé — donc aucune règle d'auto-accord "
     "héritée", list(opts.setting_sources), [])
cas("… aucun serveur MCP tiers non plus", opts.strict_mcp_config)
cas("… et aucune reprise de conversation", not opts.continue_conversation)

mod3, reste3 = monter(reglages={"sans_trace_exige": False})
g3 = mod3.garanties()
egal("case décochée : la garantie TOMBE", g3["sans_trace"], False)
cas("… et elle rend SON motif, pas la question répétée — le corps ferme alors "
    "le canal d'outils et détruit la passerelle",
    "décochée" in g3.get("motif", ""), detail=g3.get("motif", ""))

# ============================================================================
print()
print("— E. La passerelle : le connecteur fait suivre, il ne tranche pas —")
# ============================================================================
def hook(mod, file, nom, args, reponse):
    """Joue un appel d'outil du SDK et répond à la porte comme un humain."""
    boite = {}

    def _courir():
        entree = {"hook_event_name": "PreToolUse", "tool_name": nom,
                  "tool_input": args, "tool_use_id": "tu1",
                  "session_id": "s1", "transcript_path": "", "cwd": "."}
        boite["r"] = asyncio.run(mod._avant_outil(entree, "tu1", {}))

    t = threading.Thread(target=_courir, daemon=True)
    t.start()
    if not attendre_que(lambda: file.en_attente() >= 1 or "r" in boite):
        t.join(1)
        return boite.get("r"), None
    if "r" in boite:
        t.join(1)
        return boite["r"], None
    q = file.prochaine()
    if reponse is None:
        file.interrompre("bouton ⏹")
    else:
        file.repondre(q.id, reponse)
    t.join(3)
    return boite.get("r"), q


def verdict(sortie):
    return ((sortie or {}).get("hookSpecificOutput") or {}
            ).get("permissionDecision")


def raison(sortie):
    return ((sortie or {}).get("hookSpecificOutput") or {}
            ).get("permissionDecisionReason", "")


mod4, reste4 = monter(outils=[OUTIL_FENETRE])
_, _, c4, reg4, f4, module4, sonnette4 = reste4

sortie, q = hook(mod4, f4, "Bash", {"command": "ls -la"}, "Oui")
egal("le SDK veut lancer `Bash` : la question est POSÉE à l'utilisateur",
     verdict(sortie), "allow")
cas("… et elle est posée par le connecteur, pas par « le corps »",
    q is not None and q.module == "claude", detail=str(q and q.module))
cas("… avec un APERÇU qui montre la commande : approuver ce qu'on ne "
    "comprend pas n'est pas approuver (§ 2.3)",
    q is not None and "ls -la" in (q.apercu or ""),
    detail=str(q and q.apercu))
cas("… et sans « Toujours » : la classe « exécution » n'accepte aucun "
    "blanc-seing", q is not None and "Toujours" not in (q.options or []),
    detail=str(q and q.options))

sortie, _ = hook(mod4, f4, "Bash", {"command": "ls"}, "Non")
egal("refusée, la réponse est un REFUS pour le SDK", verdict(sortie), "deny")
cas("… et le motif part au modèle, qui saura que l'appel n'a PAS eu lieu",
    bool(raison(sortie)), detail=raison(sortie))

sortie, q = hook(mod4, f4, "OutilInvente", {"x": 1}, "Oui")
egal("un outil NON déclaré est refusé, sans même déranger l'utilisateur",
     verdict(sortie), "deny")
cas("… et le motif dit pourquoi : il échapperait à tout réglage",
    "déclaré" in raison(sortie), detail=raison(sortie))
egal("… personne n'a été dérangé pour cela", q, None)

from AIConnector.claude.mod import PREFIXE
sortie, q = hook(mod4, f4, PREFIXE + "poste_fenetre", {}, "Oui")
egal("un outil DU CORPS passe le hook sans question", verdict(sortie), "allow")
cas("… parce que la porte s'applique dans l'orchestrateur, après `evaluer()` "
    "et avant le sas — demander ici la poserait DEUX fois", q is None)

c4.ecrire("ai.claude.droits.aller_sur_le_web", ct.INTERDIT)
sortie, q = hook(mod4, f4, "WebFetch", {"url": "https://exemple.fr"}, "Oui")
egal("un droit réglé « interdit » ferme l'outil sans poser de question",
     verdict(sortie), "deny")
egal("… et personne n'a été dérangé", q, None)

# ============================================================================
print()
print("— F. `risque_interne` : l'aperçu, et le RELÈVEMENT —")
# ============================================================================
e = mod4.risque_interne("Bash", {"command": "echo bonjour"})
cas("une commande ordinaire porte son aperçu", "echo bonjour" in e.apercu)
egal("… et reste au risque de sa classe", e.risque, None)

e = mod4.risque_interne("Bash", {"command": "rm -rf /tmp/chose"})
egal("une commande franchement destructrice RELÈVE le risque",
     e.risque, ct.DESTRUCTION)
cas("… et le motif l'explique à l'utilisateur", "irréversible" in e.motif)

e = mod4.risque_interne("Write", {"file_path": str(RACINE / "agent_workspace"
                                                   / "note.txt")})
egal("écrire DANS le dossier de travail ne relève rien", e.risque, None)
e = mod4.risque_interne("Write", {"file_path": str(RACINE / "config.json")})
egal("… écrire HORS du dossier de travail, si", e.risque, ct.DESTRUCTION)
cas("… et le motif le nomme", "HORS" in e.motif, detail=e.motif)

# ============================================================================
print()
print("— G. L'aller-retour complet : nos MCP gardent LEUR politique —")
# ============================================================================
mod5, reste5 = monter(outils=[OUTIL_FENETRE])
_, _, c5, reg5, f5, module5, sonnette5 = reste5
faux = FauxClient.dernier
faux.mod, faux.scenario = mod5, "outil"

flux = mod5.envoyer(ct.Tour(texte="quelle fenêtre ?"))
evenements = list(flux)
paroles = [e.texte for e in evenements if isinstance(e, ct.Parole)]
appels = [e for e in evenements if isinstance(e, ct.AppelOutil)]
fins = [e for e in evenements if isinstance(e, ct.Fin)]

cas("le tour parle AVANT d'appeler — la phrase est rendue au fil de l'eau",
    paroles and "Je regarde" in paroles[0], detail=str(paroles))
egal("un appel d'outil du corps remonte, NORMALISÉ", len(appels), 1)
egal("… sous le nom du corps, pas celui du SDK", appels[0].nom,
     "poste.fenetre")
cas("… avec un id attribué par le CONNECTEUR, jamais repris du modèle",
    appels[0].id == "1", detail=appels[0].id)
cas("… et le flux se clôt pour que l'orchestrateur puisse répondre",
    fins and fins[-1].motif == "")

suite = mod5.repondre_outils([(appels[0].id,
                               ct.Resultat(texte="Bloc-notes — sans titre"))])
evenements2 = list(suite)
paroles2 = [e.texte for e in evenements2 if isinstance(e, ct.Parole)]
cas("répondre PRODUIT la suite (§ 7.1) : le SDK reprend là où il attendait",
    any("bloc-notes" in p.lower() for p in paroles2), detail=str(paroles2))
cas("… et le tour se termine", any(isinstance(e, ct.Fin) for e in evenements2))
cas("le gestionnaire a bien reçu ce que le CORPS a laissé remonter",
    faux.recu and "Bloc-notes" in json.dumps(faux.recu[0], ensure_ascii=False),
    detail=str(faux.recu))

refus = module5._reponse_mcp(ct.Resultat.refus("refusé par l'utilisateur"))
cas("un refus répond QUAND MÊME au modèle (invariant 4)",
    refus["is_error"] and "refusé" in refus["content"][0]["text"])

# ============================================================================
print()
print("— H. Le repli sans flux partiel, et le barge-in —")
# ============================================================================
mod6, reste6 = monter(outils=[OUTIL_FENETRE])
faux6 = FauxClient.dernier
faux6.mod, faux6.scenario = mod6, "muet"
paroles6 = [e.texte for e in mod6.envoyer(ct.Tour(texte="bonjour"))
            if isinstance(e, ct.Parole)]
cas("un tour sans outil parle", any("Bonjour" in p for p in paroles6),
    detail=str(paroles6))

faux6.scenario = "sans_flux"
paroles6 = [e.texte for e in mod6.envoyer(ct.Tour(texte="et encore ?"))
            if isinstance(e, ct.Parole)]
cas("sans message partiel, le tour n'est pas MUET pour autant",
    any("flux partiel" in p for p in paroles6), detail=str(paroles6))

# La consigne système du CORPS : le SDK la pose à l'ouverture, mais la session
# s'est ouverte AVANT que le corps ne la donne. L'oublier la perdait pour toute
# la session — le modèle parlait comme il l'entendait et le réglage de voix
# paraissait mort.
mod8, reste8 = monter(outils=[OUTIL_FENETRE])
faux8 = FauxClient.dernier
faux8.mod, faux8.scenario = mod8, "muet"
list(mod8.envoyer(ct.Tour(texte="bonjour", consigne_systeme="Parle court.")))
cas("la consigne du corps part dès le PREMIER tour", faux8.envois
    and "Parle court." in str(faux8.envois[0]), detail=str(faux8.envois[:1]))
list(mod8.envoyer(ct.Tour(texte="encore", consigne_systeme="Parle court.")))
cas("… et ne se répète pas au tour suivant : la redire à chaque tour "
    "mangerait du contexte pour rien",
    len(faux8.envois) > 1 and "Parle court." not in str(faux8.envois[1]),
    detail=str(faux8.envois[1:2]))
list(mod8.envoyer(ct.Tour(texte="change", consigne_systeme="Parle long.")))
cas("… mais un CHANGEMENT en séance mord tout de suite",
    len(faux8.envois) > 2 and "Parle long." in str(faux8.envois[2]),
    detail=str(faux8.envois[2:3]))
mod8.fermer()

mod7, reste7 = monter(outils=[OUTIL_FENETRE])
faux7 = FauxClient.dernier
faux7.mod, faux7.scenario = mod7, "outil"
flux7 = mod7.envoyer(ct.Tour(texte="quelle fenêtre ?"))
appels7 = [e for e in flux7 if isinstance(e, ct.AppelOutil)]
cas("un appel est garé", len(appels7) == 1)
mod7.interrompre_tour()
# ON ATTEND, ET C'EST LA PROMESSE QU'ON MESURE. Le critère lisait le compteur
# à l'instruction SUIVANTE : l'interruption part au SDK par un autre fil, et
# sur une machine chargée elle n'y était pas encore. Le banc rougissait une
# fois sur trois — toujours ici, jamais ailleurs — et un banc qui rougit au
# hasard apprend à ignorer le rouge.
#
# La promesse est « l'interruption ATTEINT le SDK », pas « elle l'atteint avant
# la ligne suivante ». Le critère d'après attendait déjà ainsi ; celui-ci avait
# été écrit sans, et rien ne le distinguait.
cas("⏹ : l'interruption part au SDK",
    attendre_que(lambda: faux7.interruptions >= 1),
    detail=f"{faux7.interruptions} interruption(s)")
cas("… et l'appel garé est LIBÉRÉ — sinon le tour du SDK resterait ouvert "
    "et le ⏹ n'aurait aucun effet visible",
    attendre_que(lambda: bool(faux7.recu)), detail=str(faux7.recu))
cas("… sur un refus, pas sur un silence",
    faux7.recu and faux7.recu[0].get("is_error"))
mod7.fermer()
cas("`fermer()` est définitif : le client est fermé", faux7.ferme)

# ============================================================================
print()
print("— J. La SONNETTE : « je lance ça et je reviens vers toi » —")
# ============================================================================
def _tache_finie(tache="t9", statut="completed", resume="le rapport est prêt"):
    from claude_agent_sdk import TaskNotificationMessage
    return TaskNotificationMessage(
        subtype="task_notification", data={}, task_id=tache, status=statut,
        output_file="", summary=resume, uuid="u9", session_id="s1")


def _tache_lancee(tache="t9", quoi="analyser les ventes"):
    from claude_agent_sdk import TaskStartedMessage
    return TaskStartedMessage(subtype="task_started", data={}, task_id=tache,
                              description=quoi, uuid="u8", session_id="s1")


mod9, reste9 = monter(outils=[OUTIL_FENETRE])
_, _, c9, reg9, f9, module9, sonnette9 = reste9
faux9 = FauxClient.dernier
faux9.mod, faux9.scenario = mod9, "muet"

# Le droit est réglé « autorisé » : on éprouve la MÉCANIQUE, la porte a sa
# propre section. Laissé à « demander », chaque sonnerie ouvrirait un dialogue.
c9.ecrire("ai.claude.droits.prendre_la_parole", ct.AUTORISE)

# Un tour ordinaire, pour que la tâche démarre pendant qu'on écoute.
list(mod9.envoyer(ct.Tour(texte="lance l'analyse")))
faux9.emettre(_tache_lancee())
cas("le connecteur retient ce qu'une tâche de fond était censée faire",
    attendre_que(lambda: mod9.etat()["taches_en_fond"] == 1))

# … et elle se termine ALORS QUE PLUS PERSONNE NE PARLE. C'est tout l'enjeu :
# `receive_response()` aurait déjà rendu la main, et ce message n'aurait eu
# aucun destinataire.
faux9.emettre(_tache_finie())
cas("la fin d'un travail de fond fait SONNER, hors de tout tour",
    attendre_que(lambda: sonnette9.en_attente() == 1),
    detail=f"en attente : {sonnette9.en_attente()}")
relance = sonnette9.prochaine()
cas("… la sonnerie nomme le travail en français, pas par son identifiant",
    relance and "analyser les ventes" in relance.motif,
    detail=str(relance and relance.motif))
cas("… et ce qu'on remet au modèle dit que ce n'est PAS l'utilisateur qui "
    "parle — sinon il répondrait à quelqu'un qui n'a rien dit",
    relance and "n'est pas l'utilisateur" in relance.texte,
    detail=str(relance and relance.texte[:80]))
cas("… le résumé de la tâche voyage avec",
    relance and "rapport est prêt" in relance.texte)

# Le doublon : le SDK prévient qu'une fin peut arriver par DEUX messages.
faux9.emettre(_tache_finie())
time.sleep(0.15)
egal("un second signal pour la MÊME tâche ne sonne pas deux fois",
     sonnette9.en_attente(), 0)

# Pendant un tour, on ne sonne pas : le CLI remet lui-même la fin au modèle.
faux9.emettre(_tache_lancee("t10", "compiler le projet"))
attendre_que(lambda: mod9.etat()["taches_en_fond"] >= 1)
mod9._en_tour.set()          # un tour est en vol
faux9.emettre(_tache_finie("t10", "completed", "compilé"))
time.sleep(0.15)
egal("une tâche qui se termine PENDANT un tour ne sonne pas — le modèle en "
     "parlera lui-même, et sonner donnerait deux fois le même résultat",
     sonnette9.en_attente(), 0)
mod9._en_tour.clear()

# Le réglage « jamais » ferme la sonnerie sans toucher au droit.
c9.ecrire("ai.claude.config.sonnerie", "jamais")
faux9.emettre(_tache_finie("t11", "completed", "fini"))
time.sleep(0.15)
egal("réglée sur « jamais », plus rien ne sonne", sonnette9.en_attente(), 0)
c9.ecrire("ai.claude.config.sonnerie", "taches")

# Et le DROIT reste au-dessus du réglage.
c9.ecrire("ai.claude.droits.prendre_la_parole", ct.INTERDIT)
faux9.emettre(_tache_finie("t12", "completed", "fini"))
time.sleep(0.15)
egal("droit fermé : le module a beau signaler, il ne prend pas la parole",
     sonnette9.en_attente(), 0)
mod9.fermer()

# ---- la sonnette elle-même, sans SDK ----
journal_muet = MUET
s = rl.Sonnette(plafond=2, journal=journal_muet)
ok_s, _ = s.deposer(rl.Relance(source="a", motif="m1", texte="t1", cle="k1"))
cas("une sonnerie se dépose", ok_s)
ok_s, pourquoi = s.deposer(rl.Relance(source="a", motif="m1", texte="t1",
                                      cle="k1"))
cas("… le même événement ne se dépose pas deux fois", not ok_s,
    detail=pourquoi)
s.deposer(rl.Relance(source="a", motif="m2", texte="t2", cle="k2"))
ok_s, pourquoi = s.deposer(rl.Relance(source="a", motif="m3", texte="t3",
                                      cle="k3"))
cas("… et au-delà du plafond on REFUSE, plutôt que d'empiler cent tours",
    not ok_s, detail=pourquoi)
cas("le refus est RENDU au module, qui saura que sa promesse ne tient pas",
    "attente" in pourquoi, detail=pourquoi)
egal("vider écarte tout", s.vider("⏹"), 2)
cas("… y compris les clés vues : après un arrêt, un travail qui se resignale "
    "doit pouvoir sonner de nouveau",
    s.deposer(rl.Relance(source="a", motif="m1", texte="t1", cle="k1"))[0])

# ============================================================================
print()
print("— I. Les noms d'outils traduits, et la correspondance gardée —")
# ============================================================================
deja = {}
egal("« poste.saisir » devient un nom que MCP accepte",
     module5._nom_sdk("poste.saisir", deja), "poste_saisir")
deja["poste_saisir"] = "x"
egal("… et deux noms différents qui se traduisent PAREIL ne se retrouvent "
     "jamais sous le même — sinon un appel reviendrait sous un nom que le "
     "registre ne connaît pas", module5._nom_sdk("poste/saisir", deja),
     "poste_saisir_2")
egal("… un tiret est déjà légal : on ne traduit que ce qu'il faut",
     module5._nom_sdk("poste-saisir", {}), "poste-saisir")

# ============================================================================
print()
print("— LE LECTEUR DU SDK FERME LE CANAL SUR TOUTES SES SORTIES —")
# ============================================================================
# EN FACE, L'ATTENTE EST SANS DÉLAI. `Canal.evenements()` fait
# `self._file.get(timeout=grace if salve else None)` : tant qu'aucun appel
# n'est garé, `timeout=None`. Si personne ne poste le `FIN`, le corps attend
# pour toujours — pas une erreur, pas un délai : un silence.
#
# Trois sorties de `_lire_toujours` fermaient le canal ; deux ne le faisaient
# pas, et les deux arrivent : l'ANNULATION (`except asyncio.CancelledError:
# raise`, à chaque fermeture de session) et la FIN PROPRE du flux
# (`receive_messages()` épuisé sans `ResultMessage` — or le `Fin` nominal naît
# de la lecture de CE message). La même classe que partout ailleurs ici : une
# branche sur quatre qui diffère.
#
# On l'éprouve sur l'ARBRE : le `finally` est la seule construction qui couvre
# TOUTES les sorties, y compris celles qu'on n'a pas prévues, et une relecture
# ne prouverait rien sur la branche qu'on ajoutera demain.
import ast as _ast                                                # noqa: E402

_src_cl = (RACINE / "AIConnector/claude/mod.py").read_text(encoding="utf-8")
_lecteur = next((n for n in _ast.walk(_ast.parse(_src_cl))
                 if isinstance(n, _ast.AsyncFunctionDef)
                 and n.name == "_lire_toujours"), None)
cas("le lecteur permanent existe — sans lui le critère suivant est vide",
    _lecteur is not None)
_essais = [n for n in _ast.walk(_lecteur) if isinstance(n, _ast.Try)] \
    if _lecteur else []
_couvrant = [t for t in _essais if t.finalbody]
cas("… et il porte un `finally` : c'est la SEULE construction qui couvre les "
    "sorties qu'on n'a pas prévues, y compris celle qu'on ajoutera demain",
    bool(_couvrant), detail=f"{len(_essais)} try, {len(_couvrant)} avec finally")
_ferme = any("finir" in _ast.unparse(n)
             for t in _couvrant for n in t.finalbody)
cas("… qui FERME le canal : sans quoi une annulation ou une fin de flux sans "
    "message de résultat laisse le corps attendre sans délai un `Fin` que "
    "personne ne postera plus", _ferme)
cas("… et il ne le ferme que si un tour est EN VOL — ce lecteur est permanent, "
    "il vit entre les tours, et conclure un tour qui n'existe pas en "
    "inventerait la fin",
    any("_en_tour" in _ast.unparse(n)
        for t in _couvrant for n in t.finalbody))

# ============================================================================
print()
print("— K. `claude.exe` se lance SANS FENÊTRE —")
# CONSTATÉ le 2026-09-28 depuis `IVA.exe` : le cerveau Claude ouvre une fenêtre
# de terminal, Copilot non. `claude.exe` est un programme console ; lancé par
# un parent SANS console (l'exécutable fenêtré), Windows lui en ouvre une — et
# la fermer coupe la session. Depuis un terminal, il hérite de la console du
# parent : c'est pour cela qu'on ne l'avait jamais vu.
#
# MESURÉ depuis `pythonw.exe` (parent sans console), vraie session du SDK :
# sans le lanceur, QUATRE fenêtres (la vérification de version puis la
# session, chacune avec son hôte Terminal) ; avec, aucune, session ouverte.
# Ce banc-ci tourne dans une console : il ne peut pas revoir la fenêtre, il
# éprouve donc ce qui la supprime — le drapeau, porté jusqu'au lancement.
import types as _types                                            # noqa: E402

from AIConnector.claude import mod as _cl                         # noqa: E402


class _FauxAnyio:
    """Ce que le transport du SDK appelle d'`anyio`, et rien de plus."""
    Lock = "verrou"

    def __init__(self):
        self.recus = []

    async def open_process(self, *args, **kwargs):
        self.recus.append((args, kwargs))
        return "processus"


_faux = _FauxAnyio()
_transport = _types.SimpleNamespace(anyio=_faux)
_pose = _cl._lancer_sans_fenetre(_transport)
cas("le lanceur se pose sur le transport", _pose[0], detail=_pose[1])
_rendu = asyncio.run(_transport.anyio.open_process(["claude", "-v"],
                                                   stdout=-1))
cas("… et le lancement porte CREATE_NO_WINDOW",
    bool(_faux.recus)
    and _faux.recus[-1][1].get("creationflags") == 0x08000000)
cas("… sans rien changer au reste de l'appel, ni à ce qu'il rend",
    bool(_faux.recus) and _faux.recus[-1][0] == (["claude", "-v"],)
    and _faux.recus[-1][1].get("stdout") == -1 and _rendu == "processus")
asyncio.run(_transport.anyio.open_process(["claude"], creationflags=0x200))
cas("… il AJOUTE au drapeau déjà là, il ne le remplace pas",
    _faux.recus[-1][1]["creationflags"] == 0x08000200)
cas("… et tout le reste d'`anyio` passe tel quel",
    _transport.anyio.Lock == "verrou")
_avant_k = _transport.anyio
_encore = _cl._lancer_sans_fenetre(_transport)
cas("… posé deux fois, il ne s'empile pas",
    _encore[0] and _transport.anyio is _avant_k, detail=_encore[1])
_change = _cl._lancer_sans_fenetre(_types.SimpleNamespace())
cas("un transport qui a changé de forme : refus AVEC son motif, sans lever — "
    "la session s'ouvrira avec la fenêtre plutôt que de ne pas s'ouvrir",
    _change[0] is False and bool(_change[1]), detail=_change[1])
_ouvrir_k = next((n for n in _ast.walk(_ast.parse(_src_cl))
                  if isinstance(n, _ast.FunctionDef) and n.name == "_ouvrir"),
                 None)
_corps_k = _ast.unparse(_ouvrir_k) if _ouvrir_k else ""
cas("`_ouvrir` le pose AVANT de fabriquer le client — le SDK lance deux fois, "
    "et le premier lancement est la vérification de version",
    "_lancer_sans_fenetre(" in _corps_k and "fabrique(options)" in _corps_k
    and _corps_k.index("_lancer_sans_fenetre(")
    < _corps_k.index("fabrique(options)"))
cas("… et DIT quand il n'a pas pu, au lieu de laisser la fenêtre sans "
    "explication", "logger.warning" in _corps_k)
if sys.platform == "win32":
    from subprocess import PIPE as _PIPE                          # noqa: E402

    from claude_agent_sdk._internal.transport import (            # noqa: E402
        subprocess_cli as _vrai_transport)
    _vrai = _cl._lancer_sans_fenetre()
    cas("sur le VRAI transport du SDK installé, il se pose",
        _vrai[0] and isinstance(_vrai_transport.anyio,
                                _cl._LanceurSansFenetre), detail=_vrai[1])

    async def _enfant():
        p = await _vrai_transport.anyio.open_process(
            [sys.executable, "-c", "print('vu')"], stdout=_PIPE)
        sortie = await p.stdout.receive()
        await p.wait()
        return sortie.decode().strip(), p.returncode

    _dit = asyncio.run(_enfant())
    cas("… et un vrai processus lancé ainsi parle toujours par ses tubes — "
        "le drapeau retire la fenêtre, pas la conversation",
        _dit == ("vu", 0), detail=str(_dit))

for m in (mod, mod2, mod3, mod4, mod5, mod6):
    try:
        m.fermer()
    except Exception:
        pass

# ============================================================================
print()
if _echecs:
    print(f"❌ {len(_echecs)} échec(s) :")
    for t in _echecs:
        print(f"   • {t}")
    sys.exit(1)
print("✅ étape 6 — connecteur Claude : le raccordement tient.")
