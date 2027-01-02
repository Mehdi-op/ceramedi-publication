"""Rédaction des posts avec Google Gemini (API gratuite, interface compatible OpenAI)."""
import base64
import io
import json
import os
import re
import time
import unicodedata
from pathlib import Path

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

# Formules d'accroche (inspirées des skills social / social-captions / hook-generator),
# adaptées à un fournisseur B2B de matières céramiques. L'IA en choisit une différente chaque jour.
FORMULES = {
    "chiffre": "ouvrir sur UN chiffre réel du catalogue relié à ce qu'il change pour l'atelier (ex. faible retrait = pièces qui gardent leurs cotes)",
    "conseil pratique": "« Pour [résultat concret], [geste ou réglage] » puis l'explication",
    "erreur à éviter": "« Erreur fréquente au [tournage/coulage/séchage] : ... » puis la bonne pratique",
    "idée reçue": "« Idée reçue : ... » puis « En réalité : ... », appuyé sur le catalogue",
    "comparaison": "deux options réelles comparées (ex. pâte plastique ou poudre pour coulage), en tranchant selon l'usage",
    "problème / solution": "un problème concret d'atelier, puis ce que le produit apporte, sans promesse",
    "étapes": "« De la [matière] à la pièce : 1) ... 2) ... 3) ... »",
    "coulisses": "ce qu'on voit vraiment dans l'atelier ou le stock, décrit concrètement",
    "question": "une vraie question ouverte aux céramistes (seule formule où la 1re ligne est une question)",
}
HASHTAGS_INTERDITS = {"#fyp", "#foryou", "#foryoupage", "#pourtoi", "#viral", "#instagood",
                      "#like4like", "#follow", "#explore", "#trending"}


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

FIABILITÉ (impératif)
- N'invente JAMAIS de chiffre, prix, température, délai, certification, caractéristique,
  témoignage de client, avis, résultat obtenu ou anecdote vécue. Seuls le catalogue et la note font foi.
- Pas de promesse ni de superlatif invérifiable (« garantit », « idéal », « parfait », « le meilleur »).
- Aucune promesse de santé ou de sécurité. Pour les poudres, ne minimise pas la question des poussières.

ACCROCHE
- La première ligne porte le message et tient en 125 caractères maximum (c'est ce qui s'affiche
  avant « plus »). Elle doit donner envie de lire en 5 à 10 mots, avec un fait concret.
- Pas d'emoji sur la première ligne. Ne commence ni par « Nous », ni par « Découvrez ».
- Pas de question en première ligne, sauf avec la formule « question ».
- L'accroche parle de l'INTÉRÊT DU LECTEUR (un usage, un problème d'atelier résolu, un geste, un
  résultat visible), pas seulement du produit. Schéma : [ce que le lecteur veut faire ou obtenir]
  puis [le produit]. Mauvais : « Format de 25 kg pour la poudre X. »
  N'utilise JAMAIS mot pour mot les exemples de ces consignes : chaque accroche est nouvelle.
- Place le mot-clé principal (produit, technique : tournage, coulage, faïence...) dans les 2 premières phrases.

CONTENU
- Écris le nom du produit EXACTEMENT comme dans le catalogue (« K 140 », « GW/SG-T », « SG Blanc PO »),
  jamais abrégé ni mélangé avec son format (pas de « Pain K 10 kg »).
- Ce n'est pas une fiche technique : 2 valeurs techniques AU MAXIMUM par légende, choisies pour
  l'angle du jour. Ne récite pas toute la fiche (elle est sur le site).
- Décris un usage concret à l'atelier : ce que le céramiste en fait, à quelle étape (préparation,
  tournage, coulage, séchage, cuisson). N'attribue au produit AUCUN usage, public ou type de pièce
  absent du catalogue (ex. « grandes pièces », « production en série ») : reste au niveau de ce que
  le catalogue dit (tournage, coulage, cuisson blanche...).
- Public : tous les produits s'adressent aux ateliers, aux artisans ET aux amateurs. Ne restreins
  jamais un produit à l'un d'eux (pas de « s'adresse aux ateliers ») ; si tu cites le public,
  cite les trois, ou parle directement au lecteur (« vous »).

STYLE
- Écris comme un artisan qui parle à d'autres artisans : précis, concret, chaleureux, vouvoiement.
- Paragraphes courts séparés par une ligne vide, mais pas une phrase par ligne sur tout le texte.
- À proscrire : tiret cadratin (—), « ce n'est pas X, c'est Y », questions auxquelles tu réponds
  toi-même (« Le résultat ? ... »), formules toutes faites (« Plongez dans », « Libérez »,
  « Le secret de », « Vous l'attendiez »), appâts à engagement (« Qu'en pensez-vous ? »,
  « Likez si », « Identifiez un ami »), emojis utilisés comme puces. 0 à 3 emojis au total.
- UN seul appel à l'action, à la fin : « {m['appel_action']} »

HASHTAGS
- 3 à 5 hashtags spécialisés (céramique, faïence, tournage, coulage, poterie, Tunisie...), sans accents.
- Jamais de hashtags génériques : {", ".join(sorted(HASHTAGS_INTERDITS))}.
- Pas de hashtags dans le texte des légendes : donne-les à part.

Réponds uniquement en JSON."""


def _derniers_sujets(hist: list, n: int = 30) -> str:
    sujets = [h.get("sujet", "") for h in hist[-n:] if h.get("sujet")]
    return "\n".join(f"- {s}" for s in sujets) or "(aucun)"


def _formules_disponibles(hist: list) -> str:
    recentes = [h.get("formule") for h in hist[-3:] if h.get("formule")]
    dispo = {k: v for k, v in FORMULES.items() if k not in recentes} or FORMULES
    return "\n".join(f"- {k} : {v}" for k, v in dispo.items())


def _champs_texte(cfg: dict) -> str:
    """Partie commune du JSON demandé : les textes Instagram, TikTok et l'accroche à l'écran."""
    court = cfg["marque"].get("appel_action_court", cfg["marque"]["appel_action"])
    return f'''"formule": "nom exact de la formule d'accroche choisie dans la liste",
  "legende_instagram": "300 à 900 caractères : accroche (1re ligne), puis 2 ou 3 paragraphes courts, puis l'appel à l'action",
  "legende_tiktok": "100 à 300 caractères : la même accroche raccourcie (80 caractères max), 1 ou 2 phrases, puis : {court}",
  "texte_ecran": ["1 ou 2 lignes affichées sur la vidéo les 3 premières secondes, 3 à 6 mots chacune, sans emoji ni hashtag : l'accroche en très court. (utilisé seulement quand le post ne porte pas sur un produit précis)"],
  "hashtags": ["#...", "3 à 5 au total"]'''

def _mise_en_oeuvre(produit: dict) -> str:
    """Scènes permises selon le façonnage du produit (une poudre ne va jamais sur un tour)."""
    if "poudre" in str(produit.get("categorie", "")).lower():
        return ("Façonnage : COULAGE. Ce produit est une poudre : montre la poudre, la barbotine (poudre mélangée"
                " à l'eau), le coulage dans des moules en plâtre, le démoulage, des pièces coulées crues puis cuites."
                " JAMAIS de tour de potier, de tournage ni de pâte en pain. MOULE DE COULAGE : un bloc de plâtre"
                " blanc mat, FERMÉ (deux parties serrées par une sangle ou un élastique), avec un seul trou de coulée"
                " sur le dessus où l'on verse la barbotine ; la pièce n'est jamais visible à l'intérieur. Pour le"
                " démoulage, le moule ouvert en deux montre seulement l'empreinte creuse et la pièce crue posée à"
                " côté.")
    if any("presse" in str(i).lower() for i in produit.get("infos", [])) or "presse" in str(
            produit.get("description", "")).lower():
        return ("Façonnage : PRESSE. Ce produit est une pâte plastique façonnée à la presse : montre le pain de"
                " pâte, la pâte coupée en galettes, une presse d'atelier avec son moule, des pièces pressées crues"
                " (assiettes, plats) puis cuites. JAMAIS de tour de potier ni de tournage, pas de"
                " barbotine.")
    return ("Façonnage : TOURNAGE. Ce produit est une pâte plastique : montre le pain de pâte, la pâte coupée,"
            " une boule de pâte centrée sur le tour, des pièces tournées crues puis cuites. Pas de moule ni de"
            " barbotine.")


def _ordre_images(photo_en_tete: bool) -> str:
    if photo_en_tete:
        return ("La VRAIE photo du produit tel qu'il est vendu (emballage et étiquette) ouvre déjà le post : tes"
                " descriptions sont les images SUIVANTES. La première de tes descriptions montre directement la"
                " matière déballée : pâte plastique nue, sans film ; ou poudre versée dans une coupelle.")
    return ("Si le post présente un produit, la première image montre le produit tel qu'il est vendu, dans son"
            " emballage avec son étiquette (pain de pâte crue sous film, sac de poudre). La DEUXIÈME image montre"
            " directement la matière déballée : pâte plastique nue, sans film ; ou poudre versée dans une coupelle.")


_REGLES_IMAGES = """- MÊME PIÈCE d'une image à l'autre : quand une pièce revient (crue puis cuite par exemple), décris-la
  avec EXACTEMENT les mêmes mots pour sa forme et sa taille réelle en centimètres (ex. « a small
  round bowl about 12 cm wide and 6 cm tall »), le même support, le même angle et la même distance
  de prise de vue. Seules la couleur et la surface changent après cuisson.
- PIÈCE SANS ANSE : choisis toujours une forme simple sans anse ni bec ni partie rapportée (bol,
  gobelet, vase, coupelle, assiette), jamais de tasse ou de mug à anse : elle reste identique d'une
  image à l'autre. Pièce saine, sans fissure ni éclat.
- Scènes simples et crédibles, un seul sujet principal par image.
- RÉALISME : privilégie ce que l'IA réussit : gros plans de matière (texture de la pâte, poudre),
  objets simples posés (pain de pâte, bol de poudre, pièce crue, outils). ÉVITE ce qu'elle rate : mains,
  visages, personnes, texte ou étiquette lisible, scènes chargées, objets complexes.
- Décris chaque image comme une vraie photo prise au smartphone dans un atelier : cadrage (gros plan,
  plan moyen), objectif (35 mm ou 50 mm), faible profondeur de champ, lumière naturelle d'une fenêtre,
  et des imperfections réelles (poussière de terre, traces de doigts, établi en bois usé, léger
  désordre flou à l'arrière-plan).
- N'utilise jamais : hyperrealistic, 8K, 4K, studio, perfect, flawless, render, CGI, masterpiece."""


def depuis_ia(cfg: dict, produits: list, produit: dict, pilier: str, hist: list, nb_images: int = 1,
              photo_en_tete: bool = False) -> dict:
    if nb_images > 1:
        consigne_nb = f"""- Il faut {nb_images} images qui s'enchaînent comme les plans d'une courte vidéo tournée dans
  le même atelier : {nb_images} plans différents du même sujet, qui racontent une petite progression
  (par exemple vue d'ensemble de l'établi, gros plan sur la matière, détail de texture très rapproché,
  outil posé à côté, pièce crue qui sèche, pièce finie). Varie les cadrages (plan moyen, gros plan,
  très gros plan) mais garde le même lieu, la même lumière et les mêmes couleurs."""
    else:
        consigne_nb = "- Une seule image."
    consigne = f"""Prépare le post du jour.
Type de post : {pilier}
Produit mis en avant : {produit['nom']} ({produit.get('categorie', '')})
Aspect de la matière crue : {produit.get('visuel', '')}
Couleur des pièces après cuisson : {produit.get('couleur_apres_cuisson', 'non indiquée')}

Consignes pour les images :
{consigne_nb}
- {_ordre_images(photo_en_tete)}
- Matière crue : respecte exactement l'aspect de la matière crue ci-dessus.
- {_mise_en_oeuvre(produit)}
- Pièce cuite (objet fini) : sa couleur est EXACTEMENT la couleur après cuisson ci-dessus.
  Aucune autre couleur de terre (pas de terre cuite orange ou rouge, sauf si c'est la couleur indiquée).
{_REGLES_IMAGES}

Sujets déjà publiés, à ne pas répéter :
{_derniers_sujets(hist)}

Formules d'accroche possibles (choisis la plus adaptée au type de post) :
{_formules_disponibles(hist)}

Réponds avec ce JSON :
{{
  "sujet": "résumé du post en une phrase",
  "prompts_image": ["{nb_images} description(s) EN ANGLAIS (60 mots maximum chacune) d'une photo prise au smartphone : sujet précis avec sa couleur exacte, matière et texture, lieu, cadrage, objectif, lumière naturelle, imperfections réelles, cadrage vertical. Pas de texte, pas de logo, pas de visage, pas de mains."],
  "couleur_image": "contrainte de couleur EN ANGLAIS, courte, tirée du produit : couleur de la matière crue et/ou couleur après cuisson, plus les couleurs à exclure",
  {_champs_texte(cfg)}
}}"""
    # Vraies photos du produit : l'IA y lit la couleur, la forme et le conditionnement réels.
    racine = Path(__file__).resolve().parent.parent
    references = [racine / r for r in produit.get("references") or [] if (racine / r).exists()]
    contenu_message = consigne
    if references:
        contenu_message = [{"type": "text", "text": consigne + f"""

PHOTOS DE RÉFÉRENCE JOINTES : {len(references)} vraie(s) photo(s) du produit {produit['nom']}.
- Ignore le fond, le logo et le texte des étiquettes.
- Reproduis FIDÈLEMENT dans chaque prompt la matière crue telle qu'elle apparaît sur ces photos :
  sa couleur exacte (décris la teinte en anglais avec précision, par exemple « medium greyish taupe »
  plutôt que « beige »), sa forme et son conditionnement (pain rectangulaire, film plastique, sac,
  poudre dans une coupelle...). Si la photo contredit la description texte, la photo a raison.
- « couleur_image » doit reprendre cette teinte réelle de la matière crue."""}]
        for r in references[:3]:
            contenu_message.append({"type": "image_url", "image_url": {"url": _data_uri(Image.open(r).convert("RGB"))}})
        print(f"Photos de référence envoyées à l'IA : {', '.join(r.name for r in references[:3])}")
    contenu = _appel(cfg["ia"], [
        {"role": "system", "content": _systeme(cfg, produits)},
        {"role": "user", "content": contenu_message},
    ])
    prompts = contenu.get("prompts_image") or [contenu.get("prompt_image", "")]
    if isinstance(prompts, str):
        prompts = [prompts]
    contenu["prompts_image"] = [p for p in prompts if p][:nb_images] or [contenu.get("sujet", "")]
    return contenu


def depuis_inspiration(cfg: dict, produits: list, theme: str, hist: list, nb_images: int = 1) -> dict:
    """Post d'inspiration autour de la céramique claire, sans produit mis en avant."""
    consigne_nb = (f"- Il faut {nb_images} images qui s'enchaînent comme les plans d'une courte vidéo : le même"
                   " lieu, la même lumière, une petite progression, des cadrages variés." if nb_images > 1
                   else "- Une seule image.")
    consigne = f"""Prépare le post du jour : un post d'INSPIRATION, sans mettre en avant un produit précis.
Thème : {theme}
Univers : la céramique claire, celle que permettent nos matières : faïence qui cuit blanc, blanc crème
ou très clair, pièces crues gris-brun clair avant cuisson, émaux doux et lumineux. Esthétique
méditerranéenne, sobre et chaleureuse.

Consignes pour le texte :
- Ne vends aucun produit, ne cite aucun nom de produit ni aucun chiffre technique. Partage une idée,
  une technique, une observation ou une inspiration utile aux céramistes.
- Termine par une question ouverte ou une invitation douce à découvrir nos matières (sans les nommer).

Consignes pour les images :
{consigne_nb}
- Pièces cuites : blanches, blanc crème ou très claires, mates ou émaillées dans des tons doux et clairs.
  Pas de terre cuite orange ou rouge, pas de grès foncé, pas de couleurs vives.
{_REGLES_IMAGES}

Sujets déjà publiés, à ne pas répéter :
{_derniers_sujets(hist)}

Formules d'accroche possibles (choisis la plus adaptée au type de post) :
{_formules_disponibles(hist)}

Réponds avec ce JSON :
{{
  "sujet": "résumé du post en une phrase",
  "prompts_image": ["{nb_images} description(s) EN ANGLAIS (60 mots maximum chacune) d'une photo prise au smartphone : sujet précis avec sa couleur exacte, matière et texture, lieu, cadrage, objectif, lumière naturelle, imperfections réelles, cadrage vertical. Pas de texte, pas de logo, pas de visage, pas de mains."],
  "couleur_image": "contrainte de couleur EN ANGLAIS, courte : tons clairs de la céramique, plus les couleurs à exclure",
  {_champs_texte(cfg)}
}}"""
    contenu = _appel(cfg["ia"], [
        {"role": "system", "content": _systeme(cfg, produits)},
        {"role": "user", "content": consigne},
    ])
    prompts = contenu.get("prompts_image") or [contenu.get("prompt_image", "")]
    if isinstance(prompts, str):
        prompts = [prompts]
    contenu["prompts_image"] = [p for p in prompts if p][:nb_images] or [contenu.get("sujet", "")]
    contenu["produit"] = None
    return contenu


def _data_uri(image: Image.Image) -> str:
    petite = image.copy()
    petite.thumbnail((1024, 1024))
    tampon = io.BytesIO()
    petite.convert("RGB").save(tampon, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()


def depuis_photos(cfg: dict, produits: list, images: list, note: str, hist: list, nb_extraits: int = 0,
                  reel_photos: bool = False, nb_videos: int = 1, reel_partiel: str = "",
                  reels_multiples: list = (), etiquettes: list = ()) -> dict:
    """nb_extraits : les nb_extraits dernières images sont des extraits de la vraie vidéo (ordre chronologique).
    reel_photos : un Reel diaporama des photos est publié en plus du carrousel (il lui faut sa propre légende).
    reel_partiel : ce que montre le Reel (et TikTok) coupé, si le montage est plus long ; vide s'il montre tout.
    reels_multiples : un Reel par procédé : ce que montre chacun ; il faut alors une légende par Reel.
    etiquettes : ce qu'est chaque image (« photo 1 », « vidéo 2, extrait 1 sur 3 »...), écrit avant elle."""
    plusieurs = len(images) > 1
    nb_photos = len(images) - nb_extraits
    video_a_part = bool(nb_extraits and nb_photos)      # photos ET vidéo : publiées séparément
    court = cfg["marque"].get("appel_action_court", cfg["marque"]["appel_action"])
    video = ""
    champ_video = ""
    if video_a_part or reel_photos:
        video += f"""
CHAQUE PUBLICATION A SA PROPRE LÉGENDE ET SES PROPRES HASHTAGS, différents des autres (autre accroche,
autres phrases, autres hashtags), qui décrivent ce que montre CETTE publication :
- « legende_instagram » et « legende_tiktok » : le post photo / carrousel ({nb_photos} photo(s)) :
  UNIQUEMENT ce que montrent les photos (par exemple le sac, la poudre, la pâte, une pièce), plus les
  informations du catalogue sur ce produit. Si une vidéo accompagne les photos, ne parle pas de ce
  qu'elle montre (geste, versement, moule...) dans ces légendes."""
    if reel_photos:
        video += """
- « legende_reel_photos » : le Reel diaporama de ces mêmes photos : un autre angle (par exemple
  l'usage à l'atelier ou le résultat), sans reprendre les phrases du carrousel."""
        champ_video += ''',
  "legende_reel_photos": "200 à 600 caractères : accroche différente de legende_instagram, puis l'appel à l'action",
  "hashtags_reel_photos": ["3 à 5 hashtags pour ce Reel, différents de ceux de hashtags"]'''
    if nb_extraits:
        video += f"""
Les {nb_extraits} dernières images sont des extraits de la VIDÉO, dans l'ordre chronologique."""
        if video_a_part and len(reels_multiples) > 1:
            liste = "\n".join(f"  Reel {k + 1} : {p}" for k, p in enumerate(reels_multiples))
            video += f""""
- Le montage est publié en {len(reels_multiples)} REELS (et autant de vidéos TikTok), un par étape, dans
  l'ordre (photos et vidéos numérotées dans l'ordre du dossier ; les extraits de chaque vidéo se suivent) :
{liste}
  Rédige « reels » : pour CHAQUE Reel, dans l'ordre, une légende Instagram, une légende TikTok et des
  hashtags qui parlent UNIQUEMENT de ce que montre CE Reel (rien des autres), chacun avec une accroche et
  des phrases différentes, et différentes du carrousel. Ne décris pas les gestes des vidéos dans les
  légendes du carrousel."""
            champ_video += f''',
  "reels": [{{"legende": "200 à 600 caractères : accroche propre à ce Reel, ce qu'il montre dans l'ordre, puis l'appel à l'action", "legende_tiktok": "100 à 300 caractères : ce qu'on voit dans ce Reel, puis : {court}", "hashtags": ["3 à 5 hashtags propres à ce Reel, différents des autres listes"]}}, "... un objet par Reel, {len(reels_multiples)} au total"]'''
        elif video_a_part:
            video += """
- « legende_video » (Reel) et « legende_tiktok_video » : le Reel est UN montage qui enchaîne les photos
  et les vidéos dans l'ordre du dossier. Raconte ce déroulé en suivant cet ordre (par exemple la matière,
  puis le geste, puis la pièce obtenue), uniquement ce qui est visible, avec d'autres phrases que le
  carrousel. Ne décris pas les gestes des vidéos dans les légendes du carrousel."""
            champ_video += f''',
  "legende_video": "200 à 600 caractères : accroche propre au Reel, le déroulé photos et vidéos dans l'ordre, puis l'appel à l'action",
  "legende_tiktok_video": "100 à 300 caractères : ce qu'on voit dans la vidéo, puis : {court}",
  "hashtags_video": ["3 à 5 hashtags propres à la vidéo (geste, technique montrée), différents des autres listes"]'''
        else:
            video += """
- Dans les légendes Instagram et TikTok, décris en une phrase ce que montre la vidéo (le geste,
  l'étape), uniquement ce qui est visible."""
        if reel_partiel:
            video += f"""
- LE REEL ET LA VIDÉO TIKTOK SONT COUPÉS à {reel_partiel}. Leurs légendes
  ({'« legende_video », « legende_tiktok_video »' if video_a_part else '« legende_instagram », « legende_tiktok »'})
  ne parlent QUE de cette partie : rien de ce qui vient après (autres vidéos, pièces finies, vues 3D...)."""
        if nb_videos > 1:
            par = nb_extraits // nb_videos
            groupes_txt = ("chaque image est précédée de son étiquette (« photo 1 », « vidéo 2, extrait 1 sur 3 »...)"
                           if etiquettes else f"les extraits vont par groupes de {par} images, vidéo 1 d'abord, puis vidéo 2, etc.")
            video += f"""
- Il y a {nb_videos} vidéos, enchaînées : {groupes_txt}. Rédige « textes_videos » : pour CHAQUE vidéo, dans l'ordre, 2 lignes affichées au
  début de cette vidéo, qui disent rapidement ce qui s'y passe (chaque vidéo a son propre texte)."""
            champ_video += f''',
  "textes_videos": [["2 lignes de 3 à 7 mots chacune pour la vidéo 1, sans emoji ni hashtag (forme : « [geste ou étape] [produit] », puis « [où ou comment] » ; d'après ses images uniquement)", "..."], "... une paire de lignes par vidéo, {nb_videos} au total"]'''
        else:
            video += """
- Rédige aussi « texte_video » : 2 lignes affichées sur la vidéo, qui disent rapidement ce qui s'y passe."""
            champ_video += ''',
  "texte_video": ["2 lignes de 3 à 7 mots chacune, sans emoji ni hashtag, qui décrivent ce qui se passe dans la vidéo (forme : « [geste ou étape] [produit] », puis « [où ou comment] » ; d'après les images uniquement)"]'''
    consigne = f"""Voici {"une série de " + str(len(images)) + " vraies photos" if plusieurs else "une vraie photo"} prise(s) par l'entreprise.
{"Elles seront publiées ensemble (carrousel Instagram et diaporama TikTok). " if plusieurs else ""}Rédige le post qui l'accompagne.
Note de l'entreprise : {note or "(aucune)"}
Décris uniquement ce qui est réellement visible ; appuie-toi sur la note pour identifier le produit.{video}

Sujets déjà publiés, à ne pas répéter :
{_derniers_sujets(hist)}

Formules d'accroche possibles :
{_formules_disponibles(hist)}

Réponds avec ce JSON :
{{
  "sujet": "résumé du post en une phrase",
  "produit": "nom du produit du catalogue concerné, ou null",
  {_champs_texte(cfg)}{champ_video}
}}"""
    parts = [{"type": "text", "text": consigne}]
    for k, img in enumerate(images[:10]):
        if k < len(etiquettes):       # l'IA sait ce qu'est chaque image (photo n, extrait de la vidéo n)
            parts.append({"type": "text", "text": f"Image {k + 1} : {etiquettes[k]}"})
        parts.append({"type": "image_url", "image_url": {"url": _data_uri(img)}})
    return _appel(cfg["ia"], [
        {"role": "system", "content": _systeme(cfg, produits)},
        {"role": "user", "content": parts},
    ])

def _nettoyer(texte: str) -> str:
    """Dernières corrections de style, au cas où l'IA aurait laissé passer quelque chose."""
    texte = texte.replace(" — ", ", ").replace("—", ", ").replace(" – ", ", ")
    return re.sub(r"\n{3,}", "\n\n", texte).strip()


def hashtags(cfg: dict, contenu: dict, cle: str = "hashtags") -> list:
    """Hashtags fixes + ceux de l'IA pour une publication (cle : hashtags, hashtags_reel_photos, hashtags_video).
    Repli sur la liste principale si l'IA n'a pas fourni celle de la publication."""
    tags = []
    propres = contenu.get(cle) or contenu.get("hashtags", [])
    if isinstance(propres, str):
        propres = propres.split()
    for t in cfg.get("hashtags_fixes", []) + list(propres):
        t = unicodedata.normalize("NFKD", str(t).lstrip("#").replace(" ", "").lower())
        t = "#" + "".join(ch for ch in t if not unicodedata.combining(ch))
        if len(t) > 1 and t not in tags and t not in HASHTAGS_INTERDITS:
            tags.append(t)
    return tags[: max(1, min(int(cfg.get("nb_hashtags", 5)), 30))]


def assembler(cfg: dict, contenu: dict, source: str) -> tuple[str, str]:
    """Renvoie (légende Instagram, légende TikTok), hashtags compris."""
    tags = " ".join(hashtags(cfg, contenu))
    instagram = _nettoyer(contenu.get("legende_instagram") or contenu.get("legende", ""))
    if source == "ia" and cfg.get("mention_ia"):
        instagram += "\n\n" + cfg["mention_ia"]
    tiktok = _nettoyer(contenu.get("legende_tiktok") or instagram[:300])
    return (instagram + "\n\n" + tags)[:2200], (tiktok + "\n\n" + tags)[:2200]


def legendes(cfg: dict, contenu: dict, source: str) -> dict:
    """Une légende par publication : post (photos), reel_photos (diaporama), video (Reel de la vidéo),
    tiktok (photos ou vidéo seule), tiktok_video. Repli sur la légende du post si le champ manque."""
    post, tiktok = assembler(cfg, contenu, source)

    def avec_tags(cle: str, cle_tags: str, defaut: str) -> str:
        t = _nettoyer(contenu.get(cle) or "")
        if not t:      # pas de légende propre : celle du post, mais avec les hashtags de la publication
            t = defaut.rsplit("\n\n", 1)[0]
        return (t + "\n\n" + " ".join(hashtags(cfg, contenu, cle_tags)))[:2200]
    reels = []          # un Reel par procédé : (légende Instagram, légende TikTok) de chacun
    for k, r in enumerate(x for x in (contenu.get("reels") or []) if isinstance(x, dict)):
        contenu[f"_tags_reel{k}"] = r.get("hashtags") or contenu.get("hashtags_video")
        contenu[f"_leg_reel{k}"], contenu[f"_tk_reel{k}"] = r.get("legende"), r.get("legende_tiktok")
        reels.append((avec_tags(f"_leg_reel{k}", f"_tags_reel{k}", post),
                      avec_tags(f"_tk_reel{k}", f"_tags_reel{k}", tiktok)))
    reels += [(avec_tags("legende_video", "hashtags_video", post),
               avec_tags("legende_tiktok_video", "hashtags_video", tiktok))] * 8   # repli si l'IA en a fourni moins
    return {"post": post, "reels": reels, "reel_photos": avec_tags("legende_reel_photos", "hashtags_reel_photos", post),
            "video": avec_tags("legende_video", "hashtags_video", post), "tiktok": tiktok,
            "tiktok_video": avec_tags("legende_tiktok_video", "hashtags_video", tiktok)}


def _fiche(produits: list, nom: str | None) -> dict | None:
    """Fiche du catalogue, en ignorant majuscules, espaces et ponctuation (« GWSG-T » = « GW/SG-T »)."""
    cle = lambda s: re.sub(r"[^a-z0-9]", "", str(s).lower())
    return next((p for p in produits if nom and cle(p.get("nom", "")) == cle(nom)), None)


def format_produit(produits: list, nom: str | None) -> str | None:
    """« Sac de 25 kg », « Pain de 10 kg »... d'après la ligne « Format : » du catalogue."""
    for info in (_fiche(produits, nom) or {}).get("infos", []):
        if str(info).lower().startswith("format"):
            f = str(info).split(":", 1)[-1].strip()
            return f[:1].upper() + f[1:]
    return None


def texte_ecran(contenu: dict, produits: list, nom: str | None) -> list:
    """Lignes affichées sur la vidéo. Pour un produit du catalogue, elles sont fixes et exactes :
    « Poudre pour coulage GW/SG-T » / « Sac de 25 kg ». Sinon, l'accroche courte de l'IA."""
    fiche = _fiche(produits, nom)
    if fiche:
        cat = str(fiche.get("categorie", "")).strip()
        identite = f"{cat[:1].upper() + cat[1:]} {fiche['nom']}".strip()
        return [l for l in (identite, format_produit(produits, nom)) if l]
    lignes = contenu.get("texte_ecran") or []
    if isinstance(lignes, str):
        lignes = [lignes]
    return [_nettoyer(str(l)) for l in lignes if str(l).strip()][:2]


def textes_videos(contenu: dict, nb: int) -> list:
    """Les 2 lignes de chaque vidéo d'un montage (liste de nb listes ; vides si l'IA n'en a pas rédigé)."""
    blocs = contenu.get("textes_videos") or []
    sortie = []
    for i in range(nb):
        b = blocs[i] if i < len(blocs) else []
        if isinstance(b, str):
            b = [b]
        sortie.append([_nettoyer(str(l)) for l in b if str(l).strip()][:2])
    if nb and not sortie[0]:
        sortie[0] = texte_video(contenu)
    return sortie


def texte_video(contenu: dict) -> list:
    """Les 2 lignes qui décrivent la vraie vidéo, affichées sur elle (vide s'il n'y en a pas)."""
    lignes = contenu.get("texte_video") or []
    if isinstance(lignes, str):
        lignes = [lignes]
    return [_nettoyer(str(l)) for l in lignes if str(l).strip()][:2]
