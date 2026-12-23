"""Penilai email formulir beku VelocityGuard (15 Des 2026, permintaan user: "jalankan 1 dan 2", tanpa captcha).

Email formulir yang dibekukan exim (kuat, atau "ragu" = formulir + 1 istilah) dinilai di sini tiap putaran judol_periksa:
1. Sidik jari kampanye: teks dipecah jadi 3-kata (shingle, hash crc32), dibanding semua email terdeteksi Sanke+Shiro 7 hari.
   Mirip (Jaccard ≥ AMBANG_MIRIP) email dari ≥ SITUS_KAMPANYE-1 situs lain, atau ≥ AMBANG_SPAM dengan email yang sudah dinilai spam
   → spam, tetap beku. Uji data 8–15 Des: craybet (spintax) lintas situs min 0,218; craybet vs spam lain maks 0,085.
2. Selain itu dinilai AI (model fungsi 'judi' di /ai): pesan pelanggan asli → dicairkan & dikirim; spam → tetap beku.
   "ragu" (dulu terkirim) dilepas kecuali AI yakin spam; "kuat" (dulu beku) dilepas hanya bila AI yakin asli.
   AI gagal: ragu dilepas setelah TUNGGU_LEPAS (perilaku lama), kuat tetap beku (dihapus exim 3 hari).
Status per email di SIDIK (dipakai juga tab /server/spam). Pemanggil: server_pantau.judol_periksa.
"""
import json
import re
import threading
import time
import urllib.request
import zlib
from pathlib import Path

import server_judi

SIDIK = Path('/var/lib/velocity/server-pantau/judol-sidik.json')  # {"host|id": {t, situs, sid[], putusan?, oleh?, alasan?}}
AMBANG_MIRIP = 0.15
AMBANG_SPAM = 0.3  # mirip email yang sudah dinilai spam: lebih ketat (satu putusan salah tak boleh merembet ke pesan asli)
SITUS_KAMPANYE = 3   # situs berbeda, termasuk situs email itu sendiri
MIN_SIDIK = 12       # pesan terlalu pendek → tak dinilai sidik (langsung AI)
SIMPAN_HARI = 7
TUNGGU_LEPAS = 1800
YAKIN = 70
AI_MAKS = 10         # panggilan AI per putaran per server (batas biaya)
_kunci = threading.Lock()

# catatan kaki notifikasi formulir (CF7 EN/ID, templat tema) dibuang: sama di semua situs, bukan isi pengunjung
EKOR = re.compile(r'^\s*-{2,3}\s*$|contact\s*form\s*was\s*submitted|formulir\s*kontak\s*telah\s*dikirim|sent\s*(?:via|from)\s*'
                  r'(?:the\s*|a\s*)?(?:website\s*)?contact\s*form|dikirim\s*(?:dari|melalui)\s*(?:sebuah\s*)?formulir', re.I)

MODERASI = re.compile(r'please moderate:|mohon moderasi:', re.I)

SISTEM = """Kamu memeriksa email notifikasi formulir kontak situs bisnis Indonesia yang dikirim ke pemilik situs.
Tentukan apakah isi formulir itu ditulis calon pelanggan/pengunjung ASLI (pertanyaan, pesanan, keluhan, lamaran, kerja sama nyata),
atau SPAM robot (promosi judi/kasino/slot/betting, obat, konten dewasa, kripto/forex, SEO/backlink, penipuan, teks acak/templat massal).
Pesan asli tetap asli walau menyebut kata seperti "casino" atau "bonus" dalam konteks wajar (mis. minta penawaran peredam ruang kasino).
Balas HANYA JSON: {"asli": true|false, "yakin": 0-100, "alasan": "maks 20 kata, bahasa Indonesia"}"""


def sidik(teks):
    baris = []
    for b in (teks or '').splitlines():
        if EKOR.search(b):
            break
        baris.append(b)
    t = re.sub(r'\S+@\S+|https?://\S+|\d+', ' ', '\n'.join(baris).lower())
    w = re.findall(r'[^\W\d_]{3,}', t)
    return sorted({zlib.crc32(' '.join(w[i:i + 3]).encode()) for i in range(max(len(w) - 2, 0))})


def mirip(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a and b else 0.0


def _situs(dari):
    m = re.search(r'@([\w.-]+)', dari or '')
    return m.group(1).lower().rstrip('.>') if m else ''


def kampanye(kunci, e, pool):
    """Alasan spam bila email `e` bagian kampanye lintas situs / mirip email yang sudah dinilai spam; None bila tidak."""
    if len(e.get('sid') or []) < MIN_SIDIK:
        return None
    situs, spam = set(), 0
    for k, x in pool.items():
        if k == kunci or len(x.get('sid') or []) < MIN_SIDIK:
            continue
        m = mirip(e['sid'], x['sid'])
        if m < AMBANG_MIRIP:
            continue
        if x.get('situs') and x['situs'] != e.get('situs'):
            situs.add(x['situs'])
        spam += m >= AMBANG_SPAM and x.get('putusan') == 'spam'
    if len(situs) + 1 >= SITUS_KAMPANYE:
        return f'kampanye: isi mirip email di {len(situs)} situs lain'
    if spam:
        return f'mirip {spam} email yang sudah dinilai spam'
    return None


def nilai_ai(subjek, teks, situs):
    m = server_judi.model_ai()
    bukti = json.dumps({'situs': situs, 'subjek': (subjek or '')[:200], 'isi': (teks or '')[:3000]}, ensure_ascii=False)
    badan = json.dumps({'model': m['model'], 'temperature': 0, 'max_tokens': 2000,  # model gateway bernalar dulu: 300 habis sebelum JSON
                        'messages': [{'role': 'system', 'content': SISTEM}, {'role': 'user', 'content': bukti}]}).encode()
    req = urllib.request.Request(f"{m['endpoint']}/chat/completions", data=badan, headers={
        'Content-Type': 'application/json', 'Authorization': f"Bearer {m['api_key']}", 'User-Agent': 'Mozilla/5.0 VelocityDashboard/1.0'})
    with urllib.request.urlopen(req, timeout=90) as r:
        j = json.loads(r.read())
    server_judi._catat_token(m['model'], j.get('usage') or {}, True, situs)
    d = server_judi._urai_json(j['choices'][0]['message'].get('content'))
    return {'asli': d.get('asli') is True, 'yakin': max(0, min(100, int(d.get('yakin') or 0))), 'alasan': str(d.get('alasan') or '')[:200]}


def _baca():
    try:
        return json.loads(SIDIK.read_text())
    except (OSError, ValueError):
        return {}


def _tulis(isi):
    SIDIK.parent.mkdir(parents=True, exist_ok=True)
    tmp = SIDIK.with_suffix('.tmp')
    tmp.write_text(json.dumps(isi, separators=(',', ':')))
    tmp.replace(SIDIK)


def status(host):
    """{id: {putusan, oleh, alasan}} untuk tab /server/spam."""
    return {k.split('|', 1)[1]: {x: v[x] for x in ('putusan', 'oleh', 'alasan') if x in v}
            for k, v in _baca().items() if k.startswith(host + '|') and v.get('putusan')}


def calon(p):
    return (p.get('beku') and (p.get('formulir') or p.get('ragu')) and not p.get('massal')
            and not {'phishing', 'uji'} & set(p.get('kategori') or []))


def nilai(host, pesan, ambil_teks, lepas, kini=None, ai=nilai_ai):
    """Satu putaran untuk satu server. ambil_teks(ids) → {id: {from, subjek, teks}}; lepas(ids) → hasil agen judol_lepas.
    Return daftar putusan baru [{id, putusan, oleh, alasan, dari, subjek}]."""
    kini = kini or time.time()
    with _kunci:
        pool = {k: v for k, v in _baca().items() if kini - v.get('t', 0) < SIMPAN_HARI * 86400}
    def perlu(p):
        e = pool.get(f"{host}|{p['id']}")
        return not e or (calon(p) and not e.get('putusan') and 'teks' not in e)
    baru = [p['id'] for p in pesan if p.get('ada_isi') and perlu(p)][:50]
    teks = ambil_teks(baru) if baru else {}
    per_id = {p['id']: p for p in pesan}
    for i, x in teks.items():
        pool[f'{host}|{i}'] = {'t': int(per_id.get(i, {}).get('t') or kini), 'situs': _situs(x.get('from') or per_id.get(i, {}).get('dari')),
                               # moderasi komentar WP: templat sama di semua situs → bukan bahan sidik kampanye
                               'sid': [] if MODERASI.search(x.get('subjek') or '') else sidik(x.get('teks'))}
        if calon(per_id.get(i, {})):  # subjek & isi hanya untuk email yang akan dinilai AI
            pool[f'{host}|{i}'].update({'subjek': (x.get('subjek') or '')[:200], 'teks': (x.get('teks') or '')[:3000]})
    hasil, dilepas, panggil_ai = [], [], 0
    for p in pesan:
        k = f"{host}|{p['id']}"
        e = pool.get(k)
        if not calon(p) or (e and e.get('putusan')):
            continue
        putusan = alasan = oleh = None
        if e:
            alasan = kampanye(k, e, pool)
            if alasan:
                putusan, oleh = 'spam', 'kampanye'
            elif panggil_ai < AI_MAKS:
                panggil_ai += 1
                try:
                    r = ai(e.get('subjek'), e.get('teks'), e.get('situs'))
                    yakin_spam = not r['asli'] and r['yakin'] >= YAKIN
                    yakin_asli = r['asli'] and r['yakin'] >= YAKIN
                    putusan = 'asli' if (yakin_asli if p.get('tingkat') == 'kuat' else not yakin_spam) else 'spam'
                    oleh, alasan = 'ai', f"{'asli' if r['asli'] else 'spam'} {r['yakin']}%: {r['alasan']}"
                except Exception as ex:  # noqa: BLE001 — AI mati tidak boleh menghentikan pantauan
                    print(f'judol_nilai ai {host} {p["id"]}: {ex}')
        if not putusan and p.get('ragu') and kini - p.get('t', kini) >= TUNGGU_LEPAS:
            putusan, oleh, alasan = 'asli', 'waktu', 'belum bisa dinilai 30 menit, dilepas seperti aturan lama (email lemah terkirim)'
        if not putusan:
            continue
        if not e:
            e = pool[k] = {'t': int(p.get('t') or kini), 'situs': _situs(p.get('dari')), 'sid': []}
        e.update({'putusan': putusan, 'oleh': oleh, 'alasan': alasan, 'tn': int(kini)})
        hasil.append({'id': p['id'], 'putusan': putusan, 'oleh': oleh, 'alasan': alasan, 'dari': p.get('dari'), 'subjek': p.get('subjek')})
        if putusan == 'asli':
            dilepas.append(p['id'])
    if dilepas:
        r = lepas(dilepas)
        if not r.get('ok'):  # gagal cair → tandai ulang agar dicoba putaran berikut
            for x in hasil:
                if x['id'] in dilepas:
                    pool[f"{host}|{x['id']}"].pop('putusan', None)
                    x['gagal'] = r.get('error') or 'gagal'
    for v in pool.values():
        v.pop('teks', None) if v.get('putusan') else None  # isi hanya disimpan selama belum diputus (bahan AI)
    with _kunci:
        lain = {k: v for k, v in _baca().items() if not k.startswith(host + '|') and kini - v.get('t', 0) < SIMPAN_HARI * 86400}
        _tulis({**lain, **{k: v for k, v in pool.items() if k.startswith(host + '|')}})
    return hasil
