# -*- coding: utf-8 -*-
"""Pantauan Realtime VelocityGuard — agen satu server (dijalankan lewat `ssh ... python3 -`).

Dipakai services/server_pantau.py (halaman /server/pantau). Pemanggil menambahkan `jalankan(<base64 JSON>)`.
Mencetak SATU objek JSON. Wajib jalan di Python 3.6 (CloudLinux 8 platform-python). Ringan: log dibaca MUNDUR
dari ekor sampai melewati batas jendela (maks BACA_MAKS byte per berkas), tanpa scan log domain.

Aksi:
- periksa {jendela}: email (antrean, frozen, kirim/bounce/tunda, auth gagal, spam ditolak, pengirim teratas),
  peretasan (blokir LFD per pemicu, auth SMTP/SSH gagal per IP, WAF ModSecurity), DDoS (SYN_RECV, koneksi
  80/443 per IP, conntrack), sistem (load/CPU, RAM, disk, layanan).
- hapus_frozen {umur}: pesan frozen >= umur detik DISALIN dulu ke /root/velocity-cadangan/exim-frozen-<waktu>/ lalu exim -Mrm.
- tahan_pengirim {pengirim} / lepas_pengirim {pengirim}: exim -Mf / -Mt semua pesan antrean dari pengirim itu (bisa dibalik).
- jalankan_antrean: exim -q di latar (proses antrean sekali).
- spam {jam}: rekap email keluar per pengirim (kirim/bounce/tunda, subjek terbanyak) + email masuk yang ditolak
  (jenis, IP, domain tujuan, alasan) per jam, dari exim mainlog (+ mainlog.1) maks SPAM_MAKS byte. Hanya baca.
- akun_bobol {jam}: akun yang login SMTP SUKSES dengan pola pelaku (banyak negara, kiriman uji pengecek sandi, semburan
  dari IP luar negeri) + apakah sandinya sudah diganti sesudah login terakhir (log DirectAdmin) + daftar akun ditahan.
  {kecuali: [akun]} dilewati (pengguna luar negeri asli). Hanya baca.
- tahan_akun {akun, alasan} / lepas_akun {akun}: tulis/hapus akun di TAHAN (lsearch ACL exim
  /etc/exim.acl_check_recipient.pre.conf: SMTP AUTH dari luar ditolak, webmail/lokal tetap) + bekukan/lepas antreannya.
- ganti_sandi {akun, sandi}: CMD_API_POP modify lewat api-url pemilik domain (kuota & batas kirim dipertahankan),
  passwd/quota/limit disalin dulu ke /root/velocity-cadangan/<domain>-email-<waktu>/, sandi baru dicek ke hash passwd.
"""
import base64
import glob
import ipaddress
import json
import os
import re
import shutil
import subprocess
import time

BACA_MAKS = 16 * 1024 * 1024
BLOK = 256 * 1024
BULAN = {b: i + 1 for i, b in enumerate(('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'))}
IP_RE = r'(\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F]{0,4}(?::[0-9a-fA-F]{0,4}){2,7})'
AKUN_SISTEM = ('root', 'mail', 'diradmin', 'admin', 'apache', 'nobody', 'lsadm')


def jalan(cmd, batas=30, masuk=None):
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE if masuk else None, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, universal_newlines=True, errors='replace')
    except OSError as e:
        return 127, str(e)
    try:
        out, _ = p.communicate(masuk, timeout=batas)
        return p.returncode, out or ''
    except subprocess.TimeoutExpired:
        p.kill()
        return 124, ''


def ada(cmd):
    return shutil.which(cmd) is not None


def baca_mundur(path, batas, waktu, maks=BACA_MAKS):
    """Baris berkas dari ekor ke belakang selama waktu(baris) >= batas (baris tanpa stempel dilewati)."""
    try:
        f = open(path, 'rb')
    except OSError:
        return
    with f:
        f.seek(0, 2)
        pos = f.tell()
        sisa = b''
        dibaca = 0
        while pos > 0 and dibaca < maks:
            n = min(BLOK, pos)
            pos -= n
            f.seek(pos)
            baris = (f.read(n) + sisa).split(b'\n')
            dibaca += n
            sisa = baris.pop(0) if pos > 0 else b''
            for b in reversed(baris):
                t = b.decode('utf-8', 'replace')
                w = waktu(t)
                if w is None:
                    continue
                if w < batas:
                    return
                yield t


def w_iso(t):  # 2026-11-07 16:38:46 (exim) / 2026-11-07 16:38:46.123 (litespeed)
    try:
        return time.mktime(time.strptime(t[:19], '%Y-%m-%d %H:%M:%S'))
    except ValueError:
        return None


def w_syslog(t):  # Nov  7 16:38:46
    try:
        bln = BULAN[t[:3]]
        w = time.mktime(time.strptime('%d-%02d-%02d %s' % (time.localtime().tm_year, bln, int(t[4:6]), t[7:15]), '%Y-%m-%d %H:%M:%S'))
        return w - 365 * 86400 if w > time.time() + 86400 else w
    except (KeyError, ValueError):
        return None


def w_nginx(t):  # 2026/11/07 16:38:46
    try:
        return time.mktime(time.strptime(t[:19], '%Y/%m/%d %H:%M:%S'))
    except ValueError:
        return None


def w_apache(t):  # [Sat Nov 07 16:38:46.123456 2026]
    m = re.match(r'\[\w{3} (\w{3}) (\d{2}) (\d{2}:\d{2}:\d{2})(?:\.\d+)? (\d{4})\]', t)
    if not m:
        return None
    try:
        return time.mktime(time.strptime('%s-%02d-%s %s' % (m.group(4), BULAN[m.group(1)], m.group(2), m.group(3)), '%Y-%m-%d %H:%M:%S'))
    except (KeyError, ValueError):
        return None


def tambah(d, k, n=1):
    d[k] = d.get(k, 0) + n


def teratas(d, n=8):
    return [{'k': k, 'n': v} for k, v in sorted(d.items(), key=lambda x: -x[1])[:n]]


# ---------- email ----------
def antrean():
    if not ada('exim'):
        return {'ada': False}
    _, t = jalan(['exim', '-bpc'], 20)
    try:
        total = int(t.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {'ada': True, 'error': 'exim_bpc'}
    hasil = {'ada': True, 'total': total, 'frozen': None, 'frozen_24j': None, 'pengirim': [], 'tertua_jam': None}
    if total > 20000:  # exim -bp antrean raksasa terlalu berat tiap menit
        return hasil
    _, t = jalan(['exim', '-bp'], 60)
    frozen, frozen_lama, umur_maks, pengirim, pesan = 0, 0, 0, {}, []
    for b in t.splitlines():
        m = re.match(r'\s*(\d+)([mhd])\s+\S+\s+(\S+-\S+-\S+)\s+<([^>]*)>(.*)', b)
        if not m:
            if pesan and b.strip() and not pesan[-1]['ke'] and not b.strip().startswith('D '):
                pesan[-1]['ke'] = b.strip()  # baris penerima pertama di bawah baris pesan
            continue
        n = int(m.group(1))
        jam = n / 60.0 if m.group(2) == 'm' else n * (24 if m.group(2) == 'd' else 1)
        umur_maks = max(umur_maks, jam)
        tambah(pengirim, m.group(4) or '<> (bounce)')
        if 'frozen' in m.group(5):
            frozen += 1
            frozen_lama += 1 if jam >= 24 else 0
        pesan.append({'id': m.group(3), 'dari': m.group(4), 'ke': '', 'jam': round(jam, 1)})
    hasil.update(frozen=frozen, frozen_24j=frozen_lama, tertua_jam=round(umur_maks, 1), pengirim=teratas(pengirim, 6))
    if total <= KELOMPOK_MAKS:
        hasil.update(kelompok_antrean(pesan))
    return hasil


KELOMPOK_MAKS = 2000  # baca msglog per pesan hanya bila antrean wajar (tiap menit)
# Urutan penting: alasan tunda terakhir dicocokkan dari atas. Bounce (<>) dikelompokkan lewat pengirim, bukan alasan.
KELOMPOK_POLA = (
    ('suspend', ('suspended',)),
    ('rate_limit', ('4.7.28', '4.2.1', '4.7.0', 'rate limit', 'ratelimit', 'too many', 'too quickly')),
    ('penuh', ('4.2.2', '5.2.2', 'quota', 'out of storage', 'mailbox full', 'mailbox is full')),
    ('alamat_salah', ('5.1.1', 'does not exist', 'user unknown', 'no such user', 'unrouteable')),
    ('tak_terjangkau', ('timed out', 'refused', 'no route', 'unreachable', 'all hosts', 'retry time not reached')),
)


def kelompok_alasan(dari, alasan):
    if not dari:
        return 'bounce'
    if not alasan or alasan.startswith('Received from'):  # msglog baru berisi baris terima, belum ada percobaan kirim
        return 'baru'
    a = alasan.lower()
    return next((k for k, pola in KELOMPOK_POLA if any(p in a for p in pola)), 'lain')


def ringkas_alasan(alasan):
    """'<alamat> R=.. T=.. defer H=.. [ip]: SMTP error ... RCPT TO:<x>: 452-4.2.2 ...' → '452-4.2.2 ...' (maks 180)."""
    a = re.sub(r'\\n\d{3}[- ]\d\.\d\.\d+|\\n', ' ', alasan)
    a = re.sub(r'^.*?\bdefer\s+', '', a)
    a = re.sub(r'^H=\S+ \[[^\]]+\]:? SMTP error from remote mail server after [^:]+?(?::<[^>]*>)?: ', '', a)
    return re.sub(r'\s+', ' ', a).strip()[:180]


def kelompok_antrean(pesan):
    """Kelompokkan pesan antrean menurut pengirim (<> = bounce) + baris terakhir msglog (alasan tunda terakhir)."""
    _, sp = jalan(['exim', '-bP', 'spool_directory'], 10)
    akar = os.path.join(sp.split('=', 1)[-1].strip() or '/var/spool/exim', 'msglog')
    jalur = {}
    for d, _, berkas in os.walk(akar):  # split_spool_directory → msglog/<sub>/<id>
        for f in berkas:
            jalur[f] = os.path.join(d, f)
    jumlah, contoh = {}, {}
    for p in pesan:
        alasan = ''
        try:
            with open(jalur[p['id']], 'rb') as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 4096))
                baris = [b for b in f.read().decode('utf-8', 'replace').splitlines() if b.strip()]
            alasan = baris[-1][20:] if baris else ''  # buang stempel "YYYY-MM-DD HH:MM:SS "
        except (KeyError, OSError):
            pass
        k = kelompok_alasan(p['dari'], alasan)
        tambah(jumlah, k)
        if len(contoh.setdefault(k, [])) < 3:
            contoh[k].append({'dari': p['dari'] or '<>', 'ke': p['ke'], 'jam': p['jam'],
                              'alasan': ringkas_alasan(alasan)})
    return {'kelompok': jumlah, 'kelompok_contoh': contoh}


def ip_dari(b):
    m = re.search(r'\[(\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F:]+:[0-9a-fA-F:]+)\](?!:\d)', b)
    return m.group(1) if m else None


def email(batas):
    log = '/var/log/exim/mainlog' if os.path.exists('/var/log/exim/mainlog') else '/var/log/exim_mainlog'
    h = {'masuk': 0, 'terkirim': 0, 'bounce': 0, 'tunda': 0, 'auth_gagal': 0, 'rcpt_ditolak': 0, 'spam_ditolak': 0,
         'rbl_ditolak': 0, 'dilarang_kirim': 0}
    auth_ip, kirim_akun, spam_ip = {}, {}, {}
    if not os.path.exists(log):
        return None
    for b in baca_mundur(log, batas, w_iso):
        if ' <= ' in b:
            h['masuk'] += 1
            m = re.search(r' A=\w+:(\S+)', b)
            if m:
                tambah(kirim_akun, m.group(1))
            else:
                m = re.search(r' U=(\S+) P=local', b)
                if m and m.group(1) not in AKUN_SISTEM:
                    tambah(kirim_akun, m.group(1) + ' (skrip lokal)')
        elif ' => ' in b or ' -> ' in b:
            h['terkirim'] += 1
        elif ' ** ' in b:
            h['bounce'] += 1
        elif ' == ' in b:
            h['tunda'] += 1
        elif 'authenticator failed' in b:
            h['auth_gagal'] += 1
            ip = ip_dari(b)
            if ip:
                tambah(auth_ip, ip)
        elif 'rejected' in b:
            ip = ip_dari(b)
            k = b.lower()
            if 'spam' in k and 'spamhaus' not in k:
                h['spam_ditolak'] += 1
            elif 'blocked by' in k or 'spamhaus' in k or 'blacklist' in k or 'listed' in k:
                h['rbl_ditolak'] += 1
            elif 'not allowed to send' in k:
                h['dilarang_kirim'] += 1
                continue
            elif 'rejected rcpt' in k:
                h['rcpt_ditolak'] += 1
                continue
            else:
                continue
            if ip:
                tambah(spam_ip, ip)
    return {'log': h, 'auth_ip': teratas(auth_ip), 'pengirim_akun': teratas(kirim_akun), 'spam_ip': teratas(spam_ip, 5)}


# ---------- peretasan ----------
def lfd(batas):
    pemicu, ip, total = {}, {}, 0
    for b in baca_mundur('/var/log/lfd.log', batas, w_syslog):
        if 'Blocked in csf' not in b and 'Temporary Blocked' not in b:
            continue
        total += 1
        m = re.search(r'\]: \(([^)]+)\)', b)
        tambah(pemicu, m.group(1) if m else 'lain')
        m = re.search(r'(?:from|dari) (\S+)', b)
        if m:
            tambah(ip, m.group(1))
    return {'blokir': total, 'pemicu': teratas(pemicu), 'ip': teratas(ip, 5)}


def ssh_gagal(jendela):
    ip, total = {}, 0
    baris = []
    if ada('journalctl'):
        _, t = jalan(['journalctl', '-q', '--no-pager', '--since', '-%ds' % jendela, '-t', 'sshd', '-t', 'sshd-session', '-o', 'cat'], 20)
        baris = t.splitlines()
    for b in baris:
        if 'Failed password' in b or 'Invalid user' in b or 'authentication failure' in b:
            total += 1
            m = re.search(r'from (\S+)', b)
            if m:
                tambah(ip, m.group(1))
    return {'gagal': total, 'ip': teratas(ip, 5)}


def w_campur(t):  # LiteSpeed DA: baris bawaan ISO, baris ModSecurity berformat Apache
    return w_apache(t) if t.startswith('[') else w_iso(t)


def berkas_galat_web():
    pola = [('/usr/local/lsws/logs/error.log', w_campur),('/var/log/httpd/error_log', w_apache),
            ('/var/log/nginx/error.log', w_nginx)] + [(g, w_nginx) for g in glob.glob('/var/log/nginx/*/*error.log')]
    return [(b, w) for b, w in pola if os.path.exists(b)]


def waf(batas):
    total, aturan, ip, domain = 0, {}, {}, {}
    for b, w in berkas_galat_web():
        for t in baca_mundur(b, batas, w):
            if 'ModSecurity' not in t or 'Warning.' in t:
                continue
            total += 1
            m = re.search(r'\[id "(\d+)"\]', t)
            tambah(aturan, m.group(1) if m else '?')
            m = re.search(r'\[client (\S+?)\]', t) or re.search(r'client: (\S+?),', t) or re.search(r'\[(\d{1,3}(?:\.\d{1,3}){3}):\d+', t)
            if m:
                tambah(ip, m.group(1).rsplit(':', 1)[0] if m.group(1).count(':') == 1 else m.group(1))
            m = re.search(r'\[hostname "([^"]+)"\]', t) or re.search(r'host: "([^"]+)"', t)
            if m:
                tambah(domain, m.group(1))
    return {'tolak': total, 'aturan': teratas(aturan, 5), 'ip': teratas(ip, 5), 'domain': teratas(domain, 5)}


# ---------- DDoS / koneksi ----------
def alamat(a):
    a = a.rsplit(':', 1)[0].strip('[]')
    return a[7:] if a.startswith('::ffff:') else a


def koneksi():
    h = {'syn_recv': 0, 'established': 0, 'time_wait': 0, 'web': 0, 'ip_web': [], 'ip_syn': [], 'conntrack': None, 'conntrack_maks': None}
    _, t = jalan(['ss', '-Htan'], 20)
    per_ip, syn_ip = {}, {}
    for b in t.splitlines():
        k = b.split()
        if len(k) < 5:
            continue
        st, port = k[0], k[3].rsplit(':', 1)[-1]
        if st == 'SYN-RECV':
            h['syn_recv'] += 1
            tambah(syn_ip, alamat(k[4]))
        elif st == 'TIME-WAIT':
            h['time_wait'] += 1
        elif st == 'ESTAB':
            h['established'] += 1
            if port in ('80', '443'):
                h['web'] += 1
                tambah(per_ip, alamat(k[4]))
    h['ip_web'] = teratas(per_ip, 8)
    h['ip_syn'] = teratas(syn_ip, 5)
    h['ip_unik_web'] = len(per_ip)
    for k, f in (('conntrack', '/proc/sys/net/netfilter/nf_conntrack_count'), ('conntrack_maks', '/proc/sys/net/netfilter/nf_conntrack_max')):
        try:
            h[k] = int(open(f).read().strip())
        except (OSError, ValueError):
            pass
    return h


# ---------- sistem ----------
def sistem():
    h = {'cpu': os.cpu_count() or 1}
    try:
        h['load'] = [float(x) for x in open('/proc/loadavg').read().split()[:3]]
    except (OSError, ValueError):
        h['load'] = None
    try:
        mem = dict((b.split(':')[0], int(b.split()[1])) for b in open('/proc/meminfo') if ':' in b)
        h['ram_persen'] = round(100 - 100.0 * mem.get('MemAvailable', 0) / max(mem.get('MemTotal', 1), 1), 1)
        h['swap_persen'] = round(100 - 100.0 * mem.get('SwapFree', 0) / mem['SwapTotal'], 1) if mem.get('SwapTotal') else 0
    except (OSError, ValueError, IndexError):
        pass
    disk = {}
    for m in ('/', '/home', '/var'):
        if os.path.ismount(m):
            s = os.statvfs(m)
            disk[m] = round(100 - 100.0 * s.f_bavail / max(s.f_blocks, 1), 1)
    h['disk'] = disk
    layanan = {}
    for grup in (('exim',), ('dovecot',), ('lsws', 'httpd', 'nginx'), ('mysqld', 'mariadb'), ('lfd',), ('directadmin',)):
        for u in grup:
            if any(os.path.exists(d + u + '.service') for d in ('/usr/lib/systemd/system/', '/etc/systemd/system/', '/lib/systemd/system/')):
                _, s = jalan(['systemctl', 'is-active', u], 5)
                if s.strip() == 'active' or u == grup[-1]:
                    layanan[u] = s.strip() or 'unknown'
                    break
    h['layanan'] = layanan
    return h


def periksa(p):
    jendela = max(60, min(3600, int(p.get('jendela') or 300)))
    mulai = time.time()
    batas = mulai - jendela
    em = email(batas) or {}
    em['antrean'] = antrean()
    return {'ok': True, 't': int(mulai), 'jendela': jendela, 'email': em,
            'retas': {'lfd': lfd(batas), 'ssh': ssh_gagal(jendela), 'waf': waf(batas)},
            'ddos': koneksi(), 'sistem': sistem(), 'detik': round(time.time() - mulai, 2)}


# ---------- spam (halaman /server/spam) ----------
SPAM_MAKS = 96 * 1024 * 1024
JENIS_TOLAK = (  # urutan penting: SPF memuat 'not allowed to send', RBL memuat 'spam' (spamhaus)
    ('rbl', ('spamhaus', 'barracuda', 'blocked by', 'blacklist', 'listed')),
    ('spf', ('spf',)),
    ('spam_isi', ('spam',)),
    ('verifikasi_pengirim', ('sender verify',)),
    ('helo', ('helo',)),
    ('penerima_salah', ('unknown user', 'unrouteable', 'no such user', 'relay not permitted', 'mailbox unavailable')),
)


def jenis_tolak(k):
    return next((j for j, kata in JENIS_TOLAK if any(x in k for x in kata)), 'lainnya')


def alasan_ringkas(b):
    m = re.search(r'rejected [^:]*: ?(.*)$', b)
    a = m.group(1) if m else ''
    a = re.sub(r'\([^)]*\)', '', a)
    a = re.sub(r'[\w.+=-]+@[\w.-]+', '<email>', a)
    a = re.sub(IP_RE, '<ip>', a)
    return a.split(': Please')[0].strip()[:90] or '(tanpa alasan)'


def spam(p):
    jam = max(1, min(48, int(p.get('jam') or 24)))
    kini = time.time()
    batas = kini - jam * 3600
    log = '/var/log/exim/mainlog' if os.path.exists('/var/log/exim/mainlog') else '/var/log/exim_mainlog'
    if not os.path.exists(log):
        return {'ok': True, 'ada': False}
    ember = lambda w: int((kini - w) // 3600)  # 0 = jam terakhir
    per_jam = [[0, 0] for _ in range(jam)]  # [keluar, ditolak]
    pengirim, msg_pengirim, kirim = {}, {}, {}  # kirim: msgid -> [terkirim, bounce, tunda]
    tolak = {'jenis': {}, 'ip': {}, 'domain': {}, 'alasan': {}, 'total': 0}
    auth_ip, auth_gagal, terawal = {}, 0, kini
    maks = SPAM_MAKS
    for berkas in (log, log + '.1'):
        if maks <= 0 or not os.path.exists(berkas):
            break
        jatah = maks
        maks -= min(maks, os.path.getsize(berkas))
        for b in baca_mundur(berkas, batas, w_iso, jatah):
            w = w_iso(b)
            terawal = min(terawal, w)
            e = min(jam - 1, ember(w))
            ms = b[20:].split(' ', 1)[0]
            if ' <= ' in b:
                m = re.search(r' A=\w+:(\S+)', b)
                k = m.group(1) if m else None
                if not k:
                    m = re.search(r' U=(\S+) P=local', b)
                    k = m.group(1) + ' (skrip lokal)' if m and m.group(1) not in AKUN_SISTEM else None
                if not k:
                    continue
                x = pengirim.setdefault(k, {'pesan': 0, 'subjek': {}, 'ip': {}})
                x['pesan'] += 1
                m = re.search(r' T="((?:[^"\\]|\\.)*)"', b)
                if m and len(x['subjek']) < 200:
                    tambah(x['subjek'], m.group(1)[:80])
                ip = ip_dari(b)
                if ip and len(x['ip']) < 50:
                    tambah(x['ip'], ip)
                msg_pengirim[ms] = k
                per_jam[e][0] += 1
            elif ' => ' in b or ' -> ' in b or ' ** ' in b or ' == ' in b:
                i = 0 if (' => ' in b or ' -> ' in b) else 1 if ' ** ' in b else 2
                kirim.setdefault(ms, [0, 0, 0])[i] += 1
            elif 'authenticator failed' in b:
                auth_gagal += 1
                ip = ip_dari(b)
                if ip:
                    tambah(auth_ip, ip)
            elif ' rejected ' in b:
                j = jenis_tolak(b.lower())
                tolak['total'] += 1
                per_jam[e][1] += 1
                tambah(tolak['jenis'], j)
                ip = ip_dari(b)
                if ip and len(tolak['ip']) < 20000:
                    tambah(tolak['ip'], ip)
                m = re.search(r'RCPT <[^@>]*@([^>]+)>', b)
                if m and len(tolak['domain']) < 20000:
                    tambah(tolak['domain'], m.group(1).lower())
                if len(tolak['alasan']) < 2000:
                    tambah(tolak['alasan'], alasan_ringkas(b))
        if terawal <= batas + 60:
            break
    for ms, n in kirim.items():
        k = msg_pengirim.get(ms)
        if k:
            x = pengirim[k]
            for i, kol in enumerate(('terkirim', 'bounce', 'tunda')):
                x[kol] = x.get(kol, 0) + n[i]
    keluar = []
    for k, x in sorted(pengirim.items(), key=lambda v: -v[1]['pesan'])[:40]:
        keluar.append({'pengirim': k, 'pesan': x['pesan'], 'terkirim': x.get('terkirim', 0), 'bounce': x.get('bounce', 0),
                       'tunda': x.get('tunda', 0), 'subjek': teratas(x['subjek'], 3), 'ip': teratas(x['ip'], 3),
                       'subjek_beda': len(x['subjek'])})
    return {'ok': True, 'ada': True, 'jam': jam, 't': int(kini), 'cakupan_jam': round((kini - terawal) / 3600, 1),
            'per_jam': list(reversed(per_jam)), 'keluar': keluar, 'pengirim_total': len(pengirim),
            'auth_gagal': auth_gagal, 'auth_ip': teratas(auth_ip, 10),
            'tolak': {'total': tolak['total'], 'jenis': teratas(tolak['jenis'], 10), 'ip': teratas(tolak['ip'], 15),
                      'domain': teratas(tolak['domain'], 15), 'alasan': teratas(tolak['alasan'], 12)},
            'antrean': antrean(), 'detik': round(time.time() - kini, 2)}


# ---------- akun email dibobol (bagian Peretasan /server/pantau) ----------
GEO_CSV = '/var/lib/csf/Geo/dbip-country-lite.csv'
# Kiriman uji alat pengecek sandi curian sebelum spam (uji mundur sanke+shiro 1–29 Nov 2026): "NB1108", "biLLY #1952643310",
# "Hello # 661875940", "Delivering : true 14521448", teks acak, "SMTP 8743134", "SMTP Test - Credential Verified", "Valid SMTP",
# "SPAMMERS STORE TEST", "Worked -1", "SAMMY_SMTP2SMs". Satu-satunya salah tangkap: "lemlist SMTP Test" (phillip@, dikecualikan).
UJI_RE = re.compile(
    r'^(?:NB\d{3,}|\w+ #\d{6,}|.{1,40} # \d{6,}|Delivering : true.*|(?=[a-z0-9]*\d)(?=[a-z0-9]*[a-z])[a-z0-9]{14,}'
    r'|.*test from smtp.*|.*\bsmtp\b.*\b(?:test|ok|valid|works?|worked|verified|checker)\b.*|.*\b(?:valid|working|live) smtp\b.*'
    r'|smtp(?: server)?(?: all)?(?: \d+)?|.*\bspammers?\b.*|.*\bcredentials? verified\b.*|worked ?-?\d*|\w+_smtp\w*)$', re.I)
TAHAN = '/etc/exim.vg-akun-tahan'  # "akun: t=<epoch> <alasan>" per baris; dibaca ACL exim tiap pesan (tanpa restart)
AKUN_SAH = re.compile(r'^[a-z0-9._+-]+@[a-z0-9.-]+\.[a-z]{2,}$')
RELAY_RESMI = ('.google.com', '.outlook.com')  # "kirim sebagai" Gmail/Outlook; dicek dari PTR (H=), BUKAN rentang IP (pelaku pakai VM Azure)
# Aplikasi new Outlook (akun IMAP/SMTP) login dari server Exchange Online TANPA PTR, HELO *.prod.exchangelabs.com.
# HELO bisa dipalsukan → wajib juga IP di rentang klien Exchange Online (bukan rentang VM Azure). Salah tangkap 4 Des 2026: consultant@asiabizm.
EXO_HELO = '.prod.exchangelabs.com'
EXO_NET = tuple(ipaddress.ip_network(n) for n in ('40.96.0.0/13', '40.104.0.0/15', '52.96.0.0/14', '132.245.0.0/16'))


def relay_exo(helo, ip):
    try:
        return helo.strip('()').lower().rstrip('.').endswith(EXO_HELO) and any(ipaddress.ip_address(ip) in n for n in EXO_NET)
    except ValueError:
        return False
# Login SMTP sukses: baris '<=' (diterima) dan 'rejected RCPT' sesudah login (mis. batas kirim DA habis) sama-sama memuat A=.
AKUN_RE = re.compile(r'\sH=(\S*)[^\[]*\[([0-9a-fA-F.:]+)\].*? A=\w+:(\S+)')


def ip_int(ip):
    a, b, c, d = (int(x) for x in ip.split('.'))
    return (a << 24) | (b << 16) | (c << 8) | d


def negara_ip(ips):
    """IPv4 → kode negara, satu kali sapu CSV dbip (urut naik) tanpa memuat seluruhnya. IPv6/tak dikenal tidak diisi."""
    target = sorted((ip_int(i), i) for i in ips if re.match(r'^\d{1,3}(?:\.\d{1,3}){3}$', i))
    hasil, j = {}, 0
    if not target or not os.path.exists(GEO_CSV):
        return hasil
    with open(GEO_CSV) as f:
        for l in f:
            a, b, c = l.split(',', 3)[:3]
            if ':' in a:
                continue
            s, e = ip_int(a), ip_int(b)
            while j < len(target) and target[j][0] < s:
                j += 1
            while j < len(target) and target[j][0] <= e:
                hasil[target[j][1]] = c.strip()
                j += 1
            if j >= len(target):
                break
    return hasil


def sandi_diganti(akun):
    """Waktu terakhir sandi akun diganti menurut log DirectAdmin (epoch) atau None."""
    _, t = jalan(['grep', '-aF', 'Email %s password changed' % akun, '/var/log/directadmin/system.log'], 20)
    m = re.findall(r'^(\d{4}):(\d\d):(\d\d)-(\d\d:\d\d:\d\d)', t, re.M)
    return time.mktime(time.strptime('%s-%s-%s %s' % m[-1], '%Y-%m-%d %H:%M:%S')) if m else None


def akun_bobol(p):
    """Akun yang login SMTP SUKSES dengan pola pelaku dalam `jam` terakhir. Hanya baca.
    bahaya : ≥3 negara, kiriman uji pengecek sandi dari IP luar negeri, atau ≥20 pesan/jam dari satu IP luar negeri
             (uji mundur 1–29 Nov: akun asli maks 11/jam, akun dibobol 31–199/jam).
    waspada: ≥2 negara luar negeri.
    Klien luar negeri asli biasanya 1 negara (+ID) → tidak tertandai. Login webmail/lokal/server sendiri & relay Gmail/Outlook dilewati."""
    jam = max(1, min(48, int(p.get('jam') or 24)))
    kecuali = {str(a).lower() for a in p.get('kecuali') or []}
    kini = time.time()
    log = '/var/log/exim/mainlog' if os.path.exists('/var/log/exim/mainlog') else '/var/log/exim_mainlog'
    _, t = jalan(['hostname', '-I'], 10)
    lokal = set(t.split()) | {'127.0.0.1', '::1'}
    per = {}
    for b in baca_mundur(log, kini - jam * 3600, w_iso, SPAM_MAKS):
        if ' A=' not in b:
            continue
        m = AKUN_RE.search(b)
        if not m:
            continue
        host, ip, akun = m.group(1) or '', m.group(2), m.group(3).lower()
        if ip in lokal or akun in kecuali or host.lower().rstrip('.').endswith(RELAY_RESMI) or relay_exo(host, ip):
            continue
        x = per.setdefault(akun, {'ip': {}, 'jam_ip': {}, 'uji': [], 'terakhir': 0, 'subjek': {}})
        w = w_iso(b)
        tambah(x['ip'], ip)
        tambah(x['jam_ip'], (ip, int(w // 3600)))
        x['terakhir'] = max(x['terakhir'], w)
        s = re.search(r' T="((?:[^"\\]|\\.)*)"', b)
        s = s.group(1) if s else ''
        tambah(x['subjek'], s[:60])
        if UJI_RE.match(s.strip()):
            x['uji'].append((ip, s[:60]))
    geo = negara_ip({i for x in per.values() for i in x['ip']})
    hasil = []
    for akun, x in per.items():
        neg = {}
        for ip, n in x['ip'].items():
            if geo.get(ip, 'ZZ') != 'ZZ':
                tambah(neg, geo[ip], n)
        luar = [k for k in neg if k != 'ID']
        uji_luar = [s for ip, s in x['uji'] if geo.get(ip, 'ZZ') not in ('ID', 'ZZ')]
        semburan = max([n for (ip, _), n in x['jam_ip'].items() if geo.get(ip, 'ZZ') not in ('ID', 'ZZ')] or [0])
        alasan = []
        if len(neg) >= 3:
            alasan.append('%d negara' % len(neg))
        if uji_luar:
            alasan.append('kiriman uji "%s"' % uji_luar[0])
        if semburan >= 20:
            alasan.append('%d pesan/jam dari 1 IP luar' % semburan)
        status = 'bahaya' if alasan else None
        if not status and len(luar) >= 2:
            alasan.append('%d negara luar' % len(luar))
            status = 'waspada'
        if not status:
            continue
        ganti = sandi_diganti(akun)
        hasil.append({'akun': akun, 'status': status, 'alasan': ', '.join(alasan), 'pesan': sum(x['ip'].values()),
                      'ip': len(x['ip']), 'negara': teratas(neg, 6), 'terakhir': int(x['terakhir']),
                      'subjek': teratas(x['subjek'], 3), 'sandi_diganti': int(ganti) if ganti else None,
                      'ditangani': bool(ganti and ganti > x['terakhir']),
                      'ip_luar': [i for i, _ in sorted(x['ip'].items(), key=lambda kv: -kv[1]) if geo.get(i, 'ZZ') not in ('ID', 'ZZ')][:10]})
    hasil.sort(key=lambda r: (r['ditangani'], r['status'] != 'bahaya', -r['pesan']))
    tahan = []
    for akun, (t, alasan) in daftar_tahan().items():
        ganti = sandi_diganti(akun)
        tahan.append({'akun': akun, 't': t, 'alasan': alasan, 'sandi_diganti': int(ganti) if ganti else None})
    return {'ok': True, 'jam': jam, 'akun': hasil[:20], 'tahan': tahan}


def daftar_tahan():
    hasil = {}
    try:
        with open(TAHAN) as f:
            for l in f:
                m = re.match(r'^([^:#\s]+):\s*t=(\d+)\s*(.*)$', l.strip())
                if m:
                    hasil[m.group(1)] = (int(m.group(2)), m.group(3))
    except OSError:
        pass
    return hasil


def tulis_tahan(d):
    tmp = TAHAN + '.tmp'
    with open(tmp, 'w') as f:
        f.write('# VelocityGuard Penjaga Akun SMTP — diisi dashboard /server/pantau, jangan diedit tangan\n')
        for akun, (t, alasan) in sorted(d.items()):
            f.write('%s: t=%d %s\n' % (akun, t, re.sub(r'[\r\n]', ' ', alasan)[:150]))
    os.chmod(tmp, 0o644)
    os.rename(tmp, TAHAN)


def tahan_akun(p, lepas=False):
    akun = str(p.get('akun') or '').lower()
    if not AKUN_SAH.match(akun):
        return {'ok': False, 'error': 'akun_tidak_sah'}
    d = daftar_tahan()
    if lepas:
        ada_ = d.pop(akun, None) is not None
    else:
        ada_ = akun in d
        d.setdefault(akun, (int(time.time()), str(p.get('alasan') or '')))
    tulis_tahan(d)
    antre = tahan_pengirim({'pengirim': akun}, '-Mt' if lepas else '-Mf')
    return {'ok': True, 'akun': akun, 'sudah': ada_ if not lepas else not ada_, 'jumlah': antre.get('jumlah', 0)}


def ganti_sandi(p):
    """Sandi akun email lewat API DirectAdmin pemilik domain; kuota (byte → MB) & batas kirim dipertahankan."""
    import crypt
    import ssl
    import urllib.parse
    import urllib.request
    akun, sandi = str(p.get('akun') or '').lower(), str(p.get('sandi') or '')
    if not AKUN_SAH.match(akun):
        return {'ok': False, 'error': 'akun_tidak_sah'}
    if not re.match(r'^[A-Za-z0-9!@#%*_.-]{12,64}$', sandi):
        return {'ok': False, 'error': 'sandi_tidak_sah'}
    user, dom = akun.split('@', 1)
    vd = '/etc/virtual/%s' % dom
    pemilik = None
    with open('/etc/virtual/domainowners') as f:
        for l in f:
            k, _, v = l.partition(':')
            if k.strip() == dom:
                pemilik = v.strip()
    if not pemilik or not re.match(r'^[a-z0-9_-]+$', pemilik):
        return {'ok': False, 'error': 'domain_tidak_dikenal'}

    def hash_akun():
        with open(vd + '/passwd') as f:
            for l in f:
                if l.split(':', 1)[0] == user:
                    return l.split(':')[1]
    lama = hash_akun()
    if not lama:
        return {'ok': False, 'error': 'akun_tidak_ada'}
    kuota = 0  # berkas quota tak ada (±70% domain sanke) = tanpa batas → tetap 0
    if os.path.exists(vd + '/quota'):
        with open(vd + '/quota') as f:
            for l in f:
                k, _, v = l.strip().partition(':')
                if k == user and v.isdigit():
                    kuota = int(v) // 1048576
    batas = None
    if os.path.exists('%s/limit/%s' % (vd, user)):
        with open('%s/limit/%s' % (vd, user)) as f:
            batas = f.read().strip()
    cad = '/root/velocity-cadangan/%s-email-%s' % (dom, time.strftime('%Y%m%d-%H%M%S'))
    os.makedirs(cad, 0o700)
    for x in ('passwd', 'quota', 'limit'):
        if os.path.isdir(vd + '/' + x):
            shutil.copytree(vd + '/' + x, cad + '/' + x)
        elif os.path.exists(vd + '/' + x):
            shutil.copy2(vd + '/' + x, cad)
    _, url = jalan(['/usr/local/directadmin/directadmin', 'api-url', '--user=' + pemilik], 30)
    u = urllib.parse.urlsplit((url.strip().splitlines() or [''])[-1])
    if not u.username or not u.password:
        return {'ok': False, 'error': 'api_url_gagal', 'cadangan': cad}
    data = {'action': 'modify', 'domain': dom, 'user': user, 'passwd': sandi, 'passwd2': sandi, 'quota': str(kuota)}
    if batas is not None and batas.isdigit():
        data['limit'] = batas
    req = urllib.request.Request('https://%s:%s/CMD_API_POP' % (u.hostname, u.port or 2222),
                                 urllib.parse.urlencode(data).encode(), method='POST')
    req.add_header('Authorization', 'Basic ' + base64.b64encode(('%s:%s' % (u.username, u.password)).encode()).decode())
    ktx = ssl._create_unverified_context()  # DA lokal, sertifikat bisa untuk nama lain
    jawab = urllib.parse.parse_qs(urllib.request.urlopen(req, timeout=60, context=ktx).read().decode(errors='replace'))
    if (jawab.get('error') or ['1'])[0] != '0':
        return {'ok': False, 'error': 'da_menolak', 'pesan': (jawab.get('text') or [''])[0][:200], 'cadangan': cad}
    baru = hash_akun()
    ok = bool(baru and baru != lama and crypt.crypt(sandi, baru) == baru)
    return {'ok': ok, 'error': None if ok else 'hash_tidak_cocok', 'akun': akun, 'kuota_mb': kuota, 'limit': batas,
            'cadangan': cad, 't': int(time.time())}



KARANTINA = '/etc/exim.vg-ip-karantina'  # "alamat|*@domain: IP" dibaca router exim karantina_spam (lsearch*@, tanpa restart)
KUNCI_KARANTINA = re.compile(r'^(\*|[a-z0-9._+-]+)@[a-z0-9.-]+\.[a-z]{2,}$')
DNSBL = {'zen.spamhaus.org': range(2, 12), 'b.barracudacentral.org': (2,), 'bl.spamcop.net': (2,)}


def baca_karantina():
    hasil = []
    try:
        with open(KARANTINA) as f:
            for l in f:
                m = re.match(r'^([^:#\s]+):\s*(\S+)', l)
                if m:
                    hasil.append([m.group(1), m.group(2)])
    except OSError:
        pass
    return hasil


def karantina(p):
    """IP Karantina Spam (exim gerbang = shiro). `isi` [[kunci, ip], ...] → tulis ulang daftar; selalu kembalikan daftar
    terpasang + status tiap IP di `ips` (PTR cocok balik, blacklist) + kiriman 24 jam lewat transport karantina."""
    import socket
    _, t = jalan(['hostname', '-I'], 10)
    lokal = set(t.split())
    if p.get('isi') is not None:
        isi = [(str(k).lower(), str(ip)) for k, ip in p['isi']]
        salah = [k for k, ip in isi if not KUNCI_KARANTINA.match(k) or ip not in lokal]
        if salah:
            return {'ok': False, 'error': 'isi_tidak_sah', 'pesan': ', '.join(salah[:5])}
        tmp = KARANTINA + '.tmp'
        with open(tmp, 'w') as f:
            f.write('# VelocityGuard IP Karantina Spam — diisi dashboard /server/pantau, jangan diedit tangan\n')
            for k, ip in sorted(set(isi)):
                f.write('%s: %s\n' % (k, ip))
        os.chmod(tmp, 0o644)
        os.rename(tmp, KARANTINA)
    status = {}
    for ip in p.get('ips') or []:
        if ip not in lokal:
            status[ip] = {'error': 'bukan_ip_server'}
            continue
        try:
            ptr = socket.gethostbyaddr(ip)[0].rstrip('.').lower()
        except OSError:
            ptr = None
        try:
            maju = socket.gethostbyname_ex(ptr)[2] if ptr else []
        except OSError:
            maju = []
        hitam, tak_bisa = [], []
        balik = '.'.join(reversed(ip.split('.')))
        for zona, kode in DNSBL.items():
            try:
                jawab = socket.gethostbyname('%s.%s' % (balik, zona))
            except OSError:
                continue
            if jawab.startswith('127.255.255.'):  # resolver publik ditolak (Spamhaus) → tak bisa dicek, bukan bersih
                tak_bisa.append(zona)
            elif jawab.startswith('127.0.0.') and int(jawab.rsplit('.', 1)[1]) in kode:
                hitam.append(zona)
        status[ip] = {'ptr': ptr, 'cocok': ip in maju, 'blacklist': hitam, 'tak_bisa_cek': tak_bisa}
    kirim, pengirim = {}, {}
    log = '/var/log/exim/mainlog' if os.path.exists('/var/log/exim/mainlog') else '/var/log/exim_mainlog'
    for b in baca_mundur(log, time.time() - 86400, w_iso, SPAM_MAKS):
        m = re.search(r' T=(remote_smtp_karantina\w*)', b)
        if not m:
            continue
        jenis = 'terkirim' if ' => ' in b or ' -> ' in b else 'gagal' if ' ** ' in b else 'tunda' if ' == ' in b else None
        if not jenis:
            continue
        x = kirim.setdefault(m.group(1), {'terkirim': 0, 'gagal': 0, 'tunda': 0})
        x[jenis] += 1
        f = re.search(r' F=<([^>]*)>', b)
        if f and jenis == 'terkirim':
            tambah(pengirim, f.group(1).lower())
    return {'ok': True, 'isi': baca_karantina(), 'ip': status, 'kirim': kirim, 'pengirim': pengirim}


# ---------- tindakan ----------
def id_sah(i):
    return re.match(r'^[0-9A-Za-z]{6}-[0-9A-Za-z]{6,11}-[0-9A-Za-z]{2,4}$', i or '') is not None


def berkas_spool(i):
    return glob.glob('/var/spool/exim/input/*/%s-[HD]' % i) + glob.glob('/var/spool/exim/input/%s-[HD]' % i)


def hapus_frozen(p):
    umur = max(3600, int(p.get('umur') or 86400))
    _, t = jalan(['exiqgrep', '-z', '-i', '-o', str(umur)], 60)
    ids = [i for i in t.split() if id_sah(i)]
    if not ids:
        return {'ok': True, 'jumlah': 0}
    cad = '/root/velocity-cadangan/exim-frozen-%s' % time.strftime('%Y%m%d-%H%M%S')
    os.makedirs(cad, 0o700)
    kurang = 0
    for i in ids:
        f = berkas_spool(i)
        kurang += 0 if f else 1
        for x in f:
            shutil.copy2(x, cad)
    if kurang:  # tiap pesan wajib punya salinan; ada yang tak tersalin = batal hapus
        return {'ok': False, 'error': 'salin_cadangan_gagal', 'cadangan': cad, 'kurang': kurang}
    kode, out = jalan(['exim', '-Mrm'] + ids, 180)
    return {'ok': kode == 0, 'jumlah': len(ids), 'cadangan': cad, 'keluaran': out.strip()[-300:]}


def pesan_pengirim(pengirim):
    if not re.match(r'^[\w.+=-]+@[\w.-]+$', pengirim or ''):
        return None
    _, t = jalan(['exiqgrep', '-i', '-f', '^<?%s>?$' % re.escape(pengirim)], 60)
    return [i for i in t.split() if id_sah(i)]


def tahan_pengirim(p, opsi='-Mf'):
    ids = pesan_pengirim(p.get('pengirim'))
    if ids is None:
        return {'ok': False, 'error': 'pengirim_tidak_sah'}
    if not ids:
        return {'ok': True, 'jumlah': 0}
    kode, out = jalan(['exim', opsi] + ids, 120)
    return {'ok': kode == 0, 'jumlah': len(ids), 'keluaran': out.strip()[-300:]}


def jalankan_antrean(_):
    subprocess.Popen(['nice', '-n', '10', 'exim', '-q'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     preexec_fn=os.setsid)
    return {'ok': True}


AKSI = {'periksa': periksa, 'hapus_frozen': hapus_frozen, 'tahan_pengirim': tahan_pengirim,
        'lepas_pengirim': lambda p: tahan_pengirim(p, '-Mt'), 'jalankan_antrean': jalankan_antrean, 'spam': spam,
        'akun_bobol': akun_bobol, 'tahan_akun': tahan_akun, 'lepas_akun': lambda p: tahan_akun(p, True),
        'ganti_sandi': ganti_sandi, 'karantina': karantina}


def jalankan(kode):
    p = json.loads(base64.b64decode(kode).decode())
    f = AKSI.get(p.get('aksi'))
    try:
        hasil = f(p) if f else {'ok': False, 'error': 'aksi_tidak_dikenal'}
    except Exception as e:  # noqa: BLE001
        hasil = {'ok': False, 'error': 'galat', 'pesan': str(e)[:300]}
    print(json.dumps(hasil, ensure_ascii=False))
