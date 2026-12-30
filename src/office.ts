import { Scene, OrthographicCamera, WebGLRenderer, BoxGeometry, IcosahedronGeometry,
  CylinderGeometry, Mesh, InstancedMesh, Group, Matrix4, MeshLambertMaterial, MeshBasicMaterial,
  Color, Vector3, DirectionalLight, HemisphereLight, Raycaster, Vector2, Object3D } from 'three'

export type Seat = {id:string,team:number,working:boolean,run:string,color:string}
export type View = {floor:number,room:boolean,night:boolean,focus:string,tour:boolean,seats:Seat[],count:number,quality:string}
export type Office = {update:(next:View)=>void,dispose:()=>void}
type Tag = {id:string,x:number,y:number}
// Labels anchor at the bottom centre. Prefer a nearby clear row to hiding
// another worker's name or putting a control outside the visible floor.
export function placeLabel(tags:Tag[],id:string,x:number,y:number,width:number,height:number){
  const half=Math.min(82,width/2)
  const left=Math.max(half,Math.min(width-half,x))
  for(const col of [0,-1,1,-2,2]){
    const cx=left+col*164
    if(cx<half||cx>width-half)continue
    for(const row of [0,-1,1,-2,2,-3,3,-4,4,-5,5]){
      const cy=y+row*44
      if(cy<Math.min(106,height*.32)||cy>height-46)continue
      if(!tags.some(t=>Math.abs(t.x*width/100-cx)<163&&Math.abs(t.y*height/100-cy)<43)){
        tags.push({id,x:cx*100/width,y:cy*100/height})
        return
      }
    }
  }
}
const H=4.4, pi=Math.PI
const wood=0xa87047, ink=0x27313a, stone=0xc1b5a5, brass=0xbb8751, oak=0xdbab74, green=0x388768
const accent=[0x66cbbb,0x61bedc,0x91a9e6,0xb196c1,0xe59567,0xd98585,0xe0ba6d]
type Actor = {root:Group,arms:Group[],legs:Group[],seat:Seat,x:number,z:number,f:number,index:number}
const styles=['Low','Balanced','Performance']
export function officeQuality(setting:string,memory:number|undefined,cores:number,software=false){
  if(setting!=='Auto')return Math.max(0,styles.indexOf(setting))
  return (memory||8)<=4 || cores<=4 || software ? 0 : 1
}
export function createOffice(host:HTMLDivElement,initial:View,tags:(values:Tag[])=>void,pick:(f:number,id?:string)=>void):Office {
  const scene=new Scene(), camera=new OrthographicCamera(-10,10,10,-10,.1,220)
  const device=(navigator as Navigator & {deviceMemory?:number}).deviceMemory
  const cores=navigator.hardwareConcurrency||4
  let quality=officeQuality(initial.quality,device,cores)
  const renderer=new WebGLRenderer({alpha:true,antialias:quality>0,powerPreference:'low-power'})
  if(initial.quality==='Auto'&&quality){
    const gl=renderer.getContext()
    const info=gl.getExtension('WEBGL_debug_renderer_info')
    // Use only a software-rendering flag. No renderer identifiers are stored.
    const software=!!info&&/swiftshader|llvmpipe|basic render driver|software rasterizer/i.test(gl.getParameter(info.UNMASKED_RENDERER_WEBGL))
    quality=officeQuality(initial.quality,device,cores,software)
  }
  const canvas=renderer.domElement
  canvas.setAttribute('role','img')
  host.append(canvas)
  const shapes=[new BoxGeometry(),new IcosahedronGeometry(.5,0),new CylinderGeometry(.5,.5,1,10)]
  const flat=new MeshLambertMaterial({flatShading:true})
  const glow=new MeshBasicMaterial()
  const glass=new MeshLambertMaterial({transparent:true,opacity:.2,depthWrite:false})
  const palette=new Map<number,MeshLambertMaterial>()
  const sun=new DirectionalLight(0xffe5c5,2.3)
  sun.position.set(-5,12,7)
  const sky=new HemisphereLight(0xfff8e6,0xad9a96,1.65)
  const rim=new DirectionalLight(0xa7d6ff,.8)
  rim.position.set(4,5,-3)
  scene.add(sun,sky,rim)
  const campus=new Group(),land=new Group()
  scene.add(campus,land)
  const levels:Group[]=[], actors:Actor[]=[]
  const motion=matchMedia('(prefers-reduced-motion: reduce)')
  let view=initial
  const levelY=(f:number)=>(view.count-f-1)*H
  function material(color:number) {
    let result=palette.get(color)
    if(!result){result=new MeshLambertMaterial({color,flatShading:true});palette.set(color,result)}
    return result
  }
  function part(parent:Group,c:number,x:number,y:number,z:number,w:number,h:number,d:number,shape=0) {
    const mesh=new Mesh(shapes[shape],material(c))
    mesh.position.set(x,y,z);mesh.scale.set(w,h,d);parent.add(mesh)
    return mesh
  }
  // Each floor uses instanced shapes. Only the armatures and the packet move independently.
  const unit=new Object3D()
  const batches=new Map<number,{matrix:Matrix4,color:Color}[]>()
  function box(c:number,x:number,y:number,z:number,w:number,h:number,d:number,kind=0,angle=0){
    unit.position.set(x,y,z);unit.rotation.y=angle;unit.scale.set(w,h,d);unit.updateMatrix()
    if(!batches.has(kind))batches.set(kind,[])
    batches.get(kind)!.push({matrix:unit.matrix.clone(),color:new Color(c)})
  }
  function flush(group:Group){
    for(const [k,records] of batches){
      const batch=new InstancedMesh(shapes[k%3],k===3?glow:k===6?glass:flat,records.length)
      records.forEach(({matrix,color},i)=>{batch.setMatrixAt(i,matrix);batch.setColorAt(i,color)})
      group.add(batch)
    }
    batches.clear()
  }
  function plant(x:number,z:number,scale=1){
    box(0x934c37,x,.28,z,.66,.56,.66,2)
    box(wood,x,.82,z,.09,1,.09)
    box(0x46825f,x,1.42,z,1.08*scale,1.36*scale,1.06*scale,1)
    box(0x76a36a,x-.22,1.68,z+.05,.8*scale,1.04*scale,.76*scale,1)
  }
  function workstation(x:number,z:number,live:boolean){
    // Seat faces the window, with monitor back and keyboard on the worktop.
    box(0x463e38,x,.046,z,2.34,.022,1.34)
    for(const a of [-1,1])box(ink,x+a,.48,z,.11,.9,1.04)
    box(oak,x,.96,z,2.38,.14,1.13)
    box(ink,x,1.22,z-.2,.08,.46,.08)
    box(ink,x,1.59,z-.2,1.22,.74,.09)
    box(live?0x115464:0x374453,x,1.59,z-.14,1.1,.62,.035)
    if(live) for(let j=0;j<4;j++)box(j%2?0x66dada:0x9cc5ff,x-.16+j*.04,1.76-j*.11,z-.11,.59-j%2*.19,.04,.02,3)
    box(0x495361,x,1.05,z+.28,.84,.04,.27)
    box(0xf4efdb,x+.88,1.16,z+.12,.22,.3,.22,2)
    box(ink,x,.37,z+.92,.13,.66,.13)
    box(0x37454f,x,.69,z+.92,.87,.16,.86)
    box(0x32404b,x,1.07,z+1.34,.86,.9,.13)
  }
  function person(parent:Group,seat:Seat,x:number,z:number,f:number,i:number){
    const root=new Group()
    const shirt=new Color(seat.color).getHex()
    const skin=[0xc78761,0xf3c99b,0x965c42,0xe6a978][i%4]
    root.userData.id=seat.id
    part(root,shirt,0,1.12,0,.74,.83,.48)
    part(root,skin,0,1.93,0,.7,.74,.64)
    const hair=i%3===1?0x804121:0x332824
    part(root,hair,0,2.32,-.03,.75,.21,.72)
    part(root,hair,-.29,2.15,-.05,.21,.32,.7)
    part(root,hair,0,2.02,-.29,.74,.5,.12)
    const arms:Group[]=[], legs:Group[]=[]
    for(const dir of [-1,1]){
      part(root,ink,dir*.15,1.97,.325,.064,.089,.036)
      const arm=new Group();arm.position.set(dir*.44,1.43,0)
      part(arm,shirt,0,-.22,0,.21,.46,.32)
      part(arm,skin,0,-.52,.07,.19,.3,.24)
      arms.push(arm);root.add(arm)
      const leg=new Group();leg.position.set(dir*.19,.77,0)
      part(leg,0x303e55,0,-.33,0,.29,.72,.35)
      part(leg,ink,0,-.69,.06,.3,.16,.47)
      legs.push(leg);root.add(leg)
    }
    const boss=seat.id==='@brain'
    root.scale.setScalar(boss?1.06:.81)
    root.position.set(x,.08,z)
    parent.add(root);actors.push({root,seat,x,z,f,index:i,arms,legs})
  }
  function lounge(){
    // Pool table, conversation pit, coffee island.
    for(const x of [-7.7,-4.5])for(const z of [2.75,4.27])box(wood,x,.53,z,.16,1,.16)
    box(0x71432b,-6.1,1.03,3.5,3.85,.32,1.98)
    box(0x25795c,-6.1,1.21,3.5,3.56,.08,1.74)
    for(let n=0;n<7;n++)box([0xf4dd9f,0xe43328,0x2f3e97][n%3],-7+n*.27,1.34,3.2+(n%3)*.24,.18,.18,.18,1)
    box(oak,-6,1.4,3.7,3.7,.05,.06,0,.21)
    box(0x956356,0,.048,3.42,6.15,.05,2.96,2)
    box(0xb45d3b,0,.72,2.46,4.75,1.3,.38)
    for(const x of [-1.5,0,1.5])box(0xebaf78,x,.45,2.98,1.44,.7,.97)
    for(const x of [-2.3,2.3])box(0x95634b,x,.56,2.94,.26,.95,1.28)
    box(0x403f3b,0,.43,4,.25,.8,.25,2)
    box(oak,0,.82,4,1.82,.12,1.2,2)
    box(wood,6,.6,3.62,4,1.16,1.02)
    box(0xf2e1bc,6,1.23,3.62,4.26,.12,1.19)
    box(ink,7.27,1.7,3.54,1.1,.84,.76)
    box(0xb0b7b4,7.27,1.78,3.96,.76,.41,.08)
    for(let n=0;n<5;n++)box(accent[n],4.5+n*.42,1.46,3.6,.25,.36,.25,2)
    plant(3.2,3.18);plant(-3.27,3.14)
  }
  function floor(f:number){
    const g=new Group();levels.push(g);campus.add(g)
    g.position.y=levelY(f)
    const list=view.seats.filter(a=>!f || Math.ceil(a.team/2)===f).slice(0,12)
    const active=list.some(a=>a.working)
    const light=view.night?(active||!f?0xffdda1:0xba9e81):0xbddae0
    box(stone,0,-.19,0,18.8,.37,10.8)
    box(0x433c3a,0,-.23,5.42,18.82,.21,.12)
    box(active?0x83ecc3:0xc4b7a7,0,-.05,5.45,18.82,.07,.12,3)
    for(let i=0;i<11;i++)box(i%2?0xd39e6b:0xd9ab78,0,.01,i*.94-4.73,18.18,.04,.93)
    box(0x865d48,0,2.02,-5,18.46,4.04,.24)
    for(let i=0;i<8;i++){
      const x=-7.88+i*2.25
      box(ink,x,2.2,-4.83,1.99,2.99,.13)
      box(light,x,2.2,-4.74,1.77,2.75,.04,3)
      box(ink,x,2.55,-4.7,1.88,.09,.05)
      box(ink,x,2.2,-4.7,.07,2.86,.05)
      box(wood,x,2.08,-4.65,.03,3.92,.04)
    }
    for(const side of [-1,1]){
      const wall=side*9.13
      box(stone,wall,.36,0,.4,.68,10.38)
      box(0x677b83,wall,2,0,.08,3.82,10.29,6)
      for(let i=0;i<=6;i++)box(0x36414b,wall,2.02,-5.12+i*1.7,.21,4.04,.15)
      for(const y of [.72,3.28,3.92])box(ink,wall,y,0,.22,.1,10.29)
      box(stone,wall,2,5.18,.34,4,.33)
      box(f?accent[(f*2-(side<0?1:0))%accent.length]:0x99bfb2,side*4.44,.043,-1.6,8.59,.023,5.89)
      plant(side*8.33,-4)
      for(const x of [side*3,side*7]){
        box(brass,x,3.8,-1,.03,.6,.03)
        box(ink,x,3.46,-1,.86,.24,.86,2)
        box(0xffdf99,x,3.32,-1,.77,.05,.77,3)
      }
    }
    if(f){
      box(0xa2c9ce,0,1.68,-1.9,.05,3.28,5.65,6)
      for(const z of [-4.59,.96])box(ink,0,1.68,z,.1,3.34,.1)
      box(ink,0,3.31,-1.81,.13,.09,5.61)
    }
    const seats=f?list:[{id:'@brain',team:0,working:active,color:'#4ee3b4',run:''},...list,
      {id:'@you',team:0,working:false,color:'#f6f0e5',run:''}]
    if(!f)box(wood,0,.97,-1.45,15.95,.18,1.94)
    const slots=[0,0]
    for(let i=0;i<Math.max(seats.length,f?12:7);i++){
      const a=seats[i]
      const preferred=a&&f?(a.team%2===1?0:1):i%2
      const side=slots[preferred]<6 ? preferred : 1-preferred
      const n=slots[side]++
      const x=f? (side?1:-1)*(1.6+2.7*(n%3)) : i===0?0:(i%2?1:-1)*(2.54*(1+Math.floor((i-1)/2)%3))
      const z=f?-3.36+2.78*(Math.floor(n/3)%2):i<7?-1.56:-3.55
      if(!f && a?.id==='@you'){person(g,a,-.36,.83,f,i);continue}
      if((f&&n<6)||!f)workstation(x,z,!!a?.working)
      if(a)person(g,a,x,a.id==='@brain'?-2.68:z+.95,f,i)
    }
    lounge()
    flush(g)
  }
  function grounds(){
    box(view.night?0x344c44:0x638356,0,-.91,33,165,1,132)
    // A second footpath, trees and lit bollards frame the street at narrow widths.
    box(0x908d85,0,-.36,20,65,.12,3)
    for(let i=-5;i<=5;i++){
      const x=i*5
      box(ink,x,.37,19,.15,1.57,.15)
      box(0xffde95,x,1.2,19,.3,.28,.3,3)
      box(wood,x,1,23,.31,2.84,.31)
      box(0x295244,x,2.44,23,3.9,3.6,3.9,1)
      box(0x427256,x+.35,3.39,23,2.95,2.64,2.8,1)
    }
    box(0x343a40,0,-.32,15,63,.07,7)
    for(let i=-4;i<5;i++)box(0xf2e7ca,i*5,-.26,15,2.8,.05,.16)
    box(0xb3b0a6,0,-.41,8.38,24,.18,6.17)
    box(0xad9c83,0,-.18,5.92,6,.28,1.25)
    box(0x37474b,0,3.51,5.75,5.85,.18,1.89)
    for(const x of [-2.7,2.7])box(brass,x,1.72,6.41,.13,3.54,.13)
    for(const x of [-1.24,1.24])box(0x9ccdd8,x,1.61,5.38,2.41,3.34,.09,6)
    for(const side of [-1,1]){
      for(let i=0;i<5;i++){
        const x=side*(11.3+i%2*2.1),z=8-i*4.5
        box(wood,x,.92,z,.31,2.42,.31)
        box(0x346147,x,2.59,z,2.45,3.84,2.45,1)
        box(0x62915c,x+.42,3.32,z,1.88,2.54,1.86,1)
      }
      box(ink,side*5,1.46,9,.15,3.74,.15)
      box(0xffebac,side*5,3.35,9,.54,.4,.54,3)
      box(ink,side*5,3.6,9,.7,.13,.7)
      box(wood,side*7.7,.44,8,2.55,.13,.77)
      for(const dx of [-1,1])box(ink,side*7.7+dx,.05,8,.13,.76,.61)
    }
    flush(land)
    const roof=new Group();roof.name='roof';roof.position.y=levelY(0)+H
    box(stone,0,-.1,0,18.87,.35,10.87)
    box(ink,0,.1,0,18.18,.14,10.14)
    for(let i=0;i<8;i++)box(0x3d525e,-6.25+i*1.78,.21,-2.2,1.68,.08,3.22)
    box(0xb3a28b,0,.18,5.39,18.85,.65,.16)
    flush(roof);campus.add(roof)
  }
  function clear(group:Object3D){
    group.traverse(node=>{if(node instanceof InstancedMesh)node.dispose()})
    group.clear()
  }
  function build(){
    clear(campus);clear(land);levels.length=actors.length=0
    sky.intensity=view.night?1.1:1.9
    sun.intensity=view.night?1.75:2.27
    rim.intensity=view.night?.59:.92
    for(let i=0;i<view.count;i++)floor(i)
    grounds()
  }
  const packet=new Group()
  part(packet,0xffedb3,0,0,0,1.07,.69,.11)
  part(packet,0xcb7946,0,0,.08,.39,.39,.03).rotation.z=pi/4
  scene.add(packet);packet.visible=false
  let flight=0,destination=0,scheduled=0,last=0,changed=0,slow=0,frames=0,lastTags=0,lastStats=0
  let width=1,height=1,disposed=false,first=true
  const position=new Vector3(),goal=new Vector3(),aim=new Vector3(),target=new Vector3(),v=new Vector3()
  let size=23,desired=23
  const eye=new Vector3()
  function frame(now:number){
    scheduled=0
    if(document.hidden||disposed||!width||!height)return
    const delta=now-last
    if(delta<1000/(quality===2?60:30)-1){schedule();return}
    // A continuous slow walkthrough can be slower than 270 ms per frame.
    // Ignore pauses between separate animations, including hidden windows.
    if(delta>65&&last>changed&&quality&&!motion.matches) {
      slow+=delta>160?4:1
      if(slow>=16){quality--;slow=0;resize()}
    }else slow=Math.max(0,slow-1)
    last=now
    const selected=view.floor, exterior=selected<0
    const floorHeight=levelY(selected),age=now-changed
    const moving=!motion.matches
    const progress=moving?Math.min(1,age/850):1
    const focus=actors.find(a=>a.f===selected&&a.seat.id===view.focus)
    const aspect=width/height
    const perspective=view.room? .56:1.75
    const tourAngle=view.tour&&moving?.42*Math.sin(now*.00042):.23
    if(exterior){
      target.set(0,view.count*H*.49,0)
      goal.set(.4,.31,1).normalize()
      desired=Math.max(23.4,(view.count*H+9.6)*aspect)
    }else {
      target.set(0,.99,.2)
      goal.set(tourAngle,perspective,1).normalize()
      desired=Math.max(22.8,aspect*(view.room?11.85:13.35))
    }
    if(focus){
      target.set(focus.root.position.x,1.38,focus.root.position.z)
      desired=Math.max(9.5,aspect*6.2)
    }
    const step=first||!moving?1:1-Math.exp(-Math.min(100,delta)/158)
    aim.lerp(target,step);position.lerp(goal,step);size+=(desired-size)*step
    eye.copy(position).normalize().multiplyScalar(67).add(aim)
    camera.position.copy(eye)
    camera.lookAt(aim)
    camera.left=-size*.5;camera.right=-camera.left;camera.top=size*.5/aspect;camera.bottom=-camera.top
    camera.updateProjectionMatrix()
    camera.updateMatrixWorld()
    land.visible=exterior
    campus.getObjectByName('roof')!.visible=exterior
    for(let f=0;f<levels.length;f++){
      levels[f].visible=exterior||f===selected
      levels[f].position.y=exterior?levelY(f):floorHeight*(1-progress)*(1-progress)
    }
    if(exterior){
      v.set(0,levelY(0),5.45).project(camera)
      const stride=H/Math.sqrt(1+.31*.31/(1+.4*.4))/size*width
      host.parentElement!.style.setProperty('--slab-top',((1-v.y)*height/2-stride/2)+'px')
      host.parentElement!.style.setProperty('--slab-size',(stride*view.count)+'px')
    }
    let active=false
    const roam=(!exterior||age<4400)&&moving
    for(const a of actors){
      if(!exterior && a.f!==selected)continue
      const {root,seat,index}=a
      const work=seat.working||seat.id==='@brain'||seat.id==='@you'
      active ||=seat.working
      const pace=now*.00048+index*1.73
      const seated=work
      const dx=work?a.x:(Math.sin(pace)*5.5)
      const dz=work?a.z:1.66+.25*Math.cos(pace*2)
      root.position.x+=((work?dx:roam?dx:root.position.x)-root.position.x)*step
      root.position.z+=((work?dz:roam?dz:root.position.z)-root.position.z)*step
      root.position.y=seated?.17:.055
      root.rotation.y=seated?(a.seat.id==='@brain'?0:pi):Math.cos(pace)*1.2
      const walk=roam?Math.sin(now*.0068+index)*.49:0
      const type=seat.working&&moving?Math.sin(now*.014+index)*.15:0
      a.arms[0].rotation.x=seated?-1.09+type:walk
      a.arms[1].rotation.x=seated?-1.09-type:-walk
      a.legs[0].rotation.x=seated?-1.04:-walk
      a.legs[1].rotation.x=seated?-1.04:walk
    }
    const t=(now-flight)/2000
    packet.visible=!!flight&&moving&&exterior&&t>=0&&t<1
    if(packet.visible) {
      packet.position.set(3.74*Math.sin(t*pi),levelY(0)+2.1-t*destination*H,6.34)
      packet.rotation.z=.3*Math.sin(t*2*pi)
    }
    if(first||now-lastTags>110||!moving){
      lastTags=now
      const result:Tag[]=[]
      if(!exterior)for(const a of actors)if(a.f===selected && (!focus||a===focus)){
        v.copy(a.root.position);v.y+=levels[selected].position.y+(a.seat.id==='@brain'?2.96:2.16);v.project(camera)
        if(Math.abs(v.x)<.97&&Math.abs(v.y)<.96){
          placeLabel(result,a.seat.id,(v.x+1)*width/2,(1-v.y)*height/2,width,height)
        }
      }
      if(!exterior||first||age<220)tags(result)
    }
    renderer.render(scene,camera)
    if (++frames===1||now-lastStats>=900){
      canvas.dataset.frames=String(frames);canvas.dataset.quality=styles[quality];lastStats=now
      canvas.setAttribute('aria-label','3D office · '+frames+' frames · '+styles[quality]+(moving?'':' · reduced motion'))
    }
    first=false
    if(moving&&(packet.visible||progress<1||age<1800||view.tour||active||(!exterior&&actors.some(a=>a.f===selected&&!a.seat.working))))schedule()
  }
  function schedule(){
    if(!scheduled&&!disposed&&!document.hidden)scheduled=requestAnimationFrame(frame)
  }
  function resize(){
    width=host.clientWidth;height=host.clientHeight
    renderer.setPixelRatio(Math.min(devicePixelRatio,[.8,1.2,1.65][quality]))
    if(width&&height)renderer.setSize(width,height,false)
    schedule()
  }
  const ray=new Raycaster(),mouse=new Vector2()
  function clicked(e:MouseEvent){
    const rect=canvas.getBoundingClientRect()
    mouse.set(((e.clientX-rect.left)/width)*2-1,1-((e.clientY-rect.top)/height)*2)
    ray.setFromCamera(mouse,camera)
    if(view.floor>=0){
      for(const a of actors)if(a.f===view.floor&&ray.intersectObject(a.root,true).length){
        if(!a.seat.id.startsWith('@'))pick(a.f,a.seat.id)
        return
      }
    } else {
      const hit=ray.intersectObjects(levels,true)[0]
      if(hit)pick(levels.indexOf(hit.object.parent as Group))
    }
  }
  const observer=new ResizeObserver(resize)
  observer.observe(host)
  canvas.addEventListener('click',clicked)
  document.addEventListener('visibilitychange',schedule)
  motion.addEventListener('change',schedule)
  build();resize();changed=performance.now()
  return {
    update(next){
      const fresh=next.seats.find(a=>a.working&&a.run&&!view.seats.some(b=>b.run===a.run&&b.working))
      if(fresh){flight=performance.now();destination=Math.ceil(fresh.team/2)}
      const rebuild=next.night!==view.night||next.count!==view.count||JSON.stringify(next.seats)!==JSON.stringify(view.seats)
      view=next
      if(rebuild)build()
      changed=performance.now()
      schedule()
    },
    dispose(){
      disposed=true;observer.disconnect();cancelAnimationFrame(scheduled)
      document.removeEventListener('visibilitychange',schedule)
      motion.removeEventListener('change',schedule)
      canvas.removeEventListener('click',clicked);clear(scene)
      shapes.forEach(g=>g.dispose());palette.forEach(m=>m.dispose())
      flat.dispose();glow.dispose();glass.dispose()
      renderer.dispose();renderer.forceContextLoss();canvas.remove()
    }
  }
}
