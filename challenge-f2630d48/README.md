# 本地复现

Python 3.8+、Pillow 9+ 和可用的 TrueType/OpenType 字体。推荐 fontTools 读取 cmap，缺少时用缺字掩模对比，后者不能替代视觉确认。TTC 默认取第一个字面。输入是可信本地文件。示例自建图，无需网络。

    python -B example.py work-demo /path/to/CJK-font.ttf /path/to/fallback.ttf
    python -B locate.py work-demo/before.png grid.png 50
    python -B labels.py work-demo/plan.json rerun

字体参数至少一个，第二个可省。运行后 work-demo/png 和 work-demo/svg 各有两个版本和一份检查记录，plan.json 是最后的 SVG 计划。重跑请换未创建的输出目录。

## 自己的 plan.json

```json
{
  "source":"source.png",
  "size":[680,240],
  "fonts":["font.ttf","fallback.ttf"],
  "px":26,"min_px":20,"padding":4,
  "group_px":{"title":30},
  "fill":"#173447","background":"#ffffff",
  "protect":[[322,20,20,180]],
  "versions":{"figure":["zh","en"]},
  "labels":[
    {"id":"s1","old":"Tme","text":{"zh":"时间","en":"Time"},
     "erase":[84,41,98,38],"box":[40,25,225,100],"group":"title","align":"middle"},
    {"id":"s2","old":"omit","delete":true,"erase":[405,50,110,42],"box":[405,50,110,42]}
  ]
}
```

路径相对计划文件。size 是宽、高，矩形均为左上角 x、y、宽、高，右下边界不含在内。erase 只圈住需去除的旧文字，box 包含排版留白；protect 禁止旧字擦除框与新字测量框进入。需要更细的保护时分开擦除小框，在外部预制背景并差分复查。每项可覆盖 fill、background。可给出同尺寸 clean 背景图和单通道 mask，白色为替换区，黑色为保留区，掩膜不可超出所有 erase 的并集。复杂背景先查 clean 内容；未给出 mask 时整块擦除。输出 PNG 为 RGBA，若案例限定 RGB，请先确认原图及结果均完全不透明再无损转换并复检。

versions 的键是目标文件主名，值是依次排的语言键。仅英文填 ["en"]，两图分别使用两个键，单图双语用一个键带两个元素。可在确认的语义边界手工加换行符。数字只与紧邻的单位符号（mg、mL/min、°C、% 等）保持同排，不与后接普通英文词强行粘连；英文单词不在词内断开，遇超长词换框。style 与属性中的本地 `url( #id )`（含空格或引号）按本地引用接受，外部地址仍拒绝。align 可为 start、middle、end。group 共享一个字号，严格固定可让 px 等于 min_px。字体按清单顺序逐字选取，首选字库应覆盖整个目标语种。复杂连字、旋转文字、公式排版与纵书需专门处理。

SVG 计划中的 size、box、erase 与保护区使用最终画布像素。静态 SVG 可以有非零 viewBox 原点和嵌套的平移、缩放等仿射变换。无 viewBox 时需明确像素宽高。用 ID 选定 text，并使 old 等于完整原文。保留父组结构，按逆矩阵放置新文本，记录 original_to_canvas。旋转、倾斜或镜像的原文仅在该标签明确允许 `"horizontal":true` 时重排为水平。CSS 变换、裁剪、滤镜、复杂遮罩或需保持逐字富文本样式时，先在副本上按原图核实可用的编辑方法。

PNG 同时提供已核准的 clean 和 mask 后，可用 `"feather_px":2` 在蒙版内部软化边界，整数范围 0 至 4，默认 0。检查边缘残字和细线。计划添加 `"review_crops":true` 时，按版本生成 review-文件主名/001.png 等三倍裁片，依次为原图、新图与差异。SVG 裁片需要 CairoSVG，缺少时须用实际渲染器复核。差异检查只能辅助定位，无法判定译文或科学含义。

labels_check.json 的版本记录含实际文件摘要、每行字形区、绘制基线、字体序号、原文和排版文字，PNG 会回读逐通道检查外部差异，SVG 比对非目标结构和文字。核对记录需按案例格式整理。最后按约定写出 metadata，例如

    python -B deliver.py /input/case.json draft.json /app/output figure.png labels_check.json

命令中的相对文件名应对应所有实际产物。外层校验需要 jsonschema 4.4 或更高版本，缺少时保留草稿。程序核对契约、文件引用和额外交付文件。位图使用 Pillow，PDF 使用 PyMuPDF，演示文稿使用 python-pptx。自由文本约定和图像内容仍需独立检查。

## 按清单交付

将最终附件按相对路径整理到工作目录 handoff，输出目录应为空。把保留 case_id 和工单全部必需字段的 JSON 草稿放在 handoff 外。把以下示例文件名替换为工单要求的完整清单。

    python -B deliver.py /input/case.json /app/work/final.json /app/output --from /app/work/handoff FILE1 FILE2

程序先在临时目录核对草稿、文件和工单中的约束，再按清单复制并写出 result.json。工作区内其余文件不会随同复制。交付后按最终相对路径重新打开报告和引用的图。
