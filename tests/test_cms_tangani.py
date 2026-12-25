"""Status penanganan CMS: bentrok, balapan, batas 24 jam, dan pergeseran sesudah scan. python3 tests/test_cms_tangani.py"""
import json
import multiprocessing
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'services'))
import cms_tangani as c  # noqa: E402

c.CMS_DIR = Path(tempfile.mkdtemp())
H = '1.2.3.4'


def pasang(**ids):
    s = [{'path': p, 'domain': p + '.com', 'user': p, 'temuan': [{'id': x}]} for p, x in ids.items()]
    (c.CMS_DIR / 'hasil').mkdir(exist_ok=True)
    (c.CMS_DIR / 'hasil' / f'{H}.json').write_text(json.dumps({'host': H, 'situs': s}))
    return s


def st(p):
    return c.lihat(H)[p]['status']


def mundur(p, detik):
    d = c._baca()
    d[H][p]['t'] -= detik
    (c.CMS_DIR / 'tangani.json').write_text(json.dumps(d))


def rebut(i, q):
    q.put(c.ambil(H, ['balap'], f'orang{i}') is None)


pasang(a=['v1'], b=['v1'], balap=['v1'])
q = multiprocessing.Queue()
ps = [multiprocessing.Process(target=rebut, args=(i, q)) for i in range(12)]
[x.start() for x in ps], [x.join() for x in ps]
assert sum(q.get() for _ in ps) == 1  # 12 orang bersamaan, hanya satu yang dapat

assert c.ambil(H, ['a'], 'Niken') is None and c.ambil(H, ['a'], 'Niken') is None
tolak = c.ambil(H, ['b', 'a'], 'Agus')
assert [x['oleh'] for x in tolak] == ['Niken'] and 'b' not in c.lihat(H)  # semua atau tidak sama sekali
assert c.tutup(H, 'a', 'selesai', 'Agus') == 'bukan_pemegang'
assert c.tutup(H, 'a', 'menunggu', 'Niken', '  ') == 'alasan_wajib'
assert c.ambil(H, ['a'], 'Agus', paksa=True) is None and 'Niken' in c.lihat(H)['a']['alasan']

mundur('a', c.BATAS_KERJA + 5)
assert st('a') == 'belum' and c.lihat(H)['a']['lewat_batas'] and c.ambil(H, ['a'], 'Niken') is None

# Menunggu: temuan sama → tetap; temuan baru → terbuka lagi
assert c.tutup(H, 'a', 'menunggu', 'Niken', 'domain exp') is None
mundur('a', 100)
c.sesudah_scan(H, pasang(a=['v1']), time.time())
assert st('a') == 'menunggu' and c.ambil(H, ['a'], 'Agus')
c.sesudah_scan(H, pasang(a=['v1', 'v2']), time.time())
assert st('a') == 'belum' and c.lihat(H)['a']['riwayat'][1]['alasan'] == 'domain exp'

# Dikerjakan → selesai hanya bila scan lengkap dan inventarisnya sesudah diambil
assert c.ambil(H, ['a'], 'Niken') is None
c.sesudah_scan(H, pasang(a=[]), time.time() - 60)
assert st('a') == 'dikerjakan'
mundur('a', 100)
c.sesudah_scan(H, pasang(a=[]), time.time(), lengkap=False)
assert st('a') == 'dikerjakan'
c.sesudah_scan(H, pasang(a=[]), time.time())
assert st('a') == 'selesai' and c.lihat(H)['a']['oleh'] == 'Niken'
mundur('a', 100)
c.sesudah_scan(H, pasang(a=['v1']), time.time())
assert st('a') == 'belum'

# Tidak bisa: terbuka lagi hanya bila yang dulu buntu kini punya rilis perbaikan
def scan(belum, **ids):
    s = pasang(**ids)
    K = {i: {'belum_diperbaiki': i in belum} for x in ids.values() for i in x}
    (c.CMS_DIR / 'hasil' / f'{H}.json').write_text(json.dumps({'host': H, 'situs': s, 'kerentanan': K}))
    return s, K


scan(['v1'], a=['v1', 'v3'])
assert c.ambil(H, ['a'], 'Niken') is None and c.tutup(H, 'a', 'tidak_bisa', 'Niken', 'belum ada rilis') is None
mundur('a', 100)
s, K = scan(['v1'], a=['v1', 'v3'])  # v3 sudah punya rilis sejak awal (mis. premium) -> bukan alasan membuka
c.sesudah_scan(H, s, time.time(), kamus=K)
assert st('a') == 'tidak_bisa'
c.sesudah_scan(H, s, time.time())  # tanpa kamus = tidak tahu
assert st('a') == 'tidak_bisa'
s, K = scan([], a=['v1', 'v3'])
c.sesudah_scan(H, s, time.time(), kamus=K)
assert st('a') == 'belum' and c.lihat(H)['a']['alasan'] == 'rilis perbaikan sudah keluar' and 'buntu' not in c.lihat(H)['a']
s[0]['temuan'][0]['ditutup'] = True
assert c.id_buntu(s[0], K) == ['v1', 'v3']

# API
assert c.aksi({'server': H, 'path': 'a', 'aksi': 'ambil'})[1] == 400  # tanpa nama
assert c.aksi({'server': H, 'path': 'a', 'aksi': 'ambil', 'oleh': 'Niken'})[1] == 200
assert c.aksi({'server': H, 'path': 'a', 'aksi': 'ambil', 'oleh': 'Agus'})[1] == 409
assert c.aksi({'server': '../x', 'path': 'a', 'aksi': 'ambil', 'oleh': 'Agus'})[1] == 400
assert c.aksi({'server': H, 'path': 'a', 'aksi': 'lepas', 'oleh': 'Niken'})[0]['tangani']['a']['status'] == 'belum'

c.PROFIL = c.CMS_DIR / 'profil.json'
c.PROFIL.write_text(json.dumps({'fajar': {'nama': 'Fajar Irawan'}, 'fajaragung': {'nama': 'Fajar Agung cahyo Romadhon'}, 'irawan': {'nama': 'Irawan Yulianto'}, 'k': {'nama': 'Kendra Irawan'}}))
assert c.nama_akun('Fajar') == 'Fajar Irawan' and c.nama_akun('agung') == 'Fajar Agung cahyo Romadhon'
for salah in ('claude', 'fajar x'):
    try:
        c.nama_akun(salah)
        raise SystemExit('harus ditolak: ' + salah)
    except ValueError:
        pass
print('ok')

# Hook sesi Claude
from importlib.machinery import SourceFileLoader  # noqa: E402

h = SourceFileLoader('hook', str(Path(__file__).resolve().parent.parent / 'scripts' / 'hook-cms-tangani')).load_module()
S = '/opt/velocity-wp-install-automation/scripts/server_cms_perbaiki.py'
kirim = f'{{ cat {S}; echo "jalankan(\'x\')"; }} | ssh shiro "python3 -"'
pasang(a=['v1'], b=['v1'])
assert c.ambil(H, ['a'], 'Niken') is None
assert h.periksa(f'grep -n def {S}') is None and h.periksa('ssh shiro uptime') is None
assert 'belum dinyatakan' in h.periksa(kirim)
assert h.periksa('CMS_TANGANI="a.com"; ' + kirim) is None
assert 'b.com' in h.periksa('CMS_TANGANI="a.com,b.com"; ' + kirim)
sk = c.CMS_DIR / 'jalan.py'
sk.write_text(f"subprocess.run(['ssh', 'shiro'], input=open('{S}').read())")
assert 'belum dinyatakan' in h.periksa(f'python3 {sk}') and h.periksa(f'python3 {sk.name}', str(c.CMS_DIR))
imp = "import server_cms as c; c.perbaiki_mulai({'oleh': 'Claude'})"
assert 'belum dinyatakan' in h.periksa(f'python3 -c "{imp}"') and h.periksa(f'CMS_TANGANI=a.com python3 -c "{imp}"') is None
assert h.periksa('grep -n perbaiki_mulai services/server_cms.py') is None
assert h.periksa('cd /opt/velocity-wp-install-automation && sed -n 1,9p services/server_cms.py services/installer_status.py', '/opt/velocity-wp-install-automation') is None
assert h.periksa('python3 -B tests/test_cms_tangani.py', '/opt/velocity-wp-install-automation') is None
assert h.periksa(f'cat {sk}') is None and h.periksa(f'cd /tmp && timeout 60 python3 -u {sk}')
print('hook ok')
