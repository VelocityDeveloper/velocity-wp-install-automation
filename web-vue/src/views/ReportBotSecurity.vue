<script setup>
// Report keamanan bot-velocity (bot pembaca chat WhatsApp klien): status, bot yang terpapar, pengaman yang sudah dipasang,
// dan yang masih perlu dilakukan. Data statis /brain/bot-security.json (di balik login dash), diperbarui sesi Claude.
import { computed } from 'vue'
import Ikon from '../components/Ikon.vue'
import { pakaiPolling, tanggalWaktu } from '../api.js'

const { data, galat, memuat, muatUlang } = pakaiPolling('/brain/bot-security.json', 300000)

const LEVEL = { aman: 'baik', waspada: 'waspada', bahaya: 'bahaya' }
const RISIKO = { tinggi: ['bahaya', 'Tinggi'], sedang: ['waspada', 'Sedang'], rendah: ['abu', 'Rendah'] }
const STATUS = { belum: ['bahaya', 'Belum'], menunggu: ['waspada', 'Menunggu'], berjalan: ['waspada', 'Berjalan'], selesai: ['baik', 'Selesai'] }
const URUT = { tinggi: 0, sedang: 1, rendah: 2 }

const perlu = computed(() => [...(data.value?.perlu || [])].sort((a, b) => (URUT[a.prioritas] ?? 3) - (URUT[b.prioritas] ?? 3)))
const sudah = computed(() => [...(data.value?.sudah || [])].sort((a, b) => b.tanggal.localeCompare(a.tanggal)))
const hitung = computed(() => {
  const h = { tinggi: 0, sedang: 0, rendah: 0 }
  for (const p of perlu.value) h[p.prioritas] = (h[p.prioritas] || 0) + 1
  return h
})
const botRoot = computed(() => (data.value?.bot || []).filter((b) => b.sebagai === 'root').length)
const BULAN = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des']
const tgl = (t) => `${Number(t.slice(8))} ${BULAN[Number(t.slice(5, 7)) - 1]} ${t.slice(0, 4)}`
// `kode` di teks JSON → <code>; teks di-escape dulu (isi ditulis sesi Claude, tetap diperlakukan sebagai teks)
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
const kode = (s) => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>')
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
        <div class="kartu angka"><span class="redup">Sudah dilakukan</span><b class="baik">{{ sudah.length }}</b></div>
        <div class="kartu angka"><span class="redup">Perlu · prioritas tinggi</span><b class="bahaya">{{ hitung.tinggi }}</b></div>
        <div class="kartu angka"><span class="redup">Perlu · sedang / rendah</span><b>{{ hitung.sedang }} <small>/ {{ hitung.rendah }}</small></b></div>
        <div class="kartu angka"><span class="redup">Bot pembaca chat berjalan root</span><b :class="botRoot ? 'bahaya' : 'baik'">{{ botRoot }} <small>/ {{ data.bot.length }}</small></b></div>
      </div>

      <section class="kartu" aria-labelledby="judul-perlu">
        <div class="kartu-judul"><h2 id="judul-perlu">Perlu dilakukan</h2><span class="redup">{{ perlu.length }} poin, urut prioritas</span></div>
        <ol class="daftar">
          <li v-for="(p, i) in perlu" :key="i">
            <div class="baris-judul">
              <span class="pil" :class="RISIKO[p.prioritas]?.[0]">{{ RISIKO[p.prioritas]?.[1] }}</span>
              <b>{{ p.judul }}</b>
              <span class="lencana" :class="STATUS[p.status]?.[0]">{{ STATUS[p.status]?.[1] ?? p.status }}</span>
            </div>
            <p>{{ p.alasan }}</p>
            <p class="langkah"><span class="redup">Langkah:</span> <span v-html="kode(p.langkah)" /></p>
            <p v-if="p.butuh" class="redup kecil">Butuh: {{ p.butuh }}</p>
          </li>
        </ol>
      </section>

      <section class="kartu" aria-labelledby="judul-sudah">
        <div class="kartu-judul"><h2 id="judul-sudah">Sudah dilakukan</h2><span class="redup">Cegah = bot tidak terbujuk · Batasi = dampak bila terbujuk</span></div>
        <ol class="daftar">
          <li v-for="(s, i) in sudah" :key="i">
            <div class="baris-judul">
              <span class="lencana baik">{{ s.lapisan }}</span>
              <b>{{ s.judul }}</b>
              <span class="redup kecil">{{ tgl(s.tanggal) }}</span>
            </div>
            <p>{{ s.detail }}</p>
            <p v-if="s.bukti" class="redup kecil">Bukti: {{ s.bukti }}</p>
          </li>
        </ol>
      </section>

      <section class="kartu" aria-labelledby="judul-bot">
        <div class="kartu-judul"><h2 id="judul-bot">Bot yang membaca chat klien</h2></div>
        <div class="tabel-wadah">
          <table class="tabel">
            <thead><tr><th>Bot</th><th>Grup</th><th>Berjalan sebagai</th><th>Aturan alat</th><th>Risiko</th></tr></thead>
            <tbody>
              <tr v-for="b in data.bot" :key="b.id">
                <td><b>{{ b.nama }}</b><span class="kecil">{{ b.peran }} · {{ b.model }}</span></td>
                <td>{{ b.grup }}</td>
                <td><span class="lencana" :class="b.sebagai === 'root' ? 'bahaya' : 'baik'">{{ b.sebagai === 'root' ? 'root' : 'non-root' }}</span></td>
                <td>{{ b.aturan }}</td>
                <td><span class="pil" :class="RISIKO[b.risiko]?.[0]">{{ RISIKO[b.risiko]?.[1] }}</span></td>
              </tr>
            </tbody>
          </table>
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
.kartu.angka { display: grid; gap: 6px; }
.kartu.angka b { font-size: 24px; }
.kartu.angka small { font-size: 14px; color: var(--teks-3); font-weight: 600; }
b.baik { color: var(--baik); }
b.bahaya { color: var(--bahaya); }
.daftar { list-style: none; margin: 0; padding: 0; display: grid; }
.daftar li { padding: 12px 0; border-bottom: 1px solid var(--garis); }
.daftar li:first-child { padding-top: 0; }
.daftar li:last-child { border-bottom: 0; padding-bottom: 0; }
.daftar p { margin: 6px 0 0; line-height: 1.55; color: var(--teks-2); }
.baris-judul { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.langkah :deep(code) { font-size: 12.5px; padding: 1px 5px; border-radius: 5px; background: var(--kartu-2); }
.kecil { font-size: 12px; }
.pil.abu { color: var(--teks-3); background: var(--sorot); }
.lencana { font-size: 11.5px; font-weight: 600; padding: 2px 8px; border-radius: 6px; color: var(--teks-2); background: var(--sorot); }
.lencana.baik { color: var(--baik); background: color-mix(in srgb, var(--baik) 14%, transparent); }
.lencana.waspada { color: var(--waspada); background: color-mix(in srgb, var(--waspada) 14%, transparent); }
.lencana.bahaya { color: var(--bahaya); background: color-mix(in srgb, var(--bahaya) 14%, transparent); }
@media (max-width: 900px) { .ringkas { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
