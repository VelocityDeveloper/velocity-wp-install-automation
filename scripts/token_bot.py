"""Rekap token bot.velocity.ai.id (repo /opt/velocity-bot) untuk dashboard /token/bot-velocity.

GET /api/ai/token-bot?rentang=hari|minggu|bulan&divisi=&akun=&grup= (installer_status.py; grup '-' = chat langsung). Sumber hanya-baca:
- /var/lib/velocity/bot/riwayat/<bot>.jsonl  entri {"jenis":"selesai"} per giliran: token {masuk,keluar,cacheBaca,cacheTulis}
  (dicatat sejak 1 Des 2026 ±10:30; entri lebih lama dihitung giliran saja), grup = id grup asal percakapan.
  Biaya sengaja tidak direkap: `biaya` Claude di riwayat = total_cost_usd KUMULATIF sesi (--resume), bukan per giliran.
- bots.json (nama, pemilik, harness, model, asal percakapan), grup.json (nama grup), akun.json (HANYA field divisi member).
Riwayat hanya ditambah di ujung, kecuali "bersihkan riwayat" yang menulis ulang berkas → dibaca ulang bila inode/ukuran mundur.
"""
import json
from bisect import bisect_right
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path('/var/lib/velocity/bot')
POLA_GRUP = re.compile(r'^grup:([a-f0-9]+):([A-Za-z0-9]+)(?::|$)')  # = POLA_ASAL_GRUP di velocity-bot server.ts
RENTANG = ('hari', 'minggu', 'bulan')
JENIS_TOKEN = ('input', 'output', 'cache_baca', 'cache_tulis')

_cache = {}  # jalur -> {'ino', 'pos', 'entri': [dict]}
_kunci = threading.Lock()


def _angka(v):
    return int(round(v)) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else 0


def _entri(baris):
    try:
        e = json.loads(baris)
    except ValueError:
        return None
    if not isinstance(e, dict) or e.get('jenis') != 'selesai' or not isinstance(e.get('t'), (int, float)):
        return None
    t = e.get('token') if isinstance(e.get('token'), dict) else {}
    tok = (_angka(t.get('masuk')), _angka(t.get('keluar')), _angka(t.get('cacheBaca')), _angka(t.get('cacheTulis')))
    return {'t': e['t'], 'pc': e.get('pc'), 'grup': e.get('grup') if isinstance(e.get('grup'), str) else None,
            'tok': tok if any(tok) else None,
            'galat': bool(e.get('galat')), 'durasi': _angka(e.get('durasi'))}


def _baca(jalur):
    """Entri "selesai" satu berkas riwayat; hanya bagian baru yang diparse (baris belum lengkap ditunda)."""
    st = jalur.stat()
    c = _cache.get(jalur)
    if not c or c['ino'] != st.st_ino or st.st_size < c['pos']:
        c = _cache[jalur] = {'ino': st.st_ino, 'pos': 0, 'entri': []}
    if st.st_size > c['pos']:
        with open(jalur, 'rb') as f:
            f.seek(c['pos'])
            potong = f.read(st.st_size - c['pos'])
        akhir = potong.rfind(b'\n') + 1
        for b in potong[:akhir].split(b'\n'):
            if b'"selesai"' in b:
                x = _entri(b)
                if x:
                    c['entri'].append(x)
        c['pos'] += akhir
    return c['entri']


def _json(nama, bawaan):
    try:
        return json.loads((DATA / nama).read_text())
    except (OSError, ValueError):
        return bawaan


def _ember(rentang, kini):
    """(awal ms, daftar (label, mulai ms)) — hari = 24 jam hari ini, minggu = 7 hari, bulan = 30 hari terakhir (zona waktu server)."""
    tengah = kini.replace(hour=0, minute=0, second=0, microsecond=0)
    if rentang == 'hari':
        batas = [(f'{h:02d}:00', tengah + timedelta(hours=h)) for h in range(24)]
    else:
        n = 7 if rentang == 'minggu' else 30
        batas = [((tengah - timedelta(days=n - 1 - i)).strftime('%Y-%m-%d'), tengah - timedelta(days=n - 1 - i)) for i in range(n)]
    return [(lbl, int(d.timestamp() * 1000)) for lbl, d in batas]


def _kosong():
    return {'total': 0, 'input': 0, 'output': 0, 'cache_baca': 0, 'cache_tulis': 0, 'giliran': 0, 'tanpa_token': 0,
            'galat': 0, 'durasi_ms': 0, 'terakhir': 0}


def _tambah(j, e):
    j['giliran'] += 1
    j['galat'] += e['galat']
    j['durasi_ms'] += e['durasi']
    j['terakhir'] = max(j['terakhir'], e['t'])
    if not e['tok']:
        j['tanpa_token'] += 1
        return
    for k, v in zip(JENIS_TOKEN, e['tok']):
        j[k] += v
    j['total'] += sum(e['tok'])


def ringkas_tugas(peran, nama='', batas=160):
    """Kalimat pertama tugas bot (field peran bots.json) tanpa sapaan "Kamu <nama>," untuk keterangan singkat di dash."""
    t = ' '.join(str(peran or '').split())
    if t.lower().startswith('kamu '):
        t = t[5:]
        sisa = t[len(nama):].lstrip() if nama and t.lower().startswith(nama.lower()) else ''
        if sisa[:1] in (',', ':', '—'):  # "Kamu Dina, desainer…" → "Desainer…"; "Kamu PM (project manager) …" dibiarkan
            t = sisa[1:].lstrip()
    t = re.split(r'\s+\d+[.)]\s', t)[0]  # daftar bernomor "paket : 1. …" → sebelum daftar
    m = re.search(r'(?<!\b[A-Z][a-z])(?<!\b[A-Z])[.!?](?=\s+[A-Z(0-9])', t)  # titik akhir kalimat, bukan "Mr." / "PT."
    t = (t[:m.end()] if m else t).rstrip(' :')
    t = t if len(t) <= batas else t[:batas].rsplit(' ', 1)[0] + '…'
    return t[:1].upper() + t[1:]


def rekap(rentang='minggu', kini=None, divisi='', akun='', grup=''):
    """Filter divisi/akun/grup menyaring semua angka (total, seri, tab); opsi filter dihitung dari data rentang tanpa filter."""
    rentang = rentang if rentang in RENTANG else 'minggu'
    kini = kini or datetime.now()
    ember = _ember(rentang, kini)
    awal, akhir = ember[0][1], int(kini.timestamp() * 1000) + 1
    mulai = [m for _, m in ember]
    seri = [{'tgl': lbl, 'nilai': dict.fromkeys(JENIS_TOKEN, 0), 'giliran': 0} for lbl, _ in ember]

    bots = {b['id']: b for b in _json('bots.json', []) if isinstance(b, dict) and b.get('id')}
    grup_j = {g['id']: g for g in _json('grup.json', []) if isinstance(g, dict) and g.get('id')}
    akun_json = _json('akun.json', {})
    divisi_akun = {u: (a.get('divisi') or '').strip() for u, a in akun_json.items() if isinstance(a, dict)} if isinstance(akun_json, dict) else {}
    divisi_dari = lambda u: '(agent terhapus)' if u == '(agent terhapus)' else divisi_akun.get(u) or '(tanpa divisi)'  # noqa: E731
    total, per_akun, per_agent, per_grup, per_harness, per_divisi = _kosong(), {}, {}, {}, {}, {}
    opsi_akun, opsi_grup = set(), set()  # (divisi, akun), id grup — dari entri rentang sebelum disaring
    token_sejak = None
    with _kunci:  # _cache dipakai bersama thread HTTP installer-status
        berkas = sorted((DATA / 'riwayat').glob('*.jsonl'))
        for jalur in berkas:
            bid = jalur.stem
            b = bots.get(bid) or {}
            pemilik = b.get('pemilik') or '(agent terhapus)'
            harness = b.get('harness') or 'claude'
            grup_pc = {}
            for pc in b.get('percakapan') or []:
                m = POLA_GRUP.match(pc.get('asal') or '')
                if m:
                    grup_pc[pc.get('id')] = m.group(1)
            try:
                daftar = _baca(jalur)
            except OSError:
                continue
            for e in daftar:
                if e['tok'] and (token_sejak is None or e['t'] < token_sejak):
                    token_sejak = e['t']
                if not (awal <= e['t'] < akhir):
                    continue
                g = e['grup'] or grup_pc.get(e['pc'])
                opsi_akun.add((divisi_dari(pemilik), pemilik))
                if g:
                    opsi_grup.add(g)
                if (divisi and divisi_dari(pemilik) != divisi) or (akun and pemilik != akun) or (grup and (g or '-') != grup):
                    continue
                i = bisect_right(mulai, e['t']) - 1  # awal <= t, jadi i >= 0
                seri[i]['giliran'] += 1
                if e['tok']:
                    for k, v in zip(JENIS_TOKEN, e['tok']):
                        seri[i]['nilai'][k] += v
                _tambah(total, e)
                _tambah(per_akun.setdefault(pemilik, _kosong()), e)
                _tambah(per_divisi.setdefault(divisi_dari(pemilik), _kosong()), e)
                _tambah(per_harness.setdefault(harness, _kosong()), e)
                _tambah(per_agent.setdefault(bid, _kosong()), e)
                if g:
                    _tambah(per_grup.setdefault(g, _kosong()), e)

    urut = lambda xs: sorted(xs, key=lambda x: (-x['total'], -x['giliran']))  # noqa: E731
    agent_akun = {}
    for bid in per_agent:
        agent_akun.setdefault((bots.get(bid) or {}).get('pemilik') or '(agent terhapus)', set()).add(bid)
    return {
        'rentang': rentang, 'dari': awal, 'dibuat': int(time.time() * 1000), 'token_sejak': token_sejak,
        'total': total, 'seri': seri,
        'akun': urut([{'id': a, 'divisi': divisi_dari(a), 'agent': len(agent_akun.get(a, ())), **j} for a, j in per_akun.items()]),
        'divisi': urut([{'id': dv, 'akun': sum(divisi_dari(a) == dv for a in per_akun),
                         'agent': sum(len(v) for a, v in agent_akun.items() if divisi_dari(a) == dv), **j} for dv, j in per_divisi.items()]),
        'agent': urut([{'id': bid, 'nama': (bots.get(bid) or {}).get('nama') or f'(terhapus) {bid}',
                        'pemilik': (bots.get(bid) or {}).get('pemilik') or '-', 'harness': (bots.get(bid) or {}).get('harness') or 'claude',
                        'model': (bots.get(bid) or {}).get('model') or '', 'tugas': ringkas_tugas((bots.get(bid) or {}).get('peran'), (bots.get(bid) or {}).get('nama') or ''), **j} for bid, j in per_agent.items()]),
        'grup': urut([{'id': g, 'nama': (grup_j.get(g) or {}).get('nama') or '(grup terhapus)', 'pemilik': (grup_j.get(g) or {}).get('pemilik') or '-',
                       'anggota': len((grup_j.get(g) or {}).get('anggota') or []), **j} for g, j in per_grup.items()]),
        'harness': urut([{'id': h, **j} for h, j in per_harness.items()]),
        'opsi': {'akun': sorted(opsi_akun), 'grup': sorted(([g, (grup_j.get(g) or {}).get('nama') or '(grup terhapus)'] for g in opsi_grup), key=lambda x: x[1].lower())},
    }


if __name__ == '__main__':  # uji cepat: python3 token_bot.py [rentang]
    import sys
    t0 = time.time()
    r = rekap(sys.argv[1] if len(sys.argv) > 1 else 'minggu')
    t1 = time.time()
    rekap(r['rentang'])
    print(json.dumps({k: r[k] for k in ('rentang', 'total', 'token_sejak')}, indent=1))
    print(f"divisi={[(d['id'], d['total']) for d in r['divisi']]}\nakun={len(r['akun'])} agent={len(r['agent'])} grup={len(r['grup'])} harness={[h['id'] for h in r['harness']]}"
          f" pertama={t1 - t0:.2f}s ulang={time.time() - t1:.3f}s")
