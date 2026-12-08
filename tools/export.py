#!/usr/bin/env python3
"""Exporte les livres en fichiers autonomes (HTML, et PDF avec --pdf).

  python3 tools/export.py                      # dist/<livre>.html pour chaque livre + dist/bibliotheque.html
  python3 tools/export.py grimoire carnet      # seulement ces livres
  python3 tools/export.py --pdf                # + dist/<livre>.pdf (nécessite Chrome, Chromium ou Edge)
  python3 tools/export.py --pdf --no-html      # PDF seulement
  python3 tools/export.py atlas --theme manuscrit --pdf   # ce livre habillé de ce thème → dist/atlas-manuscrit.*

Un fichier HTML exporté embarque textes, images, CSS et JS : double-clic, hors ligne, aucun serveur.
Les polices viennent de Google Fonts (lien dans index.html) : sans réseau, le navigateur utilise des
polices de remplacement. Le PDF, lui, intègre les polices chargées au moment de l'impression.

Options :
  --out DIR         dossier de sortie (défaut : dist)
  --theme ID        applique ce thème (voir content/themes.json) à tous les livres exportés
  --no-library      ne crée pas bibliotheque.html
  --chrome CHEMIN   navigateur à utiliser pour --pdf (sinon détection automatique ou variable CHROME)
  --extra-css FILE  CSS ajouté à la page lors de l'export PDF uniquement (ex. polices de remplacement)
"""
import argparse
import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIME = {'svg': 'image/svg+xml', 'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
        'webp': 'image/webp', 'gif': 'image/gif', 'avif': 'image/avif'}
MD_IMG = re.compile(r'!\[[^\]]*\]\(([^)\s]+)')
ABS = re.compile(r'^(https?:|data:|blob:|/)')


def read_file(rel):
    p = ROOT / rel
    ext = p.suffix.lstrip('.').lower()
    if ext in MIME and not p.name.endswith('.sheet.svg'):          # *.sheet.svg = page à mise en page conservée : du texte
        return f'data:{MIME[ext]};base64,' + base64.b64encode(p.read_bytes()).decode('ascii')
    return p.read_text(encoding='utf-8')


def collect(ids, theme=None):
    files = {'content/library.json': json.dumps({'books': ids}, ensure_ascii=False)}
    try:
        files['content/themes.json'] = read_file('content/themes.json')
    except OSError:
        pass
    missing = []

    def add(rel):
        if rel in files:
            return files[rel]
        try:
            files[rel] = read_file(rel)
            return files[rel]
        except OSError:
            missing.append(rel)
            return None

    for bid in ids:
        d = f'content/{bid}/'
        raw = add(d + 'book.json')
        if raw is None:
            continue
        bk = json.loads(raw)
        if theme and bk.get('theme') != theme:
            bk['theme'] = theme
            files[d + 'book.json'] = json.dumps(bk, ensure_ascii=False, indent=2)
        refs = []
        for p in [(bk.get('cover') or {}).get('image'), (bk.get('back') or {}).get('image'), (bk.get('cover') or {}).get('texture'), (bk.get('cover') or {}).get('textureBack')]:
            if p:
                refs.append(p)
        in_md = []
        for ch in bk.get('chapters', []):
            for p in [ch.get('image'), ch.get('file')] + list(ch.get('sheets') or []):
                if p:
                    refs.append(p)
            if ch.get('text') is not None:
                in_md += MD_IMG.findall(ch['text'])
        def walk(v):                                  # filet de sécurité : tout chemin « dossier/fichier.ext » cité dans book.json
            if isinstance(v, str):
                if re.fullmatch(r'[\w.-]+(/[\w.-]+)+\.\w{2,5}', v) and v not in refs:
                    refs.append(v)
            elif isinstance(v, list):
                for x in v: walk(x)
            elif isinstance(v, dict):
                for x in v.values(): walk(x)
        walk(bk)
        for p in refs:
            if ABS.match(p):
                continue
            txt = add(d + p)
            if txt is not None and not txt.startswith('data:'):
                in_md += MD_IMG.findall(txt)
                if p.endswith('.sheet.svg'):
                    in_md += [h.lstrip('./') for h in re.findall(r'\bhref="([^"#]+)"', txt)]
        for p in in_md:
            if not ABS.match(p):
                add(d + p)
    try:
        for th in json.loads(files.get('content/themes.json', '{}')).get('themes', []):
            for k in ('coverTexture', 'coverTextureBack'):
                if th.get(k) and not ABS.match(th[k]):
                    add('content/' + th[k])
    except ValueError:
        pass
    return files, missing


def build_html(ids, title, extra_css=None, theme=None):
    src = (ROOT / 'index.html').read_text(encoding='utf-8')

    def css(m):
        return f'<style data-src="{m.group(1)}">\n{(ROOT / m.group(1)).read_text(encoding="utf-8")}\n</style>'

    def js(m):
        code = (ROOT / m.group(1)).read_text(encoding='utf-8').replace('</script', '<\\/script')
        return f'<script data-src="{m.group(1)}">\n{code}\n</script>'

    src = re.sub(r'<link\s+rel="stylesheet"\s+href="(?!https?:|//)([^"]+)"\s*>', css, src)
    if extra_css:
        src = src.replace('</head>', f'<style data-src="extra">\n{Path(extra_css).read_text(encoding="utf-8")}\n</style>\n</head>', 1)
    src = re.sub(r'<script\s+src="(?!https?:|//)([^"]+)"[^>]*></script>', js, src)
    files, missing = collect(ids, theme)
    blob = json.dumps({'files': files}, ensure_ascii=False).replace('<', '\\u003c')
    i = src.index('<script')
    src = src[:i] + f'<script type="application/json" id="bundle">{blob}</script>\n' + src[i:]
    safe = title.replace('&', '&amp;').replace('<', '&lt;')
    src = re.sub(r'<title>.*?</title>', lambda m: f'<title>{safe}</title>', src, count=1, flags=re.S)
    return src, missing


def find_chrome(hint):
    cands = [hint, os.environ.get('CHROME')] + [shutil.which(n) for n in
             ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome', 'microsoft-edge')]
    cands += ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
              '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
              r'C:\Program Files\Google\Chrome\Application\chrome.exe',
              r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
              r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe']
    for c in cands:
        if c and Path(c).exists():
            return c
    return None


def make_pdf(chrome, html_path, pdf_path):
    prof = tempfile.mkdtemp(prefix='livres-chrome-')
    url = html_path.resolve().as_uri() + '?print=1'
    cmd = [chrome, '--headless=new', '--no-sandbox', '--disable-gpu', '--no-pdf-header-footer',
           '--run-all-compositor-stages-before-draw', '--virtual-time-budget=25000',
           f'--user-data-dir={prof}', f'--print-to-pdf={pdf_path.resolve()}', url]
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
    finally:
        shutil.rmtree(prof, ignore_errors=True)


def show(p):
    try:
        return p.relative_to(ROOT)
    except ValueError:
        return p


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('ids', nargs='*', help='livres à exporter (défaut : tous)')
    ap.add_argument('--out', default='dist')
    ap.add_argument('--pdf', action='store_true', help='crée aussi un PDF par livre')
    ap.add_argument('--no-html', action='store_true', help='ne garde pas les fichiers HTML (avec --pdf)')
    ap.add_argument('--no-library', action='store_true')
    ap.add_argument('--chrome')
    ap.add_argument('--theme')
    ap.add_argument('--extra-css')
    a = ap.parse_args()

    lib = json.loads((ROOT / 'content/library.json').read_text(encoding='utf-8'))['books']
    ids = a.ids or lib
    for i in ids:
        if i not in lib:
            sys.exit(f'Livre inconnu : {i} (disponibles : {", ".join(lib)})')
    out = Path(a.out) if os.path.isabs(a.out) else ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)

    if a.theme:
        known = [x['id'] for x in json.loads((ROOT / 'content/themes.json').read_text(encoding='utf-8'))['themes']]
        if a.theme not in known:
            sys.exit(f'Thème inconnu : {a.theme} (disponibles : {", ".join(known)})')
    sfx = f'-{a.theme}' if a.theme else ''
    chrome = None
    if a.pdf:
        chrome = find_chrome(a.chrome)
        if not chrome:
            sys.exit('--pdf demande Chrome, Chromium ou Edge (ou --chrome CHEMIN).')

    for bid in ids:
        book = json.loads((ROOT / f'content/{bid}/book.json').read_text(encoding='utf-8'))
        title = book.get('title', bid)
        html, missing = build_html([bid], title, None, a.theme)
        for m in missing:
            print(f'  ! fichier introuvable, ignoré : {m}')
        target = out / f'{bid}{sfx}.html'
        target.write_text(html, encoding='utf-8')
        print(f'{show(target)}  ({target.stat().st_size // 1024} Ko)')
        if a.pdf:
            src = target
            if a.extra_css:
                src = out / f'.{bid}.print.html'
                src.write_text(build_html([bid], title, a.extra_css, a.theme)[0], encoding='utf-8')
            pdf = out / f'{bid}{sfx}.pdf'
            make_pdf(chrome, src, pdf)
            if src != target:
                src.unlink()
            print(f'{show(pdf)}  ({pdf.stat().st_size // 1024} Ko)')
            if a.no_html:
                target.unlink()

    if not a.no_library and not a.no_html and not a.ids and len(ids) > 1:
        html, _ = build_html(ids, 'Bibliothèque — livres à feuilleter', None, a.theme)
        t = out / f'bibliotheque{sfx}.html'
        t.write_text(html, encoding='utf-8')
        print(f'{show(t)}  ({t.stat().st_size // 1024} Ko)')


if __name__ == '__main__':
    main()
