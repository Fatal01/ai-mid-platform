import { useEffect, useState } from 'react'

import { api } from '../api'
import { previewKind } from '../format'
import { Modal } from '../ui'

/** 页内看一个文件：图片、PDF、纯文本。只读 —— 要改就回共享盘开原文件。
 *
 *  从 FileBrowser 里拆出来的，因为「脚本运行」那一栏也要能直接点开刚生成的
 *  纪要 PDF。两种用法：
 *    - 项目里的文件：给 pid + rel（相对项目目录的路径）
 *    - 不在项目里的产物：给 src（现成的 URL）+ path。每日汇报是全局脚本，
 *      产物落在「2026\_汇报\」，项目那条预览路由拼不出路径来。 */
export default function FilePreview({ pid, rel, name, src, path, onClose, onErr }: {
  /** 项目内文件用。给了 src 就不用它 */
  pid?: string
  rel?: string
  name: string
  /** 直接给 URL 的方式，跟 pid/rel 二选一 */
  src?: string
  /** 盘上的完整路径。给了就用它做「复制路径」，不用再问后端 */
  path?: string
  onClose: () => void
  /** 复制路径这类操作的反馈也走它 —— 页面上只有一个提示位。 */
  onErr: (e: unknown) => void
}) {
  const kind = previewKind(name.includes('.') ? name.slice(name.lastIndexOf('.')) : '')
  const [text, setText] = useState('')
  const [err, setErr] = useState('')
  // 取到的内容做成 blob: 地址给 img/iframe 用。空 = 还在取，或者取失败了。
  const [blob, setBlob] = useState('')

  const url = src ?? (pid && rel !== undefined ? api.previewUrl(pid, rel) : '')

  useEffect(() => {
    if (!url) return
    let alive = true
    let objUrl = ''

    void (async () => {
      try {
        // 图片和 PDF 也先自己 fetch，不把后端地址直接甩给 img/iframe。
        //
        // 为的是失败时能说人话：iframe 拿到 503 会在弹层里显示浏览器自己的报错
        // 页（或者干脆一片白），img 显示个碎图标 —— 都说不出「共享盘现在连不上」。
        // 而盘断在这套环境里是常事：部署机走无线，换个网段就没了。
        //
        // 取到之后转成 blob: 地址再挂上去，而不是让 iframe 拿原地址再请求一遍 ——
        // 那样一份 PDF 要过两遍网，盘慢的时候等两倍的时间。
        const res = await fetch(url)
        if (!res.ok) {
          // 后端的报错是 {detail: "..."}，那句话本来就是写给人看的
          let msg = `读不到这个文件（HTTP ${res.status}）`
          try {
            const j = await res.json() as { detail?: string }
            if (j.detail) msg = j.detail
          } catch { /* 不是 JSON 就用上面那句 */ }
          throw new Error(msg)
        }

        if (kind === 'text') {
          const t = await res.text()
          if (alive) setText(t)
          return
        }
        const b = await res.blob()
        if (!alive) return
        objUrl = URL.createObjectURL(b)
        setBlob(objUrl)
      } catch (e) {
        if (alive) setErr(e instanceof Error ? e.message : String(e))
      }
    })()

    return () => {
      // 关掉时撤销：blob 不撤会一直占着内存，几十兆的效果图点几次就上去了
      alive = false
      if (objUrl) URL.revokeObjectURL(objUrl)
    }
  }, [url, kind])

  const copyPath = () => {
    if (path) {
      void navigator.clipboard.writeText(path)
      onErr(new Error(`已复制路径：\n${path}`))
      return
    }
    if (!pid || rel === undefined) return
    void api.uncPath(pid, rel).then((r) => {
      void navigator.clipboard.writeText(r.path)
      onErr(new Error(`已复制路径：\n${r.path}`))
    }).catch(onErr)
  }

  return (
    <Modal
      title={name}
      huge
      onClose={onClose}
      footer={
        <>
          <button className="bt ghost" onClick={copyPath}>复制路径</button>
          <button className="bt" onClick={onClose}>关闭</button>
        </>
      }
    >
      {err ? <div className="banner err" style={{ marginTop: 0 }}>{err}</div> : null}

      {/* 还在取的时候摆个转圈。共享盘走无线，一份 150K 的 PDF 也要一两秒，
          什么都不放的话弹层是空的，看着像坏了。 */}
      {!err && kind !== 'none' && kind !== 'text' && !blob ? (
        <div style={{
          display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 9,
          height: '30vh', color: 'var(--tx2)', fontSize: 13,
        }}>
          <span className="spin" />正在从共享盘读取
        </div>
      ) : null}

      {kind === 'image' && blob ? (
        <img
          src={blob}
          alt={name}
          style={{ maxWidth: '100%', borderRadius: 10, display: 'block', margin: '0 auto' }}
        />
      ) : kind === 'pdf' && blob ? (
        <iframe
          title={name}
          src={blob}
          style={{ width: '100%', height: '72vh', border: '1px solid var(--line)', borderRadius: 10 }}
        />
      ) : kind === 'text' && !err ? (
        <pre style={{
          whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontSize: 12.5, lineHeight: 1.7,
          background: '#F7F9FC', border: '1px solid var(--line)', borderRadius: 10,
          padding: 14, maxHeight: '70vh', overflow: 'auto',
          fontFamily: 'ui-monospace, SFMono-Regular, Consolas, monospace',
        }}>
          {text}
        </pre>
      ) : kind === 'none' ? (
        <div className="hint" style={{ marginTop: 0 }}>
          这个类型没法在网页里看，用上面的「复制路径」到资源管理器里打开。
        </div>
      ) : null}
    </Modal>
  )
}
