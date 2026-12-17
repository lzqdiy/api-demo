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
    if (options?.method === 'DELETE') {
      assert.equal(url, '/api/chat/abc')
      turns.length = 0
      return Response.json({deleted:2})
    }
    if (!turns.length) return Response.json([])
    if (options) {
      posted = JSON.parse(options.body)
      if (posted.message === '失败') return Response.json({detail:'余额不足'}, {status:502})
      turns.push({...turns[0], turn_no:2, question:posted.message, reply:'第二条回复'})
      return Response.json(turns[1])
    }
    return Response.json(url === '/api/chat'
      ? [{...turns.at(-1), title:'你好', preview:'最新消息'}] : turns)
  }
  await import('../dist' + document.querySelector('script').getAttribute('src'))
  t.after(() => document.querySelector('#app').__vue_app__.unmount())
  await wait(10)
  assert.match(document.querySelector('.log').textContent, /你好呀/)
  const input = document.querySelector('textarea')
  async function send(value) {
    input.value = value
    input.dispatchEvent(new window.Event('input'))
    await wait(0)
    document.querySelector('footer button').click()
    await wait(10)
  }
  await send('继续')
  assert.deepEqual(posted, {conversation_id:'abc', message:'继续'})
  assert.match(document.querySelector('.log').textContent, /第二条回复/)
  await send('失败')
  assert.equal(input.value, '失败')
  assert.equal(document.querySelector('[role=alert]').textContent, '余额不足')
  const clear = document.querySelector('.clear-chat')
  window.confirm = () => false
  clear.click()
  assert.equal(turns.length, 2)
  window.confirm = () => true
  clear.click()
  await wait(10)
  assert.equal(turns.length, 0)
  assert.equal(document.querySelectorAll('article').length, 0)
  assert.equal(document.querySelector('.clear-chat'), null)
  assert.equal(input.value, '失败')
})
