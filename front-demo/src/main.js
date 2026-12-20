import Login from './Login.vue'
import { createApp, h } from 'vue'
import Calculator from './App.vue'
import Chat from './Chat.vue'
import calculatorStyle from './style.css?inline'
import chatStyle from './chat.css?inline'
import Bookmarks from './Bookmarks.vue'

import UserManager from './UserManager.vue'

const pages = {
  '/bookmarks': [Bookmarks, '共享收藏夹'],
  '/calculator': [Calculator, '计算器'],
  '/users': [UserManager, '用户管理'],
}
const [page, title] = pages[window.location.pathname] ?? [Chat, 'DeepSeek · 共享聊天']
document.title = title
const style = document.createElement('style')
style.textContent = page === Chat ? chatStyle : calculatorStyle
document.head.append(style)
createApp({ render: () => h(Login, null, { default: ({ logout }) => h(page, { onLogout: logout }) }) }).mount('#app')
