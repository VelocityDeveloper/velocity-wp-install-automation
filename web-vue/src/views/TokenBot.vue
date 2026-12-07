<script setup>
// Token bot.velocity.ai.id (velocity-bot): total, grafik per jam/hari, rincian per akun, agent, grup, harness.
// Data: GET /api/ai/token-bot?rentang=&divisi=&akun=&grup= (scripts/token_bot.py, dari riwayat giliran velocity-bot).
import { computed, ref, watch } from 'vue'
import { pakaiPolling, angka } from '../api.js'
import { tabUrl } from '../laravel.js'
import Info from '../components/Info.vue'
import GrafikBatangTumpuk from '../components/GrafikBatangTumpuk.vue'

const RENTANG = [['hari', 'Hari ini'], ['minggu', 'Mingguan'], ['bulan', 'Bulanan']]
const KET_RENTANG = { hari: 'hari ini', minggu: '7 hari terakhir', bulan: '30 hari terakhir' }
const rentang = tabUrl('rentang', 'minggu', { boleh: RENTANG.map(([k]) => k) })
// Filter halaman (disaring di server: ringkasan, grafik, dan semua tab ikut)
const fDivisi = tabUrl('divisi', '')
const fAkun = tabUrl('akun', '')
const fGrup = tabUrl('grup', '')  // '-' = chat langsung (bukan dari grup)
const url = computed(() => '/api/ai/token-bot?' + new URLSearchParams({ rentang: rentang.value, divisi: fDivisi.value, akun: fAkun.value, grup: fGrup.value }))
const { data, galat, muatUlang } = pakaiPolling(() => url.value, 60000)
// pakaiPolling tidak memantau URL: filter/rentang berganti → muat langsung, tampilkan animasi sampai jawaban terbaru tiba
const memperbarui = ref(false)
let nomorMuat = 0
watch(url, async () => {
  const nomor = ++nomorMuat
  memperbarui.value = true
  await muatUlang()
  if (nomor === nomorMuat) memperbarui.value = false
})

const ringkasAngka = new Intl.NumberFormat('id-ID', { notation: 'compact', maximumFractionDigits: 1 })
const pendek = (n) => ringkasAngka.format(n || 0)
const BULAN = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des']
const HARI = ['Minggu', 'Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu']
// Label batang: "09:00" (hari ini) atau tanggal YYYY-MM-DD (mingguan/bulanan)
const formatTanggal = (tgl, panjang) => {
  if (!/^\d{4}-/.test(tgl)) return tgl
  const d = new Date(tgl + 'T00:00:00Z')
  return `${panjang ? HARI[d.getUTCDay()] + ', ' : ''}${d.getUTCDate()} ${BULAN[d.getUTCMonth()]}`
}
const waktu = (ms) => (ms ? new Date(ms).toLocaleString('id-ID', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '–')
const durasi = (ms) => {
  const m = Math.round((ms || 0) / 60000)
  return m < 60 ? `${m} mnt` : `${(m / 60).toLocaleString('id-ID', { maximumFractionDigits: 1 })} jam`
}

const SERI = [
  { kunci: 'cache_baca', label: 'Cache baca', warna: 'var(--seri-1)' },
  { kunci: 'cache_tulis', label: 'Cache tulis', warna: 'var(--seri-2)' },
  { kunci: 'output', label: 'Output', warna: 'var(--seri-3)' },
  { kunci: 'input', label: 'Input', warna: 'var(--seri-4)' },
]
const stat = computed(() => {
  const t = data.value?.total
  if (!t) return []
  return [
    ['Total token', pendek(t.total), angka(t.total)], ['Giliran', angka(t.giliran)], ['Galat', angka(t.galat)], ['Waktu kerja', durasi(t.durasi_ms)],
  ]
})

const TAB = [
  { kunci: 'agent', label: 'Per agent', kolom: 'Agent' },
  { kunci: 'akun', label: 'Per akun', kolom: 'Akun' },
  { kunci: 'divisi', label: 'Per divisi', kolom: 'Divisi member' },
  { kunci: 'grup', label: 'Per grup', kolom: 'Grup' },
  { kunci: 'harness', label: 'Per harness', kolom: 'Harness' },
]
const tab = tabUrl('tab', 'agent', { boleh: TAB.map((t) => t.kunci) })
const tabAktif = computed(() => TAB.find((t) => t.kunci === tab.value))
const KOLOM = [['total', 'Total'], ['giliran', 'Giliran'], ['galat', 'Galat']]
const opsiAkunSemua = computed(() => data.value?.opsi?.akun || [])  // [divisi, akun], dari data rentang tanpa filter
const opsiDivisi = computed(() => [...new Set(opsiAkunSemua.value.map(([d]) => d))].sort())
const opsiAkun = computed(() => opsiAkunSemua.value.filter(([d]) => !fDivisi.value || d === fDivisi.value).map(([, a]) => a).sort())
const opsiGrup = computed(() => data.value?.opsi?.grup || [])
const adaFilter = computed(() => !!(fDivisi.value || fAkun.value || fGrup.value))
const gantiDivisi = (v) => { fDivisi.value = v; if (v && fAkun.value && !opsiAkunSemua.value.some(([d, a]) => d === v && a === fAkun.value)) fAkun.value = '' }
const resetFilter = () => { fDivisi.value = ''; fAkun.value = ''; fGrup.value = '' }
const baris = computed(() => data.value?.[tab.value] || [])
const KOSONG = { agent: 'Belum ada agent yang menyelesaikan giliran di rentang ini.', akun: 'Belum ada pemakaian di rentang ini.', divisi: 'Belum ada pemakaian di rentang ini.', grup: 'Belum ada giliran dari percakapan grup di rentang ini.', harness: 'Belum ada pemakaian di rentang ini.' }
const keterangan = (x) => ({
  agent: `${x.pemilik} · ${x.harness}${x.model ? ' · ' + x.model : ''}`,
  akun: `${namaDivisi(x.divisi)} · ${x.agent} agent`,
  divisi: `${x.akun} akun · ${x.agent} agent`,
  grup: `${x.pemilik} · ${x.anggota} anggota`,
  harness: '',
})[tab.value]
// Divisi member dari akun velocity-bot (huruf kecil): singkatan pendek kapital (pm → PM), lainnya huruf depan kapital
const namaDivisi = (d) => (!d || d.startsWith('(') ? d : d.length <= 3 ? d.toUpperCase() : d[0].toUpperCase() + d.slice(1))
// Porsi dari total yang sedang tampil (sudah tersaring filter)
const porsi = (x) => (data.value?.total.total ? Math.round((x.total / data.value.total.total) * 100) : 0)
</script>

<template>
  <div class="halaman">
    <header class="kepala-halaman">
      <div>
        <h1 class="judul-info">Token bot-velocity
          <Info label="Tentang halaman ini"><p>Token yang dipakai agent di bot.velocity.ai.id, dari setiap giliran agent yang selesai (chat langsung, tugas ketua, jadwal, dan grup).</p><p>Cache baca = konteks percakapan yang dipakai ulang, jauh lebih murah dari input biasa. Biaya tidak ditampilkan: angka biaya Claude di riwayat bot terhitung kumulatif per sesi, bukan per giliran.</p></Info>
        </h1>
        <p class="redup">Pemakaian token semua agent dan grup di bot.velocity.ai.id, {{ KET_RENTANG[rentang] }}.</p>
      </div>
      <div class="segmen" role="radiogroup" aria-label="Rentang waktu">
        <button v-for="[k, l] in RENTANG" :key="k" type="button" role="radio" :aria-checked="rentang === k" :class="{ aktif: rentang === k }" @click="rentang = k">{{ l }}</button>
      </div>
    </header>

    <div v-if="galat && !data" class="kartu galat" role="alert">
      Gagal memuat data token bot: {{ galat }} <button type="button" class="tombol kecil garis" @click="muatUlang">Coba lagi</button>
    </div>
    <p v-else-if="!data" class="kartu redup memuat-awal" role="status"><span class="putar" aria-hidden="true"></span>Memuat data token…</p>
    <template v-else>
      <div class="saring" role="group" aria-label="Filter pemakaian">
        <select :value="fDivisi" aria-label="Saring divisi" @change="gantiDivisi($event.target.value)">
          <option value="">Semua divisi</option><option v-for="d in opsiDivisi" :key="d" :value="d">{{ namaDivisi(d) }}</option>
        </select>
        <select v-model="fAkun" aria-label="Saring user">
          <option value="">Semua user</option><option v-for="a in opsiAkun" :key="a" :value="a">{{ a }}</option>
        </select>
        <select v-model="fGrup" aria-label="Saring grup">
          <option value="">Semua grup &amp; chat</option><option value="-">Chat langsung (tanpa grup)</option>
          <option v-for="[id, nama] in opsiGrup" :key="id" :value="id">{{ nama }}</option>
        </select>
        <button v-if="adaFilter" type="button" class="tombol kecil garis" @click="resetFilter">Reset</button>
        <span v-if="memperbarui" class="status-muat" role="status"><span class="putar" aria-hidden="true"></span>Memuat…</span>
      </div>
      <div class="bilah-muat" :class="{ jalan: memperbarui }" aria-hidden="true"><i></i></div>
      <section class="ringkas" :class="{ redupkan: memperbarui }" :aria-busy="memperbarui" aria-label="Ringkasan">
        <div v-for="[l, n, penuh] in stat" :key="l" class="kartu angka" :title="penuh || null"><span class="redup">{{ l }}</span><b>{{ n }}</b></div>
      </section>
      <p v-if="data.total.tanpa_token" class="redup catatan" :class="{ redupkan: memperbarui }">
        {{ angka(data.total.tanpa_token) }} dari {{ angka(data.total.giliran) }} giliran belum tercatat tokennya
        (pencatatan token aktif sejak {{ waktu(data.token_sejak) }}); giliran itu hanya dihitung di Giliran.
      </p>

      <section class="kartu" :class="{ redupkan: memperbarui }" :aria-busy="memperbarui" aria-labelledby="judul-grafik">
        <div class="kartu-judul"><h2 id="judul-grafik">{{ rentang === 'hari' ? 'Token per jam' : 'Token per hari' }}</h2></div>
        <p v-if="!data.total.total" class="redup">Belum ada token tercatat di rentang ini.</p>
        <template v-else>
          <GrafikBatangTumpuk :judul="rentang === 'hari' ? 'Token per jam menurut jenis' : 'Token per hari menurut jenis'" :hari="data.seri" :seri="SERI"
            :format="pendek" :format-tanggal="formatTanggal" :satuan-batang="rentang === 'hari' ? 'jam' : 'hari'" />
          <ul class="legenda" aria-label="Keterangan warna">
            <li v-for="s in SERI" :key="s.kunci"><span class="titik" :style="{ background: s.warna }" aria-hidden="true"></span>{{ s.label }} <b>{{ pendek(data.total[s.kunci]) }}</b></li>
          </ul>
        </template>
      </section>

      <section class="kartu" :class="{ redupkan: memperbarui }" :aria-busy="memperbarui" aria-label="Rincian pemakaian">
        <div class="tab" role="tablist" aria-label="Rincian pemakaian">
          <button v-for="t in TAB" :id="`tab-${t.kunci}`" :key="t.kunci" type="button" role="tab" :aria-selected="tab === t.kunci" :aria-controls="`panel-${t.kunci}`" :class="{ aktif: tab === t.kunci }" @click="tab = t.kunci">
            {{ t.label }} <span class="jumlah">{{ (data[t.kunci] || []).length }}</span>
          </button>
        </div>
        <div :id="`panel-${tab}`" role="tabpanel" :aria-labelledby="`tab-${tab}`">
          <p v-if="!baris.length" class="redup kosong">{{ adaFilter ? 'Tidak ada pemakaian yang cocok dengan filter.' : KOSONG[tab] }}</p>
          <div v-else class="tabel-wadah">
            <table class="tabel">
              <thead>
                <tr><th>{{ tabAktif.kolom }}</th><th v-for="[k, l] in KOLOM" :key="k" class="kanan">{{ l }}</th><th class="kanan">Porsi</th><th class="kanan">Terakhir</th></tr>
              </thead>
              <tbody>
                <tr v-for="x in baris" :key="x.id">
                  <td><b>{{ x.nama || (tab === 'divisi' ? namaDivisi(x.id) : x.id) }}</b><span v-if="tab === 'agent' && x.tugas" class="tugas-bot">{{ x.tugas }}</span><span v-if="keterangan(x)" class="kecil">{{ keterangan(x) }}</span></td>
                  <td v-for="[k] in KOLOM" :key="k" class="kanan" :title="k === 'total' ? angka(x.total) : null">{{ k === 'total' ? pendek(x.total) : angka(x[k]) }}</td>
                  <td class="kanan">{{ porsi(x) }}%</td>
                  <td class="kanan redup">{{ waktu(x.terakhir) }}</td>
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
.tugas-bot { display: block; max-width: 640px; margin-top: 2px; color: var(--teks-2); font-size: 12.5px; white-space: normal; line-height: 1.45; }
.halaman { display: grid; grid-template-columns: minmax(0, 1fr); gap: 18px; min-width: 0; }
.ringkas { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; }
.angka { display: grid; gap: 2px; padding: 14px 18px; }
.angka b { font-size: 26px; font-weight: 700; font-variant-numeric: tabular-nums; }
.judul-info { display: inline-flex; align-items: center; gap: 6px; }
.catatan { margin: -6px 0 0; }
.galat { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; color: var(--bahaya, inherit); }
.segmen { display: inline-flex; padding: 3px; border: 1px solid var(--garis); border-radius: var(--radius-kecil); background: var(--panel); }
.segmen button { border: 0; background: transparent; color: var(--teks-2); padding: 7px 14px; border-radius: 8px; font: inherit; font-size: 13px; font-weight: 600; cursor: pointer; }
.segmen button.aktif { background: var(--aksen); color: #fff; }
.segmen button:focus-visible, .tab button:focus-visible { outline: 2px solid var(--aksen-terang); outline-offset: 1px; }
.tab { display: flex; flex-wrap: wrap; gap: 4px; padding: 3px; border-radius: 10px; background: var(--kartu-2); margin-bottom: 14px; justify-self: start; }
.tab button { border: 0; background: transparent; color: var(--teks-2); font: inherit; font-size: 13px; font-weight: 600; padding: 7px 14px; border-radius: 8px; cursor: pointer; }
.tab button.aktif { background: var(--aksen); color: #fff; }
.jumlah { opacity: .75; font-weight: 500; margin-left: 2px; }
.legenda { list-style: none; display: flex; flex-wrap: wrap; gap: 6px 18px; margin: 12px 0 0; padding: 0; font-size: 13px; color: var(--teks-2); }
.legenda li { display: flex; align-items: center; gap: 6px; }
.legenda b { color: var(--teks); font-variant-numeric: tabular-nums; }
.titik { width: 10px; height: 10px; border-radius: 3px; }
.kanan { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.kosong { margin: 6px 0; }
.saring { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.status-muat, .memuat-awal { display: inline-flex; align-items: center; gap: 8px; }
.status-muat { color: var(--aksen-terang); font-size: 13px; font-weight: 600; }
.putar { width: 14px; height: 14px; border: 2px solid currentColor; border-right-color: transparent; border-radius: 50%; animation: putar .7s linear infinite; flex: none; }
.memuat-awal .putar { color: var(--aksen-terang); }
.bilah-muat { height: 3px; margin: -10px 0 -8px; border-radius: 2px; overflow: hidden; opacity: 0; transition: opacity .2s; }
.bilah-muat.jalan { opacity: 1; background: var(--kartu-2); }
.bilah-muat i { display: block; width: 35%; height: 100%; border-radius: 2px; background: var(--aksen); }
.bilah-muat.jalan i { animation: sapu 1.1s ease-in-out infinite; }
.redupkan { opacity: .5; transition: opacity .2s; pointer-events: none; animation: denyut 1.4s ease-in-out infinite; }
@keyframes putar { to { transform: rotate(360deg); } }
@keyframes sapu { from { transform: translateX(-100%); } to { transform: translateX(290%); } }
@keyframes denyut { 50% { opacity: .35; } }
@media (prefers-reduced-motion: reduce) { .putar, .bilah-muat.jalan i, .redupkan { animation: none; } }
.saring select { width: auto; min-width: 150px; max-width: 100%; }
@media (max-width: 900px) { .ringkas { grid-template-columns: repeat(2, 1fr); } }
@media (max-width: 600px) { .segmen button { padding: 11px 14px; } .tab button { padding: 11px 14px; } }
</style>
