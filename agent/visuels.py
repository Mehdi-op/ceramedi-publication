"""Images (photo ou IA), formats Instagram / TikTok et vidéo."""
import base64
import io
import os
import random
import subprocess
import time
import urllib.parse
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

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


def _cloudflare(prompt: str, cfg_images: dict) -> Image.Image:
    compte, token = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
    if not (compte and token):
        raise ErreurAPI("CF_ACCOUNT_ID / CF_API_TOKEN absents")
    modele = cfg_images.get("cloudflare_modele", "@cf/black-forest-labs/flux-1-schnell")
    r = http("POST", f"https://api.cloudflare.com/client/v4/accounts/{compte}/ai/run/{modele}",
             headers={"Authorization": f"Bearer {token}"},
             json={"prompt": prompt, "steps": 8}, timeout=180)
    return _decoder(r.json()["result"]["image"])


def _pollinations(prompt: str, cfg_images: dict) -> Image.Image:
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


def generer_image_ia(prompt: str, style: str = "", cfg_images: dict | None = None) -> tuple[Image.Image, str]:
    """Image réaliste : essaie les fournisseurs gratuits dans l'ordre de config.yaml.
    Renvoie (image, nom du fournisseur)."""
    cfg_images = cfg_images or {}
    prompt = (f"Realistic professional photograph, vertical 9:16. {prompt}"
              + (f" Colors: {style}." if style else "")
              + " Natural light, sharp focus, no text, no logo, no watermark, no people's faces.")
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


def enregistrer_jpeg(img: Image.Image, chemin: Path) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    img.save(chemin, "JPEG", quality=90, optimize=True)
    return chemin


def creer_video(image: Path, sortie: Path, duree: int = 8) -> Path:
    """Vidéo 9:16 avec léger zoom avant et piste audio muette."""
    images = duree * 30
    filtre = (f"[0:v]scale=2160:3840,zoompan=z='min(zoom+0.0006,1.15)':d={images}:"
              f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30,format=yuv420p[v]")
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-loop", "1", "-i", str(image),
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-filter_complex", filtre, "-map", "[v]", "-map", "1:a",
        "-t", str(duree), "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-color_range", "tv",
        "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart",
        str(sortie),
    ], check=True)
    return sortie
