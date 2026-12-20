import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { setTimeout as wait } from 'node:timers/promises'
import { JSDOM } from 'jsdom'

test('login gate, member controls, logout and expired session', async t => {
  const { window } = new JSDOM(await readFile('dist/index.html', 'utf8'), { url: 'http://localhost/' })
  t.after(() => window.close())
  for (const key of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'SVGElement', 'MutationObserver']) {
    globalThis[key] = window[key]
  }
  let expired = false
  const calls = []
  globalThis.fetch = async (path, options) => {
    calls.push(path)
    if (options?.method === 'POST') assert.equal(options.headers['X-App-Request'], '1')
    if (path === '/api/auth/logout') return Response.json({ok:true})
    if (path === '/api/auth/login' && JSON.parse(options.body).password === 'correct') {
      return Response.json({username:'member',role:'user'})
    }
    if (path === '/api/chat' && !expired) return Response.json([])
    return Response.json({detail:'请重新登录'}, {status:401})
  }
  const select = selector => document.querySelector(selector)
  await import('../dist' + select('script').getAttribute('src'))
  t.after(() => select('#app').__vue_app__.unmount())
  await wait(10)
  assert.deepEqual(calls, ['/api/auth/me'])
  async function submit(password) {
    for (const [field, value] of [['username','member'], ['current-password',password]]) {
      const input = select('[autocomplete=' + field + ']')
      input.value = value
      input.dispatchEvent(new window.Event('input'))
    }
    select('form').dispatchEvent(new window.Event('submit', {cancelable:true}))
    await wait(10)
  }
  await submit('wrong')
  assert.ok(select('[role=alert]'))
  await submit('correct')
  assert.ok(select('.log'))
  assert.ok(select('nav .avatar').disabled)
  assert.equal(select('a[href="/users"]'), null)
  select('.logout').click()
  await wait(10)
  assert.equal(calls.at(-1), '/api/auth/logout')
  assert.ok(select('form'))
  expired = true
  await submit('correct')
  assert.ok(select('form'))
  assert.equal(select('.log'), null)
})
