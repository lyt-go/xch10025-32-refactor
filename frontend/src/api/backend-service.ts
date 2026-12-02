import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EntryRow,
  JournalRecord,
  OverviewResult,
  PageResult,
  PrepOrder,
  RecyclingCheck,
  TraceResult,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  requestNo?: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, request_no: requestNo ?? null }),
  })
  return await response.json()
}

// ── 动作工作台：请求回查、回收核查、准备单 ──

export async function traceRequest(requestNo: string): Promise<TraceResult> {
  const response = await request(`/api/workbench/requests/${encodeURIComponent(requestNo)}`)
  if (!response.ok) throw new Error('请求回查失败')
  return await response.json()
}

export async function listRequests(moduleKey: string, entryId: number): Promise<JournalRecord[]> {
  const response = await request(`/api/workbench/requests/${moduleKey}/${entryId}`)
  if (!response.ok) throw new Error('请求历史读取失败')
  const result = await response.json()
  return result.items ?? []
}

export async function claimRecyclingCheck(
  requestNo: string,
  deviceId: number,
): Promise<{ ok: boolean; message: string; check?: RecyclingCheck; device_status?: string; recycling_evidence?: unknown }> {
  const response = await request('/api/workbench/recycling/claim', {
    method: 'POST',
    body: JSON.stringify({ request_no: requestNo, device_id: deviceId }),
  })
  return await response.json()
}

export async function completeRecyclingCheck(
  checkId: number,
  evidence?: string,
): Promise<{ ok: boolean; message: string; check?: RecyclingCheck }> {
  const response = await request(`/api/workbench/recycling/${checkId}/complete`, {
    method: 'POST',
    body: JSON.stringify({ evidence: evidence ?? null }),
  })
  return await response.json()
}

export async function lookupPrepMaterials(
  deviceId: number,
): Promise<{ ok: boolean; message?: string; items: PrepOrder[]; device_status?: string }> {
  const response = await request(`/api/workbench/prep/${deviceId}`)
  if (!response.ok) throw new Error('准备单资料读取失败')
  return await response.json()
}

export async function createPrepOrder(
  deviceId: number,
  title: string,
  materials: { name: string; provided: boolean }[],
): Promise<{ ok: boolean; message: string; prep?: PrepOrder }> {
  const response = await request(`/api/workbench/prep/${deviceId}`, {
    method: 'POST',
    body: JSON.stringify({ title, materials }),
  })
  return await response.json()
}

export async function updatePrepOrder(
  prepId: number,
  action: string,
  materials: { name: string; provided: boolean }[] = [],
): Promise<{ ok: boolean; message: string; prep?: PrepOrder }> {
  const response = await request(`/api/workbench/prep/order/${prepId}`, {
    method: 'POST',
    body: JSON.stringify({ action, materials }),
  })
  return await response.json()
}

export async function closePrepOrder(
  prepId: number,
): Promise<{ ok: boolean; message: string; prep?: PrepOrder }> {
  const response = await request(`/api/workbench/prep/order/${prepId}/close`, {
    method: 'POST',
  })
  return await response.json()
}

export async function listRecyclingChecks(): Promise<RecyclingCheck[]> {
  const response = await request('/api/workbench/recycling')
  if (!response.ok) throw new Error('回收核查读取失败')
  const result = await response.json()
  return result.items ?? []
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
