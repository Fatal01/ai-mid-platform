import { useState } from 'react'

import { api } from '../api'
import { dashDate, money, plainDate, today, wan } from '../format'
import type { Payment, Project } from '../types'
import { Field } from '../ui'

/** 收付款一笔一笔记，已收/未收自动汇总。合同额是手填的。 */
export default function Payments({ p, payments, payTypes, payDirections, onChanged, onErr }: {
  p: Project
  payments: Payment[]
  payTypes: string[]
  payDirections: string[]
  onChanged: () => void
  onErr: (e: unknown) => void
}) {
  const [adding, setAdding] = useState(false)
  const [dir, setDir] = useState(payDirections[0] || '收')
  const [kind, setKind] = useState(payTypes[0] || '')
  const [amount, setAmount] = useState('')
  const [date, setDate] = useState(() => {
    const t = today()
    return `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6)}`
  })
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)

  const add = async () => {
    const n = Number(amount)
    if (!n || n <= 0) { onErr(new Error('金额要大于 0')); return }
    setBusy(true)
    try {
      await api.addPayment(p.id, {
        date: plainDate(date),
        amount: n * 10000,
        direction: dir,
        payType: kind,
        note: note.trim(),
      })
      setAmount('')
      setNote('')
      setAdding(false)
      onChanged()
    } catch (e) {
      onErr(e)
    } finally {
      setBusy(false)
    }
  }

  const del = async (id: number) => {
    setBusy(true)
    try {
      await api.delPayment(p.id, id)
      onChanged()
    } catch (e) {
      onErr(e)
    } finally {
      setBusy(false)
    }
  }

  const pct = p.contractAmount > 0
    ? Math.min(100, Math.round((p.received / p.contractAmount) * 100))
    : 0

  return (
    <div>
      <div style={{ display: 'flex', gap: 10, marginBottom: 14, flexWrap: 'wrap' }}>
        <Box label="合同额" value={`${wan(p.contractAmount)} 万`} />
        <Box label="已收" value={`${wan(p.received)} 万`} accent />
        <Box label="未收" value={`${wan(p.unreceived)} 万`} warn={p.unreceived > 0} />
        {p.paid > 0 ? <Box label="已付出" value={`${wan(p.paid)} 万`} /> : null}
      </div>

      {p.contractAmount > 0 ? (
        <div style={{ marginBottom: 16 }}>
          <div style={{ height: 6, background: '#EDF0F5', borderRadius: 4, overflow: 'hidden' }}>
            <div style={{ width: `${pct}%`, height: '100%', background: 'var(--ac)' }} />
          </div>
          <div className="hint">已收 {pct}%</div>
        </div>
      ) : (
        <div className="hint" style={{ marginBottom: 14 }}>合同额还没填，填了才能算未收款。</div>
      )}

      {payments.length === 0 ? (
        <div className="empty" style={{ padding: '34px 20px' }}>
          <b>还没有款项记录</b>收到钱就来记一笔。
        </div>
      ) : (
        <div className="list">
          {payments.map((x, i) => (
            <div
              key={x.id}
              style={{
                display: 'flex', alignItems: 'center', gap: 11, padding: '10px 14px',
                borderTop: i ? '1px solid var(--line)' : 0, fontSize: 13.5,
              }}
            >
              <span style={{
                flex: 'none', width: 26, height: 22, borderRadius: 6, display: 'grid', placeItems: 'center',
                fontSize: 11.5, fontWeight: 600,
                background: x.direction === '收' ? 'var(--okbg)' : '#F1F3F7',
                color: x.direction === '收' ? 'var(--ok)' : 'var(--tx2)',
              }}>
                {x.direction}
              </span>
              <span style={{ fontWeight: 600, minWidth: 92 }}>{money(x.amount)}</span>
              <span style={{ color: 'var(--tx2)', fontSize: 12.5, minWidth: 58 }}>{x.payType}</span>
              <span style={{ color: 'var(--tx3)', fontSize: 12.5 }}>{dashDate(x.date)}</span>
              <span style={{
                flex: 1, minWidth: 0, color: 'var(--tx2)', fontSize: 12.5,
                overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
              }}>
                {x.note}
              </span>
              <button className="linkbt mut" disabled={busy} onClick={() => void del(x.id)}>删除</button>
            </div>
          ))}
        </div>
      )}

      {adding ? (
        <div style={{
          marginTop: 14, padding: '15px 16px 4px', border: '1px solid var(--acl)',
          background: 'var(--soft)', borderRadius: 12,
        }}>
          <div className="row">
            <Field label="收/付">
              <select value={dir} onChange={(e) => setDir(e.target.value)}>
                {payDirections.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </Field>
            <Field label="类型">
              <select value={kind} onChange={(e) => setKind(e.target.value)}>
                {payTypes.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </Field>
            <Field label="金额（万）">
              <input type="number" value={amount} min="0" step="0.1" autoFocus onChange={(e) => setAmount(e.target.value)} />
            </Field>
            <Field label="日期">
              <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
            </Field>
          </div>
          <Field label="备注">
            <input type="text" value={note} placeholder="可留空" onChange={(e) => setNote(e.target.value)} />
          </Field>
          <div style={{ display: 'flex', gap: 9, paddingBottom: 12 }}>
            <button className="bt sm" disabled={busy} onClick={() => void add()}>记下</button>
            <button className="bt sm ghost" disabled={busy} onClick={() => setAdding(false)}>取消</button>
          </div>
        </div>
      ) : (
        <button className="bt sm ghost" style={{ marginTop: 14 }} onClick={() => setAdding(true)}>
          ＋ 记一笔
        </button>
      )}
    </div>
  )
}

function Box({ label, value, accent, warn }: {
  label: string
  value: string
  accent?: boolean
  warn?: boolean
}) {
  return (
    <div style={{
      flex: '1 1 0', minWidth: 108, background: accent ? 'var(--soft)' : warn ? 'var(--wbg)' : '#fff',
      border: `1px solid ${accent ? 'var(--acl)' : warn ? 'var(--wline)' : 'var(--line)'}`,
      borderRadius: 11, padding: '11px 14px',
    }}>
      <div style={{
        fontSize: 18, fontWeight: 600, letterSpacing: '-.4px',
        color: accent ? 'var(--actx)' : warn ? 'var(--wtx)' : 'var(--tx)',
      }}>
        {value}
      </div>
      <div style={{ fontSize: 12, color: 'var(--tx2)', marginTop: 2 }}>{label}</div>
    </div>
  )
}
