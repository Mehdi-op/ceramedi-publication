"""Images (photo ou IA), formats Instagram / TikTok et vidéo."""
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


def generer_image_ia(prompt: str) -> Image.Image:
    """Image réaliste par Pollinations.ai (gratuit, sans clé)."""
    prompt = ("professional realistic photograph, natural light, shallow depth of field, "
              "high detail, no text, no watermark, no logo. " + prompt)
    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
    params = {"width": TK[0], "height": TK[1], "model": "flux", "nologo": "true",
              "private": "true", "seed": random.randint(1, 10**9)}
    headers = {}
    if os.environ.get("POLLINATIONS_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['POLLINATIONS_TOKEN']}"

    derniere = None
    for essai in range(4):
        try:
            r = http("GET", url, params=params, headers=headers, timeout=180)
            if not r.headers.get("Content-Type", "").startswith("image/"):
                raise ErreurAPI("Pollinations n'a pas renvoyé d'image")
            return Image.open(io.BytesIO(r.content)).convert("RGB")
        except ErreurAPI as e:
            derniere = e
            print(f"Pollinations, essai {essai + 1} raté : {e}")
            time.sleep(20)
    raise derniere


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
