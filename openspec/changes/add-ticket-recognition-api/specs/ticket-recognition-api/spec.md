## ADDED Requirements
### Requirement: Ticket Recognition Endpoint
服务必须 (MUST) 暴露一个带鉴权的 HTTP 接口，让内部客户端在单次请求中提交票据图片并获取结构化识别结果。

#### Scenario: 识别成功
- **GIVEN** 服务使用有效的 `DASHSCOPE_API_KEY` 与 `TICKET_API_KEY=demo` 启动
- **AND** 客户端准备一张大小不超过 8 MB 的 JPEG/PNG 票据
- **WHEN** 客户端以 `multipart/form-data` 请求 `POST /api/v1/tickets/recognize`，同时携带 `X-API-Key: demo`
- **THEN** 服务器返回 HTTP 200，响应形如：
  ```json
  {
    "request_id": "uuid",
    "status": "succeeded",
    "duration_ms": 1200,
    "invoice": {
      "invoice_date": "2024-05-12",
      "invoice_number": "AB1234",
      "issuer_name": "Foo Logistics",
      "receiver_name": "Bar Import",
      "costs": {
        "local_trucking_charge": 1200.0,
        "storage_fee": null,
        "gate_charge": 80.0,
        "tunnel_fee": 0.0,
        "parking_fee": 0.0
      },
      "total_amount": 1420.0,
      "currency": "HKD",
      "logistics": {
        "quantity": 12,
        "weight_kgs": 560.5,
        "volume_cbm": 23.9
      }
    },
    "raw_response": "{...raw DashScope JSON...}",
    "errors": []
  }
  ```
- **AND** 服务日志只记录 `request_id`、文件名哈希、状态和耗时，不输出 OCR 内容。

#### Scenario: 图像质量被拒
- **GIVEN** DashScope 根据提示词返回 `{ "error": "BLURRY" }`
- **WHEN** 客户端以合法 API Key 调用同一接口
- **THEN** 服务器返回 HTTP 422，内容 `{ "status": "rejected", "errors": [{"code": "BLURRY", "message": "blurred document"}], "invoice": null, "raw_response": "{\"error\":\"BLURRY\"}" }`
- **AND** 客户端可据此提示用户重新上传清晰图片。

#### Scenario: DashScope 异常透传
- **GIVEN** DashScope 响应 500 或调用超时
- **WHEN** 服务尝试完成识别
- **THEN** 在用尽配置重试后返回 HTTP 502，正文 `{ "status": "failed", "errors": [{"code": 500, "message": "dashscope_error"}] }`
- **AND** `request_id` 可用于关联服务日志与 DashScope Trace。

### Requirement: API Authentication
所有识别端点必须 (MUST) 通过请求头 API Key 保护，只有授权应用才能提交票据。

#### Scenario: API Key 缺失或错误
- **GIVEN** 环境变量 `TICKET_API_KEY=secret`
- **WHEN** 客户端未携带 `X-API-Key` 或值不等于 `secret`
- **THEN** 服务器返回 HTTP 401 与 `{ "status": "failed", "errors": [{"code": "auth_failed", "message": "invalid api key"}] }`
- **AND** 在读取/解析文件前就终止请求。

### Requirement: Input validation & limits
接口必须 (MUST) 在调用 DashScope 之前拒绝不支持的格式或超限负载，以节省配额。

#### Scenario: 缺少文件字段
- **GIVEN** 客户端未提供 `file` 字段或上传非图片类型
- **WHEN** 调用 `POST /api/v1/tickets/recognize`
- **THEN** 返回 HTTP 400，内容 `{ "status": "failed", "errors": [{"code": "invalid_input", "message": "file is required and must be jpeg/png"}] }`

#### Scenario: 超出体积限制
- **GIVEN** 上传体积超过 `MAX_IMAGE_BYTES`（默认 8 MB）
- **WHEN** 服务接收请求
- **THEN** 立即返回 HTTP 413，并在 `errors` 中告知超限详情。

#### Scenario: 低于体积下限
- **GIVEN** 上传体积小于 `MIN_IMAGE_BYTES`（默认 0.1 MB）
- **WHEN** 服务接收请求
- **THEN** 返回 HTTP 400，内容 `{ "status": "failed", "errors": [{"code": "payload_too_small", "message": "file must be at least 0.10 MB"}] }`
- **AND** DashScope 调用不会被触发，提示用户重新上传更清晰的图片。

### Requirement: Health endpoint
部署必须 (MUST) 暴露轻量健康检查端点，以便基础设施确认服务可用且 DashScope 可达。

#### Scenario: 健康检查反馈
- **WHEN** 访问 `GET /api/health`
- **THEN** 若最近一次 DashScope 探测成功则返回 HTTP 200 与 `{ "status": "ok", "dashscope": "reachable" }`
- **AND** 若探测失败则返回 HTTP 503 与 `{ "status": "degraded", "dashscope": "unreachable" }`，供流量管理组件摘除实例。
