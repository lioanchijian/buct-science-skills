# 计划接口与故障处理 · v1.2

Python 3.9–3.12。优先用环境预装模块，离线缺包时用获准的本地 wheel 仓库安装 `python3 -m pip install --no-index --find-links WHEELS -r requirements.txt`。依赖来自 PyPI 同名项目及其传递依赖。LibreOffice Impress 7+ 与目标语言字体来自运行环境，需能从 PATH 找到 soffice 或 libreoffice。脚本只读指定的正规 .pptx 和文档，不需要 Office 自动化、联网、账户或外部服务。只处理获准使用的材料，原图保留出处及使用限制。

在 /app/work 中操作。以下为合成接口示例，使用 python-pptx 随附的默认版式，仅供熟悉参数。运行 `python3 -B /skills/weekly-skill/scripts/demo.py sample` 可在新目录 sample 下实际生成输入 demo.json、demo.pptx、excerpt.txt 及输出 run/。不传 sample 时用临时目录自动清理。正式运行以实际模板检查结果为准。

```json
{
  "case_id":"demo","template":"sample/demo.pptx","audience":"课题组","budget_s":30,
  "count":1,"changes":["初稿，保留试次限定"],
  "pages":[{
    "role":"结果","title":"本次试验中蓝组用时更短","claim":"仅一次观察，不能推断平均效果",
    "seconds":20,"notes":"先说如何读两列，再问重复性。若问能否推广，说明仅做过一次。",
    "layout":3,"blocks":[
      {"slot":1,"table":[["组别","试次 A（ms）"],["蓝","4"],["红","7"]],"pt":18},
      {"slot":2,"text":"只记录了一次试验\n出处：excerpt 第 1 行"}
    ],
    "sources":[{"file":"sample/excerpt.txt","loc":"第 1 行","quote":"blue 4 ms, red 7 ms","supports":"两组用时"}],
    "uncertainty":["没有重复测量"]
  }]
}
```

- 路径按当前工作目录解析，优先用完整路径。count 为规定的精确页数，仅有上限则省去并另查。budget_s 和 seconds 以秒计，手动排练复核。layout 从 inspect 输出跨母版扁平编号，从 0 开始，slot 为该版式的 idx，区别于 shape id。标题自动占用标题槽。日期、页脚、页码通常不会被 python-pptx 自动复制，对照实际模板核查，按要求补齐。模板样页会移除，仅保留真实母版、版式和主题。样页专有装饰或字段需另行迁移，检查自定义放映和分节。
- text 支持换行，默认沿用槽位格式。仅在允许时用 title_pt、pt 指定字号。表格为矩形二维字符串数组，保留原精度、空值符号与表头单位。原图块如 `{"slot":1,"image":"fig.png","caption":"Fig. 2a · 原图 · ms"}`，等比居中，caption 用于对象名称，**必须在可见文本中另放图注**。可编辑图表示例 `{"slot":2,"chart":{"kind":"COLUMN_CLUSTERED","categories":["蓝","红"],"series":{"试次 A":[4,7]},"unit":"ms"}}`，类别折线可用 LINE_MARKERS。不得把连续不等距的横轴当类别轴。
- 一个槽内分栏时给该槽的每个块加 box，按左、上、宽、高四个占比，例如图 [0,0,1,0.82] 和注 [0,0.85,1,0.15]。分栏对象是按槽计算的独立形状，无法继承具体占位符样式。模板要求严格绑定时优先换可用版式。无槽时可用 abs_pt 四元组（幻灯片左上起算，单位磅）和 reason 代替 slot。无标题槽时在 blocks 中显式放置与 title 完全相同的文字。
- 每个来源含 file、loc（精确定位）、supports，PDF 必填 page（物理页从 1 起）。quote 可选，连续短原文在 PDF、TXT、MD、JSON、CSV、TSV 中检查，忽略空白、大小写和兼容字符。失败时查看版面、公式、连字符或 OCR，而非删除证据，matched 只表示文本出现。图像、公式和统计语义须人工或视觉逐项核对。
- 输出示例结构为 talk.pptx、plan.json、pages.json、audit.json，真实导出成功另有 talk.pdf 和 page-001.png 等。audit.json 默认 partial，保留技术记录，不能直接交作 result.json。geometry、issues、missing_text_candidates 都是待看项，重叠可能属于底纹，文本顺序与字形也会影响搜索。geometry 的 `check overlap` 给出相交面积（pt²），`text overflow risk` 给出按字号与框宽估算的所需高度/框高比值，超过 1.08 时先删冗词、换布局或拆页，不要靠缩字掩盖，估算不替代逐页页图目检。audit.json 的 template_parts 记录原模板母版、版式、主题是否被改动（原部件任一变化即加 flag），notes 与输出新增的 notesMaster/theme2 只列在 added。
- 页图过小用 PyMuPDF 提高矩阵倍率。若只有 pdftotext，可用 -layout -f N -l N 复查原文，用 pdftoppm -png 生成页图。导出失败检查磁盘、字体、LibreOffice 版本、临时配置目录和 stderr，可用环境已有实际渲染器重试并记录命令。缺失必要模块时保存页计划和已完成的证据，逐项区分 missing、unknown 和 failed。PDF 损坏或加密请求可读副本。不要把未导出的视图宣称为已检查。

## 多级表头与版式证据

原生表格允许给定合并范围、行高和列宽的相对权重。示例中的第一行跨两列，左下角是跨两行的组名。

```json
{"slot":1,"table":[["时间（ms）",""],["A","4"],["","7"]],"merges":[[0,0,0,1],[1,0,2,0]],"row_weights":[2,1,1],"col_weights":[3,2]}
```

合并范围按起始行、起始列、终止行、终止列排列。下标从 0 开始，包含两个端点。只在左上格放内容，其余格留空。范围重叠、越界、隐藏实值和非法权重都会停止生成。写入后重新打开 PPTX，逐格核对内容、合并范围和尺寸比例。单独检查换行、表格线与上下标。

交付初稿的 slides 逐页列出证据位置、时长、版式、图表类型、编辑记录和导出检查。audit.json 的 slide_review 同时保留模板和成稿中的主题字体与颜色声明、实际对象边界和独立覆盖。PDF 实测文字颜色不包括图片中的字。主题一致不能证明每个字都用了目标字体。图片小于槽位面积 40% 时提示人工复核，这是检查留白的经验阈值。不能为了填满槽位拉伸图片。

显式设置 additionalProperties 为 false 且有 properties 时，初稿仅保留对应层的允许字段。逐项核对自定义结构、缺项和数据类型，再用 deliver.py 验收。若契约不容纳 slides，完整记录仍在 audit.json。工单不允许附带其他文件时，先在工作区审阅再按契约分发。

## 数字、图表和交付证据

- 在同一个工作目录内执行构建和暂存。来源按 file、loc、page、quote 对应。给定 rect 时只在框内核对 quote，图题在框外时请为图题另列页级来源。数字边界检查会区分 5.25% 和 55.25%。扫描页和公式另行目检。
- pages.json 的 number_review 从保存并重开的正文、表格、图表系列、页主张和讲稿提取数字。where 指示对象，source_numbers 从 1 起索引本页 sources。quote_token 表示在命中的摘句里有等值数字，check_context 表示同一摘句里可能有更正，unlinked 需查原文或补计算步骤。百分比格式的图表小数换成百分值再比对。只核数字、百分号和简单不等号，单位、分母、四舍五入、上下文、组别及显著性仍需人工核验。图号与年份也可能进入清单。图像内部的数字须另看原图。
- 可编辑柱形图和折线图可设置整组标签。例如在 chart 下设 \`"data_labels":{"show_value":true,"number_format":"0.00%","number_format_is_linked":false,"position":"OUTSIDE_END"}\`，原数据仍写 0.5225。按图种选择有效位置。自定义逐点标签需要手工映射。重开文件后复核显示精度、标签位置、轴单位与图例。简单表格默认垂直居中，纯数值列右对齐。
- stage.py 在复制前复查已有来源、所用模板、起始稿、图件和预览。来源文件被换过时回到原工单核对版本并重新生成。引用图以 figure- 开头的相对文件名写入交付目录，plan.json 采用对应路径，audit.json 中的 asset_sha256 和 evidence_sha256 分别核对图片和证据文件。只分发工单允许的素材。原论文、源稿和模板依照原授权提供，重跑时按记录重新定位。交付前按实际要求列明附件并核对可访问性。
- 可选 Windows 验证环境下，已安装 PowerPoint 和 pywin32 时，对自己构建的可信文件设置 SLIDE_RENDERER=powerpoint 可后台导出。默认使用 LibreOffice。没有实际渲染结果时保留 partial，并在 exceptions 说明缺口。

## 可编辑图表里的缺失值与曲线

源序列中用 null 保存未测值，用 0 保存实测零。例如 [1, null, 0, 4] 的第二项未测，第三项为零。新作图优先选择 gap 断线。仅当原稿或工单明确要求时，将 blanks 设为 span 跨点连线或 zero 按零显示，并在图注说明。span 仅用于折线图。这些选项只影响显示，不能据此补写观测值。

折线图的 line_display 与 series 逐项对应。两条曲线的示例为 `[{"smooth":true,"marker":"DIAMOND","size":8},{"smooth":false,"marker":"CIRCLE","size":6}]`。平滑可能造成实际观测点之间出现额外极值，不能据此解释趋势。保留原稿的整图标记开关和逐系列覆盖。带逐点特殊标记的图需要人工核对映射和落点。

执行 `python3 -B scripts/check_lines.py` 会保存并重新打开原生图表。七次反向检查依次覆盖图例位置声明、缺失值显示、平滑、标记大小、图种、整图标记开关与数值轴格式链接。交付时再用目标软件检查右侧图例是否移到底部、刻度百分号和轴单位是否完整。自动回读只覆盖已声明的属性。


## 原稿中的对象

只有原始演示稿确实是这项观察的来源时才能引用。修订值需要相应的新依据。路径取扫描结果，组内成员按外到内列出。页码从 1 开始，表格行列、系列和点号都从 0 开始。引用文字须在对象中唯一。单元格引用完整原值，合并格引用左上角。图表引用已与嵌入表核对的原始数字。以下仅演示字段，必须使用本案对象、位置和引文。

```json
{"file":"original.pptx","loc":"slide 2","page":2,"object_path":[3],"cell":[2,1],"quote":"16","supports":"该组首次称量"}
```

引用图表时将 cell 替换成 series 和 point 两个整数。引用文本时省略这三个字段。组名与单位从原稿读取。缩放、百分比换算、外链、含公式的引用或多轴图表需要独立材料和复核。原稿中未出现的数据不得拿原稿作为依据。

## 跨平台复核

用 `python3 -V` 和 `soffice --version` 检查环境。Linux 可用 `fc-match 'sans:lang=zh-cn'` 确认中文字体。缺字体时记录实际替换和受影响的页。PDF 可能含能复制却不可见的字，复查页图中的遮挡、字形、相邻列和颜色。原生图表的普通嵌入表不要求 openpyxl，若另行交付 XLSX 附件则需要 openpyxl 3。新建表格默认按表头段落加粗，首行确为数据时在块中填写 `"first_row": false`。仅编辑已有表格不会重设整表字体。
