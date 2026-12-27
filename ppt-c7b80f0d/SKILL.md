---
name: paper-to-evidence-talk
description: 将论文、研究资料和指定 PPTX 模板转换为可讲解的原生学术幻灯片，逐页绑定主张、图表和原始出处，生成讲稿并核验导出件。适用于论文汇报与组会。
---

# 从可证实的结论倒排报告

## 同一观测的核对

引用尽量精确到包含条件、对象和读数的原句。以温度、压力、时间点分组时，核对同一行或同一句的数值和单位。检查标题、表头、系列名与讲稿，不能把不同条件下的数字拼成一条结论。遇到 measurement group or condition mismatch，按 candidate_sources 回到原始记录。只有资料和工单都允许时才改稿，否则保留待复核。复合条件、跨句指代、否定语境、不同统计量及因果推断仍须回读原文。

## 把数值绑定到实验条件

用一句话概括研究增量，并指出去掉哪项证据时结论必须收窄。实验论文讲问题、关键对照、实测结果与反例，理论论文交代假设、结果和适用域，综述区分共识、分歧和证据空白。按受众选择术语，为结论和局限留出时间。每页标题尽量说明一个有依据的判断。讲稿补充过渡、解释和可追问的证据，避免照读。

把组别、条件、时间点、指标、数值和单位作为一组核对，来源引用保留必要上下文。复核工作目录中本次 run 的 story-review.json，结合主张、出处、时间、下页衔接和未决问题修订。最后回看原文，不能把相关关系写成因果。

把原文逐条写进 sources，保留组名、单位和条件。比较时写明两个对象和同一条件，检查标题、正文、讲稿、表格和图表。观察性证据不支持因果结论。不同组或条件即使共用数字也须分别核对。复杂指代、中文省略主语及因果措辞需人工回读。

## 1. 核对工单并用论文和模板新建

先打开 case.json、任务说明和实际素材，确认 case_id、output_contract、允许更改的范围、语言、受众、页数与时间。相对路径以当前执行目录为准。示例命令从技能目录运行，技能只读时从工作区用脚本绝对路径调用。

工单另有 artifacts/slide-workorder.json 时也要读。生成前和交付前会复核已声明的页数、时长、受众和指定原件。工单中的相对路径从工单或 case.json 所在目录定位，请求里的相对路径从运行目录定位。自然语言、图片中的要求和未识别字段须逐项人工核对。

论文和模板须来自这份任务。先把每条主张定位到论文页、图号或表格单元格。把时长上限写入 budget_s，并为每页分配 seconds。总时长、模板或受众不符时先查原工单。

    python3 -B scripts/deck.py paper paper.pdf paper.json
    python3 -B scripts/deck.py inspect template.pptx layout.json

先从论文中选出能支持结论的结果及限制。用物理页码定位原文、图注和表格，再检查模板中的真实占位符。按[生成计划](references/plan.md)写 request.json。template 指向原模板，target_sha256 取自扫描。每页写明确的 title、layout、notes 及 blocks，每个块绑定 slot。图片保留完整坐标、单位和图注，表格或图表有数据时优先重建原生对象。

计划顶层包括 case_id、audience、budget_s、changes、pages。每页给出 role、claim、seconds、sources、uncertainty。每条来源包含 file、loc、quote 和 supports。PDF 另填从 1 开始的 page，必要时指定 rect。可直接引用[原稿中的对象](references/plan.md#原稿中的对象)，不抄造证据。按证据组织问题、方法、可核查的结果和适用边界。观测值不足以支持推断时明确限制，不补写不存在的结果。

遇到百分比或千分比，先看跨列表头和图表轴，再核对原始单元格及引文。例如表头为“损失率（%）”、原格为“2.40”时，保留显示精度，并引用含单位的原文或能回查表头的原生对象。不要把无单位的 2.40、2.40‰ 或 0.024 直接当作同一条证据。导出后放大核对数字附近的线条与单位。

## 2. 生成、实物核验与交付

    python3 -B scripts/workflow.py case.json request.json work output

Linux 使用环境已有的 LibreOffice Impress 与中文字库。Windows 仅对受信任的本地文件可设 SLIDE_RENDERER=powerpoint。使用独立 work 和空 output。执行前检查[依赖与计划字段](references/plan.md)。按 64 次请求、900 秒的总预算规划，主流程目标不超过 48 次、720 秒，给恢复留 16 次、180 秒。脚本只记录本地耗时，请另计 Agent 请求。可用 `--budget-s` 缩短本次上限。

## 3. 读回结果，再决定能否完成

打开 output/result.json、原生稿和导出件。逐页对照数值、单位、图例、刻度、引文、缺字、遮挡、原稿保护区和备注。只交契约要求的文件，未要求的核验明细留在 work。检查 work/state.json 和对应 run 目录的 verification.json、版本目录的 audit.json 与复核原因。退出码为零仍可能是 partial，须说明未解决的页和对象，禁止手改状态。

若素材、计划、脚本、环境和模式完全一致，可从已有版本恢复到新输出目录。原件或计划有改动须用新的 work。详见[分步恢复](references/recovery.md)。

    python3 -B scripts/workflow.py case.json request.json work output-rechecked --resume
