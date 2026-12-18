"use strict";
const el=id=>document.getElementById(id);
const id=()=>crypto.randomUUID().replaceAll("-","");
const routeId=new URLSearchParams(location.search).get("run");
const rid=/^[a-f0-9]{32}$/.test(routeId)?routeId:null;
const endpoint="/runs/"+rid;
let csrf="", current, timer, lastScience, lastTurns;
function add(parent,tag,text,cls){
  const node=document.createElement(tag);
  if(text!==undefined)node.textContent=text;
  if(cls)node.className=cls;
  parent.append(node);
  return node;
}
function error(message){
  el("error").hidden=!message;
  el("error").textContent=message;
  if(message)el("error").scrollIntoView();
}
async function api(url,body){
  const result=await fetch("."+url,body?{method:"POST",headers:{"Content-Type":"application/json","X-Merit":"1","X-MERIT-CSRF":csrf},body:JSON.stringify(body)}:{});
  if(result.status===401){location.reload();throw Error("Sign in again.");}
  const value=await result.json();
  if(!result.ok)throw Error(typeof value.detail==="string"?value.detail:"Check the question and input lengths.");
  return value;
}
function refs(parent,links){
  for(const ref of links||[]){
    const box=add(parent,"div",undefined,"ref");
    const link=add(box,"a","W"+ref.work_id);
    link.href="https://openalex.org/W"+ref.work_id;
    link.target="_blank";link.rel="noreferrer";
    add(box,"small"," · "+ref.relationship);
    add(box,"p",ref.statement);
    add(box,"q",ref.excerpt);
  }
}
function detail(parent,title){
  const d=add(parent,"details");
  add(d,"summary",title);
  return d;
}
function renderScience(s){
  const body=el("findings"),sources=el("sources"),methods=el("methods");
  body.replaceChildren();sources.replaceChildren();methods.replaceChildren();
  if(s.error)add(body,"p",s.error,"bad");
  if(current.can_retry_native){
    const names={direct:"Direct",cosci:"CoSci",robin:"Robin",sakana:"Sakana"};
    const pending=Object.keys(names).filter(k=>!s.native[k].validated);
    add(body,"h2","Generation stopped before community review");
    add(body,"p","Retry uses the saved evidence and keeps validated proposals. New calls count toward this run’s budget. Community review starts once all four proposals validate.");
    const button=add(body,"button","Retry "+pending.map(k=>names[k]).join(", "));
    button.onclick=async()=>{
      button.disabled=true;
      try{await api(endpoint+"/retry-native",{});await refresh();}
      catch(e){error(e.message);button.disabled=false;}
    };
  }
  if(s.synthesis){
    const box=add(body,"article",undefined,"card"),v=s.synthesis;
    add(box,"p","Hypothesis only","eyebrow");
    add(box,"h2","Community synthesis");
    for(const [key,title] of Object.entries({hypothesis:"Hypothesis",mechanism:"Mechanism",predicted_outcome:"Prediction",falsification_test:"Falsification test",assumptions:"Assumptions",evidence_gaps:"Unresolved questions"})){
      add(box,"h3",title);
      add(box,"p",Array.isArray(v[key])?v[key].join("\n")||"None reported":v[key]);
    }
    refs(box,v.evidence_links);
  }
  if(s.hypotheses){
    add(body,"h2","Blind proposals");
    for(const [alias,v] of Object.entries(s.hypotheses)){
      add(detail(body,"Hypothesis "+alias),"p",v.hypothesis);
    }
  }else if(s.state==="NEEDS_EVIDENCE"){
    add(body,"h2","Generation paused after evidence review");
    add(body,"p",s.papers?.length?"The reviewer found too little support for the question as framed. The four generators have not run. The gaps below describe this sample of abstracts only.":"No eligible sources were retained. Try different OpenAlex search terms in a new investigation.");
    if(current.can_chat){
      add(body,"p","Ask the coordinator which comparisons the retained sources support, or revise the question and search in a new investigation.");
      add(add(body,"p"),"a","Discuss these sources").href="#thread";
    }
    const refine=add(body,"button","Refine in a new investigation");
    refine.onclick=()=>location.assign("./?refine="+rid);
  }else if(!s.error){
    add(body,"h2","Investigation in progress");
    add(body,"p","You can reload this page. Progress is saved on this host.");
  }
  if(s.stages?.length){
    add(body,"h3","Community record");
    for(const {stage,output} of s.stages){
      if(stage.includes("synthesis"))continue;
      const box=detail(body,stage.replaceAll("_"," ").replaceAll("-"," · "));
      for(const review of output.reviews||[]){
        add(box,"h3","On hypothesis "+review.target);
        add(box,"p",review.critique);
        add(box,"p","Test — "+review.test);
        refs(box,review.evidence_links);
      }
      for(const [k,v] of Object.entries(output)){
        if(!["reviews","evidence_links"].includes(k))add(box,"p",k.replaceAll("_"," ")+" — "+(Array.isArray(v)?v.join(", "):v));
      }
      refs(box,output.evidence_links);
    }
  }
  if(s.gaps?.length){add(body,"h3","Evidence limits");for(const gap of s.gaps)add(body,"p",gap);}
  add(sources,"h2","Evidence");
  add(sources,"p",s.candidates===undefined?"Searching OpenAlex…":s.candidates+" candidates · "+(s.papers?s.papers.length+" retained":s.error?"Review failed":"Reviewing abstracts…"));
  for(const paper of s.papers||[]){
    const d=detail(sources,paper.title);
    const a=add(d,"a","W"+paper.work_id+" · "+paper.year);
    a.href=paper.source;a.rel="noreferrer";a.target="_blank";
    add(d,"p",paper.evidence.role+" · "+paper.evidence.stance);
    add(d,"q",paper.evidence.excerpt);
  }
  if(s.evidence_sha256)add(sources,"small","BM25 · SHA-256 "+s.evidence_sha256);
  add(methods,"h2","Native generators");
  for(const name of ["direct","cosci","robin","sakana"]){
    const record=s.native?.[name];
    const line=add(methods,"div",undefined,"row");
    add(line,"b",({direct:"Direct",cosci:"CoSci",robin:"Robin",sakana:"Sakana"})[name]);
    add(line,"small",record?(record.validated?"Validated · "+record.usage.attempts+(record.usage.attempts===1?" call":" calls"):record.error):s.state==="GENERATING"?"Running":"—");
  }
}
async function refresh(){
  clearTimeout(timer);
  try{
    current=await api(endpoint);
    error("");
    const {science:s,turns,receipt}=current;
    el("run").hidden=false;
    if(el("briefText").textContent!==current.question){
      const text=current.question;
      const long=text.length>240;
      const first=text.split(/\r?\n/)[0].replace(/^#+\s*/,"").trim();
      el("title").textContent=long?(first.length>180?first.slice(0,177)+"…":first||"Research brief"):text;
      el("brief").hidden=!long;
      el("briefText").textContent=text;
    }
    el("scope").hidden=!current.pilot;
    el("pilotText").textContent=current.pilot||"";
    el("meta").textContent=current.protocol+" · "+(receipt.focus==="algorithms"?"Algorithms and systems":"Materials")+" · Run "+rid;
    el("state").textContent=s.state.replaceAll("_"," ");
    const stage=s.state==="COMMUNITY"?s.progress:null;
    el("progress").textContent=(stage?stage.phase+" · "+stage.completed_stages+"/"+stage.total_stages+" · ":"")+receipt.usage.known_tokens+" recorded tokens";
    if(lastScience!==JSON.stringify(s)){renderScience(s);lastScience=JSON.stringify(s);}
    el("thread").hidden=!current.can_chat&&!turns.length;
    el("threadId").textContent="Thread "+current.thread_id;
    el("follow").hidden=!current.can_chat;
    const pending=turns.some(t=>["PENDING","INFERENCE_STARTED"].includes(t.state));
    el("follow").querySelector("button").disabled=pending;
    if(lastTurns!==JSON.stringify(turns)){
      el("messages").replaceChildren();
      for(const t of turns){
        add(el("messages"),"p",t.text,"ask");
        add(el("messages"),"small",t.state==="ANSWERED"?"Coordinator":t.state==="FAILED"?"Failed · "+t.error:"Saved · Preparing answer…");
        if(t.answer)add(el("messages"),"p",t.answer,"answer");
        refs(el("messages"),t.evidence_links);
      }
      lastTurns=JSON.stringify(turns);
    }
    if(pending||["QUEUED","RETRIEVING","REVIEWING_EVIDENCE","GENERATING","COMMUNITY"].includes(s.state))timer=setTimeout(refresh,1200);
  }catch(e){error(e.message);timer=setTimeout(refresh,5000);}
}
function bind(form,url,values,success){
  let last,key;
  el(form).onsubmit=async event=>{
    event.preventDefault();
    const button=event.target.querySelector("button");
    button.disabled=true;error("");
    const data=values();
    if(JSON.stringify(data)!==last){last=JSON.stringify(data);key=id();}
    try{
      const result=await api(url,{...data,request_id:key});
      last=null;
      await success(result);
    }catch(e){error(e.message);button.disabled=false;}
  };
}
async function init(){
  const cfg=await api("/config");
  csrf=cfg.csrf;
  el("logout").hidden=!cfg.gateway;
  el("logout").onclick=async()=>{
    const response=await fetch("/api/workspace/v1/auth/logout",{method:"POST",headers:{"Content-Type":"application/json","X-MERIT-CSRF":csrf},body:"{}"});
    if(response.ok||response.status===401)location.replace("./");
    else error("MERIT sign-out failed. Please try again.");
  };
  el("model").textContent=(cfg.backend==="live"?"Gemini · ":"TEST FIXTURE · ")+cfg.model;
  for(const r of cfg.runs)el("history").add(new Option(r.question.slice(0,72),r.id));
  el("history").onchange=e=>location.assign(e.target.value?"./?run="+e.target.value:"./");
  if(!rid){
    const from=new URLSearchParams(location.search).get("refine");
    const prior=from&&/^[a-f0-9]{32}$/.test(from)?await api("/runs/"+from):null;
    el("start").hidden=false;
    const question=el("question"),search=el("search");
    const pilot=el("pilot");
    pilot.value=prior?.pilot||"";
    pilot.oninput=()=>{
      const n=Array.from(pilot.value.trim()).length;
      pilot.setCustomValidity(n>1000?"Shorten the pilot question to 1,000 characters.":n&&n<3?"Enter at least three characters.":"");
    };
    question.value=prior?.question??cfg.question;search.value=prior?.search??cfg.search;
    if(prior){
      el("focus").value=prior.receipt.focus;
      const hint=document.createElement("p");
      hint.textContent="This copy leaves the original run unchanged. Keep the brief and enter one testable comparison in Pilot question. Update the search terms to match. Run investigation starts a fresh evidence review.";
      el("investigate").prepend(hint);
    }
    // Preserve the entire paste. Prevent submission instead of clipping the brief.
    function checkBrief(){
      const n=Array.from(question.value).length,limit=cfg.question_limit||2000;
      const over=n>limit;
      el("count").textContent=n.toLocaleString()+" / "+limit.toLocaleString();
      el("count").classList.toggle("over",over);
      question.setCustomValidity(over?"Shorten the brief by "+(n-limit)+" characters.":"");
      question.rows=n>500?12:5;
      el("briefHint").hidden=n<=500||!!search.value.trim();
    }
    question.oninput=()=>{if(!prior&&search.value===cfg.search)search.value="";checkBrief();};
    search.oninput=checkBrief;
    checkBrief();
    for(const k of Object.keys(cfg.levels))el("level").add(new Option(k,k));
    el("level").value=prior?.protocol??"C1";
    el("level").onchange=()=>el("summary").textContent=cfg.levels[el("level").value];
    el("level").onchange();
    bind("investigate","/runs",()=>({question:question.value,pilot:pilot.value.trim()||null,search:el("search").value,focus:el("focus").value,protocol:el("level").value}),
      result=>location.assign("./?run="+result.run_id));
    return;
  }
  bind("follow",endpoint+"/turns",()=>({text:el("message").value}),async()=>{el("message").value="";await refresh();});
  el("download").onclick=()=>{
    const a=document.createElement("a");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(current.receipt,null,2)],{type:"application/json"}));
    a.download="merit-"+rid+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  };
  await refresh();
}
init().catch(e=>error(e.message));
