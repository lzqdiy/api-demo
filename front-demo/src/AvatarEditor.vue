<script setup>
import { request } from './auth.js'
import { computed, ref } from 'vue'
import Avatar from './Avatar.vue'

const props = defineProps({ images: Object })
const emit = defineEmits(['saved'])
const dialog = ref(), picker = ref(), role = ref('user')
const selected = ref(null), error = ref(''), busy = ref(false)
const preview = computed(() => selected.value ?? props.images[role.value])
function choose(name) {
  role.value = name
  selected.value = null
  error.value = ''
}
function open(name) {
  choose(name)
  dialog.value.showModal()
}
defineExpose({open})

async function prepare() {
  const file = picker.value.files[0]
  picker.value.value = ''
  if (!file) return
  error.value = ''
  if (file.size > 10 * 1024 * 1024 || !['image/jpeg','image/png','image/webp'].includes(file.type)) {
    error.value = '请选择 10 MB 以内的 JPG、PNG 或 WebP 图片'
    return
  }
  busy.value = true
  const url = URL.createObjectURL(file)
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    const side = Math.min(image.naturalWidth, image.naturalHeight)
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 256
    const ctx = canvas.getContext('2d')
    ctx.fillStyle = '#fff'
    ctx.fillRect(0, 0, 256, 256)
    ctx.drawImage(image, (image.naturalWidth-side)/2, (image.naturalHeight-side)/2,
      side, side, 0, 0, 256, 256)
    selected.value = canvas.toDataURL('image/jpeg', 0.85)
  } catch {
    error.value = '无法读取图片，请换一张试试'
  } finally {
    URL.revokeObjectURL(url)
    busy.value = false
  }
}
async function save() {
  busy.value = true
  try {
    const response = await request('/api/avatars/' + role.value, {
      method:'PUT', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({image: preview.value ? preview.value.split(',')[1] : null})
    })
    if (!response.ok) throw new Error()
    const {version} = await response.json()
    emit('saved', role.value, version)
    dialog.value.close()
  } catch {
    error.value = '头像保存失败，请稍后重试'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <dialog ref="dialog" class="avatar-editor" aria-label="更换头像" @cancel="busy && $event.preventDefault()">
    <h2>更换头像</h2>
    <div class="roles">
      <button v-for="(label, name) in {user:'我',bot:'DeepSeek'}" :key="name"
        :aria-pressed="role === name" :disabled="busy" @click="choose(name)">{{ label }}</button>
    </div>
    <Avatar :role-name="role" :src="preview"/>
    <input hidden type="file" ref="picker" accept="image/jpeg,image/png,image/webp" @change="prepare">
    <button class="pick" :disabled="busy" @click="picker.click()">选择图片</button>
    <button :disabled="busy || !preview" @click="selected = ''; error = ''">恢复默认</button>
    <p>图片将居中裁剪，保存后所有人可见</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="actions">
      <button :disabled="busy" @click="dialog.close()">取消</button>
      <button :disabled="busy || preview === images[role]" @click="save">保存</button>
    </div>
  </dialog>
</template>

<style scoped>
dialog{width:min(340px,92vw);border:0;border-radius:16px;padding:22px;text-align:center;color:#25272b}
dialog::backdrop{background:#10182066}
h2{font-size:18px;margin:0 0 16px}
.roles,.actions{display:flex;background:#f1f2f4;border-radius:9px;padding:3px}
button{min-height:40px;padding:0 10px;border-radius:7px}
button:disabled{opacity:.45}
.roles button,.actions button{flex:1}
[aria-pressed=true]{background:white;color:#00874a}
.portrait,.avatar-image,.bot{display:block;width:112px;height:112px;border-radius:18px;margin:20px auto 6px}
.pick{color:#00874a}
p{color:#747881;font-size:12px;margin:4px 0 18px}
[role=alert]{color:#bc3434}
.actions{padding:0;gap:12px;background:none}
.actions button{background:#f1f2f4}
.actions button:last-child{background:#07ad61;color:white}
</style>
