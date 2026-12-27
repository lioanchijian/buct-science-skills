# 局部编辑接口与回退

使用 `python3 -B scripts/test_edit.py sample-edit` 在新目录执行合成测试，生成修改前后的原生文件、edit.json、diff.json 和审计。这个测试主动跳过渲染，正式 edit 命令会尝试真实导出。最小示意如下，实际输入用 scan 返回的标识与内容，位置按原稿顺序。

```json
{
  "case_id":"example","start":"original.pptx","sha256":"用 scan 输出替换",
  "audience":"小组","changes":["按修订表调整标题"],"count":1,"budget_s":60,
  "pages":[{
    "page":1,"role":"结果","uncertainty":["单次观测"],"seconds":35,"claim":"一次测量不能外推",
    "sources":[{"file":"excerpt.txt","loc":"line 1","quote":"一次测量不能外推","supports":"试次数"}],
    "ops":[{"op":"text","id":2,"before":"结论","after":"单次观测","why":"收窄适用范围"}]
  }]
}
```

1. scan 得到原文件 sha256、页、含组内对象的 id 与 object_path、占位符 idx、坐标、表值、图片摘要、图表系列和备注。id 仅在本页有效。逐页列出 role、claim、seconds、sources 和 uncertainty，未改页省略 ops。省略 notes 保留原备注，提供非空 notes 会重写该页讲稿并附全部出处，先合并需要保留的原备注、问答与计时提示。改写已有讲稿时同时给 notes_before（当前备注里应出现的一段原文），不在当前备注中则拒绝写入，防止覆盖过期或错页的讲稿。
2. text 的 before 必须唯一。可在同一段内跨 run 等长替换，长度改变时要求相同格式。复杂重排需核对完整原文并明确 reformat=true，再检查公式、颜色与字号。应覆盖整个数值及其符号、千位分组和指数。可在 4.1-7.6 中将上限 7.6 改为 7.9，不能在 54.1 中仅改 4.1。表格 cell 另给 cell:[行,列]，从 0 起算，合并格编辑首格。
3. chart 限单图层类别型图，before 原样使用 scan 的 value，after 给 categories 列表与 series 字典。折线图按系列顺序保留平滑与标记设置。需要调序或增删系列时请先逐项重建映射，带逐点标记的类别改动须另行核验。先用原文件摘要锁定类别，替换后核查嵌入数据及坐标单位、精度、误差线与标签缓存。复杂图、组合图需专项处理。picture 的 before 为原图 sha256，after 是新图路径，默认等比居中。原图正好居中贴合占位符且换图后无其他对象占用时，沿用完整槽位，否则使用原图外框。指定 area 为 frame 可锁定原框。已裁切的图需先核准完整内容并显式给 fit 为 contain。caption 与 alt 分别设置对象名和替代说明，省略时回退到新图文件名。换图只移除已无引用的旧关系。图片须内嵌，另行更新可见图注、编号、无障碍说明，图像链接、遮罩及动画需专项核验。
4. 原稿若须增删页面或跨母版重排，先 scan，按来源建立原页到新页的显式对应，用 deck.py build 在目标模板生成新版本，保留原始内容映射，完整登记迁移或舍弃理由。仅当任务允许重建时这样做。对象锁定的场景保留原稿，针对具体 OOXML 部件手工编写小补丁并复跑 diff 和渲染，不得静默扁平化组、公式、动画、音视频或隐藏页。
5. 版本回退直接回到摘要一致的原文件或上一轮产物。diff 按序号展示文字、位置、表、图表系列、图片摘要、备注和版式路径。重排时另以原页号和主张对齐。主题、母版、版式 XML 规范化后比较，不保证所有样式、链接、分节、动画和嵌入附件都相同。补充前后视觉核对，条件允许再对敏感部件解压并比对。发生意外改动从原版本重做。
6. 整稿不因单条坏操作而丢失。某条操作旧值不符、对象 id 不存在或备注校验失败时，该条写入 audit.json 的 rejected 与对应页 issues，flags 记 Rejected edits，其余有效修改照常保存，status 保持 partial，按 rejected 修正计划后换新目录重跑。audit.json 的 fidelity 记录实际改动的包内部件、被改页与备注页页号、原稿未触及页是否逐字节相同、母版/版式/主题与媒体是否变动，可用它核对零误改，未授权却出现部件变化时先回退。`python3 -B scripts/test_partial.py` 覆盖拒绝记录、讲稿校验与部件保真断言。

拒绝的操作从修改前快照恢复。fidelity 中的 changed_relationship_pages 另列更新了图片或其他关联的页。逐页检查编辑日志，未通过的操作按实际工单修订后重新执行。

## 改变页序

例子 `"page_order":[2,3,1],"reorder_reason":"按审阅要求将结果前移"` 将原第 2 页移到开头。`pages` 与编辑目标始终采用原页号。每页恰好出现一次，禁止借此删除或复制。仅改顺序时为每个原页提供角色、证据与时长，可省略 ops。

先完成局部修改，再单独变更演示稿的页序引用。重排步骤只允许改动 ppt/presentation.xml。重新打开后逐页核对持久 ID、对象、版式和备注。交付清单、计时、逐页差异与拒绝记录按新页号排列，`original_page` 和 `page_order_map` 可追溯到原页。若有分节或自定义放映，先单独处理。人工核对正文写死的页码、目录、动画与跳转。

## 单点修订

原稿本身在 case.json 或配套工单中用 starting_deck、source_pptx 或摘要绑定时，可在请求顶层设 `"bind_original": true`，保留 start、case_id、audience、budget_s、changes、pages。已有 sha256 仍要提供，程序会核验两者。未绑定原件时先 scan，填入 sha256。每页都列出 page、role、claim、seconds、sources、uncertainty 和 ops。未改页用空数组。下例只是单条 ops 的格式。

```json
{"op":"point","id":3,"series":"质量","category":"样品乙","before":8.2,"after":8.5,"why":"按复核过的称量记录更正"}
```

before 和 after 是工作簿原始数值。百分数按原表底数填写，不从渲染后的舍入值猜底数。相同类别出现两次、源格与缓存不符、共享单元格含义不清或工作簿有公式时停下复核。整系列仅改数字且类别、系列、格式未变时也走原位更新。改类别或格式时走完整 chart 流程，须另核工作簿样式和附属数据。对复杂来源切勿直接覆盖原工作簿。

工单的 protected_pages 与 editable_pages 按原页号检查。allowed_edits 限定可改范围，required_edits 列明必改操作。规则要写 page、op 和对象 id，备注只需 page、op。可再限定 cell、series、category、before 或 after。规则和请求中使用相同操作名，每一项必改规则对应一条独立操作。不能把允许修改的范围当成必须改动的内容。未逐页审阅的 sparse 计划继续走完整接口。

## 表头底色

先在原工单的 allowed_edits 或 required_edits 中查找 cell_fill。规则必须同时写明原页 page、对象 id、零基行列 cell、原文字 before、目标底色 after。请求中的对应操作还须提供修改原因。禁止向工单自行添加权限。下面是原第 1 页某张表的单条 ops 示例。

~~~json
{"op":"cell_fill","id":3,"cell":[0,1],"before":"质量（mg）","after":"#173653","why":"按工单指定的深蓝底色恢复白色表头的对比度"}
~~~

合并单元格使用左上角起点，不能逐格覆盖被合并的位置。原文字不一致时，重新核对表格版本。导出后核对其他单元格、文字、边框与备注，颜色变化不意味着数据也获准修改。
