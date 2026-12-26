"""运行全部评测并生成 docs/eval_results.{json,md}。

用法：
    python backend/run_eval.py
    python backend/run_eval.py --output docs
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> None:
    parser = argparse.ArgumentParser(description="EduTrace V2 引擎评测")
    parser.add_argument("--output", default=None, help="输出目录（默认 docs/）")
    args = parser.parse_args()

    from edutrace.evaluation.runner import run_all

    t0 = time.time()
    results, json_path, md_path = run_all(Path(args.output) if args.output else None)
    elapsed = time.time() - t0

    print(f"[eval] done in {elapsed:.1f}s")
    print(f"[eval] json -> {json_path}")
    print(f"[eval] md   -> {md_path}")
    print()
    print("== 知识引擎：实体对齐消融 ==")
    for row in results["kg"]["table"]:
        print(f"  {row['name']:<22} P={row['精确实体对齐 P']:.3f} R={row['R']:.3f} F1={row['F1']:.3f} "
              f"nodes={row['图节点数']} edges={row['图边数']} trace={row['来源可追溯率']:.3f}")
    print("== 课程引擎：编排对比 ==")
    for row in results["curriculum"]["table"]:
        print(f"  {row['name']:<26} goal_cov={row['平均目标覆盖率']:.3f} prereq_viol={row['平均先修违规率']:.3f} "
              f"closure={row['平均先修闭包完整率']:.3f} time_dev={row['平均时间偏差']:.3f} feasible={row['预算可行率']:.3f}")
    print("== 记忆引擎：追踪与遗忘校准 ==")
    for key, p in results["memory"]["tracking"]["predictors"].items():
        print(f"  {key:<20} MAE={p['tracking_mae']:.4f} RMSE={p['tracking_rmse']:.4f} "
              f"acc={p['mastery_classification']['accuracy']:.3f} long_gap_pre_MAE={p['long_gap_pre_mae']:.4f}")
    print("== 记忆引擎：冲突检测与消解 ==")
    for k, v in results["memory"]["conflict"]["summary"].items():
        print(f"  {k:<40} {v:.4f}")


if __name__ == "__main__":
    main()
