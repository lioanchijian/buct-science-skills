---
name: adapt-academic-template
description: 将既有学术 PPTX 正文、表格、图像和备注迁入指定真实母版，核对整册槽位、主题、图片比例、页脚与源对象覆盖。用于换模板、跨尺寸重排和交付前格式审计。
---

# 整册模板适配与溯源

## 同一观测的核对

引用尽量精确到包含条件、对象和读数的原句。以温度、压力、时间点分组时，核对同一行或同一句的数值和单位。检查标题、表头、系列名与讲稿，不能把不同条件下的数字拼成一条结论。遇到 measurement group or condition mismatch，按 candidate_sources 回到原始记录。只有资料和工单都允许时才改稿，否则保留待复核。复合条件、跨句指代、否定语境、不同统计量及因果推断仍须回读原文。

## 先确认正文阅读方向

仅含真实标题对象的页面可以直接用精简路径，标题、来源、讲稿和目标版式仍要核验。对普通内容页保留原生图表、表格和图片比例。先核对受约束页的真实槽位，再看整册页脚、对齐、字体层级和图表引用。跨宽高比时不要拉伸图片。

自动选择没有可用版式时，读取 layout/manual-mapping.json。按 needs_mapping 单独处理问题页，可用 provisional_only 复用其他页的对象映射。合并后改用完整计划重跑整册。未经实际渲染的映射不视为成稿。

正文方向依据原稿、实际占位符和母版判断。指定版式优先。若工单明确要求横排或竖排，在请求顶层或对应页填写 text_direction，取 horizontal 或 vertical，不覆盖原工单。自动迁移加 --choose，检查 PDF 正文方向和原生图表轴标。没有兼容版式时保留手工映射清单。

## 1. 核对工单并迁入指定母版

先打开 case.json、任务说明和实际素材，确认 case_id、output_contract、允许更改的范围、语言、受众、页数与时间。相对路径以当前执行目录为准。示例命令从技能目录运行，技能只读时从工作区用脚本绝对路径调用。

工单另有 artifacts/slide-workorder.json 时也要读。生成前和交付前会复核已声明的页数、时长、受众和指定原件。工单中的相对路径从工单或 case.json 所在目录定位，请求里的相对路径从运行目录定位。自然语言、图片中的要求和未识别字段须逐项人工核对。

逐页迁入且无需改标题和备注时，优先用[精简请求](references/migration.md#精简请求)。设 `bind_original` 为 true，保留 start、template 和逐页证据，在下一步命令加 `--choose`。程序读取标题、正文、表格与原生图表，逐个绑定原对象。图片须写有来源的 captions。无对应槽、组合对象或需拆页时，用下方完整映射。

    python3 -B scripts/migrate.py scan original.pptx template.pptx inventory.json --case case.json

完整映射时先核对实际页序、指定版式和每个原生对象的去向。按[迁移计划](references/migration.md)填写 start、template 和扫描得到的 start_sha256、target_sha256。每页写 old_pages、title_from、blocks，每个已有块写 from。手动映射用 layout 和 slot，复杂图表需要保留原生关系时用 retain_native。遵守指定版式，保留合并表头、原图比例和讲稿。原生图表默认不变。只有任务明确允许调整数值标签时，才按[标签移动条件](references/migration.md#保留原生图表时按授权移动数值标签)填写位置和理由，并从实物核对遮挡与对比度。

若工单明确允许在趋势线穿过数字时移动标签，优先使用[按需试排](references/migration.md#按需试排)。原图清晰时保留原位置。需要的字段是工单中的 allow_label_layout、请求顶层的 label_trials 和命令行的 --choose。

计划顶层包括 case_id、audience、budget_s、changes、pages。每页给出 role、claim、seconds、sources、uncertainty。每条来源包含 file、loc、quote 和 supports。PDF 另填从 1 开始的 page，必要时指定 rect。可直接引用[原稿中的对象](references/plan.md#原稿中的对象)，不抄造证据。若工单明确允许从模板新建，请用[新建计划](references/plan.md)，省略 start 和所有编辑、迁移字段。必需原稿缺失时保留待复核状态。

遇到百分比或千分比，先看跨列表头和图表轴，再核对原始单元格及引文。例如表头为“损失率（%）”、原格为“2.40”时，保留显示精度，并引用含单位的原文或能回查表头的原生对象。不要把无单位的 2.40、2.40‰ 或 0.024 直接当作同一条证据。导出后放大核对数字附近的线条与单位。

## 2. 生成、实物核验与交付

    python3 -B scripts/workflow.py case.json request.json work output

整页一一对应且允许自动分配整槽时，在命令末尾加 `--choose`。图表标题、页码和正文位置都要复看。检查 run 目录的 layout/selection.json 和 scan.json。遇到拆页、改序、无可用槽时，回到有依据的显式映射，不能擅自换掉指定版式。

自动选版时，如果标题底边与原生图表槽的上沿轻微重叠，程序会尝试在原槽内向下留白。工单固定了内容框坐标或要求占满整槽时，请用显式计划，省略 `--choose`。核查实际导出页中的方程、R² 和各个数字。出现穿字且工单明确授权移动对应原生方程时，按[方程定位](references/migration.md#方程定位)处理。其余情况保留待复核。

Linux 使用环境已有的 LibreOffice Impress 与中文字库。Windows 仅对受信任的本地文件可设 SLIDE_RENDERER=powerpoint。使用独立 work 和空 output。执行前检查[依赖与计划字段](references/plan.md)。按 64 次请求、900 秒的总预算规划，主流程目标不超过 48 次、720 秒，给恢复留 16 次、180 秒。脚本只记录本地耗时，请另计 Agent 请求。可用 `--budget-s` 缩短本次上限。

## 3. 读回结果，再决定能否完成

打开 output/result.json、原生稿和导出件。逐页对照数值、单位、图例、刻度、引文、缺字、遮挡、原稿保护区和备注。只交契约要求的文件，未要求的核验明细留在 work。检查 work/state.json 和对应 run 目录的 verification.json、版本目录的 audit.json 与复核原因。退出码为零仍可能是 partial，须说明未解决的页和对象，禁止手改状态。

若素材、计划、脚本、环境和模式完全一致，可从已有版本恢复到新输出目录。原用 `--choose` 时保留该选项。原件或计划有改动须用新的 work。详见[分步恢复](references/recovery.md)。

    python3 -B scripts/workflow.py case.json request.json work output-rechecked --resume
