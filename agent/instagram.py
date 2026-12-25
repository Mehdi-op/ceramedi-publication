"""Publication Instagram (API Instagram avec connexion Instagram)."""
import time

from outils import ErreurAPI, http

API = "https://graph.instagram.com/v23.0"


def rafraichir(token: str) -> str:
    """Prolonge le token longue durée de 60 jours."""
    r = http("GET", "https://graph.instagram.com/refresh_access_token",
             params={"grant_type": "ig_refresh_token", "access_token": token})
    return r.json()["access_token"]


def publier(token: str, image_url: str, legende: str) -> str:
    uid = http("GET", f"{API}/me", params={"fields": "user_id", "access_token": token}).json()["user_id"]

    conteneur = http("POST", f"{API}/{uid}/media", data={
        "image_url": image_url, "caption": legende, "access_token": token,
    }).json()["id"]

    for _ in range(30):
        etat = http("GET", f"{API}/{conteneur}",
                    params={"fields": "status_code", "access_token": token}).json().get("status_code")
        if etat == "FINISHED":
            break
        if etat in ("ERROR", "EXPIRED"):
            raise ErreurAPI(f"Instagram a refusé le média (état {etat})")
        time.sleep(5)
    else:
        raise ErreurAPI("Instagram : média toujours en traitement après 2 min 30")

    return http("POST", f"{API}/{uid}/media_publish",
                data={"creation_id": conteneur, "access_token": token}).json()["id"]
