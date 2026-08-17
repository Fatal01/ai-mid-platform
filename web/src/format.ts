/** 显示用的格式化。金额一律「万」，因为盘上的项目从几万到几百万，
 *  写成 1,860,000 反而要数零。 */

export function wan(n: number): string {
  if (!n) return '0'
  const w = n / 10000
  if (Math.abs(w) >= 100) return w.toFixed(0)
  if (Math.abs(w) >= 10) return w.toFixed(1).replace(/\.0$/, '')
  // 末尾的零一次剥干净：/0$/ 只剥一个，8.00 会停在「8.0」。
  return w.toFixed(2).replace(/\.?0+$/, '')
}

export function money(n: number): string {
  return n.toLocaleString('zh-CN', { maximumFractionDigits: 0 })
}

/** 20260805 → 2026-08-05 */
export function dashDate(s: string): string {
  if (!/^\d{8}$/.test(s)) return s || ''
  return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6)}`
}

/** 20260805 → 08/05 */
export function shortDate(s: string): string {
  if (!/^\d{8}$/.test(s)) return s || ''
  return `${s.slice(4, 6)}/${s.slice(6)}`
}

/** 2026-08-05 → 20260805 */
export function plainDate(s: string): string {
  return (s || '').replace(/-/g, '').trim()
}

export function today(): string {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}`
}

/** ISO 时间 → 「3 天前」这种。给「最近动态」用。 */
export function ago(iso: string): string {
  if (!iso) return '还没有动态'
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return ''
  const mins = Math.floor((Date.now() - t) / 60000)
  if (mins < 1) return '刚刚'
  if (mins < 60) return `${mins} 分钟前`
  const hrs = Math.floor(mins / 60)
  if (hrs < 24) return `${hrs} 小时前`
  const days = Math.floor(hrs / 24)
  if (days < 30) return `${days} 天前`
  const mos = Math.floor(days / 30)
  if (mos < 12) return `${mos} 个月前`
  return `${Math.floor(mos / 12)} 年前`
}

export function stamp(iso: string): string {
  if (!iso) return ''
  return iso.replace('T', ' ').slice(0, 16)
}

/** ISO 时间 → 「22:15」。只要那个点。 */
export function hhmm(iso: string): string {
  if (!iso) return ''
  return iso.slice(11, 16)
}

/** 定时任务里的星期。1 = 周一，7 = 周日 —— 跟库里存的一致（ISO 那套），
 *  不是 Date.getDay() 的 0 = 周日。 */
export const WEEK = ['一', '二', '三', '四', '五', '六', '日']

/** 2026-08-14 → 5（周五）。周日算 7，对上定时任务里的星期编号。 */
export function isoWeekday(iso: string): number {
  const d = new Date(`${iso}T00:00:00`)
  if (Number.isNaN(d.getTime())) return 0
  return d.getDay() === 0 ? 7 : d.getDay()
}

/** [1,2,3,4,5] → 「周一至周五」。连续的段合起来说，别列成「周一、周二、周三…」。
 *
 *  设置页的任务列表和首页的汇报那块都要说这句话，放在这儿共用 —— 各写一份的话
 *  同一条任务在两个地方能显示成不一样的说法。 */
export function daysText(days: number[]): string {
  if (!days.length) return '每天'
  const s = [...days].sort((a, b) => a - b)
  if (s.length === 7) return '每天'
  if (s.join() === '1,2,3,4,5') return '工作日'
  if (s.join() === '6,7') return '周末'
  const runs: number[][] = []
  for (const d of s) {
    const last = runs.at(-1)
    if (last && d === last.at(-1)! + 1) last.push(d)
    else runs.push([d])
  }
  return runs
    .map((r) => (r.length >= 3 ? `周${WEEK[r[0] - 1]}至周${WEEK[r.at(-1)! - 1]}`
      : r.map((d) => `周${WEEK[d - 1]}`).join('、')))
    .join('、')
}

export function fileSize(n: number): string {
  if (n <= 0) return ''
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`
}

export const IMG_EXT = ['.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.svg']
export const TEXT_EXT = ['.md', '.txt', '.json', '.yaml', '.yml', '.csv', '.log', '.ini']

export type PreviewKind = 'image' | 'pdf' | 'text' | 'none'

export function previewKind(suffix: string): PreviewKind {
  const s = (suffix || '').toLowerCase()
  if (IMG_EXT.includes(s)) return 'image'
  if (s === '.pdf') return 'pdf'
  if (TEXT_EXT.includes(s)) return 'text'
  return 'none'
}

/** 文件图标。没引图标库，用文字标签，反倒比一堆相似的小图标好认。 */
export function fileTag(suffix: string): string {
  const s = (suffix || '').toLowerCase().replace('.', '')
  if (!s) return '文件'
  const map: Record<string, string> = {
    jpg: '图', jpeg: '图', png: '图', gif: '图', webp: '图', bmp: '图', svg: '图',
    pdf: 'PDF', doc: 'DOC', docx: 'DOC', xls: 'XLS', xlsx: 'XLS',
    ppt: 'PPT', pptx: 'PPT', dwg: 'CAD', dxf: 'CAD',
    mp4: '视频', mov: '视频', avi: '视频', mkv: '视频',
    zip: '压缩', rar: '压缩', '7z': '压缩',
    psd: 'PSD', ai: 'AI', cdr: 'CDR', max: 'MAX', skp: 'SKP',
  }
  return map[s] || s.slice(0, 4).toUpperCase()
}
