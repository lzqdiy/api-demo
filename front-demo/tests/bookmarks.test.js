import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { setTimeout as wait } from 'node:timers/promises'
import { JSDOM } from 'jsdom'

test('bookmark page loads, adds, edits, sorts and deletes shared sites', async t => {
  const { window } = new JSDOM(await readFile('dist/index.html', 'utf8'), { url: 'http://localhost/bookmarks' })
  t.after(() => window.close())
  for (const name of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'SVGElement', 'MutationObserver']) {
    globalThis[name] = window[name]
  }
  const sites = [{id:1, name:'示例', url:'https://example.org/'}]
  globalThis.fetch = async (url, options) => {
    if (url === '/api/auth/me') return Response.json({username:'test', role:'admin'})
    if (url === '/api/bookmarks') {
      if (options?.method !== 'POST') return Response.json(sites)
      sites.unshift({id:2, ...JSON.parse(options.body)})
      return Response.json(sites[0])
    }
    if (url === '/api/bookmarks/2' && options.method === 'PUT') {
      Object.assign(sites[0], JSON.parse(options.body))
      return Response.json(sites[0])
    }
    if (url === '/api/bookmarks/2/swap/1' && options.method === 'POST') {
      sites.reverse()
      return Response.json({id:2})
    }
    if (url === '/api/bookmarks/2' && options.method === 'DELETE') {
      return Response.json(sites.splice(sites.findIndex(s => s.id === 2), 1)[0])
    }
    throw new Error(url)
  }
  await import('../dist' + document.querySelector('script').getAttribute('src'))
  t.after(() => document.querySelector('#app').__vue_app__.unmount())
  await wait(10)
  assert.equal(document.querySelector('main .return-chat').getAttribute('href'), '/')
  assert.equal(document.querySelector('h1').textContent, '共享收藏夹')
  assert.equal(document.querySelector('.site a').firstChild.textContent, '示例')
  document.querySelector('.bookmarks .heading button').click()
  await wait(0)
  const fields = document.querySelectorAll('.bookmarks input')
  fields[0].value = '新网站'
  fields[1].value = 'https://example.com/'
  for (const field of fields) field.dispatchEvent(new window.Event('input'))
  document.querySelector('.bookmarks form button').click()
  await wait(10)
  const links = document.querySelectorAll('.site a')
  assert.equal(links.length, 2)
  assert.equal(links[0].firstChild.textContent, '新网站')
  assert.equal(links[0].href, 'https://example.com/')
  const rows = () => document.querySelectorAll('.bookmarks .site')
  async function clickSite(index, label) {
    const button = [...rows()[index].querySelectorAll('button')].find(b => b.textContent === label)
    button.click()
    await wait(10)
  }
  assert.ok(rows()[0].querySelector('button').disabled)
  await clickSite(0, '编辑')
  const editFields = document.querySelectorAll('.bookmarks input')
  assert.equal(editFields[0].value, '新网站')
  editFields[0].value = '已修改'
  editFields[1].value = 'https://edited.example.com/'
  for (const field of editFields) field.dispatchEvent(new window.Event('input'))
  document.querySelector('.bookmarks form button').click()
  await wait(10)
  assert.equal(rows()[0].querySelector('a').href, 'https://edited.example.com/')
  await clickSite(0, '↓')
  assert.match(rows()[1].textContent, /已修改/)
  await clickSite(1, '↑')
  assert.match(rows()[0].textContent, /已修改/)
  window.confirm = () => false
  await clickSite(0, '删除')
  assert.equal(rows().length, 2)
  window.confirm = () => true
  await clickSite(0, '删除')
  assert.equal(rows().length, 1)
  assert.match(rows()[0].textContent, /示例/)
})
