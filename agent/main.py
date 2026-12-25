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
MUSIQUES = RACINE / "musiques"


def _est_image(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() in visuels.EXTENSIONS


def prochaines_photos() -> tuple[Path, list, str] | None:
    """Prochain élément de photos/a_publier/ : une photo seule, ou un dossier = une série publiée ensemble.
    Renvoie (élément, liste des photos, note)."""
    for element in sorted(A_PUBLIER.iterdir(), key=lambda p: p.name.lower()):
        if _est_image(element):
            note = element.with_suffix(".txt")
            return element, [element], note.read_text(encoding="utf-8").strip() if note.exists() else ""
        if element.is_dir():
            photos = sorted((p for p in element.iterdir() if _est_image(p)), key=lambda p: p.name.lower())
            if photos:
                notes = [n.read_text(encoding="utf-8").strip() for n in sorted(element.glob("*.txt"))]
                return element, photos, "\n".join(notes)
    return None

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

    # 1. Contenu : vraies photos s'il en reste, sinon visuels IA réalistes
    suivant = prochaines_photos()
    fournisseurs_image = []
    if suivant:
        source = "photo"
        element, fichiers, note = suivant
        print(f"Vraie(s) photo(s) : {element.name} ({len(fichiers)} image(s))")
        images = [visuels.ouvrir_photo(f) for f in fichiers]
        contenu = texte.depuis_photos(cfg, produits, images, note, hist)
        produit_nom, pilier = contenu.get("produit"), "photo"
    else:
        source, element = "ia", None
        nb_ia = sum(1 for h in hist if h.get("source") == "ia")
        pilier = cfg["piliers"][nb_ia % len(cfg["piliers"])]
        produit = produit_le_moins_recent(produits, hist)
        produit_nom = produit["nom"]
        nb_images = max(1, min(int(cfg.get("nb_images_ia", 1)), 10))
        print(f"Visuel IA : {pilier} / {produit_nom} ({nb_images} image(s))")
        contenu = texte.depuis_ia(cfg, produits, produit, pilier, hist, nb_images)
        images = []
        for prompt in contenu["prompts_image"]:
            img, fournisseur = visuels.generer_image_ia(prompt, contenu.get("couleur_image", ""), cfg.get("images"))
            images.append(img)
            fournisseurs_image.append(fournisseur)

    legende, titre_tiktok = texte.assembler(cfg, contenu, source)
    print(f"Sujet : {contenu.get('sujet')}\n\n{legende}\n")

    # 2. Visuels : images 4:5 pour Instagram, vidéo 9:16 pour TikTok
    temp = Path(tempfile.mkdtemp())
    dossier = RACINE / ("sortie" if test else "medias")
    images_ig, images_tk = [], []
    for i, img in enumerate(images, 1):
        suffixe = "" if len(images) == 1 else f"_{i}"
        images_ig.append(visuels.enregistrer_jpeg(visuels.format_instagram(img), dossier / f"{aujourdhui}{suffixe}.jpg"))
        images_tk.append(visuels.enregistrer_jpeg(visuels.format_tiktok(img), temp / f"tiktok{suffixe}.jpg"))
    musique = visuels.choisir_musique(MUSIQUES, [h.get("musique") for h in hist if h.get("musique")])
    print(f"Musique : {musique.name if musique else 'aucune (dossier musiques/ vide)'}")
    video = visuels.creer_video(images_tk, (dossier if test else temp) / f"{aujourdhui}.mp4",
                                musique, cfg.get("video"))
    if test:
        apercu = legende
        apercu += f"\n\n---\nMusique : {musique.name if musique else 'aucune'}"
        if source == "ia":
            apercu += f"\nImages : {', '.join(fournisseurs_image)}\nCouleurs : {contenu.get('couleur_image')}"
            for i, prompt in enumerate(contenu["prompts_image"], 1):
                apercu += f"\nPrompt {i} : {prompt}"
        (dossier / f"{aujourdhui}.txt").write_text(apercu, encoding="utf-8")
        print(f"Mode test : aperçu dans {dossier}. Rien n'a été publié.")
        return 0

    # 3. Mise en ligne de l'image pour qu'Instagram puisse la lire
    sha = commit_push(f"Média du {aujourdhui}")
    depot = os.environ["GITHUB_REPOSITORY"]
    images_url = [f"https://raw.githubusercontent.com/{depot}/{sha}/medias/{f.name}" for f in images_ig]
    for url in images_url:
        for _ in range(12):
            if requests.head(url, timeout=30).status_code == 200:
                break
            time.sleep(5)

    # 4. Publication, chaque réseau indépendamment
    resultat = {"date": aujourdhui, "heure": f"{maintenant:%H:%M}", "source": source,
                "pilier": pilier, "produit": produit_nom, "sujet": contenu.get("sujet"),
                "photo": element.name if element else None, "images_ia": fournisseurs_image or None,
                "musique": musique.name if musique else None, "medias": [f"medias/{f.name}" for f in images_ig]}
    erreurs = []

    try:
        token = instagram.rafraichir(os.environ["IG_TOKEN"])
        enregistrer_secret("IG_TOKEN", token)
        resultat["instagram"] = instagram.publier(token, images_url, legende)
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
    if element and resultat["publie"]:
        PUBLIEES.mkdir(parents=True, exist_ok=True)
        a_ranger = [element] if element.is_dir() else [element, element.with_suffix(".txt")]
        for f in a_ranger:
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
