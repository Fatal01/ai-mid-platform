/** 「谁在操作」。没有登录系统（需求明确不做），所以就在浏览器里记个名字，
 *  用来填变更记录的操作人。填不填都不影响功能。 */

const KEY = 'midplat.who'

export function getWho(): string {
  try {
    return localStorage.getItem(KEY) || ''
  } catch {
    return ''
  }
}

export function setWho(name: string): void {
  try {
    localStorage.setItem(KEY, name.trim())
  } catch {
    /* 忽略 */
  }
}
