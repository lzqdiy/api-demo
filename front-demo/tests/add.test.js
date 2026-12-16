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
  const { window } = new JSDOM(await readFile('dist/index.html', 'utf8'), { url })
  t.after(() => window.close())
  for (const name of ['window', 'document', 'Element', 'SVGElement', 'MutationObserver']) {
    globalThis[name] = window[name]
  }
  const request = globalThis.fetch
  const calls = []
  globalThis.fetch = (path, options) => {
    calls.push(path)
    return request(new URL(path, url), options)
  }
  const script = document.querySelector('script[type=module]').getAttribute('src')
  await import('../dist' + script)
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
  assert.deepEqual(calls, ['/add?a=10&b=20', '/add?a=-7&b=7'])
})
