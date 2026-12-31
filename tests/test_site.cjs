'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const { qty, unit, money, calculate, receipt } = require('../docs/batches.js')
const asRows = (...values) => values.map((value, i) => ({ id: 'P' + String(i + 1).padStart(2, '0'), value }))
test('page controls have unique IDs and local links resolve', () => {
  const html = readFileSync(require.resolve('../docs/index.html'), 'utf8')
  const ids = Array.from(html.matchAll(/\sid="([^"]+)"/g), match => match[1])
  const keys = new Set(ids)
  assert.equal(ids.length, keys.size)
  for (const [, id] of html.matchAll(/href="#([^"]+)"/g)) assert.ok(keys.has(id), id)
  const js = readFileSync(require.resolve('../docs/site.js'), 'utf8')
  for (const [, id] of js.matchAll(/byId\('([^']+)'\)/g)) assert.ok(keys.has(id), id)
})
test('initial sheet, line items and downloadable content', () => {
  const r = calculate(asRows(13, 26, 34), '27')
  assert.equal(r.count, 73n)
  assert.equal(r.total, 197100n)
  assert.deepEqual(r.items.map(row => row.subtotal), [35100n, 70200n, 91800n])
  assert.match(receipt(r), /总件数\s+73 件/)
  assert.match(receipt(r), /总金额\s+¥1,971\.00/)
})
test('decimal editing and a zero row', () => {
  assert.equal(money(calculate(asRows('０', '３'), '0.07').total), '0.21')
  assert.equal(money(calculate(asRows(7, 18, 36), '18.25').total), '1,113.25')
  assert.equal(unit('27.5'), 2750n)
})
test('integer cents beyond Number safe integer range', () => {
  const huge = calculate(asRows('999999999', '999999999'), '99999999.99')
  assert.equal(huge.total, 1999999998n * 9999999999n)
  assert.equal(money(huge.total), '199,999,999,780,000,000.02')
})
test('invalid input never produces a price', () => {
  for (const text of ['', '-1', '1.5', '00', '1e2', '1000000000', '￥10']) {
    assert.equal(qty(text), false)
    assert.throws(() => calculate(asRows(text), '5'))
  }
  for (const text of ['0', '0.00', '1.234', '-2', '10.', '1,234', '100000000', 'NaN']) {
    assert.equal(unit(text), 0n)
    assert.throws(() => calculate(asRows(2), text))
  }
})
test('row limits and duplicate IDs', () => {
  assert.throws(() => calculate([], '10'))
  assert.throws(() => calculate(asRows(...Array(13).fill(5)), '10'))
  assert.throws(() => calculate(asRows(3).concat(asRows(5)), '10'))
})
