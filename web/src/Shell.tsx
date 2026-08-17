import { useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'

import { Field, Modal } from './ui'
import { getWho, setWho } from './who'

export default function Shell() {
  const { pathname } = useLocation()
  const [askWho, setAskWho] = useState(false)
  const [who, setLocalWho] = useState(getWho())

  return (
    <>
      <div className="top">
        <div className="wrap">
          <Link className="brand" to="/">
            <span className="logo">中</span>项目中台
          </Link>
          <Link className={`navlink${pathname === '/' ? ' on' : ''}`} to="/">项目</Link>
          <Link className={`navlink${pathname === '/settings' ? ' on' : ''}`} to="/settings">设置</Link>
          <span className="spacer" />
          <button className="linkbt mut" onClick={() => setAskWho(true)}>
            {who ? `操作人：${who}` : '设置操作人'}
          </button>
        </div>
      </div>

      <Outlet />

      {askWho ? (
        <Modal
          title="操作人"
          sub="填了之后，改字段、登记款项会记下是谁做的。只存在这台浏览器里。"
          onClose={() => setAskWho(false)}
          footer={
            <>
              <button className="bt ghost" onClick={() => setAskWho(false)}>关闭</button>
              <button className="bt" onClick={() => { setWho(who); setAskWho(false) }}>保存</button>
            </>
          }
        >
          <Field label="你的名字">
            <input
              type="text"
              value={who}
              autoFocus
              placeholder="比如 小王"
              onChange={(e) => setLocalWho(e.target.value)}
            />
          </Field>
        </Modal>
      ) : null}
    </>
  )
}
