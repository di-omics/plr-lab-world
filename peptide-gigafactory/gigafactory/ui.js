const $=s=>document.getElementById(s);
const stage=$('stage'),world=$('world'),record=$('record'),reduce=matchMedia('(prefers-reduced-motion:reduce)');
const controls=[...document.querySelectorAll('button[data-view]')];
let sim, speed=1, view, timer, ro, awake=0, lastCut='';
const markActive=()=>{awake=performance.now()+500};
const symbol=(button,icon,label)=>{button.querySelector('use').setAttribute('href','#'+icon);button.title=label;button.setAttribute('aria-label',label)};
const options=Object.fromEntries(new URLSearchParams(location.search));
const cameras=controls.map(b=>b.dataset.view);
let selected=location.hash.slice(1)||options.view;
const valid=name=>cameras.includes(name)||name==='follow';
if(!valid(selected))selected='hall';
const film='film' in options;
if(film)world.classList.add('film');
const hasTime=Number.isFinite(Number(options.t));
const fmt=t=>[Math.floor(t/60),Math.floor(t%60)].map(n=>String(n).padStart(2,'0')).join(':');
function adjustFloor(THREE,scene,building){
  // The cutaway is an architectural model on white. Only the hall casts a shadow on the matte.
  const ground=building.group.children.find(m=>m.geometry?.parameters?.width>1000);
  if(ground){
    ground.material=new THREE.MeshBasicMaterial({color:new THREE.Color(.913,.944,.97),toneMapped:false});
    const mesh=new THREE.Mesh(new THREE.PlaneGeometry(110,110),new THREE.ShadowMaterial({opacity:.15,depthWrite:false}));
    mesh.rotation.x=-Math.PI/2;mesh.position.set(0,-.022,6);mesh.receiveShadow=true;scene.add(mesh);
  }
  const rim=new THREE.DirectionalLight(0xd2e9ff,1.05);
  rim.position.set(15,11,-6);scene.add(rim);
  const windowLight=new THREE.DirectionalLight(0xfffaf4,.72);
  windowLight.position.set(-6,4,3);scene.add(windowLight);
  scene.fog=new THREE.FogExp2(new THREE.Color(.78,.86,.94),.009);
  building.group.traverse(m=>{
    const mat=m.material;
    if(!mat || mat.isMeshBasicMaterial || mat.transparent || !mat.map)return;
    if(m.geometry?.parameters?.height===78 && m.geometry?.parameters?.width===27){
      mat.envMapIntensity=.48;mat.roughness=.42;
    }
  });
}
function beforeDraw(camera,renderer,scene,building,mode,t){
  const p=camera.position;
  const cut=mode==='overview'||p.y>8.3||Math.abs(p.x)>13.3||p.z< -32.8||p.z>44.8;
  const next=cut?'open':'interior';
  if (lastCut!==next){
    building?.setCutaway(next);lastCut=next;
    renderer.shadowMap.needsUpdate=true;
  }
  scene.fog.density=cut?0:.007;
  if(mode==='overview'){
    const dist=camera.position.distanceTo(centre);
    camera.near=Math.max(.05,dist-58);
  }else camera.near=.034;
  camera.updateProjectionMatrix();
}
let centre;
function frame(){
  const w=stage.clientWidth,h=stage.clientHeight,r=w/Math.max(1,h);
  const portrait=r<1;
  const c=sim.views;
  const shot=(n,p,t,f,exp,cut='interior')=>{c[n]={position:p,target:t,fov:f,cutaway:cut,exposure:exp}};
  const lens=(a,max)=>Math.min(max,Math.max(a,Math.atan(Math.tan(a*Math.PI/360)*1.34/r)*360/Math.PI));
  const scale=portrait?Math.max(84,31/r):Math.max(31,84/r);
  const elev=scale/(2*Math.tan(17*Math.PI/360))+8;
  shot('overview',portrait?[0,elev,6+elev*.083]:[elev*.083,elev,6],[0,0,6],17,.74,'open');
  shot('hall',portrait?[0,3.35,20.9]:[-.01,4.45,21.04],[0,1.29,3.6],portrait?68:Math.min(63,Math.max(47,52*1.77/r)),.83);
  shot('workcell',[-2.85,2.62,16.34],[-5.58,1.14,14.16],lens(44,72),.85);
  shot('handoff',[-1.76,1.59,10.84],[-1.65,.845,12.92],lens(46,75),.82);
  shot('cells',[.1,5.85,24.12],[0,1.13,34.0],lens(53,72),.83);
  shot('lcms',[6.46,2.02,-25.06],[.6,1.06,-28.82],lens(54,72),.82);
}
const resetCamera=()=>{
  if(!sim)return;
  sim.refreshSize();frame();lastCut='';sim.setView(view,true);markActive();
};
function show(name,write=true,seek=true){
  if(!valid(name))return;
  if(world.classList.contains('still')){poster(name);return}
  if(!sim){selected=name;return}
  view=name;
  $('follow').textContent=view==='follow'?'back to hall':'follow plate';
  if(seek&&name==='handoff'){
    const m=sim.missions[0],segment=m.plan.segments.find(s=>s.tag==='place-inbound');
    if(segment)sim.setTime(((m.offset+segment.t0-.5)%m.period+m.period)%m.period);
  }
  if(seek&&name==='workcell'){sim.setTime(23.5)}
  if(seek&&name==='lcms'){
    const m=sim.missions.find(m=>m.kind==='stability'),segment=m?.plan.segments.find(s=>s.tag==='lcms-place');
    if(segment)sim.setTime(m.offset+segment.t0-1.4);
  }
  controls.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.view===name)));
  stage.setAttribute('aria-label',(controls[cameras.indexOf(view)]?.textContent||'follow plate')+'. drag to rotate, scroll to zoom, shift-drag to pan.');
  if(write)try{history.replaceState(null,'','#'+name)}catch{}
  resetCamera();
  if(!reduce.matches && stage.animate)stage.animate([{opacity:.62},{opacity:1}],{duration:260,easing:'ease-out'});
}
function playback(on){
  if(!sim)return;
  sim.setPlaying(on);markActive();
  symbol($('play'),on?'pause':'start',(on?'Pause':'Play')+' (space)');
}
const enlarged=()=>!!document.fullscreenElement||world.classList.contains('expanded');
function activity(){
  markActive();clearTimeout(timer);world.classList.remove('dim');
  if(enlarged())timer=setTimeout(()=>{if(enlarged()&&!world.querySelector('footer:hover'))world.classList.add('dim')},2300);
}
function fullUpdate(){
  activity();symbol($('expand'),enlarged()?'shrink':'full',enlarged()?'Exit full screen':'Full screen (F)');
  requestAnimationFrame(resetCamera);
}
async function fullscreen(){
  if(document.fullscreenElement)await document.exitFullscreen();
  else if(world.classList.contains('expanded'))world.classList.remove('expanded');
  else try{await world.requestFullscreen()}catch{world.classList.add('expanded')}
  fullUpdate();
}
document.addEventListener('fullscreenchange',fullUpdate);
for(const ev of ['pointermove','pointerdown','wheel','pointerup','focusin'])world.addEventListener(ev,activity,{passive:true});
function zoom(dir){const canvas=stage.querySelector('canvas');if(!canvas)return;canvas.dispatchEvent(new WheelEvent('wheel',{deltaY:dir*135,bubbles:true,cancelable:true}));markActive()}
let previous='';
function refreshLog(){
 if(record.hidden||!sim)return;
 const t=sim.heroCycleTime(sim.time);
 const list=sim.story.events.concat(sim.faultDemo?sim.story.faults:[])
   .filter(e=>e.t<=t).sort((a,b)=>a.t-b.t).slice(-4);
 const key=list.map(e=>e.t).join('|')+'-'+sim.faultDemo;
 if(previous===key)return;
 previous=key;
 $('entries').replaceChildren(...list.map(e=>{
   const row=document.createElement('li'),time=document.createElement('time');
   time.textContent=fmt(e.t);
   const status=e.kind==='hold'?'held':e.kind==='fault'?'paused':e.step?.toLowerCase()||'activity';
   row.append(e.actor+' / '+status,time);
   return row;
 }));
}
function logOpen(open){
 record.hidden=!open;
 $('open').setAttribute('aria-expanded',String(open));
 if(open){refreshLog();$('back').focus({preventScroll:true})}
}
$('open').onclick=()=>logOpen(record.hidden);
$('back').onclick=()=>{logOpen(false);$('open').focus()};
$('follow').onclick=()=>{show(view==='follow'?'hall':'follow');logOpen(false)};
function fault(on){
 sim.setFaultDemo(on);
 $('fault').setAttribute('aria-pressed',String(on));
 $('fault').textContent=on?'clear error':'show error';
 if(on){
   const point=sim.story.faults[0].t+.1;
   sim.setTime(sim.time+(point-sim.heroCycleTime(sim.time)+sim.cycle)%sim.cycle);
   show('workcell',true,false);
 }
 refreshLog();markActive();
}
$('fault').onclick=()=>fault(!sim.faultDemo);
$('expand').onclick=fullscreen;
$('minus').onclick=()=>zoom(1);$('plus').onclick=()=>zoom(-1);
$('home').onclick=resetCamera;stage.ondblclick=resetCamera;
$('play').onclick=()=>playback(!sim?.playing);
$('speed').onclick=()=>{if(!sim)return;speed=speed===1?2:speed===2?4:1;sim.setSpeed(speed);$('speed').textContent=speed+'\u00d7';playback(true)};
for(const b of controls)b.onclick=()=>show(b.dataset.view);
addEventListener('hashchange',()=>show(location.hash.slice(1),false));
addEventListener('keydown',e=>{
 if(e.ctrlKey||e.altKey||e.metaKey)return;
 if(e.key==='Escape'&&!record.hidden){logOpen(false);$('open').focus();return}
 activity();
 if(e.key==='Escape'&&world.classList.contains('expanded')){world.classList.remove('expanded');fullUpdate();return}
 if(e.key===' '&&e.target.tagName==='BUTTON')return;
 if(e.key===' '){e.preventDefault();playback(!sim?.playing)}
 if(e.key==='r')resetCamera();
 if(e.key==='f')fullscreen();
 if(e.key==='-'||e.key==='=')zoom(e.key==='-'?1:-1);
 if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();show(cameras[(cameras.indexOf(view)+(e.key==='ArrowRight'?1:-1)+cameras.length)%cameras.length])}
 if(/^[1-6]$/.test(e.key))show(cameras[Number(e.key)-1]);
});
function poster(name){
 const plan=name==='overview';
 stage.style.backgroundImage='url("hall/'+(plan?'overview':'hall')+'-print.jpg")';
 controls.forEach(b=>{
  b.disabled=!['hall','overview'].includes(b.dataset.view);
  b.setAttribute('aria-pressed',String(b.dataset.view===(plan?'overview':'hall')));
 });
 stage.setAttribute('aria-label',plan?'Simulated floor plan':'Simulated hall');
}
function unavailable(err){
  console.error(err);world.classList.remove('ready','film');world.classList.add('still');
  $('loading-text').textContent='still view / enable webgl for motion';
  $('loading-line').hidden=true;
  poster(view||selected);
}
try{
  const assets=Object.fromEntries(['kit','motion','environment'].map(key=>[key,new URL(document.body.dataset[key],document.baseURI)]));
  const {mountGigafactory}=await import('./engine.js?v=hall2');
  centre=new THREE.Vector3(0,0,6);
  sim=await mountGigafactory(stage,{view:'hall',assets,paused:film||'paused' in options||reduce.matches,
    startTime:hasTime?Math.max(0,Number(options.t)):31.1,autostart:!film,preserveDrawingBuffer:film,
    quality:matchMedia('(max-width: 760px)').matches?'medium':'high',beforeDraw,
    sleep:()=>!!sim&&!sim.playing&&performance.now()>awake,
    onProgress:t=>{$('loading-text').textContent=t.startsWith('Building')?'lighting the hall':'loading the instruments'}});
  if(Object.values(sim.status.modules).some(s=>s!=='ok'))throw new Error(JSON.stringify(sim.status));
  adjustFloor(THREE,sim.scene,sim.building);
  const canvas=sim.renderer.domElement;
  canvas.addEventListener('webglcontextlost',()=>unavailable(new Error('WebGL context lost')));
  canvas.addEventListener('webglcontextrestored',()=>location.reload());
  let last=-1;
  sim.onEvent(e=>{
    if(e.type!=='frame')return;
    refreshLog();
    const t=Math.floor(e.time);
    if(t===last)return;
    last=t;
    $('clock').textContent=fmt(t);
  });
  window.gigafactory=sim;
  $('label').textContent=sim.plateId+' / '+sim.heroName;
  $('open').disabled=false;
  show(selected,false,!hasTime);
  if(options.fault==='1'){logOpen(true);fault(true)}
  if(film){
    window.filmFrame=(t,move)=>sim.filmFrame(t,move);
    window.filmMoves=Object.fromEntries(Object.entries(sim.moves).map(([k,m])=>[k,m.duration]));
  }
  playback(sim.playing);
  sim.renderAt(sim.time);
  ro=new ResizeObserver(resetCamera);ro.observe(stage);
  requestAnimationFrame(()=>{world.classList.add('ready');if(film)document.title='ready'});
}catch(err){unavailable(err)}
