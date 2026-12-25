"""Rédaction des posts avec Google Gemini (API gratuite, interface compatible OpenAI)."""
import base64
import io
import json
import os
import time

from PIL import Image

from outils import ErreurAPI, http

URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
MODELES_DEFAUT = ["gemini-flash-latest", "gemini-flash-lite-latest"]


def _extraire_json(texte: str) -> dict:
    debut, fin = texte.find("{"), texte.rfind("}")
    if debut < 0 or fin < debut:
        raise ValueError(f"pas de JSON dans la réponse : {texte[:300]!r}")
    return json.loads(texte[debut:fin + 1])


def _appel(cfg_ia: dict, messages: list) -> dict:
    cle = os.environ.get("GEMINI_API_KEY")
    if not cle:
        raise RuntimeError("Secret GEMINI_API_KEY manquant (clé gratuite sur aistudio.google.com).")
    modeles = cfg_ia.get("modeles") or MODELES_DEFAUT
    derniere = None
    for modele in modeles:          # si un modèle est indisponible ou saturé, on passe au suivant
        for essai in range(2):
            try:
                r = http("POST", URL, headers={
                    "Authorization": f"Bearer {cle}",
                    "Content-Type": "application/json",
                }, json={"model": modele, "messages": messages, "temperature": 0.9})
                try:
                    contenu = r.json()["choices"][0]["message"]["content"]
                except (ValueError, KeyError, IndexError, TypeError):
                    raise ErreurAPI(f"réponse inattendue (HTTP {r.status_code}) : {r.text[:400]!r}")
                return _extraire_json(contenu)
            except (ErreurAPI, ValueError) as e:
                derniere = e
                print(f"Gemini ({modele}), essai {essai + 1} raté : {e}")
                time.sleep(15)
    raise derniere

def _systeme(cfg: dict, produits: list) -> str:
    m = cfg["marque"]
    catalogue = json.dumps(
        [{k: p.get(k) for k in ("nom", "categorie", "description", "couleur_apres_cuisson", "infos")}
         for p in produits],
        ensure_ascii=False)
    return f"""Tu es le community manager de « {m['nom']} ».
Activité : {m['activite']}
Public : {m['public']}
Ton : {m['ton']}
Catalogue (seules informations produit fiables) : {catalogue}

Règles impératives :
- Écris en français, pour Instagram et TikTok.
- N'invente JAMAIS de chiffre, de prix, de température, de délai, de certification
  ou de caractéristique absente du catalogue ou de la note fournie. Reste général sinon.
- Pas de promesse ni de superlatif invérifiable (« garantit », « idéal », « parfait »,
  « confort de travail »...) : décris ce que dit le catalogue, sans l'enjoliver.
- Aucune promesse de santé ou de sécurité. Si tu parles de poudres, ne minimise pas
  la question des poussières.
- Légende de 400 à 900 caractères : une première ligne d'accroche, puis le corps,
  puis cet appel à l'action : « {m['appel_action']} »
- Pas de hashtags dans la légende : donne-les à part.
- Réponds uniquement en JSON."""


def _derniers_sujets(hist: list, n: int = 30) -> str:
    sujets = [h.get("sujet", "") for h in hist[-n:] if h.get("sujet")]
    return "\n".join(f"- {s}" for s in sujets) or "(aucun)"


def depuis_ia(cfg: dict, produits: list, produit: dict, pilier: str, hist: list, nb_images: int = 1) -> dict:
    if nb_images > 1:
        consigne_nb = f"""- Il faut {nb_images} images qui s'enchaînent dans une vidéo : {nb_images} plans différents
  du même sujet (par exemple gros plan sur la matière, matière en cours de travail avec des mains
  sans visage, pièce finie), cohérents entre eux (même lieu, même lumière)."""
    else:
        consigne_nb = "- Une seule image."
    consigne = f"""Prépare le post du jour.
Type de post : {pilier}
Produit mis en avant : {produit['nom']} ({produit.get('categorie', '')})
Aspect de la matière crue : {produit.get('visuel', '')}
Couleur des pièces après cuisson : {produit.get('couleur_apres_cuisson', 'non indiquée')}

Consignes pour les images :
{consigne_nb}
- Si le post présente un produit, la première image montre la MATIÈRE elle-même telle qu'elle
  est vendue (pastille de pâte crue, sac ou coupelle de poudre).
- Matière crue : respecte exactement l'aspect de la matière crue ci-dessus.
- Pièce cuite (objet fini) : sa couleur est EXACTEMENT la couleur après cuisson ci-dessus.
  Aucune autre couleur de terre (pas de terre cuite orange ou rouge, sauf si c'est la couleur indiquée).
- Scènes simples et crédibles, un seul sujet principal par image.

Sujets déjà publiés, à ne pas répéter :
{_derniers_sujets(hist)}

Réponds avec ce JSON :
{{
  "sujet": "résumé du post en une phrase",
  "prompts_image": ["{nb_images} description(s) EN ANGLAIS (60 mots maximum chacune) d'une photo réaliste : sujet précis avec sa couleur exacte, matière, lieu, lumière naturelle, cadrage vertical. Pas de texte, pas de logo, pas de visage."],
  "couleur_image": "contrainte de couleur EN ANGLAIS, courte, tirée du produit : couleur de la matière crue et/ou couleur après cuisson, plus les couleurs à exclure",
  "legende": "...",
  "hashtags": ["#...", "..."]
}}"""
    contenu = _appel(cfg["ia"], [
        {"role": "system", "content": _systeme(cfg, produits)},
        {"role": "user", "content": consigne},
    ])
    prompts = contenu.get("prompts_image") or [contenu.get("prompt_image", "")]
    if isinstance(prompts, str):
        prompts = [prompts]
    contenu["prompts_image"] = [p for p in prompts if p][:nb_images] or [contenu.get("sujet", "")]
    return contenu


def _data_uri(image: Image.Image) -> str:
    petite = image.copy()
    petite.thumbnail((1024, 1024))
    tampon = io.BytesIO()
    petite.convert("RGB").save(tampon, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()


def depuis_photos(cfg: dict, produits: list, images: list, note: str, hist: list) -> dict:
    plusieurs = len(images) > 1
    consigne = f"""Voici {"une série de " + str(len(images)) + " vraies photos" if plusieurs else "une vraie photo"} prise(s) par l'entreprise.
{"Elles seront publiées ensemble (carrousel Instagram et diaporama TikTok). " if plusieurs else ""}Rédige le post qui l'accompagne.
Note de l'entreprise : {note or "(aucune)"}
Décris uniquement ce qui est réellement visible ; appuie-toi sur la note pour identifier le produit.

Sujets déjà publiés, à ne pas répéter :
{_derniers_sujets(hist)}

Réponds avec ce JSON :
{{
  "sujet": "résumé du post en une phrase",
  "produit": "nom du produit du catalogue concerné, ou null",
  "legende": "...",
  "hashtags": ["#...", "..."]
}}"""
    parts = [{"type": "text", "text": consigne}]
    parts += [{"type": "image_url", "image_url": {"url": _data_uri(img)}} for img in images[:10]]
    return _appel(cfg["ia"], [
        {"role": "system", "content": _systeme(cfg, produits)},
        {"role": "user", "content": parts},
    ])

def assembler(cfg: dict, contenu: dict, source: str) -> tuple[str, str]:
    """Renvoie (légende Instagram, titre TikTok)."""
    tags = []
    for t in cfg.get("hashtags_fixes", []) + list(contenu.get("hashtags", [])):
        t = "#" + str(t).lstrip("#").replace(" ", "").lower()
        if t.lower() not in (x.lower() for x in tags):
            tags.append(t)
    tags = tags[: min(int(cfg.get("nb_hashtags", 12)), 30)]

    corps = contenu["legende"].strip()
    if source == "ia" and cfg.get("mention_ia"):
        corps += "\n\n" + cfg["mention_ia"]
    texte = corps + "\n\n" + " ".join(tags)
    return texte[:2200], texte[:2200]
