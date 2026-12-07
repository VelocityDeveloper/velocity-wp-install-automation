# Kategori tugas DINAMIS per minggu untuk kartu "Belum terlacak" (/token): Claude Haiku mengelompokkan sesi minggu itu
# dari judul + cuplikan isi (judul sering tak sesuai isi). Kunci minggu = awal minggu Claude 1 (Selasa); minggu Claude 2
# pasangannya mulai Minggu 2 hari sebelumnya (sama dengan Gabungan di TokenPerWeb.vue).
# Cache per minggu di $TOKEN_WEB_DATA/kategori/<kunci>.json: minggu selesai = sekali (final), minggu berjalan = tiap 12 jam.
# Sesi baru yang belum masuk cache tetap memakai kelas kata kunci (data_tugas.py) sampai pembaruan berikutnya.
import os, sys, json, time, datetime, subprocess, collections, fcntl
S = os.environ.get('TOKEN_WEB_DATA', '/var/lib/velocity/token-web'); C = f'{S}/kategori'; os.makedirs(C, exist_ok=True)
CLAUDE = '/root/.local/bin/claude'; MULAI = datetime.date(2026, 11, 3)  # transkrip baru diindeks sejak awal Nov
SEGAR = 12 * 3600; BATAS_KARAKTER = 300_000
SISTEM = """Kamu mengelompokkan sesi kerja AI (Claude) satu minggu di perusahaan jasa pembuatan website (Velocity) menjadi kategori tugas.
Tiap baris: #id (persen jatah) JUDUL | ISI (cuplikan pesan user dari awal, tengah, akhir sesi). Judul berawalan [Nama] = nama agen bot.
Judul sering tidak sesuai isi: tentukan kategori dari ISI; pakai judul hanya bila ISI kosong.
Buat 8-12 kategori yang paling menggambarkan pekerjaan MINGGU INI (spesifik, mis. "Migrasi email sanke ke shiro", bukan "Lain-lain"), nama maks 60 karakter, bahasa Indonesia.
Setiap id wajib masuk tepat satu kategori. Sisakan "Lain-lain" hanya untuk sesi yang benar-benar tak jelas.
Balas HANYA JSON: {"kategori":[{"nama":"...","ket":"satu kalimat apa yang dikerjakan","id":[1,2,3]}]}"""

hari = lambda s: datetime.date.fromisoformat(s)
paths = {p.rsplit('/', 1)[1][:-6]: p for p in open(f'{S}/transkrip.txt').read().split()}

def pesan(sid):
    p = paths.get(sid); out = []
    if not p or not os.path.exists(p): return out
    for l in open(p, errors='ignore'):
        try: e = json.loads(l)
        except ValueError: continue
        if e.get('type') != 'user': continue
        c = (e.get('message') or {}).get('content')
        if isinstance(c, list): c = ' '.join(b.get('text', '') for b in c if isinstance(b, dict) and b.get('type') == 'text')
        if isinstance(c, str) and c.strip() and not c.startswith('<'): out.append(' '.join(c.split())[:200])
    return out

def cuplikan(m):  # 3 awal + 1 tengah + 2 akhir
    return m if len(m) <= 6 else m[:3] + [m[len(m) // 2]] + m[-2:]

def tanya(baris):
    r = subprocess.run([CLAUDE, '-p', '--model', 'haiku', '--output-format', 'json', '--no-session-persistence',
                        '--system-prompt', SISTEM], input='\n'.join(baris), capture_output=True, text=True, timeout=900)
    t = json.loads(r.stdout)['result']
    return json.loads(t[t.find('{'):t.rfind('}') + 1])['kategori']

def kelompokkan(kunci, sesi, SS):
    """sesi: {idx: persen}. Kembalikan {'kat': [[nama, ket]], 'sid': {sid: katIdx}}."""
    baris, total = [], 0
    for i, v in sorted(sesi.items(), key=lambda x: -x[1]):
        sid, judul = SS[i]
        isi = ' / '.join(cuplikan(pesan(sid))) if total < BATAS_KARAKTER else ''  # shortcut: sesi kecil sisa batas cukup judul
        b = f"#{i} ({v:.2f}%) JUDUL: {judul[:120]} | ISI: {isi}"; total += len(b); baris.append(b)
    K = tanya(baris); kat, peta = [], {}
    for k in K:
        ids = [i for i in k.get('id', []) if i in sesi and SS[i][0] not in peta]
        if not ids: continue
        kat.append([str(k['nama'])[:80], str(k.get('ket', ''))[:200]])
        for i in ids: peta[SS[i][0]] = len(kat) - 1
    sisa = [i for i in sesi if SS[i][0] not in peta]
    if sisa:
        j = next((n for n, (nm, _) in enumerate(kat) if nm.lower().startswith('lain')), None)
        if j is None: kat.append(['Lain-lain', 'Sesi yang isinya tidak jelas.']); j = len(kat) - 1
        for i in sisa: peta[SS[i][0]] = j
    return {'kat': kat, 'sid': peta}

def main(jalur):
    d = json.load(open(jalur)); T = d['tugas']; SS = T['sesi']; kini = time.time(); hariIni = datetime.date.today()
    per = collections.defaultdict(lambda: collections.defaultdict(float))  # kunci → sesi → persen
    for k, o, a, tg, v, n, ss in T['baris']:
        t = hari(tg)
        sel = (t - MULAI).days % 7 if a == '1' else (t - MULAI + datetime.timedelta(days=2)).days % 7
        kunci = t - datetime.timedelta(days=sel) if a == '1' else t - datetime.timedelta(days=sel) + datetime.timedelta(days=2)
        if kunci < MULAI: continue
        for i, x in ss: per[kunci.isoformat()][i] += x
    kunciF = open(f'{C}/.kunci', 'w')
    try: fcntl.flock(kunciF, fcntl.LOCK_EX | fcntl.LOCK_NB); boleh = True
    except BlockingIOError: boleh = False  # proses lain sedang memanggil Haiku: pakai cache saja
    hasil = {}
    for kunci, sesi in sorted(per.items()):
        f = f'{C}/{kunci}.json'; lama = json.load(open(f)) if os.path.exists(f) else None
        selesai = hari(kunci) + datetime.timedelta(days=8) <= hariIni  # +1 hari sesudah reset C1 agar sesi terakhir masuk
        perlu = not lama or (not lama.get('final') and (selesai or kini - lama['dibuat'] > SEGAR))
        if perlu and boleh:
            try:
                b = kelompokkan(kunci, sesi, SS); b.update(dibuat=int(kini), final=selesai, n=len(sesi))
                json.dump(b, open(f + '.baru', 'w'), ensure_ascii=False); os.replace(f + '.baru', f); lama = b
                print(kunci, len(sesi), 'sesi →', len(b['kat']), 'kategori', file=sys.stderr)
            except Exception as e:  # LLM gagal/timeout: pakai cache lama (atau kelas kata kunci bila belum ada)
                print(kunci, 'gagal:', repr(e)[:300], file=sys.stderr)
        if lama:
            si = {sid: n for n, (sid, _) in enumerate(SS)}
            hasil[kunci] = {'kat': lama['kat'], 'dibuat': lama['dibuat'],
                            'sesi': {si[s]: k for s, k in lama['sid'].items() if s in si}}
    T['minggu'] = hasil
    json.dump(d, open(jalur, 'w'), separators=(',', ':'))

if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else f'{S}/skema-v2.json')
