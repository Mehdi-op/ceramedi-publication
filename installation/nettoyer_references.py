"""Prépare les photos de référence pour le modèle d'édition d'image (Kontext).

Retire le logo CeraMedi (moitié haute) et efface les étiquettes et inscriptions du fournisseur, pour que
l'IA ne les recopie pas. Résultat dans references/propres/ (à pousser sur GitHub : l'IA lit la photo par
son adresse publique).

Usage : python installation/nettoyer_references.py
Zones en fractions de l'image (x0, y0, x1, y1). Pour une nouvelle photo, ajoutez une ligne à ZONES.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageStat

RACINE = Path(__file__).resolve().parent.parent
ZONES = {
    # photo : (zones de texte à effacer)
    "K140.jpg": [(0.29, 0.64, 0.72, 0.82)],
    "SG.jpg": [(0.29, 0.64, 0.72, 0.82)],
    "SG_Blanc.jpg": [(0.29, 0.64, 0.72, 0.82)],
    "SG_Blanc_PO.jpg": [(0.29, 0.73, 0.71, 0.81)],
    "GWSG-T_sac.jpg": [(0.21, 0.73, 0.73, 0.82)],
    "WB30PM_sac.jpg": [(0.17, 0.73, 0.71, 0.82)],
}
HAUT_LOGO = (0.10, 0.50)   # bande qui contient le logo : remplacée par le fond


def retirer_logo(im: Image.Image) -> Image.Image:
    """Remplace la bande du logo par un fondu entre la ligne de fond au-dessus et celle en dessous."""
    W, H = im.size
    y0, y1 = int(H * HAUT_LOGO[0]), int(H * HAUT_LOGO[1])
    haut = im.crop((0, y0 - 3, W, y0)).resize((W, 1), Image.BOX)
    bas = im.crop((0, y1, W, y1 + 3)).resize((W, 1), Image.BOX)
    bande = Image.new("RGB", (W, y1 - y0))
    for y in range(y1 - y0):
        bande.paste(Image.blend(haut, bas, y / (y1 - y0 - 1)), (0, y))
    im = im.copy()
    im.paste(bande, (0, y0))
    return im


def effacer(im: Image.Image, zone: tuple, marge: int = 8) -> Image.Image:
    """Remplit la zone par diffusion de la matière qui l'entoure (les bords se propagent vers l'intérieur)."""
    W, H = im.size
    x0, y0 = int(zone[0] * W) - marge, int(zone[1] * H) - marge
    x1, y1 = int(zone[2] * W) + marge, int(zone[3] * H) + marge
    ext = 40
    bx0, by0, bx1, by1 = max(0, x0 - ext), max(0, y0 - ext), min(W, x1 + ext), min(H, y1 + ext)
    zone_img = im.crop((bx0, by0, bx1, by1))
    masque = Image.new("L", zone_img.size, 0)
    ImageDraw.Draw(masque).rectangle((x0 - bx0, y0 - by0, x1 - bx0, y1 - by0), fill=255)
    # départ : couleur moyenne de l'anneau autour de la zone
    anneau = Image.new("L", zone_img.size, 255)
    ImageDraw.Draw(anneau).rectangle((x0 - bx0, y0 - by0, x1 - bx0, y1 - by0), fill=0)
    moy = tuple(int(v) for v in ImageStat.Stat(zone_img, anneau).median)
    travail = Image.composite(Image.new("RGB", zone_img.size, moy), zone_img, masque)
    for rayon in [24] * 25 + [10] * 25 + [4] * 20:
        travail = Image.composite(travail.filter(ImageFilter.GaussianBlur(rayon)), zone_img, masque)
    doux = masque.filter(ImageFilter.GaussianBlur(5))
    im = im.copy()
    im.paste(Image.composite(travail, zone_img, doux), (bx0, by0))
    return im


def nettoyer(nom: str) -> Path:
    im = Image.open(RACINE / "references" / nom).convert("RGB")
    im = retirer_logo(im)
    for z in ZONES[nom]:
        im = effacer(im, z)
    sortie = RACINE / "references" / "propres" / nom
    sortie.parent.mkdir(exist_ok=True)
    im.save(sortie, quality=92)
    return sortie


if __name__ == "__main__":
    for nom in ZONES:
        print("propre :", nettoyer(nom).relative_to(RACINE))
