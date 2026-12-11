import sys,glob,os,json,random
import numpy as np
from PIL import Image,ImageDraw
sys.path.insert(0,'.')
from pipeline.evidence import hot_mask, _stretch
CORE_M = 260      # circle used when this test was run, before the fence was drawn
SITE = {'lat': 13.43910, 'lon': -16.69721}      # site centre at the time of the test
from pyproj import Transformer
out=sys.argv[1]; H=80
sx,sy=Transformer.from_crs(4326,32628,always_xy=True).transform(SITE['lon'],SITE['lat'])
rows=[]
for p in sorted(glob.glob('data/s2_chips/*.npz')):
    z=np.load(p); sid=os.path.basename(p)[:-4]; b=z['bounds']
    cx=int(round((sx-b[0])/10)); cy=int(round((b[3]-sy)/10)); w=np.s_[cy-H:cy+H,cx-H:cx+H]
    scl=z['SCL'][w]; yy,xx=np.mgrid[:2*H,:2*H]; core=(xx-H+.5)**2+(yy-H+.5)**2<=(CORE_M/10)**2
    if scl.shape!=(160,160) or (scl[core]==0).mean()>.05: continue
    off=1000 if sid.split('_')[-1]>='20220125' else 0      # new products carry a +1000 offset
    r=lambda k:(z[k][w].astype('float32')-off)/10000
    b04,b8a,b11,b12=map(r,('B04','B8A','B11','B12'))
    hot=hot_mask(b11,b12)&(scl!=0)
    rows.append(dict(sid=sid,date=sid.split('_')[2][:8],cloud=round(float(np.isin(scl,[0,3,8,9,10])[core].mean()),2),hot_px=round(int(hot[core].sum())/4),
        rgb=z['visual'][w].astype('uint8'),swir=(np.dstack([_stretch(b12,.02,.45),_stretch(b8a,.02,.45),_stretch(b04,.01,.25)])*255).astype('uint8')))
random.Random(7).shuffle(rows)
for i,r in enumerate(rows):
    r['n']=i+1
    for k in('rgb','swir'): Image.fromarray(r.pop(k)).resize((512,512),Image.BICUBIC if k=='rgb' else Image.NEAREST).save(f'{out}/{i+1:03d}_{k}.png')
json.dump(rows,open(out+'/meta.json','w'),indent=0)
C=220
for k in('rgb','swir'):
  for s in range(0,len(rows),40):
    W=Image.new('RGB',(8*C,5*C)); d=ImageDraw.Draw(W)
    for j,r in enumerate(rows[s:s+40]):
        x,y=j%8*C,j//8*C; W.paste(Image.open(f"{out}/{r['n']:03d}_{k}.png").resize((C-4,C-4),Image.LANCZOS if k=='rgb' else Image.NEAREST),(x,y)); d.rectangle([x,y,x+30,y+13],fill='black'); d.text((x+3,y+1),str(r['n']),fill='white')
    W.save(f'{out}/sheet_{k}_{s//40+1}.png')
print(len(rows),'images')
