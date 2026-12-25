"""Publication Instagram (API Instagram avec connexion Instagram) : image seule ou carrousel."""
import time
from pathlib import Path

from outils import ErreurAPI, http

API = "https://graph.instagram.com/v23.0"


def rafraichir(token: str) -> str:
    """Prolonge le token longue durée de 60 jours."""
    r = http("GET", "https://graph.instagram.com/refresh_access_token",
             params={"grant_type": "ig_refresh_token", "access_token": token})
    return r.json()["access_token"]


def _attendre(token: str, conteneur: str, essais: int = 30) -> None:
    for _ in range(essais):
        d = http("GET", f"{API}/{conteneur}",
                 params={"fields": "status_code,status", "access_token": token}).json()
        etat = d.get("status_code")
        if etat == "FINISHED":
            return
        if etat in ("ERROR", "EXPIRED"):
            raise ErreurAPI(f"Instagram a refusé le média (état {etat} : {d.get('status')})")
        time.sleep(5)
    raise ErreurAPI(f"Instagram : média toujours en traitement après {essais * 5} s")


def verifier(token: str) -> str:
    """Lecture seule : renvoie le nom du compte si le token fonctionne avec l'API Instagram."""
    d = http("GET", f"{API}/me", params={"fields": "user_id,username,account_type",
                                         "access_token": token}).json()
    if d.get("account_type") and d["account_type"] not in ("BUSINESS", "MEDIA_CREATOR"):
        raise ErreurAPI(f"@{d.get('username')} n'est pas un compte professionnel ({d['account_type']})")
    return d.get("username", "?")


def _uid(token: str) -> str:
    return http("GET", f"{API}/me", params={"fields": "user_id", "access_token": token}).json()["user_id"]


def _publier_video(token: str, video: Path, media_type: str, **champs) -> str:
    """Envoi direct du fichier vidéo à Instagram (envoi « resumable »), sans URL publique."""
    uid = _uid(token)
    d = http("POST", f"{API}/{uid}/media", data={
        "media_type": media_type, "upload_type": "resumable", **champs, "access_token": token,
    }).json()
    conteneur = d["id"]
    uri = d.get("uri") or f"https://rupload.facebook.com/ig-api-upload/v23.0/{conteneur}"
    taille = video.stat().st_size
    http("POST", uri, data=video.read_bytes(), timeout=300, headers={
        "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(taille),
    })
    _attendre(token, conteneur, essais=72)  # traitement vidéo : jusqu'à 6 min
    return http("POST", f"{API}/{uid}/media_publish",
                data={"creation_id": conteneur, "access_token": token}).json()["id"]


def publier_reel(token: str, video: Path, legende: str, dans_le_fil: bool = True) -> str:
    return _publier_video(token, video, "REELS", caption=legende,
                          share_to_feed="true" if dans_le_fil else "false")


def publier_story(token: str, video: Path) -> str:
    return _publier_video(token, video, "STORIES")


def _conteneur(token: str, uid: str, **champs) -> str:
    return http("POST", f"{API}/{uid}/media", data={**champs, "access_token": token}).json()["id"]


def publier(token: str, images_url: list, legende: str) -> str:
    """Une URL : post simple. Plusieurs (2 à 10) : carrousel."""
    uid = _uid(token)
    images_url = images_url[:10]

    if len(images_url) == 1:
        conteneur = _conteneur(token, uid, image_url=images_url[0], caption=legende)
    else:
        enfants = []
        for url in images_url:
            enfant = _conteneur(token, uid, image_url=url, is_carousel_item="true")
            _attendre(token, enfant)
            enfants.append(enfant)
        conteneur = _conteneur(token, uid, media_type="CAROUSEL",
                               children=",".join(enfants), caption=legende)
    _attendre(token, conteneur)

    return http("POST", f"{API}/{uid}/media_publish",
                data={"creation_id": conteneur, "access_token": token}).json()["id"]
