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
NOM_PRODUIT = os.environ.get("PRODUIT") or "K 140"
MODELE = os.environ.get("MODELE", "black-forest-labs/flux.1-kontext-pro")
SORTIE = Path("kontext")

COULEURS_EN = {"blanc très clair": "very light white", "blanc crème": "creamy white", "blanc": "white"}
_PATE = {
    "emballe": ("Place this exact wrapped clay block on a worn wooden workbench in a real ceramics workshop,"
                " shelves blurred in the background.", visuels.kontext_etiquette(visuels.KONTEXT_FIN)),
    "deballe": ("Remove the plastic film completely: show the bare damp clay block on a wooden workbench, the"
                " crumpled transparent film lying beside it.", visuels.KONTEXT_MATIERE),
    "coupe": ("The bare clay block has been sliced in two with a cutting wire: the two halves are slightly apart,"
              " showing the fresh smooth cut face, a wire cutter lying next to them on the workbench.",
              visuels.KONTEXT_MATIERE),
    "tour": ("Replace the block with a ball of this clay centred on a potter's wheel head, wet glossy surface,"
             " splash pan around it, close-up.", visuels.KONTEXT_MATIERE),
    "faconne": ("Replace the block with a freshly thrown unfired bowl made of this clay, still damp, with throwing"
                " rings, standing on a wooden bat on the workbench.", visuels.KONTEXT_MATIERE),
    "cuit": ("Replace the block with a finished thrown vase made from this clay, standing on a wooden shelf.", None),
}
_COULEUR_POUDRE = "colour of the powder in the photo"
_POUDRE = {   # (consigne, contrainte, photo : "produit" = sac, "matiere" = poudre seule)
    "sac": ("Place this exact closed powder bag on the floor of a real ceramics workshop, next to a workbench.",
            visuels.kontext_etiquette(visuels.KONTEXT_FIN), "produit"),
    "poudre": ("Place this exact heap of dry ceramic powder in its dish on a worn wooden workbench in a ceramics"
               " workshop, close-up.", visuels.KONTEXT_FIN, "matiere"),
    "barbotine": ("Replace the powder with a bucket of smooth liquid casting slip made from it, a whisk resting on"
                  " the rim, on the workbench.", visuels.KONTEXT_MATIERE.replace(
                      "raw clay colour and damp texture", _COULEUR_POUDRE + ", as a liquid slip"), "matiere"),
    "coulage": ("Replace the powder with liquid slip made from it being poured from a jug into a white plaster"
                " mould on the workbench, close-up.", visuels.KONTEXT_MATIERE.replace(
                    "raw clay colour and damp texture", _COULEUR_POUDRE + ", as a liquid slip"), "matiere"),
    "demoulage": ("Replace the powder with an open two-part white plaster mould and a freshly cast unfired vase"
                  " standing next to it, on the workbench.", visuels.KONTEXT_MATIERE.replace(
                      "raw clay colour and damp texture", _COULEUR_POUDRE + " for the unfired piece"), "matiere"),
    "cuit": ("Replace the powder with a finished slip-cast vase made from it, standing on a wooden shelf.",
             None, "matiere"),
}


def scenes(produit: dict) -> dict:
    """{nom: (consigne, contrainte, photo)} selon le façonnage du produit."""
    cuisson = str(produit.get("couleur_apres_cuisson", "blanc")).split("(")[0].strip().strip('"')
    couleur = os.environ.get("CUISSON") or COULEURS_EN.get(cuisson, cuisson)
    if "poudre" in str(produit.get("categorie", "")).lower():
        photos = {"produit": produit["photo_produit"], "matiere": produit.get("photo_matiere") or produit["photo_produit"]}
        return {k: (p, f or visuels.kontext_cuit(couleur), photos[ph]) for k, (p, f, ph) in _POUDRE.items()}
    return {k: (p, f or visuels.kontext_cuit(couleur), produit["photo_produit"]) for k, (p, f) in _PATE.items()}


def generer(prompt: str, fin: str, url_ref: str) -> tuple[Image.Image, float, str]:
    url = "https://gen.pollinations.ai/image/" + urllib.parse.quote(prompt + fin)
    derniere = ""
    # Le nom du paramètre de l'image d'entrée n'est pas documenté de façon certaine : on essaie les variantes.
    for nom_param in ("image",):
        debut = time.time()
        r = requests.get(url, timeout=240, headers={"Authorization": f"Bearer {CLE}"},
                         params={"model": MODELE, nom_param: url_ref, "width": 768, "height": 1344})
        if r.status_code == 200 and r.headers.get("Content-Type", "").startswith("image/"):
            return Image.open(io.BytesIO(r.content)).convert("RGB"), time.time() - debut, nom_param
        derniere = f"{nom_param} : HTTP {r.status_code} {r.text[:300]}"
        print(f"Essai avec « {nom_param} » refusé : {derniere}")
    raise RuntimeError(derniere)


def main() -> int:
    if not CLE:
        print("::error title=Clé absente::le secret POLLINATIONS_TOKEN est vide")
        return 1
    import yaml
    racine = Path(__file__).resolve().parent.parent
    catalogue = yaml.safe_load((racine / "produits.yaml").read_text(encoding="utf-8"))["produits"]
    produit = next(p for p in catalogue if p["nom"] == NOM_PRODUIT)
    url = lambda chemin: f"https://raw.githubusercontent.com/{DEPOT}/{SHA}/{chemin}"
    URL_REF = url(produit["photo_produit"])
    SCENES = scenes(produit)
    SORTIE.mkdir(exist_ok=True)
    print(f"Photo de référence : {URL_REF}\nModèle : {MODELE}")
    ref = Image.open(io.BytesIO(requests.get(URL_REF, timeout=60).content)).convert("RGB")
    ref.save(SORTIE / "0_reference.jpg", quality=92)
    resultats = [("référence", ref, None)]
    for nom, (prompt, fin, photo) in SCENES.items():
        try:
            img, duree, param = generer(prompt, fin, url(photo))
            img.save(SORTIE / f"{nom}.jpg", quality=92)
            resultats.append((f"{nom} · {duree:.0f} s", img, param))
            print(f"OK {nom} : {img.width}x{img.height} en {duree:.1f} s (paramètre « {param} »)")
        except Exception as e:
            print(f"::warning title=Kontext {nom}::{str(e)[:500]}")
    w, h, haut = 300, 533, 50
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
