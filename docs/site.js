'use strict'
;(() => {
  const byId = (id) => document.getElementById(id)
  const text = (tag, value) => {
    const node = document.createElement(tag)
    node.textContent = value
    return node
  }
  const rows = byId('rows')
  const price = byId('price')
  const error = byId('error')
  const review = byId('review')
  const edit = byId('edit')
  const save = byId('save')
  let nextId = 1
  let reviewed = ''

  function appendRow(value = '') {
    if (rows.children.length >= 12) return
    const id = 'P' + String(nextId++).padStart(2, '0')
    const row = document.createElement('tr')
    row.dataset.id = id
    row.innerHTML = '<td></td><td><input inputmode="numeric" maxlength="9" autocomplete="off"></td>' +
      '<td>—</td><td><button><svg aria-hidden="true"><use href="#close"/></svg></button></td>'
    row.cells[0].textContent = id
    const input = row.querySelector('input')
    const del = row.querySelector('button')
    input.value = value
    input.setAttribute('aria-label', id + ' 件数')
    input.addEventListener('input', refresh)
    del.setAttribute('aria-label', '删除批次 ' + id)
    del.title = '删除批次 ' + id
    del.addEventListener('click', () => {
      if (rows.children.length <= 1) return
      const neighbor = row.nextElementSibling || row.previousElementSibling
      row.remove()
      refresh()
      neighbor.querySelector('input').focus()
    })
    rows.append(row)
    return input
  }

  function refresh() {
    const cents = Batches.unit(price.value)
    price.setAttribute('aria-invalid', String(!cents))
    const data = Array.from(rows.children, (row) => {
      const input = row.querySelector('input')
      const valid = Batches.qty(input.value)
      input.setAttribute('aria-invalid', String(!valid))
      row.querySelector('button').disabled = rows.children.length <= 1
      row.cells[2].textContent = valid && cents
        ? Batches.money(BigInt(input.value.normalize('NFKC').trim()) * cents) : '—'
      return { id: row.dataset.id, value: input.value }
    })
    byId('add').disabled = data.length >= 12
    byId('add').title = data.length >= 12 ? '网页试算最多 12 批' : '新建一行'
    try {
      const result = Batches.calculate(data, price.value)
      byId('amount').textContent = '¥' + Batches.money(result.total)
      byId('equation').textContent = result.count + ' 件 × ' + Batches.money(result.cents) + ' 元'
      error.hidden = true
      error.textContent = ''
      review.disabled = false
      return result
    } catch (e) {
      byId('amount').textContent = '—'
      byId('equation').textContent = '请检查输入'
      error.hidden = false
      error.textContent = e.message
      review.disabled = true
      return null
    }
  }

  function mode(checking) {
    byId('entry').hidden = checking
    byId('approval').hidden = !checking
    byId('wb-title').textContent = checking ? '确认采购明细' : '批次核算'
    byId('wb-help').textContent = checking ? '对照每批小计和总金额，确认后保存在本机。' : '改一改件数或单价，看看总价怎么变。'
    byId('saved').textContent = ''
    if (!checking) {
      reviewed = ''
      byId('receipt').textContent = ''
    }
  }

  function reset() {
    nextId = 1
    rows.replaceChildren()
    ;[13, 26, 34].forEach(appendRow)
    price.value = '27.00'
    mode(false)
    refresh()
  }
  byId('reset').addEventListener('click', reset)
  byId('add').addEventListener('click', () => {
    const input = appendRow()
    refresh()
    input?.focus()
  })
  price.addEventListener('input', refresh)
  review.addEventListener('click', () => {
    const result = refresh()
    if (!result) return
    reviewed = Batches.receipt(result)
    byId('receipt').textContent = reviewed
    mode(true)
    save.focus({ preventScroll: true })
  })
  edit.addEventListener('click', () => {
    mode(false)
    refresh()
    rows.querySelector('input').focus({ preventScroll: true })
  })
  save.addEventListener('click', () => {
    const result = refresh()
    if (!reviewed || !result || Batches.receipt(result) !== reviewed) {
      mode(false)
      error.textContent = '数据有变化，请重新核对明细。'
      error.hidden = false
      return
    }
    const blob = new Blob(['\ufeff' + reviewed.replaceAll('\n', '\r\n')], { type: 'text/plain;charset=utf-8' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = 'MuseAgent-采购明细.txt'
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(link.href), 5000)
    byId('saved').textContent = '已请求下载，请在浏览器下载列表中查看。'
  })
  reset()

  let scenario = 0
  const examples = byId('examples')
  const options = byId('choice')
  function selectCase(index, side) {
    scenario = index
    const sample = MUSE_EXAMPLES.cases[index]
    const row = sample.records[side]
    Array.from(examples.children).forEach((b, i) => b.setAttribute('aria-pressed', String(i === index)))
    Array.from(options.children).forEach((b, i) => b.setAttribute('aria-pressed', String(i === side)))
    byId('question').textContent = sample.question
    byId('quotation').replaceChildren(...row.source.split('\n').map((line, i) => {
      const p = text('div', '')
      p.className = 'line'
      p.append(text('small', '第 ' + (i + 1) + ' 行'), text('span', line))
      return p
    }))
    byId('decision').textContent = row.found ? '原文匹配' : '需要复核'
    byId('decision').classList.toggle('caution', !row.found)
    byId('reason').textContent = row.reason
  }
  MUSE_EXAMPLES.cases.forEach((item, i) => {
    const b = text('button', item.label)
    b.prepend(text('span', '0' + (i + 1)))
    b.addEventListener('click', () => selectCase(i, 0))
    examples.append(b)
  })
  Array.from(options.children).forEach((b, i) => b.addEventListener('click', () => selectCase(scenario, i)))
  selectCase(0, 0)

  const shot = byId('shot')
  const viewer = byId('viewer')
  const shots = Array.from(document.querySelectorAll('[data-shot]'))
  shots.forEach((b) => b.addEventListener('click', () => {
    shots.forEach((node) => node.setAttribute('aria-pressed', String(node === b)))
    shot.src = b.dataset.image || 'images/' + b.dataset.shot + '.png'
    shot.alt = b.querySelector('em').textContent
  }))
  byId('zoom').addEventListener('click', () => {
    byId('full').src = shot.src
    byId('full').alt = shot.alt
    viewer.showModal()
  })
  byId('dismiss').addEventListener('click', () => viewer.close())
  viewer.addEventListener('click', (e) => { if (e.target === viewer) viewer.close() })
  byId('requests').textContent = '共发出 ' + MUSE_EXAMPLES.requests + ' 次模型请求，'
  MUSE_EXAMPLES.steps.forEach((step, i) => {
    const detail = document.createElement('details')
    const s = document.createElement('summary')
    s.append(text('small', '0' + (i + 1)), text('span', step.title), text('code', step.tool))
    detail.append(s, text('pre', step.detail))
    detail.open = step.tool === 'calculate'
    byId('steps').append(detail)
  })
})()
