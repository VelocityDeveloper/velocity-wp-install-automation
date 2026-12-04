<script setup>
// Spam (sub-menu VelocityGuard): satu server, tiga tab.
// - Email keluar : pengirim (akun SMTP / skrip PHP lokal) 24 jam dari exim mainlog — pesan, terkirim, bounce, subjek
//                  terbanyak — + antrean per pengirim dengan tombol tahan (exim -Mf) / lepas (exim -Mt).
// - Email masuk  : email yang ditolak exim 24 jam per jenis (RBL, SPF, SpamAssassin, …), IP, domain tujuan, alasan.
// - Spam situs   : temuan antivirus bertanda SEO/judi/kasino/cloaking/admin palsu per domain (tindakan di Antivirus).
// Data: GET /api/servers/spam?server=<host>[&segar=1] (agen scripts/server_pantau_agent.py aksi `spam`, cache 5 mnt).
import { ref, computed, reactive, watch } from 'vue'
import PilihServer from '../components/PilihServer.vue'
import PelakuAkun from '../components/PelakuAkun.vue'
import GrafikBatangTumpuk from '../components/GrafikBatangTumpuk.vue'
import { namaAkun } from '../akun.js'
import { konfirmasi } from '../konfirmasi.js'
import { kirim, pakaiPolling, tanggalWaktu, waktuLalu } from '../api.js'
import { tabUrl } from '../laravel.js'
import { pilihServer } from '../jenisServer.js'

const pan = pakaiPolling('/api/servers/pantau', 300000)
const servers = computed(() => (pan.data.value?.server || []).map((s) => ({ name: s.name, host: s.host })))
const pilih = pilihServer()
const terpilih = computed(() => servers.value.find((s) => s.name === pilih.value) || servers.value[0] || null)
const tab = tabUrl('tab', 'keluar', { boleh: ['keluar', 'masuk', 'situs'] })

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
          { k: 'situs', label: 'Spam situs', n: situs.length },
        ]" :key="t.k" type="button" role="tab" :aria-selected="tab === t.k" :class="{ aktif: tab === t.k }" @click="tab = t.k">
          {{ t.label }}<span v-if="t.n" class="hitung"> {{ angka(t.n) }}</span>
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

      <p v-if="em.ada && tab !== 'situs'" class="redup catatan">Log dibaca {{ waktuLalu(em.t) }} ({{ em.cakupan_jam }} jam tercakup, {{ em.detik }} dtk). Data disimpan 5 menit; tekan Perbarui untuk membaca ulang.</p>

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
.nama-saya { display: flex; align-items: center; gap: 8px; font-size: 13px; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
code { font: 12.5px ui-monospace, SFMono-Regular, Consolas, monospace; color: var(--teks); }
.sk { --sk-dasar: color-mix(in srgb, var(--kartu-2), var(--teks) 7%); --sk-kilap: color-mix(in srgb, var(--kartu-2), var(--teks) 15%);
  display: block; border-radius: 6px; background: linear-gradient(90deg, var(--sk-dasar) 25%, var(--sk-kilap) 50%, var(--sk-dasar) 75%); background-size: 200% 100%; animation: sk-kilau 1.4s ease-in-out infinite; }
.sk-baris { height: 14px; margin: 14px 0; }
@keyframes sk-kilau { from { background-position: 100% 0; } to { background-position: -100% 0; } }
@media (prefers-reduced-motion: reduce) { .sk { animation: none; } }
</style>
