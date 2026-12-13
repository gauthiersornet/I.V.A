#!/usr/bin/env python3
"""Acceptation des DEUX BIBLIOTHÈQUES PRÊTÉES aux connecteurs — étape 6.

Avant d'écrire un connecteur, il faut ce que les trois partagent : parler
d'outils à un cerveau qui n'a pas d'appel de fonction, et découper une réponse
en unités prononçables. Le § 7.2 les range au corps et les fait IMPORTER par
les connecteurs — « la responsabilité reste chez lui, l'outillage est
mutualisé ».

Quatre défauts, tous constatés, et tous d'apparence anodine.

  • **Un point collé des deux côtés n'est pas une fin de phrase.**
    « rapport.docx » se coupait en « rapport. » puis « docx » : deux phrases,
    deux appels à la synthèse, une pause au milieu, et le nom prononcé en
    morceaux. Le même défaut hachait « 3.14 », « chr-orleans.fr » et « 12:30 ».

  • **La synthèse lisait le protocole.** Sans purge des zones de trame, on
    entend l'agent réciter `{"jsonrpc": "2.0", "id"…}` clé par clé. Et une
    zone OUVERTE, pas encore refermée, est déjà imprononçable alors qu'elle
    n'est pas encore un appel.

  • **L'`id` repris du texte du modèle.** Un cerveau sans appel de fonction
    écrit volontiers « 1 » pour tous les appels d'une salve — et l'on rend
    trois résultats à la même question.

  • **Une bibliothèque qui exécute.** L'archive en portait une, libre et
    homonyme de la méthode de la porte : un connecteur l'aurait appelée par
    confusion de nom et aurait exécuté des outils SANS passer par la porte.
    C'est la seconde porte du § 3.5, et deux portes valent zéro porte.

    python tests/etape6_protocole.py
"""

import ast
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import contrats as ct
from core.outils import protocole_textuel as pt
from core.voix import filtre_parole as fp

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


def trame(corps):
    return f"{pt.MARQUE_DEBUT}\n{corps}\n{pt.MARQUE_FIN}"


APPEL = ('{"jsonrpc": "2.0", "id": 1, "method": "tools/call", '
         '"params": {"name": "poste.lire", "arguments": {"x": 1}}}')

# ============================================================================
print("— A. La frontière de phrase : la typographie, pas la grammaire —")
# ============================================================================
egal("un point suivi d'une espace termine la phrase",
     fp.frontiere("Bonjour. Suite"), 7)
egal("un point qui termine le texte aussi", fp.frontiere("Bonjour."), 7)
cas("un point COLLÉ des deux côtés n'en est pas une : « rapport.docx » se "
    "coupait en deux, et le nom se prononçait en morceaux",
    fp.frontiere("rapport.docx") is None)
for piege in ("3.14", "1.2.3", "chr-orleans.fr", "12:30", "fichier.tar.gz"):
    if fp.frontiere(piege) is not None:
        cas(f"« {piege} » ne se coupe pas", False,
            detail=str(fp.frontiere(piege)))
        break
else:
    cas("… et les cinq pièges de la même famille tiennent : nombres, "
        "domaines, heures, extensions doubles", True)

egal("le deux-points EST une frontière : « En résumé : » doit respirer",
     fp.frontiere("En résumé : voilà"), 10)
cas("le point d'interrogation aussi", fp.frontiere("Ça va ? Oui") == 6)
cas("… et le retour à la ligne", fp.frontiere("Une ligne\nune autre") == 9)
cas("un texte sans fin de phrase n'en invente pas",
    fp.frontiere("juste des mots") is None)
cas("« M. Dupont » coupe encore, et c'est ASSUMÉ : on ne distingue pas une "
    "abréviation d'une fin de phrase sans lexique, et une pause de trop "
    "s'entend moins qu'un nom épelé",
    fp.frontiere("M. Dupont") is not None)

# ============================================================================
print()
print("— B. Ce qui ne se prononce pas —")
# ============================================================================
egal("un lien markdown garde son texte, pas son adresse",
     fp.pour_la_voix("Va voir [le rapport](https://x.fr/a/b)"),
     "Va voir le rapport")
egal("une URL nue disparaît", fp.pour_la_voix("Ici https://chu.fr/x voilà"),
     "Ici voilà")
egal("… et celles que les consoles affichent SANS schéma, qui se faisaient "
     "épeler segment par segment",
     fp.pour_la_voix("Ouvre www.chr-orleans.fr maintenant"),
     "Ouvre maintenant")
egal("les accents markdown s'effacent", fp.pour_la_voix("**gras** et `code`"),
     "gras et code")
egal("un bloc de code entier ne se prononce pas : il s'affiche, il se copie",
     fp.dicible("Voici :\n```python\nprint(1)\n```\nvoilà").replace("  ", " "),
     "Voici : voilà")
egal("les espaces multiples se resserrent", fp.pour_la_voix("a    b"), "a b")
cas("mais la ponctuation française n'est PAS recollée : « Comment vas-tu ? » "
    "garde son espace, sinon la frontière de phrase disparaît avec elle",
    fp.pour_la_voix("Comment vas-tu ?") == "Comment vas-tu ?")

# ============================================================================
print()
print("— C. La synthèse ne lit JAMAIS le protocole —")
# ============================================================================
texte = f"Je regarde.\n{trame(APPEL)}\nVoilà."
propre = fp.dicible(texte, pt.MARQUES)
cas("la zone de trame disparaît", "jsonrpc" not in propre and
    pt.MARQUE_DEBUT not in propre, detail=propre)
cas("… mais ce qui l'entoure reste", "Je regarde" in propre
    and "Voilà" in propre, detail=propre)

ouverte = f"Je regarde.\n{pt.MARQUE_DEBUT}\n{APPEL[:40]}"
propre = fp.dicible(ouverte, pt.MARQUES)
cas("une zone OUVERTE et non refermée est retirée jusqu'à la fin : le texte "
    "arrive au fil de l'eau, et une trame à moitié écrite n'est pas encore un "
    "appel mais est déjà imprononçable",
    "jsonrpc" not in propre and "Je regarde" in propre, detail=propre)

egal("deux trames à la suite disparaissent toutes les deux",
     "jsonrpc" in fp.dicible(f"{trame(APPEL)}\n{trame(APPEL)}", pt.MARQUES),
     False)

# ============================================================================
print()
print("— D. Le débit : des phrases COMPLÈTES, au fil de l'eau —")
# ============================================================================
d = fp.Debit(pt.MARQUES)
rendu = []
for morceau in ("Bonjour", " tout le ", "monde. Comment ", "vas-tu ? Fin"):
    rendu += list(d.pousser(morceau))
egal("il ne rend que ce qui est FINI", rendu,
     ["Bonjour tout le monde.", "Comment vas-tu ?"])
egal("… et le reste attend la fin", d.reste(), "Fin")
egal("… le tampon est alors vide", d.reste(), "")

d = fp.Debit(pt.MARQUES)
rendu = []
for morceau in ("Je regarde. ", pt.MARQUE_DEBUT, APPEL[:30], APPEL[30:],
                pt.MARQUE_FIN, " Voilà."):
    rendu += list(d.pousser(morceau))
cas("une trame qui arrive en cinq morceaux n'est jamais prononcée, pas même à "
    "moitié", not any("jsonrpc" in p or "name" in p for p in rendu),
    detail=str(rendu))
cas("… et les phrases autour le sont", "Je regarde." in rendu, detail=str(rendu))

d = fp.Debit()
egal("un débit sans rien à rendre ne rend rien", list(d.pousser("sans fin")),
     [])
egal("… et sa conclusion se récupère quand même", d.reste(), "sans fin")

# ============================================================================
print()
print("— E. Cadrer le catalogue —")
# ============================================================================
OUTILS = [
    {"nom": "poste.lire", "description": "Lit le presse-papier.",
     "risque": ct.LECTURE,
     "schema": {"properties": {"quoi": {"type": "string"}},
                "required": ["quoi"]}},
    {"nom": "systeme.commande", "description": "Exécute une ligne.",
     "risque": ct.EXECUTION,
     "schema": {"properties": {"cmd": {"type": "string"},
                               "delai": {"type": "number"}},
               "required": ["cmd"]}},
]
cat = pt.catalogue_texte(OUTILS)
cas("chaque outil est nommé", "poste.lire" in cat and "systeme.commande" in cat)
cas("… avec ses arguments et leur type", "quoi: string" in cat, detail=cat)
cas("… un argument facultatif porte son «  ? »", "delai: number ?" in cat,
    detail=cat)
cas("… et un risque sans blanc-seing est MARQUÉ : le modèle sait qu'il devra "
    "insister", "⚠" in cat.split("systeme.commande")[1].split("\n")[0],
    detail=cat)

c = pt.consigne(OUTILS)
cas("la consigne porte les marques", pt.MARQUE_DEBUT in c
    and pt.MARQUE_FIN in c)
cas("… et interdit d'inventer un nom d'outil", "n'invente aucun" in c)
cas("… et dit d'attendre le résultat avant de conclure", "attends" in c.lower())

j = pt.catalogue_json(OUTILS)
egal("le format MCP est disponible pour qui le réclame",
     j["result"]["tools"][0]["name"], "poste.lire")
egal("… avec le risque, que MCP ne prévoit pas",
     j["result"]["tools"][1]["x-risque"], ct.EXECUTION)

# ============================================================================
print()
print("— F. Extraire, et refuser proprement —")
# ============================================================================
t = pt.extraire(f"blabla {trame(APPEL)} blabla")
egal("une trame est trouvée", len(t), 1)
cas("… et lue", t[0].valide and t[0].nom == "poste.lire", detail=str(t[0]))
egal("… avec ses arguments", t[0].arguments, {"x": 1})

egal("deux trames font deux appels",
     len(pt.extraire(f"{trame(APPEL)}\n{trame(APPEL)}")), 2)
egal("une zone ouverte et non refermée n'est PAS un appel : conclure trop tôt "
     "exécuterait la moitié d'une intention",
     pt.extraire(f"{pt.MARQUE_DEBUT}\n{APPEL}"), [])
cas("… et complet() le dit", not pt.complet(f"{pt.MARQUE_DEBUT}\n{APPEL}"))
cas("… alors qu'une trame fermée est complète", pt.complet(trame(APPEL)))

cas("un modèle qui parle d'un outil SANS les marques n'appelle rien",
    pt.extraire("je pourrais utiliser poste.lire si tu veux") == [])

enrobee = trame('```json\n' + APPEL + '\n```')
cas("la clôture de code qu'un modèle ajoute par habitude est retirée : refuser "
    "la trame pour cela ferait échouer un appel par ailleurs juste",
    pt.extraire(enrobee)[0].valide)

FAUTIFS = [
    ("{pas du json", "JSON illisible"),
    ('"une chaîne"', "objet"),
    ('{"params": {}}', "name"),
    ('{"params": {"name": ""}}', "name"),
    ('{"method": "autre", "params": {"name": "x"}}', "méthode"),
    ('{"params": {"name": "x", "arguments": "pas un objet"}}', "arguments"),
    ("", "vide"),
]
for corps, attendu in FAUTIFS:
    tr = pt.lire(corps)
    if tr.valide or attendu not in tr.erreur:
        cas(f"trame fautive « {corps[:24]} » : refusée en le disant", False,
            detail=f"{tr.valide} / {tr.erreur}")
        break
else:
    cas(f"les {len(FAUTIFS)} formes de trame fautive sont refusées, et chacune "
        "DIT laquelle : une trame mal formée renvoyée en silence laisse le "
        "modèle croire que son appel a eu lieu", True)

egal("« arguments » absent vaut un objet vide, pas une erreur",
     pt.lire('{"params": {"name": "x"}}').arguments, {})

# ============================================================================
print()
print("— G. L'identifiant vient du CONNECTEUR, jamais du modèle —")
# ============================================================================
compteur = itertools.count(1)
salve = f"{trame(APPEL)}\n{trame(APPEL)}\n{trame(APPEL)}"
bons, mauvais = pt.appels(salve, lambda: next(compteur))
egal("trois appels", len(bons), 3)
egal("… et TROIS identifiants distincts, alors que le modèle a écrit « 1 » "
     "pour les trois — sinon on rendrait trois résultats à la même question",
     sorted(a.id for a in bons), ["1", "2", "3"])
cas("… tous des AppelOutil normalisés",
    all(isinstance(a, ct.AppelOutil) for a in bons))

bons, mauvais = pt.appels(f"{trame(APPEL)}\n{trame('{cassé')}",
                          lambda: next(compteur))
egal("les trames fautives sortent à part, elles ne sont pas jetées",
     (len(bons), len(mauvais)), (1, 1))
cas("… et l'on sait quoi répondre au modèle",
    pt.MARQUE_DEBUT in pt.erreur_texte(mauvais[0]),
    detail=pt.erreur_texte(mauvais[0]))

# ============================================================================
print()
print("— H. Répondre : un appel répond TOUJOURS (invariant 4) —")
# ============================================================================
r = pt.resultat_texte("7", ct.Resultat(texte="écran joint"))
cas("un résultat porte son identifiant", "#7" in r, detail=r)
cas("… et son compte rendu", "écran joint" in r)
r = pt.resultat_texte("7", ct.Resultat(texte="joint", pieces=[
    ct.Piece(genre=ct.IMAGE, nom="e.png", octets=b"x")]))
cas("… et dit combien de pièces l'accompagnent", "1 pièce" in r, detail=r)
r = pt.resultat_texte("8", ct.Resultat.refus("interdit par ton réglage"))
cas("un REFUS répond quand même — sans résultat, le modèle enchaîne en "
    "supposant que ça a marché", "#8" in r and "interdit" in r, detail=r)

lots = list(pt.lot([(str(i), ct.Resultat(texte=f"r{i}")) for i in range(7)],
                   max_par_message=3))
egal("sept résultats font trois messages : un aller-retour coûte 11 à 16 "
     "secondes, grouper est le contrat et non une optimisation", len(lots), 3)
cas("… et aucun ne se perd",
    all(f"r{i}" in "\n".join(lots) for i in range(7)))
egal("aucun résultat ne fait aucun message", list(pt.lot([])), [])

# ============================================================================
print()
print("— I. La bibliothèque n'EXÉCUTE rien (§ 3.5) —")
# ============================================================================
source = (Path(__file__).resolve().parent.parent / "core" / "outils"
          / "protocole_textuel.py").read_text(encoding="utf-8")
arbre = ast.parse(source)
for n in ast.walk(arbre):
    if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) \
            and ast.get_docstring(n):
        n.body = n.body[1:]
code = ast.unparse(arbre)
interdits = [m for m in ("subprocess", "exec(", "eval(", "os.system",
                         "importlib", "__import__") if m in code]
cas("aucun moyen d'exécuter quoi que ce soit dans la bibliothèque partagée : "
    "l'archive en portait un, homonyme de la méthode de la porte, et un "
    "connecteur l'aurait appelé par confusion de nom",
    not interdits, detail=str(interdits))
cas("… et rien qui appelle un exécuteur injecté non plus",
    "executer" not in code and "appeler(" not in code)
cas("elle ne fait que cadrer, extraire, valider, formater",
    {"catalogue_texte", "extraire", "lire", "resultat_texte"}
    <= set(pt.__all__))

# ============================================================================
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
