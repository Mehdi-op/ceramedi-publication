# Agent de publication Instagram + TikTok

Publie chaque jour sur Instagram et TikTok pour une activité de **matières premières céramiques**
(pâtes plastiques, poudres atomisées pour coulage), à trois heures fixes (heure de Paris) :

| Heure | Publication | Contenu |
|---|---|---|
| **10 h** | post + Story Instagram | Les **photos** du dossier du jour (carrousel ; Story = diaporama avec musique). Dossier sans photo : images IA, **en Story seulement**. |
| **13 h** | post + Story Instagram | L'**astuce du jour** (`astuce.py`, `astuce: actif` dans `config.yaml`). |
| **18 h** | Reel + Story Instagram + TikTok | Un **Reel de 30 s max**, uniquement de la vidéo : la vidéo suivante du plus ancien dossier commencé (**une par jour** ; les vues 3D `_3D.mp4` ensemble, en dernier). Pas de vidéo en attente : **Reel d'images IA animées** sur le produit du matin. |

Un dossier est **fini avant de passer au suivant** : tant qu'il lui reste des vidéos, 18 h publie la suivante
et 10 h met des images IA sur son produit (en Story seulement). Il est rangé dans `photos/publiees/` une fois tout paru.

- **Vraie photo en priorité** : s'il reste une photo dans `photos/a_publier/`, elle est publiée.
- **Sinon, visuel IA réaliste** (Gemini, sinon Cloudflare ou Pollinations) sur un produit du catalogue, en alternant les types de posts.
- Légende et hashtags rédigés par l'IA (Google Gemini, gratuit). Pour une photo, l'IA regarde l'image.
- Instagram : **Reel** uniquement de la vidéo (jamais de photo dans un Reel).
- TikTok : le Reel de 18 h seulement (brouillon à compléter dans l'application).
- Tout tourne gratuitement sur GitHub Actions, PC éteint.

## Fonctionnement au quotidien

| Je veux… | Je fais… |
|---|---|
| Publier une vraie photo | Je la dépose dans `photos/a_publier/` (app GitHub ou site). Optionnel : une note `.txt` du même nom. |
| Publier une vraie vidéo | Je dépose la vidéo (mp4, mov…) dans `photos/a_publier/` (ou dans un dossier avec des photos). Elle part à 18 h en Reel (30 s max), Story et TikTok. Musique du dossier `musiques/` par défaut ; `son: original` dans la note garde son propre son. |
| Publier plusieurs photos ensemble | Je les mets dans un **dossier** dans `photos/a_publier/` (ex. `03_atelier/`), avec une note `.txt` optionnelle. Les photos partent à 10 h (carrousel + Story). Le dossier peut aussi contenir des vidéos : une par jour à 18 h, **dans l'ordre des noms de fichiers**, puis les vues 3D `_3D.mp4` ensemble. |
| Plusieurs images IA par post | `nb_images_ia: 3` dans `config.yaml`. |
| Ajouter de la musique | Je dépose des morceaux **libres de droits (CC0)** dans `musiques/`. Voir `musiques/LISEZ-MOI.txt`. |
| Choisir l'ordre des photos | Je préfixe les noms : `01_...`, `02_...` (ordre alphabétique). |
| Ajouter / changer un produit | J'édite `produits.yaml`. `actif: false` pour le mettre de côté. |
| Changer le ton, les hashtags, l'heure | J'édite `config.yaml`. |
| Choisir les formats Instagram | `instagram: formats: [post, reel, story]` dans `config.yaml` (retirer ceux qu'on ne veut pas). |
| Mettre l'agent en pause | `actif: false` dans `config.yaml`. |
| Voir un aperçu sans publier | Onglet **Actions** → *Publier le post du jour* → *Run workflow* → mode `test`, puis télécharger l'artefact **apercu**. |
| Publier tout de suite | Même chose avec le mode `publier`. |
| Voir ce qui a été publié | `data/historique.json` et l'onglet **Actions**. |

Les photos publiées sont rangées dans `photos/publiees/` et ne repartent jamais. En cas d'échec,
GitHub envoie un e-mail.

> **Le dépôt est public.** Les photos y sont visibles avant publication. Pas de prix, clients ou documents,
> et désactivez la localisation des photos sur le téléphone.

### Règles de contenu
- L'IA a pour consigne de **ne jamais inventer** de chiffres ou de caractéristiques. Ajoutez les
  informations vérifiées dans le champ `infos` de `produits.yaml` pour des posts plus précis.
- Les visuels IA portent la mention « Visuel d'illustration généré par IA » et sont déclarés comme
  contenu IA sur TikTok. Sur Instagram, vous pouvez aussi activer l'étiquette « Info IA » à la main.

---

## Installation (une seule fois, environ 1 h)

### 1. Le dépôt GitHub
1. Créez un compte sur github.com si besoin, puis un dépôt **public** (ex. `publication-ceramique`).
2. Envoyez-y tous les fichiers de ce dossier.
3. Relisez `config.yaml` et `produits.yaml` (déjà remplis avec les 6 produits de ceramedi.com).

### 2. La clé Gemini (rédaction des posts)
1. Allez sur **aistudio.google.com** avec un compte Google.
2. Cliquez sur **Get API key** puis **Create API key**.
3. Gardez cette clé : c'est le secret `GEMINI_API_KEY`. L'offre gratuite suffit largement pour un post par jour.
   À savoir : sur l'offre gratuite, Google peut utiliser les textes et photos envoyés pour améliorer ses services.

### 2 bis. Instagram
1. Passez votre compte Instagram en **professionnel** (ou créateur) : Paramètres → Type de compte.
2. Sur **developers.facebook.com**, créez une app → cas d'usage
   « Gérer les messages et le contenu sur Instagram ».
3. Dans *Configuration de l'API avec connexion Instagram* : ajoutez votre compte Instagram
   (rôle **Testeur Instagram**, à accepter depuis l'app Instagram → Paramètres → Apps et sites web),
   puis cliquez sur **Générer un token**.
   Autorisations nécessaires : `instagram_business_basic`, `instagram_business_content_publish`.
4. Gardez ce token : c'est le secret `IG_TOKEN`. Il dure 60 jours et l'agent le prolonge à chaque
   publication. Aucune validation par Meta n'est nécessaire pour publier sur votre propre compte.

### 3. TikTok
1. Sur **developers.tiktok.com**, créez une app. Ajoutez les produits **Login Kit** et
   **Content Posting API** (activez *Direct Post*). Scopes : `user.info.basic`, `video.publish`.
2. Dans Login Kit, déclarez une **Redirect URI** en `https://` (n'importe quelle page à vous,
   ou même une page qui n'existe pas : on ne lira que l'adresse).
3. Utilisez le mode **Sandbox** et ajoutez votre compte TikTok comme *target user*.
4. Notez le **Client key** et le **Client secret**.
5. Sur votre PC :
   ```
   pip install requests
   python installation/tiktok_auth.py
   ```
   Le script affiche le **refresh token** (valable un an, renouvelé à chaque publication).

**Limite TikTok :** tant que l'app n'a pas passé l'audit TikTok, les vidéos sont publiées en
**privé** (visibles par vous seul) et le restent ensuite. Après l'audit, passez
`confidentialite: PUBLIC_TO_EVERYONE` dans `config.yaml`.

### 4. Le token GitHub pour renouveler les secrets
Les tokens Instagram et TikTok changent : l'agent doit pouvoir mettre à jour les secrets.
1. GitHub → Settings (du compte) → Developer settings → **Fine-grained tokens** → Generate.
2. Accès : uniquement ce dépôt. Permission : **Secrets → Read and write**. Durée : 1 an (à renouveler).

### 5. Les secrets du dépôt
Dépôt → Settings → Secrets and variables → Actions → **New repository secret** :

| Nom | Valeur |
|---|---|
| `GEMINI_API_KEY` | clé Gemini (étape 2) |
| `IG_TOKEN` | token Instagram (étape 2 bis) |
| `TIKTOK_CLIENT_KEY` | client key TikTok |
| `TIKTOK_CLIENT_SECRET` | client secret TikTok |
| `TIKTOK_REFRESH_TOKEN` | refresh token (étape 3) |
| `GH_PAT` | token GitHub (étape 4) |
| `CF_ACCOUNT_ID` / `CF_API_TOKEN` | optionnel : Cloudflare Workers AI (gratuit), images de secours si Gemini refuse |

### 6. Premiers essais
1. Onglet **Actions** → activez les workflows si GitHub le demande.
2. Lancez *Publier le post du jour* en mode **test** plusieurs fois et relisez les aperçus.
3. Lancez-le une fois en mode **publier** et vérifiez sur Instagram et TikTok.
4. Ensuite, il tourne seul tous les jours à 10 h, 13 h et 18 h.

---

## Détails techniques

```
config.yaml              réglages (ton, heure, hashtags, confidentialité TikTok)
produits.yaml            catalogue, évolutif
photos/a_publier/        file d'attente des vraies photos
photos/publiees/         photos déjà publiées
medias/                  images publiées sur Instagram (URL publique lue par Instagram)
data/historique.json     historique des posts (évite les répétitions)
agent/main.py            orchestration
agent/texte.py           rédaction (Google Gemini)
agent/visuels.py         image IA, recadrages, vidéo ffmpeg
agent/instagram.py       API Instagram
agent/tiktok.py          Content Posting API TikTok
installation/tiktok_auth.py   obtention du refresh token TikTok
.github/workflows/publier.yml planification
```

- Le workflow démarre à 16 h et 17 h UTC pour suivre l'heure d'été et d'hiver ; le script ne publie
  qu'une fois par jour et par créneau (10 h, 13 h, 18 h à Paris). Les tâches planifiées de GitHub peuvent avoir
  quelques minutes de retard.
- Si un seul des deux réseaux échoue, l'autre est quand même publié et l'échec est noté dans
  l'historique.
- Limite Instagram : 100 publications par API sur 24 h glissantes (3 par jour ici).
- Les vidéos (Reel, Story) sont envoyées directement à Instagram : elles ne sont pas stockées dans le dépôt.
