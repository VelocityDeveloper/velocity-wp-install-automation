"""Link kolom "website yang ingin dicontoh" di form klien = referensi utama. python3 tests/test_referensi_form.py"""
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import zipfile
from pathlib import Path

SKRIP = Path(__file__).resolve().parent.parent / 'scripts'
sys.path.insert(0, str(SKRIP))
import laravel_proyek as L  # noqa: E402

pemuat = importlib.machinery.SourceFileLoader('laravel_brief', str(SKRIP / 'laravel-brief'))
B = importlib.util.module_from_spec(importlib.util.spec_from_loader('laravel_brief', pemuat))
pemuat.exec_module(B)

BAWAAN = ('(desain bisa mengikuti web lain tapi fitur menyesuaikan. Cek fitur di= http://velocitydeveloper.com/daftar-fitur-toko-online/ . '
          'Setelah web jadi nanti akan ada masa revisi.)')


def form(path, isi):
    baris = ['FORM 3.', 'APAKAH ADA WEBSITE YANG INGIN DICONTOH/ YANG ANDA SUKAI DESAINNYA? JIKA IYA, SEBUTKAN ALAMAT WEBNYA: ' + isi,
             BAWAAN, 'WARNA TEMA WEB: biru', 'Syarat: https://velocitydeveloper.com/syarat-dan-ketentuan/']
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('word/document.xml', ''.join(f'<w:p><w:t>{b}</w:t></w:p>' for b in baris))


with tempfile.TemporaryDirectory() as t:
    L.PROYEK, L.ON_PROGRESS = Path(t, 'proyek'), Path(t, 'op')  # jangan sentuh folder asli
    s, op = 'project-001', L.ON_PROGRESS / 'klien.com'
    L.folder(s).mkdir(parents=True)
    op.mkdir(parents=True)
    f = op / 'FORM ISIAN WEBSITE.docx'
    L.tulis_teks(s, 'catatan.md', 'bayar lewat doku.com, lihat tokolain.com')
    p = {'slug': s, 'onprogress': 'klien.com', 'domain': 'klien.com'}
    url = lambda **r: [x['url'] for x in L.info_referensi(s, {**p, 'referensi_desain': r})['situs']]  # noqa: E731

    assert url() == ['https://doku.com', 'https://tokolain.com']  # tanpa form: seperti dulu
    form(f, '........')
    assert L.referensi_form(s, p)['situs'] == [] and len(url()) == 2  # kolom kosong, link bawaan template tidak ikut
    demo = 'https://velocity.ai.id/preview/toko-1a2b3c/'
    form(f, demo + ' dan ' + demo + 'fitur-1.html')
    assert url() == [demo, demo + 'fitur-1.html']  # demo Velocity tidak dibuang, dua halaman sedomain tetap dua
    assert [x['domain'] for x in L.info_referensi(s, p)['terdeteksi']] == ['doku.com', 'tokolain.com']
    assert url(tambahan=[{'url': 'https://tokolain.com', 'ket': ''}]) == [demo, demo + 'fitur-1.html', 'https://tokolain.com']
    assert url(tambahan=[{'url': demo + 'index.html', 'ket': 'x'}]) == [demo + 'fitur-1.html', demo + 'index.html']  # tidak ganda
    assert url(abaikan=['velocity.ai.id']) == [] and url(diserahkan=True) == []
    form(f, 'beranda seperti alibaba.com')
    os.utime(f, (2_000_000_000, 2_000_000_000))
    r = L.referensi_form(s, p)
    assert r['situs'][0]['ket'] == 'beranda seperti alibaba.com' and r['waktu'] == 2_000_000_000  # form berubah terbaca lagi

    f2 = op / 'FORM ISIAN WEBSITE tambahan.docx'
    form(f2, '........')
    os.utime(f2, (2_000_000_100, 2_000_000_100))
    assert url() == ['https://alibaba.com']  # form susulan kolom kosong: referensi lama tetap
    form(f2, 'https://tokobaru.com')
    os.utime(f2, (2_000_000_200, 2_000_000_200))
    assert url() == ['https://tokobaru.com']  # form susulan berisi link: ikut yang terbaru
    f2.unlink()
    L.tulis_teks(s, 'catatan.md', 'data tambahan: lihat webbaru.com')
    assert url() == ['https://alibaba.com'] and L.info_referensi(s, p)['terdeteksi'][0]['domain'] == 'webbaru.com'

    L.tulis_json(L.folder(s) / 'proyek.json', p)
    for jenis in ('rangkuman', 'susun', 'contoh'):
        t_ = B.prompt_untuk(s, jenis, p)
        assert 'https://alibaba.com (form klien)' in t_ and '{{REFERENSI}}' not in t_, jenis
    (L.folder_dok(s)).mkdir(parents=True)
    f.rename(L.folder_dok(s) / f.name)
    assert url() == ['https://alibaba.com']  # tanpa form di On Progress: dari Dokumen klien
print('ok')
