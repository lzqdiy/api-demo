<script setup>
import { ref, computed, onMounted } from 'vue'
import { request, user } from './auth.js'

defineEmits(['logout'])
const rows = ref([]), search = ref(''), busy = ref(false)
const mode = ref(''), name = ref(''), role = ref('user'), password = ref(''), repeat = ref('')
const error = ref(''), notice = ref('')
const defaults = ref({}), limits = ref({})
const periods = { minute: '每分钟', daily: '每日', monthly: '每月' }
const titles = { limits: '设置额度', create: '新建用户', password: '重置密码', role: '修改角色', remove: '删除用户' }
const filtered = computed(() => rows.value.filter(item =>
  item.username.toLowerCase().includes(search.value.trim().toLowerCase())))
const needsPassword = computed(() => ['create','password'].includes(mode.value))
const label = value => value === 'admin' ? '管理员' : '普通用户'

async function api(path = '', body) {
  const response = await request('/api/auth/users' + path, {
    signal: AbortSignal.timeout(15000),
    ...(body ? { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body) } : {})
  })
  const data = await response.json()
  if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : '请检查用户名和密码格式')
  return data
}
function edit(action = '', item) {
  mode.value = action
  name.value = item?.username || ''
  role.value = item?.role || 'user'
  if (action === 'limits') {
    limits.value = Object.fromEntries(Object.keys(periods).map(key => [key, item[key] ?? '']))
  }
  if (action === 'role') role.value = role.value === 'admin' ? 'user' : 'admin'
  password.value = repeat.value = error.value = notice.value = ''
}
async function load() {
  busy.value = true
  error.value = ''
  try {
    const data = await api('/limits')
    defaults.value = data.defaults
    rows.value = data.users
  }
  catch (e) { error.value = '读取用户失败，请刷新。' + e.message }
  finally { busy.value = false }
}
onMounted(() => {
  if (user.value.role === 'admin') load()
})

async function save() {
  if (busy.value) return
  if (needsPassword.value && password.value !== repeat.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  const body = { username: name.value }
  if (mode.value === 'limits') {
    for (const key of Object.keys(periods)) {
      const value = limits.value[key]
      if (value !== '' && (!Number.isInteger(value) || value < 1 || value > 2147483647)) {
        error.value = periods[key] + '额度应为正整数，或留空使用默认值'
        return
      }
      body[key] = value === '' ? null : value
    }
  }
  if (needsPassword.value) body.password = password.value
  if (['create','role'].includes(mode.value)) body.role = role.value
  busy.value = true
  error.value = ''
  try {
    await api(mode.value === 'create' ? '' : '/' + mode.value, body)
    if (mode.value === 'password' && name.value === user.value.username) {
      user.value = null
      return
    }
    if (mode.value !== 'limits') search.value = ''
    const message = titles[mode.value] + '成功 · ' + name.value
    edit()
    notice.value = message
    await load()
  } catch (e) { error.value = e.message }
  finally { busy.value = false }
}
</script>

<template>
  <main class="users">
    <div class="bar">
      <a class="return-chat" href="/">← 返回聊天</a>
      <button class="signout" @click="$emit('logout')">退出登录</button>
    </div>
    <h1>{{ titles[mode] || '用户管理' }}</h1>
    <p v-if="user.role !== 'admin'" role="alert">只有管理员可以管理用户。</p>
    <template v-else>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="notice" role="status">{{ notice }}</p>
      <template v-if="!mode">
        <div class="bar">
          <input type="search" v-model="search" placeholder="搜索用户名" aria-label="搜索用户名">
          <button :disabled="busy" @click="load">刷新</button>
          <button class="primary" :disabled="busy" @click="edit('create')">新建用户</button>
        </div>
        <p v-if="busy">正在读取用户…</p>
        <p v-else-if="!filtered.length && !error">没有匹配的用户</p>
        <ul v-else>
          <li v-for="item in filtered" :key="item.username">
            <div class="identity"><strong>{{ item.username }}</strong>
              <small v-if="item.username === user.username">（我）</small>
              <span :class="{admin:item.role==='admin'}">{{ label(item.role) }}</span>
              <div class="summary">
                <small v-for="(title,key) in periods" :key="key" :class="{custom:item[key]!=null}">
                  {{ title }} {{ item[key] ?? defaults[item.role][key] }} 次
                </small>
              </div>
            </div>
            <div>
              <button class="quota" @click="edit('limits',item)">设置额度</button>
              <button @click="edit('password',item)">重置密码</button>
              <template v-if="item.username !== user.username">
                <button @click="edit('role',item)">修改角色</button>
                <button class="danger" @click="edit('remove',item)">删除</button>
              </template>
            </div>
          </li>
        </ul>
      </template>
      <form v-else @submit.prevent="save">
        <template v-if="mode==='limits'">
          <p>为「{{ name }}」设置 DeepSeek 调用次数。留空沿用{{ label(role) }}默认值，保存后立即生效，已用次数保留。</p>
          <div class="limits">
            <label v-for="(title,key) in periods" :key="key">{{ title }}上限（次）
              <input v-model.number="limits[key]" :name="key" type="number" min="1" max="2147483647" step="1"
                inputmode="numeric" :disabled="busy" :placeholder="'默认 ' + defaults[role][key]">
              <small>默认 {{ defaults[role][key] }} 次</small>
            </label>
          </div>
          <small>每分钟按最近 60 秒计算。每日和每月按日本时间零点重置。</small>
          <button class="restore" type="button" :disabled="busy" @click="limits = { minute:'', daily:'', monthly:'' }">恢复角色默认值</button>
        </template>
        <template v-else-if="mode==='create'">
          <label>用户名<input v-model.trim="name" required maxlength="64" autocomplete="off" placeholder="最多 64 个字符，不含空格"></label>
          <label>角色<select v-model="role"><option value="user">普通用户</option><option value="admin">管理员</option></select></label>
        </template>
        <p v-else-if="mode==='remove'">确定删除「{{ name }}」？账号将立即退出，无法恢复。共享聊天和收藏夹会保留。</p>
        <p v-else-if="mode==='role'">确定将「{{ name }}」改为{{ label(role) }}？该用户需要重新登录。</p>
        <p v-else>将为「{{ name }}」重置密码。该账号的所有设备都需要重新登录。</p>
        <p v-if="role==='admin' && (mode==='create' || mode==='role')">管理员可管理其他账号、清除共享对话和修改头像。</p>
        <template v-if="needsPassword">
          <label>新密码<input v-model="password" type="password" required minlength="12" maxlength="256" autocomplete="new-password" placeholder="12–256 个字符"></label>
          <label>确认密码<input v-model="repeat" type="password" required maxlength="256" autocomplete="new-password"></label>
        </template>
        <div class="actions">
          <button type="button" :disabled="busy" @click="edit()">取消</button>
          <button :class="mode==='remove' ? 'remove' : 'primary'" :disabled="busy">{{ busy ? '处理中…' : mode === 'limits' ? '保存额度' : '确认' + titles[mode] }}</button>
        </div>
      </form>
    </template>
  </main>
</template>

<style scoped>
.users{width:min(100%,860px);overflow-wrap:anywhere}
.bar,li,.actions{display:flex;align-items:center;justify-content:space-between;gap:10px}
.return-chat{margin:0}
h1{margin:24px 0 18px}
button{width:auto;height:auto;padding:8px 12px;font-size:14px;white-space:nowrap;background:#eee8ff;box-shadow:0 2px #242238}
button:hover{background:#ddd2ff}
.primary{background:#bdaaff}
.primary:hover{background:#af97ff}
.danger,.remove{background:#ffe5e3;color:#982839}
.danger:hover,.remove:hover{background:#ffc9c5}
ul{padding:0;margin:20px 0 0}
li{flex-wrap:wrap;border-top:1px solid #dedbe9;padding:16px 0}
li:last-child{padding-bottom:0}
li>div:last-child{display:flex;flex-wrap:wrap;gap:8px}
.identity{flex:1;min-width:min(100%,270px)}
.summary{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:8px;color:#68667a}
.custom{color:#17664d;font-weight:700}
.quota{background:#dff6df}
.limits{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.limits small{display:block;margin-top:6px;font-weight:400;color:#68667a}
.restore{display:block;margin-top:16px}
span{display:inline-block;font-size:12px;padding:3px 7px;background:#eee8ff;border-radius:6px;margin-left:8px}
.admin,[role=status]{color:#17664d;background:#dff6df}
p{line-height:1.7;padding:10px;border-radius:8px;background:#f4f2fa;margin:12px 0}
[role=alert]{color:#982839;background:#ffe5e3}
label{display:block;margin:16px 0}
input,select{padding:10px;width:100%;height:44px;border:2px solid #242238;border-radius:12px;background:white;font:inherit;font-size:16px;margin:0}
input:focus,select:focus{outline:3px solid #bdaaff}
label input,select{margin-top:6px}
.actions{justify-content:flex-end;margin-top:20px}
@media(max-width:520px){
  .limits{grid-template-columns:1fr;gap:0}
  .limits label{margin:10px 0}
  .bar{flex-wrap:wrap}
  input[type=search]{flex-basis:100%}
  li{display:block}
  .identity{margin-bottom:10px}
  button{padding:8px}
}
</style>
