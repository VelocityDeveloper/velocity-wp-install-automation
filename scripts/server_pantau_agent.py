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
        pesan.append({'id': m.group(3), 'dari': m.group(4), 'ke': '', 'jam': round(jam, 1), 'beku': 'frozen' in m.group(5)})
    hasil.update(frozen=frozen, frozen_24j=frozen_lama, tertua_jam=round(umur_maks, 1), pengirim=teratas(pengirim, 6))
    if total <= KELOMPOK_MAKS:
        hasil.update(kelompok_antrean(pesan))
    return hasil


KELOMPOK_MAKS = 2000  # baca msglog per pesan hanya bila antrean wajar (tiap menit)
# Urutan penting: alasan tunda terakhir dicocokkan dari atas. Bounce (<>) dikelompokkan lewat pengirim, bukan alasan.
KELOMPOK_POLA = (
    ('suspend', ('suspended',)),
    ('lain', ('suspicious due to', 'nature of the content')),  # Gmail 421-4.7.0 tolak isi pesan, bukan reputasi IP
    ('penuh', ('receiving mail at a rate',)),  # Gmail 450-4.2.1 = penerima kebanjiran
    ('tak_terjangkau', ('not yet authorized', 'greylist')),  # greylisting, lolos saat dicoba ulang
    ('rate_limit', ('4.7.28', '4.2.1', '4.7.0', 'rate limit', 'ratelimit', 'too many', 'too quickly')),
    ('penuh', ('4.2.2', '5.2.2', 'quota', 'out of storage', 'mailbox full', 'mailbox is full')),
    ('alamat_salah', ('5.1.1', 'does not exist', 'user unknown', 'no such user', 'unrouteable')),
    # 451 Temporary local problem = gangguan di server penerima sendiri (unionmetal.co.id 16 Des 2026), dicoba ulang otomatis;
    # host lookup did not complete = DNS domain tujuan SERVFAIL (indotradamerdeka.my.id 16 Des 2026)
    ('tak_terjangkau', ('timed out', 'refused', 'no route', 'unreachable', 'all hosts', 'retry time not reached',
                        'temporary local problem', 'host lookup did not complete')),
)


def kelompok_alasan(dari, alasan, beku=False):
    if not dari:  # pantulan ke kotak lokal yang penuh = klien kita tak bisa menerima email (12 Des 2026); sisanya terhapus sendiri
        return 'kotak_klien' if 'T=dovecot' in alasan and '5.2.2' in alasan else 'bounce'
    if alasan.startswith('frozen by'):  # ACL Penjaga Email Judol atau tombol Tahan: sengaja kita bekukan
        return 'ditahan'
    if beku:  # exim -Mf (tombol Tahan / admin) tak menulis msglog; exim sendiri hanya membekukan bounce (16 Des 2026)
        return 'ditahan'
    if not alasan or alasan.startswith('Received from'):  # msglog baru berisi baris terima, belum ada percobaan kirim
        return 'baru'
    a = alasan.lower()
    return next((k for k, pola in KELOMPOK_POLA if any(p in a for p in pola)), 'lain')


def ringkas_alasan(alasan):
    """'<alamat> R=.. T=.. defer H=.. [ip]: SMTP error ... RCPT TO:<x>: 452-4.2.2 ...' → '452-4.2.2 ...' (maks 180)."""
    a = re.sub(r'\\n\d{3}[- ]\d\.\d\.\d+|\\n', ' ', alasan)
    a = re.sub(r'^.*?\bdefer\s+', '', a)
    a = re.sub(r'^.*?LMTP error(?: after [^:]+?(?::<[^>]*>)?)?: ', '', a)
    a = re.sub(r'^H=\S+ \[[^\]]+\]:? SMTP error from remote mail server after [^:]+?(?::<[^>]*>)?: ', '', a)
    return re.sub(r'\s+', ' ', a).strip()[:180]


def baca_awal(jalur, n=2048):
    try:
        with open(jalur, 'rb') as f:
            return f.read(n).decode('utf-8', 'replace')
    except OSError:
        return ''


def kelompok_pantulan(teks, alasan):
    """Isi awal pantulan exim (-D) → ('kotak_klien', alasan asli) bila kotak lokal penuh, selain itu ('bounce', alasan)."""
    # "after RCPT TO:<x>:" (kuota kotak) atau "after end of data:" (kuota hosting, herosatriatransindo 18 Des 2026)
    m = re.search(r'LMTP error after [^\n]*?:\s*(552 5\.2\.2 <([^>]+)>[^\n]*)', teks)
    return ('kotak_klien', f"{m.group(2)} F=<> T=dovecot_lmtp: LMTP error: {m.group(1).strip()}") if m else ('bounce', alasan)


def masih_penuh(alamat, simpan):
    """Kotak lokal masih penuh SEKARANG: kuota kotak (doveadm) ≥100% atau kuota hosting pemilik terlampaui (quota '*')."""
    if alamat not in simpan:
        _, out = jalan(['doveadm', 'quota', 'get', '-u', alamat], 10)
        m = re.search(r'STORAGE\s+\d+\s+\d+\s+(\d+)', out)
        hasil = bool(m and int(m.group(1)) >= 100)
        if not hasil:
            pemilik = ''
            try:
                with open('/etc/virtual/domainowners') as f:
                    dom = alamat.rsplit('@', 1)[-1].lower()
                    pemilik = next((b.split(':', 1)[1].strip() for b in f if b.split(':', 1)[0].strip().lower() == dom), '')
            except OSError:
                pass
            if pemilik:
                _, out = jalan(['quota', '-w', '-u', pemilik], 10)
                hasil = bool(re.search(r'^\S+\s+\d+\*', out, re.M))
        simpan[alamat] = hasil
    return simpan[alamat]


def kelompok_antrean(pesan):
    """Kelompokkan pesan antrean menurut pengirim (<> = bounce) + baris terakhir msglog (alasan tunda terakhir)."""
    _, sp = jalan(['exim', '-bP', 'spool_directory'], 10)
    akar = os.path.join(sp.split('=', 1)[-1].strip() or '/var/spool/exim', 'msglog')
    jalur, isi, penuh, rekap = {}, {}, {}, {}
    for d, _, berkas in os.walk(akar):  # split_spool_directory → msglog/<sub>/<id>
        for f in berkas:
            jalur[f] = os.path.join(d, f)
    for d, _, berkas in os.walk(os.path.join(os.path.dirname(akar), 'input')):
        for f in berkas:
            if f.endswith('-D'):
                isi[f[:-2]] = os.path.join(d, f)
    jumlah, contoh = {}, {}
    for p in pesan:
        alasan = ''
        try:
            with open(jalur[p['id']], 'rb') as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 4096))
                # penerima yang sudah terkirim bukan alasan tunda; ambil baris tunda penerima lain
                baris = [b for b in f.read().decode('utf-8', 'replace').splitlines()
                         if b.strip() and not b.startswith('*** Frozen') and not b.rstrip().endswith('transport succeeded')]
            alasan = baris[-1][20:] if baris else ''  # buang stempel "YYYY-MM-DD HH:MM:SS "
        except (KeyError, OSError):
            pass
        k = kelompok_alasan(p['dari'], alasan, p.get('beku'))
        if k == 'bounce' and p['id'] in isi:
            # pantulan email dari LUAR yang ditolak kotak lokal penuh: alasan msglog = penolakan alamat pantul pengirim
            # (mis. 550 5.1.1 bounce+…@upoint.id), alasan aslinya hanya ada di isi pantulan (bospulsapayment 19 Des 2026)
            k, alasan = kelompok_pantulan(baca_awal(isi[p['id']]), alasan)
        m = re.search(r'5\.2\.2 <([^>]+)>', alasan) if k == 'kotak_klien' else None
        if m:  # rekap per kotak untuk tabel dashboard; kotak yang sudah dilonggarkan = pantulan lama, bukan perlu perhatian
            r = rekap.setdefault(m.group(1).lower(), {'kotak': m.group(1).lower(), 'n': 0, 'jam': 0,
                                                       'masih_penuh': masih_penuh(m.group(1), penuh), 'alasan': ringkas_alasan(alasan)})
            r['n'] += 1
            r['jam'] = max(r['jam'], p['jam'])
            k = k if r['masih_penuh'] else 'bounce'
        tambah(jumlah, k)
        ra, ck = ringkas_alasan(alasan), contoh.setdefault(k, [])
        # kotak_klien: satu contoh per kotak penuh (189 pantulan satu kotak tak boleh menutupi kotak lain)
        if k == 'kotak_klien' and any(c['alasan'] == ra for c in ck):
            continue
        if len(ck) < (8 if k == 'kotak_klien' else 3):
            ck.append({'dari': p['dari'] or '<>', 'ke': p['ke'], 'jam': p['jam'], 'alasan': ra})
    kotak = sorted(rekap.values(), key=lambda r: (not r['masih_penuh'], -r['n']))
    return {'kelompok': jumlah, 'kelompok_contoh': contoh, 'kotak_penuh': kotak}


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


# ---------- terusan berbahaya (mode catat, 19 Des 2026) ----------
# rspamd /etc/rspamd/lua.local.d/vg_terusan.lua mencatat email masuk berarsip bersandi/tak terbaca + subjek tagihan.
# Agen menilai: diteruskan ke luar (aliases)? pengirim dikenal (domain kotak pernah mengirim ke dia, mainlog ±14 hari)?
# daftar putih /etc/exim.vg-terusan-putih (alamat atau domain per baris)? → "akan ditahan" bila lolos semua.
TERUSAN_LOG = '/var/log/vg-terusan/terusan.log'
TERUSAN_CACHE = '/var/lib/vg-pantau/terusan.json'
TERUSAN_PUTIH = '/etc/exim.vg-terusan-putih'


def terusan_tujuan(kotak):
    """Alamat luar tujuan terusan kotak lokal dari /etc/virtual/<domain>/aliases ([] = tidak diteruskan ke luar)."""
    lp, _, dom = kotak.partition('@')
    try:
        with open(f'/etc/virtual/{dom}/aliases') as f:
            baris = next((b.split(':', 1)[1] for b in f if b.split(':', 1)[0].strip().lower() == lp), '')
    except OSError:
        return []
    lokal = set()
    try:
        with open('/etc/virtual/domainowners') as f:
            lokal = {b.split(':', 1)[0].strip().lower() for b in f if ':' in b}
    except OSError:
        pass
    return [a for a in (x.strip().lower() for x in baris.split(',')) if '@' in a and a.rsplit('@', 1)[1] not in lokal]


def terusan_dikenal(dari, kotak, kecuali=''):
    """'' bila asing; selain itu alasannya. Dikenal = domain kotak pernah mengirim ke alamat ini, ATAU alamat ini sudah
    berkirim ke domain kotak pada ≥2 hari berbeda sebelumnya (pemakai terusan biasanya membalas dari Gmail, jadi
    balasan tidak tercatat di server: macmahon.co.id → prokalibrasi 19 Des 2026). Sumber: mainlog sekarang + 1 putaran."""
    dom = kotak.rsplit('@', 1)[-1]
    lama = sorted(glob.glob('/var/log/exim/mainlog-*'))[-1:]  # putaran terakhir (mingguan, bisa .gz)

    def cari(pola):
        out = jalan(['grep', '-ahF'] + pola + ['/var/log/exim/mainlog'], 20)[1]
        return out + ''.join(jalan(['zgrep' if f.endswith('.gz') else 'grep', '-ahF'] + pola + [f], 30)[1] for f in lama)

    out = cari(['-e', f'> {dari}', '-e', f'<= {dari} '])
    keluar, masuk = set(), {}
    for b in out.splitlines():
        p = b.split(' ', 3)
        if len(p) < 4 or p[2] == kecuali:
            continue
        if p[3].startswith('<= '):
            masuk[p[2]] = p[0]
        else:
            keluar.add(p[2])
    if not keluar and not masuk:
        return ''
    pola = []
    for i in (list(keluar) + list(masuk))[:300]:
        pola += ['-e', f' {i} ']
    out = cari(pola)
    hari = set()
    for b in out.splitlines():
        p = b.split(' ', 3)
        if len(p) < 4:
            continue
        if p[2] in keluar and re.match(r'<= \S+@' + re.escape(dom) + r' ', p[3]):
            return 'domain kotak pernah mengirim ke pengirim ini'
        if p[2] in masuk and re.match(r'[=-]> ', p[3]) and f'@{dom}' in p[3]:
            hari.add(masuk[p[2]])
    return f'pengirim sudah berkirim ke domain ini {len(hari)} hari berbeda' if len(hari) >= 2 else ''


def terusan_putih(alamat):
    try:
        with open(TERUSAN_PUTIH) as f:
            daftar = {b.strip().lower() for b in f if b.strip() and not b.startswith('#')}
    except OSError:
        return False
    return alamat in daftar or alamat.rsplit('@', 1)[-1] in daftar


def terusan_curiga(hari=7):
    if not os.path.exists(TERUSAN_LOG):
        return None
    try:
        with open(TERUSAN_CACHE) as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    batas = time.time() - hari * 86400
    hasil, phishing, kampanye = [], 0, {}
    for berkas in (TERUSAN_LOG + '.1', TERUSAN_LOG):
        try:
            baris = open(berkas, errors='replace').read().splitlines()
        except OSError:
            continue
        for b in baris:
            try:
                x = json.loads(b)
            except ValueError:
                continue
            if x.get('t', 0) < batas or not x.get('id'):
                continue
            dari = (x.get('dari') or x.get('dari_mime') or '').lower()
            if 'phishing' in (x.get('jenis') or []):  # ringkasan semua kotak (bukan hanya terusan): kampanye per subjek
                phishing += len(x.get('rcpt') or [1])
                tambah(kampanye, re.sub(r'[\dA-Z]{2}-\d+/[A-Z]\.\d+|\d+', '#', x.get('subjek', ''))[:80], len(x.get('rcpt') or [1]))
            for kotak in x.get('rcpt') or []:
                kunci = f"{x['id']}|{kotak}"
                if kunci not in cache:
                    tujuan = terusan_tujuan(kotak)
                    cache[kunci] = {'tujuan': tujuan, 'dikenal': (tujuan and dari and terusan_dikenal(dari, kotak, x['id'])) or ''}
                c = cache[kunci]
                if not c['tujuan']:
                    continue  # tidak diteruskan ke luar: aturan terusan tidak berlaku
                putih = bool(dari) and terusan_putih(dari)
                hasil.append({'t': x['t'], 'id': x['id'], 'kotak': kotak, 'ke': c['tujuan'], 'dari': dari,
                              'subjek': x.get('subjek', ''), 'arsip': x.get('arsip', []), 'ip': x.get('ip', ''),
                              'jenis': x.get('jenis') or ['arsip_sandi'], 'nama': x.get('nama', ''),
                              'status': 'dikecualikan' if (c['dikenal'] or putih) else 'akan_ditahan',
                              'alasan': '; '.join(x.get('alasan') or ['arsip bersandi + subjek tagihan']) +
                              (f" · dikecualikan: {c['dikenal'] or 'daftar putih'}" if (c['dikenal'] or putih) else '')})
    hidup = {f"{h['id']}|{h['kotak']}" for h in hasil}
    try:
        os.makedirs(os.path.dirname(TERUSAN_CACHE), exist_ok=True)
        with open(TERUSAN_CACHE, 'w') as f:
            json.dump({k: v for k, v in cache.items() if k in hidup}, f)
    except OSError:
        pass
    hasil.sort(key=lambda h: -h['t'])
    return {'mode': 'catat', 'hari': hari, 'akan_ditahan': sum(h['status'] == 'akan_ditahan' for h in hasil),
            'daftar': hasil[:50], 'phishing_masuk': phishing, 'kampanye': teratas(kampanye, 5)}


TOLAK_LOG = '/var/log/vg-terusan/tolak.log'
TOLAK_CACHE = '/var/lib/vg-pantau/tolak.json'


def email_ditolak(hari=7, maks=60):
    """Email masuk yang DITOLAK rspamd (vg_terusan.lua → tolak.log) untuk dicek benar/salah blokir. perlu_cek = skor dekat
    ambang (<18, batas tolak 15) atau pengirim dikenal domain penerima (lihat terusan_dikenal)."""
    if not os.path.exists(TOLAK_LOG):
        return None
    try:
        with open(TOLAK_CACHE) as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    batas, semua, alasan = time.time() - hari * 86400, [], {}
    for berkas in (TOLAK_LOG + '.1', TOLAK_LOG):
        try:
            baris = open(berkas, errors='replace').read().splitlines()
        except OSError:
            continue
        for b in baris:
            try:
                x = json.loads(b)
            except ValueError:
                continue
            if x.get('t', 0) >= batas:
                semua.append(x)
                tambah(alasan, re.sub(r'\(.*', '', (x.get('simbol') or ['?'])[0]))
    semua.sort(key=lambda x: -x['t'])
    hasil, hidup, baru = [], set(), 0
    for x in semua[:200]:  # cek pengirim dikenal (grep mainlog ±0,7 dtk) hanya yang terbaru, maks 10 per putaran, disimpan
        dari, rcpt = (x.get('dari') or x.get('dari_mime') or '').lower(), (x.get('rcpt') or [''])[0]
        kunci = f"{x.get('t')}|{dari}|{rcpt}"
        hidup.add(kunci)
        if kunci not in cache and baru < 10:
            baru += 1
            cache[kunci] = (dari and rcpt and terusan_dikenal(dari, rcpt)) or ''
        dikenal = cache.get(kunci, '')
        hasil.append({'t': x['t'], 'ke': x.get('rcpt') or [], 'dari': dari, 'nama': x.get('nama', ''), 'ip': x.get('ip', ''),
                      'subjek': x.get('subjek', ''), 'skor': x.get('skor'), 'simbol': x.get('simbol') or [],
                      'pre': x.get('pre') or '', 'cuplikan': x.get('cuplikan', ''), 'dikenal': dikenal,
                      'perlu_cek': bool(dikenal) or (x.get('skor') or 99) < 18})
    try:
        os.makedirs(os.path.dirname(TOLAK_CACHE), exist_ok=True)
        with open(TOLAK_CACHE, 'w') as f:
            json.dump({k: v for k, v in cache.items() if k in hidup}, f)
    except OSError:
        pass
    hasil.sort(key=lambda h: (not h['perlu_cek'], -h['t']))
    return {'hari': hari, 'jumlah': len(semua), 'perlu_cek': sum(h['perlu_cek'] for h in hasil), 'alasan': teratas(alasan, 6),
            'daftar': hasil[:maks]}


# ---------- daftar blokir email (21 Des 2026) ----------
BLOKIR_LOGIN = ('/etc/virtual/blacklist_smtp_usernames', '/etc/virtual/blacklist_usernames')  # isi "akun:waktu"
BLOKIR_PENGIRIM = '/etc/virtual/blacklist_senders'  # "*@domain"; pola *@*.domain TIDAK cocok di exim (diuji 21 Des) → dilewati
BLOKIR_ACL = '/etc/exim.acl_check_recipient.pre.conf'  # sender_domains = a.com : *.a.com
BLOKIR_CACHE = '/var/lib/vg-pantau/blokir.json'
BLOKIR_JEDA = 600


def _baris(path):
    try:
        with open(path, errors='replace') as f:
            return [b.strip() for b in f if b.strip() and not b.strip().startswith('#')]
    except OSError:
        return []


def _blokir_hitung(log, domain):
    """{sejak, akun: {k: [n, waktu terakhir]}, domain: {...}} dari mainlog yang sedang berjalan (putaran mingguan)."""
    h = {'sejak': '', 'akun': {}, 'domain': {}}
    try:
        with open(log, errors='replace') as f:
            h['sejak'] = f.readline()[:16]
    except OSError:
        return h

    def catat(peta, k, b):
        peta[k] = [peta.get(k, [0])[0] + 1, b[:16]]
    for b in jalan(['grep', '-aiE', 'is blocked via|rejected RCPT.*(Pengirim ditolak|blocked.due.to.spam)', log], 15)[1].splitlines():
        m = re.search(r'account (\S+) is blocked via', b)
        if m:
            catat(h['akun'], m.group(1).lower(), b)
            continue
        m = re.search(r' F=<[^>]*@([^>@]+)>', b)
        d = m.group(1).lower() if m else ''
        k = next((x for x in domain if d == x or d.endswith('.' + x)), None)
        if k:
            catat(h['domain'], k, b)
    return h


def daftar_blokir(log='/var/log/exim/mainlog'):
    """Login klien yang dilarang mengirim + domain luar yang ditolak masuk. Hitungan percobaan disegarkan tiap BLOKIR_JEDA."""
    login = {}
    for f in BLOKIR_LOGIN:
        for b in _baris(f):
            k, _, t = b.partition(':')
            login[k.lower()] = int(t) if t.isdigit() else 0
    domain = {}
    for b in _baris(BLOKIR_PENGIRIM):
        if re.match(r'^\*@[\w-]+(\.[\w-]+)+$', b):
            domain[b[2:].lower()] = False
    for b in _baris(BLOKIR_ACL):
        m = re.match(r'sender_domains\s*=\s*(.+)', b)
        for x in m.group(1).split(':') if m else ():
            x = x.strip().lower()
            domain[x[2:] if x.startswith('*.') else x] = domain.get(x, False) or x.startswith('*.')
    pemilik = {}
    if any('@' not in k for k in login):
        for b in _baris('/etc/virtual/domainowners'):
            d, _, u = b.partition(':')
            if u.strip() in login:
                pemilik.setdefault(u.strip(), []).append(d)
    try:
        with open(BLOKIR_CACHE) as f:
            c = json.load(f)
    except (OSError, ValueError):
        c = {}
    kunci = sorted(domain)
    if c.get('kunci') != kunci or not 0 <= time.time() - c.get('t', 0) < BLOKIR_JEDA:
        c = {'t': time.time(), 'kunci': kunci, **_blokir_hitung(log, kunci)}
        try:
            os.makedirs(os.path.dirname(BLOKIR_CACHE), exist_ok=True)
            with open(BLOKIR_CACHE, 'w') as f:
                json.dump(c, f)
        except OSError:
            pass

    def baris(k, peta):
        n, akhir = peta.get(k, (0, ''))
        return {'k': k, 'n': n, 'akhir': akhir}
    return {'sejak': c['sejak'],
            'login': sorted(({**baris(k, c['akun']), 't': t, 'hosting': '@' not in k, 'domain': pemilik.get(k, [])[:3]}
                             for k, t in login.items()), key=lambda x: (-x['n'], x['k'])),
            'domain': [{**baris(k, c['domain']), 'subdomain': domain[k]} for k in kunci]}


# ---------- peretasan ----------
LFD_CRAWLER = {'vwafai', 'vwafcrawler', 'vwafbot'}


def lfd(batas):
    pemicu, ip, total, crawler = {}, {}, 0, 0
    for b in baca_mundur('/var/log/lfd.log', batas, w_syslog):
        if 'Blocked in csf' not in b and 'Temporary Blocked' not in b:
            continue
        m = re.search(r'\]: \(([^)]+)\)', b)
        k = m.group(1) if m else 'lain'
        tambah(pemicu, k)
        # crawler/bot WAF diblokir rutin ratusan/5 mnt → tidak dihitung serangan (status Peretasan), 16 Des 2026
        if k in LFD_CRAWLER:
            crawler += 1
            continue
        total += 1
        m = re.search(r'(?:from|dari) (\S+)', b)
        if m:
            tambah(ip, m.group(1))
    return {'blokir': total, 'crawler': crawler, 'pemicu': teratas(pemicu), 'ip': teratas(ip, 5)}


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
    # rspamd/clamd@scan/unbound (16 Des 2026): mati = email tetap jalan TANPA penyaring spam/antivirus/cek daftar hitam → wajib terlihat
    for grup in (('exim',), ('dovecot',), ('lsws', 'httpd', 'nginx'), ('mysqld', 'mariadb'), ('lfd',), ('directadmin',),
                 ('rspamd',), ('clamd@scan',), ('unbound',)):
        for u in grup:
            berkas = re.sub(r'@.*', '@', u) + '.service'  # unit templat clamd@scan → clamd@.service
            if any(os.path.exists(d + berkas) for d in ('/usr/lib/systemd/system/', '/etc/systemd/system/', '/lib/systemd/system/')):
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
    em['terusan'] = terusan_curiga()
    em['ditolak'] = email_ditolak()
    em['blokir'] = daftar_blokir()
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


def tujuan_email(b):
    if ' R=relay_shiro ' in b:
        return 'relay'
    m = re.search(r' H=(\S+)', b)
    h = (m.group(1) if m else '').lower().rstrip('.')
    for k, akhiran in (('gmail', ('google.com', 'googlemail.com')), ('outlook', ('outlook.com', 'hotmail.com')),
                       ('yahoo', ('yahoodns.net', 'yahoo.com'))):
        if h.endswith(akhiran):
            return k
    return 'lain'


def alasan_bounce(b):
    m = re.search(r'SMTP error from remote mail server after [^:]*: (.*)$', b)
    a = (m.group(1) if m else b.rsplit(': ', 1)[-1]).split('\\n')[0]  # balasan multi-baris tercatat sebagai \n harfiah
    a = re.sub(r'\([^)]*\)', '', a)
    a = re.sub(r'[\w.+=-]+@[\w.-]+', '<email>', a)
    a = re.sub(r'https?://\S+', '<url>', a)
    return re.sub(IP_RE, '<ip>', a).strip()[:110] or '(tanpa alasan)'


def ip_src_bawaan():
    m = re.search(r' src (\S+)', jalan(['ip', 'route', 'get', '1.1.1.1'], 5)[1])
    return m.group(1) if m else ''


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
    # Email keluar per IP sumber: I=[ip] hanya ada bila log_selector memuat +outgoing_interface; tanpa itu = IP src bawaan (perkiraan)
    per_ip, src, ip_transport = {}, ip_src_bawaan(), {}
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
                m = re.search(r' T=(\S+)', b)
                if m and 'smtp' in m.group(1) and 'lmtp' not in m.group(1):
                    tr = m.group(1)
                    m = re.search(r' I=\[([0-9a-fA-F.:]+)\]', b)
                    if m:
                        tambah(ip_transport.setdefault(tr, {}), m.group(1))
                    # tanpa I= (log lama / tunda sebelum tersambung) ditampung per transport, sesudah loop dipindah ke IP transport itu
                    x = per_ip.setdefault(m.group(1) if m else '?' + tr, {'n': [0, 0, 0], 'tujuan': {}, 'bounce_tujuan': {}, 'alasan': {},
                                                                     'per_jam': [0] * jam, 'tercatat': False})
                    x['tercatat'] = x['tercatat'] or bool(m)
                    x['n'][i] += 1
                    t = tujuan_email(b)
                    tambah(x['tujuan'], t)
                    if i == 0:
                        x['per_jam'][e] += 1
                    elif i == 1:
                        tambah(x['bounce_tujuan'], t)
                        if len(x['alasan']) < 2000:
                            tambah(x['alasan'], alasan_bounce(b))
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
    # baris tanpa I= → IP terbanyak transport yang sama (remote_smtp_m1 = .170 di sanke); transport tak pernah ber-I= → IP src (16 Des 2026)
    for k in [k for k in per_ip if k.startswith('?')]:
        x, n = per_ip.pop(k), ip_transport.get(k[1:])
        y = per_ip.setdefault(max(n, key=n.get) if n else src, {'n': [0, 0, 0], 'tujuan': {}, 'bounce_tujuan': {}, 'alasan': {},
                                                               'per_jam': [0] * jam, 'tercatat': False})
        y['n'] = [p + q for p, q in zip(y['n'], x['n'])]
        y['per_jam'] = [p + q for p, q in zip(y['per_jam'], x['per_jam'])]
        for f in ('tujuan', 'bounce_tujuan', 'alasan'):
            for kk, v in x[f].items():
                tambah(y[f], kk, v)
    return {'ok': True, 'ada': True, 'jam': jam, 't': int(kini), 'cakupan_jam': round((kini - terawal) / 3600, 1),
            'per_jam': list(reversed(per_jam)), 'keluar': keluar, 'pengirim_total': len(pengirim),
            'auth_gagal': auth_gagal, 'auth_ip': teratas(auth_ip, 10),
            'tolak': {'total': tolak['total'], 'jenis': teratas(tolak['jenis'], 10), 'ip': teratas(tolak['ip'], 15),
                      'domain': teratas(tolak['domain'], 15), 'alasan': teratas(tolak['alasan'], 12)},
            'per_ip': [{'ip': k, 'tercatat': x['tercatat'], 'terkirim': x['n'][0], 'bounce': x['n'][1], 'tunda': x['n'][2],
                        'tujuan': x['tujuan'], 'bounce_tujuan': x['bounce_tujuan'], 'alasan': teratas(x['alasan'], 6),
                        'per_jam': list(reversed(x['per_jam']))}
                       for k, x in sorted(per_ip.items(), key=lambda v: -sum(v[1]['n']))],
            'ip_src': src, 'antrean': antrean(), 'detik': round(time.time() - kini, 2)}


# ---------- akun email dibobol (bagian Peretasan /server/pantau) ----------
GEO_CSV = '/var/lib/csf/Geo/dbip-country-lite.csv'
# Kiriman uji alat pengecek sandi curian sebelum spam (uji mundur sanke+shiro 1–29 Nov 2026): "NB1108", "biLLY #1952643310",
# "Hello # 661875940", "Delivering : true 14521448", teks acak, "SMTP 8743134", "SMTP Test - Credential Verified", "Valid SMTP",
# "SPAMMERS STORE TEST", "Worked -1", "SAMMY_SMTP2SMs". Satu-satunya salah tangkap: "lemlist SMTP Test" (phillip@, dikecualikan).
UJI_RE = re.compile(
    r'^(?:NB\d{3,}|\w+ #\d{6,}|.{1,40} # \d{6,}|Delivering : true.*|(?=[a-z0-9]*\d)(?=[a-z0-9]*[a-z])[a-z0-9]{14,}'
    r'|.*test from smtp.*|.*\bsmtp\b.*\b(?:test|ok|valid|works?|worked|verified|checker)\b.*|.*\b(?:valid|working|live) smtp\b.*'
    r'|smtp(?: server)?(?: all)?(?: \d+)?|.*\bspammers?\b.*|.*\bcredentials? verified\b.*|worked ?-?\d*|\w+_smtp\w*)$', re.I)
# Riwayat negara login SMTP per akun 30 hari {akun: {negara: [pertama, terakhir]}} (10 Des 2026): negara yang baru muncul di
# jendela ini + ≥NEGARA_BARU_MIN pesan → daftar `negara_baru` (dashboard: catat → IP karantina tanpa ganti sandi). Uji mundur
# 4 minggu: ≥5 pesan = ±1–2 akun/hari, kebanyakan staf di luar negeri, jadi BUKAN tanda bahaya sendirian.
RIWAYAT_NEGARA = '/var/lib/vg-pantau/akun-negara.json'
NEGARA_BARU_MIN = 5
NEGARA_HARI = 30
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
KIRIM_RE = re.compile(r'^\S+ \S+ (\S+) (?:=>|->|\*\*) (?:[^<\s]*<)?([^\s<>]+@[^\s<>]+)')  # id, penerima (sukses/gagal)
TLD_UMUM = ('id', 'co', 'io', 'me', 'ai', 'tv', 'cc')  # ccTLD yang dipakai sebagai domain umum, bukan penanda negara tujuan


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
    bahaya : ≥3 negara, kiriman uji pengecek sandi dari IP luar negeri, ≥20 pesan/jam dari satu IP luar negeri
             (uji mundur 1–29 Nov: akun asli maks 11/jam, akun dibobol 31–199/jam), atau satu IP luar negeri login ke akun
             ≥2 domain berbeda (phishing ING/Telekom shiro 10 Des: 1 IP, maks 17/jam, lolos aturan lain; uji mundur 4 minggu
             sanke+shiro tanpa salah tangkap); dari IP luar negeri: ≥20 penerima ber-ccTLD asing (bukan .id/negara IP) dan
             ≥50% penerima (spam ke .de/.ch/.fr), atau ≥40 pesan dengan ≥80% subjek berbeda (uji mundur 4 minggu, per hari:
             akun asli maks 17 penerima asing/27%, 21 pesan subjek beda; akun dibobol 26–197 penerima asing ≥50%).
    waspada: ≥2 negara luar negeri.
    Klien luar negeri asli biasanya 1 negara (+ID) → tidak tertandai. Login webmail/lokal/server sendiri & relay Gmail/Outlook dilewati."""
    jam = max(1, min(48, int(p.get('jam') or 24)))
    kecuali = {str(a).lower() for a in p.get('kecuali') or []}
    kini = time.time()
    log = '/var/log/exim/mainlog' if os.path.exists('/var/log/exim/mainlog') else '/var/log/exim_mainlog'
    _, t = jalan(['hostname', '-I'], 10)
    lokal = set(t.split()) | {'127.0.0.1', '::1'}
    per, penerima = {}, {}
    for b in baca_mundur(log, kini - jam * 3600, w_iso, SPAM_MAKS):
        if ' A=' not in b:
            k = KIRIM_RE.match(b)
            if k:
                penerima.setdefault(k.group(1), []).append(k.group(2).lower())
            continue
        m = AKUN_RE.search(b)
        if not m:
            continue
        host, ip, akun = m.group(1) or '', m.group(2), m.group(3).lower()
        if ip in lokal or akun in kecuali or host.lower().rstrip('.').endswith(RELAY_RESMI) or relay_exo(host, ip):
            continue
        x = per.setdefault(akun, {'ip': {}, 'jam_ip': {}, 'uji': [], 'terakhir': 0, 'subjek': {}, 'pesan': [], 'ip_t': {}})
        w = w_iso(b)
        tambah(x['ip'], ip)
        t0 = x['ip_t'].get(ip)
        x['ip_t'][ip] = [min(t0[0], w), max(t0[1], w)] if t0 else [w, w]
        tambah(x['jam_ip'], (ip, int(w // 3600)))
        x['terakhir'] = max(x['terakhir'], w)
        s = re.search(r' T="((?:[^"\\]|\\.)*)"', b)
        s = s.group(1) if s else ''
        tambah(x['subjek'], s[:60])
        if b.split(' ', 3)[2:3] and '<=' in b:
            x['pesan'].append((b.split(' ', 3)[2], ip, s[:60]))
        if UJI_RE.match(s.strip()):
            x['uji'].append((ip, s[:60]))
    geo = negara_ip({i for x in per.values() for i in x['ip']})
    domain_ip = {}  # IP luar negeri → domain akun yang login dari IP itu
    for akun, x in per.items():
        for ip in x['ip']:
            if geo.get(ip, 'ZZ') not in ('ID', 'ZZ'):
                domain_ip.setdefault(ip, set()).add(akun.rsplit('@', 1)[-1])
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
        lintas = max([len(domain_ip.get(ip, ())) for ip in x['ip']] or [0])
        if lintas >= 2:
            alasan.append('1 IP luar dipakai login %d domain berbeda' % lintas)
        pl = [(mid, geo[ip], s) for mid, ip, s in x['pesan'] if geo.get(ip, 'ZZ') not in ('ID', 'ZZ')]
        rc = asing = 0
        for mid, g, _ in pl:
            for r in penerima.get(mid, []):
                tld = r.rsplit('.', 1)[-1]
                rc += 1
                asing += len(tld) == 2 and tld.isalpha() and tld not in TLD_UMUM and tld != g.lower()
        if asing >= 20 and asing * 2 >= rc:
            alasan.append('%d/%d penerima ke negara asing dari IP luar' % (asing, rc))
        if len(pl) >= 40 and len({s for _, _, s in pl}) * 5 >= len(pl) * 4:
            alasan.append('%d pesan dari IP luar, subjek hampir semua beda' % len(pl))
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
    negara_baru = riwayat_negara(per, geo, kini, kini - jam * 3600)
    tahan = []
    for akun, (t, alasan) in daftar_tahan().items():
        ganti = sandi_diganti(akun)
        tahan.append({'akun': akun, 't': t, 'alasan': alasan, 'sandi_diganti': int(ganti) if ganti else None})
    return {'ok': True, 'jam': jam, 'akun': hasil[:20], 'tahan': tahan, 'negara_baru': negara_baru[:30]}


DISTATTACK_RE = re.compile(r'distributed \w+ attacks on account \[([^\]\s]+)\].*LF_DISTATTACK')
DOVECOT_MASUK_RE = re.compile(r'^(\d+)\.\d+ .*?(imap|pop3|submission)-login: Logged in: user=<([^>]+)>.*? rip=([0-9a-fA-F.:]+)')
GMAIL_AMBIL = ipaddress.ip_network('209.85.128.0/17')  # Gmail "ambil email dari akun lain" (POP3), PTR kadang kosong


def ambil_resmi(ip):
    """True bila IP = pengambil email resmi Gmail/Outlook (rentang Gmail, atau PTR *.google.com/*.outlook.com yang
    nama A-nya kembali ke IP itu; PTR palsu dari blok IP pelaku tidak lolos)."""
    try:
        if ipaddress.ip_address(ip) in GMAIL_AMBIL:
            return True
    except ValueError:
        return False
    _, t = jalan(['dig', '+short', '+time=2', '+tries=1', '-x', ip], 8)
    ptr = (t.split() or [''])[0].rstrip('.').lower()
    if not ptr.endswith(RELAY_RESMI):
        return False
    _, t = jalan(['dig', '+short', '+time=2', '+tries=1', ptr], 8)
    return ip in t.split()


def login_asing(p):
    """Login BERHASIL dari IP luar Indonesia (IMAP/POP dovecot + SMTP exim) dalam `jam` terakhir ke akun yang sedang
    diserang tebak sandi tersebar (lfd LF_DISTATTACK dalam `serang_jam` terakhir). Hanya baca.
    20 Des 2026: botnet 1 IP 1 coba (info@majesta.co.id, 288 IP AS) tak terhenti blokir IP → yang lolos harus cepat ketahuan.
    Negara tak dikenal (IPv6/tak ada di dbip) ikut dilaporkan; dovecot 2.4 menulis "Logged in:", bukan "Login:"."""
    jam = max(1, min(48, int(p.get('jam') or 2)))
    serang_jam = max(jam, min(168, int(p.get('serang_jam') or 48)))
    kecuali = {str(a).lower() for a in p.get('kecuali') or []}
    kini = time.time()
    serang = {}  # akun → [IP penyerang diblok, waktu blok terakhir]
    for b in baca_mundur('/var/log/lfd.log', kini - serang_jam * 3600, w_syslog):
        m = DISTATTACK_RE.search(b)
        if m and m.group(1).lower() not in kecuali:
            x = serang.setdefault(m.group(1).lower(), [0, 0])
            x[0], x[1] = x[0] + 1, max(x[1], int(w_syslog(b)))
    if not serang:
        return {'ok': True, 'diserang': {}, 'login': []}
    _, t = jalan(['hostname', '-I'], 10)
    lokal = set(t.split()) | {'127.0.0.1', '::1'}
    masuk = {}  # (akun, ip, layanan) → [jumlah, terakhir]

    def catat(akun, ip, layanan, w):
        if akun in serang and ip not in lokal:
            x = masuk.setdefault((akun, ip, layanan), [0, 0])
            x[0], x[1] = x[0] + 1, max(x[1], w)

    _, t = jalan(['journalctl', '-q', '--no-pager', '-u', 'dovecot', '--since', '-%ds' % (jam * 3600), '-o', 'short-unix'], 90)
    for b in t.splitlines():
        m = DOVECOT_MASUK_RE.match(b)
        if m:
            catat(m.group(3).lower(), m.group(4), m.group(2), int(m.group(1)))
    log = '/var/log/exim/mainlog' if os.path.exists('/var/log/exim/mainlog') else '/var/log/exim_mainlog'
    for b in baca_mundur(log, kini - jam * 3600, w_iso, SPAM_MAKS):
        if ' A=' in b:
            m = AKUN_RE.search(b)
            if m and not m.group(1).lower().rstrip('.').endswith(RELAY_RESMI):
                catat(m.group(3).lower(), m.group(2), 'smtp', int(w_iso(b)))
    geo = negara_ip({ip for _, ip, _ in masuk})
    resmi = {ip: ambil_resmi(ip) for _, ip, _ in masuk if geo.get(ip) != 'ID'}
    hasil = [{'akun': a, 'ip': ip, 'layanan': l, 'negara': geo.get(ip, '??'), 'n': n, 't': w, 'serangan': serang[a][0]}
             for (a, ip, l), (n, w) in masuk.items() if geo.get(ip) != 'ID' and not resmi[ip]]
    hasil.sort(key=lambda x: -x['t'])
    return {'ok': True, 'diserang': serang, 'login': hasil[:50]}


def baca_riwayat_negara():
    try:
        with open(RIWAYAT_NEGARA) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def tulis_riwayat_negara(riw):
    d = os.path.dirname(RIWAYAT_NEGARA)
    if not os.path.isdir(d):
        os.makedirs(d, 0o700)
    tmp = RIWAYAT_NEGARA + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(riw, f, separators=(',', ':'))
    os.rename(tmp, RIWAYAT_NEGARA)


def riwayat_negara(per, geo, kini, batas):
    """Gabung login jendela ini ke riwayat negara per akun; → akun dengan negara luar yang pertama kali muncul sesudah `batas`
    dan ≥NEGARA_BARU_MIN pesan dari negara itu. Negara tak dikenal (ZZ) dilewati; ID tak pernah dianggap baru."""
    riw = baca_riwayat_negara()
    hasil = []
    for akun, x in per.items():
        neg = {}
        for ip, (a, b) in x['ip_t'].items():
            g = geo.get(ip, 'ZZ')
            if g == 'ZZ':
                continue
            n = neg.setdefault(g, {'t': [a, b], 'n': 0, 'ip': []})
            n['t'] = [min(n['t'][0], a), max(n['t'][1], b)]
            n['n'] += x['ip'][ip]
            n['ip'].append(ip)
        r = riw.setdefault(akun, {})
        dikenal = sorted(g for g, t in r.items() if t[0] < batas)
        baru = {g: v for g, v in neg.items() if g != 'ID' and g not in dikenal}
        for g, v in neg.items():
            lama = r.get(g)
            r[g] = [min(lama[0], v['t'][0]), max(lama[1], v['t'][1])] if lama else v['t']
        if baru and sum(v['n'] for v in baru.values()) >= NEGARA_BARU_MIN:
            hasil.append({'akun': akun, 'negara': {g: v['n'] for g, v in baru.items()}, 'pesan': sum(v['n'] for v in baru.values()),
                          'terakhir': int(max(v['t'][1] for v in baru.values())), 'riwayat': dikenal,
                          'ip_luar': [ip for v in baru.values() for ip in v['ip']][:10]})
    usang = kini - NEGARA_HARI * 86400
    riw = {a: {g: t for g, t in r.items() if t[1] >= usang} for a, r in riw.items()}
    tulis_riwayat_negara({a: r for a, r in riw.items() if r})
    hasil.sort(key=lambda h: -h['pesan'])
    return hasil


def isi_riwayat_negara(p):
    """Isi awal riwayat dari log exim yang diberikan (berkas .gz boleh), aturan pengecualian sama dengan akun_bobol."""
    import gzip
    _, t = jalan(['hostname', '-I'], 10)
    lokal = set(t.split()) | {'127.0.0.1', '::1'}
    per = {}
    for berkas in p.get('log') or []:
        buka = gzip.open if berkas.endswith('.gz') else open
        with buka(berkas, 'rt', errors='replace') as f:
            for b in f:
                if ' A=' not in b:
                    continue
                m = AKUN_RE.search(b)
                w = w_iso(b) if m else None
                if not w:
                    continue
                host, ip, akun = m.group(1) or '', m.group(2), m.group(3).lower()
                if ip in lokal or host.lower().rstrip('.').endswith(RELAY_RESMI) or relay_exo(host, ip):
                    continue
                x = per.setdefault(akun, {'ip': {}, 'ip_t': {}})
                tambah(x['ip'], ip)
                t0 = x['ip_t'].get(ip)
                x['ip_t'][ip] = [min(t0[0], w), max(t0[1], w)] if t0 else [w, w]
    geo = negara_ip({i for x in per.values() for i in x['ip']})
    riwayat_negara(per, geo, time.time(), 0)
    riw = baca_riwayat_negara()
    return {'ok': True, 'akun': len(riw), 'negara': sum(len(r) for r in riw.values())}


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


# ---------- Penjaga Email Judol (7 Des 2026) ----------
# rspamd /etc/rspamd/lua.local.d/vg_judol.lua memindai isi email KELUAR (dipanggil ACL exim *.pre.conf) dan menulis
# (sejak 7 Des sore juga kategori phishing/pinjol/obat/dewasa/uji; baris log punya `kategori`, baris lama tanpa = judol)
# /var/log/vg-judol/judol.log (JSON per baris: t, id, tingkat kuat|lemah, istilah, dari, subjek, rcpt, cuplikan ≤300).
# exim mencatat "<id> VG-JUDOL <tingkat|ditahan|ditahan-pengirim> P=<akun SMTP | login skrip>" di mainlog.
# Mode tahan = berkas JUDOL_TAHAN ada (judol kuat dibekukan); JUDOL_PENGIRIM = daftar pengirim yang semua emailnya dibekukan.
JUDOL_LOG = '/var/log/vg-judol/judol.log'
JUDOL_TAHAN = '/etc/exim.vg-judol-tahan'
JUDOL_PENGIRIM = '/etc/exim.vg-judol-pengirim'
JUDOL_ISI = '/var/log/vg-judol/isi'  # salinan isi lengkap <id>.json dari vg_judol.lua (7 Des malam), untuk tombol "Lihat isi"
JUDOL_ISI_HARI, JUDOL_ISI_MAKS = 30, 5000


def judol_isi_bersihkan():
    try:
        berkas = sorted(((e.stat().st_mtime, e.path) for e in os.scandir(JUDOL_ISI) if e.name.endswith('.json')), reverse=True)
    except OSError:
        return set()
    batas = time.time() - JUDOL_ISI_HARI * 86400
    for i, (t, path) in enumerate(berkas):
        if t < batas or i >= JUDOL_ISI_MAKS:
            try:
                os.remove(path)
            except OSError:
                pass
    return {os.path.basename(path)[:-5] for i, (t, path) in enumerate(berkas) if t >= batas and i < JUDOL_ISI_MAKS}


def judol_teks(p):
    """Teks beberapa email terdeteksi sekaligus (penilai formulir dashboard, 15 Des 2026): {id: {from, subjek, teks ≤8000}}."""
    hasil = {}
    for qid in [str(i) for i in (p.get('ids') or [])][:50]:
        r = judol_isi({'id': qid})
        if not r.get('ok'):
            continue
        b = r['isi'].get('bagian') or []
        teks = '\n'.join(x.get('isi') or '' for x in b if x.get('jenis') == 'teks') or '\n'.join(x.get('isi') or '' for x in b)
        hasil[qid] = {'from': r['isi'].get('from') or '', 'subjek': r['isi'].get('subjek') or '', 'teks': teks[:8000]}
    return {'ok': True, 'isi': hasil}


def judol_lepas(p):
    """Cairkan lalu kirim email beku tertentu (dinilai pesan pelanggan asli oleh penilai formulir dashboard, 15 Des 2026)."""
    ids = [str(i) for i in (p.get('ids') or [])][:50]
    if not ids or not all(re.match(r'^[A-Za-z0-9-]{6,40}$', i) for i in ids):
        return {'ok': False, 'error': 'id_tidak_sah'}
    kode, out = jalan(['exim', '-Mt'] + ids, 60)
    for i in ids:  # kirim di latar: exim -M menunggu sampai tujuan menjawab
        subprocess.Popen(['nice', '-n', '10', 'exim', '-M', i], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=os.setsid)
    return {'ok': kode == 0, 'jumlah': len(ids), 'keluaran': out.strip()[-300:]}


def judol_isi(p):
    qid = str(p.get('id') or '')
    if not re.match(r'^[A-Za-z0-9-]{6,40}$', qid):
        return {'ok': False, 'error': 'id_tidak_sah'}
    try:
        with open(os.path.join(JUDOL_ISI, qid + '.json'), encoding='utf-8', errors='replace') as f:
            return {'ok': True, 'isi': json.loads(f.read())}
    except (OSError, ValueError):
        return {'ok': False, 'error': 'isi_tidak_ada'}


# Spam formulir = kiriman bot lewat formulir/komentar situs (pengirim = situs korban), dipisah dari email berbahaya (12 Des 2026).
# Phishing & penanda uji spammer tidak pernah dianggap formulir: itu tanda akun dibobol.
JUDOL_FORM = re.compile(r'sent\s*from\s*a\s*contact\s*form|message\s*body:|dikirim\s*(?:dari|melalui)\s*(?:sebuah\s*)?formulir'
                        # 15 Des 2026 (craybet di shiro): "new message from the contact form", "Data Boking Nama:", "Dari: … Isi Pesan:"
                        r'|new\s*message\s*from\s*(?:the\s*|your\s*)?contact\s*form|data\s*boking\s*nama\s*:'
                        r'|^\s*dari\s*:.{1,200}?\bisi\s*pesan\s*:'
                        # catatan kaki bawaan CF7 (EN/ID) & templat tema: biasanya di ekor isi, dicek lewat judol_isi
                        r'|contact\s*form\s*was\s*submitted|formulir\s*kontak\s*telah\s*dikirim|sent\s*via\s*(?:the\s*)?website\s*contact\s*form',
                        re.I | re.S)
JUDOL_FORM_LABEL = re.compile(r'\s*(?:nama|name)\b.{1,150}?\be-?mail\s*:?\s+\S+@\S+', re.I | re.S)
# label ber-titik-dua di tengah cuplikan (didahului judul/kalimat pembuka formulir)
JUDOL_FORM_LABEL2 = re.compile(r'\b(?:nama|name)\s*:.{1,150}?\be-?mail\s*:\s*\S+@\S+', re.I | re.S)
JUDOL_MODERASI = re.compile(r'please moderate:|mohon moderasi:', re.I)
# pengaman: ≥ ambang email "formulir" kuat dari satu pengirim dalam jendela = bukan robot formulir biasa (bisa skrip jahat
# menyamar) → dianggap email berbahaya lagi supaya tahan akun otomatis tetap jalan (15 Des 2026)
JUDOL_MASSAL = (20, 3600)


def judol_formulir(d):
    kat, cuplikan = d.get('kategori') or [], d.get('cuplikan') or ''
    if 'phishing' in kat or 'uji' in kat:
        return False
    if ('spam_form' in kat or JUDOL_MODERASI.search(d.get('subjek') or '') or JUDOL_FORM_LABEL.match(cuplikan)
            or JUDOL_FORM_LABEL2.search(cuplikan) or JUDOL_FORM.search(cuplikan)):
        return True
    isi = judol_isi({'id': d.get('id')}).get('isi') or {}  # penanda CF7 ada di ekor pesan, di luar cuplikan 300 karakter
    return any(JUDOL_FORM.search(b.get('isi') or '') for b in isi.get('bagian') or [])


def judol_massal(pesan):
    """Tandai `massal` (dan cabut `formulir`) bila satu pengirim punya ≥ JUDOL_MASSAL[0] email formulir kuat dalam JUDOL_MASSAL[1] detik."""
    per = {}
    for d in pesan:
        if d.get('formulir') and d.get('tingkat') == 'kuat' and d.get('pengirim'):
            per.setdefault(d['pengirim'].lower(), []).append(d)
    for ds in per.values():
        ds.sort(key=lambda d: d.get('t', 0))
        i = 0
        for j, d in enumerate(ds):
            while d.get('t', 0) - ds[i].get('t', 0) > JUDOL_MASSAL[1]:
                i += 1
            if j - i + 1 >= JUDOL_MASSAL[0]:
                for x in ds[i:j + 1]:
                    x['formulir'], x['massal'] = False, True


def judol_pengirim():
    try:
        with open(JUDOL_PENGIRIM) as f:
            return sorted({b.split(':')[0].strip().lower() for b in f if b.strip() and not b.startswith('#')})
    except OSError:
        return []


def judol(p):
    jam = max(1, min(48, int(p.get('jam') or 24)))
    batas = time.time() - jam * 3600
    if not os.path.exists(JUDOL_LOG):
        return {'ok': True, 'ada': False}
    pesan = []
    for berkas in (JUDOL_LOG + '.1', JUDOL_LOG):
        try:
            with open(berkas, encoding='utf-8', errors='replace') as f:
                for b in f:
                    try:
                        d = json.loads(b)
                    except ValueError:
                        continue
                    if d.get('t', 0) >= batas and d.get('id'):
                        pesan.append(d)
        except OSError:
            pass
    if pesan:
        info = {}
        log = '/var/log/exim/mainlog' if os.path.exists('/var/log/exim/mainlog') else '/var/log/exim_mainlog'
        for b in jalan(['grep', '-hs', ' VG-JUDOL ', log + '.1', log], 60)[1].splitlines():
            m = re.match(r'\S+ \S+ (\S+) VG-JUDOL (\S+) P=(\S*)', b)
            if m:
                x = info.setdefault(m.group(1), {})
                x['p'] = m.group(3)
                x['ditahan'] = x.get('ditahan') or m.group(2).startswith('ditahan') or m.group(2) == 'ragu'
                x['ragu'] = x.get('ragu') or m.group(2) == 'ragu'
        beku = set(jalan(['exiqgrep', '-z', '-i'], 60)[1].split())
        ada_isi = judol_isi_bersihkan()
        for d in pesan:
            d['ada_isi'] = d['id'] in ada_isi
            d['formulir'] = judol_formulir(d)
            x = info.get(d['id']) or {}
            d['pengirim'] = x.get('p') or d.get('dari') or ''
            d['ditahan'] = bool(x.get('ditahan'))
            d['ragu'] = bool(x.get('ragu'))  # formulir + 1 istilah, dibekukan sementara menunggu penilai (15 Des 2026)
            d['beku'] = d['id'] in beku
        judol_massal(pesan)
    return {'ok': True, 'ada': True, 'mode': 'tahan' if os.path.exists(JUDOL_TAHAN) else 'catat',
            'pengirim_tahan': judol_pengirim(), 'pesan': pesan[-1000:], 't': int(time.time())}


def judol_atur(p):
    """mode: 'tahan'|'catat' (berkas penanda); tambah/lepas: pengirim (akun email atau login skrip) di daftar tahan."""
    if p.get('mode') == 'tahan':
        open(JUDOL_TAHAN, 'a').close()
    elif p.get('mode') == 'catat' and os.path.exists(JUDOL_TAHAN):
        os.remove(JUDOL_TAHAN)
    for kunci in ('tambah', 'lepas'):
        k = str(p.get(kunci) or '').strip().lower()
        if not k:
            continue
        if not re.match(r'^[\w.+=-]+(@[\w.-]+)?$', k):
            return {'ok': False, 'error': 'pengirim_tidak_sah'}
        daftar = set(judol_pengirim())
        daftar = daftar | {k} if kunci == 'tambah' else daftar - {k}
        with open(JUDOL_PENGIRIM + '.tmp', 'w') as f:
            f.write(''.join(f'{x}\n' for x in sorted(daftar)))
        os.replace(JUDOL_PENGIRIM + '.tmp', JUDOL_PENGIRIM)
    return {'ok': True, 'mode': 'tahan' if os.path.exists(JUDOL_TAHAN) else 'catat', 'pengirim_tahan': judol_pengirim()}


AKSI = {'periksa': periksa, 'hapus_frozen': hapus_frozen, 'tahan_pengirim': tahan_pengirim, 'judol': judol, 'judol_atur': judol_atur, 'judol_isi': judol_isi, 'judol_teks': judol_teks, 'judol_lepas': judol_lepas,
        'lepas_pengirim': lambda p: tahan_pengirim(p, '-Mt'), 'jalankan_antrean': jalankan_antrean, 'spam': spam,
        'akun_bobol': akun_bobol, 'tahan_akun': tahan_akun, 'lepas_akun': lambda p: tahan_akun(p, True),
        'ganti_sandi': ganti_sandi, 'karantina': karantina, 'isi_riwayat_negara': isi_riwayat_negara, 'login_asing': login_asing}


def jalankan(kode):
    p = json.loads(base64.b64decode(kode).decode())
    f = AKSI.get(p.get('aksi'))
    try:
        hasil = f(p) if f else {'ok': False, 'error': 'aksi_tidak_dikenal'}
    except Exception as e:  # noqa: BLE001
        hasil = {'ok': False, 'error': 'galat', 'pesan': str(e)[:300]}
    print(json.dumps(hasil, ensure_ascii=False))
