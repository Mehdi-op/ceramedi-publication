"""Essai : modèle d'édition d'image (Pollinations flux.1-kontext-pro) à partir de la vraie photo de la K 140.

Lancé par le workflow « Tester Kontext (photo de référence) ». Rien n'est publié : résultats dans kontext/.
"""
import io
import os
import sys
import time
import urllib.parse
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
import visuels  # noqa: E402

CLE = os.environ.get("POLLINATIONS_TOKEN", "")
DEPOT = os.environ.get("GITHUB_REPOSITORY", "Mehdi-op/ceramedi-publication")
SHA = os.environ.get("GITHUB_SHA", "main")
REFERENCE = os.environ.get("REFERENCE", "references/K140.jpg")
URL_REF = f"https://raw.githubusercontent.com/{DEPOT}/{SHA}/{REFERENCE}"
MODELE = os.environ.get("MODELE", "black-forest-labs/flux.1-kontext-pro")
SORTIE = Path("kontext")

FIN = (" Keep exactly the same clay colour (medium greyish taupe), texture and 10 kg rectangular block shape as in"
       " the reference photo. Remove the logo and any readable text. Candid smartphone photo, natural window"
       " light, realistic, vertical framing. No people, no hands.")
SCENES = {
    "etabli": "Place this exact wrapped clay block on a worn wooden workbench in a real ceramics workshop, "
              "shelves of drying pots blurred in the background." + FIN,
    "deballe": "Show this same clay block unwrapped, the plastic film pulled back, the raw damp clay surface "
               "visible, resting on a worn wooden workbench in a pottery workshop." + FIN,
    "coupe": "Show this same clay block cut in half with a wire, close-up on the fresh damp cut face, on a "
             "workbench dusted with dry clay, a wire cutter lying nearby." + FIN,
}


def generer(prompt: str) -> tuple[Image.Image, float, str]:
    url = "https://gen.pollinations.ai/image/" + urllib.parse.quote(prompt)
    derniere = ""
    # Le nom du paramètre de l'image d'entrée n'est pas documenté de façon certaine : on essaie les variantes.
    for nom_param in ("image", "image_url", "reference"):
        debut = time.time()
        r = requests.get(url, timeout=240, headers={"Authorization": f"Bearer {CLE}"},
                         params={"model": MODELE, nom_param: URL_REF, "width": 768, "height": 1344})
        if r.status_code == 200 and r.headers.get("Content-Type", "").startswith("image/"):
            return Image.open(io.BytesIO(r.content)).convert("RGB"), time.time() - debut, nom_param
        derniere = f"{nom_param} : HTTP {r.status_code} {r.text[:300]}"
        print(f"Essai avec « {nom_param} » refusé : {derniere}")
    raise RuntimeError(derniere)


def main() -> int:
    if not CLE:
        print("::error title=Clé absente::le secret POLLINATIONS_TOKEN est vide")
        return 1
    SORTIE.mkdir(exist_ok=True)
    print(f"Photo de référence : {URL_REF}\nModèle : {MODELE}")
    ref = Image.open(io.BytesIO(requests.get(URL_REF, timeout=60).content)).convert("RGB")
    ref.save(SORTIE / "0_reference.jpg", quality=92)
    resultats = [("référence", ref, None)]
    for nom, prompt in SCENES.items():
        try:
            img, duree, param = generer(prompt)
            img.save(SORTIE / f"{nom}.jpg", quality=92)
            resultats.append((f"{nom} · {duree:.0f} s", img, param))
            print(f"OK {nom} : {img.width}x{img.height} en {duree:.1f} s (paramètre « {param} »)")
        except Exception as e:
            print(f"::warning title=Kontext {nom}::{str(e)[:500]}")
    w, h, haut = 432, 768, 60
    police = None
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"):
        if Path(p).exists():
            police = ImageFont.truetype(p, 24)
            break
    planche = Image.new("RGB", (len(resultats) * (w + 16), h + haut), "white")
    d = ImageDraw.Draw(planche)
    for i, (titre, img, _) in enumerate(resultats):
        planche.paste(visuels.format_tiktok(img).resize((w, h)), (i * (w + 16), haut))
        d.text((i * (w + 16) + 6, 16), titre, font=police, fill="black")
    planche.save(SORTIE / "planche.jpg", quality=88)
    if len(resultats) == 1:
        print("::error title=Kontext::aucune image produite")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
