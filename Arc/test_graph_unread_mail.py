"""
Liste les courriels NON LUS de la boîte de réception via Microsoft Graph.

Auth ROPC + client_id PROPRE AU CHU (cf. RPA_DRH_reinit_motdepasse.py qui
utilise les mêmes variables d'environnement). Les valeurs manquantes sont
demandées au lancement (input + getpass).

Variables d'environnement lues si présentes (mêmes noms que le robot DRH) :
    COURRIEL_TENANT          (tenant Entra ID, ex: chu-orleans.fr ou GUID)
    COURRIEL_CLIENT_ID       (app enregistrée côté CHU avec scope Graph)
    COURRIEL_AGIRH_RPW_ADR   (adresse mail du compte de service)
    COURRIEL_AGIRH_RPW_PW    (mot de passe du compte de service)
"""

import getpass
import json
import os
import sys
from datetime import datetime

import requests

DEFAULT_TENANT = "chu-orleans.fr"
DEFAULT_CLIENT_ID = "d3590ed6-52b3-4102-aeff-aad2292ab01c"  # client public Outlook (cf. systemd robot)
DEFAULT_TOP = 20


def prompt_credentials():
    print("=== Credentials Microsoft 365 (Entrée = valeur entre crochets) ===")

    env_tenant = os.getenv("COURRIEL_TENANT", DEFAULT_TENANT)
    env_client = os.getenv("COURRIEL_CLIENT_ID", DEFAULT_CLIENT_ID)
    env_email = os.getenv("COURRIEL_AGIRH_RPW_ADR", "")

    tenant = input(f"Tenant [{env_tenant}] : ").strip() or env_tenant
    client_id = input(f"Client ID [{env_client}] : ").strip() or env_client
    email = input(f"Email [{env_email or 'requis'}] : ").strip() or env_email
    if not email:
        sys.exit("Email requis.")

    password = getpass.getpass("Mot de passe : ")
    if not password:
        sys.exit("Mot de passe requis.")

    top_raw = input(f"Nombre max de courriels [{DEFAULT_TOP}, -1 = tous] : ").strip()
    try:
        top = int(top_raw) if top_raw else DEFAULT_TOP
    except ValueError:
        top = DEFAULT_TOP

    return tenant, client_id, email, password, top


def get_token(tenant, client_id, email, password,
              scope="https://graph.microsoft.com/.default"):
    url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
    data = {
        "grant_type": "password",
        "client_id": client_id,
        "scope": scope,
        "username": email,
        "password": password,
    }
    r = requests.post(url, data=data)
    if r.status_code != 200:
        print(f"❌ Auth refusée ({r.status_code}) :")
        try:
            print(json.dumps(r.json(), indent=2, ensure_ascii=False))
        except Exception:
            print(r.text)
        return None
    print("✅ Token obtenu.")
    return r.json()["access_token"]


def format_date(iso_str):
    if not iso_str:
        return "?"
    try:
        return datetime.fromisoformat(iso_str.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return iso_str


def lister_non_lus(token, top):
    """GET /me/mailFolders/inbox/messages?$filter=isRead eq false (top<=0 → pas de limite)."""
    url = "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages"
    params = {
        "$filter": "isRead eq false",
        "$orderby": "receivedDateTime desc",
        "$select": "id,subject,from,receivedDateTime,hasAttachments,bodyPreview",
    }
    if top and top > 0:
        params["$top"] = top
    headers = {"Authorization": f"Bearer {token}"}
    r = requests.get(url, headers=headers, params=params)
    if r.status_code != 200:
        print(f"❌ Graph a refusé ({r.status_code}) :")
        try:
            print(json.dumps(r.json(), indent=2, ensure_ascii=False))
        except Exception:
            print(r.text)
        return None
    return r.json().get("value", [])


def main():
    tenant, client_id, email, password, top = prompt_credentials()

    print("\n=== Authentification ===")
    token = get_token(tenant, client_id, email, password)
    if not token:
        sys.exit(1)

    print(f"\n=== Courriels non lus (inbox, top {top if top > 0 else 'illimité'}) ===")
    messages = lister_non_lus(token, top)
    if messages is None:
        sys.exit(1)
    if not messages:
        print("📭 Aucun courriel non lu.")
        return

    print(f"📬 {len(messages)} courriel(s) non lu(s) :\n")
    for i, m in enumerate(messages, 1):
        sender = m.get("from", {}).get("emailAddress", {})
        sender_name = sender.get("name", "?")
        sender_addr = sender.get("address", "?")
        subject = m.get("subject", "(sans sujet)")
        date = format_date(m.get("receivedDateTime"))
        attach = " 📎" if m.get("hasAttachments") else ""
        preview = (m.get("bodyPreview") or "").strip().replace("\n", " ")[:120]

        print(f"{i:>3}. [{date}]{attach} {subject}")
        print(f"     de : {sender_name} <{sender_addr}>")
        if preview:
            tail = "…" if len(preview) == 120 else ""
            print(f"     → {preview}{tail}")
        print()


if __name__ == "__main__":
    main()
