"""Fonctions communes : chemins, lecture des fichiers, appels HTTP sans fuite de token."""
import json
import os
import re
import subprocess
import time
from datetime import date, timedelta
from pathlib import Path

import requests
import yaml

RACINE = Path(__file__).resolve().parent.parent
HISTORIQUE = RACINE / "data" / "historique.json"


class ErreurAPI(Exception):
    pass


def charger_yaml(nom: str) -> dict:
    with open(RACINE / nom, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def charger_historique() -> list:
    if HISTORIQUE.exists():
        return json.loads(HISTORIQUE.read_text(encoding="utf-8") or "[]")
    return []


def enregistrer_historique(hist: list) -> None:
    HISTORIQUE.parent.mkdir(parents=True, exist_ok=True)
    HISTORIQUE.write_text(json.dumps(hist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def http(methode: str, url: str, *, attendu=(200,), **kwargs) -> requests.Response:
    """Requête HTTP dont les erreurs ne recopient jamais l'URL (qui peut contenir un token)."""
    kwargs.setdefault("timeout", 120)
    try:
        r = requests.request(methode, url, **kwargs)
    except requests.RequestException as e:
        raise ErreurAPI(f"{methode} {url.split('?')[0]} : {type(e).__name__}") from None
    if r.status_code not in attendu:
        raise ErreurAPI(f"{methode} {url.split('?')[0]} : HTTP {r.status_code} {r.text[:500]}")
    return r


def annoter_erreur(titre: str, message: str) -> None:
    """Affiche l'erreur en annotation GitHub Actions (visible sur la page du run, secrets masqués)."""
    message = message.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::error title={titre}::{message[:3000]}")


def enregistrer_secret(nom: str, valeur: str) -> None:
    """Masque la valeur dans les journaux et la note pour l'étape qui met à jour les secrets GitHub."""
    print(f"::add-mask::{valeur}")
    fichier = os.environ.get("FICHIER_SECRETS")
    if fichier:
        with open(fichier, "a", encoding="utf-8") as f:
            f.write(f"{nom}={valeur}\n")


def nettoyer_medias(aujourdhui: str, jours: int = 7) -> list:
    """Supprime de medias/ les images de plus de `jours` jours (date lue dans le nom du fichier :
    2026-12-29_1.jpg, astuce_2026-12-29.jpg...). Instagram les a déjà copiées à la publication ;
    seuls les rattrapages du jour en ont besoin. Renvoie les fichiers supprimés."""
    if jours <= 0:
        return []
    limite = date.fromisoformat(aujourdhui) - timedelta(days=jours)
    supprimes = []
    for f in sorted((RACINE / "medias").glob("*")):
        m = re.search(r"(\d{4}-\d{2}-\d{2})", f.name)
        if f.is_file() and m and date.fromisoformat(m.group(1)) < limite:
            f.unlink()
            supprimes.append(f.name)
    if supprimes:
        print(f"Ménage de medias/ : {len(supprimes)} image(s) de plus de {jours} jours supprimée(s).")
    return supprimes


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=RACINE, check=True,
                          capture_output=True, text=True).stdout.strip()


def commit_push(message: str) -> str:
    """Commit de tout ce qui a changé, push, et renvoie le SHA du commit."""
    git("add", "-A")
    if git("status", "--porcelain"):
        git("commit", "-m", message)
        for essai in range(4):   # le dépôt a pu changer pendant l'exécution : on récupère et on réessaie
            try:
                git("push")
                break
            except subprocess.CalledProcessError as e:
                if essai == 3:
                    raise RuntimeError(f"git push refusé : {e.stderr.strip()[:300]}") from e
                print(f"Push refusé (dépôt modifié entre-temps), nouvel essai {essai + 1} après mise à jour")
                git("pull", "--rebase", "origin", git("rev-parse", "--abbrev-ref", "HEAD"))
                time.sleep(3)
    return git("rev-parse", "HEAD")
