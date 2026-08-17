/** 「最近查看」存在浏览器本地 —— 每个人一份，互不干扰。
 *  这是需求里定的：不入库、不共享，谁的机器上就是谁点过的。 */

const KEY = 'midplat.recent'
const MAX = 6

export function readRecent(): string[] {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return []
    const arr = JSON.parse(raw)
    return Array.isArray(arr) ? arr.filter((x): x is string => typeof x === 'string') : []
  } catch {
    // localStorage 被禁或者内容坏了，当成没有记录，不影响主流程
    return []
  }
}

export function pushRecent(id: string): string[] {
  const next = [id, ...readRecent().filter((x) => x !== id)].slice(0, MAX)
  try {
    localStorage.setItem(KEY, JSON.stringify(next))
  } catch {
    // 存不进去就算了，功能降级为「没有最近查看」
  }
  return next
}

export function clearRecent(): void {
  try {
    localStorage.removeItem(KEY)
  } catch {
    /* 忽略 */
  }
}
