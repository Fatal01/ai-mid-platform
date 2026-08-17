import { useState } from 'react'

import { api } from '../api'
import { WEEK, daysText } from '../format'
import type { Project, Schedule, Settings } from '../types'
import { Field, Modal } from '../ui'

/** 设置页里的脚本条目。跟 ScriptDef 不是一个东西 —— /api/settings 给的这份多带了
 *  fieldDefs（输入项的完整定义），而 fields 在这儿是个数量。所以这里取 Settings
 *  里的那个元素类型，别写成 ScriptDef，那个没有 fieldDefs。 */
type SettingsScript = Settings['scripts'][number]

export default function Schedules({ s, projects, onChange, onErr, onOk }: {
  s: Settings
  projects: Project[]
  onChange: (next: Schedule[]) => void
  onErr: (e: unknown) => void
  onOk: (msg: string) => void
}) {
  const [adding, setAdding] = useState(false)
  // 正在编辑的那条。改时间是最常做的事（配的时候拍脑袋定 18:10，
  // 用两天发现该提前到 17:40），以前只能删了重建，输入项还得重填一遍。
  const [editing, setEditing] = useState<Schedule | null>(null)
  const [busy, setBusy] = useState(0)

  const act = async (id: number, fn: () => Promise<{ schedules: Schedule[] }>) => {
    setBusy(id)
    try {
      onChange((await fn()).schedules)
    } catch (e) {
      onErr(e)
    } finally {
      setBusy(0)
    }
  }

  const tryRun = async (row: Schedule) => {
    setBusy(row.id)
    try {
      const r = await api.runSchedule(row.id)
      onChange(r.schedules)
      onOk(r.summary || '试跑完成')
    } catch (e) {
      onErr(e)
    } finally {
      setBusy(0)
    }
  }

  return (
    <>
      <div className="sec">
        <h2>定时任务</h2>
        <span className="n">{s.schedules.length}</span>
        <span className="ln" />
        <span className="hint">按这台部署机的时间跑；服务没开着就不会跑</span>
        <button className="linkbt" onClick={() => setAdding(true)}>添加</button>
      </div>

      {s.schedules.length === 0 ? (
        <div className="empty" style={{ padding: '24px 20px' }}>
          <b>还没有定时任务</b>
          比如配一条「每日汇报，工作日 18:10」，下班前自动出一份当天的项目汇报。
        </div>
      ) : (
        <div style={{ display: 'grid', gap: 10 }}>
          {s.schedules.map((row) => (
            <div
              key={row.id}
              // 停用的任务不给渐变顶线 —— 那条线代表「在跑」，停用了还亮着会看错
              className={`panel${row.enabled ? '' : ' off'}`}
              style={{ borderRadius: 12, padding: '15px 16px 13px', opacity: row.enabled ? 1 : 0.6 }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 9, flexWrap: 'wrap' }}>
                <span style={{ fontSize: 14, fontWeight: 600 }}>{row.scriptName}</span>
                {/* 时间做成可点的：这块是整条任务里最常改的东西，
                    点它直接进编辑，不用先找到底下的「修改」。 */}
                <button
                  className="tmbt"
                  onClick={() => setEditing(row)}
                  title="点一下改时间"
                >
                  {row.atTime}
                </button>
                <span style={{ fontSize: 12.5, color: 'var(--tx2)' }}>{daysText(row.days)}</span>
                {row.projectName ? (
                  <span style={{ fontSize: 12.5, color: 'var(--tx2)' }}>· {row.projectName}</span>
                ) : null}
                <span style={{ flex: 1 }} />
                <span style={{ fontSize: 12, color: 'var(--tx3)' }}>下次 {row.nextFire}</span>
              </div>

              {row.scriptMissing ? (
                <div className="banner err" style={{ margin: '9px 0 0' }}>
                  scripts/ 下找不到「{row.script}」这个脚本了，这条不会跑。
                </div>
              ) : null}

              {row.lastState ? (
                <div style={{ fontSize: 12.5, marginTop: 7, color: row.lastState === 'error' ? 'var(--err)' : 'var(--tx2)' }}>
                  上次（{row.lastFire || '—'}）：{row.lastState === 'ok' ? '成功' : '失败'}
                  {row.lastMsg ? ` · ${row.lastMsg}` : ''}
                </div>
              ) : (
                <div className="hint">还没跑过。</div>
              )}

              <div style={{ display: 'flex', gap: 9, marginTop: 10 }}>
                <button
                  className="bt sm ghost"
                  disabled={busy === row.id || row.scriptMissing}
                  onClick={() => void tryRun(row)}
                >
                  {busy === row.id ? '正在跑…' : '立刻试跑'}
                </button>
                <button className="linkbt" onClick={() => setEditing(row)}>修改</button>
                <button
                  className="linkbt"
                  disabled={busy === row.id}
                  onClick={() => void act(row.id, () => api.patchSchedule(row.id, { enabled: !row.enabled }))}
                >
                  {row.enabled ? '停用' : '启用'}
                </button>
                <span style={{ flex: 1 }} />
                <button
                  className="linkbt mut"
                  disabled={busy === row.id}
                  onClick={() => void act(row.id, () => api.delSchedule(row.id))}
                >
                  删除
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="hint" style={{ marginTop: 10 }}>
        定时任务只在服务进程活着的时候生效。要它常年自己跑，把服务设成开机自启
        （任务计划程序里加一条「登录时启动 run.py」）。机器关着的那几天不会补跑。
      </div>

      {adding ? (
        <SchedForm
          s={s}
          projects={projects}
          onClose={() => setAdding(false)}
          onDone={(next) => { onChange(next); setAdding(false); onOk('定时任务已添加') }}
          onErr={onErr}
        />
      ) : null}

      {editing ? (
        <SchedForm
          s={s}
          projects={projects}
          row={editing}
          onClose={() => setEditing(null)}
          onDone={(next) => { onChange(next); setEditing(null); onOk('定时任务已改好') }}
          onErr={onErr}
        />
      ) : null}
    </>
  )
}

const PRESETS: { label: string; days: number[] }[] = [
  { label: '工作日', days: [1, 2, 3, 4, 5] },
  { label: '每天', days: [] },
  { label: '每周一', days: [1] },
]

/** 添加和修改共用一个表单。
 *
 *  两套字段完全一样，分成两个组件的话「几点跑」「哪几天」「脚本输入」都要写两遍，
 *  改一处漏一处。差别只有三点，用 row 在不在区分：
 *    - 改的时候脚本和项目不能换（PATCH 只收时间/星期/输入/启用）。换脚本等于
 *      换一件事，那是删了重配，不是改。所以这两项在改的时候只显示不给动。
 *    - 初值：加的时候用默认，改的时候用这条现在的值。
 *    - 提交打的接口不一样。 */
function SchedForm({ s, projects, row, onClose, onDone, onErr }: {
  s: Settings
  projects: Project[]
  /** 传了就是改这条，没传就是新加一条 */
  row?: Schedule
  onClose: () => void
  onDone: (next: Schedule[]) => void
  onErr: (e: unknown) => void
}) {
  const edit = !!row
  // 默认选每日汇报 —— 这是绝大多数人配定时任务的原因
  const [slug, setSlug] = useState(
    row?.script || s.scripts.find((x) => x.scope === 'global')?.slug || s.scripts[0]?.slug || '')
  const [atTime, setAtTime] = useState(row?.atTime || '18:10')
  const [days, setDays] = useState<number[]>(row ? row.days : [1, 2, 3, 4, 5])
  const [pid, setPid] = useState(row?.projectId || '')
  const [inputs, setInputs] = useState<Record<string, string>>(() => {
    const src = row?.inputs || {}
    return Object.fromEntries(
      Object.entries(src).map(([k, v]) => [k, v == null ? '' : String(v)]))
  })
  const [busy, setBusy] = useState(false)

  const script = s.scripts.find((x) => x.slug === slug)
  const isGlobal = script?.scope === 'global'

  const submit = async () => {
    setBusy(true)
    try {
      const r = edit
        ? await api.patchSchedule(row!.id, { atTime, days, inputs })
        : await api.addSchedule({ script: slug, atTime, days, projectId: isGlobal ? '' : pid, inputs })
      onDone(r.schedules)
    } catch (e) {
      onErr(e)
      setBusy(false)
    }
  }

  return (
    <Modal
      title={edit ? '修改定时任务' : '添加定时任务'}
      sub={edit
        ? '改完立刻生效。改了时间的话，今天这一次会按新时间重新算'
        : '到点了服务自己把脚本跑一遍，产物照样落到共享盘上'}
      onClose={busy ? () => undefined : onClose}
      footer={
        <>
          <button className="bt ghost" onClick={onClose} disabled={busy}>取消</button>
          <button className="bt" onClick={() => void submit()} disabled={busy || !slug}>
            {busy ? '保存中…' : edit ? '保存' : '添加'}
          </button>
        </>
      }
    >
      {edit ? (
        // 改的时候脚本固定。要换脚本就是换一件事，删了重配更清楚。
        <Field label="跑哪个脚本" hint="要换脚本的话，把这条删掉重配一条">
          <div className="ro">{row!.scriptName}{isGlobal ? '（全公司）' : ''}</div>
        </Field>
      ) : (
        <Field label="跑哪个脚本" required>
          <select value={slug} onChange={(e) => { setSlug(e.target.value); setInputs({}) }}>
            {s.scripts.map((x) => (
              <option key={x.slug} value={x.slug}>
                {x.name}{x.scope === 'global' ? '（全公司）' : '（要选项目）'}
              </option>
            ))}
          </select>
        </Field>
      )}

      {script ? <div className="hint" style={{ marginTop: -8 }}>{script.description}</div> : null}

      <SchedFields
        script={script}
        edit={edit}
        row={row}
        projects={projects}
        isGlobal={isGlobal}
        pid={pid}
        setPid={setPid}
        atTime={atTime}
        setAtTime={setAtTime}
        days={days}
        setDays={setDays}
        inputs={inputs}
        setInputs={setInputs}
      />

      {!isGlobal && !pid ? (
        <div className="banner info" style={{ marginBottom: 0 }}>
          这个脚本要挂在具体项目上，先选一个项目。
        </div>
      ) : null}
    </Modal>
  )
}

/** 表单主体：项目、时间、星期、脚本自己的输入。
 *  从 SchedForm 里拆出来只是为了让上面那个函数短一点，没有别的用途。 */
function SchedFields({
  script, edit, row, projects, isGlobal, pid, setPid,
  atTime, setAtTime, days, setDays, inputs, setInputs,
}: {
  script: SettingsScript | undefined
  edit: boolean
  row?: Schedule
  projects: Project[]
  isGlobal: boolean
  pid: string
  setPid: (v: string) => void
  atTime: string
  setAtTime: (v: string) => void
  days: number[]
  setDays: (fn: (p: number[]) => number[]) => void
  inputs: Record<string, string>
  setInputs: (fn: (p: Record<string, string>) => Record<string, string>) => void
}) {
  // 日期字段留空 —— 每次跑的时候由后端填成当天，存死了会一直出同一天的汇报
  const askFields = (script?.fieldDefs || []).filter(
    (f) => f.type !== 'files' && f.type !== 'date')

  // 必填且要人现场写的（多行文本）。后端保存时会拦空值，这里先提醒一句。
  const needWritten = askFields
    .filter((f) => f.required && f.type === 'textarea')
    .map((f) => f.label || f.key)

  const toggle = (d: number) =>
    setDays((p) => (p.includes(d) ? p.filter((x) => x !== d) : [...p, d].sort((a, b) => a - b)))

  return (
    <>
      {/* 要人现场写内容的脚本（施工日报的「今天干了什么」）本来不适合定时：
          存的那句话会每天原样重复。不禁止 —— 有人就是想每天出一份固定模板 ——
          但得先说清楚。 */}
      {needWritten.length > 0 ? (
        <div className="hint warn" style={{ marginTop: -4 }}>
          「{needWritten.join('、')}」得人来写。定时任务只会每天重复你在下面填的这一份，
          真要写当天的内容，还是在项目里手动跑。
        </div>
      ) : null}

      {!isGlobal ? (
        edit ? (
          <Field label="哪个项目" hint="要换项目的话，把这条删掉重配一条">
            <div className="ro">{row?.projectName || '（未指定）'}</div>
          </Field>
        ) : (
          <Field label="哪个项目" required hint="项目脚本必须指定项目，产物写到那个项目的目录里">
            <select value={pid} onChange={(e) => setPid(e.target.value)}>
              <option value="">（请选择）</option>
              {projects.filter((p) => !p.archived).map((p) => (
                <option key={p.id} value={p.id}>
                  {String(p.code).padStart(2, '0')} {p.name}
                </option>
              ))}
            </select>
          </Field>
        )
      ) : null}

      <Field label="几点跑" required hint="部署机本地时间。避开整点没什么必要，按你习惯填。">
        <input type="time" value={atTime} onChange={(e) => setAtTime(e.target.value)} />
      </Field>

      <Field label="哪几天">
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {WEEK.map((w, i) => (
            <button
              key={w}
              type="button"
              className={`bt sm ${days.includes(i + 1) ? '' : 'ghost'}`}
              onClick={() => toggle(i + 1)}
            >
              周{w}
            </button>
          ))}
        </div>
        <div style={{ display: 'flex', gap: 10, marginTop: 8 }}>
          {PRESETS.map((p) => (
            <button key={p.label} type="button" className="linkbt" onClick={() => setDays(() => p.days)}>
              {p.label}
            </button>
          ))}
        </div>
        <div className="hint">一个都不选 = 每天。现在是「{daysText(days)}」。</div>
      </Field>

      {askFields.length ? (
        <>
          <div className="hint" style={{ marginBottom: 6 }}>
            下面这些是脚本自己的输入，每次自动跑都用这套固定值。日期类的不用填 ——
            跑的时候自动用当天。
          </div>
          {askFields.map((f) => (
            <Field key={f.key} label={f.label}>
              {f.type === 'select' ? (
                <select
                  value={inputs[f.key] ?? f.default}
                  onChange={(e) => setInputs((p) => ({ ...p, [f.key]: e.target.value }))}
                >
                  {f.options.map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              ) : f.type === 'textarea' ? (
                <textarea
                  rows={3}
                  value={inputs[f.key] ?? ''}
                  placeholder={f.placeholder}
                  onChange={(e) => setInputs((p) => ({ ...p, [f.key]: e.target.value }))}
                />
              ) : (
                <input
                  type="text"
                  value={inputs[f.key] ?? ''}
                  placeholder={f.placeholder}
                  onChange={(e) => setInputs((p) => ({ ...p, [f.key]: e.target.value }))}
                />
              )}
            </Field>
          ))}
        </>
      ) : null}
    </>
  )
}
