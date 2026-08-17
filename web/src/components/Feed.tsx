import { useNavigate } from 'react-router-dom'

import { ago } from '../format'
import type { FeedItem } from '../types'

/** 首页的跨项目动态。回答「最近大家都在这些项目上干了什么」。
 *  点一条直接跳到那个项目。 */
export default function Feed({ items, limit = 8 }: { items: FeedItem[]; limit?: number }) {
  const nav = useNavigate()
  const show = items.slice(0, limit)

  if (!show.length) {
    return (
      <div className="empty" style={{ padding: '26px 20px' }}>
        <b>还没有动态</b>改字段、登记款项、跑脚本都会记在这里。
      </div>
    )
  }

  return (
    <div className="feed">
      {show.map((it, i) => (
        <div
          key={`${it.at}-${i}`}
          className="fi"
          role="button"
          tabIndex={0}
          onClick={() => nav(`/p/${it.projectId}`)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); nav(`/p/${it.projectId}`) }
          }}
        >
          <span className="k">{it.kind}</span>
          <span className="pj">
            {String(it.code).padStart(2, '0')} {it.projectName}
          </span>
          <span className="tx">{it.text}</span>
          <span className="wn">
            {it.who ? `${it.who} · ` : ''}{ago(it.at)}
          </span>
        </div>
      ))}
    </div>
  )
}
