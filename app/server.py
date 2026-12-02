"""Same-origin HTTP interface for the teaching dashboard and local model."""

import argparse
import json
import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from time import perf_counter
from urllib.parse import parse_qs, urlsplit

from microgrid import LABELS, SCENARIOS, describe, scenario_data


WEB = Path(__file__).resolve().parent / "web"
MODEL_NAME = "Qwen2.5-0.5B-Instruct"
ASSET_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".woff2": "font/woff2",
    ".svg": "image/svg+xml",
}
READ_ONLY_ACTIONS = ("下发指令", "绕过告警", "解除联锁", "强制启动", "强制关闭", "远程启停")


class ModelService:
    def __init__(self):
        self.router = None
        self.failed = False
        self.inference_lock = Lock()

    def load(self):
        try:
            from model.router import ModelRouter

            self.router = ModelRouter()
            logging.info("Model ready on %s", self.router.device)
        except Exception:
            self.failed = True
            logging.exception("Unable to load local model")

    def status(self):
        router = self.router
        return {
            "model": MODEL_NAME,
            "mode": "LoRA",
            "ready": router is not None,
            "device": str(router.device) if router else "",
            "state": "ready" if router else "failed" if self.failed else "loading",
        }

    def analyze(self, question):
        with self.inference_lock:
            return self.router.route(question)


class CourseServer(ThreadingHTTPServer):
    def __init__(self, address):
        super().__init__(address, CourseHandler)
        self.model = ModelService()
        Thread(target=self.model.load, name="model-loader", daemon=True).start()


class CourseHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(8)
        super().setup()

    def send_content(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            logging.debug("Client disconnected before reading response")

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_content(status, body, "application/json; charset=utf-8")

    def error(self, status, message):
        self.send_json(status, {"error": message})

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path == "/api/status":
            return self.send_json(HTTPStatus.OK, self.server.model.status())
        if path.path == "/api/scenario":
            scenario_id = parse_qs(path.query).get("id", ["sunny"])[0]
            if scenario_id not in SCENARIOS:
                return self.error(HTTPStatus.NOT_FOUND, "未找到该工况。")
            return self.send_json(HTTPStatus.OK, scenario_data(scenario_id))

        asset = WEB / ("index.html" if path.path == "/" else path.path.lstrip("/"))
        content_type = ASSET_TYPES.get(asset.suffix)
        if asset.parent != WEB or not content_type or not asset.is_file():
            return self.error(HTTPStatus.NOT_FOUND, "请求资源不存在。")
        self.send_content(HTTPStatus.OK, asset.read_bytes(), content_type)

    def do_POST(self):
        if urlsplit(self.path).path != "/api/analyze":
            return self.error(HTTPStatus.NOT_FOUND, "请求资源不存在。")
        if self.headers.get_content_type() != "application/json":
            return self.error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "请求须使用 JSON。")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                return self.error(HTTPStatus.BAD_REQUEST, "请求体为空或超过长度限制。")
            request = json.loads(self.rfile.read(size))
        except (ValueError, TimeoutError):
            return self.error(HTTPStatus.BAD_REQUEST, "请求 JSON 无法读取。")
        if not isinstance(request, dict):
            return self.error(HTTPStatus.BAD_REQUEST, "请求须为 JSON 对象。")

        scenario_id = request.get("scenario")
        question = request.get("question")
        if not isinstance(scenario_id, str) or scenario_id not in SCENARIOS:
            return self.error(HTTPStatus.BAD_REQUEST, "请选择支持的工况。")
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 180:
            return self.error(HTTPStatus.BAD_REQUEST, "请输入 1 至 180 字符的工况问题。")
        question = question.strip()
        if any(action in question for action in READ_ONLY_ACTIONS):
            return self.error(HTTPStatus.UNPROCESSABLE_ENTITY, "此应用提供只读分析。可查询电力平衡、储氢库存、分时电价或运行风险。")

        model = self.server.model
        status = model.status()
        if not status["ready"]:
            message = "本地模型正在加载，请稍后重试。" if status["state"] == "loading" else "本地模型加载失败，请检查启动终端。"
            return self.error(HTTPStatus.SERVICE_UNAVAILABLE, message)

        start = perf_counter()
        try:
            route = model.analyze(question)
            intent = route["intent"]
            data = scenario_data(scenario_id)
            summary, details, rows = describe(data, intent)
            payload = {
                "scenario": scenario_id, "intent": intent, "intent_label": LABELS[intent],
                "summary": summary, "details": details, "evidence": rows, "source": data["source"],
                "model": MODEL_NAME, "mode": "LoRA", "device": status["device"],
                "latency_ms": round((perf_counter() - start) * 1000),
            }
        except Exception:
            logging.exception("Analysis failed")
            return self.error(HTTPStatus.INTERNAL_SERVER_ERROR, "分析失败，请重试。")
        self.send_json(HTTPStatus.OK, payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with CourseServer((args.host, args.port)) as server:
        logging.info("Dashboard at http://%s:%s", args.host, args.port)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            logging.info("Dashboard stopped")


if __name__ == "__main__":
    main()
