"""Penyebab OOM per domain (agen firewall aksi `oom`). python3 tests/test_oom_sebab.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
import server_firewall_agent as ag  # noqa: E402


def r(domain, jumlah, akhir, **k):
    return json.dumps({'domain': domain, 'jenis': 'oom', 'jumlah': jumlah, 'awal': akhir, 'akhir': akhir, **k})


with tempfile.TemporaryDirectory() as d:
    ag.OOM_SEBAB = d
    (Path(d) / '2026-12-29.jsonl').write_text(r('a.com', 9, '2026-12-29T08:00:00', sebab={'pemicu': 'server', 'gagal': {}}))
    (Path(d) / '2026-12-30.jsonl').write_text('\n'.join([
        r('a.com', 50, '2026-12-30T09:00:00'),
        r('a.com', 3, '2026-12-30T11:00:00', sebab={'pemicu': 'admin', 'minta': {'admin': 5}, 'gagal': {'admin': 4}}),
        r('a.com', 7, '2026-12-30T12:00:00', sebab={'pemicu': 'diduga_bot', 'minta': {'diduga_bot': 9}, 'gagal': {'admin': 1, 'diduga_bot': 6}}),
        '{"jenis": "oom", rusak', json.dumps({'domain': 'a.com', 'jenis': 'fatal', 'jumlah': 99, 'akhir': '2026-12-30T12:00:00'})]))
    x = ag.oom_sebab('2026-12-29 10:00:00')['a.com']
    assert x['pemicu'] == [('diduga_bot', 7), ('admin', 3), ('belum_dicatat', 50)], x   # yang belum dicatat selalu terakhir
    assert x['gagal'] == {'admin': 5, 'diduga_bot': 6} and x['bukti']['jumlah'] == 7, x
print('ok')
