# 系列图操作台

## R27 操作与验证

在 Linux 预检 CairoSVG 和字体。声明连接后，比较有无箭头时的像素，沿变换后的最后一段检查前后宽度、双侧覆盖和朝向。适用范围是已声明的直线与绝对折线及常见实心箭头。复杂符号和极小尺寸需要放大复核。不可为消除警告更改科研关系。

在有输入文件的工作目录中运行，脚本路径按安装位置调整。新建独立输出目录，仅按工单清单交付。

```bash
python3 -B series.py panel.svg
python3 -B series.py plan.json build
```

Python 3.8+。SVG 装配只用标准库。配置 png_width 时需已安装 Inkscape 或 CairoSVG。内嵌位图只支持 PNG/JPEG。脚本按本地可信静态 SVG 设计，请先去除活动内容、外链和外部样式，图标 CSS 展开成属性。不会解释复杂 CSS、自动识别科学阶段、自动生图或推断图稿中任意区域的边界。

在包目录执行以下命令。示例目录必须是尚不存在的新路径。没有渲染器时第一行附加 --svg-only，只验证 SVG。测试图为自建空胶囊和载荷胶囊的横排与竖排图。

    python -B example.py sandbox
    python -B series.py sandbox/src0.svg
    python -B series.py sandbox/plan.json another-build

示例生成完整可改的 plan.json、style.json、原稿和母件。最小 style.json 可写成

```json
{
  "version":"1.0",
  "assets":{"A":{"file":"empty.svg","meaning":"空胶囊"}},
  "mapping":{"before":"A"},
  "styles":{"body":{"font-family":"Arial","font-size":15,"fill":"#18354A"}}
}
```

对应 plan.json 的单槽结构如下，实际使用请填入本例所有图、槽和原文。

```json
{
  "kit":"style.json",
  "figures":[{
    "name":"panel",
    "source":"original.svg",
    "expected":{"s1":"A"},
    "instances":{"s1":{"stage":"before","box":[38,14,64,64]}},
    "roles":{"t1":"body"},
    "labels":["Empty"],
    "png_width":900
  }]
}
```

- source、kit 相对计划，file 相对 kit（也支持只写文件名并在计划目录查找同名素材）。name 不带后缀。expected 必须来自案例，键为原稿 g 的唯一 ID，值为指定母件键。box 是槽位自身坐标系的 x、y、宽、高。每个槽只放图标，不放连线、其他槽或文字。槽可为 `<g>`，也可为不带子节点的闭合图元（path、rect、circle、ellipse、polygon、polyline、line）：后者会在原位转成同 id、同 transform 的 `<g>` 再装配，原几何被母件替换。保留外层 transform。图标不得带 text。roles 是元素 ID 到样式角色的绑定，写入的元素属性与带 `!important` 的内联声明优先于源图样式中带或不带 `!important` 的选择器；祖先元素内联样式的 `!important` 标记不影响可见性检查。不会删除非目标 CSS。labels 是可选的文档顺序全部文字数组，保留 tspan 的实际内容与空白。源图及母件均支持 sha256 预期值。
- 源图 `<style>` 中声明的画笔属性会被冻结为母件元素的带 `!important` 内联声明，模板样式表无法把换入的图标重新染色；母件内的 `<use>`/`<symbol>` 与渐变引用按实例前缀重写。source、kit 找不到时会在另一方目录查找同一相对路径。
- 结果含每图的 SVG、可选 PNG、含母件摘要及相对路径的 kit.json、assets 目录和逐图 audit.json。保留原始素材 ID、来源、允许修改范围等自定义元数据可直接写进 kit。增补计划把 kit 指向上次生成的 kit.json，输出到新目录，确认后再交付。图片中的硬编码颜色和文字不能靠父组继承修改。
## 授权术语与图标颜色

在计划顶层或指定图内设置 `"terms_csv":"terms.csv"`。文件路径相对于计划，使用 UTF-8 和 `old,new` 表头。对有稳定 ID 的 text 合并读取跨 tspan 文本。优先匹配长词，保护已有目标词，单轮完成。例词 `Feed,Feed solution` 会保留 `Feedback` 与已有的 `Feed solution`。拒绝链式词表。只改个别标签时用逐 ID 的 `terms`，不与词表叠用。

查看输出的术语记录、原稿与预览，尤其检查科学上下标和长词的排版。运行 `python -B check_instances.py` 可用 CairoSVG 与 Pillow 核对共享定义的红、蓝、默认填色及局部固定色，并检查跨标签换词、重复运行和冲突拒绝。

## 按契约交付

按实际输出契约写 draft.json，将示例中的附件换为本次清单。

    python -B deliver.py /input/case.json draft.json /app/output panel.svg panel.png kit.json assets/A.svg audit.json --from /app/work/handoff

用 `--from` 时，附件逐个写相对路径，目录与文件名以案例为准。`result.json` 由工具生成，不列入附件参数。工作目录与交付目录必须分开，交付目录应为空或尚未创建。工具检查 `allowed_files` 和 `required_files` 中的文件规则，`*` 仅匹配一层，`**` 可跨层。无关草稿和内部审计留在工作区。省略 `--from` 可在已放好附件的目录原地检查。

## 箭身与箭头的独立核对

有明确 relations 时，核对方向、画布范围和两端到槽位的距离。默认允许各端离对应槽位边界最多该槽短边的 65%，长引线需另给 max_gap。临时移除末端标记，再移除整条连接，分别比较白底合成像素。检查只改变临时副本。审计记录包含 endpoint_gaps、shaft_pixels 和 tip_pixels。像素可见不能证明科学方向完全正确，仍须对照原始关系表。
