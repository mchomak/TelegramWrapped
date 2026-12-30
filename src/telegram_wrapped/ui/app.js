'use strict';
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="session-token"]').content;
let current = null, containerMode = null;
const phases = {idle:'Ожидание источника', opened:'Сохранённый результат открыт', importing:'Импорт и нормализация…', calculating:'Расчёт показателей…', cancelling:'Ожидаем остановку текущей операции…', cancelled:'Расчёт отменён', saving:'Сохранение отчёта…', completed:'Расчёт завершён', failed:'Расчёт остановлен из-за ошибки'};
function node(tag, text, cls) { const el=document.createElement(tag); if(text!==undefined) el.textContent=text; if(cls) el.className=cls; return el; }
async function post(path, data={}) { const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Session-Token':token},body:JSON.stringify(data)}); if(!response.ok) throw Error('Ошибка соединения'); return response.json(); }
function showSourceError(message = '') {
  const error = $('source-error');
  error.textContent = message;
  error.hidden = !message;
}

async function selectArchive(button) {
  showSourceError();
  button.disabled = true;
  try {
    if (containerMode === null) await refresh();
    if (containerMode === null) {
      showSourceError('Не удалось связаться с локальной панелью.');
      return;
    }
    let directory = null;
    if (containerMode) {
      let picked;
      try {
        const response = await fetch('http://127.0.0.1:8767/pick', {
          method: 'POST',
          headers: {'X-TW-Folder-Picker': '1'},
        });
        picked = await response.json();
      } catch {
        showSourceError('Системный выбор папки недоступен. Запустите локальный помощник Windows.');
        return;
      }
      if (picked.cancelled) return;
      if (picked.error || typeof picked.directory !== 'string') {
        showSourceError(picked.error || 'Не удалось получить выбранную папку.');
        return;
      }
      directory = picked.directory;
    }
    const data = await post('/api/select', {
      directory,
      chat_id_override: $('chat-id-override').value.trim(),
    });
    if (data.error) {
      showSourceError(data.error);
      return;
    }
    if (!data.source) return;
    resetForNewRun();
    showSource(data.source, data.sources || []);
    $('phase').textContent = 'Источник выбран';
    $('phase').className = '';
    $('metric-list').replaceChildren(node('p', 'Запустите расчёт.', 'empty'));
  } catch {
    showSourceError('Не удалось выбрать папку с выгрузкой.');
  } finally {
    button.disabled = false;
  }
}

function showError(text){ $('phase').textContent=text; $('phase').className='error'; }
const {renderMetricValue,renderMetricContext,metricDefinition,metricStatusLabels,unitsLabel,mediaLabel}=window.metricPresentation;
let participants=[], activeSlice=null;
const aliasKey='telegram-wrapped-aliases';
function aliases(){try{return JSON.parse(localStorage.getItem(aliasKey)||'{}')||{};}catch{return {};}}
function actorLabel(id){if(id===null || id===undefined || id==='' || id==='unknown')return 'Неизвестный автор';const person=participants.find(p=>String(p.id)===String(id));const name=aliases()[id] || person?.name || String(id);const duplicate=participants.filter(p=>(aliases()[p.id] || p.name || String(p.id))===name).length>1;return duplicate?`${name} (${id})`:name;}
function renderAliases(){$('alias-section').hidden=!participants.length;const box=$('aliases');box.replaceChildren(node('h3','Имена участников'));for(const person of participants){const label=node('label',`Имя для ${person.name ||  'участника'} (${person.id})`),input=node('input');input.value=aliases()[person.id] || person.name || '';input.addEventListener('change',()=>{const saved=aliases();if(input.value.trim())saved[person.id]=input.value.trim();else delete saved[person.id];try{localStorage.setItem(aliasKey,JSON.stringify(saved));}catch{showError('Не удалось сохранить имена.');}fillOwners(true);if(lastResult){showMetrics(lastResult);showCharts(lastResult);showAsrQuality(lastResult.asr_coverage);}});label.append(input);box.append(label);}}
function fillSliceAuthors(){const select=$('slice-author'),old=select.value;select.replaceChildren();const all=node('option','Весь чат');all.value='';select.append(all);for(const person of participants){const opt=node('option',actorLabel(person.id));opt.value=person.id;select.append(opt);}select.value=old;if(select.selectedIndex<0)select.value='';}
function fillOwners(skipAliases=false){const chat=current?.chats.find(c=>c.id===$('chat').value);if(chat)participants=chat.participants||[];const old=$('owner').value;$('owner').replaceChildren();const initial=node('option','Выберите владельца');initial.value='';$('owner').append(initial);for(const person of participants){const opt=node('option',actorLabel(person.id));opt.value=person.id;$('owner').append(opt);}$('owner').value=old;if(!skipAliases)renderAliases();fillSliceAuthors();}
function showSource(source,sources=[]){current=source;$('preview').replaceChildren();$('preview').append(node('p',`Формат: ${source.format === 'single_chat' ? 'один чат' : 'архив аккаунта'} · ${source.enriched ? 'обнаружены данные ASR' : 'ASR не обнаружен'}`));for(const item of sources)$('preview').append(node('p',typeof item==='string'?item:(item.filename || item.name || 'Выбранный источник')));$('chat').replaceChildren();for(const chat of source.chats){const opt=node('option',`${chat.name || 'Без названия'} · ${chat.message_count} записей · ASR: ${chat.asr_count} · медиа: ${chat.media_count}`);opt.value=chat.id;$('chat').append(opt);}$('controls').hidden=source.chats.length===0;fillOwners();showDates();}
function showDates(){const chat=current?.chats.find(c=>c.id===$('chat').value);$('date-preview').textContent=chat?.date_min && chat?.date_max ? `Наблюдаемые даты: ${chat.date_min} — ${chat.date_max}. При выборе последнего сообщения конечная граница включает его.` : 'Даты сообщений недоступны. Выбор первой или последней даты требует датированных сообщений.';}
function showMetrics(result){const catalog=result.catalog||{}, metrics=result.metrics||{},search=$('search').value.toLocaleLowerCase(),level=$('level').value,status=$('status').value,list=$('metric-list');list.replaceChildren();let category='',shown=0;for(const [id,original] of Object.entries(metrics).sort((a,b)=>{const x=catalog[a[0]]||{},y=catalog[b[0]]||{};return (x.category||'').localeCompare(y.category||'','ru')||a[0].localeCompare(b[0],undefined,{numeric:true});})){const metric=activeSlice?.[id] || (activeSlice?{...original,value:null,status:original.status==='deferred'?'deferred':'not_applicable',evidence_count:0}:original),base=catalog[id]||{name:id,category:'Другое',level:''},def={...base,name:original.name||base.name};if(search&&!`${id} ${def.name}`.toLocaleLowerCase().includes(search))continue;if(level&&String(def.level)!==level)continue;if(status&&metric.status!==status)continue;if(category!==def.category){category=def.category;list.append(node('h3',category,'category'));}const details=node('details',undefined,'metric'),summary=node('summary');summary.append(node('span',id,'metric-id'),node('span',def.name,'metric-name'),node('span',metricStatusLabels[metric.status]||metric.status,'badge'));details.append(summary);const body=node('div',undefined,'metric-detail');body.append(node('p',(metric.semantic_provenance ? metric.semantic_description : (Object.hasOwn(original,'definition') && original.definition !== base.definition ? original.definition : metricDefinition(id,base.definition))) || 'Определение недоступно.'));body.append(renderMetricValue(id,metric,{actorLabel}));if(!metric.semantic_provenance)body.append(renderMetricContext(metric,id));renderSemanticItems(body,metric);if(!activeSlice){if(metric.evidence_count>0){const area=node('div'),button=node('button','Показать сообщения');button.addEventListener('click',()=>showEvidence(area,id,0));body.append(button,area);}const add=node('button','+ Wrapped');add.disabled=!['computed','partial'].includes(metric.status);add.addEventListener('click',()=>updateDraft('add',id));body.append(add);}else body.append(node('p','Подтверждения и черновик доступны для исходного расчёта чата.','hint'));details.append(body);list.append(details);shown++;}$('count').textContent=`${shown} из ${Object.keys(metrics).length}`;if(!shown)list.append(node('p','Нет показателей по выбранным фильтрам.','empty'));}
let lastResult=null, draftGeneration=0;
let refreshGeneration=0, refreshTimer=null, refreshFlight=null, renderedResult=null;
function resetForNewRun(){refreshGeneration++;clearTimeout(refreshTimer);refreshTimer=null;refreshFlight=null;renderedResult=null;activeSlice=null;sliceGeneration++;draftGeneration++;$('draft').hidden=true;$('draft-list').replaceChildren();$('slices').hidden=true;$('slice-result').replaceChildren();$('asr-quality').hidden=true;$('filters').hidden=true;$('charts').hidden=true;$('export-controls').hidden=true;lastResult=null;}
async function updateDraft(action, metric_id, extra={}){
  const generation=draftGeneration;
  try{const data=await post('/api/draft',{action,metric_id,...extra});if(generation!==draftGeneration)return;if(data.error){showError(data.error);return;}renderDraft(data.items);}catch(error){if(generation===draftGeneration)showError('Не удалось сохранить черновик.');}
}
function renderDraft(items){
  const list=$('draft-list');list.replaceChildren();
  if(!items.length){list.append(node('p','Черновик пуст. Добавьте показатель из результатов.','empty'));return;}
  for(const [index,item] of items.entries()){
    const row=node('div',undefined,'draft-item');row.append(node('strong',`${index+1}. ${item.metric_id}`));
    const note=node('textarea');note.value=item.note;note.maxLength=4000;note.setAttribute('aria-label',`Заметка для ${item.metric_id}`);row.append(note);
    const save=node('button','Сохранить заметку');save.addEventListener('click',()=>updateDraft('note',item.metric_id,{note:note.value}));
    const up=node('button','Выше');up.disabled=index===0;up.addEventListener('click',()=>updateDraft('move',item.metric_id,{direction:'up'}));
    const down=node('button','Ниже');down.disabled=index===items.length-1;down.addEventListener('click',()=>updateDraft('move',item.metric_id,{direction:'down'}));
    const remove=node('button','Убрать');remove.addEventListener('click',()=>updateDraft('remove',item.metric_id));row.append(save,up,down,remove);list.append(row);
  }
}
function drawChart(container, title, series, note) {
  const section=node('section',undefined,'chart'); section.append(node('h3',title),node('p',note,'hint'));
  const rows=series && typeof series==='object' && !Array.isArray(series) ? Object.entries(series).filter(([,v])=>typeof v==='number' && Number.isFinite(v) && v>=0) : [];
  if(!rows.length){section.append(node('p','Нет доступных данных для отображения.','empty'));container.append(section);return;}
  const max=Math.max(...rows.map(([,value])=>value)),list=node('ul',undefined,'chart-list');
  for(const [label,value] of rows){const row=node('li');row.append(node('span',`${title==='По авторам'?actorLabel(label):label}: ${value}`));const bar=node('div',undefined,'chart-bar');bar.style.width=`${max ? value/max*100 : 0}%`;bar.setAttribute('aria-hidden','true');row.append(bar);list.append(row);}
  section.append(list);container.append(section);
}
function showCharts(result){
  const metrics=result.metrics||{},content=$('charts-content');content.replaceChildren();$('charts').hidden=false;
  drawChart(content,'По дням',metrics.b12?.value?.calendar,'Дни без записей не показаны, если полнота покрытия неизвестна.');
  drawChart(content,'По месяцам',metrics.b13?.value?.by_month,'Только наблюдаемые месяцы; неполное покрытие может влиять на значения.');
  drawChart(content,'По авторам',metrics.a1?.details?.by_actor,'Количество отправленных сообщений по стабильному ID; unknown означает неизвестного автора.');
}
function showAsrQuality(coverage){
  const section=$('asr-quality'),area=$('asr-quality-content');section.hidden=false;area.replaceChildren();
  if(!coverage){area.append(node('p','Для этого сохранённого результата покрытие ASR не рассчитано.'));return;}
  area.append(node('p',`Статус: ${metricStatusLabels[coverage.status] || 'неизвестен'}. Охват относится только к наблюдаемым записям. Отправитель записи не обязательно говорящий.`));
  const labels={eligible:'Записей',completed:'Успешно',failed:'Ошибка',missing:'Отсутствует',invalid_completed:'Пустой результат',other_status:'Другой статус',known_duration_seconds:'Известная длительность, с',known_duration_count:'С известной длительностью',unknown_duration_count:'С неизвестной длительностью',completed_known_duration_seconds:'Длительность успешных, с',completed_unknown_duration_count:'Успешных с неизвестной длительностью'};
  function table(title,rows){const cells=rows.map(([name,values])=>[{value:name,text:name,type:'text'},...Object.keys(labels).map(key=>({value:values?.[key],text:values?.[key]==null?'неизвестно':String(values[key]),type:'number'}))]);const table=window.metricPresentation.sortableTable(['Тип или отправитель',...Object.values(labels)],cells),hint=node('p','Таблицу можно прокрутить по горизонтали.','hint');table.tabIndex=0;table.setAttribute('aria-label',`Таблица ASR: ${title}`);hint.hidden=true;area.append(node('h3',title),hint,table);const update=()=>{hint.hidden=table.scrollWidth<=table.clientWidth;};requestAnimationFrame(update);if(window.ResizeObserver){const observer=new ResizeObserver(()=>{if(!table.isConnected){observer.disconnect();return;}update();});observer.observe(table);}}
  table('Всего',[['Все записи',coverage.total]]);table('По типу',Object.entries(coverage.by_type||{}).map(([key,value])=>[mediaLabel(key),value]));table('По отправителю',[...Object.entries(coverage.by_sender||{}).map(([key,value])=>[actorLabel(key),value]),['Неизвестный автор',coverage.unknown_sender]]);
}
async function refresh(){const generation=refreshGeneration;if(refreshFlight?.generation===generation)return refreshFlight.promise;clearTimeout(refreshTimer);refreshTimer=null;const promise=refreshState(generation);refreshFlight={generation,promise};try{return await promise;}finally{if(refreshFlight?.promise===promise)refreshFlight=null;}}
async function refreshState(generation){try{const state=await (await fetch('/api/state')).json();if(generation!==refreshGeneration)return;containerMode=!!state.container_mode;renderSemantic(state.semantic||{});if(containerMode){$('dictionary-select').hidden=true;}$('phase').className='';$('phase').textContent=(phases[state.job.phase]||state.job.phase)+(state.job.records!==undefined ? ` Записей: ${state.job.records}.`:'')+(state.job.error ? ` ${state.job.error}`:'')+(state.job.saved ? ` Сводки сохранены в output: ${state.job.saved.join(', ')}.`:'');if(Number.isFinite(state.job.elapsed_seconds))$('phase').textContent+=` \u041f\u0440\u043e\u0448\u043b\u043e: ${state.job.elapsed_seconds} \u0441.`;$('retry').hidden=!containerMode || !['failed','cancelled'].includes(state.job.phase);$('cancel').hidden=!['queued','running','importing','analyzing','calculating','cancelling'].includes(state.job.phase);$('cancel').disabled=state.job.phase==='cancelling';const fingerprint=state.result?JSON.stringify(state.result):null;if(state.result && fingerprint!==renderedResult){renderedResult=fingerprint;$('slices').hidden=false;if($('draft').hidden){$('draft').hidden=false;updateDraft('get');}lastResult=state.result;if(Array.isArray(lastResult.participants)){participants=lastResult.participants;renderAliases();fillSliceAuthors();}$('coverage-note').hidden=lastResult.metrics?.a1?.coverage?.period_coverage_complete===true;$('filters').hidden=false;$('export-controls').hidden=false;showMetrics(lastResult);showCharts(lastResult);showAsrQuality(lastResult.asr_coverage);}refreshTimer=setTimeout(()=>{if(generation===refreshGeneration)refresh();},3000);}catch(e){if(generation===refreshGeneration)showError('Не удалось связаться с локальным сервером.');}}
$('select').addEventListener('click', event => selectArchive(event.currentTarget));
let historyOffset=0, comparisonSelection=new Set(), friendMappings={};
async function history(){try{const query=new URLSearchParams({offset:String(historyOffset),limit:'25',query:$('history-query').value,sort:$('history-sort').value,status:$('history-status').value,period_start:$('history-from').value ? $('history-from').value+'T00:00:00Z' : '',period_end:$('history-to').value ? $('history-to').value+'T00:00:00Z' : ''});const data=await (await fetch('/api/history?'+query)).json();const list=$('history-list');list.replaceChildren();if(!data.runs.length){list.append(node('p','Сохранённых отчётов пока нет.','empty'));return;}for(const run of data.runs){const row=node('div',undefined,'history-row'),check=node('input');check.type='checkbox';check.checked=comparisonSelection.has(run.id);check.setAttribute('aria-label','Выбрать для сравнения');check.addEventListener('change',()=>check.checked?comparisonSelection.add(run.id):comparisonSelection.delete(run.id));const info=node('div');info.append(node('strong',`${run.title || 'Чат'} · ${run.status || ''} · ${new Date(run.modified_at).toLocaleString('ru-RU')}`),node('p',`${run.chat_type || 'Тип неизвестен'} · сообщений: ${run.message_count ?? 'неизвестно'} · ${run.period_start || 'начало неизвестно'} — ${run.period_end || 'конец неизвестен'}`,'hint'),node('p',`${(run.participants || []).map(p=>p.name || p.id).join(', ')} · ${run.stale ? 'устаревшая версия' : run.latest ? 'последняя версия' : ''} · ${run.code_version || ''}`,'hint'));const label=node('label','Ключ друга для неоднозначной идентичности'),mapping=node('input');mapping.placeholder='account:friend';mapping.value=friendMappings[run.id]?.key || '';label.append(mapping);const confirmation=node('label','Подтверждаю ключ'),confirmed=node('input');confirmed.type='checkbox';confirmed.checked=!!friendMappings[run.id]?.confirmed;confirmation.prepend(confirmed);const update=()=>{if(mapping.value)friendMappings[run.id]={key:mapping.value,confirmed:confirmed.checked};else delete friendMappings[run.id];};mapping.addEventListener('change',update);confirmed.addEventListener('change',update);info.append(label,confirmation);row.append(check,info);const button=node('button','Открыть');button.addEventListener('click',async()=>{try{const response=await post('/api/open',{run_id:run.id});if(response.error)showError(response.error);else{resetForNewRun();await refresh();$('results').scrollIntoView();}}catch(e){showError('Не удалось открыть отчёт.');}});row.append(button);list.append(row);}}catch(e){showError('Не удалось получить историю.');}}
$('reload-history').addEventListener('click',history);
$('dictionary-select').addEventListener('click',async()=>{try{const data=await post('/api/dictionary');if(data.error)showError(data.error);else if(data.selected)$('dictionary-info').textContent='Локальный словарь выбран; снимок будет использован для следующего расчёта.';}catch(e){showError('Не удалось выбрать словарь.');}});
$('dictionary-clear').addEventListener('click',async()=>{try{const data=await post('/api/dictionary/clear');if(data.error)showError(data.error);else $('dictionary-info').textContent='Словарь не выбран: используются встроенные значения.';}catch(e){showError('Не удалось убрать словарь.');}});
let sliceGeneration=0;
async function pollSlice(generation){if(generation!==sliceGeneration)return;try{const result=await (await fetch('/api/slice')).json();if(generation!==sliceGeneration)return;if(result.phase==='calculating'){setTimeout(()=>pollSlice(generation),1000);return;}if(result.phase!=='completed'){$('slice-result').replaceChildren(node('p','Срез недоступен. Проверьте настройки.','error'));return;}activeSlice=result.metrics;$('slice-result').replaceChildren(node('p','Показан срез в карточках. Неподдерживаемые показатели обозначены как неприменимые.'));showMetrics(lastResult);}catch(error){showError('Не удалось получить срез.');}}
$('slice-start').addEventListener('click',async()=>{const generation=++sliceGeneration;$('slice-result').replaceChildren(node('p','Расчёт среза…'));try{const result=await post('/api/slice',{author_id:$('slice-author').value,month:$('slice-month').value,force:$('slice-force').checked});if(result.error){$('slice-result').replaceChildren(node('p',result.error,'error'));return;}pollSlice(generation);}catch(error){showError('Не удалось запустить срез.');}});
$('slice-reset').addEventListener('click',()=>{sliceGeneration++;activeSlice=null;$('slice-author').value='';$('slice-month').value='';$('slice-result').replaceChildren();if(lastResult)showMetrics(lastResult);});
$('export').addEventListener('click',async()=>{try{$('export').disabled=true;const data=await post('/api/export',{share:$('export-mode').value==='share'});if(data.error)showError(data.error);else if(!data.cancelled)$('export-info').textContent=`Сохранено в ${data.folder}: ${data.files.join(', ')}. Проверьте содержимое перед передачей.`;}catch(e){showError('Не удалось сохранить отчёт.');}finally{$('export').disabled=false;}});
$('retry').addEventListener('click',async()=>{const data=await post('/api/retry');if(data.error)showError(data.error);else refresh();});
$('cancel').addEventListener('click',async()=>{try{const data=await post('/api/cancel');if(data.error)showError(data.error);else refresh();}catch(e){showError('Не удалось отменить расчёт.');}});
for(const side of ['start','end']){$(`${side}-mode`).addEventListener('change',()=>{$(`period-${side}`).disabled=$(`${side}-mode`).value!=='custom';});}
$('chat').addEventListener('change',()=>{fillOwners();showDates();});$('start').addEventListener('click',async()=>{try{const data=await post('/api/start',{semantic:semanticEnabled.checked,semantic_assignments:semanticAssignments(),chat_id:$('chat').value,owner_id:$('owner').value,mode:$('mode').value, force:$('force').checked, timezone:$('timezone').value, period_start:$('period-start').value, period_end:$('period-end').value,start_mode:$('start-mode').value,end_mode:$('end-mode').value,coverage_start:$('coverage-start').value.trim(),coverage_end:$('coverage-end').value.trim(),coverage_complete:$('coverage-complete').checked});if(data.error)showError(data.error);else{resetForNewRun();refresh();}}catch(e){showError('Не удалось запустить расчёт.');}});for(const id of ['search','level','status'])$(id).addEventListener('input',()=>{if(lastResult)showMetrics(lastResult);});
refresh();
history();



function evidenceMessage(label, message){
  const box=node('div',undefined,'evidence-message');
  box.append(node('strong',label));
  if(!message){box.append(node('p','Нет соседнего сообщения.'));return box;}
  box.append(node('p',`${message.timestamp || message.date || 'Дата неизвестна'} · ${message.author_id ? actorLabel(message.author_id) : 'Неизвестный автор'} · ID ${message.message_id}`));
  box.append(node('p',message.text || '(нет письменного текста)'));
  if(message.media){const media=message.media;if(media.url && media.url.startsWith('/api/media/')){if(media.mime?.startsWith('audio/') || media.mime?.startsWith('video/')){const player=node(media.mime.startsWith('audio/')?'audio':'video');player.controls=true;player.src=media.url;box.append(player);}else if(media.mime?.startsWith('image/')){const link=node('a');link.href=media.url;link.target='_blank';link.rel='noopener';const preview=node('img');preview.src=media.url;preview.alt=mediaLabel(media.kind);link.append(preview);box.append(link);}else{const link=node('a','Открыть медиа');link.href=media.url;link.target='_blank';link.rel='noopener';box.append(link);}}else box.append(node('p',media.reason || 'Медиа недоступно.','hint'));}
  if(message.spoken_text!==null)box.append(node('p',`ASR: ${message.spoken_text}`));
  if(message.reply_to_message_id!==null && message.reply_to_message_id!==undefined)box.append(node('p',`Ответ на сообщение: ${message.reply_to_message_id}`));
  if(message.reactions && message.reactions.length)box.append(node('p',`Реакции (снимок): ${message.reactions.map(item=>`${item.emoji || 'неизвестно'}: ${item.count ?? 'неизвестно'}`).join(', ')}`));
  for(const reaction of message.reactions || []) for(const event of reaction.recent_events || []) box.append(node('p',`Известное событие реакции ${reaction.emoji || 'неизвестно'}: автор ${actorLabel(event.actor_id)}, дата ${event.occurred_at ?? 'неизвестна'}.`));
  return box;
}
async function showEvidence(area, metric, offset){
  area.replaceChildren(node('p','Загрузка из локальной базы…'));
  try {
    const result=await post('/api/evidence',{metric_id:metric,offset});
    if(result.error){area.replaceChildren(node('p',result.error,'error'));return;}
    area.replaceChildren(node('p',`Ссылка ${result.offset+1} из ${result.total}. Контекст из локальной базы.`));
    area.append(evidenceMessage('Предыдущее',result.previous),evidenceMessage('Сообщение',result.message),evidenceMessage('Следующее',result.following));
    const controls=node('div',undefined,'evidence-controls');
    const previous=node('button','Предыдущее доказательство');previous.disabled=result.offset===0;previous.addEventListener('click',()=>showEvidence(area,metric,result.offset-1));
    const next=node('button','Следующее доказательство');next.disabled=result.offset+1>=result.total;next.addEventListener('click',()=>showEvidence(area,metric,result.offset+1));
    controls.append(previous,next);area.append(controls);
  }catch(error){area.replaceChildren(node('p','Не удалось получить сообщение.','error'));}
}


$('history-prev').addEventListener('click',()=>{historyOffset=Math.max(0,historyOffset-25);history();});
$('history-next').addEventListener('click',()=>{historyOffset+=25;history();});
for(const id of ['history-query','history-sort','history-status','history-from','history-to'])$(id).addEventListener('change',()=>{historyOffset=0;history();});
function renderComparison(snapshot){
  const box=$('comparison-result'); box.replaceChildren();
  if(!snapshot){box.append(node('p','Снимок недоступен.'));return;}
  box.append(node('p',`Статус: ${snapshot.status}; участников: ${snapshot.cohort_size}; дата: ${snapshot.created_at}`));
  for(const exclusion of snapshot.exclusions||[])box.append(node('p',`${exclusion.run_id}: ${exclusion.reason}`));
  function openCell(runId){const cell=node('td');if(runId){const button=node('button','Открыть расчёт');button.addEventListener('click',async()=>{try{const result=await post('/api/open',{run_id:runId});if(result.error){showError(result.error);return;}resetForNewRun();await refresh();$('results').scrollIntoView();}catch{showError('Не удалось открыть расчёт.');}});cell.append(button);}return cell;}
  function evidenceButton(cell,id,rowIndex,candidateIndex,runId,refs){if(!refs || (Array.isArray(refs) && !refs.length))return;const button=node('button','\u041f\u043e\u043a\u0430\u0437\u0430\u0442\u044c \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435'),area=node('div');button.addEventListener('click',async()=>{try{const result=await post('/api/comparison/evidence',{id:snapshot.id,metric_id:id,row:rowIndex,candidate:candidateIndex,run_id:runId,offset:0});area.replaceChildren(result.error?node('p',result.error,'error'):evidenceMessage('\u0421\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435',result.message));}catch{area.replaceChildren(node('p','\u041e\u0448\u0438\u0431\u043a\u0430','error'));}});cell.append(button,area);}
  function table(headers){const t=node('table'),h=node('tr');for(const text of headers)h.append(node('th',text));t.append(h);return t;}
  function cells(tr,values){for(const value of values)tr.append(node('td',value == null ? '—' : String(value)));}
  for(const [id,metric] of Object.entries(snapshot.metrics||{})){
    const d=node('details'),summary=node('summary',`${id}: ${id==='j8'?(metricStatusLabels[metric.status]||metric.status):metric.status}`);d.append(summary);if(metric.reason)d.append(node('p',id==='j8'&&metric.reason==='model_extraction_candidates_not_proof_of_absence'?'Темы предложены моделью. Их отсутствие в других чатах не доказано.':metric.reason));
    const distribution=['e15','f4','j9'].includes(id),records=id==='j10',topics=id==='j8';
    const t=table(topics?['Расчёт','Тема','Сообщений','Статус','Причина','Действие']:distribution?['Расчёт','Признак','Количество','Всего','На 1000','Количество у остальных','Всего у остальных','У остальных на 1000','Отношение','Статус','Причина','Действие']:records?['Расчёт','Показатель','Значение','Единицы','Место','Основание','Статус','Причина','Действие']:['Расчёт','Значение','Единицы','Место (равные значения — равное место)','Перцентиль','Основание','На 1000 сообщений','Основание частоты','Статус','Причина','Действие']);
    if(topics)t.className='semantic-comparison-table';
    for(const [rowIndex,row] of (metric.rows||[]).entries()){
      if(distribution || records || topics){
        const candidates=row.candidates||[];
        if(!candidates.length){const tr=node('tr');cells(tr,topics?[row.run_id,null,null,row.status,row.reason]:distribution?[row.run_id,null,null,null,null,null,null,null,null,row.status,row.reason]:[row.run_id,null,null,null,null,null,row.status,row.reason]);tr.append(openCell(row.run_id));t.append(tr);}
        for(const [candidateIndex,c] of candidates.entries()){const tr=node('tr');const labels={work:'Работа',education:'Учёба',travel:'Путешествия',meetings:'Встречи',entertainment:'Развлечения',food:'Еда',health:'Здоровье',family:'Семья',technology:'Технологии',daily_life:'Повседневность',other:'Другое'};cells(tr,topics?[row.run_id?.slice(0,8),labels[c.topic]||c.topic,c.message_count,metricStatusLabels[row.status]||row.status,row.reason]:distribution?[row.run_id,c.term,c.count,c.denominator,c.per_1000,c.other_count,c.other_denominator,c.other_per_1000,c.ratio,row.status,row.reason]:[row.run_id,c.metric_id,c.value,c.units,c.rank,c.denominator,c.status,c.reason]);const cell=openCell(row.run_id);evidenceButton(cell,id,rowIndex,candidateIndex,row.run_id,c.evidence);tr.append(cell);t.append(tr);}
      }else{const tr=node('tr');cells(tr,[row.run_id,row.value,row.units,row.rank,row.percentile,row.denominator,row.per_1000_messages,row.rate_denominator,row.status,row.reason]);const cell=openCell(row.run_id);evidenceButton(cell,id,rowIndex,null,row.run_id,row.evidence);tr.append(cell);t.append(tr);}
    }
    if(topics){const scroll=node('div',undefined,'semantic-table-scroll');scroll.tabIndex=0;scroll.setAttribute('aria-label','Таблица сравнения тем');scroll.append(t);d.append(scroll);}else d.append(t);box.append(d);
  }
  for(const format of ['json','html']){const button=node('button',`Скачать ${format.toUpperCase()}`);button.addEventListener('click',async()=>{const result=await post('/api/comparison/export',{id:snapshot.id});if(result.error){showError(result.error);return;}const blob=new Blob([format==='json'?JSON.stringify(result.snapshot,null,2):result.html],{type:format==='json'?'application/json':'text/html'}),url=URL.createObjectURL(blob),a=node('a');a.href=url;a.download=`comparison-${snapshot.id}.${format}`;a.click();URL.revokeObjectURL(url);});box.append(button);}
}
$('compare-start').addEventListener('click',async()=>{const result=await post('/api/comparison',{run_ids:[...comparisonSelection],friend_mappings:Object.fromEntries(Object.entries(friendMappings).filter(([id])=>comparisonSelection.has(id))),rules:{min_responses:Number($('compare-min-responses').value)}});if(result.error)showError(result.error);else renderComparison(result.snapshot);});
$('compare-history').addEventListener('click',async()=>{const data=await (await fetch('/api/comparisons')).json(),box=$('comparison-result');box.replaceChildren();for(const item of data.comparisons||[]){const button=node('button',`${item.created_at} ? ${item.id.slice(0,8)}`);button.addEventListener('click',async()=>{const result=await post('/api/comparison/open',{id:item.id});renderComparison(result.snapshot);});box.append(button);}});

// These controls use the same persistent queue as the rest of the panel.
  const semanticBox=node('section');
semanticBox.append(node('h3','Смысловой анализ'));
const semanticEnabled=node('input');semanticEnabled.type='checkbox';semanticEnabled.id='semantic-enabled';semanticEnabled.checked=true;
const semanticEnabledLabel=node('label','Включить в новый расчёт, если модель готова');semanticEnabledLabel.append(semanticEnabled);semanticBox.append(semanticEnabledLabel);
const semanticStatus=node('p');semanticBox.append(semanticStatus);
const semanticSelects={},semanticBenchHints={};let semanticReadiness={};
for(const [stage,title] of [['themes','Темы и цитаты'],['events','События и планы']]){
  const label=node('label',title),select=node('select'),hint=node('p',undefined,'hint');select.id=`semantic-model-${stage}`;semanticSelects[stage]=select;semanticBenchHints[stage]=hint;select.addEventListener('change',()=>renderBenchmark(stage));label.append(select);semanticBox.append(label,hint);
}
function renderBenchmark(stage){const ready=semanticReadiness,id=semanticSelects[stage].value||ready.overrides?.[stage]||ready.default,profile=ready.models?.[id],bench=ready.benchmarks?.[id];const fmt=n=>Number.isFinite(n)?Math.round(n).toLocaleString('ru-RU'):'нет данных';semanticBenchHints[stage].textContent=!profile?'Профиль недоступен.':!bench?`Профиль ${id}: измерений для этого файла нет.`:`Профиль ${id}: медиана prefill ${fmt(bench.prefill)} ток/с, decode ${fmt(bench.decode)} ток/с; прирост GPU по выборочным замерам ${fmt(bench.gpu_delta_mib)} МиБ. Синтетический набор ${bench.suite}; контекст ${bench.context}, максимум ${bench.max_tokens} токенов, runtime ${bench.runtime_version}, GPU layers ${bench.gpu_layers}. Для текущих настроек скорость может отличаться.`;}
const semanticStages={};
for(const [stage,title] of [['themes','Пересчитать темы и цитаты'],['events','Пересчитать события и планы']]){
  const label=node('label',title),input=node('input');input.type='checkbox';input.id=`semantic-stage-${stage}`;input.checked=true;semanticStages[stage]=input;label.append(input);semanticBox.append(label);
}
const semanticForce=node('input');semanticForce.type='checkbox';const semanticForceLabel=node('label','Принудительно пересчитать выбранные этапы');semanticForceLabel.append(semanticForce);semanticBox.append(semanticForceLabel);
const semanticStart=node('button','Запустить для открытого результата');semanticStart.type='button';semanticBox.append(semanticStart);
const semanticHistory=node('div');semanticBox.append(semanticHistory);$('progress').append(semanticBox);
function semanticAssignments(){return Object.fromEntries(Object.entries(semanticSelects).filter(([,s])=>s.value).map(([k,s])=>[k,s.value]));}
semanticStart.addEventListener('click',async()=>{
  try{const result=await post('/api/semantic/start',{stages:Object.keys(semanticStages).filter(s=>semanticStages[s].checked),assignments:semanticAssignments(),force:semanticForce.checked});if(result.error)showError(result.error);else refresh();}catch{showError('Не удалось запустить смысловой анализ.');}
});
function renderSemantic(state){
  const ready=state.readiness||{},reasons={worker_offline:'worker не запущен',profile_unavailable:'профиль модели недоступен',storage_unavailable:'очередь или миграция недоступна'};
  semanticReadiness=ready;
  semanticStatus.textContent=(ready.ready?'Модели готовы.':`Смысловой анализ недоступен: ${reasons[ready.reason]||'проверьте настройки'}.`)+(state.notice?` ${state.notice}`:'');
  for(const [stage,select] of Object.entries(semanticSelects)){
    const previous=select.value, ids=Object.keys(ready.models||{}), signature=JSON.stringify(ids);
    if(select.dataset.models!==signature){select.replaceChildren();const def=node('option','По умолчанию');def.value='';select.append(def);for(const id of ids){const o=node('option',id);o.value=id;select.append(o);}select.value=previous;select.dataset.models=signature;}
    const defaultModel=ready.overrides?.[stage]||ready.default||'не задана';
    select.options[0].textContent=`По умолчанию: ${defaultModel}`;
    select.title=`По умолчанию: ${defaultModel}`;
    renderBenchmark(stage);
  }
  semanticHistory.replaceChildren();
  for(const revision of state.history||[]){
    const row=node('div',undefined,'semantic-history-row'),names={queued:'в очереди',running:'в работе',pausing:'пауза после текущего блока',paused:'пауза',failed:'ошибка',cancelled:'отменено',completed:'завершено'}, stageNames={themes:'темы и цитаты',events:'события и планы'};
    const activeStatus=['running','pausing'].includes(revision.status),eta=activeStatus&&Number.isFinite(revision.eta_seconds)?` · примерно ${Math.round(revision.eta_seconds)} с осталось`:'';
    const date=new Date(revision.created_at),when=Number.isNaN(date.getTime())?'дата неизвестна':date.toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'});
    const ended=new Date(revision.updated_at),terminal=['completed','failed','cancelled'].includes(revision.status),elapsed=terminal&&Number.isFinite(ended.getTime())&&Number.isFinite(date.getTime())?Math.max(0,(ended-date)/1000):revision.elapsed_seconds||0;
    const active=[revision.stage?stageNames[revision.stage]||revision.stage:null,revision.model].filter(Boolean).join(' · ');
    row.append(node('strong',`${when} · ${names[revision.status]||revision.status}${revision.id===state.selected?' · открыта':''}`));
    row.append(node('p',`${active?active+' · ':''}блоков ${revision.done}/${revision.total} · токены ${revision.input_tokens}/${revision.output_tokens} · прошло ${Math.round(elapsed)} с${eta}`));
    row.append(node('p',`Назначения: ${Object.entries(revision.snapshot?.assignments||{}).map(([k,v])=>`${stageNames[k]||k}: ${v}`).join(', ')}`,'hint'));
    row.append(node('p',`Методики: ${Object.entries(revision.snapshot?.versions||{}).map(([k,v])=>`${stageNames[k]||k}: ${v}`).join(', ')}`,'hint'));
    const actions=[['open','Открыть'],...(['queued','running'].includes(revision.status)?[['pause','Пауза']]:[]),...(revision.status==='paused'?[['resume','Продолжить']]:[]),...(revision.status==='failed'?[['retry','Повторить ошибки']]:[]),...(['queued','running','pausing','paused','failed'].includes(revision.status)?[['cancel','Отменить']]:[])],buttons=node('div',undefined,'semantic-actions');
    for(const [action,title] of actions){const button=node('button',title);button.addEventListener('click',async()=>{try{const result=await post('/api/semantic/control',{revision_id:revision.id,action});if(result.error)showError(result.error);else refresh();}catch{showError('Не удалось изменить состояние.');}});buttons.append(button);}row.append(buttons);
    semanticHistory.append(row);
  }
}
function renderSemanticItems(body,metric){
  const details=metric.details;if(!details||!Array.isArray(details.items))return;
  body.append(node('p','Модельные кандидаты требуют проверки по источникам. Охват архива и расшифровок может быть неполным.','hint'));
  const origin=metric.semantic_provenance;if(origin)body.append(node('p',`Модель: ${origin.model||'неизвестна'} · версия модели: ${origin.profile?.revision||'неизвестна'} · ревизия: ${origin.revision_id} · этап: ${{themes:'темы и цитаты',events:'события и планы'}[origin.stage]||origin.stage}`,'hint'));
  body.append(node('p',`Методика: ${metric.method_version||'неизвестна'} · блоки: ${details.processed_units??0}/${details.total_units??0} · покрытие: ${metric.coverage==null?'неизвестно':Math.round(metric.coverage*100)+'%'}`,'hint'));
  const list=node('ul');for(const item of details.items){const line=node('li');const parts=[item.label,item.quote,item.date,item.event_date,item.month,item.status,item.topic,item.message_count!=null?`сообщений: ${item.message_count}`:null,item.explanation].filter(Boolean);line.textContent=parts.join(' · ');list.append(line);}if(details.items.length)body.append(list);
}
