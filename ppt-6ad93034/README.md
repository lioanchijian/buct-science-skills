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
