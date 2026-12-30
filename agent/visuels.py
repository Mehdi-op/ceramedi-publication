"""Images (photo ou IA), formats Instagram / TikTok et vidéo."""
import base64
import io
import os
import random
import subprocess
import time
import urllib.parse
from pathlib import Path

from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps

from outils import ErreurAPI, http

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()  # photos .heic des iPhone
except ImportError:
    pass

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
IG = (1080, 1350)   # 4:5
TK = (1080, 1920)   # 9:16


def ouvrir_photo(chemin: Path) -> Image.Image:
    img = Image.open(chemin)
    img = ImageOps.exif_transpose(img)  # remet la photo à l'endroit
    return img.convert("RGB")           # la copie ne garde aucune métadonnée (GPS...)


def _decoder(b64: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")


def _gemini(prompt: str, cfg_images: dict) -> Image.Image:
    cle = os.environ.get("GEMINI_API_KEY")
    if not cle:
        raise ErreurAPI("GEMINI_API_KEY absent")
    derniere = None
    for modele in cfg_images.get("gemini_modeles") or ["gemini-2.5-flash-image"]:
        try:
            r = http("POST", f"https://generativelanguage.googleapis.com/v1beta/models/{modele}:generateContent",
                     headers={"x-goog-api-key": cle, "Content-Type": "application/json"},
                     json={"contents": [{"parts": [{"text": prompt}]}],
                           "generationConfig": {"responseModalities": ["IMAGE"],
                                                "imageConfig": {"aspectRatio": "9:16"}}},
                     timeout=180)
            for partie in r.json()["candidates"][0]["content"]["parts"]:
                donnees = partie.get("inlineData") or partie.get("inline_data")
                if donnees:
                    return _decoder(donnees["data"])
            raise ErreurAPI(f"{modele} : pas d'image dans la réponse")
        except (ErreurAPI, KeyError, IndexError) as e:
            derniere = e
            print(f"Gemini image ({modele}) : {e}")
    raise derniere


def _image_cloudflare(r) -> Image.Image:
    """Réponse Workers AI : image brute (PNG/JPEG) ou JSON {"result": {"image": base64}}."""
    if r.headers.get("Content-Type", "").startswith("image/"):
        return Image.open(io.BytesIO(r.content)).convert("RGB")
    resultat = r.json()["result"]
    return _decoder(resultat["image"] if isinstance(resultat, dict) else resultat)


def _cloudflare_modele(compte: str, token: str, modele: str, prompt: str) -> Image.Image:
    """Chaque modèle a ses paramètres : on essaie format vertical + étapes, puis sans étapes,
    puis le prompt seul ; et l'envoi « multipart » si le modèle l'exige (modèles FLUX.2)."""
    url = f"https://api.cloudflare.com/client/v4/accounts/{compte}/ai/run/{modele}"
    entetes = {"Authorization": f"Bearer {token}"}
    vertical = {"width": 768, "height": 1344}
    essais = [{"prompt": prompt, **vertical, "steps": 8 if "schnell" in modele else 25},
              {"prompt": prompt, **vertical}, {"prompt": prompt}]
    derniere = None
    for corps in essais:
        for multipart in (False, True):
            try:
                if multipart:
                    r = http("POST", url, headers=entetes, timeout=240,
                             files={k: (None, str(v)) for k, v in corps.items()})
                else:
                    r = http("POST", url, headers=entetes, json=corps, timeout=240)
                return _image_cloudflare(r)
            except (ErreurAPI, KeyError, ValueError, OSError) as e:
                derniere = e
                if not multipart and "multipart" not in str(e).lower():
                    break          # le multipart n'aidera pas : paramètres suivants
    raise ErreurAPI(f"{modele} : {derniere}")


def _cloudflare(prompt: str, cfg_images: dict) -> Image.Image:
    compte, token = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
    if not (compte and token):
        raise ErreurAPI("CF_ACCOUNT_ID / CF_API_TOKEN absents")
    modeles = cfg_images.get("cloudflare_modeles") or [
        cfg_images.get("cloudflare_modele", "@cf/black-forest-labs/flux-2-klein-9b")]
    derniere = None
    for modele in modeles:             # du plus réaliste au plus sûr
        try:
            img = _cloudflare_modele(compte, token, modele, prompt)
            print(f"Cloudflare : image par {modele}")
            return img
        except ErreurAPI as e:
            derniere = e
            print(f"::warning title=Modèle Cloudflare indisponible::{str(e)[:400]}")
    raise derniere


def _pollinations_cle(prompt: str, cfg_images: dict, cle: str) -> Image.Image:
    """Nouvelle API Pollinations (gen.pollinations.ai), avec la clé : modèles non réservés aux comptes payants."""
    url = "https://gen.pollinations.ai/image/" + urllib.parse.quote(prompt)
    derniere = None
    for modele in cfg_images.get("pollinations_modeles") or ["black-forest-labs/flux.2-klein-4b",
                                                              "black-forest-labs/flux.1-schnell"]:
        try:
            r = http("GET", url, timeout=180, headers={"Authorization": f"Bearer {cle}"},
                     params={"model": modele, "width": 768, "height": 1344, "seed": random.randint(1, 10**9)})
            if not r.headers.get("Content-Type", "").startswith("image/"):
                raise ErreurAPI(f"{modele} : pas d'image renvoyée")
            print(f"Pollinations : image par {modele}")
            return Image.open(io.BytesIO(r.content)).convert("RGB")
        except ErreurAPI as e:
            derniere = e
            print(f"::warning title=Pollinations {modele}::{str(e)[:300]}")
    raise derniere


def _pollinations(prompt: str, cfg_images: dict) -> Image.Image:
    cle = os.environ.get("POLLINATIONS_TOKEN")
    if cle:
        try:
            return _pollinations_cle(prompt, cfg_images, cle)
        except ErreurAPI:
            print("Pollinations avec clé indisponible : essai de l'accès public.")
    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
    params = {"width": TK[0], "height": TK[1], "model": "flux", "nologo": "true",
              "private": "true", "seed": random.randint(1, 10**9)}
    headers = {}
    if os.environ.get("POLLINATIONS_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['POLLINATIONS_TOKEN']}"
    derniere = None
    for essai in range(3):
        try:
            r = http("GET", url, params=params, headers=headers, timeout=180)
            if not r.headers.get("Content-Type", "").startswith("image/"):
                raise ErreurAPI("pas d'image renvoyée")
            return Image.open(io.BytesIO(r.content)).convert("RGB")
        except ErreurAPI as e:
            derniere = e
            print(f"Pollinations, essai {essai + 1} raté : {e}")
            time.sleep(30)
    raise derniere


FOURNISSEURS = {"gemini": _gemini, "cloudflare": _cloudflare, "pollinations": _pollinations}


_DECOR = (" Light plaster or white walls, wooden workbench; all other pottery in the scene is unglazed white or"
          " cream. Remove any logo, label or readable text. Candid smartphone photo, natural window light,"
          " realistic, vertical framing. No people, no hands.")
_GARDER_TEXTE = (" Keep the label and the text printed on the packaging exactly as they are; no other text"
                 " or logo.")
# Contrainte selon la scène : produit tel qu'il est vendu, matière crue transformée, pièce cuite.
KONTEXT_FIN = " Keep the product exactly as in the photo: same colour, texture, shape and packaging." + _DECOR
KONTEXT_MATIERE = (" The shape may change as described, but keep exactly the same raw clay colour and damp texture"
                   " as in the photo." + _DECOR)


def kontext_etiquette(fin: str) -> str:
    """Produit tel qu'il est vendu : l'étiquette ou l'inscription de l'emballage est conservée telle quelle."""
    return fin.replace(" Remove any logo, label or readable text.", _GARDER_TEXTE)


def kontext_cuit(couleur: str) -> str:
    return (f" This is the same clay after kiln firing: the fired ceramic is {couleur}, matte and unglazed,"
            " much lighter than the raw clay in the photo; no packaging." + _DECOR)


def image_depuis_photo(consigne: str, url_photo: str, cfg_images: dict, fin: str = KONTEXT_FIN) -> Image.Image:
    """Met en scène la vraie photo du produit (modèle d'édition Kontext via Pollinations, clé requise)."""
    cle = os.environ.get("POLLINATIONS_TOKEN")
    if not cle:
        raise ErreurAPI("POLLINATIONS_TOKEN absent")
    modele = (cfg_images.get("kontext") or {}).get("modele", "black-forest-labs/flux.1-kontext-pro")
    url = "https://gen.pollinations.ai/image/" + urllib.parse.quote(consigne + fin)
    r = http("GET", url, timeout=240, headers={"Authorization": f"Bearer {cle}"},
             params={"model": modele, "image": url_photo, "width": 768, "height": 1344,
                     "seed": random.randint(1, 10**9)})
    if not r.headers.get("Content-Type", "").startswith("image/"):
        raise ErreurAPI("Kontext : pas d'image renvoyée")
    img = Image.open(io.BytesIO(r.content)).convert("RGB")
    print(f"Image construite à partir de la photo du produit ({modele}, {img.width}x{img.height})")
    return img


def generer_image_ia(prompt: str, style: str = "", cfg_images: dict | None = None,
                     etiquette: bool = False) -> tuple[Image.Image, str]:
    """Image réaliste : essaie les fournisseurs gratuits dans l'ordre de config.yaml.
    etiquette=True : produit tel qu'il est vendu, l'étiquette de l'emballage est montrée.
    Renvoie (image, nom du fournisseur)."""
    cfg_images = cfg_images or {}
    texte = (" The product keeps its packaging label as described; no other text, no logo, no watermark."
             if etiquette else " No text, no logo, no watermark.")
    prompt = (f"Candid smartphone photo taken in a real ceramics workshop, vertical 9:16. {prompt}"
              + (f" Colors: {style}." if style else "")
              + " Natural window light, true-to-life colors, realistic textures, slight everyday imperfections,"
                " unedited look." + texte + " No people, no faces, no hands.")
    erreurs = []
    for nom in cfg_images.get("fournisseurs") or list(FOURNISSEURS):
        try:
            img = FOURNISSEURS[nom](prompt, cfg_images)
            print(f"Image générée par {nom} ({img.width}x{img.height})")
            return img, nom
        except Exception as e:
            erreurs.append(f"{nom} : {e}")
            message = str(e).replace("\n", " ")[:800]
            print(f"::warning title=Image {nom} indisponible::{message}")
    raise ErreurAPI("Aucun générateur d'image n'a fonctionné. " + " | ".join(erreurs))

def effet_photo(img: Image.Image, force: float = 1.0) -> Image.Image:
    """Atténue l'aspect « IA » trop lisse : couleurs un peu moins saturées, contraste adouci,
    léger flou, grain photo et vignettage discret. force : 0 = aucun effet, 1 = réglage par défaut."""
    if force <= 0:
        return img
    img = img.convert("RGB")
    img = ImageEnhance.Color(img).enhance(1 - 0.10 * force)
    img = ImageEnhance.Contrast(img).enhance(1 - 0.06 * force)
    img = img.filter(ImageFilter.GaussianBlur(0.35 * force))
    # Grain : bruit gris centré sur 0, plus fin que l'image (grain de capteur)
    bruit = Image.effect_noise(img.size, 3.5 * force).convert("RGB")
    img = ImageChops.add(img, bruit, scale=1.0, offset=-128)
    # Vignettage : bords assombris de 15 % au plus, en dégradé
    masque = Image.radial_gradient("L").resize(img.size, Image.BILINEAR)
    masque = masque.point(lambda v: max(0, v - 90) * 0.9 * min(force, 1.5))
    sombre = ImageEnhance.Brightness(img).enhance(1 - 0.15 * min(force, 1.5))
    return Image.composite(sombre, img, masque)


def _couvrir(img: Image.Image, taille: tuple) -> Image.Image:
    return ImageOps.fit(img, taille, Image.LANCZOS, centering=(0.5, 0.5))


def format_instagram(img: Image.Image) -> Image.Image:
    return _couvrir(img, IG)


def format_tiktok(img: Image.Image) -> Image.Image:
    """9:16. Si l'image est plus large, elle est posée entière sur un fond flou."""
    if abs(img.width / img.height - TK[0] / TK[1]) < 0.02:
        return img.resize(TK, Image.LANCZOS)
    fond = _couvrir(img, TK).filter(ImageFilter.GaussianBlur(40))
    fond = ImageEnhance.Brightness(fond).enhance(0.7)
    devant = ImageOps.contain(img, TK, Image.LANCZOS)
    fond.paste(devant, ((TK[0] - devant.width) // 2, (TK[1] - devant.height) // 2))
    return fond


def photo_produit(chemin: Path) -> Image.Image:
    """Vraie photo du produit (fond uni, logo retiré) mise au format 9:16 en prolongeant le fond en haut
    et en bas : le produit reste entier, sans bandes floues ; le 4:5 du carrousel se recadre au centre."""
    img = ouvrir_photo(chemin)
    w, h = img.size
    haut_cible = round(w * TK[1] / TK[0])
    if haut_cible <= h:
        return img
    marge = haut_cible - h
    toile = Image.new("RGB", (w, haut_cible))
    toile.paste(img.crop((0, 0, w, 1)).resize((w, marge // 2)), (0, 0))
    toile.paste(img, (0, marge // 2))
    toile.paste(img.crop((0, h - 1, w, h)).resize((w, marge - marge // 2)), (0, marge // 2 + h))
    return toile


def enregistrer_jpeg(img: Image.Image, chemin: Path) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    img.save(chemin, "JPEG", quality=90, optimize=True)
    return chemin


MUSIQUES = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac"}


def choisir_musique(dossier: Path, deja_utilisees: list) -> Path | None:
    """Une musique au hasard, en évitant les plus récemment utilisées."""
    pistes = sorted(p for p in dossier.glob("*") if p.suffix.lower() in MUSIQUES) if dossier.exists() else []
    if not pistes:
        return None
    recentes = set(deja_utilisees[-max(0, len(pistes) - 1):]) if len(pistes) > 1 else set()
    candidates = [p for p in pistes if p.name not in recentes] or pistes
    return random.choice(candidates)


# Mouvements de caméra pour les vidéos animées à partir d'images IA : chaque plan en reçoit un différent.
MOUVEMENTS = ["zoom_avant", "travelling_droite", "zoom_arriere", "montee", "travelling_gauche", "descente"]
TRANSITIONS = ["smoothleft", "fade", "slideup", "circleopen", "smoothright", "dissolve", "smoothup"]


def _mouvement(nom: str, n_images: int) -> tuple[str, str, str]:
    """(zoom, x, y) pour zoompan, avec un démarrage et un arrêt doux (courbe en cosinus)."""
    p = f"(0.5-0.5*cos(PI*min(on/{n_images},1)))"   # 0 -> 1, accéléré puis ralenti
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if nom == "zoom_avant":
        return f"1.0+0.18*{p}", cx, cy
    if nom == "zoom_arriere":
        return f"1.18-0.18*{p}", cx, cy
    if nom == "travelling_droite":
        return "1.15", f"(iw-iw/zoom)*{p}", cy
    if nom == "travelling_gauche":
        return "1.15", f"(iw-iw/zoom)*(1-{p})", cy
    if nom == "montee":
        return "1.15", cx, f"(ih-ih/zoom)*(1-{p})"
    return "1.15", cx, f"(ih-ih/zoom)*{p}"          # descente


def creer_video(images: list, sortie: Path, musique: Path | None = None, cfg_video: dict | None = None,
                dynamique: bool = False) -> Path:
    """Vidéo 9:16 : une image (zoom lent) ou un diaporama avec fondus enchaînés, avec musique ou piste muette.
    dynamique : vidéo animée à partir d'images IA : plans plus courts, mouvement de caméra différent
    à chaque plan (zoom, travelling, montée...) et transitions variées."""
    cfg_video = cfg_video or {}
    fps = 30
    n = len(images)
    transition = float(cfg_video.get("transition", 0.6)) if n > 1 else 0.0
    duree_img = float(cfg_video.get("duree_image_seule", 8)) if n == 1 else float(cfg_video.get("duree_par_image", 5))
    if dynamique and n > 1:
        duree_img = float(cfg_video.get("duree_plan_ia", 4))
        transition = float(cfg_video.get("transition_ia", 0.7))
    premier = random.randrange(len(MOUVEMENTS))
    # Chaque image occupe exactement duree_img secondes : le fondu vers l'image suivante
    # se fait pendant les premières secondes de celle-ci. Total = n x duree_img.
    total = n * duree_img
    images_par_plan = int(round((duree_img + transition) * fps))

    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for img in images:
        cmd += ["-i", str(img)]
    if musique:
        cmd += ["-stream_loop", "-1", "-i", str(musique)]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]

    filtres = []
    vitesse = 0.15 / images_par_plan  # 15 % de zoom sur la durée du plan
    for i in range(n):
        if dynamique:
            z, x, y = _mouvement(MOUVEMENTS[(premier + i) % len(MOUVEMENTS)], images_par_plan)
        else:
            z = f"min(1+{vitesse:.6f}*on,1.15)" if i % 2 == 0 else f"max(1.15-{vitesse:.6f}*on,1)"
            x, y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
        filtres.append(
            f"[{i}:v]scale=2160:3840,zoompan=z='{z}':d={images_par_plan}:"
            f"x='{x}':y='{y}':s=1080x1920:fps={fps},"
            f"setsar=1,format=yuv420p[v{i}]")
    precedent = "v0"
    for i in range(1, n):
        decalage = i * duree_img
        effet = TRANSITIONS[(premier + i) % len(TRANSITIONS)] if dynamique else "fade"
        filtres.append(f"[{precedent}][v{i}]xfade=transition={effet}:duration={transition}:offset={decalage:.3f}[x{i}]")
        precedent = f"x{i}"

    a = n  # index de l'entrée audio
    if musique:
        volume = float(cfg_video.get("volume_musique", 0.8))
        fondu = min(1.5, total / 4)
        filtres.append(f"[{a}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,volume={volume},"
                       f"afade=t=in:d=0.5,afade=t=out:st={total - fondu:.3f}:d={fondu:.3f}[a]")
    else:
        filtres.append(f"[{a}:a]atrim=0:{total:.3f}[a]")

    cmd += ["-filter_complex", ";".join(filtres), "-map", f"[{precedent}]", "-map", "[a]",
            "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-color_range", "tv", "-r", str(fps),
            "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", "-movflags", "+faststart", str(sortie)]
    subprocess.run(cmd, check=True)
    return sortie
