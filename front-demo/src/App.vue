<script setup>
import { ref } from 'vue'

const a = ref('')
const b = ref('')
const result = ref(null)
const error = ref('')
const loading = ref(false)

function resetOutput() {
  result.value = null
  error.value = ''
}

async function add() {
  if (loading.value) return
  resetOutput()
  const values = [a.value.trim(), b.value.trim()]
  if (!values.every(value => /^[+-]?\d+$/.test(value))) {
    error.value = '请在两个输入框中都填写整数。'
    return
  }
  if (!values.every(value => Number.isSafeInteger(Number(value)))) {
    error.value = '输入的整数过大，请减小数值。'
    return
  }
  loading.value = true
  try {
    const query = new URLSearchParams({ a: values[0], b: values[1] })
    const response = await fetch('/add?' + query, { signal: AbortSignal.timeout(10000) })
    if (!response.ok) throw new Error()
    const data = await response.json()
    if (!Number.isSafeInteger(data.result)) {
      error.value = '结果超出可精确显示的整数范围。'
      return
    }
    result.value = data.result
  } catch {
    error.value = '无法获取结果，请确认 API 服务已启动后重试。'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main>
    <header>
      <svg viewBox="0 0 56 56" aria-hidden="true">
        <rect x="6" y="3" width="44" height="50" rx="10" fill="#bba6ff"/>
        <rect x="13" y="10" width="30" height="12" rx="3" fill="#fffdf6"/>
        <path d="M15 31h6m-3-3v6m13-3h8M15 41h6m10-2h8m-8 5h8"/>
      </svg>
      <div><h1>加法计算器</h1><p>输入两个整数，计算它们的和。</p></div>
    </header>
    <form @submit.prevent="add" @input="resetOutput">
      <div class="inputs">
        <label>参数 A<input v-model="a" :readonly="loading" placeholder="例如 10" autocomplete="off"></label>
        <span aria-hidden="true">+</span>
        <label>参数 B<input v-model="b" :readonly="loading" placeholder="例如 20" autocomplete="off"></label>
      </div>
      <button :disabled="loading">{{ loading ? '计算中…' : 'Add' }}</button>
    </form>
    <div class="answer" aria-live="polite">
      <span>计算结果</span><output>{{ result ?? '—' }}</output>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </main>
</template>
