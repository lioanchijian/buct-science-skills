"""Build the human-readable audit from the saved numbers, with denominators."""
import json
from pathlib import Path


def fmt(x):
    if x is None:
        return "未定义"
    if isinstance(x,list):
        return "["+"，".join(fmt(t) for t in x)+"]"
    return f"{x:.7g}"


def prob(p):
    if p is None: return "未报告"
    if p==0: return "低于当前数值计算精度"
    return fmt(p)


def contrast(z,level,response='',slope_unit=''):
    order=z.get('order',[])
    direction="，组序为 "+"、".join(map(str,order)) if order else ""
    if z['effect']=='proportion_difference':
        odds=fmt(z['stat']) if z['stat'] is not None else '正无穷（分母为零）'
        lines=[f"- Fisher 双侧精确检验{direction}。样本比值比为 {odds}"]
    else:
        lines=[f"- {z['test']}{direction}。统计量 {fmt(z.get('stat'))}"]
    if z.get('df') is not None: lines[0]+="，自由度 "+fmt(z['df'])
    lines[0]+=f"，双侧或总体检验 p {prob(z.get('p'))}。"
    if z.get('permutation'):
        perm=z['permutation']
        kind='全部索引排列' if perm['method']=='exact' else '随机排列，分子与分母各加一'
        lines.append(f"- 按 |ρ| 计算双侧概率，{kind}。{perm['draws']} 种排列中有 {perm['extreme']} 种至少同样极端。"
                     f"两列并列的额外观测数分别为 {perm['tied_x']} 和 {perm['tied_y']}。"
                     "要求独立性零假设下配对可交换。聚类或连续时间序列须另按设计处理。")
    if "adjusted_p" in z:
        label={'holm':'Holm','bonferroni':'Bonferroni','bh':'Benjamini-Hochberg'}.get(z.get('correction','holm'),z.get('correction','holm'))
        lines.append(f"- 同族 {z['family_size']} 项，{label} 校正 p {prob(z['adjusted_p'])}。")
    effect=z['effect']
    point=z['estimate']
    note=f"- {effect} 为 {fmt(point)}"
    if effect=='adjusted_slope':note+=' '+slope_unit
    elif ('mean_diff' in effect or effect=='HL_shift') and point is not None:note+=' '+response
    if len(order)==2 and ('mean_diff' in effect or effect=='HL_shift'):
        note+=f"，方向为 {order[0]} 减 {order[1]}"
    if effect=='HL_shift' and point is None:
        note+='。超过 500 对时不计算成对差值均值的中位数'
    if effect=='Cliff_delta':
        note+="，按前组高于后组的概率减去前组低于后组的概率解释"
    if z.get('ci') is not None:
        note+=f"，{level} 区间 {fmt(z['ci'])}"
    if z.get('bootstrap'):
        b=z['bootstrap']
        note+=f"，重采样 {b['valid']}/{b['draws']} 次有效，百分位法 {level} 区间 {fmt(b['ci'])}"
    if effect!='proportion_difference': lines.append(note+"。")
    if effect=='proportion_difference':
        lines.append(f"- 前组减后组相差 {fmt(point*100)} 个百分点，Newcombe {level} 区间为 "
                     f"{fmt([x*100 for x in z['ci']])} 个百分点。Fisher 检验以固定边际条件下的比值比为 1 作为零假设。")
        lines.append("- 分组比例按独立样本估计，未作连续性校正。")
    if 'n_pairs' in z:
        lines.append(f"- 有效配对 {z['n_pairs']} 对，差值取 {order[0]} 减 {order[1]}。")
    if 'dz' in z:
        b=z['dz_bootstrap']
        lines.append(f"- Cohen’s dz 为 {fmt(z['dz'])}，按差值均值除以差值样本标准差计算。按配对重采样的 {level} 百分位区间为 {fmt(b['ci'])}，有效 {b['valid']}/{b['draws']} 次。")
    if 'hedges_g' in z:
        b=z['g_bootstrap']
        lines.append(f"- Hedges g 为 {fmt(z['hedges_g'])}，按计划抽样的 {level} 百分位区间为 {fmt(b['ci'])}，有效 {b['valid']}/{b['draws']} 次。")
        exact=b.get('enumerated')
        if exact:
            lines.append(f"- 小样本复核穷举了 {exact['draws']} 种有序重采样组合。可计算效应量的有 {exact['valid']} 种，其加权百分位区间为 {fmt(exact['ci'])}。该区间仍受原样本量限制。")
            if exact['zero_disagreement']:
                lines.append("- 抽样区间和穷举区间是否包含 0 不一致。请报告抽样误差，避免仅凭该区间判断差异，主检验仍按预设计划解读。")
    if effect=='adjusted_slope':
        controls=[q['field']+(' ('+str(q['level'])+' vs '+str(q['reference'])+')' if q['kind']=='indicator'
                              else ' ['+q['unit']+']') for q in z['controls']]
        lines.append("- 调整项为 "+'、'.join(controls)+"。含截距，假定观测独立、斜率相同且关系线性。区间与双侧 p 使用 HC3 稳健标准误和残差自由度的 t 近似。")
        lines.append(f"- 同样 {z['n']} 个完整观测的未调整斜率为 {fmt(z['crude_slope'])}，调整后为 {fmt(point)}，"
                     f"标准误 {fmt(z['se'])}。调整 R² 为 {fmt(z['adjusted_R2'])}，目标变量的方差膨胀因子为 {fmt(z['focal_VIF'])}。")
        if z['sign_reversal']:lines.append("- 调整前后方向相反。需复核组别构成与模型假设，不能将混合样本的方向解释为组内规律。")
        lines.append(f"- 逐例剔除后的斜率范围为 {fmt(z['deleted_slope_range'])}，其中 {z['sign_changes_on_deletion']} 次改变方向。"
                     f"影响最大的是原始第 {z['largest_slope_change_record']} 条。未自动删行。残差和杠杆值见 {z['diagnostics_file']}。")
    if z.get('OLS'):
        o=z['OLS']
        lines.append(f"- 含截距线性拟合。斜率 {fmt(o['slope'])} {slope_unit}，{level} 区间 {fmt(o['slope_ci'])}，"
                     f"截距 {fmt(o['intercept'])}，R² {fmt(o['R2'])}，残差均方根 {fmt(o['residual_rms'])}。")
    if z.get('signed_rank'):
        method=z['signed_rank']
        rule={'exact_signed_ranks':'按实际平均秩计算双侧精确符号翻转概率',
              'exact_equal_ranks':'并列绝对差值等秩，按二项分布计算双侧精确概率',
              'normal_tie_corrected':'按实际平均秩方差作双侧正态近似，未做连续性校正'}[method['method']]
        lines.append(f"- 符号秩检验纳入 {method['nonzero']} 对非零差值，{rule}。需确认各对独立且零假设下差值分布对称。")
        if z.get('estimate') is not None:
            lines.append("- Hodges–Lehmann 位置估计使用全部配对差值，包含零差值。")
    if z.get('sign_test') and z['sign_test'].get('p') is not None:
        st=z['sign_test']
        lines.append(f"- 非零差值符号检验：正 {st['positive']}、负 {st['negative']}，双侧精确 p {prob(st['p'])}，"
                     f"符号比例 {fmt(st['proportion'])} 的精确区间 {fmt(st['exact_ci'])}；"
                     f"另有 {z.get('zeros_dropped',0)} 个零差值未进入秩检验。")
    if z.get('leave_one_out'):
        o=z['leave_one_out']
        if o.get('limitation'):
            lines.append(f"- 逐一剔除后，可计算的 p 值有 {o['p_valid']}/{o['n_dropped']} 个。样本量、变异或计算规模受限，不能据此判定稳健性。")
        if o.get('p_method'): lines.append("- 逐一剔除的 p 值仅用渐近近似诊断，不参与主检验校正。")
        lines.append(f"- 逐一剔除一个观测后，{effect} 范围 {fmt(o['estimate_range'])}，p 值范围 {fmt(o['p_range'])}；"
                     "仅作影响点核查，主要推断仍用全量数据。")
    if z.get("limitation"): lines.append("- "+z['limitation'])
    return lines


def write_report(folder):
    folder=Path(folder)
    r=json.loads((folder/"analysis.json").read_text(encoding="utf8"))
    level=f"{100*(1-r['alpha']):g}%"
    lines=["# "+str(r["case_id"])+" 统计核对稿","",
           f"执行状态为 {r['status']}。原始 {r['n_raw']} 行，排除重复 {r['excluded_duplicates']} 行，"
           f"清洗后 {r['n_clean']} 行。每个分析使用自己的有效分母。","",
           "研究设计依据 "+str(r["plan"]["design"]),"","字段依据 "+str(r["plan"]["evidence"])]
    if r.get('before_cleaning'):
        a=r['before_cleaning']
        lines+=['','## 清洗前检查','',f"缺失 {a['missing']} 格，重复 {a['duplicate']} 行，原尺度离群标记 {a['outlier']} 格，格式或水平不符 {a['mismatch']} 格。",
                "原始列按全表计算四分位距，仅作筛查。各分析另按组核查，不据此删值。"]
    if r.get('comparison'):
        c=r['comparison']
        lines+=["",f"按 {len(c['fields'])} 个映射字段逐行比对并计入重复次数。"
               f"仅主表出现 {c['only_source']['n']} 次，仅对照表出现 {c['only_mirror']['n']} 次。"
               f"未比字段为 {c['unmapped_source']} 和 {c['unmapped_mirror']}。"]
    if r["alerts"]: lines+=["","## 需复核"]+["- "+t for t in r["alerts"]]
    for j in r["jobs"]:
        spec=j["spec"]
        defs=r["plan"]["fields"]
        response=defs.get(spec.get("y"),{}).get("unit","")
        predictor=defs.get(spec.get("x"),{}).get("unit","")
        slope_unit=(response+'/'+('('+predictor+')' if '/' in predictor else predictor)) if response and predictor else ''
        lines+=["",f"## 分析 {j['index']} · {j.get('unit',spec.get('y','待核字段'))}",""]
        if j.get("record_key_check"):
            ck=j['record_key_check']
            lines+=[f"记录键 {', '.join(ck['fields'])} 在纳入的 {ck['distinct']} 行中唯一。尚未单独声明实验单位，须结合设计核对独立性。"]
        if j.get("unit_check"):
            c=j["unit_check"]
            lines+=[f"按 {c['field']} 核对了 {c['n']} 个"+('配对单位。' if c['paired'] else '不同观测单位。')+"编号唯一不能证明独立性。"]
        if "n_used" in j:
            lines+=[f"纳入 {j['n_used']} 行。组别范围外 {len(j['outside'])} 行，缺字段或无效 {len(j['missing'])} 行，未配对 {len(j['unpaired'])} 行。"]
        if 'x_unit' in j:
            lines+=["自变量为 "+j['x_unit']+"。斜率按响应单位除以自变量单位解释。"]
        if j.get('paired_plot'):
            graph='同一编号的两次测量以直线相连' if j['paired_plot']=='connections' else '直方图表示每对的前组减后组'
            lines.append(f"完整配对 {len(j['used'][0])} 对，按编号对齐。{graph}。")
        if j.get('descriptive'):
            lines+=['','|组别|样本量|均值|样本标准差|中位数|第 1 四分位数|第 3 四分位数|','|---|---:|---:|---:|---:|---:|---:|']
            for group,d in zip(j.get('order',[]),j['descriptive']):
                label=str(group).replace('|','\\|').replace('\n',' ')
                lines.append('|'+label+'|'+'|'.join(fmt(d.get(k)) for k in ('n','mean','sd','median','q1','q3'))+'|')
            lines.append('')
        for d in j.get("proportions",[]):
            lines.append(f"- {d['group']} 的事件 {j['event']} 为 {d['events']}/{d['n']}，非事件 {d['non_events']}，"
                         f"结局缺失或无效 {d['missing']}。比例 {fmt(d['rate'])}，Wilson {level} 区间 {fmt(d['ci'])}。")
        if j.get("error"): lines.append("此项推断已暂停。"+j['error'])
        if j.get('unavailable'):
            lines.append("有效值或配对差值缺少变异。保留描述结果，统计量、自由度、p 值和推断区间留空。请核实量表精度、样本量和分组依据。")
        if j.get("result"):
            z=j["result"]
            lines+=contrast(z,level,response,slope_unit)
            if z['test']=='welch t':
                lines.append(f"- 以组均值差为目标，使用两组各自的方差估计标准误 {fmt(z['se'])} {response}。区间使用 Welch–Satterthwaite 自由度。")
            elif z['test']=='pooled t':
                lines.append("- 使用合并方差，要求两组独立且总体方差相同。")
            if z.get('route'):lines.append("- 方法由数据探索性选择，解读时须披露筛选过程。")
            if z.get('pairwise'):
                method=z['pairwise'][0]['correction']
                label={'holm':'Holm','bonferroni':'Bonferroni','bh':'Benjamini-Hochberg'}[method]
                lines+=["",f"组间比较在本次总体检验内单独使用 {label} 校正。"]
                for row in z['pairwise']: lines+=contrast(row,level,response,slope_unit)
            if z.get('adjusted_p') is not None:
                passes=z["adjusted_p"]<r["alpha"]
                conclusion="在声明的假设下，数据与零假设不相容" if passes else "当前数据不足以拒绝零假设，仍可能存在有意义的差异"
                lines+=["",f"以预设 α={fmt(r['alpha'])} 判断，{conclusion}。"]
        if 'sensitivity_without_flags' in j:
            z=j['sensitivity_without_flags']
            lines+=["",f"主结果保留离群标记。去掉标记后各数组长度为 {j['sensitivity_n']}，"
                    f"{z['effect']} 变为 {fmt(z['estimate'])}。该重算只用于检查敏感性。"]
        if 'sensitivity_error' in j: lines+=["敏感性重算受限。"+j["sensitivity_error"]]
        if j.get('sql_check',{}).get('passed'):
            lines+=["已用 SQLite 复算事件与非事件人数。" if 'proportions' in j else "已用 SQLite 复核纳入数、均值与适用的样本方差。"]
        plot=f"plot_{j['index']:02d}.png"
        if (folder/plot).is_file(): lines+=["",f"![分析 {j['index']}]({plot})"]
    lines+=["","## 解读边界","",
            "区间按单项给出。校正后的 p 值只回答声明的假设族问题。独立性、量纲、实际意义和混杂变量需结合设计核查。相关关系不能单独支持因果推断。",
            "逐行定位见 events.csv、clean.csv 与 analysis.json 的 jobs.used。保留完整精度、规则和随机种子供复跑。"]
    (folder/"report.md").write_text("\n".join(lines)+"\n",encoding="utf8")
