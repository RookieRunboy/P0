# Proposal: 票据识别接口

## 问题陈述
- 当前 `qwen_batch_extract.py` 只能在命令行下批量读取本地图片，协作者必须登录服务器、学习脚本参数并手动整理票据文件，协同效率低。
- 业务团队需要一个 HTTP API，只需上传一张票据即可拿到结构化字段。但仓库中没有可复用的接口层、鉴权逻辑或健康检查机制。
- 若继续沿用 CLI 工具，无法满足多用户并发、最小权限访问以及上游工作流系统对 “请求即响应” 的集成需求。

## 方案概述
1. 新增 FastAPI 应用 `ticket_api_server.py`，提供 `POST /api/v1/tickets/recognize`，接受 multipart JPEG/PNG 并返回包含 `status`、结构化字段、原始模型输出和耗时的 JSON。
2. 使用 `X-API-Key` 请求头并由 `TICKET_API_KEY` 环境变量校验，缺失或错误时在读取请求体之前直接返回 401。
3. 将 `process_one` 中的单图识别逻辑抽取成可复用的 `TicketRecognizer`，CLI 与 HTTP 共享限流、重试、提示词及 JSON 解析流程。
4. 校验上传大小与类型（默认 8 MB），当提示词判断图像质量不合格时返回 422（`status=rejected`）；DashScope 异常映射到 5xx，并在 `errors` 中给出机器可读的错误码。
5. 新增 `GET /api/health`，返回服务就绪状态与最近一次 DashScope 连通性结果，并在文档中补充依赖、环境变量和 `uvicorn` 运行示例。
6. 编写回归测试，mock `MultiModalConversation`，覆盖成功、质量拒绝、鉴权失败以及输入缺陷等路径。

## 影响与约束
- 新增 FastAPI、Uvicorn 依赖，部署环境需与现有 DashScope/Pillow 依赖一同安装。
- 服务继续复用 `.qwen_tmp/` 目录缓存缩放图片，默认上传上限 8 MB 以控制内存与网络成本。
- `TicketRecognizer` 必须保持 CLI 原有行为（限流、重试、日志等），保证批处理输出与性能不回归。
- API 响应与日志禁止泄露敏感信息（API Key、OCR 内容），仅记录哈希化的文件名与生成的 `request_id`。
