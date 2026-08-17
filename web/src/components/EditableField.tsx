import { useEffect, useState } from 'react'

/** 点一下就能改的字段。失焦或回车提交，Esc 取消。
 *  详情页上大部分信息都是这种，不做「编辑模式」开关。 */
export default function EditableField({ label, value, kind, options, hint, onSave }: {
  label: string
  value: string
  kind?: 'text' | 'date' | 'number' | 'select'
  options?: string[]
  hint?: string
  onSave: (next: string) => Promise<void>
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(value)
  const [busy, setBusy] = useState(false)

  useEffect(() => { setDraft(value) }, [value])

  const commit = async () => {
    if (draft === value) { setEditing(false); return }
    setBusy(true)
    try {
      await onSave(draft)
      setEditing(false)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{ padding: '9px 0', borderTop: '1px solid var(--line)' }}>
      <div style={{ fontSize: 12, color: 'var(--tx3)', marginBottom: 3 }}>{label}</div>
      {editing ? (
        kind === 'select' ? (
          <select
            value={draft}
            autoFocus
            disabled={busy}
            onChange={(e) => { setDraft(e.target.value); void onSave(e.target.value).then(() => setEditing(false)) }}
            onBlur={() => setEditing(false)}
          >
            {(options || []).map((o) => <option key={o} value={o}>{o}</option>)}
          </select>
        ) : (
          <input
            type={kind === 'date' ? 'date' : kind === 'number' ? 'number' : 'text'}
            value={draft}
            autoFocus
            disabled={busy}
            step={kind === 'number' ? '0.1' : undefined}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => void commit()}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void commit()
              if (e.key === 'Escape') { setDraft(value); setEditing(false) }
            }}
          />
        )
      ) : (
        <button
          onClick={() => setEditing(true)}
          style={{
            border: 0, background: 0, padding: 0, font: 'inherit', fontSize: 13.5,
            cursor: 'pointer', textAlign: 'left', color: value ? 'var(--tx)' : 'var(--tx3)',
            width: '100%', borderBottom: '1px dashed transparent',
          }}
          onMouseEnter={(e) => { e.currentTarget.style.borderBottomColor = 'var(--acl)' }}
          onMouseLeave={(e) => { e.currentTarget.style.borderBottomColor = 'transparent' }}
        >
          {value || '点这里填'}
        </button>
      )}
      {hint ? <div className="hint">{hint}</div> : null}
    </div>
  )
}
