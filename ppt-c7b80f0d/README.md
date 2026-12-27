# 从论文图框到可编辑演示稿

## R27 操作与验证

在工作区查看 pages.json 的 statement_review 和逐页讲稿。原生表格按行名、列头、合并父表头核对，图表按类别与系列核对。支持常见条件和简单乘法单位换算。未覆盖的领域缩写、公式及间接因果链需要逐页核对原文和 PDF。

在有输入文件的工作目录中运行，脚本路径按安装位置调整。新建独立输出目录，仅按工单清单交付。

```bash
python3 -B scripts/workflow.py case.json request.json work output --budget-s 720
```

## R25 运行与本地验证

论文和模板须来自这份任务。先把每条主张定位到论文页、图号或表格单元格。把时长上限写入 budget_s，并为每页分配 seconds。总时长、模板或受众不符时先查原工单。

    python3 -B scripts/workflow.py case.json request.json work output

Q08 的四个对照含匹配模板、嵌套工单、错误模板摘要和超时。R24 接受了两次冲突，R25 保留两份有效稿、拦住两次冲突。这些结果来自 Ubuntu、Python 3.12、LibreOffice 24.2 的本地合成对照。没有测量线上得分或模型调用次数。

按 [SKILL.md](SKILL.md) 准备依赖，在本目录生成合成稿，输出目录需为新路径。真实汇报需另外准备论文和模板，具体字段见[计划说明](references/plan.md)。

```sh
python3 -B scripts/demo.py sample
python3 -B scripts/check_lines.py
python3 -B scripts/check_print.py
```

真实材料先用 `deck.py paper` 定位页和图框，再用 `crop` 截取已核实的内容。文献出处和讲稿按页编排。`build` 生成版本，`stage.py` 负责整理待复核文件，`deliver.py --from` 只提取契约规定的附件。扫描件、复杂公式和图例需对照原页复查。

## 核对旋转图框与文字对比度

`python3 -B scripts/check_print.py` 用 0°、90°、180°、270° 四种 PDF 页面方向，复核同一裁框的颜色、宽高和引文。`rect` 是未旋转页的坐标范围，`display_rect` 是显示范围。单位为 pt，原点在裁切页左上角。

导出 PDF 时，`preview.pages[].legibility` 按文字框记录抽样结果。普通文字以 4.5、大字以 3 作为对比度筛查阈值。`low_contrast` 提供文字、位置、字色和估计底色。`outside` 提示越界。背景不均匀或有透明度时查看 `mixed_background`，到 PNG 对照原图。抽样无法判断所有遮挡、字形和复杂背景。

模板允许改色且确有需要时，可在新建页的 `fields` 指定 `{"number":true,"footer":"实验室","ink":"#595959","ink_reason":"白底页脚经核准使用深灰"}`。仅影响本页指定的页脚字段，保留动态页码。未指定时使用原模板。不得将白底示例直接套到深色背景，需重新导出并核对。


## R20 运行提示

在 Linux 上先确认本机安装了 LibreOffice Impress 和文稿语言对应的字体。PDF 检查优先使用 PyMuPDF 的 pymupdf 模块，旧版可通过 fitz 名称加载。交付前使用实际渲染件查看表头、坐标轴和图上数字，沿用原件单位并保留末尾的零。检查器发现来源冲突时，先查原件，再决定是否有权限修订。

## R19 跨平台实测与用法

从本目录执行 `python3 -B scripts/workflow.py case.json request.json work output`。各阶段可从 work/state.json 定位。完整输入要求及恢复命令见 [SKILL.md](SKILL.md)。用带 17 磅表头的合成工单在 Ubuntu 24.04 重放。旧版白字蓝底按常规字显示，实测 4.074，触发复核。新版给新建表头段落显式设置加粗，再从 PDF 核实字重与对比度。原生表格和限制说明保留。

在自制的 PowerPoint 与 LibreOffice 双端导出反例中，旧版未单独识别的错误刻度、被覆盖的文字、不可见文字和缺字占位符均触发了新版复核。只对受支持的线性刻度和可判定的绘制层自动核验。复杂矢量蒙版、图中非原生文字和自动坐标范围仍需人工读图。文件通过检查不代表科学结论成立。

## 逐页复核

workflow.py 在每次运行的工作目录保存 story-review.json，不向交付目录添加额外文件。该表记录讲解起止时间、主张、限制、引用和下一页主张，提示重复内容或需排练的长讲稿。读速提示仅按字词粗筛。数字检查识别相邻的明确组名与测量值，正文、讲稿与图表要分别核对。对简称、跨句指代、分时测量、推断强度和反例仍需人工判断。
