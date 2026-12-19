"""Forward journal evaluation. Pure read-only functions, no synthetic forecasts saved."""
import math
from collections import Counter, defaultdict
from datetime import datetime
from statistics import mean
from live_football import MOSCOW
from forecast_report_selection import select
from forecast_notifications import confirmed
from forecast_service import JOURNAL
from soccer365_football import live_identity

EDGES=(1/3,.4,.45,.5,.55,.6,.65,.7,.75,.8,.9,1.0)


def interval(k,n):
    if not n:
        return None
    p=k/n
    z=1.96
    d=1+z*z/n
    r=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))
    return [(p+z*z/(2*n)+sign*r)/d for sign in (-1,1)]


def metrics(rows):
    matrix=[[0]*3 for _ in range(3)]
    bins=[[] for _ in EDGES[1:]]
    brier=loss=rps=0
    for p,y in rows:
        i=max(range(3),key=p.__getitem__)
        matrix[y][i]+=1
        brier+=sum((v-(j==y))**2 for j,v in enumerate(p))
        rps+=((p[0]-(y==0))**2+(p[2]-(y==2))**2)/2
        loss-=math.log(max(p[y],1e-15))
        bins[next((j for j,b in enumerate(EDGES[1:]) if p[i]<b),-1)].append((p[i],i==y))
    n=len(rows)
    hits=sum(matrix[i][i] for i in range(3))
    def ratio(a,b):
        return a/b if b else None
    recall=[ratio(matrix[i][i],sum(matrix[i])) for i in range(3)]
    result=dict(n=n,hits=hits,accuracy=ratio(hits,n),ci=interval(hits,n),matrix=matrix,
        recall=recall,precision=[ratio(matrix[i][i],sum(x[i] for x in matrix)) for i in range(3)],
        balanced=mean(recall) if None not in recall else None,
        brier=ratio(brier,n),loss=ratio(loss,n),rps=ratio(rps,n),bins=[])
    for lo,hi,b in zip(EDGES,EDGES[1:],bins):
        size=len(b)
        wins=sum(int(t[1]) for t in b)
        avg=mean(x[0] for x in b) if b else None
        result['bins'].append(dict(lo=lo,hi=hi,n=size,mean=avg,actual=ratio(wins,size),
            gap=avg-wins/size if size else None,ci=interval(wins,size)))
    return result


def poisson(h,a):
    weights=[0.0]*3
    for i in range(24):
        for j in range(24):
            weights[0 if i>j else 1 if i==j else 2]+=h**i*a**j/math.factorial(i)/math.factorial(j)
    return [x/sum(weights) for x in weights]


def baselines(r,history):
    # Expanding window, only scores checked before this prediction was made.
    rows=[(m,x) for m,x in history if m['competition']==r['competition'] and
          m['kickoff']<x['checked']<r['created']]
    counts=[1,1,1]
    rating=defaultdict(float)
    goals=[3,3]
    for m,x in rows:
        y=x['actual']
        counts[y]+=1
        a,b=[live_identity(m[k]) for k in ('home','away')]
        delta=20*((1-y/2)-1/(1+10**((rating[b]-rating[a])/400)))
        rating[a]+=delta
        rating[b]-=delta
        for i,v in enumerate(x['score_90']):
            goals[i]+=v
    h,a=[live_identity(r[k]) for k in ('home','away')]
    p=1/(1+10**((rating[a]-rating[h])/400))
    draw=counts[1]/sum(counts)
    return dict(home=[1,0,0],mode=[int(i==counts.index(max(counts))) for i in range(3)],
        frequency=[v/sum(counts) for v in counts],elo=[p*(1-draw),draw,(1-p)*(1-draw)],
        poisson=poisson(*(v/(len(rows)+2) for v in goals))),len(rows)


def report(now,journal=JOURNAL):
    history=[]
    skipped=Counter()
    records=select(journal)
    for r in records:
        if r['method']!='v8_ensemble':
            continue
        p=r['probabilities']
        if r.get('model_version')!='V8' or r.get('engine_version')!='V3':
            skipped['version']+=1
        elif not (0<r['created']<r['kickoff'] and len(p)==3 and all(0<=v<=1 for v in p)
                  and abs(sum(p)-1)<1e-6 and r['training_before']<=datetime.fromtimestamp(r['kickoff'],MOSCOW).date().isoformat()):
            skipped['invalid']+=1
        else:
            x=confirmed(journal,r)
            if not x or x['checked']>now:
                skipped['pending']+=1
            elif x['checked']<=r['kickoff']:
                skipped['timing']+=1
            else:
                history.append((r,x))
    grouped=defaultdict(list)
    today=datetime.fromtimestamp(now,MOSCOW)
    season=datetime(today.year-int(today.month<7),7,1,tzinfo=MOSCOW).timestamp()
    for r,x in history:
        base,k=baselines(r,history)
        for period in ('all','season',90,30,14,7):
            if r['kickoff']<(0 if period=='all' else season if period=='season' else now-period*86400):
                continue
            for league in ('Все',r['competition']):
                grouped[str(period),league].append((r,x,base,k))
    out=defaultdict(dict)
    for (period,league),rows in grouped.items():
        scores=metrics([(r['probabilities'],x['actual']) for r,x,_,_ in rows])
        scores['cold']=sum(k==0 for _,_,_,k in rows)
        scores['exact']=sum(r['score']==x['score_90'] for r,x,_,_ in rows)
        scores['mae']=mean(abs(sum(r['score'])-sum(x['score_90'])) for r,x,_,_ in rows)
        scores['expected_home']=mean(r['probabilities'][0] for r,_,_,_ in rows)
        scores['outsiders']=sum(r['probabilities'][x['actual']]==min(r['probabilities']) for r,x,_,_ in rows)
        scores['baselines']={}
        for name in rows[0][2]:
            m=metrics([(base[name],x['actual']) for _,x,base,_ in rows])
            scores['baselines'][name]={key:m[key] for key in ('accuracy','hits','ci','brier','loss','rps')}
        out[period][league]=scores
    return dict(checked=now,periods=out,excluded=skipped,records=len(records),
                observations=len(list((journal/'observations').glob('*.json'))))
