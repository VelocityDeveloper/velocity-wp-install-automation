"""Uji tombol tinjauan tab "Email ditolak filter" (server_pantau.tolak_tinjau_aksi): python3 tests/test_pantau_tolak_tinjau.py"""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'services'))
import server_pantau as sp  # noqa: E402

d = Path(tempfile.mkdtemp())
sp.DIR, sp.TOLAK_TINJAU = d, d / 'tolak_tinjau.json'
sp._daftar_server = lambda: [{'name': 'Sanke', 'host': '157.66.55.81'}]
terkirim = []
sp._kirim_support = lambda teks, **_: terkirim.append(teks) or True
kini = int(time.time())
dasar = {'server': '157.66.55.81', 'kunci': f'{kini}|a@spam.test|cs@klien.id', 'oleh': 'Agus'}

# validasi masukan
assert sp.tolak_tinjau_aksi({**dasar, 'nilai': 'spam', 'oleh': ''})[1] == 400
assert sp.tolak_tinjau_aksi({**dasar, 'nilai': 'spam', 'server': '1.2.3.4'})[0]['error'] == 'server_tidak_dikenal'
assert sp.tolak_tinjau_aksi({**dasar, 'nilai': 'spam', 'kunci': 'x|y'})[0]['error'] == 'kunci_tidak_sah'
assert sp.tolak_tinjau_aksi({**dasar, 'nilai': 'hapus'})[0]['error'] == 'nilai_tidak_dikenal'

# spam: tersimpan, tanpa kabar
r, kode = sp.tolak_tinjau_aksi({**dasar, 'nilai': 'spam'})
k = f"157.66.55.81|{dasar['kunci']}"
assert kode == 200 and sp._baca_json(sp.TOLAK_TINJAU, {})[k]['v'] == 'spam' and not terkirim
# subjek ikut disimpan (dasar pencocokan email serupa di dash), dipotong 200
sp.tolak_tinjau_aksi({**dasar, 'nilai': 'spam', 'subjek': 'S' * 300})
assert sp._baca_json(sp.TOLAK_TINJAU, {})[k]['subjek'] == 'S' * 200

# salah: kabar ke Support, isi kiriman di-escape
sp.tolak_tinjau_aksi({**dasar, 'nilai': 'salah', 'dari': '<b>a@spam.test</b>', 'ke': 'cs@klien.id', 'subjek': 'PO & tagihan'})
assert sp._baca_json(sp.TOLAK_TINJAU, {})[k]['v'] == 'salah' and len(terkirim) == 1
assert '&lt;b&gt;a@spam.test' in terkirim[0] and 'PO &amp; tagihan' in terkirim[0]

# batal: hilang; tinjauan lebih tua dari TOLAK_TINJAU_HARI ikut dibuang
data = sp._baca_json(sp.TOLAK_TINJAU, {})
data['157.66.55.81|1|lama|x'] = {'v': 'spam', 'oleh': 'Lama', 't': kini - (sp.TOLAK_TINJAU_HARI + 1) * 86400}
sp._tulis_json(sp.TOLAK_TINJAU, data)
sp.tolak_tinjau_aksi({**dasar, 'nilai': 'batal'})
assert sp._baca_json(sp.TOLAK_TINJAU, {}) == {}
print('ok')
