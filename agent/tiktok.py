"""Publication TikTok (Content Posting API, envoi direct du fichier)."""
import os
import time
from pathlib import Path

from outils import ErreurAPI, http

API = "https://open.tiktokapis.com/v2"


def rafraichir(client_key: str, client_secret: str, refresh_token: str) -> tuple[str, str]:
    """Renvoie (access_token valable 24 h, nouveau refresh_token)."""
    d = http("POST", f"{API}/oauth/token/", data={
        "client_key": client_key, "client_secret": client_secret,
        "grant_type": "refresh_token", "refresh_token": refresh_token,
    }, headers={"Content-Type": "application/x-www-form-urlencoded"}).json()
    if "access_token" not in d:
        raise ErreurAPI(f"TikTok, renouvellement du token refusé : {d.get('error_description') or d}")
    return d["access_token"], d.get("refresh_token", refresh_token)


def _post(token: str, chemin: str, corps: dict) -> dict:
    d = http("POST", f"{API}{chemin}", json=corps, headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=UTF-8",
    }).json()
    if d.get("error", {}).get("code", "ok") != "ok":
        raise ErreurAPI(f"TikTok {chemin} : {d['error']}")
    return d.get("data", {})


def verifier(token: str) -> str:
    """Lecture seule : compte autorisé et permissions accordées (rien n'est publié)."""
    d = http("GET", f"{API}/user/info/", params={"fields": "open_id,display_name"},
             headers={"Authorization": f"Bearer {token}"}).json()
    if d.get("error", {}).get("code", "ok") != "ok":
        raise ErreurAPI(f"TikTok /user/info/ : {d['error']}")
    return f"compte « {d.get('data', {}).get('user', {}).get('display_name', '?')} »"


def _envoyer(token: str, chemin_init: str, corps: dict, video: Path) -> str:
    """Init + envoi du fichier en un morceau. Renvoie le publish_id."""
    taille = os.path.getsize(video)
    corps["source_info"] = {"source": "FILE_UPLOAD", "video_size": taille,
                            "chunk_size": taille, "total_chunk_count": 1}
    init = _post(token, chemin_init, corps)
    http("PUT", init["upload_url"], attendu=(200, 201), data=video.read_bytes(), headers={
        "Content-Type": "video/mp4",
        "Content-Length": str(taille),
        "Content-Range": f"bytes 0-{taille - 1}/{taille}",
    }, timeout=300)
    return init["publish_id"]


def envoyer_brouillon(token: str, video: Path) -> str:
    """Envoie la vidéo dans la boîte de réception TikTok du compte (brouillon, scope video.upload).
    Le compte reçoit une notification et publie lui-même depuis l'application TikTok."""
    publish_id = _envoyer(token, "/post/publish/inbox/video/init/", {}, video)
    for _ in range(40):
        statut = _post(token, "/post/publish/status/fetch/", {"publish_id": publish_id})
        etat = statut.get("status")
        if etat in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            return publish_id
        if etat == "FAILED":
            raise ErreurAPI(f"TikTok : envoi du brouillon échoué ({statut.get('fail_reason')})")
        time.sleep(8)
    print("TikTok : traitement encore en cours, le brouillon devrait arriver sous peu.")
    return publish_id


def publier(token: str, video: Path, titre: str, confidentialite: str, ia: bool) -> str:
    # Obligatoire avant chaque publication : niveaux de confidentialité autorisés.
    options = _post(token, "/post/publish/creator_info/query/", {}).get("privacy_level_options", [])
    if confidentialite not in options:
        print(f"TikTok : « {confidentialite} » non autorisé ({options}), repli sur SELF_ONLY.")
        confidentialite = "SELF_ONLY"

    publish_id = _envoyer(token, "/post/publish/video/init/", {
        "post_info": {
            "title": titre,
            "privacy_level": confidentialite,
            "disable_comment": False,
            "disable_duet": False,
            "disable_stitch": False,
            "is_aigc": False,     # pas d'étiquette « contenu généré par IA » (choix de l'utilisateur)
        },
    }, video)
    for _ in range(40):
        statut = _post(token, "/post/publish/status/fetch/", {"publish_id": publish_id})
        etat = statut.get("status")
        if etat == "PUBLISH_COMPLETE":
            return publish_id
        if etat == "FAILED":
            raise ErreurAPI(f"TikTok : publication échouée ({statut.get('fail_reason')})")
        time.sleep(8)
    print("TikTok : traitement encore en cours, la vidéo devrait apparaître sous peu.")
    return publish_id
