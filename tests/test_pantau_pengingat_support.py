"""Uji pengingat kabar login luar negeri ke grup Support sampai tombol ✅ Done diklik (server_pantau.pengingat_support):
python3 tests/test_pantau_pengingat_support.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'services'))
import server_pantau as sp  # noqa: E402

d = Path(tempfile.mkdtemp())
sp.DIR, sp.PENGINGAT, sp.PENGINGAT_KLIK, sp.RIWAYAT = d, d / 'pengingat.json', d / 'klik.txt', d / 'riwayat.jsonl'
terkirim, panggil = [], []
mid = iter(range(500, 600))
sp._kirim_support = lambda teks, balas=None, tombol=False: terkirim.append((teks, balas, tombol)) or next(mid)
sp._tg_support = lambda metode, data: panggil.append((metode, data)) or {'ok': True, 'result': True}
srv = {'name': 'Sanke', 'host': '157.66.55.81'}

def klik(*baris):
    with open(sp.PENGINGAT_KLIK, 'a') as f:
        f.writelines(f'{m}\t{n}\n' for m, n in baris)

sp._pengingat_tambah(False, srv, {'akun': 'gagal@x.id', 'ip': '1.1.1.1', 'negara': 'SG'})  # gagal kirim → tidak dicatat
sp._pengingat_tambah(100, srv, {'akun': 'info@a.id', 'ip': '185.220.68.228', 'negara': 'SG'})
sp._pengingat_tambah(200, srv, {'akun': 'info@b.id', 'ip': '70.1.1.1', 'negara': 'US'})
data = sp._baca_json(sp.PENGINGAT, {})
assert set(data['kabar']) == {'100', '200'}, data
t0 = data['kabar']['100']['t']

sp.pengingat_support(t0 + 600)  # belum 1 jam → tak ada pengingat
assert terkirim == [], terkirim
sp.pengingat_support(t0 + 3601)  # 1 jam → 2 pengingat bertombol, membalas kabar asli
assert [(b, t) for _, b, t in terkirim] == [(100, True), (200, True)] and 'info@a.id' in terkirim[0][0], terkirim
assert sp._baca_json(sp.PENGINGAT, {})['kabar']['100']['ingat_id'] == [500]
terkirim.clear()

klik(('999', 'Agus'), ('500', 'Agus'))  # 999 = pesan lain (diabaikan); 500 = PENGINGAT info@a.id → selesai
sp.pengingat_support(t0 + 3700)
assert set(sp._baca_json(sp.PENGINGAT, {})['kabar']) == {'200'}
assert len(terkirim) == 1 and terkirim[0][1] == 100 and 'Agus' in terkirim[0][0], terkirim
assert [x['message_id'] for m, x in panggil if m == 'editMessageReplyMarkup'] == ['100'], panggil  # tombol kabar asli dicabut
assert not sp.PENGINGAT_KLIK.exists() and not sp.PENGINGAT_KLIK.with_suffix('.proses').exists()
assert all(m != 'getUpdates' for m, _ in panggil)
terkirim.clear()

sp.pengingat_support(t0 + 3601 + 3600)  # sisa info@b.id tetap diingatkan
assert [b for _, b, _ in terkirim] == [200], terkirim
klik(('200', 'Niken'))  # klik di kabar asli
sp.pengingat_support(t0 + 3601 + 3700)
assert sp._baca_json(sp.PENGINGAT, {})['kabar'] == {}
klik(('200', 'Niken'))  # klik ganda sesudah selesai → berkas tetap dikosongkan, tak ada kiriman
n = len(terkirim)
sp.pengingat_support(t0 + 99999)
assert len(terkirim) == n and not sp.PENGINGAT_KLIK.exists()
print('ok')
