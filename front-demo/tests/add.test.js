import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { setTimeout as wait } from 'node:timers/promises'
import { JSDOM } from 'jsdom'

test('Calculator keypad, keyboard and persistence', async t => {
  const { preview } = await import('vite')
  const server = await preview({ preview: { port: 0 } })
  t.after(() => server.close())
  const url = server.resolvedUrls.local[0]
  const { window } = new JSDOM(await readFile('dist/index.html', 'utf8'), { url: url + 'calculator' })
  t.after(() => window.close())
  for (const name of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'SVGElement', 'MutationObserver']) {
    globalThis[name] = window[name]
  }
  const request = globalThis.fetch
  const calls = []
  let cookie = ''
  const login = process.env.TEST_USERNAME
  let saved = null
  let session = ''
  if (login) {
    const response = await request(new URL('/api/auth/login', url), {
      method:'POST', headers:{'Content-Type':'application/json','X-App-Request':'1'},
      body: JSON.stringify({username:login,password:process.env.TEST_PASSWORD})
    })
    assert.equal(response.status, 200)
    session = response.headers.get('set-cookie').split(';')[0]
    t.after(() => request(new URL('/api/auth/logout', url), {
      method:'POST', headers:{cookie:session,'X-App-Request':'1'}
    }))
  }
  globalThis.fetch = async (path, options) => {
    if (path === '/api/auth/me' && !login) return Response.json({username:'test', role:'user'})
    if (path !== '/api/auth/me') calls.push(path)
    if (!login) {
      if (path === '/calculations') {
        assert.equal(options.headers['X-App-Request'], '1')
        saved = JSON.parse(options.body)
        cookie = 'calculator_id=test'
      }
      return Response.json(saved)
    }
    const response = await request(new URL(path, url), {
      ...options, headers: { ...options.headers, cookie: [session, cookie].filter(Boolean).join('; ') },
    })
    const updated = response.headers.get('set-cookie')
    if (updated) cookie = updated.split(';')[0]
    return response
  }
  const script = document.querySelector('script[type=module]').getAttribute('src')
  const output = () => document.querySelector('output').textContent
  const click = key => [...document.querySelectorAll('button')].find(b =>
    b.dataset.key === key || b.textContent === key).click()
  const sequence = async (...keys) => {
    for (const key of keys) { click(key); await wait(0) }
    return output()
  }
  await import('../dist' + script)
  for (let i = 0; !document.querySelector('output') && i < 100; i++) await wait(50)
  assert.equal(document.querySelector('a.return-chat').href, url)
  assert.equal(await sequence('2', '+', '3', '×', '4'), '14')
  assert.equal(await sequence('AC', '(', '2', '+', '3', ')', '×', '4'), '20')
  assert.equal(await sequence('AC', '.', '1', '+', '.', '2'), '0.3')
  assert.equal(await sequence('AC', '2', '0', '0', '+', '1', '0', '%'), '220')
  assert.equal(await sequence('AC', '4', '±', 'x²', '√'), '4')
  assert.equal(await sequence('1/x'), '0.25')
  await sequence('M+', 'AC', 'MR', '×', '8')
  assert.equal(output(), '2')
  await sequence('MC', 'AC', '9', '÷', '0', '=')
  assert.match(document.querySelector('[role=alert]').textContent, /零/)
  assert.equal(await sequence('⌫', '3'), '3')
  await sequence('AC', '9', '±', '√', '=')
  assert.match(document.querySelector('[role=alert]').textContent, /负数/)
  await sequence('AC')
  for (const key of ['1', '2', '/', '4', '+', '0', '.', '5', 'Enter']) {
    window.dispatchEvent(new window.KeyboardEvent('keydown', {key}))
  }
  await wait(0)
  assert.equal(output(), '3.5')
  for (let i = 0; !cookie && i < 100; i++) await wait(100)
  assert.ok(cookie.startsWith('calculator_id='), document.body.textContent)
  document.querySelector('#app').__vue_app__.unmount()
  document.body.innerHTML = '<div id="app"></div>'
  await import('../dist' + script + '?reopen')
  for (let i = 0; !document.querySelector('output') && i < 100; i++) await wait(50)
  for (let i = 0; output() !== '3.5' && i < 100; i++) await wait(100)
  assert.equal(output(), '3.5')
  assert.match(document.querySelector('.formula').textContent, /12÷4\+0.5 =/)
  assert.deepEqual(calls, ['/calculations/last', '/calculations', '/calculations/last'])
  assert.equal(await sequence('×', '2'), '7')
  document.querySelector('#app').__vue_app__.unmount()
})
