<template>
  <div id="app">
    <header class="topbar">
      <div>
        <p class="eyebrow">需求变更控制台</p>
        <h1>CR02 智能体运行与人工审核</h1>
      </div>
      <div class="service">
        <span :class="['dot', health.ok ? 'ok' : 'bad']"></span>
        <span>{{ health.ok ? '后端已连接' : '后端未连接' }}</span>
      </div>
    </header>

    <main class="layout">
      <section class="workspace">
        <div class="action-strip">
          <div>
            <h2>一键分析 CR02</h2>
            <p>点击后调用后端 CR02 接口，每次都会重新读取CR02文档并运行 change_request_flow.py 的流程，生成本轮 CR、CIA、SRS、差异和 RTM 草稿。</p>
          </div>
          <button class="primary" :disabled="running" @click="startFlow">
            {{ running ? '运行中...' : '开始' }}
          </button>
        </div>

        <div class="stage-grid">
          <article v-for="stage in stages" :key="stage.key" :class="['stage', stage.state]">
            <span class="stage-code">{{ stage.key }}</span>
            <h3>{{ stage.title }}</h3>
            <p>{{ stage.text }}</p>
          </article>
        </div>

        <section class="review-panel" v-if="status.started">
          <div>
            <p class="eyebrow">人工审核阶段</p>
            <h2>{{ reviewTitle }}</h2>
            <p>{{ reviewText }}</p>
          </div>
          <textarea v-model="reviewComment" placeholder="填写审核意见，例如：确认CR02进入v2.1基线，后续按CRR范围回归。"></textarea>
          <div class="review-actions">
            <button class="approve" :disabled="reviewBusy || reviewLocked" @click="submitReview('approve')">审核通过</button>
            <button class="return" :disabled="reviewBusy || reviewLocked" @click="submitReview('return')">退回修改</button>
            <button class="reject" :disabled="reviewBusy || reviewLocked" @click="submitReview('reject')">不通过</button>
          </div>
        </section>

        <section class="events" v-if="status.events && status.events.length">
          <h2>智能体事件</h2>
          <ol>
            <li v-for="event in status.events" :key="event">{{ event }}</li>
          </ol>
        </section>
      </section>

      <aside class="side">
        <section class="summary">
          <p class="eyebrow">基线读取</p>
          <h2>{{ status.old_baseline_id || 'BL-20260626-01' }}</h2>
          <p class="path">{{ status.old_srs_path || '等待读取SRS终稿' }}</p>
          <dl>
            <div>
              <dt>旧SRS字符数</dt>
              <dd>{{ status.old_srs_characters || 0 }}</dd>
            </div>
            <div>
              <dt>新增需求</dt>
              <dd>{{ metric('added') }}</dd>
            </div>
            <div>
              <dt>修改需求</dt>
              <dd>{{ metric('modified') }}</dd>
            </div>
            <div>
              <dt>目标基线</dt>
              <dd>{{ status.new_baseline_id || '-' }}</dd>
            </div>
          </dl>
        </section>

        <section class="artifacts">
          <div class="tabs">
            <button :class="{active: tab === 'draft'}" @click="tab = 'draft'">草稿产物</button>
            <button :class="{active: tab === 'baseline'}" @click="tab = 'baseline'">新基线</button>
          </div>
          <button
            v-for="item in visibleArtifacts"
            :key="item.path"
            class="artifact"
            @click="loadArtifact(item)"
          >
            <span>{{ item.name }}</span>
            <small>{{ item.updated_at }}</small>
          </button>
        </section>
      </aside>
    </main>

    <section class="preview" v-if="artifact.content">
      <div class="preview-head">
        <h2>{{ artifact.name }}</h2>
        <button @click="artifact = {}">关闭</button>
      </div>
      <pre>{{ artifact.content }}</pre>
    </section>

    <div class="toast" v-if="message">{{ message }}</div>
  </div>
</template>

<script>
const API_BASE = process.env.VUE_APP_API_BASE || 'http://127.0.0.1:3001/api/v1'

export default {
  name: 'App',
  data() {
    return {
      health: {},
      status: {},
      artifact: {},
      message: '',
      reviewComment: '',
      running: false,
      reviewBusy: false,
      tab: 'draft',
      poller: null
    }
  },
  computed: {
    reviewLocked() {
      const state = this.status.review && this.status.review.status
      return state === 'approved' || state === 'rejected' || state === 'returned'
    },
    reviewTitle() {
      const state = this.status.review && this.status.review.status
      if (state === 'approved') return '已确认，A6已创立新基线'
      if (state === 'rejected') return '审核不通过，流程已结束'
      if (state === 'returned') return '已退回修改，等待修订CR02'
      return '等待CCB审核结果'
    },
    reviewText() {
      if (!this.status.started) return ''
      if (this.reviewLocked) return this.status.review.comment || '审核动作已记录。'
      return '请预览SRS初稿、CIA、CRR和RTM草稿。审核通过才会调用A6写入新基线；退回修改会等待你修订CR02后重新开始；不通过会关闭本次变更。'
    },
    stages() {
      const started = !!this.status.started
      const waiting = started && !this.reviewLocked
      const approved = this.status.review && this.status.review.status === 'approved'
      return [
        { key: 'RUN', title: '脚本运行', text: this.n8nText(), state: started ? 'done' : 'idle' },
        { key: 'CR', title: '变更接收', text: '解析CR02，抽取重大/轻微变更、来源、优先级与影响模块。', state: started ? 'done' : 'idle' },
        { key: 'A2', title: '需求质量分析', text: '校验变更需求有效性，完成九维影响分析与六业务域传播评估。', state: started ? 'done' : 'idle' },
        { key: 'A3', title: '项目建模', text: '生成CR02变更影响UML活动图。', state: started ? 'done' : 'idle' },
        { key: 'A4', title: 'SRS初稿', text: '输出变更版SRS初稿，并等待A6差异比对优化。', state: started ? 'done' : 'idle' },
        { key: 'A6', title: '基线比对', text: '读取历史基线完整SRS，生成新旧需求差异文档。', state: started ? 'done' : 'idle' },
        { key: 'CCB', title: '变更审核', text: waiting ? '流程正在等待CCB审核结果。' : '人工审核门禁控制A6。', state: waiting ? 'active' : approved ? 'done' : 'idle' },
        { key: 'BL', title: '新基线', text: '审核通过后创立BL-20260709-CR02-01。', state: approved ? 'done' : 'idle' }
      ]
    },
    visibleArtifacts() {
      return this.tab === 'baseline'
        ? (this.status.baseline_artifacts || [])
        : (this.status.artifacts || [])
    }
  },
  created() {
    this.bootstrap()
    this.poller = setInterval(this.refreshStatus, 5000)
  },
  beforeDestroy() {
    clearInterval(this.poller)
  },
  methods: {
    async bootstrap() {
      await this.checkHealth()
      await this.refreshStatus()
    },
    async checkHealth() {
      try {
        this.health = await this.request('/health')
      } catch (error) {
        this.health = { ok: false, error: error.message }
      }
    },
    async refreshStatus() {
      try {
        this.status = await this.request('/change-requests/cr02/status')
      } catch (error) {
        this.message = error.message
      }
    },
    async startFlow() {
      this.running = true
      this.message = ''
      try {
        this.status = await this.request('/change-requests/cr02/start', {
          method: 'POST',
          body: {}
        })
        this.message = 'CR02分析完成，已进入人工审核阶段。'
      } catch (error) {
        this.message = error.message
      } finally {
        this.running = false
      }
    },
    async submitReview(decision) {
      this.reviewBusy = true
      try {
        this.status = await this.request('/change-requests/cr02/review', {
          method: 'POST',
          body: {
            decision,
            reviewer: '前端人工审核',
            comment: this.reviewComment
          }
        })
        this.message = this.status.message || '审核完成。'
      } catch (error) {
        this.message = error.message
      } finally {
        this.reviewBusy = false
      }
    },
    async loadArtifact(item) {
      const path = encodeURIComponent(item.path)
      this.artifact = await this.request(`/change-requests/cr02/artifact?path=${path}`)
    },
    async request(path, options = {}) {
      const config = {
        method: options.method || 'GET',
        headers: { 'Content-Type': 'application/json' }
      }
      if (options.body) config.body = JSON.stringify(options.body)
      const response = await fetch(`${API_BASE}${path}`, config)
      const data = await response.json()
      if (!response.ok || data.ok === false) {
        throw new Error(data.error || `HTTP ${response.status}`)
      }
      return data
    },
    metric(key) {
      return this.status.stats ? this.status.stats[key] : 0
    },
    n8nText() {
      const info = this.status.n8n
      if (!info) return '点击开始后由后端重新读取CR02并运行change_request_flow.py。'
      if (info.triggered) return 'n8n webhook已触发，后端同时按本轮CR02生成可审核产物。'
      return info.message || '后端直接运行change_request_flow.py逻辑。'
    }
  }
}
</script>
