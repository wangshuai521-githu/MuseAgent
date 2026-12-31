import { $, esc, icon, api, stamp, count } from './common.js'

const labels = {
  passed: '验收通过',
  exception: '例外保存',
  declined: '已跳过写入',
  checked: '已核对',
  unresolved: '尚未通过',
  pending: '待检查',
  answered: '已回答',
}
export const reviewTitle = (r) => labels[r.acceptance?.verdict] || ''
export const lengthOf = (s) => Array.from(s.trim()).length

export function exportReview(r) {
  // Export only the visible result and verification record. No raw provider prompts, keys or tool bodies.
  const record = {
    app: 'MuseDesk',
    build: r.build,
    id: r.id,
    root: r.root,
    resume: r.resume,
    task: r.task,
    model: r.model_requests === 0 ? null : r.model,
    provider: r.model_requests === 0 ? null : r.provider,
    execution: r.execution || (r.model_requests === 0 ? 'local' : 'model'),
    mode: r.mode,
    role: r.role,
    started: new Date(r.created).toISOString(),
    finished: r.finished ? new Date(r.finished).toISOString() : null,
    state: r.state,
    status: r.status,
    error: r.error,
    answer: r.answer,
    acceptance: r.acceptance,
    receipts: r.receipts || [],
    evidence: r.evidence || [],
    findings: r.findings || [],
    calculation: r.calculation || null,
    sources: r.checked_sources || [],
    attachments: r.attachments || [],
    context: r.context,
    budget: r.budget,
    model_requests: r.model_requests,
    rounds: r.round,
    steps: r.steps.map(({ title, name, state, duration, round }) => ({
      title,
      name,
      state,
      duration,
      round,
    })),
  }
  return JSON.stringify(record, null, 2)
}

export function validation(result) {
  if (!result) return ''
  const problems = result.items.filter((c) => !c.ok)
  const valid = result.items.filter((c) => c.ok)
  const lines = problems
    .map((c) => '<div class="issue">' + icon('circle-alert', 14) + '<span>' + esc(c.detail) + '</span></div>')
    .join('')
  const good = valid.length
    ? '<div class="preflight-ok">' +
      icon('check-circle-2', 15) +
      '<span>' +
      esc(valid.map((c) => c.label).join(' · ')) +
      '</span></div>'
    : ''
  return (
    good +
    lines +
    (result.can_except
      ? '<label class="except-option"><input type="checkbox" class="keep-exception">仅保留这份草稿，不计为验收通过</label>'
      : !result.ok
        ? '<small class="resolve-note">请修改以上内容，检查通过后可保存。</small>'
        : '')
  )
}

let previewTimer
export function updateApproval(root, r, text) {
  const p = r.pending
  if (p?.type !== 'file') return
  const slot = $('.validation', root)
  const submit = $('[data-action="allow"]', root)
  window.clearTimeout(previewTimer)
  slot.innerHTML = '<small>正在核对新内容…</small>'
  submit.disabled = true
  submit.textContent = '确认保存'
  submit.setAttribute('aria-label', '确认保存')
  previewTimer = setTimeout(async () => {
    try {
      const result = await api('control', { run: r.id, id: p.id, action: 'preview', body: text })
      if (!root.isConnected || $('textarea', root)?.value !== text) return
      slot.innerHTML = validation(result)
      submit.disabled = !result.ok
    } catch (e) {
      if (!root.isConnected || $('textarea', root)?.value !== text) return
      slot.textContent = e.message
    }
  }, 180)
}

export function evidenceList(r, side = false) {
  const rows = r.evidence || []
  if (!rows.length) return ''
  const links = rows
    .map((e) => {
      const type = e.kind === 'sample' ? '示例' : '原件'
      return `<button class="evidence-row" data-action="doc" data-id="${esc(e.id)}" data-version="${e.version}" data-line="${e.line}" data-start="${e.start || 0}" data-count="${Array.from(e.quote).length}">
      <span class="source-mark">${icon('file-text', 14)}<strong>${esc(e.name)}</strong><small>${type} · v${e.version} · 第 ${e.line} 行</small>${icon('arrow-up-right', 14)}</span>
      <span class="source-quote">${esc(e.quote)}</span></button>`
    })
    .join('')
  const hint = r.context.partial ? '<small>资料较多，本次只覆盖部分原件。</small>' : ''
  return side
    ? '<section class="evidence"><h4>原文依据<small>' +
        rows.length +
        ' 段</small></h4>' +
        hint +
        links +
        '</section>'
    : '<details class="evidence inline-proof"><summary>' +
        icon('file-check-2', 15) +
        '查看原文依据 · ' +
        rows.length +
        ' 段' +
        icon('chevron-down', 15) +
        '</summary>' +
        hint +
        links +
        '</details>'
}

export function reviewPanel(r) {
  const a = r.acceptance
  if (!a || !(a.requirements?.length || a.items?.length || r.receipts?.length)) return ''
  const requirements = a.requirements.map((s) => '<div class="requirement">' + esc(s) + '</div>').join('')
  const results = a.items
    .map(
      (c) =>
        `<div class="verify-row ${c.ok ? 'pass' : 'issue'}">${icon(c.ok ? 'check-circle-2' : 'circle-alert', 14)}<div><strong>${esc(c.label)}</strong><span>${esc(c.detail)}</span></div></div>`,
    )
    .join('')
  const findings = (r.findings || [])
    .map(
      (row) =>
        '<div class="verify-row">' +
        icon('search', 14) +
        '<div><strong>' +
        esc(row.value) +
        '</strong><span>' +
        esc(row.detail) +
        '</span></div></div>',
    )
    .join('')
  const sources = r.checked_sources?.length
    ? '<details class="receipt"><summary>核对范围 · ' +
      r.checked_sources.length +
      ' 份</summary>' +
      r.checked_sources
        .map(
          (d) =>
            '<button class="source-link" data-action="doc" data-id="' +
            esc(d.id) +
            '" data-version="' +
            d.version +
            '">' +
            esc(d.name) +
            ' · v' +
            d.version +
            (d.kind === 'sample' ? ' · 示例' : '') +
            '</button>',
        )
        .join('') +
      '</details>'
    : ''
  const calc = r.calculation
  const calculation = calc
    ? '<details class="receipt"><summary>查看复算依据</summary><div>' +
      esc(calc.selection.name) + ' · v' + calc.selection.version + ' · ' + calc.rows +
      ' 批</div><div>件数列为“' + esc(calc.column) + '”，单价取自本次任务</div><code>' +
      esc(calc.expression) + ' = ' + esc(calc.amount_yuan) +
      ' 元</code><div>原件正文 SHA-256</div><code>' + esc(calc.selection.digest) + '</code></details>'
    : ''
  const receipts = calculation + (r.receipts || [])
    .map(
      (receipt) =>
        `<details class="receipt"><summary>${esc(receipt.name)} · v${receipt.version} 写入记录</summary>
    <div>${stamp(receipt.approved)} 确认 · ${count(receipt.size)} 字${receipt.adjusted ? ' · 手动修改' : ''}${receipt.exception ? ' · 例外保留' : ''}${receipt.recovered ? ' · 已恢复' : ''}</div>
    <div>操作编号 ${esc(receipt.id)}</div><div>SHA-256</div><code>${esc(receipt.sha256)}</code></details>`,
    )
    .join('')
  return `<section class="quality"><h4>交付验收<span class="verdict ${esc(a.verdict)}">${reviewTitle(r)}</span></h4>
    ${results || requirements}${results && requirements ? '<details class="receipt"><summary>本次要求</summary>' + requirements + '</details>' : ''}
    ${a.fixes ? '<div class="fix-count">已要求修正 ' + a.fixes + ' 次</div>' : ''}${findings}${sources}${receipts}</section>`
}
export function budgetRows(r) {
  const b = r.budget
  if (!b) return ''
  const seconds = Math.ceil(b.seconds)
  const cost =
    b.cost_fen == null
      ? '未设置单价'
      : r.provider === 'local'
        ? '本地推理 · 无 API 费用'
        : '约 ¥' + (b.cost_fen / 100).toFixed(4)
  return `<dt>执行计时</dt><dd>${seconds} 秒${b.max_seconds ? ' / ' + count(b.max_seconds) + ' 秒' : ''} · 不含审批</dd>
   ${b.max_tokens || b.estimated ? '<dt>用量' + (b.estimated ? '估算' : '') + '</dt><dd>' + count(b.tokens) + (b.max_tokens ? ' / ' + count(b.max_tokens) : '') + ' tokens</dd>' : ''}
   <dt>调用费用</dt><dd>${cost}${b.max_cost_fen ? ' / ¥' + (b.max_cost_fen / 100).toFixed(2) : ''}</dd>`
}
