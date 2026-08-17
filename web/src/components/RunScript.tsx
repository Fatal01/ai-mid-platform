import { useMemo, useState } from 'react'

import { api } from '../api'
import { plainDate, today } from '../format'
import type { RunResult, ScriptDef } from '../types'
import { Field, Modal } from '../ui'

/** 按 manifest 自动生成的表单。加一个能力 = 加一个脚本文件夹，
 *  这里不需要为哪个脚本写专门的代码。 */
export default function RunScript({ pid, script, seedFiles, onClose, onDone }: {
  /** 空串 = 不挂项目的全局脚本（每日汇报），走 /api/run/{slug}。 */
  pid: string
  script: ScriptDef
  seedFiles?: File[]
  onClose: () => void
  onDone: (r: RunResult) => void
}) {
  const initial = useMemo(() => {
    const v: Record<string, string> = {}
    for (const f of script.fields) {
      if (f.type === 'files') continue
      v[f.key] = f.default || (f.type === 'date' ? isoToday() : '')
    }
    return v
  }, [script])

  const [vals, setVals] = useState<Record<string, string>>(initial)
  const [files, setFiles] = useState<Record<string, File[]>>(() => {
    const firstFileField = script.fields.find((f) => f.type === 'files')
    return seedFiles?.length && firstFileField ? { [firstFileField.key]: seedFiles } : {}
  })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [dragOn, setDragOn] = useState('')

  // 挑了多少个文件、加起来多大。后台脚本的等待只剩「传文件」这一段，
  // 传几十兆现场照片的时候得让人知道在等什么，不然窗口不关会以为卡了。
  const chosen = Object.values(files).flat()
  const chosenMB = chosen.reduce((n, f) => n + f.size, 0) / 1024 / 1024

  const set = (k: string, v: string) => setVals((p) => ({ ...p, [k]: v }))

  const addFiles = (key: string, incoming: FileList | File[], multiple: boolean) => {
    const list = Array.from(incoming)
    setFiles((p) => ({ ...p, [key]: multiple ? [...(p[key] || []), ...list] : list.slice(0, 1) }))
  }

  const submit = async () => {
    // 必填校验放在前端做一遍，省一次往返；后端也会再校验一次
    for (const f of script.fields) {
      if (!f.required) continue
      const has = f.type === 'files' ? (files[f.key]?.length ?? 0) > 0 : (vals[f.key] || '').trim() !== ''
      if (!has) { setErr(`「${f.label}」不能为空`); return }
    }
    setBusy(true)
    setErr('')
    try {
      const payload: Record<string, unknown> = {}
      for (const f of script.fields) {
        if (f.type === 'files') continue
        const raw = (vals[f.key] || '').trim()
        payload[f.key] = f.type === 'date' ? plainDate(raw) : raw
      }
      const flat = Object.entries(files).flatMap(([key, arr]) => arr.map((file) => ({ key, file })))
      onDone(pid
        ? await api.run(pid, script.slug, payload, flat)
        : await api.runGlobal(script.slug, payload))
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
      setBusy(false)
    }
  }

  return (
    <Modal
      title={script.name}
      sub={script.description}
      wide
      onClose={busy ? () => undefined : onClose}
      footer={
        <>
          <button className="bt ghost" onClick={onClose} disabled={busy}>取消</button>
          <button className="bt" onClick={() => void submit()} disabled={busy}>
            {busy ? (script.background ? '正在提交…' : '正在处理…') : '开始'}
          </button>
        </>
      }
    >
      {err ? <div className="banner err" style={{ marginTop: 0, marginBottom: 14 }}>{err}</div> : null}
      {busy ? (
        <div className="banner info" style={{ marginTop: 0, marginBottom: 14 }}>
          {script.background
            // 后台脚本的 busy 只覆盖「上传 + 提交」这一小段，跑是在后台，
            // 所以这里不该写「别关窗口」——它自己就会关。
            // 有文件的时候把大小说出来：施工日报一次十几张现场照片是常事，
            // 几十兆走无线要等好几秒，不说清楚就像卡住了。
            ? chosen.length
              ? `正在上传 ${chosen.length} 个文件（${chosenMB < 1 ? '不到 1' : chosenMB.toFixed(0)} MB），传完这个窗口就关。`
              : '正在上传并提交，马上就好。'
            : '正在跑脚本，出 PDF 一般十几秒。这个窗口先别关。'}
        </div>
      ) : null}

      {script.fields.map((f) => {
        if (f.type === 'files') {
          const picked = files[f.key] || []
          return (
            <Field key={f.key} label={f.label} required={f.required} hint={f.accept ? `支持 ${f.accept}` : ''}>
              <div
                onDragOver={(e) => { e.preventDefault(); setDragOn(f.key) }}
                onDragLeave={() => setDragOn('')}
                onDrop={(e) => {
                  e.preventDefault()
                  setDragOn('')
                  if (e.dataTransfer.files.length) addFiles(f.key, e.dataTransfer.files, f.multiple)
                }}
                style={{
                  border: `1px dashed ${dragOn === f.key ? 'var(--ac)' : 'var(--line2)'}`,
                  background: dragOn === f.key ? 'var(--soft)' : '#FCFDFE',
                  borderRadius: 11, padding: '16px 14px', textAlign: 'center',
                }}
              >
                <div style={{ fontSize: 13, color: 'var(--tx2)' }}>
                  {f.placeholder || '把文件拖到这里'}
                </div>
                <label style={{ display: 'inline-block', marginTop: 9 }}>
                  <span className="bt sm ghost" style={{ display: 'inline-flex' }}>选择文件</span>
                  <input
                    type="file"
                    accept={f.accept || undefined}
                    multiple={f.multiple}
                    style={{ display: 'none' }}
                    onChange={(e) => { if (e.target.files?.length) addFiles(f.key, e.target.files, f.multiple) }}
                  />
                </label>
                {picked.length ? (
                  <div style={{ marginTop: 11, display: 'grid', gap: 5, textAlign: 'left' }}>
                    {picked.map((file, i) => (
                      <div
                        key={`${file.name}-${i}`}
                        style={{
                          display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5,
                          background: '#fff', border: '1px solid var(--line)', borderRadius: 8,
                          padding: '5px 9px',
                        }}
                      >
                        <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {file.name}
                        </span>
                        <button
                          className="linkbt mut"
                          onClick={() => setFiles((p) => ({ ...p, [f.key]: (p[f.key] || []).filter((_, j) => j !== i) }))}
                        >
                          移除
                        </button>
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            </Field>
          )
        }

        if (f.type === 'textarea') {
          return (
            <Field key={f.key} label={f.label} required={f.required}>
              <textarea
                value={vals[f.key] || ''}
                placeholder={f.placeholder}
                rows={6}
                onChange={(e) => set(f.key, e.target.value)}
              />
            </Field>
          )
        }

        if (f.type === 'select') {
          return (
            <Field key={f.key} label={f.label} required={f.required}>
              <select value={vals[f.key] || ''} onChange={(e) => set(f.key, e.target.value)}>
                <option value="">（不选）</option>
                {f.options.map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            </Field>
          )
        }

        return (
          <Field key={f.key} label={f.label} required={f.required}>
            <input
              type={f.type === 'date' ? 'date' : 'text'}
              value={vals[f.key] || ''}
              placeholder={f.placeholder}
              onChange={(e) => set(f.key, e.target.value)}
            />
          </Field>
        )
      })}

      {/* 两句话并成一块。施工日报两个条件都满足，分成两个 hint 就是弹窗底下
          连着两条灰框，读起来像有两件事要注意，其实是一件事的后半段。 */}
      {script.background || script.writesNote ? (
        <div className="hint">
          {script.background
            ? '点「开始」这个窗口就关了，脚本在后台跑（调模型要几十秒）。进度和结果在右边「脚本运行」那一栏里，跑完能直接点开看。'
            : null}
          {script.background && script.writesNote ? ' ' : null}
          {script.writesNote
            ? '跑完会把一句摘要写到项目的「最近动态」，主表上能直接看到。'
            : null}
        </div>
      ) : null}
    </Modal>
  )
}

function isoToday(): string {
  const t = today()
  return `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6)}`
}
