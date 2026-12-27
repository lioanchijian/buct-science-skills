---
name: revise-academic-slides
description: 对已有学术 PPTX 按页和对象执行可回退的精确修订，也可据论文与模板新建演示稿。用于数表纠错、图表替换、换受众、讲稿调整、版本对比和导出检查。
---

# 学术演示稿的可回退编辑

## 同一观测的核对

引用尽量精确到包含条件、对象和读数的原句。以温度、压力、时间点分组时，核对同一行或同一句的数值和单位。检查标题、表头、系列名与讲稿，不能把不同条件下的数字拼成一条结论。遇到 measurement group or condition mismatch，按 candidate_sources 回到原始记录。只有资料和工单都允许时才改稿，否则保留待复核。复合条件、跨句指代、否定语境、不同统计量及因果推断仍须回读原文。

## 逐页查旧值和原生数据

对照原稿明确本次能改的页面、对象、旧值和目标值。按组别、条件与指标找出摘要、表格、图表和备注中的关联陈述，逐处核对新来源。不同对象恰好同值不能全局替换。换受众时先确定需保留的术语、样本范围及限制，再压缩文本。同一原稿保留摘要与差异记录，下一轮修订从核准版本开始。

修订前列明哪些页面受保护。修订后在 revision-review.json 核对讲稿、表格、图表、跨页旧值及同一读数的其他单位。查看 statement_conflicts 和 review_old_values 的具体对象。保留受保护页面，遇到关联冲突先报告所需证据或授权。

## 1. 核对工单并精确修订指定对象

先打开 case.json、任务说明和实际素材，确认 case_id、output_contract、允许更改的范围、语言、受众、页数与时间。相对路径以当前执行目录为准。示例命令从技能目录运行，技能只读时从工作区用脚本绝对路径调用。

工单另有 artifacts/slide-workorder.json 时也要读。生成前和交付前会复核已声明的页数、时长、受众和指定原件。工单中的相对路径从工单或 case.json 所在目录定位，请求里的相对路径从运行目录定位。自然语言、图片中的要求和未识别字段须逐项人工核对。

只改一个图表值时优先用 [point 操作](references/edit.md#单点修订)，给出原页、图表 id、系列名、类别、数值前后值与 why。核对原生工作簿和图表，保护未授权页与备注。确认工单已经指定原件时，完整列出各页并设置 `bind_original` 为 true，可由主流程核验摘要。不要删掉已经确认的摘要。

遇到看不清的表头，先核对原表和导出页。工单逐格列明原文字与目标底色时，可用[表头底色](references/edit.md#表头底色)操作。只有数值修订权限时保留原样，并指出需复核的单元格。

    python3 -B scripts/edit.py scan original.pptx inventory.json

完整修订时先找出原稿中需要同步的数字、单位、讲稿和图表。按[修订计划](references/edit.md)填 start 和扫描所得 sha256。按原页顺序列出 pages，每页有 page 和 ops，未改页的 ops 为空数组。操作包含 op、id、before、after、why。修改表格明确零基 cell，整图替换时采用扫描得到的完整 value 作为 before。核实图表、工作簿是否共享，逐页保护未授权对象。

计划顶层包括 case_id、audience、budget_s、changes、pages。每页给出 role、claim、seconds、sources、uncertainty。每条来源包含 file、loc、quote 和 supports。PDF 另填从 1 开始的 page，必要时指定 rect。可直接引用[原稿中的对象](references/plan.md#原稿中的对象)，不抄造证据。若工单明确允许从模板新建，请用[新建计划](references/plan.md)，省略 start 和所有编辑、迁移字段。必需原稿缺失时保留待复核状态。

遇到百分比或千分比，先看跨列表头和图表轴，再核对原始单元格及引文。例如表头为“损失率（%）”、原格为“2.40”时，保留显示精度，并引用含单位的原文或能回查表头的原生对象。不要把无单位的 2.40、2.40‰ 或 0.024 直接当作同一条证据。导出后放大核对数字附近的线条与单位。

## 2. 生成、实物核验与交付

    python3 -B scripts/workflow.py case.json request.json work output

Linux 使用环境已有的 LibreOffice Impress 与中文字库。Windows 仅对受信任的本地文件可设 SLIDE_RENDERER=powerpoint。使用独立 work 和空 output。执行前检查[依赖与计划字段](references/plan.md)。按 64 次请求、900 秒的总预算规划，主流程目标不超过 48 次、720 秒，给恢复留 16 次、180 秒。脚本只记录本地耗时，请另计 Agent 请求。可用 `--budget-s` 缩短本次上限。

## 3. 读回结果，再决定能否完成

打开 output/result.json、原生稿和导出件。逐页对照数值、单位、图例、刻度、引文、缺字、遮挡、原稿保护区和备注。只交契约要求的文件，未要求的核验明细留在 work。检查 work/state.json 和对应 run 目录的 verification.json、版本目录的 audit.json 与复核原因。退出码为零仍可能是 partial，须说明未解决的页和对象，禁止手改状态。

若素材、计划、脚本、环境和模式完全一致，可从已有版本恢复到新输出目录。原件或计划有改动须用新的 work。详见[分步恢复](references/recovery.md)。

    python3 -B scripts/workflow.py case.json request.json work output-rechecked --resume
