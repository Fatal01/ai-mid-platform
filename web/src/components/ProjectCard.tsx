import { useNavigate } from 'react-router-dom'

import { api } from '../api'
import { ago, shortDate, wan } from '../format'
import type { Project } from '../types'
import { StageBar } from '../ui'

/** 主表上的一张卡。整张可点进详情；入口按钮是「在资源管理器里打开那个目录」。 */
export default function ProjectCard({ p, stages, tag, onOpenFail }: {
  p: Project
  stages: string[]
  tag?: string
  onOpenFail: (e: unknown) => void
}) {
  const nav = useNavigate()
  const bad = p.pathState !== 'ok'

  // 边框颜色分六档（index.css 里的 .hue1….hue6，都在蓝→青→绿这一段里）。
  // 按项目编号取模：同一个项目永远是同一个颜色，刷新、改字段、换排序都不会变 ——
  // 随机的话每次进首页颜色都不一样，就记不住哪张是哪张了。
  // 编号是盘上目录前缀那个序号，同年内不重复，所以相邻的卡必然不同色，
  // 一屏六七张在办的正好铺满一轮，不会出现两张同色挨在一起。
  // 跨年会撞（29 和 2027 年的 29），但两个年份的项目很少并排看，不值得为它加位。
  // 超时（w）和路径出错（bad）的卡不参与：那两种的黄和红是有意思的，
  // 盖上装饰色就把警告说轻了。
  const hue = bad || p.stale ? '' : ` hue${(p.code % 6) + 1}`

  const openEntry = async (rel: string) => {
    try {
      const { path } = await api.uncPath(p.id, rel)
      // 浏览器不让网页直接开资源管理器，所以退一步：把路径放到剪贴板，
      // 人粘到地址栏就到。比什么都不给要实用。
      await navigator.clipboard.writeText(path)
      onOpenFail(new Error(`已复制路径，粘到资源管理器地址栏即可：\n${path}`))
    } catch (e) {
      onOpenFail(e)
    }
  }

  return (
    <div
      className={`card${bad ? ' bad' : p.stale ? ' w' : ''}${hue}`}
      role="button"
      tabIndex={0}
      onClick={() => nav(`/p/${p.id}`)}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); nav(`/p/${p.id}`) } }}
    >
      {tag ? <span className="tag">{tag}</span> : p.archived ? <span className="tag gray">已归档</span> : null}

      <div className="no">
        {String(p.code).padStart(2, '0')} · {shortDate(p.startDate) || p.year}
      </div>
      <h3>{p.name}</h3>
      <div className="cl">{p.client || '客户未填'}</div>

      <div className={`stage${p.status === '暂停搁置' || p.status === '已流失' ? ' gray' : ''}`}>
        <i />{p.stage}{p.status && p.status !== '正常' ? ` · ${p.status}` : ''}
      </div>

      <StageBar stages={stages} current={p.stage} />

      <div className="meta">
        <span className="m">{wan(p.contractAmount)}</span>
        <span className="u">万 · 已收 {wan(p.received)} 万</span>
        <span className="who">{p.owner || '负责人未填'}</span>
      </div>

      <div className={`act${p.stale ? ' w' : ''}`}>
        <span className="d" />
        <span className="note">
          {bad
            ? p.pathState === 'missing' ? '盘上找不到目录' : '同 ID 目录冲突'
            : p.latestNote || `${ago(p.lastActive)}有更新`}
        </span>
      </div>

      {p.entries.length ? (
        <div className="ents">
          {p.entries.slice(0, 4).map((e) => (
            <button
              key={e.label}
              onClick={(ev) => { ev.stopPropagation(); void openEntry(e.path) }}
              title={e.path}
            >
              {e.label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}
