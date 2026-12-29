import fs from 'node:fs/promises';
import { Presentation, PresentationFile } from '@oai/artifact-tool';
const deck=Presentation.create({slideSize:{width:1280,height:720}});
const C={navy:'#101E33',dark:'#14253D',teal:'#007F83',mint:'#52D6C3',paper:'#F5F7F6',ink:'#16263C',muted:'#50647A',line:'#CCD8DC',white:'#FFFFFF',pale:'#DDF2EF',gold:'#E9AE53'};
const none={style:'solid',fill:'none',width:0};
function shape(s,g,x,y,w,h,fill,stroke='none',sw=0,rot=0){
 return s.shapes.add({geometry:g,position:{left:x,top:y,width:w,height:h,rotation:rot},fill,line:{style:'solid',fill:stroke,width:sw}});
}
function txt(s,t,x,y,w,h,size,color=C.ink,bold=false,align='left'){
 const a=s.shapes.add({name:t.slice(0,45),geometry:'textbox',position:{left:x,top:y,width:w,height:h},fill:'none',line:none});
 a.text=t;a.text.style={typeface:'Arial',fontSize:(Math.round(size*0.75*2)/2)+'pt',color,bold,alignment:align,verticalAlignment:'middle',insets:0,autoFit:'none'};return a;
}
function line(s,x1,y1,x2,y2,color=C.line,width=2){
 let dx=x2-x1,dy=y2-y1,len=Math.hypot(dx,dy),ang=Math.atan2(dy,dx)*180/Math.PI;
 return shape(s,'rect',(x1+x2-len)/2,(y1+y2-width)/2,len,width,color,'none',0,ang);
}
function note(s,t,source='README.md and REPORT.md, project documentation'){
 s.speakerNotes.text='Notes\n'+t+'\n\nSources\n'+source;
}
function base(k,title,section){
 const s=deck.slides.add();s.background.fill=C.paper;
 txt(s,section.toUpperCase(),72,39,850,24,15,C.teal,true);
 txt(s,title,72,78,1136,64,42,C.ink,true);
 line(s,72,160,1208,160,C.line,2);
 line(s,72,660,1208,660,C.line,1);
 txt(s,'RAFT KV STORE',72,670,320,22,13,C.muted,true);
 txt(s,String(k).padStart(2,'0'),1144,670,64,22,14,C.muted,false,'right');
 return s;
}
function node(s,x,y,label,active=false,r=48){
 shape(s,'ellipse',x-r,y-r,2*r,2*r,active?C.teal:C.white,active?C.teal:C.line,3);
 txt(s,label,x-r,y-r,2*r,2*r,23,active?C.white:C.ink,true,'center');
}
function item(s,n,title,desc,x,y,w){
 txt(s,n,x,y,50,42,23,C.teal,true);
 txt(s,title,x+62,y,w-62,38,26,C.ink,true);
 txt(s,desc,x+62,y+42,w-62,62,21,C.muted);
}
function stage(s,x,y,w,label,sub,active=false){
 shape(s,'roundRect',x,y,w,94,active?C.teal:C.white,active?C.teal:C.line,2);
 txt(s,label,x+12,y+9,w-24,38,24,active?C.white:C.ink,true,'center');
 txt(s,sub,x+10,y+48,w-20,33,17,active?C.white:C.muted,false,'center');
}
function arrow(s,x,y,w=36){shape(s,'rightArrow',x,y,w,18,C.teal);}
{
 const s=deck.slides.add();s.background.fill=C.navy;
 txt(s,'DISTRIBUTED SYSTEMS',72,74,520,30,15,C.mint,true);
 shape(s,'rect',72,126,52,5,C.mint);
 txt(s,'Raft-Based\nKey-Value Store',72,178,665,174,58,C.white,true);
 txt(s,'Project design and methodology',72,380,650,45,26,'#B6CAD7');
 txt(s,'Class presentation',72,608,480,32,18,'#B6CAD7');
 const pts=[[926,211],[806,434],[1053,434]];
 for(const [a,b] of [[0,1],[0,2],[1,2]])line(s,...pts[a],...pts[b],'#277B83',3);
 pts.forEach(([x,y],i)=>{
  shape(s,'ellipse',x-57,y-57,114,114,'#173D4E','#277B83',2);
  shape(s,'ellipse',x-39,y-39,78,78,i===0?C.mint:C.teal);
  txt(s,String(i+1),x-35,y-33,70,66,31,i===0?C.navy:C.white,true,'center');
 });
 txt(s,'THREE REPLICAS',817,530,300,30,16,'#B6CAD7',true,'center');
 note(s,'Introduce the three-node key-value store and the role of Raft in coordinating updates.');
}
{
 const s=base(2,'Problem statement','Gap and solution');
 txt(s,'GAP',72,212,500,44,24,C.teal,true);
 txt(s,'Replicas can diverge',72,270,510,54,32,C.ink,true);
 txt(s,'Failures and concurrent writes make it difficult to keep every copy consistent.',72,337,510,110,25,C.muted);
 arrow(s,615,348,48);
 txt(s,'SOLUTION',720,212,470,44,24,C.teal,true);
 txt(s,'Raft consensus',720,270,470,54,32,C.ink,true);
 txt(s,'Elect a leader and commit an ordered log through a majority.',720,337,470,110,25,C.muted);
 note(s,'Explain how two writes to the same key can produce different results if replicas apply them in different orders. Raft establishes a committed order.');
}
{
 const s=base(3,'Project objectives','Objectives');
 const d=[['01','Elect a leader','Coordinate requests within a term.'],['02','Replicate changes','Commit writes through a majority.'],['03','Provide consistent reads','Confirm leadership before reading.'],['04','Recover after crashes','Restore state from the durable log.']];
 d.forEach((v,i)=>{let x=72+(i%2)*575,y=210+Math.floor(i/2)*200;item(s,...v,x,y,535);line(s,x,y+145,x+520,y+145,C.line,2);});
 note(s,'Describe the four goals and connect each to the operation or failure it addresses.');
}
{
 const s=base(4,'Project scope','Scope');
 txt(s,'Included',72,207,515,48,29,C.teal,true);
 txt(s,'Three Node.js replicas\n\nSet, get and delete over HTTP\n\nLocal persistence and client retries',72,268,540,258,25,C.ink);
 line(s,630,214,630,547,C.line,2);
 txt(s,'Outside the scope',687,207,510,48,29,C.teal,true);
 txt(s,'Dynamic cluster membership\n\nLog compaction and snapshots\n\nTransactions and range queries',687,268,510,258,25,C.ink);
 note(s,'The project is a fixed three-node educational implementation. Its interface supports individual key operations.');
}
{
 const s=base(5,'Methodology: system architecture','Design');
 stage(s,72,290,220,'Client','CLI / library');arrow(s,310,328);
 stage(s,365,290,240,'Leader','HTTP + Raft',true);
 line(s,605,337,685,337,C.teal,3);line(s,685,272,685,404,C.teal,3);
 line(s,685,272,752,272,C.teal,3);line(s,685,404,752,404,C.teal,3);
 stage(s,752,225,330,'Follower 1','Replicated log');stage(s,752,357,330,'Follower 2','Replicated log');
 txt(s,'Each node stores a log and applies committed commands.',72,550,1110,54,25,C.ink,true);
 note(s,'The leader coordinates replication. Each node maintains its own state machine and durable Raft state.');
}
{
 const s=base(6,'Methodology: write flow','Consensus technique');
 txt(s,'Example: set a key to a value',72,194,1100,46,25,C.teal,true);
 const d=[['1. Append','Leader logs write'],['2. Replicate','Peers store entry'],['3. Commit','Majority agrees'],['4. Apply','Update KV map']];
 d.forEach((v,i)=>{let x=72+i*291;stage(s,x,292,248,...v,i===3);if(i<3)arrow(s,x+255,330,28);});
 txt(s,'Acknowledge the write after the committed entry is applied.',72,490,1110,65,26,C.ink,true);
 note(s,'Walk through the flow. An appended entry may remain uncommitted. A current-term entry needs a majority before the leader advances its commit index.');
}
{
 const s=base(7,'Methodology: election and recovery','Consensus technique');
 stage(s,72,220,300,'Follower','Wait for heartbeat');arrow(s,397,258,50);
 stage(s,470,220,300,'Candidate','Request votes');arrow(s,795,258,50);
 stage(s,870,220,300,'Leader','Win a majority',true);
 txt(s,'After a crash',72,392,325,45,27,C.teal,true);
 txt(s,'Reload term, vote and log. Replay committed entries as the node catches up.',72,448,1100,85,26,C.ink);
 note(s,'In a three-node cluster a candidate needs two votes. On restart, the node reloads durable state and learns the committed position.');
}
{
 const s=base(8,'Languages and tools','Implementation');
 const d=[['01','Node.js and JavaScript','Server, Raft core and key-value state machine.'],['02','HTTP and JSON','Client API and messages between replicas.'],['03','File storage and node:test','Atomic JSON state files and automated tests.']];
 d.forEach((v,i)=>item(s,...v,72,218+i*125,1100));
 note(s,'The project uses Node.js built-in modules. State is saved to local JSON files, and the built-in test runner executes the automated suites.');
}
{
 const s=base(9,'Expected outcomes','Project outcomes');
 txt(s,'A working replicated key-value store',72,205,1100,60,32,C.teal,true);
 const d=[['01','Consistent updates','Replicas apply committed writes in order.'],['02','Recovery','A new leader can take over after a crash.'],['03','Safe retries','Repeated request IDs avoid duplicate mutations.']];
 d.forEach((v,i)=>item(s,...v,72,285+i*98,1100));
 note(s,'The project report records 24 passing tests covering the state machine, integration, storage, persistence and crashes. Explain that the tests cover selected scenarios and do not establish performance under all workloads.','REPORT.md, section 6, Testing');
}
await fs.mkdir('.presentation-build/revised-previews',{recursive:true});
for(const [i,s] of deck.slides.items.entries()){
 const png=await deck.export({slide:s,format:'png',scale:0.75});
 await fs.writeFile('.presentation-build/revised-previews/'+String(i+1).padStart(2,'0')+'.png',new Uint8Array(await png.arrayBuffer()));
}
const pptx=await PresentationFile.exportPptx(deck);
await pptx.save('.presentation-build/revised.pptx');
