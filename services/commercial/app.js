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
function displayModel(backend,name){
  el("model").textContent=(backend==="live"?"Gemini · ":"TEST FIXTURE · ")+name;
}
function dollars(n){
  return n>0&&n<0.0001?"<$0.0001":"$"+n.toFixed(4);
}
function renderCost({cost,usage,forecast}){
  el("cost").hidden=el("estimate").hidden=!cost;
  if(!cost)return;
  const partial=cost.unpriced_calls>0;
  el("estimate").textContent=cost.estimated_usd===null?"Cost unavailable":
    (partial?"Partial est. ":"Est. ")+dollars(cost.estimated_usd)+" USD";
  el("tokenSplit").textContent=usage.prompt_tokens.toLocaleString()+" input · "+
    usage.completion_tokens.toLocaleString()+" completion"+
    (cost.additional_output_tokens?" · "+cost.additional_output_tokens.toLocaleString()+" additional output":"")+
    " · "+usage.attempts+" requests"+
    (partial?" · "+cost.unpriced_calls+" without a complete estimate":"");
  const charges=el("charges");
  charges.replaceChildren();
  const budget=current.receipt.budget;
  add(charges,"p",budget.remaining_tokens.toLocaleString()+" tokens and "+budget.remaining_requests+" requests available after reservations. "+budget.reserved_unknown.toLocaleString()+" tokens reserved for unreported or pending usage.");
  if(cost.reported_reasoning_tokens)add(charges,"p",cost.reported_reasoning_tokens.toLocaleString()+" reasoning tokens reported by Gemini. These count once within output.");
  if(cost.inferred_output_tokens)add(charges,"p",cost.inferred_output_tokens.toLocaleString()+" tokens were included in the total without a matching breakdown. This estimate prices them as output, which may include reasoning.");
  if(forecast)add(charges,"p","Original estimate "+dollars(forecast.estimated_usd)+" USD");
  if(forecast&&cost.estimated_usd>forecast.estimated_usd)add(charges,"p","Recorded usage exceeds the original estimate.","bad");
  for(const [stage,amount] of Object.entries(cost.by_stage_usd)){
    const row=add(charges,"div",undefined,"row");
    add(row,"span",({direct:"Direct",cosci:"CoSci",robin:"Robin",sakana:"Sakana",probe:"Model check",evidence:"Evidence",community:"Community",dialogue:"Dialogue"})[stage]||stage);
    add(row,"small",dollars(amount));
  }
}
function renderScience(s){
  const body=el("findings"),sources=el("sources"),methods=el("methods");
  body.replaceChildren();sources.replaceChildren();methods.replaceChildren();
  if(s.error)add(body,"p",s.error,"bad");
  if(s.state==="CHECKING_MODEL")add(body,"p","Checking JSON and tool calls before sending your question.");
  if(s.error&&!s.evidence_sha256&&current.receipt.usage.attempts){
    add(body,"p","You can copy this investigation and select a different model.");
  }
  if(current.community_quote){
    const q=current.community_quote;
    add(body,"h2","Community review paused · "+q.completed+" of "+q.total+" stages saved");
    add(body,"p","All four proposals and the evidence are saved. Resume checks the saved stages and runs only the remaining "+q.remaining+".");
    add(body,"h3","Estimated additional cost · "+dollars(q.estimated_usd)+" USD");
    add(body,"p",q.input_tokens.toLocaleString()+" estimated input and "+q.completion_tokens.toLocaleString()+" predicted output tokens. Based on stage usage and planning allowances. Actual charges can vary.");
    add(body,"p","Confirming allows up to "+q.token_limit.toLocaleString()+" cumulative tokens and "+q.request_limit+" requests including earlier work. This estimate is not a spending cap.");
    const resume=add(body,"button","Confirm and resume community");
    resume.onclick=async()=>{
      resume.disabled=true;
      try{await api(endpoint+"/resume-community",{confirmation:q.confirmation});await refresh();}
      catch(e){error(e.message);resume.disabled=false;}
    };
  }
  if(current.can_retry_native){
    const names={direct:"Direct",cosci:"CoSci",robin:"Robin",sakana:"Sakana"};
    const pending=Object.keys(names).filter(k=>!s.native[k].validated);
    add(body,"h2","Generation stopped before community review");
    add(body,"p","Retry uses the saved evidence and keeps validated proposals. New calls count toward this run’s budget. Community review starts once all four proposals validate.");
    const q=current.retry_quote;
    if(q){
      add(body,"h3","Estimated additional cost · "+dollars(q.estimated_usd)+" USD");
      add(body,"p",q.input_tokens.toLocaleString()+" estimated input and "+q.completion_tokens.toLocaleString()+" predicted output tokens for failed generators and "+q.stages+" community stages. Based on previous attempts and planning allowances. Actual charges can vary.");
      add(body,"p","Confirming sets cumulative limits of "+q.token_limit.toLocaleString()+" tokens and "+q.request_limit+" requests, including earlier attempts. This is not a dollar cap.");
    }
    const button=add(body,"button",(q?"Confirm and retry ":"Retry ")+pending.map(k=>names[k]).join(", "));
    button.onclick=async()=>{
      button.disabled=true;
      try{await api(endpoint+"/retry-native",{confirmation:q?.confirmation});await refresh();}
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
  }else if(!s.error&&!current.community_quote){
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
  add(sources,"p",s.candidates===undefined?(current.receipt.parent_run?"Loading saved evidence…":"Searching OpenAlex…"):s.candidates+" candidates · "+(s.papers?s.papers.length+" retained":s.error?"Review failed":"Reviewing abstracts…"));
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
const modes={
  discuss:["Discuss","Ask about the evidence, hypotheses or synthesis in this thread."],
  develop:["Develop","Ask for an original derivation, worked example or algorithm. Check the proposed result independently."],
  challenge:["Challenge","Test a claim against a counterexample or a competing explanation. Ask what would change the conclusion."],
  reconvene:["Reconvene","Send feedback and the prior synthesis to all four generators. A separate C3 run reuses the model and evidence for cross-review, rebuttals, revisions and synthesis."]
};
function updateMode(){
  const mode=el("mode").value,round=mode==="reconvene";
  el("modeHint").textContent=modes[mode][1]+(round?" Review the additional cost before starting.":" Uses the current run’s remaining budget. API charges may apply.");
  el("attach").hidden=!round;
  el("messageLabel").textContent=round?"What should the four generators reconsider?":"Ask the coordinator";
  el("message").placeholder=({discuss:"Which predictions disagree, and why?",develop:"Derive the model and work through a small example.",challenge:"Find a counterexample and calculate both outcomes.",reconvene:"Revise the proposal to address this failure case."})[mode];
  el("send").textContent=round?"Review round cost":"Send follow-up";
}
function renderLineage(receipt,s){
  const box=el("lineage");
  box.replaceChildren();
  box.hidden=!receipt.parent_run&&!current.children.length;
  if(receipt.parent_run){
    add(box,"a","View original investigation · "+receipt.parent_run.slice(0,8)).href="./?run="+receipt.parent_run;
    if(receipt.source_turn)add(box,"a","View attached dialogue").href="./?run="+receipt.parent_run+"#turn-"+receipt.source_turn;
    if(s.revision_feedback){
      add(box,"b","Revision request");
      add(box,"p",s.revision_feedback);
    }
  }
  for(const child of current.children)add(box,"a","View C3 revision · "+child.slice(0,8)).href="./?run="+child;
}
async function refresh(){
  clearTimeout(timer);
  try{
    current=await api(endpoint);
    error("");
    const {science:s,turns,receipt}=current;
    el("run").hidden=false;
    displayModel(receipt.backend,receipt.model);
    renderCost(receipt);
    renderLineage(receipt,s);
    el("reconvene").disabled=s.state!=="COMPLETED";
    el("compare").href="./?refine="+rid;
    el("compare").hidden=!["COMPLETED","FAILED","NEEDS_EVIDENCE","INTERRUPTED"].includes(s.state);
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
    el("progress").textContent=(stage?stage.phase+" · "+stage.completed_stages+"/"+stage.total_stages+" · ":"")+receipt.usage.known_tokens.toLocaleString()+" recorded tokens";
    if(lastScience!==JSON.stringify(s)){renderScience(s);lastScience=JSON.stringify(s);}
    el("thread").hidden=!current.can_chat&&!turns.length;
    el("threadId").textContent="Thread "+current.thread_id;
    el("follow").hidden=!current.can_chat;
    const pending=turns.some(t=>["PENDING","INFERENCE_STARTED"].includes(t.state));
    el("follow").querySelector("button").disabled=pending;
    if(lastTurns!==JSON.stringify(turns)){
      const initialThread=lastTurns===undefined;
      el("messages").replaceChildren();
      const select=el("sourceTurn"),previous=select.value;
      select.replaceChildren(new Option("No additional dialogue",""));
      for(const t of turns){
        const label=modes[t.mode||"discuss"][0];
        const question=add(el("messages"),"p",t.text,"ask");
        question.id="turn-"+t.request_id;
        add(el("messages"),"small",label+" · ");
        add(el("messages"),"small",t.state==="ANSWERED"?"Coordinator":t.state==="FAILED"?"Failed · "+t.error:"Saved · Preparing answer…");
        if(t.answer)add(el("messages"),"p",t.answer,"answer");
        if(t.check){
          const check=add(el("messages"),"div",undefined,"check");
          add(check,"b","Independent check to try");
          add(check,"p",t.check);
        }
        refs(el("messages"),t.evidence_links);
        if(t.state==="ANSWERED")select.add(new Option(t.sequence+" · "+label+" · "+t.text.slice(0,80),t.request_id));
        if(current.can_chat){
          const reuse=add(el("messages"),"button","Reuse question","light");
          reuse.onclick=()=>{
            el("message").value=t.text;
            el("message").focus();
          };
        }
      }
      if(previous)select.value=previous;
      lastTurns=JSON.stringify(turns);
      if(initialThread&&location.hash.startsWith("#turn-"))el(location.hash.slice(1))?.scrollIntoView();
    }
    if(pending||["QUEUED","CHECKING_MODEL","RETRIEVING","REVIEWING_EVIDENCE","GENERATING","COMMUNITY"].includes(s.state))timer=setTimeout(refresh,1200);
  }catch(e){error(e.message);timer=setTimeout(refresh,5000);}
}
function bindInvestigation(values,revision=false){
  const form=el(revision?"follow":"investigate"),dialog=el("quote"),review=el(revision?"send":"reviewCost"),confirm=el("confirmQuote");
  let last,key,pending;
  function invalidate(){
    pending=null;
    if(dialog.open)dialog.close();
  }
  form.addEventListener("input",invalidate);
  form.addEventListener("change",invalidate);
  el("cancelQuote").onclick=invalidate;
  dialog.oncancel=invalidate;
  form.addEventListener("submit",async event=>{
    if(revision&&el("mode").value!=="reconvene")return;
    event.preventDefault();
    if(review.disabled||dialog.open)return;
    review.disabled=true;error("");
    const data=values(),snapshot=JSON.stringify(data);
    if(snapshot!==last){key=id();last=snapshot;}
    try{
      const {forecast:q,confirmation}=await api("/estimate",{...data,request_id:key});
      if((revision&&el("mode").value!=="reconvene")||JSON.stringify(values())!==snapshot)return;
      pending={snapshot,payload:{...data,request_id:key,confirmation}};
      if(revision){
        el("quoteTitle").textContent="Review additional round cost";
        el("quoteNote").textContent="Only the new C3 run is priced here. It reuses your saved evidence and includes four new proposals and 13 community stages.";
        confirm.textContent="Confirm and reconvene";
      }
      el("quoteModel").textContent=q.model+" · "+q.protocol;
      const rows=el("quoteRows"),rates=q.rates_per_million_usd;
      rows.replaceChildren();
      for(const [label,n,rate] of [["Estimated input",q.input_tokens,rates.input],["Predicted output",q.completion_tokens,rates.output]]){
        const line=add(rows,"div",undefined,"row");
        const left=add(line,"div");
        add(left,"b",label);
        add(left,"small",n.toLocaleString()+" tokens × $"+rate.toFixed(2)+" / 1M");
        add(line,"span",dollars(n*rate/1e6));
      }
      el("quoteTotal").textContent=dollars(q.estimated_usd);
      el("quoteBasis").textContent=q.total_tokens.toLocaleString()+" tokens across the full run. "+
        (q.sample_count?"Based on "+q.sample_count+" of your completed runs with this model and protocol, adjusted for brief length. ":
        revision?"Planning estimate based on the brief, feedback, prior synthesis, attached dialogue and protocol stages. ":"Planning estimate based on brief length, six abstracts and protocol stages. ")+
        (q.model_check?"Includes a short model check. ":"")+"Run limits · "+q.token_limit.toLocaleString()+" tokens and "+q.request_limit+" requests. Valid for 10 minutes.";
      confirm.disabled=false;
      dialog.showModal();
    }catch(e){error(e.message);}
    finally{review.disabled=false;}
  });
  confirm.onclick=async()=>{
    if(!pending||confirm.disabled)return;
    if((revision&&el("mode").value!=="reconvene")||JSON.stringify(values())!==pending.snapshot){
      invalidate();error("The inputs changed. Review cost again.");return;
    }
    const payload=pending.payload;
    confirm.disabled=true;review.disabled=true;
    invalidate();
    try{
      const result=await api("/runs",payload);
      location.assign("./?run="+result.run_id);
    }catch(e){error(e.message);review.disabled=false;}
  };
}
function bind(form,url,values,success){
  let last,key;
  el(form).onsubmit=async event=>{
    event.preventDefault();
    if(form==="follow"&&el("mode").value==="reconvene")return;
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
  displayModel(cfg.backend,cfg.model);
  for(const r of cfg.runs)el("history").add(new Option(r.question.slice(0,60)+" · "+r.model,r.id));
  el("history").onchange=e=>location.assign(e.target.value?"./?run="+e.target.value:"./");
  if(!rid){
    const from=new URLSearchParams(location.search).get("refine");
    const prior=from&&/^[a-f0-9]{32}$/.test(from)?await api("/runs/"+from):null;
    const choice=el("modelChoice");
    for(const entry of cfg.models){
      const option=new Option(entry.id+(entry.id===cfg.model?" (default)":""),entry.id);
      if(!entry.rates&&cfg.backend==="live"){option.disabled=true;option.text+=" · price unavailable";}
      choice.add(option);
    }
    choice.value=cfg.models.some(m=>m.id===prior?.receipt.model)?prior.receipt.model:cfg.model;
    choice.onchange=()=>{
      const entry=cfg.models.find(m=>m.id===choice.value);
      el("reviewCost").disabled=!entry.rates&&cfg.backend==="live";
      displayModel(cfg.backend,entry.id);
      const r=entry.rates,large=entry.long_rates;
      el("rateHint").textContent=r?
        "Per 1M text tokens · $"+r.input.toFixed(2)+" input · $"+r.output.toFixed(2)+" output"+
        (large.input!==r.input?" · Above 200k input per request $"+large.input+" / $"+large.output:""):
        "Price unavailable. Google may charge for this model.";
      el("modelHint").textContent=(entry.verified?"Model checked. ":"Listed by Google. First use runs a short billable compatibility check. ")+
        "This choice applies to all generators, review and follow-ups.";
    };
    choice.onchange();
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
      hint.textContent="This copy leaves the original run unchanged. Choose a model or narrow the pilot question. Starting a new run repeats retrieval and evidence review.";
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
    bindInvestigation(()=>({model:choice.value,question:question.value,pilot:pilot.value.trim()||null,search:el("search").value,focus:el("focus").value,protocol:el("level").value}));
    return;
  }
  el("mode").onchange=updateMode;
  updateMode();
  bindInvestigation(()=>({
    model:current.receipt.model,question:current.question,pilot:current.pilot,
    focus:current.receipt.focus,search:current.search,protocol:"C3",parent_run:rid,
    feedback:el("message").value,source_turn:el("sourceTurn").value||null
  }),true);
  bind("follow",endpoint+"/turns",()=>({text:el("message").value,mode:el("mode").value}),async()=>{el("message").value="";await refresh();});
  el("download").onclick=()=>{
    const a=document.createElement("a");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(current.receipt,null,2)],{type:"application/json"}));
    a.download="merit-"+rid+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  };
  await refresh();
}
init().catch(e=>error(e.message));
