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
    """Lecture seule : compte autorisé et niveaux de confidentialité possibles (rien n'est publié)."""
    d = _post(token, "/post/publish/creator_info/query/", {})
    nom = d.get("creator_username") or d.get("creator_nickname") or "?"
    return f"@{nom}, confidentialités autorisées : {', '.join(d.get('privacy_level_options', [])) or '?'}"


def publier(token: str, video: Path, titre: str, confidentialite: str, ia: bool) -> str:
    # Obligatoire avant chaque publication : niveaux de confidentialité autorisés.
    options = _post(token, "/post/publish/creator_info/query/", {}).get("privacy_level_options", [])
    if confidentialite not in options:
        print(f"TikTok : « {confidentialite} » non autorisé ({options}), repli sur SELF_ONLY.")
        confidentialite = "SELF_ONLY"

    taille = os.path.getsize(video)
    init = _post(token, "/post/publish/video/init/", {
        "post_info": {
            "title": titre,
            "privacy_level": confidentialite,
            "disable_comment": False,
            "disable_duet": False,
            "disable_stitch": False,
            "is_aigc": ia,
        },
        "source_info": {"source": "FILE_UPLOAD", "video_size": taille,
                        "chunk_size": taille, "total_chunk_count": 1},
    })

    http("PUT", init["upload_url"], attendu=(200, 201), data=video.read_bytes(), headers={
        "Content-Type": "video/mp4",
        "Content-Length": str(taille),
        "Content-Range": f"bytes 0-{taille - 1}/{taille}",
    }, timeout=300)

    publish_id = init["publish_id"]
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
