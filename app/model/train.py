"""Reproduce the LoRA fit and paired held-out evaluation."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from importlib.metadata import version
import json
from pathlib import Path
import platform
import random
import time

import torch
import torch.nn.functional as F
from peft import LoraConfig, TaskType, get_peft_model

from .router import (
    HERE, INTENTS, MODEL_ID, MODEL_REVISION, encode_questions,
    label_ids, last_logits, load_base, select_device,
)


def read_samples(path):
    rows = [line.split("\t", 1) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [(question, INTENTS.index(intent)) for intent, question in rows]


def minibatches(rows, size):
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def metrics(targets, predictions):
    confusion = [[0] * len(INTENTS) for _ in INTENTS]
    for truth, prediction in zip(targets, predictions, strict=True):
        confusion[truth][prediction] += 1
    per_class = {}
    for i, intent in enumerate(INTENTS):
        hits = confusion[i][i]
        true_count = sum(confusion[i])
        predicted_count = sum(row[i] for row in confusion)
        per_class[intent] = {
            "support": true_count,
            "precision": hits / predicted_count if predicted_count else 0.0,
            "recall": hits / true_count if true_count else 0.0,
            "f1": 2 * hits / (true_count + predicted_count) if true_count + predicted_count else 0.0,
        }
    correct = sum(confusion[i][i] for i in range(len(INTENTS)))
    return {
        "correct": correct,
        "accuracy": correct / len(targets),
        "macro_f1": sum(row["f1"] for row in per_class.values()) / len(INTENTS),
        "per_class": per_class,
        "confusion_labels": list(INTENTS),
        "confusion_truth_by_prediction": confusion,
    }


@torch.inference_mode()
def evaluate(model, tokenizer, rows, size, labels, device):
    model.eval()
    predictions = []
    scores = []
    for batch in minibatches(rows, size):
        questions = [text for text, _ in batch]
        logits = last_logits(model, encode_questions(tokenizer, questions, device))
        confidence, indices = logits[:, labels].softmax(dim=-1).max(dim=-1)
        predictions.extend(indices.cpu().tolist())
        scores.extend(confidence.cpu().tolist())
    return metrics([target for _, target in rows], predictions), predictions, scores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "adapter")
    parser.add_argument("--metrics", type=Path, default=HERE / "evaluation.json")
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--seed", type=int, default=214)
    parser.add_argument("--learning-rate", type=float, default=5e-4)
    args = parser.parse_args()
    if args.epochs < 1 or args.batch_size < 1 or args.learning_rate <= 0:
        parser.error("epochs, batch size, and learning rate must be positive")

    train_rows = read_samples(HERE / "data" / "train.tsv")
    test_rows = read_samples(HERE / "data" / "test.tsv")
    train_texts, test_texts = [{text for text, _ in rows} for rows in (train_rows, test_rows)]
    if len(train_texts) != len(train_rows) or len(test_texts) != len(test_rows) or train_texts & test_texts:
        raise ValueError("Questions overlap within or between datasets")

    rng = random.Random(args.seed)
    torch.manual_seed(args.seed)
    device = select_device()
    tokenizer, base = load_base(device)
    labels = label_ids(tokenizer)
    baseline, baseline_predictions, baseline_scores = evaluate(
        base, tokenizer, test_rows, args.batch_size, labels, device
    )
    print(f"Base correct: {baseline['correct']}/{len(test_rows)}", flush=True)

    config = LoraConfig(
        r=8, lora_alpha=16, lora_dropout=0.05, target_modules=["q_proj", "v_proj"],
        bias="none", task_type=TaskType.CAUSAL_LM,
    )
    model = get_peft_model(base, config)
    learnable = [parameter for parameter in model.parameters() if parameter.requires_grad]
    optimizer = torch.optim.AdamW(learnable, lr=args.learning_rate, weight_decay=0.0)
    trainable_count, all_count = model.get_nb_trainable_parameters()
    losses = []
    start = time.perf_counter()
    steps = 0
    peak_allocated_mib = None
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()

    for epoch in range(args.epochs):
        model.train()
        rng.shuffle(train_rows)
        sum_loss = 0.0
        for batch in minibatches(train_rows, args.batch_size):
            questions, targets = zip(*batch, strict=True)
            expected = torch.tensor([labels[target] for target in targets], device=device)
            encoded = encode_questions(tokenizer, questions, device)
            optimizer.zero_grad(set_to_none=True)
            loss = F.cross_entropy(last_logits(model, encoded), expected)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(learnable, max_norm=1.0)
            optimizer.step()
            sum_loss += loss.item() * len(batch)
            steps += 1
        losses.append(sum_loss / len(train_rows))
        print(f"Epoch {epoch + 1}/{args.epochs}: loss {losses[-1]:.6f}", flush=True)

    if device == "cuda":
        torch.cuda.synchronize()
        peak_allocated_mib = round(torch.cuda.max_memory_allocated() / (1024 ** 2), 1)
    train_seconds = time.perf_counter() - start
    adapted, adapted_predictions, adapted_scores = evaluate(
        model, tokenizer, test_rows, args.batch_size, labels, device
    )

    model.peft_config["default"].base_model_name_or_path = MODEL_ID
    model.peft_config["default"].revision = MODEL_REVISION
    args.out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(args.out, safe_serialization=True, save_embedding_layers=False)

    report = {
        "ran_at_utc": datetime.now(timezone.utc).isoformat(),
        "base_model": MODEL_ID,
        "base_model_revision": MODEL_REVISION,
        "environment": {
            "python": platform.python_version(),
            "device": device,
            "device_name": torch.cuda.get_device_name() if device == "cuda" else platform.processor(),
            "torch": torch.__version__,
            "transformers": version("transformers"),
            "peft": version("peft"),
            "compute_dtype": str(base.dtype),
        },
        "train": {
            "data_origin": "Hand-authored synthetic questions. No real site data.",
            "size": len(train_rows),
            "per_class": dict(Counter(INTENTS[i] for _, i in train_rows)),
            "seed": args.seed,
            "epochs": args.epochs,
            "batch_size": args.batch_size,
            "steps": steps,
            "learning_rate": args.learning_rate,
            "optimizer": "AdamW",
            "loss": "Full-vocabulary cross entropy for the expected next token",
            "epoch_mean_loss": losses,
            "seconds": round(train_seconds, 3),
            "peak_allocated_cuda_mib": peak_allocated_mib,
            "lora": {"rank": 8, "alpha": 16, "dropout": 0.05, "target_modules": ["q_proj", "v_proj"]},
            "trainable_parameters": trainable_count,
            "all_parameters_with_adapter": all_count,
            "trainable_percent": trainable_count / all_count * 100,
            "adapter_bytes": (args.out / "adapter_model.safetensors").stat().st_size,
        },
        "test": {
            "size": len(test_rows),
            "protocol": "Same prompt, candidate token set and held-out samples for base and LoRA.",
            "base": baseline,
            "lora": adapted,
            "predictions": [
                {
                    "question": question,
                    "expected": INTENTS[truth],
                    "base": INTENTS[base_idx],
                    "base_score": base_score,
                    "lora": INTENTS[lora_idx],
                    "lora_score": lora_score,
                }
                for (question, truth), base_idx, lora_idx, base_score, lora_score in zip(
                    test_rows, baseline_predictions, adapted_predictions, baseline_scores,
                    adapted_scores, strict=True,
                )
            ],
        },
    }
    args.metrics.parent.mkdir(parents=True, exist_ok=True)
    args.metrics.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"LoRA correct: {adapted['correct']}/{len(test_rows)}", flush=True)
    print(f"Adapter and evaluation written. Training: {train_seconds:.2f} s", flush=True)


if __name__ == "__main__":
    main()
