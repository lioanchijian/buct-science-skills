"""Deterministic rectangular minimum-cost assignment with incompatible or conflicting slots."""
import math,unicodedata

INF=10**15


def minimum(matrix):
    """Primal-dual Hungarian algorithm, one distinct column per row. Visit columns by index."""
    n=len(matrix)
    if not n:return 0,[]
    m=len(matrix[0])
    if n>m or any(len(row)!=m for row in matrix):raise ValueError('rectangular n <= m matrix required')
    u=[0]*(n+1);v=[0]*(m+1)
    parent=[0]*(m+1);way=[0]*(m+1)
    for i in range(1,n+1):
        parent[0]=i
        slack=[INF]*(m+1)
        seen=[False]*(m+1)
        j=0
        while True:
            seen[j]=True
            row=parent[j]
            delta=INF;j1=0
            for k in range(1,m+1):
                if seen[k]:continue
                d=matrix[row-1][k-1]-u[row]-v[k]
                if d<slack[k]:
                    slack[k]=d
                    way[k]=j
                if slack[k]<delta:
                    delta=slack[k];j1=k
            if delta>=INF//2:raise ValueError('no finite assignment')
            for k in range(m+1):
                if seen[k]:
                    u[parent[k]]+=delta
                    v[k]-=delta
                else:slack[k]-=delta
            j=j1
            if not parent[j]:break
        while j:
            k=way[j]
            parent[j]=parent[k]
            j=k
    answer=[None]*n
    for j,i in enumerate(parent[1:]):
        if i:answer[i-1]=j
    return sum(row[k] for row,k in zip(matrix,answer)),answer


def solve(costs,conflicts,limit=2048):
    """Prefer maximum cardinality, then lowest cost. Branch on mutually exclusive slots."""
    n=len(costs)
    if not n:return [],0,1
    m=len(costs[0])
    max_cost=max((v for row in costs for v in row if v is not None),default=0)
    drop=(max_cost+1)*(n+1)
    seen=set();best=None
    pending=[frozenset()]
    while pending:
        excluded=pending.pop()
        if excluded in seen:continue
        seen.add(excluded)
        if len(seen)>limit:raise ValueError('ambiguous overlapping template; manually specify bounds')
        matrix=[[v if j not in excluded and v is not None else INF for j,v in enumerate(row)]
                 +[drop if k==i else INF for k in range(n)] for i,row in enumerate(costs)]
        score,chosen=minimum(matrix)
        if best and score>=best[0]:continue
        used=set(chosen)
        bad=next(((i,j) for i,j in sorted(conflicts) if i in used and j in used),None)
        if not bad:
            best=(score,chosen)
        else:
            # Every feasible solution excludes at least one of these slots.
            pending.extend([excluded|{bad[0]},excluded|{bad[1]}])
    return [k if k<m else None for k in best[1]],best[0],len(seen)


def collision(a,b):
    if not a or not b or None in a or None in b:return False
    x,y,w,h=a
    s,t,u,v=b
    return max(0,min(x+w,s+u)-max(x,s))*max(0,min(y+h,t+v)-max(y,t))>.5


def em(text):
    return sum(1.0 if unicodedata.east_asian_width(c) in ('W','F') else .55 for c in text if not unicodedata.combining(c))


def capacity(lines,w,h):
    # A conservative estimate; the rendered text and actual template still decide.
    usable=max(1,w-14.4)
    for size in range(36,0,-1):
        count=sum(max(1,math.ceil(em(line)*size/usable)) for line in lines)
        if 1.23*size*count+7.2<=h:return size
    return 0


def item(ref,obj,kind,text):
    aspect=float(obj.width or 1)/max(1,obj.height or 1)
    data=dict(ref=ref,shape=obj.shape_id,role=kind,aspect=aspect,lines=text.splitlines())
    if kind=='image':
        w,h=obj.image.size
        x=1-obj.crop_left-obj.crop_right;y=1-obj.crop_top-obj.crop_bottom
        if min(x,y)>0:data['aspect']=w*x/(h*y)
        else:data['unsupported']='empty crop'
    if kind=='table':
        t=obj.table
        widths=[col.width for col in t.columns]
        heights=[row.height for row in t.rows]
        data['cells']=[(cell.text.splitlines() or [''],
                        sum(widths[j:j+cell.span_width])/sum(widths),
                        sum(heights[i:i+cell.span_height])/sum(heights))
                        for i,row in enumerate(t.rows) for j,cell in enumerate(row.cells) if not cell.is_spanned]
    if kind=='chart':
        try:
            cats=obj.chart.plots[0].categories
            data['ticks']=max(1,len(cats))
        except (AttributeError,ValueError,NotImplementedError):data['ticks']=1
    return data


def edge(ob,box,role,width,height,title=None):
    x,y,w,h=box
    kind=ob['role']
    if ob.get('unsupported'):return None,ob['unsupported']
    if min(w,h)<=0 or min(x,y)<-.5 or x+w>width+.5 or y+h>height+.5:return None,'outside canvas'
    inset=0.
    if collision(box,title):
        # Only automatic mapping of a single native chart may use the
        # remaining space below a shallow title overlap. Preserve the slot.
        overlap=title[1]+title[3]-y
        if (kind!='chart' or ob.get('inset_native') is not True or
                title[1]>=y or not 0<overlap<=min(12,.05*h)):
            return None,'overlaps title'
        # The scan stores coordinates to 0.01 pt. Cover rounding at both ends.
        delta=overlap+5.03
        inset=delta/h
        h-=delta
    compatible=dict(text=('BODY','OBJECT','SUBTITLE','VERTICAL_BODY'),chart=('OBJECT','CHART'),
                    image=('OBJECT','PICTURE','BITMAP'),table=('OBJECT','TABLE'))
    if role not in compatible.get(kind,()):return None,'incompatible placeholder'
    fit=abs(math.log(max(.000001,ob['aspect']*h/w)))
    size=None;penalty=0
    if kind=='image':
        if min(w,h,w/ob['aspect'],h*ob['aspect'])<18:return None,'image would be too small'
    elif kind=='text':
        size=capacity(ob['lines'] or [''],h,w) if ob.get('vertical') else capacity(ob['lines'] or [''],w,h)
        if size<max(16,ob.get('min_pt',0)):return None,'text below readable size'
        penalty=max(0,21-size)*4
    elif kind=='table':
        size=min((capacity(lines,w*fw,h*fh) for lines,fw,fh in ob['cells']),default=0)
        if size<max(12,ob.get('min_pt',0)):return None,'table text below readable size'
        penalty=max(0,16-size)*5
    elif kind=='chart':
        if w<max(156,ob['ticks']*18) or h<112:return None,'insufficient space for axes and marks'
        penalty=max(0,190-h)*.18
    cost=(52 if kind=='image' else 16)*fit+penalty+5000/(w*h)
    measure=dict(max_estimated_pt=size,aspect_cost=round(fit,4))
    if inset:
        measure['chart_box']=[0,inset,1,1-inset]
        cost+=2
    return round(1000*cost),measure


def rank(layout,objects,width,height,title=False):
    slots=layout['slots']
    keys=sorted(slots)
    conflicts=[(a,b) for a in range(len(keys)) for b in range(a+1,len(keys))
               if collision(slots[keys[a]],slots[keys[b]])]
    title_box=layout.get('title_box')
    title_bad=bool(title and (not title_box or None in title_box or min(title_box)<-.5 or
                 title_box[2]<=0 or title_box[3]<=0 or title_box[0]+title_box[2]>width+.5 or
                 title_box[1]+title_box[3]>height+.5))
    def position(ob,k):
        if 'fixed' in ob and ob['fixed']!=k:return None,'preassigned slot'
        axis=layout.get('directions',{}).get(k,'horizontal')
        if ob['role']=='text' and (axis not in ('horizontal','vertical') or ob.get('direction') and axis!=ob['direction']):
            return None,'incompatible text direction'
        return edge(dict(ob,vertical=(axis=='vertical')),slots[k],layout['roles'][k],width,height,title_box if title else None)
    pairs=[[position(ob,k) for k in keys] for ob in objects]
    chosen,_,nodes=solve([[term[0] for term in row] for row in pairs],conflicts)
    assign=[];missing=[];sumcost=0
    for i,(ob,j) in enumerate(zip(objects,chosen)):
        if j is None:
            reasons=[info for cost,info in pairs[i] if cost is None]
            missing.append(dict(ref=ob['ref'],role=ob['role'],reasons=sorted(set(reasons)) or ['no free compatible slot']))
            continue
        val,measure=pairs[i][j]
        sumcost+=val
        assign.append(dict(ref=ob['ref'],shape=ob['shape'],slot=keys[j],role=ob['role'],cost=val/1000,**measure))
    if title_bad:missing.append(dict(role='title',reasons=['no usable title slot']))
    if title and not title_bad and (layout.get('title_direction','horizontal') not in ('horizontal','vertical') or
                        layout.get('expected_title_direction') and layout.get('title_direction')!=layout['expected_title_direction']):
        missing.append(dict(role='title',reasons=['incompatible title direction']))
    fit=round(sumcost/1000+25*(len(keys)-len(assign)),3)
    return dict(layout,fit_cost=fit,assignment=assign,unassigned=missing,unassigned_count=len(missing),
                slot_conflicts=[[keys[a],keys[b]] for a,b in conflicts],assignment_nodes=nodes)


def order(option):
    return (option['unassigned_count'],option['fit_cost'],option['layout'])
