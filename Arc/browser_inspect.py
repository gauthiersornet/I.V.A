#!/usr/bin/env python3
"""
Inventaire d'une webapp ouverte, pour écrire son automatisation Robot Framework.

`browser_agent` énumère déjà les éléments interactifs pour que le micro-LLM
puisse en DÉSIGNER un. Ce module vise autre chose : produire de quoi ÉCRIRE des
mots-clés — c'est-à-dire ce qu'un rédacteur de tests demanderait s'il regardait
la page par-dessus ton épaule.

La différence tient en trois points :

  • **plusieurs localisateurs par élément**, dans l'ordre de robustesse que
    recommande Robot Framework — `id:` d'abord, puis `name:`, `css:`, et
    `xpath:` en dernier recours. Un test qui s'accroche à un XPath positionnel
    casse au premier remaniement de gabarit ; le dire dans la doc évite de
    livrer une suite fragile ;
  • **les cadres (`iframe`)**, parce qu'un élément dans un cadre est
    inatteignable sans `Select Frame` et que rien ne le signale à l'écran ;
  • **la structure de formulaire** — quel champ appartient à quel formulaire,
    quelles options a un `select` —, qui est ce qui manque le plus quand on
    écrit un `Fill Form` ou un `Select From List By Label`.

La sortie est un Markdown destiné au CERVEAU PRINCIPAL : c'est lui qui rédige
la documentation, pas ce module. On lui donne des faits vérifiés, il en fait
un document — et il ne peut pas halluciner un sélecteur qu'on ne lui a pas
donné.

DESTINATION. Le rapport part vers Copilot, jamais vers un cerveau hors tenant :
un inventaire d'application métier est du RGPD par nature. Le canal est celui
qui existe déjà — une Pièce de genre « document », que `CerveauCopilot`
téléverse (`queue_files`). Et au cran « sante », les valeurs des listes sont
anonymisées sans recours : Copilot est conforme au RGPD, pas destinataire de
données de santé.

    python browser_inspect.py https://exemple.local/app
    python browser_inspect.py                     # page déjà ouverte
"""

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).parent

# Pour écrire un test, on a besoin de la STRUCTURE d'une liste déroulante —
# combien d'options, quelle forme ont leurs valeurs — pas de leur contenu. Or
# c'est exactement là que se logent les données sensibles : une liste de
# patients, de dossiers, de pathologies. On remplace donc le libellé par sa
# forme et on garde le compte. `Select From List By Label` s'écrit aussi bien
# avec « ${LIBELLE} » qu'avec un vrai nom — et la doc n'emporte plus rien.
ANONYMISER_OPTIONS = True

# Le cran de confidentialité au-dessus duquel l'anonymisation n'est PLUS
# débrayable. Un tenant Copilot est conforme au RGPD : des noms peuvent y aller.
# Les données de SANTÉ, non — et un inventaire de webapp métier en est plein
# sans qu'on y pense (libellés de listes, valeurs par défaut, textes d'aide).
# Au cran « sante », `--valeurs-reelles` est donc refusé, pas ignoré : un
# réglage qu'on croit avoir posé et qui ne s'applique pas est pire que son
# absence.
CRANS_IMPOSANT_ANONYMAT = ("sante",)


def cran_confidentialite() -> str:
    """Le cran en vigueur, lu dans la configuration de l'application."""
    try:
        import voice_agent
        cfg = voice_agent.Config(**voice_agent._load_config_file(None))
        return str(getattr(cfg, "confidentiality_level", "off") or "off")
    except Exception:
        return "sante"          # illisible ⇒ le plus protecteur

# Ordre de PRÉFÉRENCE des localisateurs, du plus stable au plus fragile.
# Robot Framework accepte les cinq ; seuls les deux premiers survivent à une
# refonte de gabarit.
STRATEGIES = ("id", "name", "data-testid", "css", "xpath")


# ----------------------------------------------------------------------------
# Ce qu'on va chercher dans la page
# ----------------------------------------------------------------------------
_JS_INVENTAIRE = r"""
() => {
  const esc = (s) => (window.CSS && CSS.escape) ? CSS.escape(s) : s;
  const unique = (sel) => { try { return document.querySelectorAll(sel).length === 1; }
                            catch (e) { return false; } };

  // XPath absolu borné, ancré sur le premier ancêtre à id unique s'il y en a.
  const xpathOf = (el) => {
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1) {
      if (node.id && unique('#' + esc(node.id))) {
        parts.unshift(`*[@id="${node.id}"]`);
        return '//' + parts.join('/');
      }
      let k = 1, sib = node;
      while ((sib = sib.previousElementSibling))
        if (sib.tagName === node.tagName) k++;
      parts.unshift(node.tagName.toLowerCase() + '[' + k + ']');
      node = node.parentElement;
    }
    return '/' + parts.join('/');
  };

  const cssOf = (el) => {
    if (el.id && unique('#' + esc(el.id))) return '#' + esc(el.id);
    const tid = el.getAttribute('data-testid');
    if (tid && unique('[data-testid="' + tid + '"]'))
      return '[data-testid="' + tid + '"]';
    const nm = el.getAttribute('name');
    const t = el.tagName.toLowerCase();
    if (nm && unique(t + '[name="' + nm + '"]')) return t + '[name="' + nm + '"]';
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node.tagName.toLowerCase() !== 'html') {
      if (node.id && unique('#' + esc(node.id))) {
        parts.unshift('#' + esc(node.id)); break;
      }
      let k = 1, sib = node;
      while ((sib = sib.previousElementSibling))
        if (sib.tagName === node.tagName) k++;
      parts.unshift(node.tagName.toLowerCase() + ':nth-of-type(' + k + ')');
      node = node.parentElement;
    }
    return parts.join(' > ');
  };

  const nomAccessible = (el) => {
    const al = el.getAttribute('aria-label'); if (al) return al.trim();
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const n = document.getElementById(lb);
              if (n) return (n.innerText || '').trim(); }
    if (el.id) {
      const l = document.querySelector('label[for="' + esc(el.id) + '"]');
      if (l && l.innerText.trim()) return l.innerText.trim();
    }
    const pl = el.closest('label');
    if (pl && pl.innerText.trim()) return pl.innerText.trim();
    const txt = (el.innerText || '').trim();
    if (txt) return txt;
    return (el.getAttribute('placeholder') || el.getAttribute('title') ||
            el.getAttribute('alt') || el.getAttribute('name') || '').trim();
  };

  const SEL = 'a[href], button, input:not([type=hidden]), select, textarea,' +
    ' summary, [role=button],[role=link],[role=checkbox],[role=radio],' +
    ' [role=tab],[role=menuitem],[role=switch],[role=combobox],[onclick],' +
    ' [tabindex]:not([tabindex="-1"])';

  const elements = [];
  for (const el of document.querySelectorAll(SEL)) {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    const visible = r.width > 1 && r.height > 1 && st.visibility !== 'hidden' &&
                    st.display !== 'none' && st.opacity !== '0';
    const form = el.closest('form');
    elements.push({
      tag: el.tagName.toLowerCase(),
      type: (el.getAttribute('type') || '').toLowerCase(),
      role: el.getAttribute('role') || '',
      nom: nomAccessible(el).slice(0, 120),
      id: el.id || '',
      name: el.getAttribute('name') || '',
      testid: el.getAttribute('data-testid') || '',
      placeholder: el.getAttribute('placeholder') || '',
      css: cssOf(el),
      xpath: xpathOf(el),
      href: el.getAttribute('href') || '',
      visible: visible,
      requis: el.hasAttribute('required'),
      desactive: el.disabled === true,
      // Un select sans ses options est inutilisable pour écrire un test.
      options: el.tagName.toLowerCase() === 'select'
        ? Array.from(el.options).map(o => ({valeur: o.value,
                                            libelle: (o.text || '').trim()}))
              .slice(0, 40)
        : [],
      formulaire: form ? (form.getAttribute('name') || form.id || '(sans nom)')
                       : '',
      action: form ? (form.getAttribute('action') || '') : '',
    });
  }

  // Les cadres : un élément dedans est INATTEIGNABLE sans « Select Frame ».
  const cadres = Array.from(document.querySelectorAll('iframe, frame')).map(f => ({
    id: f.id || '', name: f.getAttribute('name') || '',
    src: f.getAttribute('src') || '', titre: f.getAttribute('title') || '',
  }));

  return {
    url: location.href, titre: document.title,
    elements: elements, cadres: cadres,
    formulaires: Array.from(document.forms).map(f => ({
      nom: f.getAttribute('name') || f.id || '(sans nom)',
      action: f.getAttribute('action') || '', methode: (f.method || '').toUpperCase(),
      champs: f.elements.length,
    })),
  };
}
"""


# ----------------------------------------------------------------------------
# Le modèle de données
# ----------------------------------------------------------------------------
@dataclass
class Localisateur:
    """Une façon de désigner l'élément, et ce qu'elle vaut."""
    strategie: str
    valeur: str

    @property
    def robot(self) -> str:
        return f"{self.strategie}:{self.valeur}"

    @property
    def stable(self) -> bool:
        """Survivra-t-il à une refonte du gabarit ?

        `id` et `name` sont posés par le développeur : ils ont un sens et
        changent rarement. Un chemin CSS ou XPath positionnel décrit un
        EMPLACEMENT — il casse dès qu'on insère une div.
        """
        if self.strategie in ("id", "name", "data-testid"):
            return True
        return ":nth-of-type(" not in self.valeur and "[1]" not in self.valeur


@dataclass
class Champ:
    tag: str
    type: str
    role: str
    nom: str
    localisateurs: List[Localisateur]
    formulaire: str = ""
    options: List[dict] = field(default_factory=list)
    requis: bool = False
    desactive: bool = False
    visible: bool = True
    href: str = ""

    @property
    def meilleur(self) -> Optional[Localisateur]:
        for s in STRATEGIES:
            for loc in self.localisateurs:
                if loc.strategie == s:
                    return loc
        return self.localisateurs[0] if self.localisateurs else None

    @property
    def fragile(self) -> bool:
        m = self.meilleur
        return m is None or not m.stable

    @property
    def genre(self) -> str:
        """Ce que Robot Framework en fera : cliquer, saisir, choisir…"""
        if self.tag == "select" or self.role == "combobox":
            return "liste"
        if self.tag == "textarea":
            return "saisie"
        if self.tag == "input":
            if self.type in ("checkbox", "radio"):
                return self.type
            if self.type in ("submit", "button", "image", "reset"):
                return "bouton"
            if self.type == "file":
                return "fichier"
            return "saisie"
        if self.tag == "a" or self.role == "link":
            return "lien"
        return "bouton"


# Ce que chaque genre appelle comme mot-clé, dans les deux bibliothèques
# usuelles. On donne les deux : le choix appartient à l'équipe, pas à nous.
MOTS_CLES = {
    "saisie":   ("Input Text    {loc}    ${{valeur}}", "Fill Text    {loc}    ${{valeur}}"),
    "liste":    ("Select From List By Label    {loc}    ${{libelle}}",
                 "Select Options By    {loc}    label    ${{libelle}}"),
    "checkbox": ("Select Checkbox    {loc}", "Check Checkbox    {loc}"),
    "radio":    ("Select Radio Button    ${{groupe}}    ${{valeur}}",
                 "Check Checkbox    {loc}"),
    "bouton":   ("Click Button    {loc}", "Click    {loc}"),
    "lien":     ("Click Link    {loc}", "Click    {loc}"),
    "fichier":  ("Choose File    {loc}    ${{chemin}}",
                 "Upload File By Selector    {loc}    ${{chemin}}"),
}


def _forme(valeur: str) -> str:
    """La FORME d'une valeur, sans la valeur : « 12345 » → « 99999 »."""
    import re
    v = str(valeur or "")
    if not v:
        return "(vide)"
    forme = re.sub(r"[0-9]", "9", v)
    forme = re.sub(r"[A-ZÀ-Þ]", "A", forme)
    forme = re.sub(r"[a-zß-ÿ]", "a", forme)
    return forme[:24] + ("…" if len(forme) > 24 else "")


def anonymiser(options: List[dict]) -> List[dict]:
    """Garde le compte et la forme, jette le contenu.

    Ce qui sert à écrire un test : « 47 options, valeurs numériques à 5
    chiffres, libellés en texte libre ». Ce qui ne sert à rien et ne doit pas
    voyager : les 47 noms.
    """
    return [{"valeur": _forme(o.get("valeur")),
             "libelle": _forme(o.get("libelle"))} for o in options]


@dataclass
class Inventaire:
    url: str
    titre: str
    champs: List[Champ]
    cadres: List[dict]
    formulaires: List[dict]
    horodatage: str = ""

    def visibles(self) -> List[Champ]:
        return [c for c in self.champs if c.visible]

    def fragiles(self) -> List[Champ]:
        return [c for c in self.visibles() if c.fragile]


# ----------------------------------------------------------------------------
# Collecte
# ----------------------------------------------------------------------------
def _localisateurs(b: dict) -> List[Localisateur]:
    locs = []
    if b.get("id"):
        locs.append(Localisateur("id", b["id"]))
    if b.get("name"):
        locs.append(Localisateur("name", b["name"]))
    if b.get("testid"):
        locs.append(Localisateur("data-testid", b["testid"]))
    if b.get("css"):
        locs.append(Localisateur("css", b["css"]))
    if b.get("xpath"):
        locs.append(Localisateur("xpath", b["xpath"]))
    return locs


def collecter(agent, anonymiser_options: Optional[bool] = None) -> Inventaire:
    """Interroge la page OUVERTE. Ne navigue pas, ne clique pas, ne modifie rien.

    Une inspection qui changerait l'état de la page rendrait la doc fausse dès
    la deuxième exécution.

    `anonymiser_options` : par défaut, les libellés des listes déroulantes sont
    réduits à leur FORME. Sur une application métier, c'est là que se trouvent
    les noms de personnes — et un inventaire destiné à voyager ne doit pas les
    emporter.
    """
    brut = agent._call(lambda page: page.evaluate(_JS_INVENTAIRE))
    anonyme = ANONYMISER_OPTIONS if anonymiser_options is None         else anonymiser_options
    champs = [Champ(tag=b["tag"], type=b["type"], role=b["role"], nom=b["nom"],
                    localisateurs=_localisateurs(b),
                    formulaire=b.get("formulaire", ""),
                    options=(anonymiser(b.get("options", [])) if anonyme
                             else b.get("options", [])),
                    requis=b.get("requis", False),
                    desactive=b.get("desactive", False),
                    visible=b.get("visible", True), href=b.get("href", ""))
              for b in brut["elements"]]
    return Inventaire(url=brut["url"], titre=brut["titre"], champs=champs,
                      cadres=brut["cadres"], formulaires=brut["formulaires"],
                      horodatage=time.strftime("%d/%m/%Y %H:%M"))


# ----------------------------------------------------------------------------
# Le rapport remis au cerveau principal
# ----------------------------------------------------------------------------
def markdown(inv: Inventaire) -> str:
    """Des FAITS vérifiés, pas une documentation. Le principal écrira la doc.

    Toute la valeur est là : le modèle ne peut pas inventer un sélecteur qu'on
    ne lui a pas donné, et il voit lui-même ce qui est fragile.
    """
    l = [f"# Inventaire d'automatisation — {inv.titre or inv.url}", "",
         f"- **URL** : `{inv.url}`",
         f"- **Relevé le** : {inv.horodatage}",
         f"- **Éléments interactifs visibles** : {len(inv.visibles())}"
         f" (sur {len(inv.champs)} détectés)", ""]

    if inv.cadres:
        l += ["## ⚠️ Cadres (iframes)", "",
              "Les éléments situés dans un cadre sont **inatteignables** sans "
              "`Select Frame` au préalable, et rien ne le signale à l'écran. "
              "L'inventaire ci-dessous ne couvre que le document principal.", "",
              "| id | name | titre | src |", "|---|---|---|---|"]
        for c in inv.cadres:
            l.append(f"| `{c['id']}` | `{c['name']}` | {c['titre']} | "
                     f"`{c['src'][:60]}` |")
        l.append("")

    if inv.formulaires:
        l += ["## Formulaires", "", "| nom | méthode | action | champs |",
              "|---|---|---|---|"]
        for f in inv.formulaires:
            l.append(f"| `{f['nom']}` | {f['methode'] or '—'} | "
                     f"`{f['action'] or '—'}` | {f['champs']} |")
        l.append("")

    l += ["## Éléments et localisateurs", "",
          "Localisateur **recommandé** en gras : `id` et `name` sont posés par "
          "le développeur et survivent aux refontes ; un chemin CSS ou XPath "
          "positionnel décrit un emplacement et casse dès qu'on insère une "
          "balise.", "",
          "| # | genre | libellé | localisateur recommandé | secours |",
          "|---|---|---|---|---|"]
    for i, c in enumerate(inv.visibles(), 1):
        m = c.meilleur
        secours = [x.robot for x in c.localisateurs if x is not m][:2]
        marque = "" if not c.fragile else " ⚠️"
        l.append(f"| {i} | {c.genre} | {c.nom[:44] or '—'} | "
                 f"**`{m.robot if m else '—'}`**{marque} | "
                 f"{' · '.join(f'`{s}`' for s in secours) or '—'} |")
    l.append("")

    listes = [c for c in inv.visibles() if c.genre == "liste" and c.options]
    if listes:
        l += ["## Listes déroulantes", "",
              "**Contenu anonymisé** : seuls le nombre d'options et la FORME "
              "des valeurs sont relevés (`9` = chiffre, `a`/`A` = lettre). "
              "C'est ce qu'il faut pour écrire un "
              "`Select From List By Label` paramétré ; les valeurs réelles "
              "n'ont pas à quitter l'application."
              if ANONYMISER_OPTIONS else
              "Valeurs relevées TELLES QUELLES — vérifie qu'elles ne "
              "contiennent aucune donnée personnelle avant de faire voyager "
              "ce document.", ""]
        for c in listes:
            m = c.meilleur
            l.append(f"**{c.nom or '(sans libellé)'}** (`{m.robot if m else '?'}`)")
            for o in c.options[:20]:
                l.append(f"- `{o['valeur']}` — {o['libelle']}")
            if len(c.options) > 20:
                l.append(f"- … et {len(c.options) - 20} autres")
            l.append("")

    fragiles = inv.fragiles()
    if fragiles:
        l += ["## ⚠️ Éléments sans localisateur stable", "",
              f"{len(fragiles)} élément(s) n'ont ni `id`, ni `name`, ni "
              "`data-testid` : on ne peut les viser que par leur position. "
              "**Un test qui s'y accroche cassera au prochain remaniement.** "
              "La bonne correction est côté application — ajouter un "
              "`data-testid` — pas côté test.", ""]
        for c in fragiles[:25]:
            l.append(f"- {c.genre} « {c.nom[:50] or '—'} » → "
                     f"`{c.meilleur.robot if c.meilleur else '—'}`")
        l.append("")

    l += ["## Mots-clés Robot Framework correspondants", "",
          "| genre | SeleniumLibrary | Browser (Playwright) |", "|---|---|---|"]
    for genre, (sel, brw) in MOTS_CLES.items():
        l.append(f"| {genre} | `{sel.format(loc='<loc>')}` | "
                 f"`{brw.format(loc='<loc>')}` |")
    l += ["",
          "> Note : `SeleniumLibrary` accepte les préfixes `id:`, `name:`, "
          "`css:`, `xpath:` tels quels. `Browser` attend une syntaxe de "
          "sélecteur Playwright — `id=…`, `css=…`, `xpath=…` — la conversion "
          "est mécanique.", ""]
    return "\n".join(l)


def ecrire(inv: Inventaire, dossier=None) -> Path:
    """Écrit le rapport et son JSON à côté. Rend le chemin du Markdown."""
    dossier = Path(dossier or ROOT / "inventaires")
    dossier.mkdir(parents=True, exist_ok=True)
    base = dossier / f"inventaire-{time.strftime('%Y%m%d-%H%M%S')}"
    base.with_suffix(".md").write_text(markdown(inv), encoding="utf-8")
    base.with_suffix(".json").write_text(
        json.dumps({"url": inv.url, "titre": inv.titre,
                    "cadres": inv.cadres, "formulaires": inv.formulaires,
                    "elements": [{"genre": c.genre, "nom": c.nom,
                                  "localisateurs": [x.robot
                                                    for x in c.localisateurs],
                                  "options": c.options, "requis": c.requis,
                                  "fragile": c.fragile}
                                 for c in inv.visibles()]},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return base.with_suffix(".md")


# ----------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("url", nargs="?", help="page à ouvrir (sinon : celle en cours)")
    ap.add_argument("--canal", default="msedge")
    ap.add_argument("--dossier", default=None)
    ap.add_argument("--valeurs-reelles", action="store_true",
                    help="relève les libellés des listes TELS QUELS "
                         "(par défaut : anonymisés — RGPD)")
    ap.add_argument("--garder", action="store_true",
                    help="laisse le navigateur ouvert après le relevé")
    a = ap.parse_args(argv)

    import browser_agent
    agent = browser_agent.BrowserAgent(channel=a.canal)
    try:
        if a.url:
            print(f"→ ouverture de {a.url}")
            print("  titre :", agent.ouvrir(a.url))
        cran = cran_confidentialite()
        anonyme = not a.valeurs_reelles
        if not anonyme and cran in CRANS_IMPOSANT_ANONYMAT:
            print(f"⚠️  cran « {cran} » : « --valeurs-reelles » REFUSÉ — un "
                  f"inventaire de webapp métier contient des données de santé "
                  f"sans qu'on y pense.")
            anonyme = True
        inv = collecter(agent, anonymiser_options=anonyme)
        chemin = ecrire(inv, a.dossier)
        print(f"\n{len(inv.visibles())} élément(s) visible(s), "
              f"{len(inv.cadres)} cadre(s), {len(inv.fragiles())} sans "
              f"localisateur stable")
        print(f"→ {chemin}")
        return 0
    finally:
        if not a.garder:
            agent.fermer("relevé terminé")


if __name__ == "__main__":
    sys.exit(main())
