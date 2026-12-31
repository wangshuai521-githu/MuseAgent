import { paths } from './icons.js'
export const $ = (q, node = document) => node.querySelector(q)
export const $$ = (q, node = document) => [...node.querySelectorAll(q)]
export const esc = (s = '') =>
  String(s ?? '').replace(
    /[&<>'"]/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' })[c],
  )
export const icon = (name, size = 18) =>
  `<svg class="icon" aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${paths[name] || paths.circle}</svg>`
export const btn = (act, name, label, val = '', cls = 'plain') =>
  `<button class="${cls}" data-action="${act}" data-id="${esc(val)}" title="${esc(label)}" aria-label="${esc(label)}">${name ? icon(name) : ''}${cls.includes('icon-btn') ? '' : esc(label)}</button>`
export const active = (r) => r && ['starting', 'queued', 'running', 'waiting', 'stopping'].includes(r.state)
export const busy = () => S.runs.find(active)
export const S = {
  cfg: {},
  roles: {},
  modes: {},
  threads: [],
  docs: [],
  memory: [],
  runs: [],
  t: null,
  draftRole: 'general',
  instructions: '',
  files: [],
  onlyAttached: true,
  mode: 'agent',
  rotate: 0,
  inspecting: null,
  expanded: new Set(),
  pollId: 0,
  follow: true,
  sending: false,
  view: 'home',
  drafts: {},
  pendingDrafts: {},
  menu: '',
  settingsTab: 'model',
  dialog: '',
  picker: false,
}
const token = $('[name="muse-session"]').content
export async function api(path, payload, signal) {
  let response
  try {
    response = await fetch('/api/' + path, {
      method: payload === undefined ? 'GET' : 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Muse': token },
      body: payload === undefined ? undefined : JSON.stringify(payload),
      signal,
    })
  } catch (e) {
    if (e.name === 'AbortError') throw e
    throw Error('暂时无法连接 Muse。请重新启动应用并刷新页面。')
  }
  const data = await response.json()
  if (!response.ok) throw Error(data.error || '操作失败，请重试。')
  return data
}
let toastTimer
export function toast(msg, level = 'ok', duration = 3400) {
  clearTimeout(toastTimer)
  const el = $('#toast')
  const modal = $('#modal')
  if (modal.open) modal.append(el)
  else if (el.parentNode !== document.body) document.body.append(el)
  el.className = level
  el.innerHTML = icon(level === 'ok' ? 'check-circle-2' : 'circle-alert', 17) + `<span>${esc(msg)}</span>`
  el.hidden = false
  toastTimer = setTimeout(() => (el.hidden = true), duration)
}
export const onError = (e) => toast(e.message || '请重试', 'bad', 5600)
export const stamp = (n) =>
  new Date(n).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
export function duration(ms) {
  if (ms < 1000) return '不到 1 秒'
  const n = Math.floor(ms / 1000)
  return n >= 60 ? Math.floor(n / 60) + ' 分 ' + (n % 60) + ' 秒' : n + ' 秒'
}
export const brief = (s) => String(s).trim().replace(/\s+/g, ' ').slice(0, 65)
export const count = (n) => Number(n || 0).toLocaleString('zh-CN')
export function fileIcon(name) {
  const ext = name.split('.').pop().toLowerCase()
  if (['md', 'txt', 'pdf', 'docx', 'log', 'rst'].includes(ext)) return 'file-text'
  if (['csv', 'tsv'].includes(ext)) return 'sheet'
  return 'file-code-2'
}
export function pill(d) {
  return `<button class="doc-pill" data-action="doc" data-id="${esc(d.id)}" data-version="${d.version || ''}" title="${esc(d.name)}">${icon(fileIcon(d.name), 15)}<span>${esc(d.name)}</span>${d.excerpt ? '<small>摘录</small>' : ''}</button>`
}
export function statusChip(state) {
  const labels = {
    done: '完成',
    failed: '失败',
    cancelled: '已停止',
    running: '运行中',
    starting: '准备中',
    waiting: '待确认',
    interrupted: '已中断',
    limited: '待处理',
    queued: '排队中',
    exception: '例外保存',
    declined: '已跳过写入',
    passed: '验收通过',
    checked: '已核对',
    stopping: '正在停止',
    denied: '已拒绝',
    error: '出错',
    retry: '调整中',
  }
  return `<span class="state-chip ${state}">${labels[state] || state}</span>`
}
export function markdown(s) {
  if (!s) return ''
  if (!window.marked || !window.DOMPurify) return `<div class="pre">${esc(s)}</div>`
  const html = window.marked.parse(s, { gfm: true, breaks: true })
  const safe = window.DOMPurify.sanitize(html, {
    ALLOWED_TAGS: [
      'p',
      'ul',
      'ol',
      'li',
      'strong',
      'em',
      'del',
      'a',
      'br',
      'table',
      'tr',
      'th',
      'td',
      'thead',
      'tbody',
      'blockquote',
      'pre',
      'code',
      'hr',
      'h1',
      'h2',
      'h3',
      'h4',
      'h5',
      'h6',
      'sup',
      'sub',
    ],
    ALLOWED_ATTR: ['href', 'title', 'start'],
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
    RETURN_DOM_FRAGMENT: true,
  })
  const wrapper = document.createElement('div')
  wrapper.append(safe)
  for (const a of wrapper.querySelectorAll('a')) {
    if (!/^https?:\/\//i.test(a.getAttribute('href') || '')) a.removeAttribute('href')
    else {
      a.target = '_blank'
      a.rel = 'noopener noreferrer'
    }
  }
  for (const pre of wrapper.querySelectorAll('pre')) {
    const bar = document.createElement('div')
    bar.className = 'code-bar'
    bar.innerHTML = btn('copy-code', 'copy', '复制代码')
    pre.prepend(bar)
  }
  for (const table of wrapper.querySelectorAll('table')) {
    const div = document.createElement('div')
    div.className = 'table-wrap'
    table.replaceWith(div)
    div.append(table)
  }
  return wrapper.innerHTML
}
export function showModal(html, cls = '', kind = '') {
  closePop()
  const el = $('#modal')
  if (el.contains($('#toast'))) document.body.append($('#toast'))
  S.dialog = kind
  el.className = cls
  el.innerHTML = html
  if (!el.open) el.showModal()
  el.scrollTop = 0
}
export function closeModal() {
  if ($('#modal').contains($('#toast'))) document.body.append($('#toast'))
  $('#modal').close()
  $('#modal').innerHTML = ''
  S.dialog = ''
}
export const dialogHead = (title, sub = '') =>
  `<div class="modal-head"><div><h2>${esc(title)}</h2>${sub ? `<p>${esc(sub)}</p>` : ''}</div>${btn('close-modal', 'x', '关闭', '', 'icon-btn')}</div>`
export function showPop(el, html, name, align = 'left', wide = false) {
  if (S.menu === name) {
    closePop()
    return
  }
  const pop = $('#pop')
  S.menu = name
  pop.innerHTML = html
  pop.className = wide ? 'wide' : ''
  pop.hidden = false
  let r = el.getBoundingClientRect(),
    b = pop.getBoundingClientRect()
  let left = align === 'right' ? r.right - b.width : r.left
  let top = r.bottom + 7
  if (top + b.height > innerHeight - 12) top = r.top - b.height - 7
  pop.style.left = Math.max(10, Math.min(left, innerWidth - b.width - 10)) + 'px'
  pop.style.top = Math.max(10, Math.min(top, innerHeight - b.height - 10)) + 'px'
}
export function closePop() {
  $('#pop').hidden = true
  S.menu = ''
}
export function item(act, i, label, id = '', selected = false, note = '', danger = false) {
  return `<button data-action="${act}" role="menuitem" data-id="${esc(id)}" class="pop-item ${danger ? 'danger' : ''} ${selected ? 'picked' : ''}">${icon(i, 17)}<span>${esc(label)}${note ? `<small>${esc(note)}</small>` : ''}</span>${selected ? icon('check', 16) : ''}</button>`
}
export function download(filename, body) {
  const url = URL.createObjectURL(new Blob([body], { type: 'text/plain;charset=utf-8' }))
  const el = document.createElement('a')
  el.href = url
  el.download = filename
  el.click()
  setTimeout(() => URL.revokeObjectURL(url), 4000)
}
export async function copy(s) {
  await navigator.clipboard.writeText(s)
  toast('已复制')
}
export const modeIcon = { agent: 'orbit', plan: 'list-checks', read: 'book-open', chat: 'message-circle' }
export const providerIcon = { local: 'cpu', deepseek: 'waves', custom: 'cable' }
export const providerLabel = { local: '本地模型', deepseek: 'DeepSeek', custom: '兼容服务' }
export const roleIcon = { general: 'sparkles', writer: 'feather', research: 'scan-search', code: 'code-xml' }
export function modelLabel(c = S.cfg) {
  return c.provider === 'local'
    ? 'Qwen3.5 2B'
    : c.provider === 'deepseek'
      ? c.deepseek_model === 'deepseek-flash'
        ? 'DeepSeek Flash'
        : 'DeepSeek V4 Pro'
      : c.custom_model
}
export const currentRole = () => S.t?.role || S.draftRole
export const currentInstructions = () => S.t?.instructions ?? S.instructions
export const taskById = (id) => S.runs.find((r) => r.id === id)
