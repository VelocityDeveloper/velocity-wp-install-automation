<script setup>
// Cocokkan rangkuman klien dengan PRD (12 Des 2026): poin rangkuman yang hilang di PRD dulu baru ketahuan sebagai revisi
// sesudah agen selesai. Kunci estimasi ditahan server selama belum dicek atau masih ada poin terbuka.
// Data: d.cek_rangkuman (L.info_cek). API: aksi `cek` dan `abaikan_rangkuman`. Dipakai di TahapBrief & TahapEstimasi.
import { computed, ref } from 'vue'
import LogLive from './LogLive.vue'
import Ikon from '../Ikon.vue'
import { aksi, pesanGalat, namaSaya } from '../../laravel.js'
import { waktuLalu } from '../../api.js'

const props = defineProps({ d: { type: Object, required: true } })
const emit = defineEmits(['ubah'])

const LABEL = { hilang: 'hilang', bertentangan: 'bertentangan', belum_dinilai: 'belum dinilai' }
const c = computed(() => props.d.cek_rangkuman)
const jalan = computed(() => props.d.job?.jenis === 'cek')
const dikunci = computed(() => !!props.d.estimasi_kunci)
const beres = computed(() => c.value && !c.value.basi && !c.value.terbuka)
const bisa = computed(() => !props.d.job && !!namaSaya.value.trim())
const alasan = ref({})   // teks poin → alasan yang sedang diketik
const galat = ref('')

async function lakukan(nama, body = {}) {
  galat.value = ''
  try { await aksi(props.d.slug, nama, body); emit('ubah') } catch (e) { galat.value = pesanGalat(e) }
}
async function abaikan(m) {
  await lakukan('abaikan_rangkuman', { poin: m.poin, alasan: alasan.value[m.poin] || '' })
  if (!galat.value) delete alasan.value[m.poin]
}
</script>

<template>
  <section v-if="c" class="cek" :class="{ beres, perlu: !beres && !dikunci }" aria-label="Rangkuman klien dan PRD">
    <div class="kepala">
      <div class="judul">
        <b v-if="jalan">Mencocokkan rangkuman klien dengan PRD…</b>
        <b v-else-if="!c.waktu">Rangkuman klien belum dicocokkan dengan PRD</b>
        <b v-else-if="c.basi">PRD atau rangkuman berubah sesudah dicek</b>
        <b v-else-if="c.terbuka">{{ c.terbuka }} poin rangkuman klien belum sesuai di PRD</b>
        <b v-else>Rangkuman klien sudah sesuai dengan PRD</b>
        <span class="redup kecil">{{ c.sumber }} · {{ c.jumlah }} baris<template v-if="c.waktu"> · dicek {{ waktuLalu(c.waktu) }}</template></span>
      </div>
      <button v-if="!jalan && c.basi" type="button" class="tombol garis kecil" :disabled="!bisa" @click="lakukan('cek')">
        <Ikon nama="claude" :ukuran="16" /> {{ c.waktu ? 'Cek ulang' : 'Cek sekarang' }}
      </button>
    </div>
    <LogLive v-if="jalan" :id="d.slug" jenis="cek" hidup tinggi="16vh" />
    <template v-else-if="c.masalah.length">
      <p v-if="c.terbuka && !dikunci" class="redup kecil">Klik "Susun ulang PRD &amp; DESIGN.md" di tab Brief agar Claude memasukkan semuanya, atau sunting PRD sendiri lalu cek ulang. Sesudah itu pecah ulang fitur di tab Estimasi. Poin yang memang tidak dikerjakan bisa diabaikan dengan alasan.</p>
      <ul>
        <li v-for="m in c.masalah" :key="m.poin" :class="{ abai: m.abaikan }">
          <div><span class="pil" :class="m.abaikan ? '' : 'waspada'">{{ m.abaikan ? 'diabaikan' : LABEL[m.status] }}</span> {{ m.poin }}</div>
          <p v-if="m.abaikan" class="redup kecil">{{ m.abaikan.oleh }}: {{ m.abaikan.alasan }}
            <button v-if="!dikunci" type="button" class="tautan" :disabled="!bisa" @click="lakukan('abaikan_rangkuman', { poin: m.poin, batal: true })">Batalkan</button></p>
          <template v-else>
            <p class="redup kecil">{{ m.catatan }}</p>
            <form v-if="!dikunci" @submit.prevent="abaikan(m)">
              <input v-model="alasan[m.poin]" maxlength="300" placeholder="Alasan tidak dikerjakan" :aria-label="`Alasan mengabaikan: ${m.poin}`">
              <button class="tombol garis kecil" :disabled="!bisa || !(alasan[m.poin] || '').trim()">Abaikan</button>
            </form>
          </template>
        </li>
      </ul>
    </template>
    <p v-if="galat" class="pesan-status bahaya" role="alert">{{ galat }}</p>
  </section>
</template>

<style scoped>
.cek { display: grid; gap: 10px; margin: 0 0 12px; padding: 10px 12px; border: 1px solid var(--garis); border-radius: 12px; font-size: 13px; }
.cek.perlu { border-color: var(--waspada); }
.cek.beres .judul b { color: var(--teks-2); }
.cek p { margin: 0; }
.kepala { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.kepala .tombol { display: inline-flex; align-items: center; gap: 6px; }
.judul { display: grid; gap: 2px; min-width: 0; overflow-wrap: anywhere; }
.kecil { font-size: 12.5px; }
ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; max-height: 420px; overflow: auto; }
li { display: grid; gap: 6px; padding: 10px; border-radius: 10px; background: var(--kartu-2); overflow-wrap: anywhere; }
li.abai > div { color: var(--teks-3); }
form { display: flex; gap: 8px; }
form .tombol { flex: none; }
form input { flex: 1 1 auto; min-width: 0; min-height: 34px; padding: 5px 10px; }
.tautan { border: 0; padding: 0; background: none; color: var(--aksen-terang); font: inherit; cursor: pointer; text-decoration: underline; }
</style>
