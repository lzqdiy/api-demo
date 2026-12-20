<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { request, user } from './auth.js'

const username = ref(''), password = ref(''), error = ref('')
const busy = ref(true)
let version = 0
const channel = window.BroadcastChannel ? new window.BroadcastChannel('app-session') : null
if (channel) channel.onmessage = () => { version++; user.value = null; busy.value = false }

async function identify(credentials) {
  const id = ++version
  busy.value = true
  error.value = ''
  try {
    const options = credentials ? {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(credentials)
    } : {}
    const response = await request('/api/auth/' + (credentials ? 'login' : 'me'),
      { ...options, signal: AbortSignal.timeout(10000) })
    const data = await response.json()
    if (id !== version) return
    if (response.ok) {
      user.value = data
      password.value = ''
      if (credentials) channel?.postMessage('changed')
    } else if (credentials || response.status !== 401) {
      error.value = typeof data.detail === 'string' ? data.detail : '请检查用户名和密码'
    }
  } catch {
    if (id === version) error.value = '暂时无法连接服务器，请稍后重试'
  } finally {
    if (id === version) busy.value = false
  }
}
async function logout() {
  if (busy.value) return
  busy.value = true
  try {
    const response = await request('/api/auth/logout', { method: 'POST', signal: AbortSignal.timeout(10000) })
    if (!response.ok) throw Error()
    user.value = null
    channel?.postMessage('changed')
  } catch {
    window.alert('退出失败，请检查网络后重试')
  } finally {
    busy.value = false
  }
}
function resume(event) {
  if (event.persisted) { user.value = null; identify() }
}
onMounted(() => { identify(); window.addEventListener('pageshow', resume) })
onUnmounted(() => { channel?.close(); window.removeEventListener('pageshow', resume) })
</script>

<template>
  <slot v-if="user" :logout="logout" />
  <div v-else class="signin">
    <form @submit.prevent="identify({username, password})">
      <div class="mark" aria-hidden="true">•••</div>
      <h1>登录共享空间</h1>
      <p>登录后，所有成员都能查看聊天记录和收藏夹。</p>
      <label>用户名<input v-model.trim="username" autocomplete="username" required maxlength="64" :disabled="busy"></label>
      <label>密码<input v-model="password" type="password" autocomplete="current-password" required maxlength="256" :disabled="busy"></label>
      <div v-if="error" role="alert">{{ error }}</div>
      <button :disabled="busy">{{ busy ? '正在验证…' : '登录' }}</button>
    </form>
  </div>
</template>

<style scoped>
.signin{display:grid;place-items:center;width:100%;padding:20px;background:#f1f6f4;color:#192e2a;position:fixed;inset:0;overflow:auto;min-height:0}
form{width:min(380px,100%);padding:32px;background:white;border:1px solid #dce6e2;border-radius:20px;box-shadow:0 14px 50px #1939290e}
.mark{background:#08795b;color:white;border-radius:13px 13px 13px 3px;width:42px;text-align:center;line-height:38px;letter-spacing:2px}
h1{font-size:24px;margin:20px 0 6px}
p{font-size:14px;color:#586966;line-height:1.6;margin:0 0 24px}
label{display:block;font-size:14px;margin:16px 0}
input,button{display:block;width:100%;border:1px solid #bccbc6;padding:12px;border-radius:9px;margin-top:7px;font-size:16px;background:white;color:inherit;box-shadow:none}
button{background:#08795b;color:white;border:0;margin-top:24px;font-weight:600}
button:disabled{opacity:.6}
[role=alert]{color:#ab322d}
</style>
