const FIRST_SHARD = "./model-assets/qwen-microgrid-q4-00001-of-00007.gguf";
const SYSTEM_PROMPT = [
  "你是电氢微电网值班助手。选择与问题主要诉求最相符的类别，只输出一个字母。",
  "A：全站概览、交接班摘要或电氢两侧的总体对比。",
  "B：电侧功率、用电负荷、光伏、蓄电池或电力平衡。",
  "C：氢侧产用、储氢余量、电解槽或燃料电池的制氢用氢过程。",
  "D：告警、超阈值、保护、设备停机或故障核查。",
  "E：电价、购电费用、电费比较或分时电价策略。",
].join("\n");

const INTENTS = {
  A: "overview",
  B: "electric",
  C: "hydrogen",
  D: "alert",
  E: "tariff",
};

let model;
let loading;
let pendingClassification = Promise.resolve();

export function loadModel({ onProgress } = {}) {
  if (model) return Promise.resolve();
  if (loading) return loading;

  loading = (async () => {
    onProgress?.({ message: "正在初始化浏览器推理环境" });
    const { Wllama, LoggerWithoutDebug } = await import("./vendor/wllama/wllama.js");
    const instance = new Wllama({
      default: new URL("./vendor/wllama/wllama.wasm", import.meta.url).href,
    }, {
      suppressNativeLog: true,
      logger: LoggerWithoutDebug,
      parallelDownloads: 3,
      allowOffline: true,
    });

    try {
      await instance.loadModelFromUrl(new URL(FIRST_SHARD, import.meta.url).href, {
        n_ctx: 768,
        n_threads: 1,
        n_gpu_layers: 0,
        progressCallback: ({ loaded, total }) => onProgress?.({
          loaded,
          total,
          message: loaded >= total ? "正在载入量化权重" : "正在下载量化权重",
        }),
      });
      model = instance;
      onProgress?.({ message: "浏览器模型已就绪" });
    } catch (error) {
      await instance.exit().catch(() => {});
      throw error;
    }
  })().finally(() => {
    loading = undefined;
  });

  return loading;
}

export function classify(question) {
  if (!model) return Promise.reject(new Error("浏览器模型尚未就绪。"));
  if (typeof question !== "string" || !question.trim()) {
    return Promise.reject(new Error("请输入问题。"));
  }

  const content = question.trim().replaceAll("<|", "＜|");
  const prompt = `<|im_start|>system\n${SYSTEM_PROMPT}<|im_end|>\n<|im_start|>user\n${content}<|im_end|>\n<|im_start|>assistant\n`;

  const result = pendingClassification.then(async () => {
    const response = await model.createCompletion({
      prompt,
      temperature: 0,
      repeat_penalty: 1,
      grammar: "root ::= [A-E]",
      max_tokens: 1,
      cache_prompt: true,
    });
    const label = response.choices[0]?.text.trim();
    if (!Object.hasOwn(INTENTS, label)) {
      throw new Error("模型未返回有效意图，请换一种问法后重试。");
    }
    return INTENTS[label];
  });

  pendingClassification = result.catch(() => {});
  return result;
}
