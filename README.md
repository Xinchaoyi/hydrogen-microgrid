---
title: 电氢耦合微电网运行助手
sdk: docker
app_port: 7860
---

# 电氢耦合微电网运行助手

[打开公开网页演示](https://xinchaoyi.github.io/hydrogen-microgrid/)

网页加载后即可切换三组工况并查看运行曲线。首次提问会下载约 340 MB 的模型和运行组件。浏览器使用 WebAssembly 运行合并并量化后的 Qwen2.5 与 LoRA，根据意图展示当前工况的数据依据。网页发布文件位于本仓库的 [gh-pages 分支](https://github.com/Xinchaoyi/hydrogen-microgrid/tree/gh-pages)。

Web 界面展示三组电氢微电网教学工况。Qwen2.5-0.5B-Instruct 和适配器在服务端识别中文问题意图，Python 根据工况给出数值、时段和单位。首次部署构建镜像时下载约 1 GB 的基础权重。代码仓库包含训练好的 LoRA 适配器、合成语料和评估记录。

## Python 服务与 Docker 部署

若需独立托管 Python 版，根目录应直接包含 Dockerfile、README.md 和 app 目录。容器托管平台可以为 Python 版提供 HTTPS 访问地址。

可用的路径包括已有 Docker 主机，或支持 Docker 的 Hugging Face Space。使用 Hugging Face 时创建公开的 Docker Space，并将本目录内容提交到该 Space 的仓库。容器在 7860 端口服务。平台的 Docker Space 创建资格和空闲休眠规则见 [Hugging Face Spaces 官方文档](https://huggingface.co/docs/hub/spaces-overview)。

在支持从 GitHub 仓库构建的其他容器平台，选择本仓库的 Dockerfile。应用读取平台注入的 PORT，默认端口为 7860。CPU 运行建议预留至少 4 GiB 内存。容器首次加载模型时，图表可先使用，问答在状态栏显示模型已就绪后可用。

## 使用与检查

打开部署平台提供的网址，选择「光伏高出力」，输入「中午的光伏出力如何影响购电？」。正确响应会给出 12:00 时段的光伏出力 288 kW，并在数据依据中列出并网功率 −93 kW。随后切换「晚峰高负荷」并询问运行风险，可观察购电超限解释。

容器也可在有 Docker 的电脑上运行。

~~~shell
docker build -t hydrogen-microgrid .
docker run --rm -p 7860:7860 hydrogen-microgrid
~~~

访问 [本机容器页面](http://127.0.0.1:7860/)。也可查询 /api/status，回复中的 ready 为 true 时模型可用。
