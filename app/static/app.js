/**
 * 福建省政策匹配助手 —— 前端根组件（Alpine.js）
 *
 * 依赖：Tailwind CDN（样式）+ Alpine.js CDN（响应式）。
 * 仅消费后端 REST API（/api/v1/*），零构建。
 *
 * 视图：政策匹配 / 政策库 / 智能助手 / 数据概况。
 */

const API = '/api/v1';

let _refreshing = null; // 并发刷新去重锁（多个 401 只刷新一次）

/** 把后端错误 detail 格式化成人类可读字符串。
 *  - 字符串：后端 HTTPException(detail="xxx") 直接用
 *  - 数组：FastAPI 422 校验错误 [{loc, msg}, ...]，抽字段名 + msg（去掉 Pydantic 的 "Value error, " 前缀）
 *  - 其他对象：取 message/msg 兜底
 *  修复点：原先 detail 是数组时直接拼成字符串会变成 "[object Object]"，吞掉真实校验提示。
 */
function formatDetail(detail) {
  if (detail == null) return '';
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map(function (e) {
      if (typeof e === 'string') return e;
      if (e && typeof e === 'object') {
        const field = Array.isArray(e.loc) ? e.loc[e.loc.length - 1] : '';
        const msg = (e.msg || JSON.stringify(e)).replace(/^Value error,\s*/, '');
        return (field && field !== 'body') ? field + ': ' + msg : msg;
      }
      return String(e);
    }).join('；');
  }
  if (typeof detail === 'object') return detail.message || detail.msg || JSON.stringify(detail);
  return String(detail);
}

/** 统一 fetch 封装：自动 JSON、自动带 access token、401 自动 refresh 重试一次 */
async function api(path, opts = {}) {
  const doFetch = async (authToken) => {
    const headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
    if (authToken) headers['Authorization'] = 'Bearer ' + authToken;
    return fetch(API + path, {
      headers,
      method: opts.method || 'GET',
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
  };

  const access = localStorage.getItem('access_token');
  let res = await doFetch(access);

  // 401：非鉴权端点且本地有 token → 尝试 refresh 一次后重试（避免 /auth/* 死循环）
  if (res.status === 401 && access && !path.startsWith('/auth/')) {
    const newAccess = await tryRefresh();
    if (newAccess) res = await doFetch(newAccess);
  }

  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = formatDetail(j.detail) || JSON.stringify(j);
    } catch (_) { /* 非 JSON 错误体 */ }
    throw new Error(`${res.status} ${detail}`);
  }
  return res.json();
}

/** 用 refresh token 换新 access；并发请求只刷新一次。失败清登录态并通知 UI。 */
async function tryRefresh() {
  if (_refreshing) return _refreshing;
  const refresh = localStorage.getItem('refresh_token');
  if (!refresh) { clearAuth(); return null; }
  _refreshing = (async () => {
    try {
      const r = await fetch(API + '/auth/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refresh }),
      });
      if (!r.ok) { clearAuth(); return null; }
      const j = await r.json();
      localStorage.setItem('access_token', j.access_token);
      localStorage.setItem('refresh_token', j.refresh_token);
      return j.access_token;
    } catch (_) {
      clearAuth();
      return null;
    } finally {
      _refreshing = null;
    }
  })();
  return _refreshing;
}

/** 清除本地登录态并广播事件（Alpine 监听后同步登录显示） */
function clearAuth() {
  localStorage.removeItem('access_token');
  localStorage.removeItem('refresh_token');
  window.dispatchEvent(new Event('auth-change'));
}

// ============ 下拉选项常量（与后端规则过滤器/向量摘要字段对齐） ============

// 福建省 9 市（6 位地域码，seed 数据沿用此精度；region_match 做前缀匹配）
const CITY_OPTIONS = [
  { code: '350100', name: '福州市' }, { code: '350200', name: '厦门市' },
  { code: '350300', name: '莆田市' }, { code: '350400', name: '三明市' },
  { code: '350500', name: '泉州市' }, { code: '350600', name: '漳州市' },
  { code: '350700', name: '南平市' }, { code: '350800', name: '龙岩市' },
  { code: '350900', name: '宁德市' },
];
const EDUCATION_OPTIONS = ['初中', '高中', '中专', '大专', '本科', '硕士', '博士'];
const EMPLOYMENT_OPTIONS = [
  { v: 'employed', l: '在职' }, { v: 'unemployed', l: '失业' },
  { v: 'self_employed', l: '自由职业/个体' }, { v: 'student', l: '学生' },
  { v: 'retired', l: '退休' },
];
const GENDER_OPTIONS = ['男', '女'];
const HOUSING_OPTIONS = [
  { v: 'own', l: '自有住房' }, { v: 'rent', l: '租房' }, { v: 'other', l: '其他' },
];
const MARITAL_OPTIONS = ['未婚', '已婚', '离异', '丧偶'];
const REVENUE_OPTIONS = ['5000万以下', '5000万-1亿', '1亿-10亿', '10亿-50亿', '50亿-100亿', '100亿以上'];
const SCALE_OPTIONS = ['微型企业', '小型企业', '中型企业', '大型企业'];

// 数字型字段（表单 input 为 string，提交前转 number）
const NUM_KEYS = ['employee_count', 'operating_years', 'invention_patents', 'age', 'monthly_income', 'annual_income', 'social_security_years'];
// 逗号分隔 → 数组的字段映射（_str 后缀的临时字段 → 正式 key）
const LIST_KEY_MAP = {
  industry_tags_str: 'industry_tags',
  qualifications_str: 'qualifications',
  special_identities_str: 'special_identities',
};

// 后端标识可读名
const BACKEND_LABEL = {
  llm: 'LLM', embedding: 'Embedding', vector_store: '向量库',
  enterprise_data: '企业数据', crawler: '爬虫',
};

/** 生成空画像（按用户类型） */
function emptyProfile() {
  return {
    name: '', reg_address: '', industry_code: '', industry_name: '',
    industry_tags_str: '', qualifications_str: '', revenue_estimate: '',
    scale_level: '', employee_count: '', operating_years: '', rd_ratio: '',
    invention_patents: '', business_scope_detail: '',
    // 个人
    gender: '', age: '', current_region_code: '', current_region_name: '',
    hukou_region_code: '', education: '', employment_status: '',
    monthly_income: '', annual_income: '', social_security_years: '',
    marital_status: '', housing_type: '', has_house_in_city: false,
    special_identities_str: '', has_children: false,
  };
}

/** 示例画像（对齐 seed_data.py 的宁德时代 / 张三 / 李四） */
const EXAMPLES = {
  catl: { user_type: 'enterprise', profile: {
    name: '宁德时代新能源科技股份有限公司', reg_address: '福建省宁德市蕉城区漳湾镇新港路2号',
    industry_code: 'C3841', industry_name: '锂离子电池制造',
    industry_tags_str: '新能源,动力电池,储能,锂电池', qualifications_str: '高新技术企业',
    revenue_estimate: '50亿-100亿', scale_level: '大型企业', employee_count: 50000,
    operating_years: 14, rd_ratio: '5-8%', invention_patents: 1800,
    business_scope_detail: '锂离子电池、动力电池系统、储能系统的研发、生产和销售',
  } },
  zhangsan: { user_type: 'individual', profile: {
    name: '张三', gender: '男', age: 30, current_region_code: '350100',
    current_region_name: '福州市', hukou_region_code: '350100', education: '本科',
    employment_status: 'employed', monthly_income: 15000, annual_income: 180000,
    social_security_years: 5, marital_status: '未婚', housing_type: 'rent',
    has_house_in_city: false, special_identities_str: '', has_children: false,
  } },
  lisi: { user_type: 'individual', profile: {
    name: '李四', gender: '男', age: 24, current_region_code: '350100',
    current_region_name: '福州市', hukou_region_code: '350100', education: '本科',
    employment_status: 'employed', monthly_income: 4000, annual_income: 48000,
    social_security_years: 1, marital_status: '未婚', housing_type: 'rent',
    has_house_in_city: false, special_identities_str: '应届毕业生', has_children: false,
  } },
};

/** Alpine 根组件 */
function app() {
  return {
    // ---- 导航 ----
    tabs: [
      { key: 'match', label: '政策匹配' },
      { key: 'policies', label: '政策库' },
      { key: 'chat', label: '智能助手' },
      { key: 'overview', label: '数据概况' },
    ],
    tab: 'match',

    // ---- 后端状态 ----
    backends: {},

    // ---- 匹配表单 ----
    form: { user_type: 'enterprise', profile: emptyProfile() },
    matchResult: null,
    loading: { match: false, policies: false, chat: false },

    // ---- 选项（模板引用） ----
    cityOptions: CITY_OPTIONS,
    educationOptions: EDUCATION_OPTIONS,
    employmentOptions: EMPLOYMENT_OPTIONS,
    genderOptions: GENDER_OPTIONS,
    housingOptions: HOUSING_OPTIONS,
    maritalOptions: MARITAL_OPTIONS,
    revenueOptions: REVENUE_OPTIONS,
    scaleOptions: SCALE_OPTIONS,
    examples: [
      { key: 'catl', label: '🏢 宁德时代（企业）' },
      { key: 'zhangsan', label: '👤 张三（个人·稳定）' },
      { key: 'lisi', label: '👤 李四（个人·应届）' },
    ],

    // ---- 政策库 ----
    policyFilter: { target_audience: '', level: '', keyword: '', page: 1, page_size: 12 },
    policies: { total: 0, items: [] },

    // ---- 概况 ----
    stats: { policyTotal: 0, enterprisePolicies: 0, individualPolicies: 0 },

    // ---- 对话 ----
    chat: { userId: '', userName: '', userType: '', sessionId: '', input: '', messages: [], pendingPolicyId: '' },

    // ---- 政策详情弹窗 ----
    policyModal: { open: false, data: null },

    // ---- Toast ----
    toasts: [],

    // ---- 鉴权 ----
    auth: { loggedIn: false, userId: '', name: '', userType: '' },
    authModal: { open: false, mode: 'login', account: '', password: '', name: '', userType: 'individual', loading: false },
    anonHint: { shown: false },

    // ============================================================
    // 生命周期
    // ============================================================
    async init() {
      await this.loadBackends();
      this.loadOverview();
      // 恢复登录态 + 监听 token 变更（api 刷新失败时同步）
      window.addEventListener('auth-change', () => this.syncAuth());
      await this.syncAuth();
    },

    switchTab(key) {
      this.tab = key;
      if (key === 'policies' && !this.policies.items.length) this.loadPolicies();
      if (key === 'overview') this.loadOverview();
      // 匿名引导：首次进匹配/对话 tab 提示「登录后更精准」（每会话一次）
      if ((key === 'match' || key === 'chat') && !this.auth.loggedIn && !sessionStorage.getItem('anon_hint_shown')) {
        sessionStorage.setItem('anon_hint_shown', '1');
        this.anonHint.shown = true;
      }
    },

    // ============================================================
    // 后端 / 概况
    // ============================================================
    async loadBackends() {
      try {
        // GET /info 为根级端点（非 /api/v1），直接 fetch
        const res = await fetch('/info');
        if (res.ok) {
          const info = await res.json();
          this.backends = info.backends || {};
        }
      } catch (e) { /* /info 不可用不阻塞 */ }
    },

    backendLabel(k) { return BACKEND_LABEL[k] || k; },

    async loadOverview() {
      try {
        const all = await api('/policies?page=1&page_size=1');
        this.stats.policyTotal = all.total || 0;
        const ent = await api('/policies?target_audience=enterprise&page=1&page_size=1');
        this.stats.enterprisePolicies = ent.total || 0;
        const ind = await api('/policies?target_audience=individual&page=1&page_size=1');
        this.stats.individualPolicies = ind.total || 0;
      } catch (e) { /* 静默 */ }
    },

    // ============================================================
    // 匹配
    // ============================================================
    setUserType(t) {
      this.form.user_type = t;
      this.matchResult = null;
    },

    syncRegionName() {
      const c = this.cityOptions.find(x => x.code === this.form.profile.current_region_code);
      this.form.profile.current_region_name = c ? c.name : '';
    },

    loadExample(key) {
      const ex = EXAMPLES[key];
      if (!ex) return;
      this.form.user_type = ex.user_type;
      // 保留所有 key（含 _str 临时字段），合并到空画像
      this.form.profile = { ...emptyProfile(), ...ex.profile };
      this.matchResult = null;
      this.toast('已载入示例：' + (ex.profile.name || key), 'success');
    },

    resetForm() {
      this.form.profile = emptyProfile();
      this.matchResult = null;
    },

    /** 把表单原始值整理成后端 profile dict（数组化 / 数字化 / 去空） */
    buildProfile() {
      const raw = this.form.profile;
      const out = {};
      for (const [k, v] of Object.entries(raw)) {
        if (k.endsWith('_str')) continue;            // 临时字段，单独处理
        if (v === '' || v === null || v === undefined) continue;
        out[k] = v;
      }
      // 逗号分隔字段 → 数组
      for (const [sk, dk] of Object.entries(LIST_KEY_MAP)) {
        const s = (raw[sk] || '').trim();
        if (s) out[dk] = s.split(/[,，]/).map(x => x.trim()).filter(Boolean);
      }
      // 数字字段转换
      for (const nk of NUM_KEYS) {
        if (out[nk] !== undefined && out[nk] !== '') {
          const n = Number(out[nk]);
          if (!Number.isNaN(n)) out[nk] = n; else delete out[nk];
        }
      }
      // 布尔字段仅当 true 时携带（懒填写）
      if (!out.has_house_in_city) delete out.has_house_in_city;
      if (!out.has_children) delete out.has_children;
      return out;
    },

    async runMatch() {
      const profile = this.buildProfile();
      if (!profile || Object.keys(profile).length === 0) {
        this.toast('请至少填写一项画像信息', 'error');
        return;
      }
      // 清理上一次轮询/SSE（若有），避免重复请求
      if (this._pollStop) { this._pollStop(); this._pollStop = null; }
      this._closeStream?.();
      this.loading.match = true;
      this.matchResult = null;
      try {
        const body = { user_type: this.form.user_type, profile, top_k: 20 };
        if (this.auth.loggedIn) body.user_id = this.auth.userId;  // 登录后匹配结果落库
        const res = await api('/match/realtime', { method: 'POST', body });
        // 同步降级（Redis 不可用）：响应里直接带 result
        if (res.result) {
          this.matchResult = res.result;
          this._cacheAnonMatch();
          if (!res.result.items || !res.result.items.length) this.toast('未匹配到政策', 'info');
          this.loading.match = false;
          return;
        }
        // 异步任务：SSE 流式接收（边算边看）
        this._startStream(res.task_id);
      } catch (e) {
        this.toast('匹配失败：' + e.message, 'error');
        this.loading.match = false;
      }
    },

    /** SSE 流式接收匹配结果，逐批显示（边算边看） */
    _startStream(taskId) {
      this.matchResult = { items: [], suggestions: [], total: 0, used_llm_backend: '', used_embedding_backend: '' };
      const es = new EventSource('/api/v1/match/stream/' + encodeURIComponent(taskId));
      this._closeStream = () => es.close();
      es.onmessage = (ev) => {
        let msg;
        try { msg = JSON.parse(ev.data); } catch (_) { return; }
        if (msg.type === 'progress') {
          // 逐批累积预览（未排序，先让用户看到算出来的部分）
          this.matchResult.items.push(...msg.items);
          this.matchResult.total = this.matchResult.items.length;
        } else if (msg.type === 'done') {
          // 最终排序结果替换预览
          this.matchResult = msg.result;
          this._cacheAnonMatch();
          if (!msg.result || !msg.result.items || !msg.result.items.length) this.toast('未匹配到政策', 'info');
          this.loading.match = false;
          es.close();
        } else if (msg.type === 'error') {
          this.toast('匹配失败：' + (msg.error || '未知错误'), 'error');
          this.loading.match = false;
          es.close();
        } else if (msg.type === 'close') {
          es.close();
        }
      };
      es.onerror = () => {
        // 连接异常（如反向代理超时）：转轮询兜底，只要还在等就继续拿结果
        es.close();
        if (this.loading.match && taskId) this._pollMatch(taskId);
      };
    },

    /** 轮询匹配任务状态（SSE 失败时的兜底） */
    _pollMatch(taskId) {
      let stopped = false;
      this._pollStop = () => { stopped = true; };
      const poll = async () => {
        if (stopped) return;
        try {
          const r = await api('/match/task/' + encodeURIComponent(taskId));
          if (r.status === 'done') {
            this.matchResult = r.result;
            this._cacheAnonMatch();
            if (!r.result || !r.result.items || !r.result.items.length) this.toast('未匹配到政策', 'info');
            this.loading.match = false;
            return;
          }
          if (r.status === 'failed') {
            this.toast('匹配失败：' + (r.error || '未知错误'), 'error');
            this.loading.match = false;
            return;
          }
          // pending / running：2 秒后再查
          setTimeout(poll, 2000);
        } catch (e) {
          this.toast('查询匹配状态失败：' + e.message, 'error');
          this.loading.match = false;
        }
      };
      setTimeout(poll, 1500);  // 首次 1.5 秒后查（给后台任务起步时间）
    },

    // ---- 结果展示辅助 ----
    /** 展示用匹配结果：仅保留 match_score ≥ 60（低分不在列表展示） */
    get displayMatches() {
      const items = (this.matchResult && this.matchResult.items) || [];
      return items.filter(i => (Number(i.match_score) || 0) >= 60);
    },
    /** 需关注条件：明确不满足（met=false）或信息不足（is_info_gap），前端按 is_info_gap 区分标记 */
    riskyConditions(item) {
      const conds = (item && item.condition_analysis) || [];
      return conds.filter(c => c.met === false || c.is_info_gap);
    },
    scoreColor(score) {
      const s = Number(score) || 0;
      if (s >= 80) return '#059669';   // emerald
      if (s >= 60) return '#155bbf';   // gov
      if (s >= 40) return '#d97706';   // amber
      return '#94a3b8';                // slate
    },
    levelClass(level) {
      const l = (level || '').includes('高') ? 'high'
        : (level || '').includes('中') ? 'mid'
        : (level || '').includes('低') ? 'low' : 'unk';
      return {
        high: 'bg-emerald-100 text-emerald-700',
        mid: 'bg-gov-50 text-gov-700',
        low: 'bg-amber-100 text-amber-700',
        unk: 'bg-slate-100 text-slate-500',
      }[l];
    },
    condClass(met) {
      if (met === true) return 'bg-emerald-100 text-emerald-600';
      if (met === false) return 'bg-red-100 text-red-500';
      return 'bg-slate-100 text-slate-400';
    },

    // ============================================================
    // 政策库
    // ============================================================
    resetPolicyPage() { this.policyFilter.page = 1; },

    get policyPages() {
      return Math.max(1, Math.ceil(this.policies.total / this.policyFilter.page_size));
    },

    async loadPolicies() {
      this.loading.policies = true;
      try {
        const f = this.policyFilter;
        const qs = new URLSearchParams({
          page: f.page, page_size: f.page_size,
        });
        if (f.target_audience) qs.set('target_audience', f.target_audience);
        if (f.level) qs.set('level', f.level);
        if (f.keyword) qs.set('keyword', f.keyword);
        const res = await api('/policies?' + qs.toString());
        this.policies = res;
      } catch (e) {
        this.toast('加载政策失败：' + e.message, 'error');
      } finally {
        this.loading.policies = false;
      }
    },

    async openPolicy(id) {
      try {
        const p = await api('/policies/' + encodeURIComponent(id));
        this.policyModal.data = p;
        this.policyModal.open = true;
      } catch (e) {
        this.toast('加载详情失败：' + e.message, 'error');
      }
    },

    askEligibility(policy) {
      // 从政策详情跳到智能助手，做单政策资格判定（匿名也可问，无画像时 Agent 会提示登录）
      if (!policy || !policy.policy_id) return;
      this.policyModal.open = false;
      this.tab = 'chat';
      this.chat.pendingPolicyId = policy.policy_id;
      const text = `我符合申请「${policy.title}」吗？`;
      this.$nextTick(() => this.sendChat(text));
    },

    levelBadgeClass(level) {
      const l = level || '';
      if (l.includes('国家')) return 'bg-red-100 text-red-600';
      if (l.includes('省')) return 'bg-gov-50 text-gov-700';
      if (l.includes('市')) return 'bg-emerald-50 text-emerald-700';
      return 'bg-slate-100 text-slate-500';
    },

    formatParse(obj) {
      try { return JSON.stringify(obj, null, 2); } catch (_) { return String(obj); }
    },

    // ============================================================
    // 对话
    // ============================================================
    async loadUser() {
      if (!this.chat.userId.trim()) { this.toast('请输入用户ID', 'error'); return; }
      try {
        const u = await api('/users/me?user_id=' + encodeURIComponent(this.chat.userId.trim()));
        this.chat.userName = u.name || '(未命名)';
        this.chat.userType = u.user_type || '';
        this.toast('已载入用户', 'success');
      } catch (e) {
        this.toast('用户不存在或加载失败', 'error');
      }
    },

    async sendChat(presetText) {
      const text = (presetText !== undefined ? presetText : this.chat.input).trim();
      if (!text) return;
      this.chat.input = '';
      this.chat.messages.push({ role: 'user', content: text });
      this.loading.chat = true;
      this.$nextTick(() => this.scrollChat());
      try {
        const body = { message: text };
        if (this.auth.loggedIn) {
          // 登录态：带 user_id 落库 + 读历史存储
          body.user_id = this.auth.userId;
          body.user_type = this.auth.userType || 'individual';
          if (this.chat.sessionId) body.session_id = this.chat.sessionId;
        } else {
          // 匿名：不落库，前端历史维持多轮上下文
          body.user_type = this.form.user_type === 'enterprise' ? 'enterprise' : 'individual';
          body.history = this._anonChatHistory();
        }
        if (this.chat.pendingPolicyId) {
          body.policy_id = this.chat.pendingPolicyId;
          this.chat.pendingPolicyId = '';  // 用完即清，不污染后续手打消息
        }
        const res = await api('/chat', { method: 'POST', body });
        this.chat.sessionId = res.session_id;
        this.chat.messages.push({
          role: 'assistant',
          content: res.answer || '(无回复)',
          intent: res.intent || '',
          followups: res.followup_questions || [],
          policies: res.matched_policies || [],
        });
        if (!this.auth.loggedIn) this._cacheAnonChat();
      } catch (e) {
        this.chat.messages.push({ role: 'assistant', content: '⚠ 对话失败：' + e.message });
      } finally {
        this.loading.chat = false;
        this.$nextTick(() => this.scrollChat());
      }
    },

    async clearHistory() {
      if (!this.chat.sessionId) { this.chat.messages = []; return; }
      try {
        await api('/chat/' + encodeURIComponent(this.chat.sessionId) + '/history', { method: 'DELETE' });
        this.chat.messages = [];
        this.toast('已清空历史', 'success');
      } catch (e) {
        this.toast('清空失败：' + e.message, 'error');
      }
    },

    scrollChat() {
      const box = this.$refs.chatBox;
      if (box) box.scrollTop = box.scrollHeight;
    },

    // ============================================================
    // 鉴权（登录/注册/登出 + 匿名成果迁移）
    // ============================================================
    async syncAuth() {
      const access = localStorage.getItem('access_token');
      if (!access) {
        this.auth = { loggedIn: false, userId: '', name: '', userType: '' };
        return;
      }
      try {
        const u = await api('/auth/me');
        this.auth = { loggedIn: true, userId: u.id, name: u.name || '(未命名)', userType: u.user_type || '' };
      } catch (_) {
        this.auth = { loggedIn: false, userId: '', name: '', userType: '' };
      }
    },

    openAuthModal(mode) {
      this.authModal = { open: true, mode, account: '', password: '', name: '', userType: 'individual', loading: false };
    },
    closeAuthModal() { this.authModal.open = false; },

    async submitAuth() {
      const m = this.authModal;
      if (!m.account || !m.password) { this.toast('请填写账号和密码', 'error'); return; }
      m.loading = true;
      try {
        const body = { account: m.account, password: m.password };
        if (m.mode === 'register') {
          body.user_type = m.userType;
          if (m.name) body.name = m.name;
        }
        const res = await api('/auth/' + m.mode, { method: 'POST', body });
        localStorage.setItem('access_token', res.access_token);
        localStorage.setItem('refresh_token', res.refresh_token);
        this.auth = { loggedIn: true, userId: res.user.id, name: res.user.name || '(未命名)', userType: res.user.user_type || '' };
        m.open = false;
        this.toast((m.mode === 'login' ? '登录' : '注册') + '成功', 'success');
        // 登录/注册后把匿名期间的匹配结果 + 对话迁移归档
        await this.importAnonymous();
      } catch (e) {
        this.toast('操作失败：' + e.message, 'error');
      } finally {
        m.loading = false;
      }
    },

    async doLogout() {
      const refresh = localStorage.getItem('refresh_token');
      try {
        await api('/auth/logout', { method: 'POST', body: refresh ? { refresh_token: refresh } : {} });
      } catch (_) { /* 登出失败也清本地 */ }
      clearAuth();
      this.auth = { loggedIn: false, userId: '', name: '', userType: '' };
      this.chat.userId = ''; this.chat.userName = ''; this.chat.sessionId = '';
      this.toast('已登出', 'success');
    },

    /** 登录后把 sessionStorage 的匿名匹配结果 + 对话迁移归档到当前用户 */
    async importAnonymous() {
      const matchRaw = sessionStorage.getItem('anon_match');
      const chatRaw = sessionStorage.getItem('anon_chat');
      if (!matchRaw && !chatRaw) return;
      const body = {};
      if (matchRaw) {
        try {
          const m = JSON.parse(matchRaw);
          if (m && Array.isArray(m.items) && m.items.length) {
            body.match = { user_type: m.user_type || this.form.user_type, items: m.items };
          }
        } catch (_) { /* ignore */ }
      }
      if (chatRaw) {
        try {
          const msgs = JSON.parse(chatRaw);
          if (Array.isArray(msgs) && msgs.length) body.messages = msgs;
        } catch (_) { /* ignore */ }
      }
      if (!body.match && !body.messages) return;
      try {
        const r = await api('/auth/import-anonymous', { method: 'POST', body });
        sessionStorage.removeItem('anon_match');
        sessionStorage.removeItem('anon_chat');
        this.toast(`已归档匿名成果：${r.imported_match_results} 条匹配、${r.imported_messages} 条对话`, 'success');
      } catch (e) {
        console.warn('import anonymous failed', e);  // 迁移失败不阻断登录
      }
    },

    // ---- 匿名缓存（sessionStorage，登录后迁移、关闭即丢）----
    _cacheAnonMatch() {
      if (this.auth.loggedIn || !this.matchResult) return;
      try {
        sessionStorage.setItem('anon_match', JSON.stringify({
          user_type: this.form.user_type,
          items: this.matchResult.items || [],
        }));
      } catch (_) { /* ignore */ }
    },

    _anonChatHistory() {
      // 本轮 user 消息已 push，取其之前最近 8 条作为上下文传后端
      return this.chat.messages.slice(-9, -1).map(m => ({ role: m.role, content: m.content }));
    },

    _cacheAnonChat() {
      if (this.auth.loggedIn) return;
      try {
        const msgs = this.chat.messages.slice(-20).map(m => ({ role: m.role, content: m.content }));
        sessionStorage.setItem('anon_chat', JSON.stringify(msgs));
      } catch (_) { /* ignore */ }
    },

    // ============================================================
    // Toast
    // ============================================================
    toast(msg, type = 'info') {
      const id = Date.now() + Math.random();
      this.toasts.push({ id, msg, type });
      setTimeout(() => { this.toasts = this.toasts.filter(t => t.id !== id); }, 3500);
    },
  };
}

// 暴露给 Alpine 的 x-data="app()"
window.app = app;
