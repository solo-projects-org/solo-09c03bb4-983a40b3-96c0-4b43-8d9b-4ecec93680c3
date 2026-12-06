#!/usr/bin/env bash
# =============================================================================
# 档案馆档架“不相邻盒”数字化抽查 —— 可试跑 API 演示脚本（含同号盒 HT 专项）
#
# 前置：先启动服务（任选其一）
#   docker compose up --build -d
#   或本地：  pip install -r requirements.txt && ARCHIVE_DB=./data/demo.db \
#             python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000
#
# 运行：
#   bash examples/demo.sh                       # 默认 http://127.0.0.1:8000
#   bash examples/demo.sh http://localhost:8001 # 位置参数指定地址
#   BASE_URL=http://localhost:8000 bash examples/demo.sh   # 或用环境变量
# =============================================================================
set -euo pipefail

BASE_URL="${BASE_URL:-${1:-http://127.0.0.1:8000}}"
SHELF="SHELF-DEMO-2026"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

ok() { printf '\033[1;32m%s\033[0m\n' "$*"; }
title() { printf '\n\033[1;36m==== %s ====\033[0m\n' "$*"; }
# 美化 JSON 且不转义中文（默认 json.tool 会把中文输出成 \uXXXX）
jt() { python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin), ensure_ascii=False, indent=4))'; }

# 等待健康检查通过（服务刚启动时最多等约 20 秒）
for _ in $(seq 1 40); do
  if curl -fsS "$BASE_URL/health" >/dev/null 2>&1; then break; fi
  sleep 0.5
done

title "0. 健康检查  GET /health"
curl -sS "$BASE_URL/health" | jt

title "1. 整架底册上报  PUT /api/shelves/$SHELF/roster （12 盒，按摆放顺序）"
cat > "$TMP_DIR/roster1.json" <<'JSON'
{
  "box_numbers": [
    "DA-2026-001", "DA-2026-002", "DA-2026-003", "DA-2026-004",
    "DA-2026-005", "DA-2026-006", "DA-2026-007", "DA-2026-008",
    "DA-2026-009", "DA-2026-010", "DA-2026-011", "DA-2026-012"
  ]
}
JSON
curl -sS -X PUT "$BASE_URL/api/shelves/$SHELF/roster" \
  -H 'Content-Type: application/json' \
  --data @"$TMP_DIR/roster1.json" | jt

title "2. 发抽查单  POST /api/shelves/$SHELF/orders （k=4，固定种子便于复现）"
cat > "$TMP_DIR/order_req.json" <<'JSON'
{ "k": 4, "seed": 20261206 }
JSON
curl -sS -X POST "$BASE_URL/api/shelves/$SHELF/orders" \
  -H 'Content-Type: application/json' \
  --data @"$TMP_DIR/order_req.json" -o "$TMP_DIR/order1.json"
python3 - "$TMP_DIR/order1.json" <<'PY'
import json, sys
o = json.load(open(sys.argv[1]))
print(f"发单成功：{o['order_no']} | n={o['n']} k={o['k']} | "
      f"合法组合总数 T={o['total_valid_combinations']} | seed={o['seed']}")
print("抽中位置：", o["sampled_positions"])
print("抽中盒号：", o["sampled_boxes"])
PY

ORDER_NO="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["order_no"])' "$TMP_DIR/order1.json")"
ok "抽查单号：$ORDER_NO"

title "3. 每盒精确入样概率（分数为精确值，小数仅供展示；Σp = k = 4）"
python3 - "$TMP_DIR/order1.json" <<'PY'
import json, sys
from fractions import Fraction
o = json.load(open(sys.argv[1]))
print(f"单号 {o['order_no']} | n={o['n']} k={o['k']} | 合法组合总数 T={o['total_valid_combinations']}")
print(f"{'位':>2}  {'盒号':<14}{'精确概率':<10}{'小数':>12}   入样则抽中")
s = Fraction(0, 1)
for p in o["probabilities"]:
    f = Fraction(p["numerator"], p["denominator"]); s += f
    hit = "★ 抽中" if p["position"] in o["sampled_positions"] else ""
    print(f"{p['position']:>2}  {p['box_no']:<14}{p['inclusion_probability']:<10}{p['probability']:>12.6f}   {hit}")
print("概率之和 =", s, "（应等于 k =", o["k"], "）")
print("本次抽中（位置:盒号）：", list(zip(o["sampled_positions"], o["sampled_boxes"])))
PY

title "4. 按单号重取  GET /api/sampling-orders/$ORDER_NO （快照一致）"
curl -sS "$BASE_URL/api/sampling-orders/$ORDER_NO" | python3 -c '
import json, sys
o = json.load(sys.stdin)
print("order_no      :", o["order_no"])
print("created_at    :", o["created_at"])
print("box_numbers   :", o["box_numbers"])
print("prob fractions:", o["inclusion_probability_fractions"])
print("sampled       :", list(zip(o["sampled_positions"], o["sampled_boxes"])))
'

title "5. 退回演示：3 盒抽 2 —— 中间盒在唯一合法组合 {1,3} 之外，永远抽不到"
curl -sS -w '\nHTTP 状态码：%{http_code}\n' \
  -X POST "$BASE_URL/api/sampling-orders" \
  -H 'Content-Type: application/json' \
  -d '{"box_numbers":["档案盒-甲","档案盒-乙","档案盒-丙"],"k":2}'

title "6. 底册整架换报：同一档架换成 10 盒的新顺序（第 2 版）"
cat > "$TMP_DIR/roster2.json" <<'JSON'
{
  "box_numbers": [
    "NEW-架位01", "NEW-架位02", "NEW-架位03", "NEW-架位04", "NEW-架位05",
    "NEW-架位06", "NEW-架位07", "NEW-架位08", "NEW-架位09", "NEW-架位10"
  ]
}
JSON
curl -sS -X PUT "$BASE_URL/api/shelves/$SHELF/roster" \
  -H 'Content-Type: application/json' \
  --data @"$TMP_DIR/roster2.json" | jt

title "7. 换报后重取旧单 $ORDER_NO —— 仍返回第 1 版的盒号与概率（不可变快照）"
curl -sS "$BASE_URL/api/sampling-orders/$ORDER_NO" | python3 -c '
import json, sys
o = json.load(sys.stdin)
print("roster_version:", o["roster_version"], "（旧单锁定版本 1）")
print("box_numbers   :", o["box_numbers"])
print("prob fractions:", o["inclusion_probability_fractions"])
print("sampled       :", o["sampled_boxes"])
'

title "8. 基于新底册发新单  POST /api/shelves/$SHELF/orders （k=3）"
curl -sS -X POST "$BASE_URL/api/shelves/$SHELF/orders" \
  -H 'Content-Type: application/json' \
  -d '{"k": 3, "seed": 11}' | python3 -c '
import json, sys
o = json.load(sys.stdin)
print("新单号:", o["order_no"], "| roster_version:", o["roster_version"],
      "| T =", o["total_valid_combinations"])
print("精确概率:", o["inclusion_probability_fractions"])
print("抽中:", list(zip(o["sampled_positions"], o["sampled_boxes"])))
'

title "9. 回推整架错录率  POST /api/sampling-orders/$ORDER_NO/ht-estimate"
echo "模拟对旧单 4 个抽中盒完成数字化核对：第 1 盒有错录、第 2 盒抽查 10 条有 3 条错录、其余 0"
python3 - "$TMP_DIR/order1.json" > "$TMP_DIR/ht.json" <<'PY'
import json, sys
o = json.load(open(sys.argv[1]))
obs = []
for i, box in enumerate(o["sampled_boxes"]):
    if i == 0:
        obs.append({"box_no": box, "misrecorded": True})
    elif i == 1:
        obs.append({"box_no": box, "error_records": 3, "records_checked": 10})
    else:
        obs.append({"box_no": box, "value": 0})
print(json.dumps({"observations": obs}, ensure_ascii=False))
PY
curl -sS -X POST "$BASE_URL/api/sampling-orders/$ORDER_NO/ht-estimate" \
  -H 'Content-Type: application/json' \
  --data @"$TMP_DIR/ht.json" | jt

# =============================================================================
# 同号盒专项演示（底册允许同号盒；HT 按发单抽中位置与每位置精确入样概率计算）
# =============================================================================
DUP_SHELF="SHELF-DUP-DEMO"

title "10. 同号盒底册发单  PUT 底册 + POST 发单（DUP 同在第 3、5 位，seed=1 抽中 [1,3,5]）"
curl -sS -X PUT "$BASE_URL/api/shelves/$DUP_SHELF/roster" \
  -H 'Content-Type: application/json' \
  -d '{"box_numbers":["A","B","DUP","C","DUP","F"]}' >/dev/null
curl -sS -X POST "$BASE_URL/api/shelves/$DUP_SHELF/orders" \
  -H 'Content-Type: application/json' \
  -d '{"k":3,"seed":1}' -o "$TMP_DIR/dup_order.json"
python3 - "$TMP_DIR/dup_order.json" <<'PY'
import json, sys
o = json.load(open(sys.argv[1]))
print("单号：", o["order_no"])
print("抽中（位置:盒号）：", list(zip(o["sampled_positions"], o["sampled_boxes"])))
for p in o["probabilities"]:
    if p["position"] in o["sampled_positions"]:
        print(f"  位置 {p['position']} 盒《{p['box_no']}》 精确入样概率 = {p['inclusion_probability']}")
print("注意：两个 DUP 同号但入样概率不同（位置3=1/2，位置5=1/4），必须按位置取概率")
PY
DUP_ORDER_NO="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["order_no"])' "$TMP_DIR/dup_order.json")"

title "11a. 同号盒只填盒号 -> 配法不唯一，返回精确可达上下界与待补位置"
curl -sS -X POST "$BASE_URL/api/sampling-orders/$DUP_ORDER_NO/ht-estimate" \
  -H 'Content-Type: application/json' \
  -d '{"observations":[
        {"box_no":"A","value":1},
        {"box_no":"DUP","value":1},
        {"box_no":"DUP","value":0}]}' | jt

title "11b. 混报：A 只填盒号、DUP 一条带位置一条不带（空位唯一，自动固定，仍返回单值）"
curl -sS -X POST "$BASE_URL/api/sampling-orders/$DUP_ORDER_NO/ht-estimate" \
  -H 'Content-Type: application/json' \
  -d '{"observations":[
        {"box_no":"A","value":1},
        {"box_no":"DUP","position":3,"value":1},
        {"box_no":"DUP","value":0}]}' | python3 -c '
import json, sys
b = json.load(sys.stdin)
print("matching =", b["matching"], "| estimated_total =", b["estimated_total"],
      "| estimated_rate =", b["estimated_rate"])
'

title "12. 按提示补填位置 -> 每个抽中位置一条观测，照原格式返回单值"
echo "两个 DUP 分别绑定发单抽中位置 3 与 5（位置与盒号须与原单一致）"
curl -sS -X POST "$BASE_URL/api/sampling-orders/$DUP_ORDER_NO/ht-estimate" \
  -H 'Content-Type: application/json' \
  -d '{"observations":[
        {"box_no":"A","position":1,"misrecorded":true},
        {"box_no":"DUP","position":3,"value":1},
        {"box_no":"DUP","position":5,"value":0}]}' | jt

title "13. 负例：位置与原单盒号不符 / 同位置重复 / 配不齐，均 422 并指出问题"
echo "-- (a) 位置 1 原单是 A，却报 DUP --"
curl -sS -w '\nHTTP %{http_code}\n' -X POST \
  "$BASE_URL/api/sampling-orders/$DUP_ORDER_NO/ht-estimate" \
  -H 'Content-Type: application/json' \
  -d '{"observations":[
        {"box_no":"DUP","position":1,"value":1},
        {"box_no":"DUP","position":3,"value":1},
        {"box_no":"DUP","position":5,"value":0}]}'
echo "-- (b) 同一抽中位置 3 提交两条 --"
curl -sS -w '\nHTTP %{http_code}\n' -X POST \
  "$BASE_URL/api/sampling-orders/$DUP_ORDER_NO/ht-estimate" \
  -H 'Content-Type: application/json' \
  -d '{"observations":[
        {"box_no":"A","position":1,"value":1},
        {"box_no":"DUP","position":3,"value":1},
        {"box_no":"DUP","position":3,"value":0}]}'
echo "-- (c) 只报 2 条，3 个抽中位置配不齐 --"
curl -sS -w '\nHTTP %{http_code}\n' -X POST \
  "$BASE_URL/api/sampling-orders/$DUP_ORDER_NO/ht-estimate" \
  -H 'Content-Type: application/json' \
  -d '{"observations":[
        {"box_no":"A","position":1,"value":1},
        {"box_no":"DUP","position":3,"value":1}]}'

ok "演示完成。交互式文档见 $BASE_URL/docs ，全部抽查单见 $BASE_URL/api/sampling-orders"
