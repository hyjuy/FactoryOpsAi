"""B02: align BOSCH process-sensor time with OES time per wafer using F/C2 emission-line transitions.

Shift is fitted on the first 2/3 of internal SF6 cycles and checked on the last 1/3.
"""
from pathlib import Path
import argparse
import csv
import h5py
import numpy as np
from scipy.ndimage import gaussian_filter1d, uniform_filter1d
from scipy.signal import find_peaks

raw=Path('analysis/output/raw/bosch-etch')
out=Path('analysis/output/b02')

def read(day,number):
    stem='Day_'+day.replace('-','_')
    name=f'Wafer_{number:02}'
    with h5py.File(raw/'Process_data.nc') as p, h5py.File(raw/'Dictionary_process.nc') as d:
        g=p[stem+'_'+name]
        f=[n.decode().split('_')[-1] for n in g['feature'][:]]
        v=d['data'][:][g['data'][:]]
        t=g['times'][:]
        t-=t[0]
        rf=v[:,f.index('SourceRFLoadPower')]
        gas=v[:,f.index('Gas5Flow')]
    with h5py.File(raw/(stem+'.nc')) as f, h5py.File(raw/'Dictionary_OES.nc') as d:
        g=f[name]
        s=g['times'][:]
        s-=s[0]
        wave=g['wavelengths'][:]
        data=g['data']
        dictionary=d['data'][:]
        base=np.flatnonzero((wave>=190)&(wave<=240))
        choices=[np.flatnonzero((wave>=target-2.3)&(wave<=target+.5)) for target in (685.60,703.75,516.52)]
        channels=np.unique(np.concatenate([base,*choices]))
        chunks=[]
        band=[]
        band_index=np.flatnonzero((wave>=450)&(wave<650))
        for i in range(0,len(s),512):
            decoded=dictionary[data[i:i+512]]
            chunks.append(decoded[:,channels])
            band.append(decoded[:,band_index[0]:band_index[-1]+1].mean(axis=1,dtype=float))
        spectra=np.concatenate(chunks)
        band=np.concatenate(band)
        background=np.median(spectra[:,np.searchsorted(channels,base)],axis=1)
        traces=[]
        selected=[]
        for options in choices:
            candidate=spectra[:,np.searchsorted(channels,options)]-background[:,None]
            peak=int(np.argmax(np.percentile(candidate,90,axis=0)))
            selected.append(float(wave[options[peak]]))
            traces.append(candidate[:,max(0,peak-1):peak+2].mean(axis=1))
    return t,rf,gas,s,np.array(traces),selected,band

def markers(t,rf,gas,s,traces):
    active=rf>rf.max()/2
    rf_edges=t[np.flatnonzero(np.diff(active,prepend=False))]
    mask=(gas>gas.max()/2)&active
    sf=t[np.flatnonzero(mask[1:]&~mask[:-1])+1]
    x=np.arange(0,s[-1],.05)
    interpolated=np.array([np.interp(x,s,line) for line in traces])
    # Local background subtraction happened before selecting the line peaks.
    f=(np.maximum(interpolated[0],0)+np.maximum(interpolated[1],0))/2
    c=np.maximum(interpolated[2],0)
    ratio=gaussian_filter1d(np.log1p(f)-np.log1p(c),.10/.05)
    # Coarse optical start/end from slow F+C envelope, distinct from the phase-ratio peaks.
    env=uniform_filter1d(f+c,241)
    levels=[np.median(env[sl]) for sl in (slice(80,220),slice(len(x)//4,3*len(x)//4),slice(-220,-80))]
    pre,high,post=levels
    optical=np.array([x[np.flatnonzero(env[:len(x)//4]>(pre+high)/2)[0]],
                      x[3*len(x)//4+np.flatnonzero(env[3*len(x)//4:]<(post+high)/2)[0]]])
    grad=np.gradient(ratio,.05)
    peak,info=find_peaks(grad,distance=round(3.5/.05),prominence=1.5)
    peaks=x[peak]
    peaks=peaks[(peaks>=optical[0]-2)&(peaks<=optical[1]+2)]
    return sf,rf_edges,optical,peaks,x,ratio



TOL=.6
ANCHOR_ERROR=2.0

def residual(reference, optical, shift):
    target=reference-shift
    index=np.searchsorted(optical,target)
    lo=optical[np.clip(index-1,0,len(optical)-1)]
    hi=optical[np.clip(index,0,len(optical)-1)]
    return np.where(np.abs(lo-target)<=np.abs(hi-target),lo,hi)-target

def fit(reference,optical,anchors):
    if len(reference)<12 or len(optical)<12:
        raise ValueError('Too few events')
    # Ignore first and final edge cycles. Leave the final third of internal cycles out of fitting.
    core=reference[2:-2]
    cut=2*len(core)//3
    train,test=core[:cut],core[cut:]
    offsets=np.arange(round(float(np.mean(anchors)),2)-9,round(float(np.mean(anchors)),2)+9.01,.05)
    errors=np.array([residual(train,optical,offset) for offset in offsets])
    scores=np.sum(np.abs(errors)<=TOL,axis=1)
    means=np.mean(np.minimum(np.abs(errors),1.5),axis=1)
    near=np.max(np.abs(offsets[:,None]-anchors[None,:]),axis=1)<=ANCHOR_ERROR
    ranking=np.lexsort((means,-scores))
    chosen=next((i for i in ranking if near[i]),None)
    if chosen is None or scores[chosen]/len(train)<.9:
        return None,offsets,scores/len(train),train,test,None
    estimate=offsets[chosen]
    return estimate,offsets,scores/len(train),train,test,residual(test,optical,estimate)

def save(name,header,rows):
    with (out/name).open('w',encoding='utf8',newline='') as stream:
        writer=csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


from collections import Counter

def run_gate(gt, peaks, anchors):
    record=dict(anchor_start_s=round(float(anchors[0]),3),anchor_end_s=round(float(anchors[1]),3))
    if len(gt)<12 or len(peaks)<12:
        return dict(record,status='hold_few_events'),None
    if abs(anchors[0]-anchors[1])>2*ANCHOR_ERROR:
        return dict(record,status='hold_anchor_disagreement'),None
    shift,offsets,scores,train,test,errors=fit(gt,peaks,anchors)
    if shift is None:
        return dict(record,status='hold_no_supported_shift',train_n=len(train),test_n=len(test)),None
    plausible=(scores>=.9)&(np.max(np.abs(offsets[:,None]-anchors),axis=1)<=ANCHOR_ERROR)
    where=np.flatnonzero(plausible)
    if np.any(np.diff(offsets[where])>2):
        return dict(record,status='hold_multiple_cycles',train_n=len(train),test_n=len(test)),None
    matched=int(sum(abs(errors)<=TOL))
    train_matched=int(sum(abs(residual(train,peaks,shift))<=TOL))
    # Match no more than one optical candidate to each evaluated gas event.
    target=test-shift
    possible=peaks[(peaks>=target[0]-TOL)&(peaks<=target[-1]+TOL)]
    pairs=[(abs(float(p-ref)),i,j) for i,p in enumerate(possible)
           for j,ref in enumerate(target) if abs(p-ref)<=TOL]
    used=set()
    paired=set()
    for _,i,j in sorted(pairs):
        if i not in used and j not in paired:
            used.add(i)
            paired.add(j)
    assert matched==len(paired)
    status='pass' if matched/len(test)>=.9 else 'hold_late_mismatch'
    record.update(status=status,shift_s=round(float(shift),3),train_n=len(train),train_matched=train_matched,
                  test_n=len(test),test_matched=matched,test_missed=len(test)-matched,
                  test_extra=len(possible)-len(used),
                  test_abs_median_s=round(float(np.median(abs(errors))),3),
                  test_abs_p95_s=round(float(np.percentile(abs(errors),95)),3))
    return record,shift

def optical_features(t,rf,sf,s,traces,shift):
    synced=s+shift
    on=np.interp(synced,t,rf)>rf.max()/2
    etch=np.interp(synced,t,sf)>sf.max()/2
    masks={'etch':on&etch,'passivation':on&~etch}
    intensity=(np.maximum(traces[0],0)+np.maximum(traces[1],0))/2
    c=np.maximum(traces[2],0)
    ratio=np.log1p(intensity)-np.log1p(c)
    result={}
    for phase,mask in masks.items():
        for name,values in [('f',intensity),('c2',c),('logratio',ratio)]:
            result[f'{phase}_{name}_median']=float(np.median(values[mask])) if mask.any() else np.nan
            result[f'{phase}_{name}_iqr']=float(np.ptp(np.percentile(values[mask],[25,75]))) if mask.any() else np.nan
    return result

def main():
    global raw,out
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw',type=Path,required=True,help='folder with Process_data.nc, Day_*.nc, dictionaries')
    parser.add_argument('--out',type=Path,required=True,help='new folder for results')
    parser.add_argument('--cohort',type=Path,default=Path('analysis/output/b02/alignment_all.csv'),
                        help='96-wafer list with earlier 450-650 nm band anchors')
    args=parser.parse_args()
    raw,out=args.raw,args.out
    out.mkdir(parents=True,exist_ok=True)
    run(args.cohort)

def run(cohort_path):
    with cohort_path.open(encoding='utf8') as source:
        old={(r['day'],int(r['wafer'])):r for r in csv.DictReader(source)}
    cohort=sorted(old)
    assert len(cohort)==96
    rows=[]
    features=[]
    checkpoint=out/'line_alignment_96_checkpoint.csv'
    for index,(day,wafer) in enumerate(cohort,1):
        key={'day':day,'wafer':wafer}
        try:
            t,rf,gas,s,traces,selected,band=read(day,wafer)
            gt,rfe,oe,peaks,x,ratio=markers(t,rf,gas,s,traces)
            record,shift=run_gate(gt,peaks,rfe-oe)
            record.update(gas_events=len(gt),oes_candidates=len(peaks),stored_f1_nm=round(selected[0],3),
                          stored_f2_nm=round(selected[1],3),stored_c2_nm=round(selected[2],3))
        except (IndexError,ValueError,FloatingPointError) as exc:
            record=dict(status='hold_signal_unavailable',detail=str(exc))
            shift=None
        rec=old[day,wafer]
        reference={'old_rule_status':rec['status']}
        if 'gas_events' in record and rec.get('on_offset_s') and rec.get('off_offset_s'):
            xx=np.arange(0,s[-1],.05)
            bb=gaussian_filter1d(np.interp(xx,s,band),.12/.05)
            p10,p90=np.percentile(bb,[10,90])
            if p90>p10:
                drop=-np.gradient(bb,.05)/(p90-p10)
                pks,_=find_peaks(drop,distance=round(1.25/.05),height=1.4)
                old_fit,_=run_gate(gt,xx[pks],np.array([float(rec['on_offset_s']),float(rec['off_offset_s'])]))
                reference.update({f'band_{k}':v for k,v in old_fit.items()})
        rows.append(key|record|reference)
        if record['status']=='pass':
            features.append(key|optical_features(t,rf,gas,s,traces,shift))
        if index%8==0 or index==len(cohort):
            columns=list(dict.fromkeys(k for row in rows for k in row))
            save(checkpoint.name,columns,[[r.get(k,'') for k in columns] for r in rows])
            print(index,dict(Counter(r['status'] for r in rows)),flush=True)

    assert len(rows)==len(cohort)==len({(r['day'],r['wafer']) for r in rows})
    assert all(r['test_n']==r['test_matched']+r['test_missed'] for r in rows if 'test_matched' in r)
    check=checkpoint.with_name('line_alignment_96.csv')
    checkpoint.replace(check)
    fields=list(features[0])
    save('line_oes_features_96.csv',fields,[[r[k] for k in fields] for r in features])

if __name__=='__main__':
    main()
