import { useState } from 'react'

import { api } from '../api'
import { plainDate, today } from '../format'
import type { Meta } from '../types'
import { Field, Modal } from '../ui'
import { getWho } from '../who'

/** 新建项目。取号、建目录树、写 project.json 都在后端一步做完。 */
export default function NewProject({ meta, onClose, onCreated }: {
  meta: Meta
  onClose: () => void
  onCreated: (id: string) => void
}) {
  const [name, setName] = useState('')
  const [client, setClient] = useState('')
  const [owner, setOwner] = useState(getWho())
  const [start, setStart] = useState(() => {
    const t = today()
    return `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6)}`
  })
  const [planEnd, setPlanEnd] = useState('')
  const [amount, setAmount] = useState('')
  const [template, setTemplate] = useState(meta.templates[0]?.name || '')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const submit = async () => {
    if (!name.trim()) { setErr('项目名不能为空'); return }
    setBusy(true)
    setErr('')
    try {
      const { id } = await api.create({
        name: name.trim(),
        client: client.trim(),
        owner: owner.trim(),
        startDate: plainDate(start),
        planEndDate: plainDate(planEnd),
        contractAmount: Number(amount) * 10000 || 0,
        template,
      })
      onCreated(id)
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
      setBusy(false)
    }
  }

  return (
    <Modal
      title="新建项目"
      sub="会在共享盘上自动取号、建好整套目录"
      onClose={onClose}
      footer={
        <>
          <button className="bt ghost" onClick={onClose} disabled={busy}>取消</button>
          <button className="bt" onClick={() => void submit()} disabled={busy}>
            {busy ? '正在建目录…' : '建立'}
          </button>
        </>
      }
    >
      {err ? <div className="banner err" style={{ marginTop: 0, marginBottom: 14 }}>{err}</div> : null}

      <Field label="项目名" required hint="不要带 \ 或 /，其余随意。以后可以改，改了盘上目录名跟着改。">
        <input
          type="text"
          value={name}
          autoFocus
          placeholder="比如 霞客国际文旅中心 巡游演艺"
          onChange={(e) => setName(e.target.value)}
        />
      </Field>

      <div className="row">
        <Field label="客户">
          <input type="text" value={client} onChange={(e) => setClient(e.target.value)} />
        </Field>
        <Field label="负责人">
          <input type="text" value={owner} onChange={(e) => setOwner(e.target.value)} />
        </Field>
      </div>

      <div className="row">
        <Field label="开始日期" hint="进目录名，也是主表排序依据">
          <input type="date" value={start} onChange={(e) => setStart(e.target.value)} />
        </Field>
        <Field label="计划完成">
          <input type="date" value={planEnd} onChange={(e) => setPlanEnd(e.target.value)} />
        </Field>
      </div>

      <div className="row">
        <Field label="合同额（万）" hint="没定就留空，以后在详情页里填">
          <input
            type="number"
            value={amount}
            min="0"
            step="0.1"
            placeholder="0"
            onChange={(e) => setAmount(e.target.value)}
          />
        </Field>
        <Field label="目录模板" hint={meta.templates.length < 2 ? '目前只有一套' : ''}>
          <select value={template} onChange={(e) => setTemplate(e.target.value)}>
            {meta.templates.map((t) => <option key={t.name} value={t.name}>{t.name}</option>)}
          </select>
        </Field>
      </div>
    </Modal>
  )
}
