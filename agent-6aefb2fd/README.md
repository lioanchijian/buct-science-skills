# 可恢复的分析流程

    python -B pipeline.py demo.csv demo.json trial
    python -B verify.py trial demo.csv demo.json
    python -B verify.py trial
    python -B pipeline.py demo.csv demo.json trial

交付前优先传入原表和原配置。复核器重新读取原件、按规则重算每行去留，并把统计表、图上源行、报告数字与原表核对。只有运行目录时，可复核保存的快照和阶段间依赖，无法确认外部原件是否被替换。请使用生成该目录时的脚本版本。阶段摘要用于发现意外改动，不能证明外部来源真实。

第一次顺序执行五个阶段；verify.py 只读复核检查点哈希、依赖链、SQL 统计、图源谱系与报告证据，发现被改动的文件即报错。第二次显示五次 verified-reuse。示例里 05_report/report.md 汇总两组均值 3 和 5 mV，05_report/evidence.json 保存高精度数值和 validation 核对块。01_input 保存快照及字段，02_clean 保存决策与子集，03_analysis 保存统计表（含最小值和最大值）与独立 SQL 复查（逐组核对 n、均值、范围与两遍法方差），04_plot 保存可编辑源对应的 PDF、SVG、PNG、灰度预览及坐标表。配置可用 expected_rows 断言版本行数。

每阶段在临时目录完成后再改名并记录摘要。失败时从 state.json 确认阶段，保留未完成目录，排除外部故障后重放同一命令。数据、代码、配置或主要依赖变化需用新目录。该机制检查意外变化，无法证明最初的业务口径正确。样本 SD 使用 n−1，分位数用序位 (n−1)p 的线性插值。Pearson 与含截距单变量最小二乘均按有效组内全量计算，常量自变量时返回空值。报告文件不替代正式任务要求的特定假设检验或模型。条形、箱线、直方图与散点等共用同一份有效行、分组摘要和导出检查：图上每个标记都带源行索引，复核时与 summary 的 n、均值、SD、中位数和四分位对比，不一致即拒绝报告阶段。两遍法方差在读数带有很大共同偏移时仍稳定。相关热图未内置在五阶段流程中，需要时按工单另写模块并沿用相同核验。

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
| kind | scatter 关系图，line 有序折线，ecdf 累积分布，interval 中位数及四分位区间，bar 分组汇总条形，box 箱线，hist 直方图 |
| stat、error | 仅 bar：stat 取 mean/median/sum/count（默认 mean）；error 取 sd/se/ci95/none（仅 mean 可带误差线，默认 sd，其他统计量固定 none），误差线需每组至少 2 个观测 |
| bins、density | 仅 hist：bins 取正整数或 numpy 规则名（默认 auto），density 为真时纵轴为密度 |
| points | 仅 box，默认 true，叠加每个保留观测；false 时只显示箱与离群点 |
| font、size_mm、dpi | 已安装的完整字体名、宽高毫米数与至少 300 的像素密度 |
| rule_ref | 字典、工单或实验方案的真实出处 |

## 连接字典和比较副本

例如主表以 site 记录站点编号，站点字典以 code 为键、label 为分组。向配置加入下面的字段，再用 cohort 作为 group。

    "lookup": {
      "path": "sites.csv",
      "on": {"site": "code"},
      "take": {"label": "cohort"},
      "cardinality": "many_to_one",
      "unmatched": "error"
    }

路径相对配置文件，读取 SQLite 时另填 table。on 将左表键映射到右表键，可含多列。take 将右表字段映射到新增列，不能覆盖原列。键的类型、前导零和空格须一致。右表键不允许空值或重复。one_to_one 另要求左侧非空键唯一。默认遇到未匹配主表行即停止，只有工单允许时才设为 keep，保留主表行并把新增字段标为空。缺失分组仍按清洗规则排除。

先核对 01_input/alignment.json。right_row_per_left 按主表顺序给出右表数据行号，序号从 1 开始，null 表示未匹配。unmatched_left 和 unused_right 应与预期相符。主表原件的快照仍在 snapshot.json，补列结果在 aligned.json。使用 mirror 时先核对原表与等价副本的完整行多重集，再关联字典。对照副本可提供 path、table、原表列到副本列的 map、numeric 数值列名列表和按原表字段列出的 null_tokens。多对多关系须按工单另写并复核。

## 选择偏差与合并趋势

03_analysis/strata.json 逐组列原始行数、可用行数、缺失与非法响应、排除行和问题计数。单行多个问题可以分别计数，排除率分子只计一次该行。未填写组名的行单列，整组被剔除时仍列原始分母。loss_gap_pp 为最高与最低排除率相差的百分点。主分析仍按计划选择数据。

同时声明 x 和 y 时，组内与总体各自至少要有三对且都有变化，才可解释方向对照。只有两组以上且所有组内方向与总体方向都相反，才标记 reversal。接近零的相关不参与正负判断。提示用于检查分组、来源及选择机制，不能确立因果。另可通过 target_width_mm 和 min_print_pt 指定最终图宽与最小可读字号。

## 解释边界

示例规程第二节规定 ND 缺失，负响应不在合法域内，数值 0 合法。11 行有 8 行进入分析，其中 A 和 B 各 4 行。另 3 行保留在决策日志。相同的负值记录仍分别归档。缺失或越界处理需要实际工单确认。每个配置只回答一个问题，分布图和区间图不需要 x，请删去不参与筛选的字段。数据不会自动插补或自动改变单位。无序组别超出 5 个时需分面；有序折线存在相同横坐标时需先明确聚合方式；单点组没有样本标准差。不支持直接解析二进制工作簿、复杂科学记数单位或复合表头。

在结果变化时保留旧输入及映射版本，增加边界样例后复测。不要将日志中的原始行公开。实际交付需按数据许可脱敏。

只有均值柱可选双侧误差线。sd 表示样本标准差，se 表示均值标准误，ci95 使用双侧 t 区间，须说明观测独立性和分布假设。中位数、总和与计数使用 error=none。 复核器同时检查每组标记和 SVG 两端位置。配色距离是基于当前模拟矩阵的筛查值，不能涵盖所有视觉差异，仍须核对灰度图。
