import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { api } from '../api'
import Feed from '../components/Feed'
import NewProject from '../components/NewProject'
import Orphans from '../components/Orphans'
import ProjectCard from '../components/ProjectCard'
import RunScript from '../components/RunScript'
import SchedHealth from '../components/SchedHealth'
import Today from '../components/Today'
import { stamp, wan } from '../format'
import { readRecent } from '../recent'
import type { ScriptDef, State } from '../types'
import { Spinner } from '../ui'
import { useToast } from '../useToast'

type Filter = { kind: 'all' | 'stage' | 'stale'; value?: string }

export default function Board() {
  const nav = useNavigate()
  const toast = useToast()
  const [st, setSt] = useState<State | null>(null)
  const [loading, setLoading] = useState(true)
  const [keyword, setKeyword] = useState('')
  const [showArchived, setShowArchived] = useState(false)
  const [filter, setFilter] = useState<Filter>({ kind: 'all' })
  const [creating, setCreating] = useState(false)
  const [orphansOpen, setOrphansOpen] = useState(false)
  const [scanning, setScanning] = useState(false)
  // 不挂项目的脚本（每日汇报）。一般让定时任务跑，这儿留个手动出一份的口子。
  const [runGlobal, setRunGlobal] = useState<ScriptDef | null>(null)
  const recent = useMemo(() => readRecent(), [])

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      setSt(await api.state(keyword, showArchived))
    } catch (e) {
      toast.err(e)
    } finally {
      setLoading(false)
    }
    // toast 每次渲染都是新对象，放进依赖会导致无限重载
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [keyword, showArchived])

  useEffect(() => { void load() }, [load])

  // 后台扫描是 5 分钟一轮，页面开着的时候跟着刷，人不用手动点
  useEffect(() => {
    const t = setInterval(() => void load(true), 60_000)
    return () => clearInterval(t)
  }, [load])

  // 汇报正在后台跑的时候快一点刷。上面那轮是 60 秒，而每日汇报调模型
  // 二三十秒就出来了 —— 按 60 秒刷的话，人盯着「正在生成」，东西早好了，
  // 还得自己按 F5。跑完 runningId 归零，这轮定时器自己撤掉。
  const runningSummary = st?.today?.summary.runningId ?? 0
  useEffect(() => {
    if (!runningSummary) return
    const t = setInterval(() => void load(true), 4000)
    return () => clearInterval(t)
  }, [runningSummary, load])

  const rescan = async () => {
    setScanning(true)
    try {
      await api.scan()
      await load(true)
      toast.ok('扫描完成')
    } catch (e) {
      toast.err(e)
    } finally {
      setScanning(false)
    }
  }

  if (loading && !st) return <Spinner label="正在读共享盘" />
  if (!st) return <div className="wrap"><div className="empty"><b>读不到数据</b>看看服务还在不在。</div>{toast.node}</div>

  const { projects, meta, orphans, lastScan, sched } = st

  // 汇总条的数字始终按「全部项目」算，不受当前筛选影响 —— 否则点了之后数字自己变，很怪
  const active = projects.filter((p) => !p.archived)
  const staleCount = active.filter((p) => p.stale).length
  const unreceived = active.reduce((s, p) => s + p.unreceived, 0)
  const byStage = new Map<string, number>()
  for (const p of active) byStage.set(p.stage, (byStage.get(p.stage) || 0) + 1)

  const shown = projects.filter((p) => {
    if (filter.kind === 'stale') return p.stale
    if (filter.kind === 'stage') return p.stage === filter.value
    return true
  })

  const recentSet = new Set(recent)
  const recentCards = filter.kind === 'all' && !keyword
    ? recent.map((id) => shown.find((p) => p.id === id)).filter((p): p is NonNullable<typeof p> => !!p)
    : []
  const restCards = recentCards.length ? shown.filter((p) => !recentSet.has(p.id)) : shown

  // 「在办」= 没归档、也没流失的。按最近动态排，最新动过的在最前面 ——
  // 首页第一眼要回答的就是「现在哪几个项目在跑、谁最近动了」。
  const plain = filter.kind === 'all' && !keyword
  const isRunning = (s: string) => s !== '已流失' && s !== '未启动'
  const byActive = (a: { lastActive: string }, b: { lastActive: string }) =>
    (b.lastActive || '').localeCompare(a.lastActive || '')
  const running = plain ? restCards.filter((p) => !p.archived && isRunning(p.status)).sort(byActive) : []
  const others = plain ? restCards.filter((p) => p.archived || !isRunning(p.status)).sort(byActive) : []

  // 顶部只放几个最常看的阶段，全部 7 个铺开会把汇总条挤瘦
  const keyStages = ['方案设计', '进场施工', '验收竣工'].filter((s) => meta.stages.includes(s))

  const globalScripts = (meta.scripts ?? []).filter((s) => s.scope === 'global')

  const is = (f: Filter) => filter.kind === f.kind && filter.value === f.value
  const toggle = (f: Filter) => setFilter(is(f) ? { kind: 'all' } : f)

  return (
    <div className="wrap">
      {!meta.shareOk ? (
        <div className="banner err">
          共享盘连不上（{meta.projectRoot}）。部署机走无线网时会偶发断开，服务在自动重试，不用重启。
        </div>
      ) : null}

      {orphans.length ? (
        <div className="banner info">
          盘上有 {orphans.length} 个目录还没登记到应用里。
          <span className="spacer" />
          <button className="linkbt" onClick={() => setOrphansOpen(true)}>去处理</button>
        </div>
      ) : null}

      <div className="sum">
        <button className={`stat${is({ kind: 'all' }) ? ' on' : ''}`} onClick={() => setFilter({ kind: 'all' })}>
          <b>{active.length}</b><span>在建项目</span>
        </button>
        {keyStages.map((s) => (
          <button
            key={s}
            className={`stat${is({ kind: 'stage', value: s }) ? ' on' : ''}`}
            onClick={() => toggle({ kind: 'stage', value: s })}
          >
            <b>{byStage.get(s) || 0}</b><span>{s}</span>
          </button>
        ))}
        <button
          className={`stat warn${is({ kind: 'stale' }) ? ' on' : ''}`}
          onClick={() => toggle({ kind: 'stale' })}
        >
          <b>{staleCount}</b><span>超 {meta.staleWarnDays} 天没动</span>
        </button>
        <div className="stat money" style={{ cursor: 'default' }}>
          <b>{wan(unreceived)} 万</b><span>未收款</span>
        </div>
      </div>

      {/* 出问题时是红/黄条，正常时只是一行浅色小字 */}
      {sched ? <SchedHealth h={sched} /> : null}

      {/* 「今天」。放在汇总条下面、搜索框上面：汇总条是「这摊子有多大」，
          这一块是「今天动了什么」，是早上进来第一眼要的东西，所以在卡片之前。
          不跟着搜索和筛选变 —— 它回答的是全公司今天的情况，
          筛掉一半项目再说「今天 2 个项目动了」是假的。 */}
      <div className="sec" style={{ marginTop: 24 }}>
        <h2>今天</h2>
        {st.today?.count ? <span className="n">{st.today.count}</span> : null}
        <span className="ln" />
      </div>
      {st.today ? (
        <Today
          d={st.today}
          // 每日汇报读的就是这块的同一批数据（今天的动态 + 改动 + 在办项目），
          // 入口摆在这儿比摆在「最近动态」那栏对得上。
          onRunSummary={globalScripts.length ? () => setRunGlobal(globalScripts[0]) : undefined}
          onErr={toast.err}
        />
      ) : null}

      <div className="sec" style={{ marginTop: 26 }}>
        <div className="search">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <circle cx="6.8" cy="6.8" r="4.6" stroke="currentColor" strokeWidth="1.5" />
            <path d="M10.4 10.4 14 14" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
          <input
            type="text"
            value={keyword}
            placeholder="搜项目名、客户、负责人"
            onChange={(e) => setKeyword(e.target.value)}
          />
        </div>
        <span className="ln" />
        <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12.5, color: 'var(--tx2)' }}>
          <input
            type="checkbox"
            checked={showArchived}
            style={{ width: 'auto' }}
            onChange={(e) => setShowArchived(e.target.checked)}
          />
          含已归档
        </label>
        <button className="bt" onClick={() => setCreating(true)}>＋ 新建项目</button>
      </div>

      {recentCards.length ? (
        <>
          <div className="sec" style={{ marginTop: 8 }}>
            <h2>最近查看</h2>
            <span className="n">{recentCards.length}</span>
            <span className="ln" />
          </div>
          <div className="grid">
            {recentCards.map((p) => (
              <ProjectCard key={p.id} p={p} stages={meta.stages} tag="刚看过" onOpenFail={toast.err} />
            ))}
          </div>
        </>
      ) : null}

      {plain ? (
        <>
          <div className="sec">
            <h2>在办项目</h2>
            <span className="n">{running.length}</span>
            <span className="ln" />
            <span className="hint">按最近动态排</span>
          </div>

          {running.length === 0 ? (
            <div className="empty">
              <b>暂时没有在办的项目</b>
              {orphans.length ? '盘上的历史项目还没纳入，点上面那条提示处理。' : '点右上角新建一个项目。'}
            </div>
          ) : (
            <div className="grid">
              {running.map((p) => (
                <ProjectCard key={p.id} p={p} stages={meta.stages} onOpenFail={toast.err} />
              ))}
            </div>
          )}

          <div className="sec" style={{ marginTop: 26 }}>
            <h2>最近动态</h2>
            <span className="ln" />
            {/* 上面「今天」那块是今天按项目聚的，这栏是跨天的逐条流水。
                不写一句的话两块看着像同一份数据放了两遍。 */}
            <span className="hint">跨天，逐条</span>
            {globalScripts.map((sc) => (
              <button key={sc.slug} className="linkbt" onClick={() => setRunGlobal(sc)}>
                {sc.name}
              </button>
            ))}
          </div>
          <Feed items={st.feed ?? []} />

          {others.length ? (
            <>
              <div className="sec" style={{ marginTop: 26 }}>
                <h2>{showArchived ? '已归档 / 未启动 / 已流失' : '未启动 / 已流失'}</h2>
                <span className="n">{others.length}</span>
                <span className="ln" />
              </div>
              <div className="grid">
                {others.map((p) => (
                  <ProjectCard key={p.id} p={p} stages={meta.stages} onOpenFail={toast.err} />
                ))}
              </div>
            </>
          ) : null}
        </>
      ) : (
        <>
          <div className="sec">
            <h2>
              {filter.kind === 'stale' ? `超 ${meta.staleWarnDays} 天没动` :
                filter.kind === 'stage' ? filter.value : '搜索结果'}
            </h2>
            <span className="n">{restCards.length}</span>
            <span className="ln" />
            {filter.kind !== 'all' ? (
              <button className="linkbt" onClick={() => setFilter({ kind: 'all' })}>取消筛选</button>
            ) : null}
          </div>

          {restCards.length === 0 ? (
            <div className="empty">
              <b>这里还是空的</b>
              {keyword ? '换个词搜搜看。' : '换个筛选条件看看。'}
            </div>
          ) : (
            <div className="grid">
              {restCards.map((p) => (
                <ProjectCard key={p.id} p={p} stages={meta.stages} onOpenFail={toast.err} />
              ))}
            </div>
          )}
        </>
      )}

      <div className="foot">
        <span>{meta.projectRoot}</span>
        {lastScan ? (
          <span>上次扫描 {stamp(lastScan.at)} · {lastScan.message} · {lastScan.durationMs}ms</span>
        ) : null}
        <button className="linkbt mut" disabled={scanning} onClick={() => void rescan()}>
          {scanning ? '扫描中…' : '立即扫描'}
        </button>
        {orphans.length === 0 ? null : (
          <button className="linkbt mut" onClick={() => setOrphansOpen(true)}>未登记目录</button>
        )}
      </div>

      {creating ? (
        <NewProject
          meta={meta}
          onClose={() => setCreating(false)}
          onCreated={(id) => { setCreating(false); nav(`/p/${id}`) }}
        />
      ) : null}

      {orphansOpen ? (
        <Orphans
          list={orphans}
          onClose={() => setOrphansOpen(false)}
          onChanged={() => void load(true)}
          onErr={toast.err}
        />
      ) : null}

      {runGlobal ? (
        <RunScript
          pid=""
          script={runGlobal}
          onClose={() => setRunGlobal(null)}
          onDone={(r) => {
            setRunGlobal(null)
            // 后台脚本这时候还没有产物，只能说「在跑了」
            toast.ok(r.state === 'running'
              ? '已经在后台跑了'
              : `${r.summary}\n${r.outputs[0] ?? ''}`)
            void load(true)
          }}
        />
      ) : null}

      {toast.node}
    </div>
  )
}
