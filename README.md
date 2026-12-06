# 档案馆档架「不相邻盒」数字化抽查采样服务

用 **FastAPI + SQLite** 实现：接收单个档架按摆放顺序排列的盒号（**最多 100 盒**），
按给定盒数 `k` 从**所有不含相邻盒的组合**中等概率抽一组，返回**每盒的精确入样概率**
（分数 + 小数 + 分子分母），供 Horvitz–Thompson 回推整架错录率；
若存在**永远抽不到（入样概率为 0）的盒**，请求被退回（422）并**指出盒号与架位**；
底册支持整架换报（版本化），已发抽查单按单号重取时**永远返回发单当时的盒号与概率快照**。

---

## 1. 业务规则与数学模型

把架上盒按摆放顺序编号为位置 `1..n`（`n ≤ 100`）。合法样本是 `k` 元位置子集，
任意两个被选位置不相邻（差 ≥ 2）。

**等概率抽样的双射**：对合法组合 `x₁ < … < xₖ`（`xⱼ₊₁ ≥ xⱼ+2`），令

```
yⱼ = xⱼ − (j − 1)
```

则 `{y}` 是 `[1, n−k+1]` 的一个普通 `k` 元组合，且一一对应。
因此在 `[1, n−k+1]` 上用 `random.sample` 均匀抽 `k` 个再逆映射
`xⱼ = yⱼ + (j−1)`，即得到全部合法组合上的均匀抽样；无需枚举可能高达 `10¹⁹` 量级的组合数。

- 合法组合总数：`T = C(n−k+1, k)`（Python 大整数精确计算）。
- 第 `i` 盒的入样概率：`pᵢ = Nᵢ / T`，其中 `Nᵢ` 为包含位置 `i` 的合法组合数，
  按左右两段不相邻组合计数求和：

  ```
  L = max(0, i−2)，R = max(0, n−i−1)
  Nᵢ = Σ_{a=0..k−1} C(L−a+1, a) · C(R−(k−1−a)+1, k−1−a)
  ```

  结果以 `fractions.Fraction` 约分，响应同时给出 `"2/3"` 这样的精确文本、
  `numerator/denominator` 与展示用 `probability` 浮点。恒有 `Σ pᵢ = k`。
- **永远抽不到的盒**：当 `pᵢ = 0`（等价于包含该位的最大合法样本量 `< k`）时，
  该盒不可能出现在任何合法抽组中。典型例子：`n=3, k=2` 只有 `{1,3}`，
  第 2 位盒 `乙` 的 `p=0` → 退回并点名 `["档案盒-乙"]`。
  若 `k > ⌈n/2⌉`（如 `n=3,k=3`）则根本不存在合法组合，返回 `NO_VALID_COMBINATION`
  并告知最大可抽数 `⌈n/2⌉`。
- **回推整架错录率（Horvitz–Thompson）**：对抽中盒录入实测值 `yᵢ`
  （0/1 错录指示，或盒内错录率），则

  ```
  整架估计总量  Ŷ = Σ_{i∈样本} yᵢ / pᵢ
  整架错录率    R̂ = Ŷ / n
  ```

  服务内置 `POST /api/sampling-orders/{order_no}/ht-estimate` 直接给出精确分数结果。
  **底册允许同号盒**（同一盒号出现在多个架位），端点规则：

  - 估计一律按**发单时的抽中位置**取该位置的**精确入样概率**；底册事后换报
    不影响已发单据（仍用原单快照，盒号与位置都以原单为准）。
  - 每条观测可只填 `box_no`，也可同时填 `box_no + position`，同一请求允许混报；
    `position` 必须是原单抽中位置，且该位置原单盒号须与观测盒号一致。
  - **每个抽中位置恰好对应一条观测**：按位置（而非盒号）判重；数量配不齐、
    同号盒报超次数、盒号/位置与原单不符都会 422 并指出具体问题。
  - 只填盒号的同号盒观测若存在多种合法配法：所有配法结果相同时，**照原格式
    返回单值**（`matching="invariant"`）；结果有差异时返回**精确可达上下界**
    （`matching="bounded"`，含总量与错录率的 min/max 精确分数），并在
    `ambiguous_boxes` 中列出需要补位置的同号盒、候选位置与合法配法数。
    上下界由重排不等式直接求得（无需枚举阶乘配法），且界均可由某个合法配法达到。

---

## 2. 目录结构

```
/workspace
├── app/
│   ├── main.py        # FastAPI 路由、异常处理、生命周期
│   ├── domain.py      # 盒号校验、组合计数、精确概率、均匀抽样、HT 估计（纯标准库）
│   ├── db.py          # SQLite schema、底册版本表、抽查单快照表、仓储函数
│   ├── schemas.py     # Pydantic 请求模型（兼容 k/sample_size/count、boxes 等别名）
│   └── service.py     # 用例编排：发单快照、换报、HT 校验与计算
├── tests/
│   ├── test_domain.py # 穷举对照 + 概率/分布/边界（参数化 100+ 用例）
│   └── test_api.py    # TestClient 端到端：全流程、退回、快照、持久化、HT、Compose 校验
├── examples/
│   └── demo.sh        # 可直接试跑的端到端 curl 演示（9 个步骤）
├── Dockerfile         # python:3.12-slim，非 root 之外的标准运行镜像 + HEALTHCHECK
├── docker-compose.yml # 一键启动，端口 8000，命名卷持久化 SQLite
├── requirements.txt
├── pytest.ini
└── README.md
```

---

## 3. 用 Docker Compose 启动（推荐）

```bash
cd /workspace
docker compose up --build -d      # 构建并后台启动
docker compose logs -f            # 查看日志
docker compose ps                 # 健康状态（内置 healthcheck）
```

启动后：

- API 根信息：<http://localhost:8000/>
- 交互式 Swagger 文档：<http://localhost:8000/docs>
- ReDoc：<http://localhost:8000/redoc>
- 健康检查：<http://localhost:8000/health> → `{"status":"ok","database":"ok"}`

SQLite 数据库位于容器内 `/data/archive.db`，由命名卷 `archive-sampling-data`
持久化；`docker compose restart` / `up --build` 重建容器后，底册版本与历史抽查单仍在。
停止服务：`docker compose down`（加 `-v` 会同时删除数据卷）。

> 若宿主机没有 Docker，也可本地直接跑：
>
> ```bash
> python3 -m venv .venv && source .venv/bin/activate
> pip install -r requirements.txt
> ARCHIVE_DB=./data/archive.db python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000
> ```

---

## 4. 可试跑的 API 请求

### 4.1 一键演示脚本

服务启动后执行（脚本只用 `curl` + `python3` 做格式化）：

```bash
bash examples/demo.sh                      # 默认 http://127.0.0.1:8000
BASE_URL=http://localhost:8000 bash examples/demo.sh
```

脚本依次演示：健康检查 → 12 盒底册上报 → `k=4` 发单（固定种子可复现）→
打印每盒精确概率表 → 按单号重取 → `3 盒抽 2` 退回并点名 → 整架换报为 10 盒第 2 版 →
旧单重取快照不变 → 新底册发新单 → HT 回推整架错录率 →
**同号盒专项**：只填盒号返回精确上下界、混报自动固定、补填位置返回单值、三类负例 422。

### 4.2 手工 curl（可逐条复制）

```bash
BASE=http://localhost:8000

# (1) 整架底册上报 / 整架换报（PUT 覆盖；POST 同路径等价）
curl -X PUT "$BASE/api/shelves/SHELF-01/roster" \
  -H 'Content-Type: application/json' \
  -d '{"box_numbers":["DA-001","DA-002","DA-003","DA-004","DA-005","DA-006"]}'

# (2) 对当前底册发抽查单：k=3，可选 seed 保证可复现
curl -X POST "$BASE/api/shelves/SHELF-01/orders" \
  -H 'Content-Type: application/json' \
  -d '{"k":3,"seed":20261206}'

# (3) 也可以不登记底册，直接提交盒号发单（带 shelf_id 时会顺带登记/换报该架底册）
curl -X POST "$BASE/api/sampling-orders" \
  -H 'Content-Type: application/json' \
  -d '{"box_numbers":["A","B","C","D"],"k":2}'

# (4) 按单号重取（返回发单当时的盒号、精确概率与抽中结果快照）
curl "$BASE/api/sampling-orders/SP-20261206-XXXXXXXX"

# (5) 退回示例：3 盒抽 2，第 2 盒永远抽不到 → HTTP 422 并指出盒号
curl -i -X POST "$BASE/api/sampling-orders" \
  -H 'Content-Type: application/json' \
  -d '{"box_numbers":["档案盒-甲","档案盒-乙","档案盒-丙"],"k":2}'

# (6) 底册换报后查当前版本；列出档架 / 单据
curl "$BASE/api/shelves/SHELF-01/roster"
curl "$BASE/api/shelves"
curl "$BASE/api/sampling-orders?shelf_id=SHELF-01"

# (7) 录入抽中盒实测，回推整架错录率（需覆盖全部抽中位置；同号盒建议带 position）
curl -X POST "$BASE/api/sampling-orders/SP-20261206-XXXXXXXX/ht-estimate" \
  -H 'Content-Type: application/json' \
  -d '{"observations":[
        {"box_no":"DA-002","position":2,"misrecorded":true},
        {"box_no":"DA-004","position":4,"error_records":3,"records_checked":10},
        {"box_no":"DA-007","position":7,"value":0},
        {"box_no":"DA-009","position":9,"value":0} ]}'

# (8) 同号盒专项：底册 ["A","B","DUP","C","DUP","F"]，k=3、seed=1 抽中位置 [1,3,5]
#     两个 DUP 同号但入样概率不同（位置3=1/2、位置5=1/4）
# (8a) 只填盒号、配法不唯一 -> 精确可达上下界 + 待补位置清单
curl -X POST "$BASE/api/sampling-orders/$DUP_ORDER_NO/ht-estimate" \
  -H 'Content-Type: application/json' \
  -d '{"observations":[
        {"box_no":"A","value":1},
        {"box_no":"DUP","value":1},
        {"box_no":"DUP","value":0} ]}'
# -> matching="bounded"，estimated_total_min="10/3"、estimated_total_max="16/3"，
#    ambiguous_boxes=[{"box_no":"DUP","positions_to_fill":[3,5],"legal_matchings":"2", ...}]

# (8b) 按提示补填 position（位置与盒号须与原单一致）-> 照原格式返回单值
curl -X POST "$BASE/api/sampling-orders/$DUP_ORDER_NO/ht-estimate" \
  -H 'Content-Type: application/json' \
  -d '{"observations":[
        {"box_no":"A","position":1,"value":1},
        {"box_no":"DUP","position":3,"value":1},
        {"box_no":"DUP","position":5,"value":0} ]}'
# -> matching="unique"，estimated_total="10/3"，estimated_rate="5/9"
```

请求字段兼容别名：盒号列表可用 `box_numbers / boxes / box_nos / box_list / roster`
（元素可为字符串、整数，或 `{"box_no": "..."}` 对象）；盒数可用
`k / sample_size / sample_count / num_boxes / box_count / count / size`。
HT 观测中盒号可用 `box_no / boxNo / box_number / no`，可选位置可用
`position / pos / location / slot / shelf_position`（1-based 发单抽中位置）。

---

## 5. API 一览与响应约定

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 健康检查（含 SQLite 连通性） |
| PUT/POST | `/api/shelves/{shelf_id}/roster` | 整架换报底册，生成新版本（1..100 盒） |
| GET | `/api/shelves/{shelf_id}/roster` | 取当前底册 |
| GET | `/api/shelves` | 列出档架及当前版本 |
| POST | `/api/shelves/{shelf_id}/orders` | 用当前底册发单 `{k, seed?}` |
| POST | `/api/sampling-orders` | 自带盒号发单 `{box_numbers, k, seed?, shelf_id?}` |
| GET | `/api/sampling-orders/{order_no}` | 按单号重取**不可变快照** |
| GET | `/api/sampling-orders?shelf_id=&limit=` | 列出单据 |
| POST | `/api/sampling-orders/{order_no}/ht-estimate` | HT 整架错录率回推 |
| 别名 | `/api/ledgers/{id}`、`/api/sampling`、`/api/orders`、`/api/orders/{no}`、`/api/sampling/{no}` | 等价路由，方便不同对接习惯 |

发单成功响应关键字段：

```json
{
  "order_no": "SP-20261206-38CD40FA",
  "status": "issued",
  "shelf_id": "SHELF-DEMO-2026",
  "roster_version": 1,
  "n": 12, "k": 4, "seed": "20261206",
  "total_valid_combinations": "126",
  "box_numbers": ["DA-2026-001", "..."],
  "probabilities": [
    {"position": 1, "box_no": "DA-2026-001",
     "numerator": 4, "denominator": 9,
     "inclusion_probability": "4/9",
     "probability": 0.4444444444444444,
     "ht_weight": "9/4"}
  ],
  "inclusion_probability_fractions": ["4/9", "5/18", "..."],
  "sampled_positions": [2, 4, 7, 9],
  "sampled_boxes": ["DA-2026-002", "DA-2026-004", "DA-2026-007", "DA-2026-009"],
  "sample": [{"position": 2, "box_no": "DA-2026-002"}]
}
```

错误响应为扁平 JSON 且带稳定 `code`，例如退回：

```json
HTTP 422
{
  "code": "UNSAMPLABLE_BOXES",
  "message": "给定 k=2 时，1 个盒……入样概率为 0（永远抽不到），已退回：第2位《档案盒-乙》",
  "unsamplable_boxes": ["档案盒-乙"],
  "unsamplable_positions": [2],
  "unsamplable": [{"position": 2, "box_no": "档案盒-乙"}]
}
```

错误码：`EMPTY_ROSTER`、`TOO_MANY_BOXES`、`INVALID_BOX_NO`、`INVALID_K`、
`NO_VALID_COMBINATION`、`UNSAMPLABLE_BOXES`、`INVALID_SHELF_ID`、
`ROSTER_NOT_FOUND`(404)、`ORDER_NOT_FOUND`(404)、`BOX_NOT_IN_SAMPLE`、
`MISSING_AUDIT_OBSERVATIONS`、`DUPLICATE_OBSERVATION`、
`OBSERVATION_POSITION_NOT_SAMPLED`（填报位置不在原单抽中位置中）、
`OBSERVATION_POSITION_BOX_MISMATCH`（位置与盒号和原单不符）、
`OBSERVATION_BOX_OVERLOADED`（同号盒观测条数超过其抽中次数）等；
请求体结构不合规仍由 FastAPI/Pydantic 返回标准 422 校验明细。

**HT 同号盒响应约定**：

- 配法唯一或所有合法配法同值（`matching` 为 `unique`/`invariant`）时，保持原响应
  形状：`estimated_total`、`estimated_rate`（精确分数）+ 对应 float + `weighted` 明细；
- 配法不同导致结果有差异（`matching="bounded"`）时，返回
  `estimated_total_min/max`、`estimated_rate_min/max`（精确分数 + float）、
  达到上下界的 `weighted_min/weighted` 明细，以及 `ambiguous_boxes`：

  ```json
  {
    "matching": "bounded",
    "estimated_total_min": "10/3",
    "estimated_total_max": "16/3",
    "estimated_rate_min": "5/9",
    "estimated_rate_max": "8/9",
    "ambiguous_boxes": [
      {"box_no": "DUP", "candidate_positions": [3, 5],
       "pinned_positions": [], "positions_to_fill": [3, 5],
       "observations_to_match": 2, "legal_matchings": "2",
       "invariant": false, "group_min": "2", "group_max": "4"}
    ],
    "resolution_hint": "……请按 ambiguous_boxes[].positions_to_fill 补填 position 后重试。"
  }
  ```

**快照语义**：`sampling_orders` 表在发单时把全量盒号顺序、每盒精确概率、
抽中位置/盒号、`k`、`seed`、组合总数与时间戳整体 JSON 固化；底册换报只追加
`roster_versions` 新版本并移动 `shelves.current_version`，不改写历史单据。
数据库文件直接检查可见三张表 `shelves / roster_versions / sampling_orders`。

---

## 6. 自测结果（完工前对照改动实测）

测试与运行环境：Python 3.11（本地）/ 目标镜像 Python 3.12-slim；
依赖 FastAPI 0.165、Pydantic 2.14、pytest 9、httpx（TestClient）。

### 6.1 自动化测试

```bash
pip install -r requirements.txt pytest httpx pyyaml
python3 -m pytest tests/           # 实测：144 passed
```

覆盖内容：

- **穷举对照**：`n=1..9, k` 合法范围内，用 `itertools.combinations` 枚举全部合法组合，
  逐一核对组合总数、每盒包含计数、约分概率、`Σpᵢ=k`；
- **关键案例**：`n=4,k=2 → p=[2/3,1/3,1/3,2/3]`；`n=3,k=2 → [1,0,1]` 退回点名第 2 位；
  `n=5,k=3 → [1,0,1,0,1]` 点名第 2、4 位；单盒 `p=1`；
- **均匀性**：`n=6,k=3`（共 4 组）固定随机种子抽 40000 次，各组频次均在
  期望 ±4.5σ 内；同种子结果可复现；
- **规模**：`n=100,k=50` 精确总数 `C(51,50)=51`、概率和为 50、抽组 50 个且不相邻；
  101 盒被拒；
- **同号盒 HT（本次修复）**：领域层对 2 同号（2 种配法）与 3 同号（6 种配法）
  场景，用配法全枚举逐一核对单值/不变量/精确上下界；API 层覆盖带位置单值、
  只填盒号上下界、混报自动固定、同值坍缩为单值、位置别名、盒号-位置不符、
  非抽中位置、同位置重复、数量配不齐、同号盒超额、**换报后仍用原单快照** 等；
- **HTTP 端到端**：底册上报/换报版本、发单、别名路由、按单号重取、退回响应字段、
  `k` 过大、数字/对象式盒号规范化、非法档架号、未知档架 404、
  **换报后旧单快照不变**、**跨 TestClient（模拟进程重启）从同一 SQLite 文件重取一致**、
  HT 估计精确分数与缺观测/越界盒校验、`/docs` 与 OpenAPI 路径、
  `docker-compose.yml`/`Dockerfile` 结构校验。

### 6.2 真实 uvicorn + curl 端到端实测

在本机以 `ARCHIVE_DB=/tmp/demo-run/demo.db python3 -m uvicorn app.main:app`
启动后执行 `examples/demo.sh`，全部 13 步成功（退出码 0）。关键实测输出：

- `PUT` 12 盒底册 → 版本 1；`POST .../orders {"k":4,"seed":20261206}` →
  抽中位置 `[2,4,7,9]`（`DA-2026-002/004/007/009`），位置差均 ≥2；
- 精确概率表与手算一致，例如 `p₁=56/126=4/9`、`p₂=35/126=5/18`、
  `p₃=41/126`、中部 `p=40/126=20/63`，**概率之和实测 = 4**；
- 退回 `3 盒 k=2`：HTTP 422，体含
  `"unsamplable_boxes":["档案盒-乙"],"unsamplable_positions":[2]`；
- 整架换报 10 盒 → 版本 2（`T=C(8,3)=56`，新单抽中 `[5,8,10]`）；
  随后重取旧单仍为 12 盒、版本 1、旧概率 `['4/9','5/18','41/126','20/63',...]` 与旧抽组；
- 常规 HT 演示（步骤 9，回归未变）：观测 `{DA-002: 1}`、`{DA-004: 3/10}`、其余 0
  → `estimated_total=909/200=4.545`，`estimated_rate=303/800=0.37875`；
- **同号盒专项（本次修复，步骤 10–13）**，底册
  `["A","B","DUP","C","DUP","F"]`、`k=3`、`seed=1` 抽中位置 `[1,3,5]`，
  两个同号盒 DUP 的精确入样概率分别为位置 3 `1/2`、位置 5 `1/4`：
  - 只填盒号（`A=1, DUP=1, DUP=0`）→ `matching="bounded"`，
    `estimated_total_min="10/3"`、`estimated_total_max="16/3"`，
    `estimated_rate_min="5/9"`、`estimated_rate_max="8/9"`，
    `ambiguous_boxes[0]={"box_no":"DUP","positions_to_fill":[3,5],"legal_matchings":"2"}`；
  - 混报（A 只填盒号、DUP 一条带位置 3、一条不带）→ 空位唯一自动固定，
    `matching="unique"`、`estimated_total="10/3"`；
  - 补填位置 `1/3/5` → `matching="unique"`、`estimated_total="10/3"`、
    `estimated_rate="5/9"`，`weighted` 中位置 3 取 `1/2`、位置 5 取 `1/4`
    （修复前会把两者都按 `1/4` 计算并误报 `DUPLICATE_OBSERVATION`）；
  - 三个负例均 HTTP 422 且指出问题：位置-盒号不符
    `OBSERVATION_POSITION_BOX_MISMATCH`、同位置重复
    `DUPLICATE_OBSERVATION`（携带 `position=3`）、配不齐
    `MISSING_AUDIT_OBSERVATIONS`（`expected_observations=3, received_observations=2`）。
- 脚本定稿后又在**全新数据库**上以新端口冷启动 uvicorn 复跑
  `bash examples/demo.sh http://127.0.0.1:8001`，退出码 0、13 步全过，输出与上述一致。

### 6.3 对照需求的自查

| 需求 | 实现位置 | 自测 |
|---|---|---|
| FastAPI + SQLite 接收单架有序盒号、≤100 | `app/main.py`、`app/domain.py::coerce_box_list` | 100 通过 / 101 拒绝实测 |
| 所有不含相邻盒组合中等概率抽一组 | `domain.draw_positions`（双射 + `random.sample`） | 穷举 + 4 万次分布检验 |
| 每盒精确入样概率 | `domain.build_probabilities`（Fraction） | 穷举逐位核对、Σp=k |
| 有盒永远抽不到就退回并指出盒号 | `domain.draw_sample` → 422 `UNSAMPLABLE_BOXES` | 3 盒 k=2 等案例 + 活体 curl |
| 底册整架换报 | `PUT /api/shelves/{id}/roster` + `roster_versions` | 版本 1→2 实测 |
| 按单号重取仍返回当时盒号和概率 | `sampling_orders` JSON 快照 + `GET .../{order_no}` | 换报后重取 + 跨重启测试 |
| 同号盒按发单抽中位置与精确概率估计 | `domain.plan_observation_matching` + `compute_ht_estimate`、`service.estimate_from_payload` | 穷举配法对照 + 活体 curl |
| 混报盒号/盒号+位置；位置盒号须与原单相符、每位置恰一观测 | `schemas.AuditObservationIn.position`、`plan_observation_matching` | 16 个同号盒专项测试 + 3 类 422 活体实测 |
| 同值单值返回、异值返回精确上下界与待补位置 | `compute_ht_estimate`（重排不等式，免枚举） | 2/6 种配法穷举 min/max 完全一致 |
| 换报后 HT 仍用原单 | 快照内按位置取概率 | `test_ht_duplicate_boxes_snapshot_survives_roster_replacement` |
| Docker Compose 启动 + 可试跑请求 | `Dockerfile`、`docker-compose.yml`、`examples/demo.sh`、本文 | 见下方“余项”说明 |

---

## 7. 余项与已知边界（如实说明）

1. **本构建沙箱没有 Docker 运行时**（无 `docker`/`podman`、无 `/var/run/docker.sock`、
   无 sudo，rootless 容器所需 `newuidmap` 也缺失），因此**未能在本环境实际执行
   `docker compose up --build`**。已完成的替代验证：`docker-compose.yml` 经 PyYAML
   解析并由 pytest 断言服务/端口/命名卷结构，`Dockerfile` 的基础镜像、CMD、
   HEALTHCHECK 经静态检查；应用代码用与容器相同的启动命令
   （`uvicorn app.main:app`，Python 3.11 实测；镜像为 3.12-slim）经 uvicorn 真机
   起服并跑完 demo 与 128 个测试。在具备 Docker 的环境中执行第 3 节命令即可一键启动；
   若构建环境无法访问 PyPI/Docker Hub，需配置镜像源或预装基础镜像。
2. 服务面向档案馆内网/单机使用，**未加鉴权与多租户隔离**；SQLite 配合 WAL 与
   `busy_timeout` 适合单实例低并发，不适合多副本水平扩展。
3. 抽样使用操作系统熵的 `random.Random()`（不传 seed）；`seed` 仅用于调用方主动
   复现/演练，生产发单建议不传 seed。固定 seed 的复现依赖 Python `random.sample`
   在同一大版本上的稳定性；单据本身已持久化抽中结果，重取不依赖随机过程。
4. HT 端点约定 `value ∈ [0,1]` 的盒级测量量（错录指示或盒内错录率），并要求
   **每个抽中位置恰好一条观测**；若审计只覆盖盒内部分记录，可用
   `error_records/records_checked` 表达盒内比率；同号盒未填位置且配法不唯一时，
   端点只返回精确可达上下界而不替调用方猜测配对，需补 `position` 后才能得到点估计；
   若需要按“盒内记录数”做总量加权，可在后续版本扩展 `box_record_count`。
5. 盒号按字符串处理（数字盒号会规范化为十进制字符串）；未强制架内盒号唯一，
   因为相邻约束只取决于摆放位置；HT 端点已完整支持同号盒（按位置区分与取概率），
   若业务要求盒号全局唯一，仍可在底册校验中加唯一约束。
