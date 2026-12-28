"""Kerentanan CMS (WordPress) server hosting — halaman /server/cms dashboard.

Alur scan (POST /api/servers/cms/scan, thread latar):
1. scripts/server_cms_agent.py dikirim lewat stdin SSH (hanya baca) → daftar instalasi WP + versi inti,
   plugin, tema, dan hasil "CMS Threat" cPGuard (cms.db) sebagai pembanding.
2. Setiap (jenis, slug) dicocokkan dengan basis data publik wpvulnerability.net (gratis, tanpa kunci API;
   feed Wordfence v3 wajib API key). Jawaban di-cache di VULN_DIR 24 jam; gagal ambil → pakai cache lama.
3. Hasil per server disimpan di HASIL_DIR/<host>.json; GET hanya membaca berkas (tanpa SSH).
Scan tidak mengubah apa pun di server klien. Tombol "Perbaiki" (POST /api/servers/cms/perbaiki, per situs atau
per akun; dialognya memanggil /perbaiki/cek dulu) menjalankan scripts/server_cms_perbaiki.py: pengaman (PHP web,
kuota, Kirki MyISAM) → cadangan → WP-CLI update komponen rentan → pulihkan CSS Kirki → cek beranda
(rollback plugin/tema bila 5xx), lalu scan ulang akun itu saja dan hasilnya digabung ke berkas hasil server.
Scan otomatis harian per server (JADWAL, diatur di halaman CMS): kerentanan kritis/tinggi yang BARU dibanding
hasil sebelumnya → Telegram tim server.
"""
import base64
import hashlib
import html
import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cms_tangani

AGEN = Path(__file__).resolve().parent.parent / 'scripts' / 'server_cms_agent.py'
CEK_PHP83 = AGEN.with_name('cek_php83.php')
AGEN_PERBAIKI = AGEN.with_name('server_cms_perbaiki.py')
BATAS_PERBAIKI = 3600
MAKS_PERBAIKI = 30  # situs per sekali jalan (sama dengan batas di agen)
CMS_DIR = Path('/var/lib/velocity/server-cms')
HASIL_DIR = CMS_DIR / 'hasil'
VULN_DIR = CMS_DIR / 'vuln'
RIWAYAT = CMS_DIR / 'riwayat.jsonl'
VULN_TTL = 86400
LUAR = VULN_DIR / 'luar.json'  # {'plugin/slug': [epoch, bool]} — tidak ada di wordpress.org
LUAR_TTL = 7 * 86400
DOMAIN_EXP = CMS_DIR / 'domain-exp.json'  # domain yang terakhir diketahui exp; dipakai saat DNS gagal dijawab
API = 'https://www.wpvulnerability.net'
UA = 'Mozilla/5.0 (X11; Linux x86_64) VelocityDashboard/1.0 (+https://velocitydeveloper.com)'
BATAS_SSH = 900
PEKERJA_API = 6
SUSPEND_DIR = CMS_DIR / 'suspend'  # <host>.json: {akun: {user: {s: bool, t: epoch}}}
PHP83_DIR = CMS_DIR / 'php83'  # <host>.json: {path: hasil 'Cek siap PHP 8.3' terakhir}
JADWAL = CMS_DIR / 'jadwal.json'  # {host: {harian, terakhir}}
JAM_JADWAL = (2, 0)  # WIB, sesudah scan antivirus 01:30
TINGKAT_HURUF = {'c': 'kritis', 'h': 'tinggi', 'm': 'sedang', 'l': 'rendah', 'n': 'rendah'}

_job = {}
_kunci = threading.Lock()
# Antrean job akun/perbaiki (FIFO): dulu ditolak 409 bila ada job berjalan → klik Perbaiki "kadang tidak jalan"
# (scan akun dari sesi lain/cek suspend memegang kunci yang sama). Tetap satu per satu: _gabung_akun menulis tanpa kunci.
_antrean = []
_seq = [0]
_daftar_server = None
_ssh_key_file = None
_kirim_tg = None


def pasang(daftar_server, ssh_key_file, kirim_tg=None):
    """Dipanggil installer_status.py: sumber daftar server hosting, kunci SSH, dan pengirim Telegram tim server."""
    global _daftar_server, _ssh_key_file, _kirim_tg
    _daftar_server, _ssh_key_file, _kirim_tg = daftar_server, ssh_key_file, kirim_tg


# ---------- Versi ----------

def urai_versi(v):
    """'6.8.1' → (6, 8, 1); '2.11.1.2' → (2, 11, 1, 2); '1.0-beta' → (1, 0). Tak terbaca → None."""
    m = re.match(r'\s*v?(\d+(?:\.\d+)*)', str(v or ''))
    if not m:
        return None
    t = [int(x) for x in m.group(1).split('.')]
    while len(t) > 1 and t[-1] == 0:
        t.pop()
    return tuple(t)


def _banding(a, op, b):
    return {'lt': a < b, 'le': a <= b, 'gt': a > b, 'ge': a >= b, 'eq': a == b}.get(op, False)


def terkena(versi, op):
    """op = operator wpvulnerability: min/max_version + min/max_operator + unfixed."""
    v = urai_versi(versi)
    if v is None:
        return False
    if op.get('min_version'):
        mn = urai_versi(op['min_version'])
        if mn is not None and not _banding(v, op.get('min_operator') or 'ge', mn):
            return False
    if op.get('max_version'):
        mx = urai_versi(op['max_version'])
        if mx is not None and not _banding(v, op.get('max_operator') or 'le', mx):
            return False
    elif str(op.get('unfixed')) != '1':
        return False  # tanpa batas atas dan bukan "belum diperbaiki" → data tak lengkap, jangan ditebak
    return True


_BERBAYAR = re.compile(r'\b(pro|premium)\b|\bversion\)', re.I)
_DUA_EDISI = re.compile(r'\b(free|lite)\b|\b(and|&)\b.*\bpro\b|/\s*pro\b', re.I)


# {CVE: (dari, sebelum)} versi yang TIDAK kena menurut catatan CVE/pembuatnya, padahal wpvulnerability menulis rentangnya terlalu lebar
_TAK_KENA = {'CVE-2026-66627': ('0', '2.5.0'),  # GP Premium: Font Library baru ada di 2.5.0 (generatepress.com 29 Mei 2026)
             'CVE-2026-9050': ('6.7.56', '7.0.0'),  # Slider Revolution: 6.0.0-6.7.55 dan 7.0.0-7.0.14
             'CVE-2026-9048': ('0', '7.0.0'), 'CVE-2026-7542': ('0', '7.0.0'), 'CVE-2026-57678': ('0', '7.0.0')}  # hanya jalur 7.x
# mu-plugin tambalan kita → CVE yang ditutupnya; berkasnya hilang dari situs = temuan muncul lagi
_TAMBALAN_MU = {'velocity-tambalan-gp-premium.php': {'CVE-2024-3469'}}


def tak_berlaku(v, versi, mu_plugin):
    """Semua CVE entri ini belum ada di versi terpasang atau sudah ditutup mu-plugin tambalan di situs itu."""
    tutup = {c for m in mu_plugin or [] for c in _TAMBALAN_MU.get(m, ())}
    tutup |= {c for c, (dari, sebelum) in _TAK_KENA.items() if urai_versi(dari) <= (urai_versi(versi) or (9999,)) < urai_versi(sebelum)}
    return bool(v.get('cve')) and set(v['cve']) <= tutup


def edisi_lain(v, nama, versi):
    """Entri khusus edisi Pro/Premium (wpvulnerability memakai slug yang sama dengan edisi gratis wp.org,
    mis. 'Download Manager Pro <= 7.5.5' pada download-manager 3.3.x) → bukan untuk situs ini bila
    nama terpasang tak menyebut edisi berbayar dan batas versinya di jalur mayor lain."""
    if not _BERBAYAR.search(v.get('judul') or '') or _DUA_EDISI.search(v.get('judul') or '') \
            or _BERBAYAR.search(nama or ''):
        return False
    a, b = urai_versi(versi), urai_versi((v.get('op') or {}).get('max_version'))
    return bool(a and b) and b[0] > a[0]


# ---------- Basis data kerentanan ----------

def _ambil_json(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def _normal(v):
    """Satu entri wpvulnerability → bentuk ringkas untuk dashboard."""
    sumber = v.get('source') or []
    cve = [s['id'] for s in sumber if str(s.get('id', '')).startswith('CVE-')]
    # Judul deskriptif dari Wordfence/WPScan/Patchstack, bukan sekadar nomor CVE
    judul = next((s.get('name') for s in sumber if s.get('name') and not str(s.get('name')).startswith('CVE-')), None)
    if not judul:
        # Hanya ada CVE (umum untuk inti WP) → kalimat pertama deskripsinya
        teks = next((s.get('description') for s in sumber if s.get('description')), '') or ''
        judul = re.split(r'(?<=\.)\s', re.sub(r'^\[\w+\]\s*', '', teks.strip()), maxsplit=1)[0] or None
    tautan = next((s.get('link') for s in sumber if 'wordfence.com' in str(s.get('link'))), None) \
        or next((s.get('link') for s in sumber if s.get('link')), None)
    tanggal = max((s.get('date') or '' for s in sumber), default='')
    impak = v.get('impact') if isinstance(v.get('impact'), dict) else {}
    cvss = impak.get('cvss') or impak.get('cvss3') or {}
    try:
        skor = float(cvss.get('score')) if cvss.get('score') not in (None, '') else None
    except (TypeError, ValueError):
        skor = None
    tingkat = TINGKAT_HURUF.get(str(cvss.get('severity') or '')[:1].lower())
    if not tingkat and skor is not None:
        tingkat = 'kritis' if skor >= 9 else 'tinggi' if skor >= 7 else 'sedang' if skor >= 4 else 'rendah'
    jenis_cwe = next((c.get('name') for c in impak.get('cwe') or [] if c.get('name')), None)
    op = v.get('operator') or {}
    perbaiki = None
    if op.get('max_version') and op.get('max_operator') == 'lt':
        perbaiki = op['max_version']
    elif op.get('max_version') and op.get('max_operator') == 'le':
        perbaiki = '> ' + op['max_version']
    ssvc = impak.get('ssvc') or {}
    # uuid entri inti WP sama untuk semua kerentanan satu versi → id dari uuid + sumber
    kid = hashlib.sha1('|'.join([str(v.get('uuid'))] + [str(x.get('id')) for x in sumber]).encode()).hexdigest()[:20]
    return {'id': kid, 'judul': html.unescape(judul or v.get('name') or '-')[:220], 'cve': cve[:4], 'link': tautan,
            'tanggal': tanggal, 'skor': skor, 'tingkat': tingkat or 'tidak_diketahui', 'cwe': jenis_cwe,
            'perbaiki': perbaiki, 'belum_diperbaiki': str(op.get('unfixed')) == '1',
            'dieksploitasi': bool(ssvc.get('kev')) or ssvc.get('exploitation') == 'active',
            'op': {k: op.get(k) for k in ('min_version', 'min_operator', 'max_version', 'max_operator', 'unfixed')}}


def vuln(jenis, slug):
    """(daftar kerentanan ternormalisasi, info) untuk plugin/theme slug atau core versi. Cache disk 24 jam."""
    slug = slug.strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,120}', slug):
        return [], {}
    berkas = VULN_DIR / jenis / f'{slug}.json'
    lama = None
    try:
        lama = json.loads(berkas.read_text())
        if time.time() - lama.get('t', 0) < VULN_TTL:
            return lama['v'], lama.get('info', {})
    except (OSError, ValueError):
        pass
    try:
        d = _ambil_json(f'{API}/{jenis}/{urllib.parse.quote(slug)}/')
    except Exception:
        if lama:
            return lama['v'], lama.get('info', {})
        raise
    data = d.get('data') or {}
    daftar = [_normal(v) for v in data.get('vulnerability') or [] if isinstance(v, dict)]
    info = {'nama': data.get('name'), 'ditutup': bool(data.get('closed')), 'alasan_tutup': data.get('closed_reason')}
    berkas.parent.mkdir(parents=True, exist_ok=True)
    tmp = berkas.with_suffix('.tmp')
    tmp.write_text(json.dumps({'t': int(time.time()), 'v': daftar, 'info': info}, separators=(',', ':')))
    tmp.replace(berkas)
    return daftar, info


def tak_ada_di_wporg(jenis, slug):
    """True bila slug tak dikenal wordpress.org (premium/kustom), False bila ada atau ditutup, None bila gagal dicek."""
    url = f"https://api.wordpress.org/{jenis}s/info/1.2/?action={jenis}_information&request[slug]={urllib.parse.quote(slug)}"
    try:
        try:
            d = _ambil_json(url)
        except urllib.error.HTTPError as e:  # tak ada & ditutup sama-sama HTTP 404 + JSON error
            d = json.loads(e.read())
    except Exception:  # noqa: BLE001
        return None
    galat = str(d.get('error') or '').lower() if isinstance(d, dict) else None
    return True if galat and 'not found' in galat else False if galat in ('', 'closed') else None


def luar_wporg(komponen):
    """{(jenis, slug)} yang tidak ada di wordpress.org; cache disk 7 hari, gagal dicek → tidak ditandai."""
    try:
        simpan = json.loads(LUAR.read_text())
    except (OSError, ValueError):
        simpan = {}
    batas = time.time() - LUAR_TTL
    perlu = [k for k in komponen if simpan.get('/'.join(k), [0])[0] < batas]
    with ThreadPoolExecutor(PEKERJA_API) as ex:
        for k, luar in zip(perlu, ex.map(lambda k: tak_ada_di_wporg(*k), perlu)):
            if luar is not None:
                simpan['/'.join(k)] = [int(time.time()), luar]
    if perlu:
        LUAR.parent.mkdir(parents=True, exist_ok=True)
        tmp = LUAR.with_suffix('.tmp')
        tmp.write_text(json.dumps(simpan, separators=(',', ':')))
        tmp.replace(LUAR)
    return {k for k in komponen if simpan.get('/'.join(k), [0, False])[1]}


_ZONA_REGISTRY = re.compile(r'^([a-z0-9-]+|(ac|biz|co|desa|go|mil|my|net|or|ponpes|sch|web)\.id)\.$')


def nx_registry(jawaban):
    """Jawaban dig: NXDOMAIN yang datang dari zona registry (com., co.id.) = domainnya sendiri tak ada lagi;
    NXDOMAIN dari zona domain itu sendiri hanya berarti subdomainnya belum dibuat."""
    soa = re.search(r'^([^;\s]\S*)\s+\d+\s+IN\s+SOA\s', jawaban, re.M)
    return 'status: NXDOMAIN' in jawaban and bool(soa and _ZONA_REGISTRY.match(soa.group(1).lower()))


def domain_exp(domain):
    """Domain hilang dari registry (habis masa aktif, dilepas, atau ditahan registrar). None bila tak terjawab."""
    try:
        jawaban = subprocess.run(['dig', '+time=3', '+tries=2', '@8.8.8.8', '-t', 'NS', '-q', domain],
                                 capture_output=True, text=True, timeout=15, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return nx_registry(jawaban) if re.search(r'status: (NOERROR|NXDOMAIN)', jawaban) else None


def domain_habis(domain):
    """{domain} yang exp. DNS tak terjawab → pakai keadaan terakhir, supaya gangguan DNS sesaat tak mengubah hitungan
    dan tak mengirim Telegram 'kerentanan baru' palsu."""
    try:
        lama = set(json.loads(DOMAIN_EXP.read_text()))
    except (OSError, ValueError):
        lama = set()
    with ThreadPoolExecutor(12) as ex:
        hasil = dict(zip(domain, ex.map(domain_exp, domain)))
    habis = {d for d, x in hasil.items() if x or (x is None and d in lama)}
    baru = (lama - set(domain)) | habis
    if baru != lama:
        DOMAIN_EXP.parent.mkdir(parents=True, exist_ok=True)
        tmp = DOMAIN_EXP.with_suffix('.tmp')
        tmp.write_text(json.dumps(sorted(baru)))
        tmp.replace(DOMAIN_EXP)
    return habis


def versi_wp_terbaru():
    berkas = VULN_DIR / 'core-terbaru.json'
    try:
        lama = json.loads(berkas.read_text())
        if time.time() - lama['t'] < 6 * 3600:
            return lama['versi']
    except (OSError, ValueError, KeyError):
        lama = None
    try:
        d = _ambil_json('https://api.wordpress.org/core/version-check/1.7/')
        versi = (d.get('offers') or [{}])[0].get('current')
    except Exception:
        return lama['versi'] if lama else None
    if versi:
        berkas.parent.mkdir(parents=True, exist_ok=True)
        berkas.write_text(json.dumps({'t': int(time.time()), 'versi': versi}))
    return versi


# ---------- Scan ----------

def _ssh(srv, key):
    return ['ssh', '-i', str(key), '-p', str(srv['port']), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
            '-o', 'ServerAliveInterval=30', '-o', 'StrictHostKeyChecking=accept-new', f"{srv['user']}@{srv['host']}",
            'command -v python3 >/dev/null && exec nice -n 15 ionice -c3 python3 - || exec /usr/libexec/platform-python -']


def _inventaris(srv, key, user=None):
    return _agen(srv, key, {'aksi': 'inventaris', 'user': user} if user else {'aksi': 'inventaris'})


def _agen(srv, key, perintah):
    sandi = base64.b64encode(json.dumps(perintah).encode()).decode()
    cmd = _ssh(srv, key)
    try:
        r = subprocess.run(cmd, input=f"{AGEN.read_text()}\njalankan('{sandi}')\n", capture_output=True, text=True,
                           timeout=BATAS_SSH, check=False)
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': 'timeout'}
    try:
        return json.loads((r.stdout or '').strip().splitlines()[-1])
    except (ValueError, IndexError):
        pesan = (r.stderr or '').strip().splitlines()
        return {'ok': False, 'error': (pesan[-1] if pesan else f'exit_{r.returncode}')[:200]}


def _cocokkan(job, inv):
    """Tambahkan 'temuan' ke setiap situs + kamus kerentanan bersama. Kembalikan (situs, kerentanan, galat_api)."""
    situs = inv['situs']
    perlu = set()
    for s in situs:
        perlu.add(('core', s['versi']))
        perlu.update(('plugin', p['slug'].lower()) for p in s['plugin'])
        perlu.update(('theme', t['slug'].lower()) for t in s['tema'])
    perlu = sorted(perlu)
    hasil, galat = {}, []
    job['kemajuan'] = {'tahap': 'kerentanan', 'ke': 0, 'dari': len(perlu)}

    def satu(k):
        try:
            hasil[k] = vuln(*k)
        except Exception as e:  # noqa: BLE001
            galat.append(f'{k[0]}/{k[1]}: {e}'[:160])
        job['kemajuan']['ke'] += 1
    with ThreadPoolExecutor(PEKERJA_API) as ex:
        list(ex.map(satu, perlu))

    kamus = {}
    for s in situs:
        temuan = []
        komponen = [('core', s['versi'], 'WordPress', s['versi'])] \
            + [('plugin', p['slug'].lower(), p['nama'], p['versi']) for p in s['plugin']] \
            + [('theme', t['slug'].lower(), t['nama'], t['versi']) for t in s['tema']]
        for jenis, slug, nama, versi in komponen:
            daftar, info = hasil.get((jenis, slug), ([], {}))
            # Inti: endpoint per versi → semua entri berlaku; plugin/tema: cek rentang versi
            kena = daftar if jenis == 'core' else [v for v in daftar
                                                   if terkena(versi, v['op']) and not edisi_lain(v, nama, versi)
                                                   and not tak_berlaku(v, versi, s.get('mu_plugin'))]
            if not kena and not info.get('ditutup'):
                continue
            for v in kena:
                kamus[v['id']] = {k: x for k, x in v.items() if k != 'op'}
            temuan.append({'jenis': jenis, 'slug': slug, 'nama': nama, 'versi': versi, 'id': [v['id'] for v in kena],
                           'ditutup': info.get('ditutup') and jenis != 'core', 'alasan_tutup': info.get('alasan_tutup')})
        s['temuan'] = temuan
    # Catatan untuk situs bertemuan: kenapa Perbaiki tak akan berhasil/tak perlu (plugin luar wordpress.org, domain exp)
    luar = luar_wporg({(t['jenis'], t['slug']) for s in situs for t in s['temuan']
                       if t['id'] and t['jenis'] != 'core' and not t['ditutup']})
    habis = domain_habis(sorted({s['domain'] for s in situs if s['temuan']}))
    for s in situs:
        s['domain_exp'] = s['domain'] in habis
        for t in s['temuan']:
            t['luar'] = (t['jenis'], t['slug']) in luar
    return situs, kamus, galat


def _ringkas(data):
    """Angka per server. Rentan & tingkatnya hanya situs berdomain aktif; yang domainnya exp dihitung di 'domain_exp'."""
    kamus = data.get('kerentanan') or {}
    out = {'situs': 0, 'rentan': 0, 'kritis': 0, 'tinggi': 0, 'sedang': 0, 'rendah': 0, 'tidak_diketahui': 0,
           'kerentanan': 0, 'inti_usang': 0, 'ditutup': 0, 'cpg_rentan': 0, 'inti_hilang': 0, 'domain_exp': 0}
    terbaru = urai_versi(data.get('wp_terbaru'))
    for s in data.get('situs') or []:
        out['situs'] += 1
        ids = [i for t in s.get('temuan', []) for i in t['id']]
        if ids and s.get('domain_exp'):
            out['domain_exp'] += 1
        elif ids:
            out['rentan'] += 1
            tk = [kamus.get(i, {}).get('tingkat', 'tidak_diketahui') for i in ids]
            for nama in ('kritis', 'tinggi', 'sedang', 'rendah', 'tidak_diketahui'):
                if nama in tk:
                    out[nama] += 1
                    break
        out['kerentanan'] += 0 if s.get('domain_exp') else len(ids)
        out['ditutup'] += sum(1 for t in s.get('temuan', []) if t.get('ditutup'))
        if terbaru and (urai_versi(s['versi']) or ()) < terbaru:
            out['inti_usang'] += 1
        if s.get('inti_hilang') and not s.get('suspend'):
            out['inti_hilang'] += 1
        # PHP dihitung terpisah dari 'rentan'; kunci baru ada bila scan sudah membaca versi PHP (tanpa kunci = belum dicek)
        if s.get('php'):
            out.setdefault('php_usang', 0)
            out.setdefault('php_segera', 0)
            st = cms_tangani.php_status(s['php'])
            if st and not s.get('domain_exp') and not s.get('suspend'):
                out['php_' + st] += 1
    for c in (data.get('cpguard') or {}).get('situs') or []:
        if str(c.get('rating') or 'safe').lower() != 'safe':
            out['cpg_rentan'] += 1
    return out


def _catat(baris):
    CMS_DIR.mkdir(parents=True, exist_ok=True)
    with open(RIWAYAT, 'a') as f:
        f.write(json.dumps(baris, separators=(',', ':')) + '\n')


def _kerja(job, servers, key):
    try:
        job['kemajuan'] = {'tahap': 'inventaris', 'ke': 0, 'dari': len(servers)}
        inv = {}

        def ambil(srv):
            inv[srv['host']] = _inventaris(srv, key)
            job['kemajuan']['ke'] += 1
        utas = [threading.Thread(target=ambil, args=(s,), daemon=True) for s in servers]
        for t in utas:
            t.start()
        for t in utas:
            t.join(BATAS_SSH + 30)
        wp_terbaru = versi_wp_terbaru()
        gabung = {'situs': [s for h in inv.values() if h.get('ok') for s in h['situs']]}
        situs, kamus, galat = _cocokkan(job, gabung) if gabung['situs'] else ([], {}, [])
        HASIL_DIR.mkdir(parents=True, exist_ok=True)
        hasil = []
        for srv in servers:
            h = inv.get(srv['host']) or {'ok': False, 'error': 'timeout'}
            if not h.get('ok'):
                hasil.append({'host': srv['host'], 'server': srv['name'], 'ok': False, 'error': h.get('error')})
                continue
            punya = h['situs']  # dict yang sama dengan di `situs`, sudah diberi 'temuan' oleh _cocokkan
            lama = _baca_hasil(srv['host'])
            dipakai = {i for s in punya for t in s['temuan'] for i in t['id']}
            data = {'host': srv['host'], 'server': srv['name'], 'diambil': int(time.time()), 'oleh': job['oleh'],
                    'detik_ssh': h.get('detik'), 'terpotong': h.get('terpotong'), 'wp_terbaru': wp_terbaru,
                    'situs': punya, 'kerentanan': {i: kamus[i] for i in dipakai}, 'cpguard': h.get('cpguard'),
                    'cpguard_jalan': h.get('cpguard_jalan'), 'galat_api': galat[:30]}
            data['ringkas'] = _ringkas(data)
            tmp = HASIL_DIR / f".{srv['host']}.tmp"
            tmp.write_text(json.dumps(data, separators=(',', ':')))
            tmp.replace(HASIL_DIR / f"{srv['host']}.json")
            hasil.append({'host': srv['host'], 'server': srv['name'], 'ok': True, **data['ringkas']})
            cms_tangani.sesudah_scan(srv['host'], punya, job['mulai'], not galat, kamus)
            if job.get('jadwal'):
                _notif_baru(srv['name'], lama, data)
        job.update(status='selesai', selesai=int(time.time()), hasil=hasil, galat_api=len(galat))
    except Exception as e:  # noqa: BLE001
        job.update(status='gagal', selesai=int(time.time()), error=str(e)[:200])
    if job.get('jadwal'):
        gagal = [h['server'] for h in job.get('hasil') or [] if not h.get('ok')] or ([] if job['status'] == 'selesai' else job['server'])
        if _kirim_tg:
            # gerbang notif: hitungan gagal berturut-turut per server (KIRIM bila 3x atau >24 jam), reset bila berhasil
            import gerbang_notif
            for h in job.get('hasil') or []:
                if h.get('ok'):
                    gerbang_notif.sukses('cms_gagal', h['server'])
            for nama in gagal:
                galat = next((h.get('error') for h in job.get('hasil') or [] if h['server'] == nama), None) or job.get('error') or 'SSH'
                _kirim_tg(f"⚠️ <b>Scan CMS terjadwal gagal</b>: {html.escape(nama)} ({html.escape(str(galat))}).",
                          'cms_gagal', nama, '', {'error': str(galat)[:100]})
    _catat({k: job.get(k) for k in ('id', 'mulai', 'selesai', 'oleh', 'target', 'status', 'error', 'hasil', 'galat_api')})


def _kritis(data):
    """{(path, slug, CVE atau id): (domain, nama, versi, tingkat, judul)} untuk kerentanan kritis/tinggi di situs berdomain aktif."""
    kamus = (data or {}).get('kerentanan') or {}
    out = {}
    for s in (data or {}).get('situs') or []:
        for t in [] if s.get('domain_exp') else s.get('temuan', []):
            for i in t['id']:
                v = kamus.get(i, {})
                if v.get('tingkat') in ('kritis', 'tinggi'):
                    out[(s['path'], t['slug'], '|'.join(sorted(v.get('cve') or [])) or i)] = (s.get('domain') or s['path'], t['nama'], t['versi'], v['tingkat'], v.get('judul') or i)
    return out


def _notif_baru(nama, lama, baru):
    if not _kirim_tg:
        return
    sebelum = _kritis(lama)
    tambah = [v for k, v in _kritis(baru).items() if k not in sebelum]
    if not tambah:
        return
    kritis = sum(1 for v in tambah if v[3] == 'kritis')
    import velocityguard  # impor lambat (hindari impor melingkar)
    vp = sorted({v[4] for v in tambah if v[3] == 'kritis' and velocityguard.kandidat_patch(v[4])})
    _kirim_tg('\n'.join([f'🛡️ <b>VelocityGuard · Kerentanan CMS baru di {html.escape(nama)}</b>',
                         f'{len(tambah)} kerentanan kritis/tinggi baru: {kritis} kritis, {len(tambah) - kritis} tinggi',
                         '', f'https://dash.velocity.ai.id/server/cms?s={urllib.parse.quote(nama)}', 'Perbarui plugin/tema terkait (manual).']
                        + ([f'🧩 {len(vp)} kritis tanpa login (kandidat virtual patch WAF).'] if vp else [])),
              'cms_baru', nama, '|'.join(vp)[:200], {'baru': len(tambah), 'kritis': kritis, 'kritis_vp': len(vp)})


def _id():
    _seq[0] += 1
    return f"{time.strftime('%Y%m%d-%H%M%S')}-{_seq[0] % 1000:03d}"


def _bungkus(job, kerja, args):
    """Jalankan job lalu mulai job antrean berikutnya (juga bila job ini gagal)."""
    try:
        kerja(job, *args)
    finally:
        with _kunci:
            lanjut = _antrean.pop(0) if _antrean else None
            if lanjut:
                lanjut[0].update(status='berjalan', mulai=int(time.time()))
        if lanjut:
            threading.Thread(target=_bungkus, args=lanjut, daemon=True).start()


def _jalan_atau_antre(job, kerja, args):
    """Mulai job akun/perbaiki sekarang, atau masukkan ke antrean bila ada job lain berjalan."""
    with _kunci:
        sibuk = bool(_antrean) or any(j['status'] == 'berjalan' for j in _job.values())
        job['status'] = 'antre' if sibuk else 'berjalan'
        _job[job['id']] = job
        if sibuk:
            _antrean.append((job, kerja, args))
            job['antrean_ke'] = len(_antrean)
            return
    threading.Thread(target=_bungkus, args=(job, kerja, args), daemon=True).start()


def _sama_di_antrean(jenis, host, user):
    return next((j for j, _, _ in _antrean if j.get('jenis') == jenis and j['target'] == host and j.get('user') == user), None)


def _mulai(servers, key, oleh, target, jadwal=False):
    job = {'id': _id(), 'mulai': int(time.time()), 'oleh': oleh, 'status': 'berjalan',
           'target': target, 'server': [s['name'] for s in servers]}
    if jadwal:
        job['jadwal'] = True
    with _kunci:
        if _antrean or any(j['status'] == 'berjalan' for j in _job.values()):
            return None
        _job[job['id']] = job
    threading.Thread(target=_bungkus, args=(job, _kerja, (servers, key)), daemon=True).start()
    return job


def jadwal_baca():
    try:
        return json.loads(JADWAL.read_text())
    except (OSError, ValueError):
        return {}


def _jadwal_tulis(data):
    CMS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = JADWAL.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(JADWAL)


def jadwal_atur(payload):
    oleh = re.sub(r'[^\w .-]', '', str(payload.get('oleh') or ''))[:40].strip()
    if not oleh:
        return {'error': 'invalid_oleh'}, 400
    if not any(s['host'] == payload.get('server') for s in _daftar_server()):
        return {'error': 'server_tidak_dikenal'}, 400
    with _kunci:
        data = jadwal_baca()
        j = data.setdefault(payload['server'], {})
        j.update(harian=bool(payload.get('harian')), oleh=oleh, diubah=int(time.time()))
        _jadwal_tulis(data)
    return {'ok': True, 'jadwal': data}, 200


def jadwal_jalan():
    """Thread installer_status: tiap menit, sesudah JAM_JADWAL, scan server berjadwal yang belum di-scan hari ini."""
    while True:
        try:
            kini = time.localtime()
            tanda = time.strftime('%Y-%m-%d', kini)
            data = jadwal_baca()
            servers = [s for s in _daftar_server() if (data.get(s['host']) or {}).get('harian')
                       and (data.get(s['host']) or {}).get('terakhir') != tanda]
            key = _ssh_key_file()
            if (kini.tm_hour, kini.tm_min) >= JAM_JADWAL and servers and key and \
                    _mulai(servers, key, 'Jadwal harian', servers[0]['host'] if len(servers) == 1 else 'semua', True):
                with _kunci:
                    data = jadwal_baca()
                    for s in servers:
                        data.setdefault(s['host'], {})['terakhir'] = tanda
                    _jadwal_tulis(data)
        except Exception as e:  # noqa: BLE001
            print(f'jadwal cms: {e}')
        time.sleep(60)


def scan_mulai(payload):
    oleh = re.sub(r'[^\w .-]', '', str(payload.get('oleh') or ''))[:40].strip()
    if not oleh:
        return {'error': 'invalid_oleh'}, 400
    semua = _daftar_server()
    target = payload.get('server') or 'semua'
    servers = semua if target == 'semua' else [s for s in semua if s['host'] == target]
    if not servers:
        return {'error': 'server_tidak_dikenal'}, 400
    key = _ssh_key_file()
    if not key:
        return {'error': 'kunci_ssh_installer_tidak_ada'}, 500
    job = _mulai(servers, key, oleh, target)
    if not job:
        return {'error': 'scan_sedang_jalan'}, 409
    return job, 200


# ---------- Perbaiki (mengubah situs klien) ----------

def _rencana(data, user, minta):
    """Saring permintaan halaman ke komponen yang benar-benar rentan menurut hasil scan tersimpan.
    Slug dikembalikan ke nama folder asli (temuan menyimpan huruf kecil)."""
    punya = {s['path']: s for s in (data or {}).get('situs') or [] if s.get('user') == user}
    out = []
    for m in minta if isinstance(minta, list) else []:
        s = punya.get((m or {}).get('path')) if isinstance(m, dict) else None
        if not s:
            continue
        rentan = {(x['jenis'], x['slug']) for x in s.get('temuan', []) if x['id'] and not x.get('ditutup')}
        asli = {('plugin', p['slug'].lower()): p['slug'] for p in s['plugin']} | {('theme', x['slug'].lower()): x['slug'] for x in s['tema']}
        plugin = sorted({asli[('plugin', str(x).lower())] for x in m.get('plugin') or []
                         if ('plugin', str(x).lower()) in rentan and ('plugin', str(x).lower()) in asli})
        tema = sorted({asli[('theme', str(x).lower())] for x in m.get('tema') or []
                       if ('theme', str(x).lower()) in rentan and ('theme', str(x).lower()) in asli})
        # Inti: 'minor' hanya bila versinya rentan; 'terbaru' bila lebih lama dari rilis terbaru; 'cek' = dialog menilai keduanya
        mode = 'minor' if m.get('core') is True else m.get('core')
        usang = (urai_versi(s['versi']) or ()) < (urai_versi((data or {}).get('wp_terbaru')) or ())
        inti_rentan = ('core', s['versi']) in rentan
        core = mode if (mode == 'minor' and inti_rentan) or (mode == 'terbaru' and usang) or (mode == 'cek' and (inti_rentan or usang)) else False
        if plugin or tema or core:
            out.append({'path': s['path'], 'domain': s['domain'], 'sub': s.get('sub') or '', 'plugin': plugin, 'tema': tema, 'core': core,
                        **({'induk': s['induk']} if s.get('induk') else {})})
    return out[:MAKS_PERBAIKI]


def _gabung_akun(job, srv, user, inv, mulai):
    """Ganti baris situs `user` di hasil server dengan hasil scan ulang akun itu, lalu hitung ulang ringkasan."""
    baru, kamus_baru, galat = _cocokkan(job, {'situs': inv['situs']})
    # Tanpa kunci tambahan: job berjalan (scan/perbaiki) selalu hanya satu, jadi berkas hasil tak ditulis bersamaan
    lama = _baca_hasil(srv['host']) or {'host': srv['host'], 'server': srv['name'], 'situs': [], 'kerentanan': {}}
    situs = [s for s in lama.get('situs') or [] if s.get('user') != user] + baru
    kamus = {**(lama.get('kerentanan') or {}), **kamus_baru}
    dipakai = {i for s in situs for x in s.get('temuan', []) for i in x['id']}
    data = {**lama, 'situs': situs, 'kerentanan': {i: kamus[i] for i in dipakai if i in kamus},
            # Waktu & pelaku scan server tetap milik scan penuh; 'diperbarui' = kunci cache halaman
            'diambil': lama.get('diambil') or int(time.time()), 'oleh': lama.get('oleh') or job['oleh'], 'diperbarui': int(time.time()),
            'wp_terbaru': versi_wp_terbaru() or lama.get('wp_terbaru')}
    data['ringkas'] = _ringkas(data)
    HASIL_DIR.mkdir(parents=True, exist_ok=True)
    tmp = HASIL_DIR / f".{srv['host']}.tmp"
    tmp.write_text(json.dumps(data, separators=(',', ':')))
    tmp.replace(HASIL_DIR / f"{srv['host']}.json")
    cms_tangani.sesudah_scan(srv['host'], baru, mulai, not galat, kamus_baru)
    return data, galat


def _kerja_perbaiki(job, srv, key, rencana):
    user = job['user']
    try:
        job['kemajuan'] = {'tahap': 'perbaiki', 'ke': 0, 'dari': len(rencana), 'domain': rencana[0]['domain']}
        sandi = base64.b64encode(json.dumps({'aksi': 'perbaiki', 'user': user, 'situs': rencana, 'oleh': job['oleh']}).encode()).decode()
        proses = subprocess.Popen(_ssh(srv, key), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        pengawas = threading.Timer(BATAS_PERBAIKI, proses.kill)
        pengawas.start()
        try:
            proses.stdin.write(f"{AGEN_PERBAIKI.read_text()}\njalankan('{sandi}')\n")
            proses.stdin.close()
            akhir = None
            for baris in proses.stdout:
                try:
                    obj = json.loads(baris)
                except ValueError:
                    continue
                if 'situs' in obj and isinstance(obj['situs'], dict):
                    job['situs'].append(obj['situs'])
                    ke = obj.get('ke', len(job['situs']))
                    job['kemajuan'] = {'tahap': 'perbaiki', 'ke': ke, 'dari': len(rencana),
                                       'domain': rencana[min(ke, len(rencana) - 1)]['domain']}
                else:
                    akhir = obj
            galat_ssh = proses.stderr.read()
            proses.wait()
        finally:
            pengawas.cancel()
        if not akhir or not akhir.get('ok'):
            job['error'] = (akhir or {}).get('error') or ((galat_ssh or '').strip().splitlines() or [f'exit_{proses.returncode}'])[-1][:200]
        # Scan ulang akun itu walau sebagian gagal, agar status di halaman sesuai keadaan sebenarnya
        job['kemajuan'] = {'tahap': 'inventaris', 'ke': 0, 'dari': 1}
        mulai = int(time.time())
        inv = _inventaris(srv, key, user)
        if not inv.get('ok'):
            raise RuntimeError(f"scan ulang gagal: {inv.get('error')}")
        data, galat = _gabung_akun(job, srv, user, inv, mulai)
        sisa = [s for s in data['situs'] if s.get('user') == user]
        job.update(status='gagal' if job.get('error') else 'selesai', selesai=int(time.time()), galat_api=len(galat),
                   hasil=[{'host': srv['host'], 'server': srv['name'], 'ok': True, **data['ringkas']}],
                   akun={'situs': len(sisa), 'rentan': sum(1 for s in sisa if any(x['id'] for x in s['temuan']))})
    except Exception as e:  # noqa: BLE001
        job.update(status='gagal', selesai=int(time.time()), error=str(e)[:200])
    _catat({k: job.get(k) for k in ('id', 'jenis', 'mulai', 'selesai', 'oleh', 'target', 'user', 'status', 'error', 'hasil', 'akun', 'situs', 'galat_api')})


def _kerja_akun(job, srv, key):
    user = job['user']
    try:
        job['kemajuan'] = {'tahap': 'inventaris', 'ke': 0, 'dari': 1}
        mulai = int(time.time())
        inv = _inventaris(srv, key, user)
        if not inv.get('ok'):
            raise RuntimeError(f"scan akun gagal: {inv.get('error')}")
        data, galat = _gabung_akun(job, srv, user, inv, mulai)
        sisa = [s for s in data['situs'] if s.get('user') == user]
        job.update(status='selesai', selesai=int(time.time()), galat_api=len(galat),
                   hasil=[{'host': srv['host'], 'server': srv['name'], 'ok': True, **data['ringkas']}],
                   akun={'situs': len(sisa), 'rentan': sum(1 for s in sisa if any(x['id'] for x in s['temuan']))})
    except Exception as e:  # noqa: BLE001
        job.update(status='gagal', selesai=int(time.time()), error=str(e)[:200])
    _catat({k: job.get(k) for k in ('id', 'jenis', 'mulai', 'selesai', 'oleh', 'target', 'user', 'status', 'error', 'hasil', 'akun', 'galat_api')})


def scan_akun_mulai(payload):
    """POST /api/servers/cms/scan/akun {server, user, oleh?}: scan ulang satu akun (hanya baca), mis. sesudah
    dikerjakan manual di luar dashboard; hasilnya digabung ke berkas hasil server."""
    srv = next((s for s in _daftar_server() if s['host'] == payload.get('server')), None)
    if not srv:
        return {'error': 'server_tidak_dikenal'}, 400
    user = str(payload.get('user') or '')
    if not re.match(r'^[a-z_][a-z0-9_-]{0,31}$', user):
        return {'error': 'akun_tidak_sah'}, 400
    oleh = re.sub(r'[^\w .-]', '', str(payload.get('oleh') or ''))[:40].strip() or 'dashboard'
    key = _ssh_key_file()
    if not key:
        return {'error': 'kunci_ssh_installer_tidak_ada'}, 500
    with _kunci:
        sudah = _sama_di_antrean('akun', srv['host'], user)
    if sudah:  # permintaan ganda akun yang sama cukup sekali
        return sudah, 200
    job = {'id': _id(), 'jenis': 'akun', 'mulai': int(time.time()), 'oleh': oleh,
           'target': srv['host'], 'server': [srv['name']], 'user': user}
    _jalan_atau_antre(job, _kerja_akun, (srv, key))
    return job, 200


def _validasi_perbaiki(payload):
    """(srv, user, rencana, None) atau (None, None, None, (galat, kode))."""
    srv = next((s for s in _daftar_server() if s['host'] == payload.get('server')), None)
    if not srv:
        return None, None, None, ({'error': 'server_tidak_dikenal'}, 400)
    user = str(payload.get('user') or '')
    if not re.match(r'^[a-z_][a-z0-9_-]{0,31}$', user):
        return None, None, None, ({'error': 'akun_tidak_sah'}, 400)
    rencana = _rencana(_baca_hasil(srv['host']), user, payload.get('situs'))
    if not rencana:
        return None, None, None, ({'error': 'tidak_ada_yang_diperbaiki'}, 400)
    return srv, user, rencana, None


def perbaiki_cek(payload):
    """POST /api/servers/cms/perbaiki/cek: pengaman (PHP web, kuota, MyISAM Kirki, CSS Kirki) per situs tanpa
    mengubah apa pun — ditampilkan di dialog konfirmasi. Agen yang sama mengulang pemeriksaan saat perbaikan."""
    srv, user, rencana, galat = _validasi_perbaiki(payload)
    if galat:
        return galat
    key = _ssh_key_file()
    if not key:
        return {'error': 'kunci_ssh_installer_tidak_ada'}, 500
    sandi = base64.b64encode(json.dumps({'aksi': 'cek', 'user': user, 'situs': rencana}).encode()).decode()
    try:
        r = subprocess.run(_ssh(srv, key), input=f"{AGEN_PERBAIKI.read_text()}\njalankan('{sandi}')\n", capture_output=True,
                           text=True, timeout=300, check=False)
        hasil = json.loads((r.stdout or '').strip().splitlines()[-1])
    # 422, bukan 502/504: Cloudflare/gerbang dash mengganti body 5xx dengan halaman galatnya sendiri (JSON hilang)
    except subprocess.TimeoutExpired:
        return {'error': 'timeout'}, 422
    except (ValueError, IndexError):
        return {'error': ((r.stderr or '').strip().splitlines() or [f'exit_{r.returncode}'])[-1][:200]}, 422
    if not hasil.get('ok'):
        return hasil, 422
    return {**hasil, 'rencana': rencana}, 200


def perbaiki_mulai(payload):
    """POST /api/servers/cms/perbaiki {server, user, situs: [{path, plugin:[slug], tema:[slug], core}], oleh, paksa?}.
    Situsnya otomatis ditandai dikerjakan `oleh`; dipegang orang lain → 409 kecuali paksa (dialog sudah dikonfirmasi)."""
    oleh = re.sub(r'[^\w .-]', '', str(payload.get('oleh') or ''))[:40].strip()
    if not oleh:
        return {'error': 'invalid_oleh'}, 400
    srv, user, rencana, galat = _validasi_perbaiki(payload)
    if galat:
        return galat
    key = _ssh_key_file()
    if not key:
        return {'error': 'kunci_ssh_installer_tidak_ada'}, 500
    with _kunci:
        if _sama_di_antrean('perbaiki', srv['host'], user) or any(
                j['status'] == 'berjalan' and j.get('jenis') == 'perbaiki' and j['target'] == srv['host'] and j.get('user') == user
                for j in _job.values()):
            return {'error': 'akun_sedang_diperbaiki'}, 409
    bentrok = cms_tangani.ambil(srv['host'], [r['path'] for r in rencana], oleh, paksa=payload.get('paksa') is True)
    if bentrok:
        return {'error': 'sedang_ditangani', 'bentrok': bentrok}, 409
    job = {'id': _id(), 'jenis': 'perbaiki', 'mulai': int(time.time()), 'oleh': oleh,
           'target': srv['host'], 'server': [srv['name']], 'user': user, 'rencana': rencana, 'situs': []}
    _jalan_atau_antre(job, _kerja_perbaiki, (srv, key, rencana))
    return job, 200


def _baca_hasil(host):
    try:
        return json.loads((HASIL_DIR / f'{host}.json').read_text())
    except (OSError, ValueError):
        return None


def ringkasan():
    """GET /api/servers/cms: ringkas per server dari berkas hasil (tanpa SSH) + job berjalan."""
    out = []
    for s in _daftar_server():
        d = _baca_hasil(s['host'])
        item = {'host': s['host'], 'name': s['name']}
        if d:
            item.update(diambil=d['diambil'], diperbarui=d.get('diperbarui'), oleh=d.get('oleh'), ringkas=d.get('ringkas'), cpguard_jalan=d.get('cpguard_jalan'),
                        wp_terbaru=d.get('wp_terbaru'))
        out.append(item)
    berjalan = next((j for j in _job.values() if j['status'] == 'berjalan'), None)
    terakhir = max((j for j in _job.values() if j['status'] != 'antre'), key=lambda j: j['mulai'], default=None)
    antrean = [{k: j.get(k) for k in ('id', 'jenis', 'user', 'target', 'server', 'oleh')} for j, _, _ in _antrean]
    return {'servers': out, 'job': berjalan or terakhir, 'antrean': antrean, 'sumber': API, 'jadwal': jadwal_baca(), 'jam_jadwal': '%02d:%02d' % JAM_JADWAL}


def _perbaikan_terakhir(host):
    """{path: hasil perbaikan terakhir situs itu + id/waktu/oleh job} dari riwayat (baris lama ditimpa yang baru)."""
    out = {}
    try:
        baris = RIWAYAT.read_text().splitlines()
    except OSError:
        return out
    for b in baris:
        try:
            r = json.loads(b)
        except ValueError:
            continue
        if r.get('jenis') != 'perbaiki' or r.get('target') != host:
            continue
        for h in r.get('situs') or []:
            out[h.get('path')] = {**h, 'job': {k: r.get(k) for k in ('id', 'mulai', 'selesai', 'oleh', 'user', 'status', 'error')}}
    return out


def detail(host):
    if not any(s['host'] == host for s in _daftar_server()):
        return {'error': 'server_tidak_dikenal'}
    data = _baca_hasil(host) or {'host': host, 'belum': True}
    for s in data.get('situs') or []:
        s['php_status'] = cms_tangani.php_status(s.get('php'))
    siap = _baca_php83(host)
    for s in data.get('situs') or []:
        if s['path'] in siap:
            s['php83'] = siap[s['path']]
    return {**data, 'perbaikan': _perbaikan_terakhir(host)}


_kunci_php83 = threading.Lock()


def _baca_php83(host):
    try:
        return json.loads((PHP83_DIR / f'{host}.json').read_text())
    except (OSError, ValueError):
        return {}


def php83_status(r):
    """'perlu' = ada kode yang pasti error di PHP 8.3; 'ragu' = ada yang tak bisa dipastikan; 'siap' = tak ada temuan."""
    if any(t['pasti'] for t in r['temuan']):
        return 'perlu'
    return 'ragu' if r['temuan'] or not r['aktif_diketahui'] else 'siap'


def php83_cek(payload):
    """POST /api/servers/cms/php83 {server, path, oleh}: baca kode tema & plugin aktif satu situs dengan PHP 8.3 (situs tidak diubah)."""
    host, path = str(payload.get('server') or ''), str(payload.get('path') or '')
    oleh = re.sub(r'[^\w .-]', '', str(payload.get('oleh') or ''))[:40].strip()
    if not oleh:
        return {'error': 'invalid_oleh'}, 400
    srv = next((s for s in _daftar_server() if s['host'] == host), None)
    if not srv:
        return {'error': 'server_tidak_dikenal'}, 400
    s = next((x for x in (_baca_hasil(host) or {}).get('situs') or [] if x['path'] == path), None)
    if not s:
        return {'error': 'path_tidak_sah'}, 400
    key = _ssh_key_file()
    if not key:
        return {'error': 'kunci_ssh_installer_tidak_ada'}, 500
    if not _kunci_php83.acquire(timeout=60):  # satu per satu agar server tidak dibebani banyak klik
        return {'error': 'cek_php_sedang_jalan'}, 409
    try:
        r = _agen(srv, key, {'aksi': 'php83', 'user': s['user'], 'domain': s.get('induk') or s['domain'], 'path': path, 'skrip': CEK_PHP83.read_text()})
        if not r.get('ok'):
            return {'error': r.get('error')}, 502
        if (urai_versi(r['wp']) or (99,)) < (6, 4):
            r['temuan'].append({'pasti': False, 'bagian': 'WordPress', 'berkas': '', 'baris': 0,
                                'masalah': f"WordPress {r['wp']} belum mendukung PHP 8.3 (mulai 6.4), perbarui WordPress dulu"})
            r['jumlah'] += 1
        hasil = {'status': php83_status(r), 't': int(time.time()), 'oleh': oleh,
                 **{k: r[k] for k in ('kini', 'berkas', 'jumlah', 'temuan', 'aktif_diketahui')}}
        semua = {**_baca_php83(host), path: hasil}
        PHP83_DIR.mkdir(parents=True, exist_ok=True)
        tmp = PHP83_DIR / f'{host}.tmp'
        tmp.write_text(json.dumps(semua, separators=(',', ':')))
        tmp.replace(PHP83_DIR / f'{host}.json')
        return {'php83': hasil}, 200
    finally:
        _kunci_php83.release()


_kunci_suspend = threading.Lock()


def _cek_suspend(host, user=None):
    """SSH baca user.conf (semua akun / satu akun), gabung ke simpanan. Kembalikan (data, kode)."""
    srv = next((s for s in _daftar_server() if s['host'] == host), None)
    if not srv:
        return {'error': 'server_tidak_dikenal'}, 400
    if user is not None and not re.match(r'^[a-z_][a-z0-9_-]{0,31}$', user):
        return {'error': 'akun_tidak_sah'}, 400
    key = _ssh_key_file()
    if not key:
        return {'error': 'kunci_ssh_installer_tidak_ada'}, 500
    r = _agen(srv, key, {'aksi': 'suspend', 'user': user} if user else {'aksi': 'suspend'})
    if not r.get('ok'):
        return {'host': host, 'error': r.get('error')}, 502
    berkas = SUSPEND_DIR / f'{host}.json'
    t = int(time.time())
    with _kunci_suspend:
        try:
            data = json.loads(berkas.read_text()) if user else {}
        except (OSError, ValueError):
            data = {}
        akun = data.setdefault('akun', {})
        akun.update({u: {'s': bool(v), 't': t} for u, v in r['akun'].items()})
        berkas.parent.mkdir(parents=True, exist_ok=True)
        tmp = berkas.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, separators=(',', ':')))
        tmp.replace(berkas)
    return {'host': host, **data}, 200


def suspend(host):
    """GET /api/servers/cms/suspend?server=: status suspend tersimpan; cek penuh lewat SSH hanya bila belum pernah."""
    try:
        return {'host': host, **json.loads((SUSPEND_DIR / f'{host}.json').read_text())}
    except (OSError, ValueError):
        return _cek_suspend(host)[0]


def suspend_cek(payload):
    """POST /api/servers/cms/suspend/cek {server, user?}: cek ulang satu akun (atau semua bila tanpa user)."""
    user = payload.get('user')
    return _cek_suspend(str(payload.get('server') or ''), None if user is None else str(user))


def riwayat(batas=100):
    try:
        baris = RIWAYAT.read_text().splitlines()[-batas:]
    except OSError:
        return {'riwayat': []}
    out = []
    for b in reversed(baris):
        try:
            out.append(json.loads(b))
        except ValueError:
            continue
    return {'riwayat': out}
