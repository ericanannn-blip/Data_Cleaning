# DAT Lab 无模型记忆清洗与审核工作台设计蓝图

> 适用分支：`feat/model-free-memory-workbench`  
> 核心原则：**零大模型（LLM/VLM）**、**原件只读不篡改**、**按真实字节识别与安全还原**、**逐条可追溯证据与人工审核闭环**。

---

## 1. 目标与边界

### 1.1 核心目标
1. **前端查看导出记忆**：支持接入完全独立的 `.dat` 附件与 `.json` 记忆文件；单个包含成百上千条对话的 `.json` 在保留原件记录的同时，流式拆解为逐条“对话/记忆子条目”。
2. **按源文件真实类型分类**：按魔数、容器内部结构（如 ZIP 内的 DOCX/XLSX/PPTX）与编码启发式归类（Word / PDF / 图片 / Excel / PPT / JSON / 音视频 / 压缩包 / 未知二进制），不信任 `.dat` 等表面扩展名。
3. **自动安全 Reverse 与全类型页内预览**：原件只读保留；后台按需生成安全还原产物（魔数改名、单字节 XOR 解码、常见单文件压缩解压），前端覆盖图片、PDF、Word（安全 HTML）、Excel（表格）、PPT（文本页）、JSON（对话卡片）、音视频原生播放器、压缩包目录树及未知二进制十六进制+ASCII 检查视图。
4. **分层插件化内容提取器**：统一 `Extractor` 接口；图片端组合 EXIF/PNG 元数据、宽高比/色彩/白底比例启发式（区分照片、截图、文档扫描、图表/白板）、二维码/条码解码、感知哈希（pHash）去重与 Tesseract OCR 版面文字提取。
5. **分类条款 Schema（Draft 2020-12 兼容）**：采用“统一主干 + 按文件类型特化”的条款结构，每条条款独立记录 `value`、`rule_id`、`rule_version`、`evidence` 与确定性状态（`certain` / `uncertain` / `conflicting` / `unsupported`）。
6. **人工审核与规则反馈闭环**：专用“待审核队列”分屏工作台，机器候选与人工裁决分开持久化，支持按 pHash / 规则分组批量审核，支持将新关键词一键沉淀至本地规则补丁并定向重跑同类不确定条目。
7. **定稿导出**：支持 Web 长期检索浏览、定稿 JSONL/JSON 清单导出，以及按真实扩展名与主题目录整理的还原文件包导出。

### 1.2 无 AI 模型边界
- **严格零 LLM / 零 VLM**：所有分类、拆解、特征提取均由确定性解析器、启发式规则和本地离线传统工具完成。
- **允许的离线传统工具**：Tesseract OCR、二维码/条码解码、EXIF/PNG 元数据解析、图像统计启发式、感知哈希（pHash）、固定词表/正则规则引擎。
- **无文字纯视觉图片处理**：仅提取尺寸、EXIF、色彩/构图启发式等技术特征，不编造语义描述，直接进入人工审核队列。

### 1.3 运行形态
- **主力全功能版**：本地 / 自托管 Python 后端（FastAPI + SQLite WAL + Docker），直接承载全格式 reverse、插件化提取器、预览渲染、人工审核持久化与定稿导出。
- **Cloudflare Worker 边缘端**：暂缓同步或仅作轻量只读镜像。

---

## 2. 数据模型设计（SQLite WAL）

在现有 `files` / `batches` / `batch_items` 表基础上追加以下核心表（所有迁移保持向后兼容）：

1. **`memory_items`（记忆子条目表，面向多对话 `.json` 等可拆分源）**
   - `id`、`parent_file_id`（外键 `files.id`）、`item_index`、`external_id`、`title`、`source_format`（`chatgpt_mapping` / `messages_array` / `jsonl` / `generic_array`）
   - `created_time`、`turn_count`、`user_char_count`、`content_sha256`、`preview_json`、`extracted_text`
2. **`item_clauses`（机器生成的分类条款表）**
   - `id`、`target_type`（`file` / `memory_item`）、`target_id`
   - `clause_key`（如 `source.file_type`、`content.readability`、`image.subtype`、`image.qr_code`、`topic.primary`、`task.primary` 等）
   - `clause_group`（`universal` / `type_specific`）
   - `value_json`、`certainty`（`certain` / `uncertain` / `conflicting` / `unsupported`）
   - `rule_id`、`rule_version`、`evidence_json`、`updated_at`
3. **`clause_reviews`（人工裁决与审计历史表，与机器候选分离）**
   - `id`、`clause_id`（或 `target_type` + `target_id` + `clause_key`）
   - `decision`（`approved` / `overridden` / `unclassifiable`）
   - `final_value_json`、`reviewer_note`、`batch_group_key`（如 pHash 或规则组）
   - `reviewed_at`、`superseded_by`（保留完整审计链）
4. **`rule_overrides`（本地规则补丁表）**
   - `id`、`axis`（`topic` / `task` / `subtype`）、`code`、`strength`（`strong` / `support` / `exclude`）、`term`、`enabled`、`created_from_review_id`、`created_at`

---

## 3. 插件化提取器架构（`backend/extractors/`）

定义统一 `BaseExtractor` 协议，输出标准化 `ExtractionBundle`（`detected_type`、`sub_type`、`reverse_steps`、`metadata`、`extracted_text`、`structured_preview`、`quality_flags`、`evidence`）：

- **Reverse 预处理层**：魔数检测、单字节 XOR 还原（图片等）、单文件 GZIP/BZIP2/XZ/ZLIB 有界解压，产物写入受控只读缓存目录（原件永不修改）。
- **`json_memory.py`**：流式识别并拆解 ChatGPT `conversations.json`（`mapping` 树还原线性消息流）、Claude/通用 `messages[]`、JSONL 逐行记录及通用顶层数组。
- **`image.py`**：EXIF / PNG `tEXt`/`iTXt` 读取 + 截图/照片/文档扫描/图表白板启发式分类 + 二维码/条码解码 + 感知哈希（`pHash`/`dHash`）+ Tesseract OCR（含置信度与版面文本占比）。
- **`document.py`**：PDF（`pypdf` + `pypdfium2` 扫描页 OCR）、Word `.docx`（段落/表格/安全 HTML 预览）、Excel `.xlsx`（只读表头/单元格抽样与表格预览）、PowerPoint `.pptx`（逐页文本抽取）。
- **`archive.py` & `media.py` & `fallback.py`**：压缩包安全目录树、音视频 `ffprobe` 技术元数据、未知二进制十六进制 + ASCII 安全视图。

---

## 4. 分类条款 Schema 与人工审核闭环

### 4.1 条款 Schema（Draft 2020-12 兼容）
每个文件或记忆子条目生成包含以下维度的条款清单：
- **通用条款**：`source.file_type`、`source.reverse_status`、`content.readability`、`topic.classification`、`task.classification`
- **类型特化条款**：
  - 图片：`image.subtype`、`image.ocr_quality`、`image.qr_detected`、`image.phash_cluster`
  - 文档/表格：`document.structure`、`table.quality`
  - JSON 对话：`conversation.format`、`conversation.turns`、`conversation.role_scope`

### 4.2 人工审核工作台与导出
- **待审核队列工作区**：左侧展示安全还原预览 + 命中证据高亮；右侧仅聚焦 `uncertain` / `conflicting` / `unsupported` 条款，提供一键“确认 / 改判 / 无法分类”。
- **批量审核与规则沉淀**：支持按 `pHash` 簇或相同规则命中分组一键批量裁决；改判时可选将新增关键词写入 `rule_overrides` 并定向重跑受影响的不确定条目。
- **双轨定稿导出**：
  1. **结构化 JSONL/JSON 清单**：含原件 SHA-256、还原链路、条款 Schema、证据链与最终人工裁决。
  2. **整理后的还原文件包**：按真实扩展名与定稿主题目录组织（原件目录始终保持只读不动）。

---

## 5. 分阶段实施路线

- **Phase 1 — 数据模型与多对话 JSON 流式拆解**：扩展 SQLite 表结构，实现多格式 JSON 拆解器、子条目查询 API 与对应测试。
- **Phase 2 — 安全 Reverse 缓存与全类型页内预览**：升级 `/files/{id}/preview` 与前端预览组件，覆盖 XOR/解压还原产物及 Word/Excel/PPT/JSON/音视频/压缩包/Hex 预览。
- **Phase 3 — 插件化提取器与图片子类型启发式**：拆分 `backend/extraction.py` 为 `backend/extractors/`，补齐图片子类型分类、二维码解码与 pHash 聚类。
- **Phase 4 — 条款级 Schema 引擎**：实现通用 + 类型特化条款生成器、Task 规则匹配与条款级确定性状态机。
- **Phase 5 — 分屏人工审核工作台、规则反馈闭环与定稿导出**：落地审核 API、前端待审核队列、批量裁决、规则补丁重跑及双轨导出功能。
