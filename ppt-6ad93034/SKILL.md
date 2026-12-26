---
name: revise-academic-slides
description: 对已有学术 PPTX 按页和对象执行可回退的精确修订，也可据论文与模板新建演示稿。用于数表纠错、图表替换、换受众、讲稿调整、版本对比和导出检查。
---

# 学术演示稿的可回退编辑

## 1. 核对工单并精确修订指定对象

先打开 case.json、任务说明和实际素材，确认 case_id、output_contract、允许更改的范围、语言、受众、页数与时间。相对路径以当前执行目录为准。示例命令从技能目录运行，技能只读时从工作区用脚本绝对路径调用。

    python3 -B scripts/edit.py scan original.pptx inventory.json

先找出原稿中需要同步的数字、单位、讲稿和图表。按[修订计划](references/edit.md)填 start 和扫描所得 sha256。按原页顺序列出 pages，每页有 page 和 ops，未改页的 ops 为空数组。操作包含 op、id、before、after、why。修改表格明确零基 cell，修改图表直接采用扫描得到的完整 value 作为 before。核实图表、工作簿是否共享，逐页保护未授权对象。

计划顶层包括 case_id、audience、budget_s、changes、pages。每页给出 role、claim、seconds、sources、uncertainty。每条来源包含 file、loc、quote 和 supports。PDF 另填从 1 开始的 page，必要时指定 rect。可直接引用[原稿中的对象](references/plan.md#原稿中的对象)，不抄造证据。若工单明确允许从模板新建，请用[新建计划](references/plan.md)，省略 start 和所有编辑、迁移字段。必需原稿缺失时保留待复核状态。

遇到百分比或千分比，先看跨列表头和图表轴，再核对原始单元格及引文。例如表头为“损失率（%）”、原格为“2.40”时，保留显示精度，并引用含单位的原文或能回查表头的原生对象。不要把无单位的 2.40、2.40‰ 或 0.024 直接当作同一条证据。导出后放大核对数字附近的线条与单位。

## 2. 生成、实物核验与交付

    python3 -B scripts/workflow.py case.json request.json work output

Linux 使用环境已有的 LibreOffice Impress 与中文字库。Windows 仅对受信任的本地文件可设 SLIDE_RENDERER=powerpoint。使用独立 work 和空 output。执行前检查[依赖与计划字段](references/plan.md)。按 64 次请求、900 秒的总预算规划，主流程目标不超过 48 次、720 秒，给恢复留 16 次、180 秒。脚本只记录本地耗时，请另计 Agent 请求。可用 `--budget-s` 缩短本次上限。

## 3. 读回结果，再决定能否完成

打开 output/result.json、原生稿和导出件。逐页对照数值、单位、图例、刻度、引文、缺字、遮挡、原稿保护区和备注。只交契约要求的文件，未要求的核验明细留在 work。检查 work/state.json 和对应 run 目录的 verification.json、audit.json 与复核原因。退出码为零仍可能是 partial，须说明未解决的页和对象，禁止手改状态。

若素材、计划、脚本、环境和模式完全一致，可从已有版本恢复到新输出目录。原用 `--choose` 时保留该选项。原件或计划有改动须用新的 work。详见[分步恢复](references/recovery.md)。

    python3 -B scripts/workflow.py case.json request.json work output-rechecked --resume
