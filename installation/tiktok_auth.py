"""Obtenir le refresh token TikTok. À lancer UNE fois sur votre PC (rien à installer) :

    python installation/tiktok_auth.py

Il faut la Client key, le Client secret et la Redirect URI déclarée dans l'app TikTok
(Login Kit → Redirect URI), tous pris dans la Sandbox tant que l'app n'est pas validée.
Le refresh token affiché à la fin va UNIQUEMENT dans le secret GitHub TIKTOK_REFRESH_TOKEN.
"""
import getpass
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

client_key = input("Client key : ").strip()
client_secret = getpass.getpass("Client secret (ne s'affiche pas quand vous tapez ou collez) : ").strip()
# Dans certains terminaux Windows, le collage (Ctrl+V) ne fonctionne pas dans une saisie masquée :
# on vérifie la longueur et, si besoin, on redemande en saisie visible.
if len(client_secret) < 20 or any(ord(c) < 32 for c in client_secret):
    print(f"Le secret saisi semble incomplet ({len(client_secret)} caractère(s)). Collez-le ici (il sera visible) :")
    client_secret = input("Client secret : ").strip()
print(f"Client key : {len(client_key)} caractères, Client secret : {len(client_secret)} caractères.")
redirect_uri = input("Redirect URI (exactement celle déclarée dans l'app, ex. https://ceramedi.com/fr/) : ").strip()

scopes = input("Autorisations [user.info.basic,video.upload] : ").strip() or "user.info.basic,video.upload"

etat = secrets.token_urlsafe(16)
url = "https://www.tiktok.com/v2/auth/authorize/?" + urllib.parse.urlencode({
    "client_key": client_key,
    "scope": scopes,
    "response_type": "code",
    "redirect_uri": redirect_uri,
    "state": etat,
})
print("\nLe navigateur va s'ouvrir. Connectez-vous avec le compte TikTok CeraMedi et autorisez l'app.")
print("Vous arriverez ensuite sur votre site (ceramedi.com) : c'est normal.")
print("Copiez alors l'adresse COMPLÈTE de cette page (barre d'adresse du navigateur), elle contient « code= ».\n")
print("Si le navigateur ne s'ouvre pas, copiez ce lien dans le navigateur :\n" + url + "\n")
webbrowser.open(url)

retour = input("Adresse de la page de retour : ").strip()
params = urllib.parse.parse_qs(urllib.parse.urlparse(retour).query)
if "error" in params:
    raise SystemExit(f"TikTok a refusé l'autorisation : {params.get('error')} {params.get('error_description')}")
if params.get("state", [""])[0] != etat:
    raise SystemExit("Le paramètre state ne correspond pas : relancez le script et recommencez.")
code = params["code"][0]

donnees = urllib.parse.urlencode({
    "client_key": client_key,
    "client_secret": client_secret,
    "code": code,
    "grant_type": "authorization_code",
    "redirect_uri": redirect_uri,
}).encode()
requete = urllib.request.Request("https://open.tiktokapis.com/v2/oauth/token/", data=donnees,
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
# Connexion directe, sans le proxy éventuel du réseau
ouvreur = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    with ouvreur.open(requete, timeout=60) as r:
        d = json.load(r)
except urllib.error.HTTPError as e:
    raise SystemExit(f"Échec HTTP {e.code} : {e.read().decode(errors='replace')[:500]}")
if "refresh_token" not in d:
    raise SystemExit(f"Échec : {d}")

print("\nOK. Autorisations accordées :", d.get("scope"))
print("Compte autorisé (open_id) :", d.get("open_id"))
print("\nCopiez la valeur ci-dessous dans le secret GitHub TIKTOK_REFRESH_TOKEN (et nulle part ailleurs) :\n")
print(d["refresh_token"])
