"""Compare les modèles « texte → image » de Cloudflare Workers AI sur les mêmes scènes.

Lancé par le workflow « Comparer les modèles d'images » (secrets CF_ACCOUNT_ID et CF_API_TOKEN).
Rien n'est publié : les images et une planche comparative sont déposées dans comparaison/.
"""
import base64
import io
import json
import os
import sys
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
import visuels  # noqa: E402

COMPTE, TOKEN = os.environ["CF_ACCOUNT_ID"], os.environ["CF_API_TOKEN"]
API = f"https://api.cloudflare.com/client/v4/accounts/{COMPTE}/ai"
ENTETES = {"Authorization": f"Bearer {TOKEN}"}
SORTIE = Path("comparaison")

# Modèles connus, essayés même si la recherche du catalogue échoue
CONNUS = ["@cf/black-forest-labs/flux-1-schnell", "@cf/leonardo/lucid-origin", "@cf/leonardo/phoenix-1.0",
          "@cf/stabilityai/stable-diffusion-xl-base-1.0", "@cf/bytedance/stable-diffusion-xl-lightning",
          "@cf/lykon/dreamshaper-8-lcm"]

SCENES = {
    "pate": ("Close-up of a round block of fresh unfired pale cream earthenware clay, freshly cut with a wire, "
             "the cut face slightly glossy and damp, resting on a worn wooden workbench dusted with dry clay, "
             "a wire cutter and a wooden rib lying nearby, shot with a 50 mm lens, shallow depth of field, soft "
             "light from a side window, blurred shelves of drying pots in the background."),
    "poudre": ("A simple ceramic bowl filled with fine off-white ceramic casting powder on a worn wooden workbench "
               "in a pottery workshop, a little powder spilled around the bowl, a metal scoop beside it, shot with "
               "a 35 mm lens, shallow depth of field, natural window light, plaster moulds blurred in the background."),
}
ENVELOPPE = ("Candid smartphone photo taken in a real ceramics workshop, vertical 9:16. {scene} Colors: pale cream "
             "clay, no red terracotta. Natural window light, true-to-life colors, realistic textures, slight everyday "
             "imperfections, unedited look. No text, no logo, no watermark, no people, no faces, no hands.")


def catalogue() -> list:
    try:
        r = requests.get(f"{API}/models/search", headers=ENTETES, params={"task": "Text-to-Image"}, timeout=60)
        noms = [m["name"] for m in r.json().get("result", [])]
        print("Catalogue Text-to-Image :", ", ".join(noms) or "(vide)")
        return noms
    except Exception as e:
        print(f"Catalogue indisponible ({e}) : liste connue utilisée.")
        return []


def _image(r: requests.Response) -> Image.Image:
    if r.headers.get("Content-Type", "").startswith("image/"):
        return Image.open(io.BytesIO(r.content)).convert("RGB")
    d = r.json()
    if not d.get("success", True) or "result" not in d:
        raise RuntimeError(json.dumps(d.get("errors") or d)[:300])
    res = d["result"]
    b64 = res.get("image") if isinstance(res, dict) else res
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")


def generer(modele: str, prompt: str) -> tuple[Image.Image, float]:
    """Essaie d'abord avec format vertical et étapes, puis avec le prompt seul (chaque modèle a ses paramètres)."""
    essais = [{"prompt": prompt, "width": 768, "height": 1344, "steps": 8 if "schnell" in modele else 25},
              {"prompt": prompt, "width": 768, "height": 1344},
              {"prompt": prompt}]
    derniere = None
    for corps in essais:
        debut = time.time()
        r = requests.post(f"{API}/run/{modele}", headers=ENTETES, json=corps, timeout=240)
        if r.status_code == 200:
            try:
                return _image(r), time.time() - debut
            except Exception as e:
                derniere = e
                continue
        derniere = RuntimeError(f"HTTP {r.status_code} {r.text[:300]}")
        # Certains modèles récents attendent un envoi « multipart »
        if r.status_code in (400, 415) and "multipart" in r.text.lower():
            debut = time.time()
            r = requests.post(f"{API}/run/{modele}", headers=ENTETES,
                              files={k: (None, str(v)) for k, v in corps.items()}, timeout=240)
            if r.status_code == 200:
                return _image(r), time.time() - debut
            derniere = RuntimeError(f"HTTP {r.status_code} {r.text[:300]}")
    raise derniere


def main() -> int:
    SORTIE.mkdir(exist_ok=True)
    modeles = list(dict.fromkeys(catalogue() + CONNUS))
    resultats = {}
    for modele in modeles:
        court = modele.split("/")[-1]
        for scene, texte_scene in SCENES.items():
            try:
                img, duree = generer(modele, ENVELOPPE.format(scene=texte_scene))
                img = visuels.effet_photo(img)          # même retouche que l'agent
                img.save(SORTIE / f"{scene}_{court}.jpg", quality=92)
                resultats.setdefault(modele, {})[scene] = (img, duree)
                print(f"OK  {modele} / {scene} : {img.width}x{img.height} en {duree:.1f} s")
            except Exception as e:
                print(f"::warning title={court} / {scene}::{str(e)[:400]}")
    if not resultats:
        print("::error title=Comparaison::aucun modèle n'a produit d'image")
        return 1

    # Planche : une ligne par scène, une colonne par modèle
    w, h, haut = 432, 768, 90
    police = None
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"):
        if Path(p).exists():
            police = ImageFont.truetype(p, 22)
            break
    cols = list(resultats)
    planche = Image.new("RGB", (len(cols) * (w + 16), len(SCENES) * (h + haut)), "white")
    d = ImageDraw.Draw(planche)
    for c, modele in enumerate(cols):
        for l, scene in enumerate(SCENES):
            x, y = c * (w + 16), l * (h + haut)
            if scene in resultats[modele]:
                img, duree = resultats[modele][scene]
                planche.paste(visuels.format_tiktok(img).resize((w, h)), (x, y + haut))
                d.text((x + 6, y + 10), modele.split("/")[-1], font=police, fill="black")
                d.text((x + 6, y + 44), f"{scene} · {duree:.0f} s", font=police, fill="gray")
    planche.save(SORTIE / "planche.jpg", quality=88)
    print(f"Planche : {len(cols)} modèle(s) × {len(SCENES)} scènes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
