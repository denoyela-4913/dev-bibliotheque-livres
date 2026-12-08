# inbox/ — dépose un PDF, un livre apparaît

1. Copie un fichier `.pdf` dans ce dossier (le nom du fichier devient l'identifiant du livre).
2. Lance `python3 tools/import_pdf.py --inbox` — ou simplement `./serve.sh` / `serve.bat`, qui le font au démarrage.
   Sur GitHub, le workflow Pages le fait à chaque `git push` : le livre est publié avec le site.
3. Le livre est dans la bibliothèque. Choisis son habillage avec le bouton « Thème » du site.

Réglages facultatifs : un fichier du même nom en `.json` à côté du PDF.

    inbox/mon-livre.pdf
    inbox/mon-livre.json   →   {"title": "Mon titre", "author": "Moi", "theme": "cuir"}

Clés reconnues : `id`, `title`, `author`, `subtitle`, `theme` (thème proposé par défaut), `accent`, `dedication`, `colophon`, `layout`.

`layout` : par défaut le script choisit seul. `true` = « mise en page conservée » (une page du PDF = une page du livre, images et texte aux mêmes places, pour les PDF composés : devoirs, plaquettes, collages) ; `false` = texte courant (chapitres et paragraphes repaginés par le site).

Un PDF déjà importé et inchangé n'est pas retraité (on compare une empreinte). Pour forcer : `--force`.
Un PDF scanné (pages = images) doit d'abord passer par un OCR (`ocrmypdf entree.pdf sortie.pdf`).
