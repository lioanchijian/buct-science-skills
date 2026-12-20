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

SVG 只接收 viewBox 与 size 一致、起点为 0 0、目标是根级或未变换普通 g 分组内无变换 text 的静态图（祖先带 transform、mask、clip-path 或 filter 时拒绝，先展平再改）。old 必须与该节点全部文字相等，元素及子样式将按计划重写。处理嵌套变换、CSS 或富文本时先在工作副本按实际视觉位置拆分。无损失时再使用。输出保持独立 tspan，需在目标渲染器复核字距。

labels_check.json 的版本记录含实际文件摘要、每行字形区、绘制基线、字体序号、原文和排版文字，PNG 会回读逐通道检查外部差异，SVG 比对非目标结构和文字。核对记录需按案例格式整理。最后按约定写出 metadata，例如

    python -B deliver.py /input/case.json draft.json /app/output figure.png labels_check.json

命令中的相对文件名应对应所有实际产物。校验器会检查 case_id、常见顶层必填键、固定路径和文件非空。若合同自身为对象型 JSON Schema 且 jsonschema 可用，会继续作模式校验。自由文本约定和图像内容仍需独立检查。
