// 后端 app/api.py 里 _row_out / _meta 的对应物。camelCase 是接口边界的约定，
// Python 那边是 snake_case，两边都显式转，不靠自动改名。

export type Project = {
  id: string
  code: number
  year: number
  name: string
  client: string
  owner: string
  template: string
  stage: string
  status: string
  startDate: string
  planEndDate: string
  realEndDate: string
  contractAmount: number
  received: number
  paid: number
  unreceived: number
  deliveryDate: string
  deliveryName: string
  staleDays: number | null
  stale: boolean
  lastActive: string
  lastActiveSrc: string
  lastActivityKind: string
  latestNote: string
  archived: boolean
  pathState: 'ok' | 'missing' | 'conflict' | string
  currentPath: string
  entries: Entry[]
}

export type Entry = { label: string; path: string }

export type ScriptField = {
  key: string
  label: string
  type: 'text' | 'textarea' | 'date' | 'files' | 'select'
  required: boolean
  placeholder: string
  options: string[]
  accept: string
  multiple: boolean
  default: string
}

export type ScriptDef = {
  slug: string
  name: string
  description: string
  fields: ScriptField[]
  writesNote: boolean
  /** global = 不挂具体项目（每日汇报这种看全公司的）。 */
  scope: 'project' | 'global' | string
  /** true = 点了就关窗口，跑在后台，运行记录里能看到进度。 */
  background: boolean
}

/** 一条定时任务。时间是部署机本地时间 —— 服务跑在哪台机器上就按那台的钟。 */
export type Schedule = {
  id: number
  script: string
  scriptName: string
  scriptMissing: boolean
  projectId: string
  projectName: string
  atTime: string
  days: number[]
  inputs: Record<string, unknown>
  enabled: boolean
  lastFire: string
  lastRunId: number | null
  lastState: '' | 'ok' | 'error' | string
  lastMsg: string
  nextFire: string
  createdAt: string
}

export type Meta = {
  stages: string[]
  statuses: string[]
  payTypes: string[]
  payDirections: string[]
  today: string
  shareOk: boolean
  projectRoot: string
  staleWarnDays: number
  scanIntervalSec: number
  templates: { name: string; entries: Entry[] }[]
  scripts: ScriptDef[]
}

export type Orphan = { path: string; year: number; dirName: string; archived: boolean }

export type ScanInfo = {
  at: string
  ok: boolean
  message: string
  scanned: number
  durationMs: number
}

/** 首页时间线上的一条：谁在哪个项目上干了什么。 */
export type FeedItem = {
  at: string
  projectId: string
  projectName: string
  code: number
  kind: string
  text: string
  who: string
  /** 改动的是哪个字段（stage / contract_amount…）。动作类的是空串。 */
  field: string
}

/** 首页「今天」那块里的一行：一个项目今天的汇总。 */
export type TodayProject = {
  projectId: string
  name: string
  code: number
  /** 今天最后一次动静的时间 */
  lastAt: string
  /** 今天这个项目一共几条 */
  total: number
  /** 按类型计数，多的在前（施工日报 ×9） */
  kinds: { kind: string; n: number }[]
  /** 今天进到了哪个阶段。没进阶段就是空串。 */
  stageTo: string
  /** 最新那条的文案 */
  head: string
  who: string
}

/** 首页那块里跟「今日汇报」有关的一条定时任务。 */
export type TodaySchedule = {
  id: number
  atTime: string
  days: number[]
  enabled: boolean
  /** 今天这个点已经触发过了 */
  firedToday: boolean
  lastState: '' | 'ok' | 'error' | string
}

/** 今日汇报的状态。首页按它决定摆什么按钮。 */
export type TodaySummary = {
  /** 能出汇报的全局脚本（一般就 daily-summary 一个）。空 = scripts/ 下没有 */
  scripts: string[]
  /** 今天已经有一份成功生成的汇报 */
  has: boolean
  /** 生成那份汇报的运行记录 id，查看时按它取产物 */
  runId: number
  /** 产物文件名 */
  name: string
  /** 产物在盘上的完整路径，给「复制路径」用 */
  path: string
  /** 生成时间 */
  at: string
  /** 那次运行的简述 */
  text: string
  /** 正在后台跑的那次的 id。非 0 = 按钮要显示「正在生成」 */
  runningId: number
  schedules: TodaySchedule[]
}

export type Today = {
  /** YYYY-MM-DD，服务端算的，别用浏览器本地日期 —— 两边跨零点会不一致 */
  date: string
  count: number
  projects: TodayProject[]
  moneyIn: number
  moneyOut: number
  /** 今天没动静时，上一次有动静是什么时候 */
  lastAt: string
  summary: TodaySummary
}

/** 定时任务健康度。都是「这次服务起来之后」的进程内状态。 */
export type SchedHealth = {
  alive: boolean
  startedAt: string
  uptimeSec: number
  lastTick: string
  total: number
  enabled: number
  failed: Schedule[]
  pending: Schedule[]
  firedToday: number
}

export type State = {
  projects: Project[]
  feed: FeedItem[]
  today: Today
  orphans: Orphan[]
  lastScan: ScanInfo | null
  meta: Meta
  sched: SchedHealth
}

export type FileItem = {
  name: string
  isDir: boolean
  size: number
  mtime: string
  suffix: string
}

export type Payment = {
  id: number
  date: string
  amount: number
  direction: string
  payType: string
  note: string
}

export type ChangeLog = {
  at: string
  field: string
  fromVal: string
  toVal: string
  who: string
}

/** 一条动态。openRel 有值说明 ref 那个文件能直接点开看（相对项目目录）。 */
export type Activity = { at: string; kind: string; ref: string; openRel: string }

export type Run = {
  id: number
  script: string
  scriptName: string
  state: 'running' | 'ok' | 'error'
  summary: string
  outputs: string[]
  /** 产物在项目目录下的相对路径，用来直接点开看。算不出来是空串。 */
  openRel: string
  error: string
  startedAt: string
  endedAt: string
}

/** 跑一次脚本的返回。
 *
 *  state=running 是后台脚本（manifest 里 background: true）刚丢进去的那一刻 ——
 *  这时候 summary 和 outputs 都还是空的，要拿 runId 去轮询 /api/runs/{id}。 */
export type RunResult = {
  runId: number
  state: 'running' | 'ok' | 'error'
  summary: string
  outputs: string[]
  log: string
}

/** 轮询 /api/runs/{id} 拿到的一次运行。 */
export type RunDetail = {
  id: number
  script: string
  scriptName: string
  projectId: string
  state: 'running' | 'ok' | 'error'
  summary: string
  outputs: string[]
  openRel: string
  log: string
  error: string
  startedAt: string
  endedAt: string
}

export type Detail = {
  project: Project
  entries: Entry[]
  stages: string[]
  statuses: string[]
  payTypes: string[]
  payDirections: string[]
  today: string
  sub: string
  error: string
  listing: FileItem[]
  paid: number
  payments: Payment[]
  logs: ChangeLog[]
  activities: Activity[]
  scripts: ScriptDef[]
  runs: Run[]
}

export type TemplateSettings = {
  name: string
  source: string
  dirs: string[]
  markerDir: string
  entries: Entry[]
  deliveryDir: string
  dailyReportDir: string
  meetingMinutesDir: string
  usedBy: number
}

export type Settings = {
  projectRoot: string
  archiveDirFormat: string
  ignoreTopDirs: string[]
  scanIntervalSec: number
  staleWarnDays: number
  orphanMinYear: number
  codeWidth: number
  dbPath: string
  shareOk: boolean
  templates: TemplateSettings[]
  schedules: Schedule[]
  scripts: {
    slug: string
    name: string
    description: string
    dir: string
    fields: number
    outputDirKey: string
    writesNote: boolean
    scope: string
    fieldDefs: ScriptField[]
  }[]
}

/** 移除项目的结果。counts 是被清掉的记录条数，用来告诉人到底撤掉了多少东西。 */
export type RemoveResult = {
  removed: boolean
  name: string
  path: string
  counts: { payment: number; script_run: number; stage_log: number; activity: number }
}
