#!/usr/bin/env python3
"""Crée le squelette d'un nouveau livre et l'ajoute à content/library.json.

Usage : python3 tools/new_book.py <id> "<Titre>" [--theme grimoire|cuir|manuscrit|carnet|renard|...] [--author "Nom"]
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("id", help="nom du dossier (lettres, chiffres, tirets)")
    ap.add_argument("title", help="titre du livre")
    ap.add_argument("--theme", default="grimoire", help="thème CSS (défaut : grimoire)")
    ap.add_argument("--author", default="", help="auteur")
    args = ap.parse_args()

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", args.id):
        sys.exit("L'identifiant ne doit contenir que des lettres, chiffres et tirets.")

    book_dir = CONTENT / args.id
    if book_dir.exists():
        sys.exit(f"{book_dir} existe déjà.")
    (book_dir / "text").mkdir(parents=True)
    (book_dir / "img").mkdir()

    book = {
        "title": args.title,
        "short": args.title.split()[0] if args.title.split() else args.id,
        "subtitle": "Sous-titre à écrire",
        "author": args.author,
        "genre": "",
        "theme": args.theme,
        "accent": "#cccccc",
        "cover": {"label": ""},
        "dedication": "Pour toi, lecteur.",
        "back": {"text": "Quelques lignes pour la quatrième de couverture."},
        "chapters": [
            {"title": "Premier chapitre", "kicker": "Chapitre I", "file": "text/01-premier.md"}
        ],
    }
    (book_dir / "book.json").write_text(json.dumps(book, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (book_dir / "text" / "01-premier.md").write_text(
        "Écris ici ton premier chapitre.\n\nLes paragraphes sont séparés par une ligne vide, "
        "et le texte se répartit tout seul sur les pages.\n\n## Un sous-titre\n\n- une liste\n- avec **du gras** et de l'*italique*\n",
        encoding="utf-8",
    )

    lib_path = CONTENT / "library.json"
    lib = json.loads(lib_path.read_text(encoding="utf-8")) if lib_path.exists() else {"books": []}
    if args.id not in lib["books"]:
        lib["books"].append(args.id)
    lib_path.write_text(json.dumps(lib, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Livre créé : {book_dir.relative_to(ROOT)}")
    print("Ajoute ensuite tes textes dans text/ et tes images dans img/, puis édite book.json.")


if __name__ == "__main__":
    main()
