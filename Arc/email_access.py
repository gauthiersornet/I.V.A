#!/usr/bin/env python3
"""
Accès COURRIEL en LECTURE (Microsoft Graph) — pour l'agent vocal.

Réutilise le flux ROPC déjà éprouvé (cf. GraphOA2 / RPA_DRH) : login + mot de
passe → token Graph → lecture de la boîte de réception. LECTURE SEULE pour le
moment (lister / lire ; pas d'envoi ni de suppression).

Sécurité : les identifiants sont demandés au lancement ou lus dans les variables
d'environnement (COURRIEL_TENANT / COURRIEL_CLIENT_ID / …). Rien n'est stocké.
"""

import logging
from typing import List, Optional

import requests

logger = logging.getLogger("email_access")

DEFAULT_TENANT = "chu-orleans.fr"
DEFAULT_CLIENT_ID = "d3590ed6-52b3-4102-aeff-aad2292ab01c"  # client public Outlook


class EmailReader:
    """Client Graph minimal, LECTURE SEULE de la boîte de réception."""

    def __init__(self, tenant: str, client_id: str, email: str, password: str):
        self.tenant = tenant
        self.client_id = client_id
        self.email = email
        self._password = password
        self._headers = {}
        self.connected = False

    def connect(self) -> bool:
        url = f"https://login.microsoftonline.com/{self.tenant}/oauth2/v2.0/token"
        data = {
            "grant_type": "password",
            "client_id": self.client_id,
            "scope": "https://graph.microsoft.com/.default",
            "username": self.email,
            "password": self._password,
        }
        try:
            r = requests.post(url, data=data, timeout=30)
        except Exception as e:
            logger.error(f"Courriel : connexion réseau échouée ({e}).")
            return False
        if r.status_code != 200:
            logger.warning(f"Courriel : authentification refusée ({r.status_code}).")
            return False
        self._headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        self._password = None            # on ne garde pas le mot de passe en mémoire
        self.connected = True
        logger.info(f"✅ Courriel connecté ({self.email}).")
        return True

    def list_unread(self, top: int = 10) -> Optional[List[dict]]:
        """Derniers courriels NON LUS de la boîte de réception (lecture seule)."""
        return self._list(top, unread_only=True)

    def list_recent(self, top: int = 10) -> Optional[List[dict]]:
        return self._list(top, unread_only=False)

    def _list(self, top: int, unread_only: bool) -> Optional[List[dict]]:
        if not self.connected:
            return None
        params = {
            "$orderby": "receivedDateTime desc",
            "$top": top,
            "$select": "id,subject,from,receivedDateTime,isRead,bodyPreview",
        }
        if unread_only:
            params["$filter"] = "isRead eq false"
        try:
            r = requests.get(
                "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages",
                headers=self._headers, params=params, timeout=30)
        except Exception as e:
            logger.error(f"Courriel : lecture échouée ({e}).")
            return None
        if r.status_code != 200:
            logger.warning(f"Courriel : Graph a refusé ({r.status_code}).")
            return None
        out = []
        for m in r.json().get("value", []):
            snd = m.get("from", {}).get("emailAddress", {})
            out.append({
                "id": m.get("id"),
                "sujet": m.get("subject", "(sans sujet)"),
                "de": snd.get("name") or snd.get("address", "?"),
                "date": m.get("receivedDateTime", ""),
                "lu": m.get("isRead", False),
                "apercu": (m.get("bodyPreview") or "").strip().replace("\n", " ")[:200],
            })
        return out

    def read(self, message_id: str) -> Optional[str]:
        """Corps texte d'un courriel (lecture seule)."""
        if not self.connected:
            return None
        try:
            r = requests.get(
                f"https://graph.microsoft.com/v1.0/me/messages/{message_id}",
                headers=self._headers, params={"$select": "subject,from,body"},
                timeout=30)
            r.raise_for_status()
        except Exception as e:
            logger.error(f"Courriel : lecture du message échouée ({e}).")
            return None
        d = r.json()
        import re
        html = d.get("body", {}).get("content", "")
        text = re.sub(r"<style[^>]*>.*?</style>", "", html, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<[^>]+>", "", text)
        text = text.replace("&nbsp;", " ").replace("&amp;", "&")
        return re.sub(r"\s+", " ", text).strip()


def from_env_or_prompt(interactive: bool = True) -> Optional["EmailReader"]:
    """Construit un EmailReader depuis les variables d'env, complète en interactif."""
    import os
    tenant = os.getenv("COURRIEL_TENANT", DEFAULT_TENANT)
    client = os.getenv("COURRIEL_CLIENT_ID", DEFAULT_CLIENT_ID)
    email = os.getenv("COURRIEL_ADR") or os.getenv("COURRIEL_AGIRH_RPW_ADR", "")
    pwd = os.getenv("COURRIEL_PW") or os.getenv("COURRIEL_AGIRH_RPW_PW", "")
    if interactive:
        import getpass
        if not email:
            email = input("Email : ").strip()
        if not pwd:
            pwd = getpass.getpass("Mot de passe : ")
    if not (email and pwd):
        logger.warning("Courriel : identifiants manquants.")
        return None
    reader = EmailReader(tenant, client, email, pwd)
    return reader if reader.connect() else None


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    r = from_env_or_prompt()
    if r:
        for m in (r.list_unread(5) or []):
            print(f"- [{m['date'][:16]}] {m['sujet']}  — de {m['de']}")
