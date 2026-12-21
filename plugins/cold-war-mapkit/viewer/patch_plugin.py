"""One-time edit of the viewer copy so it works per map from the cw_mapkit cache (served at /m/<map_id>/)."""
import re
from pathlib import Path

p = Path(__file__).with_name('index.html')
t = p.read_text(encoding='utf8')
assert 'MAPID' not in t, 'already patched'


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, f'anchor count {t.count(old)} for: {old[:70]}'
    t = t.replace(old, new)


# header: friendly map name from the manifest
rep('<small>mp_nuketown84 &middot; lowest LOD of every exported model</small>', '<small id="maptitle">lowest LOD of every exported model</small>')

# cache panel (HTML)
a = t.index('<div class="meter"><b>Model cache</b>')
b = t.index('<div class="mute" id="cachemsg"></div></div>', a) + len('<div class="mute" id="cachemsg"></div></div>')
t = t[:a] + '''<div class="meter"><b>Map cache</b> <span class="mute">(models, terrain, brushes, world; no textures)</span>
<div class="mute" id="cacheinfo">checking...</div>
<div class="row"><a href="/" style="color:var(--acc)">All maps</a><button id="clearbtn">Clear this map's cache</button></div>
<div class="mute" id="cachemsg">Keep it and this map opens instantly next time. Clearing deletes everything cached for this map.</div></div>''' + t[b:]

# cache panel (JS)
a = t.index('// ---- model cache panel ----')
b = t.index('refresh();setInterval(refresh,4000)}', a) + len('refresh();setInterval(refresh,4000)}')
t = t[:a] + r'''// ---- map cache panel ----
const MAPID=location.pathname.split('/')[2]||'';
{const fmt=b=>b>=1e9?(b/1e9).toFixed(1)+' GB':(b/1e6).toFixed(0)+' MB';let armed=null;
 fetch('data/manifest.json',{cache:'no-store'}).then(r=>r.json()).then(m=>{$('maptitle').textContent=(m.label||MAPID)+' · lowest LOD of every exported model';document.title=(m.label||MAPID)+' - Placement Budget Viewer'}).catch(()=>{});
 async function refresh(){try{const s=await (await fetch('/api/status',{cache:'no-store'})).json();const c=s.caches.find(x=>x.map_id===MAPID);
   $('cacheinfo').textContent=c?(fmt(c.bytes)+' on disk in '+s.cache_root+'/'+MAPID+(s.map_id&&s.map_id!==MAPID?' · the game is on a different map':'')):'cache folder is gone'}catch(e){$('cacheinfo').textContent='viewer server not reachable'}}
 $('clearbtn').onclick=async()=>{if(armed===null){armed=setTimeout(()=>{armed=null;$('clearbtn').textContent="Clear this map's cache"},6000);$('clearbtn').textContent='Click again to delete this map\'s cache';return}
  clearTimeout(armed);armed=null;const r=await fetch('/api/clear?confirm=yes&map='+MAPID,{method:'POST',headers:{'X-Viewer-Action':'1'}}).then(r=>r.json());
  if(r.cleared){$('cachemsg').textContent='Deleting...';setTimeout(()=>location.href='/',1500)}else{$('cachemsg').textContent='Not cleared: '+(r.reason||r.error);$('clearbtn').textContent="Clear this map's cache"}};
 refresh();setInterval(refresh,5000)}''' + t[b:]

# no map-specific text
rep('world mesh: 896 surfaces, 525,102 triangles, 196 materials (decoded). Collision: 832 model collision meshes decoded outside Greyhound (candidate geometry); 2 empty.',
    'world mesh: ${(S.world||{}).surfaces||0} surfaces, ${((S.world||{}).triangles||0).toLocaleString()} triangles, ${(S.world||{}).materials||0} materials. Collision: ${(S.collision||{}).models||0} model collision meshes (candidate geometry), ${((S.collision||{}).instances||0).toLocaleString()} instances.')
rep(' (7,414 more instances use 2 models with no decoded mesh)', '')
# settings from the text export have no pass number
rep('<span class="mute">(pass ${v.pass_})</span>', '${v.pass_!==undefined?`<span class="mute">(pass ${v.pass_})</span>`:""}')
p.write_text(t, encoding='utf8')
print('patched', len(t))
