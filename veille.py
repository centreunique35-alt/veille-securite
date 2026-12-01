# ============================================================
# VEILLE SECURITE MALI / NIGER / BURKINA - ETAPE 1
# Ce programme CHERCHE les infos publiques et fait un rapport.
# Il lit seulement des flux RSS publics (comme un lecteur d'actualites).
# Il n'a besoin d'installer RIEN d'autre que Python.
# ============================================================

import urllib.request          # pour aller chercher une page sur internet
import urllib.parse            # pour ecrire les mots-cles dans une adresse
import xml.etree.ElementTree as ET   # pour lire le format RSS
from email.utils import parsedate_to_datetime  # pour lire les dates
from datetime import datetime, timedelta, timezone
import re, html, os, sys, json, hashlib, time, webbrowser, smtplib, ssl
from email.message import EmailMessage

# ---------- 1) CE QU'ON CHERCHE (tu peux modifier cette liste) ----------
PAYS = ["Mali", "Niger", "Burkina Faso"]
MOTS = ["attaque", "FAMa", "terroriste", "explosion", "accident",
        "politique", "sécurité", "armée", "enlèvement", "jihadiste"]
VILLES = ["Bamako", "Gao", "Kidal", "Tombouctou", "Mopti", "Ségou", "Kayes",
          "Sikasso", "Ménaka", "Niamey", "Tillabéri", "Agadez", "Diffa",
          "Tahoua", "Zinder", "Ouagadougou", "Bobo-Dioulasso", "Djibo",
          "Kati", "Ansongo", "Léré", "Boulkessi", "Ouallam"]

# Mots qui rendent une info URGENTE
URGENT = ["attaque", "attaqué", "explosion", "mort", "morts", "tué", "tués",
          "terrorisme", "kamikaze", "embuscade", "assaut", "enlèvement", "enlevé",
          "bilan", "frappe", "jihadiste", "terroriste", "coup d'état"]

# Combien d'heures en arriere on regarde
HEURES = 48

# Flux RSS de medias (on peut en ajouter d'autres plus tard)
FLUX_MEDIAS = [
    ("RFI Afrique", "https://www.rfi.fr/fr/afrique/rss"),
]

# ---------- 2) FONCTIONS ----------
def telecharger(adresse):
    """Va chercher le contenu d'une adresse internet."""
    demande = urllib.request.Request(adresse, headers={"User-Agent": "Mozilla/5.0"})
    for essai in range(3):                      # 3 essais si le site dit "trop de demandes"
        try:
            with urllib.request.urlopen(demande, timeout=20) as r:
                return r.read()
        except urllib.error.HTTPError as erreur:
            if erreur.code == 429 and essai < 2:
                time.sleep(20)                  # on attend 20 secondes puis on recommence
            else:
                raise

def lire_rss(adresse, nom_source):
    """Lit un flux RSS et renvoie une liste d'infos."""
    infos = []
    try:
        contenu = telecharger(adresse)
        racine = ET.fromstring(contenu)
    except Exception as erreur:
        print("  (impossible de lire", nom_source, ":", erreur, ")")
        return infos
    for item in racine.iter("item"):
        titre = html.unescape(item.findtext("title") or "").strip()
        lien = (item.findtext("link") or "").strip()
        texte = re.sub("<[^>]+>", " ", html.unescape(item.findtext("description") or ""))
        texte = re.sub(r"\s+", " ", texte).strip()
        source = item.findtext("source") or nom_source
        try:
            date = parsedate_to_datetime(item.findtext("pubDate"))
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
        except Exception:
            date = datetime.now(timezone.utc)
        infos.append({"titre": titre, "lien": lien, "texte": texte,
                      "source": source, "date": date})
    return infos

def adresse_google_news(requete):
    q = urllib.parse.quote(requete + " when:2d")
    return "https://news.google.com/rss/search?q=" + q + "&hl=fr&gl=FR&ceid=FR:fr"

def trouver_ville(texte):
    for ville in VILLES:
        if ville.lower() in texte.lower():
            return ville
    return "Lieu non précisé"

def trouver_pays(texte):
    t = texte.lower()
    for p in PAYS:
        if p.lower() in t:
            return p
    return ""

def trouver_type(texte):
    if contient(["attaque", "attaqué", "attaques", "explosion", "embuscade", "kamikaze", "assaut", "frappe"], texte):
        return "Attaque"
    if contient(["accident"], texte):
        return "Accident"
    if contient(["politique", "président", "gouvernement", "junte", "élection", "transition"], texte):
        return "Politique"
    if contient(["armée", "fama", "sécurité", "militaire"], texte):
        return "Sécurité"
    return "Autre"

def niveau(texte):
    return "URGENT" if contient(URGENT, texte) else "NORMAL"

EXCLURE = ["madagascar", "rdc", "congo", "somali", "ebola", "gabon", "cameroun",
           "sénégal", "côte d'ivoire", "nigeria", "soudan", "ukraine", "gaza"]

def sans_journal(titre):
    """Enleve le nom du journal a la fin du titre : 'Titre - Journal'."""
    return re.sub(r"\s+-\s+[^-]+$", "", titre)

def pertinent(titre, texte):
    """Garde seulement les infos qui parlent de nos pays ou de nos villes."""
    t = (sans_journal(titre) + " " + texte).lower()
    if any(x in t for x in EXCLURE) and not any(p.lower() in sans_journal(titre).lower() for p in PAYS):
        return False
    return any(p.lower() in t for p in PAYS) or any(v.lower() in t for v in VILLES)

def contient(mots, texte):
    """Cherche des MOTS entiers (evite que 'mort' soit trouve dans 'immortel')."""
    return any(re.search(r"\b" + re.escape(m) + r"\b", texte.lower()) for m in mots)

def cle_doublon(titre):
    """Titre simplifie : sert a reconnaitre deux fois la meme info."""
    t = re.sub(r"\s+-\s+[^-]+$", "", titre.lower())   # enleve " - Nom du journal"
    t = re.sub(r"[^a-zà-ÿ0-9 ]", "", t)
    return " ".join(t.split()[:9])

# ---------- 3) ENVOI : TELEGRAM ET EMAIL ----------
# Les mots de passe ne sont JAMAIS ecrits dans le code : ils viennent de
# variables secretes (GitHub Secrets, ou PowerShell sur ton PC).
def envoyer_telegram(texte):
    jeton, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not jeton or not chat:
        print("Telegram non configure : message non envoye.")
        return
    # Telegram limite un message a 4000 caracteres : on coupe en morceaux
    for debut in range(0, len(texte), 3800):
        donnees = urllib.parse.urlencode({"chat_id": chat, "text": texte[debut:debut+3800],
                                          "disable_web_page_preview": "true"}).encode()
        try:
            urllib.request.urlopen("https://api.telegram.org/bot" + jeton + "/sendMessage", donnees, timeout=20)
        except Exception as erreur:
            print("Erreur Telegram :", erreur)

def envoyer_email(sujet, texte, fichier_html=None):
    util, mdp, dest = os.environ.get("GMAIL_USER"), os.environ.get("GMAIL_APP_PASSWORD"), os.environ.get("MAIL_TO")
    if not util or not mdp or not dest:
        print("Email non configure : message non envoye.")
        return
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = sujet, util, dest
    m.set_content(texte)
    if fichier_html:
        m.add_attachment(fichier_html.encode("utf-8"), maintype="text", subtype="html", filename="rapport.html")
    contexte = ssl.create_default_context()
    try:                                        # 1er essai : port 465
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=contexte, timeout=30) as s:
            s.login(util, mdp)
            s.send_message(m)
        print("Email envoye (port 465).")
        return
    except Exception as erreur:
        print("Port 465 impossible (", erreur, ") : j'essaie le port 587...")
    try:                                        # 2e essai : port 587
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as s:
            s.starttls(context=contexte)
            s.login(util, mdp)
            s.send_message(m)
        print("Email envoye (port 587).")
    except Exception as erreur:
        print("Erreur Email :", erreur)

# ---------- 4) MISE EN FORME ----------
def ligne_texte(i):
    return "[%s] %s - %s - %s\n%s\nSource : %s\n%s\n" % (
        i["date"].astimezone().strftime("%d/%m %H:%M"), i["niveau"], i["ville"], i["type"],
        sans_journal(i["titre"]), i["source"], i["lien"])

def rapport_html(resultats, titre):
    lignes = ["<html><head><meta charset='utf-8'><title>Rapport</title>"
              "<style>body{font-family:Arial;max-width:900px;margin:20px auto}"
              ".U{border-left:6px solid #c00;background:#fff0f0}.N{border-left:6px solid #888;background:#f6f6f6}"
              ".c{padding:10px;margin:10px 0}</style></head><body>",
              "<h1>%s</h1><p>Généré le %s</p>" % (titre, datetime.now().strftime("%d/%m/%Y %H:%M"))]
    for i in resultats:
        classe = "U" if i["niveau"] == "URGENT" else "N"
        lignes.append("<div class='c %s'><b>[%s] - %s - %s - %s</b><br>%s<br><i>Source : %s</i> - <a href='%s'>Lire l'article</a></div>" % (
            classe, i["date"].astimezone().strftime("%d/%m/%Y %H:%M"), html.escape(i["ville"]),
            i["type"], i["niveau"], html.escape(sans_journal(i["titre"])), html.escape(i["source"]), html.escape(i["lien"])))
    lignes.append("</body></html>")
    return "\n".join(lignes)

# ---------- 5) RECHERCHE ----------
def chercher(heures):
    toutes = []
    groupes = [MOTS[k:k+4] for k in range(0, len(MOTS), 4)]   # mots-cles par paquets de 4
    for pays in PAYS:
        for groupe in groupes:
            requete = pays + " (" + " OR ".join(groupe) + ")"
            toutes += lire_rss(adresse_google_news(requete), "Google News")
            time.sleep(3)                       # petite pause pour ne pas etre bloque
    for nom, adresse in FLUX_MEDIAS:
        toutes += lire_rss(adresse, nom)
    limite = datetime.now(timezone.utc) - timedelta(hours=heures)
    vues, resultats = set(), []
    for i in toutes:
        if i["date"] < limite or not pertinent(i["titre"], i["texte"]):
            continue
        cle = cle_doublon(i["titre"])
        if cle in vues:
            continue
        vues.add(cle)
        ensemble = i["titre"] + " " + i["texte"]
        i["ville"], i["type"], i["niveau"] = trouver_ville(ensemble), trouver_type(ensemble), niveau(ensemble)
        i["id"] = hashlib.md5(cle.encode()).hexdigest()
        resultats.append(i)
    resultats.sort(key=lambda i: (i["niveau"] != "URGENT", -i["date"].timestamp()))
    return resultats

# ---------- 6) PROGRAMME PRINCIPAL ----------
# py veille.py          -> rapport sur ton PC (48 h)
# py veille.py matin    -> rapport complet (24 h) envoye par Telegram + Email
# py veille.py urgent   -> envoie seulement les NOUVELLES urgences (pas deja envoyees)
def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "pc"
    dossier = os.path.dirname(os.path.abspath(__file__))
    if mode == "pc":
        resultats = chercher(48)
        chemin = os.path.join(dossier, "rapport.html")
        open(chemin, "w", encoding="utf-8").write(rapport_html(resultats, "Rapport de veille - Mali / Niger / Burkina"))
        print(len(resultats), "infos. Rapport :", chemin)
        webbrowser.open("file://" + chemin)
    elif mode == "matin":
        resultats = chercher(24)
        texte = "RAPPORT DU MATIN - %d infos (%d urgentes)\n\n" % (len(resultats), sum(i["niveau"] == "URGENT" for i in resultats))
        texte += "\n".join(ligne_texte(i) for i in resultats)
        envoyer_telegram(texte)
        envoyer_email("Rapport du matin - veille Sahel", texte, rapport_html(resultats, "Rapport du matin"))
    elif mode == "urgent":
        fichier = os.path.join(dossier, "deja_envoye.json")
        deja = json.load(open(fichier)) if os.path.exists(fichier) else []
        nouvelles = [i for i in chercher(6) if i["niveau"] == "URGENT" and i["id"] not in deja]
        for i in nouvelles:
            envoyer_telegram("URGENT\n" + ligne_texte(i))
        if nouvelles:
            envoyer_email("URGENT - %d nouvelle(s) info(s)" % len(nouvelles), "\n".join(ligne_texte(i) for i in nouvelles))
        deja = (deja + [i["id"] for i in nouvelles])[-500:]
        json.dump(deja, open(fichier, "w"))
        print(len(nouvelles), "nouvelle(s) urgence(s) envoyee(s).")

main()
