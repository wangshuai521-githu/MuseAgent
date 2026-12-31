import {
  S,
  $,
  $$,
  esc,
  icon,
  btn,
  pill,
  active,
  statusChip,
  stamp,
  duration,
  markdown,
  fileIcon,
  count,
  taskById,
  brief,
} from './common.js'
import { validation, reviewPanel, evidenceList, budgetRows, lengthOf, updateApproval } from './review.js'
const actionIcon = {
  search_files: 'search',
  list_files: 'folder-open',
  read_file: 'file-text',
  write_file: 'file-plus-2',
  edit_file: 'file-pen-line',
  check_file: 'file-check-2',
  calculate: 'calculator',
  csv_summary: 'sheet',
  read_url: 'globe-2',
  remember: 'brain',
  ask_user: 'message-circle-question',
  update_plan: 'list-todo',
}
function stepName(step) {
  if (step.name === 'write_file' && step.state === 'done') return '已保存 ' + step.args.name
  if (step.name === 'edit_file' && step.state === 'done') return '已修改 ' + step.args.name
  return step.title
}
function asOutput(step) {
  const value = step.output
  if (!value) return ''
  try {
    const o = JSON.parse(value)
    if (o.error) return esc(o.error)
    if (o.content) return esc(o.content)
    if (o.declined) return '已跳过本次操作。'
    if (o.duplicate) return '已核对写入记录，未重复执行。'
    if (o.files)
      return o.files.map((f) => '• ' + esc(f.name) + '\n  ' + esc(f.start || '')).join('\n') || '无文件'
    if (o.matches)
      return (
        o.matches.map((f) => esc(f.name) + ' · 第 ' + f.line + ' 行\n' + esc(f.excerpt)).join('\n\n') ||
        '没有匹配内容'
      )
    if (o.saved && o.verification)
      return (
        esc(o.name) +
        ' · v' +
        o.version +
        '\n' +
        esc(o.verification.check || o.verification.error || '') +
        (o.verification.ok ? ' ✓' : ' · 需复核') +
        '\n' +
        o.verification.chars +
        ' 字' +
        (o.adjusted_by_user ? ' · 你已修改内容' : '')
      )
    if (o.result !== undefined) return esc(o.expression) + ' = ' + esc(o.result)
    return esc(JSON.stringify(o, null, 2))
  } catch {
    return esc(value)
  }
}
export function steps(r, location = 'side') {
  return r.steps
    .map((s, i) => {
      const key = location + r.id + i
      const heading =
        s.state === 'done'
          ? 'check'
          : s.state === 'denied'
            ? 'minus'
            : ['error', 'interrupted', 'cancelled'].includes(s.state)
              ? 'x'
              : actionIcon[s.name] || 'activity'
      return `<details class="step ${esc(s.state)}" data-key="${key}" ${S.expanded.has(key) ? 'open' : ''}><summary><span class="node">${icon(heading, 14)}</span><span class="step-name">${esc(stepName(s))}</span>${['error', 'denied', 'cancelled', 'waiting', 'retry', 'interrupted'].includes(s.state) ? statusChip(s.state) : ''}${icon('chevron-down', 14)}</summary>
     <div class="step-log"><small>第 ${s.round} 轮${s.name ? ' · ' + esc(s.name) : ''}${s.duration ? ' · ' + duration(s.duration) : ''}</small>
       ${s.args && Object.keys(s.args).length ? `<label>输入</label><pre>${esc(JSON.stringify(s.args, null, 2))}</pre>` : ''}
       ${s.output ? `<label>结果</label><pre>${asOutput(s)}</pre>` : ''}
     </div></details>`
    })
    .join('')
}
function asset(d) {
  return `<button class="asset" data-action="doc" data-id="${esc(d.id)}" data-version="${d.version}"><span class="asset-icon">${icon(fileIcon(d.name), 22)}</span><span><strong>${esc(d.name)}</strong><small>已保存到我的成果 · 版本 ${d.version}</small></span><span class="grow"></span>${icon('chevron-right', 16)}</button>`
}
export function pendingPanel(r) {
  const p = r.pending
  if (!p) return ''
  const labels = {
    file: p.version ? '确认修改文件' : '确认创建文件',
    memory: '确认长期记忆',
    url: '确认打开网页',
    question: '需要你补充信息',
  }
  const submit = { file: '确认保存', memory: '记住', url: '允许这一次', question: '提交回答' }
  const draft = S.pendingDrafts[p.id] ?? (p.type === 'question' ? '' : p.body)
  const isText = p.type !== 'url'
  return `<div class="approval" data-pending="${p.id}">
  <h3>${icon('hand', 18)}${labels[p.type]}</h3>
  <p>${esc(p.type === 'file' ? p.name + ' · 你可以先编辑，再保存' : p.type === 'memory' ? p.name : p.body)}</p>
  ${
    p.diff
      ? `<details><summary>查看本次修改</summary><pre class="diff">${p.diff
          .split('\n')
          .map(
            (s) =>
              `<span class="${s[0] === '+' ? 'addition' : s[0] === '-' ? 'removal' : ''}">${esc(s)}</span>`,
          )
          .join('\n')}</pre></details>`
      : ''
  }
  ${isText ? `<textarea spellcheck="false" aria-label="确认内容" class="pending-input" data-id="${p.id}" rows="${p.type === 'file' ? Math.min(12, Math.max(4, draft.split('\n').length + 2)) : 3}" maxlength="${p.type === 'memory' ? 450 : p.type === 'file' ? 100000 : 3000}" placeholder="输入你的补充信息">${esc(draft)}</textarea>` : '<small>将访问此网址并把公开正文交给当前模型。不会附带登录状态。</small>'}
  ${p.type === 'file' ? '<div class="validation" aria-live="polite">' + validation(p.validation) + '</div>' : ''}
  <div class="approval-bar">${isText ? `<small id="length-${p.id}" class="${p.limit != null && lengthOf(draft) > p.limit ? 'danger' : ''}">${lengthOf(draft)}${p.limit != null ? ' / ' + p.limit : ''} 字</small>` : ''}<span class="grow"></span>
   ${btn('deny', '', p.type === 'question' ? '跳过' : '拒绝', r.id, 'secondary')}
   ${btn('allow', 'check', submit[p.type], r.id, 'primary').replace('<button ', p.validation && !p.validation.ok ? '<button disabled ' : '<button ')}
  </div></div>`
}
function runHeader(r) {
  return `<div class="question">
 <div class="question-body">${r.attachments?.length ? `<div class="pills">${r.attachments.map(pill).join('')}</div>` : ''}
 <div class="question-text">${r.resume ? '继续上次任务 · ' : ''}${esc(r.task)}</div></div>
 <div class="question-actions">${btn('reuse', 'pencil', '编辑后重提', r.id, 'icon-btn small')}${btn('copy-task', 'copy', '复制任务', r.id, 'icon-btn small')}</div>
 </div><div class="answer-head"><img src="/mark.svg" width="26" height="26" alt=""><strong>Muse</strong><small>${esc(r.model)}</small><span class="grow"></span><small>${stamp(r.created)}</small></div>`
}
function response(r) {
  const live = active(r)
  const tools = r.steps.filter((s) => s.type === 'tool').length
  const latest = r.steps.at(-1)
  const durationText = duration((r.finished || Date.now()) - r.created)
  const hasLog = live || tools > 0 || r.steps.length || r.context?.omitted
  let note = r.status
  if (live && r.status === '等待模型响应' && r.provider === 'local' && r.round === 1)
    note = '正在读取任务和上下文'
  if (!live && r.state === 'done')
    note =
      r.acceptance?.verdict === 'declined'
        ? '已跳过写入'
        : r.acceptance?.verdict === 'passed'
          ? r.status + (r.acceptance.edited ? ' · 已手动修改' : '')
          : r.context?.originals_only
            ? '原件核对 · ' + (r.context.scanned || 0) + ' 份'
            : tools
              ? '已调用 ' + tools + ' 次工具'
              : '已完成'
  if (!live && r.state === 'cancelled') note = '已停止'
  const info = live ? (r.round ? '第 ' + r.round + ' 轮' : r.pending ? '待确认' : '准备中') : durationText
  const log = `<button class="trace-row" data-action="inspect-run" data-id="${r.id}">
 <span class="${live && r.state !== 'waiting' ? 'pulsing' : 'trace-finish'}">${icon(live ? (r.state === 'waiting' ? 'hand' : 'loader-circle') : r.state === 'done' ? 'check-check' : 'circle-alert', 16)}</span>
 <span>${esc(note)}</span><small>${esc(info)}</small>${icon('chevron-right', 15)}</button>`
  const items = r.assets.map(asset).join('')
  const citations = r.references.filter(
    (d) => !r.assets.some((a) => a.id === d.id) && !r.evidence?.some((e) => e.id === d.id),
  )
  const status = live && !r.answer && !r.pending
  return `<div class="answer ${live ? 'live' : ''}">
  ${hasLog ? log : ''}
  ${status ? `<div class="progress-note">${latest ? esc(stepName(latest)) + ' · ' + (latest.state === 'done' ? '已处理' : '处理中') : r.provider === 'local' ? '本机运算中，复杂任务可能需要一些时间。' : '正在连接模型服务…'}</div>` : ''}
  <div class="markdown message-text">${markdown(r.answer)}</div>
  ${pendingPanel(r)}
  ${r.error ? `<div class="error-note ${r.state === 'failed' ? 'failed' : ''}">${icon('info', 17)}<span>${esc(r.error)}</span>${r.error.includes('401') ? btn('settings', '', '设置模型') : ''}</div>` : ''}
  ${items}
  ${!live ? evidenceList(r) : ''}
  ${!live && citations.length ? `<div class="references"><span>相关资料</span>${citations.map(pill).join('')}</div>` : ''}
  ${!live ? `<div class="answer-actions">${r.answer ? btn('copy-answer', 'copy', '复制回答', r.id, 'icon-btn small') + btn('save-answer', 'save', '存入我的成果', r.id, 'icon-btn small') + btn('download-answer', 'download', '导出为 Markdown', r.id, 'icon-btn small') : ''}${btn('inspect-run', 'list-tree', '执行详情', r.id)}${['done', 'exception'].includes(r.state) ? btn('repeat', 'rotate-ccw', '重新生成', r.id, 'icon-btn small') : btn('resume', 'play', '继续任务', r.id, 'secondary small')} <span class="grow"></span></div>` : ''}
 </div>`
}
export function paintRun(r, first = false) {
  const history = $('#thread')
  let article = $('#run-' + r.id)
  const shouldScroll = S.follow || first
  if (!article) {
    article = document.createElement('article')
    article.id = 'run-' + r.id
    article.className = 'turn'
    article.innerHTML = runHeader(r) + '<div class="response"></div>'
    history.append(article)
  }
  const label = $('.answer-head small', article)
  label.textContent = r.model_requests === 0
    ? r.execution === 'purchase' ? '本机核算' : active(r) ? '本机准备' : '本机处理 · 未调用模型'
    : r.model
  const dst = $('.response', article)
  const pending = $('[data-pending]', dst)
  if (!pending || !r.pending || pending.dataset.pending !== r.pending.id) {
    dst.innerHTML = response(r)
    if (r.pending?.type === 'file' && S.pendingDrafts[r.pending.id] != null)
      updateApproval($('.approval', dst), r, S.pendingDrafts[r.pending.id])
  }
  if (shouldScroll || r.pending) {
    if (r.pending && $('.approval', article)) {
      const rect = $('.approval', article).getBoundingClientRect()
      if (
        rect.bottom > history.getBoundingClientRect().bottom ||
        rect.top < history.getBoundingClientRect().top
      )
        $('.approval', article).scrollIntoView({ block: 'nearest' })
    } else history.scrollTop = history.scrollHeight
  }
}
export function paintTimeline() {
  $('#thread').innerHTML = ''
  for (const r of S.runs) paintRun(r, true)
  S.follow = true
}
export function paintInspector() {
  const el = $('#inspector')
  let r = taskById(S.inspecting)
  el.hidden = !r
  $('#panel-toggle').classList.toggle('selected', !!r)
  if (!r) return
  const scroll = el.querySelector('.panel-scroll')?.scrollTop || 0
  const key =
    r.id +
    '~' +
    r.steps.length +
    '~' +
    r.steps.at(-1)?.state +
    '~' +
    r.state +
    '~' +
    r.round +
    '~' +
    r.status +
    '~' +
    r.rev
  if (el.dataset.key === key) return
  el.dataset.key = key
  const plan = r.plan.length
    ? `<section><h4>行动计划 <small>${r.plan_done ? '已更新 ' + r.plan_done + ' / ' + r.plan.length : r.plan.length + ' 项'}</small></h4>${r.plan.map((p, i) => `<div class="plan ${i < r.plan_done ? 'checked' : ''}">${i < r.plan_done ? icon('check-circle-2', 15) : '<small>' + (i + 1) + '.</small>'}<span>${esc(p)}</span></div>`).join('')}</section>`
    : ''
  const tools = r.steps.filter((s) => s.type === 'tool').length
  const time = duration((r.finished || Date.now()) - r.created)
  const modes = S.modes[r.mode]?.[0] || r.mode
  el.innerHTML = `<div class="panel-title"><strong>执行详情</strong>${btn('hide-inspector', 'x', '关闭详情', '', 'icon-btn')}</div>
 <div class="panel-scroll">
 <div class="panel-state">${statusChip(r.state === 'done' && ['passed', 'checked', 'declined'].includes(r.acceptance?.verdict) ? r.acceptance.verdict : r.state)}<span>${esc(time)}</span></div>
 <h3>${esc(brief(r.task))}</h3>
 <div class="stats"><div><b>${r.round}</b><span>模型轮次</span></div><div><b>${tools}</b><span>工具调用</span></div><div><b>${r.assets.length}</b><span>生成文件</span></div></div>
 ${plan}
 ${reviewPanel(r)}
 ${evidenceList(r, true)}
 ${r.confirmations?.length ? '<section class="quality"><h4>本轮用户补充</h4>' + r.confirmations.map((c) => '<div class="requirement">' + esc(c.question) + '<br><strong>' + esc(c.answer) + '</strong></div>').join('') + '</section>' : ''}
 <section class="tool-list"><h4>执行记录</h4>
 ${r.steps.length ? steps(r) : `<p class="muted">${active(r) ? '正在处理任务，工具调用会显示在这里。' : '这一轮没有调用工具。'}</p>`}
 ${active(r) ? `<div class="live-phase">${icon('activity', 14)}${esc(r.status)}</div>` : ''}</section>
 ${r.references.length ? `<section><h4>相关资料</h4><div class="pills">${r.references.map(pill).join('')}</div></section>` : ''}
 <section><h4>任务配置</h4><dl class="data-grid"><dt>模型</dt><dd>${!active(r) && r.model_requests === 0 ? '未调用模型' : esc(r.model)}</dd><dt>角色</dt><dd>${esc(S.roles[r.role]?.[0])}</dd><dt>权限</dt><dd>${esc(modes)}</dd>
 <dt>轮数上限</dt><dd>${r.max_steps}</dd><dt>上下文</dt><dd>${r.context.used} 轮历史 · ${r.context.attachments} 份附件</dd>
 <dt>文件范围</dt><dd>${r.mode === 'chat' ? '无文件检索' : r.context.originals_only ? (r.only_attached ? '所附原件' : '原件') + ' · 排除 ' + r.context.excluded + ' 份' : r.only_attached ? '附件和本轮成果' : '全部资料与成果'}</dd>
 ${budgetRows(r)}
 ${r.context.omitted ? `<dt>较早对话</dt><dd>${r.context.omitted} 轮未载入</dd>` : ''}
 <dt>输入 / 输出</dt><dd>${r.model_requests === 0 ? '未调用模型' : r.input || r.output ? count(r.input) + ' / ' + count(r.output) + ' tokens' : '服务未报告'}</dd></dl>
 ${r.build ? `<div class="build-info">Muse ${esc(r.build.version)} · 运行版本 ${esc(r.build.policy)}</div>` : ''}
 ${!active(r) && r.acceptance ? btn('download-review', 'download', '导出验收记录', r.id, 'secondary small export-review') + '<small class="export-hint">包含任务、回复和原文摘录，分享前请检查。</small>' : ''}
 <div class="layers">${r.context.layers.map((v) => `<span>${esc(v)}</span>`).join('')}</div>
 </section></div>`
  $('.panel-scroll', el).scrollTop = scroll
}
export function showInspector(id) {
  S.inspecting = id
  paintInspector()
}
document.addEventListener(
  'toggle',
  (e) => {
    if (!e.target.matches?.('.step')) return
    const id = e.target.dataset.key
    if (e.target.open) S.expanded.add(id)
    else S.expanded.delete(id)
  },
  true,
)
