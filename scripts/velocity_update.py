#!/usr/bin/env python3
"""Velocity Update — jurnal perubahan perusahaan + kondisi terbarunya.

Data: /var/lib/velocity/velocity-update/data.json. Dipakai server_stats.py (/api/velocity-update)
dan sebagai perintah:

  velocity_update.py daftar                      ringkasan semua update
  velocity_update.py tambah --judul .. --mulai YYYY-MM-DD [--divisi ..] [--jurnal ..] [--pantau ..] [--sumber a,b] [--oleh ..]
  velocity_update.py kondisi <id> "isi" [--oleh ..] [--status ..]
  velocity_update.py pantau [--id u-00N] [--sumber webmaster]   hitung metrik otomatis (timer harian; webmaster 4x sehari)
  velocity_update.py nilai [--oleh ..]           Claude menilai semua update yang berjalan (timer mingguan)
  velocity_update.py sandi < berkas              ganti sandi halaman (dibaca dari stdin; semua sesi lama keluar)

Sumber metrik otomatis (kunci `sumber` per update):
  kasus_support   kasus WA Support (/var/lib/velocity/kasus-support/data.db): kasus/hari, balasan pertama, status
  ai:<Divisi>     pemakaian Claude Code per orang di divisi itu (brain/token.json); ai:semua = semua divisi
  installer_wp    hasil run installer WordPress (/api/installer)
  laravel         project Aplikasi Custom (/api/laravel)
  crm_konsep      order web konsep di CRM (laporan konsep_detail)
  omzet           omzet perusahaan per kategori (CRM Laporan → Rincian Transaksi), bulan berjalan vs tanggal sama
  kasus_tim       penanganan kasus di menu Kasus Support CRM: penangan, catatan, handover, lama selesai
  kasus_ai        kasus Support per orang (penangan + jurnal CRM) dan kasus yang dikerjakan pakai Claude Code
                  (sesi Claude orang itu menyebut domain/nomor HP kasus): menit jurnal pakai AI vs tanpa AI per jenis
  webmaster       tiap webmaster sedang mengerjakan apa: CRM + installer WP/Laravel + sesi Claude (timer 09.00, 13.00, 17.00, 21.30)
  konsep_wm       aplikasi custom/konsep: installer Laravel → order CRM (project_list) → webmaster, disambung per domain
  kasus_harian    laporan kasus Support kemarin per kasus (nomor WA, lama selesai, menit kerja tim, perkiraan menit Claude),
                  urut dari lama selesai terlama; pantau harian menulisnya juga sebagai kondisi
  wa3_jalur       lead wa3 dua jalur (u-011): utama (robot oper ke CS di wa1) vs bidang (AI penuh di wa3) vs 30 hari sebelumnya:
                  lead, membalas, transfer, konversi, nominal, lama chat→bayar (perekam WA wa3 + wa1)
  am_followup     Data AM: follow up yang dimulai AM di wa-am per jenis (perekam WA) vs deal Lead AM CRM, harian/mingguan/bulanan
  konsep_hosting  chat konsep yang diberi harga sejak @tanggal: ditawari hosting lebih besar (>250 MB) atau tidak (u-025)
  wa3_aicoid      lead iklan AI.co.id (jasa AI automation, dilayani AI penuh di wa3): lead, balasan AI pertama, membalas,
                  rekening, transfer, AI bertanya ke tim, per lead dengan kebutuhan klien (pakai @tanggal mulai iklan)
  ai_orang:<Nama> pemakaian Claude satu orang per hari, dibanding median divisinya
  installer_paket hasil installer per kelompok paket (E, F, biasa lain, custom) + perbaikan installer di repo
  bahasa:<akun>   bahasa tim ke klien di kanal WA itu (perekam rekam.velocitygrafis.com) + penilaian Claude mingguan
  harga_domain:<tld>:<lama>:<baru>  kenaikan harga domain (mis. harga_domain:com:206000:266000): klien yang sudah
                  dikirimi pengingat/rincian biaya sudah diinfo CS/AM atau belum, dan penawaran yang masih harga lama
Akhiran @YYYY-MM-DD pada sumber = tanggal pembanding sendiri (mis. ai_orang:Agung@2026-09-29 sejak meeting),
bukan tanggal mulai update.
"""
import argparse
import fcntl
import collections
import hashlib
import hmac
import secrets
import json
import os
import re
import sqlite3
import statistics
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

DIR = Path(os.environ.get('VU_DIR', '/var/lib/velocity/velocity-update'))
DATA = DIR / 'data.json'
KUNCI = DIR / '.kunci'
CACHE_CRM = DIR / 'crm-konsep.json'
LOG_NILAI = DIR / 'nilai.log'
KASUS_DB = Path('/var/lib/velocity/kasus-support/data.db')
TOKEN_JSON = Path('/usr/share/nginx/html/brain/token.json')
API_SH = '/root/newvdnet-read/api.sh'
AI_USAGE = Path('/var/lib/velocity/ai/usage.jsonl')
CLAUDE = '/root/.local/bin/claude'
SANDI = Path('/etc/velocity/secrets/velocity-update.json')   # hash sandi halaman + kunci tanda tangan sesi
SESI_DETIK = 30 * 86400

STATUS = ('berjalan', 'bagus', 'perlu_perhatian', 'selesai', 'dihentikan')
SUMBER_TETAP = ('kasus_support', 'installer_wp', 'laravel', 'crm_konsep', 'konsep_wm', 'omzet', 'webmaster', 'kasus_tim', 'kasus_ai',
                'kasus_harian', 'wa3_jalur', 'wa3_aicoid', 'konsep_hosting', 'am_followup', 'konsep_token', 'konsep_order', 'notif_klien', 'kasus_meeting', 'efisiensi_langganan', 'konsep_halaman', 'order_legalitas', 'ppj_notif')
SUMBER_RE = re.compile(r'^(kasus_support|installer_wp|installer_paket|laravel|crm_konsep|konsep_wm|omzet|webmaster|kasus_tim|kasus_ai|kasus_harian|kasus_meeting|efisiensi_langganan|konsep_halaman|order_legalitas|ppj_notif|wa3_jalur|wa3_aicoid|konsep_hosting|am_followup|konsep_token|konsep_order|notif_klien|ai:[A-Za-z ]{1,30}'
                       r'|manual:[a-z0-9-]{1,40}|ai_orang:[A-Za-z .]{1,40}|bahasa:[a-z0-9-]{2,40}|harga_domain:[a-z.]{2,12}:\d{4,8}:\d{4,8})(@\d{4}-\d{2}-\d{2})?$')
REKAM_ENV = Path('/etc/velocity/secrets/pengawas-wa.env')     # REKAM_URL & REKAM_KUNCI (dipinjam dari pengawas-wa)
REPO = Path('/opt/velocity-wp-install-automation')
UA_BROWSER = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'
TANGGAL_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
RIWAYAT_MAKS = 180          # cuplikan metrik per sumber (±6 bulan harian)
JENDELA = 14                # hari pembanding sebelum / sesudah


def sekarang():
    return datetime.now().astimezone().isoformat(timespec='seconds')


@contextmanager
def terkunci():
    DIR.mkdir(parents=True, exist_ok=True)
    with open(KUNCI, 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def muat():
    try:
        d = json.loads(DATA.read_text())
    except (OSError, ValueError):
        d = {}
    d.setdefault('update', [])
    return d


def simpan(d):
    sementara = DATA.with_suffix('.tmp')
    sementara.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    os.replace(sementara, DATA)


def id_baru(d, awalan, daftar):
    n = max([int(x['id'].rsplit('-', 1)[1]) for x in daftar if x.get('id', '').startswith(awalan)] or [0]) + 1
    return f'{awalan}{n:03d}'


def cari(d, uid):
    return next((u for u in d['update'] if u['id'] == uid), None)


# ---------- validasi & ubah (dipakai API dan CLI) ----------

def _teks(v, maks):
    return str(v or '').strip()[:maks]


def bersihkan_update(body):
    u = {
        'judul': _teks(body.get('judul'), 140),
        'jurnal': _teks(body.get('jurnal'), 4000),
        'mulai': _teks(body.get('mulai'), 10),
        'divisi': _teks(body.get('divisi'), 60),
        'pantau': _teks(body.get('pantau'), 1000),
        'status': body.get('status') or 'berjalan',
        'sumber': [s for s in (body.get('sumber') or []) if isinstance(s, str) and SUMBER_RE.match(s)][:6],
    }
    if not u['judul']:
        return None, 'judul_kosong'
    if not TANGGAL_RE.match(u['mulai']):
        return None, 'tanggal_tidak_valid'
    if u['status'] not in STATUS:
        return None, 'status_tidak_valid'
    return u, None


def tambah_update(body, oleh='Muh'):
    u, galat = bersihkan_update(body)
    if galat:
        return None, galat
    with terkunci():
        d = muat()
        u.update(id=id_baru(d, 'u-', d['update']), dibuat=sekarang(), diubah=sekarang(), oleh=_teks(oleh, 60) or 'Muh',
                 kondisi=[], metrik={})
        d['update'].append(u)
        simpan(d)
    return u, None


def ubah_update(uid, body):
    u_baru, galat = bersihkan_update(body)
    if galat:
        return None, galat
    with terkunci():
        d = muat()
        u = cari(d, uid)
        if not u:
            return None, 'tidak_ada'
        u.update(u_baru, diubah=sekarang())
        # Metrik sumber yang dilepas ikut dibuang supaya kartu tidak menampilkan angka basi
        u['metrik'] = {k: v for k, v in (u.get('metrik') or {}).items() if k in u['sumber']}
        simpan(d)
    return u, None


TANDA = {'toro': 'dari_toro', 'meeting': 'bahan_meeting'}   # aksi API → kolom kartu


def set_tanda(aksi, uid, nilai):
    """Centang penanda di kartu: "dari Ms Toro" / "bahan meeting" (penanda saja; tidak memicu pantau)."""
    if aksi not in TANDA:
        return 'tidak_ada'
    if not isinstance(nilai, bool):   # bool('false') = True: tolak selain true/false asli
        return 'nilai_tidak_valid'
    with terkunci():
        d = muat()
        u = cari(d, uid)
        if not u:
            return 'tidak_ada'
        u[TANDA[aksi]] = nilai
        simpan(d)
    return None


def set_toro(uid, nilai):
    return set_tanda('toro', uid, nilai)


def _lama(a, b):
    """Selisih b-a ("YYYY-MM-DD HH:MM") jadi teks: "7,1 jam" / "2 hari 14 jam"; "lebih dulu" bila b sebelum a."""
    try:
        det = (datetime.strptime(b, '%Y-%m-%d %H:%M') - datetime.strptime(a, '%Y-%m-%d %H:%M')).total_seconds()
    except ValueError:
        return ''
    h = abs(det) / 3600
    t = f'{h:.1f} jam'.replace('.', ',') if h < 24 else f'{int(h // 24)} hari {round(h % 24)} jam'
    return t + (' (lebih dulu)' if det < 0 else '')


def turunan_tabel(tb):
    """Kolom hitungan otomatis tabel manual: tb["turunan"] = {"kolom": {"jenis": "hari_sama"|"jarak", "dari": i, "ke": j}}.
    hari_sama: "Ya, 7,1 jam" bila dua waktu di tanggal yang sama, selain itu "Tidak, 31,9 jam"; jarak: selisih saja."""
    for k, t in (tb.get('turunan') or {}).items():
        k, i, j = int(k), t['dari'], t['ke']
        for r in tb['baris']:
            r.extend([''] * (len(tb['kolom']) - len(r)))
            if not (r[i] and r[j]):
                r[k] = ''
                continue
            lama = _lama(r[i], r[j])
            r[k] = f"{'Ya' if r[i][:10] == r[j][:10] else 'Tidak'}, {lama}" if t['jenis'] == 'hari_sama' else lama


def _angka_rp(s):
    """Isian tangan → angka rupiah: "Rp1.000.000", "334rb", "1,5 jt"."""
    m = re.search(r'(\d+(?:[.,]\d+)*)\s*(rb|ribu|jt|juta)?', str(s), re.I)
    if not m:
        return 0
    if not m[2]:
        return int(re.sub(r'\D', '', m[1]))
    return round(float(m[1].replace(',', '.')) * (1_000 if m[2].lower().startswith('r') else 1_000_000))


def sorot_hitung(m):
    """Angka sorotan tabel manual yang dihitung dari baris: x["hitung"] = {"tabel": judul, "jenis": "unik"|"rupiah",
    "kolom": n, "bila": {kolom: [nilai]}, "kecuali": {kolom: [nilai]}}. Dipanggil sesudah sel diubah / baris dihapus."""
    for x in m.get('sorot') or []:
        h = x.get('hitung')
        tb = h and next((t for t in m.get('tabel') or [] if t.get('judul') == h['tabel']), None)
        if not tb:
            continue
        baris = [r for r in tb['baris'] if all(r[int(k)] in v for k, v in (h.get('bila') or {}).items())
                 and not any(r[int(k)] in v for k, v in (h.get('kecuali') or {}).items())]
        if h['jenis'] == 'unik':
            x['nilai'] = len({r[h['kolom']] for r in baris if r[h['kolom']]})
        else:
            total = sum(_angka_rp(r[h['kolom']]) for r in baris)
            x['nilai'] = f'Rp{total / 1e6:.1f} jt'.replace('.', ',')


def _acuan(tb, i):
    """Penanda identitas baris, penjaga bila nomor baris bergeser: tb["rid"][i] (id tetap, untuk tabel yang semua
    kolomnya bisa diedit), selain itu sel di kolom yang tak bisa diedit dan bukan hitungan."""
    if 'rid' in tb:
        return [tb['rid'][i]]
    return [c for j, c in enumerate(tb['baris'][i]) if str(j) not in (tb.get('edit') or {}) and str(j) not in (tb.get('turunan') or {})]


def _pasang_rid(m):
    """Tabel yang semua kolomnya bisa diedit (tanpa sel penanda baris) wajib ber-rid; panjang rid disamakan dengan baris
    (Sekretaris bisa menulis ulang berkas tanpa rid atau menambah baris langsung). True bila ada yang diubah."""
    ubah = False
    for tb in m.get('tabel') or []:
        if not isinstance(tb, dict) or not isinstance(tb.get('baris'), list):
            continue
        semua = all(str(j) in (tb.get('edit') or {}) or str(j) in (tb.get('turunan') or {}) for j in range(len(tb.get('kolom') or [None])))
        if 'rid' not in tb and not (semua and tb.get('edit')):
            continue
        rid = [x for x in tb.get('rid') or [] if isinstance(x, str)]
        rid = (rid + [os.urandom(4).hex() for _ in tb['baris']])[:len(tb['baris'])]
        if rid != tb.get('rid'):
            tb['rid'] = rid
            ubah = True
    return ubah


def _ubah_baris(uid, sumber, judul, izin, ubah):
    """Tambah/hapus baris tabel manual bertanda izin ("hapus"/"tambah": true); ditulis ke berkas dan salinan di kartu."""
    if not re.fullmatch(r'manual:[a-z0-9-]{1,40}', str(sumber)):
        return 'sumber_tidak_valid'
    with terkunci():
        d = muat()
        u = cari(d, uid)
        if not u or sumber not in u.get('sumber', []):
            return 'tidak_ada'
        f = MANUAL_DIR / f'{sumber[7:]}.json'
        try:
            m = json.loads(f.read_text())
        except (OSError, ValueError):
            return 'berkas_manual_rusak'
        tb = next((t for t in m.get('tabel') or [] if t.get('judul') == judul), None)
        if tb is None or tb.get(izin) is not True:
            return f'baris_tidak_boleh_di{izin}'
        galat = ubah(m, tb)
        if galat:
            return galat
        sorot_hitung(m)
        tmp = f.with_suffix('.tmp')
        tmp.write_text(json.dumps(m, ensure_ascii=False, indent=1))
        os.replace(tmp, f)
        kartu = (u.get('metrik') or {}).get(sumber)
        if kartu:
            kartu.update({k: m[k] for k in ('tabel', 'sorot') if k in m})
        simpan(d)
    return None


def hapus_baris(uid, sumber, judul, i, acuan, oleh=''):
    """Baris yang dibuang disimpan di berkas ("terhapus")."""
    def ubah(m, tb):
        if type(i) is not int or not 0 <= i < len(tb['baris']) or _acuan(tb, i) != acuan:
            return 'baris_berubah'
        buang = {'tabel': judul, 'baris': tb['baris'].pop(i), 'oleh': _teks(oleh, 60), 'waktu': sekarang()}
        for k in ('detail', 'rid'):
            if i < len(tb.get(k) or []):
                buang[k] = tb[k].pop(i)
        m.setdefault('terhapus', []).append(buang)
    return _ubah_baris(uid, sumber, judul, 'hapus', ubah)


def tambah_baris(uid, sumber, judul):
    """Baris kosong di akhir tabel, diisi sendiri lewat sel."""
    def ubah(m, tb):
        if len(tb['baris']) >= 500:
            return 'tabel_penuh'
        tb['baris'].append([''] * len(tb['kolom']))
        if 'detail' in tb:
            tb['detail'].append('')
        if 'rid' in tb:
            tb['rid'].append(os.urandom(4).hex())
    return _ubah_baris(uid, sumber, judul, 'tambah', ubah)


def isi_sel(uid, sumber, judul, i, j, nilai, acuan=None):
    """Isi satu sel tabel kartu yang boleh diedit (tabel manual dengan "edit": {kolom: jenis}).
    Ditulis ke berkas manual (sumber kebenaran, tahan pantau ulang) dan salinan metrik di kartu."""
    if not re.fullmatch(r'manual:[a-z0-9-]{1,40}', str(sumber)):
        return 'sumber_tidak_valid'
    nilai = _teks(nilai, 1000)
    with terkunci():
        d = muat()
        u = cari(d, uid)
        if not u or sumber not in u.get('sumber', []):
            return 'tidak_ada'
        f = MANUAL_DIR / f'{sumber[7:]}.json'
        try:
            m = json.loads(f.read_text())
        except (OSError, ValueError):
            return 'berkas_manual_rusak'
        salinan = ((u.get('metrik') or {}).get(sumber) or {}).get('tabel') or []
        for daftar in (m.get('tabel') or [], salinan):
            tb = next((t for t in daftar if t.get('judul') == judul), None)
            if tb is None or not isinstance(i, int) or not isinstance(j, int) or not (0 <= i < len(tb['baris'])) \
                    or str(j) not in (tb.get('edit') or {}):
                return 'sel_tidak_boleh_diedit'
            if acuan is not None and _acuan(tb, i) != acuan:
                return 'baris_berubah'
            tb['baris'][i][j] = nilai
            turunan_tabel(tb)
        sorot_hitung(m)
        kartu = (u.get('metrik') or {}).get(sumber)
        if kartu and 'sorot' in m:
            kartu['sorot'] = m['sorot']
        tmp = f.with_suffix('.tmp')
        tmp.write_text(json.dumps(m, ensure_ascii=False, indent=1))
        os.replace(tmp, f)
        simpan(d)
    return None


def hapus_update(uid):
    with terkunci():
        d = muat()
        n = len(d['update'])
        d['update'] = [u for u in d['update'] if u['id'] != uid]
        if len(d['update']) == n:
            return 'tidak_ada'
        simpan(d)
    return None


def tambah_kondisi(uid, isi, oleh='Muh', status=None, waktu=None, jenis='catatan'):
    isi = _teks(isi, 4000)
    if not isi:
        return None, 'isi_kosong'
    if status and status not in STATUS:
        return None, 'status_tidak_valid'
    with terkunci():
        d = muat()
        u = cari(d, uid)
        if not u:
            return None, 'tidak_ada'
        k = {'id': id_baru(d, 'k-', u['kondisi']), 'waktu': waktu or sekarang(), 'oleh': _teks(oleh, 60) or 'Muh',
             'isi': isi, 'jenis': jenis}
        if status and status != u['status']:
            k['status'] = {'dari': u['status'], 'ke': status}
            u['status'] = status
        u['kondisi'].append(k)
        u['kondisi'].sort(key=lambda x: x['waktu'])
        u['diubah'] = sekarang()
        simpan(d)
    return u, None


def hapus_kondisi(uid, kid):
    with terkunci():
        d = muat()
        u = cari(d, uid)
        if not u:
            return None, 'tidak_ada'
        n = len(u['kondisi'])
        u['kondisi'] = [k for k in u['kondisi'] if k['id'] != kid]
        if len(u['kondisi']) == n:
            return None, 'tidak_ada'
        simpan(d)
    return u, None


def status_api():
    d = muat()
    for u in d['update']:   # sesi Senin–Minggu dihitung ulang tiap halaman dibuka (lihat isi_minggu)
        for k, m in (u.get('metrik') or {}).items():
            if k.startswith('manual:') and isinstance(m, dict) and m.get('blok_minggu'):
                isi_minggu(m)
    try:
        nilai = json.loads((DIR / 'nilai.json').read_text())
    except (OSError, ValueError):
        nilai = {}
    return {'update': d['update'], 'pantau_terakhir': d.get('pantau_terakhir'), 'nilai': nilai,
            'status': list(STATUS), 'sumber_tersedia': sumber_tersedia()}


def sumber_tersedia():
    s = [('kasus_support', 'Kasus WA Support'), ('installer_wp', 'Installer WordPress'),
         ('laravel', 'Project Aplikasi Custom'), ('crm_konsep', 'Order web konsep (CRM)'),
         ('konsep_wm', 'Aplikasi custom/konsep: installer → CRM → webmaster'),
         ('omzet', 'Omzet perusahaan (Rincian Transaksi CRM)'),
         ('webmaster', 'Webmaster sedang mengerjakan apa'),
         ('kasus_tim', 'Penanganan kasus Support (CRM)'), ('kasus_ai', 'Kasus Support per orang + dikerjakan pakai Claude'),
         ('wa3_jalur', 'wa3 dua jalur: utama (CS) vs bidang (AI)'),
         ('wa3_aicoid', 'Iklan AI.co.id (jasa AI automation, AI penuh di wa3)'),
         ('konsep_hosting', 'Web konsep: ditawari hosting lebih besar atau tidak'),
         ('am_followup', 'Data AM: follow up per jenis vs deal (wa-am + Lead AM CRM)'),
         ('konsep_token', 'Biaya token cek konsep (dasar harga konsep)'),
         ('konsep_order', 'Order pembuatan: konsep vs non-konsep'),
         ('notif_klien', 'Terminate & email notifikasi klien (Automation new-vd)'),
         ('ai:semua', 'Pemakaian AI semua tim')]
    try:
        for dv in json.loads(TOKEN_JSON.read_text()).get('divisi') or []:
            s.append((f'ai:{dv}', f'Pemakaian AI tim {dv}'))
    except (OSError, ValueError):
        pass
    return [{'kunci': k, 'label': l} for k, l in s]


# ---------- sandi halaman ----------
# Hanya hash PBKDF2 yang disimpan. Sesi = cookie "<kedaluwarsa>.<hmac>" ditandatangani `rahasia`;
# ganti sandi = rahasia baru, jadi semua sesi lama otomatis tidak berlaku.

def _sandi():
    try:
        return json.loads(SANDI.read_text())
    except (OSError, ValueError):
        return None


def atur_sandi(teks):
    teks = teks.strip('\n')
    if len(teks) < 8:
        return 'sandi_terlalu_pendek'
    garam = secrets.token_bytes(16)
    putaran = 300000
    data = {'garam': garam.hex(), 'putaran': putaran, 'rahasia': secrets.token_hex(32),
            'hash': hashlib.pbkdf2_hmac('sha256', teks.encode(), garam, putaran).hex(), 'diubah': sekarang()}
    SANDI.parent.mkdir(parents=True, exist_ok=True)
    sementara = SANDI.with_suffix('.tmp')
    sementara.touch(mode=0o600)
    sementara.write_text(json.dumps(data))
    os.replace(sementara, SANDI)
    return None


def cek_sandi(teks):
    d = _sandi()
    if not d or not isinstance(teks, str):
        return False
    h = hashlib.pbkdf2_hmac('sha256', teks.encode(), bytes.fromhex(d['garam']), d['putaran']).hex()
    return hmac.compare_digest(h, d['hash'])


def buat_sesi():
    d = _sandi()
    habis = str(int(time.time()) + SESI_DETIK)
    return f"{habis}.{hmac.new(d['rahasia'].encode(), habis.encode(), 'sha256').hexdigest()}"


def cek_sesi(token):
    d = _sandi()
    if not d or not token or '.' not in token:
        return False
    habis, tanda = token.split('.', 1)
    benar = hmac.new(d['rahasia'].encode(), habis.encode(), 'sha256').hexdigest()
    return hmac.compare_digest(tanda, benar) and habis.isdigit() and int(habis) > time.time()


# ---------- metrik otomatis ----------

def _tgl(s):
    return date.fromisoformat(s[:10])


def _jendela(mulai):
    """(sebelum_dari, sebelum_sampai, sesudah_dari, sesudah_sampai) — hari penuh, sesudah berakhir kemarin."""
    kemarin = date.today() - timedelta(days=1)
    sesudah_dari = max(mulai, kemarin - timedelta(days=JENDELA - 1))
    return mulai - timedelta(days=JENDELA), mulai - timedelta(days=1), sesudah_dari, kemarin


def _angka(label, sebelum, sesudah, satuan='', arah=None, ket=''):
    return {'label': label, 'sebelum': sebelum, 'sesudah': sesudah, 'satuan': satuan, 'arah': arah, 'ket': ket}


def _hari(a, b):
    return max((b - a).days + 1, 0)


def metrik_kasus_support(mulai):
    if not KASUS_DB.exists():
        return {'galat': 'data kasus support belum ada'}
    c = sqlite3.connect(f'file:{KASUS_DB}?mode=ro', uri=True, timeout=10)
    sb_a, sb_b, ss_a, ss_b = _jendela(mulai)
    baris = c.execute("SELECT akun, nomor, mulai, terakhir, status, pesan_tim, mulai_id FROM kasus "
                      "WHERE pesan_klien > 0 AND substr(mulai,1,10) >= ?", (sb_a.isoformat(),)).fetchall()

    def balasan_pertama(akun, nomor, mulai_id, waktu_mulai):
        r = c.execute("SELECT min(waktu) FROM pesan WHERE akun=? AND chat_nomor=? AND dari_kami=1 AND id>? AND kembar=0",
                      (akun, nomor, mulai_id)).fetchone()[0]
        if not r:
            return None
        return (datetime.fromisoformat(r) - datetime.fromisoformat(waktu_mulai)).total_seconds() / 60

    def ringkas(a, b):
        isi = [x for x in baris if a <= _tgl(x[2]) <= b]
        hari = _hari(a, b)
        # Balasan pertama hanya untuk chat yang masuk di jam kerja (07–21) supaya chat malam tidak merusak median
        bl = [m for x in isi if 7 <= int(x[2][11:13]) < 21
              for m in [balasan_pertama(x[0], x[1], x[6], x[2])] if m is not None and m >= 0]
        return {
            'per_hari': round(len(isi) / hari, 1) if hari else None,
            'total': len(isi),
            'balas_median': round(statistics.median(bl), 1) if bl else None,
            'balas_30': round(100 * sum(m <= 30 for m in bl) / len(bl)) if bl else None,
            'pesan_tim': round(statistics.mean([x[5] for x in isi]), 1) if isi else None,
        }

    sb, ss = ringkas(sb_a, sb_b), ringkas(ss_a, ss_b)
    # Angka menunggu tim diambil dari CRM (status akhir: tanda tim + klien diam 3 hari ikut dihitung), supaya sama
    # dengan menu Kasus Support. Data lokal hanya cadangan bila CRM tidak terjangkau.
    try:
        r = subprocess.run([API_SH, '/api/api/kasus-support?per_page=10'], capture_output=True, text=True, timeout=60)
        rk = json.loads(r.stdout.splitlines()[0])['ringkas']
        menunggu, menunggu_lama, lama_label = rk['per_status']['menunggu_tim'], rk['terlantar'], 'diam ≥3 hari'
    except Exception:  # noqa: BLE001
        menunggu = c.execute("SELECT count(*) FROM kasus WHERE pesan_klien>0 AND status='menunggu_tim'").fetchone()[0]
        menunggu_lama = c.execute("SELECT count(*) FROM kasus WHERE pesan_klien>0 AND status='menunggu_tim' AND terakhir < ?",
                                  ((datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S'),)).fetchone()[0]
        lama_label = '>1 hari (data lokal)'
    hari_ini = c.execute("SELECT count(*) FROM kasus WHERE pesan_klien>0 AND substr(mulai,1,10)=?",
                         (date.today().isoformat(),)).fetchone()[0]
    c.close()
    angka = [
        _angka('Kasus ditangani per hari', sb['per_hari'], ss['per_hari'], 'kasus', None,
               'Naik-turun mengikuti jumlah chat masuk, bukan hanya kecepatan tim'),
        _angka('Balasan pertama tim (median)', sb['balas_median'], ss['balas_median'], 'mnt', 'turun',
               'Chat masuk jam 07–21'),
        _angka('Dibalas ≤30 menit', sb['balas_30'], ss['balas_30'], '%', 'naik'),
        _angka('Pesan tim per kasus', sb['pesan_tim'], ss['pesan_tim'], '', None),
    ]
    ringkasan = (f"{ss['per_hari']} kasus/hari, balasan pertama median {ss['balas_median']} mnt"
                 f" (sebelumnya {sb['balas_median']} mnt). Menunggu tim sekarang: {menunggu}"
                 + (f', {menunggu_lama} di antaranya {lama_label}' if menunggu_lama else '') + ' (menu Kasus Support CRM, 30 hari).')
    return {'judul': 'Kasus WA Support', 'angka': angka, 'ringkas': ringkasan,
            'sorot': [{'label': 'Menunggu tim', 'nilai': menunggu, 'buruk': menunggu_lama > 0},
                      {'label': 'Kasus hari ini', 'nilai': hari_ini}],
            'periode': {'sebelum': [sb_a.isoformat(), sb_b.isoformat()], 'sesudah': [ss_a.isoformat(), ss_b.isoformat()]}}


def metrik_ai(divisi):
    try:
        t = json.loads(TOKEN_JSON.read_text())
    except (OSError, ValueError):
        return {'galat': 'token.json tidak terbaca'}
    hari7 = [(date.today() - timedelta(days=i)).isoformat() for i in range(1, 8)]   # 7 hari penuh terakhir
    orang = []
    for p in t.get('pengguna') or []:
        if not p.get('divisi') or (divisi != 'semua' and p['divisi'] != divisi):
            continue
        per_hari = {}
        sesi = 0
        for s in p.get('sesi') or []:
            pakai = False
            for h, m in (s.get('hari') or {}).items():
                if h in hari7:
                    per_hari[h] = per_hari.get(h, 0) + sum(v[4] for v in m.values())
                    pakai = True
            sesi += pakai
        aktif = len(per_hari)
        orang.append({'nama': p['nama'], 'divisi': p['divisi'], 'hari_aktif': aktif, 'sesi': sesi,
                      'panggilan': sum(per_hari.values()),
                      'per_hari_aktif': round(sum(per_hari.values()) / aktif) if aktif else 0})
    if not orang:
        return {'galat': f'tidak ada anggota divisi {divisi} di data token'}
    med = statistics.median([o['panggilan'] for o in orang])
    for o in orang:
        o['minim'] = o['hari_aktif'] <= 2 or (med > 0 and o['panggilan'] < 0.35 * med)
    orang.sort(key=lambda o: -o['panggilan'])
    minim = [o['nama'] for o in orang if o['minim']]
    judul = 'Pemakaian AI ' + ('semua tim' if divisi == 'semua' else f'tim {divisi}')
    ringkasan = (f"7 hari terakhir: {sum(o['hari_aktif'] > 0 for o in orang)}/{len(orang)} orang memakai Claude. "
                 + (f"Pemakaian minim: {', '.join(minim)}." if minim else 'Tidak ada yang tertinggal jauh.'))
    return {'judul': judul, 'orang': orang, 'ringkas': ringkasan,
            'sorot': [{'label': 'Pemakaian minim', 'nilai': len(minim), 'buruk': bool(minim)}],
            'ket': 'Panggilan = jumlah langkah kerja Claude. Minim = aktif ≤2 dari 7 hari atau <35% median divisi.'}


def _get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={'User-Agent': 'velocity-update/1.0'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def metrik_installer_wp(mulai):
    try:
        rows = _get_json('http://127.0.0.1:9121/api/installer')['domains']
    except Exception as e:  # noqa: BLE001 — API lokal mati = metrik dilewati
        return {'galat': f'API installer: {e}'}
    # Installer berubah terus, jadi pembandingnya bergulir: 7 hari terakhir vs 14 hari sebelum itu
    ss_a = date.today() - timedelta(days=6)
    sb_b = ss_a - timedelta(days=1)
    sb_a = sb_b - timedelta(days=13)
    selesai = []
    for r in rows:
        t = ((r.get('lama') or {}).get('terakhir') or {})
        if t.get('selesai') and t.get('mode') == 'apply':
            selesai.append((date.fromtimestamp(t['selesai']), str(t.get('hasil') or ''), t.get('detik') or 0, r))

    def ringkas(a, b):
        isi = [x for x in selesai if a <= x[0] <= b]
        ok = [x for x in isi if x[1].startswith('SUCCESS')]
        minggu = _hari(a, b) / 7
        return {'ok': round(len(ok) / minggu, 1) if minggu else None,
                'gagal': round(len(isi) - len(ok)) if isi else 0,
                'rasio': round(100 * len(ok) / len(isi)) if isi else None,
                'lama': round(statistics.median([x[2] for x in ok]) / 60) if ok else None}

    sb, ss = ringkas(sb_a, sb_b), ringkas(ss_a, date.today())
    per_status = {}
    for r in rows:
        per_status[r.get('status') or '-'] = per_status.get(r.get('status') or '-', 0) + 1
    angka = [_angka('Web selesai otomatis per minggu', sb['ok'], ss['ok'], 'web', 'naik'),
             _angka('Run berhasil', sb['rasio'], ss['rasio'], '%', 'naik'),
             _angka('Lama install (median)', sb['lama'], ss['lama'], 'mnt', 'turun')]
    ringkasan = (f"7 hari terakhir {ss['ok']} web selesai otomatis, berhasil {ss['rasio']}% run "
                 f"(2 minggu sebelumnya {sb['ok']}/minggu). Gagal saat ini: {per_status.get('FAILED', 0)}, "
                 f"dikerjakan webmaster: {per_status.get('dikerjakan webmaster', 0)}.")
    return {'judul': 'Installer WordPress', 'angka': angka, 'ringkas': ringkasan,
            'sorot': [{'label': 'Gagal (perlu dicek)', 'nilai': per_status.get('FAILED', 0), 'buruk': per_status.get('FAILED', 0) > 0},
                      {'label': 'Belum diambil', 'nilai': per_status.get('belum diambil', 0)}],
            'periode': {'sebelum': [sb_a.isoformat(), sb_b.isoformat()], 'sesudah': [ss_a.isoformat(), date.today().isoformat()]},
            'ket': 'Kolom "sebelum" = 14 hari sebelum minggu ini, "sesudah" = 7 hari terakhir.'}


TAHAP_LABEL = {'brief': 'Brief', 'estimasi': 'Estimasi', 'install': 'Install', 'agen': 'Agen', 'review': 'Review', 'selesai': 'Selesai'}


def metrik_laravel(mulai):
    try:
        p = _get_json('http://127.0.0.1:9121/api/laravel')['proyek']
    except Exception as e:  # noqa: BLE001
        return {'galat': f'API laravel: {e}'}
    sb_a, sb_b, ss_a, ss_b = _jendela(mulai)
    ss_b = date.today()

    def dalam(a, b):
        return [x for x in p if a <= date.fromtimestamp(x['dibuat']) <= b]

    sb, ss = dalam(sb_a, sb_b), dalam(ss_a, ss_b)
    per_tahap = {}
    for x in p:
        per_tahap[x['tahap']] = per_tahap.get(x['tahap'], 0) + 1
    per_pm = {}
    for x in ss:
        per_pm[x.get('pm') or '-'] = per_pm.get(x.get('pm') or '-', 0) + 1
    menunggu_review = sum((x.get('review') or {}).get('menunggu', 0) for x in p)
    minggu_sb, minggu_ss = _hari(sb_a, sb_b) / 7, max(_hari(ss_a, ss_b), 1) / 7
    angka = [_angka('Project baru per minggu', round(len(sb) / minggu_sb, 1) if minggu_sb else None,
                    round(len(ss) / minggu_ss, 1), 'project', 'naik'),
             _angka('Sampai tahap Install/Agen/Review', None,
                    sum(per_tahap.get(k, 0) for k in ('install', 'agen', 'review', 'selesai')), 'project', 'naik',
                    'Semua project, kondisi sekarang')]
    ringkasan = (f"{len(ss)} project baru sejak {ss_a.strftime('%d %b')} "
                 f"({', '.join(f'{k} {v}' for k, v in per_pm.items()) or 'belum ada'}). "
                 f"Posisi semua project: " + ', '.join(f"{TAHAP_LABEL.get(k, k)} {v}" for k, v in per_tahap.items())
                 + (f'. Fitur menunggu review webmaster: {menunggu_review}.' if menunggu_review else '.'))
    return {'judul': 'Project Aplikasi Custom', 'angka': angka, 'ringkas': ringkasan,
            'sorot': [{'label': 'Fitur menunggu review', 'nilai': menunggu_review, 'buruk': menunggu_review > 5},
                      {'label': 'Masih di Brief/Estimasi', 'nilai': per_tahap.get('brief', 0) + per_tahap.get('estimasi', 0)}],
            'periode': {'sebelum': [sb_a.isoformat(), sb_b.isoformat()], 'sesudah': [ss_a.isoformat(), ss_b.isoformat()]}}


def _konsep_bulan(bulan):
    """Order web konsep CRM satu bulan. Bulan lampau di-cache permanen, bulan berjalan 6 jam."""
    try:
        cache = json.loads(CACHE_CRM.read_text())
    except (OSError, ValueError):
        cache = {}
    ini = date.today().strftime('%Y-%m')
    c = cache.get(bulan)
    if c and (bulan < ini or time.time() - c['ts'] < 6 * 3600):
        return c['data']
    r = subprocess.run([API_SH, f'/api/api/laporan/rincian_transaksi/konsep_detail?bulan={bulan}'],
                       capture_output=True, text=True, timeout=90)
    data = json.loads(r.stdout).get('data') or []
    cache[bulan] = {'ts': time.time(), 'data': data}
    DIR.mkdir(parents=True, exist_ok=True)
    CACHE_CRM.write_text(json.dumps(cache))
    return data


def metrik_crm_konsep(mulai):
    sb_a = mulai - timedelta(days=60)                       # order konsep jarang: pembanding 60 hari
    kemarin = date.today() - timedelta(days=1)
    bulan, d = set(), sb_a
    while d <= date.today():
        bulan.add(d.strftime('%Y-%m'))
        d += timedelta(days=28)
    bulan.add(date.today().strftime('%Y-%m'))
    try:
        order = [o for b in sorted(bulan) for o in _konsep_bulan(b)]
    except Exception as e:  # noqa: BLE001 — CRM tidak terjangkau
        return {'galat': f'CRM: {str(e)[:200]}'}
    sb = [o for o in order if sb_a <= _tgl(o['tgl_masuk']) < mulai]
    ss = [o for o in order if mulai <= _tgl(o['tgl_masuk']) <= date.today()]
    hsb, hss = _hari(sb_a, mulai - timedelta(days=1)), max(_hari(mulai, kemarin), 1)
    per30 = lambda xs, h: round(len(xs) * 30 / h, 1)  # noqa: E731
    rata = lambda xs: round(statistics.mean([o['biaya'] for o in xs]) / 1e6, 2) if xs else None  # noqa: E731
    angka = [_angka('Order konsep per 30 hari', per30(sb, hsb), per30(ss, hss), 'order', 'naik'),
             _angka('Nominal per 30 hari', round(sum(o['biaya'] for o in sb) * 30 / hsb / 1e6, 1),
                    round(sum(o['biaya'] for o in ss) * 30 / hss / 1e6, 1), 'jt', 'naik'),
             _angka('Rata-rata per order', rata(sb), rata(ss), 'jt', None)]
    ringkasan = (f"{len(ss)} order konsep sejak {mulai.strftime('%d %b')} (Rp{sum(o['biaya'] for o in ss) / 1e6:.1f} jt); "
                 f"laju {per30(ss, hss)} order/30 hari vs {per30(sb, hsb)} sebelumnya.")
    return {'judul': 'Order web konsep (CRM)', 'angka': angka, 'ringkas': ringkasan,
            'daftar': [{'tgl': o['tgl_masuk'], 'nama': o['nama_web'], 'nilai': o['biaya']} for o in ss[-10:]],
            'periode': {'sebelum': [sb_a.isoformat(), (mulai - timedelta(days=1)).isoformat()],
                        'sesudah': [mulai.isoformat(), date.today().isoformat()]},
            'ket': 'Pembanding 60 hari sebelum tanggal mulai; hanya order berjenis "Pembuatan web konsep" di CRM.'}


def _status_wm(wm):
    """Status pengerjaan webmaster, aturannya sama dengan filter status_pengerjaan di ProjectListController."""
    if not wm:
        return 'Belum dikerjakan'
    if wm.get('status_multi') == 'selesai':
        return 'Selesai'
    if not (wm.get('date_selesai') or '').strip():
        return 'Dalam pengerjaan'
    return wm.get('status_project') or 'Menunggu koreksi'


def _domain_kunci(x):
    x = (x or '').strip().lower()
    return x[4:] if x.startswith('www.') else x


def metrik_konsep_wm(mulai):
    """Satu alur aplikasi custom/konsep: analisa di installer Laravel → order "Pembuatan web konsep" di CRM →
    dikerjakan webmaster/agen installer → selesai. Disambung lewat domain (relasi On Progress installer = nama_web CRM)."""
    sb_a = mulai - timedelta(days=60)                       # sama dengan crm_konsep: konsep jarang
    awal = min(sb_a, date.today() - timedelta(days=90))     # yang belum selesai tetap tampil sampai 90 hari
    try:
        r = subprocess.run([API_SH, '/api/api/project_list?jenis=Pembuatan%20web%20konsep'
                            f'&tgl_masuk_start={awal}&tgl_masuk_end={date.today()}&per_page=500'],
                           capture_output=True, text=True, timeout=90)
        proj = json.loads(r.stdout.splitlines()[0])['data']
        # project_list tidak memuat tgl_masuk → diambil dari konsep_detail (id sama)
        bulan, d = set(), awal
        while d <= date.today():
            bulan.add(d.strftime('%Y-%m'))
            d += timedelta(days=28)
        bulan.add(date.today().strftime('%Y-%m'))
        masuk = {o['id']: o for b in sorted(bulan) for o in _konsep_bulan(b)}
    except Exception as e:  # noqa: BLE001 — CRM tidak terjangkau
        return {'galat': f'CRM: {str(e)[:200]}'}
    try:
        inst = _get_json('http://127.0.0.1:9121/api/laravel')['proyek']
    except Exception as e:  # noqa: BLE001 — installer mati: tetap tampilkan sisi CRM
        inst, galat_inst = [], str(e)[:120]
    else:
        galat_inst = None
    per_domain = {}
    for x in inst:
        for k in {_domain_kunci(x.get('domain')), _domain_kunci(x.get('onprogress'))} - {''}:
            per_domain[k] = x

    hari_ini = date.today()

    def info_installer(x):
        fs = x.get('fitur_status') or {}
        return {'slug': x['slug'], 'pm': x.get('pm') or '', 'tahap': TAHAP_LABEL.get(x['tahap'], x['tahap']),
                'fitur': f"{fs.get('ok', 0)}/{x.get('fitur_total') or 0}" if x.get('fitur_total') else '',
                'review': (x.get('review') or {}).get('menunggu', 0)}

    baris, terpakai = [], set()
    for p in proj:
        wm = p.get('wm_project') or {}
        o = masuk.get(p['id']) or {}
        nama = (p.get('webhost') or {}).get('nama_web') or '-'
        mul = (wm.get('date_mulai') or '')[:10] or None
        sel = (wm.get('date_selesai') or '').strip()[:10] or None
        dl = p.get('tgl_deadline')
        x = per_domain.get(_domain_kunci(nama))
        if x:
            terpakai.add(x['slug'])
        baris.append({'id': p['id'], 'sumber': 'keduanya' if x else 'crm', 'tgl': o.get('tgl_masuk'), 'nama': nama,
                      'biaya': o.get('biaya'), 'webmaster': wm.get('webmaster') or '', 'status': _status_wm(wm or None),
                      'mulai': mul, 'selesai_wm': sel, 'deadline': dl, 'telat': bool(dl) and ((sel or hari_ini.isoformat()) > dl),
                      'ket': (p.get('deskripsi') or '').strip()[:120], **(info_installer(x) if x else {})})
    for x in inst:
        if x['slug'] in terpakai:
            continue
        baris.append({'id': x['slug'], 'sumber': 'installer', 'tgl': date.fromtimestamp(x['dibuat']).isoformat(),
                      'nama': x.get('judul') or x['slug'], 'webmaster': '', 'status': 'Belum ada order CRM',
                      'mulai': None, 'selesai_wm': None, 'deadline': None, 'telat': False,
                      'ket': f"{x['slug']} · {x.get('klien') or ''}".strip(' ·'), **info_installer(x)})

    crm = [x for x in baris if x['sumber'] != 'installer']

    def dalam(xs, a, b):
        return [x for x in xs if x['tgl'] and a <= _tgl(x['tgl']) <= b]

    def selisih(a, b):
        return (_tgl(b) - _tgl(a)).days

    def ringkas(xs, a, b):
        hari = _hari(a, b)
        tunggu = [selisih(x['tgl'], x['mulai']) for x in xs if x['mulai']]
        lama = [selisih(x['mulai'], x['selesai_wm']) for x in xs if x['mulai'] and x['selesai_wm']]
        jadi = [x for x in xs if x['selesai_wm']]
        return {'per30': round(len(xs) * 30 / hari, 1) if hari else None,
                'tunggu': statistics.median(tunggu) if tunggu else None,
                'lama': statistics.median(lama) if lama else None,
                'tepat': round(100 * sum(not x['telat'] for x in jadi) / len(jadi)) if jadi else None}

    kemarin = hari_ini - timedelta(days=1)
    sb, ss = dalam(crm, sb_a, mulai - timedelta(days=1)), dalam(crm, mulai, hari_ini)
    a, b = ringkas(sb, sb_a, mulai - timedelta(days=1)), ringkas(ss, mulai, max(kemarin, mulai))
    angka = [_angka('Order konsep per 30 hari', a['per30'], b['per30'], 'order', 'naik'),
             _angka('Masuk → mulai dikerjakan (median)', a['tunggu'], b['tunggu'], 'hari', 'turun'),
             _angka('Lama pengerjaan webmaster (median)', a['lama'], b['lama'], 'hari', 'turun',
                    'Dari mulai dikerjakan sampai webmaster mengisi tanggal selesai'),
             _angka('Selesai webmaster ≤ deadline', a['tepat'], b['tepat'], '%', 'naik')]

    # Daftar: sejak tanggal mulai + yang lebih lama tapi belum Selesai (CRM ≤90 hari; installer semua yang belum selesai)
    tampil = [x for x in baris if (x['tgl'] and _tgl(x['tgl']) >= mulai)
              or (x['status'] != 'Selesai' and x['sumber'] != 'installer')
              or (x['sumber'] == 'installer' and x['tahap'] != 'Selesai')]
    tampil.sort(key=lambda x: x['tgl'] or '9999', reverse=True)
    hitung = lambda st: sum(x['status'] == st for x in ss)  # noqa: E731
    belum = [x for x in tampil if x['status'] == 'Belum dikerjakan']
    telat = [x for x in tampil if x['telat'] and x['status'] != 'Selesai' and not x['selesai_wm']]
    sudah = sum(1 for x in ss if x['selesai_wm'])
    analisa = [x for x in tampil if x['sumber'] == 'installer']
    per_tahap = {}
    for x in analisa:
        per_tahap[x['tahap']] = per_tahap.get(x['tahap'], 0) + 1
    tanpa_inst = [x for x in ss if x['sumber'] == 'crm']
    sambung = [x['nama'] for x in tampil if x['sumber'] == 'keduanya']
    ringkasan = (f"{len(ss)} order konsep masuk CRM sejak {mulai.day} {BULAN_ID[mulai.month - 1]}: {sudah} sudah dikerjakan webmaster "
                 f"(selesai {hitung('Selesai')}, menunggu koreksi {sum(x['status'] not in ('Selesai', 'Dalam pengerjaan', 'Belum dikerjakan') for x in ss)}), "
                 f"{hitung('Dalam pengerjaan')} dalam pengerjaan, {hitung('Belum dikerjakan')} belum dikerjakan"
                 + (f"; {len(telat)} lewat deadline dan belum selesai" if telat else '') + '. '
                 + f"Installer Aplikasi Custom: {len(analisa)} project belum ada order CRM ("
                 + (', '.join(f'{k} {v}' for k, v in per_tahap.items()) or '-') + ')'
                 + (f"; tersambung ke order: {', '.join(sambung)}" if sambung else '; belum ada yang tersambung ke order')
                 + f". {len(tanpa_inst)} order konsep dikerjakan di luar installer."
                 + (f' (Installer tidak terbaca: {galat_inst})' if galat_inst else ''))
    return {'judul': 'Aplikasi custom / konsep: installer → CRM → webmaster', 'angka': angka, 'ringkas': ringkasan,
            'sorot': [{'label': 'Belum dikerjakan', 'nilai': len(belum),
                       'buruk': any(x['tgl'] and (hari_ini - _tgl(x['tgl'])).days >= 2 for x in belum)},
                      {'label': 'Lewat deadline, belum selesai', 'nilai': len(telat), 'buruk': bool(telat)},
                      {'label': 'Analisa installer, belum order', 'nilai': len(analisa)},
                      {'label': 'Order di luar installer', 'nilai': len(tanpa_inst)}],
            'konsep': tampil[:60],
            'periode': {'sebelum': [sb_a.isoformat(), (mulai - timedelta(days=1)).isoformat()],
                        'sesudah': [mulai.isoformat(), hari_ini.isoformat()]},
            'ket': 'Gabungan Project List CRM (jenis "Pembuatan web konsep") dan Installer Laravel (/installer/laravel). '
                   'Disambung lewat domain: relasi On Progress di installer = nama web di CRM. Status CRM sama dengan kolom '
                   'Status Pengerjaan Project List (tanggal selesai webmaster terisi = sudah dikerjakan). Project installer '
                   'tanpa pasangan di CRM = "Belum ada order CRM" (masih analisa/estimasi, atau order belum diinput). '
                   'Telat = tanggal selesai webmaster (atau hari ini) melewati deadline. Angka sebelum/sesudah hanya order CRM, '
                   'pembanding 60 hari sebelum tanggal mulai.'}

# ---------- omzet perusahaan (CRM Laporan → Rincian Transaksi) ----------

CACHE_OMZET = DIR / 'crm-omzet.json'
BULAN_ID = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des']
# Kategori kotor = tabel Rincian Transaksi (nominal). "Lainnya" = tabel Omzet (semua jenis) dikurangi semuanya
# (email, google maps, apk, AM, dst.).
KATEGORI_OMZET = [('pembuatan', 'Pembuatan'), ('perpanjangan', 'Perpanjangan'), ('tambah_space', 'Tambah Space'),
                  ('jasa_update_web', 'Jasa Update Web'), ('lain_lain', 'Lain - lain'),
                  ('iklan', 'Iklan + Deposit Google (Semua HP)'), ('jasa_iklan', 'Jasa update iklan google')]
LABEL_OMZET = {'pembuatan': 'Pembuatan', 'perpanjangan': 'Perpanjangan', 'tambah_space': 'Tambah space',
               'jasa_update_web': 'Jasa update web', 'lain_lain': 'Lain-lain', 'iklan': 'Iklan + deposit Google',
               'jasa_iklan': 'Jasa update iklan', 'lainnya': 'Jenis lain (email, maps, apk, …)'}


def _bulan_label(k):
    return f"{BULAN_ID[int(k[5:7]) - 1]} {k[2:4]}"


def _crm_cache(kunci, jalur, ttl):
    try:
        cache = json.loads(CACHE_OMZET.read_text())
    except (OSError, ValueError):
        cache = {}
    c = cache.get(kunci)
    if c and time.time() - c['ts'] < ttl:
        return c['data']
    r = subprocess.run([API_SH, jalur], capture_output=True, text=True, timeout=180)
    data = json.loads(r.stdout.splitlines()[0])
    cache = {k: v for k, v in cache.items() if time.time() - v['ts'] < 7 * 86400}
    cache[kunci] = {'ts': time.time(), 'data': data}
    DIR.mkdir(parents=True, exist_ok=True)
    CACHE_OMZET.write_text(json.dumps(cache))
    return data


def _omzet_per_bulan(d):
    """{YYYY-MM: {kategori: nominal kotor, 'kotor': total, 'bersih': Omzet ringkasan CRM, 'order_buat', 'iklan_buat'}}"""
    tab = {t['name']: {r['key']: r for r in t['rows']} for t in d['tables']}
    hasil = {}
    for b in [m['key'] for m in d['months']]:
        x = {k: int((tab.get(nama, {}).get(b) or {}).get('nominal') or 0) for k, nama in KATEGORI_OMZET}
        semua = int(((tab.get('Omzet') or tab.get('Omset') or {}).get(b) or {}).get('nominal') or 0)   # tabel per tanggal: "Omset"
        x['lainnya'] = max(semua - sum(x.values()), 0)
        x['kotor'] = semua
        rb = next((r for r in d['summary']['rows'] if r['key'] == b), {})
        x['bersih'] = int(rb.get('omzet') or 0)
        pb = tab.get('Pembuatan', {}).get(b) or {}
        x['order_buat'] = int(pb.get('jumlah_web') or 0)
        x['iklan_buat'] = int(pb.get('biaya_iklan') or 0)
        x['laba_buat'] = int(pb.get('net_profit') or 0)
        x['web_perpanjang'] = int((tab.get('Perpanjangan', {}).get(b) or {}).get('jumlah_web') or 0)
        hasil[b] = x
    return hasil


def metrik_omzet(mulai):
    hari_ini = date.today()
    ini = hari_ini.strftime('%Y-%m')
    awal = date(hari_ini.year - 2, hari_ini.month, 1)
    try:
        d = _crm_cache(f'bulanan:{awal}', f'/api/api/laporan/rincian_transaksi?dari={awal}&sampai={hari_ini}', 6 * 3600)
        bulan = _omzet_per_bulan(d)
        laju = None
        if hari_ini.day > 1:   # bulan berjalan s/d kemarin vs tanggal yang sama di bulan-bulan lain
            t = _crm_cache(f'tgl:{ini}:{hari_ini.day - 1}', '/api/api/laporan/rincian_transaksi_tgl?'
                           f'dari={date(hari_ini.year - 1, hari_ini.month, 1)}&sampai={hari_ini}&tgl_dari=1&tgl_sampai={hari_ini.day - 1}',
                           3 * 3600)
            laju = _omzet_per_bulan(t)
    except Exception as e:  # noqa: BLE001 — CRM tidak terjangkau
        return {'galat': f'CRM: {str(e)[:200]}'}

    penuh = sorted(b for b in bulan if b < ini)
    mulai_b = mulai.strftime('%Y-%m')
    ss_b = [b for b in penuh if b >= mulai_b] or penuh[-1:]
    sb_b = [b for b in penuh if b < ss_b[0]][-3:]
    rata = lambda bs, k: round(statistics.mean([bulan[b][k] for b in bs]) / 1e6, 1) if bs else None  # noqa: E731
    angka = [_angka('Omzet kotor / bulan', rata(sb_b, 'kotor'), rata(ss_b, 'kotor'), 'jt', 'naik',
                    'Semua transaksi CRM (tabel Omzet di Rincian Transaksi)'),
             _angka('Omzet versi Ringkasan CRM', rata(sb_b, 'bersih'), rata(ss_b, 'bersih'), 'jt', 'naik',
                    'Pembuatan setelah domain & biaya iklan, perpanjangan setelah domain, sisanya kotor'),
             _angka('Pembuatan (kotor)', rata(sb_b, 'pembuatan'), rata(ss_b, 'pembuatan'), 'jt', 'naik'),
             _angka('Laba pembuatan (−domain −iklan)', rata(sb_b, 'laba_buat'), rata(ss_b, 'laba_buat'), 'jt', 'naik'),
             _angka('Perpanjangan (kotor)', rata(sb_b, 'perpanjangan'), rata(ss_b, 'perpanjangan'), 'jt', 'naik'),
             _angka('Tambah space', rata(sb_b, 'tambah_space'), rata(ss_b, 'tambah_space'), 'jt', 'naik'),
             _angka('Iklan + deposit Google', rata(sb_b, 'iklan'), rata(ss_b, 'iklan'), 'jt', 'naik'),
             _angka('Biaya iklan pembuatan', rata(sb_b, 'iklan_buat'), rata(ss_b, 'iklan_buat'), 'jt', 'turun')]
    order = lambda bs: round(statistics.mean([bulan[b]['order_buat'] for b in bs])) if bs else None  # noqa: E731
    cpa = lambda bs: (round(sum(bulan[b]['iklan_buat'] for b in bs) / max(sum(bulan[b]['order_buat'] for b in bs), 1) / 1e3)  # noqa: E731
                      if bs else None)
    angka += [_angka('Order pembuatan / bulan', order(sb_b), order(ss_b), 'order', 'naik'),
              _angka('Biaya iklan per order pembuatan', cpa(sb_b), cpa(ss_b), 'rb', 'turun')]

    # Penyumbang naik/turun: rata-rata periode sesudah vs sebelum per kategori
    beda = []
    if sb_b:
        for k in [k for k, _ in KATEGORI_OMZET] + ['lainnya']:
            a = statistics.mean([bulan[b][k] for b in sb_b])
            b_ = statistics.mean([bulan[b][k] for b in ss_b])
            if abs(b_ - a) >= 1e6:
                beda.append((b_ - a, k))
    beda.sort(reverse=True)

    akhir = penuh[-1]
    tahun_lalu = f"{int(akhir[:4]) - 1}{akhir[4:]}"
    yoy = (round(100 * (bulan[akhir]['kotor'] / bulan[tahun_lalu]['kotor'] - 1)) if bulan.get(tahun_lalu, {}).get('kotor') else None)
    ranking = sorted(penuh[-13:], key=lambda b: bulan[b]['kotor'], reverse=True)
    pos = ranking.index(akhir) + 1
    ring = (f"{_bulan_label(akhir)}: omzet kotor Rp{bulan[akhir]['kotor'] / 1e6:.1f} jt"
            + (' (tertinggi dalam 13 bulan)' if pos == 1 else f' (ke-{pos} dari 13 bulan)')
            + (f", {'+' if yoy >= 0 else ''}{yoy}% dibanding {_bulan_label(tahun_lalu)}" if yoy is not None else '')
            + f"; versi Ringkasan CRM Rp{bulan[akhir]['bersih'] / 1e6:.1f} jt.")
    if sb_b:
        ring += (f" Rata-rata {', '.join(_bulan_label(b) for b in ss_b)} vs 3 bulan sebelumnya: "
                 + '; '.join(f"{LABEL_OMZET[k]} {'+' if v >= 0 else '−'}{abs(v) / 1e6:.1f} jt" for v, k in beda[:4]) + '.')
    sorot = []
    if laju and laju.get(ini):
        lalu = [b for b in sorted(laju) if b < ini][-3:]
        pemb = statistics.mean([laju[b].get('kotor', 0) for b in lalu]) if lalu else 0
        skr = laju[ini].get('kotor', 0)
        sorot.append({'label': f'Bulan ini s/d tgl {hari_ini.day - 1} (kotor)', 'nilai': f"Rp{skr / 1e6:.1f} jt".replace('.', ','),
                      'buruk': bool(pemb) and skr < 0.85 * pemb})
        if pemb:
            sorot.append({'label': 'vs rata-rata 3 bln, tanggal sama', 'nilai': f"{'+' if skr >= pemb else ''}{round(100 * (skr / pemb - 1))}%",
                          'buruk': skr < 0.85 * pemb})
        ring += (f" Bulan ini s/d tgl {hari_ini.day - 1}: Rp{skr / 1e6:.1f} jt"
                 + (f" ({'+' if skr >= pemb else ''}{round(100 * (skr / pemb - 1))}% dari rata-rata 3 bulan di tanggal yang sama)." if pemb else '.'))
    tabel = [{'bulan': b, 'label': _bulan_label(b), **{k: bulan[b][k] for k in
              ('kotor', 'bersih', 'pembuatan', 'laba_buat', 'perpanjangan', 'tambah_space', 'jasa_update_web', 'iklan',
               'lain_lain', 'lainnya', 'order_buat', 'iklan_buat', 'web_perpanjang')},
              'berjalan': b == ini} for b in sorted(bulan)[-13:]][::-1]
    return {'judul': 'Omzet perusahaan (CRM Rincian Transaksi)', 'angka': angka, 'ringkas': ring, 'sorot': sorot,
            'omzet': tabel,
            'periode': {'sebelum': [f'{sb_b[0]}-01', f'{sb_b[-1]}-28'] if sb_b else None,
                        'sesudah': [f'{ss_b[0]}-01', f'{ss_b[-1]}-28']},
            'ket': 'Sumber: new.vd.net Laporan → Rincian Transaksi. "Kotor" = nominal transaksi; "versi Ringkasan CRM" = '
                   'kolom Omzet di tabel ringkasan (pembuatan dikurangi domain & biaya iklan, perpanjangan dikurangi domain). '
                   'Angka sebelum/sesudah = rata-rata per bulan penuh: bulan sejak tanggal mulai (atau bulan penuh terakhir) '
                   'vs 3 bulan sebelumnya. Bulan berjalan dibandingkan di tanggal yang sama. Data CRM di-cache 6 jam.'}


# ---------- webmaster sedang mengerjakan apa (CRM + installer + sesi Claude) ----------

WEBMASTER_JSON = REPO / 'config' / 'webmaster.json'
DOMAIN_TEKS_RE = re.compile(r'\b((?:[a-z0-9-]+\.)+(?:com|id|net|org|co\.id|web\.id|ac\.id|sch\.id|or\.id|my\.id|biz|info|studio|co|io))\b', re.I)
TEMPAT_KANTOR = ('velocitydeveloper', 'velocitygrafis', '192.168.', 'github.com', 'localhost')


def _hari_kerja_antara(a, b):
    """Jumlah hari kerja (Senin–Sabtu) di antara dua datetime."""
    n, d = 0, a.date()
    while d < b.date():
        d += timedelta(days=1)
        n += d.weekday() != 6
    return n


def metrik_webmaster(mulai):
    try:
        conf = json.loads(WEBMASTER_JSON.read_text())['webmaster']
    except (OSError, ValueError, KeyError) as e:
        return {'galat': f'config/webmaster.json: {e}'}
    hari_ini = date.today()
    sekarang_dt = datetime.now()
    alias = {a: w['nama'] for w in conf for a in w['alias']}
    milik = lambda nama: alias.get((nama or '').strip().lower())  # noqa: E731
    try:
        crm = []
        for st in ('Dalam%20pengerjaan', 'Menunggu%20koreksi'):
            r = subprocess.run([API_SH, f'/api/api/project_list?status_pengerjaan={st}&per_page=500'
                                + (f'&tgl_masuk_start={hari_ini - timedelta(days=60)}&tgl_masuk_end={hari_ini}'
                                   if st.startswith('Menunggu') else '')],
                               capture_output=True, text=True, timeout=120)
            crm += json.loads(r.stdout.splitlines()[0])['data']
    except Exception as e:  # noqa: BLE001
        return {'galat': f'CRM: {str(e)[:200]}'}
    try:
        wp = _get_json('http://127.0.0.1:9121/api/installer')['domains']
    except Exception:  # noqa: BLE001 — panel tetap jalan tanpa installer
        wp = []
    try:
        lar = _get_json('http://127.0.0.1:9121/api/laravel')['proyek']
    except Exception:  # noqa: BLE001
        lar = []
    try:
        tok = {p['nama']: p for p in json.loads(TOKEN_JSON.read_text())['pengguna']}
    except (OSError, ValueError, KeyError):
        tok = {}

    orang = {w['nama']: {'nama': w['nama'], 'crm': [], 'installer': [], 'sesi': [], 'domain_lain': [], 'tanda': [],
                         'terakhir_aktif': None} for w in conf}
    basi = []
    for p in crm:
        wm = p.get('wm_project') or {}
        st = _status_wm(wm or None)
        dl = p.get('tgl_deadline')
        x = {'nama_web': (p.get('webhost') or {}).get('nama_web') or '-', 'jenis': p.get('jenis'),
             'paket': ((p.get('webhost') or {}).get('paket') or {}).get('paket'), 'status': st,
             'mulai': (wm.get('date_mulai') or '')[:10] or None, 'deadline': dl,
             'sisa_hari': (_tgl(dl) - hari_ini).days if dl else None, 'catatan': (wm.get('catatan') or '')[:80]}
        siapa = milik(wm.get('webmaster'))
        if siapa:
            orang[siapa]['crm'].append(x)
        elif st == 'Dalam pengerjaan':
            basi.append({**x, 'webmaster': wm.get('webmaster') or '-'})
    for o in orang.values():
        o['crm'].sort(key=lambda x: (x['status'] != 'Dalam pengerjaan', x['deadline'] or '9999'))
    for r in wp:
        siapa = milik(r.get('webmaster'))
        if siapa and r.get('crm_status') == 'dikerjakan webmaster':
            orang[siapa]['installer'].append({'jenis': 'WordPress', 'nama': r['domain'], 'tahap': r.get('status'),
                                              'paket': r.get('paket'), 'review': 0})
    domain_crm = {_domain_kunci(x['nama_web']): siapa for siapa, o in orang.items() for x in o['crm']}
    for x in lar:
        if x['tahap'] in ('selesai',):
            continue
        siapa = milik(x.get('pm')) or domain_crm.get(_domain_kunci(x.get('domain')))
        if siapa and x['tahap'] not in ('brief', 'estimasi'):
            fs = x.get('fitur_status') or {}
            orang[siapa]['installer'].append({'jenis': 'Laravel', 'nama': x.get('domain') or x.get('judul'), 'slug': x['slug'],
                                              'tahap': TAHAP_LABEL.get(x['tahap'], x['tahap']),
                                              'fitur': f"{fs.get('ok', 0)}/{x.get('fitur_total') or 0}",
                                              'review': (x.get('review') or {}).get('menunggu', 0)})
    for w in conf:
        o = orang[w['nama']]
        sesi = sorted((tok.get(w['token']) or {}).get('sesi') or [], key=lambda s: s.get('akhir') or 0, reverse=True)
        if sesi:
            o['terakhir_aktif'] = datetime.fromtimestamp(sesi[0]['akhir']).isoformat(timespec='minutes')
        batas = time.time() - 2 * 86400
        o['sesi'] = [{'judul': (s.get('judul') or '').replace('\n', ' ')[:140], 'jenis': s.get('jenis'),
                      'akhir': datetime.fromtimestamp(s['akhir']).isoformat(timespec='minutes')}
                     for s in sesi[:4] if (s.get('akhir') or 0) >= batas]
        dicatat = {_domain_kunci(x['nama_web']) for x in o['crm']} | {_domain_kunci(x['nama']) for x in o['installer']}
        lain = []
        for s in sesi:
            if (s.get('akhir') or 0) < batas:
                break
            for dm in DOMAIN_TEKS_RE.findall(s.get('judul') or ''):
                dm = _domain_kunci(dm)
                if dm not in dicatat and dm not in lain and not any(k in dm for k in TEMPAT_KANTOR):
                    lain.append(dm)
        o['domain_lain'] = lain[:6]
        # Tanda
        for x in o['crm']:
            if x['status'] == 'Dalam pengerjaan' and x['sisa_hari'] is not None and x['sisa_hari'] <= 1:
                o['tanda'].append(f"{x['nama_web']}: " + ('lewat deadline' if x['sisa_hari'] < 0 else
                                                          'deadline hari ini' if x['sisa_hari'] == 0 else 'deadline besok'))
        rv = sum(x.get('review') or 0 for x in o['installer'])
        if rv > 10:
            o['tanda'].append(f'{rv} fitur menunggu review')
        if not o['terakhir_aktif'] or _hari_kerja_antara(datetime.fromisoformat(o['terakhir_aktif']), sekarang_dt) > 1:
            o['tanda'].append('tidak ada aktivitas Claude >1 hari kerja')
        if not any(x['status'] == 'Dalam pengerjaan' for x in o['crm']) and not o['installer']:
            o['tanda'].append('tidak ada project berjalan di CRM')

    daftar = list(orang.values())
    aktif = sum(1 for o in daftar if o['terakhir_aktif'] and
                (sekarang_dt - datetime.fromisoformat(o['terakhir_aktif'])).total_seconds() < 86400)
    berjalan = sum(1 for o in daftar for x in o['crm'] if x['status'] == 'Dalam pengerjaan')
    mepet = sum(1 for o in daftar for t in o['tanda'] if 'deadline' in t)
    review = sum(x.get('review') or 0 for o in daftar for x in o['installer'])
    ringkasan = (f"{len(daftar)} webmaster, {aktif} aktif di Claude 24 jam terakhir. {berjalan} project berstatus Dalam pengerjaan "
                 f"di CRM; {mepet} deadline ≤1 hari; {review} fitur Laravel menunggu review."
                 + (f" {len(basi)} project 'Dalam pengerjaan' di CRM atas nama orang di luar daftar (kemungkinan basi)." if basi else ''))
    return {'judul': 'Webmaster sedang mengerjakan apa', 'ringkas': ringkasan, 'angka': [],
            'sorot': [{'label': 'Deadline ≤1 hari', 'nilai': mepet, 'buruk': mepet > 0},
                      {'label': 'Fitur menunggu review', 'nilai': review, 'buruk': review > 10},
                      {'label': 'Tidak aktif >1 hari kerja', 'nilai': sum(any('aktivitas' in t for t in o['tanda']) for o in daftar),
                       'buruk': any(any('aktivitas' in t for t in o['tanda']) for o in daftar)},
                      {'label': 'Project basi di CRM', 'nilai': len(basi), 'buruk': len(basi) > 0}],
            'webmaster': daftar, 'basi': sorted(basi, key=lambda x: x['mulai'] or ''),
            'periode': {'sebelum': None, 'sesudah': [hari_ini.isoformat(), hari_ini.isoformat()]},
            'ket': 'Diperbarui 4x sehari (09.00, 13.00, 17.00, 21.30). CRM = Project List (Dalam pengerjaan + Menunggu koreksi 60 hari) atas nama webmaster; '
                   'installer = domain WordPress berstatus "dikerjakan webmaster" + project Laravel (PM/domain cocok) di tahap '
                   'Install/Agen/Review; aktivitas = sesi Claude Code 2 hari terakhir (judul = perintah pertama sesi). '
                   '"Domain lain" = domain yang disebut di sesi Claude tetapi tidak ada di CRM/installer atas nama orang itu '
                   '(bisa revisi/support, bisa juga belum dicatat). Nama per sistem diatur di config/webmaster.json.'}


# ---------- penanganan kasus Support di CRM (menu Tim Support → Kasus Support) ----------

def _waktu_crm(t):
    """ISO dari API Laravel (UTC, akhiran Z) → datetime lokal WIB tanpa zona."""
    if not t:
        return None
    if t.endswith('Z') or '+' in t[10:]:
        return datetime.fromisoformat(t.replace('Z', '+00:00')).astimezone().replace(tzinfo=None)
    return datetime.fromisoformat(t)


def metrik_kasus_tim(mulai):
    hari_ini = date.today()
    sb_a = mulai - timedelta(days=JENDELA)
    awal = min(sb_a, hari_ini - timedelta(days=29))     # 30 hari = rentang bawaan menu Kasus Support
    rows, hal = [], 1
    try:
        while True:
            r = subprocess.run([API_SH, f'/api/api/kasus-support?per_page=200&page={hal}&dari={awal}&sampai={hari_ini}'],
                               capture_output=True, text=True, timeout=120)
            d = json.loads(r.stdout.splitlines()[0])
            rows += d['data']
            if hal >= d['meta']['last_page']:
                break
            hal += 1
    except Exception as e:  # noqa: BLE001
        return {'galat': f'CRM: {str(e)[:200]}'}
    sekarang_dt = datetime.now()
    pesan = _pesan_kasus([k for k in rows if k['status'] == 'selesai'])
    for k in rows:
        k['_mulai'] = _waktu_crm(k['mulai'])
        k['_terakhir'] = _waktu_crm(k['terakhir'])
        k['_lama'] = _lama_kasus(k, pesan)
        k['_orang'] = sorted({(j.get('user') or {}).get('name') or str(j.get('user_id')) for j in k.get('jurnal') or []})
        k['_catatan'] = bool((k.get('catatan') or '').strip())
    sb = [k for k in rows if sb_a <= k['_mulai'].date() < mulai]
    ss = [k for k in rows if k['_mulai'].date() >= mulai]
    kemarin = hari_ini - timedelta(days=1)
    hari_sb, hari_ss = _hari(sb_a, mulai - timedelta(days=1)), _hari(mulai, kemarin)   # per hari: hari penuh saja
    per_hari_ss = round(sum(1 for k in ss if k['_mulai'].date() <= kemarin) / hari_ss, 1) if hari_ss else None
    lama = lambda xs: round(statistics.median([k['_lama'] for k in xs if k['_lama'] is not None]), 1) if any(k['_lama'] is not None for k in xs) else None  # noqa: E731
    pct = lambda xs, f: round(100 * sum(1 for k in xs if f(k)) / len(xs)) if xs else None  # noqa: E731
    angka = [_angka('Kasus per hari', round(len(sb) / hari_sb, 1) if hari_sb else None, per_hari_ss, 'kasus', None,
                    'Hari penuh saja (sampai kemarin)'),
             _angka('Lama sampai selesai (median)', lama(sb), lama(ss), 'jam', 'turun',
                    'Dari chat pertama sampai ditandai selesai tim (atau balasan tim terakhir bila selesai menurut AI/klien diam), '
                    'tanpa waktu menunggu balasan klien (rekaman WA)'),
             _angka('Kasus ada penangan', None, pct(ss, lambda k: k.get('penangan_id')), '%', 'naik', 'Tombol Tangani kasus ditekan'),
             _angka('Kasus ada catatan', None, pct(ss, lambda k: k['_catatan']), '%', 'naik',
                    'Catatan = history untuk shift berikutnya'),
             _angka('Kasus pindah tangan (handover)', None, sum(1 for k in ss if len(k['_orang']) >= 2), 'kasus', None,
                    'Jurnal kasus diisi ≥2 orang (Ambil alih)')]
    tunggu = [k for k in rows if k['status'] == 'menunggu_tim']
    tanpa_cat = sorted([k for k in tunggu if not k['_catatan'] and (sekarang_dt - k['_terakhir']).total_seconds() > 86400],
                       key=lambda k: k['_terakhir'])
    per_orang = {}
    for k in ss:
        if k.get('penangan'):
            o = per_orang.setdefault(k['penangan']['name'], {'pegang': 0, 'catatan': 0, 'menit': 0})
            o['pegang'] += 1
            if k['_lama'] is not None:
                o.setdefault('lama', []).append(k['_lama'])
        for j in k.get('jurnal') or []:
            nm = (j.get('user') or {}).get('name') or str(j.get('user_id'))
            per_orang.setdefault(nm, {'pegang': 0, 'catatan': 0, 'menit': 0})['menit'] += (j.get('time') or 0) / 60
        if k['_catatan'] and k.get('catatan_oleh'):
            per_orang.setdefault(str(k['catatan_oleh']), {'pegang': 0, 'catatan': 0, 'menit': 0})['catatan'] += 1
    # Fokus user 17 Okt: siapa mengerjakan & berapa lama sampai selesai; catatan handover bukan sorotan utama
    teks = [f"{nm}: {o['pegang']} kasus dipegang, selesai median {round(statistics.median(o['lama']) * 60)} mnt, "
            f"{sum(x > 24 for x in o['lama'])} kasus >1 hari, {round(o['menit'])} mnt di jurnal"
            if o.get('lama') else f"{nm}: {o['pegang']} kasus dipegang, {round(o['menit'])} mnt di jurnal"
            for nm, o in sorted(per_orang.items(), key=lambda x: -x[1]['pegang'])]
    teks += [f"Menunggu tim tanpa catatan: {k['nomor']} · {k.get('web') or k.get('nama') or '-'} · {k.get('jenis') or '-'} · "
             f"diam sejak {k['_terakhir'].strftime('%d/%m')} · {(k.get('penangan') or {}).get('name') or 'belum ada penangan'}"
             for k in tanpa_cat[:15]]
    ringkasan = (f"Sejak {mulai.day} {BULAN_ID[mulai.month - 1]}: {len(ss)} kasus" + (f" ({per_hari_ss}/hari)" if per_hari_ss else '') + ", "
                 f"{pct(ss, lambda k: k.get('penangan_id')) or 0}% ada penangan, {pct(ss, lambda k: k['_catatan']) or 0}% ada catatan, "
                 f"{sum(1 for k in ss if len(k['_orang']) >= 2)} pindah tangan. Lama sampai selesai median {lama(ss)} jam "
                 f"(sebelumnya {lama(sb)} jam). Menunggu tim sekarang {len(tunggu)}, {len(tanpa_cat)} di antaranya diam >1 hari tanpa catatan.")
    return {'judul': 'Penanganan kasus di menu Kasus Support (CRM)', 'angka': angka, 'ringkas': ringkasan,
            'sorot': [{'label': 'Menunggu tim', 'nilai': len(tunggu), 'buruk': len(tunggu) > 20},
                      {'label': 'Diam >1 hari tanpa catatan', 'nilai': len(tanpa_cat), 'buruk': len(tanpa_cat) > 0},
                      {'label': 'Menunggu tim tanpa penangan', 'nilai': sum(1 for k in tunggu if not k.get('penangan_id')),
                       'buruk': any(not k.get('penangan_id') for k in tunggu)}],
            'daftar_teks': teks,
            'periode': {'sebelum': [sb_a.isoformat(), (mulai - timedelta(days=1)).isoformat()],
                        'sesudah': [mulai.isoformat(), hari_ini.isoformat()]},
            'ket': 'Data menu Tim Support → Kasus Support di new.vd.net (kasus nyata: klien membalas, bukan "bukan kasus"). '
                   'Penangan, catatan dan jurnal baru ada sejak menu dipakai, jadi angka itu tanpa pembanding. '
                   'Menunggu tim dihitung 30 hari terakhir, sama dengan rentang bawaan menu.'}


KASUS_MENU_SEJAK = date(2026, 10, 2)   # rilis menu Kasus Support: penangan & jurnal baru ada sejak ini
# Nama CRM → nama di token.json. Agung di CRM bernama "Fajar Agung cahyo Romadhon", jangan dicocokkan per kata pertama.
NAMA_SUPPORT = {'Niken Ayu Anjaratri': 'Niken', 'Agus Dwi Yulianto': 'Agus', 'Fajar Irawan': 'Fajar',
                'Fajar Agung cahyo Romadhon': 'Agung'}
JENIS_LABEL = {'web_down': 'Web down/error', 'panduan': 'Panduan', 'login_akses': 'Login/akses', 'ubah_konten': 'Ubah konten',
               'tampilan_fitur': 'Tampilan/fitur', 'hosting_penuh': 'Hosting penuh', 'perpanjangan': 'Perpanjangan',
               'email': 'Email', 'lainnya': 'Lainnya', 'order_baru': 'Order baru', 'domain_ssl': 'Domain/SSL',
               'google_seo': 'Google/SEO', 'file_backup': 'File/backup', 'keamanan': 'Keamanan'}
KASUS_AI_MIN = 3                       # minimal kasus per kelompok sebelum median dibandingkan


def _domain_web(x):
    x = re.sub(r'^https?://', '', (x or '').lower().strip())
    return re.sub(r'^www\.', '', x).split('/')[0]


def _kasus_crm(dari, sampai):
    rows, hal = [], 1
    while True:
        r = subprocess.run([API_SH, f'/api/api/kasus-support?per_page=200&page={hal}&dari={dari}&sampai={sampai}'],
                           capture_output=True, text=True, timeout=120)
        d = json.loads(r.stdout.splitlines()[0])
        rows += d['data']
        if hal >= d['meta']['last_page']:
            return rows
        hal += 1


def _nama_support(n):
    return NAMA_SUPPORT.get(n) or (n or '').split(' ')[0]


def _kasus_orang_ai(k, sesi):
    """(penangan, semua yang ikut menangani, yang memakai Claude untuk kasus ini) — nama pendek seperti token.json."""
    detik = lambda x: datetime.fromisoformat(x.replace('Z', '+00:00')).timestamp()  # noqa: E731
    dom, hp = _domain_web(k.get('web')), (k.get('nomor') or '')[-9:]
    pegang = _nama_support(k['penangan']['name']) if k.get('penangan') else None
    ikut = {_nama_support((j.get('user') or {}).get('name')) for j in k.get('jurnal') or []} | ({pegang} if pegang else set())
    ikut.discard('')
    a, b = detik(k['mulai']) - 3600, detik(k['terakhir']) + 3 * 3600
    ai = set()
    for o in ikut:
        for s in sesi.get(o, []):
            jd = (s.get('judul') or '').lower()
            if s['mulai'] <= b and s['akhir'] >= a and (('.' in dom and dom in jd) or (len(hp) == 9 and hp in re.sub(r'\D', '', jd))):
                ai.add(o)
    return pegang, ikut, ai


def _pesan_kasus(rows):
    """{(akun, nomor): [(waktu, dari_tim)]} dari perekam WA untuk kasus-kasus ini; kanal yang gagal dilewati."""
    if not rows:
        return {}
    awal = min(_waktu_crm(k['mulai']) for k in rows).date()
    akhir = max(_waktu_crm(k['terakhir']) or _waktu_crm(k['mulai']) for k in rows).date()
    hasil = {}
    for akun in {k.get('akun') for k in rows if k.get('akun')}:
        perlu = {k['nomor'] for k in rows if k.get('akun') == akun}
        try:
            pesan = _pesan_rekam(akun, awal, akhir)
        except Exception:  # noqa: BLE001 — perekam tak terjangkau: kasus kanal ini dihitung penuh
            continue
        for m in pesan:
            if m['n'] in perlu:
                hasil.setdefault((akun, m['n']), []).append((datetime.fromisoformat(m['w'][:19]), m['kami']))
    return hasil


def _lama_kasus(k, pesan=None):
    """Jam dari chat pertama sampai selesai (ditandai tim, atau balasan tim terakhir bila selesai menurut AI/klien diam),
    TANPA waktu menunggu klien (arahan user 17 Okt): jeda dari pesan tim sampai balasan klien berikutnya tidak dihitung.
    Jeda yang diakhiri pesan tim (tim sedang memeriksa/mengerjakan) tetap dihitung. Tanpa rekaman WA → dihitung penuh."""
    if k['status'] != 'selesai':
        return None
    mulai = _waktu_crm(k['mulai'])
    akhir = _waktu_crm(k['status_at']) if k.get('status_dari') == 'tim' else (_waktu_crm(k.get('terakhir_tim')) or _waktu_crm(k['terakhir']))
    if not akhir:
        return None
    urut = sorted(x for x in (pesan or {}).get((k.get('akun'), k.get('nomor')), []) if mulai <= x[0] <= akhir)
    if not urut:
        return max((akhir - mulai).total_seconds() / 3600, 0)
    detik, t0, tim0 = 0, mulai, False
    for t, tim in urut + [(akhir, True)]:     # ditandai selesai = langkah tim
        if not (tim0 and not tim):            # tim → klien = menunggu klien, dilewati
            detik += (t - t0).total_seconds()
        t0, tim0 = t, tim
    return max(detik / 3600, 0)


def metrik_kasus_ai(mulai):
    """Kasus per anggota Support + kasus mana yang dikerjakan dengan Claude Code.

    Kasus dianggap pakai AI bila ada sesi Claude milik orang yang menangani kasus itu (penangan/jurnal) yang
    judulnya menyebut domain web kasus atau 9 digit akhir nomor HP klien, dan sesinya berjalan antara 1 jam
    sebelum chat pertama sampai 3 jam sesudah chat terakhir. Waktu kerja = total menit jurnal kasus."""
    awal = max(mulai, KASUS_MENU_SEJAK)
    hari_ini = date.today()
    try:
        rows = _kasus_crm(awal, hari_ini)
    except Exception as e:  # noqa: BLE001
        return {'galat': f'CRM: {str(e)[:200]}'}
    try:
        t = json.loads(TOKEN_JSON.read_text())
    except (OSError, ValueError):
        return {'galat': 'token.json tidak terbaca'}
    sesi = {p['nama']: p.get('sesi') or [] for p in t.get('pengguna') or [] if p.get('divisi') == 'Support'}
    orang, jenis = {}, {}
    for k in rows:
        pegang, ikut, ai = _kasus_orang_ai(k, sesi)
        menit = sum(j.get('time') or 0 for j in k.get('jurnal') or []) / 60
        selesai = k['status'] == 'selesai'
        for o in ikut:
            x = orang.setdefault(o, {'nama': o, 'pegang': 0, 'ikut': 0, 'selesai': 0, 'ai': 0, 'm_ai': [], 'm_non': []})
            x['ikut'] += 1
            x['pegang'] += o == pegang
            x['selesai'] += selesai
            x['ai'] += o in ai
            if selesai and menit > 0:
                x['m_ai' if o in ai else 'm_non'].append(menit)
        if selesai and menit > 0:
            jj = jenis.setdefault(k.get('jenis') or 'lainnya', {'m_ai': [], 'm_non': []})
            jj['m_ai' if ai else 'm_non'].append(menit)
    if not orang:
        return {'galat': 'belum ada kasus bertangan di menu Kasus Support'}
    med = lambda xs: round(statistics.median(xs)) if xs else None  # noqa: E731
    mnt = lambda v: '–' if v is None else f'{v} mnt'  # noqa: E731
    baris_orang = []
    for o in sorted(orang.values(), key=lambda x: -x['ikut']):
        baris_orang.append([o['nama'], o['pegang'], o['ikut'], o['selesai'],
                            f"{o['ai']} ({round(100 * o['ai'] / o['ikut'])}%)", mnt(med(o['m_ai'])), mnt(med(o['m_non']))])
    baris_jenis, cepat_ai, cepat_non = [], [], []
    for j, v in sorted(jenis.items(), key=lambda x: -(len(x[1]['m_ai']) + len(x[1]['m_non']))):
        ma, mn = med(v['m_ai']), med(v['m_non'])
        if len(v['m_ai']) >= KASUS_AI_MIN and len(v['m_non']) >= KASUS_AI_MIN:
            hasil = 'pakai AI lebih cepat' if ma < mn else 'tanpa AI lebih cepat' if ma > mn else 'sama'
            (cepat_ai if ma < mn else cepat_non if ma > mn else []).append(JENIS_LABEL.get(j, j))
        else:
            hasil = 'data belum cukup'
        baris_jenis.append([JENIS_LABEL.get(j, j), f"{mnt(ma)} ({len(v['m_ai'])})", f"{mnt(mn)} ({len(v['m_non'])})", hasil])
    n_ai = sum(o['ai'] for o in orang.values())
    semua_ai = [m for v in jenis.values() for m in v['m_ai']]
    semua_non = [m for v in jenis.values() for m in v['m_non']]
    tgl = f"{awal.day} {BULAN_ID[awal.month - 1]}"
    per_orang = ', '.join(f"{o['nama']} {o['ikut']}" for o in sorted(orang.values(), key=lambda x: -x['ikut']))
    # Perbandingan menit pakai AI vs tanpa AI disembunyikan dulu (permintaan user 17 Okt); baris_jenis, cepat_ai, kolom
    # menit di baris_orang tetap dihitung supaya mudah ditampilkan lagi.
    ringkasan = (f"Sejak {tgl}: {len(rows)} kasus. Ditangani per orang (penangan atau jurnal): {per_orang}. "
                 f"Dikerjakan pakai Claude: {sum(len(v['m_ai']) for v in jenis.values())} kasus selesai.")
    return {'judul': 'Kasus Support per orang & pakai AI', 'ringkas': ringkasan,
            'sorot': [{'label': 'Kasus sejak ' + tgl, 'nilai': len(rows)},
                      {'label': 'Kasus × orang pakai Claude', 'nilai': n_ai}],
            'tabel': [{'judul': 'Per orang',
                       'kolom': ['Nama', 'Dipegang', 'Ikut menangani', 'Selesai', 'Pakai Claude'],
                       'baris': [b[:5] for b in baris_orang]}],
            'periode': {'sesudah': [awal.isoformat(), hari_ini.isoformat()]},
            'ket': 'Data kasus dari menu Kasus Support CRM (penangan dan jurnal baru ada sejak 2 Okt). Dipegang = penangan kasus; '
                   'ikut menangani = penangan atau punya jurnal di kasus itu (handover dihitung untuk keduanya). Pakai Claude = '
                   'ada sesi Claude Code orang itu yang judulnya menyebut domain atau nomor HP klien, berjalan 1 jam sebelum chat '
                   'pertama sampai 3 jam sesudah chat terakhir; sesi yang judulnya tidak menyebut domain/nomor tidak terhitung, jadi '
                   'angka pakai AI adalah batas bawah.'}


SKEMA_KASUS_CLAUDE = {
    'type': 'object', 'required': ['kasus'],
    'properties': {'kasus': {'type': 'array', 'items': {
        'type': 'object', 'required': ['id', 'menit', 'catatan'],
        'properties': {
            'id': {'type': 'integer'},
            'menit': {'type': 'integer', 'description': 'perkiraan menit kerja Claude, bilangan bulat'},
            'catatan': {'type': 'string', 'description': 'maks 12 kata: apa yang dikerjakan Claude / apa yang tetap menunggu klien atau pihak lain'},
        }}}},
}

PROMPT_KASUS_CLAUDE = """Velocity Developer (jasa pembuatan website, Indonesia) punya tim Support yang menangani chat klien di WA.
Untuk tiap kasus di bawah, perkirakan berapa MENIT KERJA yang dibutuhkan Claude Code bila Claude yang mengerjakan.

Yang bisa dilakukan Claude: membaca chat & menulis balasan untuk dikirim tim, SSH ke server hosting Velocity
(DirectAdmin/cPanel), WP-CLI (buat/reset user, update WP/plugin, cek error, ubah konten/tema/fitur), cek HTTP/DNS/SSL/kuota,
membaca log, menulis panduan langkah demi langkah.
Yang TIDAK bisa: menunggu/menghubungi klien, akses akun Google/email pribadi klien, mengubah DNS di nameserver pihak lain,
keputusan penjualan (order baru cukup diarahkan ke CS).

Hitung hanya waktu kerja (termasuk membaca chat dan menulis balasan), BUKAN waktu menunggu klien. Anggap akses server sudah ada.
Kasus yang cukup dijawab/diarahkan: 1–3 menit. Jangan melebih-lebihkan; perkiraan yang jujur.

KASUS (id · jenis · jumlah pesan klien/tim · rangkuman):
"""


def _perkiraan_claude(tgl, kasus):
    """{id: (menit, catatan)} dari Claude untuk kasus satu hari; disimpan per tanggal supaya pantau ulang tidak memanggil lagi."""
    berkas = DIR / f'kasus-harian-{tgl}.json'
    try:
        lama = json.loads(berkas.read_text())
        if {str(k['id']) for k in kasus} <= set(lama):
            return {int(i): tuple(v) for i, v in lama.items()}
    except (OSError, ValueError):
        pass
    prompt = PROMPT_KASUS_CLAUDE + '\n'.join(
        f"- {k['id']} · {JENIS_LABEL.get(k.get('jenis') or '', k.get('jenis') or '-')} · {k.get('pesan_klien')}/{k.get('pesan_tim')} · "
        f"{(k.get('rangkuman') or '(belum ada rangkuman)').replace(chr(10), ' ')[:500]}" for k in kasus)
    run = subprocess.run([CLAUDE, '-p', '--model', 'sonnet', '--output-format', 'json', '--no-session-persistence',
                          '--tools', '', '--json-schema', json.dumps(SKEMA_KASUS_CLAUDE)],
                         input=prompt, capture_output=True, text=True, timeout=600, cwd='/tmp')
    hasil = json.loads(run.stdout)
    _catat_pemakaian(hasil, mode='kasus_harian')
    data = (hasil.get('structured_output') or {}).get('kasus')
    if not isinstance(data, list):
        raise ValueError(str(hasil.get('result') or 'tanpa keluaran')[:200])
    keluar = {int(x['id']): (int(x['menit']), str(x.get('catatan') or '')[:120]) for x in data if 'id' in x and 'menit' in x}
    berkas.write_text(json.dumps(keluar, ensure_ascii=False))
    return keluar


def metrik_kasus_harian(mulai):
    """Laporan kasus Support kemarin (hari penuh): lama selesai, menit kerja tim, perkiraan menit kerja Claude.

    Diurutkan dari lama selesai terlama. Pantau menambahkan ringkasannya sebagai kondisi harian (lihat pantau)."""
    tgl = date.today() - timedelta(days=1)
    try:
        rows = _kasus_crm(tgl, tgl)
    except Exception as e:  # noqa: BLE001
        return {'galat': f'CRM: {str(e)[:200]}'}
    if not rows:
        return {'galat': f'tidak ada kasus {tgl.isoformat()}'}
    try:
        t = json.loads(TOKEN_JSON.read_text())
        sesi = {p['nama']: p.get('sesi') or [] for p in t.get('pengguna') or [] if p.get('divisi') == 'Support'}
    except (OSError, ValueError):
        sesi = {}
    try:
        cl, galat_cl = _perkiraan_claude(tgl.isoformat(), rows), None
    except Exception as e:  # noqa: BLE001 — tabel tetap tampil tanpa kolom Claude
        cl, galat_cl = {}, f'Perkiraan Claude gagal: {type(e).__name__}: {str(e)[:150]}'
    data, pesan = [], _pesan_kasus(rows)
    for k in rows:
        pegang, _, ai = _kasus_orang_ai(k, sesi)
        lama = _lama_kasus(k, pesan)
        data.append({'k': k, 'pegang': pegang or '-', 'ai': ai, 'lama': None if lama is None else round(lama * 60),
                     'tim': round(sum(j.get('time') or 0 for j in k.get('jurnal') or []) / 60),
                     'cl': cl.get(k['id'], (None, ''))})
    data.sort(key=lambda x: (x['lama'] is None, -(x['lama'] or 0)))
    mnt = lambda v: '–' if v is None else f'{v} mnt'  # noqa: E731
    baris, detail = [], []
    for x in data:
        k = x['k']
        web = k.get('web') or k.get('nama') or '-'
        baris.append([k.get('nomor') or '-', (k.get('akun') or '').replace('wa-support-', ''), web if len(web) <= 32 else web[:30] + '…',
                      JENIS_LABEL.get(k.get('jenis') or '', k.get('jenis') or '-'), x['pegang'],
                      mnt(x['lama']) if k['status'] == 'selesai' else 'belum', mnt(x['tim']), mnt(x['cl'][0])])
        detail.append(' · '.join(t for t in [(k.get('rangkuman') or '').replace('\n', ' ').strip(),
                                             f"Claude: {x['cl'][1]}" if x['cl'][1] else '',
                                             f"{'/'.join(sorted(x['ai']))} sudah pakai Claude" if x['ai'] else ''] if t))
    selesai = [x['lama'] for x in data if x['lama'] is not None]
    tot_tim, tot_cl = sum(x['tim'] for x in data), sum(x['cl'][0] or 0 for x in data)
    nama_tgl = f"{tgl.day} {BULAN_ID[tgl.month - 1]}"
    ringkasan = (f"Kasus {nama_tgl}: {len(rows)} kasus, {len(selesai)} selesai dengan median lama selesai "
                 f"{round(statistics.median(selesai)) if selesai else '–'} mnt. Total kerja tim {tot_tim} mnt"
                 + (f", perkiraan bila dikerjakan Claude {tot_cl} mnt." if cl else '.'))
    terlama = '\n'.join(f"- {r[2]} ({r[0]}): selesai {r[5]}, kerja tim {r[6]}, Claude {r[7]}" for r in baris[:5])
    return {'judul': f'Kasus Support {nama_tgl}: lama selesai vs perkiraan Claude', 'ringkas': ringkasan,
            'sorot': [{'label': 'Kasus kemarin', 'nilai': len(rows)},
                      {'label': 'Kerja tim (mnt)', 'nilai': tot_tim},
                      *([{'label': 'Perkiraan Claude (mnt)', 'nilai': tot_cl}] if cl else [])],
            'tabel': [{'judul': f'Kasus {nama_tgl}, urut dari lama selesai terlama',
                       'kolom': ['Nomor WA', 'Kanal', 'Web / klien', 'Jenis', 'Penangan', 'Lama selesai', 'Kerja tim',
                                 'Perkiraan Claude'], 'kanan': [5, 6, 7], 'baris': baris, 'detail': detail}],
            'catatan': galat_cl, 'tanggal': tgl.isoformat(),
            'kondisi_harian': f"Laporan kasus {nama_tgl} (otomatis). {ringkasan}\n\n"
                              f"5 kasus paling lama selesai:\n{terlama}\n\nTabel lengkap semua kasus ada di bagian metrik kartu ini.",
            'periode': {'sesudah': [tgl.isoformat(), tgl.isoformat()]},
            'ket': 'Lama selesai = dari chat pertama sampai ditandai selesai, tanpa waktu menunggu balasan klien (jeda dari pesan tim '
                   'sampai klien membalas, dari rekaman WA; tanpa rekaman dihitung penuh). Kerja tim = total menit '
                   'jurnal. Perkiraan Claude = perkiraan menit kerja Claude Code bila akses server sudah ada, tanpa waktu menunggu klien '
                   '(Claude Sonnet, dari rangkuman kasus; bukan hasil ukur). "sudah pakai Claude" = ada sesi Claude penangan yang '
                   'judulnya menyebut domain/nomor kasus.'}


KASUS_MEETING = DIR / 'kasus-meeting.json'   # [{nomor, kasus, tanggal, catatan, temuan, ditambah}] — ditandai user untuk meeting


def tandai_kasus_meeting(nomor, catatan, kasus_id=None, temuan=''):
    """Tambah kasus ke tabel meeting. Tanpa kasus_id = kasus terbaru nomor itu dalam 30 hari."""
    nomor = re.sub(r'\D', '', nomor)
    rows = [k for k in _kasus_crm(date.today() - timedelta(days=30), date.today()) if (k.get('nomor') or '') == nomor]
    k = next((k for k in rows if k['id'] == kasus_id), None) if kasus_id else max(rows, key=lambda k: k['mulai'], default=None)
    if not k:
        return f'kasus {kasus_id or nomor} tidak ada di Kasus Support 30 hari terakhir'
    with terkunci():
        daftar = json.loads(KASUS_MEETING.read_text()) if KASUS_MEETING.exists() else []
        daftar = [x for x in daftar if x['kasus'] != k['id']]
        daftar.append({'nomor': nomor, 'kasus': k['id'], 'tanggal': _waktu_crm(k['mulai']).date().isoformat(),
                       'catatan': catatan, 'temuan': temuan, 'ditambah': sekarang()})
        KASUS_MEETING.write_text(json.dumps(daftar, ensure_ascii=False, indent=1))
    return None


def metrik_kasus_meeting(mulai):
    """Tabel kasus yang ditandai untuk dibahas di meeting (lihat tandai_kasus_meeting), data kasus diambil ulang dari CRM."""
    daftar = json.loads(KASUS_MEETING.read_text()) if KASUS_MEETING.exists() else []
    if not daftar:
        return {'galat': 'belum ada kasus yang ditandai untuk meeting'}
    tgl = sorted(x['tanggal'] for x in daftar)
    rows = {k['id']: k for k in _kasus_crm(tgl[0], tgl[-1])}
    try:
        t = json.loads(TOKEN_JSON.read_text())
        sesi = {p['nama']: p.get('sesi') or [] for p in t.get('pengguna') or [] if p.get('divisi') == 'Support'}
    except (OSError, ValueError):
        sesi = {}
    pesan = _pesan_kasus(list(rows.values()))
    baris, detail = [], []
    for x in sorted(daftar, key=lambda x: x['tanggal'], reverse=True):
        k = rows.get(x['kasus'])
        if not k:
            baris.append([x['tanggal'], x['nomor'], '-', '-', '-', '-', '-', '-'])
            detail.append(' · '.join(s for s in [f"Catatan meeting: {x['catatan']}", x.get('temuan') or 'Kasus tidak ditemukan lagi di CRM.'] if s))
            continue
        pegang, _, ai = _kasus_orang_ai(k, sesi)
        lama = _lama_kasus(k, pesan)
        baris.append([x['tanggal'], x['nomor'], k.get('web') or k.get('nama') or '-',
                      JENIS_LABEL.get(k.get('jenis') or '', k.get('jenis') or '-'), pegang or '-',
                      f'{round(lama * 60)} mnt' if lama is not None else 'belum',
                      f"{round(sum(j.get('time') or 0 for j in k.get('jurnal') or []) / 60)} mnt",
                      ('Ya, ' + '/'.join(sorted(ai))) if ai else 'Tidak'])
        detail.append(' · '.join(s for s in [f"Catatan meeting: {x['catatan']}", (k.get('rangkuman') or '').replace('\n', ' ').strip(),
                                             f"Temuan: {x['temuan']}" if x.get('temuan') else ''] if s))
    return {'judul': 'Kasus untuk dibahas di meeting', 'ringkas': f'{len(daftar)} kasus ditandai untuk dibahas di meeting.',
            'sorot': [{'label': 'Kasus untuk meeting', 'nilai': len(daftar)}],
            'tabel': [{'judul': 'Kasus untuk meeting (terbaru dulu)',
                       'kolom': ['Tanggal', 'Nomor WA', 'Web / klien', 'Jenis', 'Penangan', 'Lama selesai', 'Kerja tim',
                                 'Pakai Claude'], 'kanan': [5, 6], 'baris': baris, 'detail': detail}],
            'ket': 'Kasus dipilih manual untuk meeting. Lama selesai & kerja tim dihitung sama seperti laporan kasus harian. '
                   'Pakai Claude = ada sesi Claude penangan yang judulnya menyebut domain/nomor kasus.'}


HASIL_KONSEP = {'deal': 'Deal', 'nego': 'Nego', 'menunggu_klien': 'Menunggu klien', 'menunggu_rapat': 'Menunggu rapat/atasan',
                'dana_belum_ada': 'Dana belum ada', 'tidak_lanjut': 'Tidak lanjut', 'belum_ditawari': 'Belum ditawari'}   # = HASIL di konsep.vue
KONSEP_MAKS = 2_500_000   # batas harga konsep untuk pengerjaan <30 hari kerja (u-003)


# Janji tim ("kami cek dulu", "ditunggu ya") = klien masih menunggu tim walau sudah dibalas
JANJI_TIM_RE = re.compile(r'\b(kami|saya) (coba |lanjut(kan)? )?(cek|hitung|buat(kan)?|rangkum(kan)?|diskusikan|pelajari|tanyakan|'
                          r'konfirmasi(kan)?|infokan|kabari|siapkan|susun|proses)( \w+)?( \w+)? (dulu|dlu|dahulu|terlebih|lebih lanjut)|'
                          r'(lanjut(kan)?|coba) cek (dulu|dlu|dahulu|terlebih|lebih lanjut)|masih (kami )?(cek|hitung|proses|buatkan)|'
                          r'kami cek (dulu|dlu|dahulu|ya)|mohon (di)?tunggu|tunggu sebentar|sebentar ya|'
                          r'(segera )?kami (kirim|infokan|kabari|sampaikan)(kan)? (rangkuman|konsep|harga|estimasi|penawaran|demo)', re.I)
BUKAN_JANJI_RE = re.compile(r'ditunggu (info|kabar|konfirmasi|jawaban|keputusan)|sudah kami (cek|hitung|buat)|apakah|bagaimana|gimana|\?', re.I)   # tim menunggu klien
# Balasan penutup klien ("ok", "baik kak", "🙏", balasan otomatis) tidak membuat klien menunggu tim
TUTUP_KLIEN_RE = re.compile(r'^\W*((o+k+e*y*|o+ke+y*|baik+|siap+|sip+|iya+|ya+|y|mantap+|makasih+|terima ?kasih+|thanks?|thx|noted|'
                            r'nggih|injih|enggeh|good)\W*(kak+|ka+|mas+|mbak+|min|pak+|bu+|sis|gan|ya+|nggih)?\W*)*$|'
                            r'sedang tidak ada saat ini|akan merespons|pesan otomatis', re.I)


def _jam(j):
    """Jam → '45 mnt' / '5 jam' / '2 hr 3 jam'."""
    if j is None:
        return '–'
    if j < 1:
        return f'{round(j * 60)} mnt'
    return f'{round(j)} jam' if j < 24 else f'{int(j // 24)} hr {round(j % 24)} jam'


def _detik_jam_kerja(a, b):
    """Detik antara a dan b yang jatuh di jam kerja tim 07.00-22.00 (tiap hari, arahan user 6 Nov)."""
    n, hari = 0, a.date()
    while hari <= b.date():
        buka, tutup = datetime.combine(hari, datetime.min.time()).replace(hour=7), datetime.combine(hari, datetime.min.time()).replace(hour=22)
        n += max(0, (min(b, tutup) - max(a, buka)).total_seconds())
        hari += timedelta(days=1)
    return n

assert _detik_jam_kerja(datetime(2026, 1, 1, 21), datetime(2026, 1, 2, 8)) == 7200  # 21-22 + 07-08


def lama_dari_pesan(ms, harga_tawar, tgl_penawaran, sampai=None):
    """Inti _lama_konsep untuk SATU chat. ms = [(datetime lokal, dari_kami, teks)] urut waktu; tgl_penawaran 'YYYY-MM-DD'.
    Dipakai juga setoran Konsep CRM (/opt/konsep-chat) dengan pesan dari cache lokalnya. None = pesan harga tak ditemukan.
    sampai (datetime, 4 Des 2026): chat BELUM diberi harga → hitung dari awal diskusi sampai `sampai` (kini), termasuk
    tunggu yang masih berjalan; harga_tawar/tgl_penawaran diabaikan. contoh[1] None = belum dibalas/dikabari."""
    if sampai is None:
        h, tgl = harga_tawar, date.fromisoformat(tgl_penawaran)
        jt = f'{h / 1e6:g}'
        pola = {f'{h:,}'.replace(',', '.'), f'{h:,}', str(h), f'{h // 1000}rb', f'{h // 1000} rb', f'{h // 1000}k'} | \
               {f'{a}{b}' for a in (jt, jt.replace('.', ',')) for b in (' j', 'j')}
        harga = next((w for w, kami, t in ms if kami and w.date() >= tgl - timedelta(days=1) and any(p in t.lower() for p in pola)), None) \
            or next((w for w, kami, t in ms if kami and w.date() == tgl and re.search(r'rp|harga|biaya|juta|jt', t, re.I)), None)
    else:
        harga = sampai
    if not harga:
        return None
    ss = [m for m in ms if m[0] <= harga]
    if not ss:
        return None
    i = len(ss) - 1
    while i > 0 and not ((ss[i][0] - ss[i - 1][0]).days >= 7 and not ss[i][1]):
        i -= 1
    ss = ss[i:]
    tim = klien = 0
    terlama, contoh = 0, None
    t0, nunggu, sejak = ss[0][0], not ss[0][1], (ss[0][0], 'klien', ss[0][2])
    for w, kami, t in ss[1:]:
        if nunggu:
            tim += _detik_jam_kerja(t0, w)
        else:
            klien += (w - t0).total_seconds()
        if kami:
            if nunggu and _detik_jam_kerja(sejak[0], w) > terlama:
                terlama, contoh = _detik_jam_kerja(sejak[0], w), (sejak[0], w, sejak[1], sejak[2])
            nunggu = bool(JANJI_TIM_RE.search(t)) and not BUKAN_JANJI_RE.search(t)
            if nunggu:
                j = JANJI_TIM_RE.search(t)
                sejak = (w, 'tim', ('…' if j.start() > 60 else '') + t[max(0, j.start() - 60):j.end() + 25].strip())
        elif not nunggu and not TUTUP_KLIEN_RE.search(t.strip()):
            nunggu, sejak = True, (w, 'klien', t)
        t0 = w
    if sampai is not None and sampai > t0:   # ekor: dari pesan terakhir sampai kini
        if nunggu:
            tim += _detik_jam_kerja(t0, sampai)
            if _detik_jam_kerja(sejak[0], sampai) > terlama:
                terlama, contoh = _detik_jam_kerja(sejak[0], sampai), (sejak[0], None, sejak[1], sejak[2])
        else:
            klien += (sampai - t0).total_seconds()
    return {'awal': ss[0][0], 'harga': harga, 'total': (harga - ss[0][0]).total_seconds() / 3600,
            'tim': tim / 3600, 'klien': klien / 3600, 'terlama': terlama / 3600, 'contoh': contoh}


def _lama_konsep(d):
    """{nomor: {...}} lama diskusi chat konsep dari pesan klien pertama sampai pesan harga (perekam WA), dipisah
    klien menunggu tim vs tim menunggu klien (arahan user 3 Nov: yang boleh lama hanya jawaban klien).
    - Pesan harga = pesan tim pertama sejak H-1 tgl_penawaran yang memuat angka harga_ditawarkan
      (2.500.000 / 2,5 jt / 2500rb ...); cadangan: pesan tim di tgl_penawaran yang menyebut Rp/harga/biaya.
    - Awal diskusi = pesan klien pertama sesudah jeda >=7 hari terakhir sebelum pesan harga (klien lama tidak
      dihitung dari chat pertamanya berbulan-bulan lalu).
    - Klien menunggu tim: dari pesan klien yang belum dibalas sampai pesan tim berikutnya, dan sesudah pesan tim
      berisi janji (JANJI_TIM_RE) sampai pesan tim berikutnya. Selebihnya tim menunggu klien.
    - Klien menunggu tim (dan tunggu terlama) hanya jam kerja 07.00-22.00; tim menunggu klien & total jam kalender."""
    tw = [x for x in d if x.get('tgl_penawaran') and x.get('harga_ditawarkan')]
    lokal = lambda s: datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone().replace(tzinfo=None)  # noqa: E731
    pesan = {}
    for akun in {x['akun'] for x in tw if x.get('akun')}:
        xs = [x for x in tw if x.get('akun') == akun]
        try:
            ps = _pesan_rekam(akun, min(lokal(x['chat_pertama']).date() for x in xs), max(date.fromisoformat(x['tgl_penawaran']) for x in xs))
        except Exception:  # noqa: BLE001 — perekam tak terjangkau: kanal ini tanpa data lama
            continue
        for m in ps:
            pesan.setdefault((akun, m['n']), []).append((datetime.fromisoformat(m['w'][:19]), m['kami'], m['t']))
    hasil = {}
    for x in tw:
        ms = sorted(pesan.get((x.get('akun'), x['nomor'])) or [], key=lambda m: m[0])
        L = lama_dari_pesan(ms, x['harga_ditawarkan'], x['tgl_penawaran'])
        if L:
            hasil[x['nomor']] = L
    return hasil

HOSTING_BESAR_RE = re.compile(r'hosting\s*(?:lebih besar|unlimited|\d+(?:[.,]\d+)?\s*(?:gb|tb)\b|(?:[3-9]\d\d|\d{4,})\s*mb\b)', re.I)
HARGA_KONSEP_RE = re.compile(r'biaya|harga|total', re.I)


# jenis follow up AM, urutan = prioritas tampil; pesan AM satu nomor sehari boleh masuk >1 jenis
JENIS_FU_AM = (('Tambah hosting', re.compile(r'hosting|kapasitas|overused|\bspace\b|\d+\s*(?:mb|gb)\b', re.I)),
               ('Perpanjangan', re.compile(r'perpanjang|masa aktif|nonaktif|aktifkan kembali', re.I)),
               ('Domain', re.compile(r'(?:nama|pembelian|beli|ganti|penggantian(?: nama)?) domain|domain\W+\S+ (?:ini )?(?:sudah digunakan|tersedia)', re.I)),
               ('Email domain', re.compile(r'e-?mail', re.I)),
               ('Google Maps', re.compile(r'google ?maps|google bisnis|rating|ulasan', re.I)),
               ('Google AdSense', re.compile(r'adsense', re.I)),
               ('Sosmed', re.compile(r'sosmed|media sosial|media social|instagram|facebook|tiktok', re.I)),
               ('Iklan', re.compile(r'iklan|deposit|\bads\b', re.I)),
               ('Legalitas usaha', re.compile(r'pendirian|legalitas|\bNIB\b', re.I)),
               ('Verifikasi kode (Google)', re.compile(r'kode verifikasi|kode (?:yang )?masuk|kode berawalan', re.I)),
               ('Desain grafis', re.compile(r'kemasan|logo|canva|banner|brosur|kartu nama|company profile', re.I)),
               ('Pembuatan / redesign', re.compile(r'pembuatan|redesain|redesign|desain|paket [efg]\b|upgrade|apk|aplikasi|form pemesanan|pemesanan web', re.I)),
               ('Update web', re.compile(r'update|perbarui|ubah isi|upload produk', re.I)),
               ('Cek kendala / bantuan', re.compile(r'kendala|terhubung dengan (?:tim|ti+m)|dapat kami bantu|panduan|revisi|screenshot|normal|'
                                                    r'kami cek|login|refresh|tidak bisa diakses|eror|error', re.I)),
               ('Tagihan pembayaran', re.compile(r'pembayaran|invoice|rekening|transfer', re.I)))
BALASAN_AM_RE = re.compile(r'^\W*(?:baik|terima ?kasih|sama-sama|siap|oke?|benar)\b', re.I)   # AM menjawab chat kemarin, bukan follow up
JENIS_DEAL_AM = {'Tambah Space': 'Tambah hosting', 'Perpanjangan': 'Perpanjangan', 'Jasa Buat Email': 'Email domain',
                 'Jasa buat google maps': 'Google Maps', 'Jasa rating google maps': 'Google Maps', 'Jasa Buat Akun Sosmed': 'Sosmed',
                 'Pembuatan': 'Pembuatan / redesign', 'Redesign': 'Pembuatan / redesign', 'Jasa Update Web': 'Update web'}


def _nomor62(t):
    d = re.sub(r'\D', '', t or '')
    return '62' + d[1:] if d.startswith('0') else d


def metrik_am_followup(mulai):
    """Data AM (Dini, wa-am). Follow up = nomor yang hari itu disapa AM lebih dulu (pesan pertama hari itu dari AM, bukan
    pengingat otomatis); jenis dari isi pesan AM hari itu. Deal = transaksi halaman Lead AM CRM (staff Dini) per tgl_masuk."""
    try:
        r = subprocess.run([API_SH, f'/api/api/laporan/lead_am?am=Dini&per_page=10000&dari={mulai.isoformat()}&sampai={date.today().isoformat()}'],
                           capture_output=True, text=True, timeout=120)
        deal = json.loads(r.stdout.splitlines()[0])['data']['data']
    except Exception as e:  # noqa: BLE001
        return {'galat': f'CRM lead_am: {str(e)[:200]}'}
    try:
        ms = _pesan_rekam('wa-am', mulai, date.today())
    except Exception as e:  # noqa: BLE001
        return {'galat': f'perekam wa-am: {str(e)[:200]}'}
    hari = {}
    for m in ms:
        if m['n'] in NOMOR_KANTOR_REKAM:
            continue
        hari.setdefault((m['w'][:10], m['n']), []).append(m)
    fu = {}   # (tgl, nomor) → set jenis
    for (tgl, n), xs in hari.items():
        kami = [x for x in xs if x['kami'] and x['t'] and not PENGINGAT_RE.search(x['t'])]
        if not kami or not xs[0]['kami'] or PENGINGAT_RE.search(xs[0]['t'] or '') or BALASAN_AM_RE.search(xs[0]['t'] or ''):
            continue                                     # klien yang memulai / AM menjawab chat kemarin = layanan, bukan follow up
        teks = ' '.join(x['t'] for x in kami)
        js = {j for j, rx in JENIS_FU_AM if rx.search(teks)}
        if js - {'Cek kendala / bantuan', 'Tagihan pembayaran'}:   # keduanya jenis cadangan: hanya bila tanpa penawaran lain
            js -= {'Cek kendala / bantuan', 'Tagihan pembayaran'}
        if js:                                           # tanpa jenis = obrolan tanpa penawaran/tagihan, bukan follow up
            fu[(tgl, n)] = js
    fu_nomor = {}
    for tgl, n in fu:
        fu_nomor.setdefault(n, []).append(tgl)
    biaya_am = {}   # nomor → [(tgl, teks)] pesan AM yang menyebut biaya, untuk merinci deal CRM "Lain-lain"
    for m in ms:
        if m['kami'] and m['t'] and re.search(r'biaya|rp\.?\s?\d', m['t'], re.I):
            biaya_am.setdefault(m['n'], []).append((m['w'][:10], m['t']))
    for x in deal:
        nos = {_nomor62(p) for p in re.split(r'[,/;]', f"{x.get('wa') or ''},{x.get('hp') or ''}") if len(re.sub(r'\D', '', p)) >= 9}
        x['_jenis'] = JENIS_DEAL_AM.get(x['jenis'])
        if not x['_jenis']:
            t = x['tgl_masuk'][:10]
            teks = [tk for n in nos for w, tk in biaya_am.get(n, []) if 0 <= (date.fromisoformat(t) - date.fromisoformat(w)).days <= 7]
            x['_jenis'] = next((j for tk in reversed(teks) for j, rx in JENIS_FU_AM
                                if j not in ('Tagihan pembayaran', 'Cek kendala / bantuan') and rx.search(tk)), f"{x['jenis']} (CRM)")
        t = x['tgl_masuk'][:10]   # deal dari FU = nomornya di-follow up AM dalam 30 hari sebelum tgl masuk
        x['_dari_fu'] = any(any(0 <= (date.fromisoformat(t) - date.fromisoformat(f)).days <= 30 for f in fu_nomor.get(n, [])) for n in nos)
    urut = [j for j, _ in JENIS_FU_AM]
    kunci_minggu = lambda t: (date.fromisoformat(t) - timedelta(days=date.fromisoformat(t).weekday())).isoformat()   # noqa: E731
    rp = lambda v: f"Rp{v / 1e6:.2f} jt".replace('.', ',') if v else '–'   # noqa: E731
    tgl_id = lambda d: f'{d.day} {BULAN_ID[d.month - 1]}'   # noqa: E731

    def rekap(kunci, sejak):
        """{periode: {jenis: [follow up, deal, deal dari FU, nominal]}} + total follow up unik per periode."""
        g, tot = {}, {}
        for (tgl, _), js in fu.items():
            if tgl >= sejak:
                tot[kunci(tgl)] = tot.get(kunci(tgl), 0) + 1
                for jn in js:
                    g.setdefault(kunci(tgl), {}).setdefault(jn, [0, 0, 0, 0])[0] += 1
        for x in deal:
            if x['tgl_masuk'][:10] >= sejak:
                a = g.setdefault(kunci(x['tgl_masuk'][:10]), {}).setdefault(x['_jenis'], [0, 0, 0, 0])
                a[1] += 1
                a[2] += x['_dari_fu']
                a[3] += float(x.get('biaya') or 0)
        return g, tot

    def baris(kunci, sejak, label):
        g, tot = rekap(kunci, sejak)
        out = []
        for k in sorted(g, reverse=True):
            jj = sorted(g[k], key=lambda jn: urut.index(jn) if jn in urut else 99)
            for i, jn in enumerate(jj):
                a = g[k][jn]
                out.append([label(k) if i == 0 else '', jn, a[0], a[1], a[2], rp(a[3])])
            out.append(['', 'Total (follow up unik)', tot.get(k, 0), sum(a[1] for a in g[k].values()),
                        sum(a[2] for a in g[k].values()), rp(sum(a[3] for a in g[k].values()))])
        return out

    hari_ini = date.today()
    kolom = ['Periode', 'Jenis', 'Follow up', 'Deal', 'Deal dari FU', 'Nominal deal']
    harian = baris(lambda t: t, (hari_ini - timedelta(days=6)).isoformat(),
                   lambda k: f"{HARI_ID[date.fromisoformat(k).weekday()][:3]} {date.fromisoformat(k).day:02d} {BULAN_ID[date.fromisoformat(k).month - 1]}")
    mingguan = baris(kunci_minggu, (hari_ini - timedelta(days=hari_ini.weekday(), weeks=7)).isoformat(),
                     lambda k: f'{tgl_id(date.fromisoformat(k))}–{tgl_id(date.fromisoformat(k) + timedelta(days=6))}')
    bulanan = baris(lambda t: t[:7], mulai.isoformat(), lambda k: f"{BULAN_ID[int(k[5:]) - 1]} {k[:4]}")
    awal30 = (hari_ini - timedelta(days=29)).isoformat()
    fu30 = sum(1 for (t, _) in fu if t >= awal30)
    d30 = [x for x in deal if x['tgl_masuk'][:10] >= awal30]
    hari_fu = {t for (t, _) in fu if t >= awal30 and date.fromisoformat(t).weekday() < 6}
    rata = fu30 / len(hari_fu) if hari_fu else 0
    nom30 = sum(float(x.get('biaya') or 0) for x in d30)
    return {'judul': 'Data AM: follow up dan deal per jenis (Dini, wa-am)',
            'ringkas': (f'30 hari terakhir: {fu30} follow up dimulai AM (rata-rata {rata:.0f} per hari kerja), {len(d30)} deal '
                        f'{rp(nom30)}, {sum(x["_dari_fu"] for x in d30)} deal dari nomor yang di-follow up AM.'),
            'sorot': [{'label': 'Follow up / hari kerja (30 hr)', 'nilai': round(rata)}, {'label': 'Deal 30 hari', 'nilai': len(d30)},
                      {'label': 'Deal dari FU', 'nilai': sum(x['_dari_fu'] for x in d30)}, {'label': 'Nominal 30 hari', 'nilai': rp(nom30)}],
            'tabel': [{'judul': 'Harian, 7 hari terakhir (per jenis)', 'kolom': kolom, 'kanan': [2, 3, 4, 5], 'baris': harian},
                      {'judul': 'Mingguan, Senin–Minggu (per jenis)', 'kolom': kolom, 'kanan': [2, 3, 4, 5], 'baris': mingguan},
                      {'judul': 'Bulanan (per jenis)', 'kolom': kolom, 'kanan': [2, 3, 4, 5], 'baris': bulanan}],
            'ket': 'Follow up = nomor yang hari itu disapa AM lebih dulu di wa-am (pesan pertama hari itu dari AM; bukan pengingat '
                   'masa aktif otomatis dan bukan jawaban atas chat kemarin seperti "Baik/Terima kasih"); 1 nomor 1 hari = 1 follow up. '
                   'Jenis dibaca dari isi pesan AM hari itu, 1 follow up bisa >1 jenis, jadi baris Total memakai follow up unik; Cek kendala/bantuan '
                   'dan Tagihan pembayaran hanya dipakai bila pesan tidak berisi penawaran jenis lain. '
                   'Sapaan tanpa penawaran/tagihan/bantuan (±0,7%) tidak dihitung. Deal = transaksi halaman Lead AM CRM (staff Dini) '
                   'menurut tanggal masuk; transaksi CRM berjenis "Lain-lain" dirinci dari pesan biaya AM 7 hari sebelumnya. '
                   'Deal dari FU = nomor WA/HP transaksi itu di-follow up AM dalam 30 hari sebelumnya.'}


UKURAN_HOSTING_RE = re.compile(r'hosting\s*\(?\s*(unlimited|\d+(?:[.,]\d+)?\s*(?:mb|gb|tb)\b)', re.I)
BUKAN_BIAYA_RE = re.compile(r'perpanjang|/\s?th|/\s?tahun|per ?tahun|\bdp\b|pelunasan|kekurangan|sudah masuk', re.I)


def nominal_hosting(pesan_tim):
    """Biaya pembuatan per pilihan hosting yang ditawarkan, dari pesan tim (urut waktu; tawaran terakhir per ukuran menang).
    Blok berisi satu ukuran: angka terbesar di blok (total); blok berisi beberapa ukuran: dipasangkan per baris.
    Baris perpanjangan/DP/pelunasan dan angka < Rp1 jt diabaikan. Hasil {ukuran: rupiah}."""
    ukuran = lambda t: [re.sub(r'\s', '', x).upper().replace(',', '.').replace('UNLIMITED', 'Unlimited')   # noqa: E731
                        for x in UKURAN_HOSTING_RE.findall(t)]
    biaya = lambda t: [v for v in _rupiah_semua(t) if v >= 1_000_000]   # noqa: E731
    hasil = {}
    for teks in pesan_tim:
        for blok in re.split(r'\n\s*\n|\n(?=[ \t*]*(?:pilihan\b|\d[.)] ))', teks, flags=re.I):
            baris = [b for b in blok.split('\n') if not BUKAN_BIAYA_RE.search(b)]
            semua, v = set(ukuran('\n'.join(baris))), biaya('\n'.join(baris))
            sepasang = {}
            if len(semua) == 1 and v:   # satu ukuran per blok: angka terbesar = total tawaran ukuran itu
                sepasang[semua.pop()] = max(v)
            else:
                for b in baris:
                    u, x = ukuran(b), biaya(b)
                    if len(set(u)) == 1 and x:
                        sepasang[u[0]] = max(x)
                    elif len(u) > 1 and len(u) == len(x):
                        sepasang.update(zip(u, x))
            hasil.update(sepasang)
    return hasil


def metrik_konsep_hosting(mulai):
    """Arahan Muh 5 Nov: web konsep ditawari pilihan hosting lebih besar. Chat konsep (halaman Konsep CRM) yang menerima
    pesan harga dari tim sejak `mulai`; hosting besar = pesan tim sejak `mulai` menyebut hosting >250 MB/GB/unlimited/"lebih besar"."""
    try:
        r = subprocess.run([API_SH, '/api/api/konsep-chat?per_page=200'], capture_output=True, text=True, timeout=120)
        d = json.loads(r.stdout.splitlines()[0])['data']
    except Exception as e:  # noqa: BLE001
        return {'galat': f'CRM konsep-chat: {str(e)[:200]}'}
    pesan = {}
    for akun in {x['akun'] for x in d if x.get('akun')}:
        try:
            for m in _pesan_rekam(akun, mulai, date.today()):
                if m['kami'] and m['t']:
                    pesan.setdefault((akun, m['n']), []).append(m)
        except Exception:  # noqa: BLE001 — perekam tak terjangkau: kanal ini dilewati
            continue
    baris, ya = [], 0
    for x in d:
        ms = sorted(pesan.get((x.get('akun'), x['nomor'])) or [], key=lambda m: m['w'])
        harga = next((m for m in ms if HARGA_KONSEP_RE.search(m['t']) and any(v >= 1_000_000 for v in _rupiah_semua(m['t']))), None)
        if not harga:
            continue
        besar = next((m for m in ms if HOSTING_BESAR_RE.search(m['t'])), None)
        ya += bool(besar)
        if besar:
            biaya = nominal_hosting([m['t'] for m in ms])
            tawaran = ' · '.join(f'{u} {_rp(v)}' for u, v in sorted(biaya.items(), key=lambda x: x[1])) \
                or 'disebut tanpa nominal'
        judul = re.sub(r'^Rangkuman (Website |Aplikasi Android |Aplikasi )?Konsep ', '', x.get('rangkuman_judul') or '') or '-'
        baris.append([x['nomor'], judul if len(judul) <= 40 else judul[:38] + '…', x.get('akun') or '–', harga['w'][5:16].replace('T', ' '),
                      f"Rp{x['harga_ditawarkan']:,}".replace(',', '.') if x.get('harga_ditawarkan') else '–',
                      'Ya' if besar else 'Tidak', tawaran if besar else '–', HASIL_KONSEP.get(x.get('hasil'), x.get('hasil') or '-')])
    baris.sort(key=lambda b: b[3], reverse=True)
    n = len(baris)
    tgl = f'{mulai.day} {BULAN_ID[mulai.month - 1]}'
    pct = lambda a: round(100 * a / n) if n else 0   # noqa: E731
    return {'judul': 'Web konsep: ditawari hosting lebih besar',
            'ringkas': (f'Sejak {tgl}: {n} chat konsep diberi harga, {ya} ditawari hosting lebih besar ({pct(ya)}%), '
                        f'{n - ya} tidak ({pct(n - ya)}%).') if n else f'Sejak {tgl} belum ada chat konsep yang diberi harga.',
            'angka': [_angka('Ditawari hosting lebih besar', None, pct(ya), '%', 'naik', f'{ya} dari {n} chat konsep yang diberi harga')],
            'sorot': [{'label': 'Diberi harga', 'nilai': n}, {'label': 'Ditawari hosting besar', 'nilai': ya},
                      {'label': 'Tidak ditawari', 'nilai': n - ya, 'buruk': n - ya > 0}],
            'tabel': [{'judul': f'Chat konsep diberi harga sejak {tgl} (terbaru dulu)',
                       'kolom': ['Nomor WA', 'Konsep', 'Kanal', 'Pesan harga', 'Harga', 'Hosting besar', 'Hosting ditawarkan (biaya pembuatan)', 'Hasil'],
                       'kanan': [4], 'baris': baris}],
            'ket': 'Chat = halaman Konsep new-vd (wa1/wa-meta). Diberi harga = sejak tanggal mulai ada pesan tim yang memuat '
                   'biaya/harga/total dan angka minimal Rp1 jt. Hosting besar = sejak tanggal mulai ada pesan tim yang menyebut '
                   'hosting lebih dari 250 MB (mis. 1 GB, 500 MB, unlimited) atau "hosting lebih besar". Harga = harga terakhir '
                   'yang dicatat di halaman Konsep. Hosting ditawarkan = biaya pembuatan per ukuran hosting dari pesan tim (tawaran '
                   'terakhir per ukuran; biaya perpanjangan dan DP tidak dihitung; dibaca otomatis, cek chat bila ragu). '
                   'Instruksi 27 Nov: tawarkan pilihan hosting sampai ±Rp7 jt.'}


LANGGANAN_CLAUDE_BLN = 4_000_000   # Max 20x akun 1 (bantuanvdc) ±$200 + pajak, kata Muh 12 Nov
USD_PER_PERSEN = 17.8              # setara API per 1% jatah mingguan Max 20x; diukur mini PC (crm-sync jatah-claude.json) Okt–Nov 16,9–19,8
RP_PER_USD = LANGGANAN_CLAUDE_BLN * 12 / 52 / (100 * USD_PER_PERSEN)   # ±Rp500: biaya langganan per $1 setara API


def _rp_jt(v):
    return f'Rp{v / 1e6:.2f} jt'.replace('.', ',')


def _rp_rb(v):
    return f'Rp{round(v / 1000):,} rb'.replace(',', '.')


def _rp(v):
    return f'Rp{round(v):,}'.replace(',', '.')


def metrik_konsep_token(mulai):
    """Bahan meeting Toro 10 Nov: biaya token Claude untuk mengecek konsep, sebagai dasar harga konsep.
    Cek konsep = laravel-brief (rangkuman/PRD/estimasi/preview per project installer) + konsep-chat (rangkum & status chat).
    Pembangunan dihitung terpisah: laravel-agen (aplikasi custom) + installer WordPress (desain-claude, permintaan-claude,
    paket-g-*, dll.) yang domainnya = nama_web order konsep. Dikerjakan manual di sesi Claude Code tidak tercatat per project."""
    brief, agen, chat, awal = collections.defaultdict(float), collections.defaultdict(float), collections.defaultdict(float), {}
    try:
        r = subprocess.run([API_SH, '/api/api/konsep-chat?per_page=200'], capture_output=True, text=True, timeout=120)
        kc = {x['proyek_slug']: x for x in json.loads(r.stdout.splitlines()[0])['data'] if x.get('proyek_slug')}
    except Exception:  # noqa: BLE001 — tanpa CRM kolom hasil kosong
        kc = {}
    web = {(x.get('order') or {}).get('nama_web'): p for p, x in kc.items() if (x.get('order') or {}).get('nama_web')}
    with open(AI_USAGE) as f:
        for l in f:
            if '"laravel-' not in l and '"konsep-chat"' not in l and not any(f'"{w}"' in l for w in web):
                continue
            try:
                d = json.loads(l)
            except ValueError:
                continue
            s, p, usd, bln = d.get('script'), d.get('domain') or '', d.get('biaya_usd') or 0, d['ts'][:7]
            if s == 'laravel-brief' and p.startswith('project-'):
                brief[p] += usd
                awal[p] = min(awal.get(p, d['ts'][:10]), d['ts'][:10])
            elif p.startswith('project-'):   # laravel-agen, laravel-kemiripan: sama dengan /token/proyek
                agen[p] += usd
            elif s == 'konsep-chat':
                chat[bln] += usd
            elif p in web:
                agen[web[p]] += usd
    bulan = sorted({t[:7] for t in awal.values() if t >= mulai.isoformat()})
    ringkas_bln, tb_bln = [], []
    for b in bulan:
        ps = [p for p, t in awal.items() if t[:7] == b]
        rp_brief = sum(brief[p] for p in ps) * RP_PER_USD
        rp_chat = chat.get(b, 0) * RP_PER_USD
        order = _konsep_bulan(b)
        dib = [p for p in ps if agen[p] > 0]
        rp_agen = sum(agen[p] for p in dib) * RP_PER_USD
        tot = rp_brief + rp_chat
        tb_bln.append([f'{BULAN_ID[int(b[5:]) - 1]} {b[:4]}', len(ps), _rp(rp_brief), _rp(rp_chat) if rp_chat else '–',
                       _rp(tot), _rp(tot / len(ps)), len(order), _rp(tot / len(order)) if order else '–',
                       f'{len(dib)} · {_rp(rp_agen / len(dib))}' if dib else '–'])
        ringkas_bln.append((b, len(ps), tot, len(order)))
    # 30 hari terakhir = biaya sesudah penghematan model (Sonnet & cache brief sejak ±19 Okt)
    batas = (date.today() - timedelta(days=30)).isoformat()
    baru = [p for p, t in awal.items() if t >= batas]
    hari_chat = (date.today() - date(2026, 11, 2)).days or 1        # konsep-chat baru tercatat sejak 2 Nov
    chat_per_konsep = sum(chat.values()) * RP_PER_USD / max(1, len([p for p, t in awal.items() if t >= '2026-11-02']))
    brief_baru = [brief[p] * RP_PER_USD for p in baru]
    med = statistics.median(brief_baru) if brief_baru else 0
    rata = statistics.mean(brief_baru) if brief_baru else 0
    deal_baru = [p for p in baru if (kc.get(p) or {}).get('hasil') == 'deal']
    cek_per_deal = (sum(brief_baru) + chat_per_konsep * len(baru)) / len(deal_baru) if deal_baru else None
    dibangun = [agen[p] * RP_PER_USD for p in agen if agen[p] > 0 and (kc.get(p) or {}).get('hasil') == 'deal']
    bangun_baru = sum(agen[p] for p in baru) * RP_PER_USD
    porsi = round(100 * (sum(brief_baru) + chat_per_konsep * len(baru) + bangun_baru) / LANGGANAN_CLAUDE_BLN, 1)
    hasil = {'judul': 'Biaya token cek konsep (dasar harga konsep)',
             'ringkas': (f'Dihitung dari langganan Claude {_rp(LANGGANAN_CLAUDE_BLN)}/bulan: 30 hari terakhir konsep memakai ±{str(porsi).replace(".", ",")}% '
                         f'(cek + bangun ≈ {_rp(porsi * LANGGANAN_CLAUDE_BLN / 100)}). '
                         f'{len(baru)} konsep dicek; biaya cek per konsep rata-rata {_rp(rata + chat_per_konsep)} '
                         f'(median brief {_rp(med)} + pantau chat ±{_rp(chat_per_konsep)}). '
                         + (f'{len(deal_baru)} jadi order → biaya cek semua konsep dibagi order = {_rp(cek_per_deal)} per order. ' if deal_baru else '')
                         + (f'Membangun aplikasi konsep yang deal rata-rata {_rp(statistics.mean(dibangun))} per project.' if dibangun else '')),
             'angka': [_angka('Biaya cek per konsep (30 hr)', None, round(rata + chat_per_konsep), 'Rp', 'turun'),
                       _angka('Biaya cek konsep per order (30 hr)', None, round(cek_per_deal) if cek_per_deal else None, 'Rp', 'turun'),
                       _angka('Porsi konsep dari langganan Claude (30 hr)', None, porsi, '%', None, f'cek + bangun dari {_rp(LANGGANAN_CLAUDE_BLN)}/bulan')],
             'sorot': [{'label': 'Konsep dicek 30 hr', 'nilai': len(baru)}, {'label': 'Deal', 'nilai': len(deal_baru)},
                       {'label': 'Bangun aplikasi / project', 'nilai': _rp(statistics.mean(dibangun)) if dibangun else '–'}],
             'tabel': [{'judul': 'Per bulan (bulan = project konsep pertama dibuat di installer)',
                        'kolom': ['Bulan', 'Konsep masuk', 'Cek konsep (brief)', 'Pantau chat konsep', 'Total cek', 'Cek per konsep',
                                  'Order konsep CRM', 'Cek per order', 'Dibangun · per project'],
                        'kanan': [1, 2, 3, 4, 5, 6, 7], 'baris': tb_bln}],
             'ket': (f'Biaya = porsi langganan Claude, bukan harga API. Langganan {_rp(LANGGANAN_CLAUDE_BLN)}/bulan (Max 20x) '
                     f'= {_rp(LANGGANAN_CLAUDE_BLN * 12 / 52)}/minggu untuk 100% jatah mingguan (akun ini selalu habis 100%). '
                     f'1% jatah ≈ US${USD_PER_PERSEN} pemakaian setara API (diukur di mini PC), jadi $1 pemakaian ≈ {_rp(RP_PER_USD)}. '
                     'Biaya tiap panggilan = biaya_usd di usage.jsonl × angka itu. Cek konsep = laravel-brief + konsep-chat '
                     '(konsep-chat tercatat sejak 2 Nov). Cek per order = semua biaya cek (termasuk konsep yang tidak jadi) dibagi '
                     'jumlah order. Bangun = laravel-agen + laravel-kemiripan + installer WordPress (domain = nama web order); '
                     'dikerjakan manual di sesi Claude Code atau belum mulai = –. Sejak ±19 Okt brief pakai Sonnet + cache; '
                     'pakai angka 30 hari terakhir.')}
    assert all(len(r) == 9 for r in tb_bln)
    return hasil


def metrik_konsep_order(mulai):
    """Bahan meeting Toro 10 Nov: order pembuatan (laporan/pembuatan CRM) konsep vs non-konsep per bulan; konsep
    menaikkan rata-rata order. Order besar = dibayar ≥ Rp1,5 jt."""
    besar_min = 1_500_000
    bln, d = [], mulai.replace(day=1)
    while d <= date.today():
        bln.append(d.strftime('%Y-%m'))
        d = (d + timedelta(days=32)).replace(day=1)
    tb, besar = [], []
    for b in bln:
        try:
            semua = _crm_cache(f'pembuatan:{b}', f'/api/api/laporan/pembuatan_bulanan/detail?bulan={b}&periode=total',
                               6 * 3600 if b == bln[-1] else 30 * 86400)['data']
            kon = {o['id'] for o in _konsep_bulan(b)}
        except Exception as e:  # noqa: BLE001
            return {'galat': f'CRM pembuatan {b}: {str(e)[:200]}'}
        k = [o for o in semua if o['id'] in kon]
        n = [o for o in semua if o['id'] not in kon]
        rata = lambda xs: _rp_rb(statistics.mean(o['dibayar'] for o in xs)) if xs else '–'   # noqa: E731
        bk = [o for o in k if o['dibayar'] >= besar_min]
        bn = [o for o in n if o['dibayar'] >= besar_min]
        tb.append([f'{BULAN_ID[int(b[5:]) - 1]} {b[:4]}', len(semua), rata(semua), len(k), rata(k), len(n), rata(n),
                   f'{len(bk)} dari {len(bk) + len(bn)}', _rp_jt(sum(o['dibayar'] for o in k))])
        if b == bln[-1]:
            besar = sorted(bk + bn, key=lambda o: o['tgl_masuk'], reverse=True)
            ini = (len(semua), len(k), len(bk), len(bn), sum(o['dibayar'] for o in semua), sum(o['dibayar'] for o in k))
    nm = f'{BULAN_ID[date.today().month - 1]} (s.d. tgl {date.today().day})'
    baris_besar = [[o['tgl_masuk'], o['nama_web'], f"Rp{o['dibayar']:,}".replace(',', '.'), 'Ya' if o['id'] in kon else 'Tidak',
                    o.get('paket') or '–', o.get('via') or '–', o.get('kata_kunci') or o.get('kk_ads') or '–'] for o in besar]
    tot, nk, bk, bn, rp, rpk = ini
    return {'judul': 'Order pembuatan: konsep vs non-konsep (laporan/pembuatan)',
            'ringkas': (f'{nm}: {tot} order pembuatan, {nk} konsep. Order ≥Rp1,5 jt: {bk + bn}, {bk} di antaranya konsep. '
                        f'Konsep = {round(100 * nk / tot) if tot else 0}% order tapi {round(100 * rpk / rp) if rp else 0}% nominal.'),
            'angka': [_angka('Order ≥1,5 jt yang konsep', None, round(100 * bk / (bk + bn)) if bk + bn else None, '%', 'naik',
                             f'{bk} dari {bk + bn} order bulan ini')],
            'sorot': [{'label': 'Order konsep bulan ini', 'nilai': nk}, {'label': 'Order ≥1,5 jt', 'nilai': bk + bn},
                      {'label': '≥1,5 jt non-konsep', 'nilai': bn}],
            'tabel': [{'judul': 'Per bulan (dibayar, laporan/pembuatan)',
                       'kolom': ['Bulan', 'Order', 'Rata-rata', 'Konsep', 'Rata konsep', 'Non-konsep', 'Rata non-konsep',
                                 '≥1,5 jt konsep', 'Nominal konsep'],
                       'kanan': [1, 2, 3, 4, 5, 6, 8], 'baris': tb[::-1]},
                      {'judul': f'Order ≥Rp1,5 jt bulan ini (terbaru dulu)',
                       'kolom': ['Tanggal', 'Web', 'Dibayar', 'Konsep', 'Paket', 'Via', 'Kata kunci iklan'],
                       'kanan': [2], 'baris': baris_besar}],
            'ket': 'Order = halaman Laporan > Pembuatan CRM (semua sumber), nilai = kolom dibayar. Konsep = billing dengan '
                   'toggle Web konsep (Rincian Transaksi > konsep). Kata kunci = kata kunci iklan yang tercatat di billing.'}


KAPAN_EMAIL = {   # dari config/automation.php new-vd (hari_notifikasi_*, hari_pengingat, hari_domain_expired, hari_invoice)
    'domain.renewal_notification': 'H-30, H-14, H-7, H-1 sebelum domain expired',
    'hosting.renewal_notification': 'H-30, H-14, H-7, H-1 sebelum jatuh tempo hosting',
    'invoice.created_notification': 'Saat invoice perpanjangan dibuat (H-30 jatuh tempo)',
    'invoice.payment_reminder': 'Invoice belum lunas: H-3, hari H, H+3, H+7',
    'hosting.suspend_notification': 'Saat hosting disuspend (H+1 lewat jatuh tempo)',
    'domain.expired_notification': 'H+1 dan H+7 sesudah domain expired',
    'invoice.payment_confirmation': 'Saat pembayaran diterima',
    'domain.registration_confirmation': 'Saat registrasi/transfer domain selesai',
    'domain.renewal_confirmation': 'Saat perpanjangan domain selesai',
    'hosting.welcome_email': 'Saat akun hosting dibuat',
}


def _api_json(jalur):
    r = subprocess.run([API_SH, jalur], capture_output=True, text=True, timeout=120)
    return json.loads(r.stdout.splitlines()[0])


def metrik_notif_klien(mulai):
    """Bahan meeting Toro: terminate otomatis + pengaturan & format email notifikasi ke klien (Automation new-vd,
    aktif sejak cutover WHMCS 10 Nov). Hanya membaca API CRM."""
    try:
        setel = {x['automation']: x for x in _api_json('/api/api/automation/settings')['data']}
        tpl = _api_json('/api/api/automation/email-templates')
        term7 = _api_json('/api/api/hosting/terminate-ringkasan?periode=7_hari')
        bln = [date.today().replace(day=1), (date.today().replace(day=1) - timedelta(days=1)).replace(day=1)]
        term_bln = [_api_json(f"/api/api/hosting/terminate-ringkasan?periode=bulan&bulan={b.strftime('%Y-%m')}")['ringkasan'] for b in bln]
        dari = (date.today() - timedelta(days=6)).isoformat()
        hitung = lambda j, s: _api_json(f'/api/api/automation/email-logs?per_page=1&dari={dari}&jenis={j}&status={s}')['total']  # noqa: E731
        gagal = _api_json(f'/api/api/automation/email-logs?per_page=50&dari={dari}&status=failed')['data']
    except Exception as e:  # noqa: BLE001
        return {'galat': f'CRM automation: {str(e)[:200]}'}
    aktif = lambda k: (setel.get(k) or {}).get('is_active') and (setel.get(k) or {}).get('mode') == 'nyata'  # noqa: E731
    baris_tpl, kirim, gal = [], 0, 0
    for t in tpl['data']:
        j = t['automation']
        s, f = (hitung(j, 'sent'), hitung(j, 'failed')) if aktif(j) else (0, 0)
        kirim, gal = kirim + s, gal + f
        isi = ' / '.join(x.strip() for x in t['isi'].replace('**', '').splitlines() if x.strip())
        baris_tpl.append([t['label'], KAPAN_EMAIL.get(j, '–'), 'Ya' if aktif(j) else 'Tidak', t['subjek'], isi, s, f])
    sebab = collections.Counter(re.sub(r'^.*?got code "(\d+)", with message "\d+ ', r'\1 ', g.get('error') or '')[:90].rstrip('".') for g in gagal)
    sebab_utama = sebab.most_common(1)[0][0] if sebab else ''
    t7 = term7['ringkasan']
    baris_term = [[x['tanggal'], x['domain'], x.get('customer') or '–', x.get('next_due') or '–', x['keterangan'],
                   x.get('domain_status') or '–'] for x in term7['data']]
    nama_bln = lambda b: f'{BULAN_ID[b.month - 1]} {b.year}'   # noqa: E731
    jadwal = [['Suspend hosting', f"H+1 lewat jatuh tempo, harian 01:30", 'Ya' if aktif('hosting.suspend') else 'Tidak'],
              ['Terminate hosting (akun panel dihapus)', f"H+{term7['hari_terminate']} lewat jatuh tempo, harian {term7['jam_jadwal']}",
               'Ya' if term7['otomatis_aktif'] and term7['mode'] == 'nyata' else term7['mode']],
              ['Unsuspend', 'Otomatis sesudah tagihan lunas', 'Ya' if aktif('hosting.unsuspend') else 'Tidak'],
              ['Invoice perpanjangan', 'Dibuat H-30 jatuh tempo, harian 06:10', 'Ya' if aktif('invoice.generate_renewal') else 'Tidak'],
              ['Email terminate ke klien', 'Tidak ada template: klien tidak diberi tahu saat akun dihapus', '–']]
    hasil = {'judul': 'Terminate & email notifikasi klien (Automation new-vd)',
             'ringkas': (f"Terminate otomatis {'aktif' if term7['otomatis_aktif'] else 'mati'} (H+{term7['hari_terminate']}, {term7['jam_jadwal']}): "
                         f"{t7['berhasil']} hosting di-terminate 7 hari terakhir, {term_bln[0]['berhasil']} bulan ini. "
                         f"Email 7 hari: {kirim} terkirim, {gal} gagal"
                         + (f" (sebab utama: {sebab_utama.strip()})" if gal and sebab_utama else '') + '.'),
             'angka': [_angka('Email gagal kirim (7 hari)', None, round(100 * gal / (kirim + gal)) if kirim + gal else None, '%', 'turun',
                              f'{gal} dari {kirim + gal} email')],
             'sorot': [{'label': 'Terminate 7 hari', 'nilai': t7['berhasil']}, {'label': 'Email terkirim 7 hari', 'nilai': kirim},
                       {'label': 'Email gagal 7 hari', 'nilai': gal, 'buruk': gal > 0}],
             'tabel': [{'judul': 'Pengaturan otomatis', 'kolom': ['Proses', 'Kapan', 'Aktif'], 'baris': jadwal},
                       {'judul': 'Terminate per bulan', 'kolom': ['Bulan', 'Berhasil', 'Gagal', 'Dilewati'], 'kanan': [1, 2, 3],
                        'baris': [[nama_bln(b), r['berhasil'], r['gagal'], r['dilewati']] for b, r in zip(bln, term_bln)]},
                       {'judul': f"Email notifikasi ke klien (pengirim {tpl.get('pengirim') or '–'}; jumlah 7 hari terakhir)",
                        'kolom': ['Email', 'Kapan dikirim', 'Aktif', 'Subjek', 'Isi', 'Terkirim', 'Gagal'], 'kanan': [5, 6],
                        'baris': baris_tpl},
                       {'judul': 'Hosting di-terminate 7 hari terakhir', 'kolom': ['Tanggal', 'Domain', 'Klien', 'Jatuh tempo', 'Keterangan', 'Status domain'],
                        'baris': baris_term}],
             'ket': 'Sumber: menu Automation & Hosting new-vd (API baca saja). WHMCS berhenti suspend/terminate/kirim email ke klien '
                    'sejak 7 Nov; sejak cutover 10 Nov semuanya dari new-vd (AUTOMATION_AKTIF). Isi email = template bawaan '
                    '(variabel {nama}, {domain}, dst. diisi otomatis). Gagal = SMTP menolak; lihat menu Automation > Email Logs.'}
    assert all(len(r) == 7 for r in baris_tpl)
    return hasil


def metrik_konsep_halaman(mulai):
    """Halaman Konsep CRM (chat konsep wa1/wa-meta): penawaran, telepon/meeting, hasil, order, tautan ke installer."""
    try:
        r = subprocess.run([API_SH, '/api/api/konsep-chat?per_page=200'], capture_output=True, text=True, timeout=120)
        d = json.loads(r.stdout.splitlines()[0])['data']
    except Exception as e:  # noqa: BLE001
        return {'galat': f'CRM konsep-chat: {str(e)[:200]}'}
    rp = lambda v: '–' if not v else f"Rp{v:,}".replace(',', '.')  # noqa: E731
    juta = lambda v: f'Rp{v / 1e6:.2f} jt'.replace('.', ',')  # noqa: E731
    n = {h: [x for x in d if x.get('hasil') == h] for h in HASIL_KONSEP}
    tawar = [x for x in d if x.get('harga_ditawarkan')]
    deal = n['deal']
    meet = [x for x in d if x.get('meeting')]
    lewat = [x for x in tawar if x['harga_ditawarkan'] > KONSEP_MAKS]
    tanpa_proyek = [x for x in d if not x.get('proyek_slug')]
    konversi = round(100 * len(deal) / len(tawar)) if tawar else 0
    urut = ('deal', 'nego', 'menunggu_rapat', 'menunggu_klien', 'dana_belum_ada', 'belum_ditawari', 'tidak_lanjut')
    lama = _lama_konsep(d)
    tgl_jam = lambda w: f"{w.day} {BULAN_ID[w.month - 1]} {w.strftime('%H.%M')}"  # noqa: E731
    lb, ld = [], []
    for x in sorted((x for x in d if x['nomor'] in lama), key=lambda x: lama[x['nomor']]['awal'], reverse=True):
        L = lama[x['nomor']]
        judul = re.sub(r'^Rangkuman (Website |Aplikasi Android |Aplikasi )?Konsep ', '', x.get('rangkuman_judul') or '') or '-'
        lb.append([x['nomor'], judul if len(judul) <= 40 else judul[:38] + '…', _jam(L['tim']), _jam(L['klien']), _jam(L['total']),
                   _jam(L['terlama']), HASIL_KONSEP.get(x.get('hasil'), x.get('hasil') or '-'), tgl_jam(L['awal']), tgl_jam(L['harga'])])
        c = L['contoh']
        ld.append((f"Tunggu tim terlama: pesan klien {tgl_jam(c[0])} \"{c[3][:140]}\" baru dibalas {tgl_jam(c[1])}." if c[2] == 'klien' else
                   f"Tunggu tim terlama: tim menjanjikan {tgl_jam(c[0])} \"{c[3][:140]}\", kabar berikutnya baru {tgl_jam(c[1])}.")
                  if c and L['terlama'] >= 1 else '')
    jam_tim = [L['tim'] for L in lama.values()]
    med = lambda xs: statistics.median(xs) if xs else None  # noqa: E731
    lewat24 = sum(j > 24 for j in jam_tim)
    baris, detail = [], []
    for x in sorted(d, key=lambda x: (urut.index(x['hasil']) if x.get('hasil') in urut else 9, -(x.get('harga_ditawarkan') or 0))):
        o = x.get('order') or {}
        judul = re.sub(r'^Rangkuman (Website |Aplikasi Android )?Konsep ', '', x.get('rangkuman_judul') or '') or '-'
        baris.append([HASIL_KONSEP.get(x.get('hasil'), x.get('hasil') or '-'), x['nomor'], judul if len(judul) <= 40 else judul[:38] + '…',
                      rp(x.get('harga_ditawarkan')), x.get('lama_ditawarkan') or '–', str(len(x.get('meeting') or [])),
                      (x.get('proyek_slug') or '–') + (f" ({x['proyek_tahap']})" if x.get('proyek_tahap') else ''),
                      o.get('nama_web') or '–'])
        detail.append(x.get('hasil_alasan') or '')
    return {'judul': 'Halaman Konsep: penawaran sampai deal',
            'ringkas': (f"{len(d)} chat konsep: {len(tawar)} sudah diberi harga, {len(deal)} deal ({juta(sum(x['harga_ditawarkan'] or 0 for x in deal))}, "
                        f"konversi {konversi}%). Nego {len(n['nego'])}, menunggu klien {len(n['menunggu_klien'])}, menunggu rapat "
                        f"{len(n['menunggu_rapat'])}, dana belum ada {len(n['dana_belum_ada'])}, tidak lanjut {len(n['tidak_lanjut'])}, "
                        f"belum ditawari {len(n['belum_ditawari'])}. {len(meet)} sudah telepon/meeting ({sum(x['hasil'] == 'deal' for x in meet)} deal). "
                        f"{len(lewat)} penawaran di atas Rp2,5 jt; {len(tanpa_proyek)} chat belum punya project installer. "
                        f"Chat awal sampai diberi harga (median {len(lama)} chat): {_jam(med([L['total'] for L in lama.values()]))}, "
                        f"klien menunggu tim {_jam(med(jam_tim))}, tim menunggu klien {_jam(med([L['klien'] for L in lama.values()]))}; "
                        f"{lewat24} chat klien menunggu tim lebih dari 24 jam."),
            'angka': [_angka('Konversi penawaran jadi deal', None, konversi, '%', 'naik', f'{len(deal)} dari {len(tawar)} yang sudah diberi harga'),
                      _angka('Penawaran di atas Rp2,5 jt', None, len(lewat), '', 'turun',
                             ', '.join(f"{rp(x['harga_ditawarkan'])} ({x.get('lama_ditawarkan') or '?'})" for x in lewat) or 'tidak ada'),
                      _angka('Median klien menunggu tim sampai diberi harga (jam)', None, round(med(jam_tim) or 0, 1), '', 'turun',
                             f"{lewat24} dari {len(lama)} chat klien menunggu tim lebih dari 24 jam"),
                      _angka('Chat tanpa project installer', None, len(tanpa_proyek), '', 'turun',
                             'tanpa estimasi lama pengerjaan dari installer Aplikasi Custom')],
            'sorot': [{'label': 'Deal', 'nilai': len(deal)},
                      {'label': 'Menunggu klien + nego', 'nilai': len(n['menunggu_klien']) + len(n['nego'])},
                      {'label': 'Belum ditawari', 'nilai': len(n['belum_ditawari']), 'buruk': bool(n['belum_ditawari'])},
                      {'label': 'Median klien menunggu tim', 'nilai': _jam(med(jam_tim)), 'buruk': (med(jam_tim) or 0) > 4}],
            'tabel': [{'judul': 'Lama diskusi sampai diberi harga: klien menunggu tim vs tim menunggu klien (awal diskusi terbaru dulu)',
                       'kolom': ['Nomor WA', 'Konsep', 'Klien menunggu tim', 'Tim menunggu klien', 'Total', 'Tunggu tim terlama',
                                 'Hasil', 'Awal diskusi', 'Diberi harga'], 'kanan': [2, 3, 4, 5], 'baris': lb, 'detail': ld,
                       'sortir': {k: [round(lama[r[0]][f], 2) for r in lb] for k, f in ((2, 'tim'), (3, 'klien'), (4, 'total'))}},  # nilai jam untuk sortir kolom di halaman
                      {'judul': 'Semua chat konsep (urut dari yang paling dekat deal)',
                       'kolom': ['Hasil', 'Nomor WA', 'Konsep', 'Harga', 'Lama', 'Telepon/meeting', 'Project installer', 'Order CRM'],
                       'kanan': [3, 5], 'baris': baris, 'detail': detail}],
            'ket': 'Sumber: halaman Konsep new-vd (chat wa1/wa-meta berlabel "konsep" atau ber-link preview installer, disetor tiap 10 menit). '
                   'Harga, lama, telepon/meeting dan hasil dibaca Claude dari chat; order = order CRM yang tersambung ke nomor itu. '
                   'Lama diskusi dari perekam WA. Klien menunggu tim & tunggu tim terlama hanya dihitung di jam kerja 07.00-22.00; tim menunggu klien & total jam kalender. Awal = pesan klien pertama sesudah jeda >=7 hari, '
                   'akhir = pesan tim yang memuat harga. Klien menunggu tim = pesan klien belum dibalas, atau tim sudah bilang '
                   '"kami cek dulu/ditunggu" dan belum kembali. Selebihnya tim menunggu jawaban klien.'}


LANGGANAN = DIR / 'langganan.json'   # daftar langganan perusahaan + status pengganti (u-017), diisi manual


def metrik_efisiensi_langganan(mulai):
    """Tiga tabel: langganan yang sudah diputus, sedang dikerjakan penggantinya, dan belum dikerjakan (nilai Rp/bulan)."""
    try:
        daftar = json.loads(LANGGANAN.read_text())['langganan']
    except (OSError, ValueError, KeyError) as e:
        return {'galat': f'{LANGGANAN.name}: {e}'}
    rp = lambda v: '–' if v is None else f"Rp{v:,}".replace(',', '.')  # noqa: E731
    urut = lambda xs: sorted(xs, key=lambda x: -(x['nilai'] or 0))  # noqa: E731
    putus = urut(x for x in daftar if x.get('diputus'))
    kerja = urut(x for x in daftar if x['dikerjakan'] and not x.get('diputus'))
    belum = urut(x for x in daftar if not x['dikerjakan'] and not x.get('diputus'))
    jml = lambda xs: sum(x['nilai'] or 0 for x in xs)  # noqa: E731
    total = jml(daftar)
    tanpa = lambda xs: f' + {n} pos belum ada nominal' if (n := sum(x['nilai'] is None for x in xs)) else ''  # noqa: E731
    juta = lambda v: f'Rp{v / 1e6:.2f} jt'.replace('.', ',') if v else 'Rp0'  # noqa: E731
    pct = lambda xs: f'{round(100 * jml(xs) / total)}%' if total else '–'  # noqa: E731
    # rencana = langkah efisiensi yang sudah dihitung tapi belum dijalankan (mis. konsolidasi server 22 Okt);
    # sisanya (tanpa hemat_rencana) = belum bisa diefisiensi
    rencana = [x for x in belum if x.get('hemat_rencana')]
    tetap = [x for x in belum if not x.get('hemat_rencana')]
    hemat_rencana = sum(x['hemat_rencana'] for x in rencana)
    # pos yang sedang dikerjakan bisa cuma downgrade (hemat_rencana = selisih); tanpa itu dianggap hemat penuh
    hemat_kerja = sum(x.get('hemat_rencana', x['nilai'] or 0) for x in kerja)
    hemat_akhir = jml(putus) + hemat_kerja + hemat_rencana
    return {'judul': 'Efisiensi langganan: sudah berhenti, dikerjakan, rencana, belum bisa',
            'ringkas': (f"Sudah berhenti langganan {len(putus)} pos, hemat {juta(jml(putus))}/bln ({pct(putus)}). "
                        f"Sedang dikerjakan {len(kerja)} pos senilai {juta(jml(kerja))}/bln ({pct(kerja)}). "
                        f"Rencana {len(rencana)} pos, perkiraan hemat {juta(hemat_rencana)}/bln. "
                        f"Belum bisa diefisiensi {len(tetap)} pos senilai {juta(jml(tetap))}/bln ({pct(tetap)}). "
                        f"Total hemat akhir (sudah + sedang dikerjakan + rencana) {juta(hemat_akhir)}/bln dari {juta(total)}/bln "
                        f"({round(100 * hemat_akhir / total) if total else 0}%)."),
            'sorot': [{'label': 'Sudah berhenti langganan (Rp/bln)', 'nilai': rp(jml(putus)), 'baik': True},
                      {'label': 'Sedang dikerjakan (Rp/bln)', 'nilai': rp(jml(kerja))},
                      {'label': 'Rencana hemat (Rp/bln)', 'nilai': rp(hemat_rencana)},
                      {'label': 'Belum bisa diefisiensi (Rp/bln)', 'nilai': rp(jml(tetap)), 'buruk': True},
                      {'label': 'Total hemat akhir (Rp/bln)', 'nilai': rp(hemat_akhir), 'baik': True}],
            'tabel': [{'judul': f'Sudah tidak langganan: {len(putus)} pos, hemat {rp(jml(putus))}/bulan' + tanpa(putus),
                       'kolom': ['Langganan', 'Rp/bulan', 'Pengganti', 'Berhenti'], 'kanan': [1],
                       'baris': [[x['nama'], rp(x['nilai']), x.get('pengganti', ''), f"{int(x['diputus'][8:])} {BULAN_ID[int(x['diputus'][5:7]) - 1]}"] for x in putus]},
                      {'judul': f'Sedang dikerjakan: {len(kerja)} pos, {rp(jml(kerja))}/bulan' + tanpa(kerja),
                       'kolom': ['Langganan', 'Rp/bulan', 'Pengganti', 'Progres'], 'kanan': [1],
                       'baris': [[x['nama'], rp(x['nilai']), x.get('pengganti', ''), x.get('progres', '')] for x in kerja]},
                      {'judul': f'Rencana efisiensi: {len(rencana)} pos, perkiraan hemat {rp(hemat_rencana)}/bulan',
                       'kolom': ['Langganan', 'Rp/bulan', 'Rencana', 'Hemat/bulan'], 'kanan': [1, 3],
                       'baris': [[x['nama'], rp(x['nilai']), x.get('rencana', ''), rp(x['hemat_rencana'])] for x in rencana]},
                      {'judul': f'Belum bisa diefisiensi: {len(tetap)} pos, {rp(jml(tetap))}/bulan' + tanpa(tetap),
                       'kolom': ['Langganan', 'Rp/bulan', 'Keterangan'], 'kanan': [1],
                       'baris': [[x['nama'], rp(x['nilai']), x.get('rencana', '')] for x in tetap]}],
            'ket': f'Total {rp(total)}/bulan. Nilai dari sheet Pengeluaran Jenius + menu Langganan Velocity CRM (nominal dari user; '
                   f'langganan tahunan dibagi 12, USD kurs Rp18.000). "–" = nominal belum ada. Data diisi manual di {LANGGANAN}.'}


LEGALITAS = DIR / 'legalitas.json'   # order jasa pendirian CV/PT (u-010), diisi manual


def metrik_order_legalitas(mulai):
    """Jumlah dan nilai order legalitas + daftar order (tanggal, jenis, klien, nomor WA)."""
    try:
        daftar = sorted(json.loads(LEGALITAS.read_text())['order'], key=lambda x: x['tanggal'])
    except (OSError, ValueError, KeyError) as e:
        return {'galat': f'{LEGALITAS.name}: {e}'}
    rp = lambda v: f"Rp{v:,}".replace(',', '.')  # noqa: E731
    tgl = lambda s: f"{int(s[8:10])} {BULAN_ID[int(s[5:7]) - 1]} {s[:4]}"  # noqa: E731
    juta = lambda v: f'Rp{v / 1e6:g} jt'.replace('.', ',')  # noqa: E731
    total = sum(x['nilai'] for x in daftar)
    modal = sum(x['modal'] for x in daftar)
    return {'judul': 'Order legalitas',
            'ringkas': f'{len(daftar)} order senilai {juta(total)} sejak {tgl(str(mulai))}, '
                       f'modal ke vendor {juta(modal)}, laba bersih {juta(total - modal)}.',
            'sorot': [{'label': 'Order', 'nilai': str(len(daftar))}, {'label': 'Nilai order', 'nilai': rp(total)},
                      {'label': 'Modal vendor', 'nilai': rp(modal)}, {'label': 'Laba bersih', 'nilai': rp(total - modal), 'baik': True}],
            'tabel': [{'judul': 'Daftar order', 'kolom': ['Tanggal', 'Order', 'Klien', 'Nomor WA', 'Nilai', 'Modal', 'Laba'],
                       'kanan': [4, 5, 6],
                       'baris': [[tgl(x['tanggal']), x['jenis'], x['klien'], x['nomor'], rp(x['nilai']), rp(x['modal']),
                                  rp(x['nilai'] - x['modal'])] for x in daftar]}],
            'ket': f'Tanggal = tanggal bayar. Modal = bayar ke vendor (Legalink). Data diisi manual di {LEGALITAS}.'}


PPJ_ENV = Path('/home/newvdnet/domains/new.velocitydeveloper.net/laravel/.env')


def _sql_crm(sql):
    """Baca-saja ke DB produksi CRM (kredensial dari .env Laravel), mengembalikan baris tab-terpisah."""
    env = dict(l.split('=', 1) for l in PPJ_ENV.read_text().splitlines() if '=' in l and not l.startswith('#'))
    r = subprocess.run(['mysql', '-N', '-B', f"-u{env['DB_USERNAME'].strip()}", f"-p{env['DB_PASSWORD'].strip()}",
                        env['DB_DATABASE'].strip(), '-e', sql], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'mysql gagal')
    return [l.split('\t') for l in r.stdout.splitlines() if l]


def metrik_ppj_notif(mulai):
    """Notif perpanjang.notification terkirim per hari: berapa yang invoicenya 1 vs 2+ (domain & hosting terpisah).
    Jumlah invoice = lampiran di hasil tugas bila ada; jika PDF tidak dilampirkan, dihitung dari invoice 'belum' customer saat ini
    (perkiraan)."""
    try:
        runs = _sql_crm("SELECT DATE(COALESCE(r.finished_at,r.created_at)), r.subject_id, COALESCE(r.result,'') FROM automation_runs r "
                        "WHERE r.type='perpanjang.notification' AND r.simulasi=0 AND r.status='succeeded' "
                        f"AND r.created_at>='{mulai}' ORDER BY r.id")
        inv = _sql_crm("SELECT i.customer_id, COUNT(DISTINCT i.id) FROM invoices i JOIN invoice_items ii ON ii.invoice_id=i.id "
                       "WHERE i.status='belum' AND (ii.domain_id IS NOT NULL OR ii.hosting_id IS NOT NULL) GROUP BY i.customer_id")
    except (OSError, RuntimeError, subprocess.SubprocessError, KeyError) as e:
        return {'galat': f'ppj_notif: {e}'}
    per_cust = {c: int(n) for c, n in inv}
    per_hari = collections.defaultdict(lambda: [0, 0, 0])
    for tgl, cust, hasil in runs:
        try:
            lamp = (json.loads(hasil) or {}).get('lampiran')
        except ValueError:
            lamp = None
        n = len(lamp) if lamp else per_cust.get(cust, 0)
        h = per_hari[tgl]
        h[0] += 1
        if n == 1:
            h[1] += 1
        elif n >= 2:
            h[2] += 1
    total = [sum(v[i] for v in per_hari.values()) for i in range(3)]
    return {'judul': 'Notifikasi perpanjangan gabungan (ppj)',
            'ringkas': f'{total[0]} email terkirim: {total[1]} dengan 1 invoice, {total[2]} dengan 2 invoice (domain dan hosting terpisah).',
            'sorot': [{'label': 'Email terkirim', 'nilai': str(total[0]), 'baik': True}, {'label': '1 invoice', 'nilai': str(total[1])},
                      {'label': '2 invoice', 'nilai': str(total[2])}],
            'tabel': [{'judul': 'Per hari', 'kolom': ['Tanggal', 'Email terkirim', '1 invoice', '2 invoice'], 'kanan': [1, 2, 3],
                       'baris': [[t, *map(str, v)] for t, v in sorted(per_hari.items())] + [['Total', *map(str, total)]]}],
            'ket': 'Hanya perpanjang.notification nyata. 1 invoice = domain/hosting satu invoice; 2 invoice = invoice dipisah. '
                   'Dihitung dari lampiran PDF bila ada; bila tidak dilampirkan, dari invoice belum lunas customer saat dihitung (perkiraan).'}


def _pakai_harian(p):
    """{tanggal: panggilan} satu orang dari token.json."""
    per_hari = {}
    for s in p.get('sesi') or []:
        for h, m in (s.get('hari') or {}).items():
            per_hari[h] = per_hari.get(h, 0) + sum(v[4] for v in m.values())
    return per_hari


def metrik_ai_orang(nama, mulai):
    try:
        t = json.loads(TOKEN_JSON.read_text())
    except (OSError, ValueError):
        return {'galat': 'token.json tidak terbaca'}
    p = next((x for x in t.get('pengguna') or [] if x['nama'].lower() == nama.lower()), None)
    if not p:
        return {'galat': f'{nama} tidak ada di data token'}
    rekan = [x for x in t['pengguna'] if x.get('divisi') == p.get('divisi') and x is not p]
    awal_data = date.fromtimestamp(t.get('pencatat_sejak') or 0) + timedelta(days=1)   # hari pertama pencatat tidak penuh
    kemarin = date.today() - timedelta(days=1)
    sb_a, sb_b = max(mulai - timedelta(days=JENDELA), awal_data), mulai - timedelta(days=1)
    ss_a, ss_b = mulai, kemarin
    harian = _pakai_harian(p)
    harian_rekan = [_pakai_harian(x) for x in rekan]

    def hari_kerja(a, b):
        # Minggu dilewati: Support hanya 2 orang tiap Minggu, jadi hari itu bukan pembanding yang adil
        return [a + timedelta(days=i) for i in range((b - a).days + 1) if (a + timedelta(days=i)).weekday() != 6]

    def ringkas(a, b):
        hari = hari_kerja(a, b)
        if not hari:
            return {'per_hari': None, 'aktif': None, 'rekan': None, 'n': 0}
        isi = [harian.get(h.isoformat(), 0) for h in hari]
        rekan_med = statistics.median([sum(r.get(h.isoformat(), 0) for h in hari) / len(hari) for r in harian_rekan]) if harian_rekan else None
        per_hari = sum(isi) / len(hari)
        return {'per_hari': round(per_hari), 'aktif': round(100 * sum(v > 0 for v in isi) / len(hari)),
                'rekan': round(100 * per_hari / rekan_med) if rekan_med else None, 'n': len(hari)}

    sb, ss = ringkas(sb_a, sb_b), ringkas(ss_a, ss_b)
    angka = [_angka('Panggilan Claude per hari kerja', sb['per_hari'], ss['per_hari'], '', 'naik'),
             _angka('Hari kerja memakai Claude', sb['aktif'], ss['aktif'], '%', 'naik'),
             _angka(f"Dibanding median rekan {p.get('divisi') or ''}".strip(), sb['rekan'], ss['rekan'], '%', 'naik',
                    '100% = sama dengan median rekan satu divisi')]
    seri = [{'t': (sb_a + timedelta(days=i)).isoformat(), 'v': harian.get((sb_a + timedelta(days=i)).isoformat(), 0)}
            for i in range((date.today() - sb_a).days + 1)]
    tgl = f"{mulai.day} {BULAN_ID[mulai.month - 1]}"
    hitung_mulai = mulai + timedelta(days=1)
    rek = lambda x: f"{x['rekan']}% dari median rekan" if x['rekan'] is not None else 'belum ada rekan divisi pembanding'  # noqa: E731
    if ss['n']:
        ringkasan = (f"Sejak {tgl}: {nama} rata-rata {ss['per_hari']} panggilan/hari kerja "
                     f"({rek(ss)}), sebelumnya {sb['per_hari']} ({rek(sb)}). "
                     f"Pembanding: {sb['n']} hari kerja sebelum vs {ss['n']} sesudah.")
    else:
        ringkasan = (f"Sebelum {tgl}: {nama} rata-rata {sb['per_hari']} panggilan/hari kerja ({rek(sb)}, "
                     f"{sb['n']} hari kerja). Angka sejak {tgl} mulai dihitung "
                     + ('besok.' if hitung_mulai == date.today() + timedelta(days=1) else f"{hitung_mulai.day} {BULAN_ID[hitung_mulai.month - 1]}."))
    return {'judul': f'Pemakaian AI {nama}', 'angka': angka, 'ringkas': ringkasan, 'seri': seri, 'seri_tanda': mulai.isoformat(),
            'periode': {'sebelum': [sb_a.isoformat(), sb_b.isoformat()], 'sesudah': [ss_a.isoformat(), ss_b.isoformat()]},
            'ket': f'Data pemakaian Claude baru tercatat sejak {awal_data.day} {BULAN_ID[awal_data.month - 1]}, jadi pembanding "sebelum" '
                   'sependek itu. Hari Minggu tidak dihitung. Hari ini belum ikut (belum penuh).'}


KELOMPOK_PAKET = (('Paket E', lambda p: p == 'Paket E'), ('Paket F', lambda p: p == 'Paket F'),
                  ('Paket biasa lain', lambda p: 'Biasa' in p),
                  ('Paket custom', lambda p: p == 'Paket G' or 'Custom' in p))
PERBAIKAN_RE = re.compile(r'paket[ -]biasa|paket e\b|paket f\b|theme-paket-biasa|dokumen-klien|site-finish|cari_logo|^installer:', re.I)


def metrik_installer_paket(mulai):
    try:
        rows = _get_json('http://127.0.0.1:9121/api/installer')['domains']
    except Exception as e:  # noqa: BLE001
        return {'galat': f'API installer: {e}'}
    sb_a, sb_b = mulai - timedelta(days=JENDELA), mulai - timedelta(days=1)
    run = []
    for r in rows:
        t = ((r.get('lama') or {}).get('terakhir') or {})
        if t.get('selesai') and t.get('mode') == 'apply':
            run.append((date.fromtimestamp(t['selesai']), str(t.get('hasil') or '').startswith('SUCCESS'), t.get('detik') or 0,
                        r.get('paket') or '', r.get('status')))
    tabel = []
    for nama, cocok in KELOMPOK_PAKET:
        def ringkas(a, b):
            isi = [x for x in run if a <= x[0] <= b and cocok(x[3])]
            ok = [x for x in isi if x[1]]
            return {'run': len(isi), 'ok': round(100 * len(ok) / len(isi)) if isi else None,
                    'lama': round(statistics.median([x[2] for x in ok]) / 60) if ok else None}
        sb, ss = ringkas(sb_a, sb_b), ringkas(mulai, date.today())
        dipegang = sum(1 for x in rows if cocok(x.get('paket') or '') and x.get('status') == 'dikerjakan webmaster')
        tabel.append({'kelompok': nama, 'sebelum': sb, 'sesudah': ss, 'dikerjakan_webmaster': dipegang})
    # Pekerjaan perbaikan: commit repo installer sejak tanggal pembanding yang menyentuh jalur paket biasa
    try:
        log = subprocess.run(['git', '-c', 'safe.directory=*', '-C', str(REPO), 'log', f'--since={mulai.isoformat()} 00:00',
                              '--format=%ad\t%s', '--date=short'], capture_output=True, text=True, timeout=20).stdout
        commit = [dict(zip(('tgl', 'judul'), b.split('\t', 1))) for b in log.splitlines() if '\t' in b]
    except (OSError, subprocess.SubprocessError):
        commit = []
    perbaikan = [c for c in commit if PERBAIKAN_RE.search(c['judul'])]
    ef = [t for t in tabel if t['kelompok'] in ('Paket E', 'Paket F')]
    ringkasan = ('Sejak ' + f"{mulai.day} {mulai.strftime('%b')}: "
                 + '; '.join(f"{t['kelompok']} {t['sesudah']['run']} run, berhasil {t['sesudah']['ok'] if t['sesudah']['ok'] is not None else '–'}%"
                             for t in ef)
                 + f". {len(perbaikan)} perbaikan installer paket biasa masuk repo.")
    return {'judul': 'Installer per paket', 'paket': tabel, 'ringkas': ringkasan,
            'daftar_teks': [f"{c['tgl'][5:]} · {c['judul']}" for c in perbaikan[:8]],
            'sorot': [{'label': 'Perbaikan paket biasa (commit)', 'nilai': len(perbaikan)}],
            'periode': {'sebelum': [sb_a.isoformat(), sb_b.isoformat()], 'sesudah': [mulai.isoformat(), date.today().isoformat()]},
            'ket': 'Run berhasil = installer selesai tanpa galat; belum mengukur seberapa banyak webmaster masih menambah isi. '
                   'Untuk itu catat temuan webmaster/revisi di kondisi.'}


SAPAAN_RE = re.compile(r'\b(pak|bu|bapak|ibu|kak|kakak|mas|mbak)\b', re.I)
SANTUN_RE = re.compile(r'terima ?kasih|makasih|\bmohon\b|\bmaaf\b|silak?h?an|berkenan|\btolong\b|dengan senang hati', re.I)
EMOJI_RE = re.compile('[\U0001F300-\U0001FAFF☀-➿]')
TEMPLAT_RE = re.compile(r'yang Bapak/Ibu kirimkan sudah kami kerjakan', re.I)
CACHE_BAHASA = 'bahasa-{akun}.json'


def _baca_env(p):
    cfg = {}
    try:
        for b in p.read_text().splitlines():
            b = b.strip()
            if b and not b.startswith('#') and '=' in b:
                k, _, v = b.partition('=')
                cfg[k.strip()] = v.strip().strip('"\'')
    except OSError:
        pass
    return cfg


def _pesan_rekam(akun, dari, sampai):
    """Semua pesan satu kanal dari perekam WA (tim & klien), urut waktu, ganda persis dibuang."""
    cfg = _baca_env(REKAM_ENV)
    semua, setelah = [], None
    while True:
        q = {'dari': dari.isoformat(), 'sampai': (sampai + timedelta(days=1)).isoformat(), 'akun': akun, 'limit': 5000}
        if setelah:
            q['setelah_id'] = setelah
        req = urllib.request.Request(cfg['REKAM_URL'].rstrip('/') + '/ekspor?' + urllib.parse.urlencode(q),
                                     headers={'X-Kunci': cfg['REKAM_KUNCI'], 'User-Agent': UA_BROWSER})
        with urllib.request.urlopen(req, timeout=120) as r:
            j = json.loads(r.read())
        semua += j.get('data') or []
        setelah = j.get('setelah_id_berikutnya')
        if not setelah:
            break
    lihat, hasil = set(), []
    for m in sorted(semua, key=lambda m: (m['waktu'], m['id'])):
        teks = (m.get('teks') or '').strip()
        kunci = (m['chat_nomor'], m['waktu'], teks, m.get('dari_kami'), m.get('jenis'))
        if kunci in lihat:
            continue
        lihat.add(kunci)
        hasil.append({'w': m['waktu'], 'n': m['chat_nomor'], 't': teks, 'kami': bool(m.get('dari_kami')), 'akun': akun})
    return hasil


def _pesan_tim(akun, dari, sampai):
    """Pesan teks tim (dari_kami) satu kanal dari perekam WA."""
    return [{'w': m['w'], 'n': m['n'], 't': m['t']} for m in _pesan_rekam(akun, dari, sampai) if m['kami'] and m['t']]


def _ciri_bahasa(pesan):
    isi = [m for m in pesan if not TEMPLAT_RE.search(m['t'])]   # templat laporan revisi selalu sama, tidak mencerminkan gaya
    if not isi:
        return {'n': 0}
    n = len(isi)
    pendek = [m for m in isi if len(m['t'].split()) <= 3 and not SAPAAN_RE.search(m['t']) and not EMOJI_RE.search(m['t'])]
    return {'n': n, 'sapaan': round(100 * sum(bool(SAPAAN_RE.search(m['t'])) for m in isi) / n),
            'santun': round(100 * sum(bool(SANTUN_RE.search(m['t'])) for m in isi) / n),
            'emoji': round(100 * sum(bool(EMOJI_RE.search(m['t'])) for m in isi) / n),
            'pendek': round(100 * len(pendek) / n),
            'kata': round(statistics.median([len(m['t'].split()) for m in isi]))}


SKEMA_BAHASA = {
    'type': 'object', 'required': ['skor_sebelum', 'skor_sesudah', 'kesimpulan', 'contoh_kurang', 'contoh_baik'],
    'properties': {
        'skor_sebelum': {'type': 'number', 'description': 'rata-rata keramahan 1–5 sampel SEBELUM'},
        'skor_sesudah': {'type': 'number', 'description': 'rata-rata keramahan 1–5 sampel SESUDAH'},
        'kesimpulan': {'type': 'string', 'description': '1–3 kalimat: ada perubahan atau tidak, dalam hal apa'},
        'contoh_kurang': {'type': 'array', 'maxItems': 3, 'items': {'type': 'object', 'required': ['asli', 'saran'],
                          'properties': {'asli': {'type': 'string'}, 'saran': {'type': 'string'}}},
                          'description': 'pesan SESUDAH yang masih kurang halus + versi lebih halus'},
        'contoh_baik': {'type': 'array', 'maxItems': 2, 'items': {'type': 'string'}, 'description': 'pesan SESUDAH yang sudah bagus'},
    },
}


def _nilai_bahasa_claude(akun, sb, ss, mulai):
    """Claude membandingkan sampel pesan sebelum/sesudah. Dihitung ulang paling sering tiap 3 hari (±$0,1)."""
    berkas = DIR / f'bahasa-{akun}-claude.json'
    try:
        lama = json.loads(berkas.read_text())
        if lama.get('mulai') == mulai.isoformat() and time.time() - lama['ts'] < 3 * 86400:
            return lama
    except (OSError, ValueError, KeyError):
        pass
    import random
    acak = random.Random(mulai.toordinal())
    pilih = lambda xs: [m['t'][:400] for m in acak.sample(xs, min(40, len(xs)))]  # noqa: E731
    sb_ok = [m for m in sb if not TEMPLAT_RE.search(m['t']) and len(m['t'].split()) >= 2]
    ss_ok = [m for m in ss if not TEMPLAT_RE.search(m['t']) and len(m['t'].split()) >= 2]
    if len(ss_ok) < 15:
        return {'galat': f'baru {len(ss_ok)} pesan sesudah {mulai.isoformat()}, tunggu data lebih banyak'}
    prompt = ('Pesan WhatsApp tim Revisi Velocity Developer (jasa pembuatan website) ke klien. Pemilik meminta tim memperhalus '
              f'bahasa ke klien mulai {mulai.isoformat()}. Nilai keramahan/kehalusan tiap pesan 1–5 (1 = ketus/kaku, '
              '3 = netral sopan, 5 = hangat, jelas, menghargai klien), lalu rata-ratakan per kelompok. Pesan pendek '
              'yang wajar ("baik pak, kami cek dulu") itu 3–4, bukan buruk. Bahasa Indonesia sehari-hari.\n\n'
              f'SEBELUM:\n' + '\n'.join(f'- {t}' for t in pilih(sb_ok)) + '\n\nSESUDAH:\n' + '\n'.join(f'- {t}' for t in pilih(ss_ok)))
    run = subprocess.run([CLAUDE, '-p', '--model', 'sonnet', '--output-format', 'json', '--no-session-persistence',
                          '--tools', '', '--json-schema', json.dumps(SKEMA_BAHASA)],
                         input=prompt, capture_output=True, text=True, timeout=600, cwd='/tmp')
    hasil = json.loads(run.stdout)
    _catat_pemakaian(hasil, mode='bahasa')
    data = hasil.get('structured_output')
    if not isinstance(data, dict):
        return {'galat': str(hasil.get('result') or 'tanpa keluaran')[:200]}
    data.update(ts=time.time(), mulai=mulai.isoformat(), waktu=sekarang(), n_sebelum=min(40, len(sb_ok)), n_sesudah=min(40, len(ss_ok)))
    berkas.write_text(json.dumps(data, ensure_ascii=False))
    return data


SKEMA_PUAS = {'type': 'object', 'required': ['chat'], 'properties': {'chat': {'type': 'array', 'items': {
    'type': 'object', 'required': ['kunci', 'nilai', 'alasan'],
    'properties': {'kunci': {'type': 'string'}, 'nilai': {'type': 'string', 'enum': ['puas', 'netral', 'tidak_puas']},
                   'alasan': {'type': 'string', 'description': 'maks 15 kata'},
                   'kutipan': {'type': 'string', 'description': 'pesan klien yang paling menunjukkan nilai itu, persis, maks 120 huruf'}}}}}}
PROMPT_PUAS = ('Potongan chat WhatsApp tim Revisi Velocity Developer (jasa pembuatan website) dengan klien. K = klien, T = tim. '
               'Nilai sikap KLIEN di tiap chat: puas (memuji hasil, terima kasih tulus atas pekerjaan, setuju tanpa keluhan), '
               'tidak_puas = KOMPLAIN: klien jelas kesal/marah/kecewa kepada tim atau layanan, mis. menyalahkan tim ("anda tidak '
               'selesaikan!!!"), nada keras (tanda seru berulang, huruf kapital, sindiran "sampai kiamat"), menyebut kecewa/lambat/'
               'tidak profesional, mengancam batal/minta uang kembali. BUKAN komplain (= netral): bertanya, melapor kendala/error '
               'web dengan nada biasa, menagih atau menanyakan kabar dengan sopan ("kok belum masuk?", "panduannya belum kami '
               'terima"), mengirim revisi walau kalimatnya tegas atau membandingkan, minta dibantu, serta keluhan yang bukan '
               'urusan tim Revisi (hosting lambat, web down, email, iklan sesudah serah terima = urusan Support). Ragu = netral. '
               'netral = selain itu. Terima kasih basa-basi ("ok makasih") = netral. '
               'Kembalikan satu baris per kunci.\n\n')


def _puas_klien(akun, pesan, mulai, sb_a):
    """Sikap klien per chat per periode (sebelum/sesudah mulai) dinilai Claude haiku; chat yang pesannya tidak berubah tidak dinilai ulang."""
    berkas = DIR / f'puas-{akun}.json'
    try:
        cache = json.loads(berkas.read_text())
    except (OSError, ValueError):
        cache = {}
    batas = mulai.isoformat()
    chat = {}
    for m in pesan:
        if m['w'][:10] < sb_a.isoformat():
            continue
        chat.setdefault((m['n'], 'sb' if m['w'][:10] < batas else 'ss'), []).append(m)
    antre, hasil = [], {}
    for (n, per), xs in chat.items():
        if not any(not m['kami'] and m['t'] for m in xs):
            continue
        kunci = f'{n}|{per}|{batas}'
        if (cache.get(kunci) or {}).get('tanda') == len(xs):
            hasil[kunci] = cache[kunci]
            continue
        teks = '\n'.join(('T ' if m['kami'] else 'K ') + m['w'][5:16] + ': ' + ' '.join(m['t'].split())[:160]
                         for m in xs[-25:] if m['t'] and not TEMPLAT_RE.search(m['t']))
        antre.append((kunci, len(xs), teks))
    for i in range(0, len(antre), 15):
        kelompok = antre[i:i + 15]
        prompt = PROMPT_PUAS + '\n\n'.join(f'=== kunci: {k}\n{t}' for k, _, t in kelompok)
        run = subprocess.run([CLAUDE, '-p', '--model', 'haiku', '--output-format', 'json', '--no-session-persistence',
                              '--tools', '', '--json-schema', json.dumps(SKEMA_PUAS)],
                             input=prompt, capture_output=True, text=True, timeout=300, cwd='/tmp')
        j = json.loads(run.stdout)
        _catat_pemakaian(j, mode='puas_klien')
        tanda = {k: n for k, n, _ in kelompok}
        for x in (j.get('structured_output') or {}).get('chat') or []:
            if x.get('kunci') in tanda:
                hasil[x['kunci']] = cache[x['kunci']] = {**x, 'tanda': tanda[x['kunci']],
                                                         'w': chat[tuple(x['kunci'].split('|')[:2])][-1]['w']}
        berkas.write_text(json.dumps(cache, ensure_ascii=False))
    try:   # koreksi Muh per nomor menang atas penilaian Claude: {"nomor": "netral", ...}
        koreksi = json.loads((DIR / f'puas-{akun}-koreksi.json').read_text())
    except (OSError, ValueError):
        koreksi = {}
    for k, x in hasil.items():
        if k.split('|')[0] in koreksi:
            hasil[k] = {**x, 'nilai': koreksi[k.split('|')[0]], 'alasan': 'dikoreksi Muh'}
    return hasil


def metrik_bahasa(akun, mulai):
    sb_a, sb_b = mulai - timedelta(days=JENDELA), mulai - timedelta(days=1)
    try:
        semua = [m for m in _pesan_rekam(akun, sb_a, date.today()) if m['n'] not in NOMOR_KANTOR_REKAM]  # chat antar kanal kantor = obrolan internal tim, bukan ke klien
    except Exception as e:  # noqa: BLE001 — perekam tidak terjangkau
        return {'galat': f'perekam WA: {str(e)[:200]}'}
    pesan = [{'w': m['w'], 'n': m['n'], 't': m['t']} for m in semua if m['kami'] and m['t']]
    sb = [m for m in pesan if _tgl(m['w']) <= sb_b]
    ss = [m for m in pesan if _tgl(m['w']) >= mulai]
    a, b = _ciri_bahasa(sb), _ciri_bahasa(ss)
    angka = [_angka('Pesan bersapaan (pak/bu/kak)', a.get('sapaan'), b.get('sapaan'), '%', 'naik'),
             _angka('Pesan berkata santun', a.get('santun'), b.get('santun'), '%', 'naik',
                    'terima kasih, mohon, maaf, silakan, berkenan'),
             _angka('Pesan pendek tanpa sapaan', a.get('pendek'), b.get('pendek'), '%', 'turun',
                    '≤3 kata tanpa sapaan/emoji, mis. "sudah", "iya", "transaksi apa?"'),
             _angka('Pesan dengan emoji', a.get('emoji'), b.get('emoji'), '%', None)]
    try:
        cl = _nilai_bahasa_claude(akun, sb, ss, mulai)
    except Exception as e:  # noqa: BLE001
        cl = {'galat': f'{type(e).__name__}: {str(e)[:150]}'}
    if 'galat' not in cl:
        angka.insert(0, _angka('Keramahan menurut Claude (1–5)', cl['skor_sebelum'], cl['skor_sesudah'], '', 'naik',
                               f"Sampel {cl['n_sebelum']} vs {cl['n_sesudah']} pesan, dinilai {cl['waktu'][:10]}"))
    tabel = []
    try:
        pk = _puas_klien(akun, semua, mulai, sb_a)
        hit = {per: collections.Counter(x['nilai'] for k, x in pk.items() if k.split('|')[1] == per) for per in ('sb', 'ss')}
        tot = {per: sum(c.values()) for per, c in hit.items()}
        pct = lambda per, nv: round(100 * hit[per][nv] / tot[per]) if tot[per] else None  # noqa: E731
        angka += [_angka('Chat klien puas', pct('sb', 'puas'), pct('ss', 'puas'), '%', 'naik',
                         f"{hit['sb']['puas']} dari {tot['sb']} chat sebelum vs {hit['ss']['puas']} dari {tot['ss']} sesudah"),
                  _angka('Chat klien komplain', pct('sb', 'tidak_puas'), pct('ss', 'tidak_puas'), '%', 'turun',
                         f"{hit['sb']['tidak_puas']} dari {tot['sb']} chat sebelum vs {hit['ss']['tidak_puas']} dari {tot['ss']} sesudah")]
        tp = sorted(((k.split('|')[0], x) for k, x in pk.items() if k.split('|')[1] == 'ss' and x['nilai'] == 'tidak_puas'),
                    key=lambda kx: kx[1]['w'], reverse=True)
        tabel = [{'judul': f'Klien komplain sejak {mulai.day} {BULAN_ID[mulai.month - 1]}: 10 terbaru dari {len(tp)} chat',
                  'kolom': ['Nomor WA', 'Pesan terakhir', 'Alasan', 'Kutipan klien'],
                  'baris': [[n, x['w'][5:16], x['alasan'], x.get('kutipan') or ''] for n, x in tp[:10]]}]
    except Exception as e:  # noqa: BLE001
        angka.append(_angka('Chat klien puas', None, None, '', None, f'gagal dinilai: {type(e).__name__}: {str(e)[:120]}'))
    ringkasan = (cl.get('kesimpulan') or f"Pesan tim bersapaan {b.get('sapaan')}% (sebelumnya {a.get('sapaan')}%), "
                 f"pesan pendek tanpa sapaan {b.get('pendek')}% (sebelumnya {a.get('pendek')}%).")
    return {'judul': f'Bahasa tim ke klien ({akun})', 'angka': angka, 'ringkas': ringkasan,
            'contoh': cl.get('contoh_kurang') or [], 'contoh_baik': cl.get('contoh_baik') or [], 'tabel': tabel,
            'catatan': cl.get('galat'),
            'periode': {'sebelum': [sb_a.isoformat(), sb_b.isoformat()], 'sesudah': [mulai.isoformat(), date.today().isoformat()]},
            'ket': f"{a.get('n', 0)} pesan sebelum vs {b.get('n', 0)} sesudah (templat laporan revisi tidak dihitung). "
                   'Persentase dihitung kode; skor keramahan dari Claude, diperbarui paling sering tiap 3 hari. '
                   'Puas/tidak puas: tiap chat klien per periode dinilai Claude haiku dari isi percakapannya (puas = memuji/berterima kasih '
                   'atas hasil, komplain = jelas kesal/marah/kecewa ke tim, bukan sekadar bertanya, melapor kendala, atau menagih dengan sopan); chat antar kanal kantor tidak dihitung.'}


# ---------- kenaikan harga domain: apakah CS & AM sudah menginfo klien ----------

AKUN_CS = ('wa-perpanjangan-xl', 'wa1', 'wa2', 'wa3', 'wa-meta', 'wa-tsel')
AKUN_AM = ('wa-am',)
PENGINGAT_RE = re.compile(r'website bapak/ibu \*(?:www\.)?([^*\s]+)\* (?:akan|sudah) habis masa aktifnya (?:pada|sejak) tanggal', re.I)
PENAWARAN_RE = re.compile(r'biaya perpanjang(?:an)? web\s+\*?(?:https?://)?(?:www\.)?([a-z0-9-]+(?:\.[a-z]{2,})+)\*?\s*'
                          r'(?:totalnya\s*)?(?:rp\.?\s*)?(\d{1,3}(?:\.\d{3})+)', re.I)
BAYAR_RE = re.compile(r'pembayaran anda sdh sy terima|webnya sudah diperpanjang|pembayaran(?: ini|nya)? sudah (?:kami terima|masuk)', re.I)
INFO_NAIK_RE = re.compile(r'kenaikan|naik|penyesuaian harga|harga (?:baru|terbaru)', re.I)
HARGA_RE = re.compile(r'harga|biaya|domain|perpanjang', re.I)
KEBERATAN_RE = re.compile(r'mahal|kok naik|keberatan|(?:tidak|ga|gak|nggak|enggak) jadi|tidak (?:usah|perlu|akan) diperpanjang|'
                          r'tidak diperpanjang|berhenti dulu', re.I)
NOMOR_KANTOR_REKAM = ('6281311831406', '6285759136638', '6285600566674', '6287734973348', '6282334782971', '6281363471127',
                      '6287742295809', '6282136302531', '6285729319861', '6285701216057', '6285713553048')   # nomor kanal perekam
NOTIF_HARI = 30             # klien yang dikirimi pengingat/penawaran sampai 30 hari sebelum harga naik


def _rupiah(teks):
    return int(re.sub(r'\D', '', teks))


def metrik_harga_domain(arg, mulai):
    """arg 'com:206000:266000' — tld:harga lama:harga baru, berlaku sejak tanggal mulai update."""
    tld, lama, baru = arg.split(':')
    tld, lama, baru = '.' + tld.lstrip('.'), int(lama), int(baru)
    hari_ini = date.today()
    awal = mulai - timedelta(days=NOTIF_HARI)
    batas = mulai.isoformat()
    pesan = []
    for a in AKUN_CS + AKUN_AM:
        pesan += _pesan_rekam(a, awal, hari_ini)
    pesan.sort(key=lambda m: m['w'])
    nomor_kantor = set(NOMOR_KANTOR_REKAM)
    n = {}
    for m in pesan:
        if m['n'] in nomor_kantor:
            continue
        s = n.setdefault(m['n'], {'dom': set(), 'notif': [], 'tawar': [], 'bayar': [], 'info': [], 'klien': []})
        t = m['t']
        if not m['kami']:
            s['klien'].append(m)
            continue
        pg = PENGINGAT_RE.search(t)
        if pg and pg.group(1).lower().endswith(tld):
            s['dom'].add(pg.group(1).lower())
            s['notif'].append(m['w'])
            continue                                   # pengingat otomatis bukan follow up
        tw = PENAWARAN_RE.search(t)
        if tw and tw.group(1).lower().endswith(tld):
            dom = tw.group(1).lower()
            s['dom'].add(dom)
            rinci = re.search(r'domain\s*:?\s*(?:rp\.?\s*)?(\d{1,3}(?:\.\d{3})+)', t, re.I)
            s['tawar'].append({'w': m['w'], 'dom': dom, 'total': _rupiah(tw.group(2)), 'akun': m['akun'],
                               'domain': _rupiah(rinci.group(1)) if rinci else None})
        if BAYAR_RE.search(t):
            s['bayar'].append(m['w'])
        harga_baru = re.search(rf'{baru // 1000}[.,]?000|{baru // 1000}\s*(?:rb|ribu|k)\b', t, re.I)
        if m['w'] >= batas and ((INFO_NAIK_RE.search(t) and HARGA_RE.search(t)) or harga_baru or tw):
            s['info'].append(m)

    # Penawaran sesudah harga naik yang masih memakai harga lama:
    # rincian domain = harga lama, atau total sama persis dgn penawaran domain itu sebelum harga naik
    salah, benar = [], 0
    for nom, s in n.items():
        for tw in s['tawar']:
            if tw['w'] < batas:
                continue
            dulu = [x['total'] for x in s['tawar'] if x['dom'] == tw['dom'] and x['w'] < batas]
            if tw['domain'] == lama or (dulu and tw['total'] == dulu[-1]):
                salah.append((nom, tw))
            elif tw['domain'] == baru or (dulu and tw['total'] == dulu[-1] + baru - lama):
                benar += 1

    # Klien yang harus diinfo: sudah dikirimi pengingat / penawaran sebelum harga naik, belum bayar sebelum harga naik
    target = []
    for nom, s in n.items():
        notif = [w for w in s['notif'] if w < batas] + [x['w'] for x in s['tawar'] if x['w'] < batas]
        if not notif:
            continue
        if any(max(notif) <= b < batas for b in s['bayar']):
            continue
        ditawar = [x for x in s['tawar'] if x['w'] < batas]
        info = [m for m in s['info'] if not any(m['w'] == tw['w'] for _, tw in salah if _ == nom)]
        bayar = [b for b in s['bayar'] if b >= batas]
        balas = [m for m in s['klien'] if m['w'] >= (info[0]['w'] if info else batas)]
        if bayar:
            tanggapan = 'sudah bayar'
        elif any(KEBERATAN_RE.search(m['t']) for m in balas):
            tanggapan = 'keberatan'
        elif balas:
            tanggapan = 'membalas'
        else:
            tanggapan = 'belum membalas'
        target.append({'nomor': nom, 'dom': sorted(s['dom']), 'ditawar': ditawar[-1] if ditawar else None,
                       'notif': max(notif), 'info': info[0] if info else None, 'tanggapan': tanggapan})

    # Sudah bayar sesudah harga naik = beres, termasuk bila bayarnya lewat nomor lain dengan domain yang sama
    dom_lunas = {d for nom, s in n.items() if any(b >= batas for b in s['bayar']) for d in s['dom']}
    for x in target:
        x['lunas'] = x['tanggapan'] == 'sudah bayar' or bool(set(x['dom']) & dom_lunas)
    tawar_lama = [x for x in target if x['ditawar']]
    sudah = [x for x in target if x['info']]
    sudah_tawar = [x for x in tawar_lama if x['info'] or x['lunas']]
    lunas_saja = [x for x in tawar_lama if x['lunas'] and not x['info']]
    oleh = {'CS': sum(1 for x in sudah if x['info']['akun'] in AKUN_CS), 'AM': sum(1 for x in sudah if x['info']['akun'] in AKUN_AM)}
    tanggap = {k: sum(1 for x in sudah if x['tanggapan'] == k) for k in ('sudah bayar', 'keberatan', 'membalas', 'belum membalas')}
    pct = lambda a, b: round(100 * len(a) / len(b)) if b else None  # noqa: E731
    ribu = lambda v: f"{v // 1000}rb"  # noqa: E731
    angka = [_angka(f'Ditawari harga lama, sudah diinfo', None, pct(sudah_tawar, tawar_lama), '%', 'naik',
                    f'{len(sudah_tawar)} dari {len(tawar_lama)} klien yang sudah menerima rincian biaya sebelum {mulai.day} '
                    f'{BULAN_ID[mulai.month - 1]} dan belum bayar (termasuk {len(lunas_saja)} yang sudah bayar sesudah harga naik)'),
             _angka('Semua klien ber-notifikasi, sudah diinfo', None, pct(sudah, target), '%', 'naik',
                    f'{len(sudah)} dari {len(target)} klien {tld} yang menerima pengingat/penawaran {NOTIF_HARI} hari terakhir dan belum bayar'),
             _angka('Penawaran sesudah naik, masih harga lama', None, len(salah), 'penawaran', 'turun',
                    f'{benar} penawaran lain sudah memakai harga baru')]
    teks = [f"Diinfo oleh CS: {oleh['CS']} klien · oleh AM: {oleh['AM']} klien",
            'Tanggapan klien yang sudah diinfo: ' + ', '.join(f'{k} {v}' for k, v in tanggap.items())]
    teks += [f"Masih harga lama: {tw['dom']} · Rp{tw['total']:,} · {tw['w'][5:16]} · {tw['akun']}".replace(',', '.')
             for _, tw in salah]
    belum = sorted([x for x in tawar_lama if not x['info'] and not x['lunas']], key=lambda x: x['ditawar']['w'], reverse=True)
    baris_belum = [[x['ditawar']['dom'], x['nomor'], f"Rp{x['ditawar']['total']:,}".replace(',', '.'),
                    x['ditawar']['w'][5:10], x['ditawar']['akun']] for x in belum]
    ringkasan = (f"Harga domain {tld} naik dari Rp{ribu(lama)} ke Rp{ribu(baru)} sejak {mulai.day} {BULAN_ID[mulai.month - 1]}. "
                 f"{len(tawar_lama)} klien sudah menerima rincian biaya harga lama dan belum bayar; {len(sudah_tawar)} sudah diinfo "
                 f"atau sudah bayar, {len(belum)} belum. "
                 f"Dari semua {len(target)} klien ber-notifikasi, {len(sudah)} sudah diinfo (CS {oleh['CS']}, AM {oleh['AM']}). "
                 f"Penawaran sesudah naik yang masih harga lama: {len(salah)}.")
    return {'judul': f'Follow up kenaikan harga domain {tld}', 'angka': angka, 'ringkas': ringkasan,
            'sorot': [{'label': 'Ditawari harga lama, belum diinfo', 'nilai': len(belum), 'buruk': bool(belum)},
                      {'label': 'Penawaran masih harga lama', 'nilai': len(salah), 'buruk': bool(salah)},
                      {'label': 'Sudah diinfo', 'nilai': len(sudah)}],
            'daftar_teks': teks,
            'tabel': [{'judul': f'Ditawari harga lama, belum diinfo ({len(belum)} klien, penawaran terbaru dulu)',
                       'kolom': ['Domain', 'Nomor WA', 'Ditawari', 'Tanggal', 'Kanal'], 'baris': baris_belum}],
            'periode': {'sebelum': [awal.isoformat(), (mulai - timedelta(days=1)).isoformat()],
                        'sesudah': [mulai.isoformat(), hari_ini.isoformat()]},
            'ket': f'Sumber: rekaman WA kanal CS ({", ".join(AKUN_CS)}) dan AM (wa-am). Klien ber-notifikasi = menerima pengingat '
                   f'otomatis atau rincian biaya untuk web {tld} dalam {NOTIF_HARI} hari sebelum harga naik, dan belum ada pesan '
                   '"pembayaran sudah diterima" sebelum harga naik. Sudah diinfo = sesudah harga naik tim mengirim pesan yang '
                   'menyebut kenaikan/harga baru/angka harga baru, atau penawaran baru dengan harga baru (pengingat otomatis tidak '
                   'dihitung). Konfirmasi bayar di luar kanal-kanal ini tidak terbaca.'}

# ---- wa3 dua jalur (u-011): iklan vd.id utama (robot oper ke CS di wa1) vs bidang (AI penuh di wa3) ----
LUNAS_RE = re.compile(r'pembayaran (?:anda|bapak|ibu|kakak)?\s*(?:sdh|sudah) (?:sy|saya|kami) terima', re.I)
RUPIAH_RE = re.compile(r'(?<![\d.])(\d{1,3}(?:\.\d{3})+)(?![\d.])|(?<![\d.,])(\d+(?:[.,]\d+)?)\s?(jt|juta|rb|ribu)\b', re.I)
NOMINAL_KUNCI_RE = re.compile(r'total|transfer|pembayaran|nominal|\bdp\b|biaya(?!\s+iklan)', re.I)
REKENING_RE = re.compile(r'0301545796|no\.? ?rek', re.I)
KE_TIM_RE = re.compile(r'cek(?:kan)? ke tim|sudah saya cekkan', re.I)
KODE_IKLAN_RE = re.compile(r'\(([a-z0-9\-]+)\)')   # kode halaman iklan di pesan formulir, mis. (hukum2)
LEAD_UJI = ('6285725249041',)   # nomor uji internal robot wa3
AICOID_RE = re.compile(r'ai automation|\(ai\d+\)', re.I)   # formulir iklan AI.co.id: "konsultasi jasa AI automation ... (ai3)"


def _rupiah_semua(teks):
    """Semua angka rupiah wajar (100 rb–50 jt) di teks: 1.200.000 / 1,2jt / 600rb."""
    hasil = []
    for a, b, s in RUPIAH_RE.findall(teks):
        x = int(a.replace('.', '')) if a else float(b.replace(',', '.')) * (1e6 if s.lower() in ('jt', 'juta') else 1e3)
        if 100_000 <= x <= 50_000_000:
            hasil.append(int(x))
    return hasil


def _nominal_bayar(teks_tim):
    """Nominal yang terakhir diminta tim sebelum konfirmasi bayar: angka sesudah kata total/transfer/DP/biaya terakhir.
    Biaya iklan dan harga perpanjangan tahun ke-2 dilewati."""
    for t in reversed(teks_tim):
        if re.search(r'perpanjang|per tahun|tahun ke', t, re.I):
            continue
        v = None
        for k in NOMINAL_KUNCI_RE.finditer(t):
            a = _rupiah_semua(t[k.end():k.end() + 60])
            if a:
                v = a[0]
        if v:
            return v
    return None


def _lead_wa3(dari):
    """Lead wa3 sejak `dari` (pesan pertama klien) + jalur, balasan, bayar. Chat lanjutan di wa1 ikut dihitung."""
    grup3, grup1 = {}, {}
    for m in _pesan_rekam('wa3', dari - timedelta(days=10), date.today()):
        grup3.setdefault(m['n'], []).append(m)
    for m in _pesan_rekam('wa1', dari, date.today()):
        grup1.setdefault(m['n'], []).append(m)
    hasil = []
    for n, ms in grup3.items():
        ai_co = any(AICOID_RE.search(m['t']) for m in ms)   # sebelum dipotong t0: sapaan AI bisa mendahului pesan klien
        klien = [m for m in ms if not m['kami']]
        if not klien or n in LEAD_UJI or 'Coba mas' in klien[0]['t']:
            continue
        t0 = klien[0]['w']
        for m in klien:   # klien lama yang mengisi formulir iklan lagi ≥7 hari kemudian = lead baru
            if KODE_IKLAN_RE.search(m['t']) and (datetime.fromisoformat(m['w'][:19]) - datetime.fromisoformat(t0[:19])).days >= 7:
                t0 = m['w']
        if t0[:10] < dari.isoformat():
            continue
        ms = [m for m in ms if m['w'] >= t0]
        klien, kami = [m for m in ms if not m['kami']], [m for m in ms if m['kami']]
        if not kami:
            jalur = 'tak dibalas'
        else:   # robot jalur utama langsung menyapa "lanjut di wa satunya"; jalur bidang dijawab AI
            jalur = 'utama' if any('wa satunya' in m['t'].lower() for m in kami[:3]) else 'ai'
        lanjut = [m for m in grup1.get(n, []) if m['w'] >= t0[:10]]
        semua = sorted(ms + lanjut, key=lambda m: m['w'])
        lunas = next((m for m in semua if m['kami'] and LUNAS_RE.search(m['t'])), None)
        x = {'n': n, 't': t0, 'jalur': jalur, 'kode': next((k.group(1) for k in map(KODE_IKLAN_RE.search, [m['t'] for m in klien]) if k), '–'),
             'balas': len(klien) > 1 or any(not m['kami'] for m in lanjut),
             'rekening': any(m['kami'] and REKENING_RE.search(m['t']) for m in semua),
             'ke_tim': any(KE_TIM_RE.search(m['t']) for m in kami), 'lunas': lunas and lunas['w'],
             'ai_co': ai_co, 'butuh': ' '.join(klien[0]['t'].split()), 'pesan_klien': len(klien),
             'balas_mnt': next(((datetime.fromisoformat(m['w'][:19]) - datetime.fromisoformat(t0[:19])).total_seconds() / 60
                                for m in kami if m['w'] >= t0), None)}
        if lunas:
            x['nominal'] = _nominal_bayar([m['t'] for m in semua if m['kami'] and m['w'] < lunas['w']])
            x['jam'] = (datetime.fromisoformat(lunas['w'][:19]) - datetime.fromisoformat(t0[:19])).total_seconds() / 3600
        hasil.append(x)
    return sorted(hasil, key=lambda x: x['t'])


def metrik_wa3_aicoid(mulai):
    """Iklan AI.co.id (jasa AI automation): lead wa3 yang dilayani penuh oleh AI, sejak `mulai` (tanggal iklan mulai)."""
    lead = [x for x in _lead_wa3(mulai) if x['ai_co']]
    if not lead:
        return {'judul': 'Iklan AI.co.id (jasa AI automation)', 'ringkas': f'Belum ada lead sejak {mulai.isoformat()}.'}
    koma = lambda v: f'{v:.1f}'.replace('.', ',')   # noqa: E731
    mnt = lambda v: '–' if v is None else f'{v:.0f} mnt' if v < 90 else f'{v / 60:.1f} jam'.replace('.', ',')   # noqa: E731
    balas = [x for x in lead if x['balas']]
    rek = [x for x in lead if x['rekening']]
    bayar = [x for x in lead if x['lunas']]
    ke_tim = [x for x in lead if x['ke_tim']]
    med_balas = statistics.median([x['balas_mnt'] for x in lead if x['balas_mnt'] is not None] or [0])
    status = lambda x: ('Transfer' if x['lunas'] else 'Dikirimi rekening' if x['rekening'] else 'Klien membalas' if x['balas']   # noqa: E731
                        else 'Belum membalas')
    butuh = lambda t: re.sub(r'^.*?kebutuhan saya:?\**\s*', '', t, flags=re.I)[:110]   # noqa: E731
    ringkasan = (f"{len(lead)} lead AI.co.id sejak {mulai.day} {BULAN_ID[mulai.month - 1]}, semua dilayani AI di wa3: "
                 f"{len(balas)} klien membalas lagi, {len(rek)} dikirimi rekening, {len(bayar)} transfer. "
                 f"Median balasan AI pertama {mnt(med_balas)}; {len(ke_tim)} chat AI bertanya ke tim.")
    return {'judul': 'Iklan AI.co.id: jasa AI automation, dilayani AI penuh (wa3)', 'ringkas': ringkasan,
            'sorot': [{'label': 'Lead', 'nilai': len(lead)}, {'label': 'Klien membalas', 'nilai': len(balas)},
                      {'label': 'Transfer', 'nilai': len(bayar), 'buruk': not bayar},
                      {'label': 'Balasan AI pertama (median)', 'nilai': mnt(med_balas)}],
            'tabel': [{'judul': f'Lead AI.co.id ({len(lead)}, terbaru dulu)',
                       'kolom': ['Nomor WA', 'Kode', 'Masuk', 'Kebutuhan klien', 'Pesan klien', 'Balasan AI pertama', 'Status'],
                       'kanan': [4, 5],
                       'baris': [[x['n'], x['kode'], x['t'][5:16], butuh(x['butuh']), x['pesan_klien'], mnt(x['balas_mnt']), status(x)]
                                 for x in sorted(lead, key=lambda x: x['t'], reverse=True)]}],
            'ket': 'Perekam WA wa3 (+ lanjutan wa1). Lead AI.co.id = chat wa3 yang memuat formulir "konsultasi jasa AI automation" '
                   'atau kode iklan (aiN). Klien membalas = klien mengirim pesan lagi sesudah pesan formulir. Transfer = pesan tim '
                   '"pembayaran ... sudah kami terima". Lead ini juga ikut terhitung di jalur Bidang (AI) pada metrik wa3 dua jalur.'}


def metrik_wa3_jalur(mulai):
    awal = mulai - timedelta(days=30)
    lead = _lead_wa3(awal)
    for x in lead:
        if x['t'][:10] < mulai.isoformat():
            x['jalur'] = 'sebelum'
    koma = lambda v, d=1: f'{v:.{d}f}'.replace('.', ',')   # noqa: E731
    jam = lambda h: f'{h:.0f} jam' if h < 48 else f'{h / 24:.1f} hari'.replace('.', ',')   # noqa: E731

    def ringkas_jalur(j):
        xs = [x for x in lead if x['jalur'] == j]
        bayar = [x for x in xs if x['lunas']]
        nilai = sum(x.get('nominal') or 0 for x in bayar)
        n = len(xs) or 1
        return xs, bayar, {
            'lead': len(xs), 'balas': f"{sum(x['balas'] for x in xs)} ({100 * sum(x['balas'] for x in xs) / n:.0f}%)",
            'bayar': len(bayar), 'konversi': 100 * len(bayar) / n, 'nilai': nilai,
            'rata': nilai / len(bayar) if bayar else None,
            'lama': statistics.median([x['jam'] for x in bayar]) if bayar else None,
            'tunggu': [x for x in xs if x['rekening'] and not x['lunas']], 'ke_tim': sum(x['ke_tim'] for x in xs)}

    _, _, u = ringkas_jalur('utama')
    _, _, a = ringkas_jalur('ai')
    _, _, sb = ringkas_jalur('sebelum')
    rp = lambda v: f'Rp{koma(v / 1e6)} jt' if v else '–'   # noqa: E731
    kol = (u, a, sb)
    baris = [['Lead masuk'] + [r['lead'] for r in kol],
             ['Klien membalas'] + [r['balas'] for r in kol],
             ['Transfer'] + [r['bayar'] for r in kol],
             ['Konversi'] + [f"{koma(r['konversi'])}%" for r in kol],
             ['Nilai transfer (±)'] + [rp(r['nilai']) for r in kol],
             ['Rata-rata per transfer'] + [rp(r['rata']) for r in kol],
             ['Median chat → bayar'] + [jam(r['lama']) if r['lama'] is not None else '–' for r in kol],
             ['Dikirimi rekening, belum transfer'] + [len(r['tunggu']) for r in kol],
             ['Chat AI bertanya ke tim', '–', a['ke_tim'], '–']]
    bayar = sorted([x for x in lead if x['lunas'] and x['jalur'] != 'sebelum'], key=lambda x: x['lunas'], reverse=True)
    nama = {'utama': 'Utama (CS)', 'ai': 'Bidang (AI)'}
    tunggu = sorted(u['tunggu'] + a['tunggu'], key=lambda x: x['t'], reverse=True)
    tabel = [{'judul': f"Perbandingan jalur sejak {mulai.day} {BULAN_ID[mulai.month - 1]} (lead wa3, lanjutan chat di wa1 ikut dihitung)",
              'kolom': ['Ukuran', 'Utama (CS)', 'Bidang (AI)', 'Sebelum (30 hr)'], 'baris': baris,
              'kanan': [1, 2, 3]},
             {'judul': f'Transfer sejak 2 jalur ({len(bayar)}, terbaru dulu)',
              'kolom': ['Nomor WA', 'Jalur', 'Kode iklan', 'Lead masuk', 'Bayar', 'Lama', 'Nominal (±)'], 'kanan': [5, 6],
              'baris': [[x['n'], nama[x['jalur']], x['kode'], x['t'][5:16], x['lunas'][5:16], jam(x['jam']),
                         (f"Rp{x['nominal'] // 1000} rb" if x['nominal'] < 1e6 else rp(x['nominal'])) if x.get('nominal') else '–']
                        for x in bayar]},
             {'judul': f'Sudah dikirimi rekening, belum transfer ({len(tunggu)}, terbaru dulu)',
              'kolom': ['Nomor WA', 'Jalur', 'Kode iklan', 'Lead masuk'],
              'baris': [[x['n'], nama[x['jalur']], x['kode'], x['t'][5:16]] for x in tunggu]}]
    ringkasan = (f"AI (bidang): {a['lead']} lead → {a['bayar']} transfer ({koma(a['konversi'])}%, {rp(a['nilai'])}); "
                 f"CS (utama): {u['lead']} lead → {u['bayar']} transfer ({koma(u['konversi'])}%, {rp(u['nilai'])}); "
                 f"30 hari sebelum 2 jalur: {koma(sb['konversi'])}%.")
    return {'judul': 'wa3 dua jalur: utama (CS) vs bidang (AI)', 'ringkas': ringkasan, 'tabel': tabel,
            'sorot': [{'label': 'Konversi AI (%)', 'nilai': round(a['konversi'], 1)},
                      {'label': 'Konversi CS (%)', 'nilai': round(u['konversi'], 1)},
                      {'label': 'Konversi sebelum (%)', 'nilai': round(sb['konversi'], 1)}],
            'ket': 'Perekam WA wa3 + wa1. Lead = chat wa3 yang pesan pertama kliennya jatuh di periode (nomor uji robot dibuang). '
                   'Jalur utama = sapaan pertama robot "lanjut di wa satunya"; selain itu jalur bidang (AI). Transfer = pesan tim '
                   '"pembayaran ... sudah kami terima" di wa3/wa1. Nominal = angka terakhir yang diminta tim sebelum konfirmasi '
                   '(perkiraan; DP terhitung DP). Biaya iklan vd.id dan biaya API robot belum tercatat, jadi untung/rugi belum dihitung.',
            'periode': {'sebelum': [awal.isoformat(), (mulai - timedelta(days=1)).isoformat()],
                        'sesudah': [mulai.isoformat(), date.today().isoformat()]}}


def hitung_sumber(sumber, mulai):
    sumber, _, jangkar = sumber.partition('@')
    m = _hitung_sumber(sumber, _tgl(jangkar) if jangkar else mulai)
    if jangkar and m.get('judul'):
        m['judul'] += f" · sejak {_tgl(jangkar).day} {_tgl(jangkar).strftime('%b')}"
        m['jangkar'] = jangkar
    if m.get('ringkas'):
        m['ringkas'] = re.sub(r'(\d)\.(?!\d{3}(?!\d))(\d)', r'\1,\2', m['ringkas'])   # desimal gaya Indonesia; titik ribuan (x.000) dibiarkan
        m['ringkas'] = re.sub(r'(\d),0(?!\d)', r'\1', m['ringkas'])
    return m


MANUAL_DIR = DIR / 'manual'   # metrik yang disusun Sekretaris (bot) sendiri: manual/<nama>.json berbentuk metrik biasa


def metrik_manual(nama):
    """Sumber manual:<nama>: isi berkas apa adanya (judul, ringkas, sorot, tabel, kartu, daftar_teks, ket)."""
    f = MANUAL_DIR / f'{nama}.json'
    try:
        m = json.loads(f.read_text())
    except (OSError, ValueError) as e:
        return {'galat': f'manual/{f.name}: {e}'}
    if not isinstance(m, dict):
        return {'galat': f'manual/{f.name}: isi harus objek JSON'}
    if _pasang_rid(m):
        with terkunci():   # baca ulang di dalam kunci supaya isian yang baru masuk tidak tertimpa
            try:
                m2 = json.loads(f.read_text())
                if _pasang_rid(m2):
                    tmp = f.with_suffix('.tmp')
                    tmp.write_text(json.dumps(m2, ensure_ascii=False, indent=1))
                    os.replace(tmp, f)
                m = m2
            except (OSError, ValueError):
                pass
    m.setdefault('periode', {})
    m['waktu'] = datetime.fromtimestamp(f.stat().st_mtime).astimezone().isoformat(timespec='seconds')
    return isi_minggu(m)


HARI_ID = ['Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu']


def _judul_sesi(j):
    """Judul sesi token.json → kalimat pendek: buang awalan [Tugas dari ..]/[Grup ..]/lampiran/markdown."""
    potong = len(j or '') >= 88   # token.json memotong judul ±90 huruf
    j = re.sub(r'\[Lampiran:[^\]]*\]?', '', j or '').replace('**', '').strip()
    g = re.match(r'\[Grup "([^"]+)"\]', j)
    if g:
        return f'Dipanggil di grup {g[1]}'
    if j.startswith('[Sesi sebelumnya direset'):
        return 'Lanjutan sesi sebelumnya (direset, konteks penuh)'
    j = re.sub(r'^(\[[^\]]{1,60}\]\s*)+', '', j)
    j = re.sub(r'^Tugas dari [^:]{1,30}:\s*', '', j)
    return ((j[:1].upper() + j[1:]) or '(tanpa judul)') + ('…' if potong else '')


def isi_minggu(m):
    """Metrik manual dengan "blok_minggu": true → blok tiap kartu diganti sesi Claude Senin–Minggu pekan ini
    dari token.json (nama kartu = nama token.json atau nama di config/webmaster.json). Dipanggil juga oleh
    status_api, jadi halaman selalu menampilkan data terbaru tanpa menunggu pantau."""
    if not m.get('blok_minggu') or not m.get('kartu'):
        return m
    try:
        t = json.loads(TOKEN_JSON.read_text())
    except (OSError, ValueError):
        return m
    try:
        alias = {w['nama']: w['token'] for w in json.loads(WEBMASTER_JSON.read_text())['webmaster']}
    except (OSError, ValueError, KeyError, TypeError):
        alias = {}
    orang = {p['nama']: p for p in t.get('pengguna') or []}
    hari_ini = date.today()
    senin = hari_ini - timedelta(days=hari_ini.weekday())
    tgl = [senin + timedelta(days=i) for i in range(7)]
    try:
        rangkum = json.loads(RANGKUM_SESI.read_text())
    except (OSError, ValueError):
        rangkum = {}
    for o in m['kartu']:
        p = orang.get(o.get('nama')) or orang.get(alias.get(o.get('nama')))
        if not p:
            continue
        per_hari = {d.isoformat(): [] for d in tgl}
        for s in p.get('sesi') or []:
            mulai_s = datetime.fromtimestamp(s['mulai'])
            for h in s.get('hari') or {}:
                if h in per_hari:
                    lanjut = mulai_s.date().isoformat() != h
                    r = (rangkum.get(f"{s['sid']}|{h}") or {}).get('ringkas')
                    per_hari[h].append({'jam': 'lanjut' if lanjut else mulai_s.strftime('%H.%M'),
                                        'judul': r or _judul_sesi(s.get('judul')), 'urut': (lanjut, s['mulai'])})   # sesi baru dulu, lanjutan di bawah
        o['minggu'] = [{'hari': HARI_ID[i], 'tgl': f'{d.day} {BULAN_ID[d.month - 1]}',
                        'hari_ini': d == hari_ini, 'nanti': d > hari_ini,
                        'sesi': [{k: x[k] for k in ('jam', 'judul')} for x in sorted(per_hari[d.isoformat()], key=lambda x: x['urut'])]}
                       for i, d in enumerate(tgl)]
        o.pop('blok', None)
    m['minggu_rangkum'] = bool(rangkum)
    m['minggu_label'] = f'Senin {senin.day} {BULAN_ID[senin.month - 1]} – Minggu {tgl[6].day} {BULAN_ID[tgl[6].month - 1]}'
    return m


def _hitung_sumber(sumber, mulai):
    if sumber.startswith('manual:'):
        return metrik_manual(sumber[7:])
    if sumber == 'kasus_support':
        return metrik_kasus_support(mulai)
    if sumber == 'installer_wp':
        return metrik_installer_wp(mulai)
    if sumber == 'laravel':
        return metrik_laravel(mulai)
    if sumber == 'crm_konsep':
        return metrik_crm_konsep(mulai)
    if sumber == 'konsep_wm':
        return metrik_konsep_wm(mulai)
    if sumber == 'omzet':
        return metrik_omzet(mulai)
    if sumber == 'webmaster':
        return metrik_webmaster(mulai)
    if sumber == 'kasus_tim':
        return metrik_kasus_tim(mulai)
    if sumber == 'kasus_ai':
        return metrik_kasus_ai(mulai)
    if sumber == 'kasus_harian':
        return metrik_kasus_harian(mulai)
    if sumber == 'wa3_jalur':
        return metrik_wa3_jalur(mulai)
    if sumber == 'am_followup':
        return metrik_am_followup(mulai)
    if sumber == 'konsep_token':
        return metrik_konsep_token(mulai)
    if sumber == 'notif_klien':
        return metrik_notif_klien(mulai)
    if sumber == 'konsep_order':
        return metrik_konsep_order(mulai)
    if sumber == 'konsep_hosting':
        return metrik_konsep_hosting(mulai)
    if sumber == 'wa3_aicoid':
        return metrik_wa3_aicoid(mulai)
    if sumber == 'kasus_meeting':
        return metrik_kasus_meeting(mulai)
    if sumber == 'efisiensi_langganan':
        return metrik_efisiensi_langganan(mulai)
    if sumber == 'konsep_halaman':
        return metrik_konsep_halaman(mulai)
    if sumber == 'order_legalitas':
        return metrik_order_legalitas(mulai)
    if sumber == 'ppj_notif':
        return metrik_ppj_notif(mulai)
    if sumber.startswith('ai:'):
        return metrik_ai(sumber[3:])
    if sumber.startswith('ai_orang:'):
        return metrik_ai_orang(sumber[9:], mulai)
    if sumber == 'installer_paket':
        return metrik_installer_paket(mulai)
    if sumber.startswith('bahasa:'):
        return metrik_bahasa(sumber[7:], mulai)
    if sumber.startswith('harga_domain:'):
        return metrik_harga_domain(sumber[13:], mulai)
    return {'galat': 'sumber tidak dikenal'}


def pantau(hanya=None, sumber_saja=None):
    """sumber_saja: hitung hanya sumber ini (mis. 'webmaster' 4x sehari); metrik sumber lain dibiarkan."""
    d = muat()
    hasil, cache = {}, {}
    for u in d['update']:
        if hanya and u['id'] != hanya:
            continue
        if u['status'] in ('selesai', 'dihentikan'):
            continue
        for s in u.get('sumber') or []:
            if sumber_saja and sumber_saja not in (s.partition('@')[0], s.partition(':')[0]):
                continue
            kunci = (s, u['mulai'] if not s.startswith('ai:') and '@' not in s else '')
            if kunci not in cache:
                try:
                    cache[kunci] = hitung_sumber(s, _tgl(u['mulai']))
                except Exception as e:  # noqa: BLE001 — satu sumber gagal tidak boleh menghentikan yang lain
                    cache[kunci] = {'galat': f'{type(e).__name__}: {str(e)[:200]}'}
                cache[kunci]['waktu'] = sekarang()
            hasil.setdefault(u['id'], {})[s] = cache[kunci]
    with terkunci():
        d = muat()
        hari = date.today().isoformat()
        for u in d['update']:
            if u['id'] not in hasil:
                continue
            u['metrik'] = {**{k: v for k, v in (u.get('metrik') or {}).items() if k in u.get('sumber', [])}, **hasil[u['id']]}
            # Cuplikan harian angka "sesudah" untuk melihat tren
            riw = u.setdefault('riwayat_metrik', {})
            for s, m in hasil[u['id']].items():
                if 'galat' in m:
                    continue
                titik = {a['label']: a['sesudah'] for a in m.get('angka') or []}
                titik.update({x['label']: x['nilai'] for x in m.get('sorot') or []})
                r = [x for x in riw.get(s, []) if x['t'] != hari] + [{'t': hari, 'v': titik}]
                riw[s] = r[-RIWAYAT_MAKS:]
        if not hanya and not sumber_saja:
            d['pantau_terakhir'] = sekarang()
        simpan(d)
        kondisi_ada = {u['id']: ' '.join(k['isi'][:40] for k in u['kondisi']) for u in d['update'] if u['id'] in hasil}
    # Laporan kasus harian sekali per tanggal sebagai kondisi (riwayat; tabel di kartu hanya hari terakhir)
    for uid, ms in hasil.items():
        m = ms.get('kasus_harian') or {}
        if m.get('kondisi_harian') and m['kondisi_harian'][:40] not in kondisi_ada.get(uid, ''):
            tambah_kondisi(uid, m['kondisi_harian'], oleh='Claude')
    return hasil


# ---------- penilaian Claude ----------

SKEMA_NILAI = {
    'type': 'object', 'required': ['ringkasan', 'update'],
    'properties': {
        'ringkasan': {'type': 'string', 'description': '2–4 kalimat: gambaran umum semua update minggu ini, yang paling butuh perhatian disebut duluan'},
        'update': {'type': 'array', 'items': {
            'type': 'object', 'required': ['id', 'kondisi', 'saran_status', 'langkah'],
            'properties': {
                'id': {'type': 'string'},
                'kondisi': {'type': 'string', 'description': 'kondisi terbaru 1–3 kalimat, sebut angka bila ada'},
                'saran_status': {'type': 'string', 'enum': list(STATUS)},
                'langkah': {'type': 'string', 'description': 'satu langkah konkret berikutnya untuk pemilik, atau data yang perlu dicatat'},
            }}},
    },
}

PROMPT_NILAI = """Kamu membantu pemilik Velocity Developer (jasa pembuatan website, Indonesia) memantau perubahan
yang sedang diterapkan di perusahaan. Untuk tiap update di bawah: baca jurnal (apa yang diubah & apa yang
mau dipantau), catatan kondisi dari pemilik/tim, dan metrik otomatis (sebelum vs sesudah tanggal mulai).

Tulis kondisi terbaru yang jujur dan singkat dalam bahasa Indonesia sehari-hari:
- Pakai angka metrik bila ada. Sebut bila datanya belum cukup (mis. baru beberapa hari, tidak ada pembanding).
- Bedakan fakta dari dugaan. Jangan memuji tanpa angka.
- Bila tidak ada metrik otomatis dan catatan terakhir sudah lama (>7 hari), katakan kondisinya belum tercatat
  dan sarankan data apa yang perlu dicatat pemilik.
- saran_status: bagus (terbukti membaik), perlu_perhatian (memburuk / ada hambatan), berjalan (belum bisa dinilai).
- langkah: satu tindakan konkret, bukan nasihat umum.
Tanggal hari ini: {hari}.

DATA:
{data}
"""


def _ringkas_untuk_claude(u):
    m = {}
    for s, x in (u.get('metrik') or {}).items():
        if 'galat' in x:
            m[s] = {'galat': x['galat']}
            continue
        m[s] = {k: x[k] for k in ('judul', 'ringkas', 'angka', 'sorot', 'ket', 'periode') if k in x}
        for k in ('paket', 'contoh', 'contoh_baik', 'daftar_teks', 'seri'):
            if x.get(k):
                m[s][k] = x[k]
        if 'orang' in x:
            m[s]['orang'] = [{k: o[k] for k in ('nama', 'hari_aktif', 'panggilan', 'minim')} for o in x['orang']]
    return {'id': u['id'], 'judul': u['judul'], 'mulai': u['mulai'], 'divisi': u.get('divisi'), 'status': u['status'],
            'jurnal': u.get('jurnal'), 'yang_dipantau': u.get('pantau'),
            'kondisi': [{'waktu': k['waktu'][:10], 'oleh': k['oleh'], 'isi': k['isi']} for k in u['kondisi'][-6:]],
            'metrik': m}


def nilai(oleh='Claude'):
    d = muat()
    aktif = [u for u in d['update'] if u['status'] not in ('selesai', 'dihentikan')]
    if not aktif:
        return {'galat': 'tidak ada update aktif'}
    prompt = PROMPT_NILAI.format(hari=date.today().isoformat(),
                                 data=json.dumps([_ringkas_untuk_claude(u) for u in aktif], ensure_ascii=False, indent=1))
    mulai = time.time()
    run = subprocess.run([CLAUDE, '-p', '--model', 'sonnet', '--output-format', 'json', '--no-session-persistence',
                          '--tools', '', '--json-schema', json.dumps(SKEMA_NILAI)],
                         input=prompt, capture_output=True, text=True, timeout=900, cwd='/tmp')
    hasil = json.loads(run.stdout)
    _catat_pemakaian(hasil)
    data = hasil.get('structured_output')
    if not isinstance(data, dict) or hasil.get('is_error'):
        return {'galat': str(hasil.get('result') or 'tanpa keluaran JSON')[:400]}
    waktu = sekarang()
    ada = {u['id'] for u in aktif}
    for x in data.get('update') or []:
        if x.get('id') not in ada:
            continue
        isi = x['kondisi'].strip() + (f"\n\nLangkah berikutnya: {x['langkah'].strip()}" if x.get('langkah') else '')
        tambah_kondisi(x['id'], isi, oleh=oleh, waktu=waktu, jenis='claude')
        with terkunci():
            d = muat()
            u = cari(d, x['id'])
            if u:
                u['saran_status'] = x.get('saran_status') if x.get('saran_status') in STATUS else None
                simpan(d)
    ringkasan = {'waktu': waktu, 'ringkasan': data.get('ringkasan', ''), 'detik': round(time.time() - mulai),
                 'biaya_usd': round(float(hasil.get('total_cost_usd') or 0), 2)}
    (DIR / 'nilai.json').write_text(json.dumps(ringkasan, ensure_ascii=False))
    return ringkasan


def _catat_pemakaian(hasil, mode='nilai'):
    for model, x in (hasil.get('modelUsage') or {}).items():
        masuk, baca, buat = (int(x.get(k) or 0) for k in ('inputTokens', 'cacheReadInputTokens', 'cacheCreationInputTokens'))
        keluar = int(x.get('outputTokens') or 0)
        baris = {'ts': datetime.utcnow().isoformat(timespec='seconds') + '+00:00', 'domain': 'velocity-update',
                 'run': f'velocity-update-{mode}', 'mode': mode, 'peran': 'velocity_update', 'script': 'velocity_update.py',
                 'sumber': 'claude', 'model_id': 'claude-code', 'model': model, 'permintaan': 1,
                 'prompt_tokens': masuk + baca + buat, 'completion_tokens': keluar, 'total_tokens': masuk + baca + buat + keluar,
                 'input_tokens': masuk, 'cache_read_tokens': baca, 'cache_creation_tokens': buat,
                 'biaya_usd': round(float(x.get('costUSD') or 0), 4), 'ok': not hasil.get('is_error')}
        try:
            with open(AI_USAGE, 'a') as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                f.write(json.dumps(baris, ensure_ascii=False) + '\n')
        except OSError:
            pass


def nilai_berjalan():
    """Penilaian sedang jalan? (dipakai API supaya tombol tidak memicu dua kali)"""
    try:
        pid = int((DIR / 'nilai.pid').read_text())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def mulai_nilai_latar():
    if nilai_berjalan():
        return 'sedang_jalan'
    log = open(LOG_NILAI, 'a')
    p = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), 'nilai', '--pantau-dulu'],
                         stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    (DIR / 'nilai.pid').write_text(str(p.pid))
    return None


# ---------- rangkuman sesi Claude per hari (kartu blok_minggu) ----------
RANGKUM_SESI = DIR / 'rangkum-sesi.json'   # {"<sid>|<YYYY-MM-DD>": {"ringkas", "tanda", "waktu"}}
PROYEK_CLAUDE = Path('/root/.claude/projects')
SKEMA_RANGKUM = {'type': 'object', 'required': ['sesi'], 'properties': {'sesi': {'type': 'array', 'items': {
    'type': 'object', 'required': ['kunci', 'ringkas'],
    'properties': {'kunci': {'type': 'string'}, 'ringkas': {'type': 'string'}}}}}}
PROMPT_RANGKUM = (
    'Berikut potongan percakapan sesi Claude Code tim webmaster Velocity Developer, satu potongan per sesi per hari '
    '(pesan USER = permintaan orangnya, CLAUDE = jawaban). Untuk tiap potongan tulis SATU kalimat bahasa Indonesia, '
    'maks 110 huruf, tentang apa yang sedang dikerjakan dan hasilnya bila jelas (mis. "Pindah ppphindonesia.com ke '
    'velocitydatacenter.biz, selesai"). Mulai dengan kata kerja, sebut domain/sistem/server yang disentuh, tanpa nama '
    'orang, tanpa kata "user" atau "sesi". Abaikan teks pengingat/aturan bot seperti "[Pengingat ketua ...]". '
    'Bila isinya hanya sapaan/tes, tulis "Tes/sapaan singkat". Kembalikan kunci persis seperti yang diberikan.\n\n')


def _teks_pesan(r):
    """Teks yang ditulis manusia/Claude di satu baris transkrip (tanpa tool, thinking, system-reminder)."""
    c = (r.get('message') or {}).get('content')
    if isinstance(c, list):
        c = '\n'.join(b.get('text', '') for b in c if isinstance(b, dict) and b.get('type') == 'text')
    if not isinstance(c, str) or r.get('isMeta'):
        return ''
    c = re.sub(r'<(system-reminder|command-[a-z]+|local-command-[a-z]+)>.*?</\1>', '', c, flags=re.S)
    c = re.sub(r'</?channel[^>]*>', '', c)
    return re.sub(r'\s+', ' ', c).strip()


def _potongan_sesi(f, hari):
    """{tgl: (jumlah pesan, potongan teks)} untuk tanggal di `hari` dari satu transkrip."""
    pesan = {}
    try:
        with open(f) as fh:
            for ln in fh:
                if '"type":"user"' not in ln and '"type":"assistant"' not in ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if r.get('type') not in ('user', 'assistant') or not r.get('timestamp'):
                    continue
                tgl = datetime.fromisoformat(r['timestamp'].replace('Z', '+00:00')).astimezone().date().isoformat()
                if tgl not in hari:
                    continue
                t = _teks_pesan(r)
                if t:
                    pesan.setdefault(tgl, []).append(('USER' if r['type'] == 'user' else 'CLAUDE', t))
    except OSError:
        return {}
    keluar = {}
    for tgl, xs in pesan.items():
        user = [t for s, t in xs if s == 'USER']
        claude = [t for s, t in xs if s == 'CLAUDE']
        bagian = [f'USER: {user[0][:1500]}'] if user else []
        bagian += [f'USER: {t[:300]}' for t in user[1:][-8:]]
        bagian += [f'CLAUDE (akhir): {claude[-1][:700]}'] if claude else []
        keluar[tgl] = (len(xs), '\n'.join(bagian)[:4000])
    return keluar


def rangkum_sesi(batas=None):
    """Rangkum sesi Claude Senin–Minggu pekan ini milik orang di kartu blok_minggu; hanya sesi-hari yang
    pesannya bertambah sejak dirangkum terakhir. Claude haiku, 12 potongan per panggilan."""
    try:
        cache = json.loads(RANGKUM_SESI.read_text())
    except (OSError, ValueError):
        cache = {}
    nama = set()
    for u in muat()['update']:
        for k, m in (u.get('metrik') or {}).items():
            if k.startswith('manual:') and isinstance(m, dict) and m.get('blok_minggu'):
                nama |= {o.get('nama') for o in m.get('kartu') or []}
    try:
        nama |= {w['token'] for w in json.loads(WEBMASTER_JSON.read_text())['webmaster'] if w['nama'] in nama}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    t = json.loads(TOKEN_JSON.read_text())
    hari_ini = date.today()
    senin = hari_ini - timedelta(days=hari_ini.weekday())
    hari = {(senin + timedelta(days=i)).isoformat() for i in range(hari_ini.weekday() + 1)}
    berkas = {f.stem: f for f in PROYEK_CLAUDE.glob('*/*.jsonl')}
    antre = []
    for p in t.get('pengguna') or []:
        if p.get('nama') not in nama:
            continue
        for s in p.get('sesi') or []:
            hs = hari & set(s.get('hari') or {})
            if not hs or s['sid'] not in berkas:
                continue
            for tgl, (n, teks) in _potongan_sesi(berkas[s['sid']], hs).items():
                kunci = f"{s['sid']}|{tgl}"
                if (cache.get(kunci) or {}).get('tanda') != n:
                    antre.append((kunci, n, teks))
    antre = antre[:batas] if batas else antre
    galat = 0
    for i in range(0, len(antre), 12):
        kelompok = antre[i:i + 12]
        prompt = PROMPT_RANGKUM + '\n\n'.join(f'=== kunci: {k}\n{teks}' for k, _, teks in kelompok)
        try:
            run = subprocess.run([CLAUDE, '-p', '--model', 'haiku', '--output-format', 'json', '--no-session-persistence',
                                  '--tools', '', '--json-schema', json.dumps(SKEMA_RANGKUM)],
                                 input=prompt, capture_output=True, text=True, timeout=300, cwd='/tmp')
            hasil = json.loads(run.stdout)
            _catat_pemakaian(hasil, mode='rangkum_sesi')
            data = {x['kunci']: str(x['ringkas']).strip()[:140] for x in (hasil.get('structured_output') or {}).get('sesi') or []
                    if x.get('kunci') and x.get('ringkas')}
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            print(f'galat kelompok {i // 12 + 1}: {e}', file=sys.stderr)
            galat += 1
            continue
        for k, n, _ in kelompok:
            if k in data:
                cache[k] = {'ringkas': data[k], 'tanda': n, 'waktu': sekarang()}
        RANGKUM_SESI.write_text(json.dumps(cache, ensure_ascii=False))
    batas_lama = (senin - timedelta(days=21)).isoformat()   # simpan 3 pekan terakhir saja
    cache = {k: v for k, v in cache.items() if k.split('|')[1] >= batas_lama}
    RANGKUM_SESI.write_text(json.dumps(cache, ensure_ascii=False))
    return len(antre), galat

# ---------- CLI ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='perintah', required=True)
    sub.add_parser('daftar')
    t = sub.add_parser('tambah')
    for a in ('judul', 'mulai'):
        t.add_argument(f'--{a}', required=True)
    for a in ('divisi', 'jurnal', 'pantau', 'sumber', 'status'):
        t.add_argument(f'--{a}', default='')
    t.add_argument('--oleh', default='Claude')
    k = sub.add_parser('kondisi')
    k.add_argument('id')
    k.add_argument('isi')
    k.add_argument('--oleh', default='Claude')
    k.add_argument('--status')
    p = sub.add_parser('pantau')
    p.add_argument('--id')
    p.add_argument('--sumber', help='hanya sumber ini, mis. webmaster')
    km = sub.add_parser('meeting', help='tandai kasus Support untuk dibahas di meeting (tabel di update yang bersumber kasus_meeting)')
    km.add_argument('nomor')
    km.add_argument('catatan')
    km.add_argument('--kasus', type=int, help='id kasus CRM; bawaan = kasus terbaru nomor itu')
    km.add_argument('--temuan', default='')
    rs = sub.add_parser('rangkum-sesi', help='rangkum sesi Claude pekan ini untuk kartu blok_minggu (Claude haiku)')
    rs.add_argument('--batas', type=int, help='maks sesi-hari yang dirangkum (uji coba)')
    sub.add_parser('sandi')
    n = sub.add_parser('nilai')
    n.add_argument('--pantau-dulu', action='store_true')
    a = ap.parse_args()

    if a.perintah == 'sandi':
        galat = atur_sandi(sys.stdin.read())
        print(galat or f'sandi disimpan di {SANDI}; semua sesi lama keluar')
        return 1 if galat else 0
    if a.perintah == 'daftar':
        for u in muat()['update']:
            akhir = u['kondisi'][-1] if u['kondisi'] else None
            print(f"{u['id']}  {u['mulai']}  [{u['status']}]  {u['judul']}")
            if akhir:
                print(f"         terakhir {akhir['waktu'][:10]} ({akhir['oleh']}): {akhir['isi'][:110]}")
        return 0
    if a.perintah == 'tambah':
        body = {k: getattr(a, k) for k in ('judul', 'mulai', 'divisi', 'jurnal', 'pantau')}
        body['status'] = a.status or 'berjalan'
        body['sumber'] = [s.strip() for s in a.sumber.split(',') if s.strip()]
        u, galat = tambah_update(body, a.oleh)
        print(galat or f"ditambahkan {u['id']}")
        return 1 if galat else 0
    if a.perintah == 'kondisi':
        u, galat = tambah_kondisi(a.id, a.isi, a.oleh, a.status)
        print(galat or 'kondisi dicatat')
        return 1 if galat else 0
    if a.perintah == 'meeting':
        galat = tandai_kasus_meeting(a.nomor, a.catatan, a.kasus, a.temuan)
        if galat:
            print(galat)
            return 1
        for uid, m in pantau(sumber_saja='kasus_meeting').items():
            print(f"{uid}: {m['kasus_meeting'].get('galat') or m['kasus_meeting'].get('ringkas')}")
        return 0
    if a.perintah == 'rangkum-sesi':
        n, galat = rangkum_sesi(a.batas)
        print(f'{n} sesi-hari dirangkum, {galat} kelompok gagal')
        return 1 if galat else 0
    if a.perintah == 'pantau':
        h = pantau(a.id, a.sumber)
        for uid, m in h.items():
            for s, x in m.items():
                print(f"{uid} {s}: {x.get('galat') or x.get('ringkas')}")
        return 0
    if a.perintah == 'nilai':
        try:
            print(f'[{sekarang()}] mulai penilaian', flush=True)
            if a.pantau_dulu:
                pantau()
            r = nilai()
            print(json.dumps(r, ensure_ascii=False), flush=True)
            return 1 if 'galat' in r else 0
        finally:
            try:
                if int((DIR / 'nilai.pid').read_text()) == os.getpid():
                    (DIR / 'nilai.pid').unlink()
            except (OSError, ValueError):
                pass
    return 2


if __name__ == '__main__':
    sys.exit(main())
