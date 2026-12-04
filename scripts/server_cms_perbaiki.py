# -*- coding: utf-8 -*-
"""Perbaiki kerentanan CMS (WordPress) di satu akun hosting (dijalankan di server lewat `ssh ... python3 -`).

Dipakai tombol "Perbaiki" halaman /server/cms (services/server_cms.py → POST /api/servers/cms/perbaiki).
Pemanggil menambahkan `jalankan(<perintah base64 JSON>)` di akhir kode ini. Setiap situs selesai dicetak satu
baris JSON {"situs": {...}}; baris terakhir = ringkasan {"ok": ...}. Harus jalan di Python 3.6.
BERBEDA dengan server_cms_agent.py (hanya baca), agen ini MENGUBAH situs klien:
1. Cadangan DB (mysqldump kredensial wp-config) + folder plugin/tema yang akan diganti →
   /root/velocity-cadangan/<domain>/cms-perbaiki-<waktu>/. Cadangan gagal → situs dilewati.
2. WP-CLI sebagai pemilik akun (--skip-plugins --skip-themes): plugin & tema rentan diperbarui ke rilis
   terbaru; inti WP mode 'minor' (`core update --minor`, cabang sama) atau 'terbaru' (`core update`, berkas inti
   ikut dicadangkan & dikembalikan bila beranda rusak) + update-db.
3. Beranda dicek sebelum/sesudah; sebelumnya hidup lalu jadi 5xx/mati → folder plugin/tema dikembalikan
   dari cadangan (inti tidak dikembalikan, dilaporkan).
4. Sesudah update tema: blok <style id="*kirki*"> beranda yang hilang (tema velocity ≥2.7 membuang CSS Kirki)
   ditambahkan ke CSS Tambahan.
Pengaman sebelum update (fungsi periksa, juga aksi `cek` hanya baca untuk dialog konfirmasi): komponen dilewati
bila syarat PHP (PHP web situs, bukan PHP CLI) / WP dari wordpress.org tak terpenuhi, perkiraan kebutuhan
melebihi sisa kuota akun, atau Kirki di tabel posts MyISAM (Kirki 6.4 gagal membuat tabel ber-FK, berulang tiap request).
"""
import base64
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

CADANGAN = '/root/velocity-cadangan'
PHAR = '/usr/local/share/velocity/wp-cli.phar'
URL_PHAR = 'https://raw.githubusercontent.com/wp-cli/builds/gh-pages/phar/wp-cli.phar'
PHP_CALON = ['/usr/local/php83/bin/php', '/opt/alt/php83/usr/bin/php', '/usr/local/php84/bin/php', '/opt/alt/php84/usr/bin/php',
             '/usr/local/php82/bin/php', '/opt/alt/php82/usr/bin/php', '/usr/local/bin/php', '/usr/bin/php']
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36'
DA_USERS = '/usr/local/directadmin/data/users'
DA_OPSI = '/usr/local/directadmin/custombuild/options.conf'
PERLU_INTI_MB = 60  # zip + ekstrak di wp-content/upgrade sebelum disalin
PERLU_INTI_TERBARU_MB = 95  # + pertambahan ukuran inti antar versi besar (±25–35 MB)
RE_PHP_HDR = re.compile(r'^x-powered-by:\s*php/(\d+\.\d+)', re.I | re.M)
RE_KIRKI = re.compile(r'<style[^>]*\bid=["\']([^"\']*kirki[^"\']*)["\'][^>]*>(.*?)</style>', re.S | re.I)
RE_VERSI_WP = re.compile(r"\$wp_version\s*=\s*'([^']+)'")
RE_USER = re.compile(r'^[a-z_][a-z0-9_-]{0,31}$')
RE_SLUG = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$')
RE_DEF = re.compile(rb"define\s*\(\s*['\"](DB_NAME|DB_USER|DB_PASSWORD|DB_HOST)['\"]\s*,\s*['\"]((?:\\.|[^'\"\\])*)['\"]")
RE_PREFIX = re.compile(rb"\$table_prefix\s*=\s*['\"]([A-Za-z0-9_]+)['\"]")
BATAS_WP = 600
VD_INTI = '/usr/local/sbin/vd-wp-inti'
VD_INTI_CORE = '/usr/local/share/vd-wp/core'
# Paket plugin premium standar (zip dari situs Velocity, sidik folder sama di banyak situs): dipasang bila tak ada rilis lewat lisensi.
# Satu grup dinaikkan bersama agar add-on tetap cocok dengan bb-plugin.
PAKET = '/usr/local/share/vd-wp/paket'
PAKET_GRUP = ('bb-plugin', 'bb-theme-builder', 'bb-ultimate-addon')
# Plugin Velocity dengan updater sendiri (bukan wordpress.org): hanya terbaca bila plugin itu dimuat saat wp-cli jalan
KUSTOM = ('velocity-addons',)


def lapor(obj):
    sys.stdout.write(json.dumps(obj, separators=(',', ':')) + '\n')
    sys.stdout.flush()


def jalan(cmd, batas=BATAS_WP, **kw):
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=batas, **kw)
        return r.returncode, r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')
    except subprocess.TimeoutExpired:
        return 124, '', 'timeout'


# ---------- WP-CLI ----------

_wpcli = {}


def php_cli(versi):
    """[php, flag...] yang bisa memuat Phar; utamakan versi PHP web situs (WP lama fatal di PHP 8, mis. 4.9
    get_magic_quotes_gpc), lalu PHP_CALON. None bila tak ada."""
    angka = (versi or '').replace('.', '')
    calon = (['/usr/local/php%s/bin/php' % angka, '/opt/alt/php%s/usr/bin/php' % angka] if angka.isdigit() else []) + PHP_CALON
    for php in calon:
        if not os.access(php, os.X_OK):
            continue
        flag = ['-d', 'memory_limit=512M', '-d', 'disable_functions=', '-d', 'max_execution_time=0']
        uji = ['-r', 'exit(class_exists("Phar") ? 0 : 1);']
        if jalan([php] + flag + uji, 30)[0]:
            flag += ['-d', 'extension=phar.so']  # alt-php CloudLinux tanpa phar bawaan
            if jalan([php] + flag + uji, 30)[0]:
                continue
        return [php] + flag
    return None


def siapkan_wp(versi=None):
    """[php, flag..., phar] yang bisa dijalankan pemilik akun, atau None. Disimpan per versi PHP."""
    if versi in _wpcli:
        return _wpcli[versi]
    _wpcli[versi] = _siapkan_wp(versi)
    return _wpcli[versi]


def _siapkan_wp(versi):
    cli = php_cli(versi)
    if not cli:
        return None
    php, flag = cli[0], cli[1:]
    phar = '/usr/local/bin/wp'
    awal = b''
    try:
        with open(phar, 'rb') as f:
            awal = f.read(200)
    except (OSError, IOError):
        pass
    if not (awal.startswith(b'#!') and b'php' in awal.split(b'\n')[0]):
        phar = PHAR
        if not os.path.isfile(phar):
            os.makedirs(os.path.dirname(phar), mode=0o755, exist_ok=True)
            tmp = phar + '.tmp'
            if jalan(['curl', '-fsSL', '--max-time', '120', '-o', tmp, URL_PHAR], 150)[0] or \
                    jalan([php] + flag + [tmp, '--info'], 60)[0]:
                return None
            os.chmod(tmp, 0o644)
            os.rename(tmp, phar)
    return [php] + flag + [phar]


def wp(user, akar, wpcli, args, batas=BATAS_WP, muat=None):
    """muat = plugin yang tetap dimuat, beserta tema (info update velocity-addons datang dari tema velocity
    inc/class-autoupdate.php); plugin lain tetap dilewati."""
    sebagai = ['runuser', '-u', user, '--'] if shutil.which('runuser') else ['sudo', '-u', user]
    env = ['env', 'HOME=/home/' + user, 'PATH=/usr/local/bin:/usr/bin:/bin', 'WP_CLI_CACHE_DIR=/tmp/vd-wpcli-' + user]
    lewati, tema = '--skip-plugins', ['--skip-themes']
    if muat is not None:  # () = tema dimuat, semua plugin tetap dilewati
        tema = []
    if muat:
        semua = wp(user, akar, wpcli, ['plugin', 'list', '--field=name'], batas)[1].split()
        lewati = '--skip-plugins=' + ','.join(x for x in semua if x not in muat)
    return jalan(sebagai + env + wpcli + ['--path=' + akar, lewati] + tema + ['--no-color'] + args, batas, cwd='/tmp')


# ---------- Cadangan ----------

def wp_kredensial(path):
    try:
        with open(path, 'rb') as f:
            teks = f.read(200000)
    except (OSError, IOError):
        return None
    d = {k.decode(): re.sub(rb'\\(.)', rb'\1', v).decode('utf-8', 'replace') for k, v in RE_DEF.findall(teks)}
    m = RE_PREFIX.search(teks)
    if not m or not d.get('DB_NAME') or not d.get('DB_USER'):
        return None
    d['prefix'] = m.group(1).decode()
    return d


def kredensial(akar):
    return wp_kredensial(os.path.join(akar, 'wp-config.php')) or wp_kredensial(os.path.join(os.path.dirname(akar), 'wp-config.php'))


def mysql_cmd(k, program):
    """(perintah, berkas opsi). Berkas opsi 0600 agar sandi situs menang atas /root/.my.cnf; hapus sesudah dipakai."""
    pw = (k.get('DB_PASSWORD') or '').replace('\\', '\\\\').replace('"', '\\"')
    fd, cnf = tempfile.mkstemp(prefix='vdcms-', suffix='.cnf')
    with os.fdopen(fd, 'w') as f:
        if os.path.isfile('/etc/my.cnf'):
            f.write('!include /etc/my.cnf\n')
        f.write('[client]\npassword="%s"\n[mysqldump]\npassword="%s"\n' % (pw, pw))
    host, _, port = (k.get('DB_HOST') or 'localhost').partition(':')
    cmd = [program, '--defaults-file=' + cnf, '-u', k['DB_USER'], '-h', host or 'localhost']
    if port.isdigit():
        cmd += ['-P', port]
    return cmd, cnf


def engine_posts(k):
    """ENGINE tabel <prefix>posts ('MyISAM'/'InnoDB'), None bila tak terbaca."""
    cmd, cnf = mysql_cmd(k, 'mysql')
    try:
        kode, out, _ = jalan(cmd + ['-B', '-N', '--connect-timeout=10', k['DB_NAME'], '-e',
                                    "SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = '%sposts'" % k['prefix']], 60)
    finally:
        os.unlink(cnf)
    return (out.strip() or None) if kode == 0 else None


def dump_db(k, tujuan):
    """mysqldump → tujuan (.sql.gz)."""
    cmd, cnf = mysql_cmd(k, 'mysqldump')
    cmd += ['--single-transaction', '--skip-lock-tables']
    try:
        with gzip.open(tujuan, 'wb') as out:
            p = subprocess.Popen(cmd + [k['DB_NAME']], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for blok in iter(lambda: p.stdout.read(1 << 20), b''):
                out.write(blok)
            galat = p.stderr.read().decode('utf-8', 'replace')
            kode = p.wait()
    finally:
        os.unlink(cnf)
    if kode or os.path.getsize(tujuan) < 200:
        return galat.strip()[:200] or 'dump_kosong'
    return None


def folder_komponen(akar, jenis, slug):
    dasar = os.path.join(akar, 'wp-content', 'plugins' if jenis == 'plugin' else 'themes')
    for nama in (slug, slug + '.php') if jenis == 'plugin' else (slug,):
        p = os.path.join(dasar, nama)
        if os.path.lexists(p) and not os.path.islink(p):
            return p
    return None


def kembalikan(akar, arsip):
    wpc = os.path.join(akar, 'wp-content')
    with tarfile.open(arsip) as t:
        nama = {n.split('/')[0] + '/' + n.split('/')[1] for n in t.getnames() if n.count('/') >= 1}
        for n in nama:
            p = os.path.join(wpc, n)
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            elif os.path.lexists(p):
                os.unlink(p)
        t.extractall(wpc)  # root: pemilik & izin asli ikut kembali


def cadangkan_inti(akar, arsip):
    """Berkas inti: wp-admin, wp-includes, dan berkas di akar (subfolder lain = situs/berkas lain, tidak ikut)."""
    with tarfile.open(arsip, 'w:gz') as t:
        for n in sorted(os.listdir(akar)):
            p = os.path.join(akar, n)
            if n in ('wp-admin', 'wp-includes') or (os.path.isfile(p) and not os.path.islink(p)):
                t.add(p, arcname=n)


def kembalikan_inti(akar, arsip):
    for n in ('wp-admin', 'wp-includes'):
        p = os.path.join(akar, n)
        if os.path.isdir(p) and not os.path.islink(p):
            shutil.rmtree(p)
    with tarfile.open(arsip) as t:
        t.extractall(akar)


# ---------- Cek beranda ----------

def ip_domain(user, domain):
    for berkas, kunci in ((os.path.join(DA_USERS, user, 'domains', domain + '.ip_list'), None), (os.path.join(DA_USERS, user, 'user.conf'), 'ip=')):
        try:
            with open(berkas) as f:
                for baris in f:
                    b = baris.strip()
                    if kunci and b.startswith(kunci):
                        return b[len(kunci):]
                    if not kunci and re.match(r'^[\d.]+$', b):
                        return b
        except (OSError, IOError):
            continue
    return None


def ambil(domain, sub, ip):
    """(kode HTTP, header, HTML) beranda; https lalu http. Query acak agar tak dijawab cache halaman."""
    # .lan (situs uji) tanpa sertifikat sendiri: https dijawab vhost bawaan → 200 palsu; vd-wp-inti juga pakai http
    for skema, port in (('http', 80),) if domain.endswith('.lan') else (('https', 443), ('http', 80)):
        fh, hdr = tempfile.mkstemp(prefix='vdcms-')
        fb, isi = tempfile.mkstemp(prefix='vdcms-')
        os.close(fh)
        os.close(fb)
        try:
            cmd = ['curl', '-sk', '-D', hdr, '-o', isi, '-w', '%{http_code}', '-A', UA, '--max-time', '40']
            if ip:
                cmd += ['--resolve', '%s:%d:%s' % (domain, port, ip)]
            _, out, _ = jalan(cmd + ['%s://%s%s/?vdcek=%d' % (skema, domain, sub, time.time())], 60)
            kode = int(out) if out.isdigit() else 0
            if kode:
                with open(hdr, 'rb') as f:
                    h = f.read(20000).decode('latin-1')
                with open(isi, 'rb') as f:
                    return kode, h, f.read(3000000).decode('utf-8', 'replace')
        finally:
            os.unlink(hdr)
            os.unlink(isi)
    return 0, '', ''


def cek_http(domain, sub, ip):
    return ambil(domain, sub, ip)[0]


def css_kirki(html):
    return {m.group(1): m.group(2).strip() for m in RE_KIRKI.finditer(html or '') if m.group(2).strip()}


def hidup(kode):
    return 0 < kode < 500


# ---------- Uji tampilan (halaman 200 tapi rusak) ----------
RE_ASET = re.compile(r'<link\b[^>]*\brel=["\']?stylesheet[^>]*>|<script\b[^>]*\bsrc=[^>]*>', re.I)
RE_URL_ASET = re.compile(r'\b(?:href|src)=["\']([^"\']+)["\']', re.I)
# Pesan PHP yang tercetak ke halaman (display_errors), mis. sesudah naik PHP 8
RE_PESAN_PHP = re.compile(r'(?:<b>)?(?:Fatal error|Parse error|Warning|Deprecated|Notice)(?:</b>)?:\s.{0,200}? on line (?:<b>)?\d+', re.I)
MAKS_ASET = 30


def sidik_tampilan(html, domain, sub, ip):
    """Ringkasan beranda untuk dibandingkan sebelum/sesudah: ukuran, teks, jumlah aset, elemen kunci, status CSS/JS
    milik situs sendiri, dan pesan PHP yang tercetak."""
    teks = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', re.sub(r'(?is)<(script|style|noscript)\b.*?</\1>', ' ', html)))
    polos = domain[4:] if domain.startswith('www.') else domain
    host = {domain, polos, 'www.' + polos}
    aset = {}
    for tag in RE_ASET.findall(html):
        m = RE_URL_ASET.search(tag)
        if not m:
            continue
        u = m.group(1).replace('&amp;', '&')
        u = 'https:' + u if u.startswith('//') else 'https://%s%s' % (domain, u) if u.startswith('/') else u
        h = re.match(r'^https?://([^/:]+)', u)
        if h and h.group(1).lower() in host and len(aset) < MAKS_ASET:
            aset[re.sub(r'([?&])(ver|v)=[^&]*', r'\1', u)] = u  # kunci tanpa ?ver= (berubah sesudah update)
    status = {}
    for k, u in aset.items():
        h = re.match(r'^(https?)://([^/:]+)', u)
        cmd = ['curl', '-sk', '-o', '/dev/null', '-r', '0-0', '-w', '%{http_code}', '-A', UA, '--max-time', '10']
        if ip:
            cmd += ['--resolve', '%s:%d:%s' % (h.group(2), 443 if h.group(1) == 'https' else 80, ip)]
        out = jalan(cmd + [u], 20)[1]
        status[k] = int(out) if out.isdigit() else 0
    return {'html': len(html), 'teks': len(teks), 'judul': (re.search(r'(?is)<title[^>]*>(.*?)</title>', html) or [None, ''])[1].strip()[:150],
            'css': len(re.findall(r'<link\b[^>]*\brel=["\']?stylesheet', html, re.I)), 'js': len(re.findall(r'<script\b[^>]*\bsrc=', html, re.I)),
            'img': len(re.findall(r'<img\b', html, re.I)),
            'elemen': sorted(e for e in ('header', 'nav', 'footer', 'main') if re.search(r'<%s\b' % e, html, re.I)),
            'aset': status, 'php': len(RE_PESAN_PHP.findall(html))}


def banding_tampilan(a, b):
    """Daftar masalah tampilan sesudah update (kosong = sama). Ambang longgar: konten dinamis (berita/slider) boleh berubah."""
    if not a or not b or not a.get('html'):
        return []
    m = []
    for k, nama in (('html', 'ukuran HTML'), ('teks', 'teks halaman')):
        if a[k] >= 2000 and b[k] < a[k] * 0.7:
            m.append('%s turun %d%% (%d → %d)' % (nama, round(100 - 100 * b[k] / a[k]), a[k], b[k]))
    for k, nama in (('css', 'CSS'), ('js', 'JS'), ('img', 'gambar')):
        if a[k] >= 3 and b[k] < a[k] * 0.7:
            m.append('jumlah %s turun %d → %d' % (nama, a[k], b[k]))
    hilang = [e for e in a['elemen'] if e not in b['elemen']]
    if hilang:
        m.append('elemen hilang: ' + ', '.join(hilang))
    if a['judul'] and not b['judul']:
        m.append('judul halaman kosong')
    rusak = [k for k, v in b['aset'].items() if not 200 <= v < 400 and 200 <= a['aset'].get(k, 200) < 400]
    if rusak:
        m.append('aset gagal dimuat (%d): %s' % (len(rusak), ', '.join(re.sub(r'^https?://[^/]+', '', x)[:80] for x in rusak[:5])))
    if b['php'] > a['php']:
        m.append('pesan PHP baru tercetak di halaman (%d)' % (b['php'] - a['php']))
    return m


# ---------- Pengaman sebelum update ----------

def baca_conf(path):
    out = {}
    try:
        with open(path) as f:
            for baris in f:
                k, _, v = baris.strip().partition('=')
                out[k] = v
    except (OSError, IOError):
        pass
    return out


def php_web(user, domain, header=''):
    """(versi 'X.Y', sumber) PHP yang melayani situs. Urutan: header X-Powered-By; domain php1_select=1 →
    PHP Selector CloudLinux (bila bukan native); selain itu phpN_release DirectAdmin. (None, None) = tak diketahui."""
    m = RE_PHP_HDR.search(header or '')
    if m:
        return m.group(1), 'header'
    n = baca_conf(os.path.join(DA_USERS, user, 'domains', domain + '.conf')).get('php1_select') or '1'
    if n == '1' and shutil.which('selectorctl'):
        out = jalan(['selectorctl', '--user-current', '--user=' + user], 30)[1].split()
        if out and re.match(r'^\d+\.\d+$', out[0]):
            return out[0], 'selector'
    rel = baca_conf(DA_OPSI).get('php%s_release' % n, '')
    return (rel, 'directadmin') if re.match(r'^\d+\.\d+$', rel) else (None, None)


def kuota(user):
    """(terpakai MB, batas MB) dari quota sistem berkas; (None, None) = tak terbatas/tak diketahui."""
    for baris in jalan(['quota', '-w', '-u', user], 30)[1].splitlines():
        b = baris.split()
        if len(b) >= 4 and b[0].startswith('/') and b[1].rstrip('*').isdigit() and b[2].isdigit() and b[3].isdigit():
            batas = int(b[3]) or int(b[2])
            if batas:
                return int(b[1].rstrip('*')) / 1024.0, batas / 1024.0
    return None, None


def ukuran_mb(path):
    if os.path.isfile(path):
        return os.path.getsize(path) / 1048576.0
    total = 0
    for d, _, berkas in os.walk(path):
        for b in berkas:
            try:
                total += os.lstat(os.path.join(d, b)).st_size
            except OSError:
                pass
    return total / 1048576.0


_syarat = {}


def syarat(jenis, slug):
    """{php, wp} rilis terbaru di wordpress.org; {'tutup': True} bila ditutup, {'luar': True} bila tak ada di
    wordpress.org (premium/kustom); {} bila gagal diambil. Tanpa curl -f: keduanya dijawab HTTP 404 + JSON error."""
    if (jenis, slug) not in _syarat:
        url = ('https://api.wordpress.org/plugins/info/1.2/?action=plugin_information&request[slug]=%s' if jenis == 'plugin'
               else 'https://api.wordpress.org/themes/info/1.2/?action=theme_information&request[slug]=%s') % slug
        try:
            d = json.loads(jalan(['curl', '-gsS', '--max-time', '20', '-A', UA, url], 30)[1])
        except ValueError:
            d = None
        galat = str(d.get('error') or '').lower() if isinstance(d, dict) else ''
        _syarat[(jenis, slug)] = {} if not isinstance(d, dict) else {'tutup': True} if galat == 'closed' or d.get('closed') \
            else {'luar': True} if 'not found' in galat else {} if galat \
            else {'php': d.get('requires_php') or None, 'wp': d.get('requires') or None}
    return _syarat[(jenis, slug)]


_terbaru = []


def wp_terbaru():
    """{version, php} rilis WordPress terbaru dari api.wordpress.org; {} bila gagal."""
    if not _terbaru:
        try:
            o = json.loads(jalan(['curl', '-fsS', '--max-time', '20', '-A', UA, 'https://api.wordpress.org/core/version-check/1.7/'], 30)[1])['offers'][0]
            _terbaru.append({'version': o.get('version'), 'php': o.get('php_version')})
        except (ValueError, KeyError, IndexError, TypeError):
            _terbaru.append({})
    return _terbaru[0]


_stabil = []


def versi_cabang(v):
    """Rilis terbaru di cabang x.y versi v (stable-check wordpress.org); None bila gagal."""
    if not _stabil:
        try:
            _stabil.append(list(json.loads(jalan(['curl', '-fsS', '--max-time', '20', '-A', UA,
                                                  'https://api.wordpress.org/core/stable-check/1.0/'], 30)[1])))
        except (ValueError, TypeError):
            _stabil.append([])
    sama = [x for x in _stabil[0] if vt(x)[:2] == vt(v)[:2]]
    return max(sama, key=vt) if sama else None


def inti_bersama(user, akar):
    """Nama domain bila situs memakai inti bersama vd-wp-inti (wp-includes symlink, situs di akar public_html), selain itu None."""
    m = re.match(r'^/home/%s/domains/([a-z0-9.-]+)/public_html$' % re.escape(user), akar)
    return m.group(1) if m and os.path.islink(os.path.join(akar, 'wp-includes')) and os.access(VD_INTI, os.X_OK) else None


def paket_versi():
    try:
        with open(os.path.join(PAKET, 'versi.json')) as f:
            return {k: v for k, v in json.load(f).items() if os.path.isfile(os.path.join(PAKET, k + '.zip'))}
    except (OSError, ValueError):
        return {}


def versi_plugin(akar, slug):
    for nama in (slug + '.php', 'fl-builder.php'):
        try:
            with open(os.path.join(akar, 'wp-content', 'plugins', slug, nama), errors='ignore') as f:
                m = re.search(r'^[ \t/*#@]*Version:\s*([0-9][0-9.]*)', f.read(8192), re.M)
            if m:
                return m.group(1)
        except OSError:
            pass
    return None


def tema_info(akar, slug):
    """(versi, induk) dari style.css tema."""
    try:
        with open(os.path.join(akar, 'wp-content', 'themes', slug, 'style.css'), errors='ignore') as f:
            teks = f.read(8192)
    except OSError:
        return None, None
    v = re.search(r'^[ \t/*#@]*Version:\s*([0-9][0-9.]*)', teks, re.M)
    i = re.search(r'^[ \t/*#@]*Template:\s*([\w.-]+)', teks, re.M)
    return (v.group(1) if v else None), (i.group(1) if i else None)


def vt(v):
    return tuple(int(x) for x in re.findall(r'\d+', str(v or ''))[:4])


def versi_wp(akar):
    try:
        with open(os.path.join(akar, 'wp-includes', 'version.php')) as f:
            m = RE_VERSI_WP.search(f.read(4096))
        return m.group(1) if m else None
    except (OSError, IOError):
        return None


def periksa(user, akar, s, k, header, sisa):
    """Putuskan komponen mana yang aman diperbarui. sisa = sisa kuota MB (None = tak terbatas), dikurangi perkiraan
    kebutuhan tiap komponen yang lolos. s['core']: 'minor' | 'terbaru' | 'cek' (nilai kedua mode tanpa memilih,
    untuk dialog) | kosong. Kembalikan (info, plugin, tema, core: 'minor'/'terbaru'/False, sisa)."""
    mode = 'minor' if s.get('core') is True else s.get('core')
    baru = wp_terbaru() if mode in ('terbaru', 'cek') else {}
    php, sumber = php_web(user, s.get('induk') or s.get('domain') or '', header)
    wpv = versi_wp(akar)
    info = {'php': php, 'php_sumber': sumber, 'wp': wpv, 'sisa_mb': None if sisa is None else round(sisa, 1), 'keputusan': []}
    plugin = [x for x in s.get('plugin') or [] if RE_SLUG.match(x)][:40]
    tema = [x for x in s.get('tema') or [] if RE_SLUG.match(x)][:10]
    engine = engine_posts(k) if k and any(x.lower() == 'kirki' for x in plugin) else None
    lolos = {'plugin': [], 'theme': []}

    def putus(jenis, slug, perlu, alasan, **lain):
        if alasan is None and sisa is not None and perlu > sisa:
            alasan = 'kuota kurang: perlu ±%d MB, sisa %d MB' % (round(perlu), max(0, round(sisa)))
        info['keputusan'].append(dict({'jenis': jenis, 'slug': slug, 'ok': alasan is None, 'alasan': alasan, 'perlu_mb': round(perlu, 1)}, **lain))
        return alasan is None

    for jenis, daftar in (('plugin', plugin), ('theme', tema)):
        for slug in daftar:
            sy = syarat(jenis, slug)
            alasan, lain = None, {}
            if sy.get('tutup'):
                alasan = 'ditutup di wordpress.org — tidak ada rilis pembaruan; cek manual (jangan langsung dihapus)'
            elif jenis == 'plugin' and slug.lower() == 'kirki' and engine == 'MyISAM':
                alasan = 'tabel posts MyISAM — Kirki 6.4 gagal membuat tabelnya; ubah ke InnoDB dulu (manual)'
            elif sy.get('php') and php and vt(php)[:2] < vt(sy['php'])[:2]:
                alasan = 'butuh PHP %s, PHP web situs %s' % (sy['php'], php)
            elif sy.get('wp') and wpv and (vt(baru.get('version')) < vt(sy['wp']) if mode == 'terbaru'
                                           else vt(wpv)[:2] < vt(sy['wp'])[:2] if mode else vt(wpv) < vt(sy['wp'])):
                # Update minor tetap di cabang yang sama → plugin yang butuh cabang lebih tinggi baru bisa bila inti 'terbaru'
                alasan = 'butuh WordPress %s (inti %s%s)' % (sy['wp'], wpv, ', update minor tetap di cabang ini' if mode in ('minor', 'cek') else '')
                lain = {'wp_butuh': sy['wp']}
            pv = paket_versi().get(slug) if jenis == 'plugin' and slug in PAKET_GRUP else None
            if sy.get('luar') and pv:
                lain['peringatan'] = 'premium: bila lisensi tak memberi rilis, dipasang dari paket standar Velocity %s (add-on Beaver ikut disamakan)' % pv
            elif sy.get('luar'):
                lain['peringatan'] = 'bukan dari wordpress.org (premium/kustom) — hanya terupdate bila lisensi/updater aktif di situs'
            p = folder_komponen(akar, jenis, slug)
            perlu = 2 * ukuran_mb(p) + 1 if p else 5  # zip + ekstrak baru sebelum folder lama dibuang
            if pv:  # paket ikut menaikkan add-on grup yang terpasang
                perlu += sum(2 * ukuran_mb(q) + 1 for q in (folder_komponen(akar, 'plugin', x) for x in PAKET_GRUP if x != slug) if q)
            if putus(jenis, slug, perlu, alasan, **lain):
                lolos[jenis].append(slug)
                if sisa is not None:
                    sisa -= perlu
    core = False
    bersama = inti_bersama(user, akar)
    for m in ('minor', 'terbaru') if mode == 'cek' else (mode,) if mode in ('minor', 'terbaru') else ():
        perlu, alasan = (PERLU_INTI_MB, None) if m == 'minor' else (PERLU_INTI_TERBARU_MB, None)
        if bersama:
            perlu = 0  # inti bersama: ganti symlink lewat vd-wp-inti, tidak memakai kuota akun
        if m == 'minor' and bersama:
            ke = versi_cabang(wpv)
            if not ke:
                alasan = 'rilis cabang WordPress %s tak terbaca' % wpv
            elif vt(ke) <= vt(wpv):
                alasan = 'sudah rilis terbaru di cabang ini (%s)' % wpv
        if m == 'terbaru':
            if not baru.get('version'):
                alasan = 'versi terbaru WordPress tak terbaca'
            elif wpv and vt(wpv) >= vt(baru['version']):
                alasan = 'sudah versi terbaru (%s)' % wpv
            elif baru.get('php') and php and vt(php)[:2] < vt(baru['php'])[:2]:
                alasan = 'WordPress %s butuh PHP %s, PHP web situs %s' % (baru['version'], baru['php'], php)
        if putus('core', m, perlu, alasan, ke=baru.get('version') if m == 'terbaru' else versi_cabang(wpv) if bersama else None,
                 **({'bersama': True} if bersama else {})) and mode != 'cek':
            core = m
            if sisa is not None:
                sisa -= perlu
    return info, lolos['plugin'], lolos['theme'], core, sisa


def disuspend(user):
    # Akun DA tersuspend: user MariaDB ikut dikunci (mysqldump error 4151 "account is locked") & situs 403
    return baca_conf(os.path.join(DA_USERS, user, 'user.conf')).get('suspended') == 'yes'


def cek(p):
    """Hanya baca: hasil periksa() untuk dialog konfirmasi sebelum perbaikan dijalankan."""
    user = p.get('user') or ''
    if not RE_USER.match(user) or not os.path.isdir('/home/' + user):
        return {'ok': False, 'error': 'akun_tidak_sah'}
    if disuspend(user):
        return {'ok': False, 'error': 'akun_disuspend'}
    pakai, batas = kuota(user)
    sisa = None if batas is None else batas - pakai
    out = []
    for s in (p.get('situs') or [])[:30]:
        akar = akar_sah(user, s.get('path'))
        if not akar:
            out.append({'path': s.get('path'), 'error': 'path_tidak_sah'})
            continue
        kode, hdr, html = ambil(s.get('domain') or '', s.get('sub') or '', ip_domain(user, s.get('induk') or s.get('domain') or ''))
        info, _, _, _, sisa = periksa(user, akar, s, kredensial(akar), hdr, sisa)
        info.update(path=akar, http=kode, kirki_css=len(css_kirki(html)))
        out.append(info)
    return {'ok': True, 'kuota': {'pakai': None if pakai is None else round(pakai, 1), 'batas': None if batas is None else round(batas, 1)}, 'situs': out}


# ---------- Perbaikan ----------

def akar_sah(user, path):
    akar = os.path.realpath(path or '')
    if not re.match(r'^/home/%s/domains/[^/]+/public_html(/[^/]+){0,2}$' % re.escape(user), akar) or akar != path:
        return None
    if not os.path.isfile(os.path.join(akar, 'wp-includes', 'version.php')):
        return None
    return akar


def ringkas_json(teks):
    """Keluaran `--format=json` WP-CLI → [{name, old_version, new_version, status}] (baris lain dibuang)."""
    for baris in reversed(teks.strip().splitlines()):
        if baris.startswith('['):
            try:
                return json.loads(baris)
            except ValueError:
                pass
    return []


def satu_situs(user, s, wpcli, tanda, oleh):
    akar = akar_sah(user, s.get('path'))
    hasil = {'path': s.get('path'), 'domain': s.get('domain'), 'ok': False, 'langkah': []}
    if not akar:
        hasil['error'] = 'path_tidak_sah'
        return hasil
    domain = s.get('domain') or ''
    ip = ip_domain(user, s.get('induk') or domain)
    hasil['http_sebelum'], hdr, html = ambil(domain, s.get('sub') or '', ip)
    k = kredensial(akar)
    if not k:
        hasil['error'] = 'wp_config_tidak_terbaca'
        return hasil
    # Kuota dibaca ulang tiap situs: update situs sebelumnya di akun yang sama sudah memakainya
    pakai, batas = kuota(user)
    hasil['cek'], plugin, tema, core, _ = periksa(user, akar, s, k, hdr, None if batas is None else batas - pakai)
    if not (plugin or tema or core):
        hasil.update(ok=True, kosong=True)
        return hasil
    hasil['tampilan'] = {'sebelum': sidik_tampilan(html, domain, s.get('sub') or '', ip) if hidup(hasil['http_sebelum']) else None}
    wpcli = siapkan_wp(hasil['cek'].get('php')) or wpcli
    hasil['php_cli'] = wpcli[0]
    # Tema induk velocity selalu ikut diperbarui, paling awal (velocity-addons baru butuh induk baru: fatal justg_share);
    # child theme & tema lain paling akhir, sesudah plugin & inti (permintaan admin 2 Des 2026)
    if folder_komponen(akar, 'theme', 'velocity') and 'velocity' not in tema:
        tema = ['velocity'] + tema
    tema_induk = [x for x in tema if x == 'velocity']
    tema_lain = [x for x in tema if x != 'velocity']
    # Child theme (berisi kustomisasi situs) tidak pernah diperbarui otomatis. Bila child (anak velocity / yang diminta) punya
    # versi baru: SELURUH perubahan situs ditunda sebelum apa pun diubah — induk & child baru bisa saling butuh, cek manual dulu.
    # Tanpa versi baru: lanjut, child dilewati (permintaan admin 2 Des 2026).
    dir_tema = os.path.join(akar, 'wp-content', 'themes')
    anak = sorted({x for x in (os.listdir(dir_tema) if os.path.isdir(dir_tema) else ())
                   if tema_info(akar, x)[1] == 'velocity' and 'velocity' in tema_induk} | {x for x in tema_lain if tema_info(akar, x)[1]})
    if anak:
        out = wp(user, akar, wpcli, ['theme', 'list', '--fields=name,update_version', '--format=csv'], muat=())[1]
        tersedia = dict(b.strip().lstrip('\ufeff').split(',', 1) for b in out.splitlines()[1:] if ',' in b)
        ada = {x: tersedia[x] for x in anak if tersedia.get(x)}
        if ada:
            hasil.update(ditunda=[{'slug': x, 'dari': tema_info(akar, x)[0], 'ke': v} for x, v in ada.items()],
                         error='ditunda_child_theme',
                         pesan='Ditunda, situs tidak diubah: child theme %s punya versi baru — cek manual dulu' % ', '.join(
                             '%s %s → %s' % (x, tema_info(akar, x)[0], v) for x, v in ada.items()))
            return hasil
        tema_lain = [x for x in tema_lain if x not in anak]
        hasil['child_dilewati'] = anak
    kirki_sebelum = css_kirki(html) if tema else {}
    folder = os.path.join(CADANGAN, re.sub(r'[^A-Za-z0-9._-]', '_', domain) or user, 'cms-perbaiki-' + tanda + (s.get('sub') or '').replace('/', '-'))
    os.makedirs(folder, mode=0o700, exist_ok=True)
    hasil['cadangan'] = folder
    galat = dump_db(k, os.path.join(folder, 'db.sql.gz'))
    if galat:
        hasil['error'] = 'cadangan_db_gagal'
        hasil['pesan'] = galat
        return hasil
    arsip = os.path.join(folder, 'komponen.tar.gz')
    # Grup Beaver ikut dicadangkan: paket bisa menaikkan add-on yang tidak diminta
    grup = [x for x in PAKET_GRUP if x not in plugin and folder_komponen(akar, 'plugin', x)] if set(plugin) & set(PAKET_GRUP) else []
    with tarfile.open(arsip, 'w:gz') as t:
        for jenis, daftar in (('plugin', plugin + grup), ('theme', tema)):
            for slug in daftar:
                p = folder_komponen(akar, jenis, slug)
                if p:
                    t.add(p, arcname=os.path.relpath(p, os.path.join(akar, 'wp-content')))
    arsip_inti = os.path.join(folder, 'inti.tar.gz')
    bersama = inti_bersama(user, akar)
    inti_lama = versi_wp(akar)
    if core == 'terbaru' and not bersama:
        cadangkan_inti(akar, arsip_inti)
    with open(os.path.join(folder, 'catatan.json'), 'w') as f:
        json.dump({'oleh': oleh, 'waktu': int(time.time()), 'akar': akar, 'plugin': plugin, 'tema': tema, 'core': core, 'cek': hasil['cek']}, f)

    def lupa_cache_velocity():
        # Updater tema velocity menyimpan jawaban api.velocitydeveloper.id 12 jam (transient velocity_autoupdate_theme|plugin<versi>)
        # → tanpa ini terpasang rilis basi (uji 2 Des: 2.7.1 padahal terbaru 2.7.5)
        wp(user, akar, wpcli, ['eval', "global $wpdb; $wpdb->query(\"DELETE FROM {$wpdb->options} WHERE option_name LIKE '%transient%velocity_autoupdate_%'\");"])

    def lupa_cache_update():
        # Cache update_plugins masih dari versi WP lama: rilis yang butuh WP baru (CF7 6.2.6 = WP 7.1) tercatat
        # tidak kompatibel → wp-cli menolak walau inti sudah naik (uji 2 Des 2026). Dihapus agar dicek ulang.
        wp(user, akar, wpcli, ['transient', 'delete', 'update_plugins', '--network'])

    def langkah(nama, args, json_out=True, minta=()):
        kode, out, err = wp(user, akar, wpcli, args)
        baris = (err.strip() or out.strip()).splitlines()
        fatal = [b for b in baris if re.search(r'Fatal error|Uncaught|^Error:', b)]
        item = {'langkah': nama, 'ok': kode == 0, 'pesan': (fatal or baris or [''])[0 if fatal else -1].strip()[:300]}
        if not item['ok'] or fatal:
            item['catatan'] = [b.strip()[:300] for b in baris if re.search(r'Warning|Error|Fatal|Uncaught', b)][:15]
        if json_out:
            item['komponen'] = [{'slug': x.get('name'), 'dari': x.get('old_version'), 'ke': x.get('new_version'), 'status': x.get('status')}
                                for x in ringkas_json(out)]
            for k in item['komponen']:
                if k['status'] not in ('Updated', 'Up to date'):
                    # Penyebab gagal per komponen = baris peringatan wp-cli yang menyebut slug-nya
                    k['alasan'] = next((b.strip()[:300] for b in baris if k['slug'] and k['slug'] in b), '')
            # wp-cli diam-diam melewati komponen tanpa rilis baru ("Updated 1 of 2 (1 skipped)") → laporkan, jangan hilang
            ada = {str(k['slug']).lower() for k in item['komponen']}
            for slug in minta:
                if slug.lower() not in ada:
                    sy = syarat('plugin' if nama.startswith('plugin') else 'theme', slug)
                    item['komponen'].append({'slug': slug, 'dari': None, 'ke': None, 'status': 'Tidak ada rilis', 'alasan':
                                             'ditutup di wordpress.org' if sy.get('tutup') else
                                             'premium/kustom tanpa lisensi atau updater aktif — pasang manual dari paket resmi' if sy.get('luar') else
                                             'belum ada rilis baru yang bisa dipasang (perbaikan mungkin belum dirilis)'})
        hasil['langkah'].append(item)
        return item

    def langkah_root(nama, cmd, batas=900):
        kode, out, err = jalan(cmd, batas)
        baris = (out.strip() + '\n' + err.strip()).strip().splitlines()
        # Baris penentu vd-wp-inti (GANTI OK / GAGAL / sudah x), bukan baris log terakhir (mis. "reload php-fpm")
        inti_baris = [b for b in baris if re.search(r'GANTI OK|GAGAL|: sudah ', b)]
        item = {'langkah': nama, 'ok': kode == 0, 'pesan': ((inti_baris or baris or [''])[-1]).strip()[:300]}
        if kode != 0:
            item['catatan'] = [b.strip()[:300] for b in baris[-15:]]
        hasil['langkah'].append(item)
        return item

    def pasang_paket(item):
        """Komponen grup Beaver tanpa rilis / gagal unduh (updater lisensi menawarkan versi tapi unduhan ditolak tanpa lisensi)
        → pasang dari paket standar, beserta add-on grup yang lebih lama."""
        kustom = [k for k in item['komponen'] if k['status'] in ('Tidak ada rilis', 'Error') and k['slug'] in KUSTOM]
        if kustom:
            lupa_cache_velocity()
        for k in kustom:
            # Hasil dibaca dari versi berkas: dengan tema velocity dimuat, keluaran wp-cli hanya BOM (JSON hilang)
            lama = versi_plugin(akar, k['slug'])
            wp(user, akar, wpcli, ['plugin', 'update', k['slug']], muat=(k['slug'],))
            baru = versi_plugin(akar, k['slug'])
            if lama and baru and vt(baru) > vt(lama):
                k.update(dari=lama, ke=baru, status='Updated', sumber='updater Velocity', alasan='')
        pv = paket_versi()
        butuh = [k for k in item['komponen'] if k['status'] in ('Tidak ada rilis', 'Error') and k['slug'] in pv]
        if not butuh:
            if all(k['status'] in ('Updated', 'Up to date') for k in item['komponen']):
                item.update(ok=True)
                item.pop('catatan', None)
            return
        for slug in PAKET_GRUP:
            lama = versi_plugin(akar, slug)
            if slug not in pv or not lama or vt(lama) >= vt(pv[slug]):
                continue
            kode, out, err = wp(user, akar, wpcli, ['plugin', 'install', os.path.join(PAKET, slug + '.zip'), '--force'])
            k = next((x for x in item['komponen'] if x['slug'] == slug), None)
            if not k:
                k = {'slug': slug}
                item['komponen'].append(k)
            k.update(dari=lama, ke=pv[slug] if kode == 0 else None, status='Updated' if kode == 0 else 'Error', sumber='paket',
                     alasan='' if kode == 0 else ((err.strip() or out.strip()).splitlines() or ['pasang paket gagal'])[-1][:300])
        if all(k['status'] in ('Updated', 'Up to date') for k in item['komponen']):
            item.update(ok=True, pesan='dipasang dari paket standar Velocity')
            item.pop('catatan', None)
        # Cache CSS/JS Beaver dibangun ulang (sama dengan FLBuilderModel::delete_asset_cache_for_all_posts)
        cache = os.path.join(akar, 'wp-content', 'uploads', 'bb-plugin', 'cache')
        if os.path.isdir(cache) and not os.path.islink(cache):
            for n in os.listdir(cache):
                f = os.path.join(cache, n)
                if os.path.isfile(f) and not os.path.islink(f) and n.endswith(('.css', '.js')):
                    os.unlink(f)

    def gabung_ulang(p1, u):
        """Plugin yang gagal di langkah pertama tapi berhasil sesudah inti naik: langkah pertama tidak dihitung gagal lagi."""
        baru = {k['slug']: k for k in u['komponen'] if k['status'] == 'Updated'}
        for k in p1['komponen']:
            if k['status'] != 'Updated' and k['slug'] in baru:
                k.update(baru[k['slug']], catatan='sesudah inti naik')
        if all(k['status'] in ('Updated', 'Up to date') for k in p1['komponen']):
            p1.update(ok=True, pesan='semua plugin terbaru (sebagian sesudah inti naik)')
            p1.pop('catatan', None)

    def perbarui_tema(nama, daftar):
        """Tema keluarga velocity: updater-nya ada di tema itu sendiri (api.velocitydeveloper.id) → tema dimuat, hasil
        dibaca dari versi style.css. Tema lain (wordpress.org): wp-cli biasa tanpa memuat tema."""
        vel = [x for x in daftar if x == 'velocity' or tema_info(akar, x)[1] == 'velocity']
        lain = [x for x in daftar if x not in vel]
        if lain:
            langkah(nama, ['theme', 'update'] + lain + ['--format=json'], minta=lain)
        if not vel:
            return
        item = {'langkah': nama + '-velocity' if lain else nama, 'ok': True, 'komponen': []}
        lupa_cache_velocity()
        for slug in vel:
            lama = baru = tema_info(akar, slug)[0]
            # API velocity naik bertahap (2.6.2 → 2.7.1 → 2.7.5, uji 2 Des 2026): ulangi sampai tidak naik lagi
            for _ in range(3):
                kode, out, err = wp(user, akar, wpcli, ['theme', 'update', slug], muat=())
                v = tema_info(akar, slug)[0]
                if kode != 0 or not v or vt(v) <= vt(baru):
                    break
                baru = v
            baris = [b.strip().lstrip('\ufeff') for b in (out + '\n' + err).splitlines() if b.strip().lstrip('\ufeff')]
            if lama and baru and vt(baru) > vt(lama):
                k = {'slug': slug, 'dari': lama, 'ke': baru, 'status': 'Updated', 'sumber': 'updater Velocity'}
            elif kode == 0:
                k = {'slug': slug, 'dari': lama, 'ke': None, 'status': 'Up to date'}
            else:
                k = {'slug': slug, 'dari': lama, 'ke': None, 'status': 'Error',
                     'alasan': next((b for b in baris if re.search(r'Fatal|Error', b)), (baris or [''])[-1])[:300]}
                item['ok'] = False
            item['komponen'].append(k)
        item['pesan'] = ', '.join('%s %s' % (k['slug'], k['status']) for k in item['komponen'])
        hasil['langkah'].append(item)

    if tema_induk:
        perbarui_tema('tema-induk', tema_induk)
    if plugin:
        p1 = langkah('plugin', ['plugin', 'update'] + plugin + ['--format=json'], minta=plugin)
        pasang_paket(p1)
    if core and bersama:
        # Inti bersama immutable: wp core update gagal. vd-wp-inti ganti = tukar symlink + update-db + uji, kembali otomatis
        ke = versi_cabang(inti_lama) if core == 'minor' else wp_terbaru().get('version')
        c = {'ok': False}
        if ke and not os.path.isdir(os.path.join(VD_INTI_CORE, ke)):
            c = langkah_root('inti-siapkan', [VD_INTI, 'siapkan-versi', ke])
        if ke and os.path.isdir(os.path.join(VD_INTI_CORE, ke)):
            c = langkah_root('inti', [VD_INTI, 'ganti', user, bersama, ke])
            c['komponen'] = [{'slug': 'wordpress', 'dari': inti_lama, 'ke': versi_wp(akar), 'status': 'Updated' if c['ok'] else 'Error'}]
        elif not ke:
            hasil['langkah'].append({'langkah': 'inti', 'ok': False, 'pesan': 'versi tujuan WordPress tak terbaca'})
        if c['ok']:
            sisa = [x['slug'] for x in (p1['komponen'] if plugin else []) if x['status'] != 'Updated']
            if sisa:
                lupa_cache_update()
                u = langkah('plugin-ulang', ['plugin', 'update'] + sisa + ['--format=json'], minta=sisa)
                pasang_paket(u)
                gabung_ulang(p1, u)
    elif core:
        c = langkah('inti', ['core', 'update'] + (['--minor'] if core == 'minor' else []), False)
        if c['ok']:
            langkah('inti-db', ['core', 'update-db'], False)
            # Plugin yang menunggu inti lebih baru (mis. CF7 butuh WP 7.1) dicoba sekali lagi
            sisa = [x['slug'] for x in (p1['komponen'] if plugin else []) if x['status'] != 'Updated']
            if sisa:
                lupa_cache_update()
                u = langkah('plugin-ulang', ['plugin', 'update'] + sisa + ['--format=json'], minta=sisa)
                pasang_paket(u)
                gabung_ulang(p1, u)
    if tema_lain:
        perbarui_tema('tema', tema_lain)
    m = os.path.join(akar, '.maintenance')
    if os.path.isfile(m):
        os.unlink(m)

    hasil['http_sesudah'], _, html = ambil(domain, s.get('sub') or '', ip)
    # Halaman tetap 200 tapi tampilan rusak (CSS/JS 404, konten/elemen hilang, pesan PHP) = diperlakukan seperti mati
    if hasil['tampilan']['sebelum'] and hidup(hasil['http_sesudah']):
        hasil['tampilan']['sesudah'] = sidik_tampilan(html, domain, s.get('sub') or '', ip)
        hasil['tampilan']['masalah'] = banding_tampilan(hasil['tampilan']['sebelum'], hasil['tampilan']['sesudah'])
    tampilan_rusak = bool(hasil['tampilan'].get('masalah'))

    def masih_rusak():
        """Sesudah plugin/tema dipulihkan: beranda masih mati, atau tampilan masih beda dari sebelum update."""
        kode, _, h = ambil(domain, s.get('sub') or '', ip)
        return not hidup(kode) or bool(tampilan_rusak and banding_tampilan(hasil['tampilan']['sebelum'], sidik_tampilan(h, domain, s.get('sub') or '', ip)))
    if hidup(hasil['http_sebelum']) and (not hidup(hasil['http_sesudah']) or tampilan_rusak) and (plugin or tema or core == 'terbaru' or (core and bersama)):
        try:
            if plugin or tema:
                kembalikan(akar, arsip)
            # Inti bersama: hanya bila situs masih mati sesudah plugin/tema dipulihkan. vd-wp-inti menguji juga versi lama;
            # ditolak = situs tetap error di versi lama → penyebab bukan inti, inti baru dibiarkan
            if core and bersama and inti_lama and versi_wp(akar) != inti_lama and masih_rusak():
                k = langkah_root('inti-kembali', [VD_INTI, 'ganti', user, bersama, inti_lama])
                hasil['inti_dikembalikan'] = k['ok']
                if not k['ok']:
                    k['ok'] = True  # bukan kegagalan langkah: inti terbukti bukan penyebab
                    k['pesan'] = 'inti tetap %s: situs juga error di %s, penyebab bukan inti' % (versi_wp(akar), inti_lama)
            elif core == 'terbaru' and not bersama:
                # DB sudah di-upgrade: tidak dikembalikan (versi db lebih baru aman untuk berkas lama); dump ada di cadangan
                kembalikan_inti(akar, arsip_inti)
                hasil['inti_dikembalikan'] = True
            hasil['dikembalikan'] = True
        except Exception as e:  # noqa: BLE001
            hasil['dikembalikan'] = False
            hasil['pesan'] = ('gagal mengembalikan: %s' % e)[:200]
        hasil['http_akhir'] = cek_http(domain, s.get('sub') or '', ip)
        if tampilan_rusak:
            hasil['tampilan']['akhir'] = banding_tampilan(hasil['tampilan']['sebelum'], sidik_tampilan(
                ambil(domain, s.get('sub') or '', ip)[2], domain, s.get('sub') or '', ip))
    hilang = {i: c for i, c in kirki_sebelum.items() if i not in css_kirki(html)}
    if hilang and hidup(hasil['http_sesudah']) and not hasil.get('dikembalikan'):
        css = '\n/* Dipulihkan %s VelocityGuard: CSS Kirki (%s) hilang sesudah update tema */\n%s\n' % (
            time.strftime('%Y-%m-%d'), ', '.join(sorted(hilang)), '\n'.join(hilang.values()))
        langkah('css-kirki', ['eval', "wp_update_custom_css_post(wp_get_custom_css() . base64_decode('%s'));"
                              % base64.b64encode(css.encode()).decode()], False)
        hasil['css_dipulihkan'] = sorted(hilang)
    # Situs yang memang sudah mati sebelum diperbaiki tidak dihitung gagal karena beranda
    akhir = hasil.get('http_akhir', hasil['http_sesudah'])
    hasil['ok'] = not hasil.get('dikembalikan') and (hidup(akhir) or not hidup(hasil['http_sebelum'])) \
        and all(x['ok'] for x in hasil['langkah'])
    return hasil


def perbaiki(p):
    user = p.get('user') or ''
    if not RE_USER.match(user) or not os.path.isdir('/home/' + user):
        return {'ok': False, 'error': 'akun_tidak_sah'}
    if disuspend(user):
        return {'ok': False, 'error': 'akun_disuspend'}
    wpcli = siapkan_wp()
    if not wpcli:
        return {'ok': False, 'error': 'wp_cli_tidak_tersedia'}
    tanda = time.strftime('%Y%m%d-%H%M%S')
    semua = []
    try:
        for i, s in enumerate((p.get('situs') or [])[:30]):
            try:
                h = satu_situs(user, s, wpcli, tanda, str(p.get('oleh') or '')[:40])
            except Exception as e:  # noqa: BLE001 — satu situs gagal tidak menghentikan yang lain
                h = {'path': s.get('path'), 'domain': s.get('domain'), 'ok': False, 'error': ('%s: %s' % (type(e).__name__, e))[:200]}
            semua.append(h)
            lapor({'situs': h, 'ke': i + 1})
    finally:
        # Cache WP-CLI milik user ikut terhitung kuota akun (yamahaba 24 Okt mati karena 27 MB ini); symlink tidak diikuti
        shutil.rmtree('/tmp/vd-wpcli-' + user, ignore_errors=True)
    return {'ok': True, 'situs': len(semua), 'gagal': sum(1 for h in semua if not h['ok'])}


AKSI = {'perbaiki': perbaiki, 'cek': cek}


def jalankan(kode):
    try:
        p = json.loads(base64.b64decode(kode).decode())
        fn = AKSI.get(p.get('aksi'))
        out = fn(p) if fn else {'ok': False, 'error': 'aksi_tidak_dikenal'}
    except Exception as e:  # noqa: BLE001
        out = {'ok': False, 'error': ('%s: %s' % (type(e).__name__, e))[:200]}
    lapor(out)
