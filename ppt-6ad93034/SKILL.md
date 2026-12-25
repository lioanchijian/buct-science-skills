---
name: revise-academic-slides
description: 对已有学术 PPTX 按页和对象执行可回退的精确修订，也可据论文与模板新建演示稿。用于数表纠错、图表替换、换受众、讲稿调整、版本对比和导出检查。
---

# 学术演示稿的可回退编辑

## 按原稿精确修改

先读实际 case.json、任务书、输出契约和素材。核对 case_id、受众、语言、页面与时间限制、允许改动的范围和目标文件名。根据证据生成本案 request.json，禁止用样例替代原始数据。用 edit.py scan 读取原稿。按 [修订计划](references/edit.md) 填 start、sha256 和每个原页的 pages。操作指向原生对象 ID，附修改前值、修改后值和理由。表格用零基行列，图表按原系列与数据点顺序。审核修改页的正文、讲稿、图例与依赖工作簿。相同数字只有在来源可区分、原生对象和受保护像素一致时才能作为独立记录保留。未授权时不改色、不换版。

从技能目录调用，四个位置参数依次为工单、真实计划、独立工作目录和空输出目录。相对素材路径相对于执行目录。技能目录只读时用脚本绝对路径，从工作目录运行。可信本地文件可在 Windows 选择 SLIDE_RENDERER=powerpoint，否则脚本寻找 LibreOffice。

    python -B scripts/workflow.py case.json request.json work output

## 交付前复查

1. 打开 output/result.json、可编辑演示稿和实际导出件，核对工单全部字段、附件及顺序。检查图表坐标、图例、缺测、置信区间、原生对象、合并单元格、讲稿、页码、引文和未授权区域。用最终页图检查遮挡、裁切、字体和对比度。不得因数值相同就推定为同一指标。
2. workflow.py 调用 completion.py 复读来源、重建计划、比对工作簿及渲染结果。检查 work/state.json、对应 run 目录的 events.jsonl、verification.json 或 review 和版本目录的 audit.json。出现 partial 时逐项报告原因和最后可复核的成果，不得手改为 complete。无有效输出时报告中断并保留工作目录。
3. 按平台 64 次请求和 900 秒上限安排，内部目标为 48 次请求和 720 秒。脚本能测量本地耗时，Agent 请求次数需要在会话中另记。必要时用 --budget-s 缩短本次剩余时限，预留复查和交付时间。
4. 仅当工单、计划、输入、脚本、渲染环境和模式未变，且已有可复核检查点时，才可用原工作目录恢复到新输出目录。原先用 --choose 的任务须保留此参数。变更计划或环境请换工作目录。

    python -B scripts/workflow.py case.json request.json work output-rechecked --resume

[分步命令、其他工作模式与失败恢复](references/recovery.md)给出详细字段、源文件扫描与手工核对步骤。只有明确要求的附件可交付，原始资料、缓存和复核中间件留在工作区。
