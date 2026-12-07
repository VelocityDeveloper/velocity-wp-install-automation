#!/usr/bin/env python3
"""Self-check token_bot: ember waktu, grup dari entri/percakapan, entri tanpa token, baca inkremental + berkas ditulis ulang."""
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import token_bot as T  # noqa: E402

kini = datetime(2026, 12, 1, 10, 30)
ms = lambda *a: int(datetime(*a).timestamp() * 1000)  # noqa: E731
tok = lambda m, k=0, b=0, w=0: {'masuk': m, 'keluar': k, 'cacheBaca': b, 'cacheTulis': w}  # noqa: E731

with tempfile.TemporaryDirectory() as d:
    T.DATA = Path(d)
    (T.DATA / 'riwayat').mkdir()
    (T.DATA / 'bots.json').write_text(json.dumps([
        {'id': 'b1', 'nama': 'Dewi', 'pemilik': 'ani', 'percakapan': [{'id': 'pg', 'asal': 'grup:abc123:p9'}]},
        {'id': 'b2', 'nama': 'Hendra', 'pemilik': 'budi', 'harness': 'omp'}]))
    (T.DATA / 'akun.json').write_text(json.dumps({'ani': {'hash': 'x', 'divisi': 'webmaster'}, 'budi': {'hash': 'y'}}))
    (T.DATA / 'grup.json').write_text(json.dumps([{'id': 'abc123', 'nama': 'Tim Web', 'pemilik': 'ani', 'anggota': ['b1']}]))
    f1 = T.DATA / 'riwayat' / 'b1.jsonl'
    f1.write_text('\n'.join(json.dumps(x) for x in [
        {'t': ms(2026, 12, 1, 9, 5), 'pc': 'p1', 'jenis': 'selesai', 'token': tok(10, 5, 100, 20)},
        {'t': ms(2026, 12, 1, 9, 6), 'pc': 'pg', 'jenis': 'selesai'},  # lama: tanpa token, grup dari asal percakapan
        {'t': ms(2026, 11, 28, 12), 'pc': 'x', 'jenis': 'selesai', 'grup': 'dead00', 'token': tok(1000)},
        {'t': ms(2026, 11, 5, 12), 'pc': 'p1', 'jenis': 'selesai', 'token': tok(7)},
        {'t': ms(2026, 12, 1, 9, 7), 'pc': 'p1', 'jenis': 'teks', 'teks': 'selesai'},
    ]) + '\n{"t": 1, "jenis": "selesai"')  # baris terakhir belum lengkap: ditunda
    (T.DATA / 'riwayat' / 'b2.jsonl').write_text(json.dumps({'t': ms(2026, 12, 1, 8), 'pc': 'a', 'jenis': 'selesai', 'galat': True, 'token': tok(1, 1)}) + '\n')
    (T.DATA / 'riwayat' / 'zz.jsonl').write_text(json.dumps({'t': ms(2026, 12, 1, 8), 'pc': 'a', 'jenis': 'selesai', 'token': tok(3)}) + '\n')

    h = T.rekap('hari', kini)
    assert len(h['seri']) == 24 and h['seri'][9]['nilai'] == {'input': 10, 'output': 5, 'cache_baca': 100, 'cache_tulis': 20}, h['seri'][9]
    assert h['seri'][9]['giliran'] == 2 and h['seri'][8]['giliran'] == 2
    assert h['total']['total'] == 140 and h['total']['giliran'] == 4 and h['total']['tanpa_token'] == 1 and h['total']['galat'] == 1, h['total']
    assert [(a['id'], a['total'], a['agent']) for a in h['akun']] == [('ani', 135, 1), ('(agent terhapus)', 3, 1), ('budi', 2, 1)], h['akun']
    assert [(g['nama'], g['tanpa_token']) for g in h['grup']] == [('Tim Web', 1)], h['grup']
    assert [(x['id'], x['total'], x['akun'], x['agent']) for x in h['divisi']] == [('webmaster', 135, 1, 1), ('(agent terhapus)', 3, 1, 1), ('(tanpa divisi)', 2, 1, 1)], h['divisi']
    assert h['akun'][0]['divisi'] == 'webmaster'
    assert {x['id']: x['total'] for x in h['harness']} == {'claude': 138, 'omp': 2}
    assert h['opsi'] == {'akun': [('(agent terhapus)', '(agent terhapus)'), ('(tanpa divisi)', 'budi'), ('webmaster', 'ani')], 'grup': [['abc123', 'Tim Web']]}, h['opsi']
    # filter menyaring semua angka; opsi tetap dari data tanpa filter
    f = T.rekap('hari', kini, divisi='webmaster')
    assert f['total']['total'] == 135 and f['total']['giliran'] == 2 and f['seri'][8]['giliran'] == 0 and [a['id'] for a in f['akun']] == ['ani'], f['total']
    assert f['opsi'] == h['opsi']
    assert T.rekap('hari', kini, grup='abc123')['total']['giliran'] == 1 and T.rekap('hari', kini, grup='abc123')['total']['total'] == 0
    g = T.rekap('hari', kini, grup='-')
    assert g['total']['giliran'] == 3 and g['total']['total'] == 140 and g['grup'] == [], g['total']
    assert T.rekap('hari', kini, akun='budi', grup='-')['total']['total'] == 2 and T.rekap('hari', kini, akun='budi', divisi='webmaster')['total']['giliran'] == 0
    assert h['agent'][-1]['nama'] == 'Hendra' and any(a['nama'] == '(terhapus) zz' for a in h['agent'])

    m = T.rekap('minggu', kini)
    assert len(m['seri']) == 7 and m['seri'][-1]['tgl'] == '2026-12-01' and m['seri'][3]['tgl'] == '2026-11-28'
    assert m['total']['total'] == 1140 and [g['nama'] for g in m['grup']] == ['(grup terhapus)', 'Tim Web']
    assert T.rekap('bulan', kini)['total']['total'] == 1147 and T.rekap('ngawur', kini)['rentang'] == 'minggu'

    # tambah di ujung → hanya bagian baru dibaca; ditulis ulang lebih pendek (bersihkan riwayat) → dibaca dari awal
    with open(T.DATA / 'riwayat' / 'b2.jsonl', 'a') as f:
        f.write(json.dumps({'t': ms(2026, 12, 1, 10), 'pc': 'a', 'jenis': 'selesai', 'token': tok(50)}) + '\n')
    assert T.rekap('hari', kini)['total']['total'] == 190
    f1.write_text(json.dumps({'t': ms(2026, 12, 1, 10), 'pc': 'p1', 'jenis': 'selesai', 'token': tok(4)}) + '\n')
    assert T.rekap('hari', kini)['total']['total'] == 59, T.rekap('hari', kini)['total']

# keterangan tugas agent dari field peran bots.json
assert T.ringkas_tugas('Kamu Dina, desainer UI/UX. Balas ringkas.', 'Dina') == 'Desainer UI/UX.'
assert T.ringkas_tugas('Kamu Mr. Tugi, arsitek server. X.', 'Mr. Tugi') == 'Arsitek server.'
assert T.ringkas_tugas('Kamu PM (project manager) di grup PM. X.', 'PM') == 'PM (project manager) di grup PM.'
assert T.ringkas_tugas('Kamu menyusun biaya dari paket :\n1. A', 'Ads Biaya') == 'Menyusun biaya dari paket'
assert T.ringkas_tugas(None) == '' and T.ringkas_tugas('x ' * 200).endswith('…')

print('ok test_token_bot')
