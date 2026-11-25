"""Train a YOLO detector for Ganoderma mushroom stage recognition.

Examples:
    # Full training on RTX 4050 (6GB VRAM):
    python training/train_detect.py --epochs 50 --batch 16 --model yolo11s.pt

    # Quick 2-epoch smoke test:
    python training/train_detect.py --epochs 2 --batch 8 --name smoke_test
"""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_YAML = PROJECT_ROOT / "datasets" / "ganoderma_detect" / "data.yaml"
DEFAULT_EXPORT_DIR = PROJECT_ROOT / "model_weights"


def resolve_device(requested: str) -> str:
    import torch

    if requested != "auto":
        return requested
    if torch.cuda.is_available():
        gpu_name = torch.cuda.get_device_name(0)
        vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
        print(f"[INFO] Using CUDA GPU 0: {gpu_name} ({vram_gb:.1f} GB VRAM)")
        return "0"
    print("[WARN] CUDA GPU not detected; falling back to CPU (training will be slow).")
    return "cpu"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train YOLO mushroom stage detector")
    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_DATA_YAML,
        help="Path to YOLO data.yaml",
    )
    parser.add_argument(
        "--model",
        type=str,
        default="yolo11s.pt",
        help="Base YOLO weights (e.g., yolo11n.pt, yolo11s.pt, yolov8s.pt)",
    )
    parser.add_argument("--epochs", type=int, default=50, help="Number of training epochs")
    parser.add_argument("--patience", type=int, default=15, help="Early stopping patience")
    parser.add_argument("--imgsz", type=int, default=640, help="Input image resolution")
    parser.add_argument(
        "--batch",
        type=int,
        default=16,
        help="Batch size (16 recommended for 6GB VRAM; -1 for auto-batch)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="DataLoader workers (0-4 recommended on Windows)",
    )
    parser.add_argument(
        "--device",
        type=str,
        default="auto",
        help="Device: 'auto', '0', 'cpu'",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=PROJECT_ROOT / "runs" / "detect",
        help="Output directory for Ultralytics runs",
    )
    parser.add_argument("--name", type=str, default="ganoderma_detect", help="Run name")
    parser.add_argument(
        "--export-dir",
        type=Path,
        default=DEFAULT_EXPORT_DIR,
        help="Directory to copy best.pt and metadata JSON",
    )
    # Multi-angle & farm lighting augmentation parameters
    parser.add_argument("--degrees", type=float, default=15.0, help="Random rotation degrees")
    parser.add_argument(
        "--perspective",
        type=float,
        default=0.0005,
        help="Random perspective distortion for angled camera views",
    )
    parser.add_argument("--scale", type=float, default=0.5, help="Random scale gain")
    parser.add_argument("--hsv-v", type=float, default=0.4, help="Brightness jitter gain")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume training from last checkpoint in the run directory",
    )
    return parser.parse_args()


def extract_metrics(results: object) -> dict[str, float]:
    box = getattr(results, "box", None)
    if box is None:
        return {}
    return {
        "mAP50": round(float(getattr(box, "map50", 0.0)), 4),
        "mAP50_95": round(float(getattr(box, "map", 0.0)), 4),
        "precision": round(float(getattr(box, "mp", 0.0)), 4),
        "recall": round(float(getattr(box, "mr", 0.0)), 4),
    }


def main() -> None:
    args = parse_args()
    data_yaml = args.data.resolve()
    if not data_yaml.is_file():
        raise FileNotFoundError(f"Dataset YAML not found: {data_yaml}")

    try:
        from ultralytics import YOLO
    except ImportError as exc:
        raise RuntimeError(
            "Ultralytics is not installed. Run: pip install -r requirements-train.txt"
        ) from exc

    device = resolve_device(args.device)
    print(f"[INFO] Training model={args.model} on data={data_yaml}")
    model = YOLO(args.model)

    results = model.train(
        data=str(data_yaml),
        epochs=args.epochs,
        patience=args.patience,
        imgsz=args.imgsz,
        batch=args.batch,
        workers=args.workers,
        device=device,
        project=str(args.project.resolve()),
        name=args.name,
        exist_ok=True,
        seed=args.seed,
        resume=args.resume,
        degrees=args.degrees,
        perspective=args.perspective,
        scale=args.scale,
        hsv_v=args.hsv_v,
        fliplr=0.5,
        mosaic=1.0,
        plots=True,
    )

    save_dir = Path(getattr(results, "save_dir", args.project / args.name))
    best_weights = save_dir / "weights" / "best.pt"
    if not best_weights.is_file():
        raise FileNotFoundError(f"Expected trained weights not found at {best_weights}")

    export_dir = args.export_dir.resolve()
    export_dir.mkdir(parents=True, exist_ok=True)
    exported_weights = export_dir / f"{args.name}_best.pt"
    shutil.copy2(best_weights, exported_weights)

    trained_model = YOLO(str(exported_weights))
    names = getattr(trained_model, "names", {})
    metadata = {
        "model_version": exported_weights.stem,
        "base_model": args.model,
        "weights_path": str(exported_weights),
        "data_yaml": str(data_yaml),
        "classes": names,
        "epochs": args.epochs,
        "imgsz": args.imgsz,
        "batch": args.batch,
        "device": device,
        "trained_at": datetime.now(UTC).isoformat(),
        "metrics": extract_metrics(results),
    }
    metadata_path = export_dir / f"{args.name}_metadata.json"
    metadata_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"[DONE] Best weights copied to: {exported_weights}")
    print(f"[DONE] Metadata written to:    {metadata_path}")
    print(f"[DONE] Validation metrics:     {metadata['metrics']}")


if __name__ == "__main__":
    main()
