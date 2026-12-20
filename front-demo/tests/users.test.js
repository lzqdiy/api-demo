import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { setTimeout as wait } from 'node:timers/promises'
import { JSDOM } from 'jsdom'

test('user management opens as a standalone page and creates users', async t => {
  const { window } = new JSDOM(await readFile('dist/index.html', 'utf8'), { url: 'http://localhost/users' })
  t.after(() => window.close())
  for (const name of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'SVGElement', 'MutationObserver']) {
    globalThis[name] = window[name]
  }
  let saved
  globalThis.fetch = async (url, options) => {
    if (url === '/api/auth/users/limits') {
      if (options.method === 'POST') {
        assert.equal(options.headers['X-App-Request'], '1')
        saved = JSON.parse(options.body)
        return Response.json({ok:true})
      }
      return Response.json({
        defaults:{admin:{minute:20,daily:200,monthly:5000},user:{minute:5,daily:50,monthly:1000}},
        users:[{username:'test',role:'admin'},{username:'other',role:'user',...saved}]
      })
    }
    if (url === '/api/auth/users') {
      if (options.method === 'POST') {
        assert.equal(options.headers['X-App-Request'], '1')
        assert.equal(JSON.parse(options.body).role, 'user')
        return Response.json({ok:true})
      }
      return Response.json([{username:'test',role:'admin'},{username:'other',role:'user'}])
    }
    if (url === '/api/auth/me') return Response.json({username:'test', role:'admin'})
    throw Error(url)
  }
  await import('../dist' + document.querySelector('script').getAttribute('src'))
  t.after(() => document.querySelector('#app').__vue_app__.unmount())
  await wait(10)
  const panel = document.querySelector('main.users')
  assert.equal(document.querySelector('dialog'), null)
  assert.equal(panel.querySelector('h1').textContent, '用户管理')
  assert.equal(panel.querySelector('.return-chat').getAttribute('href'), '/')
  assert.ok(panel.querySelector('.signout'))
  assert.equal(panel.querySelectorAll('li').length, 2)
  assert.equal(panel.querySelector('li .danger')?.closest('li').querySelector('strong').textContent, 'other')
  panel.querySelector('.primary').click()
  await wait(0)
  const fields = panel.querySelectorAll('input')
  for (const [index,value] of ['alice','example-password','example-password'].entries()) {
    fields[index].value = value
    fields[index].dispatchEvent(new window.Event('input'))
  }
  panel.querySelector('form').dispatchEvent(new window.Event('submit', {cancelable:true}))
  await wait(10)
  assert.match(panel.textContent, /新建用户成功/)
  const openLimits = async () => {
    panel.querySelector('li:last-child .quota').click()
    await wait(0)
  }
  await openLimits()
  assert.equal(panel.querySelector('[name=minute]').placeholder, '默认 5')
  const daily = panel.querySelector('[name=daily]')
  daily.value = '12'
  daily.dispatchEvent(new window.Event('input'))
  panel.querySelector('form .primary').click()
  await wait(10)
  assert.deepEqual(saved,{username:'other',minute:null,daily:12,monthly:null})
  assert.match(panel.querySelector('.custom').textContent,/每日 12 次/)
  await openLimits()
  assert.equal(panel.querySelector('[name=daily]').value, '12')
  panel.querySelector('.restore').click()
  await wait(0)
  panel.querySelector('form .primary').click()
  await wait(10)
  assert.equal(saved.daily,null)
  assert.equal(panel.querySelector('.custom'),null)
})
