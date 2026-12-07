# Bersama proto3 & kelas-data: kelas tugas sesi + pengait sesi analisis lead lewat isi transkrip.
import json, re, os
from kelas_tugas import KELAS, GRUP
S=os.environ.get('TOKEN_WEB_DATA','/var/lib/velocity/token-web'); RX=[(k,re.compile(p)) for k,p in KELAS]
KELAS_LEAD='Analisis chat CS & lead (tanpa nomor/domain)'
PATHS={p.rsplit('/',1)[1][:-6]:p for p in open(f'{S}/transkrip.txt').read().split()}
def _pesan(sid, batas=None):
    p=PATHS.get(sid); out=[]; n=0
    if not p or not os.path.exists(p): return ''  # transkrip bisa terhapus sejak diindeks
    for i,l in enumerate(open(p, errors='ignore')):
        if batas and (i>400 or n>batas): break
        try: e=json.loads(l)
        except ValueError: continue
        if e.get('type')!='user': continue
        c=(e.get('message') or {}).get('content')
        if isinstance(c,list): c=' '.join(b.get('text','') for b in c if isinstance(b,dict) and b.get('type')=='text')
        if isinstance(c,str) and not (batas and c.startswith('<')): out.append(c[:1200] if batas else c); n+=len(out[-1])
    return ' '.join(out).lower()
def kelas(s, nama, j):
    g=re.match(r'\[grup "([^"]+)"\]', j); j2=re.sub(r'^\[(pengingat|grup|tugas dari|laporan dari)[^\]]*\]\s*', '', j)
    if s['jenis']=='installer': return 'Installer otomatis (project/domain tak terhubung)' if 'installer' in nama.lower() else 'Pemantauan tim & laporan otomatis'
    if g and any(n in g.group(1) for n in GRUP): return next(v for n,v in GRUP.items() if n in g.group(1))
    return next((k for k,r in RX if r.search(j2)), None) or next((k for k,r in RX if r.search(j+' '+_pesan(s['sid'],2500))), 'Lain-lain / tidak jelas')
n9=lambda s: re.sub(r'\D','',s or '')[-9:]
RE_NO=re.compile(r'(?:\+?62|0)\s?8[\d\s-]{8,14}')
RE_DOM=re.compile(r'[a-z0-9][a-z0-9.-]*\.(?:com|id|net|org|biz|info|co|web\.id|sch\.id|ac\.id|or\.id|my\.id|co\.id|go\.id|desa\.id|online|store|site|xyz|shop|tech|io|me|asia|top)\b')
RE_PV=re.compile(r'velocity\.ai\.id/preview/([a-z0-9-]+)')
def pengait(lead):
    """→ fungsi(sid, judul) → ('nomor'|'domain'|'preview'|'nama', [nomor9 atau domain]) atau None."""
    pv={}; nama={}
    for k in lead:
        m=RE_PV.search(k.get('preview_url') or '')
        if m: pv[m.group(1)]=n9(k['nomor'])
        if k['nama'] and len(k['nama'].strip())>=5: nama[k['nama'].strip().lower()]=n9(k['nomor'])
    def cari(sid, judul, nos_ok, W):
        t=judul.lower()+' '+_pesan(sid)
        no=sorted({n9(m) for m in RE_NO.findall(t) if n9(m) in nos_ok})
        if no: return 'nomor', no
        dm=sorted({d for d in RE_DOM.findall(t) if d in W})
        if dm: return 'domain', dm
        p=sorted({pv[m] for m in RE_PV.findall(t) if m in pv})
        if p: return 'preview', p
        nm=sorted({v for k,v in nama.items() if k in t})
        if nm: return 'nama', nm
        return None
    return cari
