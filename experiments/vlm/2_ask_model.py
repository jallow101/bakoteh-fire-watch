"""Ask LFM2.5-VL yes/no questions about clean chips; keep P(yes) so we can score ranking, not just the answer."""
import base64,io,json,math,sys,time
import requests
from PIL import Image
img,out,port=sys.argv[1],sys.argv[2],sys.argv[3]
Q={
 'smoke':('rgb',"This is a Sentinel-2 satellite photo. The grey area in the centre is a rubbish dump surrounded by houses. Is there smoke rising from the dump? Clouds are not smoke. Answer yes or no."),
 'flames':('swir',"This is a Sentinel-2 shortwave infrared image. The area in the centre is a rubbish dump surrounded by houses. Active fire shows as small bright red or orange spots inside the dump. Plants are green, cloud is white or blue, burnt ground is dull dark red. Is there active fire in the dump? Answer yes or no."),
 'hidden':('rgb',"This is a Sentinel-2 satellite photo. Is the centre of the image hidden by cloud? Answer yes or no."),
}
CROPS={'wide':(0,0,512,512),'tight':(140,140,372,372)}
PLAN=[('smoke','tight'),('flames','tight'),('hidden','wide'),('smoke','wide'),('flames','wide')]
done={}
try:
    for l in open(out): r=json.loads(l); done[(r['n'],r['q'],r['crop'])]=1
except FileNotFoundError: pass
N=len(json.load(open(img+'/meta.json')))
f=open(out,'a'); t0=time.time(); k=0
for q,crop in PLAN:
  kind,text=Q[q]
  for n in range(1,N+1):
    if (n,q,crop) in done: continue
    im=Image.open(f'{img}/{n:03d}_{kind}.png').crop(CROPS[crop]).resize((512,512),Image.NEAREST if kind=='swir' else Image.BICUBIC)
    b=io.BytesIO(); im.save(b,'PNG'); u='data:image/png;base64,'+base64.b64encode(b.getvalue()).decode()
    r=requests.post(f'http://127.0.0.1:{port}/v1/chat/completions',json={'messages':[{'role':'user','content':[{'type':'image_url','image_url':{'url':u}},{'type':'text','text':text}]}],'temperature':0,'max_tokens':4,'logprobs':True,'top_logprobs':20},timeout=300)
    r.raise_for_status(); c=r.json()['choices'][0]; top=c['logprobs']['content'][0]['top_logprobs']
    s={'yes':0.,'no':0.}
    for x in top:
        w=x['token'].strip().lower().strip('.')
        if w in s: s[w]+=math.exp(x['logprob'])
    f.write(json.dumps(dict(n=n,q=q,crop=crop,ans=c['message']['content'],p=s['yes']/(s['yes']+s['no']) if s['yes']+s['no'] else None,mass=s['yes']+s['no']))+'\n'); f.flush(); k+=1
    if k%50==0: print(q,crop,n,round((time.time()-t0)/k,2),'s each',flush=True)
print('done',k)
