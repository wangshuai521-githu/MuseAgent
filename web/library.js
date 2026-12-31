import {
  S,
  $,
  $$,
  api,
  btn,
  esc,
  icon,
  toast,
  showModal,
  closeModal,
  dialogHead,
  stamp,
  fileIcon,
  download,
  copy,
  markdown,
  count,
} from './common.js'
let hooks = {},
  doc = null,
  listType = 'files',
  attachNext = false,
  uploading = false,
  fromList = false,
  afterOK = null
export function setLibraryHooks(o) {
  hooks = o
}
function empty(i, title, sub) {
  return `<div class="no-items">${icon(i, 32)}<h3>${esc(title)}</h3><p>${esc(sub)}</p></div>`
}
export function confirmDialog(title, body, ok, fn, destructive = false) {
  afterOK = fn
  showModal(
    `${dialogHead(title)}<div class="dialog-content"><p>${esc(body)}</p></div><div class="modal-foot">${btn('close-modal', '', '取消', '', 'secondary')}${btn('accept-confirm', '', ok, '', destructive ? 'critical' : 'primary')}</div>`,
    'small-modal',
    'confirm',
  )
}
function fileList() {
  const term = $('#doc-search').value.trim().toLowerCase()
  const all = S.docs.filter((d) =>
    listType === 'artifacts' ? d.kind === 'artifact' : listType === 'pick' || d.kind !== 'artifact',
  )
  const rows = all.filter((d) => d.name.toLowerCase().includes(term))
  $('#doc-list').innerHTML =
    rows
      .map(
        (d) => `<div class="library-row">
  <button class="row-main" data-action="${listType === 'pick' ? 'pick-one' : 'doc'}" data-id="${d.id}">
   <span class="file-box ${d.kind}">${icon(fileIcon(d.name), 21)}</span>
   <span class="row-text"><b>${esc(d.name)}</b><small>${d.kind === 'sample' ? '虚构示例' : d.kind === 'artifact' ? '成果 · 版本 ' + d.version : '本地资料'} · ${count(d.size)} 字 · ${stamp(d.updated)}</small></span></button>
    ${
      listType === 'pick'
        ? btn(
            'pick-one',
            S.files.includes(d.id) ? 'check-circle-2' : 'plus-circle',
            S.files.includes(d.id) ? '已选择' : '选择',
            d.id,
            'icon-btn',
          )
        : `<div class="row-buttons">${btn('attach-doc', 'paperclip', '加入对话', d.id, 'icon-btn')}${d.kind === 'artifact' ? btn('download-file', 'download', '下载文件', d.id, 'icon-btn') : btn('remove-doc', 'trash-2', '移出资料库', d.id, 'icon-btn')}</div>`
    }
 </div>`,
      )
      .join('') ||
    empty(
      'folder-open',
      term ? '没有匹配的文件' : listType === 'artifacts' ? '还没有成果' : '资料库是空的',
      term
        ? '换个文件名再试。'
        : listType === 'artifacts'
          ? '确认保存后的文稿、表格和代码会显示在这里。'
          : '导入文件或粘贴文字，Muse 就能查阅。',
    )
  if ($('#pick-done'))
    $('#pick-done').textContent = '完成选择' + (S.files.length ? ' · ' + S.files.length : '')
}
export async function showFiles(kind = 'files') {
  S.docs = await api('docs')
  hooks.updateCounts()
  listType = kind
  const isResult = kind === 'artifacts'
  const title = isResult ? '我的成果' : kind === 'pick' ? '选择参考资料' : '资料库'
  showModal(
    `${dialogHead(title, isResult ? '可查看版本、恢复历史内容或打开本机文件夹。' : '资料以文字形式存储。原文件不受影响，执行任务时模型可以检索这些资料。')}
 <div class="library-controls">
 <label class="search-box">${icon('search', 17)}<input id="doc-search" placeholder="搜索文件名" autocomplete="off"></label>
 ${isResult ? '' : btn('note', 'file-pen-line', '新建笔记', '', 'secondary') + btn('import', 'upload', '导入文件', '', 'primary')}
 </div><div id="doc-list" class="dialog-list"></div>
 <div class="modal-foot"><span class="help">${isResult ? '修改成果前会保留历史版本。' : '支持 TXT、Markdown、PDF、DOCX、CSV 和源代码等，每份最多 12 MB。'}</span><span class="grow"></span>${kind === 'pick' ? btn('pick-done', '', '完成选择', '', 'primary') : ''}</div>`,
    'library-dialog',
    'library',
  )
  $('#doc-search').oninput = fileList
  fileList()
}
export async function openDoc(id, version, focus = null) {
  if (S.dialog !== 'doc') fromList = S.dialog === 'library'
  doc = await api('doc?id=' + encodeURIComponent(id) + (version ? '&version=' + Number(version) : ''))
  const ext = doc.name.split('.').pop().toLowerCase()
  const isArt = doc.kind === 'artifact'
  const versionSel =
    doc.latest > 1
      ? `<select id="version" aria-label="文件版本">${Array.from(
          { length: doc.latest },
          (_, i) => doc.latest - i,
        )
          .map(
            (v) =>
              `<option value="${v}" ${v === doc.version ? 'selected' : ''}>版本 ${v}${v === doc.latest ? ' · 当前' : ''}</option>`,
          )
          .join('')}</select>`
      : ''
  showModal(
    `${dialogHead(doc.name, (isArt ? '成果文件' : doc.kind === 'sample' ? '虚构示例' : '导入文字') + ' · ' + count(doc.body.length) + ' 字 · ' + stamp(doc.updated))}
 <div class="doc-tools">${fromList ? btn('back-files', 'arrow-left', '返回列表') : ''}${versionSel}<span class="grow"></span>
 ${['md', 'markdown'].includes(ext) ? btn('toggle-raw', 'code', '原文') : ''}
 ${isArt && doc.version === doc.latest ? btn('edit-artifact', 'pencil', '编辑', id) : ''}${btn('copy-file', 'copy', '复制')}${btn('download-file', 'download', ['pdf', 'docx'].includes(ext) ? '下载文字' : '下载', id)}</div>
 <div class="doc-body">${['md', 'markdown'].includes(ext) ? `<div class="markdown">${markdown(doc.body)}</div>` : ''}
 <pre class="source" ${['md', 'markdown'].includes(ext) ? 'hidden' : ''}>${esc(doc.body)}</pre></div>
 <div class="modal-foot">${isArt ? btn('reveal', 'folder-open', '在资源管理器中打开', id) : ''}<span class="grow"></span>
 ${doc.version !== doc.latest ? btn('restore', '', '恢复为新版本', id, 'primary') : btn('attach-doc', 'paperclip', '加入对话', id, 'primary')}</div>`,
    'document-dialog',
    'doc',
  )
  if ($('#version'))
    $('#version').onchange = (e) => openDoc(id, e.target.value).catch((e) => toast(e.message, 'bad'))
  if (focus?.line) {
    const view = $('.doc-body .source')
    const raw = $('.doc-body .markdown')
    if (raw) raw.hidden = true
    view.hidden = false
    const toggle = $('[data-action="toggle-raw"]')
    if (toggle) toggle.innerHTML = icon('eye') + '预览'
    const lines = doc.body.split(/\r\n|[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]/)
    const n = Number(focus.line) - 1
    if (!lines[n]) return
    const units = Array.from(lines[n])
    const a = Number(focus.start || 0),
      b = a + Number(focus.count || units.length)
    const mark = document.createElement('mark')
    mark.className = 'citation-mark'
    mark.textContent = units.slice(a, b).join('')
    view.replaceChildren(
      lines.slice(0, n).join('\n') + (n ? '\n' : '') + units.slice(0, a).join(''),
      mark,
      units.slice(b).join('') + (n + 1 < lines.length ? '\n' : '') + lines.slice(n + 1).join('\n'),
    )
    const badge = document.createElement('small')
    badge.className = 'line-position'
    badge.textContent = 'v' + doc.version + ' · 第 ' + (n + 1) + ' 行'
    $('.doc-tools').prepend(badge)
    requestAnimationFrame(() => mark.scrollIntoView({ block: 'center' }))
  }
}
export async function showMemory() {
  S.memory = await api('memory')
  showModal(
    `${dialogHead('记忆', S.cfg.memory ? '已保存的偏好会随下一条任务一起提供给模型。' : '记忆已停用。你可以在运行设置中重新启用。')}
 <div class="library-controls"><span class="help">${S.memory.length} / 30 条</span><span class="grow"></span>${btn('add-memory', 'plus', '添加记忆', '', 'primary')}</div>
 <div class="dialog-list memory-list">${
   S.memory
     .map(
       (m) => `<div class="memory-card">
 <div><strong>${esc(m.name)}</strong><p>${esc(m.value)}</p><small>${stamp(m.updated)}</small></div>
 <div class="row-buttons">${btn('add-memory', 'pencil', '编辑记忆', m.id, 'icon-btn') + btn('forget', 'trash-2', '移除记忆', m.id, 'icon-btn')}</div></div>`,
     )
     .join('') || empty('brain', '还没有长期记忆', '可以告诉 Muse「记住我的回复偏好，先给结论，再给依据」。')
 }</div>`,
    'library-dialog',
    'memory',
  )
}
function noteForm(id, memory) {
  const m = S.memory.find((m) => m.id === id)
  showModal(
    `${dialogHead(memory ? (m ? '编辑记忆' : '添加记忆') : '新建笔记')}
 <div class="dialog-content">
 <label class="field"><span>${memory ? '偏好名称' : '文件名'}</span><input id="note-title" autocomplete="off" value="${esc(m?.name || '')}" ${m ? 'readonly' : ''} maxlength="${memory ? 50 : 140}" placeholder="${memory ? '例如，写作风格' : '例如，客户访谈.md'}"></label>
 <label class="field"><span>${memory ? '内容' : '笔记正文'}</span><textarea rows="${memory ? 4 : 10}" maxlength="${memory ? 450 : 500000}" id="note-text" placeholder="输入文字…">${esc(m?.value || '')}</textarea></label><small id="note-error" class="danger"></small></div>
 <div class="modal-foot">${btn(memory ? 'memory' : 'back-files', '', '取消', '', 'secondary')}${btn(memory ? 'save-memory' : 'save-note', '', '保存', '', 'primary')}</div>`,
    'edit-dialog',
    memory ? 'memory-edit' : 'note',
  )
  $(m ? '#note-text' : '#note-title').focus()
}
export function askFiles(attach = true) {
  attachNext = attach
  const input = $('#file-input')
  input.value = ''
  input.click()
}
function toBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result.split(',')[1])
    reader.onerror = () => reject(Error('文件无法读取'))
    reader.readAsDataURL(file)
  })
}
export function pick(id, removeAllowed = true) {
  if (S.files.includes(id)) {
    if (removeAllowed) S.files = S.files.filter((x) => x !== id)
  } else if (S.files.length < 8) S.files.push(id)
  else throw Error('每条任务最多附加 8 份资料。')
  hooks.attachments()
}
export async function upload(files, attach = true) {
  if (!files.length) return
  if (uploading) throw Error('请等待当前导入完成。')
  if (files.length > 25) throw Error('一次请导入不超过 25 份资料。')
  if (attach && files.length + S.files.length > 8) throw Error('每条任务最多附加 8 份资料。')
  uploading = true
  const failures = [],
    added = []
  try {
    for (const [i, f] of [...files].entries()) {
      try {
        if (f.size > 12 * 1024 * 1024) throw Error('文件超过 12 MB')
        toast('正在导入 ' + (i + 1) + ' / ' + files.length, 'ok', 28000)
        const doc = await api('import', { name: f.name, data: await toBase64(f) })
        added.push(doc.id)
      } catch (e) {
        failures.push(f.name + ' · ' + e.message)
      }
    }
    S.docs = await api('docs')
    hooks.updateCounts()
    if (attach) for (const id of added) pick(id, false)
    if (S.dialog === 'library') fileList()
    if (failures.length)
      toast(failures[0] + (failures.length > 1 ? ' 等 ' + failures.length + ' 项失败' : ''), 'bad', 6000)
    else toast('已导入 ' + added.length + ' 份资料')
  } finally {
    uploading = false
  }
}
export const isUploading = () => uploading
$('#file-input').addEventListener('change', (e) =>
  upload(e.target.files, attachNext).catch((e) => toast(e.message, 'bad')),
)
export async function libraryAction(action, id, el) {
  if (action === 'save-answer' || action === 'edit-artifact') {
    const edit = action === 'edit-artifact'
    const r = S.runs.find((r) => r.id === id)
    const body = edit ? doc.body : r.answer
    const name = edit
      ? doc.name
      : (r.task
          .replace(/[<>:"/\\|?*\x00-\x1f]/g, '')
          .trim()
          .slice(0, 26) || '回答') + '.md'
    showModal(
      `${dialogHead(edit ? '编辑成果' : '存入我的成果', edit ? '保存后将创建新版本，原有版本仍可查看。' : '文件保存在本机，可在「我的成果」中继续编辑。')}
   <div class="dialog-content"><label class="field"><span>文件名</span><input id="save-name" maxlength="140" value="${esc(name)}" ${edit ? 'readonly' : ''}></label>
    <label class="field"><span>完整正文</span><textarea id="save-body" rows="14" maxlength="500000">${esc(body)}</textarea></label>
    <span id="save-error" class="danger"></span></div>
   <div class="modal-foot">${btn('close-modal', '', '取消', '', 'secondary')}${btn('manual-save', 'check', edit ? '保存新版本' : '确认保存', edit ? id : '', 'primary')}</div>`,
      'document-dialog',
      'manual-save',
    )
    return
  }
  if (action === 'manual-save') {
    el.disabled = true
    try {
      const result = await api('manual-save', {
        name: $('#save-name').value,
        body: $('#save-body').value,
        id,
        version: id ? doc.version : 0,
      })
      S.docs = await api('docs')
      hooks.updateCounts()
      await openDoc(result.id)
      toast('已保存到我的成果')
    } catch (e) {
      if ($('#save-error')) $('#save-error').textContent = e.message
      else throw e
    } finally {
      el.disabled = false
    }
    return
  }
  if (action === 'files') return showFiles()
  if (action === 'artifacts') return showFiles('artifacts')
  if (action === 'pick-docs') return showFiles('pick')
  if (action === 'pick-one') {
    pick(id)
    fileList()
    return
  }
  if (action === 'attach-doc' || action === 'pick-done') {
    if (action === 'attach-doc') pick(id, false)
    closeModal()
    $('#task').focus()
    return
  }
  if (action === 'remove-attachment') {
    pick(id)
    return
  }
  if (action === 'import') {
    askFiles(listType === 'pick')
    return
  }
  if (action === 'attach-new') {
    askFiles()
    return
  }
  if (action === 'back-files') return showFiles(listType)
  if (action === 'doc') return openDoc(id, el.dataset.version, el.dataset)
  if (action === 'reveal') return api('reveal', { id })
  if (action === 'copy-file') return copy(doc.body)
  if (action === 'toggle-raw') {
    const raw = $('.doc-body .source')
    raw.hidden = !raw.hidden
    $('.doc-body .markdown').hidden = !raw.hidden
    el.innerHTML = icon(raw.hidden ? 'code' : 'eye') + (raw.hidden ? '原文' : '预览')
    return
  }
  if (action === 'download-file') {
    const d = S.dialog === 'doc' ? doc : await api('doc?id=' + id)
    const name = /\.(docx|pdf)$/i.test(d.name) ? d.name + '.txt' : d.name
    download(name, d.body)
    return
  }
  if (action === 'remove-doc') {
    const d = S.docs.find((d) => d.id === id)
    return confirmDialog(
      '移出资料库',
      '移除「' + d.name + '」在 Muse 中的副本。原文件和已有会话中的引用会保留。',
      '确认移除',
      async () => {
        await api('remove-doc', { id })
        S.files = S.files.filter((x) => x !== id)
        hooks.attachments()
        await showFiles(listType)
      },
      true,
    )
  }
  if (action === 'restore') {
    return confirmDialog(
      '恢复旧版本',
      '将版本 ' + doc.version + ' 的内容另存为新的当前版本，已有历史仍可查看。',
      '恢复',
      async () => {
        await api('restore', { id, version: doc.version, latest: doc.latest })
        S.docs = await api('docs')
        hooks.updateCounts()
        await openDoc(id)
        toast('已恢复为新版本')
      },
    )
  }
  if (action === 'note' || action === 'add-memory') {
    noteForm(id, action === 'add-memory')
    return
  }
  if (action === 'memory') return showMemory()
  if (action === 'save-note' || action === 'save-memory') {
    const name = $('#note-title').value.trim(),
      value = $('#note-text').value
    try {
      if (action === 'save-note') {
        if (!name) throw Error('请先输入文件名。')
        const d = await api('note', { name: name.includes('.') ? name : name + '.md', body: value })
        if (listType === 'pick') pick(d.id, false)
        await showFiles(listType)
        hooks.attachments()
      } else {
        await api('memory', { name, value })
        await showMemory()
      }
    } catch (e) {
      $('#note-error').textContent = e.message
    }
    return
  }
  if (action === 'forget') {
    const name = S.memory.find((m) => m.id === id)?.name
    return confirmDialog(
      '移除记忆',
      '以后不再将「' + name + '」自动加入系统提示词。',
      '移除',
      async () => {
        await api('forget', { id })
        await showMemory()
      },
      true,
    )
  }
  if (action === 'accept-confirm' && afterOK) {
    const f = afterOK
    afterOK = null
    closeModal()
    await f()
  }
}
