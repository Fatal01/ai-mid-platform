import { useState } from 'react'

import { Toast } from './ui'

/** 页面级的提示队列。一次只显示最新那条，够用了。 */
export function useToast() {
  const [msg, setMsg] = useState<{ text: string; kind: 'ok' | 'err' } | null>(null)
  return {
    node: msg ? <Toast text={msg.text} kind={msg.kind} onDone={() => setMsg(null)} /> : null,
    ok: (text: string) => setMsg({ text, kind: 'ok' }),
    err: (e: unknown) => setMsg({
      text: e instanceof Error ? e.message : String(e),
      kind: 'err',
    }),
  }
}
