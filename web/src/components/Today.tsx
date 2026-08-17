import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { api } from '../api'
import { ago, daysText, hhmm, isoWeekday, wan } from '../format'
import type { Today as TodayData, TodaySummary } from '../types'
import FilePreview from './FilePreview'

/** 首页顶上「今天」那一块：今天哪几个项目动了、各自动了什么，以及今天那份汇报。
 *
 *  跟下面「最近动态」的区别是聚合方式，不是数据源：那一栏是跨天的逐条流水，
 *  这一块是今天按项目聚好的。一个项目一天发九份施工日报是常事，平铺成九行
 *  就把别的项目挤没了 —— 而人早上进来想知道的是「今天这三个项目有动静」，
 *  不是「最新那条是谁发的」。
 *
 *  日期由服务端给（today.date）。用浏览器本地日期的话，跨零点那一会儿
 *  标题写着今天、内容是服务端的昨天。 */
export default function Today({ d, onRunSummary, onErr }: {
  d: TodayData
  /** 「出一份汇报」/「重新生成」—— 每日汇报读的就是这块的同一批数据，
   *  入口摆在这儿最顺手。没有全局脚本时不给。 */
  onRunSummary?: () => void
  onErr: (e: unknown) => void
}) {
  const nav = useNavigate()

  return (
    <div className="today">
      <div className="th">
        <span className="dt">{fmtDay(d.date)}</span>
        <span className="cnt">
          {d.count ? `${d.projects.length} 个项目 · ${d.count} 条动静` : '还没有动静'}
        </span>
        {d.moneyIn ? <span className="mn in">收 {wan(d.moneyIn)} 万</span> : null}
        {d.moneyOut ? <span className="mn out">付 {wan(d.moneyOut)} 万</span> : null}
      </div>

      {d.projects.length === 0 ? (
        <div className="tempty">
          今天还没人动过项目。
          {/* 只说「今天没有」看不出是周末刚过还是这摊子搁了半个月 */}
          {d.lastAt ? ` 上一次有动静是 ${ago(d.lastAt)}。` : ''}
        </div>
      ) : (
        <div className="tg">
          {d.projects.map((p) => (
            <button
              key={p.projectId}
              className="tp"
              onClick={() => nav(`/p/${p.projectId}`)}
              title={p.head}
            >
              <span className="hd">
                <span className="nm">
                  {String(p.code).padStart(2, '0')} {p.name}
                </span>
                {/* 进阶段是「进展」，跟「今天动过」不是一回事，单独给个标 */}
                {p.stageTo ? <span className="stg">→ {p.stageTo}</span> : null}
                <span className="tm">{ago(p.lastAt)}</span>
              </span>
              <span className="ks">
                {p.kinds.map((k) => (
                  <span key={k.kind} className="kk">
                    {k.kind}{k.n > 1 ? <b> ×{k.n}</b> : null}
                  </span>
                ))}
              </span>
              {/* 最新那条原文。计数说了「今天干了几件什么事」，这句说「最后那件是什么」 */}
              <span className="hh">{p.who ? `${p.who}：` : ''}{p.head}</span>
            </button>
          ))}
        </div>
      )}

      <SummaryBar d={d} onRun={onRunSummary} onErr={onErr} />
    </div>
  )
}

/** 「今天」这块底下那条：今日汇报出了没。
 *
 *  三种样子，按这一天真的有没有一份成功的汇报来分：
 *    - 没有 → 「出一份汇报」
 *    - 有了 → 左边「重新生成汇报」，旁边「查看今日汇报」
 *    - 正在跑 → 两个按钮都禁掉，显示在生成。不禁的话连点三下出三份，
 *      而它一次要调模型几十秒，人看不出点上了没。
 *
 *  另外总要说一句「几点自己出」。这块最要紧的信息其实是「不用管它」——
 *  定时任务是在设置页配的，配完就再也不会去看，首页不写一句的话，
 *  人每天都会习惯性来点一下那个按钮。 */
function SummaryBar({ d, onRun, onErr }: {
  d: TodayData
  onRun?: () => void
  onErr: (e: unknown) => void
}) {
  const s = d.summary
  const [open, setOpen] = useState(false)

  // scripts 空 = scripts/ 底下没有能出汇报的全局脚本。这时整条不出现，
  // 摆一个点不动的按钮比不摆更让人费解。
  if (!s || s.scripts.length === 0) return null

  const running = s.runningId !== 0

  return (
    <div className="tsum">
      <span className="lb">今日汇报</span>

      {running ? (
        // 分开说「生成」和「重新生成」：已经有一份的时候，旁边那个「查看」按钮
        // 打开的还是旧那份，写「正在生成」会让人以为看到的是刚出的。
        <span className="st run">
          <span className="spin" />{s.has ? '正在重新生成' : '正在生成'}
        </span>
      ) : s.has ? (
        <span className="st ok">
          已出 · {hhmm(s.at)}
          <em title={s.path}>{s.name}</em>
        </span>
      ) : (
        <span className="st non">今天还没出</span>
      )}

      <span className="spacer" />

      <span className="au">{autoText(s.schedules, d.date)}</span>

      {onRun ? (
        <button className="bt sm ghost" disabled={running} onClick={onRun}>
          {s.has ? '重新生成汇报' : '出一份汇报'}
        </button>
      ) : null}

      {/* 有了才出现，摆在左边那个按钮旁边。
          重新生成的时候这个不禁 —— 旧那份还在盘上，还能看，禁掉等于让人
          干等三十秒。它指的是 runId，跑完那次成功了才换成新的。 */}
      {s.has ? (
        <button className="bt sm" onClick={() => setOpen(true)}>
          查看今日汇报
        </button>
      ) : null}

      {open ? (
        <FilePreview
          name={s.name}
          // 每日汇报是全局脚本，产物在「2026\_汇报\」，不在任何项目目录底下，
          // 项目那条预览路由拼不出路径来 —— 所以按运行记录取。
          src={api.runOutputUrl(s.runId)}
          path={s.path}
          onClose={() => setOpen(false)}
          onErr={onErr}
        />
      ) : null}
    </div>
  )
}

/** 「工作日 18:10 自己出」这句话。
 *
 *  没配定时任务就直说没配 —— 那种情况下这块只能靠手点，得让人知道，
 *  不然会以为到点了会有。 */
function autoText(scheds: TodaySummary['schedules'], today: string): string {
  const on = scheds.filter((x) => x.enabled)
  if (!on.length) return scheds.length ? '定时任务停着，只能手动出' : '没配定时任务，得手动出'

  const first = on[0]
  const base = `${daysText(first.days)} ${first.atTime} 自己出`

  // 今天不在星期里（比如配了工作日，今天周六）。不说清楚的话，
  // 上面写着「今天还没出」、这里写着「18:10 自己出」，看着像坏了。
  const wd = isoWeekday(today)
  if (first.days.length && !first.days.includes(wd)) return `${base}（今天不跑）`

  if (first.firedToday) return base
  if (first.lastState === 'error') return `${base} · 上次没跑成`
  return `${base}，今天还没到`
}

/** 2026-08-14 → 8 月 14 日 周五。带星期：五六人的公司，「今天没动静」在周六
 *  是正常的、在周三就该问一句，星期几是判断这个的前提。 */
function fmtDay(iso: string): string {
  const d = new Date(`${iso}T00:00:00`)
  if (Number.isNaN(d.getTime())) return iso
  const wk = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][d.getDay()]
  return `${d.getMonth() + 1} 月 ${d.getDate()} 日 ${wk}`
}
