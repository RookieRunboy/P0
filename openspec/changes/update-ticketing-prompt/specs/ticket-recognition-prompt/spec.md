## ADDED Requirements
### Requirement: Ticketing Prompt Coverage
提示词必须 (MUST) 明确告知 Qwen 同时支持发票与更广泛的票务凭证（停车票、登机牌、码头放行条等），并鼓励在字段缺失时以 `null`/`0` 占位，而非拒绝识别。

#### Scenario: 票务凭证通过质检
- **GIVEN** 上传的图像是一张停车票或通行条，属于票务凭证但非传统发票
- **WHEN** CLI 或 API 使用共享的 `PROMPT` 调用 Qwen
- **THEN** 模型会将其视为有效票据进入第二阶段提取，缺失字段以 `null` 或 `0` 返回，而不是 `{"error":"NOT_A_DOCUMENT"}`。

#### Scenario: 非票据仍被拒绝
- **GIVEN** 上传的是风景照或聊天记录，不属于票据/票务
- **WHEN** 经过提示词质量检查
- **THEN** 模型返回 `{"error":"NOT_A_DOCUMENT"}` 或其他质量错误，被 API 映射为 `status=rejected` 以提醒用户提供合规的票务或票据。
