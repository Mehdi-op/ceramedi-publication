"""Vraies vidéos : mise au format 9:16, montage photos + vidéos, extraits pour l'IA."""
import math
import re
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

EXT_VIDEOS = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}
FPS = 30
ENCODAGE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-maxrate", "5M", "-bufsize", "10M",
            "-pix_fmt", "yuv420p",
            "-color_range", "tv", "-r", str(FPS)]
AUDIO = ["-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2"]

def mise_au_format(l: int = 1080, h: int = 1920) -> str:
    """Filtre : vidéo de n'importe quel format → l x h, la vidéo entière posée sur un fond flou d'elle-même."""
    return ("split=2[a][b];"
            f"[a]scale={l}:{h}:force_original_aspect_ratio=increase,crop={l}:{h},"
            "boxblur=30:5,eq=brightness=-0.08[fond];"
            f"[b]scale={l}:{h}:force_original_aspect_ratio=decrease[avant];"
            f"[fond][avant]overlay=(W-w)/2:(H-h)/2,fps={FPS},setsar=1,format=yuv420p")


FORMAT_9_16 = mise_au_format(1080, 1920)


def est_video(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() in EXT_VIDEOS


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def infos_video(p: Path) -> tuple[float, bool]:
    """(durée en secondes, a une piste son)."""
    sortie = subprocess.run(["ffmpeg", "-i", str(p)], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", sortie)
    if not m:
        raise ValueError(f"Vidéo illisible : {p.name}")
    duree = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    return duree, bool(re.search(r"Stream #.*Audio:", sortie))


def images_de_video(p: Path, nombre: int = 3) -> list:
    """Quelques images extraites de la vidéo, pour que l'IA « voie » son contenu."""
    duree, _ = infos_video(p)
    images = []
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(nombre):
            instant = duree * (i + 1) / (nombre + 1)
            sortie = Path(tmp) / f"{i}.jpg"
            _ffmpeg("-ss", f"{instant:.2f}", "-i", str(p), "-frames:v", "1", str(sortie))
            if sortie.exists():
                images.append(Image.open(sortie).convert("RGB"))
    return images


def _audio_musique(index: int, total: float, cfg_video: dict) -> str:
    volume = float(cfg_video.get("volume_musique", 0.8))
    fondu = min(1.5, total / 4)
    return (f"[{index}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,volume={volume},"
            f"afade=t=in:d=0.5,afade=t=out:st={total - fondu:.3f}:d={fondu:.3f}[a]")


def video_seule(src: Path, sortie: Path, musique: Path | None, cfg_video: dict,
                garder_son: bool = False, taille: tuple = (1080, 1920)) -> Path:
    """Une vraie vidéo mise au format (9:16 par défaut, 4:5 pour un carrousel).
    Son : celui d'origine si garder_son (et qu'elle en a un), sinon la musique, sinon silence."""
    duree, a_son = infos_video(src)
    total = min(duree, float(cfg_video.get("duree_max_video", 90)))
    cmd = ["-i", str(src)]
    filtres = [f"[0:v]{mise_au_format(*taille)}[v]"]
    if garder_son and a_son:
        filtres.append(f"[0:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS[a]")
    elif musique:
        cmd += ["-stream_loop", "-1", "-i", str(musique)]
        filtres.append(_audio_musique(1, total, cfg_video))
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
        filtres.append(f"[1:a]atrim=0:{total:.3f}[a]")
    _ffmpeg(*cmd, "-filter_complex", ";".join(filtres), "-map", "[v]", "-map", "[a]",
            "-t", f"{total:.3f}", *ENCODAGE, *AUDIO, "-movflags", "+faststart", str(sortie))
    return sortie

def _clip_image(image: Path, sortie: Path, duree: float, zoom_avant: bool) -> None:
    images = int(round(duree * FPS))
    vitesse = 0.15 / images
    z = f"min(1+{vitesse:.6f}*on,1.15)" if zoom_avant else f"max(1.15-{vitesse:.6f}*on,1)"
    _ffmpeg("-i", str(image), "-filter_complex",
            f"[0:v]scale=2160:3840,zoompan=z='{z}':d={images}:x='iw/2-(iw/zoom/2)':"
            f"y='ih/2-(ih/zoom/2)':s=1080x1920:fps={FPS},setsar=1,format=yuv420p[v]",
            "-map", "[v]", "-t", f"{duree:.3f}", *ENCODAGE, "-an", str(sortie))


def _clip_video(video: Path, sortie: Path, duree_max: float) -> float:
    duree, _ = infos_video(video)
    duree = min(duree, duree_max)
    _ffmpeg("-i", str(video), "-filter_complex", f"[0:v]{FORMAT_9_16}[v]", "-map", "[v]",
            "-t", f"{duree:.3f}", *ENCODAGE, "-an", str(sortie))
    return duree


def montage(elements: list, images_tk: dict, sortie: Path, musique: Path | None, cfg_video: dict,
            debuts: list | None = None) -> Path:
    """Série mêlant photos et vidéos : les photos restent duree_par_image secondes (avec zoom),
    les vidéos gardent leur durée, fondus enchaînés entre chaque plan, musique sur l'ensemble.
    images_tk : chemin de la photo d'origine → image déjà mise en 9:16.
    debuts : si une liste est donnée, y ajoute l'instant (s) où commence chaque élément dans le montage."""
    t = float(cfg_video.get("transition", 0.6))
    d = float(cfg_video.get("duree_par_image", 5))
    duree_max = float(cfg_video.get("duree_max_video", 90))
    with tempfile.TemporaryDirectory() as tmp:
        clips, durees = [], []
        for i, element in enumerate(elements):
            clip = Path(tmp) / f"{i}.mp4"
            if est_video(element):
                durees.append(_clip_video(element, clip, duree_max))
            else:
                _clip_image(images_tk[element], clip, d + t, zoom_avant=(i % 2 == 0))
                durees.append(d + t)
            clips.append(clip)

        n = len(clips)
        total = sum(durees) - t * (n - 1) - (t if not est_video(elements[-1]) else 0)
        cmd = []
        for c in clips:
            cmd += ["-i", str(c)]
        filtres, precedent, decalage = [], "0:v", 0.0
        if debuts is not None:
            debuts.append(0.0)
        for i in range(1, n):
            decalage += durees[i - 1] - t
            if debuts is not None:
                debuts.append(round(decalage + t / 2, 3))
            filtres.append(f"[{precedent}][{i}:v]xfade=transition=fade:duration={t}:offset={decalage:.3f}[x{i}]")
            precedent = f"x{i}"
        if musique:
            cmd += ["-stream_loop", "-1", "-i", str(musique)]
            filtres.append(_audio_musique(n, total, cfg_video))
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
            filtres.append(f"[{n}:a]atrim=0:{total:.3f}[a]")
        sortie_v = f"[{precedent}]" if n > 1 else "0:v"
        _ffmpeg(*cmd, "-filter_complex", ";".join(filtres), "-map", sortie_v, "-map", "[a]",
                "-t", f"{total:.3f}", *ENCODAGE, *AUDIO, "-movflags", "+faststart", str(sortie))
    return sortie


def decouper(src: Path, dossier: Path, duree_max: float = 59.0) -> list[Path]:
    """Découpe une vidéo trop longue en parties égales d'au plus duree_max secondes
    (une Story Instagram accepte 60 s au plus). Renvoie [src] si elle est assez courte."""
    duree, _ = infos_video(src)
    if duree <= duree_max:
        return [src]
    n = math.ceil(duree / duree_max)
    partie = duree / n
    sorties = []
    for i in range(n):
        s = dossier / f"{src.stem}_partie{i + 1}.mp4"
        _ffmpeg("-ss", f"{i * partie:.3f}", "-i", str(src), "-t", f"{partie:.3f}",
                *ENCODAGE, *AUDIO, "-movflags", "+faststart", str(s))
        sorties.append(s)
    return sorties


def couper(src: Path, sortie: Path, duree_max: float) -> Path:
    """Copie limitée à duree_max secondes, avec un fondu de fin (image et son). Renvoie src si assez courte."""
    duree, a_son = infos_video(src)
    if duree <= duree_max:
        return src
    fondu = 1.5
    _ffmpeg("-i", str(src), "-t", f"{duree_max:.3f}",
            "-vf", f"fade=t=out:st={duree_max - fondu:.3f}:d={fondu}",
            *(["-af", f"afade=t=out:st={duree_max - fondu:.3f}:d={fondu}"] if a_son else []),
            *ENCODAGE, *AUDIO, "-movflags", "+faststart", str(sortie))
    return sortie


def extraire(src: Path, sortie: Path, debut: float, duree: float, fondus: bool = True) -> Path:
    """Partie [debut, debut + duree] d'une vidéo, avec fondus d'entrée et de fin (image et son) si fondus."""
    a_son = infos_video(src)[1]
    fin = max(0.5, duree - 1.5)
    _ffmpeg("-ss", f"{debut:.3f}", "-i", str(src), "-t", f"{duree:.3f}",
            *(["-vf", f"fade=t=in:st=0:d=0.4,fade=t=out:st={fin:.3f}:d=1.5"] if fondus else []),
            *(["-af", f"afade=t=in:st=0:d=0.8,afade=t=out:st={fin:.3f}:d=1.5"] if a_son and fondus else []),
            *ENCODAGE, *AUDIO, "-movflags", "+faststart", str(sortie))
    return sortie


POLICES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
           "C:/Windows/Fonts/arialbd.ttf"]


def _blocs(lignes: list) -> list:
    """Texte à l'écran : une liste de lignes (affichée au début) ou des blocs [(début, lignes)] ou
    [(début, lignes, fin)] : fin = instant où l'élément se termine (le texte ne déborde pas sur le suivant)."""
    if lignes and isinstance(lignes[0], (tuple, list)) and len(lignes[0]) in (2, 3) and isinstance(lignes[0][1], list):
        return [(float(b[0]), b[1], float(b[2]) if len(b) == 3 else None) for b in lignes if b[1]]
    return [(0.0, lignes, None)] if lignes else []


def _filtres_texte(lignes: list, cfg_video: dict, dossier: Path) -> str | None:
    """Filtres drawtext de l'accroche (police et lignes copiées dans dossier, à utiliser comme cwd de ffmpeg).
    lignes : lignes affichées au début, ou blocs [(début, lignes)] : une légende au début de chaque vidéo."""
    import shutil
    import textwrap
    police = next((p for p in POLICES if Path(p).exists()), None)
    blocs = _blocs(lignes)
    if not blocs or police is None:
        if police is None:
            print("::warning title=Texte à l'écran::aucune police trouvée, vidéo sans texte.")
        return None
    d_max = float(cfg_video.get("duree_texte_ecran", 3.5))
    position = float(cfg_video.get("position_texte_ecran", 0.09))   # fraction de la hauteur, depuis le haut
    # Fichiers copiés dans un dossier de travail : évite les soucis d'échappement des chemins dans ffmpeg.
    shutil.copy(police, dossier / "police.ttf")
    filtres = []
    for b, (debut, bloc, fin) in enumerate(blocs):
        d = max(1.0, min(d_max, (fin - debut - 0.3) if fin else d_max))
        morceaux = [l for ligne in bloc for l in textwrap.wrap(ligne, 36)][:4]
        if not morceaux:
            continue
        plus_longue = max(len(l) for l in morceaux)
        taille = max(28, min(int(cfg_video.get("taille_texte_ecran", 50)), int(1000 / (0.56 * plus_longue))))
        pas = int(taille * 1.55)
        u = f"(t-{debut:.3f})"
        alpha = f"if(lt({u},0.3),{u}/0.3,if(lt({u},{d - 0.4}),1,max(0,({d}-{u})/0.4)))"
        for i, morceau in enumerate(morceaux):   # une ligne = un drawtext centré, avec son fond
            (dossier / f"l{b}_{i}.txt").write_bytes(morceau.encode("utf-8"))
            filtres.append(
                f"drawtext=fontfile=police.ttf:textfile=l{b}_{i}.txt:fontcolor=white:fontsize={taille}:"
                f"box=1:boxcolor=black@0.5:boxborderw=18:x=(w-text_w)/2:y=h*{position}+{i * pas}:"
                f"enable='between(t,{debut:.3f},{debut + d:.3f})':alpha='{alpha}'")
    return ",".join(filtres) or None


def flouter_arriere_plan(video: Path, sortie: Path, cfg_video: dict, lignes: list | None = None,
                         plages: list | None = None) -> Path:
    """Garde net le centre de l'image (là où se passe l'action) et floute progressivement les bords,
    comme un arrière-plan de portrait. Force : flou_arriere_plan (0 = rien, 10 = léger, 20 = fort)."""
    force = float(cfg_video.get("flou_arriere_plan", 0) or 0)
    if force <= 0:
        return video
    with tempfile.TemporaryDirectory() as tmp:
        masque = Path(tmp) / "masque.png"
        # Masque : 0 (net) dans une ellipse centrale, 255 (flou) vers les bords, avec un dégradé doux.
        l, h = 270, 480
        cx, cy = l / 2, h * 0.52
        rx, ry = l * float(cfg_video.get("zone_nette_largeur", 0.42)), h * float(cfg_video.get("zone_nette_hauteur", 0.36))
        img = Image.new("L", (l, h))
        img.putdata([max(0, min(255, int((((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2) ** 0.5 * 255 - 255) * 1.6))
                     for y in range(h) for x in range(l)])
        img.resize((1080, 1920), Image.BILINEAR).save(masque)
        # lignes : l'accroche est ajoutée dans le même passage (un seul réencodage au lieu de deux)
        texte = _filtres_texte(lignes, cfg_video, Path(tmp)) if lignes else None
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video.resolve()), "-loop", "1", "-i", "masque.png",
                        "-filter_complex",
                        f"[0:v]split[net][b];[b]gblur=sigma={force:.1f}[flou];[1:v]format=gray,scale=iw:ih[m];"
                        "[flou][m]alphamerge[fa];[net][fa]overlay=shortest=1"
                        + (":enable='" + "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in plages) + "'"
                           if plages else "") + ",format=yuv420p"
                        + (f",{texte}" if texte else "") + "[v]",
                        "-map", "[v]", "-map", "0:a?", *ENCODAGE, "-c:a", "copy", "-movflags", "+faststart",
                        str(sortie.resolve())], check=True, cwd=tmp)
    return sortie


def ajouter_texte_ecran(video: Path, lignes: list, sortie: Path, cfg_video: dict) -> Path:
    """Affiche l'accroche en gros sur les premières secondes (la plupart des vidéos sont regardées sans le son)."""
    with tempfile.TemporaryDirectory() as tmp:
        filtres = _filtres_texte(lignes, cfg_video, Path(tmp))
        if not filtres:
            return video
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video.resolve()), "-vf", filtres,
                        *ENCODAGE, "-c:a", "copy", "-movflags", "+faststart", str(sortie.resolve())],
                       check=True, cwd=tmp)
    return sortie