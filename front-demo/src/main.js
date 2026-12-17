import { createApp } from 'vue'
import Calculator from './App.vue'
import Chat from './Chat.vue'
import calculatorStyle from './style.css?inline'
import chatStyle from './chat.css?inline'

const calculator = window.location.pathname === '/calculator'
if (calculator) document.title = '加法计算器'
const style = document.createElement('style')
style.textContent = calculator ? calculatorStyle : chatStyle
document.head.append(style)
createApp(calculator ? Calculator : Chat).mount('#app')
