"""Publication Instagram (API Instagram avec connexion Instagram) : image seule ou carrousel."""
import time

from outils import ErreurAPI, http

API = "https://graph.instagram.com/v23.0"


def rafraichir(token: str) -> str:
    """Prolonge le token longue durée de 60 jours."""
    r = http("GET", "https://graph.instagram.com/refresh_access_token",
             params={"grant_type": "ig_refresh_token", "access_token": token})
    return r.json()["access_token"]


def _attendre(token: str, conteneur: str) -> None:
    for _ in range(30):
        etat = http("GET", f"{API}/{conteneur}",
                    params={"fields": "status_code", "access_token": token}).json().get("status_code")
        if etat == "FINISHED":
            return
        if etat in ("ERROR", "EXPIRED"):
            raise ErreurAPI(f"Instagram a refusé le média (état {etat})")
        time.sleep(5)
    raise ErreurAPI("Instagram : média toujours en traitement après 2 min 30")


def _conteneur(token: str, uid: str, **champs) -> str:
    return http("POST", f"{API}/{uid}/media", data={**champs, "access_token": token}).json()["id"]


def publier(token: str, images_url: list, legende: str) -> str:
    """Une URL : post simple. Plusieurs (2 à 10) : carrousel."""
    uid = http("GET", f"{API}/me", params={"fields": "user_id", "access_token": token}).json()["user_id"]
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
