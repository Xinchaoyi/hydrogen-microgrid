"""Classify a Chinese microgrid question with one Qwen forward pass."""

import os
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer


HERE = Path(__file__).resolve().parent
MODEL_ID = "Qwen/Qwen2.5-0.5B-Instruct"
MODEL_REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
INTENTS = ("overview", "electric", "hydrogen", "alert", "tariff")
LABELS = ("A", "B", "C", "D", "E")
SYSTEM_PROMPT = (
    "你是电氢微电网值班助手。选择与问题主要诉求最相符的类别，只输出一个字母。\n"
    "A：全站概览、交接班摘要或电氢两侧的总体对比。\n"
    "B：电侧功率、用电负荷、光伏、蓄电池或电力平衡。\n"
    "C：氢侧产用、储氢余量、电解槽或燃料电池的制氢用氢过程。\n"
    "D：告警、超阈值、保护、设备停机或故障核查。\n"
    "E：电价、购电费用、电费比较或分时电价策略。"
)
MAX_TOKENS = 512


def base_model_source():
    override = os.environ.get("MICROGRID_BASE_MODEL")
    if override:
        if not Path(override).is_dir():
            raise FileNotFoundError(f"MICROGRID_BASE_MODEL 目录不存在：{override}")
        return override, {}
    runtime = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "HydrogenMicrogridRuntime"
    for candidate in (HERE / "base_model", runtime / "Qwen2.5-0.5B-Instruct"):
        if (candidate / "model.safetensors").is_file() and (candidate / "config.json").is_file():
            return str(candidate), {}
    return MODEL_ID, {"revision": MODEL_REVISION}


def select_device():
    device = os.environ.get("MICROGRID_DEVICE", "auto").lower()
    if device not in {"auto", "cpu", "cuda"}:
        raise ValueError("MICROGRID_DEVICE 仅支持 auto、cpu 或 cuda")
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("当前 PyTorch 环境无法使用 CUDA")
    if device == "auto":
        return "cuda" if torch.cuda.is_available() else "cpu"
    return device


def load_base(device):
    source, options = base_model_source()
    tokenizer = AutoTokenizer.from_pretrained(source, padding_side="left", **options)
    if device == "cpu":
        torch.set_num_threads(min(torch.get_num_threads(), 8))
    dtype = torch.bfloat16 if device == "cuda" and torch.cuda.is_bf16_supported() else torch.float32
    base = AutoModelForCausalLM.from_pretrained(
        source, torch_dtype=dtype, attn_implementation="sdpa", use_safetensors=True, **options
    )
    base = base.to(device)
    base.config.use_cache = False
    return tokenizer, base


def label_ids(tokenizer):
    encoded = [tokenizer.encode(label, add_special_tokens=False) for label in LABELS]
    if any(len(ids) != 1 for ids in encoded) or len({ids[0] for ids in encoded}) != len(LABELS):
        raise RuntimeError("分类标签必须对应互异的单个词元")
    return [ids[0] for ids in encoded]


def encode_questions(tokenizer, questions, device):
    prompts = [
        tokenizer.apply_chat_template(
            [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}],
            tokenize=False,
            add_generation_prompt=True,
        )
        for question in questions
    ]
    # Keep the assistant prefix and most recent question tokens for long inputs.
    tokenizer.truncation_side = "left"
    return tokenizer(
        prompts, add_special_tokens=False, padding=True, truncation=True,
        max_length=MAX_TOKENS, return_tensors="pt",
    ).to(device)


def last_logits(model, batch):
    return model(**batch, logits_to_keep=1).logits[:, -1, :].float()


class ModelRouter:
    """Return the highest-scoring intent and candidate-normalized score."""

    def __init__(self):
        self.device = select_device()
        self.backend = "qwen2.5-0.5b-lora"
        adapter = Path(os.environ.get("MICROGRID_ADAPTER", HERE / "adapter")).resolve()
        if not (adapter / "adapter_model.safetensors").is_file():
            raise FileNotFoundError(f"LoRA 适配器文件缺失：{adapter}")
        self.tokenizer, base = load_base(self.device)
        self.model = PeftModel.from_pretrained(base, adapter).eval()
        self.label_token_ids = label_ids(self.tokenizer)

    @torch.inference_mode()
    def route(self, question):
        if not isinstance(question, str) or not question.strip():
            raise ValueError("问题不能为空")
        batch = encode_questions(self.tokenizer, [question.strip()], self.device)
        scores = last_logits(self.model, batch)[0, self.label_token_ids].softmax(dim=-1)
        score, index = scores.max(dim=0)
        return {"intent": INTENTS[index.item()], "score": float(score), "backend": self.backend}
