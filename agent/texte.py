"""Rédaction des posts avec GitHub Models."""
import base64
import io
import json
import os
import time

from PIL import Image

from outils import ErreurAPI, http

URL = "https://models.github.ai/inference/chat/completions"


def _appel(modele: str, messages: list) -> dict:
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN manquant (fourni automatiquement par GitHub Actions).")
    derniere = None
    for essai in range(3):
        try:
            r = http("POST", URL, headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-GitHub-Api-Version": "2022-11-28",
            }, json={
                "model": modele,
                "messages": messages,
                "temperature": 0.9,
                "response_format": {"type": "json_object"},
            })
            try:
                contenu = r.json()["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError):
                raise ErreurAPI(
                    f"GitHub Models : réponse inattendue (HTTP {r.status_code}, "
                    f"type {r.headers.get('Content-Type')!r}, {len(r.content)} octets) : {r.text[:400]!r}")
            contenu = contenu.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
            return json.loads(contenu)
        except (ErreurAPI, ValueError) as e:
            derniere = e
            print(f"GitHub Models, essai {essai + 1} raté : {e}")
            time.sleep(10)
    raise derniere


def _systeme(cfg: dict, produits: list) -> str:
    m = cfg["marque"]
    catalogue = json.dumps(
        [{k: p.get(k) for k in ("nom", "categorie", "description", "infos")} for p in produits],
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
- Aucune promesse de santé ou de sécurité. Si tu parles de poudres, ne minimise pas
  la question des poussières.
- Légende de 400 à 900 caractères : une première ligne d'accroche, puis le corps,
  puis cet appel à l'action : « {m['appel_action']} »
- Pas de hashtags dans la légende : donne-les à part.
- Réponds uniquement en JSON."""


def _derniers_sujets(hist: list, n: int = 30) -> str:
    sujets = [h.get("sujet", "") for h in hist[-n:] if h.get("sujet")]
    return "\n".join(f"- {s}" for s in sujets) or "(aucun)"


def depuis_ia(cfg: dict, produits: list, produit: dict, pilier: str, hist: list) -> dict:
    consigne = f"""Prépare le post du jour.
Type de post : {pilier}
Produit mis en avant : {produit['nom']} ({produit.get('categorie', '')})
Aspect du produit pour l'image : {produit.get('visuel', '')}

Sujets déjà publiés, à ne pas répéter :
{_derniers_sujets(hist)}

Réponds avec ce JSON :
{{
  "sujet": "résumé du post en une phrase",
  "prompt_image": "description EN ANGLAIS d'une photo réaliste pour illustrer le post : matière, lieu (atelier de céramique), lumière naturelle, cadrage vertical. Pas de texte, pas de logo, pas de visage reconnaissable.",
  "legende": "...",
  "hashtags": ["#...", "..."]
}}"""
    return _appel(cfg["ia"]["modele"], [
        {"role": "system", "content": _systeme(cfg, produits)},
        {"role": "user", "content": consigne},
    ])


def depuis_photo(cfg: dict, produits: list, image: Image.Image, note: str, hist: list) -> dict:
    petite = image.copy()
    petite.thumbnail((1024, 1024))
    tampon = io.BytesIO()
    petite.convert("RGB").save(tampon, "JPEG", quality=85)
    data_uri = "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()

    consigne = f"""Voici une vraie photo prise par l'entreprise. Rédige le post qui l'accompagne.
Note de l'entreprise sur la photo : {note or "(aucune)"}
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
    return _appel(cfg["ia"]["modele"], [
        {"role": "system", "content": _systeme(cfg, produits)},
        {"role": "user", "content": [
            {"type": "text", "text": consigne},
            {"type": "image_url", "image_url": {"url": data_uri}},
        ]},
    ])


def assembler(cfg: dict, contenu: dict, source: str) -> tuple[str, str]:
    """Renvoie (légende Instagram, titre TikTok)."""
    tags = []
    for t in cfg.get("hashtags_fixes", []) + list(contenu.get("hashtags", [])):
        t = "#" + str(t).lstrip("#").replace(" ", "")
        if t.lower() not in (x.lower() for x in tags):
            tags.append(t)
    tags = tags[: min(int(cfg.get("nb_hashtags", 12)), 30)]

    corps = contenu["legende"].strip()
    if source == "ia" and cfg.get("mention_ia"):
        corps += "\n\n" + cfg["mention_ia"]
    texte = corps + "\n\n" + " ".join(tags)
    return texte[:2200], texte[:2200]
