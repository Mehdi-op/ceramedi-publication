"""Agent de publication quotidienne Instagram + TikTok.

Variables d'environnement :
  TEST=1    génère le post dans sortie/ sans rien publier ni modifier le dépôt
  FORCE=1   publie tout de suite, sans vérifier l'heure ni si un post est déjà sorti aujourd'hui
"""
import os
import shutil
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

import instagram
import texte
import tiktok
import visuels
from outils import (RACINE, annoter_erreur, charger_historique, charger_yaml,
                    commit_push, enregistrer_historique, enregistrer_secret)

A_PUBLIER = RACINE / "photos" / "a_publier"
PUBLIEES = RACINE / "photos" / "publiees"


def prochaine_photo() -> Path | None:
    photos = sorted(p for p in A_PUBLIER.glob("*") if p.suffix.lower() in visuels.EXTENSIONS)
    return photos[0] if photos else None


def produit_le_moins_recent(produits: list, hist: list) -> dict:
    def dernier_passage(p):
        for i in range(len(hist) - 1, -1, -1):
            if hist[i].get("produit") == p["nom"]:
                return i
        return -1
    return min(produits, key=dernier_passage)


def main() -> int:
    cfg = charger_yaml("config.yaml")
    produits = [p for p in charger_yaml("produits.yaml").get("produits", []) if p.get("actif", True)]
    hist = charger_historique()
    test = os.environ.get("TEST") == "1"
    force = os.environ.get("FORCE") == "1"
    maintenant = datetime.now(ZoneInfo(cfg.get("fuseau", "Europe/Paris")))
    aujourdhui = maintenant.date().isoformat()

    if not cfg.get("actif", True) and not test:
        print("Agent désactivé dans config.yaml (actif: false).")
        return 0
    if not (test or force):
        if maintenant.hour < int(cfg.get("heure_publication", 18)):
            print(f"Il est {maintenant:%H:%M}, trop tôt : rien à faire.")
            return 0
        if any(h.get("date") == aujourdhui and h.get("publie") for h in hist):
            print("Le post du jour est déjà publié.")
            return 0
    if not produits:
        print("Aucun produit actif dans produits.yaml.")
        return 1

    # 1. Contenu : vraie photo s'il en reste, sinon visuel IA réaliste
    photo = prochaine_photo()
    fournisseur_image = None
    if photo:
        source = "photo"
        print(f"Vraie photo : {photo.name}")
        image = visuels.ouvrir_photo(photo)
        note_fichier = photo.with_suffix(".txt")
        note = note_fichier.read_text(encoding="utf-8").strip() if note_fichier.exists() else ""
        contenu = texte.depuis_photo(cfg, produits, image, note, hist)
        produit_nom, pilier = contenu.get("produit"), "photo"
    else:
        source = "ia"
        nb_ia = sum(1 for h in hist if h.get("source") == "ia")
        pilier = cfg["piliers"][nb_ia % len(cfg["piliers"])]
        produit = produit_le_moins_recent(produits, hist)
        produit_nom = produit["nom"]
        print(f"Visuel IA : {pilier} / {produit_nom}")
        contenu = texte.depuis_ia(cfg, produits, produit, pilier, hist)
        image, fournisseur_image = visuels.generer_image_ia(contenu["prompt_image"], contenu.get("couleur_image", ""), cfg.get("images"))

    legende, titre_tiktok = texte.assembler(cfg, contenu, source)
    print(f"Sujet : {contenu.get('sujet')}\n\n{legende}\n")

    # 2. Visuels
    temp = Path(tempfile.mkdtemp())
    dossier = RACINE / ("sortie" if test else "medias")
    image_ig = visuels.enregistrer_jpeg(visuels.format_instagram(image), dossier / f"{aujourdhui}.jpg")
    image_tk = visuels.enregistrer_jpeg(visuels.format_tiktok(image), temp / "tiktok.jpg")
    video = visuels.creer_video(image_tk, (dossier if test else temp) / f"{aujourdhui}.mp4")

    if test:
        apercu = legende
        if contenu.get("prompt_image"):
            apercu += f"\n\n---\nImage : {fournisseur_image}\nPrompt de l'image : {contenu['prompt_image']}\nCouleurs : {contenu.get('couleur_image')}"
        (dossier / f"{aujourdhui}.txt").write_text(apercu, encoding="utf-8")
        print(f"Mode test : aperçu dans {dossier}. Rien n'a été publié.")
        return 0

    # 3. Mise en ligne de l'image pour qu'Instagram puisse la lire
    sha = commit_push(f"Média du {aujourdhui}")
    depot = os.environ["GITHUB_REPOSITORY"]
    image_url = f"https://raw.githubusercontent.com/{depot}/{sha}/medias/{image_ig.name}"
    for _ in range(12):
        if requests.head(image_url, timeout=30).status_code == 200:
            break
        time.sleep(5)

    # 4. Publication, chaque réseau indépendamment
    resultat = {"date": aujourdhui, "heure": f"{maintenant:%H:%M}", "source": source,
                "pilier": pilier, "produit": produit_nom, "sujet": contenu.get("sujet"),
                "photo": photo.name if photo else None, "image_ia": fournisseur_image, "media": f"medias/{image_ig.name}"}
    erreurs = []

    try:
        token = instagram.rafraichir(os.environ["IG_TOKEN"])
        enregistrer_secret("IG_TOKEN", token)
        resultat["instagram"] = instagram.publier(token, image_url, legende)
        print(f"Instagram : publié ({resultat['instagram']})")
    except Exception as e:
        traceback.print_exc()
        annoter_erreur("Instagram", f"{type(e).__name__}: {e}")
        resultat["instagram_erreur"] = str(e)[:500]
        erreurs.append("Instagram")

    try:
        acces, refresh = tiktok.rafraichir(os.environ["TIKTOK_CLIENT_KEY"],
                                           os.environ["TIKTOK_CLIENT_SECRET"],
                                           os.environ["TIKTOK_REFRESH_TOKEN"])
        enregistrer_secret("TIKTOK_REFRESH_TOKEN", refresh)
        resultat["tiktok"] = tiktok.publier(acces, video, titre_tiktok,
                                            cfg.get("tiktok", {}).get("confidentialite", "SELF_ONLY"),
                                            ia=(source == "ia"))
        print(f"TikTok : envoyé ({resultat['tiktok']})")
    except Exception as e:
        traceback.print_exc()
        annoter_erreur("TikTok", f"{type(e).__name__}: {e}")
        resultat["tiktok_erreur"] = str(e)[:500]
        erreurs.append("TikTok")

    # 5. Historique et rangement de la photo
    resultat["publie"] = len(erreurs) < 2
    if photo and resultat["publie"]:
        PUBLIEES.mkdir(parents=True, exist_ok=True)
        for f in (photo, photo.with_suffix(".txt")):
            if f.exists():
                shutil.move(str(f), PUBLIEES / f.name)
    hist.append(resultat)
    enregistrer_historique(hist)
    commit_push(f"Post du {aujourdhui}" + (f" (échec : {', '.join(erreurs)})" if erreurs else ""))

    if erreurs:
        print(f"Échec sur : {', '.join(erreurs)}")
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        annoter_erreur("Agent", f"{type(e).__name__}: {e}\n\n{traceback.format_exc()[-2500:]}")
        raise
