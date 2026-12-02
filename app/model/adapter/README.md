---
base_model: Qwen/Qwen2.5-0.5B-Instruct
library_name: peft
pipeline_tag: text-generation
language: zh
tags:
- lora
- microgrid
---

# 电氢耦合微电网问答意图适配器

用于识别工况概览、电力平衡、储氢分析、运行风险和分时电价。应用使用基座模型在五个单词元标签中择一，再由程序从合成场景计算数值证据。

- 基座修订号为 7ae557604adf67be50417f59c2c2f167def9a775。
- LoRA 的秩为 8，缩放系数为 16，应用于查询投影与数值投影。
- 100 条合成问题用于训练，35 条合成问题用于对照测试。适配后答对 32 条。
- 训练过程和逐条结果见上一级目录的 evaluation.json。使用步骤见项目根目录的 README.md。

模型和数据用于课堂演示。数据中不含实际设备记录。
