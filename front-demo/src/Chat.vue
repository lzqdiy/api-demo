<script setup>
import { request as apiFetch, user } from './auth.js'
defineEmits(['logout'])
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import Avatar from './Avatar.vue'
import AvatarEditor from './AvatarEditor.vue'

const avatarEditor = ref()
const isAdmin = computed(() => user.value?.role === 'admin')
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
const search = ref(''), draft = ref(''), pending = ref(null)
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
const picker = ref(null), photo = ref(''), processing = ref(false)
let photoRequest = 0

async function choosePhoto(file) {
  if (!file || pending.value || clearing.value || loading.value) return
  const request = ++photoRequest
  processing.value = true
  error.value = ''
  let bitmap
  try {
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 10 * 1024 ** 2) {
      error.value = '请选择不超过 10 MB 的 JPG、PNG 或 WebP 图片。'
      return
    }
    bitmap = await createImageBitmap(file)
    if (request !== photoRequest) return
    const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(bitmap.width * scale))
    canvas.height = Math.max(1, Math.round(bitmap.height * scale))
    const ctx = canvas.getContext('2d')
    ctx.fillStyle = '#fff'
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    let src = canvas.toDataURL('image/jpeg', 0.86)
    if (src.length > 2800000) src = canvas.toDataURL('image/jpeg', 0.65)
    if (src.length > 2800000 || !src.startsWith('data:image/jpeg;base64,')) throw new Error()
    photo.value = src
  } catch {
    if (request === photoRequest) error.value = '无法处理图片，请换一张图片重试。'
  } finally {
    bitmap?.close()
    if (request === photoRequest) processing.value = false
  }
}

function pastePhoto(event) {
  const file = event.clipboardData?.files[0]
  if (!file?.type.startsWith('image/')) return
  event.preventDefault()
  choosePhoto(file)
}

function restorePhoto(src = '') {
  photoRequest++
  processing.value = false
  photo.value = src
}

function imageUrl(turn) {
  return '/api/chat/' + turn.conversation_id + '/' + turn.turn_no + '/image'
}

async function reusePhoto(turn) {
  const request = ++photoRequest
  processing.value = true
  try {
    const response = await apiFetch(imageUrl(turn), { signal: AbortSignal.timeout(15000) })
    if (!response.ok) throw new Error()
    const file = await response.blob()
    if (request !== photoRequest) return
    await choosePhoto(file)
    if (active.value === turn.conversation_id) editor.value?.focus()
  } catch {
    if (request === photoRequest) error.value = '无法读取这张图片，请重新上传。'
  } finally {
    if (request === photoRequest) processing.value = false
  }
}
const listening = ref(false), voiceError = ref('')
const voiceOptions = { langs: ['zh-CN'], processLocally: true }
const offerOffline = ref(false), installing = ref(false)
const dictationHint = '也可点输入框，使用系统听写（Windows 按 Win + H）。'
let useLocal = false
let voiceAttempt = 0
let recognition

async function checkOffline(Recognition) {
  const attempt = ++voiceAttempt
  voiceError.value = '浏览器无法连接语音服务。' + dictationHint
  try {
    const state = await Recognition.available?.(voiceOptions)
    if (attempt !== voiceAttempt) return
    if (state === 'available') {
      useLocal = true
      voiceError.value = '已切换到离线识别，请再次点击麦克风。'
    } else if (['downloadable', 'downloading'].includes(state) && Recognition.install) {
      offerOffline.value = true
    }
  } catch {
    // Some embedded browsers block language pack queries.
  }
}

async function installOffline() {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
  const attempt = ++voiceAttempt
  installing.value = true
  try {
    const installed = await Recognition.install(voiceOptions)
    if (attempt !== voiceAttempt) return
    if (!installed) throw new Error()
    useLocal = true
    offerOffline.value = false
    voiceError.value = '普通话离线识别已就绪，请点击麦克风。'
  } catch {
    if (attempt === voiceAttempt) voiceError.value = '语言包安装失败。' + dictationHint
  } finally {
    installing.value = false
  }
}

function clearVoiceNotice() {
  voiceAttempt++
  offerOffline.value = false
  voiceError.value = ''
}

function cancelVoice() {
  const session = recognition
  recognition = null
  listening.value = false
  clearVoiceNotice()
  session?.abort()
}

function toggleVoice() {
  if (recognition) {
    recognition.stop()
    return
  }
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
  if (!Recognition) {
    voiceError.value = '当前浏览器不支持语音输入，请使用键盘输入或更换浏览器。'
    return
  }
  clearVoiceNotice()
  try {
    const session = recognition = new Recognition()
    if (useLocal) session.processLocally = true
    session.lang = 'zh-CN'
    session.continuous = false
    session.interimResults = false
    session.onresult = event => {
      if (recognition !== session) return
      const text = Array.from(event.results).slice(event.resultIndex)
        .filter(result => result.isFinal).map(result => result[0].transcript).join('')
      const combined = draft.value + text
      draft.value = combined.slice(0, 8000)
      if (combined.length > 8000) voiceError.value = '已达到 8000 字限制，超出部分未添加。'
    }
    session.onerror = event => {
      if (recognition !== session) return
      voiceError.value = ({
        'not-allowed': '无法使用麦克风，请检查网站的麦克风权限。',
        'audio-capture': '无法读取麦克风，请检查设备。',
        'no-speech': '没有听到声音，请重试。',
        'language-not-supported': '浏览器不支持当前识别语言。' + dictationHint
      })[event.error] || '语音识别失败，请重试或使用键盘输入。'
      recognition = null
      listening.value = false
      if (event.error === 'network' && !useLocal) checkOffline(Recognition)
      else if (event.error === 'language-not-supported') useLocal = false
    }
    session.onend = () => {
      if (recognition !== session) return
      recognition = null
      listening.value = false
    }
    listening.value = true
    session.start()
  } catch {
    recognition = null
    listening.value = false
    voiceError.value = '无法启动语音输入，请检查麦克风权限。'
  }
}

function onVisibilityChange() {
  if (document.hidden) cancelVoice()
}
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
  const response = await apiFetch('/api/chat' + path, options)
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
  document.addEventListener('visibilitychange', onVisibilityChange)
  resizeChat()
  viewport?.addEventListener('resize', resizeChat)
  viewport?.addEventListener('scroll', resizeChat)
  sync()
  timer = setInterval(() => { if (!document.hidden && !loading.value) sync() }, 4000)
})
onUnmounted(() => {
  document.removeEventListener('visibilitychange', onVisibilityChange)
  cancelVoice()
  viewport?.removeEventListener('resize', resizeChat)
  viewport?.removeEventListener('scroll', resizeChat)
  clearInterval(timer)
  generation++
})
function resetConversation() {
  cancelVoice()
  restorePhoto()
  drafts.delete(active.value)
  active.value = null
  turns.value = []
  error.value = search.value = ''
}
async function clearHistory() {
  const cid = active.value
  if (!cid || pending.value || loading.value || clearing.value) return
  if (!window.confirm('清除当前会话的全部聊天记录？所有浏览器都会同步删除，无法恢复。')) return
  cancelVoice()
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
  cancelVoice()
  drafts.set(active.value, { text: draft.value, photo: photo.value })
  first = false
  active.value = cid
  draft.value = drafts.get(cid)?.text || ''
  restorePhoto(drafts.get(cid)?.photo)
  turns.value = []
  error.value = search.value = ''
  drawer.value = false
  loading.value = true
  sync()
  editor.value?.focus()
}
async function send() {
  const message = draft.value.trim()
  if ((!message && !photo.value) || processing.value || pending.value || loading.value || clearing.value || listening.value) return
  clearVoiceNotice()
  generation++
  error.value = draft.value = ''
  pending.value = { message }
  bottom()
  try {
    const result = await api('', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({conversation_id: active.value, message, image: photo.value.split(',')[1]})
    })
    drafts.delete(active.value)
    restorePhoto()
    active.value = result.conversation_id
    first = false
    if (result.turn_no === turns.value.length + 1) turns.value.push(result)
  } catch (e) {
    error.value = e.message
    draft.value = message
  } finally {
    pending.value = null
    bottom()
    sync()
    editor.value?.focus()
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
    <symbol id="users-icon" viewBox="0 0 24 24">
      <g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
        <circle cx="9" cy="7.5" r="3.5"/>
        <path d="M2.5 20v-1.5a5 5 0 0 1 5-5h3a5 5 0 0 1 5 5V20M16 4.3a3.5 3.5 0 0 1 0 6.4M18 14a5 5 0 0 1 3.5 4.8V20"/>
      </g>
    </symbol>
    <symbol id="bubble" viewBox="0 0 24 24"><path fill="currentColor" d="M12 3a10 8.5 0 0 0-7 14.6L4 22l5-2.4A10 8.5 0 1 0 12 3"/></symbol>
  </svg>
  <nav>
    <button class="avatar" :disabled="!isAdmin" title="更换头像" @click="avatarEditor.open('user')"><Avatar :src="images.user"/></button>
    <button class="chat-icon" title="聊天" @click="drawer = !drawer"><svg><use href="#bubble"/></svg></button>
    <a href="/calculator" title="计算器"><svg viewBox="0 0 24 24"><rect x="4" y="2" width="16" height="20" rx="3"/><path d="M7 7h10M7 12h2m2 0h2m2 0h2M7 17h2m2 0h2m2 0h2"/></svg></a>
    <a title="收藏夹" aria-label="收藏夹" href="/bookmarks">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true">
        <path d="M5 4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v18l-7-5-7 5z"/>
      </svg>
    </a>
    <a v-if="isAdmin" class="manage" href="/users" title="用户管理" aria-label="用户管理">
      <svg aria-hidden="true"><use href="#users-icon"/></svg>
    </a>
    <button class="logout" :title="user.username + ' · 退出登录'" @click="$emit('logout')">退出</button>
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
    <a v-if="isAdmin" class="mobile-calc manage" href="/users" aria-label="用户管理">
      <svg aria-hidden="true"><use href="#users-icon"/></svg><span aria-hidden="true">›</span>
    </a>
    <button v-if="isAdmin" class="mobile-calc avatar-settings" @click="avatarEditor.open('user')">更换头像 <span>›</span></button>
    <a class="mobile-calc" href="/calculator">计算器 <span>›</span></a>
    <a class="mobile-calc" href="/bookmarks">收藏夹 <span>›</span></a>
    <button class="mobile-calc" @click="$emit('logout')">退出登录 · {{ user.username }}</button>
  </aside>
  <section>
    <header><button @click="drawer = !drawer" title="会话列表">☰</button>DeepSeek <small>共享聊天</small>
      <button v-if="active && isAdmin" class="clear-chat" :disabled="loading || !!pending || clearing" @click="clearHistory">{{ clearing ? '清除中…' : '清除聊天记录' }}</button>
      <button class="new" title="新建对话" @click="select(null)" :disabled="!!pending || clearing">＋</button>
    </header>
    <div class="log" ref="log" aria-live="polite">
      <div class="empty" v-if="!turns.length && !pending">
        <button class="avatar" :disabled="!isAdmin" title="更换 DeepSeek 头像" @click="avatarEditor.open('bot')"><Avatar role-name="bot" :src="images.bot"/></button>
        <strong>{{ loading ? '正在加载…' : '你好，我是 DeepSeek' }}</strong>
        <small>所有浏览器均可查看和继续这里的对话</small>
      </div>
      <template v-for="t in turns" :key="t.turn_no">
        <time>{{ date(t.created_at) }}</time>
        <article class="mine"><button class="avatar" :disabled="!isAdmin" title="更换我的头像" @click="avatarEditor.open('user')"><Avatar :src="images.user"/></button>
          <div><a v-if="t.has_image" :href="imageUrl(t)" target="_blank" rel="noopener"><img class="message-photo" loading="lazy" :src="imageUrl(t)" alt="查看聊天图片"></a>{{ t.question }}<button v-if="t.has_image" class="reuse-photo" :disabled="!!pending || processing || clearing || loading" @click="reusePhoto(t)">引用图片</button></div>
        </article>
        <article v-if="t.reply"><button class="avatar" :disabled="!isAdmin" title="更换 DeepSeek 头像" @click="avatarEditor.open('bot')"><Avatar role-name="bot" :src="images.bot"/></button><div>{{ t.reply }}</div></article>
      </template>
      <template v-if="pending">
        <article class="mine"><Avatar :src="images.user"/><div><img v-if="photo" class="message-photo" :src="photo" alt="正在发送的图片">{{ pending.message || '正在上传图片…' }}</div></article>
        <article><Avatar role-name="bot" :src="images.bot"/><div>{{ photo ? '正在分析图片…' : '正在回复…' }}</div></article>
      </template>
    </div>
    <footer>
      <p role="alert" v-if="voiceError || error || offline">{{ voiceError || error || offline }}</p>
      <p v-if="offerOffline" class="voice-pack">
        <button :disabled="installing" @click="installOffline">{{ installing ? '安装中…' : '安装普通话离线语言包' }}</button>
      </p>
      <p v-if="listening" role="status" class="listening">正在听，请说普通话。点击红色按钮结束。</p>
      <input hidden ref="picker" type="file" accept="image/jpeg,image/png,image/webp" @change="choosePhoto($event.target.files[0]); $event.target.value = ''">
      <div v-if="processing || (photo && !pending)" class="photo-preview">
        <span v-if="processing">正在处理图片…</span>
        <template v-else>
          <img :src="photo" alt="待发送图片">
          <span>发送后，图片将交给 DeepSeek 分析，并对所有聊天用户可见。可先遮挡个人信息。</span>
          <button title="移除图片" aria-label="移除图片" @click="restorePhoto()">×</button>
        </template>
      </div>
      <textarea ref="editor" rows="1" v-model="draft" placeholder="给 DeepSeek 发送消息" maxlength="8000" :readonly="!!pending" @keydown="keydown" @paste="pastePhoto"></textarea>
      <div>
        <small>Enter 发送，Shift + Enter 换行</small>
        <button class="upload" title="上传图片" aria-label="上传图片" :disabled="processing || !!pending || loading || clearing" @click="picker.click()">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
            <rect x="2.5" y="3.5" width="19" height="17" rx="3"/><circle cx="8" cy="9" r="2"/><path d="m3 18 5-5 4 4 5-6 4 5"/>
          </svg>
        </button>
        <button class="mic" :aria-pressed="listening" :disabled="!!pending || loading || clearing || installing"
          :title="listening ? '停止语音输入' : '语音输入（普通话）'" :aria-label="listening ? '停止语音输入' : '语音输入'" @click="toggleVoice">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">
            <rect v-if="listening" x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>
            <g v-else><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4M9 22h6"/></g>
          </svg>
        </button>
        <button class="send" :disabled="(!draft.trim() && !photo) || processing || !!pending || loading || clearing || listening" @click="send">发送</button>
      </div>
    </footer>
  </section>
  <AvatarEditor ref="avatarEditor" :images="images" @saved="savedAvatar"/>
</div>
</template>
