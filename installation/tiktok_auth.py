"""Obtenir le refresh token TikTok. À lancer UNE fois sur votre PC.

    python installation/tiktok_auth.py

Il faut l'URL de redirection déclarée dans l'app TikTok (Login Kit → Redirect URI).
"""
import secrets
import urllib.parse
import webbrowser

import requests

client_key = input("Client key : ").strip()
client_secret = input("Client secret : ").strip()
redirect_uri = input("Redirect URI (exactement celle déclarée dans l'app) : ").strip()

etat = secrets.token_urlsafe(16)
url = "https://www.tiktok.com/v2/auth/authorize/?" + urllib.parse.urlencode({
    "client_key": client_key,
    "scope": "user.info.basic,video.publish",
    "response_type": "code",
    "redirect_uri": redirect_uri,
    "state": etat,
})
print("\nLe navigateur va s'ouvrir. Autorisez l'app avec votre compte TikTok.")
print("Vous serez renvoyé vers l'URL de redirection (la page peut afficher une erreur, c'est normal).")
print("Copiez l'adresse COMPLÈTE de cette page dans la barre du navigateur.\n")
webbrowser.open(url)

retour = input("Adresse de la page de retour : ").strip()
params = urllib.parse.parse_qs(urllib.parse.urlparse(retour).query)
if params.get("state", [""])[0] != etat:
    raise SystemExit("Le paramètre state ne correspond pas : recommencez.")
code = params["code"][0]

r = requests.post("https://open.tiktokapis.com/v2/oauth/token/", data={
    "client_key": client_key,
    "client_secret": client_secret,
    "code": code,
    "grant_type": "authorization_code",
    "redirect_uri": redirect_uri,
}, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=60)
d = r.json()
if "refresh_token" not in d:
    raise SystemExit(f"Échec : {d}")

print("\nOK. Scopes accordés :", d.get("scope"))
print("\nCopiez cette valeur dans le secret GitHub TIKTOK_REFRESH_TOKEN :\n")
print(d["refresh_token"])
