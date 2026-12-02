<template>
  <section class="page console-page">
    <header class="page-head">
      <div>
        <h2>动作控制台</h2>
        <p class="page-desc">
          按来路请求号回查一次动作究竟未完成、已拒绝还是已经成功；凭存档拒绝领取设备回收核查；
          在确认部署前查找准备单当前可使用的现场资料。
        </p>
      </div>
    </header>

    <div class="console-tabs">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        class="btn"
        :class="{ primary: activeTab === tab.key }"
        type="button"
        @click="activeTab = tab.key"
      >
        {{ tab.label }}
      </button>
    </div>

    <!-- 请求回查 -->
    <div v-if="activeTab === 'trace'" class="panel">
      <h3>请求回查</h3>
      <form class="console-form" @submit.prevent="onTrace">
        <input v-model="traceInput" data-testid="trace-request-no" placeholder="输入原请求号，如 REQ-WEB-XXXX" />
        <button class="btn primary" type="submit">回查</button>
      </form>
      <p v-if="traceMessage" class="console-msg" :class="{ fail: !traceOk }">{{ traceMessage }}</p>
      <div v-if="traceResult" class="trace-card" :data-testid="traceOutcomeTag">
        <div class="trace-row"><span>结论</span><strong>{{ traceResult.found ? traceResult.outcome : '未完成' }}</strong></div>
        <div class="trace-row"><span>模块/记录</span>{{ traceResult.module ?? '—' }} #{{ traceResult.entry_id ?? '—' }}</div>
        <div class="trace-row"><span>动作</span>{{ traceResult.action ?? '—' }}</div>
        <div class="trace-row"><span>原消息</span>{{ traceResult.message }}</div>
        <div class="trace-row"><span>时间</span>{{ traceResult.created_at ?? '—' }}</div>
        <div v-if="traceResult.roster?.length" class="trace-row">
          <span>校验时活动设备名册</span>
          <ul class="roster-list">
            <li v-for="d in traceResult.roster" :key="d.id">
              {{ d.设备编号 }}（{{ d.status }}）— {{ d.佩戴对象 }}
              <button
                class="link"
                type="button"
                :data-testid="`claim-${d.id}`"
                @click="onClaim(traceResult.request_no, d.id)"
              >
                领取回收核查
              </button>
            </li>
          </ul>
        </div>
      </div>
    </div>

    <!-- 回收核查 -->
    <div v-if="activeTab === 'recycling'" class="panel">
      <h3>设备回收核查</h3>
      <form class="console-form" @submit.prevent="onClaimManual">
        <input v-model="claimRequestNo" placeholder="旧存档请求号" />
        <input v-model.number="claimDeviceId" type="number" placeholder="设备记录ID" />
        <button class="btn primary" type="submit">领取核查</button>
      </form>
      <p v-if="claimMessage" class="console-msg" :class="{ fail: !claimOk }">{{ claimMessage }}</p>
      <div v-if="claimed" class="trace-card">
        <div class="trace-row"><span>设备</span>{{ claimed.device_code }}（当前状态：{{ claimedDeviceStatus }}）</div>
        <div class="trace-row"><span>核查单</span>#{{ claimed.id }} {{ claimed.status }}</div>
        <div v-if="claimedEvidence" class="trace-row">
          <span>实际回收凭据</span>
          <pre class="evidence">{{ formatJson(claimedEvidence) }}</pre>
        </div>
        <button class="btn" type="button" @click="onComplete(claimed.id)">办结核查</button>
      </div>
      <h4>全部核查单</h4>
      <table class="data-table">
        <thead><tr><th>ID</th><th>来源请求</th><th>设备</th><th>物种</th><th>状态</th><th>凭据</th><th>办结时间</th></tr></thead>
        <tbody>
          <tr v-for="c in checks" :key="c.id">
            <td>{{ c.id }}</td><td>{{ c.request_no }}</td><td>{{ c.device_code }}</td>
            <td>{{ c.species }}</td><td>{{ c.status }}</td><td>{{ c.evidence ?? '—' }}</td><td>{{ c.completed_at ?? '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 准备单现场资料 -->
    <div v-if="activeTab === 'prep'" class="panel">
      <h3>部署准备单现场资料</h3>
      <form class="console-form" @submit.prevent="onLookupPrep">
        <input v-model.number="prepDeviceId" type="number" placeholder="设备记录ID" />
        <button class="btn primary" type="submit">查找可使用资料</button>
      </form>
      <p v-if="prepMessage" class="console-msg" :class="{ fail: !prepOk }">{{ prepMessage }}</p>
      <div v-for="p in prepOrders" :key="p.id" class="prep-card" :data-testid="`prep-${p.id}`">
        <div class="prep-head">
          <strong>#{{ p.id }} {{ p.title }}</strong>
          <span class="status-badge">{{ p.status }}</span>
        </div>
        <ul class="material-list">
          <li v-for="(m, i) in p.materials" :key="i">
            {{ m.name }}：<em :class="{ ready: m.provided, missing: !m.provided }">{{ m.provided ? '已提供' : '缺' }}</em>
          </li>
        </ul>
        <div class="prep-actions">
          <button class="btn" type="button" :disabled="p.status === '已关闭'" @click="onPrepAction(p.id, '确认资料')">确认资料</button>
          <button class="btn" type="button" :disabled="p.status === '已关闭'" @click="onAddMaterial(p.id)">补交材料</button>
          <button class="btn" type="button" :disabled="p.status === '已关闭'" @click="onPrepAction(p.id, '交回准备单')">交回准备单</button>
          <button class="btn ghost" type="button" @click="onClosePrep(p.id)">关闭准备单</button>
        </div>
      </div>
      <form class="console-form" @submit.prevent="onCreatePrep">
        <input v-model="newPrepTitle" placeholder="新准备单标题（可选）" />
        <input v-model="newPrepMaterial" placeholder="现场资料名称" />
        <button class="btn primary" type="submit" :disabled="!prepDeviceId">为该设备建准备单</button>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  claimRecyclingCheck,
  closePrepOrder,
  completeRecyclingCheck,
  createPrepOrder,
  listRecyclingChecksShim,
  lookupPrepMaterials,
  traceRequest,
  updatePrepOrder,
} from './console-api'
import type { PrepOrder, RecyclingCheck, TraceResult } from '@/data/types'

const tabs = [
  { key: 'trace', label: '请求回查' },
  { key: 'recycling', label: '回收核查' },
  { key: 'prep', label: '准备单资料' },
] as const
const activeTab = ref<(typeof tabs)[number]['key']>('trace')

const traceInput = ref('')
const traceResult = ref<TraceResult | null>(null)
const traceMessage = ref('')
const traceOk = ref(true)
const traceOutcomeTag = ref('')

const claimRequestNo = ref('')
const claimDeviceId = ref<number | null>(null)
const claimed = ref<RecyclingCheck | null>(null)
const claimedDeviceStatus = ref('')
const claimedEvidence = ref<unknown>(null)
const claimMessage = ref('')
const claimOk = ref(true)
const checks = ref<RecyclingCheck[]>([])

const prepDeviceId = ref<number | null>(null)
const prepOrders = ref<PrepOrder[]>([])
const prepMessage = ref('')
const prepOk = ref(true)
const newPrepTitle = ref('')
const newPrepMaterial = ref('')

function formatJson(value: unknown): string {
  return JSON.stringify(value, null, 2)
}

async function onTrace() {
  traceMessage.value = ''
  if (!traceInput.value.trim()) return
  try {
    traceResult.value = await traceRequest(traceInput.value.trim())
    traceOk.value = traceResult.value.found
    traceOutcomeTag.value = traceResult.value.found ? traceResult.value.outcome : '未完成'
    traceMessage.value = traceResult.value.found
      ? `已回查请求 ${traceResult.value.request_no}：${traceResult.value.outcome}`
      : '该请求在真正提交前中断，服务端没有执行结果'
  } catch (error) {
    traceOk.value = false
    traceMessage.value = error instanceof Error ? error.message : '回查失败'
  }
}

async function onClaim(requestNo: string, deviceId: number) {
  claimRequestNo.value = requestNo
  claimDeviceId.value = deviceId
  await runClaim(requestNo, deviceId)
}

async function onClaimManual() {
  if (!claimRequestNo.value.trim() || claimDeviceId.value == null) return
  await runClaim(claimRequestNo.value.trim(), claimDeviceId.value)
}

async function runClaim(requestNo: string, deviceId: number) {
  claimMessage.value = ''
  const result = await claimRecyclingCheck(requestNo, deviceId)
  claimOk.value = result.ok
  claimMessage.value = result.message
  if (result.ok && result.check) {
    claimed.value = result.check
    claimedDeviceStatus.value = result.device_status ?? ''
    claimedEvidence.value = result.recycling_evidence ?? null
  }
  await loadChecks()
}

async function onComplete(checkId: number) {
  const result = await completeRecyclingCheck(checkId)
  claimOk.value = result.ok
  claimMessage.value = result.message
  if (result.ok && result.check) claimed.value = result.check
  await loadChecks()
}

async function loadChecks() {
  checks.value = await listRecyclingChecksShim()
}

async function onLookupPrep() {
  prepMessage.value = ''
  if (prepDeviceId.value == null) return
  const result = await lookupPrepMaterials(prepDeviceId.value)
  prepOk.value = result.ok
  prepMessage.value = result.ok
    ? `设备当前状态：${result.device_status}；准备单 ${result.items.length} 张`
    : (result.message ?? '读取失败')
  prepOrders.value = result.items
}

async function onPrepAction(prepId: number, action: string) {
  const result = await updatePrepOrder(prepId, action)
  prepOk.value = result.ok
  prepMessage.value = result.message
  if (prepDeviceId.value != null) await onLookupPrep()
}

async function onAddMaterial(prepId: number) {
  const name = window.prompt('补交的现场资料名称')
  if (!name) return
  const result = await updatePrepOrder(prepId, '补交材料', [{ name, provided: true }])
  prepOk.value = result.ok
  prepMessage.value = result.message
  if (prepDeviceId.value != null) await onLookupPrep()
}

async function onClosePrep(prepId: number) {
  const result = await closePrepOrder(prepId)
  prepOk.value = result.ok
  prepMessage.value = result.message
  if (prepDeviceId.value != null) await onLookupPrep()
}

async function onCreatePrep() {
  if (prepDeviceId.value == null) return
  const result = await createPrepOrder(
    prepDeviceId.value,
    newPrepTitle.value,
    newPrepMaterial.value ? [{ name: newPrepMaterial.value, provided: true }] : [],
  )
  prepOk.value = result.ok
  prepMessage.value = result.message
  newPrepTitle.value = ''
  newPrepMaterial.value = ''
  await onLookupPrep()
}

onMounted(loadChecks)
</script>

<style scoped>
.console-tabs { display: flex; gap: 8px; margin-bottom: 16px; }
.panel {
  background: #fff; border: 1px solid #d8dee6; border-radius: 10px;
  padding: 18px; margin-bottom: 16px;
}
.console-form { display: flex; gap: 8px; margin: 12px 0; flex-wrap: wrap; }
.console-form input {
  padding: 7px 10px; border: 1px solid #9eafa4; border-radius: 6px; min-width: 18em;
}
.console-msg { padding: 8px 12px; border-radius: 6px; background: #e6ede7; color: #175849; }
.console-msg.fail { background: #fee2e2; color: #991b1b; }
.trace-card {
  border: 1px solid #d8dee6; border-radius: 8px; padding: 14px; margin-top: 12px;
  background: #f8faf8;
}
.trace-row { display: flex; gap: 10px; margin-bottom: 8px; font-size: 14px; }
.trace-row > span { min-width: 11em; color: #50665e; }
.roster-list, .material-list { margin: 4px 0 0; padding-left: 18px; }
.roster-list li, .material-list li { margin-bottom: 4px; }
.evidence { background: #f1f5f9; padding: 8px; border-radius: 6px; font-size: 12px; }
.prep-card {
  border: 1px solid #d8dee6; border-radius: 8px; padding: 12px; margin: 10px 0;
  background: #f8faf8;
}
.prep-head { display: flex; justify-content: space-between; align-items: center; }
.prep-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
.ready { color: #166534; font-style: normal; }
.missing { color: #991b1b; font-style: normal; }
.status-badge {
  display: inline-block; padding: 2px 8px; border-radius: 10px;
  font-size: 12px; background: #e6ede7; color: #175849;
}
</style>
