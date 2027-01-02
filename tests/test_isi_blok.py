"""Konverter HTML klasik -> blok (scripts/isi-blok). python3 tests/test_isi_blok.py"""
import importlib.machinery
import importlib.util
import re
from pathlib import Path

L = importlib.machinery.SourceFileLoader('isi_blok', str(Path(__file__).resolve().parent.parent / 'scripts' / 'isi-blok'))
ib = importlib.util.module_from_spec(importlib.util.spec_from_loader('isi_blok', L))
L.exec_module(ib)

KONTAK = '''<section><h1>Kontak</h1><p>Hubungi <a href="/x/">kami</a> &amp; tim.</p></section>
<!-- velocity-kontak -->
<div class="vk-kartu"><h2>Info</h2><ul class="vk-kontak"><li><i class="bi bi-geo-alt" aria-hidden="true"></i> <span>Jl. A</span></li></ul></div>
<!-- /velocity-kontak -->
<!-- velocity-map -->
<iframe src="https://www.google.com/maps?q=1,2&amp;z=12&amp;output=embed" width="100%" height="380" style="border:0"></iframe>'''
KASUS = {
    'kontak': KONTAK,
    'galeri': '<p>Foto.</p>\n<!-- velocity-gallery -->\n[vdgallery id="3"]',
    'gambar': '<figure class="wp-block-image size-large"><img src="a.jpg" alt="A" class="img-fluid wp-image-7" width="10" height="5" /><figcaption>Cap</figcaption></figure><table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>',
    'polos': 'Baris satu.\n\nBaris dua <strong>tebal</strong>.',
    'daftar': '<ol><li>Satu<ul><li>Anak</li></ul></li><li>Dua</li></ol>',
    'campur': '<!-- wp:paragraph -->\n<p>Ada</p>\n<!-- /wp:paragraph -->\n<p>Baru</p>',
    'asing': '<dl class="k"><dt>A</dt><dd>B</dd></dl>',
}


def blok(isi):
    return re.findall(r'<!-- wp:([\w/-]+)', isi)


h = {k: v.get('isi') or v for k, v in ib.ke_blok({'wadah': True, 'isi': KASUS}).items()}
assert all(isinstance(v, str) for v in h.values()), h
assert blok(h['kontak']) == ['heading', 'paragraph', 'group', 'heading', 'list', 'list-item', 'html'], h['kontak']
assert 'class="wp-block-list vk-kontak"' in h['kontak'] and '</i> <span>Jl. A</span>' in h['kontak'] and 'velocity-' not in h['kontak']
assert blok(h['galeri']) == ['paragraph', 'shortcode'] and '[vdgallery id="3"]' in h['galeri'], h['galeri']
assert blok(h['gambar']) == ['image', 'table'] and '"id":7' in h['gambar'] and 'Cap</figcaption>' in h['gambar'], h['gambar']
assert blok(h['polos']) == ['paragraph', 'paragraph'], h['polos']
assert blok(h['daftar']) == ['list', 'list-item', 'list', 'list-item', 'list-item'], h['daftar']
assert blok(h['campur']) == ['paragraph', 'paragraph'], h['campur']
assert blok(h['asing']) == ['html'], h['asing']
# Tema tanpa theme.json: Grup menambah div dalam yang merusak grid, jadi wadah tetap HTML.
t = ib.ke_blok({'wadah': False, 'isi': {'a': KONTAK}})['a']['isi']
assert blok(t) == ['heading', 'paragraph', 'html', 'html'], t
print('ok')
