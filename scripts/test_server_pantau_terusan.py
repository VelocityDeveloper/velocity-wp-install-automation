"""Uji penilaian terusan berbahaya (mode catat) di scripts/server_pantau_agent.py: python3 scripts/test_server_pantau_terusan.py"""
import importlib.util
import json
import os
import tempfile
import time

spec = importlib.util.spec_from_file_location('agen_uji', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'server_pantau_agent.py'))
ag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ag)
d = tempfile.mkdtemp()
ag.TERUSAN_LOG, ag.TERUSAN_CACHE, ag.TERUSAN_PUTIH = f'{d}/t.log', f'{d}/c.json', f'{d}/putih'
kini = int(time.time())
with open(ag.TERUSAN_LOG, 'w') as f:
    for i, (dari, kotak) in enumerate([('asing@spam.test', 'cs@a.id'), ('vendor@kenal.test', 'cs@a.id'),
                                      ('x@putih.test', 'cs@a.id'), ('asing@spam.test', 'lokal@a.id')]):
        f.write(json.dumps({'t': kini - i, 'id': f'Q{i}', 'dari': dari, 'rcpt': [kotak], 'subjek': 'Faktur', 'arsip': ['a.zip']}) + '\n')
    for i, sj in enumerate(['Nomor Audit:QG-38459/K.27', 'Nomor Audit:FD-63587/U.26']):  # phishing ke kotak tanpa terusan
        f.write(json.dumps({'t': kini, 'id': f'P{i}', 'jenis': ['phishing'], 'alasan': ['x'], 'dari': 'a@b.cn', 'rcpt': ['lokal@a.id'], 'subjek': sj}) + '\n')
    f.write(json.dumps({'t': kini - 30 * 86400, 'id': 'LAMA', 'dari': 'a@b.c', 'rcpt': ['cs@a.id']}) + '\nbukan json\n')
open(ag.TERUSAN_PUTIH, 'w').write('# komentar\nputih.test\n')
ag.terusan_tujuan = lambda k: ['cs@gmail.com'] if k == 'cs@a.id' else []
ag.terusan_dikenal = lambda dari, k, i='': 'domain kotak pernah mengirim ke pengirim ini' if dari == 'vendor@kenal.test' else ''
r = ag.terusan_curiga()
st = {h['dari']: h['status'] for h in r['daftar']}
assert st == {'asing@spam.test': 'akan_ditahan', 'vendor@kenal.test': 'dikecualikan', 'x@putih.test': 'dikecualikan'}, st
assert r['akan_ditahan'] == 1 and len(r['daftar']) == 3, r  # kotak tanpa terusan & entri >7 hari tidak dihitung
assert set(json.load(open(ag.TERUSAN_CACHE))) == {'Q0|cs@a.id', 'Q1|cs@a.id', 'Q2|cs@a.id'}  # tanpa terusan tak disimpan (aliases murah dibaca ulang)
assert r['phishing_masuk'] == 2 and r['kampanye'] == [{'k': 'Nomor Audit:#', 'n': 2}], (r['phishing_masuk'], r['kampanye'])
# email ditolak: dekat ambang / pengirim dikenal = perlu dicek, diurutkan paling atas
ag.TOLAK_LOG, ag.TOLAK_CACHE = f'{d}/tolak.log', f'{d}/tolak.json'
with open(ag.TOLAK_LOG, 'w') as f:
    for i, (dari, skor) in enumerate([('spam@x.cn', 30), ('vendor@kenal.test', 40), ('baru@y.test', 16.2)]):
        f.write(json.dumps({'t': kini - i, 'dari': dari, 'rcpt': ['cs@a.id'], 'skor': skor, 'simbol': [f'RBL_X({skor})']}) + '\n')
r = ag.email_ditolak()
assert r['jumlah'] == 3 and r['perlu_cek'] == 2, r
assert [h['dari'] for h in r['daftar']] == ['vendor@kenal.test', 'baru@y.test', 'spam@x.cn'], r['daftar']
assert r['alasan'] == [{'k': 'RBL_X', 'n': 3}], r['alasan']
print('OK test_server_pantau_terusan')
