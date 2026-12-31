import {
  S,
  $,
  $$,
  esc,
  icon,
  btn,
  toast,
  api,
  closeModal,
  showModal,
  dialogHead,
  showPop,
  closePop,
  item,
  onError,
  stamp,
  fileIcon,
  active,
  busy,
  modeIcon,
  roleIcon,
  providerIcon,
  providerLabel,
  modelLabel,
  currentRole,
  currentInstructions,
  taskById,
  copy,
  download,
} from './common.js'
import { settings, setSettingsHooks, settingAction, clearSecrets } from './settings.js'
import { showFiles, setLibraryHooks, libraryAction, upload, isUploading, confirmDialog } from './library.js'
import { paintRun, paintTimeline, showInspector, paintInspector } from './timeline.js'
import { updateApproval, lengthOf, exportReview } from './review.js'
import { prepareBatch, batchTask } from './batch.js'

const task = $('#task'),
  shell = $('#app'),
  historyPanel = $('#thread')
let poller = null,
  inflight = false,
  refreshTimer = null
const pendingActions = new Set()
const uiLifetime = new AbortController()
const activeSettings = [
  'setting-tab',
  'provider',
  'clear-key',
  'test-model',
  'save-settings',
  'insert-preset',
  'new-preset',
  'save-preset',
  'delete-preset',
  'cancel-remove',
  'confirm-remove',
]
const templateGroups = [
  [
    [
      'papers',
      '核对书面承诺',
      '查原件，核实数字和适用条件',
      '请查交易会资料，哪家展商已经书面承诺划痕检测准确率达到 99.9%，并且保证 7 天内完成试用？只根据笔记给出结论和证据。',
      'research',
    ],
    [
      'chart',
      '核算采购批次',
      '用示例或自己的表格，无需模型',
      '',
      'general',
    ],
    [
      'pen',
      '起草跟进消息',
      '根据沟通记录，写一份跟进稿',
      '请读取澄光视觉.md。我是刚参加完交易会的采购方，写一条发给澄光视觉销售的微信消息。感谢展位演示，询问样件验证安排和安装条件。正文 80 字以内，不要写标题或分析。请保存为 会后跟进.md。',
      'writer',
    ],
  ],
  [
    [
      'pen',
      '整理会议纪要',
      '提炼决定、待办和责任人',
      '请把下面的会议内容整理成纪要，按已确认事项、待办、责任人和期限分组。未提到的信息标记为待确认。保存为 会议纪要.md。\n\n周三和设计团队确认了首页方案。小陈周五前交图，产品同事下周一复核。上线时间还需要技术团队确认。',
      'writer',
    ],
    [
      'papers',
      '编写 Python 工具',
      '生成脚本并检查语法',
      '请创建一个 Python 文件 word_count.py，读取用户指定的 UTF-8 文本文件并统计行数、汉字数和英文单词数。处理文件不存在的情况。保存后检查语法，并说明用法。',
      'code',
    ],
    [
      'chart',
      '生成数据表格',
      '把零散数字整理成 CSV',
      '帮我将下面内容保存为 月度跟进.csv，列名为月份、咨询数、成交数。1 月分别为 125、18，2 月分别为 170、26，3 月分别为 186、30。保存后核对表格列数并统计总成交数。',
      'general',
    ],
  ],
  [
    [
      'chart',
      '核算项目预算',
      '拆解费用，复核每一步计算',
      '一个项目需要 12 个月的服务，每月 3468 元，按八折计费。另外有 2200 元一次性实施费。请使用计算工具分别核算折扣后年费、打折节省的金额和项目总价。',
      'general',
    ],
    [
      'pen',
      '精简文案',
      '把一段文字改得清楚自然',
      '请把这段话改成可以直接发给客户的简短回复，保留具体时间，避免夸大承诺。\n\n关于您所提出的这个问题，我们目前正在积极地加以研究和处理，预计会在周四下午三点之前就现阶段的进展情况给您一个答复。',
      'writer',
    ],
    [
      'papers',
      '对比分析资料',
      '从多份资料里找出差异和依据',
      '查阅资料库的澄光视觉.md 和观微测控.md，分别阅读两份展商笔记。用表格对比它们的检测能力，哪一家更适合检查金属表面划痕？标注文件依据。',
      'research',
    ],
  ],
]
function starters() {
  $('#templates').innerHTML = templateGroups[S.rotate]
    .map(
      ([img, title, sub], i) => `<button class="template ${img}" data-action="template" data-id="${i}">
 <div class="template-art"><img src="/${img}.svg" alt="">${icon('arrow-up-right', 17)}</div><b>${title}</b><span>${sub}</span></button>`,
    )
    .join('')
}
function selectTemplate(idx) {
  if (S.rotate === 0 && idx === '1') return prepareBatch()
  let [, , desc, value, role] = templateGroups[S.rotate][Number(idx)]
  if (S.rotate === 0 && idx === '0') S.mode = 'read'
  if (S.rotate === 2 && !S.docs.some((d) => d.name === '澄光视觉.md') && idx === '2')
    value = '对比我附上的几份资料，列出关键差异、具体依据和仍待确认的信息。'
  if (S.rotate === 0 && !S.docs.some((d) => d.name === '澄光视觉.md') && idx === '2')
    value = '根据我提供的资料，以采购方身份起草给展商的会后跟进消息，保存为 会后跟进.md。'
  if (/保存为|创建一个 Python 文件/.test(value)) {
    const names = new Set(S.docs.map((doc) => doc.name.toLowerCase()))
    value = value.replace(/([^\s，。]+)\.(md|py|csv)(?=，|。|$)/g, (raw, stem, ext) => {
      if (!names.has(raw.toLowerCase()) || !S.docs.some((d) => d.name === raw && d.kind === 'artifact'))
        return raw
      let n = 2
      while (names.has((stem + '-' + n + '.' + ext).toLowerCase())) n++
      return stem + '-' + n + '.' + ext
    })
  }
  task.value = value
  S.draftRole = role
  if (!['agent', 'plan'].includes(S.mode) && /保存|创建/.test(value)) S.mode = 'agent'
  if (S.mode === 'chat' && role === 'research') S.mode = 'read'
  if (S.mode === 'chat' && (S.rotate === 0 || /计划工具/.test(value))) S.mode = 'agent'
  renderControls()
  resizeTask()
  task.focus()
  task.setSelectionRange(value.length, value.length)
}
function counts() {
  const n = S.docs.filter((d) => d.kind === 'artifact').length
  $('#fileCount').textContent = S.docs.length - n || ''
  $('#artifactCount').textContent = n || ''
}
function attachments() {
  $('#attachments').innerHTML =
    S.files
      .map((id) => {
        const d = S.docs.find((d) => d.id === id)
        if (!d) return ''
        return `<div class="attached"><button data-action="doc" data-id="${id}">${icon(fileIcon(d.name), 15)}<span>${esc(d.name)}</span></button>${btn('remove-attachment', 'x', '移除附件', id, 'icon-btn small')}</div>`
      })
      .join('') +
    (S.files.length && S.mode !== 'chat'
      ? btn(
          'scope',
          S.onlyAttached ? 'lock-keyhole' : 'folder-open',
          S.onlyAttached ? '仅检索附件' : '可检索全部资料',
          '',
          'plain scope-pill',
        )
      : '')
}
function sideNav() {
  const el = $('#history')
  const old = el.scrollTop
  el.innerHTML =
    S.threads
      .map(
        (t) => `<div class="thread-link ${S.t?.id === t.id ? 'current' : ''}">
  <button data-action="open-thread" data-id="${t.id}" title="${esc(t.name)}">${t.live ? `<span class="thread-dot ${t.live.state === 'waiting' ? 'wait' : ''}"></span>` : t.pinned ? icon('pin', 14) : ''}<span>${esc(t.name)}</span></button>
  ${btn('thread-menu', 'ellipsis', '会话操作', t.id, 'icon-btn small')}</div>`,
      )
      .join('') || `<div class="history-empty">还没有会话</div>`
  el.scrollTop = old
}
async function reloadSidebar(includeDocs = false) {
  if (uiLifetime.signal.aborted) return
  const data = await Promise.all([api('threads'), includeDocs ? api('docs') : null])
  if (uiLifetime.signal.aborted) return
  S.threads = data[0]
  if (data[1]) S.docs = data[1]
  counts()
  sideNav()
  clearTimeout(refreshTimer)
  if (S.threads.some((t) => t.live && t.id !== S.t?.id))
    refreshTimer = setTimeout(() => reloadSidebar(true).catch(() => {}), 5000)
}
function reasonLabel() {
  if (S.cfg.provider === 'custom') return ''
  return S.cfg.provider === 'local'
    ? S.cfg.local_think
      ? '深度思考'
      : ''
    : { low: '低', high: '高', max: '最高', off: '' }[S.cfg.deepseek_effort]
}
function renderControls() {
  const c = S.cfg,
    p = c.provider,
    mode = S.mode
  const logo = p === 'deepseek' ? icon('waves', 19) : p === 'custom' ? icon('cable', 18) : icon('cpu', 18)
  $('#model').innerHTML =
    logo +
    `<span>${esc(modelLabel())}</span>` +
    (p === 'local' ? `<small>${c.local_ready ? '本地' : '未安装'}</small>` : '') +
    icon('chevron-down', 15)
  $('#mode').innerHTML =
    icon(modeIcon[mode], 17) + `<span>${S.modes[mode][0]}</span>` + icon('chevron-down', 13)
  const r = reasonLabel()
  $('#reason').hidden = p === 'custom'
  $('#reason').innerHTML =
    icon('brain-circuit', 17) + `<span>深度思考${p === 'deepseek' && r ? ' · ' + r : ''}</span>`
  $('#reason').classList.toggle('on', !!r)
  $('#reason').setAttribute('aria-pressed', String(!!r))
  $('#web').hidden = mode === 'chat'
  $('#web').innerHTML = icon('globe', 17) + '<span>读取网页</span>'
  $('#web').classList.toggle('on', c.web)
  $('#web').setAttribute('aria-pressed', String(c.web))
  $('#web').title = c.web ? '已开启 · 每次读取指定链接前确认' : '允许读取指定的公开 HTTPS 网页'
  $('#instructions').classList.toggle(
    'configured',
    !!(S.cfg.system || currentInstructions() || currentRole() !== 'general'),
  )
  const current = busy()
  const composer = $('#composer')
  composer.classList.toggle('processing', !!current)
  const button = $('#submit')
  button.disabled = S.sending || (!current && !task.value.trim()) || current?.state === 'stopping'
  button.classList.toggle('stop', !!current)
  button.innerHTML = icon(current ? 'square' : 'arrow-up', current ? 16 : 21)
  button.title = current ? '停止任务' : '发送任务'
  button.setAttribute('aria-label', button.title)
  task.placeholder = current
    ? '任务进行中，可以先写下一条消息…'
    : S.t
      ? '继续交代任务，或追问刚才的结果…'
      : '把任务交给 Muse，输入需求或拖入文件…'
  $('#underComposer').textContent =
    p === 'local'
      ? c.local_ready ? '仅在本机处理 · 重要信息请核对原文' : '未安装模型 · 可使用采购核算和承诺核查'
      : '此任务和相关资料将发送给 ' + modelLabel() + ' · 重要信息请自行核对'
}
function layout() {
  const has = !!S.t
  shell.classList.toggle('chat', has)
  $('#thread').hidden = !has
  $('#welcome').hidden = has
  $('#starter').hidden = has
  $('#panel-toggle').hidden = !S.runs.length
  $('#underComposer').hidden = !has
  document.title = has ? S.t.name + ' · MuseAgent' : 'MuseAgent · 个人工作区'
  renderControls()
  attachments()
  sideNav()
  paintInspector()
  task.rows = has ? 1 : 2
  resizeTask()
}
function resizeTask() {
  task.style.height = 'auto'
  const h = Math.min(task.scrollHeight, Math.min(window.innerHeight * 0.32, 270))
  task.style.height = h + 'px'
  task.style.overflowY = h < task.scrollHeight - 1 ? 'auto' : 'hidden'
  if (!busy()) $('#submit').disabled = S.sending || !task.value.trim()
}
function hideSide() {
  shell.classList.remove('mobile-open')
}
function toggleSide() {
  if (innerWidth <= 820) shell.classList.toggle('mobile-open')
  else {
    const hidden = shell.classList.toggle('collapsed')
    localStorage.setItem('muse-side', hidden ? '1' : '0')
  }
}
function rememberDraft() {
  S.drafts[S.t?.id || '_'] = {
    task: task.value,
    files: S.files.slice(),
    onlyAttached: S.onlyAttached,
    role: S.draftRole,
    instructions: S.instructions,
    mode: S.mode,
  }
}
function restoreDraft(id) {
  const draft = S.drafts[id || '_']
  task.value = draft?.task || ''
  S.files = (draft?.files || []).filter((id) => S.docs.some((d) => d.id === id))
  S.onlyAttached = draft?.onlyAttached ?? true
  S.draftRole = draft?.role || S.cfg.role
  S.instructions = draft?.instructions || ''
  S.mode = draft?.mode || S.cfg.mode
}
function stopPoll() {
  S.pollId++
  if (poller) poller.abort()
}
function setNew() {
  rememberDraft()
  if (!S.t) delete S.drafts._
  closeModal()
  hideSide()
  stopPoll()
  S.t = null
  S.runs = []
  S.inspecting = null
  restoreDraft(null)
  layout()
  paintTimeline()
  sessionStorage.removeItem('muse-open')
  if (innerWidth > 820) task.focus({ preventScroll: true })
}
async function openThread(id) {
  rememberDraft()
  closeModal()
  hideSide()
  stopPoll()
  const epoch = S.pollId
  const data = await api('history?id=' + id)
  if (epoch !== S.pollId) return
  S.t = data.thread
  S.runs = data.runs
  S.inspecting = busy() && innerWidth >= 1230 ? busy().id : null
  restoreDraft(id)
  layout()
  paintTimeline()
  sessionStorage.setItem('muse-open', id)
  if (busy()) watch(busy())
}
async function watch(r) {
  stopPoll()
  const epoch = S.pollId
  poller = new AbortController()
  let failed = 0
  while (active(r) && epoch === S.pollId) {
    let result
    try {
      result = await api('run?id=' + r.id + '&after=' + r.rev, undefined, poller.signal)
      failed = 0
    } catch (e) {
      if (e.name === 'AbortError' || epoch !== S.pollId) return
      failed++
      if (failed > 3) {
        onError(e)
        return
      }
      await new Promise((ok) => setTimeout(ok, 750 * failed))
      continue
    }
    if (epoch !== S.pollId || S.t?.id !== r.thread) return
    if (result.same) continue
    const idx = S.runs.findIndex((old) => old.id === r.id)
    if (idx < 0) return
    const before = r.state
    r = result
    S.runs[idx] = r
    paintRun(r)
    if (S.inspecting === r.id) paintInspector()
    if (before !== r.state) {
      renderControls()
      reloadSidebar(true).catch(onError)
    }
    if (r.pending && innerWidth <= 1080 && S.inspecting) showInspector(null)
  }
  if (epoch === S.pollId) {
    renderControls()
    await reloadSidebar(true)
  }
}
async function send(extra = {}) {
  if (S.sending || busy()) return
  if (isUploading()) throw Error('请等待导入完成。')
  const value = extra.task || task.value.trim()
  if (!value && !extra.resume) return
  S.sending = true
  renderControls()
  const prior = S.t?.id
  try {
    const res = await api('run', {
      thread: prior,
      task: value,
      attachments: S.files,
      only_attached: S.onlyAttached && S.files.length > 0,
      instructions: currentInstructions(),
      mode: S.mode,
      role: currentRole(),
      ...extra,
    })
    if (S.t?.id !== prior) {
      await reloadSidebar()
      return
    }
    S.t = res.thread
    S.runs.push(res.run)
    if (!extra.resume && !extra.task) {
      task.value = ''
      S.files = []
      S.onlyAttached = true
    }
    delete S.drafts[prior || '_']
    if (!prior) S.instructions = ''
    S.follow = true
    sessionStorage.setItem('muse-open', S.t.id)
    S.inspecting = innerWidth >= 1250 && S.mode !== 'chat' ? res.run.id : null
    layout()
    paintRun(res.run, true)
    historyPanel.scrollTop = historyPanel.scrollHeight
    watch(res.run).catch(onError)
    await reloadSidebar()
  } catch (e) {
    if (/密钥|安装本地模型|模型名/.test(e.message)) settings()
    throw e
  } finally {
    S.sending = false
    renderControls()
  }
}
async function updateConfig(patch) {
  S.cfg = await api('settings', { config: patch })
  renderControls()
}
function search() {
  showModal(
    `${dialogHead('搜索会话')}<div class="library-controls"><label class="search-box">${icon('search', 17)}<input id="q" placeholder="输入会话标题关键词…" autocomplete="off"></label></div><div class="dialog-list" id="matches"></div>`,
    'search-modal',
    'search',
  )
  const input = $('#q')
  const find = () => {
    const result = S.threads.filter((t) => t.name.toLowerCase().includes(input.value.toLowerCase()))
    $('#matches').innerHTML =
      result
        .map(
          (t) =>
            `<button class="search-result" data-action="open-thread" data-id="${t.id}">${icon('message-square', 17)}<span>${esc(t.name)}</span><small>${stamp(t.updated)}</small></button>`,
        )
        .join('') || '<div class="no-items">还没有匹配的会话</div>'
  }
  input.oninput = find
  input.onkeydown = (e) => {
    if (e.key === 'Enter' && !e.isComposing) $('#matches button')?.click()
  }
  input.focus()
  find()
}
async function rename(id) {
  const t = S.threads.find((t) => t.id === id)
  showModal(
    `${dialogHead('重命名会话')}<div class="dialog-content"><input id="rename" maxlength="80" value="${esc(t.name)}" aria-label="会话名称"></div><div class="modal-foot">${btn('close-modal', '', '取消', '', 'secondary')}${btn('renamed', '', '保存', id, 'primary')}</div>`,
    'small-modal',
    'rename',
  )
  $('#rename').select()
  $('#rename').onkeydown = (e) => {
    if (e.key === 'Enter' && !e.isComposing) $('[data-action="renamed"]').click()
  }
}
function exportChat() {
  const body = S.runs
    .map(
      (r) =>
        '## ' +
        r.task +
        '\n\n' +
        (r.answer || r.status) +
        '\n\n' +
        (r.assets.length ? '成果文件 ' + r.assets.map((d) => d.name).join('、') + '\n\n' : ''),
    )
    .join('\n---\n\n')
  download(S.t.name.replace(/[<>:"/\\|?*]/g, '_') + '.md', '# ' + S.t.name + '\n\n' + body)
}
function popAction(action, id, el) {
  const c = S.cfg
  if (action === 'workspace-menu')
    return showPop(
      el,
      item('settings', 'settings', '工作区设置') +
        item('about', 'circle-help', '关于 Muse') +
        '<hr>' +
        item('shutdown', 'power', '退出本地服务'),
      action,
    )
  if (action === 'thread-menu') {
    const t = S.threads.find((t) => t.id === id)
    return showPop(
      el,
      item('rename', 'pencil', '重命名', id) +
        item('pin', 'pin', t.pinned ? '取消置顶' : '置顶会话', id) +
        '<hr>' +
        item('delete-thread', 'trash-2', '删除会话', id, false, '', true),
      action + id,
    )
  }
  if (action === 'more')
    return showPop(
      el,
      (S.t
        ? item('rename', 'pencil', '重命名会话', S.t.id) +
          item('export', 'download', '导出会话') +
          item('delete-thread', 'trash-2', '删除会话', S.t.id, false, '', true) +
          '<hr>'
        : '') +
        item('control-settings', 'shield-check', '运行与权限') +
        item('about', 'circle-help', '关于 Muse'),
      action,
      'right',
    )
  if (action === 'model-menu')
    return showPop(
      el,
      `<label>切换模型</label>` +
        Object.keys(providerLabel)
          .map((k) =>
            item(
              'pick-model',
              providerIcon[k],
              providerLabel[k],
              k,
              c.provider === k,
              k === 'local'
                ? c.local_ready
                  ? 'Qwen3.5 2B · 仅本机'
                  : '需要安装'
                : k === 'deepseek'
                  ? c.deepseek_model
                  : c.custom_model || '配置地址与模型名',
            ),
          )
          .join('') +
        '<hr>' +
        item('settings', 'settings', '管理模型连接'),
      action,
      'left',
      true,
    )
  if (action === 'mode-menu')
    return showPop(
      el,
      `<label>执行模式</label>` +
        Object.entries(S.modes)
          .map(([k, v]) =>
            item(
              'pick-mode',
              modeIcon[k],
              v[0],
              k,
              k === S.mode,
              {
                agent: '可使用工具，写入前逐次确认',
                plan: '先列行动清单，完成后再复核答案',
                read: '允许查询和计算，禁止写入',
                chat: '直接回答，不调用工具',
              }[k],
            ),
          )
          .join('') +
        '<hr>' +
        item('control-settings', 'settings-2', '运行设置'),
      action,
      'left',
      true,
    )
  if (action === 'reason-menu') {
    if (c.provider === 'local') return updateConfig({ local_think: !c.local_think })
    return showPop(
      el,
      '<label>DeepSeek 推理强度</label>' +
        Object.entries({ off: '关闭', low: '低', high: '高', max: '最高' })
          .map(([k, v]) => item('effort', 'brain-circuit', v, k, c.deepseek_effort === k))
          .join(''),
      action,
    )
  }
  if (action === 'attach-menu')
    return showPop(
      el,
      item('attach-new', 'upload', '从电脑添加文件') + item('pick-docs', 'folder-open', '从资料库选择'),
      action,
    )
}
async function route(action, id, el) {
  if (action.endsWith('-menu') || action === 'more') return popAction(action, id, el)
  closePop()
  if (activeSettings.includes(action)) return settingAction(action, id, el)
  switch (action) {
    case 'new':
      return setNew()
    case 'toggle-side':
      return toggleSide()
    case 'close-side':
      return hideSide()
    case 'open-thread':
      return openThread(id)
    case 'search':
      return search()
    case 'settings':
      return settings()
    case 'control-settings':
      return settings('control')
    case 'prompts':
      return settings('prompt')
    case 'about':
      return settings('about')
    case 'close-modal':
      return closeModal()
    case 'template':
      return selectTemplate(id)
    case 'batch-ready':
      if (await batchTask()) {
        counts()
        attachments()
        renderControls()
        resizeTask()
        task.focus()
      }
      return
    case 'rotate':
      S.rotate = (S.rotate + 1) % templateGroups.length
      return starters()
    case 'pick-mode':
      S.mode = id
      attachments()
      return renderControls()
    case 'scope':
      S.onlyAttached = !S.onlyAttached
      attachments()
      return toast(S.onlyAttached ? '本轮文件检索只查附件和新建的成果' : '本轮可检索资料库与已有成果')
    case 'effort':
      return updateConfig({ deepseek_effort: id })
    case 'web-toggle':
      return updateConfig({ web: !S.cfg.web })
    case 'pick-model':
      if (
        (id === 'deepseek' && S.cfg.keys.deepseek !== 'saved') ||
        (id === 'custom' && !S.cfg.custom_model) ||
        (id === 'local' && !S.cfg.local_ready)
      )
        return settings('model', id)
      return updateConfig({ provider: id })
    case 'rename':
      return rename(id)
    case 'renamed': {
      const t = await api('thread', { id, name: $('#rename').value })
      if (S.t?.id === id) S.t = t
      closeModal()
      layout()
      return reloadSidebar()
    }
    case 'pin':
      await api('thread', { id, pinned: !S.threads.find((t) => t.id === id).pinned })
      return reloadSidebar()
    case 'delete-thread':
      return confirmDialog(
        '删除这条会话？',
        '这会删除对话和执行记录，已保存的成果与记忆会保留。',
        '删除会话',
        async () => {
          await api('delete-thread', { id })
          if (S.t?.id === id) setNew()
          delete S.drafts[id]
          await reloadSidebar()
        },
        true,
      )
    case 'export':
      return exportChat()
    case 'submit':
      if (busy()) return api('control', { run: busy().id, action: 'stop' })
      return send()
    case 'allow':
    case 'deny': {
      const r = taskById(id),
        p = r.pending
      if (!p || pendingActions.has(p.id)) return
      pendingActions.add(p.id)
      const root = el.closest('.approval')
      const body = root.querySelector('textarea')?.value
      $$('button', root).forEach((b) => (b.disabled = true))
      try {
        const exception = root.querySelector('.keep-exception')?.checked || false
        await api('control', { run: id, id: p.id, action, body, exception })
        delete S.pendingDrafts[p.id]
      } finally {
        pendingActions.delete(p.id)
        $$('button', root).forEach((b) => (b.disabled = false))
      }
      return
    }
    case 'resume':
      return send({ resume: id })
    case 'repeat': {
      const r = taskById(id)
      if (r.assets.length) {
        task.value = r.task
        resizeTask()
        task.focus()
        return
      }
      return send({
        task: r.task,
        attachments: r.attachments.map((d) => d.id),
        only_attached: r.only_attached,
      })
    }
    case 'reuse':
      task.value = taskById(id).task
      resizeTask()
      task.focus()
      return
    case 'copy-answer':
      return copy(taskById(id).answer)
    case 'copy-task':
      return copy(taskById(id).task)
    case 'copy-code':
      return copy(el.closest('pre').querySelector('code')?.textContent || '')
    case 'download-answer':
      return download('Muse-' + id.slice(0, 6) + '.md', taskById(id).answer)
    case 'download-review':
      return download('Muse-验收记录-' + id.slice(0, 8) + '.json', exportReview(taskById(id)))
    case 'inspector':
      return showInspector(S.inspecting ? null : S.runs.at(-1)?.id)
    case 'hide-inspector':
      return showInspector(null)
    case 'inspect-run':
      return showInspector(id)
    case 'enlarge':
      showModal(
        `${dialogHead('编辑任务')}<div class="dialog-content"><textarea rows="15" id="larger-input" placeholder="输入任务…" maxlength="16000">${esc(task.value)}</textarea></div><div class="modal-foot">${btn('close-modal', '', '取消', '', 'secondary')}${btn('accept-input', '', '完成', '', 'primary')}</div>`,
        'edit-dialog',
        'input',
      )
      $('#larger-input').focus()
      return
    case 'accept-input':
      task.value = $('#larger-input').value
      closeModal()
      resizeTask()
      task.focus()
      return
    case 'shutdown':
      return confirmDialog(
        '退出 Muse',
        '本地服务和已加载的模型将关闭。再次双击启动文件即可恢复。',
        '退出',
        async () => {
          await api('shutdown', {})
          stopPoll()
          clearTimeout(refreshTimer)
          uiLifetime.abort()
          clearSecrets()
          document.body.innerHTML =
            '<div class="goodbye"><img src="/mark.svg" alt="" width="52"><h2>已退出 Muse</h2><p>可以关闭此页面。再次双击「启动 Muse」即可回来。</p></div>'
        },
      )
    default:
      return libraryAction(action, id, el)
  }
}
function bind() {
  const listen = (el, event, handler) => el.addEventListener(event, handler, { signal: uiLifetime.signal })
  for (const el of $$('[data-icon]')) el.innerHTML = icon(el.dataset.icon)
  listen($('#modal'), 'close', () => {
    if ($('#modal').open) return
    if ($('#modal').contains($('#toast'))) document.body.append($('#toast'))
    clearSecrets()
    S.dialog = ''
    $('#modal').innerHTML = ''
  })
  listen(document, 'click', (e) => {
    const el = e.target.closest('[data-action]')
    if (!el) {
      if (!e.target.closest('#pop')) closePop()
      return
    }
    if (el.disabled) return
    const act = el.dataset.action
    if (['files', 'memory', 'artifacts', 'settings', 'search', 'about'].includes(act)) hideSide()
    route(act, el.dataset.id || '', el).catch(onError)
  })
  listen(document, 'input', (e) => {
    if (e.target.classList.contains('keep-exception')) {
      const allow = e.target.closest('.approval').querySelector('[data-action="allow"]')
      allow.disabled = !e.target.checked
      allow.textContent = e.target.checked ? '保留例外' : '确认保存'
      allow.setAttribute('aria-label', allow.textContent)
      return
    }
    if (e.target.classList.contains('pending-input')) {
      const id = e.target.dataset.id,
        value = e.target.value
      S.pendingDrafts[id] = value
      const p = busy()?.pending
      const counter = $('#length-' + id)
      if (counter) {
        counter.textContent = lengthOf(value) + (p?.limit != null ? ' / ' + p.limit : '') + ' 字'
        counter.classList.toggle('danger', p?.limit != null && lengthOf(value) > p.limit)
        if (p?.type === 'file') updateApproval(e.target.closest('.approval'), busy(), value)
      }
    }
  })
  task.oninput = resizeTask
  task.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
      if (!busy()) {
        e.preventDefault()
        send().catch(onError)
      }
    }
  })
  task.addEventListener('paste', (e) => {
    if (e.clipboardData.files.length) {
      e.preventDefault()
      upload(e.clipboardData.files).catch(onError)
    }
  })
  historyPanel.addEventListener(
    'scroll',
    () => {
      S.follow = historyPanel.scrollHeight - historyPanel.scrollTop - historyPanel.clientHeight < 78
    },
    { passive: true },
  )
  listen(document, 'keydown', (e) => {
    if (e.key === 'Escape') {
      closePop()
      hideSide()
      if (!$('#modal').open && innerWidth < 1080) showInspector(null)
    }
    if (e.ctrlKey || e.metaKey) {
      if (e.key.toLowerCase() === 'k' && !$('#modal').open) {
        e.preventDefault()
        setNew()
      }
      if (e.key === '/' && !$('#modal').open) {
        e.preventDefault()
        search()
      }
    }
  })
  let depth = 0
  const drop = $('#drop-overlay')
  function reset() {
    depth = 0
    drop.hidden = true
  }
  listen(document, 'dragenter', (e) => {
    if (e.dataTransfer.types.includes('Files')) {
      e.preventDefault()
      depth++
      if (!$('#modal').open) drop.hidden = false
    }
  })
  listen(document, 'dragover', (e) => {
    if (e.dataTransfer.types.includes('Files')) e.preventDefault()
  })
  listen(document, 'dragleave', (e) => {
    depth--
    if (depth <= 0) reset()
  })
  listen(document, 'drop', (e) => {
    e.preventDefault()
    reset()
    if (e.dataTransfer.files.length && (!$('#modal').open || S.dialog === 'library'))
      upload(e.dataTransfer.files, S.dialog !== 'library').catch(onError)
  })
  listen(window, 'resize', () => {
    closePop()
    resizeTask()
  })
  listen(document, 'visibilitychange', () => {
    if (!document.hidden) reloadSidebar(true).catch(() => {})
  })
}
async function start() {
  const data = await api('bootstrap')
  S.cfg = data.settings
  Object.assign(S, {
    version: data.version,
    roles: data.roles,
    modes: data.modes,
    threads: data.threads,
    docs: data.docs,
    memory: data.memory,
    mode: S.cfg.mode,
    draftRole: S.cfg.role,
  })
  $('#file-input').accept = data.formats.map((e) => '.' + e).join(',')
  shell.classList.toggle('collapsed', localStorage.getItem('muse-side') === '1')
  bind()
  counts()
  starters()
  setSettingsHooks({
    updated: async () => {
      layout()
      await reloadSidebar()
    },
  })
  setLibraryHooks({ updateCounts: counts, attachments })
  const saved = sessionStorage.getItem('muse-open')
  const recent = S.threads.find((t) => t.live && t.live.state === 'waiting') || S.threads.find((t) => t.live)
  if (saved && S.threads.some((t) => t.id === saved)) await openThread(saved)
  else if (recent) await openThread(recent.id)
  else layout()
  if (!S.t && innerWidth > 820) task.focus({ preventScroll: true })
}
start().catch((e) => {
  document.body.innerHTML = `<div class="goodbye"><img src="/mark.svg" width="52"><h2>暂时无法连接 Muse</h2><p>${esc(e.message)}</p><button class="primary" id="reload">重新连接</button></div>`
  $('#reload').onclick = () => location.reload()
})
