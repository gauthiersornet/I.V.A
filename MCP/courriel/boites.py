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
"""Les trois façons d'atteindre une boîte — IMAP, POP3, Microsoft Graph.

Une seule interface, trois transports. Ils ne savent pas les mêmes choses, et
le dire ici évite de le redécouvrir en séance :

    IMAP   lire, chercher, plusieurs dossiers. C'est le transport complet.
    POP3   lire les derniers messages, et RIEN d'autre — pas de dossier, pas
           de recherche, pas d'identifiant stable d'un jour sur l'autre.
    Graph  lire et ENVOYER, sur un jeton d'accès. Pas de mot de passe.

**Aucun d'eux ne supprime, ne déplace ni ne marque quoi que ce soit.** Ce n'est
pas un oubli : effacer un courriel est irréversible et invisible — la boîte se
vide sans que rien à l'écran ne le montre —, et le § 3.1 range la destruction
dans la classe qu'aucun réglage n'ouvre en confort. Un agent lit et écrit ; il
n'élague pas.

L'ENVOI N'EXISTE QUE PAR SMTP ET GRAPH. POP3 ne sait pas envoyer, et c'est la
raison pour laquelle une boîte réglée en POP3 déclare quand même un serveur
SMTP : les deux protocoles n'ont jamais fait qu'une moitié du travail chacun.
"""

from __future__ import annotations

import email
import email.header
import email.utils
import imaplib
import poplib
import re
import smtplib
from email.message import EmailMessage
from typing import Optional

# Une borne de lecture. Un courriel avec une pièce jointe de dix mégaoctets
# encodée en base64 arriverait entier dans le corps sans elle, et noierait le
# tour aussi sûrement qu'une page web entière.
BORNE_CORPS = 40000

# Le nombre de messages qu'on accepte de relever d'un coup. Au-delà, ce n'est
# plus une consultation, c'est un aspirateur — et le sas devrait trancher sur
# cent aperçus d'affilée, ce que personne ne lit.
BORNE_RECENTS = 25

_BALISES = re.compile(r"<[^>]+>")
_ESPACES = re.compile(r"[ \t]*\n[ \t]*")


class BoiteIndisponible(Exception):
    """La boîte ne répond pas, ou refuse. **Ce n'est pas un refus de l'humain**
    (invariant 9) : l'appelant le traduit en panne, pas en décision."""


def _mot(valeur) -> str:
    """Décode un en-tête MIME — « =?utf-8?B?…?= » — en texte lisible.

    Sans ça, l'expéditeur s'affiche encodé dans l'aperçu que l'utilisateur doit
    approuver, et approuver ce qu'on ne comprend pas n'est pas approuver.
    """
    if not valeur:
        return ""
    morceaux = []
    for texte, code in email.header.decode_header(str(valeur)):
        if isinstance(texte, bytes):
            try:
                morceaux.append(texte.decode(code or "utf-8", "replace"))
            except (LookupError, UnicodeDecodeError):
                morceaux.append(texte.decode("utf-8", "replace"))
        else:
            morceaux.append(texte)
    return " ".join(m.strip() for m in morceaux if m).strip()


def _sans_balises(html: str) -> str:
    """Le texte d'un courriel qui n'existe qu'en HTML. **Approximatif, et
    assumé** : on n'ajoute pas une dépendance d'analyse HTML pour retirer des
    chevrons. Ce qui compte est que le modèle lise des phrases plutôt que du
    balisage — la mise en forme, elle, ne porte pas le sens d'un courriel."""
    texte = re.sub(r"(?is)<(script|style).*?</\1>", " ", html or "")
    texte = _BALISES.sub(" ", texte)
    for brut, net in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"),
                      ("&gt;", ">"), ("&quot;", '"'), ("&#39;", "'")):
        texte = texte.replace(brut, net)
    return _ESPACES.sub("\n", re.sub(r"[ \t]{2,}", " ", texte)).strip()


def _corps(message) -> str:
    """Le texte d'un message MIME. **`text/plain` d'abord, toujours.**

    Le HTML n'est le repli que lorsqu'il n'y a rien d'autre : préférer le HTML
    ferait lire au modèle des styles et des tableaux de mise en page là où
    l'expéditeur a écrit trois phrases.
    """
    if not message.is_multipart():
        charge = message.get_payload(decode=True) or b""
        texte = charge.decode(message.get_content_charset() or "utf-8",
                              "replace")
        return (_sans_balises(texte)
                if message.get_content_type() == "text/html" else texte)
    brut, replis = "", ""
    for part in message.walk():
        if part.get_content_maintype() == "multipart":
            continue
        if part.get_filename():
            continue                      # une pièce jointe n'est pas le corps
        charge = part.get_payload(decode=True) or b""
        texte = charge.decode(part.get_content_charset() or "utf-8", "replace")
        if part.get_content_type() == "text/plain" and not brut:
            brut = texte
        elif part.get_content_type() == "text/html" and not replis:
            replis = _sans_balises(texte)
    return brut or replis


def _fiche(message, ident: str) -> dict:
    return {
        "id": ident,
        "de": _mot(message.get("From")),
        "a": _mot(message.get("To")),
        "sujet": _mot(message.get("Subject")) or "(sans objet)",
        "date": _mot(message.get("Date")),
        "corps": _corps(message)[:BORNE_CORPS],
    }


# ============================================================================
# IMAP — le transport complet
# ============================================================================
class Imap:
    def __init__(self, serveur: str, port: int, adresse: str, secret: str,
                 dossier: str = "INBOX"):
        self.serveur, self.port = serveur, int(port or 993)
        self.adresse, self._secret = adresse, secret
        self.dossier = dossier or "INBOX"

    def _ouvrir(self):
        try:
            lien = imaplib.IMAP4_SSL(self.serveur, self.port, timeout=20)
            lien.login(self.adresse, self._secret)
            lien.select(self.dossier, readonly=True)
            return lien
        except Exception as e:                                # noqa: BLE001
            # LE MOT DE PASSE NE PARAÎT JAMAIS DANS LE MOTIF. `imaplib` met
            # volontiers la commande fautive dans son message, et `login` porte
            # le secret en clair.
            raise BoiteIndisponible(
                f"IMAP {self.serveur}:{self.port} — {type(e).__name__}") from None

    def recents(self, combien: int) -> list[dict]:
        lien = self._ouvrir()
        try:
            ok, donnees = lien.search(None, "ALL")
            if ok != "OK":
                raise BoiteIndisponible(f"la recherche a rendu « {ok} »")
            ids = (donnees[0] or b"").split()[-combien:]
            fiches = []
            for i in reversed(ids):
                ok, brut = lien.fetch(i, "(RFC822)")
                if ok != "OK" or not brut or not isinstance(brut[0], tuple):
                    continue
                fiches.append(_fiche(email.message_from_bytes(brut[0][1]),
                                     i.decode()))
            return fiches
        finally:
            try:
                lien.close()
                lien.logout()
            except Exception:                                 # noqa: BLE001
                pass

    def lire(self, ident: str) -> Optional[dict]:
        lien = self._ouvrir()
        try:
            ok, brut = lien.fetch(str(ident).encode(), "(RFC822)")
            if ok != "OK" or not brut or not isinstance(brut[0], tuple):
                return None
            return _fiche(email.message_from_bytes(brut[0][1]), str(ident))
        finally:
            try:
                lien.close()
                lien.logout()
            except Exception:                                 # noqa: BLE001
                pass


# ============================================================================
# POP3 — la moitié qui lit, et rien de plus
# ============================================================================
class Pop3:
    """**Ses identifiants sont des NUMÉROS DE SESSION, pas des références.**

    Le message n° 4 d'aujourd'hui n'est pas celui de demain : POP3 numérote
    dans l'ordre de la boîte au moment où l'on s'y connecte. Un modèle qui
    garde un identifiant d'un tour sur l'autre lira donc un autre courriel, et
    rien ne le lui dira. Le catalogue le prévient — c'est tout ce qu'on peut
    faire, le protocole n'offre pas mieux.
    """

    def __init__(self, serveur: str, port: int, adresse: str, secret: str):
        self.serveur, self.port = serveur, int(port or 995)
        self.adresse, self._secret = adresse, secret

    def _ouvrir(self):
        try:
            lien = poplib.POP3_SSL(self.serveur, self.port, timeout=20)
            lien.user(self.adresse)
            lien.pass_(self._secret)
            return lien
        except Exception as e:                                # noqa: BLE001
            raise BoiteIndisponible(
                f"POP3 {self.serveur}:{self.port} — {type(e).__name__}") from None

    def recents(self, combien: int) -> list[dict]:
        lien = self._ouvrir()
        try:
            total = len(lien.list()[1])
            fiches = []
            for n in range(total, max(0, total - combien), -1):
                brut = b"\n".join(lien.retr(n)[1])
                fiches.append(_fiche(email.message_from_bytes(brut), str(n)))
            return fiches
        finally:
            try:
                lien.quit()
            except Exception:                                 # noqa: BLE001
                pass

    def lire(self, ident: str) -> Optional[dict]:
        lien = self._ouvrir()
        try:
            brut = b"\n".join(lien.retr(int(ident))[1])
            return _fiche(email.message_from_bytes(brut), str(ident))
        except (ValueError, poplib.error_proto):
            return None
        finally:
            try:
                lien.quit()
            except Exception:                                 # noqa: BLE001
                pass


# ============================================================================
# SMTP — la moitié qui envoie
# ============================================================================
def envoyer_smtp(serveur: str, port: int, adresse: str, secret: str,
                 a: list[str], sujet: str, corps: str) -> str:
    message = EmailMessage()
    message["From"] = adresse
    message["To"] = ", ".join(a)
    message["Subject"] = sujet
    message["Date"] = email.utils.formatdate(localtime=True)
    message["Message-ID"] = email.utils.make_msgid()
    message.set_content(corps)
    port = int(port or 587)
    try:
        if port == 465:
            lien = smtplib.SMTP_SSL(serveur, port, timeout=30)
        else:
            lien = smtplib.SMTP(serveur, port, timeout=30)
            lien.starttls()
        with lien:
            lien.login(adresse, secret)
            lien.send_message(message)
    except Exception as e:                                    # noqa: BLE001
        raise BoiteIndisponible(
            f"SMTP {serveur}:{port} — {type(e).__name__}") from None
    return message["Message-ID"]


# ============================================================================
# Microsoft Graph — sur un JETON, jamais sur un mot de passe
# ============================================================================
class Graph:
    """Lire et envoyer par l'API Microsoft, avec un jeton d'accès.

    **Le jeton est fourni, il n'est pas obtenu ici.** Négocier un flux OAuth
    demanderait une inscription d'application dans le locataire, c'est-à-dire
    une décision d'administration que ce mod n'a pas à prendre à la place de
    qui que ce soit — et sur un poste d'établissement, encore moins. On
    accepte donc un jeton que l'utilisateur colle (Graph Explorer, `az account
    get-access-token`, ou une application déjà déclarée chez lui).

    La conséquence à dire franchement : **un jeton expire**, souvent en une
    heure. Le mod le redemande quand le service répond 401, plutôt que de
    rendre « échec » et de laisser chercher.
    """

    BASE = "https://graph.microsoft.com/v1.0"

    def __init__(self, jeton: str):
        self._jeton = jeton

    def _entetes(self) -> dict:
        return {"Authorization": f"Bearer {self._jeton}",
                "Content-Type": "application/json"}

    def _get(self, chemin: str, params: Optional[dict] = None):
        import requests
        try:
            r = requests.get(f"{self.BASE}{chemin}", headers=self._entetes(),
                             params=params or {}, timeout=30)
        except Exception as e:                                # noqa: BLE001
            raise BoiteIndisponible(f"Graph injoignable : {e}") from None
        if r.status_code == 401:
            raise BoiteIndisponible("le jeton Graph est expiré ou invalide")
        if r.status_code >= 400:
            raise BoiteIndisponible(f"Graph a rendu {r.status_code}")
        return r.json()

    @staticmethod
    def _fiche(m: dict) -> dict:
        corps = (m.get("body") or {})
        texte = corps.get("content") or ""
        if (corps.get("contentType") or "").lower() == "html":
            texte = _sans_balises(texte)
        exp = ((m.get("from") or {}).get("emailAddress") or {})
        return {
            "id": m.get("id", ""),
            "de": f"{exp.get('name', '')} <{exp.get('address', '')}>".strip(),
            "a": ", ".join(
                ((d.get("emailAddress") or {}).get("address") or "")
                for d in (m.get("toRecipients") or [])),
            "sujet": m.get("subject") or "(sans objet)",
            "date": m.get("receivedDateTime") or "",
            "corps": texte[:BORNE_CORPS],
        }

    def recents(self, combien: int) -> list[dict]:
        donnees = self._get("/me/messages",
                            {"$top": combien,
                             "$orderby": "receivedDateTime desc",
                             "$select": "id,subject,from,toRecipients,"
                                        "receivedDateTime,bodyPreview"})
        fiches = []
        for m in donnees.get("value", []):
            fiche = self._fiche(m)
            fiche["corps"] = m.get("bodyPreview") or ""
            fiches.append(fiche)
        return fiches

    def lire(self, ident: str) -> Optional[dict]:
        return self._fiche(self._get(f"/me/messages/{ident}"))

    def envoyer(self, a: list[str], sujet: str, corps: str) -> str:
        import requests
        charge = {"message": {
            "subject": sujet,
            "body": {"contentType": "Text", "content": corps},
            "toRecipients": [{"emailAddress": {"address": x}} for x in a]}}
        try:
            r = requests.post(f"{self.BASE}/me/sendMail",
                              headers=self._entetes(), json=charge, timeout=30)
        except Exception as e:                                # noqa: BLE001
            raise BoiteIndisponible(f"Graph injoignable : {e}") from None
        if r.status_code == 401:
            raise BoiteIndisponible("le jeton Graph est expiré ou invalide")
        if r.status_code >= 400:
            raise BoiteIndisponible(f"Graph a refusé l'envoi ({r.status_code})")
        return "(envoyé par Graph)"


__all__ = ["Imap", "Pop3", "Graph", "envoyer_smtp", "BoiteIndisponible",
           "BORNE_CORPS", "BORNE_RECENTS"]
