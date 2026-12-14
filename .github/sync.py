"""Sync the public camping folder. Run from the repository root."""
import json, os, re, subprocess, tempfile, urllib.request, urllib.parse, shutil
from pathlib import Path
from PIL import Image, ImageOps
from imageio_ffmpeg import get_ffmpeg_exe

manifest=Path('.github/media.json')
state=json.loads(manifest.read_text())
code=state['url'].split('code=')[1]
def api(method,**kw):
    url='https://api.pcloud.com/'+method+'?'+urllib.parse.urlencode(dict(code=code,**kw))
    with urllib.request.urlopen(url,timeout=45) as response:
        result=json.load(response)
    if result['result']:raise RuntimeError(result['result'])
    return result

def link(f):
    result=api('getpublinkdownload',fileid=f['fileid'])
    host=result['hosts'][0]
    if not re.fullmatch(r'[a-z0-9.-]+\.pcloud\.(com|net)',host):raise ValueError('unexpected host')
    return 'https://'+host+result['path']

def walk(d):
    for f in sorted(d['contents'],key=lambda f:f['name'].casefold()):
        if f['isfolder']:yield from walk(f)
        else:yield f

def convert(f,n,video):
    url=link(f)
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td)
        if not video:
            with urllib.request.urlopen(url,timeout=90) as response, (tmp/'src').open('wb') as out:
                shutil.copyfileobj(response,out)
            with Image.open(tmp/'src') as im:
                im.draft('RGB',(1440,1080))
                im=ImageOps.exif_transpose(im).convert('RGB')
                im.thumbnail((1600,1600))
                im.save(tmp/'pic.webp',quality=81,exif=b'')
            shutil.move(tmp/'pic.webp',f'{n}.webp')
            return
        def ff(*args):
            subprocess.run([get_ffmpeg_exe(),'-nostdin','-loglevel','error',*args],check=True,timeout=240,stderr=subprocess.DEVNULL)
        movie=tmp/'clip.mp4'
        ff('-protocol_whitelist','https,tls,tcp,crypto','-rw_timeout','30000000','-i',url,'-t','8','-vf','fps=24,scale=960:960:force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuv420p','-c:v','libx264','-preset','veryfast','-crf','25','-c:a','aac','-b:a','80k','-map_metadata','-1','-movflags','+faststart',movie)
        ff('-i',movie,'-frames:v','1',tmp/'poster.jpg')
        shutil.move(tmp/'poster.jpg',f'v{n}.jpg')
        shutil.move(movie,f'v{n}.mp4')

def sync(root):
    if root['folderid']!=26050701603:raise ValueError('Wrong source')
    online={f['name']:str(f['fileid']) for folder in root['contents'] if folder['name']=='網頁影片' and folder['isfolder'] for f in folder['contents'] if not f['isfolder']}
    photos={}; movies={}; trips=[]; items={}; old=state['items']; counts=state['next'][:]
    failures=[]
    for d in root['contents']:
        if not d['isfolder']:continue
        match=re.fullmatch(r'第\s*(\d+)\s*露[ _-]*(?:(\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2})[ _-]*)?(.+)',d['name'].strip())
        if not match:continue
        number,date,name=match.groups()
        date='.'.join(x.zfill(2) for x in re.split('[./-]',date)) if date else ''
        t=dict(num=int(number),date=date,name=name,p=[],v=[])
        for f in walk(d):
            ext=Path(f['name']).suffix.lower()
            v=ext in ('.mp4','.mov','.m4v')
            if not v and ext not in ('.webp','.jpg','.jpeg','.png'):continue
            key=str(f['fileid']); digest=str(f['hash'])
            previous=old.get(key)
            if previous==[''+digest,24] and key=='82717939846':items[key]=previous;continue
            if not previous or previous[0]!=digest:
                n=counts[v]
                try:convert(f,n,v)
                except Exception as err:
                    print('::warning::Media conversion failed',key,type(err).__name__)
                    failures.append(key)
                    if not previous:continue
                    n=previous[1];digest=previous[0]
                else:counts[v]+=1
            else:n=previous[1]
            if v:movies['v'+str(n)]=[key,online.get('full-'+key+'-'+digest+'.mp4'),digest]
            if not v:photos[str(n)]=key
            items[key]=[digest,n]
            t['v' if v else 'p'].append(n)
        if not t['p'] and t['v']:
            n='poster'+str(t['v'][0])
            Image.open(f"v{t['v'][0]}.jpg").save(n+'.webp')
            t['poster']=n
        if t['p'] or t['v']:trips.append(t)
    trips.sort(key=lambda t:t['num'])
    if not trips or len(items)<len(old)*.6 or len(set(t['num'] for t in trips))!=len(trips):
        raise ValueError('Incomplete listing or duplicate trip number; previous site retained')
    preferred=[8,55,96,127,159,197,212,220,232,256]
    covers=[next((i for i in preferred if i in t['p']), (t['p'] or [t.get('poster')])[0]) for t in trips]
    slides=[[i,covers[i]] for i in reversed(range(len(trips)))]
    snapshots=[next((n for n in [249,211,145,178,73,7] if n in trips[i]['p']), (trips[i]['p'] or [c])[-1]) for i,c in slides]
    used={f'{i}.webp' for t in trips for i in t['p']}|{f'{i}.webp' for i in covers}|{f'v{i}.{ext}' for t in trips for i in t['v'] for ext in ('mp4','jpg')}
    if not all(Path(f).is_file() for f in used):raise RuntimeError('Missing media')
    for f in Path('.').iterdir():
        if re.fullmatch(r'(?:(?:poster)?\d+\.webp|v\d+\.(?:jpg|mp4))',f.name) and f.name not in used:f.unlink()
    data=dict(trips=trips,covers=covers,slides=slides,snapshots=snapshots,originals=movies,photoIds=photos,shareCode=code)
    Path('data.js').write_text('const '+','.join(k+'='+json.dumps(v) for k,v in data.items())+';\n',encoding='utf8')
    manifest.write_text(json.dumps(dict(url=state['url'],items=items,next=counts),indent=1,sort_keys=True)+'\n')
    print(len(trips),'trips',sum(len(t['p']) for t in trips),'photos',sum(len(t['v']) for t in trips),'clips')
    return failures

if __name__=='__main__':
    if sync(api('showpublink')['metadata']) and os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'],'a') as fp:print('retry=true',file=fp)
