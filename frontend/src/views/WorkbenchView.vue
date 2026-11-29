<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <section v-if="showsPhPanel" class="ph-panel" data-testid="ph-panel">
      <header class="ph-panel-head">
        <strong>{{ phPanelTitle }}</strong>
        <span class="ph-hint">区间为闭区间，上下限本身都算正常；判定依据会冻结成回执。</span>
      </header>
      <form class="filter-bar" @submit.prevent="runPhTrial">
        <label class="filter-item">
          <span>检测记录ID</span>
          <input v-model="phQualityId" data-testid="ph-quality-id" placeholder="例如 7" />
        </label>
        <label class="filter-item">
          <span>判定时刻</span>
          <input v-model="phAt" data-testid="ph-at" placeholder="YYYY-MM-DD HH:MM:SS，留空取采样时刻" />
        </label>
        <button class="btn" data-testid="ph-trial" type="submit" :disabled="phLoading">
          {{ phLoading ? '试算中…' : '试算 pH 区间' }}
        </button>
      </form>
      <p v-if="phError" class="error-text" data-testid="ph-error">{{ phError }}</p>
      <div v-if="phResult" class="ph-result" data-testid="ph-result">
        <p>
          <span class="ph-tag" :class="phResult.是否超标 ? 'bad' : 'good'">
            {{ phResult.判定结论 }}
          </span>
          河段 {{ phResult.河段 }} ｜ pH {{ phResult.回执.实测数值 }} ｜
          区间 {{ phResult.采用的规则.下限 }}–{{ phResult.采用的规则.上限 }} ｜
          规则版号 {{ phResult.采用的规则.规则版号 }}
        </p>
        <p>
          回执 {{ phResult.回执.回执编号 }} ｜ 检测记录 {{ phResult.回执.检测记录 }} ｜
          判定时刻 {{ phResult.回执.判定时刻 }} ｜
          签发资格：{{ phResult.核验.具备签发资格 ? '具备' : '不具备' }}
        </p>
        <p v-if="phResult.message" class="ph-hint">{{ phResult.message }}</p>
      </div>
      <div v-if="receipts.length" class="ph-receipts">
        <strong>区间判定回执登记簿</strong>
        <table class="data-table">
          <thead>
            <tr>
              <th>回执编号</th><th>河段</th><th>区间</th><th>实测</th>
              <th>结论</th><th>规则版号</th><th>检测记录</th><th>判定时刻</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="receipt in receipts" :key="String(receipt.回执编号)">
              <td>{{ receipt.回执编号 }}</td>
              <td>{{ receipt.河段 }}</td>
              <td>{{ receipt.下限 }}–{{ receipt.上限 }}</td>
              <td>{{ receipt.实测数值 }}</td>
              <td>{{ receipt.判定结论 }}</td>
              <td>{{ receipt.规则版号 }}</td>
              <td>{{ receipt.检测记录 ?? '—' }}</td>
              <td>{{ receipt.判定时刻 }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  listPhReceipts,
  moduleMeta,
  runAction as applyAction,
  trialPh,
} from '@/api/backend-service'
import type { PhReceiptRecord, PhTrialResult } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const showsPhPanel = computed(() => meta.key === 'water_quality' || meta.key === 'alert_rule')
const phPanelTitle = computed(() =>
  meta.key === 'alert_rule'
    ? '按河段维护的 pH 生效区间'
    : '水质检测 pH 区间试算',
)
const phQualityId = ref('7')
const phAt = ref('')
const phLoading = ref(false)
const phError = ref('')
const phResult = ref<PhTrialResult | null>(null)
const receipts = ref<PhReceiptRecord[]>([])

async function runPhTrial() {
  phError.value = ''
  phResult.value = null
  const qualityId = Number(phQualityId.value)
  if (!Number.isFinite(qualityId) || qualityId <= 0) {
    phError.value = '请填写有效的检测记录ID'
    return
  }
  phLoading.value = true
  try {
    phResult.value = await trialPh(qualityId, phAt.value, '当前用户')
    await loadReceipts()
  } catch (error) {
    phError.value = error instanceof Error ? error.message : '试算失败'
  } finally {
    phLoading.value = false
  }
}

async function loadReceipts() {
  try {
    receipts.value = (await listPhReceipts()).items
  } catch {
    receipts.value = []
  }
}

const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(() => {
  void reload()
  if (showsPhPanel.value) void loadReceipts()
})
</script>
