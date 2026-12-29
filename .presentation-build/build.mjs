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
// Cover
{
 const s=deck.slides.add();s.background.fill=C.navy;
 shape(s,'rect',72,126,52,5,C.mint);
 txt(s,'DISTRIBUTED SYSTEMS',72,74,520,30,17,C.mint,true);
 txt(s,'Raft-Based\nKey-Value Store',72,178,665,174,58,C.white,true);
 txt(s,'Design and implementation',72,380,630,45,26,'#B6CAD7');
 txt(s,'Project presentation',72,608,480,32,18,'#B6CAD7');
 // Three replicas connected by a shared log
 const pts=[[926,211],[806,434],[1053,434]];
 for(const [a,b] of [[0,1],[0,2],[1,2]]) line(s,...pts[a],...pts[b],'#277B83',3);
 for(let i=0;i<3;i++){
  const [x,y]=pts[i];shape(s,'ellipse',x-57,y-57,114,114,'#173D4E','#277B83',2);
  shape(s,'ellipse',x-39,y-39,78,78,i===0?C.mint:C.teal);
  txt(s,String(i+1),x-35,y-33,70,66,31,i===0?C.navy:C.white,true,'center');
 }
 txt(s,'THREE REPLICAS',817,530,300,30,16,'#B6CAD7',true,'center');
 note(s,'Introduce the project as a small replicated key-value store. Explain that the class presentation will follow one operation through the cluster and then look at recovery.');
}
// Problem
{
 const s=base(2,'Why replicate a key-value store?','The problem');
 txt(s,'A single process can fail. Multiple copies help only if they agree on updates.',72,190,1100,62,27,C.muted);
 item(s,'01','Ordering','Concurrent writes need a shared order.',72,294,560);
 item(s,'02','Failure','A new leader must preserve committed changes.',72,410,560);
 item(s,'03','Retries','A lost response can make a write’s outcome unclear.',72,526,560);
 shape(s,'roundRect',724,298,440,258,C.navy);
 txt(s,'The goal',758,326,360,42,25,C.mint,true);
 txt(s,'One consistent history\nacross replicas',758,383,365,104,32,C.white,true);
 note(s,'Use two writes to the same key as an example. If replicas apply them in different orders, they can end up with different values. A shared committed log resolves the ordering question.');
}
// Objectives
{
 const s=base(3,'Project objectives','Overview');
 const data=[['01','Elect a leader','Choose a coordinator for each term.'],['02','Replicate writes','Commit commands with a majority.'],['03','Serve consistent reads','Confirm leadership before reading.'],['04','Recover after crashes','Reload durable state and replay the log.']];
 data.forEach((d,i)=>{let x=72+(i%2)*575,y=207+Math.floor(i/2)*205;item(s,...d,x,y,535);line(s,x,y+145,x+520,y+145,C.line,2);});
 note(s,'These objectives define the project scope. The implementation also includes request IDs so a client can safely retry a write whose response was lost.');
}
// Architecture
{
 const s=base(4,'System architecture','Design');
 stage(s,72,277,220,'Client','CLI / library');arrow(s,310,313);
 stage(s,365,277,240,'Leader','HTTP + Raft',true);
 line(s,605,323,685,323,C.teal,3);line(s,685,258,685,390,C.teal,3);
 line(s,685,258,752,258,C.teal,3);line(s,685,390,752,390,C.teal,3);
 stage(s,752,213,330,'Follower 1','Replicated log');stage(s,752,345,330,'Follower 2','Replicated log');
 txt(s,'Local state',365,418,240,32,21,C.teal,true,'center');
 txt(s,'KV map and disk file',338,452,294,40,20,C.muted,false,'center');
 txt(s,'Each node keeps a log and applies committed entries in order.',72,556,1080,48,25,C.ink,true);
 note(s,'The HTTP server routes client requests and Raft messages. The leader coordinates replication. Every node has its own log, local key-value map and persisted Raft state. The diagram simplifies the two-way RPC exchanges.');
}
// Election
{
 const s=base(5,'How leader election works','Raft consensus');
 txt(s,'A timeout starts an election in a new term.',72,188,1090,48,25,C.muted);
 stage(s,72,280,300,'Follower','Waits for heartbeats');arrow(s,397,318,50);
 stage(s,470,280,300,'Candidate','Requests votes');arrow(s,795,318,50);
 stage(s,870,280,300,'Leader','Wins a majority',true);
 shape(s,'rect',72,470,1098,92,C.pale);
 txt(s,'3 nodes',96,488,230,54,28,C.teal,true);
 txt(s,'2 votes are enough to elect a leader',337,488,760,54,26,C.ink,true);
 note(s,'A candidate increments its term and votes for itself. In a three-node cluster it needs one more vote. Voters check log freshness. Randomized timeouts reduce simultaneous elections. A higher term causes a node to step down.');
}
// write
{
 const s=base(6,'A write commits after replication','Raft consensus');
 txt(s,'Example request   set("city", "Lahore")',72,190,1100,46,25,C.teal,true);
 const labels=[['1. Append','Leader logs write'],['2. Replicate','Peers store entry'],['3. Commit','Majority agrees'],['4. Apply','Update KV map']];
 labels.forEach((d,i)=>{let x=72+i*291;stage(s,x,294,248,...d,i===3);if(i<3)arrow(s,x+255,331,28);});
 txt(s,'The client receives success after the committed entry is applied.',72,493,1100,62,26,C.ink,true);
 note(s,'Walk left to right. An appended entry can still be uncommitted. The leader tracks replication and commits an eligible current-term entry once a majority has it. Application then resolves the client’s write request.');
}
// read
{
 const s=base(7,'Reads confirm current leadership','Consistency');
 txt(s,'ReadIndex-style barrier',72,201,580,46,28,C.teal,true);
 item(s,'01','Confirm a current-term commit','The leader must establish its term.',72,267,650);
 item(s,'02','Check a majority','Heartbeat replies confirm leadership.',72,380,650);
 item(s,'03','Wait for application','Read after reaching the recorded index.',72,493,650);
 shape(s,'roundRect',795,265,370,286,C.navy);
 txt(s,'No quorum?',824,305,314,56,30,C.mint,true);
 txt(s,'The read returns an unavailable response.',824,380,306,114,25,C.white);
 note(s,'A former leader may still have a local copy of the data. The read barrier requires a current-term committed entry, a majority confirmation and application through the recorded index. If confirmation fails, the read cannot complete successfully.');
}
// recovery
{
 const s=base(8,'Recovery uses the persisted log','Persistence');
 txt(s,'Saved to disk',72,212,490,44,28,C.teal,true);
 txt(s,'Current term\nVoted-for node\nFull log',72,270,470,172,30,C.ink,true);
 line(s,625,216,625,550,C.line,2);
 txt(s,'Rebuilt after restart',688,212,500,44,28,C.teal,true);
 txt(s,'Commit and applied positions\nKey-value map\nRequest results',688,270,490,172,26,C.ink,true);
 txt(s,'Committed entries are replayed as the node learns the commit position.',72,565,1120,48,22,C.muted);
 note(s,'The state file is written to a temporary file, flushed and renamed. On restart, the node loads its term, vote and log. The commit position is learned again, and committed entries rebuild the map and deduplication results.');
}
// client
{
 const s=base(9,'Client behavior during failover','Client experience');
 item(s,'01','Contact a node','The client starts with a known leader or tries a configured node.',72,218,1100);
 item(s,'02','Follow the leader hint','A follower can return HTTP 409 with the leader ID.',72,343,1100);
 item(s,'03','Retry writes consistently','The client reuses the same request ID across attempts.',72,468,1100);
 note(s,'Explain why the same request ID matters if a response is lost after commitment. The replicated state machine caches the result. The client has a deadline and backoff, so retries are bounded.');
}
// testing
{
 const s=base(10,'What the tests cover','Evaluation');
 txt(s,'24',72,226,290,130,100,C.teal,true);
 txt(s,'passing tests in the\nrecorded project run',72,365,340,84,24,C.muted);
 line(s,440,215,440,554,C.line,2);
 const rows=[['5','Key-value'],['4','Integration'],['7','Storage'],['5','Persistence'],['3','Crash recovery']];
 rows.forEach(([n,l],i)=>{let y=212+i*68;txt(s,n,500,y,65,48,25,C.teal,true);txt(s,l,575,y,530,48,25,C.ink,true);line(s,500,y+57,1145,y+57,C.line,1);});
 txt(s,'Source: project engineering report, recorded Windows run',72,596,1100,34,17,C.muted);
 note(s,'The project report records 24 passes and zero failures on Node.js v24.13.0 on Windows. Crash tests include conflicting uncommitted entries, repeated failover and a lagging node. These are functional tests, not performance measurements.','REPORT.md, section 6, Testing');
}
// limits
{
 const s=base(11,'Current limitations','Evaluation');
 item(s,'01','Full-log rewrites','Disk work grows as the log grows. Compaction is future work.',72,215,1100);
 item(s,'02','Fixed membership','The cluster uses three configured nodes.',72,335,1100);
 item(s,'03','Test coverage','Process crashes do not cover every network or power failure.',72,455,1100);
 note(s,'The implementation is a compact educational project. Snapshotting and incremental persistence could reduce the cost of long logs. Additional workload and failure experiments would be needed to characterize production behavior.');
}
// close
{
 const s=deck.slides.add();s.background.fill=C.navy;
 txt(s,'CONCLUSION',72,76,850,30,17,C.mint,true);
 txt(s,'A replicated store with\na recoverable history',72,154,1110,150,52,C.white,true);
 line(s,72,340,1208,340,'#315166',2);
 txt(s,'Raft coordinates the log. The state machine applies committed commands.',72,371,1080,70,27,'#C2D3DF');
 txt(s,'Questions?',72,536,710,72,40,C.mint,true);
 note(s,'Summarize the key idea: the committed log determines the state that replicas reconstruct. Invite questions about elections, the read barrier or the crash demonstration.');
}
await fs.mkdir('.presentation-build/previews',{recursive:true});
for(const [i,s] of deck.slides.items.entries()){
 try {const png=await deck.export({slide:s,format:'png',scale:0.75});await fs.writeFile('.presentation-build/previews/'+String(i+1).padStart(2,'0')+'.png',new Uint8Array(await png.arrayBuffer()));}
 catch(e){console.warn('Preview failed',i+1,String(e));}
}
const pptx=await PresentationFile.exportPptx(deck);
await pptx.save('.presentation-build/draft.pptx');
