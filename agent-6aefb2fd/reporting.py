"""Format read-only measurements into an optional narrative. No expressions, paths or external code."""
import math
import re


def unit_review(c, decisions, summary=None):
    spec=c['welch']
    if not isinstance(spec,dict):raise ValueError('welch must be an object')
    order=spec.get('order')
    if not isinstance(order,list) or len(order)!=2 or order[0]==order[1]:
        raise ValueError('Specify two distinct groups in welch.order')
    issues=[]
    # A row identifier cannot override the experimental unit declared by the plan.
    key=c.get('unit_id',spec.get('unit_id',c.get('id')))
    fields=key if isinstance(key,list) else [key]
    if not fields or any(not isinstance(f,str) or not f.strip() or f in (c.get('group'),c.get('x'),c.get('y'))
                         or f not in decisions[0]['raw'] for f in fields) or len(set(fields))!=len(fields):
        raise ValueError('Identify independent observations with welch.unit_id (field or list). Never use the outcome or group.')
    seen={}
    missing=[]
    total=0
    codes=set()
    for scope,plan in (('plan',c),('welch',spec)):
        other=plan.get('unit_id',fields)
        other=other if isinstance(other,list) else [other]
        if len(other)!=len(fields) or any(f not in other for f in fields):
            issues.append(scope+'.unit_id')
        missing_codes=plan.get('missing_ids',[])
        if not isinstance(missing_codes,list) or not all(isinstance(x,str) for x in missing_codes):
            raise ValueError('invalid missing_ids')
        codes.update(x.strip() for x in missing_codes)
        for flag in ('paired','matched','repeated_measures','clustered','repeated','pair','pair_id',
                     'matched_id','cluster_id','cluster','block_id','subject_pair'):
            if flag in plan and plan[flag] is not False and plan[flag] is not None:
                issues.append(scope+'.'+flag)
        if 'independent' in plan and plan['independent'] is not True:
            issues.append(scope+'.independent')
        if 'design' in plan and str(plan['design']).strip().casefold() not in (
                'independent','independent_groups','independent groups','between-subjects','unpaired','独立组','独立样本'):
            issues.append(scope+'.design')
    if summary is not None:
        if not isinstance(spec.get('independent_units'),str) or not spec['independent_units'].strip():
            issues.append('welch.independent_units')
        rows={row['group']:row for row in summary}
        if any(name not in rows or rows[name]['n']<2 for name in order):
            issues.append('welch.order/n')
        elif any(not rows[name]['sd'] or not math.isfinite(rows[name]['sd']) for name in order):
            issues.append('welch.sd')
    for item in decisions:
        if item['action']!='keep' or item['group'] not in order:continue
        total+=1
        ident=tuple('' if item['raw'][f] is None else str(item['raw'][f]).strip() for f in fields)
        if any(not x or x in codes for x in ident):
            missing.append(item['index'])
            continue
        seen.setdefault(ident,[]).append((item['index'],item['group']))
    conflicts=[dict(rows=[i for i,g in hits],cross_group=len({g for i,g in hits})>1)
               for hits in seen.values() if len(hits)>1]
    return dict(fields=fields,rows=total,unique=len(seen),missing=missing,conflicts=conflicts,
                design_issues=issues,passed=not missing and not conflicts and not issues)


def welch(c,summary):
    if 'welch' not in c:return None
    spec=c['welch']
    if not isinstance(spec,dict) or not isinstance(spec.get('independent_units'),str) or not spec['independent_units'].strip():
        raise ValueError('Welch needs a design reference for independent_units')
    names=spec.get('order')
    rows={s['group']:s for s in summary}
    if not isinstance(names,list) or len(names)!=2 or names[0]==names[1] or not all(n in rows for n in names):
        raise ValueError('Specify two different included groups in welch.order')
    a,b=[rows[n] for n in names]
    if min(a['n'],b['n'])<2 or min(a['sd'],b['sd'])<=0:
        raise ValueError('Check group size and variability before Welch inference')
    from scipy.stats import t
    diff=a['mean']-b['mean']
    x,y=(s['sd']**2/s['n'] for s in [a,b])
    se=math.sqrt(x+y)
    df=(x+y)**2/(x*x/(a['n']-1)+y*y/(b['n']-1))
    width=se*float(t.isf(.025,df))
    return dict(order=names,difference=diff,t=diff/se,se=se,df=df,p=float(2*t.sf(abs(diff/se),df)),
                lower=diff-width,upper=diff+width,independent_units=spec['independent_units'])


def bind(template,data,fmt):
    if not isinstance(template,str) or not template.strip():raise ValueError('Supply a nonempty report_template')
    bound={}
    def fetch(match):
        key=match[1].strip()
        value=data
        for k in key.split('.'):
            if isinstance(value,dict) and k and k in value:value=value[k]
            elif isinstance(value,list) and re.fullmatch('[0-9]+',k) and int(k)<len(value):value=value[int(k)]
            else:raise ValueError('Unknown report field '+key)
        if not isinstance(value,(int,float,str,bool)) and value is not None:
            raise ValueError('Select a scalar report field '+key)
        bound[key]=value
        if value is None:return 'NA'
        if isinstance(value,bool):return str(value).lower()
        if key.endswith('.p') and value==0:return '< machine precision'
        return fmt(value) if isinstance(value,(float,int)) else value
    text=re.sub(r'\{\{([^{}\n]+)\}\}',fetch,template)
    if '{{' in text or '}}' in text:raise ValueError('Unresolved report field')
    return text,bound


def report(c,evidence,english,caption,fmt):
    lang=c.get('report_language','en')
    if lang not in ('en','zh'):raise ValueError('report_language must be en or zh')
    cn=lang=='zh'
    rows=evidence['summary']
    review=evidence.get('unit_review')
    blocked=review is not None and not review['passed']
    test=None if blocked else welch(c,rows)
    kind=c.get('kind')
    interval=kind=='bar' and c.get('error')=='ci95'
    if cn:
        flow=evidence['flow']
        src=evidence['input']
        lines=['# '+c.get('title','分组分析'),'',f"来源 {src['source']}，SHA-256 为 {src['sha256']}。",'',
               f"原始 {flow['n_in']} 行，纳入 {flow['n_out']} 行，排除 {flow['n_excluded']} 行。完全相同的重复记录有 {src['exact_repeats']} 行。",
               '筛选依据为'+c.get('rule_ref','本次分析计划')+'。分组计数、均值、极值与样本方差已用 SQLite 核对。']
        issues={'exact duplicate':'完全重复','missing group':'缺少组别',
                'y:missing':'响应缺失','y:invalid':'响应格式无效','y:outside declared bounds':'响应超出范围',
                'x:missing':'自变量缺失','x:invalid':'自变量格式无效','x:outside declared bounds':'自变量超出范围'}
        if flow['overlapping_issues']:
            notes=[f"{issues.get(k,k)} {v} 行" for k,v in flow['overlapping_issues'].items()]
            lines+=['同一行可有多个问题。'+'，'.join(notes)+'。']
        x=evidence['sensitivity']
        lines+=['',f"可解析记录的均值为 {fmt(x['raw_mean'])}，纳入后为 {fmt(x['analysis_mean'])}，变化为 {fmt(x['difference'])}。"]
        if evidence['comparison']:lines+=['已按映射字段逐行核对两份来源，保留重复次数。']
        if evidence['alignment']:
            a=evidence['alignment']
            lines+=[f"字典连接前 {a['left_rows']} 行，连接后 {a['joined_rows']} 行，未匹配 {len(a['unmatched_left'])} 行。"]
        strata=evidence['strata']
        lines+=['','## 各组筛选情况','',
                '| 组别 | 原始行数 | 纳入行数 | 排除行数 | 排除率 |',
                '|---|---:|---:|---:|---:|']
        for g in strata['groups']:
            name=str(g['group']).replace('|',r'\|').replace('\n',' ')
            lines.append(f"| {name} | {g['total']} | {g['kept']} | {len(g['excluded_rows'])} | {100*g['loss_fraction']:.2f}% |")
        lines+=['',f"另有 {len(strata['unknown_group_rows'])} 行缺少组别，未计入各组分母。"]
        if strata['loss_gap_pp'] is not None:
            lines+=[f"最高与最低排除率相差 {fmt(strata['loss_gap_pp'])} 个百分点。"]
        if any(not g['kept'] for g in strata['groups']):
            lines+=['有组别没有可用观测，无法估计该组的响应，以下结果仅覆盖有数据的组别。']
        lines+=['','## '+c['ylabel'],'','标准差的分母为 n−1。NA 表示无法估计。','',
                '| 组别 | n | 均值 | 标准差 | 中位数 | Q1 | Q3 | 最小 | 最大 |',
                '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
        for row in rows:
            name=str(row['group']).replace('|',r'\|').replace('\n',' ')
            lines.append('| '+name+' | '+' | '.join(fmt(row[k]) for k in ('n','mean','sd','median','q1','q3','min','max'))+' |')
        if c.get('x'):
            lines+=['',f"自变量为 {c['xlabel']}。斜率单位为响应单位除以自变量单位。"]
            for row in rows:lines+=[f"- {row['group']} 的相关系数为 {fmt(row['pearson_r'])}，最小二乘斜率为 {fmt(row['ols_slope'])}。"]
            if len(strata['groups'])>1:
                lines+=[f"合并后相关系数为 {fmt(strata['pooled_r'])}。"]
                if strata['reversal']:lines+=['合并相关与组内相关方向相反，须检查组别构成与混杂影响。']
                elif not strata['evaluable']:lines+=['部分组或总体的有效数据少于三对或缺乏变异，无法比较各组与总体的相关方向。']
        if len(rows)>1 and not test:
            a,b=rows[:2]
            lines+=['',f"观察到的均值差（{a['group']} 减 {b['group']}）为 {fmt(a['mean']-b['mean'])}。"]
        lines+=['','![纳入记录](../04_plot/figure.png)','',caption.strip()]
    else:lines=english[:]
    if test:
        evidence['welch']=test
        left,right=test['order']
        p='p='+fmt(test['p']) if test['p'] else 'p < machine precision'
        title='双侧 Welch 检验' if cn else 'Two-sided Welch test'
        lines+=['',f"**{title}** ({left} − {right})", '',
                f"Δ={fmt(test['difference'])}, 95% CI [{fmt(test['lower'])}, {fmt(test['upper'])}], "
                f"t={fmt(test['t'])}, df={fmt(test['df'])}, {p}.",test['independent_units']]
    if interval or test:
        lines+=['','t 区间或检验要求观测独立且均值的正态近似适用。请核对独立单位、极值与样本量。' if cn else
                'The t procedure requires independent observations and an adequate normal approximation. Check units, outliers and sample sizes.']
    lines+=['','组间差异不能单独支持因果推断。检查排除记录带来的选择偏倚。' if cn else
            'Group differences alone do not establish causality. Inspect the exclusion log for selection effects.']
    if review:
        n,k=review['rows'],review['unique']
        lines+=['',f'比较范围内纳入 {n} 行，识别到 {k} 个不同实验单位。编号唯一不保证独立性。' if cn else
                 f'{n} included rows in comparison, {k} distinct units. Unique keys do not establish independence.']
        if blocked:
            affected=sorted(review['missing']+[i for conflict in review['conflicts'] for i in conflict['rows']])
            lines+=['已暂停独立组检验及模板结论。' if cn else 'Independent test and template withheld.']
            if affected:
                lines+=[('请核查缺失或重复的实验单位，原始行 ' if cn else
                         'Check missing or repeated units at source rows ')+str(affected)]
            if review.get('design_issues'):
                lines+=[('请核查实验设计、单位定义、组内样本量或变异，涉及 ' if cn else
                         'Check design, unit identification, sample size or variability in ')+', '.join(review['design_issues'])]
                lines+=['配对、重复或聚类数据须另选适用的方法。' if cn else
                        'Use a design-appropriate method for paired, repeated or clustered observations.']
    if 'report_template' in c and not blocked:
        context=dict(evidence,groups={str(s['group']):s for s in rows})
        if len(rows)>1:context['mean_difference']=test['difference'] if test else rows[0]['mean']-rows[1]['mean']
        narrative,fields=bind(c['report_template'],context,fmt)
        evidence['bound_fields']=fields
        lines[1:1]=['',narrative,'']
    return '\n'.join(lines)+'\n',evidence
