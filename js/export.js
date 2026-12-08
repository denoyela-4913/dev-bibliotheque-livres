/* ════════════════════════════════════════════════════════════
   export.js — export du livre en cours, depuis le site

   • PDF : une page par face (couverture, gardes, sommaire cliquable, pages, dos),
           via la fenêtre d'impression du navigateur (« Enregistrer au format PDF »)
   • HTML autonome : un seul fichier .html (textes, images, CSS, JS embarqués),
           qui s'ouvre par double-clic, hors ligne, sans serveur
   • ?print=1 dans l'URL : prépare la vue d'impression (utilisé par tools/export.py --pdf)
   ════════════════════════════════════════════════════════════ */
(() => {
'use strict';
const A = window.LivreApp;
if (!A) return;
const $ = (s, r = document) => r.querySelector(s);
const sleep = ms => new Promise(r => setTimeout(r, ms));

const MIME = { svg: 'image/svg+xml', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', gif: 'image/gif', avif: 'image/avif' };
const ext = p => (p.split('?')[0].split('.').pop() || '').toLowerCase();
const isImage = p => ext(p) in MIME && !/\.sheet\.svg$/i.test(p);      // les pages à mise en page conservée (*.sheet.svg) sont du texte, pas des images
const isRel = p => typeof p === 'string' && p && !/^(https?:|data:|blob:|\/)/.test(p);

/* ───────── lecture d'un fichier du site (ou du bundle si on est déjà en mode autonome) ───────── */
async function readFile(path) {
  const B = A.bundle;
  if (B && typeof B.files[path] === 'string') return B.files[path];
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path} → HTTP ${r.status}`);
  if (!isImage(path)) return r.text();
  const blob = new Blob([await r.blob()], { type: MIME[ext(path)] });
  return new Promise((ok, ko) => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.onerror = ko; fr.readAsDataURL(blob); });
}

/* ───────── rassemble tout ce qu'il faut pour les livres demandés ───────── */
async function collect(ids) {
  const files = { 'content/library.json': JSON.stringify({ books: ids }), 'content/themes.json': JSON.stringify({ themes: A.state.themes }) };
  const missing = [];
  const add = async p => {
    if (p in files) return files[p];
    try { files[p] = await readFile(p); return files[p]; }
    catch (e) { console.warn('export : fichier ignoré', p, e.message); missing.push(p); return null; }
  };
  for (const id of ids) {
    const meta = A.state.lib.find(b => b.id === id);
    if (!meta) continue;
    const dir = meta.dir;
    let raw = await add(dir + 'book.json');
    if (raw == null) continue;
    const bk = JSON.parse(raw);
    if (bk.theme !== A.effTheme(meta)) {                        // le thème choisi dans le site est celui de l'export
      bk.theme = A.effTheme(meta);
      raw = files[dir + 'book.json'] = JSON.stringify(bk, null, 2);
    }
    const refs = new Set();
    const addRef = p => { if (isRel(p)) refs.add(p); };
    addRef(bk.cover && bk.cover.image); addRef(bk.back && bk.back.image); addRef(bk.cover && bk.cover.texture); addRef(bk.cover && bk.cover.textureBack);
    for (const ch of bk.chapters || []) {
      addRef(ch.image); addRef(ch.file);
      for (const f of ch.sheets || []) addRef(f);                // pages à mise en page conservée (SVG)
    }
    /* filet de sécurité : tout chemin relatif « dossier/fichier.ext » cité n'importe où dans book.json est embarqué,
       même sous une clé que cette version ne connaît pas */
    (function walk(v) {
      if (typeof v === 'string') { if (/^[\w.-]+(\/[\w.-]+)+\.\w{2,5}$/.test(v)) addRef(v); }
      else if (Array.isArray(v)) v.forEach(walk);
      else if (v && typeof v === 'object') Object.values(v).forEach(walk);
    })(bk);
    const inMd = new Set();                                    // images appelées depuis un .md ou un texte en ligne
    const scan = md => { for (const m of String(md || '').matchAll(/!\[[^\]]*\]\(([^)\s]+)/g)) if (isRel(m[1])) inMd.add(m[1]); };
    for (const ch of bk.chapters || []) if (ch.text != null) scan(ch.text);
    for (const p of refs) {
      const txt = await add(dir + p);
      if (txt != null && !isImage(p)) { scan(txt); if (/\.svg$/i.test(p)) for (const m of String(txt).matchAll(/\bhref="([^"#]+)"/g)) if (isRel(m[1])) inMd.add(m[1].replace(/^\.?\//, '')); }
    }
    for (const p of inMd) await add(dir + p);
  }
  for (const th of A.state.themes || []) for (const k of ['coverTexture', 'coverTextureBack']) if (th[k] && isRel(th[k])) await add('content/' + th[k]);
  return { files, missing };
}

/* ───────── page HTML autonome ───────── */
async function buildHTML(ids, title) {
  let src = A.pristine;
  const need = new Set();
  for (const m of src.matchAll(/<link\s+rel="stylesheet"\s+href="(?!https?:|\/\/)([^"]+)"\s*>/g)) need.add(m[1]);
  for (const m of src.matchAll(/<script\s+src="(?!https?:|\/\/)([^"]+)"[^>]*><\/script>/g)) need.add(m[1]);
  const code = {};
  for (const u of need) code[u] = await (await fetch(u)).text();
  src = src
    .replace(/<link\s+rel="stylesheet"\s+href="(?!https?:|\/\/)([^"]+)"\s*>/g, (m, u) => `<style data-src="${u}">\n${code[u]}\n</style>`)
    .replace(/<script\s+src="(?!https?:|\/\/)([^"]+)"[^>]*><\/script>/g, (m, u) => `<script data-src="${u}">\n${code[u].replace(/<\/script/gi, '<\\/script')}\n</script>`);
  src = src.replace(/<script type="application\/json" id="bundle">[\s\S]*?<\/script>\s*/, '');

  const { files, missing } = await collect(ids);
  const json = JSON.stringify({ files }).replace(/</g, '\\u003c');
  const at = src.indexOf('<script');
  if (at < 0) throw new Error('structure de page inattendue');
  src = src.slice(0, at) + `<script type="application/json" id="bundle">${json}</script>\n` + src.slice(at);
  if (title) src = src.replace(/<title>[\s\S]*?<\/title>/, `<title>${title.replace(/[<&]/g, c => ({ '<': '&lt;', '&': '&amp;' }[c]))}</title>`);
  return { html: src, missing };
}

/* Dans l'artefact hébergé (cadre sandboxé), <a download> et window.print sont bloqués : on passe par la capacité « downloads » de l'hôte.
   Hors artefact (site local, GitHub Pages, fichier HTML exporté), le téléchargement classique fonctionne. */
const IN_HOST = typeof window.claude === 'object' && window.claude && typeof window.claude.use === 'function';
async function download(name, text, type) {
  if (IN_HOST) {
    let dl = null;
    try { dl = await window.claude.use('downloads'); } catch (e) { /* ignoré */ }
    if (dl && dl.save) {
      try { await dl.save({ filename: name, data: new Blob([text], { type }) }); return; } catch (e1) {
        try { await dl.save({ filename: name, data: text }); return; } catch (e2) { console.warn('downloads.save', e1, e2); throw new Error("l'hôte a refusé ou annulé le téléchargement"); }
      }
    }
  }
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement('a');
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
function toast(html, ms = 9000) {                       // alert() est bloqué dans l'artefact : message intégré à la page
  let e = $('#toast');
  if (!e) { e = document.createElement('div'); e.id = 'toast'; e.setAttribute('role', 'status'); document.body.appendChild(e); }
  e.innerHTML = html; e.classList.add('on');
  clearTimeout(toast._t); toast._t = setTimeout(() => e.classList.remove('on'), ms);
  e.onclick = () => e.classList.remove('on');
}

/* ───────── vue d'impression : une face = une page 440 × 640 ───────── */
function removePrintRoot() { const r = $('#print-root'); if (r) r.remove(); }
function buildPrintRoot() {
  const S = A.state;
  if (!S.book || !S.all.length) return null;
  removePrintRoot();
  const root = document.createElement('div');
  root.id = 'print-root'; root.dataset.theme = A.effTheme(S.book);
  S.all.forEach((f, i) => {
    if (f.type === 'blank') return;
    const pg = document.createElement('div');
    pg.className = 'print-page';
    if (f.num) pg.id = 'pp-' + f.num;
    pg.appendChild(A.makeFace(f, i % 2 === 0 ? 'right' : 'left'));   // parité = rectos/versos du livre
    root.appendChild(pg);
  });
  root.querySelectorAll('.toc-row').forEach(btn => {               // sommaire cliquable dans le PDF
    if (!btn.dataset.num) return;
    const a = document.createElement('a');
    a.className = 'pp-link'; a.href = '#pp-' + btn.dataset.num;
    btn.replaceWith(a); a.appendChild(btn);
  });
  document.body.appendChild(root);
  return root;
}
async function printBook() {
  const root = buildPrintRoot();
  if (!root) return;
  await Promise.all([...root.querySelectorAll('img')].map(i => (i.decode ? i.decode().catch(() => {}) : null)));
  window.print();
}
window.addEventListener('beforeprint', () => { if (!$('#print-root')) buildPrintRoot(); });
window.addEventListener('afterprint', () => { if (!PRINT_MODE) removePrintRoot(); });

/* ───────── interface ───────── */
const slug = s => String(s).normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '').toLowerCase() || 'livre';
const BUILD = '2026-12-08c';
async function run(label, job) {
  A.setLoading(true, label);
  try {
    if (A.build !== BUILD) throw new Error("le site mélange d'anciens et de nouveaux fichiers (cache du navigateur). Recharge la page sans cache : Ctrl+Maj+R (Cmd+Maj+R sur Mac), ou lance le site avec ./serve.sh");
    await job();
  } catch (e) { console.error(e); toast('Export impossible : ' + String(e.message || e).replace(/</g, '&lt;')); }
  finally { A.setLoading(false); }
}
const actions = {
  pdf: async () => {
    if (IN_HOST) {                                         // l'impression est bloquée dans le cadre de l'artefact
      toast("<b>Le PDF ne peut pas être créé depuis l'artefact</b> (impression bloquée par le navigateur). Télécharge d'abord le <b>HTML autonome</b> : ouvre-le dans ton navigateur, puis <b>Exporter → PDF</b> (ou Ctrl/Cmd + P).", 14000);
      return;
    }
    return run('Préparation du PDF…', async () => { await sleep(50); A.setLoading(false); await printBook(); });
  },
  html: () => run('Création de la page HTML…', async () => {
    const b = A.state.book;
    const { html, missing } = await buildHTML([b.id], b.title);
    await download(slug(b.id) + '.html', html, 'text/html');
    if (missing.length) toast('Fichiers introuvables, ignorés : ' + missing.join(', '));
    else toast('Fichier envoyé au téléchargement : <b>' + slug(b.id) + '.html</b>', 5000);
  }),
  'html-all': () => run('Création de la bibliothèque HTML…', async () => {
    const { html, missing } = await buildHTML(A.state.lib.map(b => b.id), 'Bibliothèque — livres à feuilleter');
    await download('bibliotheque.html', html, 'text/html');
    if (missing.length) toast('Fichiers introuvables, ignorés : ' + missing.join(', '));
  })
};

const btn = $('#btn-export'), menu = $('#export-menu');
function closeMenu() { if (menu) { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); } }
if (btn && menu) {
  btn.addEventListener('click', e => { e.stopPropagation(); menu.hidden = !menu.hidden; btn.setAttribute('aria-expanded', String(!menu.hidden)); });
  menu.addEventListener('click', e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    closeMenu(); actions[b.dataset.act]();
  });
  document.addEventListener('click', e => { if (!e.target.closest('#export-menu')) closeMenu(); });
  window.addEventListener('keydown', e => { if (e.key === 'Escape') closeMenu(); });
}

/* ───────── ?print=1 : vue d'impression prête (pour tools/export.py --pdf) ───────── */
const PRINT_MODE = /[?&]print=1\b/.test(location.search);
window.BookExport = { buildHTML, collect, buildPrintRoot, printBook, slug };
if (PRINT_MODE) {
  (async () => {
    await A.ready;
    if (document.fonts && document.fonts.ready) await document.fonts.ready;
    await sleep(1200);                                   // laisse la re-pagination après chargement des polices
    const root = buildPrintRoot();
    if (root) await Promise.all([...root.querySelectorAll('img')].map(i => (i.decode ? i.decode().catch(() => {}) : null)));
    document.documentElement.dataset.printReady = root ? String(root.children.length) : '0';
  })();
}
})();
