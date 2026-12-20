<script setup>
import { request } from './auth.js'
defineEmits(['logout'])
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { evaluate, format, transform } from './calculator.js'

const keys = ['AC', '(', ')', '⌫', '%', '√', 'x²', '÷', '7', '8', '9', '×',
  '4', '5', '6', '-', '1', '2', '3', '+', '±', '0', '.', '=']
const tools = ['MC', 'MR', 'M+', 'M-', '1/x']
const labels = { AC: '全部清除', '⌫': '退格', '±': '切换正负', 'x²': '平方', '√': '平方根',
  '1/x': '倒数', MC: '清除记忆', MR: '读取记忆', 'M+': '记忆加', 'M-': '记忆减' }
const expression = ref(''), result = ref(''), memory = ref('')
const error = ref(''), notice = ref(''), restored = ref(false)
const undo = []
const display = computed(() => {
  if (result.value) return result.value
  try { return format(evaluate(expression.value || '0')) } catch { return '…' }
})
let touched = false
let saves = Promise.resolve()

async function restore() {
  try {
    const response = await request('/calculations/last', { cache: 'no-store', signal: AbortSignal.timeout(8000) })
    if (!response.ok) throw Error()
    const last = await response.json()
    if (last && !touched) {
      expression.value = last.formula.replaceAll(' ', '')
      result.value = String(last.result)
      restored.value = true
    }
  } catch {
    if (!touched) notice.value = '无法读取上次计算，仍可正常使用。'
  }
}

function save(formula, value) {
  // Keep writes in order even when the user calculates faster than the network.
  saves = saves.then(async () => {
    try {
      const response = await request('/calculations', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ formula, result: value }), signal: AbortSignal.timeout(8000),
      })
      if (!response.ok) throw Error()
      notice.value = ''
    } catch {
      notice.value = '结果已计算，但未能保存。'
    }
  })
}

function press(key) {
  touched = true
  restored.value = false
  error.value = ''
  let s = expression.value
  try {
    if (key === 'AC') {
      expression.value = result.value = notice.value = ''
      undo.length = 0
      return
    }
    if (key === 'MC') { memory.value = ''; return }
    if (key === 'M+' || key === 'M-') {
      const value = evaluate(result.value || s || '0')
      const stored = evaluate(memory.value || '0')
      memory.value = format(key === 'M+' ? stored.plus(value) : stored.minus(value))
      return
    }
    if (key === '=') {
      if (!s || result.value) return
      result.value = format(evaluate(s))
      save(s, result.value)
      undo.length = 0
      return
    }
    if (result.value) {
      s = /^[0-9.(]$/.test(key) || key === 'MR' ? '' : result.value
      undo.length = 0
    }
    const previous = s
    const complete = /[0-9.)²%]$/.test(s)
    if (key === '⌫') {
      s = undo.pop() ?? (s.includes('e') ? '' : s.slice(0, -1))
    } else if (/^\d$/.test(key) || key === '.') {
      if (/[)²%]$/.test(s)) s += '×'
      const tail = s.match(/\d+\.?\d*$/)?.[0]
      if (key === '.') {
        if (tail?.includes('.')) return
        s += tail ? '.' : '0.'
      } else s = tail === '0' ? s.slice(0, -1) + key : s + key
    } else if (key === '(') {
      s += complete ? '×(' : '('
    } else if (key === ')') {
      if (!complete || s.split('(').length <= s.split(')').length) return
      s += ')'
    } else if (key === 'MR') {
      if (!memory.value) return
      s += (complete ? '×' : '') + '(' + memory.value + ')'
    } else if (key === '%') {
      if (!complete || s.endsWith('%')) return
      s += '%'
    } else if (['+', '-', '×', '÷'].includes(key)) {
      if (complete) s += key
      else if (key === '-' && !s.endsWith('-')) s += '-'
      else if (/[0-9.)²%][+×÷-]$/.test(s)) s = s.slice(0, -1) + key
      else return
    } else if (!complete && key === '√') {
      s += '√('
    } else if (!complete && key === '±') {
      s = s.endsWith('-') ? s.slice(0, -1) : s + '-'
    } else {
      s = transform(s, key)
    }
    if (s.length > 160) throw Error('算式过长，请先计算当前结果')
    if (key !== '⌫') undo.push(previous)
    expression.value = s
    result.value = ''
  } catch (e) {
    error.value = e.message
  }
}

function keyboard(event) {
  if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing) return
  if (event.key === 'Enter' && event.target.matches?.('a,button:focus-visible')) return
  const mapped = { '*': '×', '/': '÷', Enter: '=', Escape: 'AC', Backspace: '⌫', Delete: 'AC', '^': 'x²' }
  const key = mapped[event.key] || event.key
  if (!keys.includes(key)) return
  event.preventDefault()
  press(key)
}
onMounted(() => { window.addEventListener('keydown', keyboard); restore() })
onUnmounted(() => window.removeEventListener('keydown', keyboard))
</script>

<template>
  <main class="calculator">
    <div class="top">
      <a class="return-chat" href="/"><span aria-hidden="true">←</span> 返回聊天</a>
      <button class="signout" @click="$emit('logout')">退出登录</button>
      <h1>计算器</h1>
    </div>
    <div class="screen">
      <div class="status"><span>{{ restored ? '上次计算' : result ? '计算结果' : '当前算式' }}</span>
        <span v-if="memory">M · {{ memory }}</span>
      </div>
      <div class="formula">{{ expression || '0' }}{{ result ? ' =' : '' }}</div>
      <output aria-live="polite" :class="{ compact: display.length > 12 }">{{ display }}</output>
    </div>
    <p v-if="error || notice" role="alert">{{ error || notice }}</p>
    <div class="memory">
      <button v-for="key in tools" :key="key" :title="labels[key]" :disabled="!memory && ['MC','MR'].includes(key)" @click="press(key)">{{ key }}</button>
    </div>
    <div class="keypad">
      <button v-for="key in keys" :key="key" :title="labels[key]" :data-key="key"
        :class="{ number: /^[0-9.]$/.test(key), operator: ['÷','×','-','+'].includes(key) }"
        @click="press(key)">{{ key === '-' ? '−' : key }}</button>
    </div>
  </main>
</template>

<style scoped>
.calculator { width: min(100%, 418px); padding: clamp(16px, 4vw, 26px) }
.top { flex-wrap: wrap; gap: 6px }
.top, .status { display: flex; align-items: center; justify-content: space-between }
.return-chat { margin: 0 }
h1 { font-size: 21px }
.screen { margin-top: 18px; padding: 12px 16px; background: #e3f6e5; border: 2px solid; border-radius: 15px; text-align: right; overflow-wrap: anywhere; font-variant-numeric: tabular-nums }
.status { font-size: 12px; font-weight: 600; color: #396249; gap: 6px }
.formula { margin: 6px 0; font-size: 17px; min-height: 24px; color: #456152 }
output { display: block; font-size: clamp(26px, 8vw, 38px); line-height: 1.2 }
.compact { font-size: 23px }
.memory, .keypad { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px 10px }
.memory { grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 4px; margin: 8px 0 }
button { padding: 0; height: clamp(42px, 6.6svh, 58px); background: #eee8ff; font-size: 21px; box-shadow: 0 3px #242238 }
.memory button { height: 36px; background: transparent; border: 0; box-shadow: none; font-size: 15px }
.memory button:disabled { opacity: .38; cursor: default }
.number { background: white }
.operator { background: #c9b7ff; font-size: 25px }
[data-key="AC"] { background: #ffd3c8; font-size: 17px }
[data-key="="] { background: #242238; color: white; box-shadow: 0 3px #9383ca }
button:enabled:hover { filter: brightness(.94) }
button:enabled:active { transform: translateY(2px); box-shadow: none }
[role="alert"] { color: #a12735 }
@media (max-height: 700px) {
  .keypad { gap: 8px }
  .memory { margin: 4px 0 }
  .screen { margin-top: 10px; padding: 8px 12px }
}
</style>
