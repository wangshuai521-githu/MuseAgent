/* Cent-based arithmetic shared by the browser demo and the Node test suite. */
'use strict'
const Batches = (() => {
  const clean = (v) => String(v).normalize('NFKC').trim()
  const qty = (v) => /^(0|[1-9][0-9]{0,8})$/.test(clean(v))
  const unit = (v) => {
    const raw = clean(v)
    if (!/^(0|[1-9][0-9]{0,7})(?:\.[0-9]{1,2})?$/.test(raw)) return 0n
    const [whole, fraction = ''] = raw.split('.')
    return BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0'))
  }
  const money = (cents) =>
    (cents / 100n).toLocaleString('en-US') + '.' + String(cents % 100n).padStart(2, '0')

  function calculate(rows, price) {
    if (!rows.length || rows.length > 12) throw Error('试算支持 1 到 12 个批次。')
    const cents = unit(price)
    if (cents <= 0n) throw Error('请填写大于 0 的单价，整数最多 8 位，小数最多 2 位。')
    const ids = new Set()
    let count = 0n
    const items = rows.map(({ id, value }) => {
      if (!/^P\d{2,}$/.test(id) || ids.has(id)) throw Error('请检查批次编号。')
      ids.add(id)
      if (!qty(value)) throw Error(id + ' 的件数应为 0 到 999999999 的整数，不可为空。')
      const n = BigInt(clean(value))
      count += n
      return { id, n, subtotal: n * cents }
    })
    const total = items.reduce((sum, b) => sum + b.subtotal, 0n)
    if (total !== count * cents) throw Error('总数复算存在差异，请重新核对。')
    return { items, total, count, cents }
  }

  function receipt({ items, total, count, cents }) {
    return [
      'MuseAgent  /  采购明细（浏览器试算）',
      '',
      ...items.map((r) => r.id + '    ' + r.n + ' 件    ¥' + money(r.subtotal)),
      '',
      '总件数    ' + count + ' 件',
      '每件单价  ¥' + money(cents),
      '总金额    ¥' + money(total),
      '',
      '整表采用统一单价，不含折扣、税费和运费。',
      '仅供核对，未提交订单。',
    ].join('\n')
  }
  return { qty, unit, money, calculate, receipt }
})()
if (typeof module !== 'undefined') module.exports = Batches
