import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { setTimeout as wait } from 'node:timers/promises'
import { JSDOM } from 'jsdom'

test('shared chat restores history, sends a follow-up and retains failed drafts', async t => {
  const { window } = new JSDOM(await readFile('dist/index.html', 'utf8'), { url: 'http://localhost/' })
  t.after(() => window.close())
  for (const name of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'SVGElement', 'MutationObserver']) {
    globalThis[name] = window[name]
  }
  const turns = [{ turn_no: 1, question: '你好', reply: '你好呀', conversation_id: 'abc', created_at: new Date() }]
  let posted
  globalThis.fetch = async (url, options) => {
    if (url === '/api/auth/me') return Response.json({username:'test', role:'admin'})
    if (url === '/api/chat/abc/3/image') return new Response('photo', {headers:{'Content-Type':'image/jpeg'}})
    if (options?.method === 'DELETE') {
      assert.equal(url, '/api/chat/abc')
      turns.length = 0
      return Response.json({deleted:2})
    }
    if (!turns.length) return Response.json([])
    if (options) {
      posted = JSON.parse(options.body)
      if (posted.message === '失败') return Response.json({detail:'余额不足'}, {status:502})
      turns.push({...turns[0], turn_no:turns.length+1, question:posted.message,
        has_image:!!posted.image, reply:posted.message ? '第二条回复' : ''})
      return Response.json(turns.at(-1))
    }
    return Response.json(url === '/api/chat'
      ? [{...turns.at(-1), title:'你好', preview:'最新消息'}] : turns)
  }
  await import('../dist' + document.querySelector('script').getAttribute('src'))
  t.after(() => document.querySelector('#app').__vue_app__.unmount())
  await wait(10)
  assert.match(document.querySelector('.log').textContent, /你好呀/)
  for (const menu of ['nav', 'aside']) {
    const entry = document.querySelector(menu + ' a[href="/calculator"]').nextElementSibling
    assert.equal(entry.getAttribute('href'), '/bookmarks')
  }
  assert.equal(document.querySelector('.bookmark-dialog'), null)
  for (const menu of ['nav', 'aside']) {
    const link = document.querySelector(menu + ' a[href="/users"]')
    assert.equal(link.target, '')
    assert.equal(link.getAttribute('aria-label'), '用户管理')
    assert.ok(link.querySelector('svg use[href="#users-icon"]'))
    if (menu === 'nav') assert.equal(link.title, '用户管理')
  }
  const input = document.querySelector('textarea')
  const mic = document.querySelector('.mic')
  mic.click()
  await wait(0)
  assert.match(document.querySelector('[role=alert]').textContent, /不支持语音输入/)
  let session
  window.webkitSpeechRecognition = class {
    start() { session = this }
    stop() { this.onend() }
    abort() { this.onend() }
  }
  input.value = '原文'
  input.dispatchEvent(new window.Event('input'))
  mic.click()
  await wait(0)
  assert.equal(session.lang, 'zh-CN')
  assert.equal(document.querySelector('.send').disabled, true)
  session.onresult({resultIndex:0, results:[{isFinal:true, 0:{transcript:'你好'}}]})
  mic.click()
  await wait(0)
  assert.equal(input.value, '原文你好')
  assert.equal(posted, undefined)
  mic.click()
  session.onerror({error:'not-allowed'})
  await wait(0)
  assert.match(document.querySelector('[role=alert]').textContent, /麦克风权限/)
  assert.equal(input.value, '原文你好')
  mic.click()
  session.onerror({error:'network'})
  await wait(0)
  assert.match(document.querySelector('[role=alert]').textContent, /Win \+ H/)
  window.webkitSpeechRecognition.available = async () => 'downloadable'
  window.webkitSpeechRecognition.install = async options => options.langs[0] === 'zh-CN'
  mic.click()
  session.onerror({error:'network'})
  await wait(0)
  document.querySelector('.voice-pack button').click()
  await wait(0)
  mic.click()
  assert.equal(session.processLocally, true)
  session.onresult({resultIndex:0, results:[{isFinal:true, 0:{transcript:'离线'}}]})
  session.onend()
  await wait(0)
  assert.equal(input.value, '原文你好离线')
  assert.equal(posted, undefined)
  async function send(value) {
    input.value = value
    input.dispatchEvent(new window.Event('input'))
    await wait(0)
    document.querySelector('.send').click()
    await wait(10)
  }
  await send('继续')
  assert.deepEqual(posted, {conversation_id:'abc', message:'继续'})
  assert.match(document.querySelector('.log').textContent, /第二条回复/)
  globalThis.createImageBitmap = async () => ({ width: 2000, height: 1000, close() {} })
  window.HTMLCanvasElement.prototype.getContext = () => ({ fillRect() {}, drawImage() {} })
  window.HTMLCanvasElement.prototype.toDataURL = () => 'data:image/jpeg;base64,/9j/4P/Z'
  async function pasteImage() {
    const event = new window.Event('paste')
    Object.defineProperty(event, 'clipboardData', {value:{files:[{type:'image/png', size:128}]}})
    input.dispatchEvent(event)
    await wait(0)
  }
  await pasteImage()
  assert.ok(document.querySelector('.photo-preview img'))
  document.querySelector('.photo-preview button').click()
  await wait(0)
  assert.equal(document.querySelector('.photo-preview'), null)
  await pasteImage()
  await send('')
  assert.equal(posted.image, '/9j/4P/Z')
  assert.equal(document.querySelector('.message-photo').getAttribute('src'), '/api/chat/abc/3/image')
  document.querySelector('.reuse-photo').click()
  await wait(10)
  assert.match(document.querySelector('.photo-preview').textContent, /DeepSeek 分析/)
  await send('失败')
  assert.equal(posted.image, '/9j/4P/Z')
  assert.ok(document.querySelector('.photo-preview img'))
  assert.equal(input.value, '失败')
  assert.equal(document.querySelector('[role=alert]').textContent, '余额不足')
  const clear = document.querySelector('.clear-chat')
  window.confirm = () => false
  clear.click()
  assert.equal(turns.length, 3)
  window.confirm = () => true
  clear.click()
  await wait(10)
  assert.equal(turns.length, 0)
  assert.equal(document.querySelectorAll('article').length, 0)
  assert.equal(document.querySelector('.clear-chat'), null)
  assert.equal(input.value, '失败')
})
