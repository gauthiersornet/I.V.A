"""
Test d'appel à Microsoft 365 Copilot via Microsoft Graph.

Auth ROPC avec le client_id du tenant CHU (le même que celui utilisé par
RPA_DRH_reinit_motdepasse.py). On lit d'abord les variables d'environnement
COURRIEL_TENANT / COURRIEL_CLIENT_ID / COURRIEL_AGIRH_RPW_ADR / COURRIEL_AGIRH_RPW_PW,
puis on demande à l'utilisateur ce qui manque.

Résultats attendus (cf. agent_workspace/copilot-graph-acces.md) :
    - /me  → 200 (auth Graph standard fonctionne)
    - /copilot/...  → 403/400 probable si l'app CHU n'a pas le scope Copilot
      consenti. C'est précisément le diagnostic recherché.
"""

import getpass
import json
import os
import sys

import requests


DEFAULT_TENANT = "chu-orleans.fr"
DEFAULT_CLIENT_ID = "d3590ed6-52b3-4102-aeff-aad2292ab01c"  # client public Outlook (cf. systemd robot)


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

    return tenant, client_id, email, password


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
    body = r.json()
    granted = body.get("scope", scope)
    print(f"✅ Token obtenu. Scopes accordés : {granted}")
    if "Copilot" not in granted and "AiEnterpriseInteraction" not in granted:
        print("⚠️  Aucun scope Copilot dans le token → les appels /copilot vont "
              "probablement renvoyer 403. C'est le diagnostic attendu.")
    return body["access_token"]


def call_graph(token, method, path, *, payload=None, preview=2000):
    url = f"https://graph.microsoft.com{path}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    r = requests.request(method, url, headers=headers, json=payload)
    print(f"\n--- {method} {path}  →  HTTP {r.status_code} ---")
    try:
        body = json.dumps(r.json(), indent=2, ensure_ascii=False)
    except Exception:
        body = r.text
    print(body[:preview] + ("…" if len(body) > preview else ""))
    return r


def main():
    tenant, client_id, email, password = prompt_credentials()

    print("\n=== 1. Authentification (scope .default) ===")
    token = get_token(tenant, client_id, email, password)
    if not token:
        sys.exit(1)

    print("\n=== 2. Sanity check Graph standard : /v1.0/me ===")
    me = call_graph(token, "GET", "/v1.0/me")
    if me.status_code != 200:
        sys.exit("Auth OK mais /me refusé → on arrête là.")
    user_id = me.json().get("id")
    print(f"\n→ user id : {user_id}")

    print("\n=== 3. Endpoint racine /v1.0/copilot (cartographie) ===")
    call_graph(token, "GET", "/v1.0/copilot")

    print("\n=== 4. Retrieval V1 — dataSource SharePoint (témoin, devrait 403) ===")
    call_graph(
        token, "POST", "/v1.0/copilot/retrieval",
        payload={
            "queryString": "Présente-toi en une phrase.",
            "dataSource": "sharePoint",
            "resourceMetadata": ["title", "author"],
            "maximumNumberOfResults": 5,
        },
    )

    print("\n=== 5. Retrieval V1 — dataSource externalItems ===")
    call_graph(
        token, "POST", "/v1.0/copilot/retrieval",
        payload={
            "queryString": "Présente-toi en une phrase.",
            "dataSource": "externalItems",
            "maximumNumberOfResults": 5,
        },
    )

    print("\n=== 6. Retrieval V1 — sans dataSource (laisse défaut) ===")
    call_graph(
        token, "POST", "/v1.0/copilot/retrieval",
        payload={
            "queryString": "Présente-toi en une phrase.",
            "maximumNumberOfResults": 5,
        },
    )

    print("\n=== 7. /v1.0/copilot/users/{id} (sondage de la sous-ressource) ===")
    call_graph(token, "GET", f"/v1.0/copilot/users/{user_id}")

    print("\n=== 8. /v1.0/copilot/users/{id}/interactionHistory (V1, délégué) ===")
    call_graph(token, "GET", f"/v1.0/copilot/users/{user_id}/interactionHistory")

    print("\nFin du test. Interprétation :")
    print("  - 200/201            → ça marche.")
    print("  - 403 + nom de scope → permission manquante sur le client Outlook public.")
    print("  - 400 BadRequest     → endpoint OK, payload à ajuster (dataSource invalide…).")
    print("  - 412 PreconditionFailed → réservé à un APP token (pas ROPC).")
    print("  - 404                → ce chemin/version n'existe pas (ou pas pour le délégué).")


if __name__ == "__main__":
    main()
