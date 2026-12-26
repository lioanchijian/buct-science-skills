# 导出和回读

Python 3.9+，只用标准库、Matplotlib、NumPy、Pillow 和 PyMuPDF（fitz）。命令无须图形桌面，使用 Agg。脚本按可信作图程序设计，加载 Python 文件会执行其中的顶层代码。不同案例请分进程，尤其不要在同一进程并发更改绘图后端。

## 可直接运行的例子

在本目录执行，demo 为尚未创建的目录。示例使用自建柱形、误差棒、半透明带、数学标签、热图和色条，故意开启自动裁边和 Type 3 默认值。

    python -B -X utf8 selftest.py demo
    python -B -X utf8 export_artwork.py demo/0/spec.json example.py verify
    python -B -X utf8 preflight.py demo/0/spec.json verify/sample.pdf

第一行生成七种要求和实际图，每组分别在 demo 下的独立编号目录。第二行只用三个参数即可另行导出。第三行不加载作图代码，独立读取生成文件并把实测报告打印到控制台。

## 输入

技术要求为 UTF-8 JSON。例如

```json
{
  "journal":"Fixture", "file_name":"sample.pdf", "format":"PDF",
  "width_mm":92, "max_height_mm":62, "dpi":300, "color_mode":"RGB",
  "compression":null, "transparency_allowed":false, "fonts":"embed",
  "min_line_width_pt":0.55, "max_file_size_mb":5
}
```

- 格式为 TIFF、PDF、EPS。file_name 只填文件名。宽、高用毫米，线宽为点，文件上限用 1024² 字节为单位。journal 作备注。
- TIFF 的 color_mode 可用 RGB、Grayscale、CMYK，compression 为 LZW 或 null；fonts 与 min_line_width_pt 为 null。空压缩要求默认原始存储，超限时尝试无损 LZW。CMYK 使用 Pillow 的模式转换，不代表特定印刷 ICC 打样。
- PDF、EPS 的 fonts 为 embed 或 outline。颜色和压缩字段不作为矢量要求。dpi 对应嵌入位图的有效分辨率。PDF 允许透明时保留原透明度，EPS 按白底拼合。EPS 文件过大时采用 PostScript Level 3 无损图像过滤器，嵌入文本需解释器支持 Type 42。
- 绘图文件中的 make_figure() 无参数，返回一个 Figure。程序用独立名称加载，只取返回的图。不给主入口传入其他参数。

## 如何处理与量测

1. 作图函数返回后重新设置保存参数，覆盖输入对自动裁边、低 dpi 和字体类型的影响。按原宽高比确定成图高度，必要时受上限约束。使用 Agg 计算标题、图例和标签在内的显示边界，迭代调整字号和内画幅。显式给出固定尺寸的打印窗口，避免 tight 保存改变栏宽。
2. TIFF 使用目标 dpi 直接绘制并按白底输出。只在渲染后转换色彩模式。Pillow 重新解码，按横纵分辨率与像素宽高分别求物理尺寸，读取实际压缩标签和波段。
3. 矢量图在绘制时分别处理路径、标记、集合、文字和图片。零宽边保持不描边。原本半透明的颜色按白底线性混合，不把无填充涂白。文字按要求用嵌入 TrueType 或字形路径。保留线条与字体的矢量表示。位图按略高于指定 dpi 渲染以抵消小数误差；不会恢复低清素材中的缺失细节。
4. PDF 通过 PyMuPDF 重新打开、渲染、检查字体数据与文字抽取，统计实际描边，扫描透明状态与软蒙版。依据图片变换矩阵两轴向量长度计算有效 dpi，取全部图像和方向的最低值。EPS 读取真实 PostScript 数据，检查签名、单页、边界、字体、文字命令、setlinewidth 及图像缩放。该检查只识别本导出器使用的 Matplotlib EPS 指令结构，无法代替完整解释器。出现未识别的位图语法会报错。
5. 每项包含 required、measured 和 pass，all_pass 是所有检查的逻辑与。无图像时不报告虚构的矢量 dpi；无任何描边时线宽为 null，表示无可量测描边。所有尺寸检查按实测值判断，宽度容差 0.5 mm。文件大小从磁盘读取。无法解码或缺少必需输入时命令报错，不输出虚构报告。

## 外层交付

若执行环境另有具体结果约定，先据其实填 draft.json，再运行

    python -B deliver.py /input/case.json draft.json /app/output sample.pdf preflight.json

替换实际相对文件名。仅外层 deliver.py 需要 jsonschema 4.4 或更高版本，缺少时保留草稿。建议先把附件放入独立工作目录，以 --from 选取文件，复制到空的交付目录。程序检查契约、附件引用和交付目录。PDF 使用 PyMuPDF，位图使用 Pillow。EPS 的字体和线宽仍由导出专用预检负责。独立的三参数导出命令保持原样。

## 已知限制

依赖 Matplotlib 渲染接口。特别老或更新的后端可能更改指令形式。内置 Unicode 字体缺少相应字形、过密的绝对定位文字或非标准 Artist 时，导出脚本不能保证视觉无误。请核对缺字警告和实际渲染。超过可实现的文件大小限制会如实报告，未针对特殊印刷设备做外部软件兼容性验证。
