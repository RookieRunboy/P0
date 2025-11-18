# Project Context

## Purpose
本项目旨在批量处理票据扫描件，调用通义千问 DashScope 多模态能力识别并抽取关键字段，然后把结果写入 Excel 工作簿，帮助财务或风控团队快速整理票据数据。

## Tech Stack
- Python 3.10+ 脚本化管线
- DashScope MultiModalConversation（千问多模态 API）
- Pillow/PIL 处理图像尺寸
- OpenPyXL 生成与更新发票结果工作簿

## Project Conventions

### Code Style
遵循 PEP 8，使用 4 空格缩进与蛇形命名。配置常量集中在脚本顶部，命名沿用 `*_fee`、`*_charge` 等既有字段，敏感信息通过环境变量（如 `DASHSCOPE_API_KEY`）传入。

### Architecture Patterns
核心脚本 `qwen_batch_extract.py` 负责调度：遍历样本图片、缓存缩放图至 `.qwen_tmp/`、调用 API、聚合响应并写入 Excel。任何新工具脚本放在 `tools/` 下，保持代码与原始票据样本分离。

### Testing Strategy
尚无自动化测试；新增功能需附带最小回归脚本或说明。手动验证可用 `python3 qwen_batch_extract.py --limit 2` 针对固定票据集，检查 Excel 中成功与失败的记录行。与 DashScope 交互的逻辑建议通过 mock 模块单元测试重试与限流行为。

### Git Workflow
尚未建立长期分支策略，但要求使用 Conventional Commits（例如 `feat: xxx`、`fix: yyy`），每个 PR 需描述影响面、关联文件与命令输出。

## Domain Context
所有 `*.jpg` 文件是票据扫描件，抽取结果输出到 `invoice_results_*.xlsx`。字段涵盖金额、税费、商户、日期等；输出 schema 变化视为重大变动，需更新 spec 并同步验收。

## Important Constraints
不得提交 API 密钥或含敏感客户数据的产物；`.qwen_tmp/` 仅作运行期缓存不可入库。任何影响输出列的调整都被视作 breaking change，需要额外验证步骤。

## External Dependencies
依赖 DashScope 多模态 API、OpenPyXL 写 Excel、Pillow 进行图像缩放，以及操作系统上的基础图像文件系统访问。
