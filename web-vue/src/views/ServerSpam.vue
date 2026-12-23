<script setup>
// Spam (sub-menu VelocityGuard): satu server, tiga tab.
// - Email keluar : pengirim (akun SMTP / skrip PHP lokal) 24 jam dari exim mainlog — pesan, terkirim, bounce, subjek
//                  terbanyak — + antrean per pengirim dengan tombol tahan (exim -Mf) / lepas (exim -Mt).
// - Email masuk  : email yang ditolak exim 24 jam per jenis (RBL, SPF, SpamAssassin, …), IP, domain tujuan, alasan.
// - Per IP       : email keluar (transport smtp) per IP sumber: terkirim/bounce/tunda, tujuan (Gmail/Outlook/…), alasan bounce.
//                  Fungsi IP dari /var/lib/velocity/servers-ip.json (ip_fungsi); IP email yang belum mengirim tetap tampil 0.
// - Spam situs   : temuan antivirus bertanda SEO/judi/kasino/cloaking/admin palsu per domain (tindakan di Antivirus).
// - Email judol  : isi email keluar berisi judol/phishing/pinjol/obat/dewasa/penanda uji spammer (kategori, 7 Des sore) (Penjaga Email Judol, rspamd vg_judol.lua; data `judol` agen aksi `judol`):
//                  per pengirim & per pesan + cuplikan 300 karakter; mode catat/tahan dan tahan/lepas pengirim
//                  (POST /api/servers/pantau/judol). Notif masuk ke lonceng dashboard.
// - Spam formulir: bagian data `judol` bertanda `formulir` (bot mengisi formulir/komentar situs; pengirim = situs korban), tampilan sama +
//                  tanda "sudah dicek" per email (POST /api/servers/pantau/judol-tinjau; "Pesan asli" melepas email beku).
// Data: GET /api/servers/spam?server=<host>[&segar=1] (agen scripts/server_pantau_agent.py aksi `spam`, cache 5 mnt).
import { ref, computed, reactive, watch } from 'vue'
import PilihServer from '../components/PilihServer.vue'
import PelakuAkun from '../components/PelakuAkun.vue'
import GrafikBatangTumpuk from '../components/GrafikBatangTumpuk.vue'
import { namaAkun } from '../akun.js'
import { konfirmasi } from '../konfirmasi.js'
import { kirim, minta, pakaiPolling, tanggalWaktu, waktuLalu } from '../api.js'
import { tabUrl } from '../laravel.js'
import { pilihServer } from '../jenisServer.js'

const pan = pakaiPolling('/api/servers/pantau', 300000)
const servers = computed(() => (pan.data.value?.server || []).map((s) => ({ name: s.name, host: s.host })))
const pilih = pilihServer()
const terpilih = computed(() => servers.value.find((s) => s.name === pilih.value) || servers.value[0] || null)
const tab = tabUrl('tab', 'keluar', { boleh: ['keluar', 'masuk', 'ip', 'situs', 'judol', 'formulir'] })

const segar = ref(false)
const urlSpam = () => (terpilih.value ? `/api/servers/spam?server=${encodeURIComponent(terpilih.value.host)}${segar.value ? '&segar=1' : ''}` : null)
const sp = pakaiPolling(urlSpam, 300000)
watch(() => terpilih.value?.host, () => { sp.data.value = null; sp.galat.value = null; sp.muatUlang() })
const em = computed(() => sp.data.value?.email || {})
const situs = computed(() => sp.data.value?.situs || [])
async function perbarui() { segar.value = true; sp.memuat.value = true; await sp.muatUlang(); segar.value = false }

const angka = (n) => (n == null ? '—' : Number(n).toLocaleString('id-ID'))
const jumlah = (arr, i) => (arr || []).reduce((a, x) => a + (x[i] || 0), 0)
const persen = (a, b) => (b ? Math.round((100 * a) / b) : 0)
const rasioBounce = (x) => persen(x.bounce, x.terkirim + x.bounce)
const curiga = (x) => (x.bounce >= 10 && rasioBounce(x) >= 30) || x.pesan >= 500 || x.subjek_beda >= 100

// Batang per jam: indeks terakhir = jam terakhir
const perJam = (i, kunci) => (em.value.per_jam || []).map((v, j, a) => ({ tgl: String(a.length - 1 - j), nilai: { [kunci]: v[i] } }))
const jamLalu = (s) => (s === '0' ? 'kini' : `-${s}j`)
const SERI_KELUAR = [{ kunci: 'keluar', label: 'Email keluar', warna: '#5b8cff' }]
const SERI_TOLAK = [{ kunci: 'ditolak', label: 'Email ditolak', warna: '#cc7a33' }]

const JENIS = {
  rbl: 'Daftar hitam (RBL)', spf: 'SPF gagal', spam_isi: 'Isi spam (SpamAssassin)', verifikasi_pengirim: 'Pengirim tak terverifikasi',
  helo: 'HELO tidak sah', penerima_salah: 'Penerima tidak ada', lainnya: 'Lainnya',
}
const PESAN = {
  invalid_oleh: 'Masuk dulu lewat tombol "Masuk dengan VD.net" — setiap tindakan dicatat atas nama akun Anda.',
  email_tidak_ada: 'Email ini sudah tidak ada di daftar 24 jam. Tekan Perbarui.',
  gagal_dilepas: 'Email gagal dilepas dari antrean. Tekan Perbarui lalu coba lagi.',
  pengirim_tidak_sah: 'Alamat pengirim tidak sah.', server_tidak_dikenal: 'Server tidak dikenal.',
}
const pesan = reactive({ teks: '', galat: false })
const lapor = (teks, galat = false) => Object.assign(pesan, { teks, galat })
const sedang = reactive({})
const semuaPengirim = ref(false)

async function ubahAntrean(p, tahan) {
  const ok = await konfirmasi({
    judul: `${tahan ? 'Tahan' : 'Lepas'} antrean ${p.k}?`,
    teks: tahan
      ? `${angka(p.n)} pesan dari pengirim ini di antrean ${terpilih.value.name} dibekukan (exim -Mf) dan tidak dikirim. Bisa dilepas lagi.`
      : `Pesan yang dibekukan dari pengirim ini di ${terpilih.value.name} dicairkan (exim -Mt) dan dicoba kirim lagi.`,
    tombol: tahan ? 'Tahan' : 'Lepas', kelas: tahan ? 'bahaya' : '',
  })
  if (!ok) return
  sedang[p.k] = true
  try {
    const r = await kirim(`/api/servers/pantau/${tahan ? 'tahan' : 'lepas'}`, { server: terpilih.value.host, pengirim: p.k, oleh: namaAkun.value })
    lapor(`${angka(r.hasil?.jumlah)} pesan ${p.k} ${tahan ? 'ditahan' : 'dilepas'}. Tercatat di Riwayat tindakan Pantauan Realtime.`)
    perbarui()
  } catch (e) { lapor(PESAN[e.message] || e.message, true) } finally { sedang[p.k] = false }
}

// Per IP
const ipFungsi = computed(() => Object.fromEntries((sp.data.value?.ip_fungsi || []).map((f) => [f.ip, f])))
// Pill peran IP di samping alamat, dibaca dari awal teks fungsi (ip_fungsi di installer_status.py)
const PERAN_IP = [
  [/^utama/i, 'IP utama', 'biru'],
  [/^karantina/i, 'Karantina spam', 'kuning'],
  [/^tidak dipakai/i, 'Tidak dipakai', 'abu'],
  [/outlook/i, 'Khusus Outlook', 'ungu'],
]
const peranIp = (ip) => {
  const f = ipFungsi.value[ip]?.fungsi || ''
  const c = PERAN_IP.find(([re]) => re.test(f))
  return c ? { label: c[1], kelas: c[2] } : null
}
const barisIp = computed(() => {
  const ada = new Map((em.value.per_ip || []).map((x) => [x.ip, x]))
  for (const f of sp.data.value?.ip_fungsi || []) {
    if (f.email_keluar && !ada.has(f.ip)) ada.set(f.ip, { ip: f.ip, terkirim: 0, bounce: 0, tunda: 0, tujuan: {}, bounce_tujuan: {}, alasan: [] })
  }
  return [...ada.values()]
})
const perkiraan = computed(() => (em.value.per_ip || []).some((x) => !x.tercatat))
const WARNA_IP = ['#5b8cff', '#34c77b', '#e8b54a', '#cc7a33', '#a78bfa', '#2bb3a8']
const seriIp = computed(() => (em.value.per_ip || []).map((x, i) => ({ kunci: x.ip, label: x.ip, warna: WARNA_IP[i % WARNA_IP.length] })))
const perJamIp = computed(() => {
  const a = em.value.per_ip || []
  const n = a[0]?.per_jam?.length || 0
  return Array.from({ length: n }, (_, j) => ({ tgl: String(n - 1 - j), nilai: Object.fromEntries(a.map((x) => [x.ip, x.per_jam[j]])) }))
})
const TUJUAN = { gmail: 'Gmail', outlook: 'Outlook', yahoo: 'Yahoo', relay: 'Relay ke Shiro', lain: 'Lainnya' }
const urutTujuan = (o) => Object.entries(o || {}).sort((a, b) => b[1] - a[1])

// Email judol
const jd = computed(() => sp.data.value?.judol || {})
const jdSemua = computed(() => [...(jd.value.pesan || [])].reverse())
// belum dicek di atas, lalu yang sudah; masing-masing tetap terbaru dulu
const jdFormulir = computed(() => jdSemua.value.filter((x) => x.formulir).sort((a, b) => !!a.tinjau - !!b.tinjau))
const jdBelumDicek = computed(() => jdFormulir.value.filter((x) => !x.tinjau).length)
const jdEmail = computed(() => jdSemua.value.filter((x) => !x.formulir))
const jdPesan = computed(() => (tab.value === 'formulir' ? jdFormulir.value : jdEmail.value))
// Hitungan tahan otomatis di server (judol_periksa): email kuat 1 jam selain spam formulir
const jdKuatJam = computed(() => {
  const m = {}
  const kini = Date.now() / 1000
  for (const x of jdSemua.value) {
    if (x.tingkat !== 'kuat' || kini - x.t > 3600 || x.formulir || (x.kategori || []).includes('spam_form')) continue
    const k = (x.pengirim || x.dari || '?').toLowerCase()
    m[k] = (m[k] || 0) + 1
  }
  return m
})
const jdKuat = computed(() => jdPesan.value.filter((x) => x.tingkat === 'kuat').length)
const jdPengirim = computed(() => {
  const m = new Map()
  for (const x of jdPesan.value) {
    const k = (x.pengirim || x.dari || '?').toLowerCase()
    const a = m.get(k) || { k, kuat: 0, lemah: 0, kuatJam: jdKuatJam.value[k] || 0, t: 0 }
    a[x.tingkat] += 1
    a.t = Math.max(a.t, x.t)
    m.set(k, a)
  }
  return [...m.values()].sort((a, b) => b.kuat - a.kuat || b.lemah - a.lemah)
})
const ditahan = (k) => (jd.value.pengirim_tahan || []).includes(k)
// Tombol "Lihat isi": salinan isi lengkap disimpan rspamd di server (30 hari), dibaca hanya saat diminta
const isiJudol = reactive({})
async function lihatIsi(x) {
  if (isiJudol[x.id]) { delete isiJudol[x.id]; return }
  isiJudol[x.id] = { muat: true }
  try {
    const r = await minta(`/api/servers/judol/isi?server=${encodeURIComponent(terpilih.value.host)}&id=${encodeURIComponent(x.id)}`)
    isiJudol[x.id] = { data: r.isi }
  } catch (e) { isiJudol[x.id] = { error: e.message === 'isi_tidak_ada' ? 'Salinan isi tidak ada (lebih dari 30 hari).' : e.message } }
}
// Tinjauan tim tab Spam formulir: tanda spam / pesan asli per email, nama + jam
const OLEH_NILAI = { kampanye: 'pola kampanye', ai: 'AI', waktu: 'batas waktu 30 menit' }
async function tinjauFormulir(x, nilai) {
  if (nilai === 'asli' && x.beku && !(await konfirmasi({
    judul: 'Lepas sebagai pesan asli?',
    teks: `Email "${x.subjek || '(tanpa subjek)'}" dilepas dari antrean ${terpilih.value.name} dan langsung dikirim ke pemilik situs. Tidak bisa ditarik lagi.`,
    tombol: 'Lepas & kirim',
  }))) return
  sedang[x.id] = true
  try {
    const r = await kirim('/api/servers/pantau/judol-tinjau', { server: terpilih.value.host, id: x.id, nilai, oleh: namaAkun.value })
    lapor(nilai === 'batal' ? 'Tanda dibatalkan.' : nilai === 'spam' ? 'Ditandai sudah dicek: spam.'
      : `Ditandai sudah dicek: pesan asli${r.dilepas ? ', email dilepas dan dikirim' : ''}.`)
    await sp.muatUlang()
  } catch (e) { lapor(PESAN[e.message] || e.message, true) } finally { sedang[x.id] = false }
}
async function aturJudol(perintah, judul, teks, tombol, bahaya = false) {
  if (!(await konfirmasi({ judul, teks, tombol, kelas: bahaya ? 'bahaya' : '' }))) return
  sedang.judol = true
  try {
    await kirim('/api/servers/pantau/judol', { server: terpilih.value.host, oleh: namaAkun.value, ...perintah })
    lapor(`${judul.replace(/\?$/, '')}: berhasil. Tercatat di Riwayat tindakan Pantauan Realtime.`)
    perbarui()
  } catch (e) { lapor(PESAN[e.message] || e.message, true) } finally { sedang.judol = false }
}
const gantiMode = () => (jd.value.mode === 'tahan'
  ? aturJudol({ mode: 'catat' }, 'Kembali ke mode catat?', `Email judol & sejenis dari ${terpilih.value.name} tetap terkirim, hanya dicatat & dinotif. Pengirim di daftar tahan juga tidak dibekukan lagi.`, 'Mode catat')
  : aturJudol({ mode: 'tahan' }, 'Aktifkan mode tahan?', `Email berbahaya kuat (≥2 istilah satu kategori, atau 1 penanda uji spammer) dari ${terpilih.value.name} dibekukan di antrean (tidak dihapus, bisa dilepas). Pengirim dengan ≥5 email kuat dalam 1 jam otomatis ditahan.`, 'Mode tahan', true))
const ubahPengirim = (k, tahan) => aturJudol(tahan ? { tambah: k } : { lepas: k }, `${tahan ? 'Tahan' : 'Lepas'} pengirim ${k}?`,
  tahan ? `Semua email ${k} berikutnya dibekukan di ${terpilih.value.name} (berlaku di mode tahan) dan antreannya dibekukan sekarang.`
    : `${k} dikeluarkan dari daftar tahan dan antreannya yang beku dicairkan.`, tahan ? 'Tahan' : 'Lepas', tahan)

const memuat = computed(() => terpilih.value && !sp.data.value && !sp.galat.value)
</script>

<template>
  <div class="halaman">
    <header class="kepala-halaman">
      <div>
        <h1>Spam <span class="merek-guard">VelocityGuard</span></h1>
        <p class="redup">Email spam keluar dari akun/skrip klien, email spam masuk yang ditolak server, dan spam SEO/judi di situs. Email = 24 jam terakhir dari log exim.</p>
      </div>
      <div class="nama-saya"><span class="redup">Dicatat sebagai</span><PelakuAkun id="nama-spam" /></div>
    </header>

    <p v-if="pan.galat.value && !pan.data.value" class="pesan-status bahaya">Gagal memuat daftar server: {{ pan.galat.value.message }}</p>

    <div class="alat">
      <PilihServer v-if="servers.length" :servers="servers" :model-value="terpilih?.name" @update:model-value="pilih = $event" />
      <div class="tab" role="tablist" aria-label="Jenis spam">
        <button v-for="t in [
          { k: 'keluar', label: 'Email keluar' },
          { k: 'masuk', label: 'Email masuk', n: em.tolak?.total },
          { k: 'ip', label: 'Per IP', n: barisIp.length },
          { k: 'situs', label: 'Spam situs', n: situs.length },
          { k: 'judol', label: 'Judol & sejenis', n: jdEmail.length },
          { k: 'formulir', label: 'Spam formulir', n: jdBelumDicek, merah: true },
        ]" :key="t.k" type="button" role="tab" :aria-selected="tab === t.k" :class="{ aktif: tab === t.k }" @click="tab = t.k">
          {{ t.label }}<span v-if="t.n" class="hitung" :class="{ teks_bahaya: t.merah && tab !== t.k }" :title="t.merah ? 'Belum dicek' : undefined"> {{ angka(t.n) }}</span>
        </button>
      </div>
      <button v-if="terpilih" type="button" class="tombol garis kecil" :disabled="sp.memuat.value" @click="perbarui">{{ sp.memuat.value ? 'Membaca…' : 'Perbarui' }}</button>
    </div>

    <p v-if="pesan.teks" class="pesan-status" :class="pesan.galat ? 'bahaya' : 'baik'" role="status">{{ pesan.teks }}</p>

    <div v-if="memuat" class="kartu" aria-busy="true">
      <p class="redup" role="status">Membaca log exim {{ terpilih.name }} lewat SSH (±5–30 detik)…</p>
      <span v-for="i in 6" :key="i" class="sk sk-baris" />
    </div>
    <p v-else-if="sp.galat.value" class="pesan-status bahaya">Gagal memuat: {{ sp.galat.value.message }}</p>

    <template v-else-if="sp.data.value">
      <p v-if="em.ok === false" class="pesan-status bahaya">Log email: {{ em.error }}</p>
      <p v-else-if="em.ada === false && tab !== 'situs'" class="redup kartu">Server ini tidak memakai exim, tidak ada data email.</p>

      <!-- Email keluar -->
      <template v-if="tab === 'keluar' && em.ada">
        <div class="ubin">
          <div class="kartu"><span class="redup">Email keluar</span><b>{{ angka(jumlah(em.per_jam, 0)) }}</b><small class="redup">{{ angka(em.pengirim_total) }} pengirim</small></div>
          <div class="kartu"><span class="redup">Bounce</span><b>{{ angka(em.keluar.reduce((a, x) => a + x.bounce, 0)) }}</b><small class="redup">dari 40 pengirim teratas</small></div>
          <div class="kartu"><span class="redup">Antrean</span><b>{{ angka(em.antrean?.total) }}</b><small class="redup">{{ angka(em.antrean?.frozen) }} frozen</small></div>
          <div class="kartu"><span class="redup">Login email gagal</span><b>{{ angka(em.auth_gagal) }}</b><small class="redup">SMTP/IMAP</small></div>
        </div>

        <section class="kartu">
          <h2 class="kartu-judul">Email keluar per jam</h2>
          <GrafikBatangTumpuk :hari="perJam(0, 'keluar')" :seri="SERI_KELUAR" :format="angka" :format-tanggal="jamLalu" judul="Email keluar per jam, 24 jam terakhir" satuan="email" satuan-batang="jam" />
        </section>

        <section class="kartu">
          <h2 class="kartu-judul">Pengirim teratas</h2>
          <p v-if="!em.keluar.length" class="redup">Tidak ada email keluar dari akun klien.</p>
          <div v-else class="tabel-wadah">
            <table class="tabel">
              <thead><tr><th scope="col">Pengirim</th><th scope="col" class="kanan">Pesan</th><th scope="col" class="kanan">Terkirim</th><th scope="col" class="kanan">Bounce</th><th scope="col">Subjek terbanyak</th><th scope="col">IP</th></tr></thead>
              <tbody>
                <tr v-for="x in em.keluar.slice(0, semuaPengirim ? 40 : 15)" :key="x.pengirim">
                  <td class="putus"><b>{{ x.pengirim }}</b><span v-if="curiga(x)" class="lencana merah">Curiga</span></td>
                  <td class="kanan">{{ angka(x.pesan) }}</td>
                  <td class="kanan">{{ angka(x.terkirim) }}</td>
                  <td class="kanan" :class="{ teks_bahaya: rasioBounce(x) >= 30 && x.bounce >= 10 }">{{ angka(x.bounce) }}<small class="redup"> {{ rasioBounce(x) }}%</small></td>
                  <td class="putus kecil"><span v-if="x.subjek[0]" class="blok">{{ x.subjek[0].k }} <small class="redup">×{{ angka(x.subjek[0].n) }}</small></span><small v-if="x.subjek_beda > 1" class="redup">{{ angka(x.subjek_beda) }} subjek berbeda</small></td>
                  <td class="kecil"><code v-for="i in x.ip.slice(0, 2)" :key="i.k" class="blok">{{ i.k }}</code></td>
                </tr>
              </tbody>
            </table>
          </div>
          <button v-if="em.keluar.length > 15 && !semuaPengirim" type="button" class="tombol garis kecil" @click="semuaPengirim = true">Tampilkan {{ em.keluar.length - 15 }} pengirim lagi</button>
          <p class="redup catatan">Curiga = bounce ≥30% (min. 10), ≥500 pesan/24 jam, atau ≥100 subjek berbeda. "(skrip lokal)" = email dari PHP/cron akun hosting.</p>
        </section>

        <section class="kartu">
          <h2 class="kartu-judul">Antrean per pengirim</h2>
          <p v-if="em.antrean?.total > 20000" class="redup">Antrean {{ angka(em.antrean.total) }} pesan terlalu besar untuk dirinci.</p>
          <p v-else-if="!em.antrean?.pengirim?.length" class="redup">Antrean kosong.</p>
          <div v-else class="tabel-wadah">
            <table class="tabel">
              <thead><tr><th scope="col">Pengirim</th><th scope="col" class="kanan">Pesan</th><th scope="col"><span class="sr">Tindakan</span></th></tr></thead>
              <tbody>
                <tr v-for="p in em.antrean.pengirim" :key="p.k">
                  <td class="putus">{{ p.k }}</td>
                  <td class="kanan">{{ angka(p.n) }}</td>
                  <td class="aksi">
                    <template v-if="p.k.includes('@')">
                      <button type="button" class="tombol kecil bahaya" :disabled="sedang[p.k]" @click="ubahAntrean(p, true)">Tahan</button>
                      <button type="button" class="tombol kecil garis" :disabled="sedang[p.k]" @click="ubahAntrean(p, false)">Lepas</button>
                    </template>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section v-if="em.auth_ip?.length" class="kartu">
          <h2 class="kartu-judul">IP login email gagal terbanyak</h2>
          <ul class="daftar"><li v-for="x in em.auth_ip" :key="x.k"><code>{{ x.k }}</code><span>{{ angka(x.n) }}×</span></li></ul>
          <p class="redup catatan">Blokir IP lewat menu Proteksi atau usulan di Pantauan Realtime.</p>
        </section>
      </template>

      <!-- Email masuk -->
      <template v-if="tab === 'masuk' && em.ada">
        <section class="kartu">
          <h2 class="kartu-judul">Email ditolak per jam <small class="redup">· {{ angka(em.tolak.total) }} dalam 24 jam</small></h2>
          <GrafikBatangTumpuk :hari="perJam(1, 'ditolak')" :seri="SERI_TOLAK" :format="angka" :format-tanggal="jamLalu" judul="Email masuk ditolak per jam, 24 jam terakhir" satuan="email" satuan-batang="jam" />
        </section>
        <div class="kisi">
          <section class="kartu">
            <h2 class="kartu-judul">Jenis penolakan</h2>
            <ul class="daftar"><li v-for="x in em.tolak.jenis" :key="x.k"><span>{{ JENIS[x.k] || x.k }}</span><span>{{ angka(x.n) }} <small class="redup">{{ persen(x.n, em.tolak.total) }}%</small></span></li></ul>
          </section>
          <section class="kartu">
            <h2 class="kartu-judul">Domain tujuan</h2>
            <ul class="daftar"><li v-for="x in em.tolak.domain" :key="x.k"><span class="putus">{{ x.k }}</span><span>{{ angka(x.n) }}</span></li></ul>
          </section>
          <section class="kartu">
            <h2 class="kartu-judul">IP pengirim</h2>
            <ul class="daftar"><li v-for="x in em.tolak.ip" :key="x.k"><code>{{ x.k }}</code><span>{{ angka(x.n) }}</span></li></ul>
          </section>
          <section class="kartu">
            <h2 class="kartu-judul">Alasan</h2>
            <ul class="daftar"><li v-for="x in em.tolak.alasan" :key="x.k"><span class="putus kecil">{{ x.k }}</span><span>{{ angka(x.n) }}</span></li></ul>
          </section>
        </div>
      </template>

      <!-- Per IP -->
      <template v-if="tab === 'ip' && em.ada">
        <p v-if="perkiraan" class="pesan-status bahaya">Log exim {{ terpilih.name }} belum mencatat IP keluar (log_selector tanpa <code>+outgoing_interface</code>).
          Semua email dihitung ke IP bawaan {{ em.ip_src }}, padahal sebagian bisa keluar lewat IP lain (relay/karantina).</p>
        <section v-if="seriIp.length" class="kartu">
          <h2 class="kartu-judul">Email terkirim per IP per jam</h2>
          <GrafikBatangTumpuk :hari="perJamIp" :seri="seriIp" :format="angka" :format-tanggal="jamLalu" judul="Email terkirim per IP per jam, 24 jam terakhir" satuan="email" satuan-batang="jam" />
        </section>
        <section class="kartu">
          <h2 class="kartu-judul">Email keluar per IP</h2>
          <p v-if="!barisIp.length" class="redup">Tidak ada email keluar lewat SMTP dalam 24 jam.</p>
          <div v-else class="tabel-wadah">
            <table class="tabel">
              <thead><tr><th scope="col">IP</th><th scope="col" class="kanan">Terkirim</th><th scope="col" class="kanan">Bounce</th><th scope="col" class="kanan">Tunda</th><th scope="col">Tujuan</th><th scope="col">Bounce per tujuan</th></tr></thead>
              <tbody>
                <tr v-for="x in barisIp" :key="x.ip">
                  <td class="putus"><code>{{ x.ip }}</code> <span v-if="peranIp(x.ip)" class="lencana" :class="peranIp(x.ip).kelas">{{ peranIp(x.ip).label }}</span><small class="redup blok">{{ ipFungsi[x.ip]?.fungsi || '—' }}</small><small v-if="ipFungsi[x.ip]?.ptr" class="redup blok">PTR {{ ipFungsi[x.ip].ptr }}</small></td>
                  <td class="kanan">{{ angka(x.terkirim) }}</td>
                  <td class="kanan" :class="{ teks_bahaya: rasioBounce(x) >= 10 && x.bounce >= 10 }">{{ angka(x.bounce) }}<small class="redup"> {{ rasioBounce(x) }}%</small></td>
                  <td class="kanan">{{ angka(x.tunda) }}</td>
                  <td class="kecil"><span v-for="[k, n] in urutTujuan(x.tujuan)" :key="k" class="blok">{{ TUJUAN[k] || k }} {{ angka(n) }}</span><span v-if="!x.terkirim && !x.bounce && !x.tunda" class="redup">belum mengirim</span></td>
                  <td class="kecil"><span v-for="[k, n] in urutTujuan(x.bounce_tujuan)" :key="k" class="blok">{{ TUJUAN[k] || k }} {{ angka(n) }}</span></td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="redup catatan">Hanya pengiriman lewat SMTP ke server lain (bukan kotak surat lokal). Bounce merah = ≥10% (min. 10): cek reputasi IP di
            <RouterLink :to="{ path: '/server/reputasi', query: { s: terpilih?.name } }">Reputasi IP</RouterLink>.</p>
        </section>
        <section v-for="x in barisIp.filter((b) => b.alasan.length)" :key="`a-${x.ip}`" class="kartu">
          <h2 class="kartu-judul">Alasan bounce <code>{{ x.ip }}</code></h2>
          <ul class="daftar"><li v-for="a in x.alasan" :key="a.k"><span class="putus kecil">{{ a.k }}</span><span>{{ angka(a.n) }}</span></li></ul>
        </section>
      </template>

      <!-- Email judol & spam formulir -->
      <template v-if="tab === 'judol' || tab === 'formulir'">
        <p v-if="jd.ok === false" class="pesan-status bahaya">Data judol: {{ jd.error }}</p>
        <p v-else-if="jd.ada === false" class="redup kartu">Penjaga Email Judol belum dipasang di {{ terpilih?.name }} (baru di sanke sejak 7 Des 2026).</p>
        <template v-else-if="jd.ada">
          <p v-if="tab === 'formulir'" class="redup kartu">Bot mengisi formulir kontak atau komentar di situs klien, lalu situs mengirim notifikasinya. Pengirim di sini adalah situs korban, bukan akun yang dibobol. Perbaikannya: pasang captcha di formulir situs itu. Tidak masuk lonceng. Tandai tiap email sesudah dibaca; angka di tab = yang belum dicek.</p>
          <section v-else class="kartu">
            <h2 class="kartu-judul">Mode: <span class="lencana" :class="jd.mode === 'tahan' ? 'merah' : 'kuning'">{{ jd.mode === 'tahan' ? 'Tahan' : 'Catat' }}</span></h2>
            <p class="redup">{{ jd.mode === 'tahan'
              ? 'Email kuat (≥2 istilah satu kategori, atau 1 penanda uji spammer) dibekukan di antrean, dan pengirim dengan ≥5 email kuat dalam 1 jam otomatis ditahan. Tidak ada yang dihapus otomatis.'
              : 'Email judol & sejenis tetap terkirim, hanya dicatat dan dinotif ke lonceng. Pengirim dengan ≥5 email kuat dalam 1 jam ditandai “akan ditahan”.' }}</p>
            <button type="button" class="tombol kecil" :class="jd.mode === 'tahan' ? 'garis' : 'bahaya'" :disabled="sedang.judol" @click="gantiMode">
              {{ jd.mode === 'tahan' ? 'Kembali ke mode catat' : 'Aktifkan mode tahan' }}</button>
          </section>
          <div class="ubin">
            <div class="kartu"><span class="redup">Email terdeteksi 24 jam</span><b>{{ angka(jdPesan.length) }}</b></div>
            <div class="kartu"><span class="redup">Kuat</span><b :class="{ teks_bahaya: jdKuat }">{{ angka(jdKuat) }}</b></div>
            <div class="kartu"><span class="redup">Lemah</span><b>{{ angka(jdPesan.length - jdKuat) }}</b></div>
            <div class="kartu"><span class="redup">Pengirim</span><b>{{ angka(jdPengirim.length) }}</b></div>
            <div v-if="tab === 'formulir'" class="kartu"><span class="redup">Belum dicek</span><b :class="{ teks_bahaya: jdBelumDicek }">{{ angka(jdBelumDicek) }}</b></div>
          </div>
          <section class="kartu">
            <h2 class="kartu-judul">Per pengirim</h2>
            <p v-if="!jdPengirim.length && (tab === 'formulir' || !(jd.pengirim_tahan || []).length)" class="redup">{{ tab === 'formulir' ? 'Tidak ada spam formulir' : 'Tidak ada email judol keluar' }} dalam 24 jam.</p>
            <div v-else class="tabel-wadah">
              <table class="tabel">
                <thead><tr><th scope="col">Pengirim</th><th scope="col" class="kanan">Kuat</th><th scope="col" class="kanan">Lemah</th><th scope="col">Terakhir</th><th scope="col">Status</th><th scope="col"><span class="sr">Tindakan</span></th></tr></thead>
                <tbody>
                  <tr v-for="x in jdPengirim" :key="x.k">
                    <td class="putus"><b>{{ x.k }}</b><small class="redup blok">{{ x.k.includes('@') ? 'akun email (SMTP/webmail)' : 'skrip lokal / PHP mail (user DA)' }}</small></td>
                    <td class="kanan" :class="{ teks_bahaya: x.kuat }">{{ angka(x.kuat) }}</td>
                    <td class="kanan">{{ angka(x.lemah) }}</td>
                    <td class="nowrap kecil">{{ waktuLalu(x.t) }}</td>
                    <td class="kecil"><span v-if="ditahan(x.k)" class="lencana merah">ditahan</span>
                      <span v-else-if="x.kuatJam >= 5" class="lencana kuning">{{ x.kuatJam }} kuat/jam · {{ jd.mode === 'tahan' ? 'segera ditahan' : 'akan ditahan' }}</span>
                      <span v-else class="redup">—</span></td>
                    <td class="kanan"><button type="button" class="tombol garis kecil" :disabled="sedang.judol" @click="ubahPengirim(x.k, !ditahan(x.k))">{{ ditahan(x.k) ? 'Lepas' : 'Tahan' }}</button></td>
                  </tr>
                  <tr v-for="k in (tab === 'formulir' ? [] : jd.pengirim_tahan || []).filter((k) => !jdPengirim.some((x) => x.k === k))" :key="`t-${k}`">
                    <td class="putus"><b>{{ k }}</b></td><td class="kanan">0</td><td class="kanan">0</td><td class="redup">—</td>
                    <td><span class="lencana merah">ditahan</span></td>
                    <td class="kanan"><button type="button" class="tombol garis kecil" :disabled="sedang.judol" @click="ubahPengirim(k, false)">Lepas</button></td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>
          <section v-if="jdPesan.length" class="kartu">
            <h2 class="kartu-judul">Pesan <small class="redup">· {{ angka(Math.min(jdPesan.length, 200)) }} terbaru</small></h2>
            <ul class="pesan-judol">
              <li v-for="x in jdPesan.slice(0, 200)" :key="x.id">
                <div class="baris-atas">
                  <span class="lencana" :class="x.tingkat === 'kuat' ? 'merah' : 'kuning'">{{ x.tingkat }}</span>
                  <span v-for="k in x.kategori || ['judol']" :key="k" class="lencana">{{ k }}</span>
                  <span v-if="tab === 'formulir'" class="lencana" :class="{ spam: 'hijau', asli: 'biru' }[x.tinjau?.v] || 'kuning'">{{ { spam: 'dicek: spam', asli: 'dicek: pesan asli' }[x.tinjau?.v] || 'belum dicek' }}</span>
                  <b class="putus">{{ x.subjek || '(tanpa subjek)' }}</b>
                  <span class="redup kecil nowrap">{{ tanggalWaktu(x.t) }}</span>
                </div>
                <small class="redup blok">{{ x.pengirim || x.dari }}<template v-if="x.dari && x.dari !== x.pengirim"> · dari {{ x.dari }}</template> · {{ angka(x.rcpt) }} penerima ·
                  <span :class="{ teks_bahaya: x.beku }">{{ x.beku ? 'beku di antrean' : x.ditahan ? 'ditahan (sudah dilepas/dihapus)' : 'terkirim' }}</span> · <code>{{ x.id }}</code></small>
                <p class="cuplikan">{{ x.cuplikan }}</p>
                <small class="redup">Istilah: {{ (x.istilah || []).join(', ') }}</small>
                <template v-if="tab === 'formulir'">
                  <small v-if="x.nilai" class="redup">Dinilai otomatis ({{ OLEH_NILAI[x.nilai.oleh] || x.nilai.oleh }}): {{ x.nilai.putusan === 'asli' ? 'pesan asli' : 'spam' }}. {{ x.nilai.alasan }}</small>
                  <div v-if="x.tinjau" class="tinjau">Dicek {{ x.tinjau.oleh }} · {{ tanggalWaktu(x.tinjau.t) }}
                    <button type="button" class="tombol garis kecil" :disabled="sedang[x.id]" @click="tinjauFormulir(x, 'batal')">Batalkan tanda</button></div>
                  <div v-else class="tinjau">
                    <button type="button" class="tombol garis kecil" :disabled="sedang[x.id]" @click="tinjauFormulir(x, 'spam')">Spam</button>
                    <button type="button" class="tombol garis kecil" :disabled="sedang[x.id]" @click="tinjauFormulir(x, 'asli')">{{ x.beku ? 'Pesan asli, lepas' : 'Pesan asli' }}</button></div>
                </template>
                <div v-if="x.ada_isi || isiJudol[x.id]">
                  <button type="button" class="tombol garis kecil" :disabled="isiJudol[x.id]?.muat" @click="lihatIsi(x)">
                    {{ isiJudol[x.id]?.muat ? 'Memuat…' : isiJudol[x.id] ? 'Tutup isi' : 'Lihat isi' }}</button>
                </div>
                <p v-if="isiJudol[x.id]?.error" class="pesan-status bahaya">{{ isiJudol[x.id].error }}</p>
                <div v-else-if="isiJudol[x.id]?.data" class="isi-judol">
                  <dl>
                    <template v-for="[k, v] in [['Login', 'user'], ['From', 'from'], ['To', 'to'], ['Reply-To', 'reply_to'], ['Tanggal', 'tanggal'], ['Message-ID', 'message_id'], ['X-Mailer', 'x_mailer'], ['Skrip PHP', 'x_php']]" :key="k">
                      <template v-if="isiJudol[x.id].data[v]"><dt>{{ k }}</dt><dd class="putus">{{ isiJudol[x.id].data[v] }}</dd></template>
                    </template>
                    <template v-if="(isiJudol[x.id].data.rcpt || []).length"><dt>Penerima</dt><dd class="putus">{{ isiJudol[x.id].data.rcpt.join(', ') }}</dd></template>
                    <template v-if="(isiJudol[x.id].data.lampiran || []).length"><dt>Lampiran</dt><dd class="putus">{{ isiJudol[x.id].data.lampiran.join(', ') }}</dd></template>
                  </dl>
                  <template v-for="(b, i) in isiJudol[x.id].data.bagian || []" :key="i">
                    <small class="redup">Isi ({{ b.jenis === 'html' ? 'HTML, ditampilkan sebagai teks' : 'teks' }})</small>
                    <pre>{{ b.isi }}</pre>
                  </template>
                  <template v-if="(isiJudol[x.id].data.url || []).length">
                    <small class="redup">Tautan di email (jangan dibuka)</small>
                    <pre>{{ isiJudol[x.id].data.url.join('\n') }}</pre>
                  </template>
                </div>
              </li>
            </ul>
          </section>
          <p class="redup catatan">Isi email keluar dipindai rspamd di server per kategori: judol (pola Antivirus), phishing, pinjol, obat, dewasa, uji (penanda kiriman uji pelaku sesudah akun dibobol). Kuat = ≥2 istilah dalam satu kategori atau 1 penanda uji; lemah = selain itu.
            Data {{ waktuLalu(jd.t) }}, disimpan 5 menit. Hapus email beku tetap lewat Pantauan Realtime (bercadangan).</p>
        </template>
      </template>

      <p v-if="em.ada && !['situs', 'judol', 'formulir'].includes(tab)" class="redup catatan">Log dibaca {{ waktuLalu(em.t) }} ({{ em.cakupan_jam }} jam tercakup, {{ em.detik }} dtk). Data disimpan 5 menit; tekan Perbarui untuk membaca ulang.</p>

      <!-- Spam situs -->
      <section v-if="tab === 'situs'" class="kartu">
        <h2 class="kartu-judul">Situs dengan spam SEO / judi</h2>
        <p v-if="sp.data.value.error" class="redup">Belum ada scan antivirus selesai di server ini ({{ sp.data.value.error }}).</p>
        <p v-else-if="!situs.length" class="redup">Tidak ada temuan spam di {{ angka(sp.data.value.scan_gabung) }} scan antivirus terakhir.</p>
        <div v-else class="tabel-wadah">
          <table class="tabel">
            <thead><tr><th scope="col">Domain</th><th scope="col" class="kanan">Temuan</th><th scope="col">Tanda</th><th scope="col">Scan</th></tr></thead>
            <tbody>
              <tr v-for="x in situs" :key="x.domain">
                <td class="putus"><b>{{ x.domain }}</b><small class="redup blok">{{ x.user }}</small></td>
                <td class="kanan">{{ angka(x.temuan) }}<small v-if="x.virus" class="blok teks_bahaya">{{ angka(x.virus) }} virus</small></td>
                <td><span v-for="t in x.tanda" :key="t.k" class="lencana" :class="/Judi|Kasino|Cloaking|Spam/.test(t.k) ? 'merah' : 'kuning'">{{ t.k }}<template v-if="t.n > 1"> ×{{ t.n }}</template></span></td>
                <td class="nowrap kecil">{{ x.scan ? tanggalWaktu(x.scan) : '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="redup catatan">Dari gabungan {{ angka(sp.data.value.scan_gabung) }} scan antivirus (berkas yang ditandai aman atau sudah dikarantina tidak ikut). Karantina &amp; nilai Judi AI dilakukan di
          <RouterLink :to="{ path: '/server/antivirus', query: { s: terpilih?.name } }">Antivirus</RouterLink>.</p>
      </section>
    </template>
  </div>
</template>

<style scoped>
.halaman { display: grid; grid-template-columns: minmax(0, 1fr); gap: 18px; max-width: 1100px; }
.halaman > * { min-width: 0; }
.alat { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
.tab { display: flex; gap: 4px; padding: 3px; border-radius: 10px; background: var(--kartu-2); flex-wrap: wrap; }
.tab button { border: 0; background: transparent; color: var(--teks-2); font: inherit; font-size: 13px; font-weight: 600; padding: 6px 12px; border-radius: 8px; cursor: pointer; }
.tab button.aktif { background: var(--aksen); color: #fff; }
.tab .hitung { opacity: .7; margin-left: 2px; }
.ubin { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; }
.ubin .kartu { display: grid; gap: 2px; }
.ubin b { font-size: 24px; color: var(--teks-kuat); }
.kisi { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }
.kartu-judul { margin: 0 0 10px; font-size: 15px; }
.tabel-wadah { overflow-x: auto; }
.kanan { text-align: right; }
.putus { overflow-wrap: anywhere; }
.kecil { font-size: 12.5px; }
.blok { display: block; }
.nowrap { white-space: nowrap; }
.aksi { white-space: nowrap; display: flex; gap: 6px; justify-content: flex-end; }
.lencana { margin: 0 4px 4px 0; font-size: 11px; }
td > .lencana.merah { margin-left: 6px; }
.teks_bahaya { color: var(--bahaya); }
.daftar { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; font-size: 13px; }
.daftar li { display: flex; justify-content: space-between; gap: 10px; }
.catatan { margin: 8px 0 0; font-size: 12.5px; }
.pesan-judol { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.pesan-judol li { padding: 10px 12px; border-radius: var(--radius-kecil); background: var(--kartu-2); display: grid; gap: 4px; min-width: 0; }
.pesan-judol .baris-atas { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
.tinjau { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; font-size: 12.5px; }
.isi-judol { display: grid; gap: 6px; min-width: 0; }
.isi-judol dl { display: grid; grid-template-columns: max-content 1fr; gap: 2px 10px; margin: 0; font-size: 12.5px; }
.isi-judol dt { opacity: .7; }
.isi-judol dd { margin: 0; min-width: 0; }
.isi-judol pre { margin: 0; max-height: 360px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12.5px; padding: 8px 10px; border-radius: var(--radius-kecil); background: var(--kartu); }
.pesan-judol .baris-atas b { flex: 1; min-width: 0; font-size: 13.5px; }
.cuplikan { margin: 2px 0; font-size: 13px; color: var(--teks-2); overflow-wrap: anywhere; }
.nama-saya { display: flex; align-items: center; gap: 8px; font-size: 13px; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
code { font: 12.5px ui-monospace, SFMono-Regular, Consolas, monospace; color: var(--teks); }
.sk { --sk-dasar: color-mix(in srgb, var(--kartu-2), var(--teks) 7%); --sk-kilap: color-mix(in srgb, var(--kartu-2), var(--teks) 15%);
  display: block; border-radius: 6px; background: linear-gradient(90deg, var(--sk-dasar) 25%, var(--sk-kilap) 50%, var(--sk-dasar) 75%); background-size: 200% 100%; animation: sk-kilau 1.4s ease-in-out infinite; }
.sk-baris { height: 14px; margin: 14px 0; }
@keyframes sk-kilau { from { background-position: 100% 0; } to { background-position: -100% 0; } }
@media (prefers-reduced-motion: reduce) { .sk { animation: none; } }
</style>
