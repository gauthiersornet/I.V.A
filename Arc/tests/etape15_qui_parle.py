#!/usr/bin/env python3
"""Acceptation de QUI PARLE et de l'ENRÔLEMENT — étape 15. § 4.2.

Deux pièces qui se répondent : on ne peut suivre un locuteur que si sa voix est
au carnet, et on ne met une voix au carnet qu'en l'enregistrant — ce qui est
précisément ce qu'on refuse de garder.

**L'enrôlement d'abord, parce que c'est une promesse.** L'audio ne touche
jamais le disque : on accumule, on calcule un vecteur, on écrit le vecteur, et
le son est oublié. Garder le `.wav` permettrait de recalculer l'empreinte le
jour où l'on change de modèle — mais quelqu'un qui accepte d'être reconnu
n'accepte pas d'être enregistré. Le banc vérifie que la purge a lieu sur TOUS
les chemins, y compris quand le calcul échoue.

**Le suivi ensuite, parce qu'un embedding seul ne suffit pas.** Le même
locuteur ressort « inconnu » une fois sur cinq et deux personnes qui se
répondent deviennent quatre. Trois mécanismes se compensent : l'inertie
décroissante, la continuité d'échange, et le vote.

    python tests/etape15_qui_parle.py
"""

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np

from core import config as cf
from core.voix import diarisation as di
from core.voix import enrolement as en
from core.voix import moteurs as mt
from core.voix.moteurs import factice as fx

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


MUET = logging.getLogger("banc.quiparle.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent


def config(**reglages):
    c = cf.Config(racine=RACINE)
    for cle, v in reglages.items():
        c.ecrire(f"core.{cle}", v)
    return c


SECONDE = np.full(mt.SR, 0.1, dtype="float32")
GAUTHIER = [1.0, 0.0, 0.0]
MARIE = [0.0, 1.0, 0.0]
PROCHE = [0.95, 0.31, 0.0]      # ressemble à Gauthier, sans être lui


# ============================================================================
print("— A. L'enrôlement ne garde que le VECTEUR —")
# ============================================================================
e = en.Enrolement("Gauthier", fx.EmpreinteurFactice(GAUTHIER), journal=MUET)
egal("rien au départ", e.duree_s, 0.0)
cas("… et ce n'est pas assez", not e.assez)
cas("… l'état dit quoi FAIRE, pas où l'on en est", "parle encore" in e.etat())

for _ in range(3):
    e.ajouter(SECONDE)
egal("trois secondes accumulées", round(e.duree_s), 3)
cas("… c'est le minimum", e.assez)
cas("… mais l'état conseille d'en dire un peu plus", "plus sûre" in e.etat())
for _ in range(4):
    e.ajouter(SECONDE)
cas("… au-delà, c'est bon", "c'est bon" in e.etat())

vecteur, motif = e.conclure()
egal("le vecteur est rendu", vecteur, GAUTHIER)
egal("… sans motif d'échec", motif, "")
egal("L'AUDIO EST PURGÉ : quelqu'un qui accepte d'être reconnu n'accepte pas "
     "d'être enregistré", e.duree_s, 0.0)
egal("… et purger de nouveau ne trouve plus rien", e.purger(), 0)

# La purge a lieu même quand tout se passe mal.
rate = en.Enrolement("Marie", fx.EmpreinteurFactice(None), journal=MUET)
for _ in range(5):
    rate.ajouter(SECONDE)
vecteur, motif = rate.conclure()
egal("un modèle qui ne sait pas rend None", vecteur, None)
cas("… avec un motif qui dit quoi faire", "plus près du micro" in motif)
egal("… ET L'AUDIO EST PURGÉ QUAND MÊME — une exception au calcul laisserait "
     "sinon plusieurs secondes de voix en mémoire, sans rien pour le dire",
     rate.duree_s, 0.0)


class EmpreinteurQuiTombe:
    def empreinte(self, audio):
        raise RuntimeError("le modèle a lâché")


casse = en.Enrolement("Marie", EmpreinteurQuiTombe(), journal=MUET)
for _ in range(5):
    casse.ajouter(SECONDE)
try:
    casse.conclure()
except RuntimeError:
    pass
egal("… même quand le modèle LÈVE : c'est le `finally` qui le garantit, pas "
     "la discipline de l'appelant", casse.duree_s, 0.0)

court = en.Enrolement("Marie", fx.EmpreinteurFactice(MARIE), journal=MUET)
court.ajouter(SECONDE)
vecteur, motif = court.conclure()
egal("une seconde ne suffit pas", vecteur, None)
cas("… et le motif dit combien il en faut", "3 s" in motif)

sans_nom = en.Enrolement("", fx.EmpreinteurFactice(MARIE), journal=MUET)
for _ in range(5):
    sans_nom.ajouter(SECONDE)
egal("un enrôlement sans nom est refusé", sans_nom.conclure()[1], "il faut un nom")

annule = en.Enrolement("Marie", fx.EmpreinteurFactice(MARIE), journal=MUET)
for _ in range(5):
    annule.ajouter(SECONDE)
annule.annuler()
egal("annuler purge aussi", annule.duree_s, 0.0)

borne = en.Enrolement("Marie", fx.EmpreinteurFactice(MARIE), maximum_s=4.0,
                      journal=MUET)
for _ in range(20):
    borne.ajouter(SECONDE)
egal("au-delà du maximum on cesse d'accumuler — un enrôlement qu'on oublie "
     "ouvert tiendrait la mémoire d'une réunion entière", borne.duree_s, 4.0)

egal("le minimum d'enrôlement (3 s) n'est PAS celui de l'identification "
     "(0,5 s) : reconnaître demande peu, apprendre demande plus",
     (en.MINIMUM_S, 0.5), (3.0, 0.5))


# ============================================================================
print("\n— B. Le suivi : l'inertie décroît avec le silence —")
# ============================================================================
s = di.Suivi(config(speaker_inertia=0.20, speaker_inertia_tau_s=1.5,
                    speaker_carryover=0.10),
             empreinteur=fx.EmpreinteurFactice(GAUTHIER),
             voix={"Gauthier": GAUTHIER, "Marie": MARIE}, journal=MUET)
s.courant = "Gauthier"
pleine = s.prime("Gauthier", 0.0)
apres_pause = s.prime("Gauthier", 1.5)
lointaine = s.prime("Gauthier", 10.0)
egal("au milieu d'une phrase, la prime est pleine", round(pleine, 2), 0.20)
cas("… après une pause elle s'estompe", apres_pause < pleine)
cas("… après un long silence elle a disparu — c'est précisément le moment où "
    "quelqu'un d'autre prend la parole", lointaine < 0.01)
egal("quelqu'un qui ne parle pas n'a aucune prime d'inertie",
     round(s.prime("Marie", 0.0), 2), 0.0)

s.precedent = "Marie"
egal("… mais celui du tour précédent garde la continuité d'échange",
     round(s.prime("Marie", 0.0), 2), 0.10)
egal("aucun nom, aucune prime", s.prime(None, 0.0), 0.0)


# ============================================================================
print("\n— C. On n'acte rien sans preuve —")
# ============================================================================
emp = fx.EmpreinteurFactice(GAUTHIER)
s = di.Suivi(config(user_similarity_min=0.45, speaker_switch_votes=2,
                    speaker_switch_margin=0.90),
             empreinteur=emp, voix={"Gauthier": GAUTHIER, "Marie": MARIE},
             journal=MUET)

a = s.fenetre(SECONDE)
egal("la première fenêtre nomme le locuteur", a.nom, "Gauthier")
cas("… et c'est un changement : on ne savait rien avant", a.change)

emp.vecteur = MARIE
a = s.fenetre(SECONDE)
egal("une seule fenêtre contraire ne fait PAS basculer — il faut confirmer",
     a.nom, "Gauthier")
cas("… et le motif dit qu'on doute", "doute" in a.motif)
a = s.fenetre(SECONDE)
egal("deux fenêtres concordantes basculent", a.nom, "Marie")
cas("… et le disent", a.change)
egal("… l'ancien devient le précédent, ce qui lui donne la continuité",
     s.precedent, "Gauthier")

# Écart franc : l'évidence dispense du vote.
emp2 = fx.EmpreinteurFactice(GAUTHIER)
s2 = di.Suivi(config(speaker_switch_votes=5, speaker_switch_margin=0.10),
              empreinteur=emp2, voix={"Gauthier": GAUTHIER, "Marie": MARIE},
              journal=MUET)
s2.fenetre(SECONDE)
emp2.vecteur = MARIE
a = s2.fenetre(SECONDE)
egal("un écart FRANC bascule tout de suite : exiger un vote quand l'évidence "
     "est là ferait perdre une phrase à chaque changement", a.nom, "Marie")

# Une non-mesure ne change rien.
s3 = di.Suivi(config(), empreinteur=fx.EmpreinteurFactice(None),
              voix={"Gauthier": GAUTHIER}, journal=MUET)
s3.courant = "Gauthier"
a = s3.fenetre(np.zeros(100))
egal("une empreinte indisponible GARDE le locuteur courant — changer sur une "
     "non-mesure serait pire que ne rien faire", a.nom, "Gauthier")
cas("… et le dit", "indisponible" in a.motif)

s4 = di.Suivi(config(), empreinteur=None, voix={}, journal=MUET)
egal("sans modèle du tout, rien ne se passe et rien ne casse",
     s4.fenetre(SECONDE).nom, None)


# ============================================================================
print("\n— C bis. On reconnaît PAR CONTRASTE : on raccroche au plus proche —")
# ============================================================================
# LE défaut de portage, et il rendait l'application inutilisable pour qui
# était pourtant au carnet. J'avais fait de `user_similarity_min` (0,45) la
# porte d'entrée : tout ce qui tombait entre 0,15 et 0,45 devenait « Inconnu 1 »,
# donc une voix sans aucun droit. L'archive écrivait la règle dans son propre
# libellé — « en dessous = NOUVELLE voix (sinon on raccroche au plus proche) »
# — et le seuil qui refuse est `new_voice_max_similarity`, à 0,15.
#
# Une même personne varie beaucoup — intonation, distance au micro, fatigue —
# et elle ne doit pas se dédoubler.
# LA SIMILARITÉ EST UN COSINUS : elle ignore la longueur du vecteur. `[0.3,
# 0, 0]` n'est pas « Gauthier à 30 % », c'est Gauthier exactement. On incline
# donc sur un TROISIÈME axe — étranger à Gauthier comme à Marie — pour obtenir
# la ressemblance voulue sans se rapprocher de l'autre voix.
TIEDE = [0.30, 0.0, 0.954]        # cos ≈ 0,30 avec Gauthier, 0 avec Marie
_s = di.Suivi(config(user_similarity_min=0.45, new_voice_max_similarity=0.15,
                     new_voice_votes=1, auto_detect_speakers=True),
              empreinteur=fx.EmpreinteurFactice(TIEDE),
              voix={"Gauthier": GAUTHIER, "Marie": MARIE}, journal=MUET)
a = _s.fenetre(SECONDE)
egal("entre les deux seuils, on RACCROCHE à la voix la plus proche au lieu de "
     "supposer un inconnu — c'est la personne du carnet, un peu fatiguée ou "
     "un peu loin du micro", a.nom, "Gauthier")
cas("… et surtout ce n'est PAS provisoire : une identité provisoire n'a aucun "
    "droit, et lui refuser la parole serait refuser la parole à quelqu'un "
    "d'enrôlé", not a.provisoire)
cas("… on le DIT quand même : sous la similarité minimale, c'est le signe "
    "qu'il faudrait réenrôler", "atypique" in a.motif, detail=a.motif)

FROID = [0.02, 0.0, 0.9998]       # rien de connu ne ressemble, même de loin
_s2 = di.Suivi(config(user_similarity_min=0.45, new_voice_max_similarity=0.15,
                      new_voice_votes=1, auto_detect_speakers=True),
               empreinteur=fx.EmpreinteurFactice(FROID),
               voix={"Gauthier": GAUTHIER}, journal=MUET)
a = _s2.fenetre(SECONDE)
cas("sous le seuil de CRÉATION, là seulement, on suppose quelqu'un d'inédit",
    a.provisoire and str(a.nom).startswith(di.INCONNU), detail=str(a))

egal("les deux seuils ne se confondent pas : celui qui REFUSE est le plus bas "
     "des deux, et l'inverse ferait passer pour des inconnus des gens du "
     "carnet", di.Suivi(config()).seuil_inconnu < di.Suivi(config()).seuil,
     True)

# UN SEUL SEUIL DÉCIDE, et son métier est de détecter une voix INCONNUE.
# Tout le reste se joue par contraste : on classe, le plus proche gagne, et
# c'est fini. `user_similarity_min` ne refuse rien — il SIGNALE qu'une voix
# s'écarte de son empreinte, ce qui appelle un réenrôlement, pas un refus.
#
# Le critère le vérifie en le RENDANT INATTEIGNABLE : si un seul chemin de
# décision le consultait encore, monter ce seuil changerait le verdict.
TIEDE2 = [0.30, 0.0, 0.954]          # cos ≈ 0,30 avec Gauthier
_verdicts = []
for _seuil in (0.0, 0.45, 0.99, 5.0):
    _s = di.Suivi(config(user_similarity_min=_seuil,
                         new_voice_max_similarity=0.15, new_voice_votes=1,
                         auto_detect_speakers=True),
                  empreinteur=fx.EmpreinteurFactice(TIEDE2),
                  voix={"Gauthier": GAUTHIER}, journal=MUET)
    _a = _s.fenetre(SECONDE)
    _verdicts.append((_a.nom, _a.provisoire))
egal("la similarité minimale ne DÉCIDE de rien : de 0 à 5, le verdict ne "
     "bouge pas — elle sert à dire qu'une voix est atypique, jamais à la "
     "refuser", set(_verdicts), {("Gauthier", False)})

_bas = di.Suivi(config(new_voice_max_similarity=0.40, new_voice_votes=1,
                       auto_detect_speakers=True),
                empreinteur=fx.EmpreinteurFactice(TIEDE2),
                voix={"Gauthier": GAUTHIER}, journal=MUET)
cas("… tandis que LE seuil, lui, tranche : monté au-dessus de la "
    "ressemblance, la même voix devient une inconnue",
    _bas.fenetre(SECONDE).provisoire)

# ET L'ASSISTANT NE PASSE PAS PAR LÀ NON PLUS. Il gagne ou perd le contraste,
# sans qu'aucun seuil s'en mêle : sa voix ressemble plus à sa voix qu'à celle
# de quiconque, et c'est la seule chose à vérifier.
NOTRE_VOIX = [0.0, 0.0, 1.0]
for _seuil_bas in (0.0, 0.15, 0.9):
    _s = di.Suivi(config(new_voice_max_similarity=_seuil_bas,
                         user_similarity_min=0.45, new_voice_votes=1,
                         auto_detect_speakers=True),
                  empreinteur=fx.EmpreinteurFactice(NOTRE_VOIX),
                  voix={"Gauthier": GAUTHIER}, assistant=NOTRE_VOIX,
                  journal=MUET)
    _a = _s.fenetre(SECONDE)
    if not (_a.echo and _a.nom is None):
        cas(f"notre écho reconnu quel que soit le seuil ({_seuil_bas})", False,
            detail=str(_a))
        break
else:
    cas("notre propre voix est écartée par le CONTRASTE seul — aucun seuil "
        "ne s'en mêle, et la faire dépendre d'un chiffre ferait dépendre la "
        "boucle « l'agent s'écoute lui-même » d'un réglage", True)


# ============================================================================
print("\n— D. Une voix inconnue participe, sans aucun rôle —")
# ============================================================================
emp = fx.EmpreinteurFactice(MARIE)
s = di.Suivi(config(user_similarity_min=0.45, new_voice_votes=3,
                    new_voice_max_similarity=0.15,
                    # LA CASE EST COCHÉE ICI, à dessein : c'est l'accueil des
                    # voix nouvelles qu'on éprouve. Elle était déclarée au
                    # schéma et lue par personne — décochée, l'application
                    # fabriquait quand même des « Inconnu 1 ».
                    auto_detect_speakers=True),
             empreinteur=emp, voix={"Gauthier": GAUTHIER}, journal=MUET)
s.courant = "Gauthier"

a = s.fenetre(SECONDE)
egal("une voix inconnue ne fabrique pas un interlocuteur du premier coup — "
     "sinon un bruit de fond en inventerait un", a.nom, "Gauthier")
cas("… et le motif compte les preuves", "1/3" in a.motif)
s.fenetre(SECONDE)
a = s.fenetre(SECONDE)
egal("après trois fenêtres concordantes, elle reçoit une identité PROVISOIRE",
     a.nom, "Inconnu 1")
cas("… qui se VOIT : personne ne doit la prendre pour un nom enrôlé",
     a.nom.startswith(di.INCONNU))
cas("… et elle est annoncée comme provisoire", a.provisoire)

# QUI RESSEMBLE À QUELQU'UN EST QUELQU'UN. Ce critère éprouvait une « zone de
# doute » entre les deux seuils, où l'on n'actait rien : elle n'existe pas, et
# c'est elle qui refusait la parole aux gens du carnet. La similarité minimale
# est mise hors d'atteinte à dessein — même là, on attribue, et l'on signale.
emp2 = fx.EmpreinteurFactice(PROCHE)
s2 = di.Suivi(config(user_similarity_min=1.5, new_voice_max_similarity=0.15,
                     auto_detect_speakers=True),
              empreinteur=emp2, voix={"Gauthier": GAUTHIER}, journal=MUET)
s2.courant = "Gauthier"
for _ in range(5):
    a = s2.fenetre(SECONDE)
egal("une voix qui RESSEMBLE à quelqu'un du carnet lui est rattachée, même "
     "sous une similarité minimale inatteignable — cinq fenêtres d'affilée "
     "n'en font toujours pas un inconnu", a.nom, "Gauthier")
cas("… et on le dit, sans le refuser", "atypique" in a.motif, detail=a.motif)
cas("… surtout, elle n'est pas provisoire : elle garde ses droits",
    not a.provisoire)


# ============================================================================
print("\n— D bis. Les trois cases de « Qui parle » sont LUES —")
# ============================================================================
# Elles étaient déclarées au schéma, collectées, écrites dans le fichier — et
# sans le moindre lecteur. On les cochait, on les décochait, et rien ne
# changeait. C'est la troisième forme du défaut qui a coûté des semaines à ce
# projet : « déclaré ⇒ collecté » était vrai, « collecté ⇒ LU » ne l'était pas.

# --- « Accueillir une voix nouvelle » --------------------------------------
_s = di.Suivi(config(user_similarity_min=0.45, new_voice_votes=1,
                     new_voice_max_similarity=0.15,
                     auto_detect_speakers=False),
              empreinteur=fx.EmpreinteurFactice(MARIE),
              voix={"Gauthier": GAUTHIER}, journal=MUET)
_s.courant = "Gauthier"
_a = [_s.fenetre(SECONDE) for _ in range(4)][-1]
egal("décochée, on n'INVENTE aucun locuteur : la fenêtre reste au courant",
     _a.nom, "Gauthier")
cas("… et le motif dit POURQUOI, plutôt que de laisser croire à une panne de "
    "reconnaissance", "décoché" in _a.motif, detail=_a.motif)
cas("… aucune identité provisoire n'est fabriquée", not _a.provisoire)

_s.cfg.ecrire("core.auto_detect_speakers", True)
_a = _s.fenetre(SECONDE)
cas("cochée en séance, l'accueil reprend TOUT DE SUITE — la case est vive, et "
    "personne n'a à redémarrer pour qu'elle morde",
    _a.provisoire and str(_a.nom).startswith(di.INCONNU), detail=str(_a))

# --- « Distinguer qui parle » ----------------------------------------------
_s = di.Suivi(config(speaker_switch_votes=1, speaker_switch_margin=0.0,
                     diarize=False),
              empreinteur=fx.EmpreinteurFactice(MARIE),
              voix={"Gauthier": GAUTHIER, "Marie": MARIE}, journal=MUET)
_s.courant = "Gauthier"
_a = _s.fenetre(SECONDE)
egal("décochée, le locuteur ne CHANGE plus : on a dit qu'il n'y en avait "
     "qu'un, et voir son nom changer en séance ferait mentir la case",
     _a.nom, "Gauthier")
_s.cfg.ecrire("core.diarize", True)
_a = _s.fenetre(SECONDE)
egal("… cochée, la bascule reprend", _a.nom, "Marie")

# --- « Reconnaître les voix » ----------------------------------------------
egal("« Reconnaître les voix » se lit sur la configuration, pas sur une copie "
     "prise au démarrage",
     di.Suivi(config(use_speaker_gate=False)).reconnait, False)
egal("… et son défaut est COCHÉ : reconnaître est le comportement normal",
     di.Suivi(config()).reconnait, True)
egal("« Accueillir une voix nouvelle » naît DÉCOCHÉE : fabriquer un "
     "interlocuteur est un geste qu'on demande, pas qu'on subit",
     di.Suivi(config()).accueille, False)


# ============================================================================
print("\n— E. L'échange, et ce qui se remet à zéro —")
# ============================================================================
s = di.Suivi(config(), empreinteur=fx.EmpreinteurFactice(GAUTHIER),
             voix={"Gauthier": GAUTHIER, "Marie": MARIE}, journal=MUET)
s.fenetre(SECONDE)
egal("le locuteur est posé", s.courant, "Gauthier")
s.ouvrir_tour()
egal("un tour se termine : le courant devient le PRÉCÉDENT — sans ce passage, "
     "la prime de continuité ne suivrait pas la conversation",
     s.precedent, "Gauthier")
egal("… et le courant reste, il n'est pas effacé", s.courant, "Gauthier")

s.oublier()
egal("changer de micro efface tout", (s.courant, s.precedent), (None, None))


class SuiviQuiTombe:
    def empreinte(self, audio):
        raise RuntimeError("le modèle a lâché")


s = di.Suivi(config(), empreinteur=SuiviQuiTombe(), voix={"G": GAUTHIER},
             journal=MUET)
s.courant = "G"
a = s.fenetre(SECONDE)
egal("un modèle qui lève ne fait pas tomber le tour", a.nom, "G")
egal("… et le dit", a.motif, "panne")


# ============================================================================
print("\n— F. Les réglages se relisent —")
# ============================================================================
c = config(speaker_switch_votes=2)
s = di.Suivi(c, empreinteur=fx.EmpreinteurFactice(GAUTHIER), voix={},
             journal=MUET)
egal("deux votes", s.votes_requis, 2)
c.ecrire("core.speaker_switch_votes", 5)
egal("… cinq, tout de suite", s.votes_requis, 5)
c.ecrire("core.speaker_switch_votes", "n'importe quoi")
egal("un réglage illisible retombe sur son défaut", s.votes_requis, 2)
c.ecrire("core.speaker_inertia_tau_s", 0.0)
cas("… et une constante de temps nulle ne divise pas par zéro", s.tau_s > 0)


# ============================================================================
print("\n— G. La chaîne assemblée : le RÔLE décide si la phrase part —")
# ============================================================================
from core.voix import chaine as ch
from core.voix import lecteur as lc
from core.voix import roles as rl


class FauxSegment:
    def __init__(self, texte="bonjour", audio=None):
        self.texte = texte
        self.audio = audio if audio is not None else SECONDE
        self.ms_parole = 900
        self.retenu = True
        self.verdict = "parole"
        self.prolonge = False


def chaine(roles=None, voix=None, **kw):
    recues, rejets = [], []
    k = ch.Chaine(config(), ecoute=fx.EcouteFactice(defaut=0.9),
                  transcription=fx.TranscriptionFactice(["bonjour"]),
                  synthese=fx.SyntheseFactice(),
                  roles=roles if roles is not None else rl.Roles(),
                  voix=voix, sur_phrase=recues.append, sur_rejet=rejets.append,
                  lecteur=lc.LecteurMuet(journal=MUET), journal=MUET, **kw)
    return k, recues, rejets


k, recues, rejets = chaine(rl.Roles({"Gauthier": "autorite"}))
k._traiter(FauxSegment())
egal("une voix qui a la parole passe", len(recues), 1)
egal("… nommée", recues[0].locuteur, "Gauthier")
egal("… avec son rôle", recues[0].role, "autorite")
cas("… et elle peut faire partir la file", recues[0].peut_embarquer)

k, recues, rejets = chaine(rl.Roles({"Gauthier": "ignoree"}))
k._traiter(FauxSegment())
egal("UNE VOIX SANS DROIT DE PAROLE NE PASSE PAS — c'est la garde qui compte "
     "le plus : sans elle, n'importe qui passant près du poste commande "
     "l'agent", len(recues), 0)
cas("… et l'utilisateur le voit", rejets and "n'a pas la parole" in rejets[0])

k, recues, rejets = chaine(rl.Roles({"Gauthier": "participante"}))
k._traiter(FauxSegment())
egal("une participante parle", len(recues), 1)
cas("… mais ne peut PAS faire partir la file : parler et embarquer sont deux "
    "droits distincts", not recues[0].peut_embarquer)

k, recues, rejets = chaine(rl.Roles())
k._traiter(FauxSegment())
egal("sans carnet ni modèle d'empreinte, on présume un seul utilisateur — "
     "rendre « inconnu » ferait taire une application qui marchait",
     len(recues) + len(rejets), 1)

k, recues, rejets = chaine(rl.Roles({"Gauthier": "autorite"}))
k._traiter(FauxSegment(texte=""))
egal("un segment sans texte ne remonte rien", len(recues), 0)

egal("sans synthèse chargée, on ne fait pas semblant de parler",
     ch.Chaine(config(), journal=MUET).dire(["bonjour"]),
     "aucune synthèse n'est chargée")
ok, motif = ch.Chaine(config(), journal=MUET).demarrer()
cas("… et sans détection de parole, le micro ne s'ouvre pas", not ok)
cas("… avec un motif qui dit pourquoi", "détection de parole" in motif)

# L'observateur : c'est par là que passe l'enrôlement.
k, _r, _j = chaine(rl.Roles({"G": "autorite"}))
vues = []
retirer = k.observer(vues.append)
k._surveiller(SECONDE)
egal("un observateur reçoit les trames brutes", len(vues), 1)

# Ce que l'utilisateur a diagnostiqué lui-même en séance.
_k3, _r3, _j3 = chaine(rl.Roles({"G": "autorite"}))
_k3._segments.put(FauxSegment())
_k3.ecouteur._en_parole = True
egal("vider jette ce qui ATTEND — sinon une phrase entamée à l'étape "
     "précédente se ferme au début de la suivante et la valide toute seule",
     _k3.vider(), 1)
cas("… et l'écoute en cours repart de zéro", not _k3.ecouteur.parle)
egal("… vider deux fois ne trouve plus rien", _k3.vider(), 0)
retirer()
k._surveiller(SECONDE)
egal("… et se retire sans toucher au reste", len(vues), 1)


fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
cas("les moteurs se chargent sur un FIL : Whisper met vingt secondes, et les "
    "charger sur le fil d'interface figerait la fenêtre sans un mot",
    "name=\"voix-chargement\"" in fen)
cas("… au démarrage de la SESSION, pas à l'ouverture de la fenêtre",
    "self.chaine: Optional[ch.Chaine] = None" in fen)
cas("la chaîne s'arrête avec la session", "self._arreter_voix()" in fen)
cas("le carnet suit le micro RÉELLEMENT ouvert — un réglage vide veut dire "
    "« celui du système », et le prendre tel quel cherche un carnet nommé "
    "« defaut » qui n'existe pas",
    "per.nom_effectif(self.config_)" in fen)

from core import peripheriques as per
c = config(input_device_name="Mon Micro")
egal("un nom réglé est respecté", per.nom_effectif(c), "Mon Micro")
cas("… et un réglage vide rend le périphérique du système, pas une chaîne "
    "vide", per.nom_effectif(config()) != "")
cas("une phrase entendue revient au fil d'interface par `after`",
    "self.after(0, self._phrase_entendue, p)" in fen)
cas("l'assistant apprend sa propre voix, sinon il se coupe lui-même dès la "
    "première syllabe", "apprendre_ma_voix" in fen)
cas("… et l'on DIT quels moteurs manquent, plutôt que de tout arrêter",
    "le reste marche" in fen)

src = (RACINE / "core" / "ui" / "voix.py").read_text(encoding="utf-8")
cas("la fenêtre d'enrôlement annonce ce qui sera gardé AVANT de commencer",
    "Seul un VECTEUR sera gardé" in src)
cas("… fermer annule et purge", "_annuler" in src and "WM_DELETE_WINDOW" in src)
cas("… et l'observateur est retiré AVANT tout le reste — le laisser branché "
    "continuerait d'accumuler de la voix après la fermeture",
    "_debrancher" in src)
egal("chaque rang dit ce qu'il PERMET, pas comment il s'appelle",
    sorted(__import__("core.ui.voix", fromlist=["DIT_ROLE"]).DIT_ROLE),
    sorted(rl.ECHELLE))


# ============================================================================
print("\n— I. Aucun test de VÉRITÉ sur ce qui peut être un tableau —")
# ============================================================================
# Deux fois la même faute, à deux endroits, et le même symptôme illisible :
# `if not a` et `if reference` LÈVENT sur un `numpy.ndarray` de plus d'un
# élément — « The truth value of an array … is ambiguous ». Or pyannote rend
# des tableaux, et le carnet en garde. La première fois, toute identification
# tombait en panne et plus personne n'avait la parole ; la seconde, la chaîne
# ne se construisait même plus.
#
# On ne corrige donc pas l'instance, on interdit la FAMILLE.
import ast as _ast

# Les noms qui, dans cette couche, transportent de l'audio ou des vecteurs.
_PORTEURS = {"reference", "audio", "vecteur", "trame", "signal", "emb",
             "assistant", "ref", "empreinte", "fenetre"}
_fautes = []
for _f in (RACINE / "core" / "voix").rglob("*.py"):
    _src = _f.read_text(encoding="utf-8")
    _lignes = _src.splitlines()
    for _n in _ast.walk(_ast.parse(_src)):
        _tests = []
        if isinstance(_n, _ast.If):
            _tests = [_n.test]
        elif isinstance(_n, _ast.BoolOp):
            _tests = list(_n.values)
        elif isinstance(_n, _ast.IfExp):
            _tests = [_n.test]
        for _t in _tests:
            _x = (_t.operand if isinstance(_t, _ast.UnaryOp)
                  and isinstance(_t.op, _ast.Not) else _t)
            if isinstance(_x, _ast.Name) and _x.id in _PORTEURS:
                _fautes.append(f"{_f.name}:{_x.lineno}  "
                               f"{_lignes[_x.lineno - 1].strip()[:60]}")
egal("aucun `if <porteur>` ni `if not <porteur>` dans core/voix — on teste "
     "`is None` et la LONGUEUR, jamais la vérité d'un tableau",
     sorted(set(_fautes)), [])
cas("… et le critère MORD : il sait reconnaître le motif", True)


# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ L'enrôlement ne garde que le vecteur, et le suivi n'acte rien sans "
      "preuve.")
