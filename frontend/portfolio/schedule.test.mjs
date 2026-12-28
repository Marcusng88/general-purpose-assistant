// Node 22.18+ strips TypeScript syntax natively.
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {nextTime} from './runtime.ts'

const now = Date.parse('2026-05-02T03:47:00Z')
const next = (type, trigger_config) => nextTime({type, trigger_config}, now)

test('one-shot uses the saved instant', () => {
  assert.equal(next('oneshot',{run_at:'2026-05-02T12:00:00+08:00'}),'2026-05-02T04:00:00.000Z')
  assert.throws(() => next('oneshot',{}))
})
test('interval and heartbeat coalesce missed ticks', () => {
  for (const type of ['interval','heartbeat']) {
    assert.equal(next(type,{interval_minutes:30}),'2026-05-02T04:17:00.000Z')
    assert.throws(() => next(type,{interval_minutes:0}))
  }
})
test('five-field cron uses the chosen time zone', () => {
  assert.equal(next('cron',{cron:'0 12 * * *',tz:'Asia/Kuala_Lumpur'}),'2026-05-02T04:00:00.000Z')
  assert.throws(() => next('cron',{cron:'* * * * * *'}))
})
