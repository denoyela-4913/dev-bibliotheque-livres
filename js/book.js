/* ════════════════════════════════════════════════════════════
   book.js — moteur de livre à feuilleter (sans dépendance)

   • charge content/library.json puis content/<livre>/book.json
   • lit les textes (.md) et les images référencés par chaque chapitre
   • pagine automatiquement le texte (un chapitre peut couvrir N pages)
   • construit couverture, gardes, sommaire, pages, quatrième de couverture
   • tourne les pages en 3D (deux pages ouvertes, ou une seule sur mobile)
   ════════════════════════════════════════════════════════════ */
(() => {
'use strict';

/* ───────── Mode « fichier autonome » : contenu embarqué dans la page (voir tools/export.py) ───────── */
const BUNDLE = (() => {
  const s = document.getElementById('bundle');
  if (!s) return null;
  try { return JSON.parse(s.textContent); } catch (e) { console.warn('bundle illisible', e); return null; }
})();
/* passerelle pour js/export.js : copie « vierge » de la page + état du moteur */
window.LivreApp = { pristine: '<!DOCTYPE html>\n' + document.documentElement.outerHTML, bundle: BUNDLE };

/* ───────── Constantes ───────── */
const PW = 440, PH = 640, HARD = 9;          // taille logique d'une page (px) et débord des plats
const BASE = 'content/';
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
const FLIP_MS = REDUCED ? 1 : 900;

/* ───────── Utilitaires ───────── */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const h = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const escText = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BUILD = '2026-12-08c';          // identique dans js/export.js : l'export refuse de tourner si les deux fichiers ne sont pas de la même version
const embedded = k => BUNDLE && typeof BUNDLE.files[k] === 'string' ? BUNDLE.files[k] : null;
const res = (dir, p) => {
  if (/^(https?:|data:|blob:|\/)/.test(p)) return p;
  const e = embedded(dir + p);
  return e && e.startsWith('data:') ? e : dir + p;
};

async function getJSON(url) {
  const e = embedded(url); if (e !== null) return JSON.parse(e);
  const r = await fetch(url, { cache: 'no-cache' });
  if (!r.ok) throw new Error(`${url} → HTTP ${r.status}`);
  return r.json();
}
async function getText(url) {
  const e = embedded(url); if (e !== null) return e;
  const r = await fetch(url, { cache: 'no-cache' });
  if (!r.ok) throw new Error(`${url} → HTTP ${r.status}`);
  return r.text();
}

/* ───────── État ───────── */
const S = {
  lib: [], book: null,
  all: [],          // toutes les faces du livre courant
  F: [],            // faces utilisées dans le mode courant
  mode: 'double',   // 'double' (2 pages) | 'single' (1 page)
  pos: 0,           // nombre de feuillets tournés
  leaves: [],
  scale: 1, shift: 0,
  view: 'auto',     // 'auto' | 'double' | 'single' (forcer 1 ou 2 pages)
  zoom: 1, zf: 1.9, panX: 0, panY: 0, bw: 0, bh: 0,   // loupe : facteur courant / facteur d'agrandissement / décalage
  theme: null,      // thème choisi (null = thème propre au livre)
  themes: [],
  focus: null,      // face principale visible
  busy: false
};

/* ───────── DOM ───────── */
const stageEl = $('#stage'), bookPos = $('#book-pos'), bookEl = $('#book');
const switcherEl = $('#switcher'), shelfEl = $('#shelf'), shelfGrid = $('#shelf-grid');
const slider = $('#slider'), pageinfo = $('#pageinfo');
const loadingEl = $('#loading'), loadingMsg = $('#loading-msg');
bookPos.style.setProperty('--flip', FLIP_MS + 'ms');
document.documentElement.style.setProperty('--flip', FLIP_MS + 'ms');

/* hôte de mesure : même CSS que les vraies pages, mais invisible */
const mHost = h('div', 'measure');
mHost.setAttribute('aria-hidden', 'true');
mHost.innerHTML = '<div class="face page right"><div class="pg-head"><span>Ag</span></div><div class="pg-body"></div><div class="pg-foot"><span class="num">0</span></div></div>';
document.body.appendChild(mHost);
const mBody = $('.pg-body', mHost);

/* ═════════════════════ MARKDOWN (minimal) ═════════════════════ */
function typo(s) {                                   // typographie française : espaces insécables
  return s.replace(/« /g, '« ').replace(/ ([»:;!?])/g, ' $1');
}
function inline(s) {
  s = escText(s);
  s = s.replace(/`([^`]+)`/g, '<code>$1</code>')
       .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
       .replace(/(^|[\s(«])\*([^*\s][^*]*?)\*(?=[\s).,;:!?»]|$)/g, '$1<em>$2</em>')
       .replace(/(^|[\s(«])_([^_\s][^_]*?)_(?=[\s).,;:!?»]|$)/g, '$1<em>$2</em>');
  return typo(s);
}
function parseMD(src, dir) {
  const out = [], lines = src.replace(/\r/g, '').split('\n');
  let para = [], quote = [];
  const fp = () => { if (para.length) { out.push({ t: 'p', html: inline(para.join(' ')) }); para = []; } };
  const fq = () => { if (quote.length) { out.push({ t: 'quote', html: inline(quote.join(' ')) }); quote = []; } };
  for (const raw of lines) {
    const line = raw.trim(); let m;
    if (!line) { fp(); fq(); continue; }
    if ((m = line.match(/^!\[([^\]]*)\]\(([^)]+)\)$/))) { fp(); fq(); out.push({ t: 'fig', src: res(dir, m[2].trim()), caption: m[1] }); continue; }
    if ((m = line.match(/^(#{1,3})\s+(.*)$/)))           { fp(); fq(); out.push({ t: m[1].length === 3 ? 'h3' : 'h2', html: inline(m[2]) }); continue; }
    if (/^(-{3,}|\*{3,})$/.test(line))                    { fp(); fq(); out.push({ t: 'hr' }); continue; }
    if ((m = line.match(/^>\s?(.*)$/)))                  { fp(); quote.push(m[1]); continue; }
    if ((m = line.match(/^[-*]\s+(.*)$/)))               { fp(); fq(); out.push({ t: 'li', html: inline(m[1]), mark: '•' }); continue; }
    if ((m = line.match(/^(\d+)[.)]\s+(.*)$/)))          { fp(); fq(); out.push({ t: 'li', html: inline(m[2]), mark: m[1] + '.' }); continue; }
    fq(); para.push(line);
  }
  fp(); fq();
  return out;
}

/* ═════════════════════ BLOCS → NŒUDS DOM ═════════════════════ */
function blockNode(b) {
  let e;
  switch (b.t) {
    case 'head':
      e = h('header', 'ch-head',
        (b.kicker ? `<div class="ch-kicker">${esc(b.kicker)}</div>` : '') +
        `<h2 class="ch-title">${esc(b.title)}</h2><div class="ornament" aria-hidden="true"></div>`);
      break;
    case 'p':     e = h('p', (b.first ? 'p-first ' : '') + (b.cont ? 'cont' : ''), b.html); break;
    case 'quote': e = h('blockquote', '', b.html); break;
    case 'h2':    e = h('h3', 'sub', b.html); break;
    case 'h3':    e = h('h4', 'sub2', b.html); break;
    case 'hr':    e = h('div', 'scene-break'); break;
    case 'li':    e = h('div', 'li', `<span class="mk">${b.mark}</span><span class="lt">${b.html}</span>`); break;
    case 'fig':
      e = h('figure', 'fig',
        `<div class="frame"${b.h ? ` style="height:${+b.h}px"` : ''}>${b.src ? `<img src="${esc(b.src)}" alt="${esc(b.caption || '')}" decoding="async">` : ''}</div>` +
        (b.caption ? `<figcaption>${typo(escText(b.caption))}</figcaption>` : ''));
      break;
    case 'toc':
      e = h('button', 'toc-row',
        `<span class="t">${b.kicker ? `<small>${esc(b.kicker)}</small>` : ''}${esc(b.title)}</span><span class="dots"></span><span class="n">${esc(b.n)}</span>`);
      e.type = 'button'; e.dataset.num = b.n || '';
      e.addEventListener('click', ev => { ev.stopPropagation(); if (b.face) goFace(b.face); });
      break;
    default: e = h('div');
  }
  return e;
}

/* ═════════════════════ PAGINATION AUTOMATIQUE ═════════════════════ */
const TOK = /<[^>]+>|\s+|[^<\s]+/g;
const isWord = t => t[0] !== '<' && !/^\s/.test(t);
const wordCount = html => (html.match(TOK) || []).filter(isWord).length;
function splitHtml(html, n) {                         // coupe après le n-ième mot en gardant les balises équilibrées
  const toks = html.match(TOK) || [], stack = [];
  let count = 0, i = 0;
  for (; i < toks.length; i++) {
    const t = toks[i];
    if (t[0] === '<') { if (t[1] === '/') stack.pop(); else stack.push(t); }
    else if (isWord(t)) { if (++count === n) { i++; break; } }
  }
  while (i < toks.length && toks[i].startsWith('</')) { stack.pop(); i++; }
  const pre = toks.slice(0, i).join('') + stack.slice().reverse().map(t => '</' + t.match(/^<(\w+)/)[1] + '>').join('');
  const post = stack.join('') + toks.slice(i).join('').replace(/^\s+/, '');
  return [pre, post];
}

function paginate(blocks, opts = {}) {
  const canSplit = opts.split !== false;
  const pages = [];
  let cur = [];
  mBody.innerHTML = '';
  const fits = () => mBody.scrollHeight <= mBody.clientHeight + 1;
  const flush = () => {
    let carry = null;                                 // un sous-titre ne reste jamais seul en bas de page
    if (cur.length > 1 && /^h[23]$/.test(cur[cur.length - 1].b.t)) carry = cur.pop();
    pages.push(cur.map(c => c.b));
    mBody.innerHTML = ''; cur = [];
    if (carry) { mBody.appendChild(carry.node); cur.push(carry); }
  };
  const place = b => {
    const node = blockNode(b);
    mBody.appendChild(node);
    if (fits()) { cur.push({ b, node }); return; }
    if (canSplit && (b.t === 'p' || b.t === 'quote') && wordCount(b.html) > 1) {
      let lo = 0, hi = wordCount(b.html) - 1;         // recherche dichotomique du plus long début qui tient
      while (lo < hi) {
        const mid = (lo + hi + 1) >> 1;
        node.innerHTML = splitHtml(b.html, mid)[0];
        if (fits()) lo = mid; else hi = mid - 1;
      }
      const total = wordCount(b.html);
      if (total > 7) lo = Math.min(lo, total - 6);      // jamais moins de 6 mots seuls sur la page suivante
      if (lo >= (cur.length ? 8 : 1)) {
        const [pre, post] = splitHtml(b.html, lo);
        node.innerHTML = pre;
        cur.push({ b: { ...b, html: pre }, node });
        flush();
        place({ ...b, html: post, cont: true, first: false });
        return;
      }
      node.innerHTML = b.html;
    }
    mBody.removeChild(node);
    if (!cur.length) { mBody.appendChild(node); cur.push({ b, node }); flush(); return; }   // bloc plus grand qu'une page
    flush(); place(b);
  };
  blocks.forEach(place);
  if (cur.length) pages.push(cur.map(c => c.b));
  mBody.innerHTML = '';
  return pages;
}

/* ═════════════════════ CONSTRUCTION DES FACES ═════════════════════ */
function buildFaces(book) {
  const dir = book.dir, content = [];
  book.chapters.forEach((ch, ci) => {
    const where = ch.image ? (ch.imagePos || 'top') : 'none';
    const img = ch.image ? res(dir, ch.image) : null;
    const start = content.length;
    if (ch.sheets) {                                     // pages à mise en page conservée (import PDF) : une page du PDF = une page du livre
      (ch._sheets || []).forEach(svg => content.push({ type: 'sheet', ci, svg: svg.replace(/(\bhref=")(?!https?:|data:|blob:|\/|#)([^"]+)"/g, (m, a, u) => a + res(dir, u) + '"'), chTitle: ch.title }));
      ch._first = content[start];
      return;
    }
    if (where === 'full') content.push({ type: 'plate', ci, src: img, caption: ch.caption || '', chTitle: ch.title });
    const blocks = [{ t: 'head', kicker: ch.kicker, title: ch.title }];
    if (where === 'top') blocks.push({ t: 'fig', src: img, caption: ch.caption, h: ch.imageHeight });
    let first = true;
    for (const b of parseMD(ch._md || '', dir)) { if (b.t === 'p' && first) { b.first = true; first = false; } blocks.push(b); }
    if (where === 'bottom') blocks.push({ t: 'fig', src: img, caption: ch.caption, h: ch.imageHeight });
    for (const pg of paginate(blocks, { split: book.keepParagraphs !== true })) content.push({ type: 'page', ci, blocks: pg, chTitle: ch.title });
    ch._first = content[start];
  });
  content.forEach((f, i) => { f.num = i + 1; });

  const rows = book.chapters.map(ch => ({ t: 'toc', title: ch.title, kicker: ch.kicker, face: ch._first, n: '00' }));
  const tocPages = paginate([{ t: 'head', kicker: book.tocKicker || '', title: book.tocTitle || 'Sommaire' }, ...rows]);
  rows.forEach(r => { r.n = r.face ? r.face.num : ''; });
  const toc = tocPages.map(pg => ({ type: 'toc', blocks: pg, chTitle: book.tocTitle || 'Sommaire' }));

  const faces = [{ type: 'cover' }, { type: 'endpaper', side: 'front' }, ...toc, ...content];
  if (faces.length % 2) faces.push({ type: 'blank' });
  faces.push({ type: 'endpaper', side: 'back' }, { type: 'back' });
  book._total = content.length;
  return faces;
}

const signature = faces => faces.map(f => f.type + (f.blocks ? ':' + f.blocks.length + ':' + f.blocks.reduce((a, b) => a + (b.html || b.title || '').length, 0) : '')).join('|');

/* ═════════════════════ POLICES (avant la mesure) ═════════════════════ */
async function primeFonts() {
  mBody.innerHTML = '';
  [{ t: 'head', kicker: 'Ag', title: 'Éa' }, { t: 'p', html: 'Éa <em>Éa</em> <strong>Éa</strong>', first: true },
   { t: 'quote', html: 'Éa <em>Éa</em>' }, { t: 'h2', html: 'Éa' }, { t: 'li', html: 'Éa', mark: '•' },
   { t: 'fig', src: '', caption: 'Éa' }, { t: 'toc', title: 'Éa', kicker: 'Ag', n: '1' }]
    .forEach(b => mBody.appendChild(blockNode(b)));
  mHost.offsetHeight;                                  // force le calcul de style → déclenche le chargement
  const seen = new Set(), jobs = [];
  mHost.querySelectorAll('*').forEach(el => {
    const cs = getComputedStyle(el), key = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
    if (!seen.has(key)) { seen.add(key); jobs.push(document.fonts.load(key, 'Éàçœ Aa 0123').catch(() => {})); }
  });
  await Promise.race([Promise.all(jobs), sleep(3500)]);
  mBody.innerHTML = '';
}

async function prepare(book) {
  if (book._faces) return;
  await Promise.all(book.chapters.map(async ch => {
    if (ch._md !== undefined) return;
    if (ch.sheets) {
      ch._md = '';
      ch._sheets = await Promise.all(ch.sheets.map(f => getText(book.dir + f).catch(e => { console.warn(e); return ''; })));
      return;
    }
    try { ch._md = ch.text != null ? ch.text : (ch.file ? await getText(book.dir + ch.file) : ''); }
    catch (e) { console.warn(e); ch._md = `*(Texte introuvable : ${ch.file})*`; }
  }));
  await primeFonts();
  book._faces = buildFaces(book);
}

/* ═════════════════════ ÉLÉMENTS DOM DES FACES ═════════════════════ */
const wrapShade = html => html + '<div class="gutter"></div><div class="shade"></div>';

function coverHTML(book) {
  const c = book.cover || {};
  const img = c.image ? `<img src="${esc(res(book.dir, c.image))}" alt="">` : '';
  return (c.fullBleed ? `<div class="cv-art">${img}</div>` : '') +
    `<div class="cover-inner">
       <div class="cv-top">${esc(c.label || '')}</div>
       <div class="cv-emblem">${c.fullBleed ? '' : img}</div>
       <div class="cv-titlebox"><div class="cv-title">${esc(book.title)}</div><div class="cv-sub">${esc(book.subtitle || '')}</div></div>
       <div class="cv-author">${esc(book.author || '')}</div>
     </div>`;
}
/* Texture de couverture fournie par des images : book.json → "cover": {"texture": "img/toile.jpg", "textureBack": "img/dos.jpg", "shade": .12, "fit": "cover"|"tile", "tile": 400}
   ou, pour tout un thème, content/themes.json → "coverTexture" / "coverTextureBack" / "coverShade" / "coverFit" / "coverTile" (chemins relatifs à content/) */
function applyTex(e, book, back) {
  const c = book.cover || {}, th = S.themes.find(x => x.id === effTheme(book)) || {};
  const own = back ? (c.textureBack || c.texture) : c.texture;
  const thm = back ? (th.coverTextureBack || th.coverTexture) : th.coverTexture;
  const u = own ? res(book.dir, own) : thm ? res(BASE, thm) : null;
  if (!u) return e;
  const tile = (own ? c.fit : th.coverFit) === 'tile';
  const shade = c.shade != null ? c.shade : th.coverShade != null ? th.coverShade : .12;
  e.classList.add('has-tex');
  const abs = /^(data:|blob:|https?:)/.test(u) ? u : new URL(u, document.baseURI).href;      // une url() dans une variable CSS se résout par rapport à la feuille de style
  e.style.setProperty('--tex', `url("${abs}")`);
  e.style.setProperty('--tex-size', tile ? ((own ? c.tile : th.coverTile) || 400) + 'px' : 'cover');
  e.style.setProperty('--tex-repeat', tile ? 'repeat' : 'no-repeat');
  e.style.setProperty('--tex-shade', String(shade));
  return e;
}
function coverEl(book) {
  const e = h('div', 'face cover front' + (book.cover && book.cover.fullBleed ? ' bleed' : ''));
  e.innerHTML = wrapShade(coverHTML(book) + '<div class="hinge"></div>');
  return applyTex(e, book, false);
}
function backEl(book) {
  const b = book.back || {}, c = book.cover || {};
  const paras = String(b.text || book.subtitle || '').split(/\n\s*\n/).map(p => `<p>${typo(escText(p))}</p>`).join('');
  const img = (b.image || c.image) && !c.fullBleed ? `<img src="${esc(res(book.dir, b.image || c.image))}" alt="">` : '';
  const e = h('div', 'face cover back-cover');
  e.innerHTML = wrapShade(`<div class="cover-inner"><div class="bk-emblem">${img}</div><div class="bk-text">${paras}</div><div class="bk-meta">${esc(book.title)}${book.author ? ' · ' + esc(book.author) : ''}</div></div><div class="hinge"></div>`);
  return applyTex(e, book, true);
}
function endpaperEl(book, side) {
  const e = h('div', 'face endpaper ep-' + side);
  e.innerHTML = wrapShade(side === 'front'
    ? `<div class="bookplate"><div class="bp-k">Ex libris</div><div class="bp-t">${esc(book.title)}</div>${book.dedication ? `<div class="bp-d">${typo(escText(book.dedication))}</div>` : ''}</div>`
    : `<div class="bookplate"><div class="bp-k">Fin</div><div class="bp-t">${esc(book.title)}</div>${book.colophon ? `<div class="bp-d">${typo(escText(book.colophon))}</div>` : ''}</div>`);
  return e;
}
function pageEl(f, side) {
  const e = h('div', `face page ${side}${f.type === 'blank' ? ' blank' : ''}`);
  const head = f.type === 'blank' ? '' : (side === 'left' ? S.book.title : f.chTitle);
  e.innerHTML = wrapShade(`<div class="pg-head"><span>${esc(head)}</span></div><div class="pg-body"></div><div class="pg-foot">${f.num ? `<span class="num">${f.num}</span>` : ''}</div>`);
  const body = $('.pg-body', e);
  (f.blocks || []).forEach(b => body.appendChild(blockNode(b)));
  return e;
}
function sheetEl(f, side) {
  const e = h('div', `face page sheet ${side}`);
  e.innerHTML = wrapShade(`<div class="sheet-body">${f.svg}</div><div class="pg-foot">${f.num ? `<span class="num">${f.num}</span>` : ''}</div>`);
  return e;
}
function plateEl(f, side) {
  const e = h('div', `face page plate ${side}`);
  e.innerHTML = wrapShade(`<div class="plate-img"><img src="${esc(f.src)}" alt="${esc(f.caption)}"></div>${f.caption ? `<div class="plate-cap"><span>${typo(escText(f.caption))}</span></div>` : ''}<span class="plate-num">${f.num}</span>`);
  return e;
}
function makeFace(f, side) {
  switch (f.type) {
    case 'cover': return coverEl(S.book);
    case 'back': return backEl(S.book);
    case 'endpaper': return endpaperEl(S.book, f.side);
    case 'plate': return plateEl(f, side);
    case 'sheet': return sheetEl(f, side);
    default: return pageEl(f, side);
  }
}

/* ═════════════════════ FEUILLETS & POSITION ═════════════════════ */
const maxPos = () => S.mode === 'double' ? S.leaves.length : S.leaves.length - 1;
const posOf = face => {
  const i = S.F.indexOf(face);
  if (i < 0) return 0;
  return S.mode === 'double' ? Math.ceil(i / 2) : i;
};
function selectFaces() { S.F = S.mode === 'double' ? S.all : S.all.filter(f => f.type !== 'blank'); }

function buildLeaves() {
  const dbl = S.mode === 'double';
  bookEl.innerHTML = ''; S.leaves = [];
  bookEl.classList.toggle('single', !dbl);
  const L = dbl ? S.F.length / 2 : S.F.length;
  for (let i = 0; i < L; i++) {
    const leaf = h('div', 'leaf');
    const front = makeFace(S.F[dbl ? 2 * i : i], 'right'); front.classList.add('front');
    leaf.appendChild(front);
    if (dbl) { const back = makeFace(S.F[2 * i + 1], 'left'); back.classList.add('back'); leaf.appendChild(back); }
    if (i === 0 || i === L - 1) leaf.classList.add('hard');
    bookEl.appendChild(leaf); S.leaves.push(leaf);
  }
  S.leaves.forEach((_, i) => setZ(i));
}
function setZ(i) {
  const leaf = S.leaves[i], L = S.leaves.length;
  leaf.style.zIndex = leaf.classList.contains('flipped') ? i + 1 : L - i;
}
function flipLeaf(i, toFlipped, delay, instant) {
  const leaf = S.leaves[i], L = S.leaves.length;
  clearTimeout(leaf._t);
  leaf.style.setProperty('--d', delay + 'ms');
  if (!instant) { leaf.style.zIndex = 1000 + (toFlipped ? i : L - i); leaf.classList.add('turning'); }
  leaf.classList.toggle('flipped', toFlipped);
  const settle = () => { leaf.classList.remove('turning'); leaf.style.setProperty('--d', '0ms'); setZ(i); };
  if (instant) settle(); else leaf._t = setTimeout(settle, delay + FLIP_MS + 80);
}

/* mode léger automatique : écran tactile / petit écran, ou animation mesurée lente (?lite=1 / ?lite=0 pour forcer) */
const LITE_Q = (location.search.match(/[?&]lite=(\d)/) || [])[1];
function setLite(on) { document.body.classList.toggle('lite', on); }
setLite(LITE_Q ? LITE_Q === '1' : (window.matchMedia && matchMedia('(pointer: coarse)').matches));
function watchFrames() {
  if (LITE_Q || document.body.classList.contains('lite')) return;
  const t0 = performance.now(); let last = t0, n = 0, sum = 0;
  const f = now => { sum += now - last; last = now; n++; if (now - t0 < FLIP_MS) requestAnimationFrame(f); else if (n > 8 && sum / n > 42 && (S.slow = (S.slow || 0) + 1) >= 2) setLite(true); };
  requestAnimationFrame(f);
}
function setPos(target, instant = false) {
  target = clamp(target, 0, maxPos());
  const old = S.pos;
  if (instant) bookPos.classList.add('no-anim');
  const dir = Math.sign(target - old), n = Math.abs(target - old);
  const stagger = n > 1 ? Math.min(110, 650 / n) : 0;
  if (!instant && target !== old) watchFrames();
  uncull(Math.min(old, target) - 4, Math.max(old, target) + 3);
  for (let j = 0; j < n; j++) flipLeaf(dir > 0 ? old + j : old - 1 - j, dir > 0, instant ? 0 : j * stagger, instant);
  S.pos = target;
  afterMove();
  clearTimeout(S._ct);
  if (instant) cull(); else S._ct = setTimeout(cull, FLIP_MS + 1000);
  if (instant) { void bookPos.offsetWidth; bookPos.classList.remove('no-anim'); }
}
const next = () => setPos(S.pos + 1);
const prev = () => setPos(S.pos - 1);
const goFace = f => setPos(posOf(f));

/* feuillets éloignés de la page courante : retirés du rendu (visibility:hidden) → bien moins de calques 3D à composer */
function uncull(lo, hi) { S.leaves.forEach((l, i) => { if (i >= lo && i <= hi) l.classList.remove('cull'); }); }
function cull() { const far = S.leaves.length > 14; S.leaves.forEach((l, i) => l.classList.toggle('cull', far && (i < S.pos - 4 || i > S.pos + 3) && !l.classList.contains('turning'))); }

function visibleFaces() {
  const p = S.pos;
  return S.mode === 'double' ? [S.pos > 0 ? S.F[2 * p - 1] : null, S.F[2 * p] || null] : [S.F[p] || null];
}

function applyTransform(instant) {
  if (instant) bookPos.classList.add('no-anim');
  clampPan();
  const sc = S.scale * S.zoom;
  bookPos.style.transform = `translate(calc(-50% + ${S.panX}px), calc(-50% + ${S.panY}px)) scale(${sc}) translateX(${S.shift}px)`;
  if (instant) { void bookPos.offsetWidth; bookPos.classList.remove('no-anim'); }
}

function afterMove() {
  const dbl = S.mode === 'double', L = S.leaves.length, last = maxPos();
  const state = S.pos === 0 ? 'start' : S.pos === last ? 'end' : 'mid';
  const cap = !dbl ? 13 : state === 'mid' ? 30 : 22;
  const grow = n => n > 0 ? Math.min(cap, 7 + n * 3.4) : 0;            // épaisseur apparente de la pile de pages (px)
  const sl = grow(S.pos), sr = grow(last - S.pos), B = HARD;
  bookPos.dataset.s = state;
  bookPos.style.setProperty('--sl', sl.toFixed(1) + 'px');
  bookPos.style.setProperty('--sr', sr.toFixed(1) + 'px');
  /* centre le corps visible du livre (le décalage change selon qu'il est fermé ou ouvert) */
  const left = dbl ? (state === 'start' ? PW : -(sl + B)) : (state === 'start' ? 0 : -(sl + B));
  const right = dbl ? (state === 'end' ? PW : 2 * PW + sr + B) : (state === 'end' ? PW : PW + sr + B);
  S.shift = (dbl ? PW : PW / 2) - (left + right) / 2;
  S.bw = right - left; S.bh = PH + 2 * B;
  applyTransform(false);
  bookPos.classList.toggle('at-start', dbl && S.pos === 0);
  bookPos.classList.toggle('at-end', dbl && S.pos === L);
  const vis = visibleFaces().filter(Boolean);
  S.focus = vis[vis.length - 1] || S.focus;
  updateUI(vis);
  writeHash(vis);
}

function labelFor(vis) {
  const nums = vis.filter(f => f.num).map(f => f.num), N = S.book._total;
  if (nums.length) return nums.length > 1 ? `Pages ${nums[0]}–${nums[1]} sur ${N}` : `Page ${nums[0]} sur ${N}`;
  if (vis.some(f => f.type === 'toc')) return 'Sommaire';
  if (vis.some(f => f.type === 'cover')) return 'Couverture';
  if (vis.some(f => f.type === 'back')) return 'Quatrième de couverture';
  return 'Gardes';
}
function updateUI(vis) {
  slider.max = maxPos(); slider.value = S.pos;
  pageinfo.textContent = labelFor(vis);
  $('#btn-prev').disabled = $('#edge-prev').disabled = $('#btn-first').disabled = S.pos <= 0;
  $('#btn-next').disabled = $('#edge-next').disabled = $('#btn-last').disabled = S.pos >= maxPos();
}

/* ───────── Hash (#livre-p12, #livre-toc, #livre-fin) ───────── */
function parseHash() {
  const m = location.hash.replace(/^#/, '').match(/^([A-Za-z0-9][A-Za-z0-9-]*?)(?:-(p\d+|toc|fin))?$/);
  return m ? { id: m[1], where: m[2] } : {};
}
function posFromWhere(w) {
  if (!w) return 0;
  if (w === 'fin') return maxPos();
  if (w === 'toc') { const f = S.F.find(x => x.type === 'toc'); return f ? posOf(f) : 0; }
  const f = S.F.find(x => x.num === +w.slice(1));
  return f ? posOf(f) : 0;
}
function writeHash(vis) {
  let w = '';
  const n = vis.find(f => f.num);
  if (n) w = '-p' + n.num; else if (vis.some(f => f.type === 'toc')) w = '-toc'; else if (S.pos > 0 && S.pos === maxPos()) w = '-fin';
  try { history.replaceState(null, '', '#' + S.book.id + w); } catch (e) { /* sandbox */ }
  try { localStorage.setItem('livres:last', S.book.id); } catch (e) { /* ignoré */ }
}

/* ═════════════════════ MISE À L'ÉCHELLE / MODE ═════════════════════ */
function fit() {
  const w = stageEl.clientWidth, hh = stageEl.clientHeight;
  if (!w || !hh) return;
  const dbl = S.view !== 'single';                       // 2 pages par défaut, même sur téléphone en portrait (la loupe sert à lire)
  S.scale = dbl
    ? Math.min(w * .95 / (2 * PW + 2 * 40), hh * .93 / (PH + 2 * 14), 1.45)
    : Math.min(w * .97 / (PW + 2 * 40), hh * .95 / (PH + 2 * 14), 1.5);
  S.zf = Math.max(1.5, Math.min(3, (w * .94 / PW) / S.scale));      // agrandissement de la loupe : une page remplit la largeur
  if (S.zoom !== 1) S.zoom = S.zf;
  document.body.classList.toggle('is-single', !dbl);
  bookPos.classList.toggle('single', !dbl);
  const m = dbl ? 'double' : 'single';
  if (m !== S.mode) {
    S.mode = m;
    if (S.zoom !== 1) { S.zoom = 1; setZoom(false); }
    if (S.book && S.all.length) rebuild(S.focus);
  }
  applyTransform(true);
}
function clampPan() {
  const sc = S.scale * S.zoom, w = stageEl.clientWidth, hh = stageEl.clientHeight;
  const mx = Math.max(0, (S.bw * sc - w) / 2 + 30), my = Math.max(0, (S.bh * sc - hh) / 2 + 30);
  S.panX = Math.max(-mx, Math.min(mx, S.panX)); S.panY = Math.max(-my, Math.min(my, S.panY));
  if (S.zoom === 1) { S.panX = 0; S.panY = 0; }
}
function setZoom(on) {
  S.zoom = on ? S.zf : 1; S.panX = 0; S.panY = 0;
  if (on && S.mode === 'double' && bookPos.dataset.s === 'mid') S.panX = -(PW / 2) * S.scale * S.zoom;   // la loupe cadre la page de droite ; on glisse pour voir celle de gauche
  document.body.classList.toggle('zoomed', on);
  const b = $('#btn-zoom'); if (b) { b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); b.title = on ? 'Dézoomer' : 'Zoomer'; }
  applyTransform(false);
}
function setView(v) {
  S.view = v; try { localStorage.setItem('livres:view', v); } catch (e) { /* ignoré */ }
  const b = $('#btn-view'); if (b) b.dataset.v = v;
  fit();
}
function rebuild(focus) {
  selectFaces(); buildLeaves(); S.pos = 0;
  setPos(focus ? posOf(focus) : 0, true);
}

/* ═════════════════════ LIVRES : OUVERTURE / BASCULE ═════════════════════ */
function setLoading(on, msg, error) {
  loadingEl.classList.toggle('on', !!on);
  loadingEl.classList.toggle('error', !!error);
  if (msg != null) loadingMsg.textContent = msg;
}
function showError(err) {
  console.error(err);
  setLoading(true, `Impossible de charger le contenu : ${err.message || err}. Si tu ouvres index.html directement depuis un dossier, lance plutôt un petit serveur local (voir README : python3 -m http.server).`, true);
}
function markActive() {
  switcherEl.querySelectorAll('.pill').forEach(p => p.classList.toggle('active', p.dataset.id === S.book.id));
  const a = switcherEl.querySelector('.pill.active');
  if (a && a.scrollIntoView) a.scrollIntoView({ inline: 'center', block: 'nearest' });
}

async function openBook(id, target = {}) {
  if (S.busy) return;
  const book = S.lib.find(b => b.id === id) || S.lib[0];
  if (S.book === book) { if (target.where !== undefined) setPos(posFromWhere(target.where)); return; }
  S.busy = true;
  stageEl.classList.add('swapping');
  if (S.book) await sleep(330);
  setLoading(true, `Mise en page de « ${book.title} »…`);
  S.book = book;
  const theme = effTheme(book);
  document.body.dataset.theme = theme;
  mHost.dataset.theme = theme;
  bookEl.dataset.theme = theme;
  markTheme();
  document.title = `${book.title} — Bibliothèque`;
  try { await prepare(book); }
  catch (err) { S.busy = false; showError(err); return; }
  S.all = book._faces;
  rebuild(null);
  if (target.where) setPos(posFromWhere(target.where), true);
  markActive();
  setLoading(false);
  requestAnimationFrame(() => requestAnimationFrame(() => stageEl.classList.remove('swapping')));
  S.busy = false;
}

/* si une police arrive après la pagination, on re-pagine et on reconstruit si besoin */
let fontTimer;
async function refreshPagination() {
  if (!S.book || S.busy || !S.all.length) return;
  const old = S.all, sig = signature(old), keep = S.focus;
  const fresh = buildFaces(S.book);
  if (signature(fresh) === sig) return;
  S.book._faces = fresh; S.all = fresh;
  const f = (keep && keep.num && fresh.find(x => x.num === keep.num)) || fresh.find(x => keep && x.type === keep.type) || null;
  rebuild(f);
}

/* ═════════════════════ THÈMES (indépendants du livre) ═════════════════════ */
const effTheme = b => (S.theme && S.themes.some(x => x.id === S.theme) ? S.theme : (b && b.theme)) || 'grimoire';
function markTheme() {
  const cur = S.book ? effTheme(S.book) : '', auto = !S.theme;
  $$('#theme-menu [data-theme-id]').forEach(b => {
    const id = b.dataset.themeId;
    b.classList.toggle('active', id === 'auto' ? auto : (!auto && id === cur));
  });
  const lab = $('#theme-label'); if (lab) { const t = S.themes.find(x => x.id === cur); lab.textContent = t ? t.name : 'Thème'; }
  const sw = $('#theme-sw'); if (sw) { const t = S.themes.find(x => x.id === cur); sw.style.background = t ? t.swatch : '#999'; }
}
async function setTheme(id) {                       // id = 'auto' → thème propre à chaque livre
  S.theme = id === 'auto' ? null : id;
  try { S.theme ? localStorage.setItem('livres:theme', S.theme) : localStorage.removeItem('livres:theme'); } catch (e) { /* ignoré */ }
  if (!S.book) return;
  const th = effTheme(S.book);
  document.body.dataset.theme = th; mHost.dataset.theme = th; bookEl.dataset.theme = th;
  markTheme();
  buildShelf();
  await primeFonts();
  S.book._faces = buildFaces(S.book); S.all = S.book._faces;       // la mise en page dépend des polices du thème
  rebuild(S.focus && S.all.find(f => f.num && f.num === S.focus.num) || S.all.find(f => S.focus && f.type === S.focus.type) || null);
  clearTimeout(fontTimer); fontTimer = setTimeout(refreshPagination, 500);
}
function buildThemeMenu() {
  const m = $('#theme-menu'); if (!m) return;
  m.innerHTML = '';
  const add = (id, name, desc, sw) => {
    const b = h('button', ''); b.type = 'button'; b.dataset.themeId = id;
    b.innerHTML = `<span class="tm-row"><i style="background:${sw}"></i><b>${esc(name)}</b></span><small>${esc(desc)}</small>`;
    m.appendChild(b);
  };
  add('auto', 'Thème du livre', 'Chaque livre garde son propre thème.', 'conic-gradient(#7a1f2e,#8a5a34,#2f6244,#c8996a,#e8833a,#7a1f2e)');
  S.themes.forEach(t => add(t.id, t.name, t.desc || '', t.swatch || '#999'));
  m.addEventListener('click', e => { const b = e.target.closest('[data-theme-id]'); if (!b) return; m.hidden = true; $('#btn-theme').setAttribute('aria-expanded', 'false'); setTheme(b.dataset.themeId); });
}

/* ═════════════════════ SÉLECTEUR & ÉTAGÈRE ═════════════════════ */
function buildSwitcher() {
  switcherEl.innerHTML = '';
  S.lib.forEach(b => {
    const p = h('button', 'pill'); p.type = 'button'; p.dataset.id = b.id; p.title = b.title;
    p.style.setProperty('--sw', b.accent || '#ccc');
    p.innerHTML = `<i></i><span>${esc(b.short || b.title)}</span>`;
    p.addEventListener('click', () => openBook(b.id, { where: undefined }));
    switcherEl.appendChild(p);
  });
}
function buildShelf() {
  shelfGrid.innerHTML = '';
  S.lib.forEach(b => {
    const card = h('button', 'shelf-card'); card.type = 'button';
    const mini = h('div', 'mini'); mini.dataset.theme = effTheme(b);
    const cv = h('div', 'face cover front' + (b.cover && b.cover.fullBleed ? ' bleed' : ''));
    cv.innerHTML = coverHTML(b) + '<div class="hinge"></div>'; applyTex(cv, b, false);
    mini.appendChild(cv); card.appendChild(mini);
    card.insertAdjacentHTML('beforeend', `<span class="sc-t">${esc(b.title)}</span><span class="sc-s">${esc(b.genre || b.subtitle || '')}</span>`);
    card.addEventListener('click', () => { closeShelf(); openBook(b.id); });
    shelfGrid.appendChild(card);
  });
}
/* à l'ouverture de l'étagère, le body perd son thème : sinon ses règles « [data-theme=x] .cover » s'ajouteraient
   à celles de chaque miniature et les couvertures prendraient toutes le style du livre en cours */
const openShelf = () => { shelfEl.hidden = false; document.body.dataset.theme = ''; const c = $('.shelf-card', shelfEl); if (c) c.focus(); };
const closeShelf = () => { shelfEl.hidden = true; if (S.book) document.body.dataset.theme = effTheme(S.book); };

/* ═════════════════════ ÉVÉNEMENTS ═════════════════════ */
function bind() {
  $('#btn-next').addEventListener('click', next);
  $('#btn-prev').addEventListener('click', prev);
  $('#edge-next').addEventListener('click', next);
  $('#edge-prev').addEventListener('click', prev);
  $('#btn-first').addEventListener('click', () => setPos(0));
  $('#btn-last').addEventListener('click', () => setPos(maxPos()));
  $('#btn-toc').addEventListener('click', () => { const f = S.F.find(x => x.type === 'toc'); if (f) goFace(f); });
  $('#btn-shelf').addEventListener('click', openShelf);
  $('#shelf-close').addEventListener('click', closeShelf);
  shelfEl.addEventListener('click', e => { if (e.target === shelfEl) closeShelf(); });
  slider.addEventListener('input', () => setPos(+slider.value));
  $('#btn-toc2').addEventListener('click', () => $('#btn-toc').click());
  $('#btn-zoom').addEventListener('click', () => setZoom(S.zoom === 1));
  $('#btn-view').addEventListener('click', () => {
    const dbl = S.mode === 'double';
    setView(dbl ? 'single' : 'double');
  });
  const tb = $('#btn-theme'), tm = $('#theme-menu');
  tb.addEventListener('click', e => { e.stopPropagation(); const ex = $('#export-menu'); if (ex) ex.hidden = true; tm.hidden = !tm.hidden; tb.setAttribute('aria-expanded', String(!tm.hidden)); });
  document.addEventListener('click', e => { if (!e.target.closest('#theme-menu')) { tm.hidden = true; tb.setAttribute('aria-expanded', 'false'); } });

  window.addEventListener('keydown', e => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (!shelfEl.hidden) { if (e.key === 'Escape') closeShelf(); return; }
    const onRange = e.target === slider;
    switch (e.key) {
      case 'ArrowRight': if (!onRange) { next(); e.preventDefault(); } break;
      case 'ArrowLeft':  if (!onRange) { prev(); e.preventDefault(); } break;
      case 'PageDown': case ' ': if (e.target.tagName !== 'BUTTON') { next(); e.preventDefault(); } break;
      case 'PageUp': prev(); e.preventDefault(); break;
      case 'Home': setPos(0); e.preventDefault(); break;
      case 'End': setPos(maxPos()); e.preventDefault(); break;
      case 't': case 'T': $('#btn-toc').click(); break;
      case 'b': case 'B': openShelf(); break;
      case '+': case '=': case 'z': case 'Z': setZoom(S.zoom === 1); break;
      case '-': if (S.zoom !== 1) setZoom(false); break;
      case 'Escape': if (S.zoom !== 1) setZoom(false); break;
    }
  });

  /* glisser (souris/doigt) : tourner la page, ou déplacer le livre quand la loupe est active */
  let drag = null;
  stageEl.addEventListener('pointerdown', e => {
    if (e.target.closest('button, a, input')) { drag = null; return; }
    drag = { x: e.clientX, y: e.clientY, t: performance.now(), px: S.panX, py: S.panY, moved: false };
  });
  stageEl.addEventListener('pointermove', e => {
    if (!drag || S.zoom === 1) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    if (!drag.moved) { drag.moved = true; bookPos.classList.add('panning'); try { stageEl.setPointerCapture(e.pointerId); } catch (x) { /* ignoré */ } }
    S.panX = drag.px + dx; S.panY = drag.py + dy; applyTransform(false);
  });
  stageEl.addEventListener('pointerup', e => {
    if (!drag) return;
    const d = drag; drag = null; bookPos.classList.remove('panning');
    const dx = e.clientX - d.x, dy = e.clientY - d.y, dt = performance.now() - d.t;
    if (S.zoom !== 1) return;                                    // loupe : on déplace, on ne tourne pas
    if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.4) { dx < 0 ? next() : prev(); return; }
    if (Math.hypot(dx, dy) < 10 && dt < 550 && e.target.closest('#book-pos') && !e.target.closest('button')) tapTurn(e);
  });
  stageEl.addEventListener('pointercancel', () => { drag = null; bookPos.classList.remove('panning'); });
  stageEl.addEventListener('wheel', e => {
    if (S.zoom === 1) return;
    e.preventDefault(); S.panX -= e.deltaX; S.panY -= e.deltaY; bookPos.classList.add('panning'); applyTransform(false);
    clearTimeout(bind._w); bind._w = setTimeout(() => bookPos.classList.remove('panning'), 120);
  }, { passive: false });

  window.addEventListener('resize', () => { clearTimeout(bind._r); bind._r = setTimeout(fit, 80); });
  if (window.ResizeObserver) new ResizeObserver(() => { clearTimeout(bind._r); bind._r = setTimeout(fit, 60); }).observe(stageEl);
  window.addEventListener('hashchange', () => {
    const { id, where } = parseHash();
    if (!id || !S.lib.some(b => b.id === id)) return;
    if (S.book && id === S.book.id) setPos(posFromWhere(where));
    else openBook(id, { where });
  });
  if (document.fonts && document.fonts.addEventListener)
    document.fonts.addEventListener('loadingdone', () => { clearTimeout(fontTimer); fontTimer = setTimeout(refreshPagination, 400); });
}
function tapTurn(e) {
  const L = S.leaves.length;
  if (S.mode === 'double') {
    if (S.pos === 0) return next();
    if (S.pos === L) return prev();
    const r = bookPos.getBoundingClientRect();
    return e.clientX < r.left + r.width / 2 ? prev() : next();
  }
  const r = bookPos.getBoundingClientRect();
  return (e.clientX - r.left) / r.width < .3 ? prev() : next();
}

/* ═════════════════════ DÉMARRAGE ═════════════════════ */
async function init() {
  setLoading(true, 'Chargement de la bibliothèque…');
  try {
    const lib = await getJSON(BASE + 'library.json');
    const ids = lib.books || [];
    const rs = await Promise.allSettled(ids.map(id => getJSON(`${BASE}${id}/book.json`)));
    S.lib = rs.map((r, i) => {
      if (r.status !== 'fulfilled') { console.warn('Livre ignoré :', ids[i], r.reason); return null; }
      const b = r.value;
      b.id = ids[i]; b.dir = `${BASE}${ids[i]}/`; b.chapters = b.chapters || [];
      return b;
    }).filter(Boolean);
    if (!S.lib.length) throw new Error('aucun livre trouvé dans content/library.json');
  } catch (err) { showError(err); return; }

  document.body.classList.toggle('solo', S.lib.length < 2);
  document.body.classList.toggle('book-only', !!BUNDLE && S.lib.length < 2);   // livre exporté seul : aucun menu, juste le livre   // un seul livre : pas de bibliothèque à ouvrir
  try { const th = await getJSON(BASE + 'themes.json'); S.themes = th.themes || []; } catch (e) { S.themes = []; }
  try { const v = localStorage.getItem('livres:view'); if (v === 'single' || v === 'double') S.view = v; } catch (e) { /* ignoré */ }
  try { const v = BUNDLE ? null : localStorage.getItem('livres:theme'); if (v && S.themes.some(x => x.id === v)) S.theme = v; } catch (e) { /* ignoré */ }
  document.body.classList.toggle('no-themes', !S.themes.length);
  buildThemeMenu(); buildSwitcher(); buildShelf(); bind(); fit();
  const hs = parseHash();
  let last = null; try { last = localStorage.getItem('livres:last'); } catch (e) { /* ignoré */ }
  const id = S.lib.some(b => b.id === hs.id) ? hs.id : (S.lib.some(b => b.id === last) ? last : S.lib[0].id);
  await openBook(id, { where: hs.id === id ? hs.where : undefined });
}
Object.assign(window.LivreApp, { build: BUILD, state: S, makeFace, setLoading, effTheme });
window.LivreApp.ready = init();

})();
