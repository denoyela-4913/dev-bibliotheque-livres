#!/usr/bin/env python3
"""
bake_textures.py — transforme les textures SVG (filtres feTurbulence, recalculés par le
navigateur à chaque changement d'échelle : très lourd) en petites images WebP « cuites »
intégrées dans le CSS.

  python3 tools/bake_textures.py        (Chrome + Pillow requis)

Entrée  : tools/textures/<nom>.svg   (une texture = un SVG de taille fixe)
Sortie  : remplace dans css/*.css les lignes   --<nom>: url("...");   par la version WebP.
Pour modifier une texture : éditer le .svg puis relancer ce script.
"""
import base64, glob, io, os, re, subprocess, sys, tempfile, urllib.parse
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEX = os.path.join(ROOT, 'tools', 'textures')

def chrome():
    for c in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', os.environ.get('CHROME', '')):
        if c and subprocess.run(['which', c], capture_output=True).returncode == 0: return c
    sys.exit('Chrome introuvable (variable CHROME)')

def render(svg_path, w, h, out):
    html = f'<html><body style="margin:0;background:transparent"><img src="file://{svg_path}" width={w} height={h} style="display:block"></body></html>'
    with tempfile.NamedTemporaryFile('w', suffix='.html', delete=False) as f: f.write(html)
    subprocess.run([chrome(), '--headless=new', '--no-sandbox', '--disable-gpu', '--hide-scrollbars',
                    '--default-background-color=00000000', f'--window-size={w},{h}',
                    f'--screenshot={out}', 'file://' + f.name], capture_output=True, timeout=60)
    os.unlink(f.name)

for svg in sorted(glob.glob(os.path.join(TEX, '*.svg'))):
    name = os.path.splitext(os.path.basename(svg))[0]
    src = open(svg, encoding='utf-8').read()
    w, h = (int(x) for x in re.search(r'width=[\'"](\d+)[\'"] height=[\'"](\d+)[\'"]', src).groups())
    png = os.path.join(tempfile.gettempdir(), f'tex-{name}.png')
    render(svg, w, h, png)
    im = Image.open(png).convert('RGBA').crop((0, 0, w, h))
    buf = io.BytesIO(); im.save(buf, 'WEBP', quality=82, method=6)
    uri = 'data:image/webp;base64,' + base64.b64encode(buf.getvalue()).decode()
    n = 0
    for css in glob.glob(os.path.join(ROOT, 'css', '*.css')):
        t = open(css, encoding='utf-8').read()
        t2, k = re.subn(r'(--%s:\s*)url\("[^"]*"\)' % re.escape(name), lambda m: m.group(1) + 'url("%s")' % uri, t)
        if k: open(css, 'w', encoding='utf-8').write(t2); n += k
    print(f'{name}: {w}x{h}  {len(buf.getvalue())//1024} Ko  → {n} règle(s)')
