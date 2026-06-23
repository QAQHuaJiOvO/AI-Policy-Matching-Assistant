# AI+政策助手 - 轻量化技术设计文档 v2.0

> 版本：v2.1 (轻量化 + LangGraph Agent)  ·  日期：2026-06-10  ·  范围：惠企政策 + 个人政策双覆盖

---

## 目录

- [一、系统概述](#一系统概述)
- [二、总体架构（轻量化）](#二总体架构轻量化)
- [三、双用户体系](#三双用户体系)
- [四、模块01：政策采集](#四模块01政策采集)
- [五、模块02：政策拆解](#五模块02政策拆解)
- [六、模块03：用户画像](#六模块03用户画像)
- [七、模块04：AI匹配引擎](#七模块04ai匹配引擎)
- [八、对话Agent设计（LangGraph）](#八对话agent设计langgraph)
- [九、数据库设计](#九数据库设计)
- [十、API设计](#十api设计)
- [十一、项目代码结构](#十一项目代码结构)
- [十二、关键实现要点](#十二关键实现要点)

---

## 一、系统概述

### 1.1 项目背景

面向**企业**和**个人**两类用户，帮助其自动发现、理解、匹配与自身相关的政府政策，覆盖：

- **惠企政策**：补贴、税收优惠、资质认定、项目申报、贷款贴息等
- **个人政策**：社保补贴、住房保障、人才补贴、教育资助、创业扶持、医疗救助等

### 1.2 用户痛点

| 用户类型 | 痛点 |
|----------|------|
| 企业 | 政策找不到、看不懂、不知道自己符合哪些、错过申报窗口 |
| 个人 | 不知道有这项政策、不知道自己是否符合条件、流程不清晰 |

### 1.3 核心业务流程

```
政策采集 → AI拆解结构化 → 用户画像 → AI匹配 → 推荐/提醒
```

### 1.4 设计原则

| 原则 | 说明 |
|------|------|
| **轻量化** | 去掉 Airflow/Celery/ES/OSS，保留 PG + Milvus 核心，通过 FastAPI 直接调度 |
| **双用户** | 企业和个人并重，统一匹配引擎，差异化画像 |
| **懒填写** | 主动提醒完善信息，但不强制；企业数据通过API自动同步 |
| **可解释** | 每条匹配附带匹配依据和原文引用 |

---

## 二、总体架构（轻量化）

### 2.1 架构分层

```
┌────────────────────────────────────────────────────┐
│  应用层：政策推荐 / 问答 / 提醒 / 用户画像管理       │
├────────────────────────────────────────────────────┤
│  API层：FastAPI (RESTful)                            │
├────────────────────────────────────────────────────┤
│  AI层：政策拆解 LLM / 匹配评估 LLM / Embedding       │
├────────────────────────────────────────────────────┤
│  采集层：政府网站爬虫 / 付费API / 企业信息API        │
├────────────────────────────────────────────────────┤
│  存储层：PostgreSQL(主数据) / Milvus(向量)           │
└────────────────────────────────────────────────────┘
```

### 2.2 技术选型

| 层级 | 组件 | 选型 | 说明 |
|------|------|------|------|
| API框架 | FastAPI | Python 异步 |
| 主数据库 | PostgreSQL | JSONB存储拆解结果，ARRAY存储标签 |
| 向量库 | Milvus | 政策/企业/个人向量相似度检索 |
| 全文搜索 | PostgreSQL FTS | 用 `tsvector` 替代 ES |
| 缓存 | Redis | 热点数据缓存 |
| AI拆解 | Qwen-Plus | 政策文本理解 |
| AI匹配 | DeepSeek-V3 | 精细匹配评估 |
| Embedding | text-embedding-v3 | 1024维向量 |
| 爬虫 | httpx + BS4 | 政府网站采集 |
| 企业信息API | 企查查/天眼查API | 自动同步工商数据 |

### 2.3 与原版对比（精简了什么）

| 原组件 | 精简方案 | 原因 |
|--------|----------|------|
| Airflow + Celery | FastAPI 直接调用 + APScheduler | 去掉任务调度复杂度，按需触发 |
| Elasticsearch | PostgreSQL Full Text Search | 减少部署组件，PG FTS够用 |
| OSS / MinIO | 不存储文件，只存原文文本 | 政策原文直接存 PG TEXT |
| MongoDB | 去掉 | 原文存 PG 即可 |
| Kafka | 去掉 | 不需要消息队列 |

---

## 三、双用户体系

### 3.1 用户类型

```
┌─────────────────────────────────────────────────┐
│                   User (基础用户)                 │
├─────────────────────────────────────────────────┤
│ id / name / phone / region_code / user_type      │
│ profile_completeness (画像完整度)                 │
│ profile_remind_at (提醒完善信息的时间)             │
└──────────────┬──────────────────────────────────┘
               │ 1对1继承
    ┌──────────┴──────────┐
    ▼                     ▼
┌─────────────┐   ┌─────────────┐
│ Enterprise  │   │  Individual │
│ (企业用户)   │   │ (个人用户)   │
└─────────────┘   └─────────────┘
```

### 3.2 企业信息 Schema

```yaml
Enterprise:
  enterprise_id: "ent_xxx"
  user_id: "usr_xxx"                   # 关联基础用户
  credit_code: "91350000587536669K"    # 统一社会信用代码
  name: "宁德时代新能源科技股份有限公司"

  # 自动同步字段（通过API获取，用户无需填写）
  auto_synced:
    legal_rep: "曾毓群"
    reg_capital: 10000000000           # 元
    establish_date: "2011-12-16"
    operating_years: 14
    status: "active"
    reg_address: "福建省宁德市..."
    industry_code: "C3841"             # GB/T 4754
    industry_name: "锂离子电池制造"
    industry_tags: ["新能源", "动力电池"]

  # 用户可补充/修正字段
  user_filled:
    revenue_estimate: "50亿-100亿"      # 用户补充
    employee_count: 5000               # 用户补充
    scale_level: "大型企业"
    is_above_designated: true          # 是否规上企业
    qualifications:                    # 资质（用户确认+系统识别）
      - "高新技术企业"
      - "专精特新小巨人"
    invention_patents: 1800            # 用户补充
    rd_ratio: "5-8%"                   # 研发投入占比
    business_scope_detail: "..."       # 用户补充经营细节

  # 匹配用向量
  vector_id: "vec_ent_xxx"
  summary_text: "宁德时代，福建宁德，主营锂离子电池..."
  last_synced_at: "2026-06-10"
  data_source: "api"                   # api / manual
```

### 3.3 个人信息 Schema

```yaml
Individual:
  individual_id: "ind_xxx"
  user_id: "usr_xxx"

  # 基础信息（用户填写）
  name: "张三"
  id_card_hash: "sha256:xxx..."        # 脱敏存储
  gender: "男"
  birth_date: "1990-05-15"
  age: 36

  # 地域
  hukou_region_code: "350100"          # 户籍地
  hukou_region_name: "福建省福州市"
  hukou_type: "城镇"                   # 城镇/农村
  current_region_code: "350100"        # 当前居住地
  current_region_name: "福建省福州市"

  # 学历/技能
  education: "本科"                    # 初中/高中/大专/本科/硕士/博士
  graduation_school: "厦门大学"
  graduation_year: 2012
  major: "计算机科学"
  degrees: ["学士"]
  professional_titles: ["中级工程师"]  # 职称
  skill_certificates: ["PMP", "软考高级"]

  # 就业状态
  employment_status: "employed"        # employed/unemployed/self_employed/student/retired
  employer_name: "XX科技有限公司"      # 在职时填写
  employer_type: "民营企业"             # 国企/民企/外企/机关事业
  occupation: "软件工程师"
  monthly_income: 15000                # 月收入(元)
  annual_income: 180000                # 年收入(元)
  social_security_years: 12            # 社保缴纳年限

  # 家庭情况
  marital_status: "已婚"
  dependents_count: 1                  # 抚养人数(子女/老人)
  has_children: true
  children_count: 1
  children_ages: [3]                   # 子女年龄

  # 住房情况
  housing_type: "rent"                 # own(自有)/rent(租房)/other
  has_house_in_city: false             # 在工作城市是否有房
  housing_area: null

  # 特殊身份
  special_identities:
    - "应届毕业生"                     # 应届生/退役军人/残疾人/低保户/海归/农民工
    # (可选，用于匹配专项政策)

  # 补充信息
  other_info: "有3年创业经历..."

  # 匹配用
  vector_id: "vec_ind_xxx"
  summary_text: "张三，36岁，本科，福州，软件工程师，月收入1.5万..."
```

### 3.4 用户信息完善引导

```
用户首次登录/注册
    │
    ▼
┌──────────────────────────────────────────────────┐
│  信息完善引导（非强制）                            │
│                                                   │
│  1. 选择用户类型: [企业] [个人]                    │
│                                                   │
│  企业流程:                                         │
│    → 输入企业名称或信用代码                         │
│    → 系统自动拉取工商信息(企查查API)                │
│    → 展示已获取信息，提示补充关键项                 │
│      (行业细分、规模、资质等)                       │
│    → 可随时跳过，后续提醒补充                       │
│                                                   │
│  个人流程:                                         │
│    → 引导填写基础信息(地域/学历/就业/住房)           │
│    → 每填写一项显示匹配政策增加数量                 │
│    → 可随时跳过，后续提醒补充                       │
│                                                   │
│  2. 画像完整度显示: █████░░░░░ 50%                │
│     "完善信息可匹配更多政策"                        │
│                                                   │
│  3. 设置提醒频率: 每日/每周/按需                   │
└──────────────────────────────────────────────────┘
```

**信息完善提醒策略**：
- 新用户：首次登录后 1h 提醒
- 未完成：每 24h 站内提醒，最多 3 次
- 用户提问时：自动带上已有画像信息，无需重复填写
- 用户输入问题包含个人信息时：自动更新画像（如"我刚从北京搬到上海"）

---

## 四、模块01：政策采集

### 4.1 政策数据源分类

| 政策类型 | 数据源 | 采集方式 | 更新频率 |
|----------|--------|----------|----------|
| **惠企-国家级** | 国务院/工信部/科技部/财政部 | httpx + BS4 | 日更 |
| **惠企-地方级** | 各省市政府/工信厅/科技厅 | httpx + BS4 | 周更 |
| **个人-国家级** | 人社部/教育部/住建部/卫健委 | httpx + BS4 | 日更 |
| **个人-地方级** | 各市政府/人社局/教育局/住建局 | httpx + BS4 | 周更 |
| **补充源** | 微信公众号/第三方聚合平台 | 付费API | 日更 |

### 4.2 政策类型覆盖

#### 惠企政策分类

```yaml
enterprise_policy_types:
  - 资金补贴: [研发补贴, 设备补贴, 房租补贴, 展会补贴, 贷款贴息]
  - 税收优惠: [企业所得税减免, 增值税优惠, 研发费用加计扣除]
  - 资质认定: [高新技术企业, 专精特新, 科技型中小企业, 企业技术中心]
  - 项目申报: [重大科技专项, 产业升级, 绿色制造, 数字化转型]
  - 人才引进: [高层次人才, 人才补贴, 创业启动资金]
  - 金融支持: [科技贷款, 担保支持, 上市辅导, 产业基金]
```

#### 个人政策分类

```yaml
individual_policy_types:
  - 就业扶持: [就业补贴, 创业扶持, 失业补助, 见习补贴, 技能培训补贴]
  - 住房保障: [公租房, 购房补贴, 租房补贴, 住房公积金提取, 人才公寓]
  - 社保医保: [社保补贴, 医保报销, 养老保险补贴, 生育保险]
  - 教育资助: [助学金, 奖学金, 助学贷款, 培训补贴, 继续教育补贴]
  - 人才政策: [人才补贴, 落户政策, 安家费, 科研启动经费, 子女教育]
  - 生育福利: [生育津贴, 育儿补贴, 产假, 托育补贴]
  - 特殊群体: [退役军人补贴, 残疾人补助, 低保救助, 临时救助]
  - 税收优惠: [个税专项附加扣除, 小微企业主优惠]
```

### 4.3 采集流程（简化版）

```
政策源配置 (YAML)
    │
    ▼
┌──────────────────────────────────────┐
│ 1. 请求政策列表页                     │
│    → httpx.get(url)                  │
│    → BS4 解析标题/日期/URL            │
└────────┬─────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────┐
│ 2. 去重预检                           │
│    → PG查询: 同标题/同文号/同部门同日  │
│    → 已存在 → 跳过                    │
└────────┬─────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────┐
│ 3. 请求政策详情页                     │
│    → httpx.get(detail_url)           │
│    → BS4 提取正文                     │
│    → 清洗 HTML 标签                   │
└────────┬─────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────┐
│ 4. 写入 PostgreSQL                    │
│    → policies 表                      │
│    → status = 'pending_parse'        │
└──────────────────────────────────────┘
```

### 4.4 去重策略（简化版）

```
新政策 { title, doc_number, department, publish_date }
    │
    ├── L1: 文号精确去重
    │   doc_number 完全匹配 → 跳过
    │
    ├── L2: 标题+部门+日期去重
    │   title + department + publish_date 完全匹配 → 跳过
    │
    └── L3: 标题相似度去重 (PG全文搜索)
        to_tsvector(title) 相似度 > 0.9 → 跳过
```

---

## 五、模块02：政策拆解

### 5.1 拆解目标

将非结构化政策文本拆解为机器可读的结构化数据，区分企业政策和个人政策。

### 5.2 LLM 拆解 Prompt（企业版）

```yaml
policy_parse_prompt_enterprise:
  role: "你是政府政策分析专家，负责将惠企政策拆解为结构化条件。"
  output_fields:
    policy_type: [资金补贴, 税收优惠, 资质认定, 项目申报, 人才引进, 金融支持]
    target_audience: "enterprise"           # 标记为面向企业

    # 适用条件
    industry_scope: { included: [...], excluded: [...], description: "..." }
    region_scope: { provinces: [...], cities: [...], scope_type: "全省/全市/全国" }
    enterprise_requirements:
      registration_requirement: "注册地要求"
      scale_requirements: { revenue_min, employee_min, ... }
      qualification_requirements: ["高新技术企业", ...]
      establishment_years_min: 2
      ip_requirements: { invention_patent_min: ... }
      other_requirements: [...]

    # 支持内容
    support_content:
      type: "资金补贴"
      amount: { type: "max", max_value: 5000000, description: "..." }
      duration: "一次性/连续X年"

    # 申报信息
    application_info:
      application_deadline: "2026-09-30"
      accepting_department: "省工信厅"
      application_method: "线上/线下"
```

### 5.3 LLM 拆解 Prompt（个人版）

```yaml
policy_parse_prompt_individual:
  role: "你是政府政策分析专家，负责将面向个人的政策拆解为结构化条件。"
  output_fields:
    policy_type: [就业扶持, 住房保障, 社保医保, 教育资助, 人才政策, 生育福利, 特殊群体, 税收优惠]
    target_audience: "individual"          # 标记为面向个人

    # 适用条件
    region_scope: { provinces: [...], cities: [...], scope_type: "..." }
    personal_requirements:
      age_min: 18
      age_max: 35
      education_min: "本科"                # 最低学历要求
      employment_status: ["employed", "unemployed"]  # 就业状态要求
      hukou_requirement: "本地户籍"        # 户籍要求
      income_max: 50000                    # 最高收入限制
      social_security_years_min: 1         # 最低社保年限
      housing_requirement: "无自有住房"     # 住房要求
      special_identity: ["应届毕业生", "退役军人"]  # 特殊身份要求
      marital_status: null                 # 婚姻状况要求
      dependents_requirement: null         # 抚养要求

    # 支持内容
    support_content:
      type: "租房补贴"
      amount: { type: "monthly", value: 1500, description: "每月1500元租房补贴" }
      duration: "连续24个月"

    # 申请信息
    application_info:
      application_deadline: null           # 个人政策通常长期有效
      accepting_department: "市人社局"
      application_method: "线上/线下"
      required_materials: ["身份证", "学历证明", "劳动合同"]
```

### 5.4 拆解 Pipeline（简化版）

```
政策原文 (PG: content_text)
    │
    ▼
┌──────────────────────────────────────────┐
│ Step 1: 文本预处理                        │
│ → 清洗HTML残留，识别章节结构               │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ Step 2: LLM 结构化提取                    │
│ → 调用 Qwen-Plus (JSON Schema约束)        │
│ → 自动判断政策类型(企业/个人)              │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ Step 3: 后处理校验                        │
│ → 金额/日期格式校验                        │
│ → 枚举值校验                               │
│ → confidence < 0.5 标记人工审核            │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ Step 4: 向量化                            │
│ → 政策条件摘要 → Embedding                     │
│ → 写入 Milvus                             │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ Step 5: PG全文索引                        │
│ → 更新 policies.tsv_content (tsvector)   │
└──────────────────────────────────────────┘
```

---

## 六、模块03：用户画像

### 6.1 企业画像构建

```
用户输入企业名称/信用代码
    │
    ▼
┌──────────────────────────────────────────┐
│ Step 1: API自动同步工商数据               │
│ → 企查查/天眼查API                        │
│ → 获取: 名称、法人、资本、地址、行业等      │
│ → 写入 auto_synced 字段                   │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ Step 2: 引导用户补充关键信息               │
│ → 展示已获取数据                           │
│ → 提示补充: 营收区间、员工数、资质、专利等  │
│ → 用户可随时跳过                           │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ Step 3: 生成画像摘要 + 向量化              │
│ → 拼接 summary_text                       │
│ → Embedding → Milvus                     │
└──────────────────────────────────────────┘
```

### 6.2 个人画像构建

```
用户首次使用
    │
    ▼
┌──────────────────────────────────────────┐
│ Step 1: 引导填写基础信息                   │
│ → 地域(户籍/居住)                          │
│ → 学历/技能                               │
│ → 就业状态                                │
│ → 住房情况                                │
│ → 特殊身份(可选)                           │
│ → 用户可随时跳过                           │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ Step 2: 画像完整度计算                     │
│ → 必填字段覆盖率                           │
│ → 显示"完善信息可匹配更多政策"              │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ Step 3: 生成画像摘要 + 向量化              │
│ → 拼接 summary_text                       │
│ → Embedding → Milvus                     │
└──────────────────────────────────────────┘
```

### 6.3 画像完整度计算

```python
def calculate_completeness(profile_type: str, data: dict) -> float:
    """计算画像完整度 (0-100)"""
    if profile_type == "enterprise":
        weights = {
            "basic_info": 30,      # 工商基础信息(自动同步)
            "industry": 15,        # 行业信息
            "scale": 20,           # 规模信息
            "qualifications": 20,  # 资质荣誉
            "ip": 10,              # 知识产权
            "rd": 5,               # 研发能力
        }
    else:  # individual
        weights = {
            "region": 20,          # 地域信息
            "education": 20,       # 学历技能
            "employment": 20,      # 就业状态
            "housing": 15,         # 住房情况
            "income": 10,          # 收入信息
            "special": 10,         # 特殊身份
            "family": 5,           # 家庭情况
        }
    # 计算各维度字段填充率 × 权重
    ...
```

### 6.4 企业数据自动同步策略

| 同步内容 | 数据源 | 触发时机 |
|----------|--------|----------|
| 工商基础信息 | 企查查/天眼查API | 用户添加企业时 + 月度自动更新 |
| 资质荣誉 | 政府公示名单 + API | 周度扫描 |
| 知识产权 | 专利API | 月度扫描 |

用户无需手动填写大量工商信息，系统自动获取后用户只需补充和确认。

---

## 七、模块04：AI匹配引擎

### 7.1 统一匹配架构

```
                    ┌────────────────────────────┐
                    │     政策向量库 (Milvus)     │
                    │  企业政策向量 + 个人政策向量 │
                    └──────────────┬─────────────┘
                                   │
                    ┌──────────────┴─────────────┐
                    │      AI匹配引擎             │
                    │                             │
                    │  Step 1: 硬规则过滤          │
                    │  Step 2: 向量相似度召回      │
                    │  Step 3: LLM精细匹配        │
                    │  Step 4: 排序+解释          │
                    └──────────────┬─────────────┘
                                   │
              ┌────────────────────┴────────────────────┐
              │                                         │
    ┌─────────┴─────────┐                 ┌────────────┴───────────┐
    │  企业用户画像向量   │                 │   个人用户画像向量      │
    │  (Milvus)         │                 │   (Milvus)            │
    └───────────────────┘                 └────────────────────────┘
```

### 7.2 企业匹配规则过滤

```python
def enterprise_rule_filter(enterprise, policy) -> bool:
    """企业政策硬规则过滤"""
    # 地域
    if not region_match(enterprise.reg_address, policy.region_scope):
        return False
    # 行业
    if policy.industry_scope.included:
        if not industry_match(enterprise.industry_code, policy.industry_scope):
            return False
    # 排除行业
    if policy.industry_scope.excluded:
        if industry_excluded(enterprise.industry_code, policy.industry_scope.excluded):
            return False
    # 资质
    if policy.qualification_requirements:
        if not has_qualifications(enterprise.qualifications, policy.qualification_requirements):
            return False
    # 成立年限
    if policy.establishment_years_min:
        if enterprise.operating_years < policy.establishment_years_min:
            return False
    return True
```

### 7.3 个人匹配规则过滤

```python
def individual_rule_filter(individual, policy) -> bool:
    """个人政策硬规则过滤"""
    # 地域
    if not region_match(individual.current_region_code, policy.region_scope):
        return False
    # 年龄
    if policy.age_min and individual.age < policy.age_min:
        return False
    if policy.age_max and individual.age > policy.age_max:
        return False
    # 学历
    if policy.education_min:
        if not education_meets(individual.education, policy.education_min):
            return False
    # 就业状态
    if policy.employment_status:
        if individual.employment_status not in policy.employment_status:
            return False
    # 户籍
    if policy.hukou_requirement == "本地户籍":
        if individual.hukou_region_code != individual.current_region_code:
            return False
    # 收入上限
    if policy.income_max and individual.annual_income > policy.income_max:
        return False
    # 社保年限
    if policy.social_security_years_min:
        if individual.social_security_years < policy.social_security_years_min:
            return False
    # 住房要求
    if policy.housing_requirement == "无自有住房":
        if individual.has_house_in_city:
            return False
    # 特殊身份
    if policy.special_identity:
        if not any(i in individual.special_identities for i in policy.special_identity):
            return False
    return True
```

### 7.4 匹配触发方式

| 触发方式 | 场景 | 实现 |
|----------|------|------|
| **按需匹配** | 用户查看推荐时实时计算 | FastAPI 直接调用 |
| **增量匹配** | 新政策解析完成后 | API回调触发 |
| **用户更新匹配** | 用户完善画像后 | API回调触发 |
| **定时全量** | 每日凌晨跑批 | APScheduler 定时任务 |

### 7.5 匹配结果 Schema

```yaml
MatchResult:
  match_id: "match_xxx"
  user_id: "usr_xxx"
  user_type: "enterprise" / "individual"
  entity_id: "ent_xxx" / "ind_xxx"
  policy_id: "pol_xxx"

  match_score: 85                    # 0-100
  match_level: "高度匹配"            # 高度匹配(≥80)/中度匹配(60-79)/低度匹配(40-59)
  recommendation: "建议申报"         # 建议申报/关注申报/暂不申报

  condition_analysis:
    - condition: "行业要求"
      policy_requirement: "新能源动力电池相关产业"
      entity_status: "锂离子电池制造"
      met: true
      explanation: "企业主营锂离子电池制造，完全符合"

  support_summary: "按研发投入10%给予补贴，最高500万元"
  risk_notes: ["研发占比为推断值，建议确认"]
  application_deadline: "2026-09-30"
  days_remaining: 112
```

---

## 八、对话 Agent 设计（LangGraph）

### 8.1 为什么用 LangGraph

| 特性 | 说明 |
|------|------|
| **状态机驱动** | 对话流程天然是有状态的，LangGraph 的状态图完美适配 |
| **意图路由** | 不同意图走不同处理流（问答、匹配、信息更新等） |
| **记忆管理** | 内置短期/长期记忆，无需自己维护对话历史 |
| **工具调用** | 匹配引擎、画像同步等可封装为 Tool，Agent 按需调用 |
| **可视化** | LangGraph 支持状态图可视化，方便调试和审查 |

### 8.2 Agent 架构

```
用户输入
    │
    ▼
┌──────────────────────────────────────────────┐
│              Agent State                      │
│  messages: List[BaseMessage]                  │
│  user_id: str                                 │
│  intent: str                                  │
│  extracted_info: dict                         │
│  matched_policies: list                       │
│  profile_updated: bool                        │
└────────────────────┬─────────────────────────┘
                     │
    ┌────────────────┴────────────────┐
    │                                 │
    ▼                                 ▼
┌───────────────┐           ┌──────────────────┐
│ IntentRouter  │ ──→ 分类  │  路由到不同Node    │
│  (LLM/Few-shot)│           │                  │
└───────┬───────┘           │                  │
        │                   │                  │
        ▼                   ▼                  ▼
  ┌──────────┐  ┌──────────────┐  ┌──────────────┐
  │policy_qa │  │profile_match │  │profile_update│
  │ (RAG问答) │  │ (画像匹配)    │  │ (信息提取+更新)│
  └────┬─────┘  └──────┬───────┘  └──────┬───────┘
       │               │                  │
       ▼               ▼                  ▼
  ┌──────────┐  ┌──────────────┐  ┌──────────────┐
  │ QA Node  │  │ Match Node   │  │ Update Node  │
  │ 检索+回答 │  │ 匹配+解释     │  │ 更新画像+重匹配│
  └──────────┘  └──────────────┘  └──────────────┘
                     │
                     ▼
              ┌──────────────┐
              │ Response Node │
              │ 汇总+格式化    │
              │ +建议追问      │
              └──────────────┘
```

### 8.3 Agent 状态定义

```python
# app/agent/state.py
from typing import Annotated, TypedDict
from langgraph.graph.message import add_messages

class AgentState(TypedDict):
    """Agent 全局状态"""
    messages: Annotated[list, add_messages]  # 对话历史
    user_id: str                             # 当前用户ID
    user_type: str                           # enterprise / individual
    intent: str                              # 识别出的意图
    extracted_info: dict                     # 从对话中提取的画像信息
    matched_policies: list                   # 匹配到的政策列表
    profile_updated: bool                    # 画像是否已更新
    followup_questions: list                 # 建议的追问
```

### 8.4 意图分类

```python
# app/agent/nodes/intent_router.py
INTENT_PROMPT = """你是政策助手，负责识别用户意图。请判断以下消息属于哪种意图：

意图列表：
- policy_qa: 政策咨询（问政策内容、申报流程、资格解读等）
  示例："高新技术企业有什么补贴？""研发费用加计扣除怎么申请？"
- profile_match: 个人/企业匹配（问自己能申请什么政策）
  示例："我能申请什么政策？""帮我看看符合哪些补贴"
- profile_update: 信息更新/变更（更新个人信息或情况变化）
  示例："我刚搬到上海""公司营收到了10亿""我结婚了"
- policy_compare: 政策对比
  示例："A政策和B政策哪个更好？"
- progress_query: 进度查询
  示例："我的申报进度如何？""补贴什么时候到账？"
- general: 闲聊/打招呼/感谢

返回 JSON: {"intent": "...", "confidence": 0.9}"""

async def intent_router(state: AgentState) -> AgentState:
    """意图识别节点"""
    last_message = state["messages"][-1].content
    result = await llm.aintegrate(
        messages=[("system", INTENT_PROMPT), ("human", last_message)],
        response_format={"type": "json_object"}
    )
    parsed = json.loads(result)
    state["intent"] = parsed["intent"]
    return state
```

### 8.5 信息提取节点（对话中自动更新画像）

```python
# app/agent/nodes/profile_extractor.py
EXTRACT_PROMPT = """你是信息提取助手，负责从用户对话中提取画像相关信息。
用户类型：{user_type}

需要提取的字段（只提取提到的字段）：
{schema_fields}

返回 JSON，只包含有变化的字段。如果无变化返回空对象 {{}}。

示例：
用户说："我刚从北京搬到上海，在张江工作，本科毕业2年"
返回：{
  "current_region_code": "310100",
  "current_region_name": "上海市",
  "employment_region": "张江",
  "education": "本科",
  "graduation_years": 2
}"""

async def profile_extractor(state: AgentState) -> AgentState:
    """信息提取节点"""
    schema = get_user_schema_fields(state["user_type"])
    result = await llm.aintegrate(...)
    extracted = json.loads(result)
    if extracted:
        state["extracted_info"] = extracted
    return state
```

### 8.6 核心节点实现

#### 政策问答节点（RAG）

```python
# app/agent/nodes/policy_qa.py
async def policy_qa_node(state: AgentState) -> AgentState:
    """政策问答：RAG 检索 + 生成回答"""
    query = state["messages"][-1].content
    # 1. 检索相关政策
    docs = await policy_retriever.search(query, top_k=5)
    # 2. 构建上下文（含用户画像）
    profile = await get_user_profile(state["user_id"])
    context = build_rag_context(docs, profile)
    # 3. 生成回答
    answer = await llm.generate_answer(query, context)
    # 4. 更新消息
    state["messages"].append(AIMessage(content=answer))
    return state
```

#### 画像匹配节点

```python
# app/agent/nodes/profile_match.py
async def profile_match_node(state: AgentState) -> AgentState:
    """匹配用户符合的政策"""
    profile = await get_user_profile(state["user_id"])
    pipeline = MatchPipeline()
    results = await pipeline.match(profile)
    # 格式化为对话友好的输出
    formatted = format_match_results(results)
    state["matched_policies"] = results
    state["messages"].append(AIMessage(content=formatted))
    return state
```

#### 画像更新节点

```python
# app/agent/nodes/profile_update.py
async def profile_update_node(state: AgentState) -> AgentState:
    """更新用户画像并触发重新匹配"""
    if state.get("extracted_info"):
        await update_user_profile(
            state["user_id"],
            state["extracted_info"]
        )
        state["profile_updated"] = True
        # 可选：更新后立即触发匹配
        pipeline = MatchPipeline()
        results = await pipeline.match(state["user_id"])
        state["matched_policies"] = results
        state["messages"].append(
            AIMessage(content="已更新您的信息，以下是最新匹配的政策...")
        )
    return state
```

#### 回复汇总节点

```python
# app/agent/nodes/response_node.py
async def response_node(state: AgentState) -> AgentState:
    """生成最终回复：回答 + 匹配结果 + 建议追问"""
    # 生成建议追问
    followups = await generate_followups(
        state["messages"],
        state["matched_policies"],
        state["intent"]
    )
    state["followup_questions"] = followups
    return state
```

### 8.7 LangGraph 状态图构建

```python
# app/agent/graph.py
from langgraph.graph import StateGraph, END
from app.agent.state import AgentState

def build_agent_graph():
    """构建 Agent 状态图"""
    graph = StateGraph(AgentState)

    # 添加节点
    graph.add_node("intent_router", intent_router)
    graph.add_node("policy_qa", policy_qa_node)
    graph.add_node("profile_match", profile_match_node)
    graph.add_node("profile_update", profile_update_node)
    graph.add_node("response", response_node)

    # 入口
    graph.set_entry_point("intent_router")

    # 条件路由
    def route_by_intent(state):
        intent = state["intent"]
        if intent == "policy_qa":
            return "policy_qa"
        elif intent == "profile_match":
            return "profile_match"
        elif intent == "profile_update":
            return "profile_update"
        else:
            return "response"  # 闲聊等直接回复

    graph.add_conditional_edges(
        "intent_router",
        route_by_intent,
        {
            "policy_qa": "policy_qa",
            "profile_match": "profile_match",
            "profile_update": "profile_update",
            "response": "response",
        }
    )

    # 所有节点执行后汇总到 response
    graph.add_edge("policy_qa", "response")
    graph.add_edge("profile_match", "response")
    graph.add_edge("profile_update", "response")

    # 结束
    graph.add_edge("response", END)

    return graph.compile()

# 编译后的图
agent = build_agent_graph()
```

### 8.8 Agent API 调用方式

```python
# app/api/v1/chat.py
from app.agent.graph import agent

@router.post("/api/v1/chat")
async def chat(request: ChatRequest):
    """对话 API"""
    # 加载用户信息
    user = await get_user(request.user_id)
    
    # 调用 LangGraph Agent
    result = await agent.ainvoke({
        "messages": [("human", request.message)],
        "user_id": request.user_id,
        "user_type": user.user_type,
        "intent": None,
        "extracted_info": {},
        "matched_policies": [],
        "profile_updated": False,
        "followup_questions": [],
    })

    return {
        "session_id": request.session_id,
        "answer": result["messages"][-1].content,
        "matched_policies": result.get("matched_policies", []),
        "profile_updated": result.get("profile_updated", False),
        "followup_questions": result.get("followup_questions", []),
    }
```

### 8.9 对话记忆管理

```python
# app/agent/memory.py
from langchain_core.chat_history import BaseChatMessageHistory
from app.core.redis_client import redis

class RedisChatHistory(BaseChatMessageHistory):
    """Redis 存储对话历史"""
    def __init__(self, session_id: str, ttl: int = 86400 * 7):
        self.session_id = session_id
        self.key = f"chat_history:{session_id}"
        self.ttl = ttl

    @property
    def messages(self):
        data = redis.lrange(self.key, 0, -1)
        return [json.loads(d) for d in data]

    def add_message(self, message):
        redis.rpush(self.key, message.json())
        redis.expire(self.key, self.ttl)

    def clear(self):
        redis.delete(self.key)
```

### 8.10 LangGraph 工具调用（可选扩展）

将匹配引擎、画像同步等封装为 LangChain Tool，Agent 可按需调用：

```python
# app/agent/tools.py
from langchain_core.tools import tool

@tool
def match_policies(user_id: str) -> str:
    """匹配用户符合的政策"""
    results = match_engine.match(user_id)
    return format_results(results)

@tool
def update_profile(user_id: str, info: dict) -> str:
    """更新用户画像"""
    update_user_profile(user_id, info)
    return "画像已更新"

# 注册到 Agent
agent = create_openai_functions_agent(
    llm,
    prompt,
    [match_policies, update_profile, ...]
)
```

---

## 九、数据库设计

### 9.1 PostgreSQL 表结构

#### 9.1.1 用户基础表

```sql
CREATE TABLE users (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(100),
    phone VARCHAR(20),
    region_code VARCHAR(10),
    user_type VARCHAR(20) NOT NULL,       -- 'enterprise' / 'individual'
    profile_completeness INT DEFAULT 0,   -- 0-100
    profile_remind_at TIMESTAMP,
    last_login_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);
```

#### 9.1.2 政策表

```sql
CREATE TABLE policies (
    policy_id VARCHAR(64) PRIMARY KEY,
    title VARCHAR(500) NOT NULL,
    doc_number VARCHAR(100),
    department VARCHAR(200),
    publish_date DATE,
    effective_date DATE,
    expiry_date DATE,
    level VARCHAR(20),                    -- 国家级/省级/市级/区县级
    region_code VARCHAR(10),
    region_name VARCHAR(100),
    source_url VARCHAR(500),
    content_text TEXT,

    -- AI拆解结果
    parse_result JSONB,
    parse_status VARCHAR(20) DEFAULT 'pending',
    parse_confidence DECIMAL(3,2),
    parsed_at TIMESTAMP,
    parse_model VARCHAR(50),

    -- 标签和分类
    target_audience VARCHAR(20),          -- 'enterprise' / 'individual'
    policy_types VARCHAR(20)[],
    tags VARCHAR(50)[],
    status VARCHAR(20) DEFAULT 'active',

    -- 全文搜索
    tsv_content tsvector,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_policies_target ON policies(target_audience);
CREATE INDEX idx_policies_region ON policies(region_code);
CREATE INDEX idx_policies_status ON policies(status);
CREATE INDEX idx_policies_types ON policies USING GIN(policy_types);
CREATE INDEX idx_policies_tsv ON policies USING GIN(tsv_content);

-- 全文搜索触发器
CREATE TRIGGER policies_tsv_trigger
    BEFORE INSERT OR UPDATE ON policies
    FOR EACH ROW EXECUTE FUNCTION
    tsvector_update_trigger(tsv_content, 'pg_catalog.chinese', title, content_text);
```

#### 9.1.3 企业表

```sql
CREATE TABLE enterprises (
    enterprise_id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(64) REFERENCES users(id),
    credit_code VARCHAR(50) UNIQUE,
    name VARCHAR(300) NOT NULL,

    -- 自动同步字段
    legal_rep VARCHAR(100),
    reg_capital BIGINT,
    establish_date DATE,
    operating_years INT,
    reg_address TEXT,
    industry_code VARCHAR(20),
    industry_name VARCHAR(200),
    industry_tags VARCHAR(50)[],

    -- 用户补充字段
    revenue_estimate VARCHAR(50),
    employee_count INT,
    scale_level VARCHAR(20),
    is_above_designated BOOLEAN,
    qualifications VARCHAR(100)[],
    invention_patents INT,
    rd_ratio VARCHAR(20),
    business_scope_detail TEXT,

    -- 匹配用
    vector_id VARCHAR(64),
    summary_text TEXT,

    -- 同步信息
    last_synced_at TIMESTAMP,
    data_source VARCHAR(20),              -- 'api' / 'manual'

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_enterprises_user ON enterprises(user_id);
CREATE INDEX idx_enterprises_region ON enterprises(LEFT(reg_address, 10));
CREATE INDEX idx_enterprises_industry ON enterprises(industry_code);
```

#### 9.1.4 个人表

```sql
CREATE TABLE individuals (
    individual_id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(64) REFERENCES users(id),

    -- 基础信息
    name VARCHAR(100),
    id_card_hash VARCHAR(100),            -- SHA256脱敏
    gender VARCHAR(10),
    birth_date DATE,
    age INT,

    -- 地域
    hukou_region_code VARCHAR(10),
    hukou_region_name VARCHAR(100),
    hukou_type VARCHAR(20),               -- 城镇/农村
    current_region_code VARCHAR(10),
    current_region_name VARCHAR(100),

    -- 学历/技能
    education VARCHAR(20),
    graduation_school VARCHAR(200),
    graduation_year INT,
    major VARCHAR(100),
    professional_titles VARCHAR(100)[],
    skill_certificates VARCHAR(100)[],

    -- 就业状态
    employment_status VARCHAR(30),
    employer_name VARCHAR(300),
    employer_type VARCHAR(30),
    occupation VARCHAR(100),
    monthly_income INT,
    annual_income INT,
    social_security_years INT,

    -- 家庭情况
    marital_status VARCHAR(20),
    dependents_count INT,
    has_children BOOLEAN,
    children_count INT,

    -- 住房情况
    housing_type VARCHAR(20),             -- own/rent/other
    has_house_in_city BOOLEAN,

    -- 特殊身份
    special_identities VARCHAR(50)[],

    -- 其他
    other_info TEXT,

    -- 匹配用
    vector_id VARCHAR(64),
    summary_text TEXT,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_individuals_user ON individuals(user_id);
CREATE INDEX idx_individuals_region ON individuals(current_region_code);
CREATE INDEX idx_individuals_employment ON individuals(employment_status);
CREATE INDEX idx_individuals_education ON individuals(education);
```

#### 9.1.5 匹配结果表

```sql
CREATE TABLE match_results (
    match_id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(64) REFERENCES users(id),
    entity_id VARCHAR(64),                -- enterprise_id 或 individual_id
    policy_id VARCHAR(64) REFERENCES policies(policy_id),

    match_score INT,
    match_level VARCHAR(20),
    recommendation VARCHAR(20),
    condition_analysis JSONB,
    support_summary TEXT,
    risk_notes TEXT[],

    application_deadline DATE,
    days_remaining INT,

    notified BOOLEAN DEFAULT FALSE,
    notified_at TIMESTAMP,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_matches_user ON match_results(user_id);
CREATE INDEX idx_matches_entity ON match_results(entity_id);
CREATE INDEX idx_matches_score ON match_results(match_score DESC);
```

#### 9.1.6 提醒表

```sql
CREATE TABLE notifications (
    notification_id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(64) REFERENCES users(id),
    type VARCHAR(30),                     -- new_policy / deadline_warning / profile_remind
    title VARCHAR(300),
    content TEXT,
    related_policy_id VARCHAR(64),
    related_match_id VARCHAR(64),
    priority VARCHAR(10),                 -- high / medium / low
    status VARCHAR(20) DEFAULT 'pending',
    channel VARCHAR(20),                  -- in_app / email / sms
    sent_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_notifications_user ON notifications(user_id);
CREATE INDEX idx_notifications_status ON notifications(status);
```

### 9.2 Milvus 集合设计

```python
# 政策向量集合
policy_collection_schema = {
    "fields": [
        {"name": "policy_id", "type": "VARCHAR", "max_length": 64, "is_primary": True},
        {"name": "vector", "type": "FLOAT_VECTOR", "dim": 1024},
        {"name": "title", "type": "VARCHAR", "max_length": 500},
        {"name": "target_audience", "type": "VARCHAR", "max_length": 20},  # enterprise/individual
        {"name": "level", "type": "VARCHAR", "max_length": 20},
        {"name": "region_code", "type": "VARCHAR", "max_length": 10},
        {"name": "policy_types", "type": "VARCHAR", "max_length": 200},    # JSON数组
        {"name": "status", "type": "VARCHAR", "max_length": 20},
        {"name": "expiry_date", "type": "VARCHAR", "max_length": 10},
    ]
}

# 企业向量集合
enterprise_collection_schema = {
    "fields": [
        {"name": "enterprise_id", "type": "VARCHAR", "max_length": 64, "is_primary": True},
        {"name": "vector", "type": "FLOAT_VECTOR", "dim": 1024},
        {"name": "name", "type": "VARCHAR", "max_length": 300},
        {"name": "region_code", "type": "VARCHAR", "max_length": 10},
        {"name": "industry_code", "type": "VARCHAR", "max_length": 20},
    ]
}

# 个人向量集合
individual_collection_schema = {
    "fields": [
        {"name": "individual_id", "type": "VARCHAR", "max_length": 64, "is_primary": True},
        {"name": "vector", "type": "FLOAT_VECTOR", "dim": 1024},
        {"name": "name", "type": "VARCHAR", "max_length": 100},
        {"name": "region_code", "type": "VARCHAR", "max_length": 10},
        {"name": "employment_status", "type": "VARCHAR", "max_length": 30},
        {"name": "education", "type": "VARCHAR", "max_length": 20},
    ]
}
```

---

## 十、API设计

### 10.1 核心 API 列表

| API | 方法 | 路径 | 说明 |
|-----|------|------|------|
| **用户** |
| 用户注册 | POST | `/api/v1/users/register` | 创建用户 |
| 获取用户信息 | GET | `/api/v1/users/me` | 当前用户信息 |
| **企业** |
| 添加企业 | POST | `/api/v1/enterprises` | 输入名称/信用代码，自动同步 |
| 企业画像 | GET | `/api/v1/enterprises/{id}` | 获取企业画像 |
| 更新企业 | PUT | `/api/v1/enterprises/{id}` | 补充/修正信息 |
| 企业政策推荐 | GET | `/api/v1/enterprises/{id}/recommendations` | 可申报政策 |
| **个人** |
| 创建个人档案 | POST | `/api/v1/individuals` | 创建个人信息 |
| 个人档案 | GET | `/api/v1/individuals/{id}` | 获取个人画像 |
| 更新个人 | PUT | `/api/v1/individuals/{id}` | 修改信息 |
| 个人政策推荐 | GET | `/api/v1/individuals/{id}/recommendations` | 可申报政策 |
| **政策** |
| 政策搜索 | GET | `/api/v1/policies` | 全文搜索 + 筛选 |
| 政策详情 | GET | `/api/v1/policies/{id}` | 含拆解结果 |
| **匹配** |
| 匹配详情 | GET | `/api/v1/matches/{id}` | 条件分析 |
| 实时匹配 | POST | `/api/v1/match/realtime` | 传入画像信息，即时匹配 |
| **问答** |
| 政策问答 | POST | `/api/v1/policies/qa` | RAG问答 |
| **对话（LangGraph Agent）** |
| 对话接口 | POST | `/api/v1/chat` | LangGraph Agent 对话（含意图识别、信息提取、匹配） |
| 对话历史 | GET | `/api/v1/chat/{session_id}/history` | 获取对话历史 |
| **提醒** |
| 获取提醒 | GET | `/api/v1/notifications` | 站内通知 |
| 标记已读 | PUT | `/api/v1/notifications/{id}/read` | 标记 |
| **画像** |
| 画像完整度 | GET | `/api/v1/profile/completeness` | 获取完整度 |
| 完善引导 | GET | `/api/v1/profile/guide` | 下一步建议 |

### 9.2 关键 API 示例

#### 添加企业（自动同步）

```
POST /api/v1/enterprises

Request:
{
  "name": "宁德时代新能源科技股份有限公司",
  "credit_code": "91350000587536669K"  // 二选一
}

Response (自动同步完成):
{
  "enterprise_id": "ent_xxx",
  "name": "宁德时代新能源科技股份有限公司",
  "auto_synced": {
    "legal_rep": "曾毓群",
    "reg_capital": 10000000000,
    "establish_date": "2011-12-16",
    "industry_code": "C3841",
    "industry_name": "锂离子电池制造",
    ...
  },
  "user_filled": {},
  "profile_completeness": 45,
  "suggestions": ["补充营收区间可匹配更多政策", "确认资质荣誉"]
}
```

#### 企业政策推荐

```
GET /api/v1/enterprises/{id}/recommendations?match_level=高度匹配&page=1&page_size=10

Response:
{
  "total": 23,
  "page": 1,
  "items": [
    {
      "match_id": "match_xxx",
      "policy_id": "pol_xxx",
      "policy_title": "关于XX产业高质量发展的若干措施",
      "match_score": 85,
      "match_level": "高度匹配",
      "recommendation": "建议申报",
      "support_summary": "按研发投入10%给予补贴，最高500万元",
      "application_deadline": "2026-09-30",
      "days_remaining": 112,
      "key_matched_conditions": ["行业: 锂离子电池制造 ✓", "资质: 高新技术企业 ✓"],
      "risk_notes": ["研发占比为推断值，建议确认"]
    }
  ]
}
```

#### 实时匹配（无需先保存画像）

```
POST /api/v1/match/realtime

Request (用户边填边匹配):
{
  "user_type": "individual",
  "profile": {
    "current_region_code": "350100",
    "education": "本科",
    "employment_status": "unemployed",
    "housing_type": "rent",
    "has_house_in_city": false
  }
}

Response:
{
  "total": 8,
  "items": [
    {
      "policy_id": "pol_xxx",
      "policy_title": "福州市高校毕业生就业补贴",
      "match_score": 92,
      "match_level": "高度匹配",
      "support_summary": "每月1500元就业补贴，最长12个月",
      "why_matched": "本科+失业状态+福州租房+无自有住房"
    }
  ],
  "profile_suggestions": ["填写社保缴纳年限可更精准匹配"]
}
```

#### 政策问答（带用户上下文）

```
POST /api/v1/policies/qa

Request:
{
  "question": "我刚毕业，在福州，能申请什么补贴？",
  "user_id": "usr_xxx",
  "top_k": 5
}

Response:
{
  "answer": "根据您的情况（应届毕业生，福州），以下政策可能适合您：\n\n1. **高校毕业生就业补贴**：每月1500元，最长12个月...\n2. **人才公寓申请**：符合条件可申请...\n\n建议先完善学历和就业状态信息以获得更精准推荐。",
  "sources": [...],
  "suggested_followups": ["就业补贴怎么申请？", "人才公寓申请条件是什么？"]
}
```

---

## 十、项目代码结构

### 10.1 目录结构

```
policy-assistant/
├── app/
│   ├── main.py                        # FastAPI 入口 + APScheduler 初始化
│   ├── config.py                      # 配置管理
│   │
│   ├── core/
│   │   ├── database.py                # SQLAlchemy 引擎
│   │   ├── milvus.py                  # Milvus 连接
│   │   ├── redis_client.py            # Redis 连接
│   │   ├── llm_client.py              # LLM调用(Qwen/DeepSeek)
│   │   ├── embedding.py               # text-embedding-v3 embedding
│   │   └── exceptions.py              # 自定义异常
│   │
│   ├── models/                        # SQLAlchemy ORM
│   │   ├── user.py                    # User模型
│   │   ├── policy.py                  # Policy模型
│   │   ├── enterprise.py              # Enterprise模型
│   │   ├── individual.py              # Individual模型
│   │   ├── match_result.py            # MatchResult模型
│   │   └── notification.py            # Notification模型
│   │
│   ├── schemas/                       # Pydantic Schema
│   │   ├── user.py
│   │   ├── policy.py
│   │   ├── enterprise.py
│   │   ├── individual.py
│   │   ├── match.py
│   │   └── notification.py
│   │
│   ├── services/
│   │   ├── crawler/                   # 政策采集
│   │   │   ├── base.py
│   │   │   ├── http_crawler.py        # httpx + BS4
│   │   │   ├── parser.py              # HTML解析
│   │   │   ├── dedup.py               # 去重
│   │   │   └── source_loader.py       # 源配置
│   │   │
│   │   ├── parser/                    # 政策拆解
│   │   │   ├── preprocessor.py        # 文本预处理
│   │   │   ├── llm_extractor.py       # LLM提取
│   │   │   ├── post_validator.py      # 后处理
│   │   │   ├── vectorizer.py          # 向量化
│   │   │   └── pipeline.py            # Pipeline编排
│   │   │
│   │   ├── profile/                   # 用户画像
│   │   │   ├── enterprise_sync.py     # 企业API同步
│   │   │   ├── completeness.py        # 完整度计算
│   │   │   ├── vectorizer.py          # 向量化
│   │   │   └── guide.py               # 完善引导
│   │   │
│   │   ├── matcher/                   # AI匹配
│   │   │   ├── enterprise_filter.py   # 企业规则过滤
│   │   │   ├── individual_filter.py   # 个人规则过滤
│   │   │   ├── vector_recall.py       # 向量召回
│   │   │   ├── llm_fine_match.py      # LLM精细匹配
│   │   │   ├── ranker.py              # 排序
│   │   │   └── pipeline.py            # 统一Pipeline
│   │   │
│   │   ├── notification/              # 通知
│   │   │   ├── generator.py           # 通知生成
│   │   │   └── profile_remind.py      # 完善信息提醒
│   │   │
│   │   └── qa/                        # RAG问答
│   │       ├── retriever.py           # 检索
│   │       ├── context_builder.py     # 上下文构建
│   │       └── answer_generator.py    # 回答生成
│   │
│   ├── agent/                         # LangGraph Agent (新增)
│   │   ├── __init__.py
│   │   ├── state.py                   # Agent 状态定义
│   │   ├── graph.py                   # LangGraph 状态图构建
│   │   ├── memory.py                  # Redis 对话记忆
│   │   ├── tools.py                   # LangChain 工具定义
│   │   └── nodes/                     # 节点实现
│   │       ├── intent_router.py       # 意图识别
│   │       ├── profile_extractor.py   # 信息提取
│   │       ├── policy_qa.py           # 政策问答
│   │       ├── profile_match.py       # 画像匹配
│   │       ├── profile_update.py      # 画像更新
│   │       └── response_node.py       # 回复汇总
│   │
│   ├── api/
│   │   ├── router.py
│   │   ├── v1/
│   │   │   ├── users.py
│   │   │   ├── enterprises.py
│   │   │   ├── individuals.py
│   │   │   ├── policies.py
│   │   │   ├── matches.py
│   │   │   ├── notifications.py
│   │   │   ├── qa.py
│   │   │   └── chat.py                # LangGraph 对话接口
│   │   └── deps.py
│   │
│   └── scheduler/                     # APScheduler 定时任务
│       ├── __init__.py
│       ├── daily_match.py             # 每日全量匹配
│       ├── daily_crawl.py             # 每日政策采集
│       └── profile_remind.py          # 画像完善提醒
│
├── configs/
│   ├── policy_sources.yaml            # 政策源配置
│   ├── prompts/                       # Prompt模板
│   │   ├── policy_parse_enterprise.yaml
│   │   ├── policy_parse_individual.yaml
│   │   ├── policy_match_enterprise.yaml
│   │   ├── policy_match_individual.yaml
│   │   └── qa_answer.yaml
│   └── regions.yaml
│
├── migrations/                        # Alembic
├── tests/
└── scripts/
    ├── seed_policies.py               # 种子政策数据
    └── init_milvus.py                 # Milvus集合初始化
```

### 10.2 Docker Compose（开发环境）

```yaml
version: "3.9"
services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: policy_assistant
      POSTGRES_USER: dev
      POSTGRES_PASSWORD: dev123
    ports: ["5432:5432"]
    volumes: [pg_data:/var/lib/postgresql/data]

  milvus:
    image: milvusdb/milvus:v2.4.0
    command: ["milvus", "run", "standalone"]
    ports: ["19530:19530"]
    volumes: [milvus_data:/var/lib/milvus]

  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]

volumes:
  pg_data:
  milvus_data:
```

### 10.3 依赖管理 (pyproject.toml)

```toml
[tool.poetry]
name = "policy-assistant"
version = "2.0.0"
description = "AI+政策助手 (轻量化)"

[tool.poetry.dependencies]
python = "^3.11"
fastapi = "^0.110.0"
uvicorn = "^0.29.0"
pydantic = "^2.6.0"
pydantic-settings = "^2.2.0"
sqlalchemy = {extras = ["asyncio"], version = "^2.0.0"}
asyncpg = "^0.29.0"
alembic = "^1.13.0"
pymilvus = "^2.4.0"
redis = "^5.0.0"
apscheduler = "^3.10.0"             # 轻量定时任务
openai = "^1.14.0"                  # LLM调用
langgraph = "^0.2.0"                # Agent 状态图框架
langchain = "^0.2.0"                # LangChain 核心
langchain-openai = "^0.1.0"         # OpenAI/兼容模型集成
langchain-core = "^0.2.0"           # 核心接口
httpx = "^0.27.0"
beautifulsoup4 = "^4.12.0"
lxml = "^5.1.0"
pyyaml = "^6.0.0"

[tool.poetry.group.dev.dependencies]
pytest = "^8.0.0"
pytest-asyncio = "^0.23.0"
```

### 10.4 FastAPI 入口

```python
# app/main.py
from fastapi import FastAPI
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动
    await init_db()
    init_milvus()
    init_scheduler()  # 启动 APScheduler
    yield
    # 关闭
    scheduler.shutdown()

app = FastAPI(title="AI+政策助手", version="2.0.0", lifespan=lifespan)
register_routers(app)
```

---

## 十一、关键实现要点

### 11.1 企业信息API同步

```python
# app/services/profile/enterprise_sync.py
class EnterpriseSyncService:
    """企业工商数据自动同步"""

    def __init__(self):
        self.api_client = QichachaAPIClient(api_key=settings.QCC_API_KEY)

    async def sync_by_name(self, name: str) -> dict:
        """按企业名称同步"""
        result = await self.api_client.search(name)
        if not result:
            raise EnterpriseNotFoundError(f"未找到企业: {name}")
        return self._map_to_enterprise(result)

    async def sync_by_credit_code(self, credit_code: str) -> dict:
        """按信用代码同步"""
        result = await self.api_client.get_detail(credit_code)
        return self._map_to_enterprise(result)

    def _map_to_enterprise(self, api_data: dict) -> dict:
        """映射API数据到Enterprise模型"""
        return {
            "legal_rep": api_data.get("legalPerson"),
            "reg_capital": parse_money(api_data.get("regCapital")),
            "establish_date": parse_date(api_data.get("startDate")),
            "reg_address": api_data.get("address"),
            "industry_code": api_data.get("industryCode"),
            "industry_name": api_data.get("industry"),
            "industry_tags": self._extract_tags(api_data.get("scope")),
            ...
        }
```

### 11.2 画像完善引导

```python
# app/services/profile/guide.py
class ProfileGuideService:
    """用户画像完善引导"""

    def get_next_steps(self, user_id: str) -> list[dict]:
        """根据当前画像完整度，返回下一步建议"""
        user = get_user(user_id)
        if user.user_type == "enterprise":
            return self._enterprise_steps(user)
        else:
            return self._individual_steps(user)

    def _enterprise_steps(self, user: User) -> list[dict]:
        ent = get_enterprise(user.id)
        steps = []
        if not ent.revenue_estimate:
            steps.append({
                "field": "revenue_estimate",
                "label": "补充营收区间",
                "benefit": "可匹配更多资金类政策",
                "priority": "high"
            })
        if not ent.qualifications:
            steps.append({
                "field": "qualifications",
                "label": "确认资质荣誉",
                "benefit": "资质是政策匹配的关键条件",
                "priority": "high"
            })
        return steps

    def _individual_steps(self, user: User) -> list[dict]:
        ind = get_individual(user.id)
        steps = []
        if not ind.employment_status:
            steps.append({
                "field": "employment_status",
                "label": "填写就业状态",
                "benefit": "就业类政策需要此信息",
                "priority": "high"
            })
        if not ind.education:
            steps.append({
                "field": "education",
                "label": "填写学历信息",
                "benefit": "人才/教育类政策需要此信息",
                "priority": "medium"
            })
        return steps
```

### 11.3 实时匹配（无需保存）

```python
# app/services/matcher/pipeline.py
class MatchPipeline:
    """统一匹配引擎"""

    async def match_realtime(self, user_type: str, profile: dict) -> MatchResponse:
        """实时匹配：用户传入画像信息，即时返回结果（不保存）"""

        # 1. 硬规则过滤
        if user_type == "enterprise":
            candidates = self._enterprise_filter(profile)
        else:
            candidates = self._individual_filter(profile)

        # 2. 向量化查询画像
        profile_vector = self.embedding.encode(self._build_summary(profile))
        vectors = self.vector_recall(profile_vector, top_k=50)

        # 3. 取交集
        candidates = intersect(candidates, vectors)

        # 4. LLM精细匹配
        results = await self.llm_match(profile, candidates)

        # 5. 排序
        results = self.ranker.sort(results)

        return MatchResponse(
            items=results,
            suggestions=self._generate_suggestions(profile)
        )
```

### 11.4 APScheduler 定时任务

```python
# app/scheduler/__init__.py
from apscheduler.schedulers.asyncio import AsyncIOScheduler

scheduler = AsyncIOScheduler()

def init_scheduler():
    """初始化定时任务"""
    # 每日凌晨2点：政策采集
    scheduler.add_job(
        daily_crawl,
        'cron', hour=2, minute=0,
        id='daily_crawl',
        replace_existing=True
    )

    # 每日凌晨3点：待解析政策拆解
    scheduler.add_job(
        parse_pending_policies,
        'cron', hour=3, minute=0,
        id='parse_pending',
        replace_existing=True
    )

    # 每日凌晨4点：全量匹配
    scheduler.add_job(
        daily_full_match,
        'cron', hour=4, minute=0,
        id='daily_match',
        replace_existing=True
    )

    # 每小时：画像完善提醒
    scheduler.add_job(
        send_profile_reminders,
        'cron', minute=0,
        id='profile_remind',
        replace_existing=True
    )

    scheduler.start()
```

### 11.5 政策去重（PG FTS）

```python
# app/services/crawler/dedup.py
class DedupService:
    """政策去重"""

    async def check_duplicate(self, title: str, doc_number: str,
                              department: str, publish_date: date) -> bool:
        # L1: 文号去重
        if doc_number:
            exists = await db.fetch_one(
                "SELECT 1 FROM policies WHERE doc_number = :dn",
                {"dn": doc_number}
            )
            if exists:
                return True

        # L2: 标题+部门+日期
        exists = await db.fetch_one("""
            SELECT 1 FROM policies
            WHERE title = :title
              AND department = :dept
              AND publish_date = :date
        """, {"title": title, "dept": department, "date": publish_date})
        if exists:
            return True

        # L3: PG全文搜索相似度
        similar = await db.fetch_all("""
            SELECT policy_id FROM policies
            WHERE ts_similarity(
                to_tsvector('chinese', :title),
                tsv_content
            ) > 0.9
            AND publish_date >= :date_from
        """, {"title": title, "date_from": publish_date - timedelta(days=7)})
        if similar:
            return True

        return False
```

---

> **文档版本**: v2.1 (轻量化 + LangGraph Agent)  ·  **更新日期**: 2026-06-10
> **核心变化 (v2.1)**:
> 1. 新增 LangGraph 对话 Agent 设计（意图路由、信息提取、记忆管理）
> 2. 新增对话 API (`POST /api/v1/chat`)，支持多轮对话+画像自动更新
> 3. 新增 `app/agent/` 代码结构
> 4. 新增 LangGraph/LangChain 依赖
