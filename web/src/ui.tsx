import { useEffect, type CSSProperties, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

/** 弹层。遮罩 + 居中的白盒子，点遮罩或按 Esc 关掉。
 *
 *  用 portal 挂到 body 上，不留在调用它的那棵子树里。原因不是洁癖 ——
 *  遮罩是 position: fixed，而只要某个祖先带了 transform（哪怕是
 *  transform: none 被 animation-fill-mode: both 填成的单位矩阵），fixed 就
 *  改成相对那个祖先定位，遮罩缩到那一块里，打开预览时只有正文那栏变灰、
 *  旁边露着白的。填充值那件事已经按掉了（.rise 改成 backwards），但那是
 *  「这一次犯的错改了」；只要弹窗还挂在页面结构里，以后任何人给某个容器加一个
 *  hover 位移、加一个 filter，同一个毛病就会换个地方再长出来。挂到 body 上
 *  之后它上面只有 body，这条路直接堵死。 */
export function Modal({ title, sub, wide, huge, onClose, footer, children }: {
  title: string
  sub?: string
  wide?: boolean
  huge?: boolean
  onClose: () => void
  footer?: ReactNode
  children: ReactNode
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  // 弹窗开着的时候锁掉背后的滚动。不锁的话在 PDF 预览里滚到底，
  // 滚动会传到后面的页面上，关掉弹窗发现页面已经不在原来那个位置了。
  useEffect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  }, [])

  return createPortal(
    <div className="mask" onClick={onClose}>
      <div
        className={`modal${wide ? ' wide' : ''}${huge ? ' huge' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
      >
        <header>
          <div>
            <h2>{title}</h2>
            {sub ? <div className="sub">{sub}</div> : null}
          </div>
          <button className="x" onClick={onClose} aria-label="关闭">×</button>
        </header>
        <div className="body">{children}</div>
        {footer ? <footer>{footer}</footer> : null}
      </div>
    </div>,
    document.body,
  )
}

/** 阶段进度条。当前段实色，走过的段浅色，后面的灰。 */
export function StageBar({ stages, current }: { stages: string[]; current: string }) {
  const at = stages.indexOf(current)
  return (
    <div className="bar" aria-label={`阶段 ${current}`}>
      {stages.map((s, i) => (
        <s key={s} className={i < at ? 'c' : i === at ? 'd' : ''} />
      ))}
    </div>
  )
}

export function Field({ label, required, hint, children }: {
  label: string
  required?: boolean
  hint?: string
  children: ReactNode
}) {
  return (
    <label className="field">
      <span>{label}{required ? <em> *</em> : null}</span>
      {children}
      {hint ? <div className="hint">{hint}</div> : null}
    </label>
  )
}

/** 一条一次性提示。出现在右下角，几秒后自己消失。
 *
 *  跟 Modal 一样走 portal：它也是 position: fixed，也是被各个页面在自己的子树里
 *  渲染的，同一个包含块的坑对它一样成立 —— 祖先一带 transform，提示条就跑到
 *  那块内容的右下角去，而不是窗口的右下角。 */
export function Toast({ text, kind, onDone }: {
  text: string
  kind: 'ok' | 'err'
  onDone: () => void
}) {
  useEffect(() => {
    const t = setTimeout(onDone, kind === 'err' ? 6000 : 3000)
    return () => clearTimeout(t)
    // live 是同一个常量算出来的，不用进依赖
  }, [kind, onDone])

  // --live 是底下那条倒计时线的时长，跟上面 setTimeout 用同一个数，
  // 所以线走完的那一刻提示正好消失。
  const live = kind === 'err' ? 6000 : 3000

  return createPortal(
    <div
      role="status"
      className={`toast ${kind}`}
      style={{ '--live': `${live}ms` } as CSSProperties}
    >
      {text}
    </div>,
    document.body,
  )
}

export function Spinner({ label = '加载中' }: { label?: string }) {
  return (
    <div style={{
      padding: '70px 0', textAlign: 'center', color: 'var(--tx3)', fontSize: 13.5,
      display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 10,
    }}>
      <span className="spin" aria-hidden="true" />
      {label}…
    </div>
  )
}
