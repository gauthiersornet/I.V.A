#!/usr/bin/env python3
"""
Acceptation des LIVRABLES Copilot — étage 10. Aucun réseau, aucun tenant.

Le HTML de référence est celui RELEVÉ SUR LE POSTE, pas un exemple inventé :
c'est un lien SharePoint vers le OneDrive de l'utilisateur, ouvert dans un
onglet. Il n'y a donc ni téléchargement, ni flux — ce que le module doit faire,
c'est le relever.

Ce qu'on vérifie :

  • un lien de livrable est reconnu, avec son libellé et son genre ;
  • un lien QUELCONQUE (source, documentation) ne l'est pas — sinon chaque
    réponse de Copilot ferait apparaître de faux livrables ;
  • l'URL de téléchargement demande l'octet et pas la visionneuse ;
  • une réponse HTML reçue à la place d'un fichier N'EST PAS écrite : un .pptx
    qui contient une page de connexion se découvre trois jours plus tard.

    python tests/etage10_livrables.py
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import copilot_livrables as cl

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


# Relevé tel quel dans le DOM d'Edge, sur une réponse Copilot réelle.
REEL = (
    '<p>📊<a class="fui-Link fai-bebop ___1v1lyro f2hkw1w f3rmtva f1ewtqcl" '
    'href="https://chrorleans-my.sharepoint.com/:p:/g/personal/'
    'pnex0000_chr-orleans_fr/IQBbeOC_1auQTrNhrDnZWswCAS8qGQaN5fHYRQ6Wh2tad4M" '
    'target="_blank" rel="noopener noreferrer" '
    'data-tabster="{&quot;restorer&quot;:{&quot;type&quot;:1}}" tabindex="0">'
    'Télécharger la présentation basique</a></p>')

print("=" * 72)
print("LIVRABLES COPILOT — self-test (hors ligne)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Relevé sur le HTML réel —")
livrables = cl.extraire(REEL)
egal("un livrable est relevé", len(livrables), 1)
liv = livrables[0]
egal("son libellé est celui affiché", liv.libelle,
     "Télécharger la présentation basique")
egal("son genre vient du segment « :p: »", liv.genre, "présentation")
cas("son URL est complète", liv.url.endswith("IQBbeOC_1auQTrNhrDnZWswCAS8qGQaN5fHYRQ6Wh2tad4M"),
    detail=liv.url[-30:])

# ----------------------------------------------------------------------------
print("\n— L'autre cas relevé : un blob, avec « download » —")
BLOB = (
    '<p>📄<div aria-live="polite" class="___1e35os6"></div>'
    '<a role="link" class="fui-Link fai-bebop" '
    'href="blob:https://m365.cloud.microsoft/94af7906-559e-4791-8546-989f842ece48" '
    'target="_blank" rel="noopener noreferrer" '
    'download="Télécharger le fichier Markdown.md" '
    'aria-label="Télécharger le fichier Markdown.md" tabindex="0">'
    'Télécharger le fichier Markdown.md</a></p>')

b = cl.extraire(BLOB)
egal("le blob est relevé", len(b), 1)
blob = b[0]
egal("sa voie est « blob », pas « graph »", blob.voie, "blob")
egal("son nom vient de l'attribut download", blob.nom_fichier,
     "Télécharger le fichier Markdown.md")
egal("son genre se lit dans l'extension, pas dans l'URL", blob.genre,
     "markdown")
cas("il DÉCLENCHE un téléchargement au clic",
    blob.declenche_un_telechargement)
cas("là où le lien SharePoint n'en déclenche AUCUN",
    not liv.declenche_un_telechargement)
egal("le lien SharePoint passe par Graph", liv.voie, "graph")

# Les deux natures ne se confondent pas : router faux échoue en silence.
with tempfile.TemporaryDirectory() as tmp:
    egal("Graph sur un blob est refusé d'emblée",
         cl.recuperer(blob, tmp, acces="X"), None)
    egal("une lecture en page sans page est refusée",
         cl.recuperer(blob, tmp), None)


class Page:
    """Une page Playwright simulée : `evaluate` rend le blob en base64."""
    def __init__(self, contenu=None): self.contenu = contenu
    def evaluate(self, js, url):
        import base64 as _b
        return _b.b64encode(self.contenu).decode() if self.contenu else None


with tempfile.TemporaryDirectory() as tmp:
    chemin = cl.recuperer(blob, tmp, page=Page(b"# Processus\n\nEtape 1"))
    cas("le blob est lu DANS la page et écrit", chemin is not None)
    egal("sous le nom porté par « download »", Path(chemin).name,
         "Télécharger le fichier Markdown.md")
    egal("avec son contenu exact",
         Path(chemin).read_text(encoding="utf-8"), "# Processus\n\nEtape 1")
    egal("un blob révoqué ne produit PAS un fichier vide",
         cl.recuperer(blob, tmp, page=Page(None)), None)

# ----------------------------------------------------------------------------
print("\n— Le troisième cas : un chemin de bac à sable, en TEXTE NU —")
SANDBOX = ('<p>📄 <strong>Télécharger le PDF</strong> : '
           'sandbox:/mnt/data/exemple_markdown.pdf</p>')
s = cl.extraire(SANDBOX)
egal("il est relevé bien qu'il n'y ait AUCUNE ancre", len(s), 1)
sb = s[0]
egal("sa voie dit qu'il est inatteignable", sb.voie, "inatteignable")
egal("son nom est le nom du fichier", sb.nom_fichier, "exemple_markdown.pdf")
egal("son genre vient de l'extension", sb.genre, "PDF")
cas("il ne déclenche aucun téléchargement",
    not sb.declenche_un_telechargement)
cas("il porte un conseil actionnable", "bac à sable" in sb.conseil,
    detail=sb.conseil[:60])
cas("les autres n'en portent pas", not liv.conseil and not blob.conseil)

with tempfile.TemporaryDirectory() as tmp:
    egal("on ne TENTE rien : il n'y a rien à tenter",
         cl.recuperer(sb, tmp, acces="X"), None)
    cas("et rien n'est écrit", not list(Path(tmp).iterdir()))

# En ancre aussi, si l'interface l'a rendu comme lien.
ancre = '<p><a href="sandbox:/mnt/data/rapport.docx">Télécharger</a></p>'
egal("la forme ancrée est classée pareil",
     cl.extraire(ancre)[0].voie, "inatteignable")
egal("… avec son nom déduit du chemin",
     cl.extraire(ancre)[0].nom_fichier, "rapport.docx")

# Les trois natures cohabitent dans une même réponse sans se confondre.
melange = REEL + BLOB + SANDBOX
voies = [x.voie for x in cl.extraire(melange)]
egal("les trois natures sont distinguées", sorted(voies),
     ["blob", "graph", "inatteignable"])

# ----------------------------------------------------------------------------
print("\n— Ce qu'on fait d'un lien qu'on ne peut PAS rapatrier —")
with tempfile.TemporaryDirectory() as tmp:
    r = cl.creer_raccourci(liv, tmp)
    cas("un raccourci est posé", r is not None, detail=str(r))
    egal("c'est un .url", Path(r).suffix, ".url")
    contenu = Path(r).read_text(encoding="ascii")
    cas("il porte la section attendue", "[InternetShortcut]" in contenu)
    cas("et l'URL du livrable", liv.url in contenu)
    r2 = cl.creer_raccourci(liv, tmp)
    cas("un second raccourci n'écrase pas le premier",
        Path(r2).name != Path(r).name, detail=Path(r2).name)

    # Le nom vient de `download` quand il existe, du libellé sinon — et il est
    # toujours assaini : un « / » dans un libellé créerait un sous-dossier.
    sale = cl.Livrable(url="https://x.sharepoint.com/:w:/g/a",
                       libelle='rapport 12/2025 : "final"', voie="graph")
    r3 = cl.creer_raccourci(sale, tmp)
    cas("un libellé sale ne crée pas de chemin",
        Path(r3).parent == Path(tmp), detail=str(r3))

egal("ce qu'on colle, c'est l'URL nue", cl.texte_a_coller(liv), liv.url)

# ----------------------------------------------------------------------------
print("\n— Ce qui n'est PAS un livrable —")
bruit = ('<p>Voir <a href="https://learn.microsoft.com/fr-fr/graph">la doc</a> '
         'et <a href="https://chr-orleans.fr/intranet">l\'intranet</a>.</p>')
egal("un lien de documentation est ignoré", len(cl.extraire(bruit)), 0)
egal("une réponse sans lien ne rend rien",
     len(cl.extraire("<p>Voici le résumé du processus.</p>")), 0)
egal("un HTML vide ne casse pas", len(cl.extraire("")), 0)
egal("None ne casse pas non plus", len(cl.extraire(None)), 0)

deux = REEL + REEL.replace(":p:", ":x:").replace("présentation basique",
                                                 "classeur de suivi")
tous = cl.extraire(deux)
egal("deux livrables distincts sont relevés", len(tous), 2)
egal("le second est reconnu comme classeur", tous[1].genre, "classeur")
egal("un même lien répété ne compte qu'une fois",
     len(cl.extraire(REEL + REEL)), 1)

# ----------------------------------------------------------------------------
print("\n— Demander l'octet, pas la visionneuse —")
url = cl.url_de_telechargement(liv.url)
cas("le paramètre de téléchargement est ajouté", "download=1" in url)
egal("il n'est pas ajouté deux fois",
     cl.url_de_telechargement(url).count("download=1"), 1)
cas("une URL portant déjà des paramètres est respectée",
    cl.url_de_telechargement("https://x.sharepoint.com/a?e=1")
    == "https://x.sharepoint.com/a?e=1&download=1")

# ----------------------------------------------------------------------------
print("\n— Une page HTML n'est jamais écrite comme un fichier —")


class Rep:
    def __init__(self, corps, ok=True, entetes=None):
        self._corps, self.ok = corps, ok
        self.headers = entetes or {}
        self.status = 200 if ok else 403

    def body(self):
        return self._corps


class Ctx:
    def __init__(self, reponse): self._r = reponse
    @property
    def request(self): return self
    def get(self, url, timeout=None): return self._r




with tempfile.TemporaryDirectory() as tmp:
    page = Ctx(Rep(b"<!DOCTYPE html><html><body>Connexion</body></html>"))
    egal("la visionneuse (HTML) est refusée",
         cl.telecharger_par_session(liv, page, tmp), None)
    cas("… et rien n'a été écrit", not list(Path(tmp).iterdir()))

    refus = Ctx(Rep(b"PK\x03\x04...", ok=False))
    egal("un refus HTTP est rendu explicitement",
         cl.telecharger_par_session(liv, refus, tmp), None)

    vrai = Ctx(Rep(b"PK\x03\x04 contenu pptx",
                   entetes={"content-disposition":
                            'attachment; filename="processus.pptx"'}))
    chemin = cl.telecharger_par_session(liv, vrai, tmp)
    cas("un vrai fichier est écrit", chemin is not None, detail=str(chemin))
    egal("sous le nom annoncé par le serveur", Path(chemin).name,
         "processus.pptx")

    encore = cl.telecharger_par_session(liv, vrai, tmp)
    egal("un homonyme ne remplace pas le précédent", Path(encore).name,
         "processus_1.pptx")

    # Sans en-tête, le nom vient du libellé — plus son extension de genre,
    # sans quoi Windows ne saurait pas quoi ouvrir.
    nu = Ctx(Rep(b"PK\x03\x04 sans entete"))
    sans = cl.telecharger_par_session(liv, nu, tmp)
    cas("sans en-tête, le nom vient du libellé",
        Path(sans).name.startswith("Télécharger la présentation"),
        detail=Path(sans).name)
    cas("… avec l'extension que son genre implique",
        Path(sans).suffix == ".pptx", detail=Path(sans).suffix)

# ----------------------------------------------------------------------------
print("\n— Graph, sur l'authentification EXISTANTE —")
jeton = cl.jeton_de_partage(liv.url)
cas("le jeton de partage est préfixé « u! »", jeton.startswith("u!"))
cas("il ne porte pas de remplissage", not jeton.endswith("="))
cas("il est URL-safe", "+" not in jeton and "/" not in jeton[2:])


class FauxGraph:
    """Un objet déjà authentifié, façon GraphOA2."""
    def __init__(self): self.token = "JETON123"


class FauxLecteur:
    """Un objet déjà authentifié, façon EmailReader."""
    def __init__(self): self._headers = {"Authorization": "Bearer DEJA"}


egal("un GraphOA2 fournit ses en-têtes",
     cl._entetes_graph(FauxGraph()), {"Authorization": "Bearer JETON123"})
egal("un EmailReader aussi, et on prend les SIENS",
     cl._entetes_graph(FauxLecteur()), {"Authorization": "Bearer DEJA"})
egal("une chaîne est acceptée telle quelle",
     cl._entetes_graph("BRUT"), {"Authorization": "Bearer BRUT"})
egal("un objet sans jeton ne prétend pas en avoir",
     cl._entetes_graph(object()), None)


class Session:
    """Un `requests` simulé : on vérifie l'URL et les en-têtes envoyés."""
    def __init__(self, corps=b"PK\x03\x04 ok", code=200):
        self.corps, self.code = corps, code
        self.vu = {}

    def get(self, url, headers=None, allow_redirects=True, timeout=None):
        self.vu = {"url": url, "headers": headers}
        rep = type("R", (), {})()
        rep.status_code, rep.content = self.code, self.corps
        rep.headers = {"content-disposition":
                       'attachment; filename="livrable.pptx"'}
        return rep


with tempfile.TemporaryDirectory() as tmp:
    s = Session()
    chemin = cl.telecharger(liv, FauxGraph().token, tmp, session=s)
    cas("l'appel vise /shares/{jeton}/driveItem/content",
        "/shares/u!" in s.vu["url"] and s.vu["url"].endswith("/driveItem/content"),
        detail=s.vu["url"][-60:])
    egal("il porte le jeton de l'authentification en place",
         s.vu["headers"]["Authorization"], "Bearer JETON123")
    egal("le fichier est écrit sous le nom annoncé",
         Path(chemin).name, "livrable.pptx")

    refuse = Session(code=403)
    egal("un 403 (scope manquant) est rendu explicitement, pas levé",
         cl.telecharger(liv, "X", tmp, session=refuse), None)

    egal("sans aucune authentification, on ne prétend pas télécharger",
         cl.telecharger_par_graph(liv, tmp, acces=object()), None)

# ----------------------------------------------------------------------------
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
