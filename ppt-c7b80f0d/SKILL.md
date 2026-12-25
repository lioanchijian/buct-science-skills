---
name: paper-to-evidence-talk
description: 将论文、研究资料和指定 PPTX 模板转换为可讲解的原生学术幻灯片，逐页绑定主张、图表和原始出处，生成讲稿并核验导出件。适用于论文汇报与组会。
---

# 从可证实的结论倒排报告

## 按论文和模板新建

先读实际 case.json、任务书、输出契约和素材。核对 case_id、受众、语言、页面与时间限制、允许改动的范围和目标文件名。根据证据生成本案 request.json，禁止用样例替代原始数据。用 deck.py 的 paper 和 inspect 读取论文、模板。用原文页码、真实短引文和图框定位证据，逐页写标题、讲稿、秒数、模板版式与槽位。按 [生成计划](references/plan.md) 填 template、pages 和 blocks。保留图的坐标轴、比例和单位，数据不足时不补画结果。

从技能目录调用，四个位置参数依次为工单、真实计划、独立工作目录和空输出目录。相对素材路径相对于执行目录。技能目录只读时用脚本绝对路径，从工作目录运行。可信本地文件可在 Windows 选择 SLIDE_RENDERER=powerpoint，否则脚本寻找 LibreOffice。

    python -B scripts/workflow.py case.json request.json work output

## 交付前复查

1. 打开 output/result.json、可编辑演示稿和实际导出件，核对工单全部字段、附件及顺序。检查图表坐标、图例、缺测、置信区间、原生对象、合并单元格、讲稿、页码、引文和未授权区域。用最终页图检查遮挡、裁切、字体和对比度。不得因数值相同就推定为同一指标。
2. workflow.py 调用 completion.py 复读来源、重建计划、比对工作簿及渲染结果。检查 work/state.json、对应 run 目录的 events.jsonl、verification.json 或 review 和版本目录的 audit.json。出现 partial 时逐项报告原因和最后可复核的成果，不得手改为 complete。无有效输出时报告中断并保留工作目录。
3. 按平台 64 次请求和 900 秒上限安排，内部目标为 48 次请求和 720 秒。脚本能测量本地耗时，Agent 请求次数需要在会话中另记。必要时用 --budget-s 缩短本次剩余时限，预留复查和交付时间。
4. 仅当工单、计划、输入、脚本、渲染环境和模式未变，且已有可复核检查点时，才可用原工作目录恢复到新输出目录。原先用 --choose 的任务须保留此参数。变更计划或环境请换工作目录。

    python -B scripts/workflow.py case.json request.json work output-rechecked --resume

[分步命令、其他工作模式与失败恢复](references/recovery.md)给出详细字段、源文件扫描与手工核对步骤。只有明确要求的附件可交付，原始资料、缓存和复核中间件留在工作区。
