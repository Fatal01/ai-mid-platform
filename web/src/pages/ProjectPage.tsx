import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { api } from '../api'
import EditableField from '../components/EditableField'
import FileBrowser from '../components/FileBrowser'
import FilePreview from '../components/FilePreview'
import Payments from '../components/Payments'
import RunPanel from '../components/RunPanel'
import RunScript from '../components/RunScript'
import { ago, dashDate, plainDate, stamp, wan } from '../format'
import { pushRecent } from '../recent'
import type { Detail, RunResult, ScriptDef } from '../types'
import { Modal, Spinner, StageBar } from '../ui'
import { useToast } from '../useToast'
import { getWho } from '../who'

// 记录放第一个、也做默认 —— 点进项目先看「这个项目最近发生了什么」，
// 文件要看的时候再切过去。
type Tab = '记录' | '文件' | '款项'

export default function ProjectPage() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const toast = useToast()
  const [d, setD] = useState<Detail | null>(null)
  const [sub, setSub] = useState('')
  const [tab, setTab] = useState<Tab>('记录')
  const [running, setRunning] = useState<{ script: ScriptDef; files?: File[] } | null>(null)
  const [result, setResult] = useState<RunResult | null>(null)
  // 从「记录」里点开的文件。跟文件页那个预览是同一个组件。
  const [openFile, setOpenFile] = useState<{ rel: string; name: string } | null>(null)
  const [confirmArchive, setConfirmArchive] = useState(false)
  const [confirmRemove, setConfirmRemove] = useState(false)
  const [typedName, setTypedName] = useState('')
  const [removing, setRemoving] = useState(false)
  const [notFound, setNotFound] = useState(false)

  const load = useCallback(async (nextSub = sub) => {
    try {
      setD(await api.detail(id, nextSub))
    } catch (e) {
      if (e instanceof Error && e.message.includes('不存在')) setNotFound(true)
      else toast.err(e)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, sub])

  useEffect(() => { void load() }, [load])
  useEffect(() => { if (id) pushRecent(id) }, [id])

  const save = async (field: string, value: string) => {
    try {
      await api.setField(id, field, value, getWho())
      await load()
    } catch (e) {
      toast.err(e)
    }
  }

  const goSub = (next: string) => { setSub(next); void load(next) }

  if (notFound) {
    return (
      <div className="wrap">
        <div className="empty" style={{ marginTop: 40 }}>
          <b>这个项目不在了</b>
          可能已经被删掉。<Link to="/">回到项目列表</Link>
        </div>
      </div>
    )
  }
  if (!d) return <Spinner label="正在读项目" />

  const p = d.project
  const bad = p.pathState !== 'ok'

  // 整页不接拖拽 —— 以前往页面任意位置拖文件会直接弹出会议纪要（或按后缀猜日报），
  // 猜错的时候人已经在填弹窗了，得先看懂自己进了哪个脚本再退出来。
  // 现在拖文件只有一个明确的去处：「文件」标签页里，落到当前浏览的那个目录。
  // 要跑脚本就点按钮，两件事分开，各自没有歧义。

  return (
    <div className="wrap" style={{ position: 'relative', minHeight: '70vh' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '22px 0 0' }}>
        <Link className="linkbt mut" to="/">← 全部项目</Link>
        <span style={{ flex: 1 }} />
        {p.archived ? (
          <button
            className="bt sm ghost"
            onClick={() => { void api.unarchive(id, getWho()).then(() => load()).catch(toast.err) }}
          >
            取消归档
          </button>
        ) : (
          <button className="bt sm ghost" onClick={() => setConfirmArchive(true)}>归档</button>
        )}
        <button
          className="bt sm ghost"
          onClick={() => {
            void api.uncPath(id, '').then(({ path }) => {
              void navigator.clipboard.writeText(path)
              toast.ok(`已复制项目目录路径：\n${path}`)
            }).catch(toast.err)
          }}
        >
          复制目录路径
        </button>
        <button className="bt sm ghost" onClick={() => { setConfirmRemove(true); setTypedName('') }}>
          从应用里移除
        </button>
      </div>

      {bad ? (
        <div className="banner err">
          {p.pathState === 'missing'
            ? '盘上找不到这个项目的目录了。可能被移动或删除；下一轮扫描会自动重试。'
            : '发现多个相同 ID 的目录（有人复制了整个项目目录），请先在盘上处理掉多余的那个。'}
        </div>
      ) : null}

      {/* 正文 + 右侧栏。窄屏下侧栏掉到下面去（见 .detail），
          否则 296px 的固定侧栏会把正文挤到几十像素宽。 */}
      <div className="detail rise">
        <div style={{ minWidth: 0 }}>
          <div className="no" style={{
            font: '600 11.5px/1 ui-monospace, Consolas, monospace',
            color: 'var(--tx3)', letterSpacing: '.6px',
          }}>
            {p.year} · {String(p.code).padStart(2, '0')}
            {p.archived ? ' · 已归档' : ''}
          </div>
          <h1 style={{ fontSize: 24, fontWeight: 600, letterSpacing: '-.5px', margin: '8px 0 4px', lineHeight: 1.3 }}>
            {p.name}
          </h1>
          <div style={{ fontSize: 13.5, color: 'var(--tx2)' }}>
            {[p.client, p.owner].filter(Boolean).join(' · ') || '客户和负责人还没填'}
          </div>

          <div style={{ marginTop: 18, display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            {d.stages.map((s) => (
              <button
                key={s}
                className={`pill${s === p.stage ? ' on' : ''}`}
                onClick={() => void save('stage', s)}
              >
                {s}
              </button>
            ))}
          </div>
          <div style={{ marginTop: 12 }}><StageBar stages={d.stages} current={p.stage} /></div>

          <div className={`act${p.stale ? ' w' : ''}`} style={{ marginTop: 14, fontSize: 12.5 }}>
            <span className="d" />
            <span>
              {p.latestNote || '还没有动态'}
              <span style={{ color: 'var(--tx3)' }}>
                {'　'}{ago(p.lastActive)}
                {p.lastActiveSrc ? `（${p.lastActiveSrc}）` : ''}
                {p.stale ? ` · 超过 ${d.project.staleDays ?? 0} 天没动` : ''}
              </span>
            </span>
          </div>

          <div style={{ display: 'flex', gap: 8, marginTop: 20, flexWrap: 'wrap' }}>
            {d.scripts.map((s) => (
              <button key={s.slug} className="bt sm" onClick={() => setRunning({ script: s })}>
                {s.name}
              </button>
            ))}
            {d.scripts.length === 0 ? (
              <span className="hint">scripts/ 下还没有脚本。</span>
            ) : null}
          </div>

          <div className="sec" style={{ marginTop: 28, marginBottom: 12 }}>
            {(['记录', '文件', '款项'] as Tab[]).map((t) => (
              <button key={t} className={`tab${tab === t ? ' on' : ''}`} onClick={() => setTab(t)}>
                {t}
                {t === '款项' && d.payments.length ? ` ${d.payments.length}` : ''}
              </button>
            ))}
            <span className="ln" />
          </div>

          {tab === '文件' ? (
            <>
              {d.entries.length ? (
                <div className="ents" style={{ marginBottom: 14 }}>
                  {d.entries.map((e) => (
                    <button key={e.label} onClick={() => goSub(e.path)} title={e.path}>{e.label}</button>
                  ))}
                </div>
              ) : null}
              <FileBrowser
                pid={id}
                sub={d.sub}
                listing={d.listing}
                error={d.error}
                onNavigate={goSub}
                onErr={toast.err}
                onOk={toast.ok}
                // 传完重读一次：新文件要出现在列表里，「最近动态」也多了一条
                onUploaded={() => void load()}
              />
            </>
          ) : tab === '款项' ? (
            <Payments
              p={p}
              payments={d.payments}
              payTypes={d.payTypes}
              payDirections={d.payDirections}
              onChanged={() => void load()}
              onErr={toast.err}
            />
          ) : (
            <History d={d} onOpen={(rel, name) => setOpenFile({ rel, name })} />
          )}
        </div>

        <aside style={{ minWidth: 0 }}>
          <div className="panel" style={{ padding: '8px 16px 14px' }}>
            <EditableField label="项目名" value={p.name} onSave={(v) => save('name', v)}
              hint="改了盘上的目录名跟着改" />
            <EditableField label="客户" value={p.client} onSave={(v) => save('client', v)} />
            <EditableField label="负责人" value={p.owner} onSave={(v) => save('owner', v)} />
            <EditableField label="状态" value={p.status} kind="select" options={d.statuses}
              onSave={(v) => save('status', v)} />
            <EditableField label="开始日期" value={toIso(p.startDate)} kind="date"
              onSave={(v) => save('start_date', plainDate(v))} hint="也在目录名里" />
            <EditableField label="计划完成" value={toIso(p.planEndDate)} kind="date"
              onSave={(v) => save('plan_end_date', plainDate(v))} />
            <EditableField label="实际完成" value={toIso(p.realEndDate)} kind="date"
              onSave={(v) => save('real_end_date', plainDate(v))} />
            <EditableField
              label="合同额（万）"
              value={p.contractAmount ? String(p.contractAmount / 10000) : ''}
              kind="number"
              onSave={(v) => save('contract_amount', String(Number(v) * 10000 || 0))}
            />
          </div>

          <div className="panel" style={{ marginTop: 14, padding: '16px' }}>
            <div className="ttl" style={{ marginBottom: 8 }}>钱</div>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 7 }}>
              <span style={{
                fontSize: 20, fontWeight: 600, letterSpacing: '-.4px',
                // 已收金额是这块唯一的重点，上渐变
                background: 'linear-gradient(100deg, var(--ac), var(--ac3))',
                WebkitBackgroundClip: 'text', backgroundClip: 'text',
                WebkitTextFillColor: 'transparent',
              }}>{wan(p.received)}</span>
              <span style={{ fontSize: 12.5, color: 'var(--tx2)' }}>万已收 / {wan(p.contractAmount)} 万合同</span>
            </div>
            {p.unreceived > 0 ? (
              <div style={{ fontSize: 12.5, color: 'var(--wtx)', marginTop: 4 }}>还差 {wan(p.unreceived)} 万</div>
            ) : p.contractAmount > 0 ? (
              <div style={{ fontSize: 12.5, color: 'var(--ok)', marginTop: 4 }}>已收齐</div>
            ) : null}
            <button className="linkbt" style={{ marginTop: 9 }} onClick={() => setTab('款项')}>去登记</button>
          </div>

          <RunPanel pid={id} runs={d.runs} onChanged={() => void load()} onErr={toast.err} />
        </aside>
      </div>

      <div className="foot">
        <span style={{ wordBreak: 'break-all' }}>{p.currentPath}</span>
      </div>

      {running ? (
        <RunScript
          pid={id}
          script={running.script}
          seedFiles={running.files}
          onClose={() => setRunning(null)}
          onDone={(r) => {
            setRunning(null)
            // 后台脚本这会儿什么都还没生成，弹「跑完了」是骗人。
            // 只提示已经在跑，右边那栏自己会把进度显示出来。
            if (r.state === 'running') toast.ok('已经在后台跑了，右边「脚本运行」里能看到进度')
            else setResult(r)
            void load()
          }}
        />
      ) : null}

      {openFile ? (
        <FilePreview
          pid={id}
          rel={openFile.rel}
          name={openFile.name}
          onClose={() => setOpenFile(null)}
          onErr={toast.err}
        />
      ) : null}

      {result ? (
        <Modal
          title="跑完了"
          sub={result.summary}
          onClose={() => setResult(null)}
          footer={<button className="bt" onClick={() => setResult(null)}>知道了</button>}
        >
          {result.outputs.length ? (
            <>
              <div style={{ fontSize: 12.5, color: 'var(--tx2)', marginBottom: 7 }}>写到了盘上：</div>
              <div style={{ display: 'grid', gap: 6 }}>
                {result.outputs.map((o) => (
                  <div key={o} style={{
                    fontSize: 12, background: '#F7F9FC', border: '1px solid var(--line)',
                    borderRadius: 8, padding: '7px 10px', wordBreak: 'break-all',
                    fontFamily: 'ui-monospace, Consolas, monospace',
                  }}>
                    {o}
                  </div>
                ))}
              </div>
            </>
          ) : null}
          {result.log ? (
            <details style={{ marginTop: 14 }}>
              <summary style={{ cursor: 'pointer', fontSize: 12.5, color: 'var(--tx2)' }}>运行日志</summary>
              <pre style={{
                whiteSpace: 'pre-wrap', fontSize: 12, lineHeight: 1.65, marginTop: 8,
                background: '#F7F9FC', border: '1px solid var(--line)', borderRadius: 9, padding: 12,
                maxHeight: 260, overflow: 'auto',
                fontFamily: 'ui-monospace, Consolas, monospace',
              }}>
                {result.log}
              </pre>
            </details>
          ) : null}
        </Modal>
      ) : null}

      {confirmArchive ? (
        <Modal
          title="归档这个项目？"
          onClose={() => setConfirmArchive(false)}
          footer={
            <>
              <button className="bt ghost" onClick={() => setConfirmArchive(false)}>取消</button>
              <button
                className="bt"
                onClick={() => {
                  setConfirmArchive(false)
                  void api.archive(id, getWho()).then(() => load()).then(() => toast.ok('已归档')).catch(toast.err)
                }}
              >
                归档
              </button>
            </>
          }
        >
          <div style={{ fontSize: 13.5, lineHeight: 1.7 }}>
            会把目录移到 <b>{p.year} 已完成项目</b> 下，主表默认不再显示。
            <br />字段还能改，随时能取消归档。
          </div>
        </Modal>
      ) : null}

      {confirmRemove ? (
        <Modal
          title="把这个项目从应用里移除？"
          sub={p.name}
          onClose={() => setConfirmRemove(false)}
          footer={
            <>
              <button className="bt ghost" onClick={() => setConfirmRemove(false)}>取消</button>
              <button
                className="bt"
                disabled={removing || typedName.trim() !== p.name.trim()}
                onClick={() => {
                  setRemoving(true)
                  void api.remove(id, typedName.trim())
                    .then((r) => {
                      const n = r.counts.payment + r.counts.script_run
                        + r.counts.stage_log + r.counts.activity
                      nav('/', { replace: true })
                      toast.ok(`已把「${r.name}」从应用里移除，清掉 ${n} 条记录。盘上的文件没动。`)
                    })
                    .catch((e) => { setRemoving(false); toast.err(e) })
                }}
              >
                {removing ? '处理中…' : '移除'}
              </button>
            </>
          }
        >
          <div className="banner info" style={{ marginTop: 0, marginBottom: 14 }}>
            共享盘上的目录和文件<b>一个都不会动</b>。移除的只是应用里的索引。
          </div>
          <div style={{ fontSize: 13.5, lineHeight: 1.8 }}>
            会被清掉的是应用自己记的东西：款项 {d.payments.length} 条、
            运行记录 {d.runs.length} 条，以及改动历史和动态。
            <br />
            这些<b>找不回来</b>。盘上的资料要是还想让应用管，回主表在「未登记目录」里
            重新纳入 —— 但款项和历史得重新登记一遍。
          </div>
          <div style={{ marginTop: 16 }}>
            <div style={{ fontSize: 12.5, color: 'var(--tx3)', marginBottom: 6 }}>
              确认的话，把项目名手打一遍：<b style={{ color: 'var(--tx2)' }}>{p.name}</b>
            </div>
            <input
              type="text"
              value={typedName}
              autoFocus
              placeholder="手打项目名"
              onChange={(e) => setTypedName(e.target.value)}
              style={{ width: '100%' }}
            />
          </div>
        </Modal>
      ) : null}

      {toast.node}
    </div>
  )
}

function History({ d, onOpen }: {
  d: Detail
  /** 点动态里的文件名 → 页内打开。只有 openRel 有值的行才给得出来。 */
  onOpen: (rel: string, name: string) => void
}) {
  if (!d.activities.length && !d.logs.length) {
    return <div className="empty" style={{ padding: '40px 20px' }}><b>还没有记录</b>改了字段、跑了脚本都会记在这里。</div>
  }
  return (
    <div style={{ display: 'grid', gap: 22 }}>
      {d.activities.length ? (
        <div>
          <div className="ttl" style={{ marginBottom: 9 }}>动态</div>
          <div className="list rows">
            {d.activities.map((a, i) => (
              <div key={i} className={a.openRel ? 'can' : undefined}>
                <span className="at">{stamp(a.at)}</span>
                <span style={{ fontWeight: 500, flex: 'none' }}>{a.kind}</span>
                {a.openRel ? (
                  // 整行不做成按钮：一行里只有文件名那一段是能点的，
                  // 时间和类型点了没意义，整行可点反而让人以为还有别的详情页。
                  <button
                    className="linkbt fileln"
                    onClick={() => onOpen(a.openRel, a.ref)}
                    title="点开看"
                  >
                    {a.ref}
                  </button>
                ) : (
                  <span style={{ color: 'var(--tx2)', minWidth: 0, wordBreak: 'break-all' }}>{a.ref}</span>
                )}
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {d.logs.length ? (
        <div>
          <div className="ttl" style={{ marginBottom: 9 }}>字段变更</div>
          <div className="list rows">
            {d.logs.map((l, i) => (
              <div key={i} style={{ flexWrap: 'wrap' }}>
                <span className="at">{stamp(l.at)}</span>
                <span style={{ color: 'var(--tx2)', flex: 'none' }}>{FIELD_CN[l.field] || l.field}</span>
                <span style={{ color: 'var(--tx3)', minWidth: 0, wordBreak: 'break-all' }}>
                  {l.fromVal || '空'} →
                </span>
                <span style={{ fontWeight: 500, minWidth: 0, wordBreak: 'break-all' }}>{l.toVal || '空'}</span>
                {l.who ? <span style={{ color: 'var(--tx3)' }}>· {l.who}</span> : null}
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  )
}

const FIELD_CN: Record<string, string> = {
  name: '项目名', client: '客户', owner: '负责人', stage: '阶段', status: '状态',
  start_date: '开始日期', plan_end_date: '计划完成', real_end_date: '实际完成',
  contract_amount: '合同额', archived: '归档',
}

function toIso(s: string): string {
  return /^\d{8}$/.test(s) ? dashDate(s) : ''
}
