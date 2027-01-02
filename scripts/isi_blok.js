/*
 * HTML klasik -> blok editor, dipakai `cek-blok --ubah` (dipanggil scripts/isi-blok).
 * Masukan (stdin): {"wadah": true|false, "isi": {"<id>": "<post_content>"}}; keluaran: {"<id>": {"isi": "..."} | {"gagal": "..."}}.
 * Yang tidak punya padanan blok setia (tabel Bootstrap, iframe, div berisi teks langsung) jadi blok HTML
 * sendiri, bukan satu halaman penuh. Teks, tautan, gambar & kelas dibandingkan; berbeda = gagal, isi lama dipakai.
 */
const fs = require('fs');

module.exports = ({ blocks, modul, periksa }) => {
  const { autop } = modul('@wordpress/autop');
  const buat = blocks.createBlock;
  const BARIS = new Set(['A', 'ABBR', 'B', 'BR', 'CITE', 'CODE', 'DEL', 'EM', 'I', 'INS', 'KBD', 'MARK', 'Q', 'S', 'SMALL', 'SPAN', 'STRONG', 'SUB', 'SUP', 'TIME', 'U', 'WBR']);
  const WADAH = new Set(['DIV', 'SECTION', 'ARTICLE', 'ASIDE', 'HEADER', 'FOOTER', 'MAIN']);
  // <p> kosong = sisa wpautop di dalam figure/div.
  const kosong = (n) => n.nodeType === 8 || (n.nodeType === 3 && !n.data.trim()) || (n.nodeName === 'P' && !n.attributes.length && !n.childNodes.length);
  const isiNode = (n) => [...n.childNodes].filter((c) => !kosong(c));
  const baris = (n) => n.nodeType === 3 || (BARIS.has(n.nodeName) && ![...n.querySelectorAll('*')].some((c) => !BARIS.has(c.nodeName)));
  const semuaBaris = (n) => isiNode(n).every(baris);
  // Lewat parser: sejak block-library 11 isi blok HTML dibaca dari innerContent, bukan atribut.
  const html = (n) => blocks.parse(`<!-- wp:html -->\n${n.outerHTML}\n<!-- /wp:html -->`)[0];
  // null = ada atribut yang akan hilang bila dijadikan blok.
  const atribut = (n, rata, boleh = []) => {
    const a = {};
    for (const { name, value } of n.attributes) {
      if (name === 'class') {
        const k = value.split(/\s+/).filter((c) => c && !/^wp-block-/.test(c)).join(' ');
        if (k) a.className = k;
      } else if (name === 'id') a.anchor = value;
      else if (name === 'style' && rata && /^\s*text-align:\s*(left|center|right);?\s*$/.test(value)) a[rata] = RegExp.$1;
      else if (!boleh.includes(name)) return null;
    }
    return a;
  };

  const gambar = (n) => {
    const fig = n.nodeName === 'FIGURE' ? n : null;
    const a = fig ? atribut(fig) : {};
    let anak = fig ? isiNode(fig) : [n];
    const cap = anak.find((c) => c.nodeName === 'FIGCAPTION');
    anak = anak.filter((c) => c !== cap);
    if (!a || anak.length !== 1 || (cap && !semuaBaris(cap))) return null;
    let img = anak[0];
    if (img.nodeName === 'A') {
      const t = img;
      if (isiNode(t).length !== 1 || [...t.attributes].some((x) => !['href', 'target', 'rel'].includes(x.name))) return null;
      img = isiNode(t)[0];
      Object.assign(a, { href: t.getAttribute('href'), linkDestination: 'custom' });
      if (t.target) a.linkTarget = t.target;
      if (t.rel) a.rel = t.rel;
    }
    if (img.nodeName !== 'IMG') return null;
    for (const { name } of img.attributes) {
      if (!['src', 'alt', 'class', 'width', 'height', 'loading', 'decoding', 'srcset', 'sizes', 'title'].includes(name)) return null;
    }
    for (const k of img.classList) {
      const m = /^wp-image-(\d+)$/.exec(k);
      if (m) a.id = +m[1];
      else if (/^align(left|right|center)$/.test(k)) a.align = k.slice(5);
      else if (!/^(size-|attachment-|img-fluid$|alignnone$)/.test(k)) return null;
    }
    Object.assign(a, { url: img.getAttribute('src'), alt: img.alt });
    if (img.title) a.title = img.title;
    if (cap) a.caption = cap.innerHTML.trim();
    return buat('core/image', a);
  };

  const daftar = (n) => {
    const a = atribut(n);
    if (!a) return null;
    const butir = [];
    for (const li of isiNode(n)) {
      const b = li.nodeName === 'LI' && atribut(li);
      if (!b) return null;
      const sub = isiNode(li).filter((c) => /^[UO]L$/.test(c.nodeName));
      const teks = isiNode(li).filter((c) => !sub.includes(c));
      // Sub-daftar harus di akhir butir: blok selalu menaruhnya sesudah teks.
      if (!teks.every(baris) || sub.some((s) => s.compareDocumentPosition(teks[teks.length - 1] || s) & 4)) return null;
      const dalam = sub.map(daftar);
      if (dalam.includes(null)) return null;
      const salin = li.cloneNode(true);
      [...salin.children].filter((c) => /^[UO]L$/.test(c.nodeName)).forEach((c) => c.remove());
      butir.push(buat('core/list-item', { ...b, content: salin.innerHTML.trim() }, dalam));
    }
    return buat('core/list', { ...a, ordered: n.nodeName === 'OL' }, butir);
  };

  const tabel = (n) => {
    if (n.attributes.length || [...n.children].some((c) => !['THEAD', 'TBODY', 'TFOOT'].includes(c.nodeName) || c.attributes.length)) return null;
    const a = { hasFixedLayout: false, head: [], body: [], foot: [] };
    for (const bag of n.children) {
      for (const tr of bag.children) {
        const cells = [];
        for (const c of tr.children) {
          if (tr.attributes.length || [...c.attributes].some((x) => !['colspan', 'rowspan', 'scope'].includes(x.name)) || !semuaBaris(c)) return null;
          const sel = { content: c.innerHTML.trim(), tag: c.nodeName.toLowerCase() };
          for (const x of c.attributes) sel[x.name] = x.value;
          cells.push(sel);
        }
        a[{ THEAD: 'head', TBODY: 'body', TFOOT: 'foot' }[bag.nodeName]].push({ cells });
      }
    }
    return buat('core/table', a);
  };

  const ubahNode = (n, wadah) => {
    const t = n.nodeName;
    const anak = isiNode(n);
    if (t === 'P') {
      if (!anak.length) return [];
      if (!n.attributes.length && anak.length === 1 && anak[0].nodeName === 'IFRAME') return [html(anak[0])];
      const teks = n.innerHTML.trim();
      if (!n.attributes.length && /^\[[a-z][\w-]*(\s[^\]]*)?\]$/i.test(teks)) return [buat('core/shortcode', { text: n.textContent.trim() })];
      if (!n.attributes.length && anak.length === 1 && (anak[0].nodeName === 'IMG' || (anak[0].nodeName === 'A' && anak[0].querySelector('img')))) {
        return [(anak[0].nodeName === 'IMG' ? gambar(anak[0]) : gambar({ nodeName: 'FIGURE', attributes: [], childNodes: [anak[0]] })) || html(n)];
      }
      const a = atribut(n, 'align');
      return [a && semuaBaris(n) ? buat('core/paragraph', { ...a, content: teks }) : html(n)];
    }
    if (/^H[1-6]$/.test(t)) {
      const a = atribut(n, 'textAlign');
      return [a && semuaBaris(n) ? buat('core/heading', { ...a, level: +t[1], content: n.innerHTML.trim() }) : html(n)];
    }
    if (t === 'UL' || t === 'OL') return [daftar(n) || html(n)];
    if (t === 'FIGURE' || t === 'IMG') return [gambar(n) || html(n)];
    if (t === 'TABLE') return [tabel(n) || html(n)];
    if (t === 'HR' && !n.attributes.length) return [buat('core/separator')];
    if (t === 'BLOCKQUOTE') {
      const a = atribut(n);
      return [a && !anak.some(baris) && anak.every((c) => c.nodeName !== 'CITE') ? buat('core/quote', a, deret(n, wadah)) : html(n)];
    }
    if (t === 'DETAILS' && anak[0] && anak[0].nodeName === 'SUMMARY' && !anak[0].attributes.length && !anak.slice(1).some(baris)) {
      const a = atribut(n, null, ['open']);
      if (a) {
        const sisa = n.cloneNode(true);
        sisa.querySelector('summary').remove();
        return [buat('core/details', { ...a, showContent: n.hasAttribute('open'), summary: anak[0].innerHTML.trim() }, deret(sisa, wadah))];
      }
    }
    if (WADAH.has(t) && anak.length && !anak.some(baris)) {
      const a = atribut(n);
      if (a && !Object.keys(a).length && /^(DIV|SECTION)$/.test(t)) return deret(n, wadah);
      if (a && wadah) return [buat('core/group', { ...a, tagName: t.toLowerCase() }, deret(n, wadah))];
    }
    return [html(n)];
  };

  // Anak-anak sebuah simpul; teks/inline yang berdiri sendiri dikumpulkan jadi satu paragraf.
  const deret = (induk, wadah) => {
    const hasil = [];
    let kumpul = '';
    const tutup = () => {
      const teks = kumpul.trim();
      kumpul = '';
      if (!teks) return;
      hasil.push(/^\[[^\]]+\]$/.test(teks) ? buat('core/shortcode', { text: teks }) : buat('core/paragraph', { content: teks }));
    };
    for (const n of induk.childNodes) {
      if (n.nodeType === 8) continue;
      if (n.nodeType === 3) kumpul += n.data.replace(/&/g, '&amp;').replace(/</g, '&lt;');
      else if (baris(n)) kumpul += n.outerHTML;
      else { tutup(); hasil.push(...ubahNode(n, wadah)); }
    }
    tutup();
    return hasil;
  };

  const urai = (h) => { const d = document.createElement('div'); d.innerHTML = h; return d; };
  // Ikon kosong (<i class="bi ..."></i>) kehilangan tag penutup di RichText; word joiner (tak terlihat) menjaganya.
  const isiIkon = (d) => {
    d.querySelectorAll('i,span').forEach((n) => { if (!n.childNodes.length && n.attributes.length) n.textContent = '\u2060'; });
    return d;
  };
  const sidik = (h) => {
    const d = urai(h);
    const kelas = [...d.querySelectorAll('[class]')].filter((n) => n.nodeName !== 'IMG').flatMap((n) => [...n.classList]).filter((k) => !/^(wp-|has-|is-|size-|align)/.test(k));
    return JSON.stringify([
      d.textContent.replace(/[\s\u2060]+/g, ''),
      [...d.querySelectorAll('a')].map((n) => n.getAttribute('href')),
      [...d.querySelectorAll('img,iframe,video,source')].map((n) => n.getAttribute('src')),
      [...d.querySelectorAll('[id]')].map((n) => n.id),
      kelas.sort(),
    ]);
  };

  const ubah = (isi, wadah) => {
    const adaBlok = /<!-- wp:/.test(isi);
    const hasil = [];
    for (const b of blocks.parse(isi)) {
      if (b.name !== 'core/freeform' && !(b.name === 'core/missing' && !b.attributes.originalName)) { hasil.push(b); continue; }
      // WordPress hanya menjalankan wpautop pada isi tanpa blok; di sini disamakan.
      const mentah = (b.attributes.content || b.attributes.originalContent || '').replace(/<!--\s*\/?velocity-[\w:-]+\s*-->/g, '');
      hasil.push(...deret(isiIkon(urai(adaBlok ? mentah : autop(mentah))), wadah));
    }
    const baru = blocks.serialize(hasil);
    const masalah = [];
    periksa(blocks.parse(baru), '', masalah);
    if (masalah.length) return { gagal: masalah[0] };
    const lama = adaBlok ? isi : autop(isi);
    const [x, y] = [JSON.parse(sidik(lama)), JSON.parse(sidik(baru))];
    const beda = ['teks', 'tautan', 'gambar', 'id', 'kelas'].filter((_, i) => JSON.stringify(x[i]) !== JSON.stringify(y[i]));
    if (beda.length) return { gagal: `berubah: ${beda.join(', ')}` };
    return { isi: baru };
  };

  const d = JSON.parse(fs.readFileSync(0, 'utf8'));
  const keluar = {};
  for (const [id, isi] of Object.entries(d.isi)) {
    try { keluar[id] = ubah(isi, d.wadah); } catch (e) { keluar[id] = { gagal: String(e.message).slice(0, 200) }; }
  }
  return JSON.stringify(keluar);
};
