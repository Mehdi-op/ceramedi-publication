"""Astuce du jour : un conseil technique court sur la céramique, publié à 11 h sur Instagram
(post du fil + Story), sous forme d'image texte aux couleurs de CeraMedi.

Variables d'environnement : les mêmes que main.py (TEST=1 aperçu dans sortie/, FORCE=1 publier tout de suite).
"""
import json
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw, ImageFont

import instagram
import texte
from outils import RACINE, annoter_erreur, charger_yaml, commit_push, enregistrer_secret

HISTORIQUE = RACINE / "data" / "astuces.json"

# Couleurs du site ceramedi.com (static/css/style.css)
CREME = "#f7f2ea"        # --argile : blanc légèrement crème
ROUGE = "#a8492a"        # --terre : rouge terre cuite de CeraMedi
ROUGE_FONCE = "#8a3a20"  # --terre-fonce

POLICES = {
    "titre": ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", "C:/Windows/Fonts/georgiab.ttf"],
    "texte": ["/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", "C:/Windows/Fonts/georgia.ttf"],
    "etiquette": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"],
}

THEMES = [
    "préparation et stockage de la pâte plastique (pétrissage, conservation, humidité)",
    "tournage (centrage, ouverture, montée des parois, finitions)",
    "coulage (préparation de la barbotine, moules en plâtre, démoulage)",
    "séchage (lenteur, régularité, prévention des fissures et déformations)",
    "émaillage (application, épaisseur, nettoyage du pied)",
    "cuisson (biscuit, enfournement, montée en température)",
    "outils et entretien de l'atelier (moules, girelle, poussières)",
    "défauts courants et leurs causes (fissures, bulles, gauchissement)",
]


def charger_astuces() -> list:
    return json.loads(HISTORIQUE.read_text(encoding="utf-8") or "[]") if HISTORIQUE.exists() else []


def enregistrer_astuces(hist: list) -> None:
    HISTORIQUE.parent.mkdir(parents=True, exist_ok=True)
    HISTORIQUE.write_text(json.dumps(hist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def rediger(cfg: dict, produits: list, hist: list) -> dict:
    theme = THEMES[len(hist) % len(THEMES)]
    deja = "\n".join(f"- {h.get('titre')}" for h in hist[-60:] if h.get("titre")) or "(aucune)"
    nb = max(1, min(int(cfg.get("nb_hashtags", 5)), 30))
    consigne = f"""Rédige l'« astuce du jour » : UN conseil technique sur la céramique, bref et concret,
utile aux ateliers, artisans et amateurs.
Thème du jour : {theme}

Règles :
- Un seul conseil, une pratique reconnue et fiable. Pas de chiffre précis s'il n'est pas une valeur
  courante bien établie ou une valeur du catalogue.
- Si un produit du catalogue s'y prête naturellement, tu peux le citer, sinon n'en parle pas.
- Pas de répétition d'une astuce déjà publiée :
{deja}

Réponds avec ce JSON :
{{
  "titre": "l'astuce en une phrase, 45 à 80 caractères, sans emoji (texte principal de l'image)",
  "explication": "1 ou 2 phrases, 60 à 150 caractères, qui disent pourquoi ou comment (sous le titre)",
  "legende": "150 à 400 caractères : l'astuce reformulée en 2 ou 3 phrases, puis : {cfg['marque']['appel_action']}",
  "hashtags": ["{nb - len(cfg.get('hashtags_fixes', []))} hashtags spécialisés sans accents, dont un sur l'astuce (ex. #astuceceramique)"]
}}"""
    contenu = texte._appel(cfg["ia"], [
        {"role": "system", "content": texte._systeme(cfg, produits)},
        {"role": "user", "content": consigne},
    ])
    contenu["theme"] = theme
    return contenu


def _police(nom: str, taille: int) -> ImageFont.FreeTypeFont:
    chemin = next((p for p in POLICES[nom] if Path(p).exists()), None)
    return ImageFont.truetype(chemin, taille) if chemin else ImageFont.load_default(taille)


def _couper(draw: ImageDraw.ImageDraw, texte_: str, police, largeur: int) -> list:
    lignes, ligne = [], ""
    for mot in texte_.split():
        essai = f"{ligne} {mot}".strip()
        if draw.textlength(essai, font=police) <= largeur or not ligne:
            ligne = essai
        else:
            lignes.append(ligne)
            ligne = mot
    return lignes + ([ligne] if ligne else [])


def _bloc(draw, texte_: str, nom_police: str, taille_max: int, taille_min: int, largeur: int, lignes_max: int):
    """Plus grande taille de police pour laquelle le texte tient en lignes_max lignes."""
    for taille in range(taille_max, taille_min - 1, -2):
        police = _police(nom_police, taille)
        lignes = _couper(draw, texte_, police, largeur)
        if len(lignes) <= lignes_max:
            return police, lignes, taille
    return police, lignes, taille


def dessiner(titre: str, explication: str, taille: tuple, nom_marque: str) -> Image.Image:
    l, h = taille
    img = Image.new("RGB", taille, CREME)
    d = ImageDraw.Draw(img)
    marge = int(l * 0.1)
    largeur = l - 2 * marge
    # Cadre fin, comme un liseré
    m = int(l * 0.035)
    d.rectangle([m, m, l - m, h - m], outline=ROUGE, width=4)

    etiquette = _police("etiquette", int(l * 0.042))
    pf_titre, l_titre, t_titre = _bloc(d, titre, "titre", int(l * 0.082), int(l * 0.05), largeur, 5)
    pf_expl, l_expl, t_expl = _bloc(d, explication, "texte", int(l * 0.046), int(l * 0.034), largeur, 5)

    # Hauteur totale du bloc central pour le centrer verticalement
    h_etiq = int(l * 0.042)
    esp_titre, esp_expl = int(t_titre * 1.28), int(t_expl * 1.45)
    total = h_etiq + int(l * 0.075) + len(l_titre) * esp_titre + int(l * 0.06) + len(l_expl) * esp_expl
    y = (h - total) // 2 - int(h * 0.02)

    texte_etiq = "ASTUCE DU JOUR"
    d.text(((l - d.textlength(texte_etiq, font=etiquette)) / 2, y), texte_etiq, font=etiquette, fill=ROUGE)
    y += h_etiq + int(l * 0.03)
    d.line([(l / 2 - l * 0.06, y), (l / 2 + l * 0.06, y)], fill=ROUGE, width=4)
    y += int(l * 0.045)
    for ligne in l_titre:
        d.text(((l - d.textlength(ligne, font=pf_titre)) / 2, y), ligne, font=pf_titre, fill=ROUGE)
        y += esp_titre
    y += int(l * 0.06)
    for ligne in l_expl:
        d.text(((l - d.textlength(ligne, font=pf_expl)) / 2, y), ligne, font=pf_expl, fill=ROUGE_FONCE)
        y += esp_expl

    pied = _police("etiquette", int(l * 0.032))
    d.text(((l - d.textlength(nom_marque, font=pied)) / 2, h - m - int(l * 0.09)), nom_marque, font=pied, fill=ROUGE)
    return img


def main() -> int:
    cfg = charger_yaml("config.yaml")
    cfg_a = cfg.get("astuce") or {}
    produits = [p for p in charger_yaml("produits.yaml").get("produits", []) if p.get("actif", True)]
    hist = charger_astuces()
    test = os.environ.get("TEST") == "1"
    force = os.environ.get("FORCE") == "1"
    maintenant = datetime.now(ZoneInfo(cfg.get("fuseau", "Europe/Paris")))
    aujourdhui = maintenant.date().isoformat()
    formats = list(cfg_a.get("formats", ["post", "story"]))

    if not (test or force):
        if not cfg.get("actif", True) or not cfg_a.get("actif", True):
            print("Astuce du jour désactivée dans config.yaml.")
            return 0
        if maintenant.hour < int(cfg_a.get("heure", 11)):
            print(f"Il est {maintenant:%H:%M}, trop tôt pour l'astuce du jour.")
            return 0
    du_jour = None if test else next((h for h in reversed(hist) if h.get("date") == aujourdhui), None)
    if du_jour and not (force and not du_jour.get("a_rattraper")):
        manquants = du_jour.get("a_rattraper") or []
        if not manquants or du_jour.get("rattrapages", 0) >= int(cfg.get("max_rattrapages", 2)):
            print("L'astuce du jour est déjà publiée.")
            return 0
        print(f"::notice title=Rattrapage de l'astuce::{', '.join(manquants)}")
        formats = [f for f in formats if f in manquants]
        contenu = du_jour
    else:
        du_jour = None
        contenu = rediger(cfg, produits, hist)

    titre, explication = texte._nettoyer(contenu["titre"]), texte._nettoyer(contenu["explication"])
    legende = (texte._nettoyer(contenu["legende"]) + "\n\n" + " ".join(texte.hashtags(cfg, contenu)))[:2200]
    print(f"Astuce : {titre}\n{explication}\n\n{legende}\n")

    dossier = RACINE / ("sortie" if test else "medias")
    dossier.mkdir(parents=True, exist_ok=True)
    marque = cfg_a.get("signature", "CeraMedi · ceramedi.com")
    fichiers = {"post": dossier / f"astuce_{aujourdhui}.jpg", "story": dossier / f"astuce_{aujourdhui}_story.jpg"}
    tailles = {"post": (1080, 1350), "story": (1080, 1920)}
    for f, chemin in fichiers.items():
        if not chemin.exists() or not du_jour:
            dessiner(titre, explication, tailles[f], marque).save(chemin, "JPEG", quality=92)
    if test:
        (dossier / f"astuce_{aujourdhui}.txt").write_text(
            f"Thème : {contenu.get('theme')}\nTitre : {titre}\nExplication : {explication}\n\n---\n{legende}\n",
            encoding="utf-8")
        print(f"Mode test : aperçu dans {dossier}. Rien n'a été publié.")
        return 0

    # Instagram lit les images depuis une URL publique : on les pousse sur le dépôt
    sha = commit_push(f"Astuce du {aujourdhui} : images")
    depot = os.environ["GITHUB_REPOSITORY"]
    urls = {f: f"https://raw.githubusercontent.com/{depot}/{sha}/medias/{c.name}" for f, c in fichiers.items()}
    for url in urls.values():
        for _ in range(12):
            if requests.head(url, timeout=30).status_code == 200:
                break
            time.sleep(5)

    resultat = du_jour or {"date": aujourdhui, "heure": f"{maintenant:%H:%M}", "theme": contenu.get("theme"),
                           "titre": contenu["titre"], "explication": contenu["explication"],
                           "legende": contenu["legende"], "hashtags": contenu.get("hashtags", []),
                           "medias": [f"medias/{c.name}" for c in fichiers.values()]}
    reussites, erreurs = [], []
    try:
        compte = instagram.connecter(os.environ["IG_TOKEN"])
        if compte.mode == "instagram":
            compte = instagram.rafraichir(compte)
            enregistrer_secret("IG_TOKEN", compte.token)
        for f in formats:
            try:
                if f == "post":
                    resultat["instagram_post"] = instagram.publier(compte, [urls["post"]], legende)
                else:
                    resultat["instagram_story"] = instagram.publier_story_image(compte, urls["story"])
                resultat.pop(f"instagram_{f}_erreur", None)
                reussites.append(f)
                print(f"{f} : publié")
            except Exception as e:
                traceback.print_exc()
                annoter_erreur(f"Astuce {f}", f"{type(e).__name__}: {e}")
                resultat[f"instagram_{f}_erreur"] = str(e)[:500]
                erreurs.append(f)
    except Exception as e:
        annoter_erreur("Instagram", f"Token : {type(e).__name__}: {e}")
        erreurs = list(formats)

    resultat["a_rattraper"] = erreurs
    if du_jour:
        resultat["rattrapages"] = du_jour.get("rattrapages", 0) + 1
    else:
        hist.append(resultat)
    enregistrer_astuces(hist)
    commit_push(f"Astuce du {aujourdhui}" + (f" (échec : {', '.join(erreurs)})" if erreurs else ""))
    return 1 if erreurs else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        annoter_erreur("Astuce", f"{type(e).__name__}: {e}\n\n{traceback.format_exc()[-2500:]}")
        raise
