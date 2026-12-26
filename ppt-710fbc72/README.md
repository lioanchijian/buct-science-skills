# 按版式迁移并复查科学标记

按 [SKILL.md](SKILL.md) 准备依赖，在本目录运行。示例目标目录需为新路径。

```sh
python3 -B scripts/test_migrate.py sample-migrate
python3 -B scripts/check_science.py
python3 -B scripts/check_units.py
```

第一项演示正常迁移和漏掉对象的差异。第二项回读原生文本、表格、图表数据和指定柱的色值，并故意改色测试。第三项检查单位与比较符。测试不能代替逐页放映复核。

有案例文件时，扫描与迁移都传 `--case /input/case.json`。例如 `output_contract.layouts` 为 `[3,1]`，表示原页 1、2 使用目标版式下标 3、1。也可给对象数组，每项形如 `{"page":1,"layout_index":3}`。若与计划中的版式冲突，先核对模板及页序。

详见[对象和槽位的映射](references/migration.md)。按原页逐一比对上下标、单位、图例、裁框和讲稿。检查图片 `visible_crop` 记录，避免重新露出原稿已裁掉的内容。复杂图层和公式需专门复查。

## 迁移组内对象

扫描清单中 `1.3.4.5` 表示从原第 1 页沿组 3、4 到对象 5。用精确的 `from` 值逐个映射到目标槽位。原始相对坐标不用于推算新位置。重建时核查图注与连线是否仍指向正确对象。整组替代或省略需写明原因，不得再同时指派子项。遗漏成员会出现在 `migration.json`。该路径用于可编辑内容拆分，不能保留组动画、原组合关系或任意连接图。

## 核对旋转图框与文字对比度

`python3 -B scripts/check_print.py` 用 0°、90°、180°、270° 四种 PDF 页面方向，复核同一裁框的颜色、宽高和引文。`rect` 是未旋转页的坐标范围，`display_rect` 是显示范围。单位为 pt，原点在裁切页左上角。

导出 PDF 时，`preview.pages[].legibility` 按文字框记录抽样结果。普通文字以 4.5、大字以 3 作为对比度筛查阈值。`low_contrast` 提供文字、位置、字色和估计底色。`outside` 提示越界。背景不均匀或有透明度时查看 `mixed_background`，到 PNG 对照原图。抽样无法判断所有遮挡、字形和复杂背景。

模板允许改色且确有需要时，可在新建页的 `fields` 指定 `{"number":true,"footer":"实验室","ink":"#595959","ink_reason":"白底页脚经核准使用深灰"}`。仅影响本页指定的页脚字段，保留动态页码。未指定时使用原模板。不得将白底示例直接套到深色背景，需重新导出并核对。


## R20 运行提示

在 Linux 上先确认本机安装了 LibreOffice Impress 和文稿语言对应的字体。PDF 检查优先使用 PyMuPDF 的 pymupdf 模块，旧版可通过 fitz 名称加载。交付前使用实际渲染件查看表头、坐标轴和图上数字，沿用原件单位并保留末尾的零。检查器发现来源冲突时，先查原件，再决定是否有权限修订。

## R19 跨平台实测与用法

从本目录执行 `python3 -B scripts/workflow.py case.json request.json work output`。各阶段可从 work/state.json 定位。完整输入要求及恢复命令见 [SKILL.md](SKILL.md)。一份含趋势线、合并列头和两层表头的合成稿，迁移前 11 个显式居中单元格均会丢失对齐，LibreOffice 最大偏差 162.94 磅。新版按单元格和段落恢复，11 个对齐均保留。PDF 实测最大中心误差为 LibreOffice 0.06 磅、PowerPoint 0.03 磅。

在自制的 PowerPoint 与 LibreOffice 双端导出反例中，旧版未单独识别的错误刻度、被覆盖的文字、不可见文字和缺字占位符均触发了新版复核。只对受支持的线性刻度和可判定的绘制层自动核验。复杂矢量蒙版、图中非原生文字和自动坐标范围仍需人工读图。文件通过检查不代表科学结论成立。
