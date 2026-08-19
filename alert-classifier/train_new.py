"""
Training entry point.

Usage:
  python train_new.py
  python train_new.py --data data/alerts_dataset_augmented_targeted.xlsx
  python train_new.py --output models/sbert_classifier.joblib
"""
import argparse
import logging
from utils.config import get_config
from utils.logger import setup_logger
from core.model_trainer import ModelTrainer
from core.evaluator import Evaluator

logger = setup_logger("training")
config = get_config()


def main():
    parser = argparse.ArgumentParser(description="Train alert classifier")
    parser.add_argument("--data",   default=config.dataset_path, help="Path to training dataset")
    parser.add_argument("--output", default=config.model_path,   help="Output model path")
    args = parser.parse_args()

    logger.info("=" * 60)
    logger.info("ALERT CLASSIFIER TRAINING")
    logger.info("=" * 60)
    logger.info(f"Data        : {args.data}")
    logger.info(f"Output      : {args.output}")
    logger.info(f"SBERT       : {config.sbert_model}")
    logger.info(f"Calib       : {config.calibration_method}")
    logger.info("=" * 60)

    trainer = ModelTrainer(
        sbert_model=config.sbert_model,
        evaluator=Evaluator(),
        test_size=config.test_size,
        random_state=config.random_state,
        cv_folds=config.cv_folds,
        calibration_method=config.calibration_method,
        calibration_cv=config.calibration_cv,
    )

    report = trainer.run_training_pipeline(args.data, args.output)

    logger.info("=" * 60)
    logger.info("TRAINING COMPLETED")
    logger.info("=" * 60)
    logger.info(f"Dataset size : {report['dataset_size']}")
    logger.info(f"CV F1        : {report['cv_f1_mean']:.4f} +/- {report['cv_f1_std']:.4f}")
    logger.info(f"Train F1     : {report.get('train_weighted_f1', 0.0):.4f}")
    logger.info(f"Test F1      : {report['weighted_f1']:.4f}")
    logger.info("=" * 60)

    _print_metrics_table(report)


def _print_metrics_table(report: dict):
    """Print a formatted per-class metrics table after training."""
    per_class = report.get("per_class", {})
    if not per_class:
        return

    print()
    print("=" * 76)
    print("  MODEL METRICS - PER CLASS")
    print("=" * 76)
    print(f"  Dataset    : {report.get('dataset_size', '?')} samples")
    print(f"  Test set   : {report.get('test_size', '?')} samples")
    print(f"  Train F1   : {report.get('train_weighted_f1', 0)*100:.2f}%")
    print(f"  Weighted F1: {report.get('weighted_f1', 0)*100:.2f}%")
    print(f"  Macro F1   : {report.get('macro_f1', 0)*100:.2f}%")
    print(f"  CV F1      : {report.get('cv_f1_mean', 0)*100:.2f}% +/- {report.get('cv_f1_std', 0)*100:.2f}%")
    print()
    print(f"  {'Class':<28} {'Precision':>10} {'Recall':>8} {'F1':>8} {'Support':>8} {'FP est.':>10}")
    print(f"  {'-'*72}")

    for cls, m in sorted(per_class.items()):
        p   = m["precision"]
        r   = m["recall"]
        f1  = m["f1-score"]
        sup = int(m["support"])
        fp  = round(sup * (1 - p) / p) if p > 0 else 0
        flag = " [!]" if f1 < 0.90 else ""
        print(f"  {cls:<28} {p*100:>9.1f}% {r*100:>7.1f}% {f1*100:>7.1f}% {sup:>8} {fp:>10}{flag}")

    print("=" * 76)
    print()


if __name__ == "__main__":
    main()
