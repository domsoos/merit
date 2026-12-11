(()=>{'use strict';
const $=id=>document.getElementById(id),API='/api/workspace/v1';
let run=null,csrf='',generation=0,timer=null,pendingResearch=null,pendingTurn=null,pendingFeedback=null,posting=false;
const key=()=> 'live-'+crypto.randomUUID().replaceAll('-','');
async function api(path,options={}){
 const seq=generation,headers={'Content-Type':'application/json',...options.headers};
 if(options.method&&options.method!=='GET')headers['X-MERIT-CSRF']=csrf;
 const response=await fetch(API+path,{credentials:'same-origin',cache:'no-store',...options,headers});
 const data=await response.json();
 if(response.status===401){generation++;run=null;csrf='';$('conversation').replaceChildren();$('results').replaceChildren();$('question').value='';$('message').value='';$('start').disabled=true;$('send').disabled=true;$('message').disabled=true;$('savefeedback').disabled=true;throw Error('Please sign in at the MERIT workspace, then reopen this page.');}
 if(seq!==generation)throw Error('Session changed; stale response discarded.');
 if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:`HTTP ${response.status}`);
 return data;
}
function block(parent,title,text){const item=document.createElement('article'),heading=document.createElement('strong'),content=document.createElement('div');heading.textContent=title;content.textContent=typeof text==='string'?text:JSON.stringify(text,null,2);item.append(heading,content);parent.append(item);}
function draw(data){
 const science=data.science||{},ready=science.all_four_native_outputs===true&&science.community_executed===true;
 const chatReady=ready||science.pause_accepts_turn===true;
 const waiting=(data.turns||[]).some(t=>['PENDING','INFERENCE_STARTED'].includes(t.state));
 $('status').textContent=`${data.state||'QUEUED'} · ${science.state||'Preparing research'} · ${data.worker_online?'Worker connected':'Waiting for a research worker'}`;
 $('progress').textContent=JSON.stringify({papers:science.paper_count,progress:science.progress,native_completed:science.native_completed,all_four_native_outputs:science.all_four_native_outputs,community_executed:science.community_executed,message:science.user_message,error:data.error},null,2);
 $('results').replaceChildren();
 for(const paper of science.papers||[])block($('results'),'Literature',paper);
 for(const proposal of science.hypotheses||[])block($('results'),`Co-scientist ${proposal.alias||''}`,proposal.text||proposal);
 for(const name of ['community_result','community_summary'])if(science[name])block($('results'),'Community synthesis',science[name]);
 $('conversation').replaceChildren();
 for(const turn of data.turns||[]){block($('conversation'),'You',turn.text);if(turn.answer)block($('conversation'),'Coordinator',turn.answer);const note=document.createElement('small');const m=turn.metrics||{};note.textContent=(turn.error||turn.state)+(m.first_content_seconds!=null?` · first text ${m.first_content_seconds.toFixed(1)}s`:'')+(turn.elapsed_seconds!=null?` · total ${turn.elapsed_seconds.toFixed(1)}s`:'')+(turn.truncated?' · output limit reached':'');$('conversation').append(note);}
 $('message').disabled=!chatReady;$('send').disabled=!chatReady||waiting||posting;$('savefeedback').disabled=false;
 $('chatstatus').textContent=ready?(waiting?'Your message is saved; awaiting the coordinator reply.':data.worker_online&&['READY','ACTIVE'].includes(data.state)?'Coordinator ready.':'Your results and conversation are saved. Your message will wait until the model is ready.'):'Conversation opens after the co-scientist results are ready.';
}
async function poll(){if(timer)clearTimeout(timer);if(!run)return;const id=run,seq=generation;try{const data=await api(`/runs/${id}/live-v113`);if(run===id&&generation===seq)draw(data);}catch(error){if(generation===seq)$('status').textContent=error.message;}if(run===id&&generation===seq)timer=setTimeout(poll,2000);}
async function sessions(){const data=await api('/live-v113/runs');$('sessions').replaceChildren();for(const item of data.runs||[]){const button=document.createElement('button');button.type='button';button.textContent=item.question.slice(0,110);button.onclick=()=>{generation++;run=item.id;pendingTurn=null;pendingFeedback=null;poll();};$('sessions').append(button);}return data.runs||[];}
$('research').onsubmit=async event=>{event.preventDefault();const question=$('question').value.trim(),community=$('protocol').value;if(!question)return;$('start').disabled=true;try{if(!pendingResearch||pendingResearch.question!==question||pendingResearch.community!==community)pendingResearch={question,community,request_id:key(),start_id:key()};const draft=await api('/runs',{method:'POST',body:JSON.stringify({profile:'open_science',execution_mode:'warm_session',question,community_level:community,human_enabled:true,duration_hours:2,gpu_count:4,question_concurrency:1,request_id:pendingResearch.request_id})});await api(`/runs/${draft.id}/live-v113`,{method:'POST',body:JSON.stringify({request_id:pendingResearch.start_id})});generation++;run=draft.id;pendingResearch=null;await sessions();await poll();}catch(error){$('status').textContent=error.message;}finally{$('start').disabled=!csrf;}};
$('chat').onsubmit=async event=>{event.preventDefault();const content=$('message').value.trim();if(!run||!content||posting)return;const id=run,seq=generation;if(!pendingTurn||pendingTurn.content!==content||pendingTurn.run!==id)pendingTurn={content,run:id,request_id:key()};posting=true;$('send').disabled=true;try{await api(`/runs/${id}/live-v113/turns`,{method:'POST',body:JSON.stringify({content,request_id:pendingTurn.request_id})});if(seq!==generation||run!==id)return;$('message').value='';pendingTurn=null;posting=false;await poll();}catch(error){if(seq===generation)$('chatstatus').textContent=error.message;}finally{posting=false;}};
$('feedback').onsubmit=async event=>{event.preventDefault();if(!run)return;const payload={comment:$('comment').value,helpful:$('helpful').value,consent:$('consent').checked};if(!pendingFeedback||JSON.stringify(pendingFeedback.payload)!==JSON.stringify(payload))pendingFeedback={payload,request_id:key()};$('savefeedback').disabled=true;try{const receipt=await api(`/runs/${run}/live-v113/feedback`,{method:'POST',body:JSON.stringify({...payload,request_id:pendingFeedback.request_id})});$('feedbackstatus').textContent='Feedback saved · '+receipt.receipt.slice(0,12);pendingFeedback=null;}catch(error){$('feedbackstatus').textContent=error.message;}finally{$('savefeedback').disabled=!run;}};
(async()=>{try{const session=await api('/auth/session');if(!session.authenticated||!session.csrf)throw Error('Please sign in at the MERIT workspace.');csrf=session.csrf;$('identity').textContent='Signed in · '+session.user;const rows=await sessions();if(rows.length){run=rows[0].id;await poll();}else $('status').textContent='Enter a new question to begin. A connected GPU worker will run the investigation.';}catch(error){$('status').textContent=error.message;$('start').disabled=true;}})();
window.addEventListener('pagehide',()=>{generation++;if(timer)clearTimeout(timer);});
})();
