/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  request_no?: string | null
  outcome?: string | null
  roster?: ActiveDevice[]
  replayed?: boolean
}

export type ActiveDevice = {
  id: number
  设备编号: string
  佩戴对象: string
  status: string
}

export type JournalRecord = {
  request_no: string
  module: string
  entry_id: number
  action: string
  outcome: string
  message: string
  entry: EntryRow | null
  roster: ActiveDevice[]
  created_at: string | null
}

export type TraceResult = JournalRecord & {
  found: boolean
}

export type PrepMaterial = {
  name: string
  provided: boolean
}

export type PrepOrder = {
  id: number
  device_id: number
  device_code: string
  title: string
  materials: PrepMaterial[]
  status: string
  created_at: string
  updated_at: string
}

export type RecyclingCheck = {
  id: number
  request_no: string
  device_id: number
  device_code: string
  species: string
  status: string
  evidence: string | null
  created_at: string
  completed_at: string | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
