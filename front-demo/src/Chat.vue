<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import Avatar from './Avatar.vue'
import AvatarEditor from './AvatarEditor.vue'
import Bookmarks from './Bookmarks.vue'

const avatarEditor = ref()
const bookmarkDialog = ref()
const images = ref({user:'', bot:''})
let revision = 0
function showAvatar(role, version) {
  images.value[role] = version ? '/api/avatars/' + role + '?v=' + version : ''
}
function savedAvatar(role, version) {
  revision++
  showAvatar(role, version)
}

const items = ref([]), turns = ref([]), active = ref(null)
const search = ref(''), draft = ref(''), pending = ref('')
const error = ref(''), offline = ref(''), drawer = ref(false)
const log = ref(), editor = ref(), loading = ref(true)
const layout = ref()
const viewport = window.visualViewport
function resizeChat() {
  if (!viewport || !layout.value) return
  const el = log.value
  const follow = el.scrollHeight - el.scrollTop - el.clientHeight < 60
  // Keep pinch zoom independent of keyboard resizing.
  if (viewport.scale !== 1) return
  layout.value.style.height = viewport.height + 'px'
  layout.value.style.top = viewport.offsetTop + 'px'
  if (follow) el.scrollTop = el.scrollHeight
}
const drafts = new Map()
const clearing = ref(false)
const filtered = computed(() => items.value.filter(t =>
  (t.title + ' ' + t.preview).toLowerCase().includes(search.value.trim().toLowerCase())))
const date = value => {
  const d = new Date(value)
  return d.toDateString() === new Date().toDateString()
    ? d.toTimeString().slice(0, 5) : d.toLocaleDateString('zh-CN')
}
async function api(path = '', options) {
  const before = revision
  const response = await fetch('/api/chat' + path, options)
  const body = await response.json()
  if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : '请求失败')
  if (!path && !options && before === revision) {
    const versions = JSON.parse(response.headers.get('X-Avatars') || '{}')
    for (const role of ['user', 'bot']) showAvatar(role, versions[role])
  }
  return body
}
async function bottom() {
  await nextTick()
  log.value.scrollTop = log.value.scrollHeight
}
let timer, generation = 0, first = true
async function sync() {
  if (pending.value || clearing.value) return
  const id = ++generation
  try {
    const list = await api()
    if (id !== generation) return
    items.value = list
    if (first && list.length) active.value = list[0].conversation_id
    first = false
    const current = list.find(t => t.conversation_id === active.value)
    if (active.value && !current) resetConversation()
    const last = turns.value.at(-1)?.turn_no || 0
    if (current && current.turn_no > last) {
      const more = await api('/' + active.value + '?after=' + last)
      if (id !== generation) return
      const el = log.value
      const follow = !last || el.scrollHeight - el.scrollTop - el.clientHeight < 80
      turns.value.push(...more)
      if (follow) bottom()
    }
    offline.value = ''
  } catch (e) {
    if (id === generation) offline.value = e.message
  } finally {
    if (id === generation) loading.value = false
  }
}
onMounted(() => {
  resizeChat()
  viewport?.addEventListener('resize', resizeChat)
  viewport?.addEventListener('scroll', resizeChat)
  sync()
  timer = setInterval(() => { if (!document.hidden && !loading.value) sync() }, 4000)
})
onUnmounted(() => {
  viewport?.removeEventListener('resize', resizeChat)
  viewport?.removeEventListener('scroll', resizeChat)
  clearInterval(timer)
  generation++
})
function resetConversation() {
  drafts.delete(active.value)
  active.value = null
  turns.value = []
  error.value = search.value = ''
}
async function clearHistory() {
  const cid = active.value
  if (!cid || pending.value || loading.value || clearing.value) return
  if (!window.confirm('清除当前会话的全部聊天记录？所有浏览器都会同步删除，无法恢复。')) return
  generation++
  clearing.value = true
  try {
    await api('/' + cid, {method: 'DELETE'})
    items.value = items.value.filter(t => t.conversation_id !== cid)
    resetConversation()
  } catch (e) {
    error.value = '清除失败：' + e.message
  } finally {
    clearing.value = false
    sync()
  }
}
function select(cid) {
  if (pending.value || clearing.value) return
  drafts.set(active.value, draft.value)
  first = false
  active.value = cid
  draft.value = drafts.get(cid) || ''
  turns.value = []
  error.value = search.value = ''
  drawer.value = false
  loading.value = true
  sync()
  editor.value.focus()
}
async function send() {
  const message = draft.value.trim()
  if (!message || pending.value || loading.value || clearing.value) return
  generation++
  error.value = draft.value = ''
  pending.value = message
  bottom()
  try {
    const result = await api('', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({conversation_id: active.value, message})
    })
    drafts.delete(active.value)
    active.value = result.conversation_id
    first = false
    if (result.turn_no === turns.value.length + 1) turns.value.push(result)
  } catch (e) {
    error.value = e.message
    draft.value = message
  } finally {
    pending.value = ''
    bottom()
    sync()
    editor.value.focus()
  }
}
function keydown(e) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    send()
  }
}
</script>

<template>
<div ref="layout" class="chat" :class="{drawer}">
  <svg width="0" height="0" style="position:absolute" aria-hidden="true">
    <symbol id="whale" viewBox="0 0 48 48">
      <path fill="currentColor" d="M5 24Q8 10 22 16Q30 20 35 25Q32 17 37 12Q40 15 40 19L46 17Q46 24 39 26Q31 43 13 34Q6 30 5 24Z"/>
      <path d="M7 25Q13 24 18 29T30 34Q14 39 7 25" fill="white"/>
      <circle cx="14" cy="21" r="1.6" fill="white"/>
    </symbol>
    <symbol id="bubble" viewBox="0 0 24 24"><path fill="currentColor" d="M12 3a10 8.5 0 0 0-7 14.6L4 22l5-2.4A10 8.5 0 1 0 12 3"/></symbol>
  </svg>
  <nav>
    <button class="avatar" title="更换头像" @click="avatarEditor.open('user')"><Avatar :src="images.user"/></button>
    <button class="chat-icon" title="聊天" @click="drawer = !drawer"><svg><use href="#bubble"/></svg></button>
    <a href="/calculator" title="加法计算器"><svg viewBox="0 0 24 24"><rect x="4" y="2" width="16" height="20" rx="3"/><path d="M7 7h10M7 12h2m2 0h2m2 0h2M7 17h2m2 0h2m2 0h2"/></svg></a>
    <button title="收藏夹" aria-label="收藏夹" @click="bookmarkDialog.showModal()">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true">
        <path d="M5 4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v18l-7-5-7 5z"/>
      </svg>
    </button>
    <button class="menu" title="显示或隐藏会话" @click="drawer = !drawer">☰</button>
  </nav>
  <aside>
    <div class="tools">
      <button class="back" title="返回聊天" @click="drawer = false">‹</button>
      <label><svg viewBox="0 0 24 24"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg><input v-model="search" type="search" placeholder="搜索会话"></label>
      <button title="新建对话" :disabled="!!pending" @click="select(null)">＋</button>
    </div>
    <button v-if="!active && !search" class="row selected" @click="select(null)">
      <Avatar role-name="bot" :src="images.bot"/><span>DeepSeek<small>新对话</small></span>
    </button>
    <button v-for="t in filtered" :key="t.conversation_id" class="row" :class="{selected:t.conversation_id===active}" @click="select(t.conversation_id)" :disabled="!!pending">
      <Avatar role-name="bot" :src="images.bot"/>
      <span><time>{{ date(t.created_at) }}</time>{{ t.title }}<small>{{ t.preview }}</small></span>
    </button>
    <p v-if="search && !filtered.length">没有匹配的会话</p>
    <button class="mobile-calc avatar-settings" @click="avatarEditor.open('user')">更换头像 <span>›</span></button>
    <a class="mobile-calc" href="/calculator">加法计算器 <span>›</span></a>
    <button class="mobile-calc" @click="bookmarkDialog.showModal()">收藏夹 <span>›</span></button>
  </aside>
  <dialog ref="bookmarkDialog" class="bookmark-dialog" aria-label="收藏夹">
    <Bookmarks />
    <button class="close-bookmarks" @click="bookmarkDialog.close()">关闭</button>
  </dialog>
  <section>
    <header><button @click="drawer = !drawer" title="会话列表">☰</button>DeepSeek <small>共享聊天</small>
      <button v-if="active" class="clear-chat" :disabled="loading || !!pending || clearing" @click="clearHistory">{{ clearing ? '清除中…' : '清除聊天记录' }}</button>
      <button class="new" title="新建对话" @click="select(null)" :disabled="!!pending || clearing">＋</button>
    </header>
    <div class="log" ref="log" aria-live="polite">
      <div class="empty" v-if="!turns.length && !pending">
        <button class="avatar" title="更换 DeepSeek 头像" @click="avatarEditor.open('bot')"><Avatar role-name="bot" :src="images.bot"/></button>
        <strong>{{ loading ? '正在加载…' : '你好，我是 DeepSeek' }}</strong>
        <small>所有浏览器均可查看和继续这里的对话</small>
      </div>
      <template v-for="t in turns" :key="t.turn_no">
        <time>{{ date(t.created_at) }}</time>
        <article class="mine"><button class="avatar" title="更换我的头像" @click="avatarEditor.open('user')"><Avatar :src="images.user"/></button><div>{{ t.question }}</div></article>
        <article><button class="avatar" title="更换 DeepSeek 头像" @click="avatarEditor.open('bot')"><Avatar role-name="bot" :src="images.bot"/></button><div>{{ t.reply }}</div></article>
      </template>
      <template v-if="pending">
        <article class="mine"><Avatar :src="images.user"/><div>{{ pending }}</div></article>
        <article><Avatar role-name="bot" :src="images.bot"/><div>正在回复…</div></article>
      </template>
    </div>
    <footer>
      <p role="alert" v-if="error || offline">{{ error || offline }}</p>
      <textarea ref="editor" rows="1" v-model="draft" placeholder="给 DeepSeek 发送消息" maxlength="8000" :readonly="!!pending" @keydown="keydown"></textarea>
      <div><small>Enter 发送，Shift + Enter 换行</small><button :disabled="!draft.trim() || !!pending || loading || clearing" @click="send">发送</button></div>
    </footer>
  </section>
  <AvatarEditor ref="avatarEditor" :images="images" @saved="savedAvatar"/>
</div>
</template>
