# Bibliothèque — livres à feuilleter

Un site statique (HTML + CSS + JavaScript, **aucune dépendance, aucun build**) qui affiche des livres dont on tourne les pages en 3D : couverture, gardes, sommaire cliquable, pages, quatrième de couverture. Tout le contenu (textes, images, métadonnées) est dans le dossier `content/` : tu modifies les fichiers, tu rafraîchis, le livre est reconstruit.

- Écran large : deux pages ouvertes. Mobile / portrait : une page à la fois.
- Navigation : boutons, curseur, flèches du clavier, `Début`/`Fin`, `T` (sommaire), `B` (bibliothèque), glisser ou toucher une page.
- Les liens sont partageables : `index.html#grimoire-p5` ouvre le livre « grimoire » à la page 5 (`-toc` = sommaire, `-fin` = dos).

## Lancer en local

Le site charge des fichiers (`fetch`), il faut donc un petit serveur plutôt qu'un double-clic sur `index.html` :

```bash
python3 -m http.server 8080      # puis ouvrir http://localhost:8080
# ou : ./serve.sh   (Linux/macOS)   ·   serve.bat   (Windows)
```

## Arborescence

```
index.html               structure de la page
css/book.css             moteur : 3D, pages, interface (à toucher rarement)
css/volume.css           corps du livre : plats, tranche des pages, ombres (à toucher rarement)
css/themes.css           un bloc par thème : papier, couverture, typo, couleurs
js/book.js               moteur : chargement, pagination, rotation des pages
js/export.js             bouton « Exporter » : PDF et page HTML autonome
content/
  library.json           liste des livres (ordre d'affichage)
  themes.json            liste des thèmes proposés dans le site
  <livre>/
    book.json            titre, thème, couverture, chapitres
    text/*.md            les textes (Markdown simplifié)
    img/*                les images (svg, png, jpg, webp…)
inbox/                   dépose ici des PDF : ils deviennent des livres
tools/import_pdf.py      PDF → livre (textes, chapitres, images)
tools/bake_textures.py   textures SVG → WebP (performances)
tools/new_book.py        crée le squelette d'un nouveau livre
tools/export.py          exporte les livres en HTML autonome et en PDF (ligne de commande)
```

## Ajouter du texte et des images à un livre

Dans `content/<livre>/book.json`, chaque entrée de `chapters` est un chapitre. Un chapitre peut occuper plusieurs pages : **le texte est découpé automatiquement**.

```json
{
  "title": "La Lune des Marais",
  "kicker": "Chapitre I",
  "file": "text/01-lune.md",
  "image": "img/lune.svg",
  "imagePos": "top",
  "caption": "La marée d'argent, vue depuis la berge ouest.",
  "imageHeight": 190
}
```

| Champ | Rôle |
|---|---|
| `title` | titre du chapitre (affiché sur la page et dans le sommaire) |
| `kicker` | petite ligne au-dessus du titre (« Chapitre I », « Jour 3 »…), facultatif |
| `file` | chemin du texte `.md`, relatif au dossier du livre. Ou `text` pour du texte en ligne |
| `image` | image du chapitre, facultatif |
| `imagePos` | `top` (en haut de la première page, défaut), `bottom` (à la fin du chapitre), `full` (page entière avant le texte) |
| `caption` | légende de l'image |
| `imageHeight` | hauteur de l'image en px (sinon valeur du thème), pour `top`/`bottom` |

**Texte Markdown** : paragraphes séparés par une ligne vide ; `## Sous-titre` ; `**gras**` ; `*italique*` ; `> citation` ; listes `- point` ou `1. point` ; `---` (séparateur) ; et une image au milieu du texte avec `![légende](img/mon-dessin.png)` seule sur sa ligne. La typographie française (espaces insécables avant `: ; ! ?` et autour des « guillemets ») est appliquée toute seule.

**Images** : dépose le fichier dans `content/<livre>/img/` et cite-le dans `book.json` ou dans le texte. Le SVG, le PNG, le JPG et le WebP fonctionnent. Les images sont recadrées pour remplir leur cadre (`object-fit: cover`) : garde le sujet au centre. Pour les pages `full`, prévoir un format portrait (≈ 440 × 640).

## Champs d'un livre (`book.json`)

| Champ | Rôle |
|---|---|
| `title`, `subtitle`, `author` | couverture et dos |
| `short` | nom court affiché dans la barre de sélection |
| `genre` | légende sous la couverture dans la bibliothèque |
| `theme` | nom du thème CSS : `grimoire`, `cuir`, `manuscrit` (livres anciens), `carnet`, `renard`, ou le tien |
| `accent` | couleur de la pastille dans le sélecteur |
| `cover.image` | emblème centré sur la couverture. Avec `"fullBleed": true`, l'image couvre toute la couverture |
| `cover.label` | petite mention en haut de la couverture |
| `dedication` | texte de l'ex-libris (première garde) |
| `back.text` | quatrième de couverture (paragraphes séparés par une ligne vide) |
| `colophon` | petite mention sur la dernière garde |
| `tocTitle`, `tocKicker` | titre du sommaire (défaut « Sommaire ») |
| `keepParagraphs` | `true` : ne jamais couper un paragraphe entre deux pages (utile pour un album) |

## Importer un PDF (tout le contenu d'un coup)

```bash
pip install -r requirements.txt                      # une fois (pdfplumber)
python3 tools/import_pdf.py mon-livre.pdf            # crée content/mon-livre/ (textes, chapitres, images) et l'ajoute à la bibliothèque
python3 tools/import_pdf.py --inbox                  # ou : importe tous les PDF du dossier inbox/
```

**Le plus simple : dépose le PDF dans `inbox/`.** `serve.sh` / `serve.bat` l'importent au démarrage, et le workflow GitHub Pages à chaque `git push` : le livre apparaît tout seul dans la bibliothèque (voir `inbox/README.md` pour régler titre, auteur, thème avec un petit `.json` à côté du PDF).

Le script retrouve le titre et l'auteur, retire en-têtes et numéros de page, reconstruit chapitres, sous-titres, paragraphes, listes, gras/italique, recolle les mots coupés, et extrait les images (y compris les figures vectorielles). Le résultat est un livre ordinaire que tu peux retoucher (`content/<id>/text/*.md`, `book.json`). Tant que `book.json` contient `"generated": true`, un PDF modifié remplace le livre ; supprime cette ligne pour figer tes retouches.
Limites : PDF scannés (à passer par un OCR), colonnes multiples et tableaux aplatis. La qualité dépend de la propreté du PDF : relis le résultat.

**Deux modes d'import**, choisis automatiquement :
- *Texte courant* (romans, rapports, cours) : chapitres, paragraphes, images ; le site repagine le texte avec le thème choisi.
- *Mise en page conservée* (devoirs, plaquettes, carnets : images posées à côté du texte, titres manuscrits, collages) : **une page du PDF = une page du livre**. Le texte (réel, sélectionnable), les images, les soulignés et les ornements restent exactement aux mêmes places ; seules les polices viennent du thème (corps) et de l'écriture manuscrite du site. Les fichiers sont dans `content/<id>/sheets/*.sheet.svg` et `img/`. Le texte caché sous un cadre blanc du PDF est ignoré.
  Le script détecte tout seul les PDF composés (au moins la moitié des pages ont des images à côté du texte ou 3 images et plus). Pour forcer : `--layout` (mise en page conservée) ou `--flow` (texte courant) ; dans `inbox/`, `{"layout": true}` ou `{"layout": false}` dans le `.json` du PDF.

## Ajouter un livre à la main

```bash
python3 tools/new_book.py mon-livre "Mon titre" --theme carnet --author "Moi"
```

Cela crée `content/mon-livre/` (book.json + un premier chapitre) et l'ajoute à `content/library.json`. À la main : créer le dossier, y mettre un `book.json`, puis ajouter son nom dans `library.json`.

## Livre et thème : deux choix indépendants

Dans le site, le bouton **Thème** (en haut) change l'habillage du livre en cours, quel que soit le livre ; « Thème du livre » rend à chacun son thème d'origine (champ `theme` de `book.json`). Le choix est mémorisé. La liste des thèmes est dans `content/themes.json` (un thème = un bloc `[data-theme="x"]` dans `css/themes.css` + une entrée dans ce fichier).
**Affichage** : deux pages par défaut, même sur téléphone en portrait (la loupe cadre alors une seule page) ; le bouton « livre » force 1 ou 2 pages ; la **loupe** (+ / −, ou touches `+` `-`) agrandit pour lire, on déplace le livre en le faisant glisser.

## Thèmes fournis

| Thème | Style | Livre d'exemple |
|---|---|---|
| `grimoire` | livre ancien fantasy : cuir bordeaux et or, papier jauni | Le Grimoire des Brumes |
| `cuir` | vieux traité relié plein cuir brun, nerfs au dos, gardes marbrées | Traité du Ciel (`atlas`) |
| `nuit` | toile bleu profond, double cadre doré, papier ivoire, titres en italique doré |
| `manuscrit` | manuscrit enluminé : vélin, rubriques rouges, lettrines, cuir vert | Le Livre des Saisons |
| `carnet` | carnet de voyage kraft, polaroïds, écriture manuscrite | Carnet de bord |
| `renard` | album jeunesse, couleurs vives | Le Petit Renard et la Lune |

## Créer un thème

Dans `css/themes.css`, copie un bloc existant (les trois premiers sont les « livres anciens »), remplace le nom du thème, puis mets ce nom dans le `theme` de ton livre. Un thème définit :

- les **variables** : `--paper`, `--ink`, `--accent`, `--fs` (taille du texte), `--lh` (interligne), `--p-indent`/`--p-gap` (alinéa ou espace entre paragraphes), `--figh` (hauteur des images), `--font-body`, `--font-title`
- le **volume du livre** : `--board-bg` (matière des plats : cuir, toile…), `--stack-a` / `--stack-b` (traits sombre et clair de la tranche des pages), `--stack-edge` (ombre en bout de tranche)
- le **papier** : `[data-theme="x"] .page { background… }`. Pour un papier ancien, empile les textures prêtes à l'emploi : `var(--foxing)` (rousseurs), `var(--specks)` (mouchetures), `var(--grain-paper)`, et un dégradé radial qui assombrit les bords
- les **titres, citations, listes, figures** : `.ch-title`, `.sub`, `blockquote`, `.fig`…
- la **couverture** (`.cover`, `.cv-title`, `.cv-sub`, `.cv-author`, `.cv-emblem`), le **dos** (`.back-cover`) et les **gardes** (`.endpaper`, `.bookplate`). Textures de cuir (`var(--leather)`) et de papier marbré (`var(--marble)`) disponibles ; `.hinge` sert à dessiner le dos (nerfs)
- le **fond de la scène** : `body[data-theme="x"] { background… }`

Polices : elles viennent de Google Fonts (lien dans `index.html`). Pour une police de plus, ajoute-la à cette URL puis utilise-la dans ton thème. Sans accès au réseau, le navigateur retombe sur une police système et la mise en page reste correcte.

## Aspect « livre ouvert »

Le livre est dessiné comme un vrai volume (`css/volume.css`, piloté par `js/book.js`) :
- **fermé** (couverture seule, début ou fin) : plat de couverture avec débord, tranche des pages qui dépasse sur le côté ;
- **ouvert** : deux pages face à face, creux de reliure, plats de couverture tout autour, et une **tranche de pages qui s'épaissit d'un côté et s'amincit de l'autre** à mesure qu'on avance dans le livre (plus le livre a de pages, plus l'effet est marqué) ;
- sur petit écran, une page à la fois, avec la même tranche.

## Exporter (HTML autonome, PDF)

**Après une mise à jour du site (nouveau zip) :** lance le site avec `./serve.sh` (ou `serve.bat`), qui utilise `tools/serve.py`, un serveur sans cache. Avec `python3 -m http.server`, le navigateur peut garder d'anciens `.js` : l'export HTML sort alors incomplet (pages blanches, fichier trop léger). Le bouton Exporter vérifie maintenant que `book.js` et `export.js` sont de la même version et, sinon, demande de recharger avec Ctrl+Maj+R.

**Depuis le site** : bouton **Exporter** en haut à droite.
- *Ce livre en PDF* : une page par face (couverture, gardes, sommaire cliquable, pages, dos). Le navigateur ouvre sa fenêtre d'impression : choisis « Enregistrer au format PDF » (taille de page déjà réglée, pas de marges ; en-têtes et pieds de page du navigateur à décocher s'ils apparaissent).
- *Ce livre en page HTML autonome* : télécharge un seul `.html` (textes, images, CSS et JS embarqués). Double-clic, hors ligne, sans serveur ; on peut l'envoyer par mail.
- *Toute la bibliothèque en HTML* : pareil avec tous les livres.

**En ligne de commande** (Python 3 uniquement pour le HTML ; Chrome, Chromium ou Edge en plus pour le PDF) :

```bash
python3 tools/export.py                 # dist/<livre>.html pour chaque livre + dist/bibliotheque.html
python3 tools/export.py grimoire        # un seul livre
python3 tools/export.py --pdf           # + un PDF par livre dans dist/
python3 tools/export.py --pdf --no-html # PDF seulement
python3 tools/export.py atlas --theme manuscrit --pdf   # ce livre dans ce thème → dist/atlas-manuscrit.html et .pdf
```

L'export du site porte sur **le livre et le thème en cours** ; en ligne de commande, `--theme` joue ce rôle.

Les polices viennent de Google Fonts : un fichier exporté ouvert hors ligne retombe sur des polices système (mise en page correcte, rendu un peu différent). Un PDF, lui, embarque les polices chargées au moment de l'export : le faire avec une connexion pour avoir les vraies polices.

## Publier sur GitHub

Le dépôt est un site statique : rien à compiler.

```bash
git init -b main
git add .
git commit -m "Bibliothèque de livres à feuilleter"
git remote add origin git@github.com:<toi>/<depot>.git
git push -u origin main
```

Le fichier `.github/workflows/pages.yml` déploie le site sur **GitHub Pages** à chaque push sur `main` (réglages du dépôt → *Pages* → source : *GitHub Actions*). Les fichiers exportés (`dist/`) sont ignorés par git.

## Couverture à partir d'images (textures fournies)

Formats : **JPG, PNG ou WebP**, orientation **portrait ~2:3** (idéal 1200 × 1800 px), poids raisonnable (≤ 1,5 Mo), sans texte ni cadre dans l'image (le thème dessine cadre, titre et tranche par-dessus). Pour un motif qui se répète : une image carrée **sans raccord visible**, 400–800 px.

Pour un livre, dans `content/<id>/book.json` (chemins relatifs au dossier du livre) :

```json
"cover": { "texture": "img/toile.jpg", "textureBack": "img/dos.jpg", "shade": 0.12, "fit": "cover" }
```

`textureBack` est facultatif (sinon le dos reprend la face), `shade` (0 à 1) assombrit pour garder le titre lisible, `fit` vaut `"cover"` (l'image remplit la couverture) ou `"tile"` (répétée, avec `"tile": 400` pour sa taille en px).
Pour tout un thème, dans `content/themes.json` : `"coverTexture": "themes/nuit/toile.jpg"` (+ `coverTextureBack`, `coverShade`, `coverFit`, `coverTile`), chemins relatifs à `content/`. Le réglage du livre l'emporte sur celui du thème. Les images sont embarquées dans les exports.

## Performances

Les textures (grain du papier, cuir, marbre…) sont des images WebP « cuites » (`tools/bake_textures.py` les régénère depuis `tools/textures/*.svg`) plutôt que des filtres SVG recalculés à chaque image ; les feuillets éloignés de la page courante sont sortis du rendu 3D ; plus de flou d'arrière-plan sur les boutons.

Le fond du thème est sur son propre calque (plus de clignotement), et un **mode léger** (moins d'ombres et de textures) s'active tout seul sur écran tactile ou si l'animation est lente ; `?lite=1` / `?lite=0` dans l'URL pour forcer.

## Notes techniques

- Les pages ont une taille logique fixe de 440 × 640 px, mise à l'échelle selon l'écran : la pagination est donc identique partout.
- La pagination attend le chargement des polices, puis se recalcule si elles arrivent en retard.
- Ouvrir `index.html` en double-cliquant (protocole `file://`) échoue : les navigateurs interdisent `fetch` sur des fichiers locaux. Utilise le serveur ci-dessus ou n'importe quel hébergement statique (GitHub Pages, Netlify…).
