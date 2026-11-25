"""Evaluate a trained YOLO mushroom detector on validation or test splits.

Example:
    python training/evaluate_detect.py --weights model_weights/ganoderma_detect_best.pt --split test
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_YAML = PROJECT_ROOT / "datasets" / "ganoderma_detect" / "data.yaml"
DEFAULT_WEIGHTS = PROJECT_ROOT / "model_weights" / "ganoderma_detect_best.pt"


def resolve_device(requested: str) -> str:
    import torch

    if requested != "auto":
        return requested
    return "0" if torch.cuda.is_available() else "cpu"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate trained YOLO mushroom detector")
    parser.add_argument(
        "--weights",
        type=Path,
        default=DEFAULT_WEIGHTS,
        help="Path to trained .pt weights",
    )
    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_DATA_YAML,
        help="Path to YOLO data.yaml",
    )
    parser.add_argument(
        "--split",
        choices=("val", "test"),
        default="test",
        help="Dataset split to evaluate",
    )
    parser.add_argument("--imgsz", type=int, default=640, help="Inference image size")
    parser.add_argument("--batch", type=int, default=16, help="Evaluation batch size")
    parser.add_argument("--conf", type=float, default=0.25, help="Confidence threshold")
    parser.add_argument("--iou", type=float, default=0.6, help="NMS IoU threshold")
    parser.add_argument("--workers", type=int, default=4, help="DataLoader workers")
    parser.add_argument("--device", type=str, default="auto", help="Device: 'auto', '0', 'cpu'")
    parser.add_argument(
        "--project",
        type=Path,
        default=PROJECT_ROOT / "runs" / "detect",
        help="Output directory for evaluation plots and reports",
    )
    parser.add_argument("--name", type=str, default="eval_detect", help="Evaluation run name")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    weights_path = args.weights.resolve()
    data_yaml = args.data.resolve()

    if not weights_path.is_file():
        raise FileNotFoundError(f"Model weights not found: {weights_path}")
    if not data_yaml.is_file():
        raise FileNotFoundError(f"Dataset YAML not found: {data_yaml}")

    try:
        from ultralytics import YOLO
    except ImportError as exc:
        raise RuntimeError(
            "Ultralytics is not installed. Run: pip install -r requirements-train.txt"
        ) from exc

    device = resolve_device(args.device)
    model = YOLO(str(weights_path))
    metrics = model.val(
        data=str(data_yaml),
        split=args.split,
        imgsz=args.imgsz,
        batch=args.batch,
        conf=args.conf,
        iou=args.iou,
        workers=args.workers,
        device=device,
        project=str(args.project.resolve()),
        name=args.name,
        exist_ok=True,
        plots=True,
    )

    box = metrics.box
    names = getattr(metrics, "names", getattr(model, "names", {}))
    per_class: dict[str, dict[str, float]] = {}
    ap_class_index = getattr(box, "ap_class_index", [])
    for idx, cls_id in enumerate(ap_class_index):
        cls_name = names.get(int(cls_id), str(cls_id))
        p, r, ap50, ap50_95 = box.class_result(idx)
        per_class[cls_name] = {
            "precision": round(float(p), 4),
            "recall": round(float(r), 4),
            "mAP50": round(float(ap50), 4),
            "mAP50_95": round(float(ap50_95), 4),
        }

    summary = {
        "weights": str(weights_path),
        "data_yaml": str(data_yaml),
        "split": args.split,
        "overall": {
            "precision": round(float(box.mp), 4),
            "recall": round(float(box.mr), 4),
            "mAP50": round(float(box.map50), 4),
            "mAP50_95": round(float(box.map), 4),
        },
        "per_class": per_class,
    }

    save_dir = Path(getattr(metrics, "save_dir", args.project / args.name))
    save_dir.mkdir(parents=True, exist_ok=True)
    report_path = save_dir / "metrics_summary.json"
    report_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n=== Evaluation Summary ===")
    print(json.dumps(summary["overall"], indent=2))
    if per_class:
        print("\n=== Per-Class Metrics ===")
        print(json.dumps(per_class, indent=2, ensure_ascii=False))
    print(f"\n[DONE] Full report saved to: {report_path}")


if __name__ == "__main__":
    main()
