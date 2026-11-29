import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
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
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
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

export type PhTrialResult = {
  ok: boolean
  message: string
  河段: string
  判定时刻: string
  采用的规则: {
    规则ID: number
    规则版号: string
    下限: number
    上限: number
    生效起始: string | null
    生效截止: string | null
  }
  判定结论: string
  是否超标: boolean
  回执: Record<string, string | number | boolean | null>
  核验: Record<string, unknown>
}

export type PhReceiptRecord = {
  回执编号: string
  河段: string
  下限: number
  上限: number
  实测数值: number
  判定时刻: string
  规则版号: string
  判定结论: string
  是否超标: boolean
  检测记录: number | null
  生成人: string
  生成时刻: string
}

export async function trialPh(
  qualityId: number,
  at?: string,
  operator?: string,
): Promise<PhTrialResult> {
  const response = await request(`/api/biz/ph-interval/trial/${qualityId}`, {
    method: 'POST',
    body: JSON.stringify({ at: at || null, operator: operator || null }),
  })
  const payload = await response.json()
  if (!response.ok) throw new Error(payload.detail || 'pH区间试算失败')
  return payload
}

export async function listPhReceipts(section?: string): Promise<{ items: PhReceiptRecord[]; total: number }> {
  const query = section ? `?section=${encodeURIComponent(section)}` : ''
  const response = await request(`/api/biz/ph-receipts${query}`)
  if (!response.ok) throw new Error('区间判定回执读取失败')
  return await response.json()
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
