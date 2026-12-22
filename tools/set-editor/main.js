import * as T from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
const $=id=>document.getElementById(id),msg=t=>$('msg').textContent=t;
const width=1440,height=960,cam=new T.PerspectiveCamera(35,1.5,10,100000);
const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});
renderer.setSize(width,height,false);
renderer.setClearColor(0xffffff);
$('view').append(renderer.domElement);
const scene=new T.Scene(), controls=new OrbitControls(cam,renderer.domElement);
const guide=new T.Line(new T.BufferGeometry().setFromPoints([new T.Vector3(),new T.Vector3(0,1730,0)]),new T.LineBasicMaterial({color:0xffae22}));
scene.add(guide);
const db=new Map();
let items=[],views=[],busy=false;
const draw=()=>renderer.render(scene,cam);
controls.addEventListener('change',draw);
function pose(){return {eye_mm:cam.position.toArray(),target_mm:controls.target.toArray(),lens_mm:+$('lens').value}}
function camera(p){
 cam.position.fromArray(p.eye_mm); controls.target.fromArray(p.target_mm);
 $('lens').value=p.lens_mm;cam.fov=2*Math.atan(12/p.lens_mm)*180/Math.PI;
 cam.updateProjectionMatrix();controls.update();draw()
}
camera({eye_mm:[1350,1650,3900],target_mm:[0,940,0],lens_mm:40});
function check(ok,s){if(!ok)throw Error(s)}
const vec=a=>Array.isArray(a)&&a.length===3&&a.every(v=>Number.isFinite(v)&&Math.abs(v)<100000);
function valid(p){check(vec(p.eye_mm)&&vec(p.target_mm)&&Number.isFinite(p.lens_mm)&&p.lens_mm>=8&&p.lens_mm<=200,'Kamera ungültig')}
function apply(o){
 const {node,params:p}=o;
 check(Number.isFinite(p.height)&&p.height>0&&p.height<=50000&&vec([p.x,p.y,p.z])&&Number.isFinite(p.yaw)&&['static','moving'].includes(p.role),'Position oder Größe ungültig');
 node.position.set(p.x,p.y,p.z);node.rotation.y=p.yaw*Math.PI/180;node.scale.setScalar(p.height/o.base);
}
function instance(p){
 const source=db.get(p.hash);check(source,'GLB fehlt: '+p.file);
 const node=source.node.clone(true),o={node,params:{...p},base:source.base};
 apply(o);return o
}
const keys=['height','yaw','x','y','z','role'];
function active(){return items[$('object').selectedIndex]}
function sync(){
 const o=active();for(const k of keys){$(k).disabled=!o;$(k).value=o?.params[k]??''}
 $('copy').disabled=$('remove').disabled=$('object').selectedIndex<=0;
 $('role').disabled=$('object').selectedIndex<=0;draw()
}
function list(index){
 $('object').replaceChildren(...items.map((o,i)=>new Option((i+1)+' · '+o.params.file,i)));
 $('object').selectedIndex=index;sync()
}
function cameras(index){
 $('views').replaceChildren(...views.map((v,i)=>new Option('Kamera '+(i+1),i)));
 $('views').selectedIndex=index
}
async function load(file){
 const bytes=await file.arrayBuffer();
 const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
 if(db.has(hash))return;
 const view=new DataView(bytes);
 check(view.getUint32(0,true)===0x46546c67&&view.getUint32(4,true)===2,'GLB 2 erwartet');
 const spec=JSON.parse(new TextDecoder().decode(new Uint8Array(bytes,20,view.getUint32(12,true))));
 check([...(spec.buffers||[]),...(spec.images||[])].every(t=>!t.uri),'Nur eingebettete Daten');
 const manager=new T.LoadingManager();
 manager.setURLModifier(u=>{check(u.startsWith('blob:')||u.startsWith('data:'),'Externe URL gesperrt');return u});
 const gltf=await new GLTFLoader(manager).parseAsync(bytes,'');
 const model=gltf.scene;model.updateMatrixWorld(true);
 model.traverse(o=>{
  if(o.isMesh){
   const m=o.material;
   check(!o.isSkinnedMesh&&!Array.isArray(m)&&!m.transparent&&!m.alphaTest,'Nur opake statische GLBs');
   o.material=new T.MeshBasicMaterial({map:m.map||null,color:m.color,side:T.DoubleSide,vertexColors:m.vertexColors});
  }
 });
 const box=new T.Box3().setFromObject(model,true),center=box.getCenter(new T.Vector3());
 const base=box.max.y-box.min.y;check(base>0,'Modell ohne Höhe');
 model.position.sub(new T.Vector3(center.x,box.min.y,center.z));
 const group=new T.Group();group.add(model);db.set(hash,{node:group,base});
 const o=instance({hash,file:file.name,height:items.length?850:3200,x:0,y:0,z:0,yaw:0,role:'static'});
 items.push(o);scene.add(o.node);list(items.length-1)
}
function project(){return {schema:'storypipe.set/1',size:[width,height],models:items.map(i=>({...i.params})),views:views.length?views.map(p=>({...p})):[pose()]}}
function restore(p){
 check(p.schema==='storypipe.set/1'&&p.models.length&&p.models[0].role==='static'&&p.views.length&&p.views.length<=24,'Projekt ungültig');
 p.views.forEach(valid);const replacement=p.models.map(instance);
 items.forEach(o=>scene.remove(o.node));items=replacement;items.forEach(o=>scene.add(o.node));
 views=p.views;list(0);cameras(0);camera(views[0])
}
function download(name,data){
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:'application/json'}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),60000)
}
const depth=new T.ShaderMaterial({side:T.DoubleSide,vertexShader:`varying float zmm;
void main(){vec4 p=modelViewMatrix*vec4(position,1.);zmm=-p.z;gl_Position=projectionMatrix*p;}`,
fragmentShader:`varying float zmm;void main(){float v=floor(clamp(zmm/100000.,0.,1.)*65535.+.5);gl_FragColor=vec4(floor(v/256.),mod(v,256.),0.,255.)/255.;}`});
function plate(){
 draw();const color=renderer.domElement.toDataURL();
 scene.overrideMaterial=depth;draw();const z=renderer.domElement.toDataURL();scene.overrideMaterial=null;
 return {color,z}
}
// Cache static captures per saved camera. Discard changed geometry and removed views.
let savedPlates=new Map();
function capture(){
 check(items.length,'Raum laden');
 const old=pose(),p=project();p.views.forEach(valid);
 guide.visible=false;
 try{
  const geometry=p.models.filter(m=>m.role==='static'),next=new Map();
  p.frames=p.views.map(v=>{
   camera(v);items.forEach(o=>o.node.visible=o.params.role==='static');
   const key=JSON.stringify([v,geometry]);
   const back=savedPlates.get(key)||plate(),moving=[];
   next.set(key,back);
   items.forEach((o,i)=>{if(o.params.role==='moving'){
     items.forEach(q=>q.node.visible=q===o);moving.push({index:i,...plate()})
   }});
   return {back,moving}
  });
  savedPlates=next;
  return p
 }finally{scene.overrideMaterial=null;items.forEach(o=>o.node.visible=true);guide.visible=true;camera(old)}
}
function on(id,event,fn){
 $(id).addEventListener(event,async()=>{if(busy)return;busy=true;try{await fn()}catch(e){msg(e.message);sync()}finally{busy=false}})
}
on('files','change',async()=>{for(const f of $('files').files){msg('Lade '+f.name);await load(f)}msg(items.length+' Modelle geladen');$('files').value=''});
on('object','change',sync);
for(const k of keys)on(k,'change',()=>{const o=active(),old=o.params;o.params={...old,[k]:k==='role'?$(k).value:+$(k).value};try{apply(o)}catch(e){o.params=old;throw e}sync()});
on('copy','click',()=>{const o=instance(active().params);items.push(o);scene.add(o.node);list(items.length-1)});
on('remove','click',()=>{const i=$('object').selectedIndex;if(i>0){scene.remove(items.splice(i,1)[0].node);list(0)}});
on('lens','change',()=>{const p=pose();valid(p);camera(p)});
on('save','click',()=>{check(views.length<24,'Maximal 24 Blicke');valid(pose());views.push(pose());cameras(views.length-1)});
on('views','change',()=>camera(views[$('views').selectedIndex]));
on('replace','click',()=>{if(views.length){valid(pose());views[$('views').selectedIndex]=pose()}});
on('forget','click',()=>{views.splice($('views').selectedIndex,1);cameras(0);if(views.length)camera(views[0])});
on('project','click',()=>download('set.json',project()));
on('restore','change',async()=>{restore(JSON.parse(await $('restore').files[0].text()));$('restore').value='';msg('Projekt geladen')});
on('export','click',()=>{download('plates.json',capture());msg('Export erstellt')});
const ray=new T.Raycaster(),canvas=renderer.domElement;
let drag=null;
function ground(e){
 const r=canvas.getBoundingClientRect();ray.setFromCamera(new T.Vector2((e.clientX-r.left)*2/r.width-1,1-(e.clientY-r.top)*2/r.height),cam);
 return ray.ray.intersectPlane(new T.Plane(new T.Vector3(0,1,0),-active().params.y),new T.Vector3())
}
canvas.addEventListener('pointerdown',e=>{if($('drag').checked&&$('object').selectedIndex>0){
 const hit=ground(e);if(hit){drag=hit.sub(active().node.position);controls.enabled=false;canvas.setPointerCapture(e.pointerId)}
}},true);
canvas.addEventListener('pointermove',e=>{if(drag){const pos=ground(e);if(pos){pos.sub(drag);const o=active();o.params.x=Math.round(pos.x);o.params.z=Math.round(pos.z);apply(o);sync()}}});
for(const event of ['pointerup','pointercancel','lostpointercapture'])canvas.addEventListener(event,()=>{drag=null;controls.enabled=true});
list(-1);
