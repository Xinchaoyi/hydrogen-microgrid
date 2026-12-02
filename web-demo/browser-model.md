# 浏览器模型

网页在访问者的浏览器内运行 Qwen2.5-0.5B-Instruct。基础模型使用修订版 `7ae557604adf67be50417f59c2c2f167def9a775`，合并本课程项目的 LoRA 参数后，导出为 GGUF 并生成 Q4_K_M 量化权重。共享的词嵌入矩阵使用 Q4_0。该派生权重适用随附的 Apache-2.0 许可。 [Qwen 基础模型](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct)

浏览器从相同网站下载七个 GGUF 分片，合计 329,740,800 字节。Wllama 4.0.0 提供 WebAssembly 推理，在 CPU 上使用一个线程。网页对模型的输出施加 A 至 E 的单字符语法约束，标签映射沿用训练代码。工况指标和问答中的数值来源于三个教学工况的计算结果。 [Wllama 运行时](https://github.com/ngxson/wllama)

本地 HTTP 验证使用 Microsoft Edge。网页预设的五个意图示例均识别正确。以仓库中的 35 条合成测试题验证，量化网页模型识别正确 30 条，准确率为 85.71%。该结果反映这批合成问题的分类表现。

复现使用 Transformers 与 PEFT 以 FP32 合并权重，保存 FP16 中间权重及原分词器。随后用 llama.cpp b6900 的转换脚本导出 F16 GGUF，再运行 `llama-quantize --token-embedding-type Q4_0 input-f16.gguf output-q4.gguf Q4_K_M` 和 `llama-gguf-split --split-max-size 62M output-q4.gguf qwen-microgrid-q4`。量化和分片工具版本为 llama.cpp b12898。
