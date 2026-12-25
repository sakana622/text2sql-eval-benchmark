"""Automated Text2SQL Evaluation, Stratified Quality Reporting & Bad Case Triage.

Usage:
  # Evaluate a single prediction file:
  python3 evaluate.py --preds results/v1_preds.json --tag v1_baseline

  # Compare two rounds (e.g. v1 baseline vs v2 semantic-layer optimized):
  python3 evaluate.py --compare results/v1_preds.json results/v2_preds.json --tags v1_baseline v2_semantic
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
from typing import Any

import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data", "business_analytics.db")
BENCHMARK_PATH = os.path.join(BASE_DIR, "data", "benchmark_45.json")
RESULTS_DIR = os.path.join(BASE_DIR, "results")


def normalize_cell(val: Any) -> Any:
    if val is None:
        return "__NULL__"
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val):
            return "__NULL__"
        return round(float(val), 4)
    s = str(val).strip()
    try:
        f = float(s)
        if not math.isnan(f) and not math.isinf(f):
            return round(f, 4)
    except ValueError:
        pass
    return s


def rows_equal(gold_rows: list[tuple], pred_rows: list[tuple], tol: float = 1e-2) -> bool:
    """Compare two query result sets ignoring column aliases and extra helper columns.

    If pred_rows has extra diagnostic columns beyond gold_rows (e.g. numerator/denominator),
    checks whether a column projection of pred_rows matches gold_rows exactly.
    """
    if len(gold_rows) != len(pred_rows):
        return False
    if not gold_rows:
        return True

    g_cols = len(gold_rows[0])
    p_cols = len(pred_rows[0])
    if p_cols < g_cols:
        return False

    def cells_match(gc: Any, pc: Any) -> bool:
        if isinstance(gc, float) and isinstance(pc, float):
            return abs(gc - pc) <= tol
        return gc == pc

    def tables_match(g_tab: list[tuple], p_tab: list[tuple]) -> bool:
        g_norm = sorted(g_tab, key=lambda x: str(x))
        p_norm = sorted(p_tab, key=lambda x: str(x))
        return all(
            all(cells_match(gc, pc) for gc, pc in zip(gr, pr))
            for gr, pr in zip(g_norm, p_norm)
        )

    g_norm_raw = [tuple(normalize_cell(c) for c in r) for r in gold_rows]
    p_norm_raw = [tuple(normalize_cell(c) for c in r) for r in pred_rows]

    if p_cols == g_cols:
        return tables_match(g_norm_raw, p_norm_raw)

    # Extra helper columns in pred_rows: test column subsets of size g_cols (when small)
    if p_cols <= 8:
        from itertools import combinations
        for idxs in combinations(range(p_cols), g_cols):
            proj = [tuple(r[i] for i in idxs) for r in p_norm_raw]
            if tables_match(g_norm_raw, proj):
                return True
    return False


def execute_readonly(db_path: str, sql: str) -> tuple[bool, list[tuple], list[str], str]:
    """Execute SQL safely in read-only URI mode and return (ok, rows, cols, error_msg)."""
    cleaned = clean_sql(sql)
    if not cleaned:
        return False, [], [], "Empty SQL"
    # Safety check: only allow SELECT / WITH read-only statements
    first_kw = cleaned.lstrip("(").split()[0].upper()
    if first_kw not in ("SELECT", "WITH"):
        return False, [], [], f"Disallowed statement type: {first_kw}"

    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        cur = conn.cursor()
        cur.execute(cleaned)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchall()
        return True, rows, cols, ""
    except Exception as exc:
        return False, [], [], str(exc)
    finally:
        conn.close()


def clean_sql(sql: str) -> str:
    if not sql:
        return ""
    s = sql.strip()
    # Strip markdown code fences if present
    m = re.search(r"```(?:sql)?\s*(.*?)```", s, flags=re.IGNORECASE | re.DOTALL)
    if m:
        s = m.group(1).strip()
    return s


def classify_error(
    item: dict, pred_sql: str, syntax_ok: bool, err_msg: str, gold_rows: list[tuple], pred_rows: list[tuple]
) -> str:
    """Rule-based preliminary Bad Case classifier aligned with the 6-class SOP taxonomy."""
    if not syntax_ok:
        return "E6_语法或字段幻觉"

    sql_low = clean_sql(pred_sql).lower()
    gold_low = item["gold_sql"].lower()
    tags = " ".join(item.get("trap_tags", []))

    # E1: 1:N JOIN inflation check
    joins_items_or_refunds = ("order_items" in sql_low or "refunds" in sql_low) and "orders" in sql_low
    lacks_preagg = "with " not in sql_low and sql_low.count("select ") == 1
    if "膨胀" in tags and joins_items_or_refunds and lacks_preagg:
        return "E1_多表JOIN膨胀"

    # E2: Core business metric definition missed (is_test / order_status / refund_status)
    if "is_test" in gold_low and "is_test" not in sql_low:
        return "E2_业务口径偏差"
    if "order_status" in gold_low and "order_status" not in sql_low:
        return "E2_业务口径偏差"
    if "refund_status" in gold_low and "refund_status" not in sql_low:
        return "E2_业务口径偏差"

    # E3: LEFT JOIN degraded by WHERE or time/filter boundary bug
    if "left join" in gold_low and (
        "left join" not in sql_low
        or ("where" in sql_low and "is null" not in sql_low and "coalesce" not in sql_low)
    ):
        return "E3_过滤或关联边界错"

    # E4: Window function / cohort / ranking logic error
    if any(k in gold_low for k in ("over (", "over(", "lag(", "row_number(", "having ")):
        return "E4_窗口或复合逻辑错"

    # E5: NULL handling or integer division / precision
    if any(k in gold_low for k in ("coalesce(", "* 1.0", "julianday(")):
        return "E5_NULL或精度边界错"

    return "E2_业务口径偏差"


def preview_rows(rows: list[tuple], limit: int = 3) -> str:
    if not rows:
        return "[]"
    snippet = rows[:limit]
    suffix = f" ... (+{len(rows) - limit} rows)" if len(rows) > limit else ""
    return str(snippet) + suffix


def evaluate_run(preds_path: str, tag: str) -> tuple[pd.DataFrame, dict]:
    with open(BENCHMARK_PATH, "r", encoding="utf-8") as f:
        benchmark = json.load(f)
    with open(preds_path, "r", encoding="utf-8") as f:
        raw_preds = json.load(f)

    # Support either {"Q01": "SELECT ..."} or [{"id": "Q01", "pred_sql": "..."}]
    if isinstance(raw_preds, list):
        pred_map = {r["id"]: r.get("pred_sql", r.get("sql", "")) for r in raw_preds}
    else:
        pred_map = raw_preds

    records = []
    for item in benchmark:
        qid = item["id"]
        gold_ok, gold_rows, _, gold_err = execute_readonly(DB_PATH, item["gold_sql"])
        assert gold_ok, f"Gold SQL broken for {qid}: {gold_err}"

        pred_sql = pred_map.get(qid, "")
        pred_ok, pred_rows, _, pred_err = execute_readonly(DB_PATH, pred_sql)
        exec_match = pred_ok and rows_equal(gold_rows, pred_rows)

        err_type = "PASS" if exec_match else classify_error(item, pred_sql, pred_ok, pred_err, gold_rows, pred_rows)
        records.append(
            {
                "id": qid,
                "difficulty": item["difficulty"],
                "task_type": item["task_type"],
                "question": item["question"],
                "trap_tags": " | ".join(item["trap_tags"]),
                "syntax_valid": int(pred_ok),
                "exec_match": int(exec_match),
                "auto_error_type": err_type,
                "sql_error_msg": pred_err,
                "gold_row_cnt": len(gold_rows),
                "pred_row_cnt": len(pred_rows) if pred_ok else -1,
                "gold_preview": preview_rows(gold_rows),
                "pred_preview": preview_rows(pred_rows) if pred_ok else "",
                "gold_sql": item["gold_sql"],
                "pred_sql": clean_sql(pred_sql),
                "human_error_type": "" if exec_match else err_type,
                "reviewer_notes": item["review_notes"],
            }
        )

    df = pd.DataFrame(records)
    os.makedirs(RESULTS_DIR, exist_ok=True)
    csv_path = os.path.join(RESULTS_DIR, f"{tag}_audit_sheet.csv")
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    summary = {
        "tag": tag,
        "total": len(df),
        "syntax_valid_cnt": int(df["syntax_valid"].sum()),
        "syntax_pass_rate": round(float(df["syntax_valid"].mean()), 4),
        "exec_match_cnt": int(df["exec_match"].sum()),
        "exec_accuracy": round(float(df["exec_match"].mean()), 4),
        "bad_case_cnt": int((df["exec_match"] == 0).sum()),
        "by_difficulty": (
            df.groupby("difficulty")
            .agg(total=("id", "count"), valid_rate=("syntax_valid", "mean"), ex=("exec_match", "mean"))
            .reindex(["Easy", "Medium", "Hard"])
            .round(4)
            .to_dict(orient="index")
        ),
        "by_task_type": (
            df.groupby("task_type")
            .agg(total=("id", "count"), valid_rate=("syntax_valid", "mean"), ex=("exec_match", "mean"))
            .round(4)
            .to_dict(orient="index")
        ),
        "error_breakdown": df[df["exec_match"] == 0]["auto_error_type"].value_counts().to_dict(),
        "audit_csv": csv_path,
    }
    return df, summary


def render_single_report(summary: dict) -> str:
    lines = [
        f"# Text2SQL 质量评测报告 — {summary['tag']}",
        "",
        "## 1. 整体核心指标",
        f"- **评测样本总数**：{summary['total']} 题",
        f"- **SQL 可执行率（Syntax Pass Rate）**：{summary['syntax_pass_rate']*100:.2f}% ({summary['syntax_valid_cnt']}/{summary['total']})",
        f"- **执行准确率（Execution Accuracy, EX）**：**{summary['exec_accuracy']*100:.2f}%** ({summary['exec_match_cnt']}/{summary['total']})",
        f"- **负面案例数（Bad Cases）**：{summary['bad_case_cnt']} 题（返工率 {(1 - summary['exec_accuracy'])*100:.2f}%）",
        "",
        "## 2. 按难度分层下钻",
        "| 难度 | 题数 | SQL可执行率 | 执行准确率 (EX) |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for diff in ["Easy", "Medium", "Hard"]:
        m = summary["by_difficulty"][diff]
        lines.append(f"| {diff} | {int(m['total'])} | {m['valid_rate']*100:.1f}% | {m['ex']*100:.1f}% |")

    lines += [
        "",
        "## 3. 按任务类型分层下钻",
        "| 任务类型 | 题数 | SQL可执行率 | 执行准确率 (EX) |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for tt, m in summary["by_task_type"].items():
        lines.append(f"| {tt} | {int(m['total'])} | {m['valid_rate']*100:.1f}% | {m['ex']*100:.1f}% |")

    lines += [
        "",
        "## 4. Bad Case 错误类型分布",
        "| 错误分类 | 数量 | 占全部Bad Case比例 |",
        "| :--- | :---: | :---: |",
    ]
    bc = max(1, summary["bad_case_cnt"])
    for et, cnt in summary["error_breakdown"].items():
        lines.append(f"| {et} | {cnt} | {cnt/bc*100:.1f}% |")
    if not summary["error_breakdown"]:
        lines.append("| 无错误 | 0 | 0.0% |")

    lines += ["", f"> 详细人工复核底表已导出：`{summary['audit_csv']}`"]
    return "\n".join(lines)


def render_compare_report(s1: dict, s2: dict, df1: pd.DataFrame, df2: pd.DataFrame) -> str:
    ex_diff = (s2["exec_accuracy"] - s1["exec_accuracy"]) * 100
    syn_diff = (s2["syntax_pass_rate"] - s1["syntax_pass_rate"]) * 100
    merged = df1[["id", "difficulty", "task_type", "exec_match", "auto_error_type"]].merge(
        df2[["id", "exec_match", "auto_error_type"]], on="id", suffixes=("_v1", "_v2")
    )
    fixed_cnt = int(((merged["exec_match_v1"] == 0) & (merged["exec_match_v2"] == 1)).sum())
    regressed_cnt = int(((merged["exec_match_v1"] == 1) & (merged["exec_match_v2"] == 0)).sum())

    lines = [
        f"# Text2SQL 两轮迭代对比报告（{s1['tag']} vs {s2['tag']}）",
        "",
        "## 1. 整体收益对比",
        f"| 核心指标 | {s1['tag']} | {s2['tag']} | 变化 (Δ) |",
        "| :--- | :---: | :---: | :---: |",
        f"| SQL 可执行率 | {s1['syntax_pass_rate']*100:.2f}% | {s2['syntax_pass_rate']*100:.2f}% | {syn_diff:+.2f} pp |",
        f"| **执行准确率 (EX)** | **{s1['exec_accuracy']*100:.2f}%** | **{s2['exec_accuracy']*100:.2f}%** | **{ex_diff:+.2f} pp** |",
        f"| Bad Case 数量 | {s1['bad_case_cnt']} | {s2['bad_case_cnt']} | {s2['bad_case_cnt'] - s1['bad_case_cnt']:+d} |",
        f"| 净修复 / 回归退化 | - | 修复 {fixed_cnt} 题 / 退化 {regressed_cnt} 题 | 净增 {fixed_cnt - regressed_cnt:+d} 题 |",
        "",
        "## 2. 按难度分层对比",
        f"| 难度 | 题数 | {s1['tag']} EX | {s2['tag']} EX | 提升 (Δ) |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for diff in ["Easy", "Medium", "Hard"]:
        m1, m2 = s1["by_difficulty"][diff], s2["by_difficulty"][diff]
        lines.append(
            f"| {diff} | {int(m1['total'])} | {m1['ex']*100:.1f}% | {m2['ex']*100:.1f}% | {(m2['ex']-m1['ex'])*100:+.1f} pp |"
        )

    lines += [
        "",
        "## 3. 按任务类型分层对比",
        f"| 任务类型 | 题数 | {s1['tag']} EX | {s2['tag']} EX | 提升 (Δ) |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for tt in s1["by_task_type"]:
        m1, m2 = s1["by_task_type"][tt], s2["by_task_type"][tt]
        lines.append(
            f"| {tt} | {int(m1['total'])} | {m1['ex']*100:.1f}% | {m2['ex']*100:.1f}% | {(m2['ex']-m1['ex'])*100:+.1f} pp |"
        )

    lines += [
        "",
        "## 4. Bad Case 归因消减对比",
        f"| 错误分类 | {s1['tag']} 错题数 | {s2['tag']} 错题数 | 消减量 |",
        "| :--- | :---: | :---: | :---: |",
    ]
    all_errs = sorted(set(s1["error_breakdown"].keys()) | set(s2["error_breakdown"].keys()))
    for et in all_errs:
        c1 = s1["error_breakdown"].get(et, 0)
        c2 = s2["error_breakdown"].get(et, 0)
        lines.append(f"| {et} | {c1} | {c2} | {c2 - c1:+d} |")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Text2SQL Automated Evaluator")
    parser.add_argument("--preds", help="Single prediction JSON path")
    parser.add_argument("--tag", default="run", help="Tag for single evaluation run")
    parser.add_argument("--compare", nargs=2, metavar=("V1_JSON", "V2_JSON"), help="Compare two prediction JSONs")
    parser.add_argument("--tags", nargs=2, default=["v1_baseline", "v2_semantic"], help="Tags for comparison")
    args = parser.parse_args()

    os.makedirs(RESULTS_DIR, exist_ok=True)
    if args.compare:
        df1, s1 = evaluate_run(args.compare[0], args.tags[0])
        df2, s2 = evaluate_run(args.compare[1], args.tags[1])
        report = render_compare_report(s1, s2, df1, df2)
        out_md = os.path.join(RESULTS_DIR, f"compare_{args.tags[0]}_vs_{args.tags[1]}.md")
        with open(out_md, "w", encoding="utf-8") as f:
            f.write(report)
        print(report)
        print(f"\nSaved comparison report to: {out_md}")
    elif args.preds:
        _, s = evaluate_run(args.preds, args.tag)
        report = render_single_report(s)
        out_md = os.path.join(RESULTS_DIR, f"report_{args.tag}.md")
        with open(out_md, "w", encoding="utf-8") as f:
            f.write(report)
        print(report)
        print(f"\nSaved report to: {out_md}")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
