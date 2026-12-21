# 北化科研技能集

每道题都是一份可独立运行的 Skill。点题名看执行步骤，点「说明」看方法、示例和验证范围。每次只将所选题目的目录作为作品根目录。

| 赛道 | 题目与入口 | 方法与验证 |
|---|---|---|
| 科研数据分析 | [科研数据清洗与处理](challenge-a0e888fa/SKILL.md) | [说明](challenge-a0e888fa/SUBMISSION.md) |
| 科研数据分析 | [统计分析与结果解读](challenge-c0e1e220/SKILL.md) | [说明](challenge-c0e1e220/SUBMISSION.md) |
| 科研数据分析 | [科研数据可视化](challenge-9562cc8d/SKILL.md) | [说明](challenge-9562cc8d/SUBMISSION.md) |
| 科研数据分析 | [多步骤数据分析 Agent](agent-6aefb2fd/SKILL.md) | [说明](agent-6aefb2fd/SUBMISSION.md) |
| 科研绘图 | [系列图的素材与风格统一](challenge-c6011c12/SKILL.md) | [说明](challenge-c6011c12/SUBMISSION.md) |
| 科研绘图 | [文字修正与中英双语排版](challenge-f2630d48/SKILL.md) | [说明](challenge-f2630d48/SUBMISSION.md) |
| 科研绘图 | [规范导出与文件检查](challenge-aa714625/SKILL.md) | [说明](challenge-aa714625/SUBMISSION.md) |
| 学术 PPT | [论文转学术 PPT](ppt-c7b80f0d/SKILL.md) | [说明](ppt-c7b80f0d/SUBMISSION.md) |
| 学术 PPT | [学术 PPT 生成与编辑](ppt-6ad93034/SKILL.md) | [说明](ppt-6ad93034/SUBMISSION.md) |
| 学术 PPT | [学术 PPT 模板与格式适配](ppt-710fbc72/SKILL.md) | [说明](ppt-710fbc72/SUBMISSION.md) |

## 试跑一份清洗工单

在仓库根目录执行，输出目录需使用尚不存在的路径。

```sh
cd challenge-a0e888fa
python -B table.py faults.csv faults.json trial
python -B verify.py trial
python -B faultcheck.py
```

自建样例包含 24 行、96 个测量格。可从 trial/audit/ledger.csv 逐格核对原始值、单位、判定与处理依据。其他题目的依赖和操作方法见各自目录。

## 使用范围

仓库收录文本源码、规则、测试及合成示例。使用时应按真实工单、数据字典和输出契约配置。保留原件，检查生成的证据和可编辑文件。合成测试与公开样例的结果仅用于本地验证，不能据此推算赛方分数。

## 当前版本

- 清洗支持均值与误差分列保存，可从冻结的 SQLite 备份读取普通表。用同一份模拟记录交叉核对 CSV 和 SQLite，检查半宽缺失码、真零与温标换算。
- 三份 PPT 技能核对图种、缺失点连线、平滑、标记、图例位置和坐标轴格式链接。模板迁移的三组合成折线图经本机 PowerPoint 导出，迁移前后逐组渲染像素一致。
- 多步骤分析展示每组的原始分母、排除比例和缺组名行，比较组内与合并相关的方向。复查图件时重读实际纳入行，并按最终纸面尺寸核验字号。
- 相关热图改为逐格矢量绘制，并回读 SVG 填色和 PNG 色样。八类图按最终栏宽折算字号，散点报告重合行。统计技能 1.5 增加 Spearman 精确与随机置换检验，明确并列处理、双侧定义和可交换性前提。
- 三份 PPT 作品逐页对照目标版式与实际位置，记录来源、试讲时段、主题声明及实测 PDF 字体与文字颜色。支持保留原生合并表格与列宽比例，编辑会拒绝局部误改数值。合成测试涵盖封闭输出契约、主题切换、跨行和跨列的表头。
- 数据清洗引擎为 v2.6。字母脚注不会裁切单位词尾，已知特殊码仍修复单位，数值哨兵识别声明的分组与科学计数写法；带 BOM 的 UTF-16 表自动解码并在解码后审计 NUL；plusminus 验证中心值和半宽。center 模式记录目标单位下的 uncertainty_half。半宽不同的同键测量分别隔离；等值重复组的代表格按来源定位稳定选取，不随行序变化。
- 科研数据可视化新增条形图、箱线图、直方图与相关热图四类内置图种，与原有四类共用行级溯源和独立复核，共八类图。配色在出图时按正常、deuteranopia、protanopia 计算两两最小 RGB 距离与 L* 跨度，低于阈值拒绝导出并写入 marks.json；source_data.csv 仅含源行号和绘图映射列。逐格检查热图来源、样本量、文字及对比度。均值误差线按双侧绘制并核对 SVG 端点。
- 统计分析新增配对秩检验（符号检验按非零差值计分母）、精确符号区间、逐一剔除影响点审计、大基数平移不变处理，两组二分类事件的 Fisher 检验与比例差区间。总体与组间比较分别报告实际选择的多重校正方法。
- 三份 PPT 技能将数字定位到页内引文。交付前核验原件版本并随附计划用图。换图会保护仍在用的旧图，单次失败的编辑回滚并留下原因。
- 多步骤分析可按单键或复合键补充字典字段，保留匹配记录与孤键。verify.py 可重读原表和配置，复算逐行清洗、统计量、SQL、图源和报告，识别旧代码生成的结果。
- 学术 PPT 模板适配核对重叠、字号、主题和尺寸，迁移图表时复核百分比标签、柱间距和重叠率。
- 系列图支持母件内部 use 引用、样式表画笔属性冻结隔离与计划/kit 同目录回退；改字排版改为数字仅绑定单位符号，并接受带空格的本地 url( #id )。
- 十份技能均已通过本地重放、前向工单、契约检查、边界回归与公开样例复测。
- 每个技能目录根部的 `GITHUB_URL.txt` 第一行指向本仓库对应目录，第二行为 `SKILL.md`。

数据清洗的旧版保留在 [research-table-audit](https://github.com/lioanchijian/research-table-audit)。本仓库的改进版单独维护。
