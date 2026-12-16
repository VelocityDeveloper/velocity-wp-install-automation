"""Poin rangkuman klien yang hilang di PRD menahan kunci estimasi. python3 tests/test_cek_rangkuman.py"""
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
assert B.L is L


def galat(fn, *a):
    try:
        fn(*a)
    except ValueError as e:
        return str(e)
    return None


with tempfile.TemporaryDirectory() as t:
    L.PROYEK = Path(t)  # jangan pernah membuat project palsu di folder asli (nomor project ikut naik)
    s = 'project-001'
    d = L.folder(s)
    d.mkdir()
    L.tulis_json(d / 'proyek.json', {'slug': s, 'judul': 'Uji', 'brief_versi': 3, 'prd_brief_versi': 3})
    L.tulis_json(d / 'fitur.json', [{'id': 'F01', 'judul': 'A', 'kriteria': [], 'status': 'antre'}])
    L.tulis_teks(s, 'PRD.md', '# PRD\nAdmin mengelola buku.\n')
    L.tulis_teks(s, 'DESIGN.md', '# D\n')
    kunci = lambda: galat(L.kunci_estimasi, s, {'oleh': 'PM'})
    buka = lambda: L.kunci_estimasi(s, {'oleh': 'PM', 'buka': True})

    # Tanpa rangkuman: alur lama tidak berubah
    assert L.info_cek(s) is None and kunci() is None
    buka()
    assert galat(L.mulai_brief, s, {'oleh': 'PM'}, 'cek') == 'rangkuman_belum_ada'

    # Rangkuman susunan Claude; desain & warna tidak ikut dicek
    (d / 'rangkuman.docx').write_bytes(b'x')
    L.tulis_json(d / 'rangkuman.json', {
        'judul': 'Rangkuman Uji', 'waktu': 100, 'brief_versi': 3, 'peran': [{'subjudul': 'Admin:', 'poin': ['Kelola buku']}],
        'fungsi': [], 'menu': [], 'tambahan_fitur': ['Cetak struk Bluetooth', 'Ekspor Excel'], 'batasan': [{'subjudul': '', 'poin': ['Tanpa aplikasi HP']}],
        'desain': {'pembuka': 'x', 'poin': ['Gaya modern']}, 'warna': ['Merah #f00'], 'catatan_teknis': ['Laravel']})
    L.naik_versi_brief(s, 'Claude', ['rangkuman'])
    r = L.poin_rangkuman(s)
    assert r['poin'] == ['Admin: Kelola buku', 'Cetak struk Bluetooth', 'Ekspor Excel', 'Tanpa aplikasi HP'] and not r['unggahan']
    usang = lambda: L.info_versi_brief(s, L.baca_json(d / 'proyek.json'))['keluaran']['prd']['usang']
    assert kunci() == 'rangkuman_belum_dicek' and usang() == ['rangkuman klien']

    # Hilang, dan nomor yang dilewati Claude, sama-sama menahan kunci
    sidik = lambda: L.sidik_cek(s, L.poin_rangkuman(s))
    simpan = lambda hasil: B.simpan_cek(s, hasil, L.poin_rangkuman(s), sidik(), 'md5', 1, 0)
    simpan({'ada': [1], 'bukan_poin': [4], 'masalah': [{'no': 2, 'status': 'hilang', 'catatan': 'Tidak ada cetak'},
                                                     {'no': 99, 'status': 'hilang', 'catatan': 'nomor karangan'}]})
    c = L.info_cek(s)
    assert [m['status'] for m in c['masalah']] == ['hilang', 'belum_dinilai'] and c['terbuka'] == 2 and not c['basi']
    assert kunci() == 'rangkuman_poin_terbuka'
    assert 'cek' not in (L.baca_json(d / 'proyek.json').get('brief_md5') or {})  # cek ulang tetap menjalankan Claude
    p = B.teks_rangkuman(s, L.baca_json(d / 'proyek.json'))
    assert '[hilang] Cetak struk Bluetooth (Tidak ada cetak)' in p and '<rangkuman_klien>' in p

    # Abaikan butuh alasan; poin karangan ditolak
    simpan({'ada': [1, 3, 4], 'bukan_poin': [], 'masalah': [{'no': 2, 'status': 'hilang', 'catatan': 'Tidak ada cetak'}]})
    ab = lambda **k: galat(L.abaikan_rangkuman, s, {'oleh': 'PM', 'poin': 'Cetak struk Bluetooth', **k})
    assert ab() == 'alasan_poin_wajib' and ab(alasan='x', poin='lain') == 'poin_tidak_ada'
    assert ab(alasan='Klien batal') is None and usang() == [] and kunci() is None
    buka()
    assert ab(batal=True) is None and kunci() == 'rangkuman_poin_terbuka'
    assert ab(alasan='Klien batal') is None

    # PRD berubah sesudah dicek -> harus dicek lagi
    L.tulis_teks(s, 'PRD.md', '# PRD\nAdmin mengelola buku dan anggota.\n')
    assert kunci() == 'rangkuman_belum_dicek'

    # Rangkuman final unggahan PM yang lebih baru mengalahkan rangkuman.json
    dok = L.folder_dok(s)
    (dok / '.teks').mkdir(parents=True)
    for n in ('Rangkuman Final.docx', 'harga.docx'):
        (dok / n).write_bytes(b'x')
        (dok / '.teks' / f'{n}.txt').write_text('- Poin final\n\nOK\n- Poin final\n')
    L.ubah_proyek(s, lambda p: p.update(dokumen=[{'nama': 'Rangkuman Final.docx', 'jenis': 'teks', 'waktu': 200},
                                                 {'nama': 'harga.docx', 'jenis': 'teks', 'waktu': 300}]))
    r = L.poin_rangkuman(s)
    assert r == {'sumber': 'Rangkuman Final.docx', 'unggahan': True, 'poin': ['Poin final']}
    assert '<rangkuman_klien>' not in B.teks_rangkuman(s, L.baca_json(d / 'proyek.json'))

    # Semua placeholder template terisi
    for jenis in ('cek', 'susun'):
        assert '{{' not in B.prompt_untuk(s, jenis, L.baca_json(d / 'proyek.json')), jenis
print('ok')
