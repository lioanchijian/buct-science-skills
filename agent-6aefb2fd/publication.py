"""Resolve exportable fonts and build captions from actual plotted marks."""
import json
from pathlib import Path
from PIL import Image
from xml.etree import ElementTree as ET


def choose_font(c,labels):
    from matplotlib import font_manager as fm
    from matplotlib.ft2font import FT2Font
    requested=c.get('font','DejaVu Sans')
    fallbacks=c.get('font_fallbacks',[] if 'font' in c else
                    ['Noto Sans CJK SC','Source Han Sans SC','Arial Unicode MS','SimHei'])
    if not isinstance(fallbacks,list):raise ValueError('font_fallbacks must be an ordered list')
    required=set('0123456789.-−()n=')
    for v in [*labels,*[c.get(k,'') for k in ('title','xlabel','ylabel','count_label','density_label','probability_label')]]:
        required.update(t for t in str(v) if not t.isspace())
    attempts=[]
    for name in dict.fromkeys([requested]+fallbacks):
        try:
            for weight in (['normal','bold'] if c.get('title') else ['normal']):
                p=fm.findfont(fm.FontProperties(family=[name],weight=weight),fallback_to_default=False)
                if Path(p).suffix.lower() in ('.ttc','.otc'):
                    raise ValueError('collection needs an exportable single-face alternative')
                missing=set(map(ord,required))-set(FT2Font(p).get_charmap())
                if missing:raise ValueError('uncovered glyphs '+','.join('U+%04X'%n for n in sorted(missing)[:6]))
            return name
        except (ValueError,OSError,RuntimeError) as exc:
            attempts.append(str(name)+' '+str(exc))
    raise ValueError('Set font_fallbacks to installed single-face fonts approved for export. '+' | '.join(attempts))


def border(path):
    with Image.open(path) as im:
        im=im.convert('RGBA')
        w,h=im.size
        bands=[(0,0,w,2),(0,h-2,w,h),(0,2,2,h-2),(w-2,2,w,h-2)]
        for rect in bands:
            strip=im.crop(rect)
            bg=Image.new('RGB',strip.size,'white')
            bg.paste(strip,mask=strip.getchannel('A'))
            if min(a for a,b in bg.getextrema())<245:
                raise ValueError('Ink on 2px outside border. Enlarge the canvas or adjust padding.')


def axis_label(c):
    if c.get('kind')=='bar' and c.get('stat')=='count':
        name=c.get('count_label','Count')
        if not str(name).strip():raise ValueError('Provide a count axis label')
        return name
    return c.get('ylabel','')


def zh(c,m,profile):
    kind=m['kind']
    series=m['series']
    if kind=='heatmap':
        names=m['variables']
        pairs='，'.join(f"{u} 与 {names[j]} n={m['n_matrix'][i][j]}" for i,u in enumerate(names)
                       for j in range(i+1,len(names)))
        return (f"{m['method'].capitalize()} 相关矩阵，共 {len(names)} 个变量，色标范围为 −1 至 1。"
                f"每个单元格按该变量对的完整记录计算。{pairs}。"
                f"原始记录 {profile['n']} 行，不可用单元格 {len(m['omissions'])} 个。")
    head=axis_label(c)+'。'
    phrases=dict(interval='点为中位数，线段为第一至第三四分位数，采用线性插值。',
                 scatter='每个完整观测绘制一个点。',ecdf='阶梯表示小于或等于给定值的经验累计比例，含并列观测。',
                 line='按组内横坐标递增连接实测值，未平滑。')
    if kind in ('scatter','line'):head+='横轴为'+c['xlabel']+'。'
    if kind in phrases:head+=phrases[kind]
    if kind=='bar':
        head+='柱高表示'+dict(mean='均值',sum='合计',median='中位数',count='纳入记录数')[m['stat']]+'。'
        head+=dict(sd='误差线为均值上下各一个样本标准差。',se='误差线为均值上下各一个标准误。',
                   ci95='误差线为均值的双侧 95% t 区间，需独立观测及适用的正态近似。',none='无误差线。')[m['error']]
    if kind=='line':head+=f"全图有 {sum(len(s['break_before']) for s in series)} 处断线。"
    if kind=='scatter':head+=f"另有 {m['overplot']['hidden_by_exact_overlap']} 个观测与已有坐标重合。"
    if kind=='hist':
        head+=f"共 {len(series[0]['edges'])-1} 个区间，各组共用分箱边界。纵轴为"+('概率密度。' if m['density'] else '频数。')
    if kind=='box':
        head+='箱体从第一四分位数延伸到第三四分位数，中线为中位数。须端位于 1.5 倍四分位距范围内的最远观测值。'
        head+='叠加全部观测点。' if c.get('points',True) else '已关闭逐点叠加。'
    count=sum(s['summary']['n'] for s in series)
    nums='，'.join(f"{s['group']}（n={s['summary']['n']}，"+(
        f"柱高 {s['value']:.6g}" if kind=='bar' else f"中位数 {s['summary']['median']:.6g}")+'）' for s in series)
    for k in ('x','y'):
        if c.get(k+'scale')=='log':head+=k.upper()+' 轴采用以 10 为底的对数刻度。'
    return head+nums+f"。原始 {profile['n']} 行，纳入 {count} 行，排除 {profile['n']-count} 行。"+(
            '筛选依据为'+str(c['rule_ref']).rstrip('。.')+'。' if c.get('rule_ref') else '')


def publish(out,c,profile,marks,english):
    lang=c.get('caption_language','en')
    if lang not in ('zh','en','both'):raise ValueError('caption_language must be zh, en or both')
    border(out/'figure.png')
    if not profile:profile={'n':sum(s['summary']['n'] for s in marks['series'])}
    text=english if lang=='en' else zh(c,marks,profile)
    if lang=='both':text+='\n\n'+english
    (out/'caption.txt').write_text(text+'\n',encoding='utf8')
    marks.update(caption_language=lang,caption_lines=text.splitlines(),requested_font=c.get('font'),edge_checked_px=2)
    from source import save
    save(out/'marks.json',marks)


def validate_publication(out,c,m,profile):
    border(out/'figure.png')
    if m['kind'] in ('line','scatter'):
        axes={k:c.get(k+'scale','linear') for k in ('x','y')}
        if m.get('axes')!=(axes if 'log' in axes.values() else 'linear'):
            raise ValueError('coordinate scale differs from the work order')
    text=(out/'caption.txt').read_text(encoding='utf8')
    lang=c.get('caption_language','en')
    if text.splitlines()!=m.get('caption_lines') or lang!=m.get('caption_language'):
        raise ValueError('caption changed')
    if lang!='en' and text.split('\n\n',1)[0].rstrip()!=zh(c,m,profile):
        raise ValueError('caption statistics or units changed')
    if m['kind']=='bar' and c.get('stat')=='count':
        root=ET.parse(out/'figure.svg').getroot()
        labels=[''.join(n.itertext()) for n in root.iter('{http://www.w3.org/2000/svg}text')]
        if axis_label(c) not in labels:raise ValueError('count axis unit missing')
