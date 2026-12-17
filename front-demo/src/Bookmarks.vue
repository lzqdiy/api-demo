<script setup>
import { onMounted, ref } from 'vue'

const items = ref([])
const name = ref('')
const url = ref('')
const editing = ref(false)
const busy = ref(false)
const error = ref('')

async function load() {
  busy.value = true
  error.value = ''
  try {
    const response = await fetch('/api/bookmarks', { signal: AbortSignal.timeout(10000) })
    if (!response.ok) throw new Error()
    items.value = await response.json()
  } catch {
    error.value = '收藏加载失败'
  } finally {
    busy.value = false
  }
}
onMounted(load)

async function save() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const response = await fetch('/api/bookmarks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name.value, url: url.value }),
      signal: AbortSignal.timeout(10000),
    })
    if (response.status === 422) {
      error.value = '请填写网站名称和有效的 HTTP 或 HTTPS 网址。'
      return
    }
    if (!response.ok) throw new Error()
    const saved = await response.json()
    items.value = [saved, ...items.value.filter(item => item.url !== saved.url)]
    name.value = url.value = ''
    editing.value = false
  } catch {
    error.value = '保存失败，请重试。'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="bookmarks">
    <div class="heading">
      <strong>共享收藏夹</strong>
      <button :disabled="busy" @click="editing = !editing; error = ''">
        {{ editing ? '取消' : '＋ 添加网站' }}
      </button>
    </div>
    <form v-if="editing" @submit.prevent="save">
      <input v-model.trim="name" aria-label="网站名称" placeholder="网站名称" maxlength="100" required :readonly="busy">
      <input v-model.trim="url" aria-label="网站网址" type="url" placeholder="https://example.com" required :readonly="busy">
      <button :disabled="busy">{{ busy ? '保存中…' : '保存收藏' }}</button>
    </form>
    <div v-if="error" role="alert">{{ error }} <button v-if="!editing" @click="load">重试</button></div>
    <div v-else-if="!editing && !items.length" class="hint">{{ busy ? '加载中…' : '暂无收藏' }}</div>
    <div class="links">
      <a v-for="item in items" :key="item.url" :href="item.url" :title="item.url" target="_blank" rel="noopener noreferrer">{{ item.name }}</a>
    </div>
  </div>
</template>

<style scoped>
.bookmarks { flex: none; padding: 12px 15px; border-bottom: 1px solid #dcdce0 }
.heading { display: flex; justify-content: space-between; align-items: center }
button { color: #08764b; font-size: 13px }
form { display: grid; gap: 7px; margin-top: 10px }
input, form button { padding: 9px; border-radius: 6px; background: white }
input:focus { outline: 2px solid #07b565 }
form button { background: #08764b; color: white }
.hint, [role=alert] { margin-top: 8px; font-size: 13px; color: #64656c }
[role=alert] { color: #a22 }
.links { max-height: 25vh; overflow: auto }
a { display: block; padding: 8px 0 2px; color: #234c42; text-decoration: none; white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
a:hover { text-decoration: underline }
</style>
