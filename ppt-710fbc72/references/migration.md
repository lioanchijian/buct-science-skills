# 从原稿对象映射到目标模板

运行 `python -B scripts/test_migrate.py sample-migrate` 在新目录生成完整合成输入和两个版本，对比正常迁移与故意漏掉对象的结果。测试跳过渲染，正式 apply 会执行真正的导出。以下仅示意字段；以 scan 查得的原稿对象、摘要和真实版式替换。

```json
{
  "case_id":"demo","start":"old.pptx","template":"new.pptx",
  "start_sha256":"从清单复制","target_sha256":"从清单复制",
  "audience":"学术委员会","budget_s":60,"count":1,
  "changes":["重排为双栏，保留单位和标题"],"omit":{"1.9":"旧模板的纯装饰色带"},
  "pages":[{
    "old_pages":[1],"title_from":"1.2","layout":3,
    "claim":"仅陈述单次试验","seconds":45,"role":"结果",
    "fields":{"footer":"实验室组会","number":true},
    "blocks":[{"from":"1.3","slot":1},{"from":"1.5","slot":2,"caption":"图 1a 原图"}],
    "sources":[{"file":"old.pptx","loc":"第 1 页对象 3、5","supports":"原始版面和图号"},
               {"file":"excerpt.txt","loc":"第 1 行","supports":"数据来源"}],
    "notes":"先解释条件，再提示只有一次记录，不能外推。",
    "uncertainty":["重复性未知"]
  }]
}
```

## 迁移决策

- scan 提供每页旧对象清单、旧备注和三个候选布局。候选按内容槽是否充足、数量差和面积排序，不了解语义、页脚冲突及特殊占位符的可用性。必须结合 inspect 给出的版式名、母版和坐标选择。使用 idx 而非对象序号。模板封面、过渡页、结果页、结论页可用不同布局。
- old_pages 是当前页来自哪些原页，1 起算；拆分可复用原页，合并必须列全来源。title_from 和 from 为“原页号.顶层对象 id”。保留原题可省 title；给新 title 时另写 reason。省略 notes 可拼接原备注，若原版没有讲稿就主动补写。无标题槽时给显式 title 并在 blocks 里定位。
- 只写 from 和 slot 复用原对象内容。原生文字继承新槽位样式，会丢失复杂行内格式，需核查上下标、公式、着色与链接。表格按单元格值重建，复核合并单元格、边框、表头层级和脚注。普通图片要加 caption，原图按比例缩放；被裁图、矢量图或组合图须查原材料，不能贸然展开隐藏内容。单层类别型图表仅读取简单柱、条、折线且带轴标题的类别和系列，需比对原表精度、坐标方向、误差和图例。
- 对复杂对象，给 from、替代的原生内容块和 reason；新块须写 reason。允许的独立位置、分栏和原生图表参数见 plan.md。若必须保留复杂功能而无法还原，记录受影响页与原对象，交付可用部分，不将整版截图冒充可编辑页。
- fields 可按页打开 number、footer 及 date（明确日期字符串）。优先从目标布局复制同类型字段，页码如有动态字段则保留，检查编号起点与封面例外。若无相应槽，将在 issues 中报告，先检查母版有无重复，再按任务约束决定是否单独补位。
- 只有确实应舍弃的对象才进入 omit，必须逐项说明。migration.json 留存原计划及使用记录，unmapped_objects 或 unassigned_pages 非空时需回查每项。styles.json 逐页给布局和母版、槽位差值、图片比例误差、局部字体和 RGB 覆盖；changed_parts 记录已有部件改动，added_parts 另列新增项（例如备注主题）。检查主题与版式引用关系，哈希一致不能证明视觉质量。
