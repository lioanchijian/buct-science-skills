# 修订指定页，保留未改内容

## R27 操作与验证

只改讲稿也需要检查旧值。跨页比较常用质量、时间、长度、体积和压力单位及简单比值。不自动代替独立来源核对，不全局替换。工作区报告标出新旧位置，含有歧义时交由人工决定。仅按工单授权处理原稿已有的低对比文字。

在有输入文件的工作目录中运行，脚本路径按安装位置调整。新建独立输出目录，仅按工单清单交付。

```bash
python3 -B scripts/workflow.py case.json request.json work output --budget-s 720
```

## R25 运行与本地验证

只改一个图表值时优先用 [point 操作](references/edit.md#单点修订)，给出原页、图表 id、系列名、类别、数值前后值与 why。核对原生工作簿和图表，保护未授权页与备注。确认工单已经指定原件时，完整列出各页并设置 `bind_original` 为 true，可由主流程核验摘要。不要删掉已经确认的摘要。

    python3 -B scripts/workflow.py case.json request.json work output

十个编辑范围对照中，R24 判对 2 个，R25 判对 10 个。另有四份原生工作簿对照。R24 都改变了目标格之外的内容。R25 在普通表、有批注和隐藏表、共享图表三例中只改指定数据与图表缓存，含公式的一例保留原值并提示复核。这些结果来自 Ubuntu、Python 3.12、LibreOffice 24.2 的本地合成对照。没有测量线上得分或模型调用次数。

按 [SKILL.md](SKILL.md) 准备依赖，在本目录运行。示例目标目录需为新路径。

```sh
python3 -B scripts/test_edit.py sample-edit
python3 -B scripts/check_spans.py
python3 -B scripts/check_units.py
```

`sample-edit` 可对比修改前后的 PPTX、计划与差异。合成测试覆盖区间端点、负值、跨格式片段、嵌套组与新增讲稿，检查第二页 XML 是否逐字节保留。另检查 `p<0.05` 与 `p=0.05` 的区别和单位不一致的提示。

实际工单先用 `edit.py scan` 查看对象与原文。只修改第 3 页时，设 `"sparse":true`，在 `pages` 中填原页号 3 与该页完整工单。组内对象按 `object_path` 定位后填写本页唯一的 `id`。详见[计划字段和回退方法](references/edit.md)。

先看 `audit.json` 中被拒操作和部件变化，再检查讲稿、旧值和单位。首次添加备注可能新增备注专用主题。未审阅的页面不计作零秒。示例测试跳过正式放映，交付前需导出整稿并复核。

## 整稿换序

用 `page_order` 指定原页号的完整排列，保留 `reorder_reason`。见[重排与回退](references/edit.md)。`check_spans.py` 测试了调序前的原页编辑、原生页码定位、讲稿、内部跳转、稀疏计时、逐页差异和从交付计划重跑。

## 核对旋转图框与文字对比度

`python3 -B scripts/check_print.py` 用 0°、90°、180°、270° 四种 PDF 页面方向，复核同一裁框的颜色、宽高和引文。`rect` 是未旋转页的坐标范围，`display_rect` 是显示范围。单位为 pt，原点在裁切页左上角。

导出 PDF 时，`preview.pages[].legibility` 按文字框记录抽样结果。普通文字以 4.5、大字以 3 作为对比度筛查阈值。`low_contrast` 提供文字、位置、字色和估计底色。`outside` 提示越界。背景不均匀或有透明度时查看 `mixed_background`，到 PNG 对照原图。抽样无法判断所有遮挡、字形和复杂背景。

模板允许改色且确有需要时，可在新建页的 `fields` 指定 `{"number":true,"footer":"实验室","ink":"#595959","ink_reason":"白底页脚经核准使用深灰"}`。仅影响本页指定的页脚字段，保留动态页码。未指定时使用原模板。不得将白底示例直接套到深色背景，需重新导出并核对。


## R20 运行提示

在 Linux 上先确认本机安装了 LibreOffice Impress 和文稿语言对应的字体。PDF 检查优先使用 PyMuPDF 的 pymupdf 模块，旧版可通过 fitz 名称加载。交付前使用实际渲染件查看表头、坐标轴和图上数字，沿用原件单位并保留末尾的零。检查器发现来源冲突时，先查原件，再决定是否有权限修订。

## R19 跨平台实测与用法

从本目录执行 `python3 -B scripts/workflow.py case.json request.json work output`。各阶段可从 work/state.json 定位。完整输入要求及恢复命令见 [SKILL.md](SKILL.md)。在没有 openpyxl 的 Ubuntu 24.04 中，旧版无法核查共享工作簿。新版在一份合成双页稿中独立更新指定页，另一页原值、工作簿和像素均保留。对原稿已存在的低对比度表头，工单只允许改数值时仍标为 partial。

在自制的 PowerPoint 与 LibreOffice 双端导出反例中，旧版未单独识别的错误刻度、被覆盖的文字、不可见文字和缺字占位符均触发了新版复核。只对受支持的线性刻度和可判定的绘制层自动核验。复杂矢量蒙版、图中非原生文字和自动坐标范围仍需人工读图。文件通过检查不代表科学结论成立。

## 版本复核

成功生成修订稿后，workflow.py 在本次工作目录写入 revision-review.json。它汇总改动页、拒绝项、保留的独立观测、旧值、组别矛盾和对比度。只在发现低对比且时间足够时，按原件摘要检查原稿，并用同一渲染程序对照。also_in_original 指原稿同页同位置的文字和颜色等一致。new_or_changed 需要查阅原图，不能直接归为编辑错误。uncompared 或 unavailable 都不能作为通过依据。所有结论仍须经过原生对象和导出件复核。
