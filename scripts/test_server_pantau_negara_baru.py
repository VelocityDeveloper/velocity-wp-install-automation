"""Uji negara baru → catat/karantina + ganti sandi bila ada email judol kuat (services/server_pantau.py, agen tiruan):
python3 scripts/test_server_pantau_negara_baru.py"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'services'))
import server_pantau as sp  # noqa: E402

d = Path(tempfile.mkdtemp())
sp.DIR, sp.SETELAN, sp.RIWAYAT, sp.NOTIF = d, d / 'setelan.json', d / 'tindakan.jsonl', d / 'notif.json'
sp.AKUN_OTOMATIS, sp.KARANTINA, sp.SANDI = d / 'akun_otomatis.json', d / 'karantina.json', d / 'sandi.jsonl'
srv = {'name': 'Shiro', 'host': '10.0.0.1'}
KINI = int(time.time())
panggil, support, notif_tim = [], [], []


def agen(s, key, perintah, batas=90):
    panggil.append(perintah)
    if perintah['aksi'] == 'judol':
        return {'ok': True, 'ada': True, 'mode': 'tahan', 'pengirim_tahan': [], 'pesan': PESAN}
    return {'ok': True, 'jumlah': 1}


sp.pasang(lambda: [srv], None, lambda: 'kunci', lambda p: ({'ok': True}, 200), lambda teks, server, kunci: notif_tim.append(teks))
sp._agen = agen
sp._kirim_support = lambda teks: support.append(teks) or True
r = {'negara_baru': [{'akun': 'staf@a.com', 'negara': {'JP': 7}, 'pesan': 7, 'terakhir': KINI - 60, 'riwayat': ['ID'], 'ip_luar': ['3.8.8.8']}]}


def riwayat():
    return [json.loads(b) for b in sp.RIWAYAT.read_text().splitlines()] if sp.RIWAYAT.exists() else []


# 1. mode catat (bawaan): dicatat + lonceng sekali; dipanggil lagi → tidak dobel; tidak masuk karantina, sandi tetap
sp._otomasi_negara(srv, r)
sp._otomasi_negara(srv, r)
rw = [x for x in riwayat() if x['aksi'] == 'negara_baru']
assert len(rw) == 1 and rw[0]['mode'] == 'catat' and rw[0]['ok'] is None and 'JP 7' in rw[0]['alasan'], rw
assert not sp.KARANTINA.exists() and sum('negara baru' in n['judul'] for n in sp.notif_daftar()['item']) == 1

# 2. email judol kuat dari akun itu (mode catat) → hanya dicatat; spam_form / akun lain / lemah tidak dihitung
PESAN = [{'id': 'm1', 't': KINI - 30, 'tingkat': 'kuat', 'pengirim': 'staf@a.com', 'kategori': ['judol'], 'subjek': 'slot gacor'},
         {'id': 'm2', 't': KINI - 30, 'tingkat': 'kuat', 'pengirim': 'staf@a.com', 'kategori': ['spam_form'], 'subjek': 'x'},
         {'id': 'm3', 't': KINI - 30, 'tingkat': 'kuat', 'pengirim': 'lain@b.com', 'kategori': ['judol'], 'subjek': 'x'},
         {'id': 'm4', 't': KINI - 30, 'tingkat': 'lemah', 'pengirim': 'staf@a.com', 'kategori': ['judol'], 'subjek': 'x'}]
sp.judol_periksa(srv, 'k', KINI)
assert [x['target'] for x in riwayat() if x['aksi'] == 'ganti_sandi_negara'] == ['staf@a.com'], riwayat()
assert not any(p['aksi'] == 'ganti_sandi' for p in panggil) and not support

# 3. mode karantina: akun negara baru lain → karantina tanpa ganti sandi; email judol kuat berikutnya → sandi diganti + Support
sp.SETELAN.write_text(json.dumps({'negara_mode': 'karantina'}))
r2 = {'negara_baru': [{'akun': 'jalan@c.com', 'negara': {'MY': 5}, 'pesan': 5, 'terakhir': KINI - 60, 'riwayat': [], 'ip_luar': []}]}
sp._otomasi_negara(srv, r2)
k = json.loads(sp.KARANTINA.read_text())
assert 'jalan@c.com' in k and k['jalan@c.com']['alasan'].startswith('negara baru'), k
assert not any(p['aksi'] == 'ganti_sandi' for p in panggil)
panggil.clear()
# promosi judol lewat formulir situs akun itu (12 Des) → sandi tidak diganti
PESAN = [{'id': 'm8', 't': KINI - 10, 'tingkat': 'kuat', 'pengirim': 'jalan@c.com', 'kategori': ['judol'], 'formulir': True, 'subjek': 'craybet'}]
sp.judol_periksa(srv, 'k', KINI)
assert not any(p['aksi'] == 'ganti_sandi' for p in panggil), panggil
PESAN = [{'id': 'm9', 't': KINI - 10, 'tingkat': 'kuat', 'pengirim': 'jalan@c.com', 'kategori': ['judol'], 'subjek': 'maxwin'}]
sp.judol_periksa(srv, 'k', KINI)
aksi = [p['aksi'] for p in panggil if p['aksi'] != 'judol']
assert aksi == ['ganti_sandi', 'tahan_pengirim'], aksi
assert len(support) == 1 and 'jalan@c.com' in support[0] and len(notif_tim) == 1, (support, notif_tim)
assert riwayat()[-1]['aksi'] == 'pengamanan_akun' and riwayat()[-1]['mode'] == 'negara_judol'

# 3b. email judol berikutnya dari akun yang sama → tidak diganti dua kali; mode catat juga hanya 1 catatan / 6 jam
panggil.clear()
PESAN = [{'id': 'm11', 't': KINI - 5, 'tingkat': 'kuat', 'pengirim': 'jalan@c.com', 'kategori': ['judol'], 'subjek': 'x'}]
sp.judol_periksa(srv, 'k', KINI)
assert [p['aksi'] for p in panggil if p['aksi'] != 'judol'] == [], panggil
sp.SETELAN.write_text(json.dumps({'negara_mode': 'catat'}))
PESAN = [{'id': 'm12', 't': KINI - 5, 'tingkat': 'kuat', 'pengirim': 'staf@a.com', 'kategori': ['judol'], 'subjek': 'x'}]
sp.judol_periksa(srv, 'k', KINI)
assert len([x for x in riwayat() if x['aksi'] == 'ganti_sandi_negara']) == 1
sp.SETELAN.write_text(json.dumps({'negara_mode': 'karantina'}))

# 4. negara baru >7 hari lalu → email judol tidak memicu ganti sandi lagi
o = json.loads(sp.AKUN_OTOMATIS.read_text())
sp.AKUN_OTOMATIS.write_text(json.dumps({kk: (KINI - 8 * 86400 if kk.startswith('negara|') else v) for kk, v in o.items()}))
panggil.clear()
sp.AKUN_OTOMATIS.write_text(json.dumps({**json.loads(sp.AKUN_OTOMATIS.read_text()), 'negara|10.0.0.1|lama@d.com|US': KINI - 8 * 86400}))
PESAN = [{'id': 'm10', 't': KINI - 5, 'tingkat': 'kuat', 'pengirim': 'lama@d.com', 'kategori': ['judol'], 'subjek': 'x'}]
sp.judol_periksa(srv, 'k', KINI)
assert [p['aksi'] for p in panggil if p['aksi'] != 'judol'] == [], panggil
print('OK test_server_pantau_negara_baru')
