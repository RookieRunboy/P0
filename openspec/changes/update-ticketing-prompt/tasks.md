## Implementation Tasks
1. [x] 更新 `qwen_batch_extract.PROMPT`：强调票务/票据通用场景、列举典型票务示例，并保证质检只有在"非票务/票据"时才返回 `NOT_A_DOCUMENT`。
2. [x] 同步文档（如 `multimodal_overview.txt`），说明提示词已覆盖票务凭证，指导调用方在字段缺失时接受 `null`/`0`。
3. [x] 运行 `pytest tests/test_ticket_recognizer.py tests/test_ticket_api_server.py` 确认共享逻辑未回归。
