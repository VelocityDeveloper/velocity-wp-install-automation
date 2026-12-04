<script setup>
// Report keamanan bot-velocity (bot pembaca chat WhatsApp klien): status, bot yang terpapar, pengaman yang sudah dipasang,
// dan yang masih perlu dilakukan. Data statis /brain/bot-security.json (di balik login dash), diperbarui sesi Claude.
// Tab + saringan disimpan di query URL (?tab=&prioritas=&status=&lapisan=&q=) agar tautan bisa dibagikan.
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Ikon from '../components/Ikon.vue'
import { pakaiPolling, tanggalWaktu } from '../api.js'

const { data, galat, memuat, muatUlang } = pakaiPolling('/brain/bot-security.json', 300000)
const route = useRoute(), router = useRouter()

const LEVEL = { aman: 'baik', waspada: 'waspada', bahaya: 'bahaya' }
const RISIKO = { tinggi: ['bahaya', 'Tinggi'], sedang: ['waspada', 'Sedang'], rendah: ['abu', 'Rendah'] }
// Urutan kunci = urutan kelompok: yang tinggal dieksekusi (menunggu) di atas.
const STATUS = { menunggu: ['waspada', 'Menunggu'], berjalan: ['waspada', 'Berjalan'], belum: ['bahaya', 'Belum dikerjakan'], selesai: ['baik', 'Selesai'] }
const URUT = { tinggi: 0, sedang: 1, rendah: 2 }

// Query URL = sumber keadaan tab/saringan; nilai bawaan dibuang dari URL. Satu router.replace per aksi
// (route.query belum berubah sebelum navigasi selesai, jadi beberapa setter berturut-turut saling menimpa).
const AWAL = { tab: 'perlu', prioritas: 'semua', status: 'aktif', lapisan: 'semua', q: '' }
const atur = (ubah) => {
  const query = { ...route.query, ...ubah }
  for (const k of Object.keys(AWAL)) if (!query[k] || query[k] === AWAL[k]) delete query[k]
  router.replace({ query })
}
const q = (k) => computed({ get: () => String(route.query[k] ?? AWAL[k]), set: (v) => atur({ [k]: v }) })
const tab = q('tab'), prioritas = q('prioritas'), status = q('status'), lapisan = q('lapisan'), cari = q('q')

const cocok = (...teks) => { const c = cari.value.trim().toLowerCase(); return !c || teks.some((t) => String(t ?? '').toLowerCase().includes(c)) }
const semuaPerlu = computed(() => data.value?.perlu || [])
const terbuka = computed(() => semuaPerlu.value.filter((p) => p.status !== 'selesai'))
const perlu = computed(() => semuaPerlu.value
  .filter((p) => (status.value === 'semua' || (status.value === 'aktif' ? p.status !== 'selesai' : p.status === status.value)) &&
    (prioritas.value === 'semua' || p.prioritas === prioritas.value) && cocok(p.judul, p.alasan, p.langkah, p.butuh)))
// Kelompok per status (urutan STATUS), isi urut prioritas.
const kelompokPerlu = computed(() => Object.keys(STATUS)
  .map((s) => ({ s, isi: perlu.value.filter((p) => p.status === s).sort((a, b) => (URUT[a.prioritas] ?? 3) - (URUT[b.prioritas] ?? 3)) }))
  .filter((k) => k.isi.length))
const sudah = computed(() => (data.value?.sudah || []).filter((s) => (lapisan.value === 'semua' || s.lapisan === lapisan.value) && cocok(s.judul, s.detail, s.bukti)))
// Kelompok per tanggal, terbaru di atas.
const kelompokSudah = computed(() => [...new Set(sudah.value.map((s) => s.tanggal))].sort().reverse()
  .map((t) => ({ t, isi: sudah.value.filter((s) => s.tanggal === t) })))
const bot = computed(() => (data.value?.bot || []).filter((b) => cocok(b.nama, b.grup, b.peran, b.aturan, b.model)))

const hitungPerlu = (k, v) => terbuka.value.filter((p) => p[k] === v).length
const botRoot = computed(() => (data.value?.bot || []).filter((b) => b.sebagai === 'root').length)
const adaSaring = computed(() => cari.value || prioritas.value !== 'semua' || status.value !== 'aktif' || lapisan.value !== 'semua')
const reset = () => atur({ prioritas: '', status: '', lapisan: '', q: '' })

const TAB = computed(() => [
  { nilai: 'perlu', label: 'Perlu dilakukan', n: terbuka.value.length },
  { nilai: 'sudah', label: 'Sudah dilakukan', n: data.value?.sudah?.length ?? 0 },
  { nilai: 'bot', label: 'Bot pembaca chat', n: data.value?.bot?.length ?? 0 },
])
const SARING_STATUS = [['aktif', 'Belum selesai'], ['belum', 'Belum'], ['menunggu', 'Menunggu'], ['selesai', 'Selesai'], ['semua', 'Semua']]
const SARING_PRIORITAS = [['semua', 'Semua'], ['tinggi', 'Tinggi'], ['sedang', 'Sedang'], ['rendah', 'Rendah']]

const BULAN = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des']
const tgl = (t) => `${Number(t.slice(8))} ${BULAN[Number(t.slice(5, 7)) - 1]} ${t.slice(0, 4)}`
// `kode` di teks JSON → <code>; teks di-escape dulu (isi ditulis sesi Claude, tetap diperlakukan sebagai teks)
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
const kode = (s) => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>')
const butuh = (b) => b && b !== '-' ? b : ''
</script>

<template>
  <div class="halaman">
    <header class="kepala-halaman">
      <div>
        <h1>Report Bot Security</h1>
        <p class="redup">Analisa keamanan bot yang membaca dan membalas chat WhatsApp klien: pengaman yang sudah dipasang dan yang masih perlu dilakukan.</p>
      </div>
      <button type="button" class="tombol garis kecil" @click="muatUlang"><Ikon nama="ulang" :ukuran="16" /> Muat ulang</button>
    </header>

    <p v-if="memuat" class="redup">Memuat…</p>
    <p v-else-if="galat && !data" class="pesan-status bahaya">Gagal memuat: {{ galat.message }}</p>

    <template v-else-if="data">
      <section class="kartu status" :class="LEVEL[data.status.level]" aria-labelledby="judul-status">
        <div class="kartu-judul">
          <h2 id="judul-status"><Ikon nama="perisai" :ukuran="18" /> {{ data.status.judul }}</h2>
          <span class="pil" :class="LEVEL[data.status.level]">{{ data.status.level === 'aman' ? 'Aman' : data.status.level === 'bahaya' ? 'Bahaya' : 'Waspada' }}</span>
        </div>
        <p>{{ data.status.ringkasan }}</p>
        <p class="redup kecil">Cakupan: {{ data.cakupan }} · Diperbarui {{ tanggalWaktu(data.diperbarui) }}</p>
      </section>

      <div class="ringkas">
        <button type="button" class="kartu angka" @click="atur({ tab: 'perlu', status: 'aktif', prioritas: 'tinggi' })">
          <span class="redup">Belum selesai · prioritas tinggi</span><b class="bahaya">{{ hitungPerlu('prioritas', 'tinggi') }}</b>
        </button>
        <button type="button" class="kartu angka" @click="atur({ tab: 'perlu', status: 'menunggu', prioritas: 'semua' })">
          <span class="redup">Menunggu restart / pemilik</span><b class="waspada">{{ hitungPerlu('status', 'menunggu') }}</b>
        </button>
        <button type="button" class="kartu angka" @click="atur({ tab: 'sudah' })">
          <span class="redup">Pengaman terpasang</span><b class="baik">{{ data.sudah.length }}</b>
        </button>
        <button type="button" class="kartu angka" @click="atur({ tab: 'bot' })">
          <span class="redup">Bot pembaca chat berjalan root</span><b :class="botRoot ? 'bahaya' : 'baik'">{{ botRoot }} <small>/ {{ data.bot.length }}</small></b>
        </button>
      </div>

      <section class="kartu isi">
        <div class="tab tab-utama" role="tablist" aria-label="Bagian laporan">
          <button v-for="t in TAB" :id="`tab-${t.nilai}`" :key="t.nilai" type="button" role="tab" :aria-selected="tab === t.nilai" :aria-controls="`panel-${t.nilai}`"
            :class="{ aktif: tab === t.nilai }" @click="tab = t.nilai">
            {{ t.label }} <span class="hitung">{{ t.n }}</span>
          </button>
        </div>

        <div class="alat">
          <input v-model="cari" class="cari" type="search" placeholder="Cari judul, langkah, bot…" aria-label="Cari di laporan" autocomplete="off">
          <template v-if="tab === 'perlu'">
            <label class="grup-saring"><span class="label">Status</span>
              <select v-model="status"><option v-for="[v, l] in SARING_STATUS" :key="v" :value="v">{{ l }}</option></select>
            </label>
            <label class="grup-saring"><span class="label">Prioritas</span>
              <select v-model="prioritas"><option v-for="[v, l] in SARING_PRIORITAS" :key="v" :value="v">{{ l }}</option></select>
            </label>
          </template>
          <div v-else-if="tab === 'sudah'" class="grup-saring"><span class="label">Lapisan</span>
            <div class="tab" role="group" aria-label="Saring lapisan">
              <button v-for="v in ['semua', 'Cegah', 'Batasi']" :key="v" type="button" :aria-pressed="lapisan === v" :class="{ aktif: lapisan === v }" @click="lapisan = v">{{ v === 'semua' ? 'Semua' : v }}</button>
            </div>
          </div>
          <button v-if="adaSaring" type="button" class="tombol garis kecil" @click="reset">Hapus saringan</button>
        </div>

        <!-- Perlu dilakukan: dikelompokkan per status -->
        <div v-if="tab === 'perlu'" id="panel-perlu" role="tabpanel" aria-labelledby="tab-perlu">
          <p v-if="!kelompokPerlu.length" class="redup kosong">Tidak ada poin yang cocok dengan saringan.</p>
          <section v-for="k in kelompokPerlu" :key="k.s" class="kelompok">
            <h3><span class="titik" :class="STATUS[k.s][0]" aria-hidden="true" />{{ STATUS[k.s][1] }} <span class="redup">{{ k.isi.length }}</span></h3>
            <details v-for="p in k.isi" :key="p.judul" class="butir">
              <summary>
                <span class="pil" :class="RISIKO[p.prioritas]?.[0]">{{ RISIKO[p.prioritas]?.[1] }}</span>
                <span class="teks-ringkas"><b>{{ p.judul }}</b><span class="redup potong">{{ p.alasan }}</span></span>
                <span v-if="butuh(p.butuh)" class="lencana" :title="`Butuh: ${p.butuh}`">{{ p.butuh }}</span>
              </summary>
              <dl>
                <dt>Kenapa</dt><dd>{{ p.alasan }}</dd>
                <dt>Langkah</dt><dd v-html="kode(p.langkah)" />
                <template v-if="butuh(p.butuh)"><dt>Butuh</dt><dd>{{ p.butuh }}</dd></template>
              </dl>
            </details>
          </section>
        </div>

        <!-- Sudah dilakukan: dikelompokkan per tanggal -->
        <div v-else-if="tab === 'sudah'" id="panel-sudah" role="tabpanel" aria-labelledby="tab-sudah">
          <p class="redup kecil">Cegah = bot tidak terbujuk · Batasi = dampak bila bot terbujuk</p>
          <p v-if="!kelompokSudah.length" class="redup kosong">Tidak ada pengaman yang cocok dengan saringan.</p>
          <section v-for="k in kelompokSudah" :key="k.t" class="kelompok">
            <h3>{{ tgl(k.t) }} <span class="redup">{{ k.isi.length }}</span></h3>
            <details v-for="s in k.isi" :key="s.judul" class="butir">
              <summary>
                <span class="lencana" :class="s.lapisan === 'Cegah' ? 'baik' : 'biru'">{{ s.lapisan }}</span>
                <span class="teks-ringkas"><b>{{ s.judul }}</b><span class="redup potong">{{ s.detail }}</span></span>
              </summary>
              <dl>
                <dt>Detail</dt><dd v-html="kode(s.detail)" />
                <template v-if="s.bukti"><dt>Bukti</dt><dd v-html="kode(s.bukti)" /></template>
              </dl>
            </details>
          </section>
        </div>

        <!-- Bot pembaca chat -->
        <div v-else id="panel-bot" role="tabpanel" aria-labelledby="tab-bot">
          <p v-if="!bot.length" class="redup kosong">Tidak ada bot yang cocok.</p>
          <div v-else class="tabel-wadah">
            <table class="tabel">
              <thead><tr><th>Bot</th><th>Grup</th><th>Berjalan sebagai</th><th>Aturan alat</th><th>Risiko</th></tr></thead>
              <tbody>
                <tr v-for="b in bot" :key="b.id">
                  <td><b>{{ b.nama }}</b><span class="kecil">{{ b.peran }} · {{ b.model }}</span></td>
                  <td>{{ b.grup }}</td>
                  <td><span class="lencana" :class="b.sebagai === 'root' ? 'bahaya' : 'baik'">{{ b.sebagai === 'root' ? 'root' : 'non-root' }}</span></td>
                  <td>{{ b.aturan }}</td>
                  <td><span class="pil" :class="RISIKO[b.risiko]?.[0]">{{ RISIKO[b.risiko]?.[1] }}</span></td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.halaman { display: grid; gap: 16px; }
.status { border-left: 4px solid var(--waspada); }
.status.baik { border-left-color: var(--baik); }
.status.bahaya { border-left-color: var(--bahaya); }
.status h2 { display: inline-flex; align-items: center; gap: 8px; }
.status p { margin: 0 0 8px; line-height: 1.6; }
.ringkas { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.kartu.angka { display: grid; gap: 6px; text-align: left; font: inherit; color: inherit; cursor: pointer; }
.kartu.angka:hover { border-color: var(--aksen-terang); }
.kartu.angka:focus-visible { outline: none; box-shadow: 0 0 0 3px var(--aksen-lembut); }
.kartu.angka b { font-size: 24px; }
.kartu.angka small { font-size: 14px; color: var(--teks-3); font-weight: 600; }
b.baik { color: var(--baik); }
b.waspada { color: var(--waspada); }
b.bahaya { color: var(--bahaya); }

.isi { display: grid; gap: 14px; }
.tab { display: flex; flex-wrap: wrap; gap: 4px; padding: 3px; border-radius: 10px; background: var(--kartu-2); }
.tab button { border: 0; background: transparent; color: var(--teks-2); font: inherit; font-size: 13px; font-weight: 600; padding: 6px 12px; border-radius: 8px; cursor: pointer; }
.tab button.aktif { background: var(--aksen); color: #fff; }
.tab button:focus-visible { outline: none; box-shadow: 0 0 0 3px var(--aksen-lembut); }
.tab .hitung { opacity: .7; margin-left: 2px; }
.tab-utama { justify-self: start; }
.tab-utama button { padding: 8px 18px; font-size: 14px; }
.alat { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 16px; }
.alat .cari { width: min(280px, 100%); }
.grup-saring { display: flex; align-items: center; gap: 8px; }
.grup-saring .label { font-size: 12px; font-weight: 600; color: var(--teks-3); }
.grup-saring select { width: auto; min-width: 150px; }

.kelompok { display: grid; gap: 6px; margin-top: 6px; }
.kelompok + .kelompok { margin-top: 14px; }
.kelompok h3 { display: flex; align-items: center; gap: 8px; margin: 0 0 2px; font-size: 13px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; color: var(--teks-2); }
.titik { width: 8px; height: 8px; border-radius: 50%; background: var(--teks-3); }
.titik.baik { background: var(--baik); }
.titik.waspada { background: var(--waspada); }
.titik.bahaya { background: var(--bahaya); }
.butir { border: 1px solid var(--garis); border-radius: 10px; background: var(--kartu); }
.butir[open] { border-color: var(--aksen-terang); }
.butir summary { display: flex; align-items: center; gap: 10px; padding: 10px 12px; cursor: pointer; list-style: none; }
.butir summary::-webkit-details-marker { display: none; }
.butir summary::after { content: "▸"; margin-left: auto; padding-left: 6px; color: var(--teks-3); transition: transform .15s; }
.butir[open] summary::after { transform: rotate(90deg); }
.butir summary:focus-visible { outline: none; box-shadow: 0 0 0 3px var(--aksen-lembut); border-radius: 10px; }
.teks-ringkas { display: grid; gap: 2px; min-width: 0; flex: 1; }
.potong { font-size: 12.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.butir[open] .potong { display: none; }
.butir summary .lencana { flex-shrink: 0; max-width: 220px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
dl { display: grid; grid-template-columns: 90px 1fr; gap: 8px 12px; margin: 0; padding: 4px 12px 12px; }
dt { font-size: 12px; font-weight: 600; color: var(--teks-3); padding-top: 2px; }
dd { margin: 0; line-height: 1.55; color: var(--teks-2); overflow-wrap: anywhere; }
dd :deep(code) { font-size: 12.5px; padding: 1px 5px; border-radius: 5px; background: var(--kartu-2); }
.kosong { padding: 12px 0; }
.kecil { font-size: 12px; }
.pil.abu { color: var(--teks-3); background: var(--sorot); }
.lencana { font-size: 11.5px; font-weight: 600; padding: 2px 8px; border-radius: 6px; color: var(--teks-2); background: var(--sorot); }
.lencana.baik { color: var(--baik); background: color-mix(in srgb, var(--baik) 14%, transparent); }
.lencana.biru { color: var(--aksen-terang); background: color-mix(in srgb, var(--aksen-terang) 14%, transparent); }
.lencana.waspada { color: var(--waspada); background: color-mix(in srgb, var(--waspada) 14%, transparent); }
.lencana.bahaya { color: var(--bahaya); background: color-mix(in srgb, var(--bahaya) 14%, transparent); }
@media (max-width: 900px) { .ringkas { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 600px) {
  dl { grid-template-columns: 1fr; gap: 2px; }
  dd { margin-bottom: 8px; }
  .butir summary .lencana { display: none; }
  .tab-utama { justify-self: stretch; flex-wrap: nowrap; overflow-x: auto; }
  .tab-utama button { padding: 8px 12px; white-space: nowrap; }
  .alat .cari { width: 100%; }
}
</style>
