# 局部编辑接口与回退

使用 `python -B scripts/test_edit.py sample-edit` 在新目录执行合成测试，生成修改前后的原生文件、edit.json、diff.json 和审计。这个测试主动跳过渲染；正式 edit 命令会尝试真实导出。最小示意如下，实际输入用 scan 返回的标识与内容，位置按原稿顺序。

```json
{
  "case_id":"example","start":"original.pptx","sha256":"用 scan 输出替换",
  "audience":"小组","changes":["按修订表调整标题"],"count":1,"budget_s":60,
  "pages":[{
    "page":1,"role":"结果","seconds":35,"claim":"一次测量不能外推",
    "sources":[{"file":"excerpt.txt","loc":"第 1 行","supports":"试次数"}],
    "ops":[{"op":"text","id":2,"before":"结论","after":"单次观测","why":"收窄适用范围"}]
  }]
}
```

1. scan 得到原文件 sha256、页、顶层对象 id、占位符 idx、坐标、表值、图片摘要、图表系列和备注。id 仅在本页有效。逐页列出 role、claim、seconds、sources 和 uncertainty，未改页省略 ops。省略 notes 保留原备注；提供非空 notes 会重写该页讲稿并附全部出处，先合并需要保留的原备注、问答与计时提示。改写已有讲稿时同时给 notes_before（当前备注里应出现的一段原文），不在当前备注中则拒绝写入，防止覆盖过期或错页的讲稿。
2. text 要求 before 在当前对象唯一且在同一 run 内出现，局部替换保留 run 格式。数值必须覆盖完整数字，包含正负号、小数、千位分组和指数，如 40.2 不能只匹配 4。跨 run 或换行需用完整原文字段和 reformat=true，重新检查公式、颜色与字号。表格 cell 同理，另给 cell:[行,列]，均从 0 起算，合并格编辑首格。
3. chart 限单图层类别型图，before 原样使用 scan 的 value，after 给 categories 列表与 series 字典。先用原文件摘要锁定类别，替换后核查嵌入数据及坐标单位、精度、误差线与标签缓存。复杂图、组合图需专项处理。picture 的 before 为原图 sha256，after 是新图路径，默认等比居中。原图正好居中贴合占位符且换图后无其他对象占用时，沿用完整槽位，否则使用原图外框。指定 area 为 frame 可锁定原框。已裁切的图需先核准完整内容并显式给 fit 为 contain。caption 与 alt 分别设置对象名和替代说明，省略时回退到新图文件名。换图只移除已无引用的旧关系。图片须内嵌，另行更新可见图注、编号、无障碍说明；图像链接、遮罩及动画需专项核验。
4. 原稿若须增删、改序、跨母版重排，先 scan，按来源建立原页到新页的显式对应，用 deck.py build 在目标模板生成新版本，保留原始内容映射，完整登记迁移或舍弃理由。仅当任务允许重建时这样做。对象锁定的场景保留原稿，针对具体 OOXML 部件手工编写小补丁并复跑 diff 和渲染；不得静默扁平化组、公式、动画、音视频或隐藏页。
5. 版本回退直接回到摘要一致的原文件或上一轮产物。diff 按序号展示文字、位置、表、图表系列、图片摘要、备注和版式路径。重排时另以原页号和主张对齐。主题、母版、版式 XML 规范化后比较；不保证所有样式、链接、分节、动画和嵌入附件都相同。补充前后视觉核对，条件允许再对敏感部件解压并比对。发生意外改动从原版本重做。
6. 整稿不因单条坏操作而丢失。某条操作旧值不符、对象 id 不存在或备注校验失败时，该条写入 audit.json 的 rejected 与对应页 issues，flags 记 Rejected edits，其余有效修改照常保存，status 保持 partial；按 rejected 修正计划后换新目录重跑。audit.json 的 fidelity 记录实际改动的包内部件、被改页与备注页页号、原稿未触及页是否逐字节相同、母版/版式/主题与媒体是否变动，可用它核对零误改；未授权却出现部件变化时先回退。`python -B scripts/test_partial.py` 覆盖拒绝记录、讲稿校验与部件保真断言。

拒绝的操作从修改前快照恢复。fidelity 中的 changed_relationship_pages 另列更新了图片或其他关联的页。逐页检查编辑日志，未通过的操作按实际工单修订后重新执行。
