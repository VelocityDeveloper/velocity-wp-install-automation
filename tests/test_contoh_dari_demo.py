"""Demo Velocity di form klien disalin apa adanya jadi contoh tampilan. python3 tests/test_contoh_dari_demo.py"""
import importlib.machinery
import importlib.util
import sys
import tempfile
from pathlib import Path

SKRIP = Path(__file__).resolve().parent.parent / 'scripts'
sys.path.insert(0, str(SKRIP))
import laravel_proyek as L  # noqa: E402

pemuat = importlib.machinery.SourceFileLoader('laravel_brief', str(SKRIP / 'laravel-brief'))
B = importlib.util.module_from_spec(importlib.util.spec_from_loader('laravel_brief', pemuat))
pemuat.exec_module(B)

URL = 'https://toko.velocitygrafis.com/'
INDEX = b'<html><head></head><body><a href="fitur-1.html">x</a><a href="hilang.html">y</a><img src="foto/a.jpg"><img src="foto/hilang.jpg">' \
        b'<link href="css/s.css"><script src="app.js"></script><a href="https://lain.com/z.html">z</a><a href="../../x.html">u</a></body></html>'
SITUS = {'': INDEX, 'index.html': INDEX, 'fitur-1.html': b'<html><body>fitur</body></html>', 'foto/a.jpg': b'JPG', 'app.js': b"img='foto/b.webp'",
         'css/s.css': b'a{background:url(../foto/c.png)}', 'foto/b.webp': b'WEBP', 'foto/c.png': b'PNG'}


def ambil(url):  # seperti server demo: alamat tidak ada dijawab beranda
    nama = url[len(URL):]
    isi = SITUS.get(nama, INDEX)
    return isi, 'text/html' if isi is INDEX or nama.endswith('.html') else 'application/octet-stream'


with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    L.PROYEK, L.ON_PROGRESS = t / 'proyek', t / 'op'  # jangan sentuh folder asli
    s = 'project-001'
    L.folder(s).mkdir(parents=True)
    pratinjau = {'PREVIEW_HOST': 'lokal', 'PREVIEW_DIR': str(t / 'preview'), 'PREVIEW_URL': 'http://x'}
    L.konfig_preview = lambda: pratinjau
    L.terbitkan_contoh = lambda slug, oleh='': {'ok': True, 'url': 'uji'}
    B.unduh_demo.__defaults__ = (ambil,)
    B.catat_pemakaian = lambda *a: None

    form = {'berkas': 'f', 'waktu': 1, 'situs': []}
    L.referensi_form = lambda slug, p: form
    f = lambda url: form.update(situs=[{'domain': L.REF_RE.match(url).group(1), 'url': url, 'ket': '', 'asal': 'form'}])  # noqa: E731
    p = {'slug': s, 'judul': 'Toko'}
    L.tulis_json(L.folder(s) / 'proyek.json', p)
    for url, ya in ((URL, 1), ('https://velocity.ai.id/preview/toko-1a2b3c/', 1), ('https://velocity.ai.id/', 0), ('https://alibaba.com', 0),
                    ('https://toko10.velocitydeveloper.com/', 0)):
        f(url)
        assert bool(L.demo_form(s, p)) == bool(ya), url
    f(URL)
    assert not L.demo_form(s, {**p, 'referensi_desain': {'abaikan': ['toko.velocitygrafis.com']}})
    assert not L.demo_form(s, {**p, 'referensi_desain': {'diserahkan': True}})

    # Agen palsu: menambah dashboard dan (nakal) mengubah index.html
    def agen(DC, env, kerja, *a):
        (kerja / 'index.html').write_text('RUSAK')
        (kerja / 'dashboard.html').write_text('<html><head></head><body>dash<img src="aset/foto-1.jpg"></body></html>')
        (kerja / 'aset' / 'foto-1.jpg').write_bytes(b'F')
        return {'structured_output': {'nama_aplikasi': 'Toko', 'dashboard_dibuat': True, 'catatan': ['c']}}
    B.agen_contoh = agen
    assert B.jalankan(None, {}, 'm', s, 'contoh', p) == 0
    d = L.folder_contoh(s)
    ada = {str(x.relative_to(d)) for x in d.rglob('*') if x.is_file()}
    assert ada == {'index.html', 'fitur-1.html', 'foto/a.jpg', 'foto/b.webp', 'foto/c.png', 'css/s.css', 'app.js', 'dashboard.html', 'aset/foto-1.jpg'}, ada
    assert (d / 'index.html').read_text().count('foto/a.jpg') == 1 and 'vd-pita' in (d / 'index.html').read_text()
    c = L.baca_json(L.folder(s) / 'contoh.json')
    assert c['demo'] == URL and not (L.folder(s) / 'contoh-demo').exists() and not (L.folder(s) / 'contoh-kerja').exists()

    # Agen gagal: demo tetap jadi contoh. Preview velocity.ai.id: disalin utuh, tombol Setujui lama dibuang, alamat klien dipakai lagi
    kode = t / 'preview' / 'toko-1a2b3c'
    kode.mkdir(parents=True)
    (kode / 'index.html').write_text('<html><body>demo' + '<div id="vd-setuju"><button>Setujui</button></div>\n<script>1</script>\n' + '</body></html>')
    (kode / 'tak-ditautkan.pdf').write_bytes(b'P')
    f('https://velocity.ai.id/preview/toko-1a2b3c/')
    B.agen_contoh = lambda *a: None
    assert B.jalankan(None, {}, 'm', s, 'contoh', p) == 0
    assert (d / 'tak-ditautkan.pdf').is_file() and 'vd-setuju' not in (d / 'index.html').read_text() and not (d / 'dashboard.html').exists()
    assert L.kode_contoh(s) == 'toko-1a2b3c'

    # Form menunjuk preview project ini sendiri: contoh yang ada = demo klien walau contoh.json tak mencatatnya
    c = L.baca_json(L.folder(s) / 'contoh.json')
    c.pop('demo')
    L.tulis_json(L.folder(s) / 'contoh.json', c)
    assert L.contoh_demo(s) == 'https://velocity.ai.id/preview/toko-1a2b3c/' == L.info_contoh(s)['demo']
    f('https://velocity.ai.id/preview/toko-999999/')
    assert not L.contoh_demo(s)

    # Demo tidak bisa disalin -> cara lama
    f('https://velocity.ai.id/preview/tidak-ada/')
    B.buat_contoh = lambda *a: 77
    assert B.jalankan(None, {}, 'm', s, 'contoh', p) == 77 and (d / 'index.html').is_file()
print('ok')
