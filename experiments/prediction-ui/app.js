// BEGIN: jeraldinekr-max lightning prediction frontend
'use strict';
let horizon = 30;
let selectedStation = '108';
let activeForecasts = forecastData;
let latestMetadata = null;
function clock(value){return new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(value));}
function dateTime(value){return new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(value))+' KST';}
const names = {'108':'서울','119':'수원','133':'대전','159':'부산'};
const ranges = [ ['0–30km','0_30km',['78.9% / 43.6%','71.9% / 39.5%']], ['30–50km','30_50km',['83.8% / 47.4%','77.5% / 43.8%']], ['50km 이내 전체','within50km',['82.1% / 36.3%','75.8% / 37.1%']] ];
function percent(value) { if(value === undefined || value === null || value === '' || !Number.isFinite(Number(value))) return '자료 없음'; const n=Number(value)*100; return n>0 && n<0.1 ? '0.1% 미만' : n.toFixed(1)+'%'; }
function geoRing(latitude,longitude,km){
 const phi=latitude*Math.PI/180,lambda=longitude*Math.PI/180,d=km/6371.0088,points=[];
 for(let bearing=0;bearing<=360;bearing+=5){
  const theta=bearing*Math.PI/180;
  const p=Math.asin(Math.sin(phi)*Math.cos(d)+Math.cos(phi)*Math.sin(d)*Math.cos(theta));
  const l=lambda+Math.atan2(Math.sin(theta)*Math.sin(d)*Math.cos(phi),Math.cos(d)-Math.sin(phi)*Math.sin(p));
  points.push([(l*180/Math.PI-123)*48,(43.5-p*180/Math.PI)*60]);
 }
 return points;
}
function svgElement(name,attributes,text){
 const element=document.createElementNS('http://www.w3.org/2000/svg',name);
 for(const [key,value]of Object.entries(attributes))element.setAttribute(key,String(value));
 if(text!==undefined)element.textContent=text;
 return element;
}
function renderMap(latitude,longitude,known){
 const rings=document.querySelector('#radius-rings'),icons=document.querySelector('#observation-icons');rings.replaceChildren();icons.replaceChildren();
 if(known){
  for(const km of [50,30]){
   const points=geoRing(latitude,longitude,km);
   rings.appendChild(svgElement('path',{d:'M'+points.map(p=>p.join(',')).join(' L')+' Z',fill:km===50?'#347acb0c':'none',stroke:km===50?'#769ac4':'#2567ae','stroke-width':km===50?1.2:1.5,'stroke-dasharray':km===50?'4 3':'none'}));
   const at=points[km===50?0:36];rings.appendChild(svgElement('text',{x:at[0]-12,y:at[1]+(km===50?-4:12),class:'radius-label'},km+'km'));
  }
 }
 const choices=document.querySelector('#station-choices');choices.replaceChildren();
 for(const [id,name]of Object.entries(names)){
  const point=activeForecasts[id]||(typeof stationLocations!=='undefined'?stationLocations[id]:null);
  if(!Number.isFinite(Number(point?.latitude))||!Number.isFinite(Number(point?.longitude)))continue;
  const x=(Number(point.longitude)-123)*48,y=(43.5-Number(point.latitude))*60;
  const item=svgElement('g',{role:'button',tabindex:'0','aria-label':name+' '+id+' 관측지점 선택','aria-pressed':String(id===selectedStation),class:'station-choice','data-station':id});
  item.appendChild(svgElement('circle',{cx:x,cy:y,r:10,class:'station-hit'}));
  item.appendChild(svgElement('circle',{cx:x,cy:y,r:4,class:'station-dot'}));
  item.appendChild(svgElement('text',{x:x+9,y:y+(id==='119'?12:-8),class:'station-name'},name));
  const choose=()=>{selectedStation=id;render();};item.addEventListener('click',choose);
  item.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();choose();document.querySelector('[data-station="'+id+'"]').focus();}});
  choices.appendChild(item);
 }
 const data=latestMetadata?latestMetadata.map_observations:(typeof historicalMapObservations!=='undefined'?historicalMapObservations:null);
 if(!data){document.querySelector('#map-observation-time').textContent='위치 관측자료 없음';return;}
 const add=(item,symbol,description)=>{
  const lon=Number(item.longitude),lat=Number(item.latitude);
  if(!Number.isFinite(lon)||!Number.isFinite(lat)||lon<125.4||lon>131.9||lat<33||lat>38.6)return;
  const icon=svgElement('text',{x:(lon-123)*48,y:(43.5-lat)*60,'text-anchor':'middle','dominant-baseline':'central',class:'map-weather-icon'},symbol);
  icon.appendChild(svgElement('title',{},description));icons.appendChild(icon);
 };
 for(const event of data.lightning||[])add(event,'⚡','번개 관측 '+dateTime(event.time));
 for(const event of data.rain||[])add(event,'🌧','강수 관측 · '+event.station+' 지점 · '+Number(event.amount_mm).toFixed(1)+'mm · '+dateTime(event.time));
 const missing=data.rain_status==='coordinates_unavailable'?' · 강수 지점좌표 조회 불가':'';
 const sampled=data.lightning_total_in_view>data.lightning_displayed?' · 번개 '+data.lightning_total_in_view+'건 중 '+data.lightning_displayed+'건 표시':'';
 document.querySelector('#map-observation-time').textContent='관측 '+clock(data.window_start)+'–'+clock(data.reference_time)+missing+sampled;
}
function render() {
 const station=selectedStation;
 const data=activeForecasts[station];
 // Only explicit backend decisions suppress probabilities. Never infer non-occurrence from missing data or rounded zero.
 const value=(minutes,key)=>{
  const probability=data?.['probability_'+minutes+'m_'+key];
  const display=percent(probability);
  if(display==='자료 없음') return display;
  const overall=data?.['occurrence_'+minutes+'m_within50km'];
  const local=data?.['occurrence_'+minutes+'m_'+key];
  return overall===false || local===false ? '-' : display;
 };
 document.querySelector('#location').textContent=names[station]+' 주변';
 document.querySelector('#diagram-station').textContent=names[station];
 const locationData=data||(typeof stationLocations!=='undefined'?stationLocations[station]:null);
 const latitude=Number(locationData?.latitude),longitude=Number(locationData?.longitude);
 const hasCoordinates=Number.isFinite(latitude)&&Number.isFinite(longitude)&&Math.abs(latitude)<=90&&Math.abs(longitude)<=180;
 const marker=document.querySelector('#station-marker');
 marker.setAttribute('visibility',hasCoordinates?'visible':'hidden');
 document.querySelector('#map-unavailable').hidden=hasCoordinates;
 if(hasCoordinates){
  marker.setAttribute('transform','translate('+((longitude-123)*48)+','+((43.5-latitude)*60)+')');
  document.querySelector('#marker-label').textContent=names[station];
 }

 const reference=latestMetadata?.prediction_time || '2025-08-13T03:00:00+09:00';
 renderMap(latitude,longitude,hasCoordinates);
 document.querySelector('#window').textContent=clock(reference)+'–'+clock(new Date(new Date(reference).getTime()+horizon*60000))+' 동안';
 document.querySelector('#prediction-time').textContent=dateTime(reference);
 document.querySelector('#radar-time').textContent=latestMetadata?'사용 레이더 '+clock(latestMetadata.radar_time)+' 관측 · '+clock(latestMetadata.calculated_at)+' 계산':'과거 시험 자료';
 const occurrence=data?.['occurrence_'+horizon+'m_within50km'];
 const totalProbability=percent(data?.['probability_'+horizon+'m_within50km']);
 const verdict=horizon>60?(horizon/60)+'시간 예측 미학습':totalProbability==='자료 없음'?'예측 정보 없음':occurrence===true?'낙뢰발생':occurrence===false?'낙뢰미발생':'판정 대기';
 document.querySelector('#total-verdict').textContent=verdict;
 document.querySelector('#total').textContent=totalProbability==='자료 없음'?'':'('+totalProbability+')';
 document.querySelector('#rain-location').textContent=names[station]+' 지점';
 const rainKey='rain_probability_'+horizon+'m';
 const rainScore=percent(data?.[rainKey]);
 const rainReady=[60,120,240].includes(horizon)&&rainScore!=='자료 없음';
 const rainOccurrence=data?.['rain_occurrence_'+horizon+'m'];
 document.querySelector('#rain-window').textContent='선택 구간: '+clock(reference)+'–'+clock(new Date(new Date(reference).getTime()+horizon*60000));
 document.querySelector('#rain-verdict').textContent=horizon===30?'30분 예측 미학습':!rainReady?'예측 정보 없음':rainOccurrence===true?'강수예상':rainOccurrence===false?'강수 미발생 예상':'판정 대기';
 document.querySelector('#rain-probability').textContent=rainReady?'('+rainScore+')':'';
 const amount=data?.['rain_amount_mm_'+horizon+'m'];
 document.querySelector('#rain-amount').textContent=rainReady&&typeof amount==='number'&&Number.isFinite(amount)?amount.toFixed(1)+' mm':'-';
 document.querySelector('#rain-description').textContent=horizon===30?'현재 강수1안은1·2·4시간 누적 강수량과 발생 여부를 예측합니다.':'선택 구간의 누적0.1mm 이상 발생확률과 평균 예상 누적량입니다.';
 const history={60:'71.0% / 26.4%',120:'70.4% / 30.7%',240:'66.0% / 39.2%'};
 document.querySelector('#rain-metrics').textContent='기존1안 여름 사례 · 탐지율 / 오경보 비율: '+(history[horizon]||'30분 미학습');
 if(horizon>60)document.querySelector('#window').textContent='낙뢰는30분·1시간 예측을 지원합니다.';
 document.querySelector('#inner').textContent=value(horizon,'0_30km');
 document.querySelector('#outer').textContent=value(horizon,'30_50km');
 const show=document.querySelector('#show-performance').checked;
 document.querySelector('#probability-rows').innerHTML=ranges.map(([label,key,metrics])=>'<tr><th scope="row">'+label+'</th><td class="probability">'+value(30,key)+'</td><td class="performance" '+(show?'':'hidden')+'>'+metrics[0]+'</td><td class="probability">'+value(60,key)+'</td><td class="performance" '+(show?'':'hidden')+'>'+metrics[1]+'</td></tr>').join('');
 document.querySelectorAll('thead .performance').forEach(el=>el.hidden=!show);
 document.querySelector('#performance-note').hidden=!show;
 document.querySelectorAll('[data-horizon]').forEach(button=>button.setAttribute('aria-pressed',String(Number(button.dataset.horizon)===horizon)));
}

document.querySelector('#show-performance').addEventListener('change',render);
document.querySelectorAll('[data-horizon]').forEach(button=>button.addEventListener('click',()=>{horizon=Number(button.dataset.horizon);render();}));
document.querySelector('#explain').addEventListener('click',()=>document.querySelector('#help').showModal());
document.querySelector('#close-help').addEventListener('click',()=>document.querySelector('#help').close());
const currentButton=document.querySelector('#current-button');
currentButton.addEventListener('click',async()=>{
 const status=document.querySelector('#current-status');
 if(location.protocol==='file:'){
  status.textContent='현재는 과거자료 시안입니다. 실제 자동 수집·실시간 업데이트는 Drive 인증과 예약 작업을 연결한 홈페이지에서 동작합니다.';
  return;
 }
 currentButton.disabled=true;
 status.textContent='강수·낙뢰 자료를 새로 수집해 두 모델의 예측을 갱신합니다. 재학습은 매일03:00에 실행합니다.';
 try{
  const apiBase=document.querySelector('meta[name="current-api"]')?.content||'/api/current';
  const csrf=document.querySelector('meta[name="current-csrf"]')?.content;
  const headers={'Content-Type':'application/json'};
  if(csrf)headers['X-CSRFToken']=csrf;
  const response=await fetch(apiBase,{method:'POST',headers,body:'{}'});
  const request=await response.json();
  if(!response.ok)throw new Error(request.message||'최신 예측 요청에 실패했습니다.');
  const deadline=Date.now()+31*60*1000;
  let complete=false;
  while(Date.now()<deadline){
   await new Promise(resolve=>setTimeout(resolve,4000));
   const polled=await fetch(apiBase+'/'+encodeURIComponent(request.id),{cache:'no-store'});
   if(!polled.ok)throw new Error('작업 상태를 확인할 수 없습니다.');
   const job=await polled.json();
   status.textContent=job.message||'계산 중입니다.';
   if(job.status==='error')throw new Error(job.message);
   if(job.status==='success'){
    const result=job.result;
    if(!result?.forecasts||!Number.isFinite(Date.parse(result.prediction_time))||!Number.isFinite(Date.parse(result.radar_time))||!Number.isFinite(Date.parse(result.calculated_at)))throw new Error('예측 응답 형식이 올바르지 않습니다.');
    activeForecasts=result.forecasts;latestMetadata=result;render();
    status.textContent='두 모델 예측 갱신 완료 · 기준 '+clock(result.prediction_time)+' / 레이더 '+clock(result.radar_time)+' · '+trainingLabel(result.training)+(result.storage==='not_saved'?' · Drive 저장 미연결: '+result.storage_message:'');
    complete=true;break;
   }
  }
  if(!complete)throw new Error('작업 대기 시간이 초과되었습니다. 잠시 후 다시 확인해 주세요.');
 }catch(error){status.textContent=(error.message||'최신 예측에 실패했습니다.')+' 기존 표시 자료를 유지합니다.';}
 finally{currentButton.disabled=false;}
});
function trainingLabel(training){
 const labels={scheduled_daily:'재학습 매일03:00 KST',candidate_accepted:'두 모델 재학습·검증 통과, 함께 교체',candidate_rejected:'두 모델 재학습 후 검증 미달, 기존 모델 유지',waiting_for_labels:'미래 정답 누적 중',waiting_for_validation:'학습·검증 표본 누적 중',waiting_for_validation_classes:'발생·미발생 검증 사례 누적 중',training_failed_existing_models_kept:'재학습 실패, 기존 모델 유지'};
 return training?.message||labels[training?.status]||'재학습 상태 확인 중';
}
async function loadLatest(){
 if(currentButton.disabled||document.visibilityState==='hidden')return;
 try{
  const endpoint=document.querySelector('meta[name="latest-api"]')?.content||'/api/latest';
  const response=await fetch(endpoint,{cache:'no-store',signal:AbortSignal.timeout(10000)});
  if(!response.ok)return;
  const result=await response.json();
  if(result.status!=='success'||result.model_plan!=='plan1'||!result.forecasts||!Number.isFinite(Date.parse(result.prediction_time)))return;
  if(!latestMetadata||Date.parse(result.calculated_at)>Date.parse(latestMetadata.calculated_at)){
   activeForecasts=result.forecasts;latestMetadata=result;render();
   document.querySelector('#current-status').textContent='최근 자동/수동 실행 결과 · '+dateTime(result.prediction_time)+' · '+trainingLabel(result.training)+(result.storage==='not_saved'?' · Drive 저장 미연결: '+result.storage_message:'');
  }
 }catch(error){/* Keep the last explicitly dated prediction when latest-result transport fails. */}
}
render();
if(typeof location!=='undefined'&&location.protocol!=='file:'){
 loadLatest();
 if(typeof window!=='undefined')window.setInterval(loadLatest,60000);
}
// END: jeraldinekr-max lightning prediction frontend
