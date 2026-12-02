# -*- coding: utf-8 -*-
"""
VEILLE SECURITE MALI / NIGER / BURKINA  -  version 3
Modes :
  py veille.py pc       -> cree rapport.html sur le PC (n'envoie rien)
  py veille.py matin    -> envoie par email les NOUVELLES infos (urgentes + normales)
  py veille.py urgent   -> envoie par email seulement les NOUVELLES urgences
Uniquement des sources publiques. Aucune bibliotheque a installer.
"""
import sys
import os
import re
import json
import html
import hashlib
import base64
import time
import email
import imaplib
import smtplib
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.header import Header, decode_header
from email import encoders
from email.mime.base import MIMEBase
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlencode

MODE = sys.argv[1] if len(sys.argv) > 1 else "pc"
FICHIER_DEJA = "deja_envoye.json"
AGE_MAX_HEURES = 48
MAX_URGENTES = 10
MAX_NORMALES = 5
# Résumé + traduction en français par l'IA Gemini (clé GEMINI_API_KEY sur GitHub).
# Mets False pour que les messages de tes groupes WhatsApp ne soient JAMAIS
# envoyés à Google (ils resteront tels quels dans le rapport).
IA_POUR_WHATSAPP = True
# Envoi des urgences sur WhatsApp via CallMeBot (secret CALLMEBOT sur GitHub,
# format "numero:cle", plusieurs séparés par des virgules).
# False = les messages de tes groupes ne sont JAMAIS envoyés à CallMeBot.
WHATSAPP_ENVOI_GROUPES = False

# ----------------------------------------------------------------- SOURCES
def gnews(q):
    return ("https://news.google.com/rss/search?q=" + quote(q)
            + "&hl=fr&gl=ML&ceid=ML:fr")

SOURCES = [
    ("Google News", gnews("Mali sécurité attaque when:2d")),
    ("Google News", gnews("Niger sécurité attaque when:2d")),
    ("Google News", gnews("Burkina Faso sécurité attaque when:2d")),
    ("Google News", gnews("Bamako when:1d")),
    ("RFI", "https://www.rfi.fr/fr/afrique/rss"),
    ("Mali Actu", "https://maliactu.net/feed/"),
    ("Maliweb", gnews("site:maliweb.net when:2d")),
    ("Burkina24", "https://burkina24.com/feed/"),
    ("ActuNiger", "https://www.actuniger.com/feed"),
    ("Studio Tamani", "https://www.studiotamani.org/feed"),
]

# ----------------------------------------------------------------- MOTS-CLES
def norm(t):
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return t.replace("\u2019", "'")

def contient(texte, mots):
    for m in mots:
        if re.search(r"(?<![a-z0-9])" + re.escape(m) + r"(?![a-z0-9])", texte):
            return True
    return False

PAYS = ["mali", "niger", "burkina", "burkina faso", "bamako", "niamey",
        "ouagadougou", "gao", "tombouctou", "kidal", "mopti", "sikasso",
        "segou", "kayes", "menaka", "tillaberi", "agadez", "diffa", "zinder",
        "maradi", "dosso", "tahoua", "sahel", "azawad", "liptako", "ansongo",
        "koulikoro", "kati", "ber", "tessit", "boni", "hombori"]

SPORT = ["football", "footballeur", "footballeurs", "ligue des champions",
         "coupe d'afrique", "can", "aigles", "eperviers", "etalons", "match",
         "matchs", "championnat", "basket", "handball", "tennis", "cyclisme",
         "transfert", "mercato", "sport", "fifa", "caf", "buteur", "stade",
         "classement", "tournoi", "rugby", "athletisme", "lutte",
         "coupe du monde", "mondial", "u17", "u20", "u23", "huitiemes",
         "quarts de finale", "demi-finale", "jeux olympiques", "olympiques",
         "effectif", "joueur", "joueurs", "entraineur", "entraineurs",
         "real bamako", "stade malien", "djoliba", "usfas", "recrue", "pmu",
         "paris sportifs", "loterie"]

FORTS = ["attaque", "attaques", "attaque armee", "attentat", "explosion",
         "embuscade", "enlevement", "enleve", "enleves", "kidnapping", "otage",
         "otages", "jihadiste", "jihadistes", "jnim", "etat islamique",
         "terroriste", "terroristes", "assassine", "massacre", "coup d'etat",
         "tentative de coup", "couvre-feu", "frappe aerienne",
         "frappes aeriennes", "frappe de drone", "frappes de drone",
         "bombardement", "evasion", "mutinerie", "fusillade", "combats",
         "affrontements", "blocus", "rebelles", "fama", "famas"]

ACCIDENT = ["accident", "collision", "naufrage", "incendie", "inondation",
            "inondations", "effondrement", "noyade", "chavire"]
VICTIMES = ["morts", "mort", "tues", "tue", "blesses", "victimes", "bilan",
            "disparus"]
POLITIQUE = ["gouvernement", "transition", "junte", "president", "ministre",
             "election", "elections", "assimi", "goita", "tiani", "traore",
             "cedeao", "aes", "sanctions", "politique", "diplomatique",
             "negociation", "negociations", "referendum", "charte"]

LIEUX = [
    ("Bamako", "bamako"), ("Gao", "gao"), ("Tombouctou", "tombouctou"),
    ("Kidal", "kidal"), ("Mopti", "mopti"), ("Sikasso", "sikasso"),
    ("Ségou", "segou"), ("Kayes", "kayes"), ("Ménaka", "menaka"),
    ("Koulikoro", "koulikoro"), ("Niamey", "niamey"),
    ("Tillabéri", "tillaberi"), ("Agadez", "agadez"), ("Diffa", "diffa"),
    ("Zinder", "zinder"), ("Maradi", "maradi"), ("Dosso", "dosso"),
    ("Tahoua", "tahoua"), ("Ouagadougou", "ouagadougou"),
    ("Burkina Faso", "burkina"), ("Mali", "mali"), ("Niger", "niger"),
]

# ----------------------------------------------------------------- LECTURE
def telecharger(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (veille-securite)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()

def nom(el):
    return el.tag.split("}")[-1].lower()

def texte_de(el, *noms):
    for c in el.iter():
        if nom(c) in noms and c is not el:
            t = "".join(c.itertext()).strip()
            if t:
                return t
    return ""

def lire_date(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)

def trouver_image(it, brut):
    for c in it.iter():
        n = nom(c)
        if n in ("content", "thumbnail", "enclosure") and c.attrib.get("url"):
            t = c.attrib.get("type", "")
            u = c.attrib["url"]
            if (t.startswith("image") or n == "thumbnail"
                    or re.search(r"\.(jpe?g|png|webp)(\?|$)", u, re.I)):
                return u
    m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', brut or "", re.I)
    if m and m.group(1).startswith("http"):
        return m.group(1)
    return ""

def nettoyer(t):
    t = html.unescape(re.sub(r"<[^>]+>", " ", t or ""))
    return re.sub(r"\s+", " ", t).strip()

def lire_flux(source, url):
    data = telecharger(url)
    racine = ET.fromstring(data)
    resultat = []
    for it in racine.iter():
        if nom(it) not in ("item", "entry"):
            continue
        titre = nettoyer(texte_de(it, "title"))
        lien = ""
        for c in it:
            if nom(c) == "link":
                lien = c.attrib.get("href") or (c.text or "").strip()
                if lien:
                    break
        brut = ""
        for c in it:
            if nom(c) in ("encoded", "description", "summary", "content"):
                brut += " " + "".join(c.itertext())
        date = lire_date(texte_de(it, "pubdate", "published", "updated", "date"))
        if not titre or not lien:
            continue
        resultat.append({
            "source": source, "titre": titre, "lien": lien,
            "resume": nettoyer(brut), "date": date,
            "image": trouver_image(it, brut),
        })
    return resultat

# ----------------------------------------------------------------- ANALYSE
def analyser(a):
    titre_n = norm(a["titre"])
    tout_n = norm(a["titre"] + " " + a["resume"][:400])
    if not contient(tout_n, PAYS):
        return None
    if contient(titre_n, SPORT):
        return None
    fort = contient(tout_n, FORTS)
    accident = contient(tout_n, ACCIDENT)
    victimes = contient(tout_n, VICTIMES)
    if fort:
        type_ = "Attaque / conflit"
    elif accident:
        type_ = "Accident"
    elif contient(tout_n, POLITIQUE):
        type_ = "Politique"
    else:
        type_ = "Autre"
    urgent = fort or (accident and victimes)
    lieu = "non précisé"
    for affiche, cle in LIEUX:
        if contient(tout_n, [cle]):
            lieu = affiche
            break
    a["type"] = type_
    a["niveau"] = "URGENT" if urgent else "NORMAL"
    a["lieu"] = lieu
    a["id"] = hashlib.sha1(a["lien"].encode("utf-8")).hexdigest()[:16]
    return a

def collecter():
    vus_titres = set()
    infos = []
    limite = datetime.now(timezone.utc) - timedelta(hours=AGE_MAX_HEURES)
    for source, url in SOURCES:
        try:
            articles = lire_flux(source, url)
            print("OK  ", source, len(articles), "articles")
        except Exception as e:
            print("ERREUR", source, "->", e)
            continue
        for a in articles:
            if a["date"] and a["date"] < limite:
                continue
            a = analyser(a)
            if not a:
                continue
            cle = norm(re.sub(r"\s-\s[^-]+$", "", a["titre"]))
            if cle in vus_titres:
                continue
            vus_titres.add(cle)
            infos.append(a)
    ancien = datetime(1970, 1, 1, tzinfo=timezone.utc)
    infos.sort(key=lambda x: x["date"] or ancien, reverse=True)
    infos.sort(key=lambda x: 0 if x["niveau"] == "URGENT" else 1)
    return infos

# ------------------------------------------------- MESSAGES WHATSAPP (Gmail)
# Tu transfères un message WhatsApp vers ton propre Gmail (Partager > Gmail).
# Le logiciel lit ces emails (envoyés de toi vers toi) et les ajoute au rapport.
MOIS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

def decoder(valeur):
    morceaux = []
    for txt, enc in decode_header(valeur or ""):
        if isinstance(txt, bytes):
            try:
                morceaux.append(txt.decode(enc or "utf-8", errors="replace"))
            except LookupError:
                morceaux.append(txt.decode("utf-8", errors="replace"))
        else:
            morceaux.append(txt)
    return "".join(morceaux)

def lire_corps(msg):
    plein, page_html, pieces = "", "", []
    for part in msg.walk():
        if part.is_multipart():
            continue
        type_ = part.get_content_type()
        nom_fichier = part.get_filename()
        if nom_fichier or not type_.startswith("text/"):
            nom_pj = decoder(nom_fichier or "fichier")
            donnees = None
            if type_de_piece(type_, nom_pj) in ("audio", "vidéo"):
                donnees = part.get_payload(decode=True)
            pieces.append((nom_pj, type_, donnees))
            continue
        brut = part.get_payload(decode=True)
        if brut is None:
            continue
        try:
            t = brut.decode(part.get_content_charset() or "utf-8",
                            errors="replace")
        except LookupError:
            t = brut.decode("utf-8", errors="replace")
        if type_ == "text/plain":
            plein += t
        elif type_ == "text/html":
            page_html += nettoyer(t)
    texte = re.sub(r"\s+", " ", plein).strip() or page_html.strip()
    return texte, pieces

def type_de_piece(type_, nom_fichier):
    n = nom_fichier.lower()
    if type_.startswith("audio") or n.endswith((".opus", ".ogg", ".mp3", ".m4a", ".aac", ".wav")):
        return "audio"
    if type_.startswith("video") or n.endswith((".mp4", ".3gp", ".mov", ".mkv")):
        return "vidéo"
    if type_.startswith("image") or n.endswith((".jpg", ".jpeg", ".png", ".webp")):
        return "image"
    return "fichier"

def lire_whatsapp(deja):
    user = os.environ.get("GMAIL_USER", "").strip()
    mdp = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    if not user or not mdp:
        print("WhatsApp/Gmail : identifiants absents, étape ignorée.")
        return []
    infos = []
    try:
        m = imaplib.IMAP4_SSL("imap.gmail.com", 993)
        m.login(user, mdp)
        m.select("INBOX", readonly=True)
        depuis = datetime.now(timezone.utc) - timedelta(days=3)
        date_txt = "%02d-%s-%d" % (depuis.day, MOIS[depuis.month - 1], depuis.year)
        _, data = m.search(None, '(FROM "%s" TO "%s" SINCE %s)' % (user, user, date_txt))
        for num in data[0].split()[-60:]:
            _, d = m.fetch(num, "(RFC822)")
            msg = email.message_from_bytes(d[0][1])
            sujet = decoder(msg.get("Subject", "")).strip()
            if "VEILLE MALI/NIGER" in sujet.upper():
                continue  # ce sont nos propres rapports
            cle = (msg.get("Message-ID") or sujet + str(msg.get("Date"))).strip()
            ident = "wa-" + hashlib.sha1(cle.encode("utf-8", "replace")).hexdigest()[:16]
            if ident in deja:
                continue
            texte, pieces = lire_corps(msg)
            date = lire_date(msg.get("Date"))
            tout = norm(sujet + " " + texte[:800])
            fort = contient(tout, FORTS)
            accident = contient(tout, ACCIDENT)
            victimes = contient(tout, VICTIMES)
            if fort:
                type_ = "Attaque / conflit"
            elif accident:
                type_ = "Accident"
            elif contient(tout, POLITIQUE):
                type_ = "Politique"
            else:
                type_ = "Autre"
            lieu = "non précisé"
            for affiche, cle_lieu in LIEUX:
                if contient(tout, [cle_lieu]):
                    lieu = affiche
                    break
            generique = (not sujet) or ("whatsapp" in sujet.lower())
            titre = (texte[:90] if (generique and texte) else sujet) or "Message WhatsApp"
            resume = texte
            pj = [type_de_piece(t, n) for n, t, _ in pieces]
            medias = [p for p in pieces
                      if type_de_piece(p[1], p[0]) in ("audio", "vidéo")]
            if pj:
                resume += "  📎 Pièce jointe : " + ", ".join(sorted(set(pj)))
            infos.append({
                "source": "Groupes WhatsApp", "titre": titre, "lien": "",
                "resume": resume.strip(), "date": date, "image": "",
                "type": type_, "lieu": lieu, "id": ident, "wa": True,
                "niveau": "URGENT" if (fort or (accident and victimes)) else "NORMAL",
                "_texte": texte, "_medias": medias,
            })
        m.logout()
        print("OK   WhatsApp/Gmail", len(infos), "nouveau(x) message(s)")
    except Exception as e:
        print("ERREUR WhatsApp/Gmail ->", e)
    return infos

# ------------------------------------------------- AUDIO / VIDEO (IA)
MAX_MEDIAS = 3                       # audios/vidéos traités par lancement
TAILLE_MAX_MEDIA = 12 * 1024 * 1024  # 12 Mo maximum par fichier
TAILLE_MAX_AUDIOS = 8 * 1024 * 1024   # total des vocaux joints à l'email

def mime_de(type_, nom_fichier):
    n = nom_fichier.lower()
    table = [(".opus", "audio/ogg"), (".ogg", "audio/ogg"), (".mp3", "audio/mp3"),
             (".m4a", "audio/aac"), (".aac", "audio/aac"), (".wav", "audio/wav"),
             (".mp4", "video/mp4"), (".3gp", "video/3gpp"), (".mov", "video/quicktime")]
    for ext, mt in table:
        if n.endswith(ext):
            return mt
    return type_

def classer_texte(texte):
    tout = norm(texte[:800])
    fort = contient(tout, FORTS)
    accident = contient(tout, ACCIDENT)
    victimes = contient(tout, VICTIMES)
    if fort:
        type_ = "Attaque / conflit"
    elif accident:
        type_ = "Accident"
    elif contient(tout, POLITIQUE):
        type_ = "Politique"
    else:
        type_ = "Autre"
    lieu = "non précisé"
    for affiche, cle_lieu in LIEUX:
        if contient(tout, [cle_lieu]):
            lieu = affiche
            break
    return type_, bool(fort or (accident and victimes)), lieu

def generer_json(parties, cle, modeles):
    corps = {"contents": [{"parts": parties}],
             "generationConfig": {"responseMimeType": "application/json",
                                  "temperature": 0.2}}
    for modele in modeles:
        rep = None
        for essai in (1, 2):
            try:
                rep = appel_gemini("models/%s:generateContent" % modele, cle, corps)
                break
            except urllib.error.HTTPError as e:
                print("ERREUR IA média", modele, "-> HTTP", e.code, "(essai %d)" % essai)
                if e.code in (429, 500, 503) and essai == 1:
                    time.sleep(12)
                    continue
                break
            except Exception as e:
                print("ERREUR IA média", modele, "->", e)
                break
        if rep is None:
            continue
        try:
            texte = rep["candidates"][0]["content"]["parts"][0]["text"]
            texte = re.sub(r"^```(?:json)?|```$", "", texte.strip()).strip()
            return json.loads(texte)
        except Exception as e:
            print("ERREUR IA média (réponse illisible)", modele, "->", e)
    return None

def transcrire_medias(items):
    """Écoute les audios / vidéos transférés, les traduit et les résume en français."""
    a_faire = [a for a in items if a.get("_medias")]
    if not a_faire:
        return
    cle = os.environ.get("GEMINI_API_KEY", "").strip()
    if not cle or not IA_POUR_WHATSAPP:
        for a in a_faire:
            a["resume"] += " (transcription désactivée)"
            a.pop("_medias", None)
        return
    try:
        modeles = modeles_gemini(cle)
    except Exception as e:
        print("ERREUR IA (liste des modèles, médias) ->", e)
        for a in a_faire:
            a["resume"] += " (transcription impossible pour le moment)"
            a.pop("_medias", None)
        return
    consigne = (
        "Tu aides une veille sécurité (Mali, Niger, Burkina Faso). Écoute "
        "attentivement cet enregistrement. Réponds uniquement en JSON : "
        "{\"langue\": \"langue parlée (français, bambara, songhaï, haoussa, "
        "anglais, arabe, autre)\", \"traduction\": \"ce qui est dit, traduit "
        "fidèlement en français, sans rien ajouter\", \"resume\": \"résumé en "
        "2 à 3 phrases simples avec les points importants : ce qui s'est passé, "
        "où, quand, qui est impliqué, bilan si c'est dit\"}. Si tu "
        "ne comprends pas la langue ou si l'audio est inaudible, écris dans "
        "traduction : \"Traduction impossible (langue non comprise ou audio peu "
        "clair)\" et n'invente rien.")
    nb = 0
    for a in a_faire:
        morceaux = []
        a_joindre = []
        langues = []
        traduit_ok = False
        meilleur = ""
        for nom_f, type_, donnees in a["_medias"]:
            genre = type_de_piece(type_, nom_f)
            if donnees is None or len(donnees) > TAILLE_MAX_MEDIA:
                morceaux.append("(%s trop volumineux pour être transcrit)" % genre)
                continue
            if nb >= MAX_MEDIAS:
                morceaux.append("(%s non transcrit : limite atteinte pour ce lancement)" % genre)
                continue
            nb += 1
            mime = mime_de(type_, nom_f)
            nom_genre = "Vocal" if genre == "audio" else "Vidéo"
            parties = [{"inline_data": {"mime_type": mime,
                                        "data": base64.b64encode(donnees).decode("ascii")}},
                       {"text": consigne}]
            r = generer_json(parties, cle, modeles)
            if isinstance(r, list) and r:
                r = r[0]
            if isinstance(r, dict) and (r.get("resume") or r.get("traduction")):
                langue = str(r.get("langue", "?")).strip() or "?"
                trad = str(r.get("traduction", "")).strip()
                res = str(r.get("resume", "")).strip()
                inutile = ((not trad and not res)
                           or "impossible" in (trad + " " + res).lower())
                print("OK   IA média", genre, "langue", langue,
                      "(non traduit)" if inutile else "(traduit)")
                if inutile:
                    langues.append(langue)
                    morceaux.append(
                        "🎙️ %s en %s (langue probable) : non traduit "
                        "automatiquement. Écoute le fichier joint à l'email."
                        % (nom_genre, langue))
                    a_joindre.append((nom_f, mime, donnees))
                else:
                    traduit_ok = True
                    meilleur = meilleur or res or trad
                    morceaux.append("🎙️ %s (langue : %s) — %s Traduction : %s"
                                    % (nom_genre, langue, res, trad))
            else:
                morceaux.append("(%s : transcription impossible pour le moment). "
                                "Écoute le fichier joint à l'email." % genre)
                a_joindre.append((nom_f, mime, donnees))
        base = a.get("_texte", "").strip()
        a["resume"] = ((base + " ") if base else "") + " ".join(morceaux)
        if traduit_ok:
            a["ia"] = True
        if not base:
            if traduit_ok and meilleur:
                titre = meilleur[:90]
                if "." in titre[20:]:
                    titre = titre[:titre.index(".", 20) + 1]
                elif len(meilleur) > 90:
                    titre = titre.rsplit(" ", 1)[0] + "…"
                a["titre"] = titre
            elif a_joindre:
                a["titre"] = "Vocal à écouter" + (
                    " (langue probable : %s)" % langues[0] if langues else "")
        type_, urgent, lieu = classer_texte(a["titre"] + " " + a["resume"])
        if urgent:
            a["niveau"] = "URGENT"
        if a["type"] == "Autre":
            a["type"] = type_
        if a["lieu"] == "non précisé":
            a["lieu"] = lieu
        if a_joindre and not traduit_ok:
            a["type"] = "Vocal à écouter"
        a["_audios_a_joindre"] = a_joindre
        a.pop("_medias", None)

# ------------------------------------------------- LECTURE DES VRAIS ARTICLES
UA = "Mozilla/5.0 (veille-securite)"

def telecharger_texte(url, post=None, taille=700000, delai=10):
    req = urllib.request.Request(url, data=post, headers={
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    with urllib.request.urlopen(req, timeout=delai) as r:
        brut = r.read(taille)
        charset = "utf-8"
        try:
            charset = r.headers.get_content_charset() or "utf-8"
        except Exception:
            pass
    try:
        return brut.decode(charset, errors="replace")
    except LookupError:
        return brut.decode("utf-8", errors="replace")

def vrai_lien(url):
    """Retrouve le vrai lien d'un article Google News (meilleur effort)."""
    m = re.search(r"news\.google\.com/(?:rss/)?articles/([^?/#]+)", url)
    if not m:
        return url
    ident = m.group(1)
    try:  # ancien format : le lien est caché dans l'identifiant
        brut = base64.urlsafe_b64decode(ident + "=" * (-len(ident) % 4))
        trouve = re.search(rb"https?://[^\x00-\x20\"<>]+", brut)
        if trouve:
            return trouve.group(0).decode("utf-8", "ignore")
    except Exception:
        pass
    try:  # nouveau format : on demande à Google
        page_g = telecharger_texte("https://news.google.com/articles/" + ident)
        sg = re.search(r'data-n-a-sg="([^"]+)"', page_g)
        ts = re.search(r'data-n-a-ts="([^"]+)"', page_g)
        if not sg or not ts:
            return None
        interne = ["garturlreq",
                   [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1,
                     None, None, None, None, None, 0, 1],
                    "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
                   ident, int(ts.group(1)), sg.group(1)]
        envoi = json.dumps([[["Fbv4je", json.dumps(interne), None, "generic"]]])
        rep = telecharger_texte(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            post=urlencode({"f.req": envoi}).encode("utf-8"))
        bloc = json.loads(rep.split("\n\n")[1])
        return json.loads(bloc[0][2])[1]
    except Exception as e:
        print("ERREUR lien Google News ->", e)
        return None

def lire_article(url):
    """Retourne (texte, image) d'une page d'article, ou (None, None)."""
    try:
        page_h = telecharger_texte(url)
    except Exception as e:
        print("ERREUR article ->", e)
        return None, None
    image = ""
    m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', page_h, re.I) \
        or re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', page_h, re.I)
    if m and m.group(1).startswith("http"):
        image = html.unescape(m.group(1))
    sans = re.sub(r"(?is)<(script|style|nav|footer|aside|header|form)[^>]*>.*?</\1>", " ", page_h)
    morceaux = []
    for p_ in re.findall(r"(?is)<p[^>]*>(.*?)</p>", sans):
        t = nettoyer(p_)
        bas = t.lower()
        if len(t) < 60 or any(x in bas for x in (
                "cookies", "abonnez", "newsletter", "©", "tous droits",
                "lire aussi", "partager", "suivez-nous")):
            continue
        morceaux.append(t)
    texte = " ".join(morceaux)[:2500]
    if len(texte) < 150:
        d = re.search(r'<meta[^>]+(?:property=["\']og:description["\']|name=["\']description["\'])[^>]+content=["\']([^"\']+)', page_h, re.I)
        if d:
            texte = nettoyer(d.group(1))
    return (texte or None), (image or None)

def enrichir_articles(infos, maximum=15):
    """Lit les vrais articles pour avoir plus de texte (et une image)."""
    nb = ok = 0
    for a in infos:
        if nb >= maximum:
            break
        if a.get("wa") or not a["lien"] or len(a["resume"]) >= 400:
            continue
        nb += 1
        url = vrai_lien(a["lien"])
        if not url or not url.startswith("http"):
            continue
        texte, image = lire_article(url)
        if texte and len(texte) > len(a["resume"]):
            a["resume"] = texte
            ok += 1
        if image and not a["image"]:
            a["image"] = image
        a["lien"] = url
    print("OK   articles lus :", ok, "sur", nb, "essayés")

# ------------------------------------------------- RESUME + TRADUCTION (IA)
API_GEMINI = "https://generativelanguage.googleapis.com/v1beta/"

def appel_gemini(chemin, cle, corps=None):
    donnees = json.dumps(corps).encode("utf-8") if corps is not None else None
    req = urllib.request.Request(API_GEMINI + chemin, data=donnees, headers={
        "Content-Type": "application/json", "x-goog-api-key": cle})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))

def modeles_gemini(cle):
    """Choisit automatiquement des modèles 'flash' disponibles."""
    liste = appel_gemini("models?pageSize=200", cle).get("models", [])
    bons = []
    for m in liste:
        nom_m = m.get("name", "").replace("models/", "")
        interdits = ("image", "tts", "live", "audio", "thinking",
                     "exp", "robotics", "computer")
        ok = ("flash" in nom_m
              and "generateContent" in m.get("supportedGenerationMethods", [])
              and not any(x in nom_m for x in interdits))
        if ok:
            bons.append(nom_m)
    # d'abord les modèles courants et stables (quota gratuit le plus large),
    # puis les autres
    preferes = ["gemini-flash-latest", "gemini-2.5-flash",
                "gemini-flash-lite-latest", "gemini-2.5-flash-lite",
                "gemini-2.0-flash"]
    debut = [p for p in preferes if p in bons]
    reste = sorted([n for n in bons if n not in debut], reverse=True)
    return (debut + reste)[:6]

def resumer_en_francais(infos):
    """Remplace titre/résumé par une version courte en français (si possible)."""
    cle = os.environ.get("GEMINI_API_KEY", "").strip()
    cibles = [a for a in infos
              if not a.get("ia") and (IA_POUR_WHATSAPP or not a.get("wa"))]
    if not cle or not cibles:
        return
    cibles = cibles[:30]
    blocs = []
    for i, a in enumerate(cibles, 1):
        blocs.append("n=%d\nTitre: %s\nTexte: %s" % (
            i, a["titre"][:200], (a["resume"] or a["titre"])[:2000]))
    consigne = (
        "Tu aides une veille sécurité (Mali, Niger, Burkina Faso). Pour chaque "
        "information ci-dessous, écris EN FRANÇAIS un titre court (traduit si "
        "besoin) et un résumé de 2 à 3 phrases simples (environ 450 caractères "
        "au maximum), prêt à être envoyé tel quel dans un message WhatsApp. Le "
        "résumé doit contenir les POINTS IMPORTANTS pour comprendre ce qui se "
        "passe : ce qui s'est passé, où et quand, qui est impliqué, le bilan "
        "(morts, blessés, otages, dégâts) et la conséquence ou la réaction, "
        "quand ces éléments sont dans le texte. Phrases courtes, mots simples, "
        "sans jargon. Si le texte donné est "
        "à peine plus long que le titre, fais un résumé plus court plutôt que "
        "d'ajouter des détails. N'invente rien, utilise seulement le texte "
        "donné. Si le "
        "texte est dans une langue que tu comprends mal (bambara, songhaï, "
        "haoussa...), écris « Traduction incertaine » dans le résumé. Réponds "
        "uniquement par une liste JSON d'objets {\"n\": numéro, \"titre\": "
        "\"...\", \"resume\": \"...\"}.\n\n" + "\n\n".join(blocs))
    corps = {"contents": [{"parts": [{"text": consigne}]}],
             "generationConfig": {"responseMimeType": "application/json",
                                  "temperature": 0.2}}
    try:
        modeles = modeles_gemini(cle)
    except Exception as e:
        print("ERREUR IA (liste des modèles) ->", e)
        return
    for modele in modeles:
        rep = None
        for essai in (1, 2):
            try:
                rep = appel_gemini("models/%s:generateContent" % modele, cle, corps)
                break
            except urllib.error.HTTPError as e:
                print("ERREUR IA", modele, "-> HTTP", e.code, "(essai %d)" % essai)
                if e.code in (429, 500, 503) and essai == 1:
                    time.sleep(12)  # on attend un peu puis on réessaie
                    continue
                break
            except Exception as e:
                print("ERREUR IA", modele, "->", e)
                break
        if rep is None:
            continue
        try:
            texte = rep["candidates"][0]["content"]["parts"][0]["text"]
            texte = re.sub(r"^```(?:json)?|```$", "", texte.strip()).strip()
            resultats = json.loads(texte)
            nb = 0
            for r in resultats:
                n = int(r.get("n", 0))
                if 1 <= n <= len(cibles) and r.get("resume"):
                    a = cibles[n - 1]
                    a["resume_orig"] = a["resume"]
                    a["resume"] = str(r["resume"]).strip()
                    if r.get("titre"):
                        a["titre"] = str(r["titre"]).strip()
                    a["ia"] = True
                    nb += 1
            print("OK   IA", modele, nb, "info(s) résumée(s)")
            return
        except Exception as e:
            print("ERREUR IA", modele, "->", e)

# ----------------------------------------------------------------- HTML
def texte_whatsapp(a):
    """Texte prêt à coller dans WhatsApp (sans lien) : résumé de l'info."""
    urgent = a["niveau"] == "URGENT"
    lignes = ["%s *%s* — %s" % ("🚨" if urgent else "📰", a["niveau"], a["type"]),
              "📍 " + a["lieu"]]
    if a["date"]:
        lignes.append("🕒 " + a["date"].strftime("%d/%m/%Y %H:%M") + " (UTC)")
    lignes += ["", "*%s*" % a["titre"].strip(), ""]
    resume = (a["resume"] or "").strip()
    limite = 900 if a.get("wa") else 700
    if len(resume) > limite:
        resume = resume[:limite].rsplit(" ", 1)[0] + "…"
    if resume and resume.lower() != a["titre"].strip().lower():
        lignes += [resume, ""]
    lignes.append("Source : " + a["source"])
    return "\n".join(lignes)

def carte(a):
    urgent = a["niveau"] == "URGENT"
    couleur = "#c62828" if urgent else "#1565c0"
    num = ("n°%d · " % a["num"]) if a.get("num") else ""
    img = ""
    if a["image"]:
        img = ('<img src="%s" alt="" style="width:100%%;max-height:220px;'
               'object-fit:cover;border-radius:6px;margin:8px 0">'
               % html.escape(a["image"]))
    fichier = ""
    if a.get("fichier_image"):
        fichier = ('<div style="font-size:12px;color:#444;margin:2px 0 6px">'
                   '📎 Image jointe à cet email : <b>%s</b></div>'
                   % html.escape(a["fichier_image"]))
    if a.get("fichiers_audio"):
        fichier += ('<div style="font-size:12px;color:#444;margin:2px 0 6px">'
                    '🎙️ Vocal joint à cet email : <b>%s</b></div>'
                    % html.escape(", ".join(a["fichiers_audio"])))
    bloc = html.escape(texte_whatsapp(a)).replace("\n", "<br>")
    lien = ""
    if a["lien"]:
        lien = ('<div style="font-size:11px;margin-top:6px"><a href="%s" '
                'style="color:#888">Vérifier la source</a></div>'
                % html.escape(a["lien"]))
    return (
        '<div style="border:1px solid #ddd;border-left:6px solid %s;'
        'border-radius:8px;padding:12px;margin:12px 0;background:#fff">'
        '<span style="background:%s;color:#fff;font-size:12px;font-weight:bold;'
        'padding:2px 8px;border-radius:10px">%s%s</span>'
        '%s%s'
        '<div style="background:#e7f6e7;border:1px dashed #2e7d32;'
        'border-radius:6px;padding:10px;margin:8px 0;font-size:15px;'
        'line-height:1.5;color:#111">%s</div>'
        '%s</div>'
        % (couleur, couleur, num, a["niveau"], img, fichier, bloc, lien)
    )

def page(titre, infos):
    wa = [a for a in infos if a.get("wa")]
    presse = [a for a in infos if not a.get("wa")]
    corps = ""
    if wa:
        corps += "<h3>💬 Messages de tes groupes WhatsApp</h3>"
        corps += "".join(carte(a) for a in wa)
    if presse:
        if wa:
            corps += "<h3>📰 Presse et médias</h3>"
        corps += "".join(carte(a) for a in presse)
    if not corps:
        corps = "<p>Aucune information.</p>"
    aide = ""
    if infos:
        aide = ('<div style="background:#fffde7;border:1px solid #f9a825;'
                'border-radius:6px;padding:8px;font-size:12px;color:#333;'
                'margin:8px 0">Pour WhatsApp : touche 3 fois le texte du '
                'cadre vert, puis <b>Copier</b> et colle-le dans WhatsApp. '
                'Pour une image ou un vocal : ouvre la pièce jointe <b>image-N</b> ou '
                '<b>vocal-N</b> en bas de l\'email, puis <b>Partager</b> et '
                'choisis WhatsApp.</div>')
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '</head><body style="font-family:Arial,sans-serif;background:#f4f4f4;'
        'max-width:640px;margin:auto;padding:10px">'
        '<h2 style="margin:6px 0">%s</h2>%s%s'
        '<p style="color:#888;font-size:11px">Sources publiques uniquement. '
        'Les infos sont automatiques : à vérifier avant toute décision.</p>'
        '</body></html>' % (html.escape(titre), aide, corps)
    )

# ------------------------------------------------- IMAGES JOINTES
MAX_IMAGES = 10
TAILLE_MAX_IMAGE = 1500000  # 1,5 Mo

def telecharger_image(url):
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (veille-securite)"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(TAILLE_MAX_IMAGE + 1)
    except Exception as e:
        print("ERREUR image ->", e)
        return None
    if len(data) > TAILLE_MAX_IMAGE:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return data, "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return data, "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return data, "webp"
    if data[:4] == b"GIF8":
        return data, "gif"
    return None

def preparer_images(infos):
    """Télécharge les images des infos pour les joindre à l'email."""
    res = []
    total = 0
    for a in infos:
        if len(res) >= MAX_IMAGES:
            break
        if not a.get("image"):
            continue
        r = telecharger_image(a["image"])
        if not r or total + len(r[0]) > 8 * 1024 * 1024:
            continue
        data, sub = r
        total += len(data)
        nom = "image-%d.%s" % (a["num"], "jpg" if sub == "jpeg" else sub)
        a["fichier_image"] = nom
        res.append((nom, data, sub))
    print("OK   images jointes :", len(res))
    return res

# ----------------------------------------------------------------- EMAIL
def envoyer(sujet, contenu_html, images=(), audios=()):
    user = os.environ.get("GMAIL_USER", "").strip()
    mdp = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    dest = os.environ.get("MAIL_TO", "").strip() or user
    if not user or not mdp:
        print("Email non envoyé : GMAIL_USER / GMAIL_APP_PASSWORD absents.")
        return False
    msg = MIMEMultipart("mixed")
    msg["Subject"] = Header(sujet, "utf-8")
    msg["From"] = user
    msg["To"] = dest
    corps = MIMEMultipart("alternative")
    corps.attach(MIMEText(contenu_html, "html", "utf-8"))
    msg.attach(corps)
    for nom_f, data, sub in images:
        p = MIMEImage(data, _subtype=sub)
        p.add_header("Content-Disposition", "attachment", filename=nom_f)
        msg.attach(p)
    for nom_f, mime, data in audios:
        genre_, _, sous = mime.partition("/")
        p = MIMEBase(genre_ or "audio", sous or "ogg")
        p.set_payload(data)
        encoders.encode_base64(p)
        p.add_header("Content-Disposition", "attachment", filename=nom_f)
        msg.attach(p)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(user, mdp)
        s.sendmail(user, [d.strip() for d in dest.split(",")], msg.as_string())
    print("Email envoyé à", dest)
    return True

def charger_deja():
    try:
        with open(FICHIER_DEJA, "r", encoding="utf-8") as f:
            return list(json.load(f))
    except Exception:
        return []

def sauver_deja(liste):
    with open(FICHIER_DEJA, "w", encoding="utf-8") as f:
        json.dump(liste[-3000:], f)

# ----------------------------------------------------------------- WHATSAPP
def envoyer_whatsapp(infos):
    reglage = os.environ.get("CALLMEBOT", "").strip()
    if not reglage or not infos:
        return
    texte = ("🚨 *VEILLE Mali/Niger* — %d urgence(s)\n\n" % len(infos)
             + "\n\n————————\n\n".join(texte_whatsapp(a) for a in infos[:3]))[:1500]
    for dest in reglage.split(","):
        if ":" not in dest:
            continue
        tel, cle = dest.strip().split(":", 1)
        url = ("https://api.callmebot.com/whatsapp.php?phone=%s&text=%s&apikey=%s"
               % (quote(tel.strip()), quote(texte), quote(cle.strip())))
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                print("WhatsApp (CallMeBot) : réponse", r.status)
        except Exception as e:
            print("ERREUR WhatsApp (CallMeBot) ->", e)

def envoyer_ntfy(infos):
    """Alerte sur le téléphone via l'application ntfy (secret NTFY_TOPIC)."""
    sujet = os.environ.get("NTFY_TOPIC", "").strip()
    if not sujet or not infos:
        return
    for a in infos[:5]:
        texte = texte_whatsapp(a)
        req = urllib.request.Request(
            "https://ntfy.sh/" + quote(sujet),
            data=texte.encode("utf-8"),
            headers={"Priority": "high", "Tags": "rotating_light"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                print("ntfy : réponse", r.status)
        except Exception as e:
            print("ERREUR ntfy ->", e)

# ----------------------------------------------------------------- PRINCIPAL
def main():
    infos = collecter()
    nb_u = sum(1 for a in infos if a["niveau"] == "URGENT")
    print("Total :", len(infos), "infos dont", nb_u, "urgentes")
    maintenant = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")

    if MODE == "pc":
        with open("rapport.html", "w", encoding="utf-8") as f:
            f.write(page("Veille sécurité — " + maintenant, infos))
        print("rapport.html créé.")
        return

    deja = charger_deja()
    nouvelles = [a for a in infos if a["id"] not in deja]
    urgentes = [a for a in nouvelles if a["niveau"] == "URGENT"][:MAX_URGENTES]
    normales = [a for a in nouvelles if a["niveau"] != "URGENT"][:MAX_NORMALES]
    messages_wa = lire_whatsapp(deja)[:30]
    transcrire_medias(messages_wa)
    if MODE == "urgent":
        normales = []
        messages_wa = [a for a in messages_wa if a["niveau"] == "URGENT"]
    choisies = messages_wa + urgentes + normales
    if not choisies:
        print("Rien de nouveau : aucun email envoyé.")
        return
    enrichir_articles(choisies)
    resumer_en_francais(choisies)
    for i, a in enumerate(choisies, 1):
        a["num"] = i
    images = preparer_images(choisies)
    audios = []
    total_audio = 0
    for a in choisies:
        noms = []
        for k, (nom_o, mime, data) in enumerate(a.get("_audios_a_joindre", []), 1):
            if total_audio + len(data) > TAILLE_MAX_AUDIOS:
                break
            ext = os.path.splitext(nom_o)[1] or ".opus"
            nom = "vocal-%d%s%s" % (a["num"], ("-%d" % k) if k > 1 else "", ext)
            audios.append((nom, mime, data))
            noms.append(nom)
            total_audio += len(data)
        if noms:
            a["fichiers_audio"] = noms
    sujet ="VEILLE Mali/Niger — %d urgente(s), %d autre(s), %d WhatsApp — %s" % (
        len(urgentes), len(normales), len(messages_wa), maintenant)
    if urgentes:
        sujet = "🚨 " + sujet
    if envoyer(sujet, page("Veille sécurité — " + maintenant, choisies), images, audios):
        deja += [a["id"] for a in choisies]
        sauver_deja(deja)
        urgences = [a for a in choisies if a["niveau"] == "URGENT"
                    and (WHATSAPP_ENVOI_GROUPES or not a.get("wa"))]
        envoyer_whatsapp(urgences)
        envoyer_ntfy(urgences)

if __name__ == "__main__":
    main()
