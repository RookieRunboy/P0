## Implementation Tasks
1. [x] 抽取单图识别逻辑：新增 `ticket_recognizer.py`（或同名模块），封装缩放、DashScope 调用、限流与重试、JSON 解析；通过 mock `MultiModalConversation` 为该模块补充单元测试。
2. [x] 新建 FastAPI 服务 `ticket_api_server.py`，实现 `POST /api/v1/tickets/recognize` 与 `GET /api/health`，包含 `X-API-Key` 鉴权、上传大小/类型校验、request_id 生成及统一响应结构。
3. [x] 编写 API 层测试：使用 FastAPI `TestClient`，mock 识别器以覆盖成功、质量拒绝、鉴权失败、缺少文件等场景。
4. [x] 更新文档：记录依赖安装、环境变量、`uvicorn` 启动示例与 `curl` 请求示例，说明 CLI 路径保持向后兼容。
