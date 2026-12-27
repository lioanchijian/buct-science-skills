# 科研汇总表逐格核账

## R27 操作与验证

按真实规则填写 decimal 和 embedded_units。复核原始表、规则及 batch 里的修复轨迹，抽查中心与半宽是否同时按倍率换算。只有快照时在结果中保留原件未核的说明。

在有输入文件的工作目录中运行，脚本路径按安装位置调整。新建独立输出目录，仅按工单清单交付。

```bash
python3 -B table.py source.csv rules.json batch
python3 -B verify.py batch source.csv rules.json
```

一份可由 Agent 调用、也可在本机直接运行的清洗工具。它将每个源测量格与规则、换算过程、最终去向关联。当前版本 2.6。原始输入保持只读，输出应指向新目录。使用 Python 3.9 以上的标准库，运行时无需联网。所有样例都是为测试编写的虚构数据。

## 先看一个比例换算

在本目录执行以下命令。重跑时把 demo 换成新的目录名。

    python -B table.py wide.csv wide.json demo
    python -B verify.py demo
    python check.py

样例的第 1 条记录来自组别 0007 的 T0。规则规定小数点写作逗号，比例转百分数乘 100。源串 0,125 经换算成为 12.500 %。第 2、3 条记录有相同的组别和时间，组别尾空格由别名表显式消除。两条记录分别存成百分数和比例，统一单位后才判重。第 4 条的 -999,0 通过字典匹配数值型缺失码，保留同一行的真实样本量 0。

预期控制台示例

    Verified: 16 source cells, 8 kept, 2 metrics

| 文件 | 用于核对 |
|---|---|
| demo/source.snapshot、manifest.json | 原始字节、来源名、记录数和 SHA256 |
| demo/lineage.jsonl | 每格原始业务键、规范键、原记录 ID、JSON 空值标记 |
| demo/records.csv | 每行都在。每个测量列追加 __metric、__clean、__target、__action、__qc、__limit_op、__limit_value、__uncertainty_half，双下划线前为原列名 |
| demo/changes.csv、quality.md | 非保留格和变更格的清单，按原行与测量格分开统计的报告。主键别名改动另见 lineage.jsonl |
| demo/audit/cells.csv、rules.json | 进入数值引擎的所有格和规则快照 |
| demo/audit/ledger.csv | 原值与单位、规范数、乘数与偏移、候选值、质控、动作、代表格及规则依据 |
| demo/audit/clean.csv | 每个可用键和指标保留一个值，适合回连，隔离项不在此表 |
| demo/audit/quality.json | 总体和各指标的计数、空白率、变更数、冲突组、运行环境及文件摘要 |

## 检查新表

    python -B table.py readings.csv --init draft.json

仅对 CSV 或 TSV 建立审阅草稿，按需指定 `--encoding`、`--delimiter`。在工作区检查 inspection 中的示例、空白计数、不可见字符及其记录号。草稿含原始样本，不要公开。查明业务键、稳定来源 ID、单位、量程和缺失码后，另存正式文件，只保留已核准的 layout 和 metrics 等规则。带有 `review_required: true` 的草稿会被拒绝。

有明确出处时可在 repair 中设置 `"zero_width":true`，仅清除数值和单位里的 U+200B、U+200C、U+200D 与 U+FEFF，键与来源 ID 保留原文。字典指定的全角、千位分隔、乘十的幂和尾注规则同时用于内嵌与分列半宽。区分合法的零、未检出和特殊缺失码。检查 ledger.csv 的 source_id、repairs、link 和 uncertainty_half。

## 换成自己的字典

故障示例用 python -B table.py faults.csv faults.json batch，再用 python -B verify.py batch 和 python -B faultcheck.py 核对。24 行各含 4 格，手工标注有 73 个可用值、14 个隔离、7 个等值重复、2 个冲突。每个位置都核对动作、规范值和目标单位。

repair 以明确出处 ref 为前提。width 处理全角英数与常见单位、数值符号，powers 处理乘十的幂，group 校验三位分组，footnotes 只去已知尾注；字母脚注只从数字或符号后剥离，属于 `kPag` 这类单位词结尾时保留。数值为已声明的特殊码或空白时单位仍按同一规则修复并留下记录。numeric_codes 同时识别带已声明分组符与科学计数写法的等价串，需在 repair 中给出 group 或 powers。embedded_units 提供白名单，allow_embedded_only 明确允许从值中读取缺报的单位。value_recode 可声明从 latin1 或 cp1252 往返还原 UTF-8 存储错误，修复后仍需通过数字语法、字典与 QC。unit_recode 仅在编码往返且结果命中字典时恢复单位。unit_aliases 指定单位别名，value_aliases 只能恢复为已声明的缺失码。missing_labels 决定除原始空白外的缺失统计范围。未检出和删失默认不混入缺失。

plusminus 声明后，原文形如 12.3 ± 0.5 或 12.3 +/- 0.5 的区间被单独识别。hold 验证两段后标记 uncertainty 并保留原串；center 按工单取中心值入账，半宽乘单位倍率的绝对值记入 ledger 的 uncertainty_half 列。两段都须是合法数值且半宽非负，畸形区间记 parse_error；未声明 plusminus 时仍按解析失败处理。

仅当同一业务键和指标下，中心值和半宽换算后均相同，才允许合并。缺失半宽与零半宽分别处理。按原行查看 records.csv 的 __uncertainty_half，按来源定位回查 ledger.csv。有效等值组中，若配置了稳定且唯一的 layout.id，代表格按其原文排序选取，倒序不变。同号或缺号时按来源位置排序，换序后需重新核对。clean.csv 仍按输入顺序列出保留格。relations 在去重前同时比较同一行内可用的两个测量列，按 id、ref、left、op、right 指定规则。op 支持 <、<=、==、>=、>。两列不能直接比较时记录 unavailable，违例默认隔离这两格。hold 可设为 left、right 或 both，table 可限定来源表。不要按观察结果猜测单位、量级或对调端点。

复制 wide.json 并按数据字典重写配置。layout.table 用稳定表名，keys 包含能区分观察的所有字段，id 是用于定位的原记录编号列。记录序号从 1 开始，指解析后的逻辑记录。aliases 只做确切匹配。每个 measurements 项提供 value 列以及 metric 和 unit。常量用 metric、unit，随行变化用 metric_column、unit_column。源单位缺报时切勿按常见量纲推测。

- CSV 默认 utf-8-sig，编码可用 encoding 指定，分隔符用 delimiter 指定。带 BOM 的 UTF-16（Excel 常见的 Unicode 文本）会被自动识别并严格解码；解码后若检出 NUL 字符立即拒绝，避免把错位解码当成数据。实际使用的编码名写入 quality.json 的 source_encoding，复核器以同一解码器重读原始 cells.csv 并核对该字段。TSV 使用 JSON 转义的制表符。歧义文件先检查往返解码。JSON 用 format 设为 json，path 给出到对象列表的键或索引数组。布尔及嵌套字段需先展开，JSON null 在谱系文件保留标志。数字的原始写法可回查快照。
- metrics 按指标和统计量独立配置。ref 指向规则来源。目标值等于源数乘 scale 再加 offset。units 的键是允许的源单位，值为 [scale, offset]。使用十进制字符串。单位去首尾空格、做 NFC、统一微符号并保留大小写。decimal 默认小数点，可显式设为逗号。默认不处理千位分隔符。
- codes 先按去首尾空格的字符串匹配。仅在字典允许等值表示时启用 numeric_codes。未定义的空白、删失符号和解析失败分别记录。min、max 在目标尺度检查，open_min、open_max 可排除端点，integer 要求整数，allowed 限定值集。规则缺失或未知单位不产生可用值。
- 若已事先展开，可用 `python audit.py cells.csv rules.json trial` 再用 `python verify.py trial`。列顺序见 cells.csv，source 必须唯一，key 用可逆复合键。未经允许不要把不同统计量或批次合并。

## 当均值和标准差分列保存

例如原表 Run A 的第 1 行是 20 °C，标准差 0.1 °C。换算为开尔文后，均值为 293.15 K，标准差仍为 0.1 K。偏移量只加在中心值上，半宽只乘倍率的绝对值。下面的字典可用于静态 SQLite 备份。若改用同列名的 CSV，删除 format 和 order_by 两项即可。

```json
{
  "layout": {
    "format": "sqlite", "table": "Run A", "order_by": ["id"],
    "id": "id", "keys": ["key"],
    "measurements": [
      {"value": "temp", "metric": "T", "unit_column": "u",
       "half_column": "spread", "half_kind": "SD", "half_ref": "模拟表 A 的表注，标准差与均值同单位"}
    ]
  },
  "metrics": {
    "T": {"target": "K", "units": {"C": ["1","273.15"], "K": ["1","0"]},
          "ref": "模拟表 A 的单位和缺失码说明", "plusminus": "center",
          "codes": {"999": "sentinel", "ND": "missing"}, "numeric_codes": true}
  }
}
```

半宽的列名、含义和依据必须同时提供，禁止把 SD 和 SE 混用。只有工单允许中心值入账时才用 center。若只核验并保留原串，改用 hold。两部分共用单位和特殊码表，定义不同时需先分开适配。示例中 20 ± 9.99E2 的半宽命中 999，记录为 missing_half，整格待查。20 ± 0 则保留真实零。报告中的 uncertainty_kept 统计带有半宽的保留格，uncertainty_missing 统计被标记为半宽缺失的格。

SQLite 只读普通表。请提供已经完成写入的单文件备份。有非空 -wal 或 -journal 旁文件时请重新备份，保留原库和旁文件。排序默认使用主键，缺少主键时回退到 id 映射列。排序键组合须唯一且各列非空。键列混用存储类型、视图、虚拟表及所选列中的 BLOB 均会中止。lineage.jsonl 保存排序键、存储类型和空值标识，可区分 NULL 和空文本。分发前检查完整快照中其他表的授权范围。

运行 `python -B columns_check.py` 可在临时目录复现 CSV 与倒序写入的 SQLite 对照、同格与分列特殊码对照，以及对篡改计数的检查。

## 核对与维护

keep、duplicate、hold、conflict 四类动作互斥。问题按原因分别计数，不能简单相加。raw_blank_rate 只统计原值空白，按具体工单另算包括特殊码的缺失率。changed_kept 包含格式变化，converted_kept 只算非恒等换算。清洗引擎用 Decimal，复核器另用有理数逆算、重建有效子集、逐项重算摘要。复核器检查数值引擎的产物，不能判定字典本身、来源定位或研究设计是否正确。仍须从原件抽核，最终交付遵循实际工单。

更新映射或规则时保留旧版、依据和输入摘要，新增一条覆盖变更的测试，再跑 check.py。出现损坏文件、字段缺失、权限错误或重复定位时先纠正来源或路径，换新目录执行。小数计算精度设为 100 位，超限不精确计算会中止。按内存规模处理单张表。含人类受试者信息的数据应保留在获准环境内。请按字符串安全读取原始 CSV，避免电子表格自动执行公式或更改编号。

## 从结果独立复核

对 table.py 生成的目录运行 python -B demo/verify.py demo。程序从 source.snapshot 按已声明布局重新逐行比对原值、键、单位、记录号、JSON 空值、清洗结果和原因清单。另用有理数核对换算、删失阈值、边界和去重，用反向操作链核对修复前字符串。读回计数后再次生成质量报告核对。只运行 python -B demo/verify.py demo/audit 时检查范围是展开后的数值格。复核与清洗共用格式解析和允许的修复函数，最终仍要检查规则的科学依据。若需重新执行，保持输入文件名或显式指定 layout.table，使用 demo/table.py、demo/source.snapshot 与 demo/audit/rules.json，输出到新位置。

删失数值的界限和方向在目标尺度单列记录。若倍率为负，不等号也反向。未声明含义的限值、未知单位和歧义符号不产生可用测量。JSON null 和 CSV 空白均作为缺报处理，JSON null 可由谱系中的 null 标志区分。原表空白行、缺列和不等宽行会报错，需要先核对原件再转换。

## 按清单交付

将最终附件按相对路径整理到工作目录 handoff，输出目录应为空。把保留 case_id 和工单全部必需字段的 JSON 草稿放在 handoff 外。把以下示例文件名替换为工单要求的完整清单。

    python -B deliver.py /input/case.json /app/work/final.json /app/output --from /app/work/handoff FILE1 FILE2

程序先在临时目录核对草稿、文件和工单中的约束，再按清单复制并写出 result.json。工作区内其余文件不会随同复制。交付后按最终相对路径重新打开报告和引用的图。

## 共同倍率和带单位的缺失码

在已有 dose 字典中声明 plusminus 为 center 并开启 repair.powers，可识别 (1.2 ± 0.1)×10⁻²，规范化为 0.012 和 0.001。映射到其他单位时，误差半宽仅乘换算倍率的绝对值。括号外的倍率会写入审计轨迹 shared_power10。ND mg/L 要求 ND 是声明过的编码、与单位之间有空白、后缀在 embedded_units 中且单位列相符。保留原始列及脚注，遇到矛盾先复核。
