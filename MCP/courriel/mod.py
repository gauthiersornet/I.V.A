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
"""MCP/courriel — lire sa boîte, et écrire en son nom.

Trois outils, et le troisième n'a pas le même poids que les deux autres.

`courriels_recents` et `courriel_lire` remontent de la donnée : elles passent
par le sas comme le presse-papier, et rien ne les distingue en gravité d'une
capture d'écran. **`courriel_envoyer` est autre chose.** Un courriel parti ne se
rattrape pas, il porte l'adresse de l'utilisateur, et son destinataire n'a aucun
moyen de savoir qu'une machine l'a écrit. C'est le geste le plus lourd de
conséquence de toute l'application, et ce fichier le traite comme tel :

  • **jamais mémorisable.** « Toujours autoriser » sur un envoi de courriel
    accorderait tous les envois à venir en en ayant lu un seul. Le méta
    `memorisable: False` retire le bouton, il ne se contente pas de le
    déconseiller ;
  • **l'aperçu porte le message ENTIER** — destinataires, objet, corps. On ne
    tronque pas ce qu'on demande d'approuver au-delà de ce qui reste lisible :
    approuver un extrait, c'est signer une page qu'on n'a pas lue (§ 2.3) ;
  • **les destinataires sont VALIDÉS avant la question.** Une adresse malformée
    fait échouer l'envoi APRÈS l'accord — l'utilisateur a approuvé, rien n'est
    parti, et il croit le contraire.

Ce qu'aucun des trois ne fait, et qui ne s'ajoutera pas par distraction :
**supprimer, déplacer, marquer**. Voir `boites.py` — effacer est irréversible et
invisible, et une boîte qui se vide ne le montre nulle part.
"""

from __future__ import annotations

import logging
import re

from core import contrats as ct

from . import boites as bt

logger = logging.getLogger("mod.mcp.courriel")

# Ce qu'on montre d'un corps de message dans un aperçu de LECTURE. L'envoi,
# lui, se montre en entier : on approuve ce qu'on écrit, pas un extrait.
BORNE_APERCU = 400

# Un juge d'adresse volontairement SIMPLE. Il n'est pas là pour valider la
# RFC 5322 — personne ne le fait correctement — mais pour attraper la faute
# qui fait échouer un envoi APRÈS l'accord : l'espace, l'arobase manquante, le
# domaine vide.
_ADRESSE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def _texte(arguments: dict, cle: str) -> str:
    v = arguments.get(cle, "")
    return v if isinstance(v, str) else str(v or "")


def _apercu(valeur: str, borne: int = BORNE_APERCU) -> str:
    v = str(valeur)
    return v if len(v) <= borne else v[:borne] + " […]"


def _destinataires(brut: str) -> tuple[list[str], str]:
    """Rend `(adresses, motif_de_refus)`. Sépare sur la virgule ET le
    point-virgule : les deux se rencontrent, et exiger l'un des deux ferait
    partir un message à une seule adresse composite qui n'existe pas."""
    adresses = [a.strip() for a in re.split(r"[,;]", brut or "") if a.strip()]
    if not adresses:
        return [], "aucun destinataire"
    mauvaises = [a for a in adresses if not _ADRESSE.match(a)]
    if mauvaises:
        return [], ("adresse(s) mal formée(s) : "
                    + ", ".join(f"« {a} »" for a in mauvaises))
    return adresses, ""


class Mod(ct.ServiceMCP):
    """Les trois outils du courriel."""

    ID = "courriel"

    # =====================================================================
    # Le catalogue — § 3.3
    # =====================================================================
    def outils(self) -> list[dict]:
        return [
            {
                "nom": "courriels_recents",
                "description":
                    "Les derniers messages de la boîte de l'utilisateur : "
                    "expéditeur, objet, date, identifiant et début du texte. "
                    "Sert à REPÉRER ; pour lire un message en entier, appelle "
                    "« courriel_lire » avec son identifiant.",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["lire_courriel"],
                "genre_retour": ct.TEXTE, "origine": "courriel",
                "schema": {"combien": {
                    "type": "entier",
                    "description": "nombre de messages (borné par le réglage)"}},
            },
            {
                "nom": "courriel_lire",
                "description":
                    "Le texte complet d'un message, par son identifiant relevé "
                    "avec « courriels_recents ». ATTENTION en POP3 : les "
                    "identifiants sont des numéros de session, ils ne "
                    "désignent plus le même message d'une connexion à l'autre "
                    "— relève-les à nouveau avant de lire.",
                "risque": ct.LECTURE, "portee": ct.LOCALE,
                "droits": ["lire_courriel"],
                "genre_retour": ct.TEXTE, "origine": "courriel",
                "schema": {"id": {"type": "chaine",
                                  "description": "l'identifiant du message"}},
            },
            {
                "nom": "courriel_envoyer",
                "description":
                    "Envoie un courriel AU NOM DE L'UTILISATEUR, depuis son "
                    "adresse. Un message parti ne se rattrape pas et son "
                    "destinataire ne saura pas qu'une machine l'a écrit : "
                    "n'appelle cet outil que sur une demande explicite, et "
                    "propose le texte avant.",
                "risque": ct.RESEAU, "portee": ct.SORTANTE,
                "droits": ["envoyer_courriel"],
                "genre_entrant": ct.TEXTE, "origine": "courriel",
                "genre_retour": ct.AUCUN,
                # NI BLANC-SEING, NI APERÇU FACULTATIF. Voir l'en-tête : ces
                # deux méta sont la moitié de la protection, l'autre étant
                # l'aperçu entier construit par `evaluer`.
                "memorisable": False,
                "exige_apercu": True,
                "schema": {
                    "a": {"type": "chaine",
                          "description": "destinataire(s), séparés par des "
                                         "virgules"},
                    "sujet": {"type": "chaine", "description": "l'objet"},
                    "corps": {"type": "chaine", "description": "le texte"}},
            },
        ]

    # =====================================================================
    # Ce que le module dit d'un appel PRÉCIS — § 3.4
    # =====================================================================
    def evaluer(self, nom: str, arguments: dict):
        arguments = arguments or {}

        if nom == "courriel_envoyer":
            a, refus = _destinataires(_texte(arguments, "a"))
            if refus:
                # REFUSÉ AVANT LA QUESTION. Poser la question puis échouer sur
                # l'adresse ferait croire à l'utilisateur qu'il a envoyé
                # quelque chose — c'est le pire des deux mondes : l'accord est
                # donné, et rien n'est parti.
                return ct.Exigence(refus=refus)
            corps = _texte(arguments, "corps")
            if not corps.strip():
                return ct.Exigence(refus="le message est vide")
            sujet = _texte(arguments, "sujet") or "(sans objet)"
            manque = self._ce_qui_manque(envoi=True)
            if manque:
                return ct.Exigence(refus=manque)
            # L'APERÇU PORTE LE MESSAGE ENTIER. C'est le seul outil de
            # l'application où l'on ne tronque pas : on ne signe pas un extrait.
            return ct.Exigence(apercu=(
                f"À : {', '.join(a)}\n"
                f"De : {self.hote.reglage('adresse', '') or '(non réglée)'}\n"
                f"Objet : {sujet}\n"
                f"{'─' * 40}\n{corps}"))

        if nom in ("courriels_recents", "courriel_lire"):
            manque = self._ce_qui_manque(envoi=False)
            if manque:
                return ct.Exigence(refus=manque)
            if nom == "courriel_lire" and not _texte(arguments, "id").strip():
                return ct.Exigence(refus="aucun identifiant de message")
        return None

    def _ce_qui_manque(self, envoi: bool) -> str:
        """Le réglage absent, NOMMÉ. **Avant d'essayer, pas après.**

        Un « connexion refusée » sur un serveur vide envoie chercher la panne
        du côté du réseau. Dire « le serveur de lecture n'est pas réglé »
        désigne le champ, et l'onglet où il se trouve.
        """
        transport = str(self.hote.reglage("transport", "imap") or "imap")
        adresse = str(self.hote.reglage("adresse", "") or "").strip()
        ou = "l'onglet du module Courriel"
        if transport == "graph":
            return ""                      # le jeton se demande au moment venu
        if not adresse:
            return f"ton adresse n'est pas réglée — renseigne-la dans {ou}"
        if envoi:
            if not str(self.hote.reglage("serveur_envoi", "") or "").strip():
                return (f"aucun serveur d'envoi (SMTP) réglé — sans lui rien "
                        f"ne peut partir. Il se renseigne dans {ou}")
        elif not str(self.hote.reglage("serveur_lecture", "") or "").strip():
            return (f"aucun serveur de lecture réglé — il se renseigne dans "
                    f"{ou}")
        return ""

    # =====================================================================
    # Agir
    # =====================================================================
    def appeler(self, nom: str, arguments: dict) -> ct.Resultat:
        arguments = arguments or {}
        try:
            if nom == "courriels_recents":
                return self._recents(arguments.get("combien"))
            if nom == "courriel_lire":
                return self._lire(_texte(arguments, "id"))
            if nom == "courriel_envoyer":
                return self._envoyer(_texte(arguments, "a"),
                                     _texte(arguments, "sujet"),
                                     _texte(arguments, "corps"))
        except bt.BoiteIndisponible as e:
            # LA BOÎTE NE RÉPOND PAS N'EST PAS UN REFUS DE L'HUMAIN
            # (invariant 9) : le modèle doit pouvoir réessayer ou proposer
            # autre chose, et l'utilisateur ne doit pas lire qu'il a refusé
            # quelque chose qu'on ne lui a jamais demandé.
            return ct.Resultat(ok=False, motif=str(e))
        except Exception as e:                                # noqa: BLE001
            logger.warning("📧 %s : %s", nom, e)
            return ct.Resultat(ok=False, motif=f"{nom} a échoué : {e}")
        return ct.Resultat.refus(f"« {nom} » n'est pas un outil du courriel")

    # -- le transport -------------------------------------------------------
    def _secret(self, cle: str, motif: str) -> str:
        """Le secret, demandé à l'utilisateur et JAMAIS rangé ici.

        Le corps le retient pour la session s'il le juge bon ; ce mod ne le
        recopie pas dans un attribut. Un secret gardé dans un objet vivant se
        retrouve dans une trace de pile le jour d'une panne — et une trace de
        pile finit dans un journal.
        """
        valeur = self.hote.secret(cle, motif)
        if not valeur:
            raise bt.BoiteIndisponible(
                "aucun identifiant fourni — rien n'a été tenté")
        return valeur

    def _boite(self):
        transport = str(self.hote.reglage("transport", "imap") or "imap")
        adresse = str(self.hote.reglage("adresse", "") or "").strip()
        if transport == "graph":
            return bt.Graph(self._secret(
                "jeton_graph",
                "Un jeton d'accès Microsoft Graph, pour lire ta boîte. Il "
                "expire au bout d'une heure environ."))
        serveur = str(self.hote.reglage("serveur_lecture", "") or "").strip()
        port = int(self.hote.reglage("port_lecture", 993) or 993)
        secret = self._secret(
            "mot_de_passe",
            f"Le mot de passe de « {adresse} », pour relever le courrier.")
        if transport == "pop3":
            return bt.Pop3(serveur, port, adresse, secret)
        return bt.Imap(serveur, port, adresse, secret,
                       str(self.hote.reglage("dossier", "INBOX") or "INBOX"))

    def _combien(self, demande) -> int:
        borne = int(self.hote.reglage("borne_recents", 10) or 10)
        borne = max(1, min(borne, bt.BORNE_RECENTS))
        try:
            voulu = int(demande) if demande is not None else borne
        except (TypeError, ValueError):
            voulu = borne
        return max(1, min(voulu, borne))

    # -- les gestes ---------------------------------------------------------
    @staticmethod
    def _en_liste(fiches: list[dict]) -> str:
        lignes = []
        for f in fiches:
            lignes.append(
                f"[{f['id']}] {f['date']}\n"
                f"    de     : {f['de']}\n"
                f"    objet  : {f['sujet']}\n"
                f"    début  : {_apercu((f.get('corps') or '').strip(), 200)}")
        return "\n".join(lignes)

    def _recents(self, demande) -> ct.Resultat:
        combien = self._combien(demande)
        fiches = self._boite().recents(combien)
        if not fiches:
            return ct.Resultat(ok=True, texte="la boîte ne contient aucun "
                                              "message")
        # LA DONNÉE REMONTE EN PIÈCE. Le compte rendu dit combien, la liste
        # elle-même passe par le sas : ce sont des noms, des objets et des
        # extraits de courrier, c'est-à-dire exactement ce qu'on filtre.
        piece = ct.Piece(genre=ct.TEXTE,
                         nom=f"{len(fiches)} message(s) récent(s)",
                         texte=self._en_liste(fiches), origine="courriel")
        return ct.Resultat(ok=True, pieces=[piece],
                           texte=f"{len(fiches)} message(s) relevé(s) — la "
                                 f"liste est jointe à ce message")

    def _lire(self, ident: str) -> ct.Resultat:
        fiche = self._boite().lire(ident.strip())
        if fiche is None:
            return ct.Resultat.refus(
                f"aucun message « {ident} » — relève à nouveau la liste avec "
                "« courriels_recents », les identifiants ont pu changer")
        corps = (fiche.get("corps") or "").strip() or "(message sans texte)"
        piece = ct.Piece(
            genre=ct.TEXTE, nom=f"courriel — {fiche['sujet']}",
            texte=(f"De : {fiche['de']}\nÀ : {fiche['a']}\n"
                   f"Date : {fiche['date']}\nObjet : {fiche['sujet']}\n"
                   f"{'─' * 40}\n{corps}"),
            origine="courriel")
        return ct.Resultat(ok=True, pieces=[piece],
                           texte=f"message « {fiche['sujet']} » joint à ce "
                                 f"message")

    def _envoyer(self, brut_a: str, sujet: str, corps: str) -> ct.Resultat:
        a, refus = _destinataires(brut_a)
        if refus:
            # REJUGÉ ICI AUSSI : `evaluer()` a pu être court-circuité par un
            # appelant qui ne l'implémente pas, et c'est la seule chose entre
            # le modèle et un envoi à une adresse qui n'existe pas.
            return ct.Resultat.refus(refus)
        transport = str(self.hote.reglage("transport", "imap") or "imap")
        adresse = str(self.hote.reglage("adresse", "") or "").strip()
        sujet = sujet or "(sans objet)"
        if transport == "graph":
            reference = bt.Graph(self._secret(
                "jeton_graph",
                "Un jeton d'accès Microsoft Graph, pour ENVOYER ce message."
            )).envoyer(a, sujet, corps)
        else:
            reference = bt.envoyer_smtp(
                str(self.hote.reglage("serveur_envoi", "") or "").strip(),
                int(self.hote.reglage("port_envoi", 587) or 587),
                adresse,
                self._secret("mot_de_passe",
                             f"Le mot de passe de « {adresse} », pour ENVOYER "
                             f"ce message."),
                a, sujet, corps)
        # ON DIT À QUI, ET C'EST LE COMPTE RENDU QUI COMPTE LE PLUS DU MOD.
        # « envoyé » tout court laisserait le modèle — et l'utilisateur qui lit
        # le fil — sans moyen de vérifier que c'est bien parti là où il fallait.
        logger.info("📧 courriel envoyé à %s — objet « %s »", ", ".join(a),
                    sujet)
        return ct.Resultat(
            ok=True,
            texte=(f"courriel envoyé à {', '.join(a)} — objet « {sujet} », "
                   f"{len(corps)} caractères · {reference}"))

    # =====================================================================
    # Le cycle de vie
    # =====================================================================
    def demarrer(self) -> tuple[bool, str]:
        """**On ne se connecte pas ici.**

        Se connecter au démarrage demanderait le mot de passe à l'ouverture de
        chaque session, pour un service dont on ne se servira peut-être pas —
        et la question tomberait pendant le chargement des moteurs, au moment
        où l'utilisateur regarde ailleurs.
        """
        transport = str(self.hote.reglage("transport", "imap") or "imap")
        return True, f"courriel prêt — transport « {transport} »"

    def etat(self) -> dict:
        return {"transport": self.hote.reglage("transport", "imap"),
                "adresse": self.hote.reglage("adresse", "") or "—"}


__all__ = ["Mod"]
