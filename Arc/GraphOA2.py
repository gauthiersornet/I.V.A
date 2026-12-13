#Module Courriel.GraphOA2 version 20251128-01
import requests
import re

# === CONFIGURATION ===
#TENANT = "chu-orleans.fr"
#CLIENT_ID = "d3590ed6-52b3-4102-aeff-aad2292ab01c"  # Client public Outlook
#EMAIL = "courriel@chu-orleans.fr"

class GraphMailClient:
    def __init__(self, TENANT, CLIENT_ID, EMAIL, PASSWORD, logger = None):
        self.TENANT = TENANT
        self.CLIENT_ID = CLIENT_ID
        self.EMAIL = EMAIL
        self.PASSWORD = PASSWORD
        self.token = None
        self.logger = logger
        self.headers = {}
    
    def _authentifier(self):
        """Obtenir un token via ROPC"""
        url = f"https://login.microsoftonline.com/{self.TENANT}/oauth2/v2.0/token"
        data = {
            "grant_type": "password",
            "client_id": self.CLIENT_ID,
            "scope": "https://graph.microsoft.com/.default",
            "username": self.EMAIL,
            "password": self.PASSWORD
        }
        r = requests.post(url, data=data)
        if r.status_code == 200:
            self.token = r.json()["access_token"]
            self.headers = {"Authorization": f"Bearer {self.token}"}
            self._logger_information("✅ Authentification réussie")
        else:
            raise Exception(f"Auth failed: {r.json()}")
        
    def _logger_information(self, obj):
        if self.logger is not None:
            self.logger.info(str(obj))
        else:
            print("Information : " + str(obj))

    def _logger_attention(self, obj):
        if self.logger is not None:
            self.logger.warning(str(obj))
        else:
            print("Attention : " + str(obj))

    def _logger_erreur(self, obj):
        if self.logger is not None:
            self.logger.error(str(obj))
        else:
            print("Erreur : " + str(obj))
        
    def verifier_token(self):
        if self.headers is None or not("Authorization" in self.headers):
            try:
                self._authentifier()
                return True
            except Exception as ex:
                self._logger_erreur(ex)
                return False
        else:
            return True
        
    def effacer_token(self):
        self.headers = {}
    
    def obtenir_reception_stats(self):
        """Statistiques de la boîte de réception"""
        for _ in range(2):
            if self.verifier_token():
                try:
                    r = requests.get(
                        "https://graph.microsoft.com/v1.0/me/mailFolders/inbox",
                        headers=self.headers
                    )

                    if r.status_code == 401:
                        self._logger_attention("Token expiré, renouvellement...")
                        self.effacer_token()
                    else:
                        data = r.json()
                        return {
                            "total": data.get("totalItemCount", 0),
                            "unread": data.get("unreadItemCount", 0)
                        }
                except Exception as ex:
                    self._logger_erreur(ex)
                    self.effacer_token()
            else:
                return None
        return None
    
    def lister_courriels(self, repertoire = None, top=10, unread_only=False, select="id,subject,from,receivedDateTime,isRead,hasAttachments"):
        """Lister les derniers emails"""
        for _ in range(2):
            if self.verifier_token():
                try:
                    params = {
                        "$orderby": "receivedDateTime desc",
                        "$select": select
                    }
                    if top > 0:
                        params["$top"] = top
                    if unread_only:
                        params["$filter"] = "isRead eq false"

                    if repertoire is None:
                        url = "https://graph.microsoft.com/v1.0/me/messages"
                    elif repertoire in ['inbox','sentitems','drafts','deleteditems','junkemail']:
                        url = f"https://graph.microsoft.com/v1.0/me/mailFolders/{repertoire}/messages"
                    else:
                        url = "https://graph.microsoft.com/v1.0/me/mailFolders"
                        params["$filter"] = f"displayName eq '{repertoire}'"
                    
                    r = requests.get(url, headers=self.headers, params=params)
                    if r.status_code == 401:
                        self._logger_attention("Token expiré, renouvellement...")
                        self.effacer_token()
                    else:
                        return r.json().get("value", [])
                except Exception as ex:
                    self._logger_erreur(ex)
                    self.effacer_token()
            else:
                return None
        return None
    
    def obtenir_courriel(self, message_id, select="subject,from,receivedDateTime,attachments"):
        """Lire le contenu complet d'un email"""
        for _ in range(2):
            if self.verifier_token():
                try:
                    url = f"https://graph.microsoft.com/v1.0/me/messages/{message_id}"
                    params = {"$select": select}
                    r = requests.get(url, headers=self.headers, params=params)
                    if r.status_code == 401:
                        self._logger_attention("Token expiré, renouvellement...")
                        self.effacer_token()
                    else:
                        return r.json()
                except Exception as ex:
                    self._logger_erreur(ex)
                    self.effacer_token()
            else:
                return None
        return None
    
    def marquer_comme_lu(self, message):
        if isinstance(message, dict):
            if "id" in message:
                message_id = message["id"]
            else:
                return False
        else:
            message_id = message
        """Marquer un email comme lu"""
        for _ in range(2):
            if self.verifier_token():
                try:
                    url = f"https://graph.microsoft.com/v1.0/me/messages/{message_id}"
                    r = requests.patch(url, headers=self.headers, json={"isRead": True})
                    if r.status_code == 401:
                        self._logger_attention("Token expiré, renouvellement...")
                        self.effacer_token()
                    else:
                        return r.status_code == 200
                except Exception as ex:
                    self._logger_erreur(ex)
                    self.effacer_token()
            else:
                return False
        return False
    
    def envoyer_courriel(self, to, subject, body, html=False):
        """Envoyer un email"""
        for _ in range(2):
            if self.verifier_token():
                try:
                    url = "https://graph.microsoft.com/v1.0/me/sendMail"
                    payload = {
                        "message": {
                            "subject": subject,
                            "body": {
                                "contentType": "HTML" if html else "Text",
                                "content": body
                            },
                            "toRecipients": [{"emailAddress": {"address": to}}]
                        }
                    }
                    r = requests.post(url, headers=self.headers, json=payload)
                    if r.status_code == 401:
                        self._logger_attention("Token expiré, renouvellement...")
                        self.effacer_token()
                    else:
                        return r.status_code == 202
                except Exception as ex:
                    self._logger_erreur(ex)
                    self.effacer_token()
            else:
                return None
        return None
    
    def obtenir_attachments(self, message):
        if isinstance(message, dict):
            if "id" in message:
                message_id = message["id"]
            else:
                return False
        else:
            message_id = message
        """Récupérer les pièces jointes"""
        for _ in range(2):
            if self.verifier_token():
                try:
                    url = f"https://graph.microsoft.com/v1.0/me/messages/{message_id}/attachments"
                    r = requests.get(url, headers=self.headers)
                    if r.status_code == 401:
                        self._logger_attention("Token expiré, renouvellement...")
                        self.effacer_token()
                    else:
                        return r.json().get("value", [])
                except Exception as ex:
                    self._logger_erreur(ex)
                    self.effacer_token()
            else:
                return None
        return None
    
    def telecharger_attachment(self, message, attachment_id):
        if isinstance(message, dict):
            if "id" in message:
                message_id = message["id"]
            else:
                return False
        else:
            message_id = message
        """Télécharger une pièce jointe (retourne bytes)"""
        for _ in range(2):
            if self.verifier_token():
                try:
                    url = f"https://graph.microsoft.com/v1.0/me/messages/{message_id}/attachments/{attachment_id}"
                    r = requests.get(url, headers=self.headers)
                    if r.status_code == 401:
                        self._logger_attention("Token expiré, renouvellement...")
                        self.effacer_token()
                    else:
                        data = r.json()
                        if "contentBytes" in data:
                            import base64
                            return base64.b64decode(data["contentBytes"])
                        return None
                except Exception as ex:
                    self._logger_erreur(ex)
                    self.effacer_token()
            else:
                return None
        return None
    
def obtenir_identifiant(courriel):
    return courriel.get("id", -1)
    
def obtenir_emetteur(courriel):
    return courriel.get("from", {}).get("emailAddress", {}).get("address", "?")

def obtenir_sujet(courriel):
    return courriel.get("subject", "(sans sujet)")

def obtenir_corps(courriel):
    return courriel.get("body", {}).get("content", "")

def html_to_text(html):
    """Extrait le texte brut du HTML"""
    # Supprimer les balises style et leur contenu
    text = re.sub(r'<style[^>]*>.*?</style>', '', html, flags=re.DOTALL | re.IGNORECASE)
    # Supprimer les balises head
    text = re.sub(r'<head[^>]*>.*?</head>', '', text, flags=re.DOTALL | re.IGNORECASE)
    # Supprimer toutes les balises HTML
    text = re.sub(r'<[^>]+>', '', text)
    # Décoder les entités HTML
    text = text.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    # Nettoyer les espaces
    text = re.sub(r'\s+', ' ', text).strip()
    return text

def a_attachement(courriel):
    return True if courriel.get("hasAttachments") else False

def obtenir_info_transfere(courriel):
    """
    Extrait l'expéditeur original d'un email (niveau 1).
    Gère : redirection serveur, règle transfert, forward manuel.
    
    Retourne:
        {
            "original_sender": "marie.martin@chu-orleans.fr",
            "direct_sender": "jean.dupont@chu-orleans.fr",
            "is_forwarded": True,
            "forward_type": "manual" | "rule_redirect" | "rule_forward" | None,
            "confidence": "high" | "medium" | "low"
        }
    """ 
    subject = obtenir_sujet(courriel)
    direct_sender = courriel.get("from", {}).get("emailAddress", {}).get("address", "").lower()
    headers = {h["name"]: h["value"] for h in courriel.get("internetMessageHeaders", [])}
    body = obtenir_corps(courriel)
    
    result = {
        "original_sender": direct_sender,
        "direct_sender": direct_sender,
        "is_forwarded": False,
        "forward_type": None,
        "confidence": "high"
    }
    
    # === 1. REDIRECTION SERVEUR (headers préservés) ===
    redirect_headers = [
        "X-MS-Exchange-Organization-OriginalSender",
        "X-Original-Sender",
        "Resent-From",
        "X-OriginalFrom"
    ]
    
    for header_name in redirect_headers:
        if header_name in headers:
            original = _extract_email_from_string(headers[header_name])
            if original and original != direct_sender:
                result["original_sender"] = original
                result["is_forwarded"] = True
                result["forward_type"] = "rule_redirect"
                result["confidence"] = "high"
                return result
    
    # === 2. DÉTECTION FORWARD PAR SUJET ===
    forward_prefixes = ["fw:", "fwd:", "tr:", "trans:", "wg:"]  # wg: = allemand
    is_subject_forward = any(subject.lower().strip().startswith(p) for p in forward_prefixes)
    
    if not is_subject_forward:
        # Pas un forward apparent, retourner l'expéditeur direct
        return result
    
    # === 3. FORWARD MANUEL : PARSER LE CORPS ===
    result["is_forwarded"] = True
    result["forward_type"] = "manual"
    
    # Patterns ordonnés du plus fiable au moins fiable
    patterns = [
        # Outlook FR : "De : Prénom Nom <email@domain.fr>"
        (r"(?:De|From)\s*:\s*[^<\n]*<([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)>", "high"),
        
        # Outlook FR : "De : email@domain.fr"
        (r"(?:De|From)\s*:\s*([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)", "high"),
        
        # "Envoyé par : ..." ou "Sent by: ..."
        (r"(?:Envoyé par|Sent by|Expéditeur)\s*:\s*[^<\n]*<([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)>", "medium"),
        (r"(?:Envoyé par|Sent by|Expéditeur)\s*:\s*([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)", "medium"),
        
        # Bloc Outlook : "________________________________\nDe : ..."
        (r"_{5,}\s*(?:De|From)\s*:\s*[^<\n]*<([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)>", "high"),
        
        # Format HTML Outlook (dans les attributs ou texte)
        (r'mailto:([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)', "medium"),
    ]
    
    for pattern, confidence in patterns:
        match = re.search(pattern, body, re.IGNORECASE)
        if match:
            found_email = match.group(1).lower()
            # Exclure la boîte de réception et l'expéditeur direct
            excluded = [direct_sender, "support.eplanning@chu-orleans.fr"]
            if found_email not in excluded:
                result["original_sender"] = found_email
                result["confidence"] = confidence
                return result
    
    # === 4. FALLBACK : Premier email CHU trouvé dans le corps ===
    fallback = re.search(r'([a-zA-Z0-9_.+-]+@chu-orleans\.fr)', body, re.IGNORECASE)
    if fallback:
        found_email = fallback.group(1).lower()
        excluded = [direct_sender, "support.eplanning@chu-orleans.fr"]
        if found_email not in excluded:
            result["original_sender"] = found_email
            result["confidence"] = "low"
            return result
    
    # Rien trouvé, on garde l'expéditeur direct
    result["confidence"] = "low"
    return result

def _extract_email_from_string(text):
    """Extrait une adresse email d'une chaîne"""
    match = re.search(r'([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)', text)
    return match.group(1).lower() if match else None

# === UTILISATION ===
#if __name__ == "__main__":
#    client = GraphMailClient("chu-orleans.fr", "d3590ed6-52b3-4102-aeff-aad2292ab01c", "courriel@chr-orleans.fr", 'lemotdepasse')
#    
#    # Stats
#    stats = client.obtenir_reception_stats()
#    print(f"📬 Inbox: {stats['total']} emails ({stats['unread']} non lus)")
#    
#    # Derniers emails
#    print("\n📧 Derniers emails:")
#    for email in client.lister_courriels('inbox', -1, True):
#        sender = email.get("from", {}).get("emailAddress", {}).get("address", "?")
#        subject = obtenir_sujet(email) #email.get("subject", "(sans sujet)")
#        is_read = "✅" if email.get("isRead") else "📬"
#        has_attach = "📎" if email.get("hasAttachments") else ""
#        print(f"  {is_read} {has_attach} {subject[:50]}")
#        print(f"      └─ de: {sender}")
#    
#    # Envoyer un email (décommenter pour tester)
#    client.envoyer_courriel("pnex0000@chu-orleans.fr", "Test", "Ceci est un test")