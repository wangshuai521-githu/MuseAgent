import { S, $, esc, btn, api, dialogHead, showModal, closeModal } from './common.js'

const isTable = (d) => d.kind === 'file' && /\.(csv|tsv)$/i.test(d.name)

export function prepareBatch() {
  const tables = S.docs.filter(isTable)
  const selected = tables.find((d) => S.files.includes(d.id))
  const options = tables.map((d) =>
    '<option value="' + esc(d.id) + '"' + (d === selected ? ' selected' : '') +
    '>' + esc(d.name) + ' · v' + d.version + '</option>',
  ).join('')
  const replacing = S.files.length > 0 || $('#task').value.trim()
  showModal(
    dialogHead('核算采购批次', '只读核算 · 不调用模型') +
      '<div class="dialog-content batch-choice">' +
      '<label>批次明细<select id="batch-source">' +
      '<option value="">虚构示例 · 3 批，13、26、34 件</option>' + options +
      '</select></label>' +
      '<label>人民币单价（元 / 件）<input id="batch-price" inputmode="decimal" value="' +
      (selected ? '' : '27') + '" placeholder="例如 18.25"></label>' +
      '<p id="batch-hint"></p>' +
      '<p class="help">也可在资料库导入 CSV 或 TSV。首行写“批次,件数”，每行一个批次，件数为非负整数。暂不计折扣、税费或运费。</p>' +
      (replacing ? '<p class="help">本次将替换输入框中的草稿和所选附件。已导入的资料会保留。</p>' : '') +
      '</div><div class="modal-foot">' + btn('close-modal', '', '取消', '', 'secondary') +
      btn('batch-ready', '', '填入任务', '', 'primary') + '</div>',
    'small-modal', 'batch',
  )
  const source = $('#batch-source')
  const update = () => {
    $('#batch-hint').textContent = source.value
      ? '只查选中的原件。请用本次核算的真实单价，至多两位小数。'
      : '填入任务时将把示例采购.csv 加入本机资料库，标为虚构示例。'
  }
  source.onchange = () => {
    $('#batch-price').value = source.value ? '' : '27'
    update()
  }
  update()
}
export async function batchTask() {
  const input = $('#batch-price')
  const price = input.value.trim()
  if (!/^(?:0|[1-9]\d{0,7})(?:\.\d{1,2})?$/.test(price) || Number(price) <= 0) {
    input.focus()
    throw Error('请填写大于零的单价，整数不超过八位，小数不超过两位。')
  }
  let id = $('#batch-source').value
  if (!id) id = (await api('purchase-example', {})).id
  const docs = await api('docs')
  if (S.dialog !== 'batch' || input !== $('#batch-price')) return false
  const doc = docs.find((d) => d.id === id)
  if (!doc) throw Error('原件已被移除，请重新选择。')
  S.docs = docs
  S.files = [id]
  S.onlyAttached = true
  S.mode = 'read'
  S.draftRole = 'general'
  $('#task').value = '请核算附件的总件数和采购总金额，每件 ' + price + ' 元。'
  closeModal()
  return true
}
