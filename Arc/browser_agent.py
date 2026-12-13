#!/usr/bin/env python3
"""
Copilote navigateur — le micro-LLM donne des MAINS à un cerveau qui n'en a pas.

Doctrine § P : une agentique locale pour un cerveau sans mains. On lance un vrai
navigateur (Edge), l'utilisateur dialogue (« identifie-moi le bouton connexion »),
et l'app énumère les éléments interactifs de la page — chacun devient une POIGNÉE
(§ H.2). Le micro-LLM (Coder-3B, GBNF) DÉSIGNE l'élément dans cette liste
fermée : il ne peut pas halluciner un sélecteur, il choisit parmi ce qui existe
vraiment à l'écran. L'élément retenu, surligné pour confirmation, s'accumule dans
une spec technico-fonctionnelle — matière de l'automatisation à vibe-coder
ensuite (Playwright, puis RobotFramework).

Ce module est le NOYAU (premier jet) : lancer, énumérer, désigner, accumuler, en
CLI. La voix, l'anonymisation RGPD optionnelle et le relais Copilot se branchent
par-dessus, sans le toucher.

Playwright (API sync) est lié au thread qui crée le navigateur : toutes les
opérations sont confinées à un thread worker, comme dans copilot_playwright.py.
"""

import json
import logging
import queue as _queue
import re
import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

logger = logging.getLogger("browser_agent")
ROOT = Path(__file__).parent

_SENTINEL = object()

# JavaScript injecté pour relever les éléments interactifs et, pour chacun, un
# sélecteur STABLE + le nom accessible + la boîte englobante. Tout est calculé
# dans la page : c'est le DOM qui fait foi, pas une supposition de modèle.
_JS_ENUM = r"""
() => {
  const SEL = 'a[href], button, input, select, textarea, summary, label,' +
    '[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],' +
    '[role=menuitem],[role=switch],[role=combobox],[onclick],' +
    '[tabindex]:not([tabindex="-1"])';
  const vu = new Set();
  const esc = (s) => (window.CSS && CSS.escape) ? CSS.escape(s) : s;
  const unique = (sel) => { try { return document.querySelectorAll(sel).length === 1; }
                            catch (e) { return false; } };
  const roleOf = (el) => {
    const r = el.getAttribute('role'); if (r) return r;
    const t = el.tagName.toLowerCase();
    if (t === 'a') return 'link';
    if (t === 'button') return 'button';
    if (t === 'select') return 'combobox';
    if (t === 'textarea') return 'textbox';
    if (t === 'summary') return 'button';
    if (t === 'input') {
      const ty = (el.getAttribute('type') || 'text').toLowerCase();
      if (['submit','button','image','reset'].includes(ty)) return 'button';
      if (ty === 'checkbox') return 'checkbox';
      if (ty === 'radio') return 'radio';
      return 'textbox';
    }
    return t;
  };
  const nameOf = (el) => {
    const al = el.getAttribute('aria-label'); if (al) return al.trim();
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const n = document.getElementById(lb); if (n) return n.innerText.trim(); }
    if (el.id) { const l = document.querySelector('label[for="'+esc(el.id)+'"]');
                 if (l && l.innerText.trim()) return l.innerText.trim(); }
    const txt = (el.innerText || '').trim();
    if (txt) return txt;
    return (el.getAttribute('placeholder') || el.value ||
            el.getAttribute('title') || el.getAttribute('alt') ||
            el.getAttribute('name') || '').trim();
  };
  const selectorOf = (el) => {
    if (el.id && unique('#' + esc(el.id))) return '#' + esc(el.id);
    const tid = el.getAttribute('data-testid');
    if (tid && unique('[data-testid="' + tid + '"]')) return '[data-testid="' + tid + '"]';
    const nm = el.getAttribute('name');
    const t = el.tagName.toLowerCase();
    if (nm && unique(t + '[name="' + nm + '"]')) return t + '[name="' + nm + '"]';
    // Chemin ascendant borné, ancré sur le premier ancêtre à id unique.
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node.tagName.toLowerCase() !== 'html') {
      if (node.id && unique('#' + esc(node.id))) { parts.unshift('#' + esc(node.id)); break; }
      let k = 1, sib = node;
      while ((sib = sib.previousElementSibling)) if (sib.tagName === node.tagName) k++;
      parts.unshift(node.tagName.toLowerCase() + ':nth-of-type(' + k + ')');
      node = node.parentElement;
    }
    return parts.join(' > ');
  };
  const out = [];
  for (const el of document.querySelectorAll(SEL)) {
    if (vu.has(el)) continue; vu.add(el);
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    const visible = r.width > 1 && r.height > 1 &&
      st.visibility !== 'hidden' && st.display !== 'none' && st.opacity !== '0';
    if (!visible) continue;
    const name = nameOf(el).slice(0, 100);
    out.push({
      role: roleOf(el), name: name,
      type: (el.getAttribute('type') || '').toLowerCase(),
      selector: selectorOf(el),
      href: el.getAttribute('href') || '',
      bbox: {x: Math.round(r.x), y: Math.round(r.y),
             w: Math.round(r.width), h: Math.round(r.height)},
    });
  }
  return out;
}
"""

# Surligne un élément par son sélecteur : cadre rouge + défilement, pour que
# l'utilisateur VOIE ce que le micro-LLM a désigné avant de le valider.
_JS_HIGHLIGHT = r"""
(sel) => {
  document.querySelectorAll('.__ba_hl').forEach(n => n.remove());
  let el; try { el = document.querySelector(sel); } catch (e) { return false; }
  if (!el) return false;
  el.scrollIntoView({block: 'center', inline: 'center'});
  const r = el.getBoundingClientRect();
  const box = document.createElement('div');
  box.className = '__ba_hl';
  box.style.cssText = 'position:fixed;z-index:2147483647;pointer-events:none;' +
    'border:3px solid #e11;box-shadow:0 0 0 3px rgba(238,17,17,.3);' +
    'border-radius:4px;left:' + (r.x-3) + 'px;top:' + (r.y-3) + 'px;width:' +
    (r.width+6) + 'px;height:' + (r.height+6) + 'px;';
  document.body.appendChild(box);
  return true;
}
"""


@dataclass
class Element:
    """Un élément interactif de la page — une poignée pour le micro-LLM."""
    handle: str
    role: str
    name: str
    selector: str
    type: str = ""
    href: str = ""
    bbox: dict = field(default_factory=dict)

    def resume(self) -> str:
        h = f" → {self.href}" if self.href else ""
        return f"[{self.handle}] {self.role} « {self.name} »{h}  ({self.selector})"


def _sans_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s or "")
                   if unicodedata.category(c) != "Mn").lower()


# ----------------------------------------------------------------------------
# Le navigateur, confiné à son thread worker
# ----------------------------------------------------------------------------
class BrowserAgent:
    def __init__(self, channel: str = "msedge", headless: bool = False):
        self._channel = channel
        self._headless = headless
        self._cmd_q: "_queue.Queue" = _queue.Queue()
        self._ready = threading.Event()
        self._init_error: Optional[Exception] = None
        # --- cycle de vie : le micro-processus est ACCROCHÉ à ce navigateur ---
        self.closed = threading.Event()
        self.raison_fin = ""
        self._closing = False                 # fermeture volontaire (pas un incident)
        self._on_close: List[Callable[[str], None]] = []
        self._worker = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker.start()
        self._ready.wait()
        if self._init_error:
            raise self._init_error
        # Moniteur : si l'utilisateur ferme la fenêtre, on le détecte et on
        # clôt le micro-processus — l'info doit remonter au cerveau principal.
        self._moniteur = threading.Thread(target=self._monitor_loop, daemon=True)
        self._moniteur.start()

    # ---- thread worker : propriétaire exclusif de Playwright ----
    def _worker_loop(self):
        from playwright.sync_api import sync_playwright
        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(
                channel=self._channel, headless=self._headless,
                args=["--disable-blink-features=AutomationControlled"])
            self._ctx = self._browser.new_context(
                viewport={"width": 1400, "height": 900})
            self._page = self._ctx.new_page()
        except Exception as e:
            self._init_error = e
            self._ready.set()
            return
        self._ready.set()
        while True:
            cmd = self._cmd_q.get()
            if cmd is None:
                break
            fn, out_q = cmd
            try:
                out_q.put(("ok", fn(self._page)))
            except Exception as e:                       # noqa: BLE001
                out_q.put(("err", e))
        for fermer in (self._ctx.close, self._browser.close, self._pw.stop):
            try:
                fermer()
            except Exception:
                pass

    def _call(self, fn: Callable, timeout: float = 60.0):
        out_q: "_queue.Queue" = _queue.Queue()
        self._cmd_q.put((fn, out_q))
        statut, valeur = out_q.get(timeout=timeout)
        if statut == "err":
            raise valeur
        return valeur

    # ---- cycle de vie : accrocher le micro-processus à ce navigateur ----
    def on_close(self, cb: Callable[[str], None]):
        """Enregistre un rappel « fermeture » (raison). Appelé tout de suite si
        déjà clos — un abonné tardif ne rate pas l'événement."""
        self._on_close.append(cb)
        if self.closed.is_set():
            cb(self.raison_fin)

    def est_actif(self) -> bool:
        return not self.closed.is_set()

    def _verif_vivant(self, page) -> bool:
        return self._browser.is_connected() and not page.is_closed()

    def _declencher_fermeture(self, raison: str):
        if self.closed.is_set():
            return
        self.raison_fin = raison
        self.closed.set()
        for cb in list(self._on_close):
            try:
                cb(raison)
            except Exception:
                logger.exception("browser_agent: rappel on_close en échec")
        self._cmd_q.put(None)                  # stoppe le worker

    def _monitor_loop(self):
        """Détecte la fermeture du navigateur par l'UTILISATEUR (fenêtre fermée,
        process tué). Sondage léger : is_connected() draine aussi les événements
        Playwright. Une exception (worker occupé) n'est PAS une fermeture — on
        re-teste au tour suivant, pour ne pas clôturer sur un faux positif."""
        while not self.closed.wait(1.0):
            try:
                vivant = self._call(self._verif_vivant, timeout=8)
            except Exception:
                continue
            if not vivant and not self._closing:
                self._declencher_fermeture("navigateur fermé par l'utilisateur")
                return

    def fermer(self, raison: str = "fermeture demandée"):
        self._closing = True
        self._declencher_fermeture(raison)

    # ---- opérations de page ----
    def ouvrir(self, url: str) -> str:
        def _go(page):
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            return page.title()
        return self._call(_go)

    def url_courante(self) -> str:
        return self._call(lambda page: page.url)

    def elements(self) -> List[Element]:
        bruts = self._call(lambda page: page.evaluate(_JS_ENUM))
        els = []
        for i, b in enumerate(bruts, 1):
            if not b.get("selector"):
                continue
            els.append(Element(handle=f"el_{i}", role=b["role"], name=b["name"],
                               selector=b["selector"], type=b.get("type", ""),
                               href=b.get("href", ""), bbox=b.get("bbox", {})))
        return els

    def surligner(self, selector: str) -> bool:
        return self._call(lambda page: page.evaluate(_JS_HIGHLIGHT, selector))

    def cliquer(self, selector: str) -> str:
        def _c(page):
            page.click(selector, timeout=8000)
            page.wait_for_load_state("domcontentloaded", timeout=8000)
            return page.url
        return self._call(_c)

    def remplir(self, selector: str, valeur: str) -> bool:
        def _f(page):
            page.fill(selector, valeur, timeout=8000)
            return True
        return self._call(_f)

    # ---- captures : ce qu'on donne à voir au grand modèle ----
    def capture_ecran(self, chemin: str, pleine_page: bool = True) -> str:
        """PNG de la page (pleine hauteur par défaut) — ce que Copilot regarde."""
        def _s(page):
            page.screenshot(path=chemin, full_page=pleine_page)
            return chemin
        return self._call(_s)

    def capture_page(self, chemin: str) -> str:
        """Le HTML rendu de la page — la capture de PAGE (structure, pas pixels)."""
        def _c(page):
            Path(chemin).write_text(page.content(), encoding="utf-8")
            return chemin
        return self._call(_c)


# ----------------------------------------------------------------------------
# Désignation : classement heuristique + choix contraint du micro-LLM
# ----------------------------------------------------------------------------
# Mots de la demande qui désignent un RÔLE plutôt qu'un libellé.
_INDICES_ROLE = {
    "bouton": "button", "boutons": "button", "valider": "button",
    "cliquer": "button", "lien": "link", "liens": "link",
    "champ": "textbox", "saisir": "textbox", "saisie": "textbox",
    "zone": "textbox", "case": "checkbox", "cocher": "checkbox",
    "onglet": "tab", "menu": "menuitem", "liste": "combobox",
    "deroulante": "combobox",
}
# Mots trop courants pour discriminer quoi que ce soit.
_VIDES = {"de", "du", "des", "la", "le", "les", "un", "une", "l", "d", "a",
          "au", "aux", "mon", "ma", "mes", "ce", "cet", "cette", "et", "the",
          "moi", "me", "pour", "sur", "dans"}


def _mots(txt: str) -> List[str]:
    return [m for m in re.findall(r"\w+", _sans_accents(txt))
            if m not in _VIDES and len(m) >= 2]


def _proche(a: str, b: str) -> bool:
    """Deux mots « se ressemblent » : égaux, ou préfixe commun d'au moins 5."""
    if a == b:
        return True
    n = 0
    for ca, cb in zip(a, b):
        if ca != cb:
            break
        n += 1
    return n >= 5


def classer(description: str, elements: List[Element], k: int = 8) -> List[Element]:
    """Les k candidats les plus proches de la description.

    Pré-tri en pur code (§ J.3, ≤ 8 poignées) : indice de rôle, ressemblance de
    mots (préfixe commun, pour « connexion » ≈ « connecter »), libellés
    dépriorisés (on automatise le champ, pas son étiquette). On ne coupe JAMAIS
    au score : on remplit jusqu'à k, pour ne pas cacher le bon élément au
    micro-LLM, qui tranche ensuite DANS cette liste.
    """
    mots = _mots(description)
    role_vise = next((r for m, r in _INDICES_ROLE.items() if m in mots), None)

    def score(el: Element):
        s = 0.0
        if role_vise and el.role == role_vise:
            s += 3
        if el.role == "label":                 # cible probable : l'input, pas lui
            s -= 1
        motsc = _mots(f"{el.name} {el.type} {el.href}")
        for md in mots:
            if any(_proche(md, me) for me in motsc):
                s += 1
        return s

    indexes = {id(e): i for i, e in enumerate(elements)}   # tri stable
    return sorted(elements, key=lambda e: (-score(e), indexes[id(e)]))[:k]


_SYSTEME_LOC = (
    "Tu aides à désigner UN élément d'une page web. On te donne la demande de "
    "l'utilisateur et une liste numérotée de candidats réellement présents "
    "(handle, rôle, nom). Appelle « element.choisir » avec le handle qui "
    "correspond le mieux à la demande. Si AUCUN ne correspond, appelle « fin ».")


def designer(agent: BrowserAgent, description: str, llm=None):
    """(élément retenu | None, candidats). Le micro-LLM choisit si présent."""
    from micro_grammaire import Contexte, grammaire_pour, GrammaireInexprimable

    candidats = classer(description, agent.elements())
    if not candidats:
        return None, []
    par_handle = {e.handle: e for e in candidats}

    if llm is None or not getattr(llm, "available", False):
        return candidats[0], candidats               # repli : le mieux classé

    liste = "\n".join(f"{e.handle} : {e.role} « {e.name} »" for e in candidats)
    prompt = f"Demande : {description}\n\nCandidats :\n{liste}"
    try:
        # pourquoi=False : la désignation est latence-critique, l'audit du
        # « pourquoi » ne vaut pas ~6 s de justification générée sur CPU.
        gbnf = grammaire_pour(Contexte(attendu=["element.choisir", "fin"],
                                       elements=list(par_handle)), pourquoi=False)
    except GrammaireInexprimable:
        return candidats[0], candidats
    brut = llm.appeler(_SYSTEME_LOC, prompt, gbnf=gbnf, max_tokens=120)
    try:
        d = json.loads(brut)
    except ValueError:
        return candidats[0], candidats
    if d.get("outil") == "element.choisir":
        return par_handle.get(d["arguments"]["element"], candidats[0]), candidats
    return None, candidats                            # « fin » : aucun ne colle


# ----------------------------------------------------------------------------
# La spec qui s'accumule
# ----------------------------------------------------------------------------
@dataclass
class Cible:
    intention: str
    role: str
    name: str
    selector: str
    url: str
    action: str = "identifier"
    valeur: str = ""


class Spec:
    """La spec technico-fonctionnelle en construction — matière à vibe-coder."""

    def __init__(self, titre: str = "Automatisation à spécifier"):
        self.titre = titre
        self.cibles: List[Cible] = []

    def ajouter(self, c: Cible):
        self.cibles.append(c)

    def markdown(self) -> str:
        lignes = [f"# {self.titre}", "",
                  "Spec technico-fonctionnelle (brouillon) — éléments identifiés "
                  "sur la cible, destinés à une automatisation Playwright / "
                  "RobotFramework.", ""]
        for i, c in enumerate(self.cibles, 1):
            lignes += [f"## Étape {i} — {c.intention}",
                       f"- **Action** : {c.action}"
                       + (f" « {c.valeur} »" if c.valeur else ""),
                       f"- **Élément** : {c.role} « {c.name} »",
                       f"- **Sélecteur** : `{c.selector}`",
                       f"- **Page** : {c.url}", ""]
        return "\n".join(lignes)

    def json(self) -> str:
        return json.dumps({"titre": self.titre,
                           "cibles": [vars(c) for c in self.cibles]},
                          ensure_ascii=False, indent=2)


# ----------------------------------------------------------------------------
# REPL CLI — le premier jet « usable »
# ----------------------------------------------------------------------------
_AIDE = """\
Commandes :
  open <url>              ouvrir une page
  list                   lister les éléments interactifs
  find <description>     faire désigner un élément par le micro-LLM, et le surligner
  add                    ajouter le dernier élément désigné à la spec
  click <handle|sélecteur>   cliquer
  fill <handle> <texte>  remplir un champ
  spec                   afficher la spec en cours
  save [fichier.md]      enregistrer la spec (md + json)
  help                   cette aide
  quit                   quitter
"""


def _charger_micro_llm():
    """Charge le Coder-3B si présent — sinon None (repli heuristique)."""
    modele = ROOT / "models" / "llm" / "qwen2.5-coder-3b-instruct-q4_k_m.gguf"
    if not modele.exists():
        logger.info("Micro-LLM absent → désignation heuristique (repli).")
        return None
    try:
        from local_llm import LocalLLM
        llm = LocalLLM(mode="python", model_path=str(modele), n_ctx=4096)
        return llm if llm.available else None
    except Exception as e:                                # noqa: BLE001
        logger.warning(f"Micro-LLM indisponible ({e}) → repli heuristique.")
        return None


def repl(url: Optional[str] = None, channel: str = "msedge",
         headless: bool = False):
    print("🌐 Copilote navigateur — chargement…")
    llm = _charger_micro_llm()
    agent = BrowserAgent(channel=channel, headless=headless)
    spec = Spec()
    par_handle = {}
    dernier: Optional[Cible] = None
    print(f"   micro-LLM : {'Coder-3B' if llm else 'repli heuristique'}")
    if url:
        print(f"   {agent.ouvrir(url)}")
    print(_AIDE)
    try:
        while True:
            try:
                ligne = input("navigateur> ").strip()
            except EOFError:
                break
            if not ligne:
                continue
            cmd, _, reste = ligne.partition(" ")
            reste = reste.strip()
            if cmd in ("quit", "exit"):
                break
            elif cmd == "help":
                print(_AIDE)
            elif cmd == "open":
                print(f"   {agent.ouvrir(reste)}")
            elif cmd == "list":
                els = agent.elements()
                par_handle = {e.handle: e for e in els}
                for e in els:
                    print("   " + e.resume())
                print(f"   ({len(els)} éléments)")
            elif cmd == "find":
                el, candidats = designer(agent, reste, llm)
                par_handle.update({e.handle: e for e in candidats})
                if el is None:
                    print("   aucun élément ne correspond.")
                    dernier = None
                else:
                    agent.surligner(el.selector)
                    print("   → " + el.resume())
                    dernier = Cible(intention=reste, role=el.role, name=el.name,
                                    selector=el.selector, url=agent.url_courante())
                    print("   (surligné ; « add » pour l'ajouter à la spec)")
            elif cmd == "add":
                if dernier is None:
                    print("   rien à ajouter — fais d'abord « find … ».")
                else:
                    spec.ajouter(dernier)
                    print(f"   ajouté ({len(spec.cibles)} cible(s)).")
            elif cmd == "click":
                sel = par_handle[reste].selector if reste in par_handle else reste
                print(f"   → {agent.cliquer(sel)}")
            elif cmd == "fill":
                h, _, val = reste.partition(" ")
                sel = par_handle[h].selector if h in par_handle else h
                agent.remplir(sel, val)
                print("   rempli.")
            elif cmd == "spec":
                print(spec.markdown() or "   (vide)")
            elif cmd == "save":
                base = reste or "spec_automatisation.md"
                p = Path(base)
                p.write_text(spec.markdown(), encoding="utf-8")
                p.with_suffix(".json").write_text(spec.json(), encoding="utf-8")
                print(f"   enregistré : {p} + {p.with_suffix('.json')}")
            else:
                print(f"   commande inconnue : {cmd} (help)")
    finally:
        agent.fermer()
        print("👋 fermé.")


if __name__ == "__main__":
    import argparse
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(description="Copilote navigateur (micro-LLM + Playwright)")
    ap.add_argument("--url", help="page à ouvrir au démarrage")
    ap.add_argument("--channel", default="msedge", help="canal navigateur (msedge, chrome, chromium)")
    ap.add_argument("--headless", action="store_true", help="sans fenêtre")
    args = ap.parse_args()
    repl(url=args.url, channel=args.channel, headless=args.headless)
