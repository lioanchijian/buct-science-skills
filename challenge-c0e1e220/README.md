# 可复核科研统计 1.8.0

## R27 操作与验证

实现 1.8.0。paired_rank 对非零差取绝对值的平均秩。在独立配对、差值在零假设下对称的前提下，至多 64 个非零差时用整数计数求双侧精确概率。更多时等秩用精确二项概率，其余按并列秩方差作无连续性校正的正态近似。符号检验另报，Hodges–Lehmann 估计包含零差值。零差和并列按读入精度处理，先按记录精度复核差值，不自行四舍五入。

在有输入文件的工作目录中运行，脚本路径按安装位置调整。新建独立输出目录，仅按工单清单交付。

```bash
python3 -B run.py plan.json audit
python3 -B verify_recompute.py plan.json audit
```

独立的统计分析 Skill。入口见 [SKILL.md](SKILL.md)。核心命令生成可重放的统计证据集，Agent 按当次任务补齐科学判断、正式契约和报告。仅面向已有数据的分析，实验设计、样本量规划与论文写作在范围外。

## 安装与运行

本目录代码为本作品自行编写。脚本直接从本目录运行，依赖公开 Python 发行包及标准库 SQLite。本地验证环境 Python 3.9.12、NumPy 1.21.6、SciPy 1.7.3、Matplotlib 3.5.1。推荐在已有科学计算环境运行；新环境可用 Python 3.11 与下列命令安装兼容版本。无网络时直接用预装依赖。版本间可能有尾数、秩检验算法与渲染差异，以运行日志为准。

```sh
python -m pip install "numpy>=1.21,<3" "scipy>=1.7,<2" "matplotlib>=3.5,<4"
python selftest.py
python run.py demo.json demo-out
python demo-out/run.py demo-out/replay.json replay-out
```

目录需从未创建过，避免混用旧结果。演示和自测是本作品合成记录。不使用正式数据或标准答案。若系统 Windows 的 Anaconda 无法加载 DLL，先激活对应环境使 Library/bin 进入 PATH，再执行 import 检查。正式运行仅读取用户获准的本地数据，输出可能含原始记录，限于授权目录，勿将个人数据发布至公开仓库。

## 演示

[demo.csv](demo.csv) 的 unit 是实验单位唯一编号，保留前导零；batch 为 A、B、C 独立批次；day 是 ISO 日期；reading 为 0–100 mg/L，空字符串和 NA 表示缺失。一个编号仅一条有效记录，完全重录删后留先。研究问题为 A−B 的均值差，另做三批秩分布比较。为展示多重校正，将两项总体问题放在同一族。演示计划见 [demo.json](demo.json)。

**以下仅为合成示例结果。** 数据记录从表头后起算，记录 6 重录记录 5，记录 7 缺测，记录 18 属 C 组，上界栅栏外仍保留。18 行去重后 17 行，16 个有效读数。A、B 各 5 个读数，均值 4 和 6 mg/L，样本方差均为 2.5 (mg/L)²。标准误 √(2.5/5+2.5/5)=1 mg/L，Welch t(8)=−2，双侧 p=0.08052，Holm p=0.16103。均值差 −2 mg/L，单项 95% 区间 [−4.306, 0.306] mg/L。区间兼容零差异及一定程度的降低，当前数据不足以断言两批相等或存在差异。未给实际意义阈值。三批 Kruskal–Wallis H(2)=3.11562，p=0.21060，C 组极端值须核查原始记录。小样本下秩检验渐近近似和重采样区间都有局限。主均值差应配 t 区间判断，标准化效应的探索性百分位区间可能给出不同方向的显著性提示，不据此挑选结论。

自测独立检查上述手算量、SciPy 对照、不同公式的 F、成对符号计数、组间次序打乱的真实临时 SQLite、字段冲突、缺失及重复、图片格式和重放。数值对照默认用 numpy.isclose，自测中关键 p 绝对误差限 1e−10，精确行数和标识必须相同。运行失败先看具体断言与本机版本。

## 计划接口

复制 demo.json 后改成实际字段。JSON 路径相对于计划文件，可用绝对路径。不要写账号或连接密码。

| 字段 | 规则 |
|---|---|
| case_id、evidence、design | 原始标识、字典/段落/查询定位，设计与预设理由，含独立性依据、缺失与去重决策。 |
| source | CSV/TSV 用 path，可加 encoding、delimiter。SQLite 用 path 和 table，表名必须真实存在。默认 UTF-8，可含 BOM。源若含 BLOB 或多表关联先用受审查的转换脚本导出分析视图并保存 SQL 及原记录 ID。 |
| mirror | 可选第二份表，同 source，另加 map，键是 source 列名，值是 mirror 列名。检查投影行的多重集，保留重复次数，忽略行序；按照字段缺失码和十进制数规范化，文本去首尾空格。先统一单位，核对范围限于映射列。 |
| fields | 按真实列名列全需分析、标识、审计的列。type 选 text / category / date / number。category 的 map 做别名归并，levels 列出允许字符串；日期提供 format；number 给 unit，比例换算可给 scale，min/max 闭区间适用于换算后的数值。无量纲需明确写 1，单位未明写 ?，先核对。转换错误或超出字典硬范围置空并审计。 |
| missing、key、duplicates | 缺失码是去首尾空格后精确匹配的字符串，字段级 missing 可覆盖全局。key 为唯一记录键数组，可用多列，配对用对象+条件。keep 保留同值观测，未知主键用 []；drop_exact 在明确授权时按完整源行去重；drop_by_key 要求有键且整条原记录相同。同键异值或键缺失保留并阻断推断。 |
| jobs | 必填列表。除 fisher 使用二分类结局外，y 为数值响应列；独立组给 group 与 order（字符串顺序决定差值方向，未列出的组进 outside）；配对增加 pair 对象编号；关联给 x；单变量可只给 y。test 选择见下。 |
| alpha、seed、bootstrap、max_loss、correction | 缺省 0.05、1729、2000 次、0.40、`holm`。`correction` 可选 `holm`、`bonferroni` 或 `bh`（Benjamini-Hochberg FDR），对全部非 `describe` 作业的 p 值在同一族内校正，统一读取 `adjusted_p` 与 `correction`。只有 Holm 额外提供旧字段 `holm`；`mode=auto` 与组间两两比较沿用同一设置。每项随机种子为 seed 加 1 起作业序号，绘图抖动种子 0。bootstrap 允许 200–50000，资源充足时优先提高主问题次数并复核稳定性。损失阈值是可改的质控提醒，按该项范围内缺失或未配对行占比计算，超过则暂停，须按组评估偏倚，不能当成普遍准则。 |

SQLite 对照示意片段，实际运行时替换路径、表名和字段。

```json
{"mirror":{"path":"observations.sqlite","table":"lab","map":{"unit":"id","batch":"batch","reading":"value","day":"date"}}}
```

## 从原始表到复算

```sh
python -B inspect_case.py demo.csv --init draft.json
python -B run.py demo.json new-audit
python -B verify_recompute.py demo.json new-audit
python -B check_adjusted.py
```

首行仅起草字段，后两条分析命令使用已经审核的 `demo.json`。CSV、TSV 和 SQLite 单表最多抽查 2048 行，数据库要指定 `--table`。低基数整数可能是分类编码。对照字典核实全表类型、主键、单位、参考组、缺失码、独立观测依据、重复处理与 jobs，再将 `review_required` 设为 false。保留原始计划和输入文件。

`missing_audit.csv` 和 `duplicate_audit.csv` 检查清洗前的缺失与完全重复行。`outlier_audit.csv` 对声明的数值字段做 IQR 筛查，命中不自动删行。`mismatch_audit.csv` 列出类型或水平与字典不符的观测。

核查脚本校验清单，从原计划和原始输入重新执行，并对照纳入记录、结果和报告。Welch 与合并方差 t 检验、配对 t 和 dz、Welch 与经典单因素方差分析、Spearman 系数、Pearson 相关及斜率、调整模型主系数及其 HC3 推断另用独立公式复算。Spearman 的置换概率仍按原程序重跑。其余方法依靠重跑核对。检查返回的 `separate_formula_checks` 确认覆盖范围，仍须审阅设计和解释。

## 按预设协变量调整

独立观测、连续结局且可接受共同线性斜率时，在 `jobs` 中使用以下一项。

```json
{"test":"adjusted_ols","x":"x","y":"y","adjust":["batch"]}
```

`x` 与 `y` 需声明数值类型和单位。协变量可为数值，或为显式列出 `levels` 的类别，第一水平作参照。以全部所需列的完整观测为共同分母，同时报告粗斜率、调整斜率、HC3 标准误和基于残差自由度的 t 推断。结合偏回归、方差膨胀因子、杠杆值与删一斜率核查结果。共线、缺少参考水平或无法估计时先复核计划。重复测量、聚类与因果效应需另行论证。

## 两独立组的事件比例

只对一行一个独立观测单位的记录使用。下面给出合成的样品判定计划。将两类结局映射为明确的字符串。空值、无效类别和范围外的组单列报告。先按工单处理重复，再用 key 核对独立性，不能靠在 key 中加入分组或结局掩盖重复。配对通过率、群组抽样、汇总人数或加权记录须另行处理。

~~~json
{
  "case_id":"binary-demo", "source":{"path":"items.csv"},
  "evidence":"inspection protocol, item codes", "design":"one independent unit per item",
  "key":["id"], "duplicates":"drop_exact", "max_loss":0.15,
  "fields":{"id":{"type":"text"},"lot":{"type":"category","levels":["A","B"]},
            "pass":{"type":"category","levels":["yes","no"]}},
  "jobs":[{"test":"fisher","y":"pass","event":"yes","group":"lot","order":["A","B"]}]
}
~~~

- 每组给出事件数、非事件数、缺失数和源行。由 SQLite 再读 clean.csv 核算分母和有序行号。比例用 Wilson 区间，效应为 A 减 B 的比例差，报告同时给出百分点与基于两组 Wilson 界限的 Newcombe 区间。
- [SciPy 双侧 Fisher 检验](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.fisher_exact.html)按固定边际计算双侧 p。样本比值比的分母为零时用 null 和明确的状态记录，不擅自给格子加 0.5。全表结局相同时只保留描述结果。区间与精确检验的构造不同，不能用其中一个替代另一个。
- 可按 [statsmodels 的独立两比例区间接口](https://www.statsmodels.org/stable/generated/statsmodels.stats.proportion.confint_proportions_2indep.html)选择 compare=diff、method=newcomb 复核。运行时只需上列依赖。selftest.py 给出完整合成表，独立枚举 1/10 与 4/10 的双侧尾概率，并核对反例和重放结果。

## 方法和限制

- 描述性 `describe`。各列按自身有效值，作业按该问题所需变量完整观测。SD 分母 n−1，分位数线性插值，偏度和超额峰度作小样本偏差校正。各组 1.5 IQR 外值只标记，保留在主分析；敏感性排除时配对或相关同步剔除，额外重采样最多 500 次。敏感性结果只作描述。直方图看形态，分组箱线加原始点显示重叠，散点看关联。配对按编号对齐。最多 80 对用配对连线，更多时改用前组减后组的差值直方图。均值 t 区间依赖独立性和近似正态均值，秩分析中的均值区间只作辅助。
- 独立组 `welch` 适合异方差均值，`pooled` 需等方差依据。两组双侧 t，三组以上普通或 Welch F。两组比较和 Pearson/Spearman 相关附逐一剔除一个观测的 `leave_one_out` 范围和 p 范围（至多 400 对，Spearman 250 对），仅用于识别影响点，正式结论仍用全量数据；t 检验与 Pearson 先减去共同均值，相关用中心化后的变量计算。Welch 权重 n/s²，Q=Σ(1−w/Σw)²/(n−1)/(k²−1)，F 分母修正 1+2(k−2)Q，自由度 k−1 和 1/(3Q)。两组原量纲差和 t 区间另附基于合并 SD 与精确 Gamma 校正的 Hedges g，异方差下优先原单位效应。多组 η²=组间平方和/总平方和，仅描述样本变异，非 Welch F 的精确反演区间。
- `rank` 两组 Mann–Whitney U，双侧，SciPy auto，Cliff δ=P(X>Y)−P(X<Y)。多组 Kruskal–Wallis H 校正并列秩，效应 (H−k+1)/(N−k)，小负估计按公式保留并解释为近零的抽样波动。分布形态不同时不能直接解释成中位数差。小样本有并列值时优先补充保持组大小的置换检验。多组事后为逐对同类两样本检验，并非 Dunn 或 Tukey。
- 先查各组 Shapiro–Wilk（n=3–5000 且有变异）、中位数中心 Levene 和图。诊断无法证明正态或独立。仅探索且允许改变估计目标时用 `auto`，任组 n<30 且 Shapiro p<α 或绝对偏度>2 走秩，否则 Welch；属于经验规则，需说明数据驱动选择风险。极端偏态或小样本勿直接推广渐近结论。
- `paired` 以配对差为观测，按 ID 取交集，拒绝条件内多记录。检验差值近似正态，dz=差均值/差 SD；计算前减去共同原点再回加，避免大的基线抵消差值精度。无多时点模型。`paired_rank` 用 Wilcoxon 符号秩（零差值剔除并计数），给 Hodges-Lehmann 位移及小样本重采样区间（n≤80，否则不给区间），另给非零差值的正负符号计数、精确二项 p 与 Clopper-Pearson 比例区间（零差值同样不计入符号检验分母，并单独报告个数）。`paired_auto` 在 n<30 且 Shapiro p<α 或绝对偏度>2 时走秩，否则 t，仅作探索路由。`pearson` 给 r、Fisher z 区间和简单线性回归，须检查线性及残差条件，完全相关无常规 z 区间；`spearman` 按配置与有效样本量选择置换或渐近双侧检验。关联的区间按成对观测重抽。
- 未注明解析区间的效应用组内独立或配对重采样的百分位区间，丢弃无定义的抽样，成功率低于 90% 返回 null。区间均为单项 1−α，不能作为同时区间。总体检验跨推断 jobs 用计划指定的校正法，默认 Holm。失败作业保留族大小。每个多组作业的两两比较另成一族，沿用同一校正法。任务指定全局族时改为合并后调用 inference.holm；若需要同时区间另按族大小调整置信水平。无事先分层依据不拆族追求显著。
- 代码依据见 inference.py 的 describe、groups、contrast、paired、association 和 scipy.stats 各同名函数；清洗与样本选择见 run.py。小样本、组内常量、单位缺失、检查异常按 job 单独返回，不用未知值代 0。超过阈值、镜像或键冲突时仍保留能计算的描述。生产使用由分析者把关混杂、删失、重复测量、不随机缺失、行业阈值和数据使用许可。

## 小样本 Spearman 检验

作业示例为 `{"x":"time","y":"reading","test":"spearman","spearman_p":"auto"}`。字段须已在计划里定义。样本量按有效配对计，最低 4 对。auto 在不超过 9 对时固定第一列，穷举第二列的全部索引排列。并列取平均秩，重复排列按索引计数。用中心化秩的两倍做整数运算，以绝对 ρ 至少同样极端作为双侧尾部，记次数为 E，总排列数为 M，精确 p 为 E/M。存在并列时，这一定义与两倍较小单侧尾概率可能不同。

10 至 500 对默认抽 9999 次，按 (E+1)/(M+1) 报告，记录独立抽样种子。可在作业中设 permutations 为 999 至 1000000，随机检验的 M×n 不超过一亿。更多观测默认渐近检验。可明确指定 exact、monte_carlo 或 asymptotic。精确模式最多 9 对。置换以独立性零假设下的配对可交换为前提，重复观测、批次结构或时间依赖应按设计另行处理。完全秩相关保留合适的置换概率，省略退化的渐近概率。留一法中的 p 仅作为渐近诊断，区间按成对观测重采样。

## 核查和维护

`analysis.json` 含环境与规则、变量概况、分组顺序、纳入/排除记录号、异常栅栏、诊断、独立 SQL 聚合复算、统计、逐一剔除审计和敏感性结果；`source.*` 与可选 `mirror.*` 为字节快照；`raw.json` 按查询顺序冻结行，`clean.csv` 保留 _record，`events.csv` 逐事件记录（多事件不等于多行）。CSV 作为数据读取，含不受信文本时按纯文本导入表格工具。SQLite 无稳定隐含顺序保证，用业务键与 raw.json 联合定位。SQL 复核在同一纳入集上独立核算，不能排除共同的选择偏差。图见 plot_NN.png。复算包含脚本与 replay.json，manifest.json 用 SHA-256 检查字节变动。状态 computed 退出 0，partial/failed 退出 2，查看 alerts、warnings 与可能的 failure.log 后改新目录重跑。不可写目录、参数错误和缺包可能在落盘前失败，须保存 stderr。修改方法时同步改脚本、版本、演示和自测，按版本比较样本集与结果。

## 配对效应量与极端输入

配对顺序以 `order` 为准，报告有效对数及无法配对的原始行。先取第一条件减第二条件，再用差值的均值除以其样本标准差。`verify_recompute.py` 重新核对配对 ID 与方向，并用 t 除以有效对数的平方根核对 dz。重采样时以配对差值为单位。差值固定、相关变量无变异或某组恒定时，保留描述结果，在 `unavailable` 记录原因和空推断字段，状态为 partial。该限制是本工具对退化输入的保守处理。

方差、四分位距、相关和 SQLite 样本方差在移去共同基数后计算。原值在读入浮点数之前已失去的小数位无法恢复。`python -B selftest.py` 覆盖乱序、反向差值、大基数、未配对记录、零方差和故意写反效应符号。

### 小样本重采样复核

独立两组各有 2 至 5 个观测且计算 Hedges g 时，保留计划中的随机重采样结果，并在 g_bootstrap.enumerated 中补充离散分布的加权百分位数。每个组内的有放回抽样按多项式系数计数，重复读数仍按不同观测分别计权。合并标准差为零时效应量无定义，计入总数但不进入分位数。有效比例低于 90% 时留空。两种结果对是否包含 0 判断不同，报告会提示抽样误差。穷举消除这一步的模拟随机性，无法消除原始小样本的抽样不确定性。原定检验、效应方向和数据来源均保留。

组内独立抽样前按数值排序。相关分析中的 Spearman 置换与重采样先按整对观测排序，保留一一对应关系。演示用的低抽样次数仅用于快速检查。

## 推断前核对

有实验对象字段时显式指定 unit_id。只有记录键时，推断前按本次纳入行检查单列或复合键，发现重用会列出两个源行号。键唯一无法证明独立性。区分相同值不同人、同一人多访视、重复录入。后两类按工单配对、建立合适模型或隔离，禁止为得到结果随意删行。校正方案采用顶层 correction 可选 holm、bonferroni 或 bh，作业级冲突会中止该项推断。
