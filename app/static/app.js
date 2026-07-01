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
  professional_titles_str: 'professional_titles',
};

// 后端标识可读名
const BACKEND_LABEL = {
  llm: 'LLM', embedding: 'Embedding', vector_store: '向量库',
  enterprise_data: '企业数据', crawler: '爬虫',
};

/** 生成空画像（按用户类型） */
function emptyProfile() {
  return {
    name: '', credit_code: '', legal_rep: '', reg_capital: '', establish_date: '',
    reg_address: '', industry_code: '', industry_name: '',
    industry_tags_str: '', qualifications_str: '', revenue_estimate: '',
    scale_level: '', employee_count: '', operating_years: '', rd_ratio: '',
    invention_patents: '', business_scope_detail: '',
    // 个人
    gender: '', age: '', current_region_code: '', current_region_name: '',
    hukou_region_code: '', education: '', graduation_school: '', major: '',
    employment_status: '', employer_name: '',
    monthly_income: '', annual_income: '', social_security_years: '',
    marital_status: '', housing_type: '', has_house_in_city: false,
    special_identities_str: '', professional_titles_str: '', has_children: false,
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
      { key: 'profile', label: '个人主页' },
    ],
    tab: 'match',

    // ---- 后端状态 ----
    backends: {},

    // ---- 匹配表单 ----
    // boundProfileId：当前匹配表单绑定的个人主页画像 id（enterprise_id/individual_id），
    //                 用于「存到我的画像」定位 PUT 目标；匿名或未绑定时为 null。
    form: { user_type: 'enterprise', profile: emptyProfile(), boundProfileId: null },
    matchResult: null,
    // 匹配进度面板状态（由 SSE stage / progress 事件驱动更新）
    matchProgress: { stage: '', label: '正在准备…', candidates: 0, matched: 0 },
    loading: { match: false, saveMatch: false, policies: false, chat: false, lookup: false },
    // 工商信息预览弹窗（博查 AI 自动拉取）
    lookupResult: null,
    showLookupModal: false,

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
    policyModal: { open: false, data: null, detailTab: 'explain', view: null },

    // ---- Toast ----
    toasts: [],

    // ---- 鉴权 ----
    auth: { loggedIn: false, userId: '', name: '', userType: '' },
    authModal: { open: false, mode: 'login', account: '', password: '', name: '', userType: 'individual', loading: false },
    anonHint: { shown: false },

    // ---- 个人主页 ----
    profilePage: {
      loading: false, saving: false,
      completeness: 0,
      profiles: [],         // 画像列表（企业或个人）
      activeProfile: null,  // 当前选中画像
      editing: false,
      editForm: {},          // 编辑表单
      user: null,            // /auth/me 完整数据
    },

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
      if (key === 'profile' && this.auth.loggedIn) this.loadProfilePage();
      // 登录用户进匹配视图：自动载入个人主页画像（每用户每会话一次，避免覆盖手填）
      if (key === 'match' && this.auth.loggedIn && !this._matchProfileLoaded) {
        this._matchProfileLoaded = true;  // 先置位，防止异步期间重复触发
        this._autoLoadMatchProfile();
      }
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
    /** 进匹配视图时自动载入个人主页画像（登录态，每会话一次） */
    async _autoLoadMatchProfile() {
      if (!this.auth.loggedIn) return;
      try {
        const res = await this._loadProfileList();
        const items = res.items || [];
        if (items.length) {
          this.applyDbProfileToForm(items[0]);
          this.matchResult = null;
        }
        // 无画像：保持空表单，不阻塞（用户可手填或去个人主页创建）
      } catch (e) {
        console.warn('自动载入个人主页画像失败', e);  // 失败静默，不影响手填匹配
      }
    },

    /** 把个人主页 DB 画像（IndividualResponse/EnterpriseResponse）映射进匹配表单 */
    applyDbProfileToForm(dbProfile) {
      const userType = this.auth.userType || 'individual';
      this.form.user_type = userType;
      const f = { ...emptyProfile() };
      // 同名字段直接搬入（emptyProfile 的 key，跳过 _str 临时字段）
      for (const k of Object.keys(f)) {
        if (k.endsWith('_str')) continue;
        const v = dbProfile[k];
        if (v !== null && v !== undefined && v !== '') f[k] = v;
      }
      // 数组字段 → 逗号分隔字符串（匹配表单用 _str 编辑）
      if (userType === 'enterprise') {
        if (Array.isArray(dbProfile.industry_tags)) f.industry_tags_str = dbProfile.industry_tags.join(', ');
        if (Array.isArray(dbProfile.qualifications)) f.qualifications_str = dbProfile.qualifications.join(', ');
      } else {
        if (Array.isArray(dbProfile.special_identities)) f.special_identities_str = dbProfile.special_identities.join(', ');
        if (Array.isArray(dbProfile.professional_titles)) f.professional_titles_str = dbProfile.professional_titles.join(', ');
      }
      this.form.profile = f;
      this.form.boundProfileId = dbProfile.enterprise_id || dbProfile.individual_id || null;
    },

    setUserType(t) {
      // 切到非绑定画像类型时即时提示：属探索性匹配，数据不会存回画像（保存时仍会二次拦截）
      if (this.form.boundProfileId) {
        const boundType = this.form.boundProfileId.startsWith('ent_') ? 'enterprise' : 'individual';
        if (t !== boundType) {
          this.toast(`已切换为${t === 'enterprise' ? '企业' : '个人'}探索性匹配，` +
            `填写的数据不会存回您的${boundType === 'enterprise' ? '企业' : '个人'}画像`, 'info');
        }
      }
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
      this.matchProgress = { stage: '', label: '正在准备…', candidates: 0, matched: 0 };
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
        if (msg.type === 'stage') {
          // 阶段进度：加载 / 筛选 / 召回 / 精细匹配 / 排序
          this.matchProgress.stage = msg.stage || '';
          this.matchProgress.label = msg.label || this.matchProgress.label;
          if (msg.candidates != null) this.matchProgress.candidates = msg.candidates;
        } else if (msg.type === 'progress') {
          // 逐批累积预览（未排序，先让用户看到算出来的部分）
          this.matchResult.items.push(...msg.items);
          this.matchResult.total = this.matchResult.items.length;
          // 进度计数：后端 meta 提供精确值，缺失时退回本地已收 items 数
          if (msg.total_candidates) this.matchProgress.candidates = msg.total_candidates;
          this.matchProgress.matched = (msg.matched != null)
            ? msg.matched
            : this.matchResult.items.length;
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
      // SSE 断开转轮询兜底：中间阶段进度已丢失，给个明确文案让用户知道还在等
      this.matchProgress.label = '连接重连中，正在等待结果…';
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
        // 预计算解读视图（拍平 parse_result 供模板直接渲染），并选默认 Tab
        this.policyModal.view = this._buildPolicyView(p);
        this.policyModal.detailTab = (p && p.parse_result) ? 'explain' : 'source';
        this.policyModal.open = true;
      } catch (e) {
        this.toast('加载详情失败：' + e.message, 'error');
      }
    },

    /** 匹配结果卡片点击：直接弹出该政策详情弹窗（不跳转视图） */
    openMatchedPolicy(item) {
      if (!item || !item.policy_id) return;
      this.openPolicy(item.policy_id);   // 拉详情 + 开弹窗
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
    // 政策解读渲染：把 parse_result 拍平成可直接展示的结构
    // （模板里 Alpine 不支持可选链 ?.，深层字段抽取统一在此完成）
    // ============================================================
    // 金额：元 → 亿/万/元 可读化；空值返回 null
    fmtMoney(v) {
      if (v === null || v === undefined || v === '') return null;
      const n = Number(v);
      if (isNaN(n) || !isFinite(n)) return null;
      const trim = (s) => s.replace(/\.?0+$/, '');
      if (n >= 1e8) return trim((n / 1e8).toFixed(2)) + ' 亿';
      if (n >= 1e4) return trim((n / 1e4).toFixed(2)) + ' 万';
      return String(n) + ' 元';
    },
    // 支持内容：{ type, amount, desc, duration } 或 null
    supportView(parse) {
      const sc = parse && parse.support_content;
      if (!sc) return null;
      const amt = sc.amount || {};
      const TYPE = { max: '最高', monthly: '每月', month: '每月', one_time: '一次性', tax_deduction: '税收减免', subsidized_housing: '保障性住房', value: '补贴' };
      const money = this.fmtMoney(amt.max_value != null ? amt.max_value : amt.value);
      const prefix = TYPE[amt.type] || '';
      return {
        type: sc.type || '',
        amount: money ? (prefix ? prefix + ' ' + money : money) : '',
        desc: amt.description || sc.description || '',
        duration: sc.duration || '',
      };
    },
    // 申报条件：[{ label, text }] 或 []
    reqItems(parse) {
      if (!parse) return [];
      const out = [];
      const has = (v) => v !== null && v !== undefined && v !== '';
      const push = (label, text) => { if (has(text)) out.push({ label, text: String(text) }); };
      if (parse.target_audience === 'enterprise') {
        const r = parse.enterprise_requirements || {};
        push('注册要求', r.registration_requirement);
        const sc = r.scale_requirements || {};
        push('营收要求', sc.revenue_min != null ? '不低于 ' + (this.fmtMoney(sc.revenue_min) || sc.revenue_min) : null);
        push('员工人数', sc.employee_min != null ? '不少于 ' + sc.employee_min + ' 人' : null);
        push('资质要求', (r.qualification_requirements || []).length ? r.qualification_requirements.join('、') : null);
        push('成立年限', r.establishment_years_min != null ? '满 ' + r.establishment_years_min + ' 年' : null);
        const ip = r.ip_requirements || {};
        push('发明专利', ip.invention_patent_min != null ? '不少于 ' + ip.invention_patent_min + ' 项' : null);
        push('其他要求', (r.other_requirements || []).length ? r.other_requirements.join('、') : null);
      } else {
        const r = parse.personal_requirements || {};
        push('年龄', (r.age_min != null || r.age_max != null) ? [r.age_min, r.age_max].filter(has).join(' ~ ') + ' 岁' : null);
        push('学历要求', r.education_min);
        push('就业状态', (r.employment_status || []).length ? r.employment_status.join('、') : null);
        push('户籍要求', r.hukou_requirement);
        push('年收入上限', r.income_max != null ? '不超过 ' + (this.fmtMoney(r.income_max) || r.income_max) : null);
        push('社保年限', r.social_security_years_min != null ? '满 ' + r.social_security_years_min + ' 年' : null);
        push('住房要求', r.housing_requirement);
        push('特殊身份', (r.special_identity || []).length ? r.special_identity.join('、') : null);
        push('婚姻状况', r.marital_status);
        push('抚养要求', r.dependents_requirement);
      }
      return out;
    },
    // 适用范围-行业：{ tags:[], desc } 或 null
    industryView(parse) {
      const ind = parse && parse.industry_scope;
      if (!ind) return null;
      const tags = (ind.included || []).filter((t) => t);
      if (!tags.length && !ind.description) return null;
      return { tags, desc: ind.description || '' };
    },
    // 适用范围-地区：文本串或 ''
    regionText(parse) {
      const reg = parse && parse.region_scope;
      if (!reg) return '';
      const parts = [];
      if (reg.scope_type) parts.push(reg.scope_type);
      const cities = (reg.cities || []).filter((c) => c);
      const provs = (reg.provinces || []).filter((p) => p);
      if (cities.length) parts.push(cities.join('/'));
      else if (provs.length) parts.push(provs.join('/'));
      return parts.join(' · ');
    },
    // 申报信息：{ deadline, dept, method, materials:[] } 或 null
    appInfoView(parse) {
      const ai = parse && parse.application_info;
      if (!ai) return null;
      const materials = (ai.required_materials || []).filter((m) => m);
      if (!ai.application_deadline && !ai.accepting_department && !ai.application_method && !materials.length) return null;
      return { deadline: ai.application_deadline || '', dept: ai.accepting_department || '', method: ai.application_method || '', materials };
    },
    // 一次性拍平：{ support, reqs, industry, region, appInfo } 或 null（parse_result 为空时）
    _buildPolicyView(p) {
      const parse = p && p.parse_result;
      if (!parse) return null;
      return {
        support: this.supportView(parse),
        reqs: this.reqItems(parse),
        industry: this.industryView(parse),
        region: this.regionText(parse),
        appInfo: this.appInfoView(parse),
      };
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

      // 构建 body：必须在 push 占位气泡之前取匿名历史，否则历史会带上本轮 user/占位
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

      // 占位 assistant 气泡：流式事件往里追加（content 打字机、policies/intent 分阶段）
      const placeholder = { role: 'assistant', content: '', intent: '', followups: [], policies: [], streaming: true };
      this.chat.messages.push(placeholder);
      // 关键：必须从 messages 取出 Alpine 已 reactive 化的引用再传给流式处理。
      // 若直接用上面的 placeholder 变量改 .content，改的是【原始对象】，绕过了响应式 Proxy，
      // 视图收不到变更通知 —— AI 气泡会一直停在初始空串（表现为回复一片空白）。
      const msg = this.chat.messages[this.chat.messages.length - 1];
      try {
        await this._streamChat(body, msg);
      } catch (e) {
        msg.content = (msg.content || '') + '\n⚠ 对话失败：' + e.message;
      } finally {
        msg.streaming = false;
        this.loading.chat = false;
        this.$nextTick(() => this.scrollChat());
      }
    },

    /** 对话流式：fetch POST /chat/stream，读 ReadableStream 解析 SSE 事件 */
    async _streamChat(body, placeholder) {
      const headers = { 'Content-Type': 'application/json' };
      const access = localStorage.getItem('access_token');
      if (access) headers['Authorization'] = 'Bearer ' + access;
      const res = await fetch(API + '/chat/stream', {
        method: 'POST',
        headers,
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        let detail = res.statusText;
        try { detail = formatDetail((await res.json()).detail) || res.statusText; } catch (_) { /* 非 JSON 错误体 */ }
        throw new Error(`${res.status} ${detail}`);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buf = '';
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        // SSE 事件以空行（\n\n）分隔
        let idx;
        while ((idx = buf.indexOf('\n\n')) !== -1) {
          const raw = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          // 拼接 data: 行（本端点每事件单行 data）
          const dataStr = raw.split('\n').filter(l => l.startsWith('data:')).map(l => l.slice(5).trimStart()).join('');
          if (!dataStr) continue;
          let msg;
          try { msg = JSON.parse(dataStr); } catch (_) { continue; }
          this._applyStreamEvent(msg, placeholder);
          if (msg.type === 'done' || msg.type === 'error' || msg.type === 'close') return;
        }
      }
    },

    /** 把一条 SSE 事件应用到占位气泡（分阶段渲染） */
    _applyStreamEvent(msg, placeholder) {
      switch (msg.type) {
        case 'intent':
          placeholder.intent = msg.intent || '';
          break;
        case 'policies':
          placeholder.policies = msg.items || [];
          break;
        case 'answer_delta':
          placeholder.content += msg.content || '';
          this.$nextTick(() => this.scrollChat());
          break;
        case 'done':
          placeholder.intent = (msg.result && msg.result.intent) || placeholder.intent;
          placeholder.content = (msg.result && msg.result.answer) || placeholder.content;
          placeholder.policies = (msg.result && msg.result.matched_policies) || placeholder.policies;
          placeholder.followups = (msg.result && msg.result.followup_questions) || [];
          this.chat.sessionId = (msg.result && msg.result.session_id) || this.chat.sessionId;
          if (!this.auth.loggedIn) this._cacheAnonChat();
          break;
        case 'error':
          placeholder.content = (placeholder.content || '') + '\n⚠ ' + (msg.error || '对话失败');
          break;
        // extracted / eligibility / profile_updated / close：无需单独渲染（落 done.result）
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
        this._matchProfileLoaded = false;  // 新登录用户：下次进匹配视图载入其个人主页画像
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
      this._matchProfileLoaded = false;   // 登出：清画像载入态
      this.form.boundProfileId = null;    // 解绑个人主页画像（匿名不可保存）
      this.form.profile = emptyProfile(); // 清空表单残留画像，回到匿名空表单
      this.matchResult = null;            // 一并清空上一次匹配结果
      this.toast('已登出', 'success');
    },

    // ============================================================
    // 个人主页（加载/编辑画像）
    // ============================================================
    async loadProfilePage() {
      if (!this.auth.loggedIn) return;
      this.profilePage.loading = true;
      this.profilePage.editing = false;
      try {
        // 并行请求：用户信息 + 完整度 + 画像列表
        const [userRes, compRes, profRes] = await Promise.all([
          api('/auth/me'),
          api('/profile/completeness?user_id=' + encodeURIComponent(this.auth.userId)).catch(() => ({ completeness: 0 })),
          this._loadProfileList(),
        ]);
        this.profilePage.user = userRes;
        this.profilePage.completeness = compRes.completeness || 0;
        this.profilePage.profiles = profRes.items || [];
        this.profilePage.activeProfile = profRes.items?.[0] || null;
      } catch (e) {
        this.toast('加载个人资料失败：' + e.message, 'error');
      } finally {
        this.profilePage.loading = false;
      }
    },

    /** 仅刷新画像数据（不显示 loading），供创建后直接编辑用 */
    async _loadProfileData() {
      try {
        const [compRes, profRes] = await Promise.all([
          api('/profile/completeness?user_id=' + encodeURIComponent(this.auth.userId)).catch(() => ({ completeness: 0 })),
          this._loadProfileList(),
        ]);
        this.profilePage.completeness = compRes.completeness || 0;
        this.profilePage.profiles = profRes.items || [];
        this.profilePage.activeProfile = profRes.items?.[0] || null;
      } catch (e) {
        this.toast('加载画像失败：' + e.message, 'error');
      }
    },

    /** 根据用户类型加载画像列表 */
    async _loadProfileList() {
      const userType = this.auth.userType || 'individual';
      const endpoint = userType === 'enterprise' ? '/enterprises' : '/individuals';
      return api(endpoint + '?user_id=' + encodeURIComponent(this.auth.userId) + '&page_size=5');
    },

    selectProfile(index) {
      this.profilePage.activeProfile = this.profilePage.profiles[index] || null;
      this.profilePage.editing = false;
    },

    startEdit() {
      const p = this.profilePage.activeProfile;
      if (!p) return;
      // 拷贝当前画像到编辑表单，null → 空字符串
      const form = {};
      for (const [k, v] of Object.entries(p)) {
        form[k] = (v === null || v === undefined) ? '' : v;
      }
      // 数组字段 → 逗号分隔字符串（方便 input 编辑）
      if (Array.isArray(form.qualifications)) form.qualifications_str = form.qualifications.join(', ');
      if (Array.isArray(form.special_identities)) form.special_identities_str = form.special_identities.join(', ');
      if (Array.isArray(form.professional_titles)) form.professional_titles_str = form.professional_titles.join(', ');
      if (Array.isArray(form.skill_certificates)) form.skill_certificates_str = form.skill_certificates.join(', ');
      this.profilePage.editForm = form;
      this.profilePage.editing = true;
    },

    cancelEdit() {
      this.profilePage.editing = false;
      this.profilePage.editForm = {};
    },

    async saveProfile() {
      const p = this.profilePage.activeProfile;
      if (!p) return;
      const userType = this.auth.userType || 'individual';
      const body = this._buildUpdateBody(this.profilePage.editForm, userType);
      this.profilePage.saving = true;
      try {
        const endpoint = userType === 'enterprise'
          ? '/enterprises/' + encodeURIComponent(p.enterprise_id)
          : '/individuals/' + encodeURIComponent(p.individual_id);
        await api(endpoint, { method: 'PUT', body });
        this.toast('画像已保存', 'success');
        this.profilePage.editing = false;
        // 刷新画像数据
        await this.loadProfilePage();
      } catch (e) {
        this.toast('保存失败：' + e.message, 'error');
      } finally {
        this.profilePage.saving = false;
      }
    },

    /** 由编辑表单（含 _str 临时字段）构建后端 PUT body，按用户类型过滤可写字段。
     *  个人主页 saveProfile 与匹配视图 saveMatchProfile 共用，避免重复造轮子。
     *  企业仅补充字段可写（工商同步字段后端不接受）；个人全字段可选。 */
    _buildUpdateBody(f, userType) {
      const body = {};
      const hasNum = v => v !== '' && v != null;
      if (userType === 'enterprise') {
        if (f.revenue_estimate) body.revenue_estimate = f.revenue_estimate;
        if (hasNum(f.employee_count)) body.employee_count = Number(f.employee_count);
        if (f.scale_level) body.scale_level = f.scale_level;
        if (f.qualifications_str) body.qualifications = f.qualifications_str.split(/[,，]/).map(x => x.trim()).filter(Boolean);
        if (hasNum(f.invention_patents)) body.invention_patents = Number(f.invention_patents);
        if (f.rd_ratio) body.rd_ratio = f.rd_ratio;
        if (f.business_scope_detail) body.business_scope_detail = f.business_scope_detail;
      } else {
        if (f.name) body.name = f.name;
        if (f.gender) body.gender = f.gender;
        if (hasNum(f.age)) body.age = Number(f.age);
        if (f.hukou_region_code) body.hukou_region_code = f.hukou_region_code;
        if (f.hukou_region_name) body.hukou_region_name = f.hukou_region_name;
        if (f.current_region_code) body.current_region_code = f.current_region_code;
        if (f.current_region_name) body.current_region_name = f.current_region_name;
        if (f.education) body.education = f.education;
        if (f.graduation_school) body.graduation_school = f.graduation_school;
        if (f.major) body.major = f.major;
        if (f.employment_status) body.employment_status = f.employment_status;
        if (f.employer_name) body.employer_name = f.employer_name;
        if (hasNum(f.monthly_income)) body.monthly_income = Number(f.monthly_income);
        if (hasNum(f.annual_income)) body.annual_income = Number(f.annual_income);
        if (hasNum(f.social_security_years)) body.social_security_years = Number(f.social_security_years);
        if (f.marital_status) body.marital_status = f.marital_status;
        if (f.housing_type) body.housing_type = f.housing_type;
        if (f.has_house_in_city) body.has_house_in_city = true;
        if (f.special_identities_str) body.special_identities = f.special_identities_str.split(/[,，]/).map(x => x.trim()).filter(Boolean);
        if (f.professional_titles_str) body.professional_titles = f.professional_titles_str.split(/[,，]/).map(x => x.trim()).filter(Boolean);
        if (f.has_children) body.has_children = true;
      }
      return body;
    },

    /** 把匹配表单当前内容保存回个人主页画像（登录态，需已绑定画像）。
     *  「开始匹配」本身不写库——此按钮才是同步入口，匿名手填匹配行为不变。 */
    async saveMatchProfile() {
      const id = this.form.boundProfileId;
      if (!id) { this.toast('未绑定个人主页画像，无法保存', 'error'); return; }
      // 存回目标类型 = 绑定画像的真实类型（ID 前缀 ent_/ind_），即 PUT 的真实目标。
      const userType = id.startsWith('ent_') ? 'enterprise' : 'individual';
      // 拦截跨类型探索性匹配：用户把匹配类型切成了与绑定画像不同的类型
      // （如个人账户绑个人画像却切到企业匹配，且 lookup 把企业名写进了 form.profile.name）。
      // 此时表单数据类型与画像不符，强行保存会把脏数据（企业名→姓名）写进画像 → 必须拒绝。
      if (this.form.user_type !== userType) {
        this.toast(`当前为${this.form.user_type === 'enterprise' ? '企业' : '个人'}探索性匹配，` +
          `与您绑定的${userType === 'enterprise' ? '企业' : '个人'}画像类型不符，无法保存`, 'error');
        return;
      }
      const body = this._buildUpdateBody(this.form.profile, userType);
      if (!Object.keys(body).length) { this.toast('没有可保存的字段', 'error'); return; }
      this.loading.saveMatch = true;
      try {
        const endpoint = userType === 'enterprise'
          ? '/enterprises/' + encodeURIComponent(id)
          : '/individuals/' + encodeURIComponent(id);
        await api(endpoint, { method: 'PUT', body });
        this.toast('已保存到个人主页画像', 'success');
      } catch (e) {
        this.toast('保存失败：' + e.message, 'error');
      } finally {
        this.loading.saveMatch = false;
      }
    },

    async createProfile() {
      const userType = this.auth.userType || 'individual';
      this.profilePage.loading = true;
      try {
        const body = { name: this.auth.name || '' };
        let created;
        if (userType === 'enterprise') {
          created = await api('/enterprises', { method: 'POST', body });
        } else {
          created = await api('/individuals', { method: 'POST', body });
        }
        // 直接用返回数据，跳过二次请求
        this.profilePage.profiles = [created];
        this.profilePage.activeProfile = created;
        this.profilePage.loading = false;
        this.startEdit();
        this.toast('画像已创建，请完善信息', 'success');
      } catch (e) {
        console.error('createProfile error', e);
        this.toast('创建失败：' + e.message, 'error');
        this.profilePage.loading = false;
      }
    },

    /** 调用博查 AI 拉取企业工商信息（信用代码优先，其次名称），弹出预览。
     *  查不到不报错，提示用户手填。 */
    async lookupEnterprise() {
      const name = (this.form.profile.name || '').trim();
      const creditCode = (this.form.profile.credit_code || '').trim();
      if (!name && !creditCode) {
        this.toast('请先填写企业名称或信用代码', 'error');
        return;
      }
      this.loading.lookup = true;
      try {
        const params = new URLSearchParams();
        if (creditCode) params.set('credit_code', creditCode);
        else params.set('name', name);
        const res = await api('/enterprises/lookup?' + params.toString());
        if (!res.found) {
          this.toast('未查到该企业的工商信息，请手动填写', 'info');
          return;
        }
        this.lookupResult = res;
        this.showLookupModal = true;
      } catch (e) {
        this.toast('拉取失败：' + e.message, 'error');
      } finally {
        this.loading.lookup = false;
      }
    },

    /** 把预览的工商信息回填到匹配表单（数组字段转逗号分隔字符串）。 */
    applyLookup() {
      const r = this.lookupResult;
      if (!r) { this.showLookupModal = false; return; }
      const p = this.form.profile;
      if (r.name) p.name = r.name;
      if (r.credit_code) p.credit_code = r.credit_code;
      if (r.legal_rep) p.legal_rep = r.legal_rep;
      if (r.reg_capital != null) p.reg_capital = r.reg_capital;
      if (r.establish_date) p.establish_date = r.establish_date;
      if (r.operating_years != null) p.operating_years = r.operating_years;
      if (r.reg_address) p.reg_address = r.reg_address;
      if (r.industry_name) p.industry_name = r.industry_name;
      if (r.industry_tags && r.industry_tags.length) p.industry_tags_str = r.industry_tags.join(',');
      if (r.business_scope) p.business_scope_detail = r.business_scope;
      // 补充字段（规模/资质/员工/营收）：博查能拉到，一并填入供用户确认
      if (r.scale_level) p.scale_level = r.scale_level;
      if (r.qualifications && r.qualifications.length) p.qualifications_str = r.qualifications.join(',');
      if (r.employee_count != null) p.employee_count = r.employee_count;
      if (r.revenue_estimate) p.revenue_estimate = r.revenue_estimate;
      this.showLookupModal = false;
      this.toast('已填入工商信息，请核对', 'success');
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

    /** 安全 join：数组不存在或为空时返回 fallback（Alpine 不支持 ?. 语法） */
    safeJoin(arr, sep) {
      return (arr && arr.length) ? arr.join(sep) : '—';
    },
  };
}

// 暴露给 Alpine 的 x-data="app()"
window.app = app;
