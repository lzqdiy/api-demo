<script setup>
import { request } from './auth.js'
defineEmits(['logout'])
import { onMounted, ref } from 'vue'

const items = ref([])
const name = ref('')
const url = ref('')
const editing = ref(false)
const selected = ref(null)
const busy = ref(false)
const error = ref('')

async function load() {
  busy.value = true
  error.value = ''
  try {
    const response = await request('/api/bookmarks', { signal: AbortSignal.timeout(10000) })
    if (!response.ok) throw new Error()
    items.value = await response.json()
  } catch {
    error.value = '收藏加载失败'
  } finally {
    busy.value = false
  }
}
onMounted(load)

function edit(item = null) {
  selected.value = item
  name.value = item?.name ?? ''
  url.value = item?.url ?? ''
  error.value = ''
  editing.value = true
}

async function change(path, method, body) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const response = await request('/api/bookmarks' + path, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(10000),
    })
    if (response.status === 422) {
      error.value = '请填写网站名称和有效的 HTTP 或 HTTPS 网址。'
      return
    }
    if (response.status === 409) {
      error.value = '该网址已在收藏夹中，请使用其他网址。'
      return
    }
    if (response.status === 404) {
      editing.value = false
      await load()
      if (!error.value) error.value = '收藏已变更，列表已刷新。'
      return
    }
    if (!response.ok) throw new Error()
    editing.value = false
    await load()
  } catch {
    error.value = '操作失败，请重试。'
  } finally {
    busy.value = false
  }
}

function save() {
  const item = selected.value
  return change(item ? '/' + item.id : '', item ? 'PUT' : 'POST', { name: name.value, url: url.value })
}

function move(item, neighbor) {
  if (neighbor) change('/' + item.id + '/swap/' + neighbor.id, 'POST')
}

function remove(item) {
  if (window.confirm('确定从共享收藏夹删除「' + item.name + '」？所有人都将看不到这条收藏。')) {
    change('/' + item.id, 'DELETE')
  }
}
</script>

<template>
  <main class="bookmarks">
    <a class="return-chat" href="/"><span aria-hidden="true">←</span> 返回聊天</a>
      <button class="signout" @click="$emit('logout')">退出登录</button>
    <div class="heading">
      <header>
        <svg viewBox="0 0 56 56" aria-hidden="true">
          <path fill="#bba6ff" stroke-linejoin="round" d="M11 9Q11 4 16 4H40Q45 4 45 9V51L28 40L11 51Z"/>
          <path fill="#fffefa" stroke-linejoin="round" d="M28 12L31 19L39 20L33 26L35 34L28 30L21 34L23 26L17 20L25 19Z"/>
        </svg>
        <h1>共享收藏夹</h1>
      </header>
      <button v-if="editing" :disabled="busy" @click="editing = false; error = ''">取消</button>
      <button v-else :disabled="busy" @click="edit()">＋ 添加网站</button>
    </div>
    <form v-if="editing" @submit.prevent="save">
      <input v-model.trim="name" aria-label="网站名称" placeholder="网站名称" maxlength="100" required :readonly="busy">
      <input v-model.trim="url" aria-label="网站网址" type="url" placeholder="https://example.com" required :readonly="busy">
      <button :disabled="busy">{{ busy ? '保存中…' : selected ? '保存修改' : '保存收藏' }}</button>
    </form>
    <div v-if="error" role="alert">{{ error }} <button v-if="!editing" @click="load">重试</button></div>
    <div v-else-if="!editing && !items.length" class="hint">{{ busy ? '加载中…' : '暂无收藏' }}</div>
    <div class="links">
      <div v-for="(item, i) in items" :key="item.id" class="site">
        <a :href="item.url" :title="item.url" target="_blank" rel="noopener noreferrer">{{ item.name }}<small>{{ item.url }}</small></a>
        <template v-if="!editing">
          <button :disabled="busy || !i" :aria-label="'上移 ' + item.name" @click="move(item, items[i-1])">↑</button>
          <button :disabled="busy || i === items.length - 1" :aria-label="'下移 ' + item.name" @click="move(item, items[i+1])">↓</button>
          <button :disabled="busy" @click="edit(item)">编辑</button>
          <button class="remove" :disabled="busy" @click="remove(item)">删除</button>
        </template>
      </div>
    </div>
  </main>
</template>

<style scoped>
.bookmarks { width: min(100%, 720px) }
.heading, .site { display: flex; align-items: center; gap: 8px; flex-wrap: wrap }
.heading { justify-content: space-between; margin-bottom: 18px; gap: 16px }
button { width: auto; font-size: 15px; height: 42px; padding: 0 14px }
form { display: grid; gap: 12px; margin: 16px 0 24px }
input { min-width: 0; font-size: 16px; margin: 0 }
.hint, [role=alert] { margin: 20px 0; color: #64656c }
[role=alert] { color: #a12735 }
.site { padding: 16px 0; border-top: 1px solid #dedbe9 }
.site button { background: #eee8ff; min-width: 40px; padding: 0 9px; box-shadow: 0 2px #242238 }
.site button[aria-label] { font-size: 20px }
.site .remove { background: #ffe6e3; color: #982839 }
.site button:hover:not(:disabled) { background: #dcd0ff }
.site button:disabled { opacity: .35; cursor: default }
.site a { flex: 1; min-width: 0; font-weight: 650; color: inherit; text-decoration: none; overflow-wrap: anywhere }
.site a:hover { text-decoration: underline }
.site small { display: block; font-weight: 400; color: #68667a; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 4px }
@media (max-width: 560px) {
  .site a { flex-basis: 100%; margin-bottom: 6px }
  .site button { flex: 1; padding: 0 4px; font-size: 14px }
}
</style>
