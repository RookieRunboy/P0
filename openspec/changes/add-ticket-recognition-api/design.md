# Design: 票据识别接口

## 概览
计划用 FastAPI 对现有 DashScope 抽取逻辑做一层包装，让其他系统只需发起一次 HTTP 请求即可获取单张票据的结构化结果。批处理脚本仍然保留，但图像缩放、DashScope 调用、重试等核心逻辑将由新的 `TicketRecognizer` 组件统一承载。

## 组件划分
1. **TicketRecognizer**
   - 封装现有 `process_one` 中的流程：图像缩放、提示词构建、DashScope 调用、重试退避和响应解析。
   - 暴露 `recognize(bytes | Path, filename) -> TicketResult`，其中 `TicketResult` dataclass 包含 `status`、`invoice`、`raw_response`、`duration_ms`、`errors` 等字段。
   - 支持配置模型名、QPS、重试次数、提示词，CLI 和 HTTP 可注入各自需求。

2. **FastAPI 服务（`ticket_api_server.py`）**
   - 提供 `POST /api/v1/tickets/recognize`（上传票据）与 `GET /api/health`（存活/连通性检查）。
   - 复用现有 `RateLimiter`，在进程级别控制对 DashScope 的请求速率，无论有多少并发 HTTP worker。
   - 通过线程池调用 `TicketRecognizer`，避免 DashScope 阻塞事件循环。

## 请求生命周期
1. 客户端使用 `multipart/form-data` 提交 `file` 字段（JPEG/PNG，<= 8 MB），可选提供 `request_id`。
2. 中间件先校验 `X-API-Key`，无效时直接返回 401，避免浪费 IO。
3. 服务器将内容缓存在内存或 `SpooledTemporaryFile` 中，只有在需要缩放时才写入 `.qwen_tmp/`。
4. `TicketRecognizer` 读取字节流、执行缩放、调用 DashScope。
5. 识别结果标准化为：
   ```json
   {
     "status": "succeeded | rejected | failed",
     "invoice": {...},
     "raw_response": "{...}",
     "errors": [],
     "duration_ms": 1534
   }
   ```
6. HTTP 处理函数补充 `request_id`、`received_at`，根据 `status` 返回 200 / 422 / 5xx。

## 鉴权与限流
- 每个请求都必须携带匹配 `TICKET_API_KEY` 的 `X-API-Key`，否则在读取文件前返回 401。
- `MAX_IMAGE_BYTES` 环境变量默认 8 MB，超限直接返回 413。
- 限流逻辑驻留在 `TicketRecognizer` 内部，API 进程启动时创建单例，CLI 也可共享。

## 错误映射
- **模型质量拒绝**：提示词会先判定质量，若返回 `{"error": "BLURRY"}`，则映射为 `status=rejected`、HTTP 422，并在 `errors` 中附理由。
- **DashScope 异常（4xx/5xx）**：携带上游错误码与信息，最终返回 502（或 429），并记录 `request_id` 以便排查。
- **输入校验**：缺少文件或 MIME 不合法返回 400；超出大小限制返回 413。

## 部署要点
- 推荐命令：`uvicorn ticket_api_server:app --host 0.0.0.0 --port 8080`。
- 依赖：`fastapi`、`uvicorn[standard]`、以及现有的 `dashscope`、`pillow`。
- 日志仅包含 `request_id`、文件名哈希、耗时、最终状态，不记录原始 OCR 文本或密钥。
