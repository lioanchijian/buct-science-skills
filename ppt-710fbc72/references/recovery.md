# 分阶段工具和故障恢复

正常处理请先按 [主入口](../SKILL.md) 运行。以下命令用于定位材料、检查和恢复单独阶段。早期的阶段草稿只能声明 partial。修正计划后换工作目录，再走完整核验。

## 运行准备

先读 /input/case.json、实际 task.md 和可用的 environment/resources.yaml，列全输入并打开原始材料。锁定 case_id、output_contract、提交路径、受众、语言、演讲时长、页数、必保信息、模板及软件版本。题面优先于示例，文件名和领域标签不能当科学证据。用 64 次请求和 900 秒上限规划，争取前半程写出可复跑的初稿，留出两轮检查时间。详细字段和修复见 [计划接口](plan.md)。

```sh
mkdir -p /app/work /app/output
cd /app/work
S=/skills/weekly-skill/scripts
# 将下列示例路径替换为实际文件，跨 shell 重新设置 S
python3 -B "$S/deck.py" inspect /input/template.pptx layout.json
python3 -B "$S/deck.py" paper /input/paper.pdf paper.json
# 可选，真实 PDF 物理页号及裁框 x0 y0 x1 y1，单位 pt
python3 -B "$S/deck.py" crop /input/paper.pdf fig.png 3 50 72 520 380
```

inspect 读取所有母版与原稿，paper 按页抽全文、图表标题候选及图像边界。逐页通读，另查补充材料、表格、脚注与修订说明。旋转页、多栏、扫描页先看原页图，必要时用已有 OCR 并复核。无 PDF 就用提供的真实数据、行列、段落或页号定位。

## 锁定原稿、版式和对象清单

扫描和迁移使用同一案例。`output_contract.layouts` 按原页号指定目标版式，页码从 1 起，版式下标从 0 起。与计划冲突时先查清来源。复核上下标、柱条图的单点颜色、图片可见部分及图注。见[模板迁移示例](../README.md)。

先找起始稿、指定模板、材料清单及工作单。对原稿、模板分别 inspect，检查母版数量、画幅、布局槽位、页脚和样例页专有元素。记录必保页、对象、讲稿、原数据和可改范围，不能用原模板近似配色代替指定模板。按 [迁移计划](migration.md) 完成扫描、编排与运行。

```sh
python3 -B "$S/migrate.py" scan original.pptx template.pptx scan.json --case /input/case.json
# 在 /app/work 准备 migration-plan.json
python3 -B "$S/migrate.py" apply migration-plan.json v1 --case /input/case.json
```

无起始稿且确实允许从材料新建时，依照 [计划接口](plan.md) 用 `python3 -B "$S/deck.py" build plan.json v1`。缺少必需模板或原稿时，保存可核对的映射与计划，并报告缺失。

组合对象在 `scan` 的 `group` 内逐层列出。要拆到不同槽位，逐项引用叶节点 `ref`，核对 `migration.json` 的 `group_members` 和 `unmapped_objects`。图表有负值时核查原生数据和反色设置。

## 适配准则

1. 按原页登记标题、论断、图表编号、方法、证据角色、角标、讲稿与保留范围。标明原文件、物理页、面板、轴单位、条件、组别和统计口径。沿研究问题、方法、关键比较、限制与结论检查过渡，修改语言或密度须在授权范围内。图示、引文和本文实测区分标记，冲突处保留双方定位。每页备注给阅读顺序与追问依据，排练后复核总时长。
2. 依据实际布局和内容类型选槽，沿用标题和正文占位符的层级。改宽高比时按版心重新分配列宽，整图等比居中，保留轴线、图例与误差标识。大表先去冗余修饰或按比较维度分区，拆页时重复表头、单位、出处，不允许拆页则改选布局，不改数据。装饰与样例页内容区分处理，审核所有 omit 理由。
3. 比对 styles.json 和目标模板。逐页核对母版、版式、标题基线、页码、日期与页脚，相同页型核查横向对齐和间距。查看 integrity 确认原有母版、版式、主题未改、页面尺寸与模板一致且每页有讲稿，查看 collisions 中正面积重叠对和 fit 的估算溢出比，先处理重叠与长文溢出，再进入导出。按目标主题的中西文字体，用环境可用的 fc-match 与 PDF 实际字体交叉检查，缺字体优先选择已有等宽度且字形齐全的批准替代并记录。色彩优先用主题，强调信息同时配文字或符号，检查浅色线条、深色底以及黑白打印的可读性。
4. 对 migration.json 每个未映射、重复引用和删去的对象给结论。检查 styles.json 的已有和新增部件、图片比例、字号颜色覆盖、越槽、形状重叠、文字容量估算及独立图形，估算只按字号与框宽推断，仍需以真实导出页图确认。以页为单位建立允许偏差与修复记录，最终在模板和输出两个文件里回读抽检原生表格、文本框与图表值。保留模板摘要、完整计划和版本号以便按相同输入复跑。

## 核对图表中未测值的画法

用 [图表说明](plan.md#可编辑图表里的缺失值与曲线) 核对 null 和 0、断线与跨点连线、曲线平滑和图例位置。运行 `python3 -B scripts/check_lines.py` 检查本机保存与重开的结果，再用目标软件核对实际输出。

## 先核对数字和版本

在构建目录的 pages.json 检查 number_review。按 where 定位主张、讲稿、表格或图表，按 source_numbers 回到本页来源。先看 unit_review、check_context 和 unlinked。核对 p 值的比较符、引文单位和换算依据，区分更正前后数字、百分数和小数、图号与实测量。quote_token 仅表示在已匹配的摘句中有相同数字。继续核对单位、分组、分母和原图。具体规则见 [计划接口](plan.md)。

## 按实际契约整理初稿

除 case.json，查阅材料清单与 slide-workorder.json，辨认真实目标模板和起始稿，核实工作模式、页数与证据保全规则。执行 `python3 -B "$S/stage.py" /input/case.json v1 /app/work/handoff` 会校验案例与版本摘要，生成 presentation.pptx、成功导出时的 presentation.pdf 和页图、映射与 result.json 初稿。在构建时的工作目录内运行，目标为空目录。复查源文件、模板、起始稿和图片摘要后，保留计划中引用的 figure- 图片。重跑时另建目录，保留上一版与审阅记录，只交本版已核对的文件。对照具体契约补齐新增字段、嵌套类型、路径、变更与偏差结论，不能以 null 或 partial 草稿冒充最终成品。仅当实物与证据均通过才按契约更新最终状态。

## 从原图到导出页

`paper` 给出的 `rect`、图框和文字框都沿用未旋转的 PDF 坐标。直接传给 `crop` 和 `sources[].rect`，不要再旋转一次。检查导出前后图号、图例和单位。导出后查 `preview.pages[].legibility`，优先看越界、低对比度与复杂背景的文字框。处理办法见[使用说明](../README.md)。

## 导出、复核与交付

先按页查看 audit.json 的 slide_review。用 source_refs 与原材料复核论断，按 talk 的起止秒数顺序试讲。对照 template 中母版、版式、槽位与实际位置，核对 render 的 PDF 实测字体、颜色和漏字候选。遇到图只占槽位很小一部分，先在投影尺寸看图内字，再决定是否换用更合适的版式。逐项写明修改、保留理由和残余问题。缺少导出件时保留真实状态。契约封闭时只交允许的键，另查 audit.json 的 draft_review，避免漏掉待核项目。

1. 运行apply 或 build时使用全新版本目录。保存各轮 plan 和改动原因。初稿保存在工作区，交付时单独收集定稿。结果中明示当前未完成项，定稿只保留与最新版对应的预览和映射，旧稿留在 work。
2. 对比 pages.json 的几何、槽位、讲稿与 sources，核查 audit.json 的 flags 和 preview。逐页打开实际 PNG，对照原页或原图，检查裁切、遮挡、缺字、上下标、图例、长行、留白、页脚与对齐。对照 extract 的字体与字号、页数、图像数、文字缺失候选。小于要求先删冗词、换布局或在限额内拆页，不用缩成小字掩盖问题。修复后重新导出，逐页记录页码、偏差、动作、复核状态与残余风险。没有视觉工具时明确区分文本比对与目视检查。不要凭程序通过宣称放映或跨软件一致。
3. 逐字段照抄 case.json 中 output_contract 的**键名与层级**，填实际内容，保留原 case_id。契约带路径或文件名时遵守并同步修正引用。补齐主结果、来源、状态、不确定性、版本和变更，契约严格时将扩展审计单独存放。检查 JSON 可解析、引用文件在输出目录、页数时长与图号一一一致。缺材料、无法判断、执行失败分别标明影响页及补救。没有对照时不报告增益。

## 定稿前核对契约

把定稿内容写入 /app/work/final.json（原 case_id 与全部原 output_contract 字段），按实际附件清单运行：

生成 final.json 时，逐项核对 editable_source、export_artifact、compliance_checks 的 audit、plan、mapping，以及每页 render.png。仅保留实际交付的文件引用。契约禁止交附加文件时，将检查结论写入契约允许的字段，移除可选的未交付路径。必需项缺失时先补齐或按契约注明限制。保留原文献的来源定位。

    python3 -B "$S/deliver.py" /input/case.json /app/work/final.json /app/output presentation.pptx presentation.pdf pages.json --from /app/work/handoff

用 `--from` 时，附件逐个写相对路径，目录与文件名以案例为准。`result.json` 由工具生成，不列入附件参数。工作目录与交付目录必须分开，交付目录应为空或尚未创建。工具检查 `allowed_files` 和 `required_files` 中的文件规则，`*` 仅匹配一层，`**` 可跨层。无关草稿和内部审计留在工作区。省略 `--from` 可在已放好附件的目录原地检查。

脚本核对必填键、嵌套字段、类型与文件可读性后写出 result.json。它不替代逐页视觉检查和科学复核，其余附件按契约增减。

## 最终文件检查

优先使用 deliver.py 的 --from 参数，只收集契约指定的成品到空目录。验证需要 jsonschema 4.4 或以上版本。涉及图像、PDF、幻灯片、工作簿或 Word 时分别准备 Pillow、PyMuPDF、python-pptx、openpyxl、python-docx。缺库或校验失败时保持待核验状态。文件引用用契约的 path 类型、file-path 格式或 x-artifact 标记，普通字符串保留原意。成功读取文件后仍须检查科学内容与成品渲染。

## 原件定位与实物验收

CSV 或 TSV 使用表头计为第 1 行的行号和列名，或单元格地址如 B2。可加 group、column、unit 消歧。文本使用 line 1，JSON 使用 JSON Pointer，PDF 使用页码与原始坐标矩形。未知位置须人工复核。数值相同仍需核对单位、对应组和文献含义。简单公制换算与表头、坐标轴单位会进入数字审核。核查导出 PDF 的 object_checks、missing_text_candidates 和 legibility，再查看每页的轴标题、图例、数据标签与页脚。缺少渲染时保持 partial。

未锁定版式时按候选 assignment 和 fit_cost 复核对象槽位。独立箭头、连接线和含趋势线的原生图表可用 retain_native=true，相关端点须一起迁移。仅在工单允许时为页面填写 center_reason，或给图表块指定 label_position 与 reason。默认保留目标占位区和原标签位置。

## 检查对比度与遮挡

放大查看实际导出的 PDF，核对小数点、单位、表头以及趋势线附近的标签。legibility 中的 verified_ink_paper 记录字形外接框、底色、有效像素及对比度保守下界。只有绘制顺序、背景覆盖和二次渲染都支持单一底色时，才使用这一证据排除文字边缘抗锯齿造成的误报。

普通文字最低对比度为 4.5，大字为 3。低于门槛、图层遮挡、线条穿字或无法确定背景时，保留复核提示，注明页码和对象。未得到修改权限时不要改色或移动对象。
