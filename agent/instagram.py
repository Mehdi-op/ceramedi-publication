"""Publication Instagram : post (image ou carrousel), Reel et Story.

Accepte les deux types de token de Meta, détectés automatiquement :
- « instagram » : API Instagram avec connexion Instagram (graph.instagram.com), renouvelable ;
- « facebook »  : API Instagram via Facebook / connexion unifiée (graph.facebook.com).
"""
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from outils import ErreurAPI, http

VERSION = "v23.0"
API_IG = f"https://graph.instagram.com/{VERSION}"
API_FB = f"https://graph.facebook.com/{VERSION}"


@dataclass
class Compte:
    token: str
    api: str
    uid: str
    username: str
    mode: str                         # "instagram" ou "facebook"
    expire: datetime | None = None    # None = inconnu ou sans expiration


def _get(url: str, token: str, **params) -> dict:
    return http("GET", url, params={**params, "access_token": token}).json()


def _connecter_facebook(token: str) -> Compte:
    expire, uid = None, os.environ.get("IG_USER_ID") or None
    diagnostic = []
    try:
        d = _get(f"{API_FB}/debug_token", token, input_token=token).get("data", {})
        diagnostic.append(f"type={d.get('type')} scopes={d.get('scopes')} "
                          f"granular={[(s.get('scope'), len(s.get('target_ids', []))) for s in d.get('granular_scopes', [])]}")
        if d.get("expires_at"):
            expire = datetime.fromtimestamp(d["expires_at"], tz=timezone.utc)
        if not uid:
            for s in d.get("granular_scopes", []):
                if s.get("scope") in ("instagram_content_publish", "instagram_basic") and s.get("target_ids"):
                    uid = s["target_ids"][0]
                    break
    except ErreurAPI as e:
        diagnostic.append(f"debug_token : {e}")
    # Autres pistes : pages Facebook reliées, puis comptes Instagram du portefeuille business
    pistes = [
        ("me/accounts", lambda: [p["instagram_business_account"]["id"] for p in
                                 _get(f"{API_FB}/me/accounts", token, fields="instagram_business_account").get("data", [])
                                 if p.get("instagram_business_account")]),
        ("me/businesses", lambda: [ig["id"] for b in
                                   _get(f"{API_FB}/me/businesses", token,
                                        fields="owned_instagram_accounts{id},instagram_business_accounts{id}").get("data", [])
                                   for champ in ("owned_instagram_accounts", "instagram_business_accounts")
                                   for ig in b.get(champ, {}).get("data", [])]),
    ]
    for nom, piste in pistes:
        if uid:
            break
        try:
            ids = piste()
            uid = ids[0] if ids else None
            diagnostic.append(f"{nom} : {len(ids)} compte(s)")
        except (ErreurAPI, KeyError) as e:
            diagnostic.append(f"{nom} : {str(e)[:200]}")
    if not uid:
        raise ErreurAPI("Token Facebook valide, mais aucun compte Instagram trouvé. "
                        "Ajoutez l'identifiant du compte dans le secret IG_USER_ID. "
                        "Diagnostic : " + " | ".join(diagnostic))
    username = _get(f"{API_FB}/{uid}", token, fields="username").get("username", "?")
    return Compte(token, API_FB, uid, username, "facebook", expire)


def connecter(token: str) -> Compte:
    """Détecte le type de token et trouve le compte Instagram à publier."""
    try:
        d = _get(f"{API_IG}/me", token, fields="user_id,username,account_type")
        if d.get("account_type") and d["account_type"] not in ("BUSINESS", "MEDIA_CREATOR"):
            raise ErreurAPI(f"@{d.get('username')} n'est pas un compte professionnel ({d['account_type']})")
        return Compte(token, API_IG, d["user_id"], d.get("username", "?"), "instagram")
    except ErreurAPI as e_ig:
        if "professionnel" in str(e_ig):
            raise
        try:
            return _connecter_facebook(token)
        except ErreurAPI as e_fb:
            raise ErreurAPI(f"Token refusé par les deux API Instagram. graph.instagram.com : {e_ig} "
                            f"| graph.facebook.com : {e_fb}") from None


def rafraichir(compte: Compte) -> Compte:
    """Token « instagram » : prolongé de 60 jours. Token « facebook » : inchangé (voir l'expiration)."""
    if compte.mode == "instagram":
        d = http("GET", "https://graph.instagram.com/refresh_access_token",
                 params={"grant_type": "ig_refresh_token", "access_token": compte.token}).json()
        compte.token = d["access_token"]
    return compte


def description(compte: Compte) -> str:
    fin = f"expire le {compte.expire:%d/%m/%Y}" if compte.expire else "sans date d'expiration connue"
    return f"@{compte.username} (API {compte.mode}, token {fin})"


def _attendre(compte: Compte, conteneur: str, essais: int = 30) -> None:
    for _ in range(essais):
        d = _get(f"{compte.api}/{conteneur}", compte.token, fields="status_code,status")
        etat = d.get("status_code")
        if etat == "FINISHED":
            return
        if etat in ("ERROR", "EXPIRED"):
            raise ErreurAPI(f"Instagram a refusé le média (état {etat} : {d.get('status')})")
        time.sleep(5)
    raise ErreurAPI(f"Instagram : média toujours en traitement après {essais * 5} s")


def _conteneur(compte: Compte, **champs) -> dict:
    return http("POST", f"{compte.api}/{compte.uid}/media",
                data={**champs, "access_token": compte.token}).json()


def _deja_publie(compte: Compte, conteneur: str) -> str | None:
    """Id du média si le conteneur a en fait été publié malgré une erreur de media_publish, sinon None."""
    try:
        time.sleep(5)
        if _get(f"{compte.api}/{conteneur}", compte.token, fields="status_code").get("status_code") != "PUBLISHED":
            return None
        recents = _get(f"{compte.api}/{compte.uid}/media", compte.token, fields="id", limit=1).get("data") or []
        return recents[0]["id"] if recents else "publié"
    except Exception:
        return None


def _publier_conteneur(compte: Compte, conteneur: str, essais: int = 8) -> str:
    """Publie le conteneur. Instagram répond parfois « média pas encore prêt » (code 9007 / 2207027)
    alors que son état est déjà FINISHED : on patiente et on réessaie."""
    for i in range(essais):
        try:
            return http("POST", f"{compte.api}/{compte.uid}/media_publish",
                        data={"creation_id": conteneur, "access_token": compte.token}).json()["id"]
        except ErreurAPI as e:
            publie = _deja_publie(compte, conteneur)
            if publie:      # Instagram répond parfois une erreur (ex. 403 « request limit ») alors qu'il a publié
                print(f"::warning title=Instagram::erreur renvoyée mais le média est bien publié ({publie}) : {str(e)[:200]}")
                return publie
            pas_pret = '"code":9007' in str(e) or "2207027" in str(e)
            if not pas_pret or i == essais - 1:
                raise
            print(f"Instagram : média pas encore prêt, nouvel essai dans {10 * (i + 1)} s")
            time.sleep(10 * (i + 1))


def _envoyer_video(compte: Compte, video: Path, essais: int = 3, **champs) -> str:
    """Envoi vidéo avec nouveaux essais : Instagram refuse parfois un envoi (ProcessingFailedError)
    qui passe la fois suivante. Chaque essai repart d'un conteneur neuf."""
    for i in range(essais):
        try:
            return _envoyer_video_une_fois(compte, video, **champs)
        except ErreurAPI as e:
            if i == essais - 1:
                raise
            print(f"::warning title=Envoi vidéo Instagram::essai {i + 1} refusé pour {video.name} "
                  f"({video.stat().st_size / 1e6:.0f} Mo) : {str(e)[-160:]} ; nouvel essai dans 30 s")
            time.sleep(30)


def _envoyer_video_une_fois(compte: Compte, video: Path, **champs) -> str:
    """Crée un conteneur vidéo et envoie le fichier directement (envoi « resumable »). Renvoie le conteneur."""
    d = _conteneur(compte, upload_type="resumable", **champs)
    conteneur = d["id"]
    uri = d.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{VERSION}/{conteneur}"
    taille = video.stat().st_size
    http("POST", uri, data=video.read_bytes(), timeout=300, headers={
        "Authorization": f"OAuth {compte.token}", "offset": "0", "file_size": str(taille),
    })
    _attendre(compte, conteneur, essais=72)  # traitement vidéo : jusqu'à 6 min
    return conteneur


def publier(compte: Compte, elements: list, legende: str) -> str:
    """Post du fil. elements : URL d'image (str) ou fichier vidéo 4:5 (Path).
    Un seul élément image : post simple. Plusieurs (2 à 10) : carrousel photos et vidéos."""
    elements = elements[:10]
    if len(elements) == 1 and isinstance(elements[0], str):
        conteneur = _conteneur(compte, image_url=elements[0], caption=legende)["id"]
    else:
        enfants = []
        for e in elements:
            if isinstance(e, Path):
                enfant = _envoyer_video(compte, e, media_type="VIDEO", is_carousel_item="true")
            else:
                enfant = _conteneur(compte, image_url=e, is_carousel_item="true")["id"]
                _attendre(compte, enfant)
            enfants.append(enfant)
        conteneur = _conteneur(compte, media_type="CAROUSEL",
                               children=",".join(enfants), caption=legende)["id"]
    _attendre(compte, conteneur)
    return _publier_conteneur(compte, conteneur)

def _publier_video(compte: Compte, video: Path, media_type: str, **champs) -> str:
    return _publier_conteneur(compte, _envoyer_video(compte, video, media_type=media_type, **champs))

def publier_reel(compte: Compte, video: Path, legende: str, dans_le_fil: bool = True) -> str:
    return _publier_video(compte, video, "REELS", caption=legende,
                          share_to_feed="true" if dans_le_fil else "false")


def publier_story(compte: Compte, video: Path) -> str:
    return _publier_video(compte, video, "STORIES")


def publier_story_image(compte: Compte, image_url: str) -> str:
    """Story à partir d'une image (URL publique, idéalement 1080 x 1920)."""
    conteneur = _conteneur(compte, image_url=image_url, media_type="STORIES")["id"]
    _attendre(compte, conteneur)
    return _publier_conteneur(compte, conteneur)
