# 可回查的科研图

    python -B draw.py demo.csv demo.json demo-out
    python -B verify.py demo.csv demo-out

预期示例为 PASS scatter 8 record links。查看 figure.png、figure.pdf、figure.svg 和 gray.png。marks.json 按系列链接记录、对应 x/y 和统计量；interval 按 Q1、中位数、Q3 给出三位置；ecdf 在最小值处增加零起点。rows.json 保留每行处理原因，manifest.json 给出摘要，caption.txt 给出基础图注。内置图种中，条形图按组给出均值/中位数/总和/计数与误差半宽，箱线图给出四分位、须界和离群行号，直方图给出共享分箱边与各组计数，热图给出成对完整观测数与相关系数矩阵；四者均逐组保留源行号和 id，marks.json 可复算，verify.py 独立重算统计量、分箱与相关系数并核对 SVG 中条形、中位线、阶梯和标注格的节点与颜色。仍不支持时间序列的季节分解、回归置信带或生存曲线；此类图按上文另写脚本。若配置了 mirror，draw.py 相对配置文件目录解析镜像路径；只传原表与输出目录运行 verify.py 时，会在原表目录、当前目录、输出目录及其父目录中寻找同一个镜像文件并列明检查，找不到即报错。保持所有文件相对路径，迁移到新环境时核对字体版本和 PDF。图注须补充本案出处、筛选与结论。

## 环境与输入

使用 Python 3.9+、Matplotlib 3.5+、Pillow、兼容的 NumPy。自测使用 Matplotlib 3.5.1。无网络请求，不依赖私有文件。依赖缺失时在隔离环境运行 `python -m pip install matplotlib pillow`。直接在包根目录运行，输出目录使用新的路径。所有 demo 均为自制样例，测试入口 `python -B check.py`。

CSV 要有唯一表头，默认 UTF-8 兼容 BOM，encoding 和 delimiter 可改。要读 SQLite，把输入换成数据库路径并在配置增补 table 实际表名，仅以只读模式打开。默认读取整张表，未规定 SQL 顺序时必须用稳定的业务 ID 对照，不能假定跨次扫描顺序。复杂视图先按声明的业务键导出并保存 SQL 与哈希。

| 配置 | 语义 |
|---|---|
| y、x | y 必填，x 用于双变量。填原表的真实列名 |
| id、group、order | 原始编号、类别列和类别顺序。未设 id 时用本次逻辑行号。编号不参与数值转换 |
| missing、limits | 按 x 或 y 指定额外缺失字符串及含端点上下界，null 表示无限制。空白和非有限值自动标记 |
| dedup_exact | 默认 false，开启时只去掉字段完全相同的后续记录 |
| xlabel、ylabel、title | 轴标需含实际单位，title 可省略 |
| kind | scatter 关系图，line 有序折线，ecdf 累积分布，interval 中位数及四分位区间，bar 分组汇总条形，box 箱线，hist 直方图，heatmap 相关热图 |
| stat、error | 仅 bar：stat 取 mean/median/sum/count（默认 mean）；error 取 sd/se/ci95/none（stat 为 mean 时默认 sd，否则 none）。误差线需每组至少 2 个观测，ci95 用 t 分布临界值 |
| bins、density | 仅 hist：bins 取正整数或 numpy 规则名（默认 auto），density 为真时纵轴为密度 |
| variables、method、annot | 仅 heatmap：variables 至少两列且不得重复；method 取 pearson 或 spearman；annot 默认 true，按底色明度自动选黑或白字。解析缺失或非数值按缺失处理，每格按成对完整观测计算，n 少于 3 或变量无变异即拒绝 |
| font、size_mm、dpi | 已安装的完整字体名、宽高毫米数与至少 300 的像素密度 |
| rule_ref | 字典、工单或实验方案的真实出处 |
| points | 仅 box，默认 true，叠加每个保留观测；false 时只显示箱与离群点 |

## 解释边界

示例规程第二节规定 ND 缺失，负响应不在合法域内，数值 0 合法。11 行有 8 行进入分析，其中 A 和 B 各 4 行。另 3 行保留在决策日志。相同的负值记录仍分别归档。缺失或越界处理需要实际工单确认。每个配置只回答一个问题，分布图和区间图不需要 x，请删去不参与筛选的字段。数据不会自动插补或自动改变单位。无序组别超出 5 个时需分面；有序折线存在相同横坐标时需先明确聚合方式；单点组没有样本标准差。不支持直接解析二进制工作簿、复杂科学记数单位或复合表头。

在结果变化时保留旧输入及映射版本，增加边界样例后复测。不要将日志中的原始行公开。实际交付需按数据许可脱敏。
