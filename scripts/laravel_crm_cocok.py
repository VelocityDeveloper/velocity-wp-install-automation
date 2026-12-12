#!/usr/bin/env python3
"""Cocokkan project Laravel lama ke project CRM (tb_cs_main_project) lewat domain & nomor WA (11 Des 2026).

  laravel_crm_cocok.py              -> tulis kandidat ke /var/lib/velocity/laravel/crm-kandidat.json + ringkasan (tidak mengubah project)
  laravel_crm_cocok.py --terapkan   -> tautkan kandidat berstatus "pasti" dari berkas itu (dicek ulang ke CRM satu per satu)

Status: pasti = tepat satu project CRM tersisa (sesudah domain persis / pilihan web-vs-apk dari judul);
ragu = lebih dari satu atau bentrok dengan project Laravel lain -> tautkan manual di dash (tombol Project CRM).
"""
import json
import re
import sys
import time

import laravel_proyek as L

BERKAS = L.DASAR / 'crm-kandidat.json'
DOMAIN_TEKS = re.compile(r'\b((?:[a-z0-9-]+\.)+[a-z]{2,})\b', re.I)
HP_TEKS = re.compile(r'(?:\+?62|0)8[\d\s.-]{7,15}\d')
ABAIKAN = L.REF_ABAIKAN + ('laravel.', 'project-')
# Project aplikasi HP: 'aplikasi Android/iOS', apk, flutter. Bukan sekadar kata Android ('+ API Android' = web).
APK = re.compile(r'\b(?:aplikasi|app)\s+(?:android|ios|mobile|hp)\b|\bapk\b|flutter|^android', re.I)
# Order yang bukan pengerjaan aplikasi (hosting/iklan/email) tidak pernah jadi pasangan project Laravel
# "Pembuatan Tanpa Domain(+Hosting)" = project pengerjaan, bukan order domain/hosting
BUKAN_KERJA = re.compile(r'space|iklan|email|^(?!pembuatan).*(domain|hosting)$|perpanjang', re.I)
LEBIH_LAMA = 45 * 86400  # order CRM >45 hari sebelum project dibuat = order lama klien, bukan project ini


def calon_domain(p):
    teks = ' '.join(str(p.get(k) or '') for k in ('domain', 'onprogress', 'judul', 'klien')).lower()
    return list(dict.fromkeys(d for d in DOMAIN_TEKS.findall(teks)
                              if L.DOMAIN_RE.match(d) and not any(a in d for a in ABAIKAN) and not d.endswith(('.md', '.js', '.php'))))


def calon_hp(p):
    teks = ' '.join(str(p.get(k) or '') for k in ('klien', 'judul'))
    return list(dict.fromkeys(L.angka_hp(h) for h in HP_TEKS.findall(teks) if L.angka_hp(h)))


_cache = {}


def cari(q):
    if q not in _cache:
        _cache[q] = L.cari_crm(q)
        time.sleep(0.2)  # CRM produksi: pelan-pelan
    return _cache[q]


def saring(p, kandidat):
    """Buang order bukan pengerjaan & order lama; bila ada yang cocok lewat domain, kandidat lewat HP diabaikan."""
    batas = time.strftime('%Y-%m-%d', time.localtime((p.get('dibuat') or 0) - LEBIH_LAMA))
    k = [x for x in kandidat if not BUKAN_KERJA.search(x['jenis']) and x['tgl_masuk'] >= batas]
    return [x for x in k if x['lewat'] == 'domain'] or k


def rata(t):
    return re.sub(r'[^a-z0-9]', '', str(t or '').lower())


def nama_disebut(p, kandidat):
    """Tepat satu domain kandidat yang namanya (label pertama, >=4 huruf) tertulis di judul/klien -> hanya domain itu,
    dengan order Pembuatan didahulukan bila domain itu punya beberapa order."""
    teks = rata((p.get('judul') or '') + (p.get('klien') or ''))
    disebut = {k['domain'] for k in kandidat if len(rata(k['domain'].split('.')[0])) >= 4 and rata(k['domain'].split('.')[0]) in teks}
    if len(disebut) != 1:
        return kandidat
    k = [x for x in kandidat if x['domain'] in disebut]
    return [x for x in k if x['jenis'].lower().startswith('pembuatan')] or k


def pilih(p, kandidat):
    """Satu kandidat -> pasti. Banyak: nama domain disebut di judul, lalu judul Android/APK -> jenis apk, selain itu bukan apk."""
    if len(kandidat) > 1:
        kandidat = nama_disebut(p, kandidat)
    if len(kandidat) > 1:
        apk = bool(APK.search(p.get('judul') or ''))
        sisa = [k for k in kandidat if bool(re.search(r'apk|android', k['jenis'], re.I)) == apk]
        kandidat = sisa or kandidat
    return kandidat


def cocokkan():
    hasil = []
    for d in sorted(L.PROYEK.iterdir()):
        p = L.baca_json(d / 'proyek.json', {}) or {}
        if not p or p.get('crm'):
            continue
        dom, hp = calon_domain(p), calon_hp(p)
        kandidat = {}
        for x in dom:
            for k in cari(x):
                if k['domain'] == x:
                    kandidat[k['id']] = {**k, 'lewat': 'domain'}
        for x in hp:
            for k in cari('0' + x):
                kandidat.setdefault(k['id'], {**k, 'lewat': 'hp'})
        semua = saring(p, [k for k in kandidat.values() if not k.get('dipakai')])
        terpilih = pilih(p, semua)
        hasil.append({'slug': d.name, 'judul': p.get('judul'), 'klien': p.get('klien'), 'domain_dicari': dom, 'hp_dicari': hp,
                      'kandidat': semua, 'usul': terpilih[0]['id'] if len(terpilih) == 1 else None})
        print(f"{d.name}: {len(semua)} kandidat", file=sys.stderr)
    # Satu project CRM diusulkan ke >1 project Laravel (mis. revisi/duplikat): menang hanya bila tepat satu yang cocok
    # lewat domain (sisanya lewat HP); selain itu ragu semua
    lewat = lambda h: next(k['lewat'] for k in h['kandidat'] if k['id'] == h['usul'])
    rebut = {}
    for h in hasil:
        if h['usul']:
            rebut.setdefault(h['usul'], []).append(h)
    for h in hasil:
        grup = rebut.get(h['usul']) or []
        lewat_domain = [x for x in grup if lewat(x) == 'domain']
        menang = len(grup) == 1 or (len(lewat_domain) == 1 and lewat_domain[0] is h)
        h['status'] = 'pasti' if h['usul'] and menang else ('kosong' if not h['kandidat'] else 'ragu')
    L.tulis_json(BERKAS, {'dibuat': L.sekarang(), 'hasil': hasil})
    return hasil


def terapkan():
    data = L.baca_json(BERKAS, {}) or {}
    n = 0
    for h in data.get('hasil') or []:
        if h.get('status') != 'pasti':
            continue
        p = L.baca_json(L.folder(h['slug']) / 'proyek.json', {}) or {}
        if p.get('crm'):
            continue
        try:
            L.ubah_crm(h['slug'], {'id': h['usul'], 'oleh': 'Claude'})
            n += 1
        except ValueError as e:
            print(f"{h['slug']}: lewati ({e})", file=sys.stderr)
    print(f'{n} project ditautkan')


if __name__ == '__main__':
    if '--terapkan' in sys.argv:
        terapkan()
    else:
        hasil = cocokkan()
        for s in ('pasti', 'ragu', 'kosong'):
            print(s, sum(h['status'] == s for h in hasil))
        print(f'Rincian: {BERKAS}')
