"""QA Statistical Metrics: Stratified Sampling & Inter-Annotator Agreement (Cohen's Kappa).

Directly mirrors Data-Agent QA responsibilities:
1. Stratified sampling plan (difficulty x task_type) with proportional or risk-weighted allocation
2. Dual-annotator consistency measurement: Raw Agreement, Cohen's Kappa, and Disagreement Arbitration table
"""

from __future__ import annotations

import json
import os
import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BENCHMARK_PATH = os.path.join(BASE_DIR, "data", "benchmark_45.json")


def cohens_kappa(labels_a: list, labels_b: list) -> dict:
    """Compute observed agreement Po, expected chance agreement Pe, and Cohen's Kappa."""
    assert len(labels_a) == len(labels_b) and len(labels_a) > 0
    n = len(labels_a)
    classes = sorted(set(labels_a) | set(labels_b))
    po = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    pe = 0.0
    for c in classes:
        pa = sum(1 for a in labels_a if a == c) / n
        pb = sum(1 for b in labels_b if b == c) / n
        pe += pa * pb
    kappa = 1.0 if abs(1.0 - pe) < 1e-12 else (po - pe) / (1.0 - pe)
    return {
        "n_samples": n,
        "observed_agreement_po": round(po, 4),
        "chance_agreement_pe": round(pe, 4),
        "cohens_kappa": round(kappa, 4),
        "disagreement_cnt": sum(1 for a, b in zip(labels_a, labels_b) if a != b),
    }


def stratified_sample(df: pd.DataFrame, risk_weights: dict[str, float] | None = None, seed: int = 42) -> pd.DataFrame:
    """Risk-weighted stratified sampling across difficulty strata.

    In real Text2SQL QA, Hard tasks have higher defect rates than Easy tasks,
    so we apply Neyman / risk-weighted sampling (e.g. Easy 20%, Medium 35%, Hard 50%).
    """
    if risk_weights is None:
        risk_weights = {"Easy": 0.25, "Medium": 0.40, "Hard": 0.60}
    sampled_parts = []
    for diff, rate in risk_weights.items():
        sub = df[df["difficulty"] == diff]
        k = max(1, int(round(len(sub) * rate)))
        sampled_parts.append(sub.sample(n=min(k, len(sub)), random_state=seed))
    return pd.concat(sampled_parts, ignore_index=True).sort_values("id")


def demo_qa_workflow() -> None:
    with open(BENCHMARK_PATH, "r", encoding="utf-8") as f:
        df = pd.DataFrame(json.load(f))

    sampled = stratified_sample(df)
    print("=== 风险加权分层抽检方案（Easy 25% / Medium 40% / Hard 60%）===")
    summary = (
        df.groupby("difficulty")["id"].count().rename("总题数").to_frame()
        .join(sampled.groupby("difficulty")["id"].count().rename("抽检题数"))
        .reindex(["Easy", "Medium", "Hard"])
    )
    summary["抽检比例"] = (summary["抽检题数"] / summary["总题数"] * 100).round(1).astype(str) + "%"
    print(summary.to_string())
    print(f"\n合计抽检：{len(sampled)} / {len(df)} ({len(sampled)/len(df)*100:.1f}%)")

    # Example dual-reviewer agreement calculation (20 reviewed samples)
    reviewer_a = [1, 1, 0, 1, 0, 0, 1, 1, 1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 1, 0]
    reviewer_b = [1, 1, 0, 1, 0, 1, 1, 1, 1, 0, 0, 0, 1, 1, 0, 1, 0, 1, 1, 0]
    res = cohens_kappa(reviewer_a, reviewer_b)
    print("\n=== 双人盲审一致性校验（示例）===")
    print(res)
    print("判定标准：Kappa >= 0.80 视为尺度高度一致，0.60-0.80 需召开争议案例校准会。")


if __name__ == "__main__":
    demo_qa_workflow()
