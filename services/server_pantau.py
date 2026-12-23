"""Pantauan Realtime VelocityGuard (halaman /server/pantau): email, spam, peretasan, DDoS, sistem dalam satu panel.

Thread `jalan` (installer_status) tiap INTERVAL detik menjalankan scripts/server_pantau_agent.py (aksi `periksa`,
jendela bergulir JENDELA detik) di semua server secara berurutan. Hasil dievaluasi terhadap ambang di SETELAN:
- `sinyal`  : {kat, tingkat waspada|bahaya, judul, nilai, ambang}
- `usulan`  : tindakan TERUKUR {id, aksi, target, dampak (angka dari snapshot terakhir), alasan, ukur}
Tindakan TIDAK otomatis: admin menekan tombol (POST /api/servers/pantau/aksi). Saat dijalankan, nilai metrik
`ukur` dicatat sebagai `sebelum`; pemeriksaan berikutnya (≥ UKUR_JEDA dtk kemudian) mengisi `sesudah` → riwayat
menunjukkan efek tiap tindakan. Blokir IP memakai firewall_aksi (pengaman IP kantor/server/whitelist + riwayat
firewall). Tindakan email (hapus frozen bercadangan, tahan/lepas pengirim, proses antrean) lewat agen.
Pengecualian (29 Nov 2026): Penjaga Akun SMTP berjalan OTOMATIS. Akun `bahaya` di agen `akun_bobol` (kiriman uji pengecek
sandi, ≥3 negara, ≥20 pesan/jam dari 1 IP luar) → setelan `akun_mode`:
- 'ganti_sandi' (bawaan sejak 1 Des 2026, permintaan user): sandi langsung diganti lewat API DA + antreannya dibekukan + IP pelaku
  diblokir 24 jam; sandi baru & draf pesan klien dikirim ke grup Telegram "Notif support" agar Support menginfokan klien.
- 'tahan': masuk daftar tahan ACL exim (SMTP luar ditolak, webmail tetap) + antrean dibekukan + IP diblokir 24 jam; dilepas
  otomatis begitu sandi akun diganti (log DirectAdmin).  - 'catat': hanya dicatat & dinotif.
IP Karantina Spam (1 Des 2026): pengirim berriwayat spam (akun bahaya di atas, akun SMTP ≥ ambang bahaya kirim_akun, atau
tombol) keluar lewat IP khusus per server (IP_KARANTINA) selama KARANTINA_HARI sejak kejadian terakhir. Daftar di KARANTINA,
ditulis ke /etc/exim.vg-ip-karantina di server itu sendiri (7 Des: sanke keluar langsung lewat 157.66.55.83) — entri hanya
dipasang bila PTR IP-nya cocok balik (tanpa itu Gmail/Yahoo menolak 550 5.7.25); selama belum, lewat CADANGAN_KARANTINA.
Notif tim server lewat gerbang (jenis akun_bobol). Setiap ganti sandi (otomatis/tombol) tersimpan di SANDI (riwayat, 600) + draf.
Negara baru (10 Des 2026, permintaan user): akun yang mengirim ≥5 pesan dari negara luar yang tak ada di riwayat 30 harinya
(agen `negara_baru`) TIDAK diganti sandinya — setelan `negara_mode` 'catat' (bawaan): dicatat + lonceng; 'karantina': masuk
IP karantina. Sandi baru diganti bila dalam 7 hari Penjaga Email Judol menemukan email kuat (bukan spam_form) dari akun itu.
"""
import base64
import html
import ipaddress
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from collections import deque
from pathlib import Path

import judol_nilai

AGEN = Path(__file__).resolve().parent.parent / 'scripts' / 'server_pantau_agent.py'
DIR = Path('/var/lib/velocity/server-pantau')
SETELAN = DIR / 'setelan.json'
RIWAYAT = DIR / 'tindakan.jsonl'
TITIK = DIR / 'titik.json'
LONJAKAN_NOTIF = Path('/var/lib/velocity/server-lonjakan/notif.json')
SANDI = DIR / 'sandi.jsonl'          # riwayat ganti sandi akun email (berisi sandi, chmod 600)
AKUN_OTOMATIS = DIR / 'akun_otomatis.json'  # {host|akun: terakhir login pelaku yang sudah dicatat} (mode catat)
AKUN_KECUALI = ['phillip@centralautoperkasa.com']  # pengguna asli luar negeri (lemlist "SMTP Test" dari FR)
TTL_BLOKIR_AKUN = 86400
KARANTINA = DIR / 'karantina.json'  # {kunci: {server, ip, alasan, sejak, terakhir, oleh}}
KARANTINA_HARI = 30
TOLAK_TINJAU = DIR / 'tolak_tinjau.json'  # {host|t|dari|rcpt: {v: spam|salah, oleh, t, subjek}} tinjauan tim tab "Email ditolak filter"
JUDOL_TINJAU = DIR / 'judol_tinjau.json'  # {host|id: {v: spam|asli, oleh, t}} tanda "sudah dicek" tab "Spam formulir", dibuang sesudah TOLAK_TINJAU_HARI
BLOKIR_ALASAN = DIR / 'blokir_alasan.json'  # {host|login atau domain: {alasan, sejak, bukti: log|dugaan|tidak}} tab "Daftar blokir", diisi tangan
TOLAK_TINJAU_HARI = 14  # baris log tolak hanya 7 hari; tinjauan lebih lama dibuang
# Nama server (huruf kecil) → IP keluar khusus, terpasang di server itu sendiri; daftar exim ditulis ke server tsb.
# 7 Des 2026: sanke pakai IP sendiri 157.66.55.83 (router karantina_spam di sanke, sebelum relay_shiro), bukan lagi .184 shiro.
IP_KARANTINA = {'shiro': '103.103.175.185', 'sanke': '157.66.55.83'}
PTR_KARANTINA = {'103.103.175.185': 'k1.velocity.ai.id', '157.66.55.83': 'k3.velocity.ai.id', '103.103.175.184': 'k2.velocity.ai.id'}
# Selama PTR IP sendiri belum cocok, pengirim server itu keluar lewat jalur lama: (server gerbang, IP) — sanke → relay shiro .184.
CADANGAN_KARANTINA = {'sanke': ('shiro', '103.103.175.184')}
SUPPORT_TG = Path('/etc/velocity/secrets/pengawas-email.env')  # @vd_new_chat_bot, anggota grup "Notif support"
SUPPORT_CHAT = '-975472427'
PENGINGAT = DIR / 'pengingat_support.json'  # {'kabar': {message_id: {...}}} kabar login asing belum ditandai Done
PENGINGAT_KLIK = DIR / 'pengingat_klik.txt'  # baris "<message_id>\t<nama>" ditulis telegram-erna.py saat tombol ✅ Done diklik
PENGINGAT_JEDA = 3600  # pengingat ulang ke grup Support tiap 1 jam
INTERVAL = 30
JENDELA = 300
TITIK_MAKS = 120  # 120 × 30 dtk = 1 jam tren
UKUR_JEDA = 25
TTL_BLOKIR = 3600

AMBANG = {  # [waspada, bahaya]; nilai per JENDELA (5 menit) kecuali disebut lain
    'antrean': [300, 1000], 'antrean_rate_limit': [5, 30], 'frozen_hapus': 20, 'antrean_pengirim': 50, 'kirim_akun': [60, 150],
    'spam_ditolak': [200, 800], 'auth_gagal_ip': 15, 'auth_gagal': [100, 400],
    'lfd_blokir': [100, 200],  # tanpa crawler/bot WAF; p99 sanke/shiro ±130 (16 Des)
    'waf_tolak': [1500, 5000], 'ssh_gagal_ip': 10,
    'syn_recv': [300, 1500], 'koneksi_ip': 80, 'conntrack_persen': [60, 85],
    'load_per_cpu': [1.0, 2.0], 'disk': [85, 95], 'ram': [90, 97],
}
# Jangan pernah diusulkan diblokir: IP kantor, Cloudflare (Wajar di balik CF), crawler mesin pencari/Meta resmi.
JANGAN_BLOKIR = [ipaddress.ip_network(n) for n in (
    '202.59.194.129/32', '125.163.212.93/32', '36.65.0.93/32',
    '173.245.48.0/20', '103.21.244.0/22', '103.22.200.0/22', '103.31.4.0/22', '141.101.64.0/18', '108.162.192.0/18',
    '190.93.240.0/20', '188.114.96.0/20', '197.234.240.0/22', '198.41.128.0/17', '162.158.0.0/15', '104.16.0.0/13',
    '104.24.0.0/14', '172.64.0.0/13', '131.0.72.0/22', '2400:cb00::/32', '2606:4700::/32', '2803:f800::/32',
    '2405:b500::/32', '2405:8100::/32', '2a06:98c0::/29', '2c0f:f248::/32',
    '66.249.64.0/19', '64.233.160.0/19', '157.55.0.0/16', '40.77.0.0/16', '207.46.0.0/16', '57.141.0.0/16',
    '173.252.64.0/18', '69.63.176.0/20', '66.220.144.0/20', '17.0.0.0/8')]
TINGKAT = {'normal': 0, 'waspada': 1, 'bahaya': 2}

_kunci = threading.Lock()
_kini = {}       # host → hasil periksa + evaluasi
_titik = {}      # host → deque titik tren
_tunggu = {}     # id tindakan → {host, ukur, sebelum, t}
_bangun = threading.Event()


def pasang(daftar_server, perintah_server, ssh_key_file, firewall_aksi, notif=None):
    global _daftar_server, _perintah_server, _ssh_key_file, _firewall_aksi, _notif
    _daftar_server, _perintah_server, _ssh_key_file, _firewall_aksi = daftar_server, perintah_server, ssh_key_file, firewall_aksi
    _notif = notif or (lambda teks, server, kunci: None)
    try:
        for h, t in json.loads(TITIK.read_text()).items():
            _titik[h] = deque(t, maxlen=TITIK_MAKS)
    except (OSError, ValueError):
        pass


def _setelan_berkas():
    try:
        return json.loads(SETELAN.read_text())
    except (OSError, ValueError):
        return {}


def setelan():
    return {**AMBANG, **(_setelan_berkas().get('ambang') or {})}


def setelan_akun():
    """akun_mode: 'ganti_sandi' (bawaan) | 'tahan' | 'catat' (lihat docstring modul); akun_kecuali: tambahan pengecualian."""
    s = _setelan_berkas()
    return {'mode': s['akun_mode'] if s.get('akun_mode') in ('catat', 'tahan') else 'ganti_sandi',
            'kecuali': sorted({*AKUN_KECUALI, *(str(a).lower() for a in s.get('akun_kecuali') or [])}),
            'negara_mode': 'karantina' if s.get('negara_mode') == 'karantina' else 'catat'}


def _agen(srv, key, perintah, batas=90):
    cmd = _perintah_server(srv, key, 'command -v python3 >/dev/null && exec nice -n 15 ionice -c3 python3 - || exec /usr/libexec/platform-python -')
    sandi = base64.b64encode(json.dumps(perintah).encode()).decode()
    try:
        r = subprocess.run(cmd, input=f"{AGEN.read_text()}\njalankan('{sandi}')\n", capture_output=True, text=True,
                           timeout=batas, check=False)
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': 'timeout'}
    try:
        return json.loads((r.stdout or '').strip().splitlines()[-1])
    except (ValueError, IndexError):
        pesan = (r.stderr or '').strip().splitlines()
        return {'ok': False, 'error': (pesan[-1] if pesan else f'exit_{r.returncode}')[:200]}


def boleh_blokir(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_global and not any(a.version == n.version and a in n for n in JANGAN_BLOKIR)


def _tingkat(nilai, ambang):
    if nilai is None:
        return 'normal'
    return 'bahaya' if nilai >= ambang[1] else 'waspada' if nilai >= ambang[0] else 'normal'


def _ambil(d, jalur):
    for k in jalur:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def nilai_ukur(d, ukur):
    """Metrik tindakan: angka di jalur, atau n milik ukur['k'] di daftar {k,n} (0 bila sudah hilang)."""
    v = _ambil(d, ukur['jalur'])
    if 'k' in ukur:
        return next((x['n'] for x in v or [] if x.get('k') == ukur['k']), 0)
    return v


def evaluasi(d, a):
    sinyal, usulan = [], []

    def s(kat, nilai, ambang, judul):
        t = _tingkat(nilai, ambang)
        if t != 'normal':
            sinyal.append({'kat': kat, 'tingkat': t, 'judul': judul, 'nilai': nilai, 'ambang': ambang})

    def u(kat, aksi, target, dampak, alasan, ukur, tingkat='waspada', **ekstra):
        usulan.append({'id': f"{aksi}:{target}", 'kat': kat, 'aksi': aksi, 'target': target, 'dampak': dampak,
                       'alasan': alasan, 'ukur': ukur, 'tingkat': tingkat, **ekstra})

    em, q = d.get('email') or {}, (d.get('email') or {}).get('antrean') or {}
    if q.get('ada'):
        kel = q.get('kelompok')
        if kel is None:
            s('email', q.get('total'), a['antrean'], f"Antrean email {q.get('total')} pesan")
        else:  # bounce (<>) & spam yang sengaja kita bekukan terhapus sendiri, tidak dihitung ke status
            pantul = kel.get('bounce', 0) + kel.get('kotak_klien', 0)
            nyata = (q.get('total') or 0) - pantul - kel.get('ditahan', 0)
            s('email', nyata, a['antrean'], f"Antrean email {nyata} pesan (di luar {pantul} bounce & {kel.get('ditahan', 0)} spam dibekukan)")
            s('email', kel.get('rate_limit', 0), a['antrean_rate_limit'],
              f"{kel.get('rate_limit', 0)} pesan antrean dibatasi penerima (rate limit/reputasi, mis. Gmail 4.7.28)")
        if (q.get('frozen_24j') or 0) >= a['frozen_hapus']:
            u('email', 'hapus_frozen', '24 jam', f"{q['frozen_24j']} pesan frozen ≥24 jam dihapus (disalin dulu ke /root/velocity-cadangan)",
              f"{q['frozen']} frozen dari {q['total']} antrean; frozen = bounce/pesan gagal yang tak akan terkirim, termasuk {(kel or {}).get('ditahan', 0)} spam yang kita bekukan",
              {'jalur': ['email', 'antrean', 'frozen'], 'satuan': 'pesan frozen'})
        for p in q.get('pengirim') or []:
            if p['n'] >= a['antrean_pengirim'] and '@' in p['k']:
                u('email', 'tahan_pengirim', p['k'], f"{p['n']} pesan dari pengirim ini dibekukan (bisa dilepas lagi)",
                  f"Satu pengirim menguasai antrean — indikasi akun/skrip spam", {'jalur': ['email', 'antrean', 'pengirim'], 'k': p['k'], 'satuan': 'pesan antrean'},
                  'bahaya' if p['n'] >= 3 * a['antrean_pengirim'] else 'waspada')
    log = em.get('log') or {}
    if log:
        s('email', log.get('auth_gagal'), a['auth_gagal'], f"{log.get('auth_gagal')} login SMTP/IMAP gagal / 5 mnt")
        s('spam', (log.get('spam_ditolak') or 0) + (log.get('rbl_ditolak') or 0), a['spam_ditolak'],
          f"{(log.get('spam_ditolak') or 0) + (log.get('rbl_ditolak') or 0)} email spam/RBL ditolak / 5 mnt")
        for p in em.get('pengirim_akun') or []:
            s('spam', p['n'], a['kirim_akun'], f"Akun {p['k']} mengirim {p['n']} email / 5 mnt (cek akun dibobol / skrip)")
        for p in em.get('auth_ip') or []:
            if p['n'] >= a['auth_gagal_ip'] and boleh_blokir(p['k']):
                u('retas', 'blokir_ip', p['k'], f"IP diblokir 1 jam di server ini ({p['n']} login email gagal / 5 mnt hilang)",
                  'Tebak sandi email (brute force SMTP/IMAP)', {'jalur': ['email', 'auth_ip'], 'k': p['k'], 'satuan': 'login gagal'})
    r = d.get('retas') or {}
    s('retas', (r.get('lfd') or {}).get('blokir'), a['lfd_blokir'], f"{(r.get('lfd') or {}).get('blokir')} IP penyerang diblokir LFD / 5 mnt (+{(r.get('lfd') or {}).get('crawler', 0)} crawler/bot)")
    s('retas', (r.get('waf') or {}).get('tolak'), a['waf_tolak'], f"{(r.get('waf') or {}).get('tolak')} request ditolak WAF / 5 mnt")
    for p in (r.get('ssh') or {}).get('ip') or []:
        if p['n'] >= a['ssh_gagal_ip'] and boleh_blokir(p['k']):
            u('retas', 'blokir_ip', p['k'], f"IP diblokir 1 jam ({p['n']} login SSH gagal / 5 mnt)", 'Tebak sandi SSH',
              {'jalur': ['retas', 'ssh', 'ip'], 'k': p['k'], 'satuan': 'login SSH gagal'}, 'bahaya')
    for x in r.get('akun_bobol') or []:
        if x.get('ditangani'):
            continue
        sinyal.append({'kat': 'retas', 'tingkat': x['status'], 'judul': f"Akun email {x['akun']} diduga dibobol: {x['alasan']} (ganti sandinya)",
                       'nilai': x['pesan'], 'ambang': 'login sukses 24 jam'})
        if x['status'] == 'bahaya' and not any(u_['id'] == f"tahan_pengirim:{x['akun']}" for u_ in usulan):
            u('retas', 'tahan_pengirim', x['akun'], 'Pesan akun ini di antrean dibekukan (bisa dilepas). Login pelaku TIDAK terhenti: sandi akun wajib diganti',
              f"Login SMTP sukses dari {x['ip']} IP: {x['alasan']}", {'jalur': ['email', 'antrean', 'pengirim'], 'k': x['akun'], 'satuan': 'pesan antrean'}, 'bahaya')
    k = d.get('ddos') or {}
    s('ddos', k.get('syn_recv'), a['syn_recv'], f"{k.get('syn_recv')} koneksi SYN_RECV (setengah terbuka)")
    if k.get('conntrack') and k.get('conntrack_maks'):
        pc = round(100 * k['conntrack'] / k['conntrack_maks'])
        s('ddos', pc, a['conntrack_persen'], f"Tabel conntrack {pc}% penuh")
    for p in k.get('ip_web') or []:
        if p['n'] >= a['koneksi_ip'] and boleh_blokir(p['k']):
            u('ddos', 'blokir_ip', p['k'], f"IP diblokir 1 jam ({p['n']} koneksi web aktif dari 1 IP putus)",
              'Satu IP membuka koneksi web berlebihan (flood/scraper)', {'jalur': ['ddos', 'ip_web'], 'k': p['k'], 'satuan': 'koneksi'},
              'bahaya' if p['n'] >= 2 * a['koneksi_ip'] else 'waspada')
    si = d.get('sistem') or {}
    if si.get('load'):
        lpc = round(si['load'][0] / max(si.get('cpu') or 1, 1), 2)
        s('sistem', lpc, a['load_per_cpu'], f"Load {si['load'][0]} untuk {si.get('cpu')} CPU ({lpc}/CPU)")
    s('sistem', si.get('ram_persen'), a['ram'], f"RAM terpakai {si.get('ram_persen')}%")
    for m, v in (si.get('disk') or {}).items():
        s('sistem', v, a['disk'], f"Disk {m} {v}%")
    for nm, st in (si.get('layanan') or {}).items():
        if st != 'active':
            sinyal.append({'kat': 'sistem', 'tingkat': 'bahaya', 'judul': f"Layanan {nm} {st}", 'nilai': st, 'ambang': 'active'})
    if q.get('ada') and (q.get('total') or 0) >= a['antrean'][0] and (log.get('tunda') or 0) > (log.get('terkirim') or 0):
        u('email', 'jalankan_antrean', 'semua', f"Proses antrean sekali (exim -q); {q['total']} pesan dicoba kirim",
          'Antrean menumpuk & banyak pengiriman tertunda', {'jalur': ['email', 'antrean', 'total'], 'satuan': 'pesan antrean'})
    status = {kat: max([x['tingkat'] for x in sinyal if x['kat'] == kat], key=TINGKAT.get, default='normal')
              for kat in ('email', 'spam', 'retas', 'ddos', 'sistem')}
    for x in usulan:  # usulan menaikkan status kategorinya minimal ke tingkat usulan
        if TINGKAT[x['tingkat']] > TINGKAT[status[x['kat']]]:
            status[x['kat']] = x['tingkat']
    return sinyal, usulan, status


def _lonjakan_aktif(host):
    try:
        aktif = json.loads(LONJAKAN_NOTIF.read_text()).get('aktif') or {}
    except (OSError, ValueError):
        return []
    return [{'domain': k.split('|', 1)[1], 'mulai': int(v.get('mulai') or 0), 'puncak': v.get('puncak')}
            for k, v in aktif.items() if k.startswith(host + '|')]


def _titik_dari(d):
    em, r, k, si = d.get('email') or {}, d.get('retas') or {}, d.get('ddos') or {}, d.get('sistem') or {}
    log, q = em.get('log') or {}, em.get('antrean') or {}
    return [d['t'], q.get('total'), q.get('frozen'), log.get('auth_gagal'), (log.get('spam_ditolak') or 0) + (log.get('rbl_ditolak') or 0),
            (r.get('lfd') or {}).get('blokir'), (r.get('waf') or {}).get('tolak'), k.get('syn_recv'), k.get('web'),
            (si.get('load') or [None])[0]]


AKUN_TTL = 300
_akun_cache = {}  # host → (t, daftar akun bobol 24 jam); aksi agen membaca mainlog 24 jam, jadi tidak tiap 30 dtk


def _akun_bobol(srv, key):
    """{'akun': [...], 'tahan': [...]} 24 jam, cache AKUN_TTL; tiap pengambilan baru menjalankan otomasi tahan/lepas."""
    lama = _akun_cache.get(srv['host'])
    if lama and time.time() - lama[0] < AKUN_TTL:
        return lama[1]
    r = _agen(srv, key, {'aksi': 'akun_bobol', 'jam': 24, 'kecuali': setelan_akun()['kecuali']}, 120)
    if r.get('ok'):
        try:
            r = _otomasi_akun(srv, key, r)
        except Exception as e:  # noqa: BLE001 — otomasi gagal tidak boleh menghentikan pantauan
            print(f"pantau otomasi akun {srv['name']}: {e}")
        try:
            _otomasi_negara(srv, r)
        except Exception as e:  # noqa: BLE001
            print(f"pantau negara baru {srv['name']}: {e}")
        try:
            diserang = _otomasi_login_asing(srv, key)
        except Exception as e:  # noqa: BLE001
            print(f"pantau login asing {srv['name']}: {e}")
            diserang = None
        if diserang is None:
            diserang = (lama[1].get('diserang') if lama else None) or []
    hasil = ({'akun': r.get('akun') or [], 'tahan': r.get('tahan') or [], 'diserang': diserang} if r.get('ok')
             else (lama[1] if lama else {'akun': [], 'tahan': [], 'diserang': []}))
    _akun_cache[srv['host']] = (time.time(), hasil)
    return hasil


def periksa_server(srv, key):
    d = _agen(srv, key, {'aksi': 'periksa', 'jendela': JENDELA})
    if d.get('ok'):
        ab = _akun_bobol(srv, key)
        d.setdefault('retas', {}).update(akun_bobol=ab['akun'], akun_tahan=ab['tahan'], akun_mode=setelan_akun()['mode'],
                                         akun_diserang=ab.get('diserang') or [])
    kini = int(time.time())
    if not d.get('ok'):
        with _kunci:
            lama = _kini.get(srv['host']) or {}
            _kini[srv['host']] = {**lama, 'name': srv['name'], 'host': srv['host'], 'ok': False, 'error': d.get('error'), 't_gagal': kini}
        return
    sinyal, usulan, status = evaluasi(d, setelan())
    for p in (d.get('email') or {}).get('pengirim_akun') or []:
        # shortcut: skrip lokal (U=user, tanpa alamat) tidak otomatis masuk karantina — tambah domainnya lewat tombol
        if p['n'] >= setelan()['kirim_akun'][1] and '@' in p['k'] and ' ' not in p['k']:
            karantina_tambah(srv, p['k'], f"kirim {p['n']} email / 5 mnt")
    lonjakan = _lonjakan_aktif(srv['host'])
    if lonjakan:  # kejadian aktif dari modul Lonjakan (dinilai AI tidak wajar) = sinyal DDoS lapis aplikasi
        sinyal.append({'kat': 'ddos', 'tingkat': 'waspada', 'judul': f"Lonjakan request tidak wajar: {', '.join(x['domain'] for x in lonjakan[:3])}"
                       + (f" +{len(lonjakan) - 3}" if len(lonjakan) > 3 else ''), 'nilai': len(lonjakan), 'ambang': 1})
        if status['ddos'] == 'normal':
            status['ddos'] = 'waspada'
    with _kunci:
        _kini[srv['host']] = {'name': srv['name'], 'host': srv['host'], 'ok': True, 'data': d, 'sinyal': sinyal,
                              'usulan': usulan, 'status': status, 'lonjakan': lonjakan}
        _titik.setdefault(srv['host'], deque(maxlen=TITIK_MAKS)).append(_titik_dari(d))
        selesai = [i for i, w in _tunggu.items() if w['host'] == srv['host'] and kini - w['t'] >= UKUR_JEDA]
        ukur = {i: nilai_ukur(d, _tunggu.pop(i)['ukur']) for i in selesai}
    for i, v in ukur.items():
        _catat({'id': i, 'sesudah': v, 't_sesudah': kini})


def jalan():
    """Thread installer_status: periksa semua server tiap INTERVAL (lebih cepat bila ada tindakan baru)."""
    while True:
        mulai = time.time()
        try:
            key = _ssh_key_file()
            for srv in _daftar_server() if key else []:
                periksa_server(srv, key)
                if time.time() - _judol_t.get(srv['host'], 0) >= JUDOL_TIAP:
                    _judol_t[srv['host']] = time.time()
                    judol_periksa(srv, key)
            if key:
                karantina_sinkron(key)
            try:
                pengingat_support()
            except Exception as e:  # noqa: BLE001 — pengingat gagal tidak boleh menghentikan pantauan
                print(f'pantau pengingat support: {e}')
            DIR.mkdir(parents=True, exist_ok=True)
            with _kunci:
                isi = json.dumps({h: list(t) for h, t in _titik.items()})
            tmp = TITIK.with_suffix('.tmp')
            tmp.write_text(isi)
            tmp.replace(TITIK)
        except Exception as e:  # noqa: BLE001
            print(f'pantau: {e}')
        _bangun.wait(max(5, INTERVAL - (time.time() - mulai)))
        _bangun.clear()


def _catat(baris):
    DIR.mkdir(parents=True, exist_ok=True)
    with _kunci, RIWAYAT.open('a') as f:
        f.write(json.dumps(baris, ensure_ascii=False, separators=(',', ':')) + '\n')


def tindakan(batas=60):
    """Gabungkan baris awal + baris `sesudah` per id → daftar tindakan terbaru."""
    try:
        baris = RIWAYAT.read_text().splitlines()[-2000:]
    except OSError:
        return []
    per_id, urut = {}, []
    for b in baris:
        try:
            x = json.loads(b)
        except ValueError:
            continue
        if x['id'] not in per_id:
            per_id[x['id']] = {}
            urut.append(x['id'])
        per_id[x['id']].update(x)
    return [per_id[i] for i in reversed(urut[-batas:])]


def ringkasan():
    with _kunci:
        server = [{**v, 'titik': list(_titik.get(h, []))} for h, v in _kini.items()]
    urutan = {s['host']: i for i, s in enumerate(_daftar_server())}
    server.sort(key=lambda x: urutan.get(x['host'], 99))
    return {'interval': INTERVAL, 'jendela': JENDELA, 'ambang': setelan(), 't': int(time.time()), 'server': server,
            'tindakan': tindakan(), 'karantina': karantina_kartu(), 'tolak_tinjau': _baca_json(TOLAK_TINJAU, {}),
            'blokir_alasan': _baca_json(BLOKIR_ALASAN, {}), 'kolom_titik': ['t', 'antrean', 'frozen', 'auth_gagal', 'spam', 'lfd', 'waf', 'syn_recv', 'web', 'load']}


def aksi(payload):
    """Jalankan SATU usulan yang masih berlaku di snapshot terakhir (dampak dihitung ulang, bukan dari klien)."""
    oleh = str(payload.get('oleh') or '').strip()[:40]
    if not oleh:
        return {'error': 'invalid_oleh'}, 400
    host = payload.get('server')
    srv = next((s for s in _daftar_server() if s['host'] == host), None)
    if not srv:
        return {'error': 'server_tidak_dikenal'}, 400
    if payload.get('aksi') == 'periksa':
        _bangun.set()
        return {'ok': True}, 200
    with _kunci:
        kini = _kini.get(host) or {}
        u = next((x for x in kini.get('usulan') or [] if x['id'] == payload.get('id')), None)
        data = kini.get('data') or {}
    if not u:
        return {'error': 'usulan_kedaluwarsa'}, 409
    key = _ssh_key_file()
    if not key:
        return {'error': 'kunci_ssh_installer_tidak_ada'}, 500
    sebelum = nilai_ukur(data, u['ukur'])
    if u['aksi'] == 'blokir_ip':
        if not boleh_blokir(u['target']):
            return {'error': 'ip_dilindungi'}, 400
        obj, kode = _firewall_aksi({'aksi': 'blokir', 'server': host, 'ip': u['target'], 'ttl': TTL_BLOKIR, 'oleh': oleh,
                                    'ket': f"pantau {u['kat']}: {u['alasan']}"[:120]})
        hasil = (obj.get('servers') or [obj])[0] if kode == 200 else obj
        ok = kode == 200 and bool(hasil.get('ok'))
    else:
        perintah = {'aksi': u['aksi']}
        if u['aksi'] == 'tahan_pengirim':
            perintah['pengirim'] = u['target']
        elif u['aksi'] == 'hapus_frozen':
            perintah['umur'] = 86400
        hasil = _agen(srv, key, perintah, 300)
        ok = bool(hasil.get('ok'))
    tid = uuid.uuid4().hex[:12]
    _catat({'id': tid, 't': int(time.time()), 'oleh': oleh, 'server': srv['name'], 'host': host, 'kat': u['kat'],
            'aksi': u['aksi'], 'target': u['target'], 'alasan': u['alasan'], 'dampak': u['dampak'], 'satuan': u['ukur'].get('satuan'),
            'sebelum': sebelum, 'ok': ok, 'error': hasil.get('error'), 'jumlah': hasil.get('jumlah'), 'cadangan': hasil.get('cadangan')})
    if ok:
        with _kunci:
            _tunggu[tid] = {'host': host, 'ukur': u['ukur'], 't': int(time.time())}
            # usulan yang sudah dijalankan disingkirkan sampai pemeriksaan berikutnya
            kini['usulan'] = [x for x in kini.get('usulan') or [] if x['id'] != u['id']]
        _bangun.set()
    return ({'ok': ok, 'id': tid, 'hasil': hasil}, 200) if ok else ({'error': hasil.get('error') or 'gagal', 'hasil': hasil}, 500)


def ubah_pengirim(payload, aksi='lepas_pengirim'):
    """Bekukan (tahan_pengirim, exim -Mf) atau lepas (lepas_pengirim, exim -Mt) antrean satu pengirim; bisa dibalik."""
    oleh = str(payload.get('oleh') or '').strip()[:40]
    srv = next((s for s in _daftar_server() if s['host'] == payload.get('server')), None)
    if not oleh or not srv:
        return {'error': 'invalid_oleh' if not oleh else 'server_tidak_dikenal'}, 400
    key = _ssh_key_file()
    hasil = _agen(srv, key, {'aksi': aksi, 'pengirim': str(payload.get('pengirim') or '')}, 120)
    _catat({'id': uuid.uuid4().hex[:12], 't': int(time.time()), 'oleh': oleh, 'server': srv['name'], 'host': srv['host'], 'kat': 'email',
            'aksi': aksi, 'target': payload.get('pengirim'), 'ok': bool(hasil.get('ok')), 'jumlah': hasil.get('jumlah'),
            'error': hasil.get('error')})
    _spam_cache.pop(srv['host'], None)
    return ({'ok': True, 'hasil': hasil}, 200) if hasil.get('ok') else ({'error': hasil.get('error') or 'gagal'}, 500)


def lepas_pengirim(payload):
    return ubah_pengirim(payload, 'lepas_pengirim')


SPAM_TTL = 300
_spam_cache = {}  # host → (t, hasil agen aksi spam 24 jam)


def spam(host, segar=False):
    """Rekap email spam 24 jam satu server (halaman /server/spam), cache SPAM_TTL detik."""
    srv = next((s for s in _daftar_server() if s['host'] == host), None)
    if not srv:
        return {'ok': False, 'error': 'server_tidak_dikenal'}
    lama = _spam_cache.get(host)
    if lama and not segar and time.time() - lama[0] < SPAM_TTL:
        return lama[1]
    key = _ssh_key_file()
    if not key:
        return {'ok': False, 'error': 'kunci_ssh_installer_tidak_ada'}
    d = _agen(srv, key, {'aksi': 'spam', 'jam': 24}, 120)
    if d.get('ok'):
        _spam_cache[host] = (time.time(), d)
    return d


# ---------- Penjaga Email Judol (7 Des 2026) ----------
# Isi email keluar dipindai rspamd di server (aturan & ACL: lihat agen bagian Penjaga Email Judol). Di sini: rekap 24 jam untuk
# tab /server/spam?tab=judol, pemeriksaan tiap JUDOL_TIAP → item lonceng notifikasi dashboard (NOTIF, tanpa Telegram — keputusan
# user 7 Des), dan tahan pengirim otomatis bila ≥ JUDOL_AMBANG[0] email judol kuat dalam JUDOL_AMBANG[1] detik — HANYA di
# mode tahan (berkas penanda di server). Mode catat (bawaan, 3 hari pertama): hanya dicatat & dinotif "akan ditahan".
NOTIF = DIR / 'notif.json'  # {'item': [{id, t, jenis, judul, isi, tautan}], 'lihat': {host: {msgid: t}}, 'usul': {host|pengirim: t}}
NOTIF_MAKS = 200
JUDOL_TIAP = 300
JUDOL_AMBANG = (5, 3600)
_judol_cache = {}  # host → (t, hasil agen aksi judol 24 jam)
_judol_t = {}      # host → terakhir diperiksa


def judol(host, segar=False):
    srv = next((s for s in _daftar_server() if s['host'] == host), None)
    if not srv:
        return {'ok': False, 'error': 'server_tidak_dikenal'}
    lama = _judol_cache.get(host)
    if lama and not segar and time.time() - lama[0] < SPAM_TTL:
        return _pasang_tinjau(host, lama[1])
    key = _ssh_key_file()
    if not key:
        return {'ok': False, 'error': 'kunci_ssh_installer_tidak_ada'}
    d = _agen(srv, key, {'aksi': 'judol', 'jam': 24}, 90)
    if d.get('ok'):
        st = judol_nilai.status(host)
        for p in d.get('pesan') or []:
            if p.get('id') in st:
                p['nilai'] = st[p['id']]
        _judol_cache[host] = (time.time(), d)
    return _pasang_tinjau(host, d)


def _pasang_tinjau(host, d):
    """Tempel tanda tinjauan tim ke tiap pesan; di luar cache supaya tanda baru langsung tampil."""
    data = _baca_json(JUDOL_TINJAU, {})
    return {**d, 'pesan': [{**p, 'tinjau': data.get(f"{host}|{p['id']}")} for p in d.get('pesan') or []]}


def notif_tambah(jenis, judul, isi, tautan):
    with _kunci:
        n = _baca_json(NOTIF, {})
        n['item'] = ([{'id': uuid.uuid4().hex[:12], 't': int(time.time()), 'jenis': jenis, 'judul': judul, 'isi': isi,
                       'tautan': tautan}] + (n.get('item') or []))[:NOTIF_MAKS]
        _tulis_json(NOTIF, n)


def notif_daftar(batas=50):
    return {'item': (_baca_json(NOTIF, {}).get('item') or [])[:batas]}


def _dari_formulir(p):
    """Kiriman bot lewat formulir/komentar situs: pengirim = situs korban → hanya emailnya yang dibekukan (ACL exim), akunnya tidak
    ditahan dan sandinya tidak diganti; kalau ditahan, pesan formulir pelanggan asli ikut beku (10 & 12 Des 2026)."""
    if p.get('massal'):  # agen: ≥20 email formulir kuat/jam dari satu pengirim → bukan robot formulir biasa (15 Des 2026)
        return False
    return bool(p.get('formulir')) or 'spam_form' in (p.get('kategori') or [])


def judol_periksa(srv, key, kini=None):
    """Satu putaran: email kuat baru selain spam formulir (1 jam) → notif lonceng; pengirim ≥ ambang kuat → tahan (mode tahan) / usul (mode catat)."""
    kini = kini or time.time()
    d = _agen(srv, key, {'aksi': 'judol', 'jam': 1}, 90)
    if not d.get('ok') or not d.get('ada'):
        return d
    host, tautan = srv['host'], f"/server/spam?s={urllib.parse.quote(srv['name'])}&tab=judol"
    with _kunci:
        n = _baca_json(NOTIF, {})
        lihat = {i: t for i, t in (n.get('lihat') or {}).get(host, {}).items() if kini - t < 2 * 86400}
        baru = [p for p in d['pesan'] if p['id'] not in lihat]
        lihat.update({p['id']: int(kini) for p in baru})
        n.setdefault('lihat', {})[host] = lihat
        _tulis_json(NOTIF, n)
    # lonceng hanya untuk deteksi kuat selain spam formulir (12 Des 2026: 58 dari 59 notif = lemah/formulir); sisanya di tab Judol & Spam formulir
    penting = [p for p in baru if p['tingkat'] == 'kuat' and not p.get('formulir')]
    if penting:
        kat = {}
        for p in penting:  # baris lama (sebelum 7 Des sore) tanpa `kategori` = judol
            for k in p.get('kategori') or ['judol']:
                kat[k] = kat.get(k, 0) + 1
        notif_tambah('judol', f"Email berbahaya keluar ({', '.join(sorted(kat))}) · {srv['name']}",
                     f"{len(penting)} email kuat baru · " + ', '.join(f'{k} {v}' for k, v in sorted(kat.items()))
                     + (' (mode catat: tetap terkirim)' if d['mode'] == 'catat' else ', dibekukan'), tautan)
    try:
        _judol_negara(srv, key, baru, kini)
    except Exception as e:  # noqa: BLE001 — penanganan akun tidak boleh menghentikan pantauan judol
        print(f"pantau judol negara {srv['name']}: {e}")
    try:
        _judol_nilai(srv, key, d, kini, tautan)
    except Exception as e:  # noqa: BLE001 — penilai formulir tidak boleh menghentikan pantauan judol
        print(f"pantau judol nilai {srv['name']}: {e}")
    per = {}
    for p in d['pesan']:
        if _dari_formulir(p):
            continue
        if p['tingkat'] == 'kuat' and kini - p['t'] <= JUDOL_AMBANG[1] and p.get('pengirim'):
            per[p['pengirim'].lower()] = per.get(p['pengirim'].lower(), 0) + 1
    for pengirim, jml in per.items():
        if jml < JUDOL_AMBANG[0] or pengirim in d.get('pengirim_tahan', []):
            continue
        if d['mode'] == 'tahan':
            r = _agen(srv, key, {'aksi': 'judol_atur', 'tambah': pengirim}, 60)
            antre = _agen(srv, key, {'aksi': 'tahan_pengirim', 'pengirim': pengirim}, 120) if '@' in pengirim else {}
            _catat({'id': uuid.uuid4().hex[:12], 't': int(kini), 'oleh': 'otomatis', 'server': srv['name'], 'host': host, 'kat': 'email',
                    'aksi': 'tahan_judol', 'target': pengirim, 'ok': bool(r.get('ok')), 'jumlah': antre.get('jumlah'), 'error': r.get('error')})
            notif_tambah('judol', f"Pengirim judol ditahan · {srv['name']}",
                         f"{pengirim}: {jml} email judol kuat dalam 1 jam, semua emailnya kini dibekukan" if r.get('ok')
                         else f"Gagal menahan {pengirim}: {r.get('error')}", tautan)
            _judol_cache.pop(host, None)
            continue
        with _kunci:
            n = _baca_json(NOTIF, {})
            k = f'{host}|{pengirim}'
            if kini - (n.get('usul') or {}).get(k, 0) < 86400:
                continue
            n.setdefault('usul', {})[k] = int(kini)
            _tulis_json(NOTIF, n)
        notif_tambah('judol', f"Pengirim judol berulang · {srv['name']}",
                     f"{pengirim}: {jml} email judol kuat dalam 1 jam (mode catat: akan ditahan otomatis di mode tahan)", tautan)
    return d


def _judol_nilai(srv, key, d, kini, tautan):
    """Email formulir beku → sidik jari kampanye / AI (services/judol_nilai.py); pesan asli dicairkan & dikirim, dicatat + lonceng."""
    hasil = judol_nilai.nilai(srv['host'], d['pesan'],
                              lambda ids: _agen(srv, key, {'aksi': 'judol_teks', 'ids': ids}, 90).get('isi') or {},
                              lambda ids: _agen(srv, key, {'aksi': 'judol_lepas', 'ids': ids}, 90), kini)
    for x in hasil:
        _catat({'id': uuid.uuid4().hex[:12], 't': int(kini), 'oleh': f"otomatis ({x['oleh']})", 'server': srv['name'], 'host': srv['host'],
                'kat': 'email', 'aksi': 'judol_lepas_asli' if x['putusan'] == 'asli' else 'judol_tetap_beku', 'target': x.get('dari') or x['id'],
                'ok': not x.get('gagal'), 'error': x.get('gagal'), 'alasan': x.get('alasan')})
    lepas = [x for x in hasil if x['putusan'] == 'asli' and not x.get('gagal')]
    if lepas:
        notif_tambah('judol', f"Email formulir dilepas (dinilai pesan asli) · {srv['name']}",
                     '; '.join(f"{x.get('dari')}: {x.get('alasan')}" for x in lepas[:5]), tautan)
    if hasil:
        _judol_cache.pop(srv['host'], None)


def judol_isi(host, qid):
    """Isi lengkap satu email terdeteksi (tombol "Lihat isi" tab Judol & sejenis). Hanya baca."""
    srv = next((s for s in _daftar_server() if s['host'] == host), None)
    if not srv:
        return {'ok': False, 'error': 'server_tidak_dikenal'}
    key = _ssh_key_file()
    if not key:
        return {'ok': False, 'error': 'kunci_ssh_installer_tidak_ada'}
    return _agen(srv, key, {'aksi': 'judol_isi', 'id': str(qid or '')[:40]}, 60)


def judol_aksi(payload):
    """Tombol tab Judol: mode tahan/catat, tahan/lepas pengirim. Dicatat di riwayat tindakan Pantauan."""
    oleh = str(payload.get('oleh') or '').strip()[:40]
    srv = next((s for s in _daftar_server() if s['host'] == payload.get('server')), None)
    if not oleh or not srv:
        return {'error': 'invalid_oleh' if not oleh else 'server_tidak_dikenal'}, 400
    perintah = {k: payload[k] for k in ('mode', 'tambah', 'lepas') if payload.get(k)}
    if not perintah or perintah.get('mode') not in (None, 'tahan', 'catat'):
        return {'error': 'perintah_tidak_sah'}, 400
    key = _ssh_key_file()
    r = _agen(srv, key, {'aksi': 'judol_atur', **perintah}, 60)
    p = perintah.get('tambah') or perintah.get('lepas') or ''
    antre = _agen(srv, key, {'aksi': 'tahan_pengirim' if perintah.get('tambah') else 'lepas_pengirim', 'pengirim': p}, 120) if '@' in p else {}
    _catat({'id': uuid.uuid4().hex[:12], 't': int(time.time()), 'oleh': oleh, 'server': srv['name'], 'host': srv['host'], 'kat': 'email',
            'aksi': f"judol_{perintah.get('mode') or ('tahan' if perintah.get('tambah') else 'lepas')}", 'target': p or perintah.get('mode'),
            'ok': bool(r.get('ok')), 'jumlah': antre.get('jumlah'), 'error': r.get('error')})
    _judol_cache.pop(srv['host'], None)
    return ({'ok': True, **r, 'antrean': antre.get('jumlah')}, 200) if r.get('ok') else ({'error': r.get('error') or 'gagal'}, 500)


def judol_tinjau_aksi(payload):
    """Tanda "sudah dicek" per email tab Spam formulir: {server(host), id, nilai spam|asli|batal, oleh}.
    asli = pesan pelanggan asli → bila masih beku, dicairkan & dikirim. Hanya email formulir terdeteksi 24 jam yang diterima."""
    oleh = str(payload.get('oleh') or '').strip()[:40]
    srv = next((s for s in _daftar_server() if s['host'] == payload.get('server')), None)
    qid, nilai = str(payload.get('id') or ''), payload.get('nilai')
    if not oleh or not srv:
        return {'error': 'invalid_oleh' if not oleh else 'server_tidak_dikenal'}, 400
    if nilai not in ('spam', 'asli', 'batal'):
        return {'error': 'nilai_tidak_dikenal'}, 400
    host = srv['host']
    # asli dibaca segar: status beku di cache bisa basi 5 menit
    p = next((x for x in judol(host, segar=nilai == 'asli').get('pesan') or [] if x['id'] == qid and x.get('formulir')), None)
    if not p:
        return {'error': 'email_tidak_ada'}, 404
    dilepas = nilai == 'asli' and bool(p.get('beku'))
    if dilepas:
        r = _agen(srv, _ssh_key_file(), {'aksi': 'judol_lepas', 'ids': [qid]}, 90)
        _catat({'id': uuid.uuid4().hex[:12], 't': int(time.time()), 'oleh': oleh, 'server': srv['name'], 'host': host, 'kat': 'email',
                'aksi': 'judol_lepas_asli', 'target': p.get('dari') or qid, 'ok': bool(r.get('ok')), 'jumlah': r.get('jumlah'), 'error': r.get('error')})
        _judol_cache.pop(host, None)
        if not r.get('ok'):
            return {'error': r.get('error') or 'gagal_dilepas'}, 500
    kini = int(time.time())
    with _kunci:
        data = {a: b for a, b in _baca_json(JUDOL_TINJAU, {}).items() if b.get('t', 0) > kini - TOLAK_TINJAU_HARI * 86400}
        if nilai == 'batal':
            data.pop(f'{host}|{qid}', None)
        else:
            data[f'{host}|{qid}'] = {'v': nilai, 'oleh': oleh, 't': kini}
        _tulis_json(JUDOL_TINJAU, data)
    return {'ok': True, 'nilai': nilai, 'dilepas': dilepas}, 200


# ---------- Penjaga Akun SMTP (otomatis) & ganti sandi ----------
def _baca_json(path, bawaan):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return bawaan


def _tulis_json(path, isi):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(isi, ensure_ascii=False))
    tmp.replace(path)


def _teks_notif(srv, x, judul, isi):
    neg = ', '.join(n['k'] for n in x.get('negara') or [])
    return (f"🔐 <b>{judul}</b> · {html.escape(srv['name'])}\n<code>{html.escape(x['akun'])}</code>\n"
            f"{html.escape(x.get('alasan') or '')}" + (f" · {x.get('pesan')} login dari {x.get('ip')} IP ({html.escape(neg)})" if x.get('pesan') else '')
            + f"\n{isi}\nhttps://dash.velocity.ai.id/server/pantau")


def _tg_support(metode, data):
    env = dict(b.split('=', 1) for b in SUPPORT_TG.read_text().splitlines() if '=' in b)
    return json.loads(urllib.request.urlopen(f"https://api.telegram.org/bot{env['TELEGRAM_BOT_TOKEN'].strip()}/{metode}",
                                             urllib.parse.urlencode(data).encode(), timeout=20).read())


def _kirim_support(teks, balas=None, tombol=False):
    """Kirim ke grup Telegram "Notif support" (tanpa gerbang: tiap sandi baru wajib sampai). → message_id bila terkirim, False bila gagal.
    balas = message_id yang dibalas (pengingat menempel di kabar aslinya); tombol = pasang tombol ✅ Done (callback "pd")."""
    data = {'chat_id': SUPPORT_CHAT, 'text': teks, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true'}
    if balas:
        data.update(reply_to_message_id=balas, allow_sending_without_reply='true')
    if tombol:
        data['reply_markup'] = json.dumps({'inline_keyboard': [[{'text': '✅ Done', 'callback_data': 'pd'}]]})
    try:
        return _tg_support('sendMessage', data)['result']['message_id']
    except (OSError, KeyError, ValueError) as e:
        print(f'pantau notif support: {e}')
        return False


# Pengingat kabar login luar negeri (21 Des 2026, permintaan user): diulang ke grup Support tiap PENGINGAT_JEDA sampai ada
# yang menekan tombol ✅ Done di kabar itu (atau pengingatnya). getUpdates @vd_new_chat_bot HANYA milik telegram-erna.py
# (/opt/velocity-muh-agen): poller itu menulis klik ke PENGINGAT_KLIK; di sini jangan panggil getUpdates (balasan tersedot,
# allowed_updates tertimpa → tombol VPS Muh ikut mati).


def _pengingat_tambah(mid, srv, x):
    if type(mid) is not int:  # False (gagal kirim) / True (tiruan tes lama)
        return
    data = _baca_json(PENGINGAT, {'kabar': {}})
    data['kabar'][str(mid)] = {'server': srv['name'], 'akun': x['akun'], 'ip': x['ip'], 'negara': x['negara'],
                               't': int(time.time()), 't_ingat': int(time.time()), 'ingat_id': []}
    _tulis_json(PENGINGAT, data)


def pengingat_support(kini=None):
    """Klik ✅ Done (dari PENGINGAT_KLIK) → kabar berhenti diingatkan; sisanya diingatkan tiap PENGINGAT_JEDA."""
    data = _baca_json(PENGINGAT, {'kabar': {}})
    kabar = data['kabar']
    kini = int(kini or time.time())
    proses = PENGINGAT_KLIK.with_suffix('.proses')
    try:  # ganti nama dulu: klik yang ditulis sesudahnya masuk berkas baru, dibaca putaran berikut
        PENGINGAT_KLIK.rename(proses)
        klik = [b.split('\t', 1) for b in proses.read_text().splitlines() if '\t' in b]
        proses.unlink()
    except FileNotFoundError:
        klik = []
    if not kabar:
        return
    alias = {str(m): k for k, v in kabar.items() for m in [k, *v.get('ingat_id', [])]}
    for mid, oleh in klik:
        k = alias.get(mid)
        if k not in kabar:
            continue
        x = kabar.pop(k)
        _kirim_support(f"✅ Ditandai selesai oleh {html.escape(oleh)}: <code>{html.escape(x['akun'])}</code>. Pengingat dihentikan.",
                       balas=int(k))
        for m in [k, *x.get('ingat_id', [])]:  # tombol di kabar & pengingat lain ikut dicabut
            if str(m) != mid:
                try:
                    _tg_support('editMessageReplyMarkup', {'chat_id': SUPPORT_CHAT, 'message_id': m, 'reply_markup': '{"inline_keyboard":[]}'})
                except (OSError, KeyError, ValueError):
                    pass  # pesan sudah tanpa tombol / dihapus
        _catat({'id': uuid.uuid4().hex[:12], 't': kini, 'oleh': oleh[:40], 'server': x['server'], 'kat': 'retas',
                'aksi': 'login_asing_selesai', 'target': x['akun'], 'ok': True,
                'alasan': f"kabar login {x['ip']} ({x['negara']}) ditandai Done di grup Support"})
    for k, x in kabar.items():
        if kini - x['t_ingat'] < PENGINGAT_JEDA:
            continue
        jam = max(1, round((kini - x['t']) / 3600))
        mid = _kirim_support(f"⏰ <b>Pengingat</b> · {html.escape(x['server'])}: login luar negeri ke <code>{html.escape(x['akun'])}</code> "
                             f"dari {html.escape(x['ip'])} ({html.escape(x['negara'])}) belum ditandai aman (±{jam} jam).\n"
                             "Tekan <b>✅ Done</b> bila sudah ditangani.", balas=int(k), tombol=True)
        x['t_ingat'] = kini
        if type(mid) is int:
            x['ingat_id'].append(mid)
    _tulis_json(PENGINGAT, data)


def _blokir_pelaku(host, x):
    """IP luar negeri pelaku diblokir 24 jam (firewall_aksi melindungi IP kantor/server/whitelist). → daftar IP terblokir."""
    blokir = []
    for ip in (x.get('ip_luar') or [])[:10]:
        if boleh_blokir(ip):
            obj, kode = _firewall_aksi({'aksi': 'blokir', 'server': host, 'ip': ip, 'ttl': TTL_BLOKIR_AKUN, 'oleh': 'otomatis',
                                        'ket': f"akun email dibobol {x['akun']}"[:120]})
            if kode == 200:
                blokir.append(ip)
    return blokir


def _otomasi_akun(srv, key, r):
    """Akun bahaya → ganti sandi + info Support (mode ganti_sandi) / tahan (mode tahan) / catat (mode catat);
    akun ditahan yang sandinya sudah diganti → lepas."""
    st = setelan_akun()
    host, kini = srv['host'], int(time.time())
    tahan = {x['akun']: x for x in r.get('tahan') or []}
    catatan = _baca_json(AKUN_OTOMATIS, {})
    for x in r.get('akun') or []:
        # Bahaya diingat 7 hari (catatan dipangkas 7 hari di bawah): pelaku yang mencoba sedikit-sedikit lintas hari turun ke
        # "waspada" di jendela 24 jam, padahal sandi masih bocor. Kunci host|akun = catatan lama mode catat (juga bahaya).
        kb = f"bahaya|{host}|{x['akun']}"
        if x['status'] == 'bahaya':
            catatan[kb] = max(catatan.get(kb, 0), x['terakhir'])
        elif not x.get('ditangani') and max(catatan.get(kb, 0), catatan.get(f"{host}|{x['akun']}", 0)) > (x.get('sandi_diganti') or 0):
            x['status'], x['alasan'] = 'bahaya', f"{x['alasan']}; pernah bahaya ≤7 hari, sandi belum diganti"
        if x['status'] == 'bahaya':
            karantina_tambah(srv, x['akun'], f"dibobol: {x['alasan']}", x['terakhir'])
        if x['status'] != 'bahaya' or x.get('ditangani') or x['akun'] in tahan:
            continue
        kunci = f"{host}|{x['akun']}"
        if st['mode'] == 'ganti_sandi':
            if catatan.get('gagal|' + kunci, 0) >= x['terakhir'] - 6 * 3600:  # gagal → dicoba lagi pada gelombang berikutnya
                continue
            h, sandi, t = _ganti_sandi(srv, key, x['akun'], 'otomatis')
            if not h.get('ok'):
                catatan['gagal|' + kunci] = x['terakhir']
                _notif(_teks_notif(srv, x, 'Akun email dibobol — GAGAL ganti sandi otomatis',
                                   f"Galat: {html.escape(str(h.get('error')))} {html.escape(str(h.get('pesan') or ''))}\n"
                                   "Cek riwayat sandi di dashboard; tahan/ganti manual."), srv['name'], x['akun'])
                continue
            x.update(sandi_diganti=t, ditangani=True)  # hasil ini di-cache AKUN_TTL: jangan tampil "belum diganti" 5 menit
            beku = _agen(srv, key, {'aksi': 'tahan_pengirim', 'pengirim': x['akun']}, 120)
            blokir = _blokir_pelaku(host, x)
            dampak = f"sandi diganti, {beku.get('jumlah') or 0} pesan antrean dibekukan, {len(blokir)} IP diblokir 24 jam"
            sup = _kirim_support(_teks_notif(srv, x, 'Sandi email diganti otomatis (akun dibobol)',
                                             f"{dampak}.\nMohon infokan ke klien pemilik email. Draf pesan:")
                                 .replace('\nhttps://dash.velocity.ai.id/server/pantau', '')
                                 + f"\n<pre>{html.escape(draf_klien(x['akun'], sandi, t))}</pre>")
            _catat({'id': uuid.uuid4().hex[:12], 't': t, 'oleh': 'otomatis', 'server': srv['name'], 'host': host, 'kat': 'retas',
                    'aksi': 'pengamanan_akun', 'mode': 'ganti_sandi', 'target': x['akun'], 'alasan': x['alasan'], 'ok': True,
                    'jumlah': beku.get('jumlah'), 'dampak': dampak + ('; Support diberi tahu' if sup else '; GAGAL kirim ke grup Support')})
            _notif(_teks_notif(srv, x, 'Akun email dibobol — SANDI DIGANTI otomatis',
                               f"{dampak}.\n" + ('Sandi baru + draf pesan klien dikirim ke grup Notif support.' if sup else
                                                 '⚠️ GAGAL kirim ke grup Support: ambil sandi di riwayat sandi dashboard.')),
                   srv['name'], x['akun'])
            continue
        if st['mode'] == 'catat':
            if catatan.get(kunci, 0) >= x['terakhir'] - 6 * 3600:  # satu catatan per gelombang (jeda ≥6 jam)
                catatan[kunci] = max(catatan.get(kunci, 0), x['terakhir'])
                continue
            catatan[kunci] = x['terakhir']
            _catat({'id': uuid.uuid4().hex[:12], 't': kini, 'oleh': 'otomatis', 'server': srv['name'], 'host': host, 'kat': 'retas',
                    'aksi': 'tahan_akun', 'mode': 'catat', 'target': x['akun'], 'alasan': x['alasan'], 'ok': None,
                    'dampak': 'MODE CATAT: belum ditahan'})
            _notif(_teks_notif(srv, x, 'Akun email dibobol', '⚠️ Mode catat: BELUM ditahan. Ganti sandinya dari dashboard.'), srv['name'], x['akun'])
            continue
        h = _agen(srv, key, {'aksi': 'tahan_akun', 'akun': x['akun'], 'alasan': x['alasan']}, 120)
        blokir = _blokir_pelaku(host, x) if h.get('ok') else []
        _catat({'id': uuid.uuid4().hex[:12], 't': kini, 'oleh': 'otomatis', 'server': srv['name'], 'host': host, 'kat': 'retas',
                'aksi': 'tahan_akun', 'mode': 'tahan', 'target': x['akun'], 'alasan': x['alasan'], 'ok': bool(h.get('ok')),
                'error': h.get('error'), 'jumlah': h.get('jumlah'),
                'dampak': f"SMTP luar ditolak, {h.get('jumlah') or 0} pesan antrean dibekukan, {len(blokir)} IP diblokir 24 jam"})
        if h.get('ok'):
            tahan[x['akun']] = {'akun': x['akun'], 't': kini, 'alasan': x['alasan'], 'sandi_diganti': None}
        _notif(_teks_notif(srv, x, 'Akun email dibobol — DITAHAN otomatis' if h.get('ok') else 'Akun email dibobol — GAGAL ditahan',
                           f"SMTP dari luar ditolak (webmail tetap), {h.get('jumlah') or 0} pesan antrean dibekukan, {len(blokir)} IP diblokir 24 jam.\n"
                           "Lepas otomatis begitu sandi diganti." if h.get('ok') else f"Galat: {html.escape(str(h.get('error')))}"),
               srv['name'], x['akun'])
    for akun, h in list(tahan.items()):
        if h.get('sandi_diganti') and h['sandi_diganti'] > h['t']:
            lp = _agen(srv, key, {'aksi': 'lepas_akun', 'akun': akun}, 120)
            _catat({'id': uuid.uuid4().hex[:12], 't': kini, 'oleh': 'otomatis', 'server': srv['name'], 'host': host, 'kat': 'retas',
                    'aksi': 'lepas_akun', 'target': akun, 'alasan': 'sandi sudah diganti', 'ok': bool(lp.get('ok')), 'jumlah': lp.get('jumlah')})
            if lp.get('ok'):
                tahan.pop(akun)
                _notif(_teks_notif(srv, {'akun': akun}, 'Akun email dilepas', 'Sandi sudah diganti → penahanan dicabut otomatis.'), srv['name'], 'lepas|' + akun)
    _tulis_json(AKUN_OTOMATIS, {k: v for k, v in catatan.items() if kini - v < 7 * 86400})
    return {**r, 'tahan': list(tahan.values())}


def _otomasi_negara(srv, r):
    """Akun dengan negara baru (agen) → catat / IP karantina, sekali per akun+negara selama 7 hari. Sandi TIDAK diganti di sini."""
    mode, host = setelan_akun()['negara_mode'], srv['host']
    with _kunci:
        catatan = _baca_json(AKUN_OTOMATIS, {})
    baru = []
    for x in r.get('negara_baru') or []:
        kunci = [f"negara|{host}|{x['akun']}|{g}" for g in x['negara']]
        if all(k in catatan for k in kunci):
            continue
        baru.append(x)
        for k in kunci:
            catatan[k] = x['terakhir']
    if not baru:
        return
    with _kunci:
        lama = _baca_json(AKUN_OTOMATIS, {})
        lama.update({k: v for k, v in catatan.items() if k.startswith('negara|')})
        _tulis_json(AKUN_OTOMATIS, lama)
    for x in baru:
        neg = ', '.join(f"{g} {n}" for g, n in x['negara'].items())
        alasan = f"negara baru ({neg} pesan; biasa: {', '.join(x['riwayat']) or '-'})"
        if mode == 'karantina':
            karantina_tambah(srv, x['akun'], alasan, x['terakhir'])
        _catat({'id': uuid.uuid4().hex[:12], 't': int(time.time()), 'oleh': 'otomatis', 'server': srv['name'], 'host': host,
                'kat': 'retas', 'aksi': 'negara_baru', 'mode': mode, 'target': x['akun'], 'alasan': alasan,
                'ok': True if mode == 'karantina' else None,
                'dampak': 'email keluar lewat IP karantina, sandi tetap' if mode == 'karantina' else 'MODE CATAT: belum dikarantina'})
        notif_tambah('akun', f"Login email dari negara baru · {srv['name']}",
                     f"{x['akun']}: {alasan}. " + ('Dipindah ke IP karantina, sandi tetap; sandi diganti bila ada email judol/spam kuat.'
                                                  if mode == 'karantina' else 'Mode catat: belum ada tindakan.'), '/server/pantau')


def _otomasi_login_asing(srv, key):
    """Login BERHASIL dari luar Indonesia ke akun yang sedang diserang tebak sandi tersebar (agen login_asing, 2 jam)
    → kabar grup Notif support + lonceng dash, sekali per host+akun+IP selama 7 hari (catatan AKUN_OTOMATIS
    'asing|host|akun|ip|negara'). Hanya kabar: sandi tidak diganti, akun tidak ditahan (keputusan Support).
    Mengembalikan daftar akun yang diserang untuk tabel dash (None bila agen gagal)."""
    r = _agen(srv, key, {'aksi': 'login_asing', 'jam': 2, 'kecuali': setelan_akun()['kecuali']}, 120)
    if not r.get('ok'):
        return None
    host = srv['host']
    with _kunci:
        catatan = _baca_json(AKUN_OTOMATIS, {})
        baru = [x for x in r.get('login') or [] if f"asing|{host}|{x['akun']}|{x['ip']}|{x['negara']}" not in catatan]
        for x in baru:
            catatan[f"asing|{host}|{x['akun']}|{x['ip']}|{x['negara']}"] = x['t']
        if baru:
            _tulis_json(AKUN_OTOMATIS, catatan)
    asing = {}  # akun → login luar negeri yang sudah dikabarkan (7 hari)
    for k, t in catatan.items():
        b = k.split('|')
        if b[0] == 'asing' and b[1] == host and len(b) == 5:
            asing.setdefault(b[2], []).append({'ip': b[3], 'negara': b[4], 't': t})
    daftar = [{'akun': a, 'ip_diblok': v[0], 'terakhir': v[1], 'asing': sorted(asing.get(a, []), key=lambda y: -y['t'])}
              for a, v in (r.get('diserang') or {}).items()]
    daftar.sort(key=lambda y: (not y['asing'], -y['ip_diblok']))
    layanan = {'imap': 'IMAP (aplikasi email)', 'pop3': 'POP3 (aplikasi email)', 'smtp': 'SMTP (kirim email)', 'submission': 'SMTP (kirim email)'}
    for x in baru:
        jam = time.strftime('%d/%m %H.%M', time.localtime(x['t']))
        mid = _kirim_support(f"🚨 <b>Login BERHASIL dari luar negeri ke akun yang sedang diserang</b> · {html.escape(srv['name'])}\n"
                       f"<code>{html.escape(x['akun'])}</code>\n"
                       f"{layanan.get(x['layanan'], x['layanan'])} dari {html.escape(x['ip'])} ({html.escape(x['negara'])}), "
                       f"{x['n']}× s.d. {jam}\n"
                       f"Akun ini sedang dicoba dibobol: {x['serangan']} IP penyerang diblok LFD 48 jam terakhir.\n"
                       f"Pastikan ke klien apakah ini login mereka (sedang di luar negeri / pakai VPN). Bila BUKAN → ganti sandi "
                       f"lewat Penjaga Akun.\nhttps://dash.velocity.ai.id/server/pantau\n"
                       f"Tekan <b>✅ Done</b> bila sudah aman; sebelum itu diingatkan tiap 1 jam.", tombol=True)
        _pengingat_tambah(mid, srv, x)
        notif_tambah('akun', f"Login luar negeri ke akun yang diserang · {srv['name']}",
                     f"{x['akun']}: {x['layanan']} dari {x['ip']} ({x['negara']}), {x['n']}×. Pastikan ke klien; bila bukan, ganti sandi.",
                     '/server/pantau')
        _catat({'id': uuid.uuid4().hex[:12], 't': int(time.time()), 'oleh': 'otomatis', 'server': srv['name'], 'host': host,
                'kat': 'retas', 'aksi': 'login_asing', 'target': x['akun'], 'ok': None,
                'alasan': f"{x['layanan']} dari {x['ip']} ({x['negara']}) {x['n']}×, akun diserang {x['serangan']} IP",
                'dampak': 'hanya kabar ke Support, sandi tetap'})
    return daftar[:100]


def _negara_waspada(host, akun, kini):
    """Waktu negara baru terakhir akun ini (≤7 hari) atau None."""
    t = [v for k, v in _baca_json(AKUN_OTOMATIS, {}).items() if k.startswith(f"negara|{host}|{akun}|")]
    return max(t) if t and kini - max(t) <= 7 * 86400 else None


def _judol_negara(srv, key, pesan, kini):
    """Email judol/spam kuat (bukan spam formulir) dari akun berstatus negara baru → ganti sandi (mode karantina) / catat."""
    mode, sudah = setelan_akun()['negara_mode'], set()
    for p in pesan:
        akun = str(p.get('pengirim') or '').lower()
        if (p['tingkat'] != 'kuat' or '@' not in akun or akun in sudah or _dari_formulir(p)
                or not _negara_waspada(srv['host'], akun, kini)):
            continue
        sudah.add(akun)
        kj = f"negara_judol|{srv['host']}|{akun}"
        with _kunci:
            cat = _baca_json(AKUN_OTOMATIS, {})
            if kini - cat.get(kj, 0) < 6 * 3600:  # satu catatan/tindakan per akun tiap 6 jam
                continue
            cat[kj] = int(kini)
            if mode == 'karantina':  # sesudah sandi diganti akun tak lagi berstatus negara baru (tak diganti dua kali)
                cat = {k: v for k, v in cat.items() if not k.startswith(f"negara|{srv['host']}|{akun}|")}
            _tulis_json(AKUN_OTOMATIS, cat)
        x = {'akun': akun, 'alasan': f"negara baru + email {', '.join(p.get('kategori') or ['judol'])} kuat \"{str(p.get('subjek') or '')[:60]}\""}
        if mode != 'karantina':
            _catat({'id': uuid.uuid4().hex[:12], 't': int(kini), 'oleh': 'otomatis', 'server': srv['name'], 'host': srv['host'],
                    'kat': 'retas', 'aksi': 'ganti_sandi_negara', 'mode': 'catat', 'target': akun, 'alasan': x['alasan'], 'ok': None,
                    'dampak': 'MODE CATAT: sandi belum diganti'})
            notif_tambah('akun', f"Akun negara baru kirim email berbahaya · {srv['name']}",
                         f"{akun}: {x['alasan']}. Mode catat: sandi belum diganti.", '/server/pantau')
            continue
        h, sandi, t = _ganti_sandi(srv, key, akun, 'otomatis')
        if not h.get('ok'):
            _notif(_teks_notif(srv, x, 'Akun negara baru kirim email berbahaya — GAGAL ganti sandi',
                               f"Galat: {html.escape(str(h.get('error')))}. Ganti manual dari dashboard."), srv['name'], akun)
            continue
        beku = _agen(srv, key, {'aksi': 'tahan_pengirim', 'pengirim': akun}, 120)
        dampak = f"sandi diganti, {beku.get('jumlah') or 0} pesan antrean dibekukan"
        sup = _kirim_support(_teks_notif(srv, x, 'Sandi email diganti otomatis (akun dibobol)',
                                         f"{dampak}.\nMohon infokan ke klien pemilik email. Draf pesan:")
                             .replace('\nhttps://dash.velocity.ai.id/server/pantau', '')
                             + f"\n<pre>{html.escape(draf_klien(akun, sandi, t))}</pre>")
        _catat({'id': uuid.uuid4().hex[:12], 't': t, 'oleh': 'otomatis', 'server': srv['name'], 'host': srv['host'], 'kat': 'retas',
                'aksi': 'pengamanan_akun', 'mode': 'negara_judol', 'target': akun, 'alasan': x['alasan'], 'ok': True,
                'jumlah': beku.get('jumlah'), 'dampak': dampak + ('; Support diberi tahu' if sup else '; GAGAL kirim ke grup Support')})
        _notif(_teks_notif(srv, x, 'Akun email dibobol — SANDI DIGANTI otomatis', f"{dampak}."), srv['name'], akun)
        _akun_cache.pop(srv['host'], None)


# Sandi mudah dibaca & didiktekan lewat telepon/WA: 3 kata Indonesia + 3 angka, tanpa huruf/angka mirip (≈33 bit dari
# 203³×900; serangan nyata = pencuri sandi di perangkat, bukan tebak — tebak sandi diblokir LFD).
KATA = ('Apel Anggur Bambu Bantal Bawang Bayam Bebek Bekal Belimbing Benih Bintang Bisik Bola Buku Bunga Burung Cabai Camar '
        'Candi Cangkir Cemara Cengkeh Cerah Cermin Danau Daun Delima Dermaga Durian Embun Emas Gajah Garam Gelas Gembira '
        'Gerimis Gitar Gula Gunung Halaman Harimau Hujan Hutan Ikan Intan Jagung Jahe Jambu Jendela Jeruk Kabut Kacang '
        'Kain Kakak Kalung Kambing Kampung Kancil Kapal Karang Kayu Kebun Kecap Kelapa Kelinci Kemangi Kenari Kerang '
        'Ketupat Kijang Kopi Kota Kuda Kunci Kunyit Kursi Labu Langit Laut Layang Lebah Lemari Lilin Lonceng Madu Mangga '
        'Manggis Markisa Matahari Melati Merak Merpati Meja Mentari Mutiara Nanas Nangka Nasi Ombak Padi Pagi Pantai '
        'Pepaya Pasir Payung Pelangi Pena Perahu Permata Pinus Pisang Pohon Pulau Rambutan Rajawali Rebana Rumah Rusa '
        'Sabun Sagu Salak Sambal Samudra Sapu Sawah Sayap Sendok Senja Serai Seruling Singa Sirih Sore Sungai Surya '
        'Tahu Tali Taman Tebu Teh Telaga Tempe Tenda Terang Tikar Timun Topi Tomat Tugu Tupai Udang Ulam Wortel Zaitun '
        'Akar Alpukat Angsa Anting Arang Awan Bakso Balon Batik Belalang Beringin Bulan Cempaka Cendana Cicak Dahan Delman '
        'Elang Gading Gamelan Gandum Gurita Jati Kapas Kelana Kenanga Kepiting Kerupuk Kompas Kupu Lada Lumbung Mawar Nila '
        'Pala Pandan Rotan Rembulan Sampan Sapi Sarung Selasih Semangka Tembaga Tiram Tongkol Wayang Waru Yoyo').split()


def buat_sandi():
    return '-'.join(secrets.choice(KATA) for _ in range(3)) + '-' + str(secrets.randbelow(900) + 100)


BULAN = 'Januari Februari Maret April Mei Juni Juli Agustus September Oktober November Desember'.split()


def draf_klien(akun, sandi, t):
    w = time.localtime(t)
    jam = f"{w.tm_mday} {BULAN[w.tm_mon - 1]} {w.tm_year} pukul {w.tm_hour:02d}.{w.tm_min:02d}"
    return (f"Bapak/Ibu yang kami hormati,\n\nKami informasikan, email {akun} terdeteksi dipakai login oleh pihak lain dari luar negeri. "
            "Kemungkinan besar sandi email sudah bocor.\n\nUntuk mencegah email dipakai mengirim spam, sandi sudah kami ganti "
            f"pada {jam} WIB:\n\nEmail : {akun}\nSandi baru : {sandi}\n\nMohon bantuannya:\n"
            "1. Perbarui sandi di semua perangkat yang memakai email ini (Outlook, HP, webmail tersimpan di browser).\n"
            "2. Pindai komputer/HP yang biasa membuka email ini dengan antivirus. Sandi biasanya bocor karena perangkat terkena virus pencuri sandi.\n"
            "3. Jangan simpan sandi email di browser atau perangkat bersama.\n\nTerima kasih.")


def akun_aksi(payload):
    """Tombol per akun di kotak 'Akun email dibobol': tahan | lepas | ganti_sandi (sandi baru + draf, disimpan di SANDI)."""
    oleh = str(payload.get('oleh') or '').strip()[:40]
    srv = next((s for s in _daftar_server() if s['host'] == payload.get('server')), None)
    akun, aksi_ = str(payload.get('akun') or '').strip().lower(), payload.get('aksi')
    if not oleh or not srv:
        return {'error': 'invalid_oleh' if not oleh else 'server_tidak_dikenal'}, 400
    if aksi_ not in ('tahan', 'lepas', 'ganti_sandi'):
        return {'error': 'aksi_tidak_dikenal'}, 400
    key = _ssh_key_file()
    if not key:
        return {'error': 'kunci_ssh_installer_tidak_ada'}, 500
    kini = int(time.time())
    if aksi_ == 'ganti_sandi':
        h, sandi, kini = _ganti_sandi(srv, key, akun, oleh)
        if not h.get('ok'):
            return {'error': h.get('error') or 'gagal', 'pesan': h.get('pesan')}, 500
        if any(x['akun'] == akun for x in (_akun_cache.get(srv['host']) or (0, {}))[1].get('tahan', [])):
            _agen(srv, key, {'aksi': 'lepas_akun', 'akun': akun}, 120)
        _akun_cache.pop(srv['host'], None)
        _bangun.set()
        return {'ok': True, 'akun': akun, 'sandi': sandi, 'draf': draf_klien(akun, sandi, kini)}, 200
    h = _agen(srv, key, {'aksi': 'tahan_akun' if aksi_ == 'tahan' else 'lepas_akun', 'akun': akun,
                         'alasan': f'manual oleh {oleh}'}, 120)
    _catat({'id': uuid.uuid4().hex[:12], 't': kini, 'oleh': oleh, 'server': srv['name'], 'host': srv['host'], 'kat': 'retas',
            'aksi': 'tahan_akun' if aksi_ == 'tahan' else 'lepas_akun', 'target': akun, 'ok': bool(h.get('ok')),
            'jumlah': h.get('jumlah'), 'error': h.get('error')})
    _akun_cache.pop(srv['host'], None)
    _bangun.set()
    return ({'ok': True, 'hasil': h}, 200) if h.get('ok') else ({'error': h.get('error') or 'gagal'}, 500)


def _ganti_sandi(srv, key, akun, oleh):
    """Sandi baru lewat agen (API DA, kuota & limit tetap) → disimpan di SANDI + riwayat. → (hasil agen, sandi, waktu)."""
    kini, sandi = int(time.time()), buat_sandi()
    h = _agen(srv, key, {'aksi': 'ganti_sandi', 'akun': akun, 'sandi': sandi}, 120)
    baris = {'t': kini, 'server': srv['name'], 'host': srv['host'], 'akun': akun, 'oleh': oleh, 'ok': bool(h.get('ok')),
             'error': h.get('error'), 'pesan': h.get('pesan'), 'cadangan': h.get('cadangan'), 'kuota_mb': h.get('kuota_mb'), 'limit': h.get('limit')}
    if h.get('ok') or h.get('error') == 'hash_tidak_cocok':  # DA sudah menerima: sandi wajib tersimpan apa pun hasil cek
        _simpan_sandi({**baris, 'sandi': sandi})
    _catat({'id': uuid.uuid4().hex[:12], **{k: v for k, v in baris.items() if k != 'cadangan'}, 'kat': 'retas',
            'aksi': 'ganti_sandi', 'target': akun, 'cadangan': h.get('cadangan')})
    return h, sandi, kini


def _simpan_sandi(baris):
    DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(SANDI, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with _kunci, os.fdopen(fd, 'a') as f:
        f.write(json.dumps(baris, ensure_ascii=False, separators=(',', ':')) + '\n')


def riwayat_sandi(batas=200):
    """Sandi akun email yang pernah diganti (terbaru dulu) + draf pesan klien; hanya untuk GET berotorisasi."""
    try:
        baris = SANDI.read_text().splitlines()[-batas:]
    except OSError:
        return {'sandi': []}
    hasil = []
    for b in reversed(baris):
        try:
            x = json.loads(b)
        except ValueError:
            continue
        hasil.append({**x, 'draf': draf_klien(x['akun'], x['sandi'], x['t']) if x.get('sandi') else None})
    return {'sandi': hasil}


# ---------- IP Karantina Spam ----------
_karantina = {'t': 0, 'status': None, 'ubah': False}


def _kunci_karantina(kunci):
    """alamat@domain | *@domain | domain → kunci daftar exim, atau None bila tidak sah."""
    import re
    k = str(kunci or '').strip().lower()
    if '@' not in k:
        k = '*@' + k
    return k if re.match(r'^(\*|[a-z0-9._+-]+)@[a-z0-9.-]+\.[a-z]{2,}$', k) else None


def karantina_tambah(srv, kunci, alasan, t=None, oleh='otomatis'):
    """Masukkan/perpanjang pengirim ke karantina server `srv` (30 hari dihitung dari `t` = kejadian terakhir)."""
    ip, k = IP_KARANTINA.get(srv['name'].lower()), _kunci_karantina(kunci)
    if not ip or not k or k in setelan_akun()['kecuali']:
        return False
    t = int(t or time.time())
    with _kunci:
        data = _baca_json(KARANTINA, {})
        lama = data.get(k)
        if lama and lama['terakhir'] >= t and lama['server'] == srv['name']:
            return False
        data[k] = {'server': srv['name'], 'ip': ip, 'alasan': str(alasan)[:150], 'sejak': (lama or {}).get('sejak') or t,
                   'terakhir': max(t, (lama or {}).get('terakhir') or 0), 'oleh': oleh}
        _tulis_json(KARANTINA, data)
        _karantina['ubah'] = True
    if not lama:
        _catat({'id': uuid.uuid4().hex[:12], 't': int(time.time()), 'oleh': oleh, 'server': srv['name'], 'host': srv['host'],
                'kat': 'spam', 'aksi': 'karantina_masuk', 'target': k, 'ok': True, 'alasan': str(alasan)[:150],
                'dampak': f"email keluar lewat IP karantina {ip} selama {KARANTINA_HARI} hari sejak kejadian terakhir"})
    return True


def karantina_sinkron(key, paksa=False):
    """Tiap AKUN_TTL (atau sesudah ada perubahan): buang entri kedaluwarsa, baca status IP karantina tiap server, tulis daftar
    exim tiap server: entri server X → IP X bila PTR-nya cocok balik, kalau belum → jalur CADANGAN_KARANTINA (bila PTR-nya cocok)."""
    kini = int(time.time())
    if not (paksa or _karantina['ubah'] or kini - _karantina['t'] >= AKUN_TTL):
        return
    srvs = {}
    for n in IP_KARANTINA:
        s = next((x for x in _daftar_server() if x['name'].lower() == n), None)
        if s:
            srvs[n] = s
    if not srvs:
        return
    with _kunci:
        data = _baca_json(KARANTINA, {})
        habis = [k for k, v in data.items() if v['terakhir'] + KARANTINA_HARI * 86400 < kini]
        for k in habis:
            data.pop(k)
        if habis:
            _tulis_json(KARANTINA, data)
        _karantina['ubah'] = False
    for k in habis:
        _catat({'id': uuid.uuid4().hex[:12], 't': kini, 'oleh': 'otomatis', 'server': data.get(k, {}).get('server', '-'), 'host': '-',
                'kat': 'spam', 'aksi': 'karantina_keluar', 'target': k, 'ok': True, 'alasan': f'{KARANTINA_HARI} hari tanpa kejadian baru'})
    ips = {n: [IP_KARANTINA[n]] + [ip for g, ip in CADANGAN_KARANTINA.values() if g == n] for n in srvs}
    st = {n: _agen(srvs[n], key, {'aksi': 'karantina', 'ips': ips[n]}, 120) for n in srvs}
    cocok = lambda n, ip: bool((((st.get(n) or {}).get('ip') or {}).get(ip) or {}).get('cocok'))
    isi = {n: [] for n in srvs}
    for k, v in data.items():
        n = v['server'].lower()
        if n in srvs and cocok(n, IP_KARANTINA[n]):
            isi[n].append([k, IP_KARANTINA[n]])
        elif n in CADANGAN_KARANTINA and CADANGAN_KARANTINA[n][0] in srvs and cocok(*CADANGAN_KARANTINA[n]):
            isi[CADANGAN_KARANTINA[n][0]].append([k, CADANGAN_KARANTINA[n][1]])
    for n in srvs:
        if st[n].get('ok') and sorted(isi[n]) != sorted(st[n].get('isi') or []):
            st2 = _agen(srvs[n], key, {'aksi': 'karantina', 'ips': ips[n], 'isi': isi[n]}, 120)
            if st2.get('ok'):
                st[n] = st2
            else:
                print(f"pantau karantina tulis {n}: {st2.get('error')} {st2.get('pesan') or ''}")
    lama = _karantina['status'] or {}
    _karantina.update(t=kini, status={n: (st[n] if st[n].get('ok') else {**(lama.get(n) or {}), 'error': st[n].get('error')})
                                      for n in srvs})


def karantina_kartu():
    """Data kartu "IP karantina spam": per server IP, PTR, blacklist, kiriman 24 jam, daftar akun (+ jalur cadangan bila dipakai)."""
    semua = _karantina['status'] or {}
    data = _baca_json(KARANTINA, {})
    hasil = []
    for nama, ip in IP_KARANTINA.items():
        srv = next((x for x in _daftar_server() if x['name'].lower() == nama), None)
        if not srv:
            continue
        st = semua.get(nama) or {}
        g, ip_c = CADANGAN_KARANTINA.get(nama, (None, None))
        st_c = semua.get(g) or {}
        i = (st.get('ip') or {}).get(ip) or {}
        terpasang = {k for k, x in st.get('isi') or [] if x == ip} | {k for k, x in st_c.get('isi') or [] if x == ip_c}
        akun = sorted(({'kunci': k, **v, 'ip': ip, 'keluar': v['terakhir'] + KARANTINA_HARI * 86400, 'aktif': k in terpasang}
                       for k, v in data.items() if v['server'] == srv['name']), key=lambda a: -a['terakhir'])
        kunci_akun = {a['kunci'] for a in akun}
        pengirim = {**(st_c.get('pengirim') or {}), **(st.get('pengirim') or {})} if ip_c else st.get('pengirim') or {}
        kirim = dict((st.get('kirim') or {}).get('remote_smtp_karantina') or {'terkirim': 0, 'gagal': 0, 'tunda': 0})
        for j, n in ((st_c.get('kirim') or {}).get('remote_smtp_karantina_relay') or {}).items() if ip_c else ():
            kirim[j] = kirim.get(j, 0) + n
        hasil.append({'server': srv['name'], 'host': srv['host'], 'ip': ip, 'ptr': i.get('ptr'), 'ptr_harus': PTR_KARANTINA[ip],
                      'ptr_cocok': bool(i.get('cocok')), 'blacklist': i.get('blacklist') or [], 'tak_bisa_cek': i.get('tak_bisa_cek') or [],
                      'cadangan': ip_c if ip_c and not i.get('cocok') and ((st_c.get('ip') or {}).get(ip_c) or {}).get('cocok') else None,
                      'error': st.get('error'), 'kirim': kirim,
                      'pengirim': {k: n for k, n in pengirim.items() if k in kunci_akun or ('*@' + k.split('@')[-1]) in kunci_akun},
                      'akun': akun})
    return {'t': _karantina['t'], 'hari': KARANTINA_HARI, 'error': next((x['error'] for x in hasil if x['error']), None), 'server': hasil}


def karantina_aksi(payload):
    """Tombol kartu: tambah | lepas {server(host), kunci, oleh}."""
    oleh = str(payload.get('oleh') or '').strip()[:40]
    srv = next((s for s in _daftar_server() if s['host'] == payload.get('server')), None)
    k, aksi_ = _kunci_karantina(payload.get('kunci')), payload.get('aksi')
    if not oleh:
        return {'error': 'invalid_oleh'}, 400
    if not srv or srv['name'].lower() not in IP_KARANTINA:
        return {'error': 'server_tidak_dikenal'}, 400
    if not k:
        return {'error': 'kunci_tidak_sah', 'pesan': 'Isi alamat email (nama@domain) atau domain.'}, 400
    if aksi_ == 'tambah':
        karantina_tambah(srv, k, f'manual oleh {oleh}', oleh=oleh)
    elif aksi_ == 'lepas':
        with _kunci:
            data = _baca_json(KARANTINA, {})
            ada = data.pop(k, None)
            _tulis_json(KARANTINA, data)
        if not ada:
            return {'error': 'tidak_ada'}, 404
        _catat({'id': uuid.uuid4().hex[:12], 't': int(time.time()), 'oleh': oleh, 'server': srv['name'], 'host': srv['host'],
                'kat': 'spam', 'aksi': 'karantina_keluar', 'target': k, 'ok': True, 'alasan': f'manual oleh {oleh}'})
    else:
        return {'error': 'aksi_tidak_dikenal'}, 400
    key = _ssh_key_file()
    if key:
        karantina_sinkron(key, paksa=True)
    return {'ok': True, 'kunci': k}, 200


# ---------- Tinjauan "Email ditolak filter" ----------
def tolak_tinjau_aksi(payload):
    """Tombol baris tab Email ditolak: {server(host), kunci 't|dari|rcpt', nilai spam|salah|batal, oleh, dari, ke, subjek}.
    salah = salah blokir → kabar ke grup Notif support (perlu daftar putih). Hanya menandai; filter tidak diubah."""
    oleh = str(payload.get('oleh') or '').strip()[:40]
    srv = next((s for s in _daftar_server() if s['host'] == payload.get('server')), None)
    kunci, nilai = str(payload.get('kunci') or ''), payload.get('nilai')
    if not oleh:
        return {'error': 'invalid_oleh'}, 400
    if not srv:
        return {'error': 'server_tidak_dikenal'}, 400
    if not re.fullmatch(r'\d{9,11}\|[^|\n]{0,254}\|[^|\n]{0,254}', kunci):
        return {'error': 'kunci_tidak_sah'}, 400
    if nilai not in ('spam', 'salah', 'batal'):
        return {'error': 'nilai_tidak_dikenal'}, 400
    k, kini = f"{srv['host']}|{kunci}", int(time.time())
    with _kunci:
        data = _baca_json(TOLAK_TINJAU, {})
        data = {a: b for a, b in data.items() if b.get('t', 0) > kini - TOLAK_TINJAU_HARI * 86400}
        if nilai == 'batal':
            data.pop(k, None)
        else:
            # subjek dipakai ServerPantau.vue: email baru berdomain pengirim + subjek sama ikut dianggap sudah dicek
            data[k] = {'v': nilai, 'oleh': oleh, 't': kini, 'subjek': str(payload.get('subjek') or '')[:200]}
        _tulis_json(TOLAK_TINJAU, data)
    if nilai == 'salah':
        teks = lambda f, n=200: html.escape(str(payload.get(f) or '')[:n])
        _kirim_support(f"⚠️ <b>Email asli ditolak filter spam</b> · {html.escape(srv['name'])}\n"
                       f"Dari: <code>{teks('dari')}</code>\nUntuk: <code>{teks('ke')}</code>\nSubjek: {teks('subjek')}\n"
                       f"Ditandai salah blokir oleh {html.escape(oleh)} → pengirim perlu dimasukkan daftar putih.\n"
                       f"https://dash.velocity.ai.id/server/pantau?server={srv['host']}&amp;surel=ditolak")
    return {'ok': True, 'kunci': k, 'nilai': nilai}, 200
