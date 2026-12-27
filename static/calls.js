(() => {
let callId=null,callMode='audio',pc=null,local=null,remote=null,lastId=0,pollTimer=null,busy=false,caller=false,pendingCandidates=[];
let ringContext=null,ringTimer=null,ringNodes=[];
const el=id=>document.getElementById(id);
async function api(url,opts={}){const r=await fetch(url,{cache:'no-store',...opts});const d=await r.json().catch(()=>({}));if(!r.ok)throw new Error(d.error||'Ошибка звонка');return d;}
function signal(type,payload={}){return api('/api/calls/'+callId+'/signal',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({type,payload})});}
function setCallAvatar(name,url){const node=el('callAvatar');if(!node)return;node.replaceChildren();if(url){const img=document.createElement('img');img.src=url;img.alt='';img.onerror=()=>{node.textContent=(name||'M').slice(0,1).toUpperCase();};node.appendChild(img);}else node.textContent=(name||'M').slice(0,1).toUpperCase();}
function show(title,status,mode='audio',avatar=''){el('callTitle').textContent=title||'Звонок';el('callStatus').textContent=status||'Подключение…';if(el('callModeLabel'))el('callModeLabel').textContent=mode==='video'?'Видеозвонок':'Аудиозвонок';setCallAvatar(title,avatar);if(el('callVideoStage'))el('callVideoStage').style.display=mode==='video'?'grid':'none';el('callOverlay').classList.add('open');el('callOverlay').setAttribute('aria-hidden','false');}
function stopCallTone(){clearInterval(ringTimer);ringTimer=null;ringNodes.forEach(n=>{try{n.stop();}catch(_){}});ringNodes=[];if(ringContext){ringContext.close().catch(()=>{});ringContext=null;}}
function playCallTone(){stopCallTone();const Ctx=window.AudioContext||window.webkitAudioContext;if(!Ctx)return;try{ringContext=new Ctx();const pulse=(freq,delay)=>{const at=ringContext.currentTime+delay,osc=ringContext.createOscillator(),gain=ringContext.createGain();osc.type='sine';osc.frequency.setValueAtTime(freq,at);gain.gain.setValueAtTime(.0001,at);gain.gain.exponentialRampToValueAtTime(.05,at+.06);gain.gain.exponentialRampToValueAtTime(.0001,at+.48);osc.connect(gain);gain.connect(ringContext.destination);osc.start(at);osc.stop(at+.5);ringNodes.push(osc);};const pattern=()=>{if(ringContext){pulse(440,0);pulse(554.37,.22);}};pattern();ringTimer=setInterval(pattern,1900);}catch(_){stopCallTone();}}
function hide(){el('callOverlay')?.classList.remove('open');el('callOverlay')?.setAttribute('aria-hidden','true');['callRemoteVideo','callLocalVideo','callRemoteAudio'].forEach(id=>{if(el(id))el(id).srcObject=null;});}
async function media(){local=await navigator.mediaDevices.getUserMedia({audio:true,video:callMode==='video'});el('callLocalVideo').srcObject=local;el('callLocalVideo').style.display=callMode==='video'?'block':'none';el('callVideoButton').style.display=callMode==='video'?'':'none';}
function peer(){pc=new RTCPeerConnection({iceServers:[{urls:'stun:stun.l.google.com:19302'},{urls:'stun:stun.cloudflare.com:3478'}]});remote=new MediaStream();pendingCandidates=[];el('callRemoteVideo').srcObject=remote;el('callRemoteAudio').srcObject=remote;el('callRemoteVideo').style.display=callMode==='video'?'block':'none';el('callAvatar').style.display=callMode==='video'?'none':'';local.getTracks().forEach(t=>pc.addTrack(t,local));pc.ontrack=e=>e.streams[0].getTracks().forEach(t=>remote.addTrack(t));pc.onicecandidate=e=>{if(e.candidate)signal('candidate',e.candidate.toJSON()).catch(()=>{});};pc.onconnectionstatechange=()=>{if(pc?.connectionState==='connected'){stopCallTone();el('callStatus').textContent='Соединение установлено';}};}
async function startMessengerCall(mode){el('chatCallChoice')?.classList.remove('open');if(!navigator.mediaDevices?.getUserMedia||!window.RTCPeerConnection){alert('Звонки не поддерживаются этим браузером.');return;}const recipient=el('recipientId')?.value;if(!recipient)return;try{busy=true;caller=true;callMode=mode;const d=await api('/api/calls/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({recipient_id:recipient,mode})});callId=d.call_id;lastId=0;el('callAcceptButton').style.display='none';el('callRejectButton').style.display='none';el('callMuteButton').style.display='';show(d.recipient?.name||'Звонок','Вызов…',mode,d.recipient?.avatar_url||'');playCallTone();await media();peer();const offer=await pc.createOffer();await pc.setLocalDescription(offer);await signal('offer',{type:offer.type,sdp:offer.sdp});pollSignals();}catch(e){alert(e.message);cleanup();}}
async function acceptMessengerCall(){stopCallTone();try{await media();el('callMuteButton').style.display='';peer();await signal('accept');el('callAcceptButton').style.display='none';el('callRejectButton').style.display='none';const d=await api('/api/calls/'+callId+'/signal?after=0');for(const s of d.signals||[])await process(s);pollSignals();}catch(e){alert(e.message);cleanup();}}
async function process(s){if(s.id<=lastId)return;lastId=s.id;if(s.type==='offer'&&!caller){await pc.setRemoteDescription(new RTCSessionDescription(s.payload));for(const c of pendingCandidates.splice(0)){try{await pc.addIceCandidate(new RTCIceCandidate(c));}catch(_){}}const a=await pc.createAnswer();await pc.setLocalDescription(a);await signal('answer',{type:a.type,sdp:a.sdp});el('callStatus').textContent='Ожидаем подключение…';}else if(s.type==='answer'&&caller){await pc.setRemoteDescription(new RTCSessionDescription(s.payload));for(const c of pendingCandidates.splice(0)){try{await pc.addIceCandidate(new RTCIceCandidate(c));}catch(_){}}el('callStatus').textContent='Подключаемся…';}else if(s.type==='candidate'&&pc){if(pc.remoteDescription){try{await pc.addIceCandidate(new RTCIceCandidate(s.payload));}catch(_){}}else pendingCandidates.push(s.payload);}}
function pollSignals(){clearInterval(pollTimer);pollTimer=setInterval(async()=>{if(!callId)return;try{const d=await api('/api/calls/'+callId+'/signal?after='+lastId);for(const s of d.signals||[])await process(s);if(['ended','rejected'].includes(d.status))cleanup();}catch(_){}},700);}
async function pollIncoming(){if(callId||busy)return;try{const d=await api('/api/calls/incoming');if(!d.call)return;busy=true;callId=d.call.id;callMode=d.call.mode;caller=false;lastId=0;show(d.call.name||('@'+d.call.username),callMode==='video'?'Входящий видеозвонок':'Входящий аудиозвонок',callMode,d.call.avatar_url||'');playCallTone();if(navigator.vibrate)navigator.vibrate([180,90,180]);el('callAcceptButton').style.display='';el('callRejectButton').style.display='';el('callMuteButton').style.display='none';el('callVideoButton').style.display='none';}catch(_){}}
async function rejectMessengerCall(){stopCallTone();try{await signal('reject');}catch(_){}cleanup();}
async function endMessengerCall(){stopCallTone();try{await signal('end');}catch(_){}cleanup();}
function cleanup(){stopCallTone();clearInterval(pollTimer);pollTimer=null;pc?.close();pc=null;local?.getTracks().forEach(t=>t.stop());local=null;remote=null;callId=null;lastId=0;busy=false;caller=false;if(el('callAcceptButton'))el('callAcceptButton').style.display='none';if(el('callRejectButton'))el('callRejectButton').style.display='none';if(el('callMuteButton'))el('callMuteButton').style.display='';hide();}
function toggleCallMute(){const t=local?.getAudioTracks()[0];if(t){t.enabled=!t.enabled;el('callMuteButton').style.opacity=t.enabled?'1':'.45';}}
function toggleCallVideo(){const t=local?.getVideoTracks()[0];if(t){t.enabled=!t.enabled;el('callVideoButton').style.opacity=t.enabled?'1':'.45';}}

function openIncomingCallFromNative(id,mode,name){
if(callId&&callId!==id)cleanup();
callId=id;callMode=mode==='video'?'video':'audio';caller=false;lastId=0;busy=true;
show(name||'Входящий звонок',callMode==='video'?'Входящий видеозвонок':'Входящий аудиозвонок',callMode,'');
el('callAcceptButton').style.display='';
el('callRejectButton').style.display='';
el('callMuteButton').style.display='none';
el('callVideoButton').style.display='none';
playCallTone();
if(navigator.vibrate)navigator.vibrate([180,90,180]);
}
async function handleNativeCallAction(id,action,mode,name){
if(action==='ring'){openIncomingCallFromNative(id,mode,name);return;}
if(action==='accept'){openIncomingCallFromNative(id,mode,name);await acceptMessengerCall();return;}
if(action==='decline'){callId=id;callMode=mode==='video'?'video':'audio';caller=false;busy=true;await rejectMessengerCall();}
}
window.registerNativePushToken=async function(token){
if(!token)return;
try{await fetch('/api/push/register',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({token})});}catch(_){}
};

Object.assign(window,{startMessengerCall,acceptMessengerCall,rejectMessengerCall,endMessengerCall,toggleCallMute,toggleCallVideo,handleNativeCallAction});
setInterval(pollIncoming,2500);document.addEventListener('visibilitychange',()=>{if(!document.hidden)pollIncoming();});
})();