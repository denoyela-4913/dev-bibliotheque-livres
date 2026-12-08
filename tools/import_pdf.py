#!/usr/bin/env python3
"""
import_pdf.py — transforme un PDF en livre du site (textes, chapitres, images, sommaire).

  pip install pdfplumber                     (une seule dépendance ; amène pypdfium2 et Pillow)

  python3 tools/import_pdf.py mon-livre.pdf                  # crée content/mon-livre/ et l'ajoute à la bibliothèque
  python3 tools/import_pdf.py mon-livre.pdf --theme cuir     # thème par défaut du livre (modifiable ensuite dans le site)
  python3 tools/import_pdf.py --inbox                        # importe tous les PDF du dossier inbox/ (nouveaux ou modifiés)

Mode « dépose le PDF » : copie un PDF dans inbox/, lance --inbox (serve.sh / serve.bat le font au démarrage,
et le workflow GitHub Pages aussi) → le livre apparaît dans la bibliothèque. Pour régler un livre, ajoute à côté
un petit fichier de même nom en .json :  inbox/mon-livre.json  →  {"title": "...", "author": "...", "theme": "cuir"}

Ce que le script reconnaît : titre et auteur (métadonnées ou page de titre), en-têtes / pieds de page répétés (supprimés),
chapitres et sous-titres (par la taille des polices), paragraphes, listes, gras / italique, coupures de mots en fin de ligne,
images (recadrées depuis la page), sommaire du PDF (ignoré : le site refait le sien).
Limites : un PDF scanné (pages = images) n'a pas de texte → passe-le d'abord par un OCR (ocrmypdf) ; les figures
dessinées en vectoriel ne sont pas extraites ; les tableaux et colonnes multiples sont aplatis.

Deux modes, choisis automatiquement :
  • texte courant (défaut) : chapitres et paragraphes, repaginés par le site ;
  • mise en page conservée (PDF composés : images posées à côté du texte, collages, plaquettes) : 1 page du PDF = 1 page
    du livre, texte / images / filets aux mêmes places (sheets/*.sheet.svg).   --layout ou --flow pour forcer l'un ou l'autre.

Le résultat est un livre normal (content/<id>/book.json + text/*.md + img/*) que tu peux retoucher à la main.
Un livre marqué "generated": true est remplacé quand le PDF change ; supprime cette ligne pour le figer.
"""
import argparse, collections, hashlib, io, json, os, re, shutil, sys, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / 'content'

try:
    import pdfplumber
except ImportError:
    sys.exit("Il manque pdfplumber :  pip install pdfplumber")


# ───────────────────────── utilitaires ─────────────────────────
def slug(s, default='livre'):
    s = unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode()
    return re.sub(r'[^A-Za-z0-9]+', '-', s).strip('-').lower()[:48] or default


def words(s):
    return len(re.findall(r'\w+', s))


BOLD = re.compile(r'bold|black|heavy|semibold|demi', re.I)
ITAL = re.compile(r'italic|oblique|ital\b|-it\b', re.I)
LIST = re.compile(r'^([•·▪◦‣▫\-–—]|\d{1,3}[.)])\s+(.*)$')
TERMINAL = re.compile(r'[.!?…»”:;)\]]$')


class Line:
    __slots__ = ('text', 'plain', 'x0', 'x1', 'top', 'bottom', 'size', 'bold', 'italic', 'page', 'kind')

    def __init__(self, **k):
        for a in self.__slots__:
            setattr(self, a, k.get(a))


def make_lines(chars):
    """reconstruit les lignes à partir des caractères (plus fiable que extract_text_lines : gras/italique en milieu de ligne,
    lettrines, polices sans caractère espace)"""
    cs = [c for c in chars if c.get('upright', True) and c['size'] > 1]
    if not cs:
        return []
    med = sorted(c['size'] for c in cs)[len(cs) // 2]
    seen, uniq = set(), []
    for c in cs:                                           # doublons exacts (texte invisible, ombres)
        k = (c['text'], round(c['x0']), round(c['top']))
        if k not in seen:
            seen.add(k); uniq.append(c)
    cl = []
    for big in (False, True):                              # les très grosses lettres sont groupées à part (lettrines)
        grp = sorted([c for c in uniq if (c['size'] > 1.6 * med) == big], key=lambda c: (c['top'] + c['bottom']) / 2)
        cur = []
        for c in grp:
            yc = (c['top'] + c['bottom']) / 2
            if cur and abs(yc - cur[-1]['yc']) < .45 * min(c['size'], cur[-1]['msize']):
                g = cur[-1]; g['chars'].append(c); g['yc'] = (g['yc'] * (len(g['chars']) - 1) + yc) / len(g['chars']); g['msize'] = min(g['msize'], c['size'])
            else:
                cur.append({'chars': [c], 'yc': yc, 'msize': c['size']})
        cl += cur
    # lettrines : une grosse lettre isolée → rattachée au début de la ligne voisine
    out = []
    caps = [g for g in cl if len([c for c in g['chars'] if c['text'].strip()]) <= 2 and g['chars'][0]['size'] > 1.6 * med]
    rest = [g for g in cl if g not in caps]
    for g in caps:
        c = [x for x in g['chars'] if x['text'].strip()]
        if not c:                                          # groupe d'espaces / de caractères invisibles : rien à rattacher
            continue
        span = (c[0]['top'] - med * 2.2, c[0]['bottom'] - med * .6)          # la lettrine descend sur 2-3 lignes : la 1re ligne est la plus haute
        cand = [r for r in rest if span[0] <= min(x['top'] for x in r['chars']) <= span[1] and c[0]['x1'] - 4 <= min(x['x0'] for x in r['chars']) <= c[0]['x1'] + med * 1.5]
        if cand and not any(r for r in rest if r is not g and abs(r['yc'] - g['yc']) < c[0]['size'] * .3 and len(r['chars']) < 1):
            tgt = min(cand, key=lambda r: min(x['top'] for x in r['chars']))
            tgt['chars'] = c[:1] + tgt['chars'] if not (tgt['chars'][0]['text'] == c[0]['text']) else tgt['chars']
            tgt['cap'] = True
        else:
            rest.append(g)
    for g in rest:
        g['chars'].sort(key=lambda c: c['x0'])
        seg = [g['chars'][0]]
        for c in g['chars'][1:]:
            if c['x0'] - seg[-1]['x1'] > 4 * max(c['size'], seg[-1]['size']):
                out.append(seg); seg = []
            seg.append(c)
        out.append(seg)
    lines = []
    for s in out:
        norm = [c for c in s if c['size'] < 1.6 * med] or s
        med_top = sorted(c['top'] for c in norm)[len(norm) // 2]            # médiane : insensible au gras / exposants qui ont d'autres boîtes
        med_bot = sorted(c['bottom'] for c in norm)[len(norm) // 2]
        lines.append({'chars': s, 'x0': min(c['x0'] for c in s), 'x1': max(c['x1'] for c in s), 'top': med_top, 'bottom': med_bot})
    lines.sort(key=lambda l: (round(l['top'] / 3), l['x0']))
    return lines


def line_from(l, page_no):
    chars = [c for c in l['chars'] if c['text'].strip()]
    if not chars:
        return None
    # certains PDF (Chrome, Word…) n'ont pas de caractère « espace » : on les déduit des écarts entre lettres
    spaced, prev = [], None
    for c in l['chars']:
        if prev is not None and not c['text'].isspace() and not prev['text'].isspace() and prev['size'] < 1.6 * c['size'] and c['x0'] - prev['x1'] > max(c['size'], prev['size']) * .2:
            spaced.append({**c, 'text': ' ', 'fontname': prev.get('fontname', '')})
        spaced.append(c); prev = c
    l = {**l, 'chars': spaced}
    cnt = collections.Counter(round(c['size'] * 2) / 2 for c in chars)
    size = cnt.most_common(1)[0][0]                       # taille majoritaire (ignore les lettrines)
    if len(l['chars']) > 1 and l['chars'][0]['size'] > size * 1.6 and len(chars) > 2:
        l = {**l, 'chars': l['chars']}                       # lettrine en tête : conservée dans le texte
    # texte avec **gras** et *italique* par plages
    out, cur = [], None
    for c in l['chars']:
        st = (bool(BOLD.search(c.get('fontname', ''))), bool(ITAL.search(c.get('fontname', ''))))
        if c['text'].isspace():
            out.append((c['text'], cur or st)); continue
        cur = st
        out.append((c['text'], st))
    txt, i = '', 0
    while i < len(out):
        j = i
        while j < len(out) and (out[j][1] == out[i][1] or out[j][0].isspace()):
            j += 1
        seg = ''.join(t for t, _ in out[i:j])
        b, it = out[i][1]
        core = seg.strip()
        if core and (b or it) and not (b and it and False):
            m = '***' if b and it else '**' if b else '*'
            seg = seg.replace(core, f'{m}{core}{m}', 1)
        txt += seg
        i = j
    plain = ''.join(c['text'] for c in l['chars']).strip()
    txt = re.sub(r'\(cid:(?:127|149|183)\)', '•', txt); txt = re.sub(r'\(cid:\d+\)', '', txt)      # glyphes sans correspondance Unicode (puces…)
    plain = re.sub(r'\(cid:(?:127|149|183)\)', '•', plain); plain = re.sub(r'\(cid:\d+\)', '', plain)
    nb = sum(1 for c in chars if BOLD.search(c.get('fontname', '')))
    ni = sum(1 for c in chars if ITAL.search(c.get('fontname', '')))
    return Line(text=re.sub(r'\s+', ' ', txt).strip(), plain=re.sub(r'\s+', ' ', plain), x0=l['x0'], x1=l['x1'],
                top=l['top'], bottom=l['bottom'], size=size, bold=nb / len(chars) > .8, italic=ni / len(chars) > .8,
                page=page_no, kind='text')


# ───────────────────────── lecture du PDF ─────────────────────────
def read_pdf(path):
    pages, scans = [], 0
    with pdfplumber.open(str(path)) as pdf:
        meta = pdf.metadata or {}
        n = len(pdf.pages)
        raw_imgs = []
        for pn, page in enumerate(pdf.pages):
            H = page.height
            try:
                ls = make_lines(page.chars)
            except Exception as e:
                print(f'  ! page {pn + 1} : {e}'); ls = []
            lines = [x for x in (line_from(l, pn) for l in ls) if x]
            imgs = []
            for bb in vector_figures(page, ls):
                imgs.append({'bbox': bb, 'page': pn})
            for im in page.images:
                w, h = im['x1'] - im['x0'], im['bottom'] - im['top']
                if w < 50 or h < 40 or w * h > .92 * page.width * H and lines:   # trop petit / fond pleine page
                    continue
                try:
                    sig = hashlib.md5(im['stream'].get_rawdata()).hexdigest()
                except Exception:
                    sig = None
                imgs.append({'bbox': (max(0, im['x0']), max(0, im['top']), min(page.width, im['x1']), min(H, im['bottom'])), 'page': pn, 'sig': sig})
            def inter(a, b):
                x = max(0, min(a[2], b[2]) - max(a[0], b[0])); y = max(0, min(a[3], b[3]) - max(a[1], b[1]))
                return x * y / max(1, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))
            raster = [i for i in imgs if i.get('sig')]
            imgs = raster + [i for i in imgs if not i.get('sig') and not any(inter(i['bbox'], r['bbox']) > .5 for r in raster)]
            pages.append({'W': page.width, 'H': H, 'lines': lines, 'imgs': imgs})
            if not lines and page.images:
                scans += 1
        return meta, pages, scans


def vector_figures(page, lines):
    """figures dessinées en vectoriel (schémas, graphiques, SVG) : on regroupe les traits/courbes/rectangles proches
    et on garde les zones assez grandes qui ne contiennent presque pas de texte (sinon c'est un encadré ou un tableau)"""
    W, H = page.width, page.height
    boxes = []
    for o in list(page.curves) + list(page.rects):
        w, h = o['x1'] - o['x0'], o['bottom'] - o['top']
        if (w < 1.5 and h < 1.5) or (w > .9 * W and h > .9 * H) or (h < 2 and w > .5 * W) or (w < 2 and h > .5 * H):
            continue
        boxes.append([o['x0'], o['top'], o['x1'], o['bottom']])
    if not boxes:
        return []
    m = 6
    changed = True
    while changed:
        changed = False
        out = []
        for b in boxes:
            for o in out:
                if b[0] <= o[2] + m and b[2] >= o[0] - m and b[1] <= o[3] + m and b[3] >= o[1] - m:
                    o[0], o[1], o[2], o[3] = min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3]); changed = True; break
            else:
                out.append(list(b))
        boxes = out
    res = []
    for b in boxes:
        w, h = b[2] - b[0], b[3] - b[1]
        if w < 70 or h < 50 or w * h > .8 * W * H:
            continue
        inside = [l for l in lines if l['x0'] >= b[0] - 2 and l['x1'] <= b[2] + 2 and l['top'] >= b[1] - 2 and l['bottom'] <= b[3] + 2]
        if len(inside) > 3:
            continue
        res.append((max(0, b[0] - 2), max(0, b[1] - 2), min(W, b[2] + 2), min(H, b[3] + 2)))
    return res[:6]


def extract_image(path, pn, bbox, out):
    with pdfplumber.open(str(path)) as pdf:
        page = pdf.pages[pn]
        im = page.crop(bbox, strict=False).to_image(resolution=150).original
    im = im.convert('RGB')
    if im.width > 1100:
        im = im.resize((1100, round(im.height * 1100 / im.width)))
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, 'JPEG', quality=84, optimize=True)


# ───────────────────────── analyse ─────────────────────────
def strip_running(pages):
    """supprime numéros de page et en-têtes/pieds répétés"""
    n = len(pages)
    cnt = collections.Counter()
    for p in pages:
        seen = set()
        for l in p['lines']:
            if l.top < .1 * p['H'] or l.bottom > .9 * p['H']:
                k = re.sub(r'\d+', '#', l.plain.lower())
                if k not in seen:
                    seen.add(k); cnt[k] += 1
    thr = max(3, int(n * .3))
    for p in pages:
        keep = []
        for l in p['lines']:
            edge = l.top < .1 * p['H'] or l.bottom > .9 * p['H']
            k = re.sub(r'\d+', '#', l.plain.lower())
            if edge and (cnt[k] >= thr or re.fullmatch(r'[-–— ]*\d{1,4}[-–— ]*|[ivxlcdm]{1,6}', l.plain.lower())):
                continue
            keep.append(l)
        p['lines'] = keep
        # images répétées (logos, filigranes) : même position sur ≥ 3 pages
    sig = collections.Counter(i.get('sig') for p in pages for i in p['imgs'] if i.get('sig'))
    for p in pages:
        p['imgs'] = [i for i in p['imgs'] if not i.get('sig') or sig[i['sig']] < max(4, n * .25)]


def body_size(pages):
    c = collections.Counter()
    for p in pages:
        for l in p['lines']:
            c[l.size] += len(l.plain)
    return c.most_common(1)[0][0] if c else 12


def is_toc_page(p, first3):
    ls = p['lines']
    if len(ls) < 4:
        return False
    num_end = sum(1 for l in ls if re.search(r'(\.{2,}|\s|^)\d{1,4}$', l.plain))
    head = ' '.join(l.plain.lower() for l in ls[:3])
    titled = bool(re.search(r'sommaire|table des mati|contents|table of contents', head))
    return (titled and num_end >= 3) or num_end >= .8 * len(ls)


def detect_headings(pages, body):
    sizes = sorted({l.size for p in pages for l in p['lines'] if l.size >= body * 1.18}, reverse=True)
    merged = []                                        # fusionne les tailles voisines (±1 pt)
    for s in sizes:
        if merged and merged[-1][-1] - s < 1.2:
            merged[-1].append(s)
        else:
            merged.append([s])
    rank = {s: i for i, g in enumerate(merged) for s in g}
    return rank


def line_pitch(pages, body):
    d = []
    for p in pages:
        bl = [l for l in p['lines'] if abs(l.size - body) < .6]
        d += [b.top - a.top for a, b in zip(bl, bl[1:]) if 0 < b.top - a.top < body * 2.6]
    d.sort()
    return d[len(d) // 2] if d else body * 1.4


def build_stream(pages, body, rank, skip):
    pitch = line_pitch(pages, body)
    """suite ordonnée de blocs : ('h', niveau, texte) | ('p', texte) | ('li', marque, texte) | ('hr',) | ('img', page, bbox, légende)"""
    items = []
    for pn, p in enumerate(pages):
        if pn in skip:
            continue
        lines = [l for l in p['lines']]
        xs = [l.x0 for l in lines if l.size <= body * 1.05]
        left = collections.Counter(round(x) for x in xs).most_common(1)[0][0] if xs else 0
        x1s = sorted(l.x1 for l in lines if l.size <= body * 1.05)
        right = x1s[int(len(x1s) * .85)] if x1s else p['W']
        ev = [('l', l.top, l) for l in lines] + [('i', i['bbox'][1], i) for i in p['imgs']]
        ev.sort(key=lambda e: e[1])
        prev = None
        for ei, (kind, _, o) in enumerate(ev):
            if kind == 'i':
                items.append({'t': 'img', 'page': pn, 'bbox': o['bbox'], 'cap': '', 'bottom': o['bbox'][3]}); prev = None
                continue
            l = o
            nxt = next((e[2] for e in ev[ei + 1:] if e[0] == 'l'), None)
            gap = (l.top - prev.top - pitch) if prev is not None else 99          # espace supplémentaire au-delà de l'interligne normal
            isolated = gap > pitch * .8
            # ornements / séparateurs
            if not re.search(r'\w', l.plain):
                items.append({'t': 'hr'} if len(l.plain.replace(' ', '')) >= 3 else {'t': 'skip'}); prev = l; continue
            # légende d'image juste sous une image
            last = items[-1] if items else None
            if last and last['t'] == 'img' and not last['cap'] and 0 <= l.top - last['bottom'] < body * 2.2 and last['page'] == pn and \
                    (re.match(r'(fig|figure|illustration|planche|photo|source|sch[ée]ma)\b', l.plain, re.I) or l.size < body * .95 or l.italic):
                last['cap'] = re.sub(r'[\[\]]', '', l.plain); prev = l; continue
            # petites lignes isolées (surtitres, folios) : ignorées
            if l.size < body * .85 and len(l.plain) < 50 and isolated:
                continue
            r = rank.get(l.size)
            level = None
            if r is not None:
                level = 1 if r == 0 else 2 if r == 1 else 3
            elif len(l.plain) <= 60 and not TERMINAL.search(l.plain) and l.plain[:1].isupper() and (l.size >= body * 1.03 or l.bold or l.italic or abs(l.size - body) >= .8) \
                    and (gap > pitch * .3) and (nxt is None or nxt.top - l.top - pitch > pitch * .3 or nxt.top - l.top > pitch * 1.5):
                level = 3 if len(set(rank.values())) > 2 else 2
            if level:
                last = items[-1] if items else None
                if last and last['t'] == 'h' and last['level'] == level and last['page'] == pn and gap < l.size * .9:
                    last['text'] += ' ' + l.plain          # titre sur plusieurs lignes
                else:
                    items.append({'t': 'h', 'level': level, 'text': l.plain, 'page': pn})
                prev = l; continue
            m = LIST.match(l.text)
            short_prev = prev is not None and prev.x1 < right - body * 1.5
            indent = l.x0 - left > body * .8 and (short_prev or gap > pitch * .15)
            last = items[-1] if items else None
            if prev is None and last and last['t'] == 'p' and last.get('page') != pn and not TERMINAL.search(last['text'].rstrip('*')) \
                    and l.text[:1].islower() and not m:
                last['text'] += ' ' + l.text; last['page'] = pn; prev = l; continue          # paragraphe qui continue sur la page suivante
            if m:
                items.append({'t': 'li', 'mark': '1.' if m.group(1)[0].isdigit() else '-', 'text': m.group(2), 'page': pn, 'x': l.x0}); prev = l; continue
            if last and last['t'] in ('p', 'li') and gap < pitch * .35 and not indent and last.get('page') == pn:
                last['text'] += ' ' + l.text          # même paragraphe
            elif last and last['t'] == 'li' and gap < pitch * .35 and l.x0 > last.get('x', 0) - 1 and last.get('page') == pn:
                last['text'] += ' ' + l.text
            elif last and last['t'] == 'p' and last.get('page') != pn and not indent and gap < 99 and prev is None and \
                    not TERMINAL.search(last['text'].rstrip('*')) and l.text[:1].islower():
                last['text'] += ' ' + l.text          # paragraphe qui continue sur la page suivante
                last['page'] = pn
            else:
                items.append({'t': 'p', 'text': l.text, 'page': pn})
            prev = l
    return [i for i in items if i['t'] != 'skip']


def clean(t):
    t = re.sub(r'([ﬀ-ﬆ])\1', r'\1', t)                              # ligatures doublées par certains moteurs de rendu
    t = unicodedata.normalize('NFKC', t) if re.search('[ﬀ-ﬆ]', t) else t
    t = re.sub(r'(\w)[-\u2010\u2011\u00ad]\s+(?=[a-zàâçéèêëîïôûùüÿœ])', r'\1', t)    # coupure de mot en fin de ligne
    t = t.replace('­', '')
    t = re.sub(r'\*\*\s*\*\*|\*\s*\*(?!\*)', ' ', t)
    t = re.sub(r'(\*+)\s+(\*+)', ' ', t) if re.search(r'\*+\s+\*+', t) and False else t
    return re.sub(r'\s+', ' ', t).strip()


# ───────────────────────── construction du livre ─────────────────────────
def build(pdf_path, opts):
    meta, pages, scans = read_pdf(pdf_path)
    if not pages:
        sys.exit('PDF vide.')
    total_words = sum(words(l.plain) for p in pages for l in p['lines'])
    if total_words < 15 * len(pages) and scans >= len(pages) / 2:
        sys.exit("Ce PDF est scanné (pages = images, pas de texte). Passe-le d'abord par un OCR :  ocrmypdf entree.pdf sortie.pdf")
    strip_running(pages)
    body = body_size(pages)

    # page de titre : peu de mots + une grande ligne, en début de document
    skip, title_page = set(), None
    p0 = pages[0]
    if p0['lines'] and sum(words(l.plain) for l in p0['lines']) < 70 and max(l.size for l in p0['lines']) >= body * 1.5 and len(pages) > 2:
        title_page = p0; skip.add(0)
    for pn, p in enumerate(pages[:6]):
        if pn not in skip and is_toc_page(p, pn < 3):
            skip.add(pn)

    rank = detect_headings([p for i, p in enumerate(pages) if i not in skip], body)

    title = (meta.get('Title') or '').strip()
    if not title or re.search(r'\.(docx?|indd|pdf|tex|odt)$|^untitled|^microsoft', title, re.I):
        title = ''
    author = (meta.get('Author') or '').strip()
    subtitle = ''
    if title_page:
        big = sorted(title_page['lines'], key=lambda l: -l.size)
        top = big[0]
        tl = [l for l in title_page['lines'] if abs(l.size - top.size) < 1.2]
        tt = ' '.join(l.plain for l in sorted(tl, key=lambda l: l.top))
        if not title or tt.lower() in title.lower():
            title = tt
        rest = [l for l in sorted(title_page['lines'], key=lambda l: l.top) if l not in tl]
        for l in rest:
            if not author and re.match(r'(par|by|de)\s', l.plain, re.I):
                author = re.sub(r'^(par|by|de)\s+', '', l.plain, flags=re.I)
            elif not subtitle and l.size >= body * .95 and l.top > top.top:
                subtitle = l.plain
        if not author and rest:
            author = rest[-1].plain if len(rest[-1].plain) < 50 else ''
    if not title:
        first = next((l for p in pages for l in p['lines'] if rank.get(l.size) == 0), None)
        title = first.plain if first else Path(pdf_path).stem.replace('_', ' ').replace('-', ' ').strip().capitalize()
    title = opts.get('title') or title
    author = opts.get('author') if opts.get('author') is not None else author

    items = build_stream(pages, body, rank, skip)
    for it in items:
        if 'text' in it:
            it['text'] = clean(it['text'])
    items = [i for i in items if i['t'] != 'p' or i['text']]

    # découpe en chapitres (titres de niveau 1) ; à défaut, tranches de pages
    h1 = [i for i in items if i['t'] == 'h' and i['level'] == 1]
    if not h1:                                       # niveau le plus haut présent sinon
        lv = min((i['level'] for i in items if i['t'] == 'h'), default=None)
        if lv:
            for i in items:
                if i['t'] == 'h' and i['level'] == lv:
                    i['level'] = 1
            h1 = [i for i in items if i['t'] == 'h' and i['level'] == 1]
    chapters, cur = [], None
    if h1:
        for it in items:
            if it['t'] == 'h' and it['level'] == 1:
                cur = {'title': it['text'], 'items': []}; chapters.append(cur)
            elif cur is None:
                if not chapters or chapters[0]['title'] is not None:
                    cur = {'title': None, 'items': []}; chapters.append(cur)
                cur['items'].append(it)
            else:
                cur['items'].append(it)
        if chapters and chapters[0]['title'] is None:
            pre = chapters[0]
            if sum(words(i.get('text', '')) for i in pre['items']) < 60:
                chapters.pop(0)                      # page de garde, dédicace… : on laisse le site s'en charger
            else:
                pre['title'] = 'Introduction'
        # titres identiques consécutifs (titre courant répété) : on fusionne
        merged = []
        for c in chapters:
            if merged and merged[-1]['title'] == c['title']:
                merged[-1]['items'] += c['items']
            else:
                merged.append(c)
        chapters = merged
    else:
        per = 8
        pnos = sorted({i['page'] for i in items if 'page' in i})
        for k in range(0, len(pnos), per):
            grp = set(pnos[k:k + per])
            chapters.append({'title': f'Partie {k // per + 1}', 'items': [i for i in items if i.get('page') in grp]})
        if len(chapters) == 1:
            chapters[0]['title'] = title
    return meta, title, subtitle, author, chapters, pages, skip, title_page


# ───────────────────────── mode « mise en page fidèle » ─────────────────────────
# Pour les PDF composés (images flottantes, texte autour des images, titres en police manuscrite : devoirs, magazines,
# carnets, plaquettes…) : le texte « au fil de l'eau » casserait tout. Ici chaque page du PDF devient UNE page du livre,
# un petit SVG où le texte (réel, sélectionnable), les images et les filets restent exactement aux mêmes endroits.
# Les polices viennent du thème (corps) ou du carnet (écriture manuscrite) ; la largeur de chaque ligne est conservée.
SCRIPT_FONT = re.compile(r'hand|script|brush|bradley|segoe ?print|ink ?free|comic|chalk|marker|callig|cursive|kristen|mistral', re.I)
MONO_FONT = re.compile(r'courier|consol|mono', re.I)
SHEET_PX = 2.4                 # résolution des images recadrées (pixels par point PDF) : net jusqu'au zoom ×3


def font_class(name):
    n = re.sub(r'^[A-Z]{6}\+', '', name or '')
    return 'h' if SCRIPT_FONT.search(n) else 'm' if MONO_FONT.search(n) else 'b'


def css_color(col):
    """couleur PDF → #rrggbb ; None pour le noir (= encre du thème) """
    try:
        if col is None or isinstance(col, str):
            return None
        if isinstance(col, (int, float)):
            col = (col,)
        col = tuple(float(x) for x in col)
        if len(col) == 1:
            r = g = b = col[0]
        elif len(col) == 3:
            r, g, b = col
        elif len(col) == 4:
            c, m, y, k = col; r, g, b = (1 - min(1, x + k) for x in (c, m, y))
        else:
            return None
    except Exception:
        return None
    if max(r, g, b) < .22:
        return None
    return '#%02x%02x%02x' % tuple(max(0, min(255, round(x * 255))) for x in (r, g, b))


def xml(t):
    return t.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def white_edges(im, thr=238, share=.9):
    """vrai si le pourtour de l'image est (presque) blanc : photo détourée, logo… """
    g = im.convert('L'); w, h = g.size
    if w < 8 or h < 8:
        return False
    edge = list(g.crop((0, 0, w, 2)).getdata()) + list(g.crop((0, h - 2, w, h)).getdata()) + list(g.crop((0, 0, 2, h)).getdata()) + list(g.crop((w - 2, 0, w, h)).getdata())
    return sum(1 for v in edge if v >= thr) / len(edge) >= share


def sheet_lines(page):
    """lignes de texte de la page, avec positions exactes, ligne de base et séquences de style"""
    out = []
    for l in make_lines(page.chars):
        cs = sorted([c for c in l['chars'] if c.get('upright', True)], key=lambda c: c['x0'])
        if not any(c['text'].strip() for c in cs):
            continue
        seq, prev = [], None
        for c in cs:
            t = re.sub(r'\(cid:(?:127|149|183)\)', '•', c['text']); t = re.sub(r'\(cid:\d+\)', '', t)
            if prev is not None and not t.isspace() and not prev['text'].isspace() and c['x0'] - prev['x1'] > max(c['size'], prev['size']) * .2:
                seq.append((' ', prev))
            seq.append((t, c)); prev = c
        while seq and seq[0][0].isspace():
            seq.pop(0)
        while seq and seq[-1][0].isspace():
            seq.pop()
        if not seq:
            continue
        runs = []
        for t, c in seq:
            fn = c.get('fontname', '')
            key = (font_class(fn), bool(BOLD.search(fn)), bool(ITAL.search(fn)), round(c['size'] * 2) / 2, css_color(c.get('non_stroking_color')))
            if runs and runs[-1][0] == key:
                runs[-1][1] += t
            else:
                runs.append([key, t])
        real = [c for t, c in seq if t.strip()]
        base = sorted(page.height - c['matrix'][5] for c in real if c.get('matrix'))
        baseline = base[len(base) // 2] if base else l['bottom'] - .2 * real[0]['size']
        x0 = min(c['x0'] for c in real); x1 = max(c['x1'] for c in real)
        out.append({'x0': x0, 'x1': x1, 'top': l['top'], 'bottom': l['bottom'], 'base': baseline, 'runs': runs,
                    'size': max(r[0][3] for r in runs), 'text': ''.join(r[1] for r in runs)})
    out.sort(key=lambda l: (round(l['base'] / 2), l['x0']))
    return out


def sheet_shapes(page):
    """filets (soulignés, séparateurs) et aplats de couleur ; les fonds blancs sont ignorés"""
    shapes = []
    for o in page.rects:
        w, h = o['x1'] - o['x0'], o['bottom'] - o['top']
        col = css_color(o.get('non_stroking_color'))
        if not o.get('fill'):
            continue
        if col is None and (o.get('non_stroking_color') in (1, 1.0, (1,), (1.0,), (1, 1, 1), (1.0, 1.0, 1.0)) or (isinstance(o.get('non_stroking_color'), (int, float)) and o['non_stroking_color'] > .9)):
            continue
        if col is not None and all(int(col[i:i + 2], 16) > 245 for i in (1, 3, 5)):
            continue
        if w > .95 * page.width and h > .95 * page.height:
            continue
        shapes.append({'x': o['x0'], 'y': o['top'], 'w': max(w, .6), 'h': max(h, .6), 'fill': col})
    return shapes


def sheet_figures(page):
    """ornements dessinés en vectoriel (fleurons, cadres…) : regroupés puis recadrés en image (fond blanc → transparent à l'affichage)"""
    boxes = []
    for o in page.curves:
        w, h = o['x1'] - o['x0'], o['bottom'] - o['top']
        if w < 1 and h < 1:
            continue
        boxes.append([o['x0'], o['top'], o['x1'], o['bottom']])
    changed = True
    while changed:
        changed = False
        out = []
        for b in boxes:
            for o in out:
                if b[0] <= o[2] + 8 and b[2] >= o[0] - 8 and b[1] <= o[3] + 8 and b[3] >= o[1] - 8:
                    o[0], o[1], o[2], o[3] = min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3]); changed = True; break
            else:
                out.append(list(b))
        boxes = out
    return [(max(0, b[0] - 2), max(0, b[1] - 2), min(page.width, b[2] + 2), min(page.height, b[3] + 2)) for b in boxes if (b[2] - b[0]) > 12 or (b[3] - b[1]) > 12]


def looks_composed(pages):
    """vrai si le PDF est une page « composée » plutôt qu'un texte courant : images posées à côté du texte, collages"""
    judged = side = 0
    for p in pages:
        if not p['lines'] and not p['imgs']:
            continue
        judged += 1
        imgs = [i['bbox'] for i in p['imgs'] if i.get('sig')]
        if len(imgs) >= 3:
            side += 1; continue
        for b in imgs:
            near = [l for l in p['lines'] if l.bottom > b[1] and l.top < b[3]]
            beside = [l for l in near if l.x1 < b[0] + 4 or l.x0 > b[2] - 4]
            if len(beside) >= 3:
                side += 1; break
    return judged >= 2 and side / judged >= .5


def build_sheets(pdf_path, bdir, opts):
    """écrit sheets/pNN.svg + img/ ; renvoie (meta, titre, pages[{n, svg, heading}])"""
    pages = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        meta = pdf.metadata or {}
        raw = []
        for pn, pg in enumerate(pdf.pages):
            try:
                lines = sheet_lines(pg)
            except Exception as e:
                print(f'  ! page {pn + 1} : texte non lu ({e})'); lines = []
            imgs = []
            for im in pg.images:
                w, h = im['x1'] - im['x0'], im['bottom'] - im['top']
                if w < 14 or h < 14 or w * h > .92 * pg.width * pg.height:
                    continue
                imgs.append({'bb': (max(0, im['x0']), max(0, im['top']), min(pg.width, im['x1']), min(pg.height, im['bottom'])), 'mul': False})
            for bb in sheet_figures(pg):
                imgs.append({'bb': bb, 'mul': True})
            # texte caché (sous un cadre blanc, hors de la zone visible…) : on ne garde que les lignes qui laissent de l'encre sur la page rendue
            bm = pg.to_image(resolution=72 * SHEET_PX).original.convert('L')
            vis = []
            for l in lines:
                box = (max(0, int(l['x0'] * SHEET_PX)), max(0, int(l['top'] * SHEET_PX)), min(bm.width, int(l['x1'] * SHEET_PX) + 1), min(bm.height, int(l['bottom'] * SHEET_PX) + 1))
                if box[2] <= box[0] or box[3] <= box[1]:
                    continue
                hist = bm.crop(box).histogram()
                ink = sum(hist[:215]) / max(1, sum(hist))
                if ink >= .015:
                    vis.append(l)
            if len(vis) < len(lines):
                print(f'  ⓘ page {pn + 1} : {len(lines) - len(vis)} ligne(s) de texte cachée(s) sous un cadre ignorée(s)')
            raw.append({'pg': pg, 'lines': vis, 'imgs': imgs, 'shapes': sheet_shapes(pg)})
        # cadrage commun : la zone qui contient tout le contenu de toutes les pages, + une petite marge
        xs0, ys0, xs1, ys1 = [], [], [], []
        for r in raw:
            for l in r['lines']:
                xs0.append(l['x0']); xs1.append(l['x1']); ys0.append(l['top']); ys1.append(l['bottom'])
            for i in r['imgs']:
                xs0.append(i['bb'][0]); ys0.append(i['bb'][1]); xs1.append(i['bb'][2]); ys1.append(i['bb'][3])
        W, H = raw[0]['pg'].width, raw[0]['pg'].height
        m = 10
        X0 = max(0, min(xs0, default=0) - m); Y0 = max(0, min(ys0, default=0) - m)
        X1 = min(W, max(xs1, default=W) + m); Y1 = min(H, max(ys1, default=H) + m)
        (bdir / 'sheets').mkdir(parents=True, exist_ok=True); (bdir / 'img').mkdir(exist_ok=True)
        body_sz = sorted(l['size'] for r in raw for l in r['lines'])
        body = body_sz[len(body_sz) // 2] if body_sz else 12
        for pn, r in enumerate(raw):
            pg = r['pg']
            parts = []
            if r['imgs']:
                bitmap = pg.to_image(resolution=72 * SHEET_PX).original.convert('RGB')
                for k, im in enumerate(sorted(r['imgs'], key=lambda i: (i['bb'][1], i['bb'][0])), 1):
                    b = im['bb']
                    crop = bitmap.crop((round(b[0] * SHEET_PX), round(b[1] * SHEET_PX), round(b[2] * SHEET_PX), round(b[3] * SHEET_PX)))
                    name = f'img/p{pn + 1:02d}-{k}.jpg'
                    crop.save(bdir / name, 'JPEG', quality=84, optimize=True)
                    mul = im['mul'] or white_edges(crop)          # fond blanc → se fond dans le papier du thème (multiply)
                    parts.append(f'<image href="{name}" x="{b[0]:.1f}" y="{b[1]:.1f}" width="{b[2] - b[0]:.1f}" height="{b[3] - b[1]:.1f}" preserveAspectRatio="none"{" class=\"mul\"" if mul else ""}/>')
            for sh in r['shapes']:
                parts.append(f'<rect x="{sh["x"]:.1f}" y="{sh["y"]:.1f}" width="{sh["w"]:.1f}" height="{sh["h"]:.1f}"' + (f' fill="{sh["fill"]}"' if sh['fill'] else '') + '/>')
            for l in r['lines']:
                tspans = []
                for (fc, bold, ital, size, col), t in l['runs']:
                    sz = size * (1.08 if fc == 'h' else 1)
                    at = f' class="f{fc}" font-size="{sz:g}"' + (' font-weight="700"' if bold else '') + (' font-style="italic"' if ital else '') + (f' fill="{col}"' if col else '')
                    tspans.append(f'<tspan{at}>{xml(t)}</tspan>')
                w = l['x1'] - l['x0']
                parts.append(f'<text x="{l["x0"]:.1f}" y="{l["base"]:.1f}" textLength="{w:.1f}" lengthAdjust="spacingAndGlyphs" xml:space="preserve">{"".join(tspans)}</text>')
            svg = (f'<svg xmlns="http://www.w3.org/2000/svg" class="sheet-svg" viewBox="{X0:.1f} {Y0:.1f} {X1 - X0:.1f} {Y1 - Y0:.1f}" '
                   f'role="img" aria-label="Page {pn + 1}">' + ''.join(parts) + '</svg>\n')
            fn = f'sheets/p{pn + 1:02d}.sheet.svg'
            (bdir / fn).write_text(svg, encoding='utf-8')
            # titre de la page : plus grosse ligne dans le haut de la page, si nettement plus grande que le corps
            top = [l for l in r['lines'] if l['top'] < Y0 + .3 * (Y1 - Y0)]
            head = ''
            if top:
                big = max(top, key=lambda l: l['size'])
                if big['size'] >= body * 1.4:
                    grp = [l for l in sorted(top, key=lambda l: l['top']) if abs(l['size'] - big['size']) < .6 and abs(l['top'] - big['top']) < big['size'] * 3.2]
                    head = re.sub(r'\s+', ' ', ' '.join(l['text'] for l in grp)).strip()
            pages.append({'n': pn + 1, 'file': fn, 'heading': head,
                          'words': sum(words(l['text']) for l in r['lines']), 'size': max((l['size'] for l in r['lines']), default=0),
                          'text': ' '.join(l['text'] for l in r['lines'])})
    return meta, pages


def write_layout_book(pdf_path, bid, opts, theme_default='grimoire'):
    bdir = CONTENT / bid
    if bdir.exists():
        shutil.rmtree(bdir)
    bdir.mkdir(parents=True)
    meta, pages = build_sheets(pdf_path, bdir, opts)
    themes = []
    try:
        themes = json.loads((CONTENT / 'themes.json').read_text(encoding='utf-8'))['themes']
    except Exception:
        pass
    theme = opts.get('theme') or theme_default
    sw = next((t.get('swatch') for t in themes if t['id'] == theme), '#c9944f')
    title = (meta.get('Title') or '').strip()
    if not title or re.search(r'\.(docx?|indd|pdf|tex|odt)$|^untitled|^microsoft', title, re.I):
        title = pages[0]['heading'] or Path(pdf_path).stem.replace('_', ' ').replace('-', ' ').strip().capitalize()
    title = opts.get('title') or title
    author = opts.get('author') if opts.get('author') is not None else (meta.get('Author') or '').strip()
    # chapitres : une nouvelle page-titre ouvre un chapitre, les pages sans titre prolongent le précédent
    chs = []
    for pg in pages:
        if pg['heading'] or not chs:
            chs.append({'title': pg['heading'] or title, 'pages': [pg]})
        else:
            chs[-1]['pages'].append(pg)
    out = []
    for c in chs:
        a, z = c['pages'][0]['n'], c['pages'][-1]['n']
        out.append({'title': c['title'], 'kicker': f'Page {a}' if a == z else f'Pages {a}–{z}', 'sheets': [p['file'] for p in c['pages']]})
    sha = hashlib.sha1(Path(pdf_path).read_bytes()).hexdigest()
    short = title if len(title) <= 16 else (title.split(' ')[0] if len(title.split(' ')[0]) > 3 else title[:16])
    book = {'title': title, 'short': short, 'author': author, 'genre': 'Importé depuis un PDF (mise en page conservée)',
            'theme': theme, 'accent': sw, 'cover': {'label': ''}, 'layout': 'sheets',
            'chapters': out, 'source': {'pdf': Path(pdf_path).name, 'sha1': sha}, 'generated': True}
    if not author:
        book.pop('author')
    for k in ('dedication', 'colophon', 'genre', 'short', 'accent', 'subtitle'):
        if opts.get(k) is not None:
            book[k] = opts[k]
    (bdir / 'book.json').write_text(json.dumps(book, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    lib_path = CONTENT / 'library.json'
    lib = json.loads(lib_path.read_text(encoding='utf-8')) if lib_path.exists() else {'books': []}
    if bid not in lib['books']:
        lib['books'].append(bid)
        lib_path.write_text(json.dumps(lib, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    nimg = len(list((bdir / 'img').glob('*.jpg')))
    print(f"  → content/{bid}/  « {title} »  {len(pages)} page(s) à la mise en page conservée, {len(out)} chapitre(s), {nimg} image(s), thème {theme}")
    return book


def write_book(pdf_path, bid, opts, theme_default='grimoire'):
    mode = opts.get('layout', 'auto')                      # true / false / "auto" (détection)
    if mode is True or mode == 'true':
        return write_layout_book(pdf_path, bid, {k: v for k, v in opts.items() if k != 'layout'}, theme_default)
    if mode == 'auto':
        _, pgs, _ = read_pdf(pdf_path)
        if looks_composed(pgs):
            print('  ⓘ PDF composé (images posées à côté du texte) : mise en page conservée page par page  [--flow pour forcer le texte courant]')
            return write_layout_book(pdf_path, bid, {k: v for k, v in opts.items() if k != 'layout'}, theme_default)
    opts = {k: v for k, v in opts.items() if k != 'layout'}
    meta, title, subtitle, author, chapters, pages, skip, title_page = build(pdf_path, opts)
    bdir = CONTENT / bid
    if bdir.exists():
        shutil.rmtree(bdir)
    (bdir / 'text').mkdir(parents=True); (bdir / 'img').mkdir()
    themes = []
    try:
        themes = json.loads((CONTENT / 'themes.json').read_text(encoding='utf-8'))['themes']
    except Exception:
        pass
    theme = opts.get('theme') or theme_default
    sw = next((t.get('swatch') for t in themes if t['id'] == theme), '#c9944f')

    nimg = 0
    cover_img = None
    if title_page and title_page['imgs']:
        bb = max(title_page['imgs'], key=lambda i: (i['bbox'][2] - i['bbox'][0]) * (i['bbox'][3] - i['bbox'][1]))
        extract_image(pdf_path, 0, bb['bbox'], bdir / 'img' / 'cover.jpg'); cover_img = 'img/cover.jpg'

    chs = []
    for n, ch in enumerate(chapters, 1):
        md = []
        for it in ch['items']:
            t = it['t']
            if t == 'h':
                md.append(('## ' if it['level'] == 2 else '### ') + re.sub(r'\*', '', it['text']))
            elif t == 'p':
                md.append(it['text'])
            elif t == 'li':
                md.append(f"{it['mark']} {it['text']}")
            elif t == 'hr':
                md.append('---')
            elif t == 'img':
                nimg += 1
                name = f"img/p{it['page'] + 1:03d}-{nimg}.jpg"
                try:
                    extract_image(pdf_path, it['page'], it['bbox'], bdir / name)
                    md.append(f"![{it['cap'].replace(']', '')}]({name})")
                except Exception as e:
                    print(f'  ! image ignorée (p.{it["page"] + 1}) : {e}')
        # listes : lignes consécutives collées, le reste séparé par une ligne vide
        out, prevli = [], False
        for b in md:
            li = bool(re.match(r'(- |\d+\. )', b))
            out.append(('\n' if (not li or not prevli) and out else '') + b)
            prevli = li
        text = '\n'.join(out).strip() + '\n'
        fn = f"text/{n:02d}-{slug(ch['title'])[:30] or 'chapitre'}.md"
        (bdir / fn).write_text(text, encoding='utf-8')
        ttl = re.sub(r'\*', '', ch['title'])
        kick = '' if re.match(r'(\d|chapitre|partie|livre|chapter|part|introduction|pr[ée]face|avant)', ttl, re.I) else f'Chapitre {n}'
        chs.append({'title': ttl, 'kicker': kick, 'file': fn})

    sha = hashlib.sha1(Path(pdf_path).read_bytes()).hexdigest()
    short = title if len(title) <= 16 else (title.split(' ')[0] if len(title.split(' ')[0]) > 3 else title[:16])
    book = {'title': title, 'short': short, 'subtitle': subtitle, 'author': author, 'genre': 'Importé depuis un PDF',
            'theme': theme, 'accent': sw, 'cover': ({'image': cover_img, 'label': ''} if cover_img else {'label': ''}),
            'chapters': chs, 'source': {'pdf': Path(pdf_path).name, 'sha1': sha}, 'generated': True}
    for k in ('subtitle', 'author'):
        if not book[k]:
            book.pop(k)
    for k in ('dedication', 'colophon', 'genre', 'short', 'accent', 'subtitle', 'author'):
        if opts.get(k) is not None:
            book[k] = opts[k]
    if not any((bdir / 'img').iterdir()):
        (bdir / 'img').rmdir()
    (bdir / 'book.json').write_text(json.dumps(book, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    lib_path = CONTENT / 'library.json'
    lib = json.loads(lib_path.read_text(encoding='utf-8')) if lib_path.exists() else {'books': []}
    if bid not in lib['books']:
        lib['books'].append(bid)
        lib_path.write_text(json.dumps(lib, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    words_n = sum(words((bdir / c['file']).read_text(encoding='utf-8')) for c in chs)
    print(f"  → content/{bid}/  « {title} »  {len(chs)} chapitre(s), {nimg + (1 if cover_img else 0)} image(s), ≈ {words_n} mots, thème {theme}")
    return book


def current_sha(bid):
    try:
        return json.loads((CONTENT / bid / 'book.json').read_text(encoding='utf-8')).get('source', {}).get('sha1')
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('pdf', nargs='*', help='PDF à importer')
    ap.add_argument('--inbox', nargs='?', const='inbox', help='dossier de PDF à importer (défaut : inbox/)')
    ap.add_argument('--id'); ap.add_argument('--theme'); ap.add_argument('--title'); ap.add_argument('--author')
    ap.add_argument('--force', action='store_true', help='réimporte même si le PDF n\'a pas changé')
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--layout', action='store_true', help='conserve la mise en page : 1 page du PDF = 1 page du livre (images et texte aux mêmes places)')
    g.add_argument('--flow', action='store_true', help='texte courant (chapitres, paragraphes) même si le PDF a l\'air composé')
    a = ap.parse_args()

    jobs = []
    for p in a.pdf:
        o = {k: getattr(a, k) for k in ('theme', 'title', 'author') if getattr(a, k)}
        if a.layout: o['layout'] = True
        if a.flow: o['layout'] = False
        jobs.append((Path(p), a.id or slug(Path(p).stem), o))
    if a.inbox:
        d = Path(a.inbox) if os.path.isabs(a.inbox) else ROOT / a.inbox
        d.mkdir(exist_ok=True)
        for p in sorted(d.glob('*.pdf')):
            side = p.with_suffix('.json')
            o = json.loads(side.read_text(encoding='utf-8')) if side.exists() else {}
            jobs.append((p, o.pop('id', slug(p.stem)), o))
        if not jobs:
            print(f'Rien à importer : dépose des PDF dans {d.relative_to(ROOT) if d.is_relative_to(ROOT) else d}/')
    if not jobs:
        ap.print_help(); return
    for p, bid, o in jobs:
        if not p.exists():
            print(f'! introuvable : {p}'); continue
        sha = hashlib.sha1(p.read_bytes()).hexdigest()
        if a.inbox and not a.force and current_sha(bid) == sha:
            print(f'= {p.name} : déjà importé (content/{bid}/)'); continue
        keep = (CONTENT / bid / 'book.json')
        if keep.exists() and not a.force and not json.loads(keep.read_text(encoding='utf-8')).get('generated') and bid in [x for x in json.loads((CONTENT / 'library.json').read_text(encoding='utf-8'))['books']]:
            print(f"! content/{bid}/ existe et n'a pas été généré par un import : utilise --id autre-nom ou --force"); continue
        print(f'+ {p.name}')
        try:
            write_book(p, bid, o)
        except SystemExit as e:
            print(f'  ! {e}')


if __name__ == '__main__':
    main()
