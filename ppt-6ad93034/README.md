# 修订指定页，保留未改内容

按 [SKILL.md](SKILL.md) 准备依赖，在本目录运行。示例目标目录需为新路径。

```sh
python -B scripts/test_edit.py sample-edit
python -B scripts/check_spans.py
python -B scripts/check_units.py
```

`sample-edit` 可对比修改前后的 PPTX、计划与差异。合成测试覆盖区间端点、负值、跨格式片段、嵌套组与新增讲稿，检查第二页 XML 是否逐字节保留。另检查 `p<0.05` 与 `p=0.05` 的区别和单位不一致的提示。

实际工单先用 `edit.py scan` 查看对象与原文。只修改第 3 页时，设 `"sparse":true`，在 `pages` 中填原页号 3 与该页完整工单。组内对象按 `object_path` 定位后填写本页唯一的 `id`。详见[计划字段和回退方法](references/edit.md)。

先看 `audit.json` 中被拒操作和部件变化，再检查讲稿、旧值和单位。首次添加备注可能新增备注专用主题。未审阅的页面不计作零秒。示例测试跳过正式放映，交付前需导出整稿并复核。

## 整稿换序

用 `page_order` 指定原页号的完整排列，保留 `reorder_reason`。见[重排与回退](references/edit.md)。`check_spans.py` 测试了调序前的原页编辑、原生页码定位、讲稿、内部跳转、稀疏计时、逐页差异和从交付计划重跑。

## 核对旋转图框与文字对比度

`python -B scripts/check_print.py` 用 0°、90°、180°、270° 四种 PDF 页面方向，复核同一裁框的颜色、宽高和引文。`rect` 是未旋转页的坐标范围，`display_rect` 是显示范围。单位为 pt，原点在裁切页左上角。

导出 PDF 时，`preview.pages[].legibility` 按文字框记录抽样结果。普通文字以 4.5、大字以 3 作为对比度筛查阈值。`low_contrast` 提供文字、位置、字色和估计底色。`outside` 提示越界。背景不均匀或有透明度时查看 `mixed_background`，到 PNG 对照原图。抽样无法判断所有遮挡、字形和复杂背景。

模板允许改色且确有需要时，可在新建页的 `fields` 指定 `{"number":true,"footer":"实验室","ink":"#595959","ink_reason":"白底页脚经核准使用深灰"}`。仅影响本页指定的页脚字段，保留动态页码。未指定时使用原模板。不得将白底示例直接套到深色背景，需重新导出并核对。
