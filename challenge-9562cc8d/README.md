# 可回查的科研图

## R27 操作与验证

marks.json 的 axis_labels 保存轴标题、偏移和刻度。复核程序读取实际 SVG，依据绘图区、数值界限与变换重算位置。对数轴在可见整十次幂不足两个时改选范围内的刻度，保留对数变换。另看 PNG 和 PDF 的单位与可读性。柱图、箱图、直方图和热图沿用各自的检查。

在有输入文件的工作目录中运行，脚本路径按安装位置调整。新建独立输出目录，仅按工单清单交付。

```bash
python3 -B draw.py source.csv plot.json figure
python3 -B verify.py source.csv figure plot.json
```

python -B draw.py demo.csv demo.json demo-out
    python -B verify.py demo.csv demo-out

预期示例为 PASS scatter 8 record links。查看 figure.png、figure.pdf、figure.svg 和 gray.png。marks.json 按系列链接记录、对应 x/y 和统计量；interval 按 Q1、中位数、Q3 给出三位置；ecdf 在最小值处增加零起点。rows.json 保留每行处理原因，manifest.json 给出摘要，caption.txt 给出基础图注。内置图种中，条形图按组给出均值/中位数/总和/计数与误差半宽，箱线图给出四分位、须界和离群行号，直方图给出共享分箱边与各组计数，热图给出成对完整观测数与相关系数矩阵；四者均逐组保留源行号和 id，marks.json 可复算，verify.py 独立重算统计量、分箱与相关系数并核对 SVG 中条形、中位线、阶梯和标注格的节点与颜色。仍不支持时间序列的季节分解、回归置信带或生存曲线；此类图按上文另写脚本。若配置了 mirror，draw.py 相对配置文件目录解析镜像路径；只传原表与输出目录运行 verify.py 时，会在原表目录、当前目录、输出目录及其父目录中寻找同一个镜像文件并列明检查，找不到即报错。保持所有文件相对路径，迁移到新环境时核对字体版本和 PDF。图注须补充本案出处、筛选与结论。 另导出 source_data.csv（源行号与绘图实际映射列，源行号默认命名为 source_row，遇同名原列就在前面补下划线），复核器按原表与保留行重建比对；marks.json 记录配色审计（正常、deuteranopia、protanopia 最小 RGB 距离与 L* 跨度），不达标即拒绝出图。

## 环境与输入

使用 Python 3.9+、Matplotlib 3.5+、Pillow、兼容的 NumPy。自测使用 Matplotlib 3.5.1。无网络请求，不依赖私有文件。依赖缺失时在隔离环境运行 `python -m pip install matplotlib pillow`。直接在包根目录运行，输出目录使用新的路径。所有 demo 均为自制样例，测试入口 `python -B check.py`。

CSV 要有唯一表头，默认 UTF-8 兼容 BOM，encoding 和 delimiter 可改。要读 SQLite，把输入换成数据库路径并在配置增补 table 实际表名，仅以只读模式打开。默认读取整张表，未规定 SQL 顺序时必须用稳定的业务 ID 对照，不能假定跨次扫描顺序。复杂视图先按声明的业务键导出并保存 SQL 与哈希。

| 配置 | 语义 |
|---|---|
| y、x | y 必填，x 用于双变量。填原表的真实列名 |
| id、group、order | 原始编号、类别列和类别顺序。未设 id 时用本次逻辑行号。编号不参与数值转换 |
| missing、limits | 按 id、group、x 或 y 指定额外缺失字符串列表。limits 仅用于 x、y 的含端点上下界，null 表示无限制。空白和非有限值自动标记 |
| dedup_exact | 默认 false，开启时只去掉字段完全相同的后续记录 |
| xlabel、ylabel、title | 轴标需含实际单位，title 可省略 |
| kind | scatter 关系图，line 有序折线，ecdf 累积分布，interval 中位数及四分位区间，bar 分组汇总条形，box 箱线，hist 直方图，heatmap 相关热图 |
| stat、error | 仅 bar：stat 取 mean/median/sum/count（默认 mean）；error 取 sd/se/ci95/none（仅 mean 可带误差线，默认 sd，其他统计量固定 none）。误差线需每组至少 2 个观测，ci95 用 t 分布临界值 |
| bins、density | 仅 hist：bins 取正整数或 numpy 规则名（默认 auto），density 为真时纵轴为密度 |
| variables、method、annot | 仅 heatmap：variables 至少两列且不得重复；method 取 pearson 或 spearman；annot 默认 true，按底色明度自动选黑或白字。解析缺失或非数值按缺失处理，每格按成对完整观测计算，n 少于 3 或变量无变异即拒绝 |
| font、size_mm、dpi | 已安装的完整字体名、宽高毫米数与至少 300 的像素密度 |
| rule_ref | 字典、工单或实验方案的真实出处 |
| points | 仅 box，默认 true，叠加每个保留观测；false 时只显示箱与离群点 |

## 按最终栏宽验收

例如原图 160 mm、实际放入 80 mm 栏宽时，在已有配置内增加 `"target_width_mm":80,"min_print_pt":7`。原 9 磅文字缩为 4.5 磅，程序会停止并报告实际字号。此时按目标版心重做或改为跨栏。字号来自 Matplotlib 输出的 SVG 文本，未量到的文字单列。已有数学公式、字体替换及复杂变换仍要看 PDF。柱图和箱线图若标签拥挤，先在空格及样本量前换行，保留组名、顺序与样本量。散点图的 overplot 按实际 x、y 分桶，列出同一坐标的源行及跨组重合数。近邻点仍需人工看图。

热图默认使用明度递增的 `cividis`，按 `"cmap":"RdBu_r"` 可切换为以零为中点的蓝红发散色。两者都锁定 −1 到 +1。后者应保留数值标注，避免灰度打印丢失方向。omissions 追踪空值、约定缺失码、解析异常和非有限值。每个格子按成对有效观测重算，变量常量或可用数不足时拒绝绘制。SVG 的每格都是有行列编号的矢量矩形。复核器核对位置和填色，用 PNG 格内四个采样点避开文字，至少三个应匹配，并将灰度校样与 PNG 转灰结果逐像素比对。这些检查不能替代整图目检。

## 图注、分组与字体

设置 `caption_language` 为 `zh`、`en`（默认）或 `both`。组名、变量名、规则来源和单位保持配置原文，按目标读者准备这些字段。计数柱用 `count_label` 标纵轴，例如“受试者人数”，确认每人只对应一条记录。箱线图的 `points` 决定是否叠加每个观测。最多八组，若图例过密或颜色不易分辨则拆图并保持共同尺度。

设置 `font` 后，仅按 `font_fallbacks` 数组顺序尝试获准替代的字体。未指定字体时按内置列表查找。程序筛查可独立导出的字体、所需字形、PNG 四边各两个像素以及 SVG 图例与标记。缺字、字面集合无法独立导出或图边有墨迹时，根据错误更换单字体文件或扩大画布。复核中英图注里实际样本数、误差定义、单位和排除原因。

## 解释边界

示例规程第二节规定 ND 缺失，负响应不在合法域内，数值 0 合法。11 行有 8 行进入分析，其中 A 和 B 各 4 行。另 3 行保留在决策日志。相同的负值记录仍分别归档。缺失或越界处理需要实际工单确认。每个配置只回答一个问题，分布图和区间图不需要 x，请删去不参与筛选的字段。数据不会自动插补或自动改变单位。无序组别超出 8 个时需分面；有序折线存在相同横坐标时需先明确聚合方式；单点组没有样本标准差。不支持直接解析二进制工作簿、复杂科学记数单位或复合表头。

在结果变化时保留旧输入及映射版本，增加边界样例后复测。不要将日志中的原始行公开。实际交付需按数据许可脱敏。

只有均值柱可选双侧误差线。sd 表示样本标准差，se 表示均值标准误，ci95 使用双侧 t 区间，须说明观测独立性和分布假设。中位数、总和与计数使用 error=none。 复核器同时检查每组标记和 SVG 两端位置。配色距离是基于当前模拟矩阵的筛查值，不能涵盖所有视觉差异，仍须核对灰度图。 热图分别重建每一对变量的有效行集合，核验每格显示数字、位置和文字颜色。marks.json 的 contrast 记录按色图计算的明暗对比度。格子过密时扩大画布或显式设 annot=false。原始全表和逐行排查记录单独保留，避免将未授权的字段连同图件一并分发。

## 按清单交付

将最终附件按相对路径整理到工作目录 handoff，输出目录应为空。把保留 case_id 和工单全部必需字段的 JSON 草稿放在 handoff 外。把以下示例文件名替换为工单要求的完整清单。

    python -B deliver.py /input/case.json /app/work/final.json /app/output --from /app/work/handoff FILE1 FILE2

程序先在临时目录核对草稿、文件和工单中的约束，再按清单复制并写出 result.json。工作区内其余文件不会随同复制。交付后按最终相对路径重新打开报告和引用的图。

## 对数坐标及身份字段

散点和折线可独立指定 xscale 或 yscale 为 log，采用十进对数坐标，原始点、统计量、单位均保留原尺度。标记清单写入真实轴类型，复核器按轴类型将原值换算为成图位置。若给出非正有效值会停止，先查原始行。missing.id 与 missing.group 使用精确字符串列表，只对已声明字段生效。热图仍使用专用配置。
