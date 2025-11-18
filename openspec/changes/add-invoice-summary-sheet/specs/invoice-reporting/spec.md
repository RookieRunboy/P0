## ADDED Requirements
### Requirement: 发票汇总工作表
系统 MUST 在完成所有票据明细写入后于同一 Excel 文件中新建 “Summary” 工作表，用于展示整体指标与批次信息。

#### Scenario: 成功失败统计
- **GIVEN** 批处理运行至少一张票据
- **WHEN** 明细写入完成
- **THEN** Summary 必须展示成功数量、失败数量、成功率（保留两位小数）、总金额与平均金额
- **AND** 指标值应来源于本次运行的明细结果，无需重新扫描输入文件

#### Scenario: 失败原因 TOP3
- **GIVEN** 失败记录存在 `error_code` 或 `error_message`
- **WHEN** 生成 Summary
- **THEN** 系统需按照出现频次列出 Top3 失败原因，并给出对应的计数

#### Scenario: 批次元数据
- **GIVEN** 批处理命令包含输出文件名及开始/结束时间戳
- **WHEN** 构建 Summary
- **THEN** Summary 顶部需展示批次 ID（可采用输出文件名）、开始时间、结束时间、调用 API 总次数与失败次数
