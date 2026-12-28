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
    s = [{'path': p, 'domain': p + '.com', 'user': p, 'temuan': [{'jenis': 'plugin', 'slug': 'x', 'id': x}]} for p, x in ids.items()]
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

# ID berubah tapi CVE sama → bukan kerentanan baru; CVE lain → terbuka lagi
def cve(**peta):
    s = pasang(a=list(peta))
    K = {i: {'cve': [x]} for i, x in peta.items()}
    (c.CMS_DIR / 'hasil' / f'{H}.json').write_text(json.dumps({'host': H, 'situs': s, 'kerentanan': K}))
    return s, K


cve(lama='CVE-1')
assert c.ambil(H, ['a'], 'Niken') is None and c.tutup(H, 'a', 'tidak_bisa', 'Niken', 'tanpa lisensi') is None
mundur('a', 100)
s, K = cve(ganti='CVE-1')
c.sesudah_scan(H, s, time.time(), kamus=K)
assert st('a') == 'tidak_bisa'
s, K = cve(ganti='CVE-1', lain='CVE-2')
c.sesudah_scan(H, s, time.time(), kamus=K)
assert st('a') == 'belum' and c.lihat(H)['a']['alasan'] == 'kerentanan baru'


# Premium tanpa lisensi: CVE baru di komponen yang sama tidak membuka ulang, kecuali kritis/dieksploitasi; komponen lain tetap membuka
def premium(*temuan):
    s = pasang(a=[])
    s[0]['temuan'] = [{'jenis': 'plugin', 'slug': g, 'luar': luar, 'id': [x]} for g, luar, x, _ in temuan]
    K = {x: {'cve': ['CVE-' + x], **v} for _, _, x, v in temuan}
    (c.CMS_DIR / 'hasil' / f'{H}.json').write_text(json.dumps({'host': H, 'situs': s, 'kerentanan': K}))
    return s, K


LAMA = ('flatsome', True, '1', {'tingkat': 'sedang', 'belum_diperbaiki': True})
for alasan, tambah, harap in (
        ('premium tanpa lisensi: flatsome', ('flatsome', True, '2', {'tingkat': 'tinggi'}), 'tidak_bisa'),
        ('premium tanpa lisensi: flatsome', ('flatsome', True, '2', {'tingkat': 'kritis'}), 'belum'),
        ('premium tanpa lisensi: flatsome', ('flatsome', True, '2', {'tingkat': 'sedang', 'dieksploitasi': True}), 'belum'),
        ('premium tanpa lisensi: flatsome', ('kirki', False, '2', {'tingkat': 'rendah'}), 'belum'),
        ('premium tanpa lisensi: flatsome', ('avada', True, '2', {'tingkat': 'rendah'}), 'belum'),
        ('belum ada rilis', ('flatsome', True, '2', {'tingkat': 'tinggi'}), 'belum'),
        ('premium tanpa lisensi: flatsome', None, 'tidak_bisa'),  # rilis perbaikan keluar, tapi tanpa lisensi tak bisa dipasang
        ('belum ada rilis', None, 'belum')):
    premium(LAMA)
    assert c.ambil(H, ['a'], 'Niken', paksa=True) is None and c.tutup(H, 'a', 'tidak_bisa', 'Niken', alasan) is None
    mundur('a', 100)
    s, K = premium(LAMA, tambah) if tambah else premium(LAMA[:3] + ({'tingkat': 'sedang'},))
    c.sesudah_scan(H, s, time.time(), kamus=K)
    assert st('a') == harap, (alasan, tambah, st('a'))

# Jenis alasan: dipilih, atau ditebak dari keterangan; 'lain' wajib keterangan
assert c.ambil(H, ['a'], 'Niken', paksa=True) is None
assert [c.tutup(H, 'a', 'tidak_bisa', 'Niken', x, jenis=j) for x, j in (('', []), ('', ['lain']), ('', ['ngawur']), ('', None))] == ['alasan_wajib'] * 4
assert c.tutup(H, 'a', 'tidak_bisa', 'Niken', 'flatsome', jenis=['rilis', 'lisensi']) is None
assert c.lihat(H)['a']['jenis'] == ['lisensi', 'rilis'] and c.lihat(H)['a']['teks'] == 'premium tanpa lisensi, belum ada rilis perbaikan: flatsome'
assert c.tutup(H, 'a', 'menunggu', 'Niken', 'plugin berbayar: avada') is None and c.lihat(H)['a']['jenis'] == ['lisensi']
assert c.lihat(H)['a']['teks'] == 'plugin berbayar: avada' and c.tebak_jenis('kuota penuh') == ['lain']
# Tinjau: boleh oleh siapa pun, pemegang & waktu status tetap; hilang saat status diubah
t0 = c.lihat(H)['a']['t']
assert c.tinjau(H, 'a', 'Agus') is None
x = c.lihat(H)['a']
assert (x['oleh'], x['t'], x['status']) == ('Niken', t0, 'menunggu') and x['ditinjau'] and x['riwayat'][0]['oleh'] == 'Agus'
assert c.tutup(H, 'a', 'selesai', 'Niken') is None and 'ditinjau' not in c.lihat(H)['a'] and c.tinjau(H, 'a', 'Agus') == 'tak_perlu_ditinjau'

# API
assert c.aksi({'server': H, 'path': 'a', 'aksi': 'ambil'})[1] == 400  # tanpa nama
assert c.aksi({'server': H, 'path': 'a', 'aksi': 'ambil', 'oleh': 'Niken'})[1] == 200
assert c.aksi({'server': H, 'path': 'a', 'aksi': 'tinjau', 'oleh': 'Niken'}) == ({'error': 'tak_perlu_ditinjau'}, 409)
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

# PHP usang: batas tanggal, bisa diambil tanpa kerentanan, dan baru selesai sesudah PHP naik
hari = lambda x: time.mktime(time.strptime(x, '%Y-%m-%d'))  # noqa: E731
assert [c.php_status(v, hari('2026-12-26')) for v in ('7.4', '8.1', '8.2', '8.3', '9.0', '', None)] == ['usang', 'usang', 'segera', '', '', '', '']
assert c.php_status('8.2', hari('2026-12-31') + 3600) == 'segera' and c.php_status('8.2', hari('2027-01-01')) == 'usang'


def php(versi, **ids):
    s = pasang(**ids)
    [x.update(php=versi) for x in s]
    (c.CMS_DIR / 'hasil' / f'{H}.json').write_text(json.dumps({'host': H, 'situs': s}))
    return s


php('7.4', p=[], r=['v1'])
assert c.id_rentan(c.situs(H)[0]) == [] and c.id_tangani(c.situs(H)[0]) == [c.ID_PHP] and c.id_tangani(c.situs(H)[1]) == ['v1']
assert c.aksi({'server': H, 'path': 'p', 'aksi': 'ambil', 'oleh': 'Afif'})[1] == 200 and c.ambil(H, ['r'], 'Niken') is None
mundur('p', 100), mundur('r', 100)
c.sesudah_scan(H, php('7.4', p=[], r=[]), time.time())
assert st('p') == 'dikerjakan' and st('r') == 'selesai'  # r diambil karena plugin: PHP lama tidak menahannya
assert c.tutup(H, 'p', 'selesai', 'Afif') is None
mundur('p', 100)
c.sesudah_scan(H, php('7.4', p=[], r=[]), time.time())
assert st('p') == 'belum' and c.lihat(H)['p']['alasan'] == 'PHP masih usang' and st('r') == 'selesai'
assert c.ambil(H, ['p'], 'Afif') is None
mundur('p', 100)
c.sesudah_scan(H, php('8.3', p=[], r=[]), time.time())
assert st('p') == 'selesai' and c.aksi({'server': H, 'path': 'p', 'aksi': 'ambil', 'oleh': 'Afif'}) == ({'error': 'tidak_rentan'}, 400)

# Agen: php1_select → phpN_release
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
import server_cms_agent as g  # noqa: E402
g.DA_USERS, g.DA_OPSI = str(c.CMS_DIR / 'da'), str(c.CMS_DIR / 'options.conf')
Path(g.DA_OPSI).write_text('php1_release=8.3\nphp4_release=7.4\nphp5_release=no\n')
(c.CMS_DIR / 'da/u/domains').mkdir(parents=True)
for nama, isi in (('a', 'php1_select=4\n'), ('b', 'php1_select=1\n'), ('c', 'domain=c\n'), ('d', 'php1_select=5\n')):
    (c.CMS_DIR / f'da/u/domains/{nama}.conf').write_text(isi)
assert [g.php_domain('u', x) for x in 'abcde'] == ['7.4', '8.3', '8.3', '', '']
print('php ok')

