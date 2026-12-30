<script setup>
// OOM (sub-menu VelocityGuard): akun yang worker PHP-nya dimatikan kernel karena RAM akun mentok batas (MemoryMax),
// dibandingkan antar server hosting. Sumber = /api/servers/firewall/oom?server=semua (agen firewall aksi `oom`
// membaca /var/lib/velocity/oom-tawar-upgrade.tsv tulisan velocity-opcache-oom-jaga tiap menit + aturan server).
import { ref, computed, watch } from 'vue'
import Ikon from '../components/Ikon.vue'
import { pakaiPolling, waktuLalu, tanggalWaktu, angka } from '../api.js'

const hari = ref(1)
const oom = pakaiPolling(() => `/api/servers/firewall/oom?server=semua&hari=${hari.value}`, 300000)
watch(hari, () => { oom.data.value = null; oom.galat.value = null; oom.memuat.value = true; oom.muatUlang() })

// Hanya server yang punya catatan penjaga OOM (server hosting); PC kantor/VPS dilewati
const servers = computed(() => (oom.data.value?.servers || []).filter((s) => s.ok && s.ada).sort((a, b) => a.name.localeCompare(b.name)))
const gagal = computed(() => (oom.data.value?.servers || []).filter((s) => !s.ok && s.error !== 'hanya_csf'))

const cari = ref('')
const cocok = (a) => { const k = cari.value.trim().toLowerCase(); return !k || a.akun.includes(k) || (a.domain || '').includes(k) }
const php = (svc) => (svc.match(/fpm(\d)(\d)/) || []).slice(1).join('.') || '?'
const batas = ref(20)
watch([hari, cari], () => { batas.value = 20 })

const tMulai = (s) => (s.mulai ? new Date(s.mulai.replace(' ', 'T')).getTime() / 1000 : null)
const sekarang = () => Date.now() / 1000
// Hari yang benar-benar tercatat dalam rentang: penjaga OOM bisa baru dipasang (shiro 5 Des) → rata per hari adil
const hariTercatat = (s) => (tMulai(s) ? Math.max(1 / 24, Math.min(hari.value, (sekarang() - tMulai(s)) / 86400)) : hari.value)
function ringkas(s) {
  const a = s.akun || []
  const n = a.reduce((t, x) => t + x.n, 0)
  return { n, akun: a.length, menit: a.reduce((t, x) => t + x.menit, 0), perHari: n / hariTercatat(s),
    jam: a.reduce((t, x) => t + (x.n_jam || 0), 0), akunJam: a.filter((x) => x.n_jam).length }
}
const fmtTgl = (d) => new Date(d + 'T00:00:00').toLocaleDateString('id-ID', { weekday: 'short', day: 'numeric', month: 'short' })
const fmtMulai = (s) => (tMulai(s) ? tanggalWaktu(tMulai(s)) : '—')

// ---- Grafik tren per server: 24 jam = per jam, 7/14 hari = per hari; mulai dari awal catatan bila lebih baru ----
function ember(s) {
  const awal = tMulai(s) ?? 0
  if (hari.value === 1) {
    const peta = Object.fromEntries(s.jam || [])
    const akhir = Math.floor(sekarang() / 3600) * 3600
    return Array.from({ length: 24 }, (_, i) => akhir - (23 - i) * 3600).filter((t) => t + 3600 > awal)
      .map((t) => ({ k: t, n: peta[t] || 0, label: new Date(t * 1000).toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit' }), judul: tanggalWaktu(t) }))
  }
  const peta = Object.fromEntries(s.harian || [])
  const hariIni = new Date(); hariIni.setHours(0, 0, 0, 0)
  return Array.from({ length: hari.value }, (_, i) => new Date(hariIni.getTime() - (hari.value - 1 - i) * 86400000))
    .filter((d) => d.getTime() / 1000 + 86400 > awal)
    .map((d) => { const k = d.toLocaleDateString('sv-SE'); return { k, n: peta[k] || 0, label: fmtTgl(k), judul: fmtTgl(k) } })
}
const W = 480, H = 110, ATAS = 14, BAWAH = 18
function grafik(s) {
  const e = ember(s)
  const maks = Math.max(1, ...e.map((x) => x.n))
  const lebar = W / Math.max(e.length, 1)
  const bw = Math.max(2, lebar - 2) // 2px celah antar batang
  const tinggi = H - ATAS - BAWAH
  return { maks, lebar, e: e.map((x, i) => {
    const h = x.n ? Math.max(2, (x.n / maks) * tinggi) : 0
    const x0 = i * lebar + 1, y = H - BAWAH - h, r = Math.min(4, bw / 2, h)
    return { ...x, x0, bw, d: h ? `M${x0},${H - BAWAH}V${y + r}Q${x0},${y} ${x0 + r},${y}H${x0 + bw - r}Q${x0 + bw},${y} ${x0 + bw},${y + r}V${H - BAWAH}Z` : '' }
  }) }
}
const label = (g, i) => i === 0 || i === g.e.length - 1 || (g.e.length > 8 && i === Math.floor(g.e.length / 2))

// ---- Tabel per hari (7/14 hari) ----
const tanggal = computed(() => [...new Set(servers.value.flatMap((s) => (s.harian || []).map(([d]) => d)))].sort().reverse())
const perHari = (s, d) => (s.harian || []).find(([x]) => x === d)?.[1]
const belumCatat = (s, d) => tMulai(s) && new Date(d + 'T23:59:59').getTime() / 1000 < tMulai(s)

// Saran hanya untuk akun yang berulang (≥5 menit kena dalam rentang); tanpa OPcache → nyalakan dulu, sudah → upgrade
const saran = (a) => (a.menit < 5 ? null : a.opcache ? 'Tawarkan upgrade' : 'Nyalakan OPcache')

// ---- Penyebab (perkiraan dari log akses ±30 detik di sekitar OOM, velocity-catat-error-web) ----
const PEMICU = {
  admin: ['Admin', 'merah'], pengunjung: ['Pengunjung', 'merah'], diduga_bot: ['Diduga bot', 'kuning'], bot_bernama: ['Bot bernama', 'kuning'],
  mesin_pencari: ['Mesin pencari', 'biru'], server: ['Server sendiri (wp-cron)', 'biru'], belum_pasti: ['Belum pasti', 'abu'],
  tak_terlihat: ['Tak terlihat di log', 'abu'], gagal_dibaca: ['Log gagal dibaca', 'abu'], belum_dicatat: ['Belum dicatat', 'abu'],
}
const namaPemicu = (k) => PEMICU[k]?.[0] || k
const utama = (a) => a.sebab?.pemicu?.[0]?.[0] || 'belum_dicatat'
const urut = (o) => Object.entries(o || {}).sort((x, y) => y[1] - x[1])
const gagalOrang = (a) => [['admin', 'admin'], ['pengunjung', 'pengunjung']].filter(([k]) => a.sebab?.gagal?.[k]).map(([k, l]) => `${l} gagal ${angka(a.sebab.gagal[k])}×`).join(' · ')
const jamBukti = (b) => [b.awal, b.akhir].filter(Boolean).map((w) => tanggalWaktu(new Date(w).getTime() / 1000)).filter((w, i, l) => l.indexOf(w) === i).join(' – ')
const terbuka = ref(null)
const kunci = (s, a) => `${s.host}/${a.akun}`
const buka = (k) => { terbuka.value = terbuka.value === k ? null : k }
</script>

<template>
  <div class="halaman">
    <header class="kepala-halaman">
      <div>
        <h1>OOM Akun <span class="merek-guard">VelocityGuard</span></h1>
        <p class="redup">Akun yang worker PHP-nya dimatikan kernel karena RAM akun mentok batas. Saat itu terjadi, pengunjung situs bisa mendapat 502/503. RAM server tidak ikut habis — yang mentok hanya jatah akun.</p>
      </div>
    </header>

    <div class="alat">
      <div class="rentang" role="group" aria-label="Rentang waktu">
        <button v-for="h in [1, 7, 14]" :key="h" type="button" :class="{ aktif: hari === h }" :aria-pressed="hari === h" @click="hari = h">{{ h === 1 ? '24 jam' : `${h} hari` }}</button>
      </div>
      <label class="kotak-cari">
        <Ikon nama="cari" :ukuran="16" />
        <input v-model="cari" type="search" placeholder="Cari akun atau domain…" aria-label="Cari akun">
      </label>
    </div>

    <p v-if="oom.galat.value && !oom.data.value" class="pesan-status bahaya">Gagal memuat: {{ oom.galat.value.message }}</p>
    <p v-if="oom.data.value?.error" class="pesan-status bahaya">Gagal memuat: {{ oom.data.value.error }}</p>
    <p v-for="s in gagal" :key="s.host" class="pesan-status bahaya">{{ s.name }}: {{ s.error }}</p>

    <section v-if="!oom.data.value && !oom.galat.value" class="kartu" aria-busy="true">
      <p class="redup" role="status">Membaca catatan OOM &amp; aturan semua server lewat SSH (±10–30 detik)…</p>
      <span v-for="i in 6" :key="i" class="sk sk-baris" />
    </section>

    <template v-else-if="servers.length">
      <!-- Ringkasan + aturan + tren per server, berdampingan -->
      <div class="kolom">
        <section v-for="s in servers" :key="s.host" class="kartu server" :aria-labelledby="'ring-' + s.host">
          <div class="kartu-judul">
            <h2 :id="'ring-' + s.host">{{ s.name }}</h2>
            <span class="redup kecil">dicatat sejak {{ fmtMulai(s) }}</span>
          </div>
          <dl class="angka-utama">
            <div><dt>Worker dimatikan</dt><dd>{{ angka(ringkas(s).n) }}</dd></div>
            <div><dt>Rata per hari</dt><dd>{{ angka(Math.round(ringkas(s).perHari)) }}</dd></div>
            <div><dt>Akun kena</dt><dd>{{ angka(ringkas(s).akun) }}</dd></div>
            <div :class="{ bahaya: ringkas(s).jam }"><dt>1 jam terakhir</dt><dd>{{ angka(ringkas(s).jam) }}<small v-if="ringkas(s).akunJam"> · {{ ringkas(s).akunJam }} akun</small></dd></div>
          </dl>
          <p v-if="hari > 1 && hariTercatat(s) < hari" class="redup kecil">Catatan baru {{ hariTercatat(s).toFixed(1).replace('.', ',') }} dari {{ hari }} hari — bandingkan lewat rata per hari, bukan total.</p>

          <figure class="tren">
            <figcaption class="kecil redup">Worker dimatikan per {{ hari === 1 ? 'jam' : 'hari' }} · puncak {{ angka(grafik(s).maks) }}</figcaption>
            <svg :viewBox="`0 0 ${W} ${H}`" role="img" :aria-label="`Tren OOM ${s.name}, puncak ${grafik(s).maks} worker per ${hari === 1 ? 'jam' : 'hari'}`">
              <line :x1="0" :x2="W" :y1="H - BAWAH" :y2="H - BAWAH" class="dasar" />
              <g v-for="(b, i) in grafik(s).e" :key="b.k">
                <path v-if="b.d" :d="b.d" class="batang" />
                <rect :x="i * grafik(s).lebar" :y="0" :width="grafik(s).lebar" :height="H - BAWAH" class="sasaran"><title>{{ b.judul }}: {{ angka(b.n) }} worker dimatikan</title></rect>
                <text v-if="label(grafik(s), i)" :x="b.x0 + b.bw / 2" :y="H - 4" :text-anchor="i === 0 ? 'start' : i === grafik(s).e.length - 1 ? 'end' : 'middle'" class="sumbu">{{ b.label }}</text>
              </g>
            </svg>
          </figure>

          <h3 class="sub">Aturan</h3>
          <dl class="aturan">
            <div><dt>Batas RAM per akun</dt><dd>{{ s.aturan?.memory_max?.[0]?.[0] || '—' }}</dd></div>
            <div><dt>Worker PHP maks (max_children)</dt><dd>{{ (s.aturan?.max_children || []).map(([v, n]) => `${v}${s.aturan.max_children.length > 1 ? ` (${angka(n)})` : ''}`).join(', ') || '—' }}</dd></div>
            <div><dt>OPcache menyala</dt><dd>{{ angka(s.aturan?.opcache_nyala) }} dari {{ angka(s.aturan?.pool) }} pool <span class="redup">· diatur {{ s.aturan?.opcache_cara }}</span></dd></div>
          </dl>
        </section>
      </div>

      <section v-if="hari > 1" class="kartu">
        <h2 class="judul-kartu">Per hari</h2>
        <div class="tabel-wadah">
          <table class="tabel banding">
            <thead><tr><th scope="col">Tanggal</th><th v-for="s in servers" :key="s.host" scope="col" class="kanan">{{ s.name }}</th></tr></thead>
            <tbody>
              <tr v-for="d in tanggal" :key="d">
                <th scope="row">{{ fmtTgl(d) }}</th>
                <td v-for="s in servers" :key="s.host" class="kanan">
                  <template v-if="perHari(s, d)">{{ angka(perHari(s, d)) }}</template>
                  <span v-else-if="belumCatat(s, d)" class="redup kecil">belum dicatat</span>
                  <template v-else>0</template>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- Daftar akun per server: lebar penuh (7 kolom tak muat berdampingan) -->
      <div class="tumpuk">
        <section v-for="s in servers" :key="s.host" class="kartu" :aria-labelledby="'oom-' + s.host">
          <h2 :id="'oom-' + s.host" class="judul-kartu">Akun {{ s.name }} <span class="redup">· {{ angka(s.akun.filter(cocok).length) }}</span></h2>
          <p v-if="!s.akun.filter(cocok).length" class="redup">Tidak ada akun OOM{{ cari ? ' yang cocok' : '' }}.</p>
          <div v-else class="tabel-wadah">
            <table class="tabel">
              <thead><tr><th scope="col">Akun</th><th scope="col" class="kanan">Worker</th><th scope="col" class="kanan">Menit</th><th scope="col">Terakhir</th><th scope="col">Penyebab</th><th scope="col">PHP · OPcache</th><th scope="col">Saran</th></tr></thead>
              <tbody>
                <template v-for="a in s.akun.filter(cocok).slice(0, batas)" :key="a.akun">
                <tr>
                  <td><b>{{ a.akun }}</b><span class="kecil">{{ a.domain || '—' }}</span></td>
                  <td class="kanan"><b>{{ angka(a.n) }}</b></td>
                  <td class="kanan">{{ angka(a.menit) }}</td>
                  <td class="nowrap">
                    <time :datetime="new Date(a.terakhir * 1000).toISOString()" :title="tanggalWaktu(a.terakhir)">{{ waktuLalu(a.terakhir) }}</time>
                    <span v-if="a.n_jam" class="lencana merah blok-l">masih terjadi</span>
                  </td>
                  <td class="sebab">
                    <span class="lencana" :class="PEMICU[utama(a)]?.[1]">{{ namaPemicu(utama(a)) }}</span>
                    <span v-if="gagalOrang(a)" class="kecil teks-bahaya">{{ gagalOrang(a) }}</span>
                    <button v-if="a.sebab?.bukti" type="button" class="buka" :aria-expanded="terbuka === kunci(s, a)" :aria-label="`Rincian penyebab ${a.akun}`" @click="buka(kunci(s, a))">{{ terbuka === kunci(s, a) ? 'Tutup' : 'Rincian' }}</button>
                  </td>
                  <td class="nowrap">{{ php(a.service) }} · <span :class="a.opcache ? 'teks-baik' : 'redup'">{{ a.opcache ? 'nyala' : 'mati' }}</span><span class="kecil" :title="a.memory_limit ? 'memory_limit pool' : 'memory_limit bawaan php.ini'">limit {{ a.memory_limit || '128M' }}</span></td>
                  <td><span v-if="saran(a)" class="lencana" :class="a.opcache ? 'kuning' : 'biru'">{{ saran(a) }}</span><span v-else class="redup">—</span></td>
                </tr>
                <tr v-if="a.sebab?.bukti && terbuka === kunci(s, a)">
                  <td colspan="7">
                    <dl class="aturan bukti">
                      <div><dt>Pemicu (worker dimatikan)</dt><dd>{{ a.sebab.pemicu.map(([k, n]) => `${namaPemicu(k)} ${angka(n)}`).join(', ') }}</dd></div>
                      <div><dt>Permintaan gagal</dt><dd>{{ urut(a.sebab.gagal).map(([k, n]) => `${namaPemicu(k)} ${angka(n)}`).join(', ') || '—' }}</dd></div>
                      <div><dt>Kejadian terbesar</dt><dd>{{ a.sebab.bukti.situs }} · {{ jamBukti(a.sebab.bukti) }} · {{ angka(a.sebab.bukti.jumlah) }} worker</dd></div>
                      <div><dt>Permintaan saat itu</dt><dd>{{ urut(a.sebab.bukti.minta).map(([k, n]) => `${namaPemicu(k)} ${angka(n)}`).join(', ') }} · {{ angka(a.sebab.bukti.ip_unik) }} IP</dd></div>
                      <div v-for="[k, l] in [['url', 'URL teratas'], ['ip', 'IP teratas'], ['ua', 'Browser/bot teratas']]" :key="k"><dt>{{ l }}</dt><dd><span v-for="[v, n] in a.sebab.bukti[k]" :key="v" class="butir">{{ v }} <span class="redup">({{ angka(n) }})</span></span></dd></div>
                    </dl>
                  </td>
                </tr>
                </template>
              </tbody>
            </table>
          </div>
          <button v-if="s.akun.filter(cocok).length > batas" type="button" class="tombol garis kecil lagi" @click="batas += 100">Tampilkan 100 akun lagi</button>
        </section>
      </div>

      <p class="redup catatan">
        Sumber: catatan penjaga OOM tiap server (dicek tiap menit). <b>Worker</b> = proses PHP yang dimatikan kernel; <b>Menit</b> = berapa menit akun itu kena OOM.
        Batas RAM per akun sama, jadi perbedaan antar server datang dari jumlah worker per akun (max_children) dan OPcache: tanpa OPcache satu worker ±100–140 MB, sehingga 10 worker bisa melewati 1 GB.
        <b>Penyebab</b> = perkiraan dari permintaan terbanyak di log akses ±30 detik di sekitar OOM, dicatat tiap 5 menit sejak 30 Des 2026 10.53. <b>Diduga bot</b> = mengaku browser, dari luar Indonesia atau IP cloud, dan tidak memuat gambar/CSS; <b>Belum pasti</b> = sama, tetapi dari IP Indonesia.
        Saran muncul untuk akun yang kena ≥5 menit: OPcache mati → nyalakan OPcache akun itu; sudah nyala → tawarkan upgrade paket.
      </p>
    </template>
    <p v-else class="redup">Belum ada server dengan catatan OOM.</p>
  </div>
</template>

<style scoped>
.halaman { display: grid; grid-template-columns: minmax(0, 1fr); gap: 18px; max-width: 1200px; }
.halaman > * { min-width: 0; }
.alat { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.rentang { display: flex; gap: 4px; padding: 3px; border-radius: 10px; background: var(--kartu-2); }
.rentang button { border: 0; background: transparent; color: var(--teks-2); font: inherit; font-size: 13px; font-weight: 600; padding: 6px 12px; border-radius: 8px; cursor: pointer; }
.rentang button.aktif { background: var(--aksen); color: #fff; }
.kotak-cari { flex: 1 1 240px; min-width: 0; display: flex; align-items: center; gap: 8px; color: var(--teks-3); }
.kotak-cari input { flex: 1; min-width: 0; }
.kolom { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 440px), 1fr)); gap: 18px; align-items: start; }
.kolom > * { min-width: 0; }
.tumpuk { display: grid; grid-template-columns: minmax(0, 1fr); gap: 18px; }
.server { display: grid; gap: 14px; }
.server .kartu-judul { margin-bottom: 0; }
.kecil { font-size: 12px; }
.angka-utama { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin: 0; }
.angka-utama > div { padding: 10px 12px; border-radius: 10px; background: var(--kartu-2); min-width: 0; }
.angka-utama dt { font-size: 12px; color: var(--teks-3); }
.angka-utama dd { margin: 2px 0 0; font-size: 20px; font-weight: 700; font-variant-numeric: tabular-nums; color: var(--teks-kuat); }
.angka-utama dd small { font-size: 12px; font-weight: 600; color: var(--teks-2); }
.angka-utama .bahaya dd { color: var(--bahaya); }
@media (max-width: 560px) { .angka-utama { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.tren { margin: 0; }
.tren svg { display: block; width: 100%; height: auto; margin-top: 4px; }
.batang { fill: var(--aksen); }
.sasaran { fill: transparent; }
.sasaran:hover { fill: color-mix(in srgb, var(--teks) 6%, transparent); }
.dasar { stroke: var(--garis); stroke-width: 1; }
.sumbu { font-size: 10px; fill: var(--teks-3); }
.sub { font-size: 13px; margin: 0; color: var(--teks-2); }
.aturan { display: grid; gap: 6px; margin: 0; font-size: 13px; }
.aturan > div { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; border-bottom: 1px solid var(--garis); padding-bottom: 6px; }
.aturan > div:last-child { border-bottom: 0; }
.aturan dt { color: var(--teks-2); }
.aturan dd { margin: 0; font-weight: 600; text-align: right; }
.judul-kartu { font-size: 15px; margin: 0 0 10px; }
.banding { max-width: 560px; }
.banding th[scope='row'] { font-weight: 600; color: var(--teks-2); white-space: nowrap; }
.kanan { text-align: right; font-variant-numeric: tabular-nums; }
.nowrap { white-space: nowrap; }
.blok-l { display: table; margin-top: 3px; }
.teks-baik { color: var(--baik); font-weight: 600; }
.sebab { min-width: 150px; }
.sebab .kecil { display: block; margin-top: 3px; }
.teks-bahaya { color: var(--bahaya); font-weight: 600; }
.buka { display: block; margin-top: 3px; padding: 2px 0; border: 0; background: none; color: var(--aksen); font: inherit; font-size: 12px; font-weight: 600; cursor: pointer; }
.bukti { position: sticky; left: 10px; width: min(100%, calc(100vw - 90px)); } /* HP: tetap terlihat walau tabel digeser */
.bukti > div { justify-content: flex-start; gap: 2px 12px; }
.bukti dt { flex: 0 0 170px; }
.bukti dd { flex: 1 1 200px; min-width: 0; text-align: left; overflow-wrap: anywhere; }
.butir { display: block; }
.lagi { margin-top: 10px; }
.catatan { margin: 0; font-size: 12.5px; line-height: 1.6; }
.sk { --sk-dasar: color-mix(in srgb, var(--kartu-2), var(--teks) 7%); --sk-kilap: color-mix(in srgb, var(--kartu-2), var(--teks) 15%);
  display: block; border-radius: 6px; background: linear-gradient(90deg, var(--sk-dasar) 25%, var(--sk-kilap) 50%, var(--sk-dasar) 75%); background-size: 200% 100%; animation: sk-kilau 1.4s ease-in-out infinite; }
.sk-baris { height: 14px; margin: 14px 0; }
@keyframes sk-kilau { from { background-position: 100% 0; } to { background-position: -100% 0; } }
@media (prefers-reduced-motion: reduce) { .sk { animation: none; } }
</style>
