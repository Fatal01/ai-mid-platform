import { useCallback, useEffect, useState } from 'react'

import { api } from '../api'
import Schedules from '../components/Schedules'
import TemplateEditor from '../components/TemplateEditor'
import type { Project, Settings } from '../types'
import { Field, Spinner } from '../ui'
import { useToast } from '../useToast'

export default function SettingsPage() {
  const toast = useToast()
  const [s, setS] = useState<Settings | null>(null)
  const [projects, setProjects] = useState<Project[]>([])
  const [stale, setStale] = useState('')
  const [interval, setIntervalSec] = useState('')
  const [minYear, setMinYear] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      const next = await api.settings()
      setS(next)
      setStale(String(next.staleWarnDays))
      setIntervalSec(String(next.scanIntervalSec))
      setMinYear(String(next.orphanMinYear))
    } catch (e) {
      toast.err(e)
    }
    try {
      // 配项目脚本的定时任务时要选项目。单独一次请求，失败了不影响其余设置。
      setProjects((await api.state()).projects)
    } catch {
      setProjects([])
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => { void load() }, [load])

  if (!s) return <Spinner label="正在读配置" />

  const saveNumbers = async () => {
    setBusy(true)
    try {
      const next = await api.saveSettings({
        staleWarnDays: Number(stale),
        scanIntervalSec: Number(interval),
        orphanMinYear: Number(minYear),
      })
      setS(next)
      toast.ok('已保存，立刻生效')
    } catch (e) {
      toast.err(e)
    } finally {
      setBusy(false)
    }
  }

  const dirty = String(s.staleWarnDays) !== stale
    || String(s.scanIntervalSec) !== interval
    || String(s.orphanMinYear) !== minYear

  return (
    <div className="wrap" style={{ paddingBottom: 60 }}>
      <div className="sec" style={{ marginTop: 28 }}>
        <h2>阈值</h2><span className="ln" />
      </div>

      <div className="panel" style={{ padding: '18px 18px 4px' }}>
        <div className="row">
          <Field label="多少天没动就变黄" hint="需求里定的是 7 天，只有黄色这一级">
            <input type="number" value={stale} min="1" max="365" onChange={(e) => setStale(e.target.value)} />
          </Field>
          <Field label="扫描间隔（秒）" hint="后台多久扫一次共享盘。改完要重启服务才换周期。">
            <input type="number" value={interval} min="30" step="30" onChange={(e) => setIntervalSec(e.target.value)} />
          </Field>
          <Field label="未登记目录从哪年起算" hint="比这年早的目录不再提示纳入">
            <input type="number" value={minYear} min="2000" max="2999" onChange={(e) => setMinYear(e.target.value)} />
          </Field>
        </div>
        <div style={{ display: 'flex', gap: 9, paddingBottom: 14 }}>
          <button className="bt sm" disabled={busy || !dirty} onClick={() => void saveNumbers()}>
            {busy ? '保存中…' : '保存'}
          </button>
          {dirty ? <button className="bt sm ghost" onClick={() => void load()}>还原</button> : null}
        </div>
      </div>

      <div className="sec">
        <h2>目录模板</h2>
        <span className="n">{s.templates.length}</span>
        <span className="ln" />
        <span className="hint">改了只影响以后新建的项目，盘上现有目录一个都不动</span>
      </div>

      {/* 模板不止一套的时候原来会贴在一起，用 grid 撑开 */}
      <div style={{ display: 'grid', gap: 10 }}>
        {s.templates.map((t) => (
          <TemplateEditor
            key={t.name}
            tpl={t}
            onSaved={(next) => { setS(next); toast.ok('模板已保存') }}
            onErr={toast.err}
          />
        ))}
      </div>

      <div className="sec">
        <h2>脚本</h2>
        <span className="n">{s.scripts.length}</span>
        <span className="ln" />
        <button
          className="linkbt"
          onClick={() => { void api.reloadScripts().then(() => load()).then(() => toast.ok('已重新扫描 scripts/')).catch(toast.err) }}
        >
          重新加载
        </button>
      </div>

      <div style={{ display: 'grid', gap: 10 }}>
        {s.scripts.map((x) => (
          <div key={x.slug} className="panel" style={{ borderRadius: 12, padding: '15px 16px 13px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
              <span style={{ fontSize: 14, fontWeight: 600 }}>{x.name}</span>
              <span style={{
                fontSize: 11, color: 'var(--tx2)', background: '#F1F3F7',
                borderRadius: 5, padding: '1px 6px',
                fontFamily: 'ui-monospace, Consolas, monospace',
              }}>
                {x.slug}
              </span>
              {x.scope === 'global' ? (
                <span className="tag" style={{ position: 'static' }}>不挂项目</span>
              ) : null}
              {x.writesNote ? <span className="tag" style={{ position: 'static' }}>回写动态</span> : null}
              <span style={{ flex: 1 }} />
              <span style={{ fontSize: 12, color: 'var(--tx3)' }}>{x.fields} 个输入项</span>
            </div>
            <div style={{ fontSize: 12.5, color: 'var(--tx2)', marginTop: 5 }}>{x.description}</div>
            <div style={{
              fontSize: 11.5, color: 'var(--tx3)', marginTop: 6, wordBreak: 'break-all',
              fontFamily: 'ui-monospace, Consolas, monospace',
            }}>
              {x.dir}
            </div>
          </div>
        ))}
        <div className="hint">
          加一个新能力 = 在 scripts/ 下加一个文件夹（manifest.yaml + run.py + prompt.md），
          点上面的「重新加载」就出现在项目页上，不用改这个应用。
        </div>
      </div>

      <Schedules
        s={s}
        projects={projects}
        onChange={(schedules) => setS({ ...s, schedules })}
        onErr={toast.err}
        onOk={toast.ok}
      />

      <div className="sec">
        <h2>这套东西装在哪</h2><span className="ln" />
        <button
          className="linkbt"
          onClick={() => { void api.reloadSettings().then((n) => { setS(n); toast.ok('已重新读取配置文件') }).catch(toast.err) }}
        >
          重新读配置文件
        </button>
      </div>

      <div className="panel" style={{ padding: '6px 18px 14px', fontSize: 13 }}>
        <Ro label="共享盘根目录" value={s.projectRoot} />
        <Ro label="共享盘状态" value={s.shareOk ? '连得上' : '连不上（服务会自动重试）'} />
        <Ro label="归档目录命名" value={s.archiveDirFormat} />
        <Ro label="扫描时跳过的顶层目录" value={s.ignoreTopDirs.join('、') || '（无）'} />
        <Ro label="数据库" value={s.dbPath} hint="放在部署机本地，不放共享盘 —— 放上去多人同时写会锁库" />
        <Ro label="编号宽度" value={`${s.codeWidth} 位（01、02 这样）`} />
      </div>

      <div className="hint" style={{ marginTop: 14 }}>
        根目录、端口、数据库位置这几个是启动参数，要改就改 config.yaml 再重启服务。
      </div>

      {toast.node}
    </div>
  )
}

function Ro({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div style={{ padding: '10px 0', borderTop: '1px solid var(--line)' }}>
      <div style={{ fontSize: 12, color: 'var(--tx3)', marginBottom: 3 }}>{label}</div>
      <div style={{ wordBreak: 'break-all' }}>{value}</div>
      {hint ? <div className="hint">{hint}</div> : null}
    </div>
  )
}
