import { useRef, useState } from 'react'

import { api } from '../api'
import { fileSize, fileTag, previewKind, stamp } from '../format'
import type { FileItem } from '../types'
import FilePreview from './FilePreview'

/** 文件区：逐级浏览，图片/PDF/文本页内预览，其余给路径让人自己去盘上开。
 *
 *  往这里拖文件会写到当前浏览的那个目录里 —— 应用里只有这一处往盘上写普通文件，
 *  而且位置由面包屑说清楚了：看着哪一层就落在哪一层。只写不删不覆盖，重名并排放。
 *  整页的拖拽是故意不接的（见 ProjectPage）：以前往页面任意位置拖会弹会议纪要，
 *  猜错了人得先看懂自己进了哪个脚本。 */
export default function FileBrowser({
  pid, sub, listing, error, onNavigate, onErr, onOk, onUploaded,
}: {
  pid: string
  sub: string
  listing: FileItem[]
  error: string
  onNavigate: (sub: string) => void
  onErr: (e: unknown) => void
  onOk: (text: string) => void
  onUploaded: () => void
}) {
  const [preview, setPreview] = useState<{ rel: string; name: string } | null>(null)
  const [dragging, setDragging] = useState(false)
  const [busy, setBusy] = useState(0)
  // dragenter/dragleave 在子元素之间移动时会成对触发，只看 leave 会闪。
  // 记个深度，回到 0 才是真的离开了这块区域。
  const depth = useRef(0)

  const parts = sub ? sub.split('/').filter(Boolean) : []
  const here = parts.length ? parts[parts.length - 1] : '项目根目录'

  const onDrop = async (e: React.DragEvent) => {
    e.preventDefault()
    depth.current = 0
    setDragging(false)
    if (busy) return

    // 拖进来的可能是目录。dataTransfer.files 里目录看着像个 0 字节的文件，
    // 直接传上去会写出一个空文件，人以为整个目录都传上去了。所以挑出来单独说。
    const items = Array.from(e.dataTransfer.items || [])
    const dirs = items
      .map((it) => (it.kind === 'file' ? it.webkitGetAsEntry?.() : null))
      .filter((en) => en?.isDirectory)
      .map((en) => en!.name)
    const files = Array.from(e.dataTransfer.files).filter((f) => !dirs.includes(f.name))

    if (dirs.length) {
      onErr(new Error(
        `整个目录拖不上来（${dirs.join('、')}）。目录请在资源管理器里直接复制过去，` +
        '「复制此目录路径」按钮能拿到路径。'))
    }
    if (!files.length) return

    setBusy(files.length)
    try {
      const { saved } = await api.upload(pid, sub, files)
      // 报的是最终落地的名字，不是拖进来时的名字 —— 重名后端会改成「xxx 2.pdf」，
      // 照原名回话人会以为覆盖了旧的那份。
      onOk(saved.length === 1
        ? `已放到「${here}」：${saved[0]}`
        : `已放 ${saved.length} 个文件到「${here}」：${saved.join('、')}`)
      onUploaded()
    } catch (err) {
      onErr(err)
    } finally {
      setBusy(0)
    }
  }

  const open = async (f: FileItem) => {
    const rel = sub ? `${sub}/${f.name}` : f.name
    if (f.isDir) { onNavigate(rel); return }

    // 看不了的类型不开空窗口，直接把路径塞进剪贴板 —— 少一次点击
    if (previewKind(f.suffix) === 'none') {
      try {
        const { path } = await api.uncPath(pid, rel)
        await navigator.clipboard.writeText(path)
        onErr(new Error(`这个类型没法在网页里看。已复制路径，粘到资源管理器地址栏打开：\n${path}`))
      } catch (e) {
        onErr(e)
      }
      return
    }
    setPreview({ rel, name: f.name })
  }

  const copyDirPath = async () => {
    try {
      const { path } = await api.uncPath(pid, sub)
      await navigator.clipboard.writeText(path)
      onOk(`已复制当前目录路径：\n${path}`)
    } catch (e) {
      onErr(e)
    }
  }

  return (
    <div
      // 拖拽只在这一块生效，落点就是面包屑上显示的那一层。
      // dragOver 必须 preventDefault，否则浏览器会把文件当导航处理，
      // 页面直接跳走变成本地文件预览，页面上的状态全丢。
      onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = 'copy' }}
      onDragEnter={(e) => {
        if (!Array.from(e.dataTransfer.types).includes('Files')) return
        depth.current += 1
        setDragging(true)
      }}
      onDragLeave={() => { depth.current = Math.max(0, depth.current - 1); if (!depth.current) setDragging(false) }}
      onDrop={(e) => void onDrop(e)}
      style={{ position: 'relative' }}
    >
      <div style={{
        display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap',
        fontSize: 12.5, marginBottom: 12, color: 'var(--tx2)',
      }}>
        <button className="linkbt" onClick={() => onNavigate('')}>项目根目录</button>
        {parts.map((seg, i) => (
          <span key={i} style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <span style={{ color: 'var(--tx3)' }}>/</span>
            {i === parts.length - 1
              ? <span style={{ color: 'var(--tx)' }}>{seg}</span>
              : <button className="linkbt" onClick={() => onNavigate(parts.slice(0, i + 1).join('/'))}>{seg}</button>}
          </span>
        ))}
        <span style={{ flex: 1 }} />
        <button className="linkbt mut" onClick={() => void copyDirPath()}>复制此目录路径</button>
      </div>

      {error ? <div className="banner err" style={{ marginTop: 0, marginBottom: 12 }}>{error}</div> : null}

      {/* 拖进来时盖一层，把落点写清楚。落点是面包屑最后那一层，不是「这个项目」——
          人可能在三层深的目录里，拖之前得知道东西要去哪儿。
          pointerEvents: none 是必须的：这层挡住底下的话 drop 事件落在它身上，
          depth 计数就永远回不到 0。 */}
      {dragging && !error ? (
        <div style={{
          position: 'absolute', inset: -6, zIndex: 5, borderRadius: 12,
          background: 'rgba(37,99,235,.05)', border: '2px dashed var(--ac)',
          display: 'grid', placeItems: 'center', pointerEvents: 'none',
        }}>
          <div style={{
            background: '#fff', borderRadius: 12, padding: '13px 20px', boxShadow: 'var(--shm)',
            fontSize: 14, fontWeight: 500, color: 'var(--actx)', textAlign: 'center',
          }}>
            松手就放到「{here}」里
            <div style={{ fontSize: 12, fontWeight: 400, color: 'var(--tx3)', marginTop: 4 }}>
              直接写到共享盘上，重名不会覆盖
            </div>
          </div>
        </div>
      ) : null}

      {/* 不用 Spinner：那个上下留 70px，塞在列表上面会把整块顶开。
          几十兆走无线要等几秒，这几秒得有东西转着，不然人会再拖一次。 */}
      {busy ? (
        <div style={{
          display: 'flex', alignItems: 'center', gap: 9, marginBottom: 12,
          padding: '10px 14px', borderRadius: 10, background: 'var(--soft)',
          color: 'var(--actx)', fontSize: 13,
        }}>
          <span className="spin" aria-hidden="true" />
          正在把 {busy} 个文件写到盘上，别关页面
        </div>
      ) : null}

      {listing.length === 0 && !error ? (
        <div className="empty" style={{ padding: '46px 20px' }}>
          <b>这个目录是空的</b>把文件拖到这儿就行，也可以在资源管理器里直接往里放。
        </div>
      ) : (
        <div className="list">
          {sub ? (
            <button
              onClick={() => onNavigate(parts.slice(0, -1).join('/'))}
              style={rowStyle(true, true)}
            >
              <span style={tagStyle}>↑</span>
              <span style={{ color: 'var(--tx2)' }}>返回上一层</span>
            </button>
          ) : null}
          {listing.map((f, i) => (
            <button key={f.name} onClick={() => void open(f)} style={rowStyle(false, !sub && i === 0)}>
              <span style={{ ...tagStyle, ...(f.isDir ? { background: 'var(--soft)', color: 'var(--actx)' } : {}) }}>
                {f.isDir ? '夹' : fileTag(f.suffix)}
              </span>
              <span style={{
                flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis',
                whiteSpace: 'nowrap', fontWeight: f.isDir ? 500 : 400,
              }}>
                {f.name}
              </span>
              <span style={{ fontSize: 12, color: 'var(--tx3)', flex: 'none' }}>
                {f.isDir ? '' : fileSize(f.size)}
              </span>
              <span style={{ fontSize: 12, color: 'var(--tx3)', flex: 'none', width: 106, textAlign: 'right' }}>
                {stamp(f.mtime)}
              </span>
            </button>
          ))}
        </div>
      )}

      {preview ? (
        <FilePreview
          pid={pid}
          rel={preview.rel}
          name={preview.name}
          onClose={() => setPreview(null)}
          onErr={onErr}
        />
      ) : null}
    </div>
  )
}

const rowStyle = (muted: boolean, first = false): React.CSSProperties => ({
  display: 'flex', alignItems: 'center', gap: 11, width: '100%', textAlign: 'left',
  padding: '10px 14px', border: 0, background: muted ? '#FCFDFE' : '#fff',
  borderTop: first ? 0 : '1px solid var(--line)',
  cursor: 'pointer', font: 'inherit', fontSize: 13.5, color: 'inherit',
})

const tagStyle: React.CSSProperties = {
  flex: 'none', width: 34, height: 22, borderRadius: 6, background: '#F1F3F7',
  color: 'var(--tx2)', fontSize: 10.5, fontWeight: 600, display: 'grid', placeItems: 'center',
}
