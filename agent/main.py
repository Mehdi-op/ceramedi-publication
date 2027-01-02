"""Agent de publication quotidienne Instagram + TikTok.

Deux créneaux par jour (l'astuce du jour, à 13 h, est dans astuce.py) :
  matin (10 h) : les photos du dossier du jour, en post (carrousel) + Story (diaporama avec musique) ;
                 sans photo dans le dossier : images IA, en Story seulement.
  soir  (18 h) : un Reel de 30 s max (+ Story + TikTok) : la vidéo suivante du plus ancien dossier commencé
                 (une par jour ; les vues 3D ensemble, en dernier) ; sans vidéo en attente : Reel d'images IA animées.
  Un dossier est rangé dans photos/publiees/ quand ses photos et toutes ses vidéos sont parues.

Variables d'environnement :
  CRENEAU   matin ou soir (défaut : soir)
  TEST=1    génère le post dans sortie/ sans rien publier ni modifier le dépôt
  FORCE=1   publie tout de suite, sans vérifier l'heure ni si un post est déjà sorti aujourd'hui
"""
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

import instagram
import montage
import texte
import tiktok
import visuels
from outils import (RACINE, annoter_erreur, charger_historique, charger_yaml,
                    commit_push, enregistrer_historique, enregistrer_secret, nettoyer_medias)

A_PUBLIER = RACINE / "photos" / "a_publier"
PUBLIEES = RACINE / "photos" / "publiees"
MUSIQUES = RACINE / "musiques"


def _est_image(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() in visuels.EXTENSIONS


def _est_media(p: Path) -> bool:
    return _est_image(p) or montage.est_video(p)


def est_vue_3d(f: Path) -> bool:
    return montage.est_video(f) and f.stem.upper().endswith("_3D")


def groupes_reels(fichiers: list) -> list:
    """Reels : UNIQUEMENT des vidéos, jamais de photo. Un Reel par vraie vidéo (procédé), dans l'ordre du dossier,
    puis un Reel avec toutes les vues 3D (_3D.mp4) enchaînées. Indices dans fichiers ; [] sans vidéo."""
    groupes = [[i] for i, f in enumerate(fichiers) if montage.est_video(f) and not est_vue_3d(f)]
    vues_3d = [i for i, f in enumerate(fichiers) if est_vue_3d(f)]
    return groupes + ([vues_3d] if vues_3d else [])


def parts_des_reels(fichiers: list, cfg_video: dict, groupes: list) -> list:
    """Pour chaque Reel : (ce qu'il montre, coupé ?). Photos et vidéos numérotées dans l'ordre du dossier."""
    limite = float(cfg_video.get("duree_max_reel", 90))
    t = float(cfg_video.get("transition", 0.6))
    d = float(cfg_video.get("duree_par_image", 5)) if len(fichiers) > 1 else float(cfg_video.get("duree_image_seule", 10))
    dmax = float(cfg_video.get("duree_max_video", 90))
    noms, n_ph, n_vi = [], 0, 0
    for f in fichiers:
        if montage.est_video(f):
            n_vi += 1
            noms.append((f"la vidéo {n_vi}" + (" (vue 3D)" if est_vue_3d(f) else ""),
                         min(montage.infos_video(f)[0], dmax), True))
        else:
            n_ph += 1
            noms.append((f"la photo {n_ph}", d, False))
    parts = []
    for g in groupes:
        debut, vus, coupe = 0.0, [], False
        for i in g:
            nom, duree, video = noms[i]
            if debut >= limite - 1 and vus:
                coupe = True
                break
            if limite - debut < duree - 0.5:
                vus.append(f"les {limite - debut:.0f} premières secondes de {nom} (sur {duree:.0f} s)" if video else nom)
                coupe = True
                break
            vus.append(nom)
            debut += duree - t
        parts.append((", puis ".join(vus), coupe))
    return parts


def part_du_reel(fichiers: list, cfg_video: dict) -> str:
    """Ce que montre le Reel unique coupé à duree_max_reel ; vide s'il montre tout le montage."""
    if not any(montage.est_video(f) for f in fichiers):
        return ""
    vus, coupe = parts_des_reels(fichiers, cfg_video, [[i for i, f in enumerate(fichiers) if montage.est_video(f)]])[0]
    limite = float(cfg_video.get("duree_max_reel", 90))
    return f"{limite:.0f} s : {vus} (photos et vidéos numérotées dans l'ordre du dossier)" if coupe else ""


def lisible(texte_ecran: list) -> str:
    """Texte à l'écran pour les journaux : lignes, ou blocs [(début, lignes)] d'un montage de vidéos."""
    if texte_ecran and isinstance(texte_ecran[0], tuple):
        return " | ".join(f"{b[0]:.0f} s : " + " / ".join(b[1]) for b in texte_ecran)
    return " / ".join(texte_ecran)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def produit_du_dossier(nom: str, produits: list) -> dict | None:
    """Produit dont le nom figure dans celui du dossier (WB30PM → WB 30 PM ; le plus long gagne), sinon None."""
    trouves = [p for p in produits if _norm(p["nom"]) and _norm(p["nom"]) in _norm(nom)]
    return max(trouves, key=lambda p: len(_norm(p["nom"]))) if trouves else None


def contenu_element(element: Path) -> tuple[list, str] | None:
    """(fichiers photo/vidéo, note) d'un élément (fichier ou dossier), ou None s'il n'a pas de média."""
    if _est_media(element):
        note = element.with_suffix(".txt")
        return [element], note.read_text(encoding="utf-8").strip() if note.exists() else ""
    if element.is_dir():
        medias = sorted((p for p in element.iterdir() if _est_media(p)), key=lambda p: p.name.lower())
        if medias:
            return medias, "\n".join(n.read_text(encoding="utf-8").strip() for n in sorted(element.glob("*.txt")))
    return None


def elements_a_publier() -> list:
    """[(élément, fichiers, note)] de photos/a_publier/, dans l'ordre alphabétique."""
    if not A_PUBLIER.exists():
        return []
    return [(e, *c) for e in sorted(A_PUBLIER.iterdir(), key=lambda p: p.name.lower()) if (c := contenu_element(e))]


def trouver_element(nom: str) -> tuple[Path, list, str]:
    """Élément encore dans a_publier/ (dossier en cours) ou déjà rangé dans publiees/ (rattrapage)."""
    for base in (A_PUBLIER, PUBLIEES):
        c = contenu_element(base / nom)
        if c:
            return (base / nom, *c)
    raise FileNotFoundError(f"rattrapage impossible : {nom} introuvable dans photos/")


def etat_dossier(nom: str, hist: list) -> tuple[bool, set]:
    """(photos du dossier parues à 10 h ?, noms des vidéos déjà parues en Reel à 18 h)."""
    matin = any(h.get("creneau") == "matin" and h.get("dossier") == nom and h.get("publie") for h in hist)
    vues = {v for h in hist if h.get("creneau") == "soir" and h.get("dossier") == nom and h.get("publie")
            for v in h.get("videos") or []}
    return matin, vues


def groupes_restants(fichiers: list, vues: set) -> list:
    """Reels encore à publier : une vraie vidéo par Reel, puis les vues 3D ensemble (indices dans fichiers)."""
    return [g for g in groupes_reels(fichiers) if not all(fichiers[i].name in vues for i in g)]


def lire_consignes(note: str) -> tuple[str, dict]:
    """Lignes « son: original|musique|aucun » et « musique: fichier.mp3 » de la note : consignes de montage,
    retirées du texte envoyé à l'IA."""
    consignes, lignes = {}, []
    for ligne in note.splitlines():
        m = re.match(r"\s*(son|musique)\s*:\s*(.+?)\s*$", ligne, re.IGNORECASE)
        if m:
            consignes[m[1].lower()] = m[2]
        else:
            lignes.append(ligne)
    return "\n".join(lignes).strip(), consignes


def verifier_comptes() -> str:
    """Mode test : vérifie les accès Instagram / TikTok en lecture seule, sans rien publier ni renouveler."""
    lignes = []
    if os.environ.get("IG_TOKEN"):
        try:
            info = instagram.description(instagram.connecter(os.environ["IG_TOKEN"]))
            lignes.append(f"Instagram : OK, {info}")
            print(f"::notice title=Instagram OK::{info}")
        except Exception as e:
            lignes.append(f"Instagram : ERREUR {e}")
            annoter_erreur("Token Instagram", str(e))
    else:
        lignes.append("Instagram : secret IG_TOKEN absent")
    if os.environ.get("TIKTOK_REFRESH_TOKEN"):
        try:
            acces, refresh = tiktok.rafraichir(os.environ["TIKTOK_CLIENT_KEY"], os.environ["TIKTOK_CLIENT_SECRET"],
                                               os.environ["TIKTOK_REFRESH_TOKEN"])
            if refresh != os.environ["TIKTOK_REFRESH_TOKEN"]:
                enregistrer_secret("TIKTOK_REFRESH_TOKEN", refresh)   # TikTok l'a changé : on garde le nouveau
            info = tiktok.verifier(acces)
            lignes.append(f"TikTok : OK, {info}")
            print(f"::notice title=TikTok OK::{info}")
        except Exception as e:
            lignes.append(f"TikTok : ERREUR {e}")
            annoter_erreur("TikTok", str(e))
    else:
        lignes.append("TikTok : secret TIKTOK_REFRESH_TOKEN absent")
    return "\n".join(lignes)


def produit_le_moins_publie(produits: list, hist: list) -> dict:
    """Un produit jamais publié (nouveau dans produits.yaml) passe en premier. Sinon, le moins publié
    depuis qu'il est arrivé dans le fil (publications rapportées au nombre de posts depuis sa première
    apparition), pour qu'un nouveau venu ne soit pas choisi à chaque fois en rattrapant les anciens ;
    à égalité, le moins récent."""
    def cle(p):
        indices = [i for i, h in enumerate(hist) if h.get("produit") == p["nom"]]
        if not indices:
            return 0, 0.0, -1
        return 1, len(indices) / (len(hist) - indices[0]), indices[-1]
    return min(produits, key=cle)


def post_inspiration(cfg: dict, produits: list, hist: list) -> str | None:
    """Thème d'inspiration si c'est son tour, sinon None (post produit).
    Tant que chaque produit n'a pas eu son post IA, on ne fait que des posts produit ; ensuite on alterne."""
    reglage = cfg.get("inspiration") or {}
    themes = reglage.get("themes") or []
    if not reglage.get("actif", True) or not themes:
        return None
    ia = [h for h in hist if h.get("source") == "ia"]
    if not all(any(h.get("produit") == p["nom"] for h in ia) for p in produits):
        return None
    if ia[-1].get("genre") == "inspiration":
        return None                                   # le dernier était une inspiration : retour aux produits
    nb_insp = sum(1 for h in ia if h.get("genre") == "inspiration")
    return themes[nb_insp % len(themes)]


def main() -> int:
    cfg = charger_yaml("config.yaml")
    produits = [p for p in charger_yaml("produits.yaml").get("produits", []) if p.get("actif", True)]
    hist = charger_historique()
    test = os.environ.get("TEST") == "1"
    force = os.environ.get("FORCE") == "1"
    maintenant = datetime.now(ZoneInfo(cfg.get("fuseau", "Europe/Paris")))
    aujourdhui = maintenant.date().isoformat()
    creneau = os.environ.get("CRENEAU", "soir").strip().lower() or "soir"
    if creneau not in ("matin", "soir"):
        raise SystemExit(f"CRENEAU inconnu : {creneau} (matin ou soir)")
    heure = int((cfg.get("heures") or {}).get(creneau, 10 if creneau == "matin" else cfg.get("heure_publication", 18)))
    print(f"Créneau : {creneau} ({heure} h)")

    # Rattrapage : un format a échoué plus tôt aujourd'hui alors que d'autres sont passés
    # (ex. Story publiée, post refusé). Le lancement suivant ne republie que ce qui manque.
    max_rattrapages = int(cfg.get("max_rattrapages", 2))
    en_attente = None if test else next(
        (h for h in reversed(hist) if h.get("date") == aujourdhui and h.get("a_rattraper")
         and h.get("creneau", "soir") == creneau and h.get("rattrapages", 0) < max_rattrapages), None)

    if not cfg.get("actif", True) and not (test or force):
        print("Agent désactivé dans config.yaml (actif: false).")
        return 0
    if not (test or force):
        if maintenant.hour < heure:
            print(f"Il est {maintenant:%H:%M}, trop tôt pour le créneau de {heure} h : rien à faire.")
            return 0
        if not en_attente and any(h.get("date") == aujourdhui and h.get("publie")
                                  and h.get("creneau", "soir") == creneau for h in hist):
            print(f"La publication de {heure} h est déjà faite aujourd'hui.")
            return 0
    if not produits:
        print("Aucun produit actif dans produits.yaml.")
        return 1

    # 1. Contenu : vraies photos/vidéos s'il en reste, sinon visuels IA réalistes
    forcer_ia = os.environ.get("CONTENU") == "ia" and (test or force)   # essai : images IA même s'il reste des photos
    if forcer_ia:
        print("::notice title=Contenu forcé::images IA (les photos de a_publier/ ne sont pas utilisées)")
    dossier_impose = os.environ.get("DOSSIER", "").strip() if (test or force) else ""
    dossier_impose = "" if dossier_impose.lower() == "suivant" else dossier_impose
    # Un dossier est fini avant de passer au suivant :
    # 10 h : dossier en cours (photos déjà parues, vidéos restantes) : images IA sur son produit, en Story ;
    #        sinon le dossier suivant : ses photos.
    # 18 h : le dossier commencé dont il reste une vidéo : la suivante (une par jour).
    suivant, dossier_du_jour, produit_vise = None, None, None
    if not (en_attente or forcer_ia):
        candidats = elements_a_publier()
        if dossier_impose:
            candidats = [c for c in candidats if c[0].name.lower() == dossier_impose.lower()]
            if not candidats:
                raise SystemExit(f"« {dossier_impose} » introuvable dans photos/a_publier/")
        for element_c, fichiers_c, note_c in candidats:
            matin_fait, vues = etat_dossier(element_c.name, hist)
            restants = groupes_restants(fichiers_c, vues)
            if creneau == "matin" and matin_fait and restants and not dossier_impose:
                dossier_du_jour = element_c.name      # dossier pas fini : on ne passe pas encore au suivant
                produit_vise = (produit_du_dossier(element_c.name, produits) or {}).get("nom")
                break
            if creneau == "matin" and (dossier_impose or not matin_fait):
                dossier_du_jour = element_c.name
                photos_c = [f for f in fichiers_c if _est_image(f)]
                if photos_c:
                    suivant = (element_c, photos_c, note_c)
                else:      # dossier sans photo : images IA sur son produit, en Story seulement
                    produit_vise = (produit_du_dossier(element_c.name, produits) or {}).get("nom")
                break
            if creneau == "soir" and restants and (dossier_impose or matin_fait):
                dossier_du_jour = element_c.name
                suivant = (element_c, [fichiers_c[i] for i in restants[0]], note_c)
                break
        if creneau == "soir" and not suivant:
            # Pas de vidéo en attente : Reel d'images IA animées, sur le produit de la publication de ce matin.
            matin_h = next((h for h in reversed(hist) if h.get("date") == aujourdhui
                            and h.get("creneau") == "matin" and h.get("publie")), None)
            if matin_h:
                produit_vise = matin_h.get("produit")
    if dossier_du_jour:
        print(f"Dossier : {dossier_du_jour}" + ("" if suivant else f" (contenu IA{', ' + produit_vise if produit_vise else ''})"))
    fournisseurs_image = []
    cfg_video = cfg.get("video") or {}
    if en_attente:
        # Même contenu, même texte (pas de nouvel appel à l'IA), seuls les formats manquants seront publiés
        e = en_attente
        print(f"::notice title=Rattrapage::formats à republier : {', '.join(e['a_rattraper'])}")
        source, genre, produit_nom, pilier, contenu = e["source"], e["genre"], e.get("produit"), e.get("pilier"), e["contenu"]
        fournisseurs_image = e.get("images_ia") or []
        dossier_du_jour = e.get("dossier")
        if source == "photo":
            element, fichiers, note = trouver_element(e["photo"])
            note, consignes = lire_consignes(note)
            if creneau == "soir":         # la ou les vidéos de ce Reel
                fichiers = [f for f in fichiers if f.name in (e.get("videos") or [])]
            else:                         # les photos
                fichiers = [f for f in fichiers if _est_image(f)]
            photos = [f for f in fichiers if _est_image(f)]
            videos = [f for f in fichiers if montage.est_video(f)]
            groupes = groupes_reels(fichiers)
        else:
            element, fichiers, photos, videos, consignes, groupes = None, [], [], [], {}, []
            photos_ia = [RACINE / m for m in e.get("medias", [])]
        images = [visuels.ouvrir_photo(f) for f in (photos if source == "photo" else photos_ia)]
    elif suivant:
        source = "photo"
        element, fichiers, note = suivant
        note, consignes = lire_consignes(note)
        photos = [f for f in fichiers if _est_image(f)]
        videos = [f for f in fichiers if montage.est_video(f)]
        if len(fichiers) >= 2:
            genre = "serie"
        else:
            genre = "video" if videos else "photo"
        print(f"Contenu réel : {element.name} ({len(photos)} photo(s), {len(videos)} vidéo(s), {genre})")
        images = [visuels.ouvrir_photo(f) for f in photos]
        # Aperçus pour l'IA (10 images au plus), chacun avec son étiquette : toutes les photos, 1 extrait par
        # vue 3D, le reste partagé entre les vraies vidéos (4 au plus chacune).
        apercus_ia, etiquettes = list(images), [f"photo {i + 1}" for i in range(len(images))]
        reelles = [v for v in videos if not est_vue_3d(v)]
        par_video = max(1, min(4, (10 - len(images) - (len(videos) - len(reelles))) // max(1, len(reelles))))
        for k, v in enumerate(videos, 1):
            extraits = montage.images_de_video(v, 1 if est_vue_3d(v) else par_video)
            apercus_ia += extraits
            etiquettes += [f"vidéo {k}" + (" (vue 3D de la pièce)" if est_vue_3d(v) else "")
                           + (f", extrait {j} sur {len(extraits)}" if len(extraits) > 1 else "")
                           for j in range(1, len(extraits) + 1)]
        note_ia = note + f"\n[Nom du fichier ou du dossier déposé : « {element.stem} » ; il désigne souvent le produit.]"
        if videos:
            note_ia += (f"\n[Contenu publié : {len(photos)} photo(s) et {len(videos)} vidéo(s). "
                        "Certaines images ci-jointes sont des extraits de vidéo.]")
        apercus_ia, etiquettes = apercus_ia[:10], etiquettes[:10]
        nb_extraits = max(0, len(apercus_ia) - len(images)) if videos else 0
        groupes = groupes_reels(fichiers)    # Reels : vidéos seules, un par vraie vidéo, tous publiés le même jour
        reels_a_part = bool(groupes and (photos or len(groupes) > 1))   # chaque Reel a sa légende
        if groupes:
            print("Reels : " + " | ".join(" + ".join(fichiers[i].name for i in g) for g in groupes))
        contenu = texte.depuis_photos(cfg, produits, apercus_ia, note_ia, hist,
                                      nb_extraits=nb_extraits, etiquettes=etiquettes,
                                      nb_videos=max(1, len(videos)),
                                      reel_partiel="" if reels_a_part else part_du_reel(fichiers, cfg.get("video", {})),
                                      reels_multiples=[p for p, _ in parts_des_reels(fichiers, cfg.get("video", {}), groupes)]
                                      if reels_a_part else [])
        produit_nom, pilier = contenu.get("produit"), genre
    else:
        source, genre, element, photos, videos, fichiers, consignes = "ia", "ia", None, [], [], [], {}
        groupes = []
        nb_ia = sum(1 for h in hist if h.get("source") == "ia" and h.get("genre") != "inspiration")
        pilier = cfg["piliers"][nb_ia % len(cfg["piliers"])]
        theme = post_inspiration(cfg, produits, hist)
        produit = None if theme else produit_le_moins_publie(produits, hist)
        choix = os.environ.get("PRODUIT", "auto")
        vise = next((p for p in produits if p["nom"] == produit_vise), None) if produit_vise else None
        if vise:                            # produit du dossier du jour (ou de la publication de ce matin)
            theme, produit = None, vise
        if forcer_ia and choix != "auto":   # essai : produit imposé depuis le workflow
            imposes = [p for p in produits if p["nom"] == choix]
            if not imposes:
                raise SystemExit(f"Produit inconnu ou inactif : {choix}")
            theme, produit = None, imposes[0]
        produit_nom = produit["nom"] if produit else None
        nb_images = max(1, min(int(cfg.get("nb_images_ia", 1)), 10))
        if theme:
            genre, pilier = "inspiration", f"inspiration : {theme}"
        print(f"Visuel IA : {pilier} / {produit_nom or 'sans produit'} ({nb_images} image(s))")
        # Image 1 : la vraie photo du produit tel qu'il est vendu (étiquette comprise), fond nettoyé.
        photo_produit = (produit or {}).get("photo_produit")
        chemin_photo = Path(__file__).resolve().parent.parent / photo_produit if photo_produit else None
        avec_photo = bool(chemin_photo and chemin_photo.exists())
        if theme:
            contenu = texte.depuis_inspiration(cfg, produits, theme, hist, nb_images)
        else:
            contenu = texte.depuis_ia(cfg, produits, produit, pilier, hist,
                                      max(1, nb_images - 1) if avec_photo else nb_images, photo_en_tete=avec_photo)
        images = []
        if avec_photo:
            images.append(visuels.photo_produit(chemin_photo))
            fournisseurs_image.append("photo")
            print(f"Image 1 : vraie photo du produit ({photo_produit})")
        for prompt in contenu["prompts_image"]:
            img, fournisseur = visuels.generer_image_ia(prompt, contenu.get("couleur_image", ""), cfg.get("images"))
            images.append(visuels.effet_photo(img, float((cfg.get("images") or {}).get("retouche_photo", 1))))
            fournisseurs_image.append(fournisseur)

    leg = texte.legendes(cfg, contenu, source)        # une légende par publication
    legende = leg["post"]
    print(f"Sujet : {contenu.get('sujet')}\n\n{legende}\n")

    # 2. Visuels : photos 4:5 pour le post Instagram, une vidéo 9:16 pour Story / Reel / TikTok
    temp = Path(tempfile.mkdtemp())
    dossier = RACINE / "sortie" / creneau if test else RACINE / "medias"   # test : un aperçu par créneau
    dossier.mkdir(parents=True, exist_ok=True)
    images_ig, images_tk = [], []
    for i, img in enumerate(images, 1):
        suffixe = "" if len(images) == 1 else f"_{i}"
        images_ig.append(visuels.enregistrer_jpeg(visuels.format_instagram(img), dossier / f"{aujourdhui}{suffixe}.jpg"))
        images_tk.append(visuels.enregistrer_jpeg(visuels.format_tiktok(img), temp / f"tiktok{suffixe}.jpg"))
    # Son : par défaut la musique du dossier musiques/ (elle remplace le son des vidéos).
    # Note : « son: original » garde le son de la vidéo, « son: aucun » = silence,
    #        « musique: fichier.mp3 » impose un morceau.
    deja_utilisees = [m for h in hist for m in (h.get("musique_photos"), h.get("musique")) if m]
    musique = visuels.choisir_musique(MUSIQUES, deja_utilisees)
    if en_attente and en_attente.get("musique") and (MUSIQUES / en_attente["musique"]).exists():
        musique = MUSIQUES / en_attente["musique"]       # rattrapage : même morceau que la première fois
    son = consignes.get("son", "").lower()
    if consignes.get("musique"):
        impose = MUSIQUES / consignes["musique"]
        if impose.exists():
            musique = impose
        else:
            print(f"::warning title=Musique introuvable::{consignes['musique']} n'est pas dans musiques/, choix au hasard.")
    if son == "aucun":
        musique = None
    garder_son = son == "original" or (son != "musique" and not cfg_video.get("musique_sur_videos", True))
    if not musique and son != "aucun":
        garder_son = True          # pas de musique disponible : on garde le son d'origine
    musique_photos = None   # photos + vidéos : un seul montage, une seule musique

    # video : la vidéo du Reel, de TikTok et des Stories. Photos et vidéos : un montage dans l'ordre du dossier ;
    # vidéos seules : elles, enchaînées ; photos seules ou images IA : le diaporama.
    sortie_videos = dossier if test else temp
    video = sortie_videos / f"{aujourdhui}.mp4"
    diaporama = None                 # Story des photos, publiée avant celle(s) de la vidéo
    debuts_videos, plages_videos = [], []   # début de chaque vidéo (sa légende) et plages à flouter
    fin_premier = None
    debuts = []                      # début de chaque élément du montage (photos + vidéos)
    if videos and photos:
        # Photos et vidéos : UN montage dans l'ordre du dossier (photo, vidéo, photo...), une seule musique.
        montage.montage(fichiers, dict(zip(photos, images_tk)), video, musique, cfg_video, debuts)
        duree_max = float(cfg_video.get("duree_max_video", 90))
        for k, (f, debut) in enumerate(zip(fichiers, debuts)):
            if montage.est_video(f):
                debuts_videos.append(debut)
                plages_videos.append((debut, debut + min(montage.infos_video(f)[0], duree_max)))
        fin_premier = debuts[1] if len(debuts) > 1 else None   # l'accroche reste sur le premier élément
        print("Montage unique : " + " → ".join(f.name for f in fichiers))
    elif len(videos) == 1:
        montage.video_seule(videos[0], video, musique, cfg_video, garder_son)
        if garder_son and montage.infos_video(videos[0])[1] and not photos:
            musique = None         # pour l'historique : c'est le son d'origine qui est utilisé
    elif videos:               # instant où commence chaque vidéo : sa légende s'affiche à ce moment-là
        montage.montage(videos, {}, video, musique, cfg_video, debuts_videos)   # vidéos enchaînées, musique sur l'ensemble
    else:   # images IA : vidéo animée (mouvements de caméra variés) ; vraies photos : diaporama posé
        visuels.creer_video(images_tk, video, musique, cfg_video, dynamique=(source == "ia"))
    print(f"Son : {musique.name if musique else ('son d’origine' if garder_son else 'aucun')}"
          + (f" ; photos : {musique_photos.name if musique_photos else 'aucun'}" if diaporama else ""))
    accroche_ecran = texte.texte_ecran(contenu, produits, produit_nom)
    # Sur une vraie vidéo : 2 lignes qui décrivent ce qui s'y passe. Sur un diaporama : produit et format.
    texte_sur_video = (texte.texte_video(contenu) if videos else []) or accroche_ecran
    if len(videos) > 1 or (videos and photos):   # montage : une légende au début de chaque vidéo
        fins = [b for _, b in plages_videos] or [None] * len(debuts_videos)
        blocs = [(debut, lignes, fin) for debut, lignes, fin
                 in zip(debuts_videos, texte.textes_videos(contenu, len(videos)), fins) if lignes]
        if photos and not montage.est_video(fichiers[0]):   # montage qui s'ouvre sur une photo : produit et format
            blocs = [(0.0, accroche_ecran, fin_premier)] + blocs
        texte_sur_video = blocs or texte_sur_video
    texte_fait = False
    if videos and float(cfg_video.get("flou_arriere_plan", 0) or 0) > 0:   # vraie vidéo : bords légèrement flous
        floue = video.with_name(video.stem + "_flou.mp4")
        lignes_flou = texte_sur_video if cfg_video.get("texte_ecran", True) else None
        montage.flouter_arriere_plan(video, floue, cfg_video, lignes_flou,
                                     plages_videos if photos else None).replace(video)   # photos : pas de flou
        texte_fait = bool(lignes_flou)     # accroche ajoutée dans le même passage que le flou
    if cfg_video.get("texte_ecran", True):
        for v, lignes in ((None if texte_fait else video, texte_sur_video), (diaporama, accroche_ecran)):
            if v and lignes:
                avec_texte = v.with_name(v.stem + "_texte.mp4")
                if montage.ajouter_texte_ecran(v, lignes, avec_texte, cfg_video) == avec_texte:
                    avec_texte.replace(v)      # même nom de fichier, version avec le texte
        print(f"Texte à l'écran : vidéo « {lisible(texte_sur_video)} »"
              + (f", photos « {' / '.join(accroche_ecran)} »" if diaporama else ""))
    # Stories : d'abord les photos (s'il y a aussi une vidéo), puis la vidéo, découpée en parties de 59 s max.
    stories = ([diaporama] if diaporama else []) + montage.decouper(video, sortie_videos, 59)
    if creneau == "matin":
        print(f"Stories : {len(stories)} ({', '.join(f'{montage.infos_video(s)[0]:.0f} s' for s in stories)})")
    # 18 h : UN Reel de 30 s max (une vraie vidéo, les vues 3D enchaînées ou les images IA animées), publié
    # aussi en Story et sur TikTok. 10 h : pas de Reel ; le post (photos) et la Story (diaporama des photos).
    duree_reel = float(cfg_video.get("duree_max_reel", 90))
    reels = [montage.couper(video, video.with_name(video.stem + "_reel.mp4"), duree_reel)] if creneau == "soir" else []
    if reels:
        stories = list(reels)
        print(f"Reel, Story et TikTok : {reels[0].name} ({montage.infos_video(reels[0])[0]:.0f} s)")
    legende_reel = {str(r): legende for r in reels}
    legende_tk = {str(r): leg["tiktok"] for r in reels}
    videos_tk = list(reels)
    video_reel = reels[0] if reels else video
    cfg_ig = cfg.get("instagram", {})
    formats_ig = list(cfg_ig.get("formats", ["post", "reel", "story"]))
    if creneau == "soir":
        formats_ig = [f for f in formats_ig if f in ("reel", "story")]
    else:
        formats_ig = [f for f in formats_ig if f in ("post", "story")]
        if source != "photo" or not images_ig:
            formats_ig = [f for f in formats_ig if f != "post"]    # images IA : en Story seulement
    print(f"Formats Instagram pour ce contenu ({genre}) : {formats_ig}")
    if test:
        apercu = "Post Instagram :\n" + legende
        if "reel" in formats_ig:
            for r in reels:
                apercu += f"\n\n---\nReel {r.name} :\n{legende_reel[str(r)]}"
        for r in videos_tk:
            apercu += f"\n\n---\nTikTok {r.name} :\n{legende_tk[str(r)]}"
        apercu += f"\n\n---\nFormule : {contenu.get('formule')}\nTexte à l'écran : {lisible(texte_sur_video)}"
        if diaporama:
            apercu += f"\nTexte à l'écran (diaporama des photos) : {' / '.join(accroche_ecran)}"
        apercu += f"\nContenu : {genre}\nFormats Instagram : {formats_ig}\nMusique : {musique.name if musique else 'aucune'}"
        if diaporama:
            apercu += f"\nMusique du diaporama des photos : {musique_photos.name if musique_photos else 'aucune'}"
        apercu += f"\nStories : {', '.join(f'{s.name} ({montage.infos_video(s)[0]:.0f} s)' for s in stories)}"
        apercu += f"\nReels : {', '.join(f'{r.name} ({montage.infos_video(r)[0]:.0f} s)' for r in reels) or 'aucun'}"
        apercu += f"\nTikTok : {', '.join(f'{r.name} ({montage.infos_video(r)[0]:.0f} s)' for r in videos_tk)}"
        if source == "ia":
            apercu += f"\nImages : {', '.join(fournisseurs_image)}\nCouleurs : {contenu.get('couleur_image')}"
            for i, prompt in enumerate(contenu["prompts_image"], 1):
                apercu += f"\nPrompt {i} : {prompt}"
        verification = verifier_comptes()
        apercu += "\n\n---\nVérification des comptes (rien n'est publié) :\n" + verification
        (dossier / f"{aujourdhui}.txt").write_text(apercu, encoding="utf-8")
        print(f"Mode test : aperçu dans {dossier}. Rien n'a été publié.")
        return 1 if "ERREUR" in verification else 0   # test en rouge si un compte ne répond pas

    reseaux = os.environ.get("RESEAUX", "tous") if force else "tous"   # choix possible au lancement manuel
    if reseaux == "tiktok":
        formats_ig = []
    elif reseaux == "instagram-post":         # rattrapage : uniquement le post du fil
        formats_ig = [f for f in formats_ig if f == "post"]
    tiktok_actif = (creneau == "soir" and cfg.get("tiktok", {}).get("actif", True)
                    and reseaux in ("tiktok", "tous"))   # TikTok : le Reel de 18 h seulement
    if en_attente:                            # rattrapage : uniquement ce qui a échoué
        manquants = set(en_attente["a_rattraper"])
        formats_ig = [f for f in formats_ig if f"instagram_{f}" in manquants]
        tiktok_actif = tiktok_actif and "tiktok" in manquants
    prevus = [f"instagram_{f}" for f in formats_ig] + (["tiktok"] if tiktok_actif else [])
    print(f"::notice title=Publication demandée::réseau choisi « {reseaux} » ; Instagram : "
          f"{', '.join(formats_ig) or 'rien'} ; TikTok : {'oui' if tiktok_actif else 'non'}")

    # 3. Mise en ligne des images pour qu'Instagram puisse les lire (les vidéos sont envoyées directement)
    images_url = []
    if "post" in formats_ig and images_ig:
        sha = commit_push(f"Média du {aujourdhui}")
        depot = os.environ["GITHUB_REPOSITORY"]
        images_url = [f"https://raw.githubusercontent.com/{depot}/{sha}/medias/{f.name}" for f in images_ig]
        for url in images_url:
            for _ in range(12):
                if requests.head(url, timeout=30).status_code == 200:
                    break
                time.sleep(5)

    # 4. Publication : chaque format indépendamment, un échec n'empêche pas les autres
    resultat = {"date": aujourdhui, "heure": f"{maintenant:%H:%M}", "creneau": creneau, "dossier": dossier_du_jour,
                "videos": [f.name for f in videos] if (creneau == "soir" and source == "photo") else None,
                "source": source,
                "genre": genre, "pilier": pilier, "formule": contenu.get("formule"), "produit": produit_nom, "sujet": contenu.get("sujet"),
                "photo": element.name if element else None, "images_ia": fournisseurs_image or None,
                "musique": musique.name if musique else None,
                "musique_photos": musique_photos.name if musique_photos else None, "medias": [f"medias/{f.name}" for f in images_ig],
                "contenu": contenu}
    erreurs, reussites = [], []

    def tenter(nom: str, action) -> None:
        try:
            resultat[nom] = action()
            reussites.append(nom)
            print(f"{nom} : publié ({resultat[nom]})")
        except Exception as e:
            traceback.print_exc()
            annoter_erreur(nom, f"{type(e).__name__}: {e}")
            resultat[f"{nom}_erreur"] = str(e)[:500]
            erreurs.append(nom)

    compte = None
    if formats_ig:
        try:
            compte = instagram.connecter(os.environ["IG_TOKEN"])
            if compte.mode == "instagram":
                compte = instagram.rafraichir(compte)
                enregistrer_secret("IG_TOKEN", compte.token)
            print(f"Instagram : {instagram.description(compte)}")
            if compte.expire and (compte.expire - datetime.now(compte.expire.tzinfo)).days < 10:
                print(f"::warning title=Token Instagram bientôt expiré::{instagram.description(compte)} : "
                      "générez un nouveau token et mettez à jour le secret IG_TOKEN.")
        except Exception as e:
            annoter_erreur("Instagram", f"Token : {type(e).__name__}: {e}")
            erreurs.append("instagram_token")
    if compte:
        def publier_post():
            if not images_url:     # pas de photo : la vidéo est publiée dans le fil (Reel partagé)
                return instagram.publier_reel(compte, video_reel, legende, True)
            return instagram.publier(compte, images_url, legende)   # photo ou carrousel de photos

        def publier_reels():
            ids = list((en_attente or {}).get("instagram_reel_ids", []))
            # Ordre inverse : la grille affiche le plus récent en premier ; on veut y lire photos puis vidéo.
            for r in list(reversed(reels))[len(ids):]:
                ids.append(instagram.publier_reel(compte, r, legende_reel[str(r)],
                                                  cfg_ig.get("reel_dans_le_fil", True)))
                resultat["instagram_reel_ids"] = list(ids)
            return ids

        def publier_stories():
            # Une Story par fichier, dans l'ordre. En rattrapage, on ne republie pas celles déjà en ligne.
            ids = list((en_attente or {}).get("instagram_story_ids", []))
            for s in stories[len(ids):]:
                ids.append(instagram.publier_story(compte, s))
                resultat["instagram_story_ids"] = list(ids)
            return ids
        # Reels d'abord, carrousel en dernier : sur la grille on lit carrousel, Reel photos, Reel vidéo.
        if "reel" in formats_ig:
            tenter("instagram_reel", publier_reels)
        if "post" in formats_ig:
            tenter("instagram_post", publier_post)
        if "story" in formats_ig:
            tenter("instagram_story", publier_stories)

    def publier_tiktok():
        acces, refresh = tiktok.rafraichir(os.environ["TIKTOK_CLIENT_KEY"],
                                           os.environ["TIKTOK_CLIENT_SECRET"],
                                           os.environ["TIKTOK_REFRESH_TOKEN"])
        if refresh != os.environ["TIKTOK_REFRESH_TOKEN"]:
            enregistrer_secret("TIKTOK_REFRESH_TOKEN", refresh)
        ids = list((en_attente or {}).get("tiktok_ids", []))
        brouillon = cfg.get("tiktok", {}).get("mode", "brouillon") == "brouillon"
        for v in videos_tk[len(ids):]:
            ids.append(tiktok.envoyer_brouillon(acces, v) if brouillon else tiktok.publier(
                acces, v, legende_tk[str(v)], cfg.get("tiktok", {}).get("confidentialite", "SELF_ONLY"),
                ia=(source == "ia")))
            resultat["tiktok_ids"] = list(ids)
        if brouillon:
            # La légende ne peut pas accompagner un brouillon : on la met à disposition pour la coller.
            noms = [f"Brouillon {i + 1}" for i in range(len(videos_tk))] if len(videos_tk) > 1 else ["Brouillon"]
            textes = [legende_tk[str(r)] for r in videos_tk]
            for nom, t in zip(noms, textes):
                print(f"::notice title=TikTok {nom} : légende à coller::{t.replace(chr(10), ' %0A')}")
            if os.environ.get("GITHUB_STEP_SUMMARY"):
                with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                    f.write("## TikTok : vidéo(s) envoyée(s) en brouillon\n\nOuvrez chaque notification dans "
                            "l'application TikTok, puis collez la légende correspondante :\n\n"
                            + "\n\n".join(f"### {n}\n\n```\n{t}\n```" for n, t in zip(noms, textes)) + "\n")
            (RACINE / "data" / "tiktok_legende.txt").write_text(
                "\n\n".join(f"{n}\n{t}" for n, t in zip(noms, textes)) + "\n", encoding="utf-8")
        return ids
    if tiktok_actif:
        tenter("tiktok", publier_tiktok)

    # 5. Historique et rangement des photos
    restants = [n for n in prevus if n not in reussites]
    if en_attente:
        e = en_attente
        for nom in reussites:
            e[nom] = resultat[nom]
            e.pop(f"{nom}_erreur", None)
        for cle in ("instagram_story_ids", "instagram_reel_ids", "tiktok_ids"):
            if cle in resultat:
                e[cle] = resultat[cle]
        for nom in erreurs:
            if f"{nom}_erreur" in resultat:
                e[f"{nom}_erreur"] = resultat[f"{nom}_erreur"]
        e["rattrapages"] = e.get("rattrapages", 0) + 1
        e["a_rattraper"] = restants
        if restants and e["rattrapages"] >= max_rattrapages:
            print(f"::warning title=Rattrapage abandonné::{', '.join(restants)} toujours en échec après "
                  f"{max_rattrapages} rattrapages : à republier à la main si besoin.")
        enregistrer_historique(hist)
        nettoyer_medias(aujourdhui, int(cfg.get("medias_conservation_jours", 7)))
        commit_push(f"Rattrapage du {aujourdhui}" + (f" (échec : {', '.join(erreurs)})" if erreurs else ""))
        return 1 if erreurs else 0
    resultat["publie"] = bool(reussites)
    # Si une partie seulement est passée, le lancement suivant rattrape le reste (même contenu)
    resultat["a_rattraper"] = restants if reussites else []
    hist.append(resultat)
    # Dossier terminé (photos parues à 10 h et toutes ses vidéos en Reel) : rangé dans photos/publiees/.
    a_publier_el = A_PUBLIER / dossier_du_jour if dossier_du_jour else None
    if a_publier_el and resultat["publie"] and a_publier_el.exists():
        matin_fait, vues = etat_dossier(dossier_du_jour, hist)
        c = contenu_element(a_publier_el)
        if matin_fait and not (c and groupes_restants(c[0], vues)):
            PUBLIEES.mkdir(parents=True, exist_ok=True)
            for f in ([a_publier_el] if a_publier_el.is_dir() else [a_publier_el, a_publier_el.with_suffix(".txt")]):
                if f.exists():
                    shutil.move(str(f), PUBLIEES / f.name)
            print(f"{dossier_du_jour} : tout est paru, rangé dans photos/publiees/")
    enregistrer_historique(hist)
    nettoyer_medias(aujourdhui, int(cfg.get("medias_conservation_jours", 7)))
    commit_push(f"Post du {aujourdhui}" + (f" (échec : {', '.join(erreurs)})" if erreurs else ""))

    if erreurs:
        print(f"Échec sur : {', '.join(erreurs)}")
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        annoter_erreur("Agent", f"{type(e).__name__}: {e}\n\n{traceback.format_exc()[-2500:]}")
        raise
