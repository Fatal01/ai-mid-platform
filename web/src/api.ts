import type {
  Detail, Project, RemoveResult, RunDetail, RunResult, Schedule, ScriptDef, Settings, State,
  TemplateSettings,
} from './types'

/** 后端返回的 detail 就是人话，直接抛出去让界面显示。 */
export class ApiError extends Error {}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, init)
  } catch {
    // 局域网服务，最常见就是服务没起来或者机器休眠了
    throw new ApiError('连不上服务。确认部署机上的服务还在跑。')
  }
  const text = await res.text()
  let data: unknown = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    throw new ApiError(`服务返回了非 JSON 内容（HTTP ${res.status}）`)
  }
  if (!res.ok) {
    const d = (data as { detail?: unknown })?.detail
    if (typeof d === 'string') throw new ApiError(d)
    if (Array.isArray(d)) {
      // FastAPI 的字段校验错误
      const first = d[0] as { loc?: unknown[]; msg?: string } | undefined
      const where = first?.loc?.slice(1).join('.') || ''
      throw new ApiError(`${where ? where + '：' : ''}${first?.msg || '请求不合法'}`)
    }
    throw new ApiError(`请求失败（HTTP ${res.status}）`)
  }
  return data as T
}

const json = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

const q = encodeURIComponent

export const api = {
  state: (keyword = '', archived = false) =>
    req<State>(`/api/state?q=${q(keyword)}&archived=${archived ? 1 : 0}`),

  detail: (id: string, sub = '') =>
    req<Detail>(`/api/projects/${id}?sub=${q(sub)}`),

  create: (body: {
    name: string; client?: string; owner?: string; startDate?: string
    planEndDate?: string; contractAmount?: number; template?: string
  }) => req<{ id: string }>('/api/projects', json(body)),

  setField: (id: string, field: string, value: string, who = '') =>
    req<Project>(`/api/projects/${id}/field`, json({ field, value, who })),

  archive: (id: string, who = '') =>
    req<Project>(`/api/projects/${id}/archive?who=${q(who)}`, { method: 'POST' }),

  unarchive: (id: string, who = '') =>
    req<Project>(`/api/projects/${id}/unarchive?who=${q(who)}`, { method: 'POST' }),

  /** 只撤掉应用里的索引，盘上文件不动。confirmName 要跟项目名一致才会执行。 */
  remove: (id: string, confirmName: string) =>
    req<RemoveResult>(`/api/projects/${id}/remove`, json({ confirmName })),

  uncPath: (id: string, rel = '') =>
    req<{ path: string }>(`/api/projects/${id}/uncpath?rel=${q(rel)}`),

  /** 把文件写到项目目录下 sub 那一层。拖进「文件」标签页时用。
   *  重名不覆盖，后端会改成「xxx 2.pdf」，返回的是最终落地的名字。 */
  upload: (id: string, sub: string, files: File[]) => {
    const fd = new FormData()
    fd.append('sub', sub)
    for (const f of files) fd.append('files', f, f.name)
    return req<{ saved: string[]; count: number }>(
      `/api/projects/${id}/upload`, { method: 'POST', body: fd })
  },

  addPayment: (id: string, body: {
    date: string; amount: number; direction: string; payType?: string; note?: string
  }) => req<Project>(`/api/projects/${id}/payments`, json(body)),

  delPayment: (id: string, paymentId: number) =>
    req<Project>(`/api/projects/${id}/payments/${paymentId}`, { method: 'DELETE' }),

  scripts: () => req<{ scripts: ScriptDef[] }>('/api/scripts'),

  reloadScripts: () => req<{ scripts: ScriptDef[] }>('/api/scripts/reload', { method: 'POST' }),

  /** 跑脚本。文件名加 "字段名::" 前缀，后端照这个分派到对应字段。 */
  run: (id: string, slug: string, inputs: Record<string, unknown>,
        files: { key: string; file: File }[]) => {
    const fd = new FormData()
    fd.append('payload', JSON.stringify(inputs))
    for (const { key, file } of files) fd.append('files', file, `${key}::${file.name}`)
    return req<RunResult>(`/api/projects/${id}/run/${slug}`, { method: 'POST', body: fd })
  },

  /** 查一次运行的状态。后台脚本靠这个轮询，跑完了拿 openRel 去点开产物。 */
  runDetail: (runId: number) => req<RunDetail>(`/api/runs/${runId}`),

  /** 看一次运行的产物。给每日汇报用 —— 它是全局脚本，产物不在任何项目目录里，
   *  项目那条预览路由拼不出路径来。 */
  runOutputUrl: (runId: number, i = 0) => `/api/runs/${runId}/output?i=${i}`,

  settings: () => req<Settings>('/api/settings'),

  saveSettings: (body: {
    scanIntervalSec?: number; staleWarnDays?: number; orphanMinYear?: number
  }) => req<Settings>('/api/settings', json(body)),

  saveTemplate: (name: string, body: Omit<TemplateSettings, 'source' | 'usedBy'>) =>
    req<Settings>(`/api/settings/templates/${q(name)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),

  reloadSettings: () => req<Settings>('/api/settings/reload', { method: 'POST' }),

  /** 跑不挂项目的脚本（scope: global，比如每日汇报）。 */
  runGlobal: (slug: string, inputs: Record<string, unknown>) => {
    const fd = new FormData()
    fd.append('payload', JSON.stringify(inputs))
    return req<RunResult>(`/api/run/${slug}`, { method: 'POST', body: fd })
  },

  schedules: () => req<{ schedules: Schedule[] }>('/api/schedules'),

  addSchedule: (body: {
    script: string; atTime: string; days: number[]
    projectId?: string; inputs?: Record<string, unknown>; enabled?: boolean
  }) => req<{ id: number; schedules: Schedule[] }>('/api/schedules', json(body)),

  patchSchedule: (id: number, body: {
    atTime?: string; days?: number[]; inputs?: Record<string, unknown>; enabled?: boolean
  }) => req<{ schedules: Schedule[] }>(`/api/schedules/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }),

  delSchedule: (id: number) =>
    req<{ schedules: Schedule[] }>(`/api/schedules/${id}`, { method: 'DELETE' }),

  /** 立刻试跑一次。同步等结果，成不成当场就知道。 */
  runSchedule: (id: number) =>
    req<{ ok: boolean; runId?: number; summary?: string; schedules: Schedule[] }>(
      `/api/schedules/${id}/run`, { method: 'POST' }),

  scan: () => req<Record<string, unknown>>('/api/scan', { method: 'POST' }),

  adopt: (path: string, client = '', owner = '') =>
    req<{ id: string }>('/api/orphans/adopt', json({ path, client, owner })),

  dismiss: (path: string) => req<{ ok: number }>('/api/orphans/dismiss', json({ path })),

  previewUrl: (id: string, rel: string) => `/api/projects/${id}/preview?rel=${q(rel)}`,
}
