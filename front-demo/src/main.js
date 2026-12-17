import { createApp } from 'vue'
import Calculator from './App.vue'
import Chat from './Chat.vue'
import calculatorStyle from './style.css?inline'
import chatStyle from './chat.css?inline'
import Bookmarks from './Bookmarks.vue'

const path = window.location.pathname
const page = path === '/bookmarks' ? Bookmarks : path === '/calculator' ? Calculator : Chat
if (page === Bookmarks) document.title = '共享收藏夹'
if (page === Calculator) document.title = '加法计算器'
const style = document.createElement('style')
style.textContent = page === Chat ? chatStyle : calculatorStyle
document.head.append(style)
createApp(page).mount('#app')
