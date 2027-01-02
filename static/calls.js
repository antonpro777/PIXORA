(() => {
let callId=null,callMode='audio',pc=null,local=null,remote=null,lastId=0,pollTimer=null,busy=false,caller=false,pendingCandidates=[];
let ringContext=null,ringTimer=null,ringNodes=[];
let callAudioContext=null,callAudioFrame=null,callMeters=[],remoteUserId=null,presenceTimer=null,callClockTimer=null,callStartedAt=0,speakerEnabled=false;
const el=id=>document.getElementById(id);
async function api(url,opts={}){const r=await fetch(url,{cache:'no-store',...opts});const d=await r.json().catch(()=>({}));if(!r.ok)throw new Error(d.error||'Ошибка звонка');return d;}
function signal(type,payload={}){return api('/api/calls/'+callId+'/signal',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({type,payload})});}
function setCallAvatar(name,url){const node=el('callAvatar');if(!node)return;node.replaceChildren();if(url){const img=document.createElement('img');img.src=url;img.alt='';img.onerror=()=>{node.textContent=(name||'M').slice(0,1).toUpperCase();};node.appendChild(img);}else node.textContent=(name||'M').slice(0,1).toUpperCase();}
function setCallPresence(isOnline,lastActive){const node=el('callContactPresence');if(!node)return;if(isOnline){node.textContent='В сети';node.style.color='#43d29a';return;}if(lastActive){const date=new Date(lastActive);node.textContent='Был(а) в сети '+date.toLocaleString('ru-RU',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'});}else node.textContent='Не в сети';node.style.color='';}
async function refreshCallPresence(){if(!remoteUserId)return;try{const data=await api('/api/presence/'+remoteUserId);setCallPresence(data.is_online,data.last_active);}catch(_){}}
function startCallPresencePolling(){clearInterval(presenceTimer);refreshCallPresence();presenceTimer=setInterval(()=>{if(document.visibilityState==='visible')refreshCallPresence();},8000);}
function show(title,status,mode='audio',avatar='',presence={}){el('callTitle').textContent=title||'Звонок';el('callStatus').textContent=status||'Подключение…';setCallAvatar(title,avatar);setCallPresence(presence.is_online,presence.last_active);if(el('callVideoStage'))el('callVideoStage').style.display=mode==='video'?'grid':'none';el('callOverlay').classList.remove('minimized');el('callOverlay').classList.add('open');el('callOverlay').setAttribute('aria-hidden','false');resetCallClock();}
function formatCallTime(seconds){const h=Math.floor(seconds/3600),m=Math.floor(seconds%3600/60),s=seconds%60;return [h,m,s].map(v=>String(v).padStart(2,'0')).join(':');}
function resetCallClock(){clearInterval(callClockTimer);callClockTimer=null;callStartedAt=0;if(el('callTimer'))el('callTimer').textContent='00:00:00';}
function startCallClock(){if(callStartedAt)return;callStartedAt=Date.now();const tick=()=>{if(el('callTimer'))el('callTimer').textContent=formatCallTime(Math.floor((Date.now()-callStartedAt)/1000));};tick();callClockTimer=setInterval(tick,1000);}
function toggleCallMinimize(){const overlay=el('callOverlay');if(overlay)overlay.classList.toggle('minimized');}
function showCallParticipantsInfo(){const message='Добавление участников и групповые звонки пока не поддерживаются.';if(typeof window.toastMessenger==='function')window.toastMessenger(message);else alert(message);}
function toggleCallMore(){el('callMoreMenu')?.classList.toggle('open');}
async function applyCallAudioRoute(){
 const audio=el('callRemoteAudio');if(audio){audio.muted=false;audio.volume=1;}
 const session=navigator.audioSession;if(session){try{session.type=speakerEnabled?'playback':'play-and-record';}catch(error){console.warn('Audio route mode unavailable',error);}}
 const button=el('callSpeakerButton');if(button){button.setAttribute('aria-pressed',String(speakerEnabled));button.setAttribute('aria-label',speakerEnabled?'Выключить громкую связь':'Включить громкую связь');button.title=speakerEnabled?'Громкая связь включена':'Разговорный динамик';button.classList.toggle('is-speaker-on',speakerEnabled);}
}
function toggleCallSpeaker(){speakerEnabled=!speakerEnabled;applyCallAudioRoute();}
// Звуки: тихие длинные гудки при исходящем, мелодия при входящем
let toneMaster=null,toneKind=null,vibrateTimer=null;
const AudioCtor=window.AudioContext||window.webkitAudioContext;
function toneContext(){if(!AudioCtor)return null;if(!ringContext||ringContext.state==='closed')ringContext=new AudioCtor();if(ringContext.state!=='running')ringContext.resume().catch(()=>{});return ringContext;}
['pointerdown','keydown'].forEach(n=>document.addEventListener(n,()=>toneContext(),{once:true,capture:true}));
function note(freq,at,length,volume,type='sine'){const osc=ringContext.createOscillator(),gain=ringContext.createGain();osc.type=type;osc.frequency.value=freq;gain.gain.setValueAtTime(.0001,at);gain.gain.exponentialRampToValueAtTime(volume,at+.02);gain.gain.setValueAtTime(volume,at+Math.max(.03,length*.35));gain.gain.exponentialRampToValueAtTime(.0001,at+length);osc.connect(gain);gain.connect(toneMaster);osc.start(at);osc.stop(at+length+.02);ringNodes.push(osc);osc.onended=()=>{ringNodes=ringNodes.filter(n=>n!==osc);};}
function stopCallTone(){clearInterval(ringTimer);ringTimer=null;clearInterval(vibrateTimer);vibrateTimer=null;toneKind=null;navigator.vibrate?.(0);if(toneMaster){toneMaster.disconnect();toneMaster=null;}ringNodes.forEach(n=>{try{n.stop();}catch(_){}});ringNodes=[];}
function playCallTone(kind='outgoing'){stopCallTone();if(!toneContext())return;toneKind=kind;toneMaster=ringContext.createGain();toneMaster.connect(ringContext.destination);
 const outgoing=()=>{const at=ringContext.currentTime+.05;note(425,at,1.15,.07);note(850,at,1.15,.006);};
 const incoming=()=>{const t=ringContext.currentTime+.05;[[659.25,0],[830.61,.13],[987.77,.26],[1318.51,.39],[987.77,.58],[1318.51,.71],[1661.22,.86]].forEach(([f,d])=>{note(f,t+d,.42,.11,'triangle');note(f*2,t+d,.16,.018);});};
 const pattern=kind==='incoming'?incoming:outgoing;pattern();ringTimer=setInterval(()=>{if(toneMaster)pattern();},kind==='incoming'?2300:4000);
 if(kind==='incoming'&&navigator.vibrate){const buzz=()=>navigator.vibrate([350,150,350]);buzz();vibrateTimer=setInterval(buzz,2300);}}
function setCallState(state){const o=el('callOverlay');if(o)o.dataset.state=state;}
let callGen=0,watchTimer=null,ringDeadline=null;const dismissed=new Set();
const notify=text=>window.toastMessenger?.(text);
function hangupSound(){if(typeof window.playAppNotificationSound==='function')window.playAppNotificationSound('hangup');}
function stopWatch(){clearInterval(watchTimer);clearTimeout(ringDeadline);watchTimer=null;ringDeadline=null;}
// пока телефон звонит, следим, не сбросил ли звонящий (или не ответили ли на другом устройстве)
function watchRinging(id){stopWatch();let checking=false;const check=async()=>{if(checking||callId!==id)return;checking=true;try{const d=await api('/api/calls/'+id+'/signal?after=0');if(callId===id&&el('callOverlay').dataset.state==='incoming'&&d.status!=='ringing'){dismissed.add(id);cleanup();}}catch(_){}finally{checking=false;}};watchTimer=setInterval(check,1200);check();ringDeadline=setTimeout(()=>{if(callId===id){dismissed.add(id);cleanup();}},50000);}
function showIncoming(name,avatar,presence){show(name||'Входящий звонок',callMode==='video'?'Входящий видеозвонок':'Входящий аудиозвонок',callMode,avatar,presence);setCallState('incoming');el('callAcceptButton').style.display='';el('callRejectButton').style.display='';playCallTone('incoming');watchRinging(callId);}
function hide(){el('callOverlay')?.classList.remove('open');el('callOverlay')?.setAttribute('aria-hidden','true');['callRemoteVideo','callLocalVideo','callRemoteAudio'].forEach(id=>{if(el(id))el(id).srcObject=null;});}
async function media(){
 const session=navigator.audioSession;if(session){try{session.type=speakerEnabled?'playback':'play-and-record';}catch(_){}}
 const mine=callGen;const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true},video:callMode==='video'});
 if(mine!==callGen){stream.getTracks().forEach(t=>t.stop());throw new Error('cancelled');}
 local=stream;
 setCallMuted(false);el('callLocalVideo').srcObject=local;el('callLocalVideo').style.display=callMode==='video'?'block':'none';el('callVideoButton').style.display='';applyCallAudioRoute();startCallMeter(local);
}
function peer(){pc=new RTCPeerConnection({iceServers:[{urls:'stun:stun.l.google.com:19302'},{urls:'stun:stun.cloudflare.com:3478'}]});remote=new MediaStream();pendingCandidates=[];el('callRemoteVideo').srcObject=remote;el('callRemoteVideo').muted=true;el('callRemoteAudio').srcObject=remote;el('callRemoteVideo').style.display=callMode==='video'?'block':'none';el('callAvatar').style.display=callMode==='video'?'none':'';local.getTracks().forEach(t=>pc.addTrack(t,local));pc.ontrack=e=>{e.streams[0].getTracks().forEach(t=>{if(!remote.getTracks().some(existing=>existing.id===t.id))remote.addTrack(t);});const audio=el('callRemoteAudio');if(audio){audio.srcObject=remote;audio.muted=false;audio.play().catch(()=>{});}startCallMeter(remote);};pc.onicecandidate=e=>{if(e.candidate)signal('candidate',e.candidate.toJSON()).catch(()=>{});};pc.onconnectionstatechange=()=>{if(pc?.connectionState==='connected'){stopCallTone();stopWatch();setCallState('active');startCallClock();el('callStatus').textContent='Соединение установлено';}else if(pc?.connectionState==='failed'){notify('Связь прервалась');endMessengerCall();}};}
async function startMessengerCall(mode){
 if(busy||callId)return;speakerEnabled=false;el('chatCallChoice')?.classList.remove('open');
 if(!navigator.mediaDevices?.getUserMedia||!window.RTCPeerConnection){notify('Звонки не поддерживаются этим браузером.');return;}
 const recipient=el('recipientId')?.value;if(!recipient)return;
 const mine=++callGen;busy=true;caller=true;callMode=mode;lastId=0;
 el('callAcceptButton').style.display='none';el('callRejectButton').style.display='none';el('callEndButton').style.display='';el('callMuteButton').style.display='';
 show(document.querySelector('.chat-peer-name')?.textContent.trim()||'Звонок','Вызов…',mode);setCallState('outgoing');playCallTone('outgoing');
 try{
  const d=await api('/api/calls/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({recipient_id:recipient,mode})});
  if(mine!==callGen){api('/api/calls/'+d.call_id+'/signal',{method:'POST',headers:{'Content-Type':'application/json'},body:'{"type":"end"}'}).catch(()=>{});return;}
  callId=d.call_id;remoteUserId=Number(recipient);startCallPresencePolling();setCallAvatar(d.recipient?.name,d.recipient?.avatar_url||'');el('callTitle').textContent=d.recipient?.name||'Звонок';
  ringDeadline=setTimeout(()=>{if(mine===callGen&&el('callOverlay').dataset.state==='outgoing'){notify('Нет ответа');endMessengerCall();}},45000);
  await media();peer();const offer=await pc.createOffer();await pc.setLocalDescription(offer);await signal('offer',{type:offer.type,sdp:offer.sdp});pollSignals();
 }catch(e){if(mine===callGen){notify(e.message);endMessengerCall();}}
}
async function acceptMessengerCall(){
 if(!callId||el('callOverlay').dataset.state!=='incoming')return;
 const mine=callGen,id=callId;stopCallTone();stopWatch();setCallState('active');speakerEnabled=false;
 el('callAcceptButton').style.display='none';el('callRejectButton').style.display='none';el('callEndButton').style.display='';el('callMuteButton').style.display='';el('callStatus').textContent='Подключаемся…';
 try{
  const state=await api('/api/calls/'+id+'/signal?after=0');if(mine!==callGen)return;
  if(state.status!=='ringing'){notify('Звонок уже завершён');cleanup();return;}
  await media();peer();await signal('accept');lastId=0;const d=await api('/api/calls/'+id+'/signal?after=0');for(const s of d.signals||[])await process(s);pollSignals();
 }catch(e){if(mine===callGen){notify(e.message);endMessengerCall();}}
}
async function process(s){
 if(s.id<=lastId)return;lastId=s.id;
 if(s.type==='offer'&&pc){try{await pc.setRemoteDescription(new RTCSessionDescription(s.payload));if((s.payload.sdp||'').includes('m=video')){callMode='video';el('callVideoStage').style.display='grid';el('callRemoteVideo').style.display='block';el('callAvatar').style.display='none';el('callVideoButton').style.display='';}for(const c of pendingCandidates.splice(0)){try{await pc.addIceCandidate(new RTCIceCandidate(c));}catch(_){}}const answer=await pc.createAnswer();await pc.setLocalDescription(answer);await signal('answer',{type:answer.type,sdp:answer.sdp});el('callStatus').textContent='Ожидаем подключение…';}catch(error){console.warn('Could not apply call offer',error);}}
 else if(s.type==='answer'&&pc&&pc.signalingState!=='stable'){await pc.setRemoteDescription(new RTCSessionDescription(s.payload));for(const c of pendingCandidates.splice(0)){try{await pc.addIceCandidate(new RTCIceCandidate(c));}catch(_){}}el('callStatus').textContent='Подключаемся…';}
 else if(s.type==='candidate'&&pc){if(pc.remoteDescription){try{await pc.addIceCandidate(new RTCIceCandidate(s.payload));}catch(_){}}else pendingCandidates.push(s.payload);}
}
let signalPollBusy=false;
function pollSignals(){clearInterval(pollTimer);const id=callId;pollTimer=setInterval(async()=>{if(callId!==id||signalPollBusy)return;signalPollBusy=true;try{const d=await api('/api/calls/'+id+'/signal?after='+lastId);if(callId!==id)return;
 if(['ended','rejected'].includes(d.status)){if(d.status==='rejected')notify('Звонок отклонён');dismissed.add(id);hangupSound();cleanup();return;}
 if(d.status==='active'&&el('callOverlay').dataset.state==='outgoing'){stopCallTone();clearTimeout(ringDeadline);setCallState('active');}
 for(const s of d.signals||[])await process(s);}catch(_){}finally{signalPollBusy=false;}},1000);}
let incomingPollBusy=false;
async function pollIncoming(){if(callId||busy||incomingPollBusy)return;incomingPollBusy=true;try{const d=await api('/api/calls/incoming');if(!d.call||callId||busy||dismissed.has(d.call.id))return;callGen++;busy=true;callId=d.call.id;remoteUserId=Number(d.call.caller_id)||null;callMode=d.call.mode;caller=false;lastId=0;startCallPresencePolling();showIncoming(d.call.name,d.call.avatar_url||'',d.call);}catch(_){}finally{incomingPollBusy=false;}}
async function finishCall(type){const id=callId;if(id)dismissed.add(id);cleanup();hangupSound();if(!id)return;const send=()=>api('/api/calls/'+id+'/signal',{method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify({type,payload:{}})});try{await send();}catch(_){setTimeout(()=>send().catch(()=>{}),1500);}}
function rejectMessengerCall(){return finishCall('reject');}
function endMessengerCall(){return finishCall('end');}
addEventListener('pagehide',()=>{if(callId&&el('callOverlay')?.dataset.state!=='incoming')navigator.sendBeacon('/api/calls/'+callId+'/signal',new Blob(['{"type":"end"}'],{type:'application/json'}));});
function stopCallMeter(){if(callAudioFrame)cancelAnimationFrame(callAudioFrame);callAudioFrame=null;callMeters=[];const avatar=el('callAvatar');if(avatar){avatar.style.transform='';const frame=avatar.parentElement;if(frame){frame.style.removeProperty('--call-ring-scale');frame.style.removeProperty('--call-ring-opacity');}}if(callAudioContext){callAudioContext.close().catch(()=>{});callAudioContext=null;}}
function startCallMeter(stream){if(!stream||!stream.getAudioTracks().some(t=>t.readyState==='live'))return;try{const AudioCtx=window.AudioContext||window.webkitAudioContext;if(!AudioCtx)return;if(!callAudioContext)callAudioContext=new AudioCtx();if(callAudioContext.state==='suspended')callAudioContext.resume().catch(()=>{});const source=callAudioContext.createMediaStreamSource(stream),analyser=callAudioContext.createAnalyser();analyser.fftSize=256;analyser.smoothingTimeConstant=.76;source.connect(analyser);callMeters.push({source,analyser,data:new Uint8Array(analyser.fftSize)});if(callAudioFrame)return;const tick=()=>{let level=0;for(const meter of callMeters){meter.analyser.getByteTimeDomainData(meter.data);let sum=0;for(let i=0;i<meter.data.length;i++){const value=(meter.data[i]-128)/128;sum+=value*value;}level=Math.max(level,Math.min(1,Math.sqrt(sum/meter.data.length)*4));}const avatar=el('callAvatar');if(avatar){const frame=avatar.parentElement;if(frame){frame.style.setProperty('--call-ring-scale',String(1+level*.24));frame.style.setProperty('--call-ring-opacity',String(.18+level*.82));}avatar.style.transform='scale('+String(1+level*.045)+')';}callAudioFrame=requestAnimationFrame(tick);};tick();}catch(error){console.debug('Call audio meter unavailable',error);}}
function cleanup(){callGen++;stopWatch();stopCallTone();setCallState('idle');resetCallClock();stopCallMeter();clearInterval(pollTimer);clearInterval(presenceTimer);presenceTimer=null;remoteUserId=null;pollTimer=null;pc?.close();pc=null;local?.getTracks().forEach(t=>t.stop());local=null;remote=null;callId=null;lastId=0;busy=false;caller=false;if(el('callAcceptButton'))el('callAcceptButton').style.display='none';if(el('callRejectButton'))el('callRejectButton').style.display='none';if(el('callEndButton'))el('callEndButton').style.display='';if(el('callMoreMenu'))el('callMoreMenu').classList.remove('open');if(el('callOverlay'))el('callOverlay').classList.remove('minimized');speakerEnabled=false;if(el('callSpeakerButton')){el('callSpeakerButton').setAttribute('aria-pressed','false');el('callSpeakerButton').classList.remove('is-speaker-on');}try{if(navigator.audioSession)navigator.audioSession.type='auto';}catch(_){}if(el('callMuteButton')){el('callMuteButton').style.display='';setCallMuted(false);}hide();}
function setCallMuted(muted){
const tracks=local?.getAudioTracks()||[];
tracks.forEach(track=>{track.enabled=!muted;});
const button=el('callMuteButton');if(!button)return;
button.dataset.muted=String(muted);
button.setAttribute('aria-pressed',String(muted));
button.setAttribute('aria-label',muted?'Включить микрофон':'Выключить микрофон');
button.title=muted?'Включить микрофон':'Выключить микрофон';
button.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2.5" width="6" height="12" rx="3"/><path d="M5 10.5a7 7 0 0 0 14 0M12 17.5V22m-4 0h8"/>'+(muted?'<path d="m4 4 16 16" stroke="#ff8098" stroke-width="2.4"/>':'')+'</svg>';
button.classList.toggle('is-muted',muted);
}
function toggleCallMute(){const tracks=local?.getAudioTracks()||[];if(!tracks.length)return;setCallMuted(tracks.some(track=>track.enabled));}
async function toggleCallVideo(){
 if(!local||!pc)return;let track=local.getVideoTracks()[0];
 if(!track){try{
  const camera=await navigator.mediaDevices.getUserMedia({video:{facingMode:'user',width:{ideal:1280},height:{ideal:720}}});
  track=camera.getVideoTracks()[0];if(!track)return;local.addTrack(track);pc.addTrack(track,local);callMode='video';
  el('callVideoStage').style.display='grid';el('callLocalVideo').style.display='block';el('callAvatar').style.display='none';
  const offer=await pc.createOffer();await pc.setLocalDescription(offer);await signal('offer',{type:offer.type,sdp:offer.sdp});el('callStatus').textContent='Видеосвязь включена';
 }catch(error){if(typeof window.toastMessenger==='function')window.toastMessenger('Не удалось включить камеру: '+(error.message||'нет доступа'));return;}}
 else{track.enabled=!track.enabled;if(el('callLocalVideo'))el('callLocalVideo').style.opacity=track.enabled?'1':'.35';el('callStatus').textContent=track.enabled?'Камера включена':'Камера выключена';}
 const button=el('callVideoButton');if(button){button.setAttribute('aria-pressed',String(!!track.enabled));button.classList.toggle('is-muted',!track.enabled);button.setAttribute('aria-label',track.enabled?'Выключить камеру':'Включить камеру');}
}

function openIncomingCallFromNative(id,mode,name,callerId){
if(callId===id||dismissed.has(id))return;if(callId)cleanup();
callGen++;callId=id;remoteUserId=Number(callerId)||null;callMode=mode==='video'?'video':'audio';caller=false;lastId=0;busy=true;
if(remoteUserId)startCallPresencePolling();showIncoming(name,'',{is_online:false});
}
async function handleNativeCallAction(id,action,mode,name,callerId){
if(action==='ring'){openIncomingCallFromNative(id,mode,name,callerId);return;}
if(action==='accept'){openIncomingCallFromNative(id,mode,name,callerId);await acceptMessengerCall();return;}
if(action==='decline'){callId=id;callMode=mode==='video'?'video':'audio';caller=false;busy=true;await rejectMessengerCall();}
}
window.registerNativePushToken=async function(token){
if(!token)return;
try{await fetch('/api/push/register',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({token})});}catch(_){}
};

Object.assign(window,{startMessengerCall,acceptMessengerCall,rejectMessengerCall,endMessengerCall,toggleCallMute,toggleCallVideo,toggleCallSpeaker,toggleCallMinimize,toggleCallMore,showCallParticipantsInfo,handleNativeCallAction});
setInterval(pollIncoming,2000);pollIncoming();document.addEventListener('visibilitychange',()=>{if(!document.hidden){pollIncoming();if(callId)pollSignals();}});
})();