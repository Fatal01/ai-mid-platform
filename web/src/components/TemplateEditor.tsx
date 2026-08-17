import { useState } from 'react'

import { api } from '../api'
import type { Settings, TemplateSettings } from '../types'
import { Field } from '../ui'

/** 目录模板编辑：目录树用一行一个目录的文本框（层级用 / 分隔），
 *  入口和产物目录用下拉从目录里选 —— 手打路径必错，下拉选不会。 */
export default function TemplateEditor({ tpl, onSaved, onErr }: {
  tpl: TemplateSettings
  onSaved: (s: Settings) => void
  onErr: (e: unknown) => void
}) {
  const [open, setOpen] = useState(false)
  const [dirsText, setDirsText] = useState(tpl.dirs.join('\n'))
  const [entries, setEntries] = useState(tpl.entries.map((e) => ({ ...e })))
  const [markerDir, setMarkerDir] = useState(tpl.markerDir)
  const [deliveryDir, setDeliveryDir] = useState(tpl.deliveryDir)
  const [dailyDir, setDailyDir] = useState(tpl.dailyReportDir)
  const [meetingDir, setMeetingDir] = useState(tpl.meetingMinutesDir)
  const [busy, setBusy] = useState(false)

  const dirs = dirsText.split('\n').map((x) => x.trim()).filter(Boolean)

  const save = async () => {
    setBusy(true)
    try {
      onSaved(await api.saveTemplate(tpl.name, {
        name: tpl.name,
        dirs,
        markerDir,
        entries: entries.filter((e) => e.label.trim()),
        deliveryDir,
        dailyReportDir: dailyDir,
        meetingMinutesDir: meetingDir,
      }))
      setOpen(false)
    } catch (e) {
      onErr(e)
    } finally {
      setBusy(false)
    }
  }

  const reset = () => {
    setDirsText(tpl.dirs.join('\n'))
    setEntries(tpl.entries.map((e) => ({ ...e })))
    setMarkerDir(tpl.markerDir)
    setDeliveryDir(tpl.deliveryDir)
    setDailyDir(tpl.dailyReportDir)
    setMeetingDir(tpl.meetingMinutesDir)
  }

  if (!open) {
    return (
      <div className="panel" style={{ padding: '16px 18px 14px', display: 'flex', alignItems: 'center', gap: 12 }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 14.5, fontWeight: 600 }}>{tpl.name}</div>
          <div style={{ fontSize: 12.5, color: 'var(--tx2)', marginTop: 3 }}>
            {tpl.dirs.length} 个目录 · {tpl.entries.length} 个入口
            {tpl.usedBy ? ` · ${tpl.usedBy} 个项目在用` : ''}
          </div>
        </div>
        <span style={{ flex: 1 }} />
        <button className="bt sm ghost" onClick={() => setOpen(true)}>编辑</button>
      </div>
    )
  }

  return (
    <div className="panel rise" style={{ padding: '18px 18px 16px', borderColor: 'var(--acl)' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 14 }}>
        <div style={{ fontSize: 14.5, fontWeight: 600 }}>{tpl.name}</div>
        <span style={{
          fontSize: 11.5, color: 'var(--tx3)',
          fontFamily: 'ui-monospace, Consolas, monospace',
        }}>
          templates_def/{tpl.source}
        </span>
      </div>

      <Field
        label="目录树"
        hint="一行一个目录。层级用 / 分隔，比如「07 过程稿/日报」。新建项目时照这个建。"
      >
        <textarea
          value={dirsText}
          rows={Math.min(18, dirs.length + 2)}
          style={{ fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 12.5 }}
          onChange={(e) => setDirsText(e.target.value)}
        />
      </Field>

      <div style={{ fontSize: 12.5, color: 'var(--tx2)', margin: '18px 0 7px' }}>
        快捷入口（显示在卡片和详情页上）
      </div>
      <div style={{ display: 'grid', gap: 7 }}>
        {entries.map((e, i) => (
          <div key={i} style={{ display: 'flex', gap: 8 }}>
            <input
              type="text"
              value={e.label}
              placeholder="显示名"
              style={{ flex: '0 0 128px' }}
              onChange={(ev) => setEntries((p) => p.map((x, j) => j === i ? { ...x, label: ev.target.value } : x))}
            />
            <select
              value={e.path}
              onChange={(ev) => setEntries((p) => p.map((x, j) => j === i ? { ...x, path: ev.target.value } : x))}
            >
              <option value="">（选一个目录）</option>
              {dirs.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
            <button className="bt sm ghost" onClick={() => setEntries((p) => p.filter((_, j) => j !== i))}>
              删
            </button>
          </div>
        ))}
        <button
          className="bt sm ghost"
          style={{ justifySelf: 'start' }}
          onClick={() => setEntries((p) => [...p, { label: '', path: '' }])}
        >
          ＋ 加一个入口
        </button>
      </div>

      <div style={{ fontSize: 12.5, color: 'var(--tx2)', margin: '20px 0 7px' }}>
        脚本产物写到哪
      </div>
      <div style={{ display: 'grid', gap: 12 }}>
        <Field label="会议纪要 PDF">
          <DirSelect dirs={dirs} value={meetingDir} onChange={setMeetingDir} allowFree />
        </Field>
        <Field label="施工日报 PDF" hint="可以写模板里没有的子目录，第一次跑脚本时自动建">
          <DirSelect dirs={dirs} value={dailyDir} onChange={setDailyDir} allowFree />
        </Field>
        <Field label="对外交付物目录" hint="主表上「最新方案」取这个目录里最新的文件">
          <DirSelect dirs={dirs} value={deliveryDir} onChange={setDeliveryDir} />
        </Field>
        <Field label="project.json 放哪" hint="项目的身份标记文件。别随便换位置，换了旧项目要重新认。">
          <DirSelect dirs={dirs} value={markerDir} onChange={setMarkerDir} />
        </Field>
      </div>

      <div style={{ display: 'flex', gap: 9, marginTop: 18 }}>
        <button className="bt sm" disabled={busy} onClick={() => void save()}>
          {busy ? '保存中…' : '保存模板'}
        </button>
        <button className="bt sm ghost" disabled={busy} onClick={() => { reset(); setOpen(false) }}>
          取消
        </button>
      </div>
    </div>
  )
}

/** 下拉选目录，也允许手填（日报那种子目录模板里没有）。 */
function DirSelect({ dirs, value, onChange, allowFree }: {
  dirs: string[]
  value: string
  onChange: (v: string) => void
  allowFree?: boolean
}) {
  const known = dirs.includes(value)
  if (allowFree && !known && value) {
    return (
      <div style={{ display: 'flex', gap: 8 }}>
        <input
          type="text"
          value={value}
          style={{ fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 12.5 }}
          onChange={(e) => onChange(e.target.value)}
        />
        <button className="bt sm ghost" onClick={() => onChange(dirs[0] || '')}>从列表选</button>
      </div>
    )
  }
  return (
    <div style={{ display: 'flex', gap: 8 }}>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">（不设）</option>
        {dirs.map((d) => <option key={d} value={d}>{d}</option>)}
      </select>
      {allowFree ? (
        <button className="bt sm ghost" onClick={() => onChange(`${value || dirs[0] || ''}/`)}>手填子目录</button>
      ) : null}
    </div>
  )
}
