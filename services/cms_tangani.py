"""Status penanganan situs rentan (/server/cms): siapa sedang mengerjakan, agar tidak dikerjakan dua orang.

Satu berkas TANGANI dipakai bersama dashboard (server_cms.py) dan perintah scripts/cms-tangani (sesi Claude); semua
perubahan lewat _ubah() yang memegang flock, jadi dua orang tak bisa mengambil situs yang sama bersamaan.
Status: belum | dikerjakan | menunggu | selesai | tidak_bisa. 'dikerjakan' kembali ke belum sesudah BATAS_KERJA;
hasil scan menggeser status lewat sesudah_scan().
"""
import fcntl
import json
import re
import time
from pathlib import Path

CMS_DIR = Path('/var/lib/velocity/server-cms')
PROFIL = Path('/var/lib/velocity/dash-login/profil.json')
BATAS_KERJA = 24 * 3600
MAKS_RIWAYAT = 20
TUTUP = ('selesai', 'menunggu', 'tidak_bisa')
WAJIB_ALASAN = ('menunggu', 'tidak_bisa')
# Jenis alasan: {kode: (label, pola di keterangan bebas)}; label & urutan sama dengan ALASAN di ServerCms.vue
JENIS_ALASAN = {'lisensi': ('premium tanpa lisensi', r'lisensi|berbayar'), 'rilis': ('belum ada rilis perbaikan', r'\brilis'),
                'ditutup': ('ditutup di wordpress.org', r'\bditutup'), 'domain': ('domain belum diperpanjang', r'\bdomain'),
                'klien': ('menunggu klien', r'\bklien'), 'lain': ('lainnya', r'(?!)')}
# Akhir dukungan keamanan PHP (php.net/supported-versions); versi di bawah 8.2 sudah habis semua
PHP_HABIS = {'8.2': '2026-12-31', '8.3': '2027-12-31', '8.4': '2028-12-31', '8.5': '2029-12-31'}
PHP_SEGERA = 90 * 86400
ID_PHP = 'php-usang'  # penanda di 'ids': situs diambil karena PHP-nya, bukan karena kerentanan CMS


def _baca():
    try:
        return json.loads((CMS_DIR / 'tangani.json').read_text())
    except FileNotFoundError:
        return {}


def _ubah(kerja):
    """Jalankan kerja(data) di bawah kunci antarproses; ditulis hanya bila kerja mengembalikan None."""
    CMS_DIR.mkdir(parents=True, exist_ok=True)
    with open(CMS_DIR / 'tangani.lock', 'w') as kunci:
        fcntl.flock(kunci, fcntl.LOCK_EX)
        data = _baca()
        tolak = kerja(data)
        if tolak is None:
            tmp = CMS_DIR / 'tangani.tmp'
            tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')))
            tmp.replace(CMS_DIR / 'tangani.json')
        return tolak


def _hasil(host):
    try:
        return json.loads((CMS_DIR / 'hasil' / f'{host}.json').read_text())
    except (OSError, ValueError):
        return {}


def situs(host):
    return _hasil(host).get('situs') or []


def _kunci(t, i, kamus):
    """Pengenal tetap satu kerentanan: komponen + CVE. ID-nya ikut berubah saat wpvulnerability menambah sumber, dan
    28 Des 2026 itu membuka 73 situs sebagai 'kerentanan baru' palsu. Tanpa CVE → ID apa adanya."""
    cve = (kamus.get(i) or {}).get('cve')
    return [f"{'core' if t['jenis'] == 'core' else t['slug']}/{x}" for x in cve] if cve else [i]


def id_rentan(s, kamus=None):
    return sorted({k for t in s.get('temuan') or [] for i in t['id'] for k in _kunci(t, i, kamus or {})})


def php_status(versi, kini=None):
    """'usang' = PHP tanpa tambalan keamanan lagi, 'segera' = habis dalam 90 hari, '' = didukung/tak diketahui."""
    if not versi:
        return ''
    if tuple(int(x) for x in versi.split('.')) < (8, 2):
        return 'usang'
    if versi not in PHP_HABIS:
        return ''
    sisa = time.mktime(time.strptime(PHP_HABIS[versi], '%Y-%m-%d')) + 86400 - (kini or time.time())
    return 'usang' if sisa <= 0 else 'segera' if sisa <= PHP_SEGERA else ''


def id_tangani(s, kamus=None):
    """Alasan situs boleh diambil: kerentanan CMS-nya, atau ID_PHP bila hanya PHP-nya yang usang."""
    return id_rentan(s, kamus) or ([ID_PHP] if php_status(s.get('php')) == 'usang' else [])


def id_buntu(s, kamus):
    """Kerentanan yang belum bisa ditutup dengan update: belum ada rilis perbaikan atau plugin/temanya ditutup."""
    return sorted({k for t in s.get('temuan') or [] for i in t['id'] if t.get('ditutup') or (kamus.get(i) or {}).get('belum_diperbaiki')
                   for k in _kunci(t, i, kamus)})


def _premium_lama(s, e, kamus):
    """(kunci, kunci berat) di komponen premium yang sudah rentan saat situs ditandai tanpa lisensi: update tetap tak bisa dipasang,
    jadi tak membuka ulang status. Berat = kritis atau sudah dieksploitasi, tetap membuka karena mungkin bisa ditambal sendiri."""
    if 'lisensi' not in (e.get('jenis') or []):
        return set(), set()
    dulu = {i.rsplit('/', 1)[0] for i in e.get('ids') or [] if '/' in i}
    semua, berat = set(), set()
    for t in s.get('temuan') or []:
        if t.get('luar') and t['slug'] in dulu:
            for i in t['id']:
                v = kamus.get(i) or {}
                semua.update(_kunci(t, i, kamus))
                if v.get('tingkat') == 'kritis' or v.get('dieksploitasi'):
                    berat.update(_kunci(t, i, kamus))
    return semua, berat


def status(e, kini=None):
    if not e:
        return 'belum'
    if e['status'] == 'dikerjakan' and (kini or time.time()) - e['t'] > BATAS_KERJA:
        return 'belum'
    return e['status']


def tebak_jenis(alasan):
    """Jenis dari keterangan bebas: perintah cms-tangani tanpa --jenis, tab dash lama, dan data sebelum 28 Des 2026."""
    return [k for k, (_, pola) in JENIS_ALASAN.items() if re.search(pola, alasan, re.I)] or ['lain']


def teks_alasan(e):
    """Alasan untuk dibaca orang: label jenis yang belum tersebut di keterangan, lalu keterangannya."""
    alasan = e.get('alasan') or ''
    label = [JENIS_ALASAN[k][0] for k in e.get('jenis') or [] if k != 'lain' and not re.search(JENIS_ALASAN[k][1], alasan, re.I)]
    return ': '.join(x for x in (', '.join(label), alasan) if x)


def _catat(peta, path, st, oleh, lewat, alasan='', ids=None, buntu=(), jenis=()):
    lama = peta.get(path) or {}
    t = int(time.time())
    baris = {'status': st, 'oleh': oleh, 't': t, 'lewat': lewat, 'alasan': alasan, 'jenis': list(jenis)}
    peta[path] = {**baris, 'ids': lama.get('ids', []) if ids is None else ids, 'buntu': list(buntu),
                  'riwayat': ([baris] + (lama.get('riwayat') or []))[:MAKS_RIWAYAT]}


def ambil(host, paths, oleh, lewat='dashboard', paksa=False):
    """Tandai semua path 'dikerjakan' oleh `oleh`. Ada yang dipegang orang lain → tak satu pun berubah dan daftar
    bentrok dikembalikan (kecuali paksa). None = berhasil."""
    hasil = _hasil(host)
    ids = {s['path']: id_tangani(s, hasil.get('kerentanan')) for s in hasil.get('situs') or []}

    def kerja(data):
        peta = data.setdefault(host, {})
        bentrok = [{'path': p, 'status': status(peta.get(p)), 'oleh': peta[p]['oleh'], 't': peta[p]['t'], 'alasan': peta[p].get('alasan', '')}
                   for p in paths if status(peta.get(p)) != 'belum' and peta[p]['oleh'] != oleh]
        if bentrok and not paksa:
            return bentrok
        dari = {b['path']: b['oleh'] for b in bentrok}
        for p in paths:
            _catat(peta, p, 'dikerjakan', oleh, lewat, f'diambil alih dari {dari[p]}' if p in dari else '', ids.get(p, []))
        return None
    return _ubah(kerja)


def tutup(host, path, st, oleh, alasan='', lewat='dashboard', jenis=None):
    """selesai/menunggu/tidak_bisa/lepas oleh pemegang situs itu. None = berhasil, selain itu kode galat."""
    alasan = re.sub(r'\s+', ' ', str(alasan or '')).strip()[:200]
    if st not in TUTUP + ('lepas',):
        return 'aksi_tidak_dikenal'
    if st in WAJIB_ALASAN:
        jenis = [k for k in JENIS_ALASAN if k in jenis] if isinstance(jenis, list) else tebak_jenis(alasan)
        if not jenis or ('lain' in jenis and not alasan):
            return 'alasan_wajib'
    else:
        jenis = []
    hasil = _hasil(host)
    s = next((x for x in hasil.get('situs') or [] if x['path'] == path), {})
    ids, buntu = id_tangani(s, hasil.get('kerentanan')), id_buntu(s, hasil.get('kerentanan') or {})

    def kerja(data):
        peta = data.setdefault(host, {})
        e = peta.get(path)
        if status(e) == 'belum' or e['oleh'] != oleh:
            return 'bukan_pemegang'
        _catat(peta, path, 'belum' if st == 'lepas' else st, oleh, lewat, alasan or ('dilepas' if st == 'lepas' else ''), ids, buntu, jenis)
        return None
    return _ubah(kerja)


def tinjau(host, path, oleh, lewat='dashboard'):
    """Sudah ditinjau dan alasannya masih sama: status & pemegang tetap, hitungan 'perlu ditinjau' mulai dari awal."""
    def kerja(data):
        e = (data.get(host) or {}).get(path)
        if status(e) not in WAJIB_ALASAN:
            return 'tak_perlu_ditinjau'
        e['ditinjau'] = int(time.time())
        e['riwayat'] = ([{'status': e['status'], 'oleh': oleh, 't': e['ditinjau'], 'lewat': lewat, 'alasan': 'ditinjau, masih sama'}]
                        + (e.get('riwayat') or []))[:MAKS_RIWAYAT]
        return None
    return _ubah(kerja)


def sesudah_scan(host, daftar, mulai, lengkap=True, kamus=None):
    """Sesuaikan status dengan hasil scan yang inventarisnya dibaca sejak `mulai`. lengkap=False (sebagian kerentanan
    gagal dicek) → situs tanpa temuan belum tentu bersih, jadi tidak diselesaikan otomatis. tidak_bisa terbuka lagi begitu kerentanan yang dulu buntu punya rilis perbaikan."""
    ids = {s['path']: id_rentan(s, kamus) for s in daftar}
    buntu = {s['path']: id_buntu(s, kamus or {}) for s in daftar}
    per_path = {s['path']: s for s in daftar}
    php_lama = {s['path'] for s in daftar if id_tangani(s) == [ID_PHP]}

    def kerja(data):
        peta, ada = data.get(host) or {}, False
        for path, e in list(peta.items()):
            st = status(e)
            if path not in ids or st == 'belum' or e['t'] >= mulai:
                continue
            kini = ids[path]
            premium, berat = _premium_lama(per_path[path], e, kamus or {})
            if path in php_lama and ID_PHP in (e.get('ids') or []):
                kini = [ID_PHP]  # diambil karena PHP: baru selesai sesudah PHP-nya naik
            if not kini:
                if st == 'selesai' or not lengkap:
                    continue
                _catat(peta, path, 'selesai', e['oleh'], 'scan', 'bersih menurut scan', [])
            elif st == 'selesai':
                _catat(peta, path, 'belum', e['oleh'], 'scan', 'PHP masih usang' if kini == [ID_PHP] else 'scan masih menemukan kerentanan', kini)
            elif st in WAJIB_ALASAN and set(kini) - set(e.get('ids') or []) - (premium - berat):
                _catat(peta, path, 'belum', e['oleh'], 'scan', 'kerentanan baru', kini)
            elif st == 'tidak_bisa' and kamus is not None and set(e.get('buntu') or []) & set(kini) - set(buntu[path]) - premium:
                _catat(peta, path, 'belum', e['oleh'], 'scan', 'rilis perbaikan sudah keluar', kini)
            else:
                continue
            ada = True
        return None if ada else 'tak_berubah'
    _ubah(kerja)


def lihat(host):
    """{path: {status berlaku, oleh, t, alasan, jenis, teks, ditinjau, lewat, riwayat}} untuk halaman."""
    return {p: {**{k: x for k, x in e.items() if k not in ('ids', 'buntu')}, 'status': status(e), 'lewat_batas': status(e) != e['status'],
                'teks': teks_alasan(e), 'riwayat': [{**r, 'teks': teks_alasan(r)} for r in e.get('riwayat') or []]}
            for p, e in (_baca().get(host) or {}).items()}


def aksi(payload):
    """POST /api/servers/cms/tangani {server, path, aksi, alasan, jenis, paksa, oleh}; oleh diganti nama akun login."""
    oleh = re.sub(r'[^\w .-]', '', str(payload.get('oleh') or ''))[:40].strip()
    if not oleh:
        return {'error': 'invalid_oleh'}, 400
    host, path = str(payload.get('server') or ''), str(payload.get('path') or '')
    if not re.fullmatch(r'[\w.-]{1,100}', host):
        return {'error': 'server_tidak_dikenal'}, 400
    s = next((x for x in situs(host) if x['path'] == path), None)
    if not s:
        return {'error': 'path_tidak_sah'}, 400
    if payload.get('aksi') == 'ambil':
        if not id_tangani(s):
            return {'error': 'tidak_rentan'}, 400
        bentrok = ambil(host, [path], oleh, paksa=payload.get('paksa') is True)
        if bentrok:
            return {'error': 'sedang_ditangani', 'bentrok': bentrok, 'tangani': lihat(host)}, 409
    elif payload.get('aksi') == 'tinjau':
        galat = tinjau(host, path, oleh)
        if galat:
            return {'error': galat}, 409
    else:
        galat = tutup(host, path, payload.get('aksi'), oleh, payload.get('alasan'), jenis=payload.get('jenis'))
        if galat:
            return {'error': galat}, 409 if galat == 'bukan_pemegang' else 400
    return {'tangani': lihat(host)}, 200


def nama_akun(sebutan):
    """'niken' → nama tampilan akun VD.net, supaya sama dengan nama yang dicatat dashboard. ValueError bila tak pasti."""
    profil = json.loads(PROFIL.read_text())
    x = sebutan.strip().lower()
    nama = {u: (p.get('nama') or u).strip()[:40].strip() for u, p in profil.items()}
    if x in nama:
        return nama[x]
    cocok = sorted({n for n in nama.values() if x == n.lower() or x in n.lower().split()})
    if len(cocok) != 1:
        raise ValueError(f"nama '{sebutan}' " + (f"cocok dengan: {', '.join(cocok)}" if cocok else f"tidak ada. Akun: {', '.join(sorted(nama))}"))
    return cocok[0]
