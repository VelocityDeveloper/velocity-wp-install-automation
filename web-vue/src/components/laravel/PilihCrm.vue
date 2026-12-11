<script setup>
// Tautkan project ke project CRM (tb_cs_main_project) supaya bisa dicari pakai domain / ID CRM / nomor WA.
// Cari: nomor WA (≥8 angka) → project milik customer CRM itu; teks ≥3 huruf → domain/jenis/deskripsi CRM.
import { ref, watch } from 'vue'
import { minta } from '../../api.js'
import { pesanGalat } from '../../laravel.js'

const model = defineModel({ type: Object, default: null })
const props = defineProps({ id: { type: String, default: 'pilih-crm' }, kecuali: { type: String, default: '' } })
const q = ref('')
const hasil = ref([])
const buka = ref(false)
const galat = ref('')
let tunda = null
watch(q, (v) => {
  clearTimeout(tunda)
  galat.value = ''
  if (v.trim().length < 3) { hasil.value = []; return }
  tunda = setTimeout(async () => {
    try { hasil.value = (await minta(`/api/laravel/crm?q=${encodeURIComponent(v.trim())}`)).hasil || [] } catch (e) { hasil.value = []; galat.value = pesanGalat(e) }
    buka.value = true
  }, 400)
})
function pilih(h) { model.value = h; q.value = ''; hasil.value = []; buka.value = false }
</script>

<template>
  <div class="crm">
    <div v-if="model" class="terpilih">
      <code>#{{ model.id }}</code> <b>{{ model.domain || '—' }}</b> <span class="redup">{{ model.jenis }} · {{ model.tgl_masuk }}</span>
      <button type="button" class="tombol garis kecil" @click="model = null">Lepas</button>
    </div>
    <template v-else>
      <input :id="props.id" v-model="q" type="search" autocomplete="off" spellcheck="false" placeholder="Domain, kata kunci, atau nomor WA klien…"
        role="combobox" :aria-expanded="buka && hasil.length > 0" :aria-controls="`${props.id}-daftar`" @keydown.esc="buka = false">
      <ul v-if="buka && q.trim().length >= 3" :id="`${props.id}-daftar`" class="daftar" role="listbox">
        <li v-if="galat" class="bahaya kosong">{{ galat }}</li>
        <li v-else-if="!hasil.length" class="redup kosong">Tidak ada project CRM yang cocok.</li>
        <li v-for="h in hasil" :key="h.id" role="option" :aria-selected="false">
          <button type="button" :disabled="!!h.dipakai && h.dipakai !== props.kecuali" @click="pilih(h)">
            <code>#{{ h.id }}</code> {{ h.domain || '—' }} <span class="redup">· {{ h.jenis }} · {{ h.tgl_masuk }}</span>
            <small v-if="h.dipakai && h.dipakai !== props.kecuali">dipakai {{ h.dipakai }}</small>
          </button>
        </li>
      </ul>
    </template>
  </div>
</template>

<style scoped>
.crm { position: relative; }
.terpilih { display: flex; align-items: center; gap: 8px; min-height: 42px; flex-wrap: wrap; overflow-wrap: anywhere; }
code { font: 13px ui-monospace, SFMono-Regular, Consolas, monospace; padding: 2px 6px; border-radius: 6px; background: var(--kartu-2); }
.daftar { position: absolute; z-index: 10; left: 0; right: 0; top: calc(100% + 4px); margin: 0; padding: 4px; list-style: none; max-height: 280px; overflow: auto; border-radius: 10px; background: var(--panel); border: 1px solid var(--garis); box-shadow: 0 12px 32px rgba(0, 0, 0, .4); }
.daftar button { width: 100%; text-align: left; border: 0; background: transparent; padding: 8px 10px; border-radius: 8px; cursor: pointer; overflow-wrap: anywhere; }
.daftar button:hover:not(:disabled) { background: var(--kartu-2); }
.daftar button:disabled { opacity: .5; cursor: default; }
.daftar small { color: var(--waspada); margin-left: 6px; }
.kosong { padding: 8px 10px; }
.bahaya { color: var(--bahaya); }
</style>
