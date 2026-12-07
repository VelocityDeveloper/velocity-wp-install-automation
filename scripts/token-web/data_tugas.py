# Data kartu "Belum terlacak per tugas": sesi tak terlacak (kedua akun, per hari) → kelas tugas + orang.
import os, sys, json, re, collections
S=os.environ.get('TOKEN_WEB_DATA','/var/lib/velocity/token-web'); B='/usr/share/nginx/html/brain'
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); from kelas_tugas import KELAS, GRUP
RX=[(k,re.compile(p)) for k,p in KELAS]
usd={k:v['usd_per_persen'] for k,v in json.load(open(f'{B}/token-acuan.json'))['akun'].items()}
def biaya(model,v):
    f=0.2 if 'haiku' in model else 0.6 if 'sonnet' in model else 1
    return f*(v[0]*4+v[1]*8+v[2]*0.2+v[3]*20)/1e6
n9=lambda s: re.sub(r'\D','',s or '')[-9:]
web=json.load(open(f'{S}/web.json')); lead=json.load(open(f'{S}/lead.json')); W={w['web'] for w in web}
per_no={n9(h) for w in web for h in (w['hp'],w['wa']) if len(n9(h))==9} | {n9(k['nomor']) for k in lead}
proyek={k['proyek_slug'] for k in lead if k['proyek_slug']}
RE_DOM=re.compile(r'[a-z0-9][a-z0-9.-]*\.(?:com|id|net|org|biz|info|co|web\.id|sch\.id|ac\.id|or\.id|my\.id|co\.id|go\.id|desa\.id|online|store|site|xyz|shop|tech|io|me|asia|top)\b')
RE_NO=re.compile(r'(?:62|0)8\d{7,11}')
paths={p.rsplit('/',1)[1][:-6]:p for p in open(f'{S}/transkrip.txt').read().split()}
def awal(sid, batas=2500):
    p=paths.get(sid); teks=[]
    if not p or not os.path.exists(p): return ''
    for i,l in enumerate(open(p, errors='ignore')):
        if i>400 or sum(map(len,teks))>batas: break
        try: e=json.loads(l)
        except ValueError: continue
        if e.get('type')!='user': continue
        c=(e.get('message') or {}).get('content')
        if isinstance(c,list): c=' '.join(b.get('text','') for b in c if isinstance(b,dict) and b.get('type')=='text')
        if isinstance(c,str) and not c.startswith('<'): teks.append(c[:1200])
    return ' '.join(teks)
def kelas(s, nama, j):
    g=re.match(r'\[grup "([^"]+)"\]', j); j2=re.sub(r'^\[(pengingat|grup|tugas dari|laporan dari)[^\]]*\]\s*', '', j)
    if s['jenis']=='installer': return 'Installer otomatis (project/domain tak terhubung)' if 'installer' in nama.lower() else 'Pemantauan tim & laporan otomatis'
    if g and any(n in g.group(1) for n in GRUP): return next(v for n,v in GRUP.items() if n in g.group(1))
    return next((k for k,r in RX if r.search(j2)), None) or next((k for k,r in RX if r.search(j+' '+awal(s['sid']).lower())), 'Lain-lain / tidak jelas')
# Pelaku: sesi bot.velocity.ai.id diberi label "Bot <pemilik>" (bukan kerja manual orangnya); agen ditaruh di judul sesi.
def agen(s): return (s.get('asal') or '').split(' · ')[-1].strip() if s.get('jalur')=='bot' else ''
def pelaku(nama, s):
    if s.get('jalur')!='bot': return nama
    return nama.replace('Bot · ','Bot ') if nama.startswith('Bot') else 'Bot '+nama
PINDAH=json.load(open(f'{S}/cs-lead.json'))  # sesi analisis lead yang sudah dikaitkan proto3
t=json.load(open(f'{B}/token.json'))
agg=collections.defaultdict(float); sesi=collections.defaultdict(lambda: collections.defaultdict(float)); SS=[]; SI={}; K=[k for k,_ in KELAS]+['Installer otomatis (project/domain tak terhubung)','Lain-lain / tidak jelas']; O=[]
for o in t['pengguna']:
    for s in o['sesi']:
        if '2026-11-01' > max((s['hari'] if isinstance(s['hari'],dict) else eval(s['hari'])).keys(), default=''): continue  # shortcut: hanya sejak Nov (transkrip lebih lama tidak diindeks)
        j=(s.get('judul') or '').lower(); ak=s['akun'] or '1'
        if s['jenis']=='installer': lacak=bool({m for m in RE_DOM.findall(j) if m in W} or [p for p in re.findall(r'project-\d+',j) if p in proyek])
        else: lacak=bool({m for m in RE_DOM.findall(j) if m in W} or [1 for x in RE_NO.findall(j) if n9(x) in per_no])
        if lacak or s['sid'] in PINDAH: continue
        k=kelas(s,o['nama'],j)
        if k not in K: K.append(k)
        nm=pelaku(o['nama'],s)
        if nm not in O: O.append(nm)
        h=s['hari'] if isinstance(s['hari'],dict) else eval(s['hari'])
        for tg,ms in h.items():
            v=sum(biaya(m,x) for m,x in ms.items())/usd[ak]
            if v>0:
                key=(K.index(k),O.index(nm),ak,tg); agg[key]+=v
                if s['sid'] not in SI: SI[s['sid']]=len(SS); SS.append([s['sid'], (f"[{agen(s)}] " if agen(s) else '')+(s.get('judul') or '(tanpa judul)')[:140]])
                sesi[key][SI[s['sid']]]+=v
rows=[[a,b,c,d,round(v,4),len(sesi[(a,b,c,d)]),[[i,round(x,4)] for i,x in sesi[(a,b,c,d)].items() if x>=0.0005]] for (a,b,c,d),v in agg.items() if v>=0.0005]
d=json.load(open(f'{S}/skema-v2.json')); d['tugas']={'kelas':K,'orang':O,'jenis':['bot' if n.startswith('Bot') else 'otomasi' if n.startswith('Otomasi') else 'manusia' for n in O],'baris':rows,'sesi':SS}
json.dump(d,open(f'{S}/skema-v2.json','w'),separators=(',',':'))
cek=sum(r[4] for r in rows if r[2]=='1' and '2026-11-24'<=r[3]<'2026-12-01')
print('baris',len(rows),'| C1 24 Nov–1 Des tak terlacak di sesi:',round(cek,1))
