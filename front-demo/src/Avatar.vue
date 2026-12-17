<script setup>
defineProps({ roleName: String, src: String })
</script>

<template>
  <img v-if="src" class="avatar-image" :src="src" alt="">
  <svg v-else-if="roleName === 'bot'" class="bot" aria-hidden="true"><use href="#whale"/></svg>
  <span v-else class="portrait" aria-hidden="true"></span>
</template>
