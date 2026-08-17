import { Link } from 'react-router-dom'

import type { SchedHealth as H } from '../types'

/** 定时任务健康度条。
 *
 *  为什么首页要有这个：服务没配开机自启，靠人手动开。那就有两件事必须看得见 ——
 *  「部署机重启后没人开服务」（这时网页整个打不开，一眼就知道）和「服务在跑，
 *  但某条任务天天失败」（不显示就永远发现不了，等到月底才想起汇报断了两周）。
 *
 *  一切正常时只出一行浅色小字，不占地方也不制造焦虑。 */
export default function SchedHealth({ h }: { h: H }) {
  if (h.total === 0) return null            // 没配过定时任务就什么都不说

  const bad = h.failed.length > 0
  const waiting = h.pending.length > 0

  if (bad || waiting) {
    return (
      <div className={`banner ${bad ? 'err' : 'warn'}`}>
        {bad ? (
          <span>
            有 {h.failed.length} 条定时任务上次没跑成
            {h.failed[0] ? `（${h.failed[0].scriptName}：${h.failed[0].lastMsg}）` : ''}。
          </span>
        ) : (
          <span>
            有 {h.pending.length} 条定时任务今天到点了还没跑成
            {h.pending[0] ? `（${h.pending[0].scriptName} ${h.pending[0].atTime}）` : ''}
            。正常会在半分钟内自己补上，一直不动就是卡住了。
          </span>
        )}
        <span className="spacer" />
        <Link className="linkbt" to="/settings">去看看</Link>
      </div>
    )
  }

  return (
    <div
      className="hint"
      style={{ marginTop: -6, marginBottom: 14, display: 'flex', alignItems: 'center', gap: 7 }}
    >
      {/* 会呼吸的绿点。这行字本身是静的，光看数字分不出「刚才那一眼」和「现在」，
          有个动的点就知道页面还连着服务。 */}
      <span className="live" aria-hidden="true" />
      <span>
        定时任务 {h.enabled} 条在跑，今天已出 {h.firedToday} 份 ·
        服务连续运行 {uptime(h.uptimeSec)}
      </span>
      <Link className="linkbt mut" to="/settings">管理</Link>
    </div>
  )
}

/** 「连续运行多久」。手动开服务的话，这个数字等于「上次谁开的服务到现在」，
 *  比一个绝对时间戳更容易看出「是不是刚被重启过」。 */
function uptime(sec: number): string {
  if (sec < 60) return `${sec} 秒`
  const m = Math.floor(sec / 60)
  if (m < 60) return `${m} 分钟`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h} 小时${m % 60 ? ` ${m % 60} 分` : ''}`
  return `${Math.floor(h / 24)} 天${h % 24 ? ` ${h % 24} 小时` : ''}`
}
