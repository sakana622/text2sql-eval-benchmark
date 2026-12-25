"""Run real LLM inference for Text2SQL evaluation (supports API mode & zero-cost Web-copy mode).

Mode 1 (OpenAI-compatible API — DeepSeek / Qwen / Doubao / OpenAI):
  export LLM_API_KEY="sk-..."
  export LLM_BASE_URL="https://api.deepseek.com/v1"
  export LLM_MODEL="deepseek-chat"
  python3 run_llm_eval.py --mode api --prompt-version v1 --out results/v1_preds.json
  python3 run_llm_eval.py --mode api --prompt-version v2 --out results/v2_preds.json

Mode 2 (Zero-API-key Web-Copy Batch Export):
  python3 run_llm_eval.py --mode export-batches --prompt-version v1
  python3 run_llm_eval.py --mode export-batches --prompt-version v2
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BENCHMARK_PATH = os.path.join(BASE_DIR, "data", "benchmark_45.json")
PROMPTS_DIR = os.path.join(BASE_DIR, "prompts_and_sop")

RAW_DDL = """
-- SQLite 数据库表结构
CREATE TABLE users (
    user_id INTEGER PRIMARY KEY,
    register_date TEXT,       -- 注册日期 YYYY-MM-DD
    city TEXT,                -- 城市（可能为 NULL）
    channel TEXT,             -- 注册渠道：'App', 'MiniProgram', 'Web', 'Ads'
    member_level TEXT,        -- 会员等级：'Normal', 'VIP', 'SVIP'
    is_test INTEGER           -- 0=真实用户, 1=内部测试账号
);

CREATE TABLE products (
    product_id INTEGER PRIMARY KEY,
    product_name TEXT,
    category TEXT,            -- '数码', '美妆', '服饰', '食品', '家居'
    brand TEXT,
    cost_price REAL,
    list_price REAL,
    is_active INTEGER         -- 1=在售, 0=已下架
);

CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    user_id INTEGER,
    order_time TEXT,          -- 下单时间 YYYY-MM-DD HH:MM:SS
    order_status TEXT,        -- 'paid', 'completed', 'cancelled', 'pending'
    order_amount REAL,        -- 订单实付金额
    discount_amount REAL,     -- 优惠金额（可能为 NULL）
    coupon_code TEXT,         -- 优惠券码（未使用为 NULL）
    pay_channel TEXT          -- 'WeChat', 'Alipay', 'Card'（未支付为 NULL）
);

CREATE TABLE order_items (
    item_id INTEGER PRIMARY KEY,
    order_id INTEGER,
    product_id INTEGER,
    quantity INTEGER,
    unit_price REAL           -- 成交单价
);

CREATE TABLE refunds (
    refund_id INTEGER PRIMARY KEY,
    order_id INTEGER,
    refund_time TEXT,         -- 退款时间 YYYY-MM-DD HH:MM:SS
    refund_amount REAL,       -- 退款金额（同一订单可存在多笔部分退款）
    refund_status TEXT,       -- 'approved', 'rejected', 'processing'
    refund_reason TEXT
);
""".strip()

PROMPT_V1_SYSTEM = f"""你是一个 SQLite 数据分析助手。请根据下方表结构，将用户的中文问题准确转化为可执行的 SQLite SQL 查询语句。
只输出 SQL 代码，不要输出解释文字。

{RAW_DDL}
"""

SEMANTIC_LAYER_RULES = """
【核心语义层指标口径与防错规范（必须严格遵守）】
1. 真实用户过滤：除非题目明确要求包含测试账号，所有涉及用户/订单/退款的指标均必须关联 users 表并过滤 `u.is_test = 0`。
2. 有效订单口径：GMV、有效订单数、客单价、下单人数、商品销量/毛利、复购/留存等指标，均必须限定 `o.order_status IN ('paid', 'completed')`（仅支付转化率分母含全部提交订单）。
3. 有效退款口径：实际退款金额/退款率/净GMV 仅统计 `r.refund_status = 'approved'`（仅按全部退款状态分组统计时例外）。
4. 严防 1:N 关联膨胀：
   - `orders` 与 `order_items` 为 1:N 关系：统计类目/商品维度销售额用 `SUM(oi.quantity * oi.unit_price)`；若需同时统计订单级 `o.order_amount` 与商品件数，必须先用 CTE 对 `order_items` 按 `order_id` 预聚合再 JOIN。
   - `orders` 与 `refunds` 为 1:N 关系（单笔订单可多次部分退款）：计算净GMV或订单退款率时，必须先用 CTE 对 `refunds`（`WHERE refund_status = 'approved'`）按 `order_id` 预聚合或去重，再用 `LEFT JOIN` 关联 `orders`，严禁在 `WHERE` 中直接过滤右表字段导致 `LEFT JOIN` 退化为 `INNER JOIN`。
   - 统计包含某类目商品的整单GMV时，必须先对满足条件的 `order_id` 去重（CTE `SELECT DISTINCT order_id`）。
5. NULL 与数值精度规范：
   - SQLite 整数相除会截断为 0，所有比例/均价/转化率计算必须在分子乘以 `1.0`；
   - `users.city`、`orders.discount_amount` 及 `LEFT JOIN` 结果可能为 NULL，需按题意使用 `COALESCE(..., '未知')` 或 `COALESCE(..., 0)`；
   - 日期间隔天数使用 `julianday(t2) - julianday(t1)`；月份截断使用 `strftime('%Y-%m', order_time)`。
6. 经典业务指标公式：
   - 复购率 = 有效订单数>=2的真实用户数 / 有效订单数>=1的真实用户数；
   - 客单价 (AOV) = GMV / 有效订单数；
   - 商品毛利 = `SUM((oi.unit_price - p.cost_price) * oi.quantity)`；
   - 连续N月活跃：先按 `(user_id, month)` 去重，再用 `m_num - ROW_NUMBER() OVER(PARTITION BY user_id ORDER BY m_num)` 构造连续组。
""".strip()

PROMPT_V2_SYSTEM = f"""你是一个 SQLite 数据分析助手。请根据下方表结构与企业语义层指标口径规范，将用户的中文问题准确转化为可执行的 SQLite SQL 查询语句。
只输出 SQL 代码，不要输出解释文字。

{RAW_DDL}

{SEMANTIC_LAYER_RULES}
"""

V3_PATCH_RULES = """
【V3 补充规则（基于 V2 复核归因新增）】
7. 数据时间元数据：本库 `orders` 业务数据覆盖 `2026-01-01` 至 `2026-06-30`，题目提及“上半年”默认指 `2026年1至6月`（严禁写死其他年份如 2024）。
8. 留存观察窗口防截断：计算某批首单月（如 2026年1至5月）的次月留存率时，基础有效订单 CTE 必须保留至 2026年6月 的行为记录，仅在筛选 Cohort 首单人群时限定 `1至5月`，严禁提前按 `< '2026-06-01'` 截断全部订单。
9. 输出枚举标签规范：使用 `CASE WHEN` 生成中文分类标签时，必须严格采用题干中的中文名称（如“使用优惠券”/“未使用优惠券”），不可擅自改为英文。
""".strip()

PROMPT_V3_SYSTEM = f"""你是一个 SQLite 数据分析助手。请根据下方表结构与企业语义层指标口径规范，将用户的中文问题准确转化为可执行的 SQLite SQL 查询语句。
只输出 SQL 代码，不要输出解释文字。

{RAW_DDL}

{SEMANTIC_LAYER_RULES}

{V3_PATCH_RULES}
"""


def call_openai_compatible(api_key: str, base_url: str, model: str, system_prompt: str, user_prompt: str) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.0,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()


def run_api_mode(prompt_version: str, out_path: str, workers: int = 5) -> None:
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    base_url = os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1").strip()
    model = os.environ.get("LLM_MODEL", "deepseek-chat").strip()
    if not api_key:
        print("Error: Please set LLM_API_KEY (and optionally LLM_BASE_URL, LLM_MODEL).", file=sys.stderr)
        raise SystemExit(1)

    prompt_map = {"v1": PROMPT_V1_SYSTEM, "v2": PROMPT_V2_SYSTEM, "v3": PROMPT_V3_SYSTEM}
    system_prompt = prompt_map[prompt_version]
    with open(BENCHMARK_PATH, "r", encoding="utf-8") as f:
        benchmark = json.load(f)

    # Support resuming partial output
    preds: dict[str, str] = {}
    if os.path.exists(out_path):
        with open(out_path, "r", encoding="utf-8") as f:
            preds = json.load(f)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    pending = [item for item in benchmark if item["id"] not in preds or not preds[item["id"]].strip()]
    lock = threading.Lock()
    done_cnt = len(benchmark) - len(pending)

    def _worker(item: dict) -> None:
        nonlocal done_cnt
        qid = item["id"]
        sql = ""
        for attempt in range(5):
            try:
                sql = call_openai_compatible(api_key, base_url, model, system_prompt, item["question"])
                if sql.strip():
                    break
            except Exception as exc:
                print(f"  [{qid}] Retry {attempt+1}/5 due to: {exc}", flush=True)
                time.sleep(2 * (attempt + 1))
        with lock:
            preds[qid] = sql
            done_cnt += 1
            print(f"[{done_cnt}/{len(benchmark)}] {prompt_version} {qid} ({item['difficulty']}) done", flush=True)
            ordered = {k: preds[k] for k in sorted(preds.keys())}
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(ordered, f, ensure_ascii=False, indent=2)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        list(ex.map(_worker, pending))

    print(f"Done! Saved {len(preds)} predictions to {out_path}")


def export_web_batches(prompt_version: str, batch_size: int = 15) -> None:
    os.makedirs(PROMPTS_DIR, exist_ok=True)
    prompt_map = {"v1": PROMPT_V1_SYSTEM, "v2": PROMPT_V2_SYSTEM, "v3": PROMPT_V3_SYSTEM}
    system_prompt = prompt_map[prompt_version]
    with open(BENCHMARK_PATH, "r", encoding="utf-8") as f:
        benchmark = json.load(f)

    for b_idx in range(0, len(benchmark), batch_size):
        chunk = benchmark[b_idx : b_idx + batch_size]
        b_num = b_idx // batch_size + 1
        out_file = os.path.join(PROMPTS_DIR, f"{prompt_version}_web_batch_{b_num}.txt")
        lines = [
            system_prompt,
            "",
            "请依次为下方所有问题编写 SQLite SQL，并严格以单个 JSON 对象格式返回，格式如下（不要输出任何额外文字）：",
            '{"Q01": "SELECT ...", "Q02": "SELECT ..."}',
            "",
            "问题列表：",
        ]
        for item in chunk:
            lines.append(f"- {item['id']}: {item['question']}")
        with open(out_file, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print(f"Exported: {out_file}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["api", "export-batches"], required=True)
    parser.add_argument("--prompt-version", choices=["v1", "v2", "v3"], required=True)
    parser.add_argument("--out", default="results/v1_preds.json")
    parser.add_argument("--workers", type=int, default=5, help="Concurrent workers in API mode")
    args = parser.parse_args()

    if args.mode == "api":
        run_api_mode(args.prompt_version, args.out, workers=args.workers)
    else:
        export_web_batches(args.prompt_version)


if __name__ == "__main__":
    main()
