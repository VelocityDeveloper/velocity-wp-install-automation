# Token per Web (dash /token): semua web CRM + lead belum deal, per hari per akun Claude, + puncak mingguan per siklus.
import os, json, re, collections, importlib.machinery, importlib.util, sys
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); import kaitan
from datetime import datetime, timezone, timedelta
S=os.environ.get('TOKEN_WEB_DATA','/var/lib/velocity/token-web')
WIB=timezone(timedelta(hours=7)); B='/usr/share/nginx/html/brain'
ld=importlib.machinery.SourceFileLoader('cp','/opt/velocity-wp-install-automation/scripts/claude-pakai')
cp=importlib.util.module_from_spec(importlib.util.spec_from_loader('cp',ld)); ld.exec_module(cp)
usd={k:v['usd_per_persen'] for k,v in json.load(open(f'{B}/token-acuan.json'))['akun'].items()}
tglWIB=lambda ts: datetime.fromtimestamp(ts,WIB).strftime('%Y-%m-%d')
def biaya(model,v):
    f=0.2 if 'haiku' in model else 0.6 if 'sonnet' in model else 1
    return f*(v[0]*4+v[1]*8+v[2]*0.2+v[3]*20)/1e6
n9=lambda s: re.sub(r'\D','',s or '')[-9:]

web=json.load(open(f'{S}/web.json')); lead=json.load(open(f'{S}/lead.json'))
W={w['web']:w for w in web}
per_no=collections.defaultdict(set)
for w in web:
    for h in (w['hp'],w['wa']):
        k=n9(h)
        if len(k)==9: per_no[k].add(w['web'])
deal_web=set(); proyek=collections.defaultdict(set); lead_baris={}
for k in lead:
    no=n9(k['nomor'])
    if k['hasil']=='deal' and per_no.get(no):
        deal_web |= {x for x in per_no[no] if (W[x]['deal'] or '') >= str(k['chat_pertama'])[:10]} or per_no[no]
        if k['proyek_slug']: proyek[k['proyek_slug']] |= per_no[no]
    else:
        lead_baris[no]={'web':f"Lead {k['nomor']}",'nama':k['nama'] or '','hasil':k['hasil'],'akunwa':k['akun']}
        if k['proyek_slug']: proyek[k['proyek_slug']].add(f'lead:{no}')
# baris: kunci → {tg: {akun: {seg: %}}}
data=collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(float))))
tidak={'inst':0.0}
def tambah(kunci_list, tg, akun, seg_fn, v):
    if not kunci_list: return False
    for k in kunci_list: data[k][tg][akun][seg_fn(k)] += v/len(kunci_list)
    return True
# 1) installer
pil=cp.pilihan_akun()
for ln in open('/var/lib/velocity/ai/usage.jsonl'):
    if '"sumber": "claude"' not in ln: continue
    try: r=json.loads(ln); ts=datetime.fromisoformat(r['ts']).timestamp()
    except (ValueError,KeyError): continue
    b=float(r.get('biaya_usd') or 0); d=(r.get('domain') or '').lower()
    if not b or not ('.' in d or cp.RE_PROYEK_LARAVEL.match(d)): continue
    ak=cp.akun_installer(pil, r.get('run') or '', ts)
    if ak not in usd: continue
    kunci=[d] if d in W else sorted(proyek.get(d,()))
    if not tambah(kunci, tglWIB(ts), ak, lambda k:'inst', b/usd[ak]): tidak['inst']+=b/usd[ak]
# 2) sesi manual: domain di judul → web; nomor di judul → web milik nomor itu / lead
RE_DOM=re.compile(r'[a-z0-9][a-z0-9.-]*\.(?:com|id|net|org|biz|info|co|web\.id|sch\.id|ac\.id|or\.id|my\.id|co\.id|go\.id|desa\.id|online|store|site|xyz|shop|tech|io|me|asia|top)\b')
RE_NO=re.compile(r'(?:62|0)8\d{7,11}')
SEGDIV={'Webmaster':'wm','Revisi':'rev','Support':'sup'}
cari=kaitan.pengait(lead); nos_ok=set(per_no)|set(lead_baris); pindah={}
lead_baris['umum']={'web':'Lead & CS umum (tak teridentifikasi)','nama':'analisis chat tanpa nomor/nama lead','hasil':'tak teridentifikasi','akunwa':''}
t=json.load(open(f'{B}/token.json'))
for o in t['pengguna']:
    div=o['divisi'] or '-'
    for s in o['sesi']:
        if s['jenis']=='installer': continue
        j=(s.get('judul') or '').lower(); ak=s['akun'] or '1'
        doms=sorted({m for m in RE_DOM.findall(j) if m in W})
        nos=[n9(x) for x in RE_NO.findall(j)]
        kunci=doms or sorted({w for n in nos for w in per_no.get(n,())}) or [f'lead:{n}' for n in nos if n in lead_baris]
        if not kunci and max(h_ for h_ in (s['hari'] if isinstance(s['hari'],dict) else eval(s['hari'])))>='2026-11-01' and kaitan.kelas(s,o['nama'],j)==kaitan.KELAS_LEAD:
            # Sesi analisis lead tanpa penanda di judul: cari nomor/domain/preview/nama di isi transkrip.
            hasil=cari(s['sid'], j, nos_ok, W)
            if hasil and len(hasil[1])>5: continue  # >5 nomor/lead = rekap/absensi/pemantauan, bukan analisis satu lead → tetap di kartu tugas
            if hasil:
                cara,isi=hasil
                kunci=sorted(isi) if cara=='domain' else sorted({w for n in isi for w in (per_no.get(n,()) if n not in lead_baris else ())} | {f'lead:{n}' for n in isi if n in lead_baris})
            kunci=kunci or ['lead:umum']
            pindah[s['sid']]=hasil[0] if hasil else 'umum'
        if not kunci: continue
        h=s['hari'] if isinstance(s['hari'],dict) else eval(s['hari'])
        for tg,ms in h.items():
            v=sum(biaya(m,x) for m,x in ms.items())/usd[ak]
            seg=lambda k: 'cs' if k.startswith('lead:') or tg < (W[k]['deal'] or '0000') else SEGDIV.get(div,'lain')
            tambah(kunci, tg, ak, seg, v)
# 3) bot Konsep per nomor
bots=json.load(open('/var/lib/velocity/bot/bots.json')); grup=json.load(open('/var/lib/velocity/bot/grup.json'))
kon=next(g for g in grup if g['nama']=='Konsep'); judul={p['id']:p.get('judul','') for p in kon['percakapan']}
for b in bots:
    if b['id'] not in kon['anggota']: continue
    pcmap={}
    for p in b.get('percakapan',[]):
        m=re.match(r'^grup:'+kon['id']+r':([A-Za-z0-9]+)',p.get('asal') or '')
        if m: pcmap[p['id']]=n9(judul.get(m.group(1),''))
    try: isi=open(f"/var/lib/velocity/bot/riwayat/{b['id']}.jsonl")
    except OSError: continue
    for l in isi:
        if '"selesai"' not in l: continue
        e=json.loads(l); no=pcmap.get(e.get('pc')); tk=e.get('token')
        if not no or not tk: continue
        ak='2' if e.get('akun')=='claude2' else '1'
        kunci=[f'lead:{no}'] if no in lead_baris else sorted(x for x in per_no.get(no,()) if x in deal_web) or sorted(per_no.get(no,()))
        tambah(kunci, tglWIB(e['t']/1000), ak, lambda k:'bot', biaya(e.get('model') or e.get('modelHemat') or 'opus',[tk['masuk'],tk['cacheTulis'],tk['cacheBaca'],tk['keluar']])/usd[ak])
# keluaran ringkas: hari = {tg: {akun: {seg: %}}}
out=[]
for k,h in data.items():
    hari={tg:{a:{s:round(v,4) for s,v in x.items() if v>=0.00005} for a,x in ak.items()} for tg,ak in sorted(h.items())}
    if k.startswith('lead:'):
        L=lead_baris[k[5:]]; out.append({'web':L['web'],'nama':L['nama'],'kel':'lead','paket':L['hasil'].replace('_',' '),'harga':0,'deal':'','hari':hari})
    else:
        w=W[k]; out.append({'web':k,'kel':'baru' if k in deal_web else 'lama','paket':(w['paket'] or '-').replace('Paket ',''),'harga':w['harga'] or 0,'deal':w['deal'] or '','hari':hari})
# puncak mingguan per siklus: {akun: {tgl reset WIB: puncak}}
puncak={}
for a,f in (('1','limit.json'),('2','limit-2.json')):
    c={}
    for r in json.load(open(f'{B}/{f}')).get('riwayat') or []:
        m=r.get('minggu')
        if m and m.get('persen') is not None:
            k=tglWIB(m['reset']); c[k]=max(c.get(k,0),m['persen'])
    puncak[a]=c
json.dump(pindah,open(f'{S}/cs-lead.json','w'))
print('sesi analisis lead dipindah:',collections.Counter(pindah.values()))
json.dump({'baris':out,'puncak':puncak},open(f'{S}/skema-v2.json','w'),separators=(',',':'))
kel=collections.Counter(o['kel'] for o in out)
tot=lambda f: round(sum(v for o in out if f(o) for x in o['hari'].values() for ak in x.values() for v in ak.values()),1)
print('baris',len(out),dict(kel),'| total % baru',tot(lambda o:o['kel']=='baru'),'lama',tot(lambda o:o['kel']=='lama'),'lead',tot(lambda o:o['kel']=='lead'),'| installer tak terhubung',round(tidak['inst'],1))
