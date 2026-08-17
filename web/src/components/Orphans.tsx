import { useState } from 'react'

import { api } from '../api'
import type { Orphan } from '../types'
import { Field, Modal } from '../ui'

/** 盘上有目录但应用里没登记的，列在这儿让人一个个纳入。
 *  历史项目就是这么进来的 —— 不用手工重建一遍。 */
export default function Orphans({ list, onClose, onChanged, onErr }: {
  list: Orphan[]
  onClose: () => void
  onChanged: () => void
  onErr: (e: unknown) => void
}) {
  const [busy, setBusy] = useState('')
  const [picked, setPicked] = useState<Orphan | null>(null)
  const [client, setClient] = useState('')
  const [owner, setOwner] = useState('')

  const adopt = async () => {
    if (!picked) return
    setBusy(picked.path)
    try {
      await api.adopt(picked.path, client.trim(), owner.trim())
      setPicked(null)
      setClient('')
      setOwner('')
      onChanged()
    } catch (e) {
      onErr(e)
    } finally {
      setBusy('')
    }
  }

  const dismiss = async (o: Orphan) => {
    setBusy(o.path)
    try {
      await api.dismiss(o.path)
      onChanged()
    } catch (e) {
      onErr(e)
    } finally {
      setBusy('')
    }
  }

  if (picked) {
    return (
      <Modal
        title="纳入管理"
        sub={picked.dirName}
        onClose={() => setPicked(null)}
        footer={
          <>
            <button className="bt ghost" onClick={() => setPicked(null)}>返回</button>
            <button className="bt" onClick={() => void adopt()} disabled={busy !== ''}>
              {busy ? '处理中…' : '纳入'}
            </button>
          </>
        }
      >
        <div className="banner info" style={{ marginTop: 0, marginBottom: 14 }}>
          只往目录里写一个 project.json 作为身份标记，目录内容一个都不动。
        </div>
        <div className="row">
          <Field label="客户"><input type="text" value={client} autoFocus onChange={(e) => setClient(e.target.value)} /></Field>
          <Field label="负责人"><input type="text" value={owner} onChange={(e) => setOwner(e.target.value)} /></Field>
        </div>
        <div className="hint">编号、日期、项目名从目录名里解析，不用填。</div>
      </Modal>
    )
  }

  return (
    <Modal
      title="盘上还没登记的项目"
      sub={`共 ${list.length} 个。纳入后就出现在主表里。`}
      wide
      onClose={onClose}
      footer={<button className="bt ghost" onClick={onClose}>关闭</button>}
    >
      {list.length === 0 ? (
        <div className="empty"><b>都登记好了</b>盘上没有未纳入的项目目录。</div>
      ) : (
        <div style={{ display: 'grid', gap: 8 }}>
          {list.map((o) => (
            <div
              key={o.path}
              className="panel"
              style={{
                display: 'flex', alignItems: 'center', gap: 12, padding: '13px 13px 11px',
                borderRadius: 11,
              }}
            >
              <div style={{ minWidth: 0, flex: 1 }}>
                <div style={{
                  fontSize: 13.5, fontWeight: 500, overflow: 'hidden',
                  textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                }}>
                  {o.dirName}
                </div>
                <div style={{ fontSize: 12, color: 'var(--tx3)', marginTop: 2 }}>
                  {o.year}{o.archived ? ' · 在已完成目录里' : ''}
                </div>
              </div>
              <button className="bt sm ghost" disabled={busy !== ''} onClick={() => void dismiss(o)}>
                不管它
              </button>
              <button className="bt sm" disabled={busy !== ''} onClick={() => setPicked(o)}>
                纳入
              </button>
            </div>
          ))}
        </div>
      )}
    </Modal>
  )
}
