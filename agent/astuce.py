"""Astuce du jour : un conseil technique court sur la céramique, publié à 11 h sur Instagram
(post du fil + Story), sous forme d'image texte aux couleurs de CeraMedi.

Variables d'environnement : les mêmes que main.py (TEST=1 aperçu dans sortie/, FORCE=1 publier tout de suite).
"""
import json
import re
import os
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw, ImageFont

import instagram
import montage
import texte
import visuels
from outils import RACINE, annoter_erreur, charger_yaml, commit_push, enregistrer_secret, nettoyer_medias

HISTORIQUE = RACINE / "data" / "astuces.json"
MUSIQUES = RACINE / "musiques"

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
  "legende": "350 à 600 caractères AU TOTAL, appel à l'action compris : une ligne d'accroche, puis 2 ou 3 phrases courtes (pourquoi l'astuce marche et comment l'appliquer) ; vouvoiement ; termine par : {cfg['marque']['appel_action']}",
  "hashtags": ["{nb - len(cfg.get('hashtags_fixes', []))} hashtags spécialisés sans accents, dont un sur l'astuce (ex. #astuceceramique)"]
}}"""
    contenu = texte._appel(cfg["ia"], [
        {"role": "system", "content": texte._systeme(cfg, produits)},
        {"role": "user", "content": consigne},
    ])
    contenu["theme"] = theme
    return contenu


# Promesses invérifiables interdites (règle FIABILITÉ) : repérées après la rédaction, puis reformulées.
MOTS_INTERDITS = re.compile(
    r"\b(garanti\w*|garanti[rst]\w*|id[ée]a(?:l|le|les|ux)|parfait\w*|meilleur\w*|infaillible\w*|"
    r"miracle\w*|imbattable\w*|z[ée]ro d[ée]faut)\b", re.IGNORECASE)
REMPLACEMENTS = {"garantit": "favorise", "garantissent": "favorisent", "garantir": "favoriser",
                 "garantie": "assurance", "idéal": "adapté", "idéale": "adaptée", "idéaux": "adaptés",
                 "idéales": "adaptées", "parfait": "soigné", "parfaite": "soignée", "parfaits": "soignés",
                 "parfaites": "soignées", "parfaitement": "bien"}
CHAMPS = ("titre", "explication", "legende")


def mots_interdits(contenu: dict) -> list:
    return sorted({m.group(0).lower() for c in CHAMPS for m in MOTS_INTERDITS.finditer(str(contenu.get(c, "")))})


def corriger_promesses(cfg: dict, contenu: dict) -> dict:
    """Si un texte contient une promesse interdite (« garantit », « idéal »...), l'IA le reformule ;
    à défaut, remplacement mot à mot par un terme neutre."""
    trouves = mots_interdits(contenu)
    if not trouves:
        return contenu
    print(f"::notice title=Astuce : reformulation::mots interdits trouvés : {', '.join(trouves)}")
    textes = {c: contenu.get(c, "") for c in CHAMPS}
    try:
        corrige = texte._appel(cfg["ia"], [{"role": "user", "content": (
            "Réécris ces textes en supprimant ces mots ou expressions de promesse : " + ", ".join(trouves)
            + ". Garde le sens, le ton, la longueur et tout le reste à l'identique (même appel à l'action). "
            "Réponds uniquement avec le même JSON (mêmes clés) :\n" + json.dumps(textes, ensure_ascii=False))}])
        for c in CHAMPS:
            if isinstance(corrige.get(c), str) and corrige[c].strip():
                contenu[c] = corrige[c]
    except Exception as e:
        print(f"Reformulation par l'IA impossible ({e}) : remplacement mot à mot.")

    def remplacer(m):
        mot = m.group(0)
        neutre = REMPLACEMENTS.get(mot.lower())
        if not neutre:
            return mot
        return neutre[0].upper() + neutre[1:] if mot[0].isupper() else neutre
    for c in CHAMPS:
        contenu[c] = MOTS_INTERDITS.sub(remplacer, str(contenu.get(c, "")))
    reste = mots_interdits(contenu)
    if reste:
        print(f"::warning title=Astuce : mots à vérifier::{', '.join(reste)} toujours présent(s) dans le texte.")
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


def _ampoule(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, couleur: str, fond: str) -> None:
    """Petite ampoule allumée (globe, culot, rayons) dessinée en traits pleins."""
    ep = max(3, int(r * 0.16))
    for angle in (-90, -45, -135, 0, 180):            # rayons au-dessus et sur les côtés
        a = angle * 3.14159 / 180
        x1, y1 = cx + 1.45 * r * __import__("math").cos(a), cy + 1.45 * r * __import__("math").sin(a)
        x2, y2 = cx + 1.95 * r * __import__("math").cos(a), cy + 1.95 * r * __import__("math").sin(a)
        d.line([(x1, y1), (x2, y2)], fill=couleur, width=ep)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=couleur)                     # globe
    d.rectangle([cx - 0.5 * r, cy + 0.6 * r, cx + 0.5 * r, cy + 1.25 * r], fill=couleur)   # col
    d.rectangle([cx - 0.42 * r, cy + 1.35 * r, cx + 0.42 * r, cy + 1.55 * r], fill=couleur)  # culot
    d.arc([cx - 0.55 * r, cy - 0.55 * r, cx + 0.55 * r, cy + 0.55 * r], 200, 280, fill=fond, width=ep)  # reflet


def _bandeau(d: ImageDraw.ImageDraw, l: int, y: int) -> int:
    """Pastille rouge « ASTUCE DU JOUR » avec une ampoule, centrée. Renvoie le bas de la pastille."""
    police = _police("etiquette", int(l * 0.05))
    libelle = "ASTUCE DU JOUR"
    t = int(l * 0.05)
    r = t * 0.47                                   # rayon du globe de l'ampoule
    larg_icone = int(r * 4.2)
    pad_x, pad_y = int(l * 0.045), int(l * 0.028)
    largeur = larg_icone + int(l * 0.015) + int(d.textlength(libelle, font=police)) + 2 * pad_x
    hauteur = t + 2 * pad_y
    x0 = (l - largeur) // 2
    d.rounded_rectangle([x0, y, x0 + largeur, y + hauteur], radius=hauteur // 2, fill=ROUGE)
    _ampoule(d, x0 + pad_x + larg_icone / 2, y + hauteur / 2 - r * 0.15, r * 0.9, CREME, ROUGE)
    bbox = d.textbbox((0, 0), libelle, font=police)
    d.text((x0 + pad_x + larg_icone + int(l * 0.015), y + (hauteur - (bbox[3] - bbox[1])) / 2 - bbox[1]),
           libelle, font=police, fill=CREME)
    return y + hauteur


def dessiner(titre: str, explication: str, taille: tuple) -> Image.Image:
    l, h = taille
    img = Image.new("RGB", taille, CREME)
    d = ImageDraw.Draw(img)
    marge = int(l * 0.1)
    largeur = l - 2 * marge
    # Bandeau en haut (plus bas sur la Story, sous la barre de progression d'Instagram)
    bas_bandeau = _bandeau(d, l, int(h * (0.12 if h / l > 1.5 else 0.08)))

    pf_titre, l_titre, t_titre = _bloc(d, titre, "titre", int(l * 0.082), int(l * 0.05), largeur, 5)
    pf_expl, l_expl, t_expl = _bloc(d, explication, "texte", int(l * 0.046), int(l * 0.034), largeur, 5)

    # Hauteur totale du bloc central pour le centrer verticalement
    esp_titre, esp_expl = int(t_titre * 1.28), int(t_expl * 1.45)
    total = len(l_titre) * esp_titre + int(l * 0.06) + len(l_expl) * esp_expl
    y = max(bas_bandeau + int(l * 0.08), (h - total) // 2 + int(h * 0.02))

    for ligne in l_titre:
        d.text(((l - d.textlength(ligne, font=pf_titre)) / 2, y), ligne, font=pf_titre, fill=ROUGE)
        y += esp_titre
    y += int(l * 0.06)
    for ligne in l_expl:
        d.text(((l - d.textlength(ligne, font=pf_expl)) / 2, y), ligne, font=pf_expl, fill=ROUGE_FONCE)
        y += esp_expl
    return img


def video_story(image: Path, sortie: Path, musique: Path | None, duree: float, cfg_video: dict) -> Path:
    """Story vidéo : l'image de l'astuce, fixe, pendant duree secondes, avec la musique (ou en silence)."""
    entree_son = (["-stream_loop", "-1", "-i", str(musique)] if musique
                  else ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"])
    son = montage._audio_musique(1, duree, cfg_video) if musique else f"[1:a]atrim=0:{duree:.3f}[a]"
    montage._ffmpeg("-loop", "1", "-framerate", "30", "-i", str(image), *entree_son, "-filter_complex",
                    f"[0:v]scale=1080:1920,setsar=1,format=yuv420p,fade=t=in:d=0.4[v];{son}",
                    "-map", "[v]", "-map", "[a]", "-t", f"{duree:.3f}",
                    *montage.ENCODAGE, *montage.AUDIO, "-movflags", "+faststart", str(sortie))
    return sortie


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
        contenu = corriger_promesses(cfg, rediger(cfg, produits, hist))

    titre, explication = texte._nettoyer(contenu["titre"]), texte._nettoyer(contenu["explication"])
    legende = (texte._nettoyer(contenu["legende"]) + "\n\n" + " ".join(texte.hashtags(cfg, contenu)))[:2200]
    print(f"Astuce : {titre}\n{explication}\n\n{legende}\n")

    dossier = RACINE / ("sortie" if test else "medias")
    dossier.mkdir(parents=True, exist_ok=True)
    # Post : image 4:5 (poussée sur le dépôt). Story : vidéo de duree_story secondes avec musique.
    temp = Path(tempfile.mkdtemp())
    image_post = dossier / f"astuce_{aujourdhui}.jpg"
    if not image_post.exists() or not du_jour:
        dessiner(titre, explication, (1080, 1350)).save(image_post, "JPEG", quality=92)
    image_story = temp / "story.jpg"
    dessiner(titre, explication, (1080, 1920)).save(image_story, "JPEG", quality=92)
    musique = None
    if du_jour and du_jour.get("musique") and (MUSIQUES / du_jour["musique"]).exists():
        musique = MUSIQUES / du_jour["musique"]         # rattrapage : même morceau
    elif not du_jour:
        musique = visuels.choisir_musique(MUSIQUES, [h.get("musique") for h in hist if h.get("musique")])
    duree = float(cfg_a.get("duree_story", 10))
    story = video_story(image_story, (dossier if test else temp) / f"astuce_{aujourdhui}_story.mp4",
                        musique, duree, cfg.get("video") or {})
    print(f"Story : vidéo de {duree:.0f} s, musique {musique.name if musique else 'aucune'}")
    if test:
        (dossier / f"astuce_{aujourdhui}.txt").write_text(
            f"Thème : {contenu.get('theme')}\nTitre : {titre}\nExplication : {explication}\n"
            f"Story : {duree:.0f} s, musique {musique.name if musique else 'aucune'}\n\n---\n{legende}\n",
            encoding="utf-8")
        print(f"Mode test : aperçu dans {dossier}. Rien n'a été publié.")
        return 0

    # Instagram lit les images depuis une URL publique : on les pousse sur le dépôt
    sha = commit_push(f"Astuce du {aujourdhui} : images")
    depot = os.environ["GITHUB_REPOSITORY"]
    url_post = f"https://raw.githubusercontent.com/{depot}/{sha}/medias/{image_post.name}"
    for _ in range(12):
        if requests.head(url_post, timeout=30).status_code == 200:
            break
        time.sleep(5)

    resultat = du_jour or {"date": aujourdhui, "heure": f"{maintenant:%H:%M}", "theme": contenu.get("theme"),
                           "titre": contenu["titre"], "explication": contenu["explication"],
                           "legende": contenu["legende"], "hashtags": contenu.get("hashtags", []),
                           "musique": musique.name if musique else None,
                           "medias": [f"medias/{image_post.name}"]}
    reussites, erreurs = [], []
    try:
        compte = instagram.connecter(os.environ["IG_TOKEN"])
        if compte.mode == "instagram":
            compte = instagram.rafraichir(compte)
            enregistrer_secret("IG_TOKEN", compte.token)
        for f in formats:
            try:
                if f == "post":
                    resultat["instagram_post"] = instagram.publier(compte, [url_post], legende)
                else:
                    resultat["instagram_story"] = instagram.publier_story(compte, story)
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
    nettoyer_medias(aujourdhui, int(cfg.get("medias_conservation_jours", 7)))
    commit_push(f"Astuce du {aujourdhui}" + (f" (échec : {', '.join(erreurs)})" if erreurs else ""))
    return 1 if erreurs else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        annoter_erreur("Astuce", f"{type(e).__name__}: {e}\n\n{traceback.format_exc()[-2500:]}")
        raise
