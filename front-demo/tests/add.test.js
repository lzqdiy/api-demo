import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { setTimeout as wait } from 'node:timers/promises'
import { JSDOM } from 'jsdom'

test('Vue form calls the FastAPI add endpoint through Vite', async t => {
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
  globalThis.fetch = async (path, options) => {
    calls.push(path)
    const response = await request(new URL(path, url), {
      ...options, headers: { ...options.headers, cookie },
    })
    const updated = response.headers.get('set-cookie')
    if (updated) cookie = updated.split(';')[0]
    return response
  }
  const script = document.querySelector('script[type=module]').getAttribute('src')
  async function ready() {
    for (let i = 0; document.querySelector('button').disabled && i < 110; i++) await wait(100)
    assert.equal(document.querySelector('button').disabled, false)
  }
  await import('../dist' + script)
  const back = document.querySelector('a.return-chat')
  assert.equal(back.href, url)
  assert.match(back.textContent, /返回聊天/)
  await ready()
  const inputs = document.querySelectorAll('input')
  const button = document.querySelector('button')
  async function submit(a, b) {
    inputs.forEach((input, i) => {
      input.value = [a, b][i]
      input.dispatchEvent(new window.Event('input', { bubbles: true }))
    })
    button.click()
    await wait(0)
    for (let i = 0; button.disabled && i < 110; i++) await wait(100)
    return document.querySelector('output').textContent
  }
  assert.equal(await submit('10', '20'), '30')
  assert.equal(await submit('-7', '7'), '0')
  assert.equal(await submit('abc', '2'), '—')
  assert.match(document.querySelector('[role=alert]').textContent, /整数/)
  assert.ok(cookie.startsWith('calculator_id='))
  document.body.innerHTML = '<div id="app"></div>'
  await import('../dist' + script + '?reopen')
  await ready()
  assert.deepEqual([...document.querySelectorAll('input')].map(el => el.value), ['-7', '7'])
  assert.equal(document.querySelector('output').textContent, '0')
  assert.match(document.querySelector('.answer').textContent, /-7 \+ 7 =/)
  assert.deepEqual(calls, ['/calculations/last', '/add', '/add', '/calculations/last'])
})
