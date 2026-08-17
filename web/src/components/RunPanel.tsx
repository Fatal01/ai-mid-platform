import { useEffect, useRef, useState } from 'react'

import { api } from '../api'
import { stamp } from '../format'
import type { Run } from '../types'
import FilePreview from './FilePreview'

/** 项目详情右侧的「脚本运行」。
 *
 *  会议纪要和施工日报都是后台跑的（manifest 里 background: true），所以这一栏
 *  不能只是个静态列表：有在跑的记录时它自己轮询，跑完就地变成「点开看」，
 *  不用刷新页面。日报还会回写「最近动态」，跑完那次 onChanged 让详情页整体
 *  重载，左边那句摘要跟着一起更新。
 *
 *  只在真的有 running 记录时才轮询，跑完就停 —— 五六个人的局域网服务，
 *  没必要为了一栏列表一直打接口。 */
export default function RunPanel({ pid, runs, onChanged, onErr }: {
  pid: string
  runs: Run[]
  /** 有记录跑完了，让详情页整体重载一次（动态、最近动态都会跟着变）。 */
  onChanged: () => void
  onErr: (e: unknown) => void
}) {
  const [open, setOpen] = useState<{ rel: string; name: string } | null>(null)
  // 轮询期间的覆盖值：只有这几条在跑的记录会更新，不去动整个 runs
  const [live, setLive] = useState<Record<number, Run>>({})

  const merged = runs.map((r) => live[r.id] ?? r)
  const pending = merged.filter((r) => r.state === 'running').map((r) => r.id)
  // effect 的依赖要是个稳定的值，数组每次渲染都是新的
  const key = pending.join(',')

  // onChanged 会让父组件重新 load()，进而换掉 runs 这个 prop，
  // 放进依赖里就是每轮轮询都重启一次定时器。用 ref 拿最新的那个。
  const changed = useRef(onChanged)
  changed.current = onChanged

  useEffect(() => {
    if (!key) return
    const ids = key.split(',').map(Number)
    let alive = true

    const timer = window.setInterval(() => {
      void (async () => {
        for (const id of ids) {
          if (!alive) return
          try {
            const d = await api.runDetail(id)
            if (!alive) return
            if (d.state === 'running') continue
            setLive((p) => ({
              ...p,
              [id]: {
                id: d.id, script: d.script, scriptName: d.scriptName, state: d.state,
                summary: d.summary, outputs: d.outputs, openRel: d.openRel,
                error: d.error, startedAt: d.startedAt, endedAt: d.endedAt,
              },
            }))
            changed.current()
          } catch {
            // 轮询失败不弹提示：服务重启或者网抖一下都会走到这儿，
            // 下一轮自然会好。真的失败了记录会变成 error，那时才有话说。
          }
        }
      })()
    }, 2500)

    return () => { alive = false; window.clearInterval(timer) }
  }, [key])

  if (!merged.length) return null

  return (
    <div className="panel" style={{ marginTop: 14, padding: '16px' }}>
      <div className="ttl" style={{ marginBottom: 9 }}>
        脚本运行
        {pending.length ? <span className="spin" style={{ marginLeft: 7 }} /> : null}
      </div>
      <div style={{ display: 'grid', gap: 10 }}>
        {merged.slice(0, 6).map((r) => (
          <div key={r.id} style={{ fontSize: 12.5, lineHeight: 1.55 }}>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 6 }}>
              <span style={{
                color: r.state === 'ok' ? 'var(--ok)'
                  : r.state === 'error' ? 'var(--err)' : 'var(--actx)',
                fontWeight: 500, flex: 'none',
              }}>
                {r.scriptName}
              </span>
              <span style={{ color: 'var(--tx3)', flex: 1, minWidth: 0 }}>{stamp(r.startedAt)}</span>
            </div>

            {r.state === 'running' ? (
              <div style={{ color: 'var(--tx2)', display: 'flex', alignItems: 'center', gap: 6 }}>
                <span className="spin" />
                正在后台生成，好了自己会出现
              </div>
            ) : (
              <div style={{ color: 'var(--tx2)' }}>{r.state === 'error' ? r.error : r.summary}</div>
            )}

            {r.state === 'ok' && r.openRel ? (
              <button
                className="linkbt"
                style={{ marginTop: 2 }}
                onClick={() => setOpen({ rel: r.openRel, name: fileName(r.openRel) })}
              >
                点开看
              </button>
            ) : null}
          </div>
        ))}
      </div>

      {open ? (
        <FilePreview
          pid={pid}
          rel={open.rel}
          name={open.name}
          onClose={() => setOpen(null)}
          onErr={onErr}
        />
      ) : null}
    </div>
  )
}

function fileName(rel: string): string {
  return rel.split('/').pop() || rel
}
