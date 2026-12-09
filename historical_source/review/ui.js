'use strict';
const $=id=>document.getElementById(id), API='/api/review/v2';
const problems=[['q1_nte','Negative thermal expansion'],['q2_perovskite','Stiff perovskites'],['q3_oxide_low_kl','Low thermal-conductivity oxides'],['q4_soft_high_kl','Soft materials with high thermal conductivity'],['q5_lfp_barrier','LiFePO₄ migration barriers']];
const metrics=[['relevance','Question relevance','1: does not address the question · 3: partly addresses it · 5: directly addresses its important constraints'],['mechanistic_specificity','Mechanistic specificity','1: vague assertion · 3: a partly specified mechanism · 5: a concrete, connected causal account'],['plausibility','Scientific plausibility','1: major scientific problems · 3: plausible with important uncertainties · 5: well-motivated and appropriately qualified'],['falsifiability','Falsifiability','1: no discriminating test · 3: a test with unclear interpretation · 5: a concrete test with outcomes that could refute the proposal']];
let csrf='', current=null, controls={}, timer, pendingClaim=null, saveTail=Promise.resolve(), editVersion=0, draftDirty=false;
const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n};
function notice(text,error=false){$('notice').textContent=text;$('notice').className='notice'+(error?' error':'');}
function show(id,on){$(id).hidden=!on;}
async function api(path,opt={}){
 const method=opt.method||'GET',headers={'Content-Type':'application/json'};
 if(method!=='GET'){if(!csrf)throw Error('Your session has expired. Sign in again.');headers['X-MERIT-CSRF']=csrf;}
 const r=await fetch(API+path,{credentials:'same-origin',cache:'no-store',...opt,headers});
 let value={};try{value=await r.json()}catch{}
 if(r.status===401){csrf='';show('dashboard',false);show('review',false);show('enrollment',false);show('pending',false);show('signin',true);throw Error('Please sign in again.');}
 if(!r.ok){const error=Error(typeof value.detail==='string'?value.detail:`Request failed (HTTP ${r.status}).`);error.status=r.status;throw error;}
 return value;
}
const send=(path,body,method='POST')=>api(path,{method,body:JSON.stringify(body)});
function payload(){const ratings={},cannot_assess={};for(const [k] of metrics){const c=controls[k];ratings[k]=c.select.value&&c.select.value!=='na'?Number(c.select.value):null;if(c.select.value==='na')cannot_assess[k]=c.reason.value.trim();}return {ratings,cannot_assess,comment:$('comment').value};}
function dirty(){editVersion++;draftDirty=true;clearTimeout(timer);$('saved').textContent='Unsaved changes';timer=setTimeout(()=>saveDraft().catch(e=>notice(e.message,true)),800);}
function saveDraft(){
 clearTimeout(timer);if(!current)return saveTail;
 const claim=current,body=payload(),version=editVersion;$('saved').textContent='Saving…';
 const task=saveTail.catch(()=>{}).then(()=>send(`/claims/${encodeURIComponent(claim.claim_id)}/draft`,body,'PUT'));
 saveTail=task;return task.then(()=>{if(current?.claim_id===claim.claim_id&&editVersion===version){$('saved').textContent='Draft saved';draftDirty=false;}},e=>{if(current?.claim_id===claim.claim_id)$('saved').textContent='Draft not saved';throw e;});
}
function busy(on){$('ratingForm').querySelectorAll('input,select,textarea,button').forEach(n=>n.disabled=on);$('back').disabled=on;}
function renderRatings(draft={}){
 draft=draft||{};
 $('ratings').replaceChildren();controls={};
 for(const [key,label,anchor] of metrics){
  const row=node('div',undefined,'rating-row'),text=node('div'),lab=node('label',label);lab.htmlFor='score-'+key;text.append(lab,node('p',anchor));
  const select=node('select');select.id='score-'+key;select.required=true;select.setAttribute('aria-label',label);
  for(const [value,title] of [['','Select…'],...Array.from({length:5},(_,i)=>[String(i+1),String(i+1)]),['na','Cannot assess']]){const o=node('option',title);o.value=value;select.append(o);}
  const wrap=node('div',undefined,'reason-wrap'),why=node('label','What prevents you from assessing this?'),reason=node('input');reason.type='text';reason.maxLength=300;reason.id='reason-'+key;why.htmlFor=reason.id;wrap.append(why,reason);
  const score=draft.ratings?.[key],explanation=draft.cannot_assess?.[key];select.value=score?String(score):explanation!==undefined?'na':'';reason.value=explanation||'';
  function update(){wrap.hidden=select.value!=='na';reason.required=!wrap.hidden;if(wrap.hidden)reason.setCustomValidity('');}update();
  select.addEventListener('change',()=>{update();dirty()});reason.addEventListener('input',()=>{reason.setCustomValidity('');dirty()});
  row.append(text,select,wrap);$('ratings').append(row);controls[key]={select,reason};
 }
 $('comment').value=draft.comment||'';
}
function renderSources(sources){
 $('sources').replaceChildren();$('sourceSummary').textContent=`Evidence provided (${sources.length} ${sources.length===1?'source':'sources'})`;
 if(!sources.length)$('sources').append(node('p','No source passages were attached to this review. Assess evidence-related limitations accordingly.','muted'));
 for(const source of sources){const block=node('div',undefined,'source');let title=node('strong',source.title||'Evidence source');try{const u=new URL(source.url);if(['https:','http:'].includes(u.protocol)&&!u.username&&!u.password){title=node('a',source.title||'Evidence source');title.href=u.href;title.target='_blank';title.rel='noopener noreferrer';}}catch{}
 block.append(title,node('p',source.evidence_level?`Evidence level: ${source.evidence_level}`:'Evidence level not specified','small muted'));if(source.excerpt)block.append(node('blockquote',source.excerpt));$('sources').append(block);}
 $('sourceDetails').open=false;
}
async function openClaim(id){
 if(current)await saveDraft();const claim=await api('/claims/'+encodeURIComponent(id));
 current=claim;draftDirty=false;editVersion=0;renderRatings(claim.draft);$('problemTitle').textContent=problems.find(p=>p[0]===claim.problem)?.[1]||'Scientific hypothesis';
 $('question').textContent=claim.output.research_question;$('hypothesis').textContent=claim.output.hypothesis;renderSources(claim.output.sources||[]);
 const expiry=new Date(claim.lease_until*1000);$('lease').textContent=`Claim expires ${expiry.toLocaleString()}`;$('saved').textContent=claim.draft?'Saved draft restored':'';
 show('dashboard',false);show('review',true);notice('Review independently. Other reviewers’ judgments are not shown.');$('problemTitle').scrollIntoView({block:'start'});
}
