"""Draf PRD/diagram dari platform lain tidak "dipertahankan" saat susun ulang. python3 tests/test_platform_draf.py"""
import importlib.machinery
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

SKRIP = Path(__file__).resolve().parent.parent / 'scripts'
sys.path.insert(0, str(SKRIP))
import laravel_proyek as L  # noqa: E402

pemuat = importlib.machinery.SourceFileLoader('laravel_brief', str(SKRIP / 'laravel-brief'))
B = importlib.util.module_from_spec(importlib.util.spec_from_loader('laravel_brief', pemuat))
pemuat.exec_module(B)

with tempfile.TemporaryDirectory() as t:
    L.PROYEK = Path(t)  # jangan pernah membuat project palsu di folder asli (nomor project ikut naik)
    s = 'project-001'
    d = L.folder(s)
    d.mkdir()

    # Belum memilih platform = Laravel + Vue (project lama)
    assert B.platform_kini(s) == 'Laravel + Vue'
    pilih = lambda jalur, nama: (d / 'saran.json').write_text(json.dumps(
        {'opsi': [{'kunci': 'a', 'jalur': jalur, 'nama': nama, 'stack': '-'}], 'pilihan': {'kunci': 'a', 'jalur': jalur}}))
    pilih('wordpress', 'WordPress')
    assert B.platform_kini(s) == 'WordPress'

    # Draf lama Laravel, platform kini WordPress -> peringatan tegas menyebut keduanya
    m = B.pesan_platform_lama(s, {'prd_platform': 'Laravel + Vue'}, 'prd_platform')
    assert 'PERHATIAN' in m and '**Laravel + Vue**' in m and '**WordPress**' in m, m
    # Platform sama -> tanpa PERHATIAN; belum tercatat (project lama) -> kalimat umum
    assert 'PERHATIAN' not in B.pesan_platform_lama(s, {'prd_platform': 'WordPress'}, 'prd_platform')
    assert 'PERHATIAN' not in B.pesan_platform_lama(s, {}, 'prd_platform')
    pilih('laravel_vue', 'Laravel 13 + Vue custom')
    assert B.platform_kini(s) == 'Laravel + Vue'

    # Diagram milik platform lain wajib disusun ulang walau PRD tak berubah
    (d / 'DATABASE.md').write_text('db')
    (d / 'FLOWCHART.md').write_text('flow')
    (d / 'PRD.md').write_text('prd')
    (d / 'proyek.json').write_text(json.dumps({'diagram_platform': 'WordPress'}))
    assert B.lewati_diagram(s, 'prd') == ''
    (d / 'proyek.json').write_text(json.dumps({'diagram_platform': 'Laravel + Vue'}))
    assert B.lewati_diagram(s, 'prd') == 'PRD tidak berubah'
    (d / 'proyek.json').write_text('{}')
    assert B.lewati_diagram(s, 'prd') == 'PRD tidak berubah'
print('ok')
