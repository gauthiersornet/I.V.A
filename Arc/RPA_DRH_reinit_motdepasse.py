import signal
import time
import sys
import os
import logging
import re

import pyperclip
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.by import By

#Module Vision.Capture version 20251017-01
from Modules.Vision import Capture as Vision
#Module Courriel.CourrielOutils version 20251117-01
from Modules.Courriel import CourrielOutils as Courriel
#Module Courriel.GraphOA2 version 20251128-01
from Modules.Courriel import GraphOA2
#Module WebRPA version 20251017-01
from Modules import WebRPA as WebRPA
#Module Outils version 20251017-01
from Modules import Outils as Outils

#Ouverture du navigateur firefox via robot Selenium
#Connexion à @GIRH
def lancement_AGIRH(URL_AGIRH, URL_AGIRH_ADMIN, LOGIN, PASSWORD, debugMode, logger = None):
    # Création du driver Firefox headless
    driver = WebRPA.create_firefox([1366, 768], logger = logger)
    
    if driver is None:
        if logger is not None:
            logger.info("Impossible de créer le driver Firefox")
        return driver
    
    try:
        # Navigation vers une page web
        if logger is not None:
            logger.info("Navigation vers @GIRH...")
        driver.get(URL_AGIRH)
        time.sleep(2)
        
        # Capture d'écran complète
        if debugMode :
            Vision.capture_screenshot(driver, "RPA_001_homepage.png", logger = logger)
        else:
            if logger is not None:
                logger.info("RPA_001_homepage")

        elmLogin = WebRPA.atd_elm_css_txt(driver, "#login", None, 30, 3, 1)
        if elmLogin is None:
            raise Exception("Impossible de trouver la mire de connexion @GIRH !")
        if logger is not None:
            logger.info("✓ Champ login trouvé")
        elmMotdepasse = WebRPA.atd_elm_css_txt(driver, "#motpas", None, 30, 3, 1)
        if elmMotdepasse is None:
            raise Exception("Erreur: Impossible de trouver la mire de connexion @GIRH !")
        if logger is not None:
            logger.info("✓ Champ mot de passe trouvé")
        elmBouton = WebRPA.atd_elm_css_txt(driver, ".groupeElement > table:nth-child(5) > tbody:nth-child(1) > tr:nth-child(4) > td:nth-child(1) > button:nth-child(1)", "Se connecter", 30, 3, 1)
        if elmBouton is None:
            raise Exception("Impossible de trouver la mire de connexion @GIRH !")
        if logger is not None:
            logger.info("✓ Bouton de connexion trouvé")

        pyperclip.copy(LOGIN)
        ActionChains(driver).move_to_element_with_offset(elmLogin, 0, 0).click().key_down(Keys.CONTROL).send_keys('a').send_keys('v').key_up(Keys.CONTROL).perform()
        if logger is not None:
            logger.info(f"✓ Login saisi: {LOGIN}")

        pyperclip.copy(PASSWORD)
        ActionChains(driver).move_to_element_with_offset(elmMotdepasse, 0, 0).click().key_down(Keys.CONTROL).send_keys('a').send_keys('v').key_up(Keys.CONTROL).perform()
        if logger is not None:
            logger.info(f"✓ Mot de passe saisi")

        ActionChains(driver).move_to_element_with_offset(elmBouton, 0, 0).click().perform()
        if logger is not None:
            logger.info(f"✓ Bonton de connexion cliqué")
        time.sleep(2)

        driver.get(URL_AGIRH_ADMIN)
        time.sleep(2)

        elmOngletMdpInit = WebRPA.atd_elm_css_txt(driver, ".ongletFerme > a:nth-child(1)", "Init.MdP", 30, 3, 1)
        if elmOngletMdpInit is not None:
            elmOngletMdpInit.click()
            if logger is not None:
                logger.info(f"✓ Onglet Init.MdP fermé cliqué")
            time.sleep(2)
        elif logger is not None:
            logger.warning(f"Onglet Init.MdP fermé non trouvé")

        elmOngletMdpInit = WebRPA.atd_elm_css_txt(driver, ".ongletOuvert", "Init.MdP", 30, 3, 1)
        if elmOngletMdpInit is None:
            raise Exception("Impossible d'ouvrir l'onglet d'init de mot de passe !")
        
        if logger is not None:
            logger.info(f"✓ Onglet Init.MdP ouvert trouvé")

    except Exception as e:
        if logger is not None:
            logger.error(f"Erreur lors de la tentative d'ouverture de l'application @GIRH : {e}")
        return driver

    return driver

def rechercher_utilisateur_init(driver, utilisateur, debugMode, logger = None):
    try:
        elmUtilisateur = WebRPA.atd_elm_css_txt(driver, "#f_login", None, 30, 3, 1)
        if elmUtilisateur is None:
            raise Exception("Impossible de trouver le champ utilisateur")
        
        pyperclip.copy(utilisateur)
        ActionChains(driver).move_to_element_with_offset(elmUtilisateur, 0, 0).click().key_down(Keys.CONTROL).send_keys('a').send_keys('v').key_up(Keys.CONTROL).perform()
        if logger is not None:
            logger.info(f"✓ Utilisateur saisi: {elmUtilisateur}")

        elmBtRechecher = WebRPA.atd_elm_css_txt(driver, "#b_search", None, 30, 3, 1)
        if elmBtRechecher is None:
            raise Exception("Impossible de trouver le bouton rechercher")
        
        elmBtRechecher.click()
        logger.info("✓ Bouton rechercher cliqué")
        time.sleep(3)
        
        return True
    except Exception as e:
        if logger is not None:
            logger.error(f"Erreur lors de la recherche d'un utilisateur : {e}")
    return False

def initialise_utilisateur(driver, utilisateur, delais = 30, debugMode = False, logger = None):
    try:
        if rechercher_utilisateur_init(driver, utilisateur, debugMode, logger):
            start_time = time.perf_counter()
            while (time.perf_counter() - start_time) < delais:
                elmLblUtilisateur = WebRPA.atd_elm_css_txt(driver, "td.donneeCentreN1:nth-child(1)", utilisateur, delais, 3, 1)
                if elmLblUtilisateur is not None:
                    lstElmBtInit = driver.find_elements(By.CSS_SELECTOR, "td.donneeCentreN1:nth-child(4) > input:nth-child(1)")
                    if len(lstElmBtInit) > 0:
                        if len(lstElmBtInit) == 1:
                            lstElmBtInit[0].click()
                            if logger is not None:
                                logger.info("ElmBtInit trouvé et cliqué")
                            time.sleep(1)
                            elmMsgBox = WebRPA.atd_elm_css_txt(driver, "#ui-dialog-title-dialog_init", "Initialisation du mot de passe", delais, 3, 1)
                            if elmMsgBox is not None:
                                lstElmBtOk = driver.find_elements(By.CSS_SELECTOR, "button.ui-button:nth-child(1) > span:nth-child(1)")
                                if lstElmBtOk is not None and len(lstElmBtOk)>0:
                                    elmBtOk = None
                                    for e in lstElmBtOk:
                                        if WebRPA.stripZero(e.text).upper() == "OUI":
                                            elmBtOk = e
                                            break
                                else:
                                    elmBtOk = None
                                if elmBtOk is not None:
                                    elmBtOk.click()
                                    if logger is not None:
                                        logger.info("ElmMsgBoxInitBtOui trouvé et cliqué")
                                    time.sleep(1)
                                    elmMsgBox = WebRPA.atd_elm_css_txt(driver, ".ui-dialog-content", "Le mot de passe de l'utilisateur " + utilisateur + " a été réinitialisé.", delais, 3, 1)
                                    if elmMsgBox is not None:
                                        lstElmBtOk = driver.find_elements(By.CSS_SELECTOR, ".ui-button-text")
                                        if lstElmBtOk is not None and len(lstElmBtOk)>0:
                                            elmBtOk = None
                                            for e in lstElmBtOk:
                                                if WebRPA.stripZero(e.text).upper() == "OK":
                                                    elmBtOk = e
                                                    break
                                        else:
                                            elmBtOk = None
                                        if elmBtOk is not None:
                                            elmBtOk.click()
                                            if logger is not None:
                                                logger.info("ElmMsgBoxOKInitBtOui trouvé et cliqué")
                                            else:
                                                if logger is not None:
                                                    logger.info("ElmMsgBoxOKInitBtOui NON trouvé")
                                                return False
                                    else:
                                        if logger is not None:
                                            logger.info("ElmMsgBoxOKInit NON trouvé")
                                        return False

                                    time.sleep(5)
                                    return True
                                else:
                                    if logger is not None:
                                        logger.info("ElmMsgBoxInitBtOui NON trouvé")
                                    return False
                            else:
                                if logger is not None:
                                    logger.info("ElmMsgBoxInit NON trouvé")
                                return False
                time.sleep(3)
            if logger is not None:
                logger.info("ElmBtInit NON trouvé")
            return False
        else:
            raise Exception("Recherche utilisateur impossible")
    except Exception as e:
        if logger is not None:
            logger.error(f"Erreur lors de la tentative d'initialisation de l'utilisateur : {e}")
    return False

def fermeture_driver(driver, logger = None):
    try:
        driver.quit()
        if logger is not None:
            logger.info("Driver fermé.")
        else:
            print("Driver fermé.")
        return True
    except Exception as ex:
        if logger is not None:
            logger.error('Problème lors de la fermeture du navigateur : ' + str(ex))
        else:
            print('Problème lors de la fermeture du navigateur : ' + str(ex))
        return False

def fermeture_Agire(driver, debugMode, logger = None):
    fermeturePropre2X = True

    try:
        if logger is not None:
            logger.info("Femeture de l'application")

        elmBoutonDeco = WebRPA.atd_elm_css_txt(driver, "#deconnexion", None, 30, 3, 1)
        if elmBoutonDeco is None:
            raise Exception("Impossible de trouver le bouton de déconnexion @GIRH !")
        
        if logger is not None:
            logger.info("✓ Bouton de déconnexion trouvé")

        ActionChains(driver).move_to_element_with_offset(elmBoutonDeco, 0, 0).click().perform()
        time.sleep(5)

    except Exception as ex:
        fermeturePropre2X = False
        if logger is not None:
            logger.error('Problème lors de la fermeture du navigateur : ' + str(ex))
        else:
            print('Problème lors de la fermeture du navigateur : ' + str(ex))
    finally:
        # Fermeture du driver
        fermeture_driver(driver)

    return fermeturePropre2X

#Vérifi que le courriel est la cible de notre robot et retourne ok si tout va bien, none si pas la cible et ko si erreur
def courriel_filtrerVerifier(msg, SrcDirect_RE, COURRIEL_ADR_DEMANDE_RE, logger = None):
    if msg is not None:
        subject = (GraphOA2.obtenir_sujet(msg) or '').strip()
        if subject is not None:
            msub = re.search(SrcDirect_RE[0], subject, re.IGNORECASE)
        else:
            msub = None
        if msub is not None:
            emetteur = GraphOA2.obtenir_emetteur(msg)
            if emetteur is not None and re.search(COURRIEL_ADR_DEMANDE_RE, emetteur, re.IGNORECASE):
                return "ok"
            else:
                logmsg = 'Courriel "' + subject + '" non légitime de "' + (emetteur or 'inconnu') + '"'
                if logger is not None:
                    logger.warning(logmsg)
                else:
                    print(logmsg)
                return "ko"
        else:
            return None
    else:
        return None

def courriel_extraire_meta(msg, SrcDirect_RE, COURRIEL_ADR_DEMANDE_RE, logger = None):
    if msg is not None:
        subject = (GraphOA2.obtenir_sujet(msg) or '').strip()
        corps = GraphOA2.html_to_text(GraphOA2.obtenir_corps(msg) or '')

        if subject is not None:
            msub = re.search(SrcDirect_RE[0], subject, re.IGNORECASE)
        else:
            msub = None

        if msub is not None:
            emetteur = GraphOA2.obtenir_emetteur(msg)

            if emetteur is not None and re.search(COURRIEL_ADR_DEMANDE_RE, emetteur, re.IGNORECASE):
                match = re.search(SrcDirect_RE[1], corps, re.IGNORECASE)
            else:
                logmsg = 'Courriel "' + subject + '" non légitime de "' + (emetteur or 'inconnu') + '"'
                if logger is not None:
                    logger.warning(logmsg)
                else:
                    print(logmsg)
                return (emetteur, emetteur, None, None, None)
        else:
            return None

        if match is not None:
            LOGIN = match.group(0).strip()
        else:
            LOGIN = None

        tranfere = GraphOA2.obtenir_info_transfere(msg)

        if tranfere["is_forwarded"]:
            origin = tranfere["original_sender"]
            exped = tranfere["direct_sender"]
        else:
            exped = tranfere["direct_sender"] or tranfere["original_sender"]
            origin = exped

        if LOGIN is not None:
            logmsg = 'Courriel "' + subject + '" reçu de "' + (exped or 'inconnu') + '" d\'origine "' + (origin or 'inconnu') + '" pour "' + (LOGIN or '') + '"'
            if logger is not None:
                logger.info(logmsg)
            else:
                print(logmsg)
            return (origin, exped, LOGIN, subject, corps)
        else:
            logmsg = 'Courriel mal formaté "' + subject + '" reçu de "' + (exped or 'inconnu') + '" d\'origine "' + (origin or 'inconnu') + '"'
            if logger is not None:
                logger.info(logmsg)
            else:
                print(logmsg)
            return (origin, exped, None, subject, corps)
    else:
        return None

URL_AGIRH = os.getenv('URL_AGIRH')
URL_AGIRH_ADMIN = os.getenv('URL_AGIRH_ADMIN')
LOGIN_AGIRH = os.getenv('COMPTE_AGIRH_RPW_ID') #identifiant + "@chr-orleans.fr"
PASSWORD_AGIRH = os.getenv('COMPTE_AGIRH_RPW_PW')
COURRIEL_AGIRH_ADR = os.getenv('COURRIEL_AGIRH_RPW_ADR')
COURRIEL_AGIRH_PW = os.getenv('COURRIEL_AGIRH_RPW_PW')

COURRIEL_ADR_DEMANDE_RE = os.getenv('COURRIEL_ADR_DEMANDE_RE')
COURRIEL_AGIRH_SRC_SUJET_RE = os.getenv('COURRIEL_AGIRH_SRC_SUJET_RE')
COURRIEL_AGIRH_SRC_CORPS_RE = os.getenv('COURRIEL_AGIRH_SRC_CORPS_RE')
#COURRIEL_AGIRH_SrcFormul_SUJET_RE = os.getenv('COURRIEL_AGIRH_SRC_FORMUL_SUJET_RE')
#COURRIEL_AGIRH_SrcFormul_CORPS_RE = os.getenv('COURRIEL_AGIRH_SRC_FORMUL_CORPS_RE')

COURRIEL_TENANT = os.getenv('COURRIEL_TENANT')
COURRIEL_CLIENT_ID = os.getenv('COURRIEL_CLIENT_ID')
COURRIEL_REPONSE_OK = Courriel.chargerCourriel('courriel_reponse_reinitok.txt')
COURRIEL_REPONSE_KO = Courriel.chargerCourriel('courriel_reponse_formatko.txt')

# Configuration logging pour systemd
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    stream=sys.stdout,  # Important !
    force=True
)

logger = logging.getLogger(__name__)

isRunning = True
def _signal_handler(signum, frame):
    global isRunning
    logger.info("Signal TERM reçu.")
    isRunning = False

def main():
    global isRunning

    if URL_AGIRH is None:
        logger.error("La variable d'environnement URL_AGIRH n'est pas définie !")
        return
    if URL_AGIRH_ADMIN is None:
        logger.error("La variable d'environnement URL_AGIRH_ADMIN n'est pas définie !")
        return
    if LOGIN_AGIRH is None:
        logger.error("La variable d'environnement COMPTE_AGIRH_RPW_ID n'est pas définie !")
        return
    if PASSWORD_AGIRH is None:
        logger.error("La variable d'environnement COMPTE_AGIRH_RPW_PW n'est pas définie !")
        return
    if COURRIEL_AGIRH_ADR is None:
        logger.error("La variable d'environnement COURRIEL_AGIRH_RPW_ADR n'est pas définie !")
        return
    if COURRIEL_AGIRH_PW is None:
        logger.error("La variable d'environnement COURRIEL_AGIRH_RPW_PW n'est pas définie !")
        return
    if COURRIEL_TENANT is None:
        logger.error("La variable d'environnement COURRIEL_TENANT n'est pas définie !")
        return
    if COURRIEL_CLIENT_ID is None:
        logger.error("La variable d'environnement COURRIEL_CLIENT_ID n'est pas définie !")
        return
    if COURRIEL_REPONSE_OK is None:
        logger.error("Le fichier courriel_reponse_reinitok.txt est inaccessible ou incorrecte")
        return
    if COURRIEL_REPONSE_KO is None:
        logger.error("Le fichier courriel_reponse_formatko.txt est inaccessible ou incorrecte")
        return
    
    if COURRIEL_ADR_DEMANDE_RE is None:
        logger.error("La variable d'environnement COURRIEL_ADR_DEMANDE_RE indéfinie")
        return
    
    if COURRIEL_AGIRH_SRC_SUJET_RE is None:
        logger.warning("La variable d'environnement COURRIEL_AGIRH_SRC_SUJET_RE indéfinie")
    if COURRIEL_AGIRH_SRC_CORPS_RE is None:
        logger.warning("La variable d'environnement COURRIEL_AGIRH_SRC_CORPS_RE indéfinie")
    #if COURRIEL_AGIRH_SrcFormul_SUJET_RE is None:
    #    logger.warning("La variable d'environnement COURRIEL_AGIRH_SRC_FORMUL_SUJET_RE indéfinie")
    #if COURRIEL_AGIRH_SrcFormul_CORPS_RE is None:
    #    logger.warning("La variable d'environnement COURRIEL_AGIRH_SRC_FORMUL_CORPS_RE indéfinie")

    #if (COURRIEL_AGIRH_SrcDirect_SUJET_RE is None or COURRIEL_AGIRH_SrcDirect_CORPS_RE is None)\
    #    and (COURRIEL_AGIRH_SrcFormul_SUJET_RE is None or COURRIEL_AGIRH_SrcFormul_CORPS_RE is None):
    #    logger.error("Aucune variable d'environnement COURRIEL_AGIRH_SRC_XXXX_SUJET/CORPS_RE définie")
    #    return

    if (COURRIEL_AGIRH_SRC_SUJET_RE is None or COURRIEL_AGIRH_SRC_CORPS_RE is None):
        logger.error("Aucune variable d'environnement COURRIEL_AGIRH_SRC_SUJET/CORPS_RE définie")
        return
    
    SrcDirect_RE = (COURRIEL_AGIRH_SRC_SUJET_RE, COURRIEL_AGIRH_SRC_CORPS_RE)
    #SrcFormul_RE = (COURRIEL_AGIRH_SrcFormul_SUJET_RE, COURRIEL_AGIRH_SrcFormul_CORPS_RE)
    
    #lec_courriel = Courriel.ConnecteurIMAP(COURRIEL_SERVEUR, COURRIEL_AGIRH_ID, COURRIEL_AGIRH_PW, logger)
    #ecr_courriel = Courriel.ConnecteurSMTP(COURRIEL_SERVEUR, COURRIEL_AGIRH_ID, COURRIEL_AGIRH_PW, 'TLS', logger)
    bt_courriel = GraphOA2.GraphMailClient(COURRIEL_TENANT, COURRIEL_CLIENT_ID, COURRIEL_AGIRH_ADR, COURRIEL_AGIRH_PW, logger)

    # Configuration des gestionnaires de signaux
    isRunning = True
    signal.signal(signal.SIGTERM, _signal_handler)
    #signal.signal(signal.SIGINT, _signal_handler)

    debugMode = (len(sys.argv) >= 1 and sys.argv[0] == "DEBUG")
    driver = None

    while(isRunning):
        nominal = True
        try:
            #lstCourrielIds = lec_courriel.obtenir_list_courriel_ids()
            lstCourriels = bt_courriel.lister_courriels('inbox', -1, True,"id,subject,from")
            if lstCourriels is not None and len(lstCourriels)>0:
                listeReinit = []
                for courrielid in lstCourriels:
                    if not isRunning:
                        break
                    #courriel = bt_courriel.obtenir_courriel(courriel_id)
                    if courrielid is not None:
                        c_id = courrielid.get('id', None)
                        fv = courriel_filtrerVerifier(courrielid, SrcDirect_RE, COURRIEL_ADR_DEMANDE_RE, logger)
                        if c_id is not None and fv is not None:
                            if fv == "ok":
                                courriel = bt_courriel.obtenir_courriel(c_id, "subject,from,body")
                                meta = courriel_extraire_meta(courriel, SrcDirect_RE, COURRIEL_ADR_DEMANDE_RE, logger)
                                if meta is not None:
                                    origin, exped, utilId, sujet, corps = meta
                                    if utilId is not None:
                                        listeReinit.append((courriel,origin,utilId,sujet,corps))
                                    else:
                                        if sujet is not None:
                                            msgs = COURRIEL_REPONSE_KO[0].format(sujet or '', corps or '')
                                            msgb = COURRIEL_REPONSE_KO[1].format(sujet or '', corps or '')
                                            if origin is not None:
                                                #ecr_courriel.envoyer_email(origin, msgs, msgb, COURRIEL_AGIRH_ID)
                                                bt_courriel.envoyer_courriel(origin, msgs, msgb)
                                        bt_courriel.marquer_comme_lu(courriel)
                                        #if exped is not None:
                                        #    ecr_courriel.envoyer_email(exped, msgs, msgb, COURRIEL_AGIRH_ID)
                                    #lec_courriel.suppression_courriel_logique(courriel_id)
                            elif fv == "ko":
                                bt_courriel.marquer_comme_lu(c_id)

                if logger is not None:
                    logger.info("Scan de la boîte : " + str(len(listeReinit)) + " courriels trouvés")

                if len(listeReinit) > 0:
                    driver = lancement_AGIRH(URL_AGIRH, URL_AGIRH_ADMIN, LOGIN_AGIRH, PASSWORD_AGIRH, debugMode, logger)
                    if driver is not None:
                        for courriel,origin,utilId,sujet,corps in listeReinit:
                            if not isRunning:
                                break
                            if initialise_utilisateur(driver, utilId, 30, debugMode, logger):
                                time.sleep(5)
                                msgs = COURRIEL_REPONSE_OK[0].format(id=utilId, sujet=sujet or '', corps=corps or '')
                                msgb = COURRIEL_REPONSE_OK[1].format(id=utilId, sujet=sujet or '', corps=corps or '')
                                if origin is not None:
                                    #ecr_courriel.envoyer_email(origin, msgs, msgb, COURRIEL_AGIRH_ID)
                                    bt_courriel.envoyer_courriel(origin, msgs, msgb)
                                #if exped is not None:
                                #    ecr_courriel.envoyer_email(exped, msgs, msgb, COURRIEL_AGIRH_ID)
                            else:
                                msgs = COURRIEL_REPONSE_KO[0].format(sujet=sujet or '', corps=corps or '')
                                msgb = COURRIEL_REPONSE_KO[1].format(sujet=sujet or '', corps=corps or '')
                                if origin is not None:
                                    #ecr_courriel.envoyer_email(origin, msgs, msgb, COURRIEL_AGIRH_ID)
                                    bt_courriel.envoyer_courriel(origin, msgs, msgb)
                                #if exped is not None:
                                #    ecr_courriel.envoyer_email(exped, msgs, msgb, COURRIEL_AGIRH_ID)
                            bt_courriel.marquer_comme_lu(courriel)
                        nominal = fermeture_Agire(driver, debugMode, logger)
                    else:
                        if logger is not None:
                            logger.erreur("Impossible de lancer le navigateur")
                        else:
                            print("Impossible de lancer le navigateur")
                #lec_courriel.purge_courriel_marque_supprime()
                #lec_courriel.fermer()
                #ecr_courriel.fermer()
                #bt_courriel.effacer_token()
        except Exception as e:
            logger.error("Le robot a rencontré l'erreur : " + str(e))
            nominal = False
        if isRunning:
            if nominal:
                for _ in range(10):
                    if not isRunning:
                        break
                    time.sleep(60)
            else:
                for _ in range(10):
                    if not isRunning:
                        break
                    time.sleep(60)

    #lec_courriel.fermer()
    #ecr_courriel.fermer()
    bt_courriel.effacer_token()

if __name__ == "__main__":
    main()