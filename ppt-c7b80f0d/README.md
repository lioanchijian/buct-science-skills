# 从论文图框到可编辑演示稿

按 [SKILL.md](SKILL.md) 准备依赖，在本目录生成合成稿，输出目录需为新路径。真实汇报需另外准备论文和模板，具体字段见[计划说明](references/plan.md)。

```sh
python -B scripts/demo.py sample
python -B scripts/check_lines.py
python -B scripts/check_print.py
```

真实材料先用 `deck.py paper` 定位页和图框，再用 `crop` 截取已核实的内容。文献出处和讲稿按页编排。`build` 生成版本，`stage.py` 负责整理待复核文件，`deliver.py --from` 只提取契约规定的附件。扫描件、复杂公式和图例需对照原页复查。

## 核对旋转图框与文字对比度

`python -B scripts/check_print.py` 用 0°、90°、180°、270° 四种 PDF 页面方向，复核同一裁框的颜色、宽高和引文。`rect` 是未旋转页的坐标范围，`display_rect` 是显示范围。单位为 pt，原点在裁切页左上角。

导出 PDF 时，`preview.pages[].legibility` 按文字框记录抽样结果。普通文字以 4.5、大字以 3 作为对比度筛查阈值。`low_contrast` 提供文字、位置、字色和估计底色。`outside` 提示越界。背景不均匀或有透明度时查看 `mixed_background`，到 PNG 对照原图。抽样无法判断所有遮挡、字形和复杂背景。

模板允许改色且确有需要时，可在新建页的 `fields` 指定 `{"number":true,"footer":"实验室","ink":"#595959","ink_reason":"白底页脚经核准使用深灰"}`。仅影响本页指定的页脚字段，保留动态页码。未指定时使用原模板。不得将白底示例直接套到深色背景，需重新导出并核对。
