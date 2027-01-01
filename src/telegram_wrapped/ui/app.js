'use strict';
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="session-token"]').content;
let current = null, containerMode = null;
const phases = {idle:'Ожидание источника', opened:'Сохранённый результат открыт', importing:'Импорт и нормализация…', calculating:'Расчёт показателей…', cancelling:'Ожидаем остановку текущей операции…', cancelled:'Расчёт отменён', saving:'Сохранение отчёта…', completed:'Расчёт завершён', failed:'Расчёт остановлен из-за ошибки'};
function node(tag, text, cls) { const el=document.createElement(tag); if(text!==undefined) el.textContent=text; if(cls) el.className=cls; return el; }
async function postResponse(path, data) {
  const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Session-Token':token},body:JSON.stringify(data)});
  if(!response.ok)throw Error('Ошибка соединения');
  return response;
}
async function post(path, data={}) { return (await postResponse(path,data)).json(); }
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
let lastResult=null, draftGeneration=0, draftScope=null, favorites=new Set(), draftBusy=false;
let refreshGeneration=0, refreshTimer=null, refreshFlight=null, renderedResult=null;
let calendarRun=null, calendarGeneration=0, activeCalendar=null;
let semanticMonth='';
const semanticCategory='События и смысловой анализ';

function openMetric(id) {
  let card=$(`metric-${id}`);
  if(!card && lastResult){
    for(const filter of ['search','level','status','metric-category']) $(filter).value='';
    $('favorites-only').checked=false;
    showMetrics(lastResult);
    card=$(`metric-${id}`);
  }
  if(card){
    card.open=true;
    card.firstElementChild.focus();
    card.scrollIntoView({block:'start'});
  }
}

function showMetrics(result){
  const catalog=result.catalog||{}, metrics=result.metrics||{}, list=$('metric-list');
  const search=$('search').value.trim().toLocaleLowerCase(), level=$('level').value, status=$('status').value;
  const categoryFilter=$('metric-category'), selectedCategory=categoryFilter.value;
  const categories=[...new Set(Object.keys(metrics).map(id=>catalog[id]?.category||'Другое'))].sort((a,b)=>a.localeCompare(b,'ru'));
  const allGroups=node('option','Все группы');
  allGroups.value='';
  categoryFilter.replaceChildren(allGroups);
  for(const label of categories) categoryFilter.append(node('option',label));
  categoryFilter.value=categories.includes(selectedCategory)?selectedCategory:'';
  const opened=new Set([...list.querySelectorAll('details.metric[open]')].map(card=>card.id));
  list.replaceChildren();
  let category='', shown=0;
  const definitions=Object.entries(metrics).map(([id,original])=>{
    const base=catalog[id]||{};
    return {id,original,base,name:original.name||base.name||id,category:base.category||'Другое'};
  });
  definitions.sort((a,b)=>a.category.localeCompare(b.category,'ru')||a.id.localeCompare(b.id,undefined,{numeric:true}));
  for(const {id,original,base,name,category:group} of definitions){
    const metric=activeSlice?.[id] || (activeSlice?{...original,value:null,status:original.status==='deferred'?'deferred':'not_applicable',evidence_count:0}:original);
    const comparison=!activeSlice && metric.comparison;
    const calendarCandidates=!activeSlice && metric.calendar_candidates;
    if(search&&!`${id} ${name}`.toLocaleLowerCase().includes(search)) continue;
    if(level&&String(base.level)!==level) continue;
    if(status&&metric.status!==status) continue;
    if(categoryFilter.value&&group!==categoryFilter.value) continue;
    const saved=favorites.has(id);
    if($('favorites-only').checked&&!saved) continue;
    if(category!==group){
      category=group;
      list.append(node('h3',category,'category'));
      if(category===semanticCategory && !activeSlice && activeCalendar){
        list.append(semanticMonthFilter());
      }
    }
    const usesSemanticPeriod=calendarCandidates && group===semanticCategory;
    let periodCandidates=usesSemanticPeriod ? metricCalendarGroups(id,metric,semanticMonth) : null;
    const details=node('details',undefined,'metric'), summary=node('summary');
    details.id=`metric-${id}`;
    details.open=opened.has(details.id);
    summary.append(node('span',id,'metric-id'),node('span',name,'metric-name'),node('span',metricStatusLabels[metric.status]||metric.status,'badge'));
    const periodCount=node('span',undefined,'semantic-period-count');
    const updatePeriodCount=()=>{
      if(!periodCandidates)return;
      const [reviewed,proposals]=periodCandidates.map(({items})=>items.length);
      periodCount.textContent=`Подборка: ${reviewed} · DeepSeek: ${proposals}`;
    };
    if(periodCandidates){
      summary.append(periodCount);
      updatePeriodCount();
    }
    const marker=node('span','★','favorite-marker');
    marker.hidden=!saved;
    marker.setAttribute('aria-label','В избранном');
    summary.append(marker);
    details.append(summary);
    const body=node('div',undefined,'metric-detail');
    const fromSavedAnalysis=original.calendar_candidates || original.calendar_reason || original.comparison;
    const definition=fromSavedAnalysis ? original.definition : metric.semantic_provenance ? metric.semantic_description :
      (Object.hasOwn(original,'definition')&&original.definition!==base.definition ? original.definition : metricDefinition(id,base.definition));
    const mediaRanked = !activeSlice && ['e10','e13'].includes(id) && !!metric.details?.preview_keys?.length;
    body.append(node('p',definition||'Определение недоступно.'));
    if(comparison || calendarCandidates){
      const panel=node('div');
      body.append(panel);
      const populate=()=>{
        if(!details.open || panel.childElementCount)return;
        if(comparison)renderRunComparison(panel,id,metric,result.run_id);
        else renderMetricCalendar(panel,id,metric,result.run_id,periodCandidates);
      };
      details.addEventListener('toggle',populate);
      if(usesSemanticPeriod){
        details.dataset.semanticPeriod='';
        details.addEventListener('semantic-period-change',()=>{
          periodCandidates=metricCalendarGroups(id,metric,semanticMonth);
          updatePeriodCount();
          panel.replaceChildren();
          populate();
        });
      }
      populate();
    }else{
      body.append(renderMetricValue(id,metric,{actorLabel,actorIds:participants.map(person=>person.id),mediaRanked}));
      if(!metric.semantic_provenance)body.append(renderMetricContext(metric,id));
      if(!activeSlice && metric.calendar_reason)body.append(node('p',metric.calendar_reason,'hint'));
      if(!activeSlice && Number(base.level)===4 && result.run_id){
        const history=node('a','Выбрать чаты для сравнения');
        history.href='#history';
        body.append(history);
      }
      if(!activeSlice)renderSemanticItems(body,metric);
    }
    if(!activeSlice){
      const senderMedia = ['e10','e13'].includes(id) ? metric.value?.by_actor : null;
      appendMetricMedia(body,id,details,{ranked:mediaRanked,autoOpen:!senderMedia});
      if(senderMedia){
        const ids = [...new Set([...participants.map(person=>String(person.id)),...Object.keys(senderMedia)])];
        for(const idOfSender of ids){
          const row = Object.hasOwn(senderMedia,idOfSender) ? senderMedia[idOfSender] : null;
          const title = actorLabel(idOfSender);
          if(row?.total){
            appendMetricMedia(body,id,details,{
              ranked:!!row.top.length, actorId:idOfSender, autoOpen:true,
              title:`${title} · ${row.top.length?'Топ 10':id==='e13'?'Топ GIF недоступен · превью':'Топ стикеров недоступен · превью'}`,
            });
          }
        }
      }
      if(!calendarCandidates && !comparison && metric.evidence_count>0){
        const area=node('div'),button=node('button','Показать сообщения');
        button.addEventListener('click',()=>showEvidence(area,id,0));
        body.append(button,area);
      }
      const add=node('button','+ Wrapped');
      const eligible=['computed','partial'].includes(metric.status);
      add.disabled=!eligible;
      add.title='Добавить в черновик Wrapped';
      add.addEventListener('click',()=>updateDraft('add',id));
      body.append(add);
      if(!metric.semantic_provenance && Number(base.level)<3){
        const favorite=node('button','Избранное','favorite-button');
        favorite.dataset.metric=id;
        favorite.dataset.eligible=String(eligible);
        favorite.addEventListener('click',()=>updateDraft('favorite',id,{selected:!favorites.has(id)}));
        body.append(favorite);
      }
    }else{
      body.append(node('p','Подтверждения и черновик доступны для исходного расчёта чата.','hint'));
    }
    details.append(body);
    list.append(details);
    shown++;
  }
  $('count').textContent=`${shown} из ${Object.keys(metrics).length}`;
  if(!shown)list.append(node('p',$('favorites-only').checked?'Нет избранных показателей по выбранным фильтрам.':'Нет показателей по выбранным фильтрам.','empty'));
  syncFavorites();
}

function resetForNewRun(){
  refreshGeneration++;
  semanticMonth='';
  $('export-run-status').textContent='';
  $('result-chat-title').hidden=true;
  updateCalendar(null);
  clearTimeout(refreshTimer);
  refreshTimer=null;
  refreshFlight=null;
  renderedResult=null;
  activeSlice=null;
  sliceGeneration++;
  draftGeneration++;
  draftScope=null;
  draftBusy=false;
  favorites.clear();
  $('favorites-only').checked=false;
  $('metric-list').replaceChildren(node('p','После расчёта здесь появятся показатели.','empty'));
  $('count').textContent='Нет результатов';
  $('draft-status').textContent='';
  $('favorites-status').textContent='';
  $('draft-list').replaceChildren();
  $('slice-result').replaceChildren();
  for(const id of ['draft','slices','asr-quality','filters','charts','export-controls','coverage-note','nav-overview','nav-draft']) $(id).hidden=true;
  lastResult=null;
}

function syncFavorites(){
  $('favorites-count').textContent=favorites.size;
  for(const button of $('metric-list').querySelectorAll('.favorite-button')){
    const saved=favorites.has(button.dataset.metric);
    button.disabled=!draftScope||draftBusy||(!saved&&button.dataset.eligible!=='true');
    button.setAttribute('aria-pressed',String(saved));
    button.closest('.metric').querySelector('.favorite-marker').hidden=!saved;
  }
}

async function updateDraft(action, metric_id, extra={}){
  const generation=draftGeneration;
  if(action!=='get' && (!draftScope||draftBusy)) return;
  const feedback=$(action==='favorite'?'favorites-status':'draft-status');
  draftBusy=true;
  syncFavorites();
  try{
    const data=await post('/api/draft',{action,metric_id,...extra,...(action==='get'?{}:{scope:draftScope})});
    if(generation!==draftGeneration) return;
    if(data.error){feedback.textContent=data.error;return;}
    feedback.textContent=action==='note'?'Заметка сохранена.':'';
    draftScope=data.scope;
    favorites=new Set(data.favorites||[]);
    if(action!=='favorite') renderDraft(data.items);
    if($('favorites-only').checked && lastResult){
      const buttonStillVisible=favorites.has(metric_id);
      if(!buttonStillVisible && action==='favorite') $('favorites-only').focus();
      showMetrics(lastResult);
    }
  }catch{
    if(generation===draftGeneration) feedback.textContent='Не удалось сохранить отбор.';
  }finally{
    if(generation===draftGeneration){
      draftBusy=false;
      syncFavorites();
    }
  }
}

function renderDraft(items){
  const list=$('draft-list');list.replaceChildren();
  if(!items.length){list.append(node('p','Добавьте показатель в черновик кнопкой «+ Wrapped».','empty'));return;}
  for(const [index,item] of items.entries()){
    const row=node('div',undefined,'draft-item');
    const title=node('button',`${index+1}. ${lastResult?.metrics?.[item.metric_id]?.name || lastResult?.catalog?.[item.metric_id]?.name || item.metric_id} · ${item.metric_id}`,'draft-heading');
    title.addEventListener('click',()=>openMetric(item.metric_id));
    row.append(title);
    const note=node('textarea');note.value=item.note;note.maxLength=4000;note.placeholder='Описание или заметка для будущей карточки';note.setAttribute('aria-label',`Заметка для ${item.metric_id}`);row.append(note);
    const save=node('button','Сохранить заметку');save.addEventListener('click',()=>updateDraft('note',item.metric_id,{note:note.value}));
    const up=node('button','Выше');up.disabled=index===0;up.addEventListener('click',()=>updateDraft('move',item.metric_id,{direction:'up'}));
    const down=node('button','Ниже');down.disabled=index===items.length-1;down.addEventListener('click',()=>updateDraft('move',item.metric_id,{direction:'down'}));
    const remove=node('button','Убрать');remove.addEventListener('click',()=>updateDraft('remove',item.metric_id));row.append(save,up,down,remove);list.append(row);
  }
}
function showCharts(result){
  const metrics=result.metrics||{},content=$('charts-content');content.replaceChildren();$('charts').hidden=false;
  const {renderMetricPlot,renderMetricComposition}=window.metricPresentation;
  const format=new Intl.NumberFormat('ru-RU');
  const count=value=>Number.isFinite(value)?format.format(value):null;
  const metricValue=id=>['computed','partial'].includes(metrics[id]?.status)?metrics[id].value:null;
  const busiest=metricValue('b2');
  const firstPeak=busiest?.dates?.[0];
  const emoji=metricValue('e6')?.top?.[0];
  const highlights=node('div',undefined,'activity-highlights');
  const options=[
    ['a1','Сообщений',count(metricValue('a1'))],
    ['a10','Дней с сообщениями',count(metricValue('a10'))],
    ['b2','Сообщений в самый активный день',count(busiest?.count),firstPeak && busiest.dates.length===1 ? firstPeak : null],
    ['e6','Самый частый эмодзи',emoji?.emoji,Number.isFinite(emoji?.count)?`Упоминаний: ${count(emoji.count)}`:null],
  ];
  for(const [id,title,value,extra] of options){
    if(value==null)continue;
    const tile=node('button',undefined,'activity-highlight');
    tile.type='button';
    tile.append(node('span',title),node('strong',value));
    if(extra)tile.append(node('small',extra));
    tile.addEventListener('click',()=>openMetric(id));
    highlights.append(tile);
  }
  if(highlights.children.length)content.append(highlights);
  const panels=node('div',undefined,'activity-charts');
  const plots=[
    ['b13','Сообщения по месяцам',renderMetricPlot('by_month',metricValue('b13')?.by_month),'Показаны наблюдаемые месяцы.'],
    ['a2','Доля сообщений участников',renderMetricComposition(metricValue('a2')?.counts ?? metrics.a1?.details?.by_actor,actorLabel)],
  ];
  for(const [id,title,plot,note] of plots){
    if(!plot)continue;
    const section=node('section',undefined,'activity-chart');
    const link=node('button','Точные значения');
    link.addEventListener('click',()=>openMetric(id));
    section.append(node('h3',title),plot);
    if(note)section.append(node('p',note,'hint'));
    section.append(link);
    panels.append(section);
  }
  if(panels.children.length)content.append(panels);
  const calendar=node('details',undefined,'activity-calendar');
  calendar.append(node('summary','Календарь активности по дням'));
  const dates=metricValue('b12')?.calendar;
  if(dates && Object.keys(dates).length){
    calendar.addEventListener('toggle',()=>{
      if(!calendar.open || calendar.children.length>1)return;
      const plot=renderMetricPlot('calendar',dates);
      if(plot)calendar.append(plot);
      else calendar.append(node('p','Точные значения календаря доступны в показателе.','hint'));
      const link=node('button','Точные значения');
      link.addEventListener('click',()=>openMetric('b12'));
      calendar.append(link);
    });
    content.append(calendar);
  }
  if(!content.children.length)content.append(node('p','Данные об активности недоступны.','empty'));
}
function showAsrQuality(coverage){
  const section=$('asr-quality'),area=$('asr-quality-content');section.hidden=false;area.replaceChildren();
  if(!coverage){area.append(node('p','Для этого сохранённого результата покрытие ASR не рассчитано.'));return;}
  area.append(node('p',`Статус: ${metricStatusLabels[coverage.status] || 'неизвестен'}. Охват относится только к наблюдаемым записям. Отправитель записи не обязательно говорящий.`));
  const labels={eligible:'Записей',completed:'Успешно',failed:'Ошибка',missing:'Отсутствует',invalid_completed:'Пустой результат',other_status:'Другой статус',known_duration_seconds:'Известная длительность, с',known_duration_count:'С известной длительностью',unknown_duration_count:'С неизвестной длительностью',completed_known_duration_seconds:'Длительность успешных, с',completed_unknown_duration_count:'Успешных с неизвестной длительностью'};
  const format=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:1});
  function table(title,heading,rows){
    if(!rows.length)return;
    const cells=rows.map(([name,values])=>[
      {value:name,text:name,type:'text'},
      ...Object.keys(labels).map(key=>({value:values?.[key],text:values?.[key]==null?'—':format.format(values[key]),type:'number'})),
    ]);
    const table=window.metricPresentation.sortableTable([heading,...Object.values(labels)],cells);
    const hint=node('p','Прокрутите таблицу вправо, чтобы увидеть длительности.','hint asr-scroll-hint');
    const group=node('section',undefined,'asr-table-group');
    table.tabIndex=0;
    table.setAttribute('aria-label',`Таблица ASR: ${title}`);
    hint.hidden=true;
    group.append(node('h3',title),table,hint);
    area.append(group);
    const update=()=>{hint.hidden=table.scrollWidth<=table.clientWidth;};
    requestAnimationFrame(update);
    if(window.ResizeObserver){
      const observer=new ResizeObserver(()=>{
        if(!table.isConnected){observer.disconnect();return;}
        update();
      });
      observer.observe(table);
    }
  }
  table('Всего','Записи',[['Все записи',coverage.total]]);
  table('По типу','Тип записи',Object.entries(coverage.by_type||{}).map(([key,value])=>[mediaLabel(key),value]));
  const senders=Object.entries(coverage.by_sender||{}).map(([key,value])=>[actorLabel(key),value]);
  if(coverage.unknown_sender?.eligible)senders.push(['Неизвестный автор',coverage.unknown_sender]);
  table('По отправителю','Отправитель',senders);
}
async function refresh(){const generation=refreshGeneration;if(refreshFlight?.generation===generation)return refreshFlight.promise;clearTimeout(refreshTimer);refreshTimer=null;const promise=refreshState(generation);refreshFlight={generation,promise};try{return await promise;}finally{if(refreshFlight?.promise===promise)refreshFlight=null;}}
async function refreshState(generation){try{const state=await (await fetch('/api/state')).json();if(generation!==refreshGeneration)return;containerMode=!!state.container_mode;renderSemantic(state.semantic||{});updateCalendar(state.result?.run_id || null);if(containerMode){$('dictionary-select').hidden=true;}$('phase').className='';$('phase').textContent=(phases[state.job.phase]||state.job.phase)+(state.job.records!==undefined ? ` Записей: ${state.job.records}.`:'')+(state.job.error ? ` ${state.job.error}`:'')+(state.job.saved ? ` Сводки сохранены в output: ${state.job.saved.join(', ')}.`:'');if(Number.isFinite(state.job.elapsed_seconds))$('phase').textContent+=` \u041f\u0440\u043e\u0448\u043b\u043e: ${state.job.elapsed_seconds} \u0441.`;$('retry').hidden=!containerMode || !['failed','cancelled'].includes(state.job.phase);$('cancel').hidden=!['queued','running','importing','analyzing','calculating','cancelling'].includes(state.job.phase);$('cancel').disabled=state.job.phase==='cancelling';const fingerprint=state.result?JSON.stringify(state.result):null;if(state.result && fingerprint!==renderedResult){renderedResult=fingerprint;$('slices').hidden=false;if($('draft').hidden){$('draft').hidden=false;updateDraft('get');}lastResult=state.result;$('result-chat-title').textContent=lastResult.title || '';$('result-chat-title').hidden=!lastResult.title;$('nav-overview').hidden=false;$('nav-draft').hidden=false;if(Array.isArray(lastResult.participants)){participants=lastResult.participants;renderAliases();fillSliceAuthors();}$('coverage-note').hidden=lastResult.metrics?.a1?.coverage?.period_coverage_complete===true;$('filters').hidden=false;$('export-controls').hidden=false;$('full-run-export').hidden=!lastResult.run_id;showMetrics(lastResult);showCharts(lastResult);showAsrQuality(lastResult.asr_coverage);}refreshTimer=setTimeout(()=>{if(generation===refreshGeneration)refresh();},3000);}catch(e){if(generation===refreshGeneration)showError('Не удалось связаться с локальным сервером.');}}
$('select').addEventListener('click', event => selectArchive(event.currentTarget));
let historyOffset=0, historyGeneration=0;
let comparisonAvailable=null, comparisonBusy=false;
let historyExportBusy=false;
const comparisonSelection=new Map(), friendMappings=new Map();

function updateComparisonControls(){
  const selected=comparisonSelection.size;
  $('compare-start').disabled=!comparisonAvailable || comparisonBusy || selected<2 || selected>100;
  $('compare-history').disabled=!comparisonAvailable || comparisonBusy;
  $('comparison-observed').disabled=!comparisonAvailable || comparisonBusy;
  $('comparison-selection').textContent=comparisonAvailable
    ? `Выбрано расчётов: ${selected}. Для сравнения нужны от 2 до 100 личных чатов с сопоставимыми настройками.`
    : comparisonAvailable===false ? 'Сравнение расчётов доступно при запуске панели с PostgreSQL.' : 'Проверяем доступность сравнения…';
  $('export-history-json').disabled=!comparisonAvailable || historyExportBusy;
  $('history-export-scope').textContent=(selected
    ? `Расчётов в выгрузке: ${selected}.`
    : 'Выгружаются все завершённые расчёты истории.')+' Файл включает связанные сравнения, приватные результаты и цитаты.';
}

async function downloadFullJson(path,runIds,filename){
  const response=await postResponse(path,{run_ids:runIds});
  if(!response.headers.get('Content-Disposition')){
    const error=await response.json();
    throw Error(error.error || 'Не удалось подготовить JSON.');
  }
  const url=URL.createObjectURL(await response.blob());
  const link=node('a');
  link.href=url;
  link.download=filename;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}

$('export-history-json').addEventListener('click',async()=>{
  const status=$('history-export-status');
  historyExportBusy=true;
  updateComparisonControls();
  status.hidden=false;
  status.className='hint';
  status.textContent='Подготовка JSON…';
  try{
    await downloadFullJson('/api/history/export',[...comparisonSelection.keys()],'telegram-wrapped-history.json');
    status.textContent='Загрузка JSON началась.';
  }catch(error){
    status.className='error';
    status.textContent=error.message || 'Не удалось скачать JSON.';
  }finally{
    historyExportBusy=false;
    updateComparisonControls();
  }
});

$('export-run-json').addEventListener('click',async()=>{
  const runId=lastResult?.run_id, button=$('export-run-json'), status=$('export-run-status');
  if(!runId)return;
  button.disabled=true;
  status.className='hint';
  status.textContent='Подготовка JSON…';
  try{
    await downloadFullJson('/api/run/export',[runId],'telegram-wrapped-chat.json');
    status.textContent='Загрузка JSON началась.';
  }catch(error){
    status.className='error';
    status.textContent=error.message || 'Не удалось скачать JSON.';
  }finally{
    button.disabled=false;
  }
});

async function openSavedRun(runId){
  try{
    const response=await post('/api/open',{run_id:runId});
    if(response.error){showError(response.error);return;}
    resetForNewRun();
    await refresh();
    $('results').scrollIntoView();
  }catch{showError('Не удалось открыть расчёт.');}
}

function historyCounterpart(run){
  const members=run.participants || [];
  if(!run.owner_id || members.length!==2 || !members.some(person=>person.id===run.owner_id)) return null;
  return members.find(person=>person.id!==run.owner_id);
}
function historyRunName(run){
  return run.title || historyCounterpart(run)?.name || `Чат ${run.chat_id || run.id.slice(0,8)}`;
}
function historyIdentity(run){
  const peer=historyCounterpart(run);
  const username=run.chat_username || peer?.username;
  return [
    run.chat_id && `ID чата: ${run.chat_id}`,
    peer?.id && `ID собеседника: ${peer.id}`,
    username ? `@${username}` : peer ? 'Username отсутствует в выгрузке' : null,
  ].filter(Boolean).join(' · ');
}

function addFriendMapping(info,run){
  const members=run.participants || [];
  if(members.length===2 && new Set(members.map(p=>p.id).filter(Boolean)).size===2 && members.some(p=>p.id===run.owner_id))return;
  const detail=node('details',undefined,'history-mapping');
  detail.append(node('summary','Уточнить, кто собеседник'));
  const saved=friendMappings.get(run.id);
  const label=node('label','Стабильный ID собеседника');
  const mapping=node('input');
  mapping.placeholder='user123';
  mapping.value=saved?.key || '';
  label.append(mapping);
  const confirmation=node('label','Подтверждаю идентификатор');
  const confirmed=node('input');
  confirmed.type='checkbox';
  confirmed.checked=!!saved?.confirmed;
  confirmation.prepend(confirmed);
  mapping.addEventListener('input',()=>{confirmed.checked=false;update();});
  confirmed.addEventListener('change',update);
  function update(){
    const key=mapping.value.trim();
    if(key)friendMappings.set(run.id,{key,confirmed:confirmed.checked});
    else friendMappings.delete(run.id);
  }
  detail.append(label,confirmation);
  info.append(detail);
}

async function history(){
  const generation=++historyGeneration;
  const list=$('history-list');
  try{
    const query=new URLSearchParams({
      offset:String(historyOffset),limit:'25',query:$('history-query').value,sort:$('history-sort').value,
      status:$('history-status').value,period_start:$('history-from').value ? $('history-from').value+'T00:00:00Z' : '',
      period_end:$('history-to').value ? $('history-to').value+'T00:00:00Z' : '',
    });
    const response=await fetch('/api/history?'+query);
    if(!response.ok)throw Error();
    const data=await response.json();
    if(generation!==historyGeneration)return;
    comparisonAvailable=!!data.comparison_available;
    updateComparisonControls();
    $('history-prev').disabled=!comparisonAvailable || historyOffset===0;
    $('history-next').disabled=!comparisonAvailable || data.runs.length<25;
    list.replaceChildren();
    if(!data.runs.length){
      list.append(node('p',historyOffset || query.get('query') ? 'Расчётов по выбранным условиям нет.' : 'Сохранённых отчётов пока нет.','empty'));
      return;
    }
    for(const run of data.runs){
      const entry=node('div',undefined,'history-entry');
      const row=node('div',undefined,'history-row');
      const name=historyRunName(run);
      if(comparisonAvailable && run.status==='completed'){
        const check=node('input');
        check.type='checkbox';
        check.checked=comparisonSelection.has(run.id);
        check.setAttribute('aria-label',`Выбрать для сравнения: ${name}`);
        check.addEventListener('change',()=>{
          if(check.checked)comparisonSelection.set(run.id,run);
          else comparisonSelection.delete(run.id);
          updateComparisonControls();
        });
        row.append(check);
      }
      const info=node('div',undefined,'history-info');
      info.append(node('strong',name),node('p',[
        run.status==='completed'?'Расчёт завершён':run.status==='error'?'Ошибка расчёта':null,
        run.message_count===null || run.message_count===undefined?null:`${comparisonNumber(run.message_count)} сообщений`,
        comparisonDate(run.modified_at,true),
      ].filter(Boolean).join(' · '),'hint'));
      const identity=historyIdentity(run);
      if(identity)info.append(node('p',identity,'hint'));
      if(run.period_start && run.period_end){
        const timezone=run.timezone || 'UTC';
        info.append(node('p',`Период (${timezone}): ${comparisonDate(run.period_start,true,timezone)} — ${comparisonDate(run.period_end,true,timezone)}`,'hint'));
      }
      if(run.stale)info.append(node('p','Есть более свежая версия источника.','hint'));
      if(comparisonAvailable && run.status==='completed')addFriendMapping(info,run);
      const button=node('button','Открыть');
      button.addEventListener('click',()=>openSavedRun(run.id));
      row.append(info,button);
      entry.append(row);
      if(run.versions?.length){
        const versions=node('details',undefined,'history-versions');
        versions.append(node('summary',`Предыдущие расчёты этой выгрузки (${run.versions.length})`));
        for(const version of run.versions){
          const item=node('div',undefined,'history-version');
          const mode={combined:'оба корпуса',spoken:'расшифровки',written:'письменный текст'}[version.mode];
          item.append(node('span',[comparisonDate(version.modified_at,true),mode].filter(Boolean).join(' · ')));
          const view=node('button','Открыть расчёт');
          view.addEventListener('click',()=>openSavedRun(version.id));
          item.append(view);
          versions.append(item);
        }
        entry.append(versions);
      }
      list.append(entry);
    }
  }catch{if(generation===historyGeneration)list.replaceChildren(node('p','Не удалось получить историю.','error'));}
}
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
$('chat').addEventListener('change',()=>{fillOwners();showDates();});$('start').addEventListener('click',async()=>{try{const data=await post('/api/start',{semantic:semanticEnabled.checked,semantic_assignments:semanticAssignments(),chat_id:$('chat').value,owner_id:$('owner').value,mode:$('mode').value, force:$('force').checked, timezone:$('timezone').value, period_start:$('period-start').value, period_end:$('period-end').value,start_mode:$('start-mode').value,end_mode:$('end-mode').value,coverage_start:$('coverage-start').value.trim(),coverage_end:$('coverage-end').value.trim(),coverage_complete:$('coverage-complete').checked});if(data.error)showError(data.error);else{resetForNewRun();refresh();}}catch(e){showError('Не удалось запустить расчёт.');}});for(const id of ['search','level','status','metric-category','favorites-only'])$(id).addEventListener('input',()=>{if(lastResult)showMetrics(lastResult);});
refresh();
history();



let tgsPlayerPromise;

function loadTgsPlayer() {
  if (!tgsPlayerPromise) {
    tgsPlayerPromise = new Promise((resolve, reject) => {
      const script = node('script');
      script.src = '/lottie-light-canvas-5.13.0.min.js';
      script.addEventListener('load', () => resolve(window.lottie), {once:true});
      script.addEventListener('error', reject, {once:true});
      document.head.append(script);
    });
  }
  return tgsPlayerPromise;
}

async function readTgs(url) {
  const response = await fetch(url);
  if (!response.ok || !response.body) throw Error('TGS недоступен');
  const stream = response.body.pipeThrough(new DecompressionStream('gzip'));
  const reader = stream.getReader(), decoder = new TextDecoder();
  let text = '', size = 0;
  for (;;) {
    const {value, done} = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > 2 * 1024 * 1024) {
      await reader.cancel();
      throw Error('Слишком большой TGS');
    }
    text += decoder.decode(value, {stream:true});
  }
  const data = JSON.parse(text + decoder.decode());
  const positive = (number, limit) => Number.isFinite(number) && number > 0 && number <= limit;
  const vectorLayers = layers => Array.isArray(layers) && layers.every(layer => [0, 1, 3, 4].includes(layer?.ty));
  if (!positive(data.w, 1024) || !positive(data.h, 1024) || !positive(data.fr, 120)
      || !Number.isFinite(data.ip) || !positive(data.op - data.ip, 600)
      || data.fonts || data.chars || !vectorLayers(data.layers)
      || (data.assets && (!Array.isArray(data.assets) || data.assets.some(asset =>
        !asset || Object.hasOwn(asset, 'p') || Object.hasOwn(asset, 'u')
        || (asset.layers && !vectorLayers(asset.layers)))))) {
    throw Error('Неподдерживаемая структура TGS');
  }
  return data;
}

function tgsPreview(media, label, inline) {
  const box = node(inline ? 'span' : 'div', undefined, 'telegram-tgs');
  const surface = node(inline ? 'span' : 'div', undefined, 'telegram-tgs-surface');
  const fallback = media.poster_url ? node('img') : node('span', inline ? label : 'Загрузка TGS…');
  if (media.poster_url) {
    fallback.src = media.poster_url;
    fallback.alt = label;
    fallback.loading = 'lazy';
  }
  surface.setAttribute('role','img');
  surface.setAttribute('aria-label',label);
  surface.append(fallback);
  box.append(surface);
  async function render() {
    try {
      const [player, data] = await Promise.all([loadTgsPlayer(), readTgs(media.url)]);
      if (!box.isConnected) return;
      const canvas = node('canvas');
      canvas.width = inline ? 48 : 240;
      canvas.height = Math.max(1, Math.round(canvas.width * data.h / data.w));
      const animation = player.loadAnimation({
        renderer:'canvas', autoplay:false, loop:true, animationData:data,
        rendererSettings:{context:canvas.getContext('2d'),clearCanvas:true,dpr:1},
      });
      animation.addEventListener('data_failed', () => {
        if (!media.poster_url) fallback.textContent = inline ? label : 'Не удалось прочитать TGS.';
        animation.destroy();
      });
      animation.addEventListener('DOMLoaded', () => {
        if (!box.isConnected) {
          animation.destroy();
          return;
        }
        animation.goToAndStop(Math.min(5, Math.max(0, data.op - data.ip - 1)), true);
        surface.replaceChildren(canvas);
        if (inline) return;
        const play = node('button','Воспроизвести');
        play.type = 'button';
        play.addEventListener('click', () => {
          if (animation.isPaused) {
            animation.play();
            play.textContent = 'Пауза';
          } else {
            animation.pause();
            play.textContent = 'Воспроизвести';
          }
        });
        animation.addEventListener('enterFrame', () => {
          if (!box.isConnected) animation.destroy();
          else if (!box.getClientRects().length && !animation.isPaused) {
            animation.pause();
            play.textContent = 'Воспроизвести';
          }
        });
        box.append(play);
      });
    } catch {
      if (!media.poster_url) fallback.textContent = inline ? label : 'Не удалось прочитать TGS.';
    }
  }
  if (window.IntersectionObserver) {
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      observer.disconnect();
      render();
    });
    observer.observe(box);
  } else {
    queueMicrotask(render);
  }
  return box;
}

function mediaPreview(media, label = mediaLabel(media.kind), inline = false) {
  const url = media.url;
  if (!url?.startsWith('/api/media/')) {
    const unavailable = node(inline?'span':'p',inline?label:media.reason || 'Медиа недоступно.','hint');
    if (inline && media.reason) unavailable.title = media.reason;
    return unavailable;
  }
  const box = node(inline?'span':'div',undefined,inline?'telegram-emoji':'telegram-media');
  if (media.mime === 'application/x-tgsticker') {
    box.append(tgsPreview(media, label, inline));
  } else if (media.mime?.startsWith('image/')) {
    const img = node('img'); img.src = url; img.alt = label; img.loading = 'lazy';
    img.addEventListener('error', () => img.replaceWith(node('span', inline?label:'Не удалось загрузить изображение.','hint')), {once:true});
    box.append(img);
  } else if (media.mime?.startsWith('audio/') || media.mime?.startsWith('video/')) {
    const video = media.mime.startsWith('video/');
    const player = node(video?'video':'audio');
    player.controls = !inline;
    player.preload = inline?'metadata':'none';
    player.setAttribute('aria-label',label);
    player.src = url;
    if (video) {
      player.playsInline = true;
      if (media.poster_url) player.poster = media.poster_url;
      if (['sticker','animation','gif','custom_emoji'].includes(media.kind)) {
        player.loop = true;
        player.muted = true;
      }
    }
    player.addEventListener('error', () => {
      if (media.poster_url) player.replaceWith(mediaPreview({...media,url:media.poster_url,mime:'image/jpeg',preview_only:true},label,inline));
      else player.replaceWith(node('span',inline?label:'Не удалось воспроизвести медиа.','hint'));
    }, {once:true});
    box.append(player);
  } else {
    const link = node('a','Открыть файл'); link.href = url; box.append(link);
  }
  if (media.preview_only && !inline) {
    const preview = node('span','Превью · оригинал недоступен','hint');
    if (media.reason) preview.title = media.reason;
    box.append(preview);
  }
  return box;
}

const galleryLabels = {
  e1:'Пользовательские реакции из сообщений',
  e6:'Пользовательские эмодзи из сообщений',
  e8:'Пользовательские эмодзи из сообщений',
  e10:'Примеры стикеров',
  e11:'Примеры стикеров',
  e13:'Примеры GIF и анимаций',
};

function appendMetricMedia(body, metricId, card, {ranked, actorId=null, autoOpen=false, title}={}) {
  title ??= ranked?(metricId==='e10'?'Топ стикеров по всему чату':'Топ GIF по всему чату'):galleryLabels[metricId];
  if (!title) return;
  const details = node('details',undefined,'metric-gallery');
  const list = node('ul',undefined,'metric-gallery-list');
  const status = node('p',undefined,'hint');
  status.setAttribute('role','status');
  const evidence = node('div');
  const actions = node('div',undefined,'evidence-controls');
  const more = node('button','Показать ещё');
  more.type = 'button';
  more.hidden = true;
  const folder = node('button','Выбрать папку с медиа');
  folder.type = 'button';
  folder.hidden = true;
  let loaded = false, offset = 0, missing = 0;
  async function loadPage() {
    more.disabled = true;
    status.textContent = 'Загрузка локального медиа…';
    try {
      const result = await post('/api/media/gallery',{metric_id:metricId,offset,ranked,actor_id:actorId});
      if (!details.isConnected) return;
      if (result.error) {
        status.textContent = result.error;
        return;
      }
      for (const item of result.items) {
        const row = node('li');
        if(ranked)row.append(node('strong',`№ ${item.rank} · Отправок: ${item.count}`));
        row.append(mediaPreview(item.media,item.label));
        if(Number.isInteger(item.evidence_offset)){
          const message = node('button','Сообщение');
          message.type = 'button';
          message.addEventListener('click', () => {
            showEvidence(evidence,result.metric_id,item.evidence_offset);
            evidence.scrollIntoView({block:'nearest'});
          });
          row.append(message);
        }
        list.append(row);
      }
      missing += result.missing;
      offset = result.next_offset;
      more.hidden = offset === null || actorId!==null;
      folder.hidden = missing === 0;
      status.textContent = !list.children.length
        ? missing ? 'Файлы для этих сообщений отсутствуют или недоступны.' : 'Нет локальных примеров для этого показателя.'
        : offset === null && missing ? 'Часть файлов отсутствует или недоступна.' : '';
    } catch {
      status.textContent = 'Не удалось загрузить локальное медиа.';
    } finally {
      more.disabled = false;
    }
  }
  more.addEventListener('click',loadPage);
  folder.addEventListener('click',async () => {
    folder.disabled = true;
    try {
      let directory;
      if (containerMode) {
        const response = await fetch('http://127.0.0.1:8767/pick',{
          method:'POST',headers:{'X-TW-Folder-Picker':'1'},
        });
        const picked = await response.json();
        if (picked.cancelled) return;
        if (picked.error || typeof picked.directory !== 'string') throw Error('Папка недоступна');
        directory = picked.directory;
      }
      const selected = await post('/api/media-root',{directory});
      if (selected.cancelled || !details.isConnected) return;
      if (selected.error) {
        status.textContent = selected.error;
        return;
      }
      list.replaceChildren();
      evidence.replaceChildren();
      offset = 0;
      missing = 0;
      folder.hidden = true;
      await loadPage();
    } catch {
      status.textContent = 'Не удалось выбрать локальную папку с медиа.';
    } finally {
      folder.disabled = false;
    }
  });
  details.addEventListener('toggle', () => {
    if (!details.open || loaded) return;
    loaded = true;
    loadPage();
  });
  actions.append(more,folder);
  details.append(node('summary',title),list,status,actions,evidence);
  body.append(details);
  if(autoOpen && ['e10','e13'].includes(metricId)){
    const openGallery=()=>{
      if(card.open && !loaded)details.open=true;
    };
    card.addEventListener('toggle',openGallery);
    openGallery();
  }
}

function evidenceMessage(label, message){
  const box=node('div',undefined,'evidence-message');
  box.append(node('strong',label));
  if(!message){box.append(node('p','Нет соседнего сообщения.'));return box;}
  box.append(node('p',`${message.timestamp || message.date || 'Дата неизвестна'} · ${message.author_id ? actorLabel(message.author_id) : 'Неизвестный автор'} · ID ${message.message_id}`));
  const text = node('p');
  if (message.text_parts?.length) {
    for (const part of message.text_parts) text.append(part.media ? mediaPreview(part.media,part.text,true) : part.text);
  } else text.textContent = message.text || '(нет письменного текста)';
  box.append(text);
  if (message.media) box.append(mediaPreview(message.media));
  if(message.spoken_text!==null)box.append(node('p',`ASR: ${message.spoken_text}`));
  if(message.reply_to_message_id!==null && message.reply_to_message_id!==undefined)box.append(node('p',`Ответ на сообщение: ${message.reply_to_message_id}`));
  if (message.reactions?.length) {
    const reactions = node('p','Реакции (снимок): ');
    for (const [index, item] of message.reactions.entries()) {
      if (index) reactions.append(', ');
      reactions.append(item.media ? mediaPreview(item.media,'Пользовательский эмодзи',true) : item.emoji || 'неизвестно');
      reactions.append(`: ${item.count ?? 'неизвестно'}`);
    }
    box.append(reactions);
  }
  for(const reaction of message.reactions || []) for(const event of reaction.recent_events || []) box.append(node('p',`Известное событие реакции ${reaction.media?'с пользовательским эмодзи':reaction.emoji || 'неизвестно'}: автор ${actorLabel(event.actor_id)}, дата ${event.occurred_at ?? 'неизвестна'}.`));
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
const comparisonLabels={
  j1:'Количество сообщений',j2:'Длительность голосовых и аудио',j3:'Активные дни',
  j4:'Ночные сообщения',j5:'Реакции в снимке',j6:'Отправки стикеров и GIF',
  j7:'Медиана времени ответа владельца',j9:'Особенности словаря владельца',
  j10:'Первые места по показателям',e15:'Характерные реакции',f4:'Характерные формы слов владельца',
};
const comparisonReasons={
  missing_compatibility_metadata:'В расчёте отсутствуют настройки для проверки сопоставимости.',
  duplicate_chat_or_run:'Этот чат уже выбран.',
  run_not_completed:'Расчёт не завершён.',
  unconfirmed_counterpart:'Подтвердите ID собеседника в истории.',
  duplicate_counterpart:'В сравнении уже есть чат с этим собеседником.',
  missing_features:'Для расчёта отсутствуют данные сравнения.',
  not_confirmed_personal_chat:'Сравниваются только личные чаты.',
  incomplete_or_unknown_period_coverage:'Полное покрытие выбранного периода не подтверждено.',
  incompatible_config:'Настройки отличаются от первого подходящего расчёта. Проверьте период, часовой пояс, владельца, режим текста и словарь.',
  incompatible_metric_version:'Версии методики отсутствуют или различаются.',
  missing_value_or_denominator:'Недоступно значение или основание расчёта.',
  insufficient_metric_cohort:'Для места в рейтинге нужны значения как минимум из двух чатов.',
  insufficient_responses:'Недостаточно ответов для медианы.',
  missing_incomplete_or_small_distribution:'Распределение неполное, недоступно либо выборка меньше порога.',
  missing_incomplete_or_incompatible_semantic_topics:'Нет сопоставимых расчётов тем по общей таксономии.',
  no_distinct_topics:'Среди наблюдаемых записей нет отличительных тем.',
  no_candidates_meeting_thresholds:'Нет кандидатов, прошедших пороги отбора.',
  no_ranked_records:'Нет доступных первых мест по показателям.',
};
const comparisonUnits={j1:'сообщений',j2:'секунд',j3:'дней',j4:'сообщений',j5:'реакций',j6:'отправок',j7:'секунд'};
const comparisonFormatter=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2});
const comparisonPercent=new Intl.NumberFormat('ru-RU',{style:'percent',maximumFractionDigits:2});
function comparisonNumber(value){return Number.isFinite(value)?comparisonFormatter.format(value):'—';}
function comparisonDate(value,showTime=false,timeZone){
  const date=new Date(value);
  return value && Number.isFinite(date.getTime()) ? date.toLocaleString('ru-RU',{
    dateStyle:'short',timeZone,...(showTime?{timeStyle:'short'}:{}),
  }) : '';
}

const calendarLabels={
  theme:'Тема',conversation:'Разговор',event:'Событие',quote:'Цитата',
  warm:'Тёплый момент',absurd:'Абсурд',unusual:'Необычное',
};
const calendarDecisions={
  unreviewed:'На рассмотрении',keep:'Подтверждено',edit:'Правка',split:'Разделение',
  drop:'Снято с отбора',reject:'Отклонено',add:'Добавлено вручную',
};
const calendarErrors={
  item_format:'Не удалось разобрать предложение',
  anchor_unmapped:'Исходная реплика не найдена',
  evidence_unmapped:'Не все ссылки подтверждены',
  quote_unverified_in_source:'Цитата не подтверждена в источнике',
  quote_missing:'Цитата отсутствует',
};

async function updateCalendar(runId,force=false){
  if(runId===calendarRun && !force)return;
  calendarRun=runId;
  activeCalendar=null;
  const generation=++calendarGeneration;
  const area=$('calendar-content');
  $('calendar').hidden=!runId;
  $('nav-calendar').hidden=!runId;
  area.replaceChildren();
  if(!runId)return;
  area.append(node('p','Загрузка календаря…','hint'));
  try{
    const data=await post('/api/calendar',{run_id:runId});
    if(generation!==calendarGeneration)return;
    area.replaceChildren();
    if(data.error)area.append(node('p',data.error,'error'));
    else if(data.calendar){
      activeCalendar=data.calendar;
      renderCalendar(area,data.calendar,runId);
      if(lastResult?.run_id===runId)showMetrics(lastResult);
    }
    else area.append(node('p','Для этого расчёта календарь ещё не сохранён.','empty'));
  }catch{
    if(generation===calendarGeneration)area.replaceChildren(node('p','Не удалось загрузить календарь.','error'));
  }
}
$('calendar-reload').addEventListener('click',()=>updateCalendar(calendarRun,true));

function renderCalendar(area,calendar,runId){
  const source=calendar.source_summary || {};
  const metadata=[
    source.model && `Модель: ${source.model}`,
    source.timezone && `Часовой пояс: ${source.timezone}`,
    Number.isFinite(source.mapped_messages) && `Записей в источнике: ${comparisonNumber(source.mapped_messages)}`,
  ].filter(Boolean);
  if(metadata.length)area.append(node('p',metadata.join(' · '),'hint'));
  const unprocessed=Object.entries(calendar.unprocessed_metrics || {});
  if(unprocessed.length){
    const details=node('details');
    const list=node('ul');
    for(const [metric,reason] of unprocessed)list.append(node('li',`${metric} · ${reason.replace(
      'В пакете нет кандидатов, подходящих для этого показателя.', 'Для показателя не сохранена редакторская подборка.',
    )}`));
    details.append(node('summary','Ограничения сохранённого анализа'),list);
    area.append(details);
  }

  const months=Object.entries(calendar.months || {}).sort(([a],[b])=>a.localeCompare(b));
  if(!months.length){area.append(node('p','В календаре нет месяцев.','empty'));return;}
  const label=node('label','Месяц');
  const select=node('select');
  select.id='calendar-month';
  const monthLabel=new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'UTC'});
  for(const [month,entry] of months){
    const title=monthLabel.format(new Date(month+'-01T00:00:00Z'));
    const option=node('option',`${title} · редакторская подборка: ${entry.reviewed.length} · предложения модели: ${entry.all_candidates.length}`);
    option.value=month;
    select.append(option);
  }
  const content=node('div',undefined,'calendar-lists');
  label.append(select);
  area.append(label,content);
  const showMonth=()=>{
    const month=select.value;
    content.replaceChildren();
    for(const [collection,title] of [['reviewed','Редакторская подборка'],['all_candidates','Все предложения модели']]){
      const candidates=calendar.months[month][collection];
      const group=node('details',undefined,'calendar-group');
      group.open=collection==='reviewed';
      group.append(node('summary',`${title} (${candidates.length})`));
      const list=node('div',undefined,'calendar-candidates');
      group.append(list);
      if(!candidates.length)list.append(node('p','В этом месяце предложений нет.','empty'));
      else showComparisonPages(group,candidates,(candidate,index)=>{
        list.append(renderCalendarCandidate(candidate,{run_id:runId,revision_id:calendar.revision_id,
          month,collection,candidate_index:index},source.timezone));
      });
      content.append(group);
    }
  };
  select.addEventListener('change',showMonth);
  showMonth();
}

function renderCalendarCandidate(candidate,request,timezone){
  const card=node('article',undefined,'calendar-candidate');
  const status=candidate.review_state==='change_requested'?'Запрошена правка':calendarDecisions[candidate.decision];
  const labels=(candidate.labels || []).map(label=>calendarLabels[label] || label);
  card.append(node('h3',candidate.title || 'Без названия'),
    node('p',[comparisonDate(candidate.anchor_date,false,timezone),status,...labels].filter(Boolean).join(' · '),'hint'));
  if(candidate.description)card.append(node('p',candidate.description));
  if(candidate.quote?.text){
    card.append(node('blockquote',candidate.quote.text));
    if(candidate.quote.verified!==true)card.append(node('p','Цитата не подтверждена в источнике.','hint'));
  }
  if(candidate.reason)card.append(node('p',candidate.reason,'hint'));
  if(candidate.errors?.length)card.append(node('p',candidate.errors.map(error=>calendarErrors[error] || error).join(' · '),'hint'));

  const buttons=node('div',undefined,'evidence-controls');
  const message=node('div');
  message.setAttribute('aria-live','polite');
  function addEvidence(label,ref){
    const button=node('button',label);
    button.type='button';
    button.addEventListener('click',async()=>{
      buttons.querySelectorAll('button').forEach(action=>action.disabled=true);
      message.replaceChildren(node('p','Загрузка сообщения…','hint'));
      try{
        const data=await post('/api/calendar/evidence',{...request,...ref});
        message.replaceChildren(data.error?node('p',data.error,'error'):evidenceMessage('Сообщение',data.message));
      }catch{message.replaceChildren(node('p','Не удалось открыть сообщение.','error'));}
      finally{buttons.querySelectorAll('button').forEach(action=>action.disabled=false);}
    });
    buttons.append(button);
  }
  if(candidate.anchor)addEvidence('Открыть исходную реплику',{reference:'anchor'});
  for(const [index,key] of (candidate.evidence || []).entries()){
    addEvidence(`Сообщение №${key.message_id}`,{evidence_index:index});
  }
  card.append(buttons,message);
  return card;
}

function semanticMonthFilter(){
  const label=node('label','Период для метрик DeepSeek','semantic-month-filter');
  const select=node('select');
  select.id='semantic-metric-month';
  select.append(new Option('Все месяцы',''));
  const format=new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'UTC'});
  for(const month of Object.keys(activeCalendar.months).sort()){
    select.append(new Option(format.format(new Date(month+'-01T00:00:00Z')),month));
  }
  select.value=semanticMonth;
  select.addEventListener('change',()=>{
    semanticMonth=select.value;
    for(const card of $('metric-list').querySelectorAll('[data-semantic-period]')){
      card.dispatchEvent(new Event('semantic-period-change'));
    }
  });
  label.append(select);
  return label;
}

function metricCalendarGroups(id,metric,month){
  if(activeCalendar?.revision_id!==metric.calendar_candidates.revision_id)return null;
  const months=Object.entries(activeCalendar.months).sort(([a],[b])=>a.localeCompare(b))
    .filter(([key])=>!month || key===month);
  const shortlist=new Set((metric.details?.items || []).map(item=>item.candidate_id));
  return [
    ['reviewed',id==='i24'?'Пять цитат для годовой подборки':'Редакторская подборка'],
    ['all_candidates','Все предложения модели'],
  ].map(([collection,title])=>({
    collection,title,
    items:months.flatMap(([month,entry])=>entry[collection]
      .map((candidate,index)=>({month,candidate,index}))
      .filter(({candidate})=>candidate.labels.includes(metric.calendar_candidates.label) &&
        (id!=='i24' || collection!=='reviewed' || shortlist.has(candidate.candidate_id)))),
  }));
}

function renderMetricCalendar(panel,id,metric,runId,periodCandidates){
  const info=metric.calendar_candidates;
  const calendar=activeCalendar;
  if(calendar?.revision_id!==info.revision_id){
    const reload=node('button','Загрузить подборку');
    reload.addEventListener('click',()=>updateCalendar(runId,true));
    panel.append(node('p','Подборка загружается отдельно от расчёта.','hint'),reload);
    return;
  }
  panel.classList.add('metric-calendar');
  panel.append(node('p',id==='i2'?'Темы предложены для выбора по месяцам. Главная тема пока не выбрана.':
    'Сохранённые предложения DeepSeek и редакторская подборка. Источники открываются под каждым кандидатом.','hint'));
  const groups=periodCandidates || metricCalendarGroups(id,metric,'');
  const lists=node('div',undefined,'calendar-lists');
  panel.append(lists);
  for(const {collection,title,items} of groups){
    const group=node('details',undefined,'calendar-group');
    group.open=collection==='reviewed' ? items.length>0
      : groups[0].items.length===0;
    const list=node('div',undefined,'calendar-candidates');
    group.append(node('summary',`${title} (${items.length})`),list);
    if(!items.length)list.append(node('p','В этой подборке нет кандидатов.','empty'));
    else showComparisonPages(group,items,({month,candidate,index})=>{
      list.append(renderCalendarCandidate(candidate,{run_id:runId,revision_id:info.revision_id,
        month,collection,candidate_index:index},calendar.source_summary?.timezone));
    });
    lists.append(group);
  }
}

function renderRunComparison(panel,id,metric,runId){
  const result=metric.comparison, row=result.row;
  panel.append(node('p',`Сопоставимых чатов: ${result.cohort_size}. ${result.scope==='observed'
    ? 'Результат основан на наблюдаемой переписке. Полнота архивов влияет на места и оценки.'
    : 'Покрытие периода подтверждено.'}`,'hint'));
  if(Number.isFinite(row?.rank)){
    panel.append(node('p',`${comparisonNumber(row.rank)}-е место · ${comparisonMeasurement(id,row)}`,'metric-primary-number'));
  }
  if(id==='j8'){
    if(row?.candidates?.length){
      const list=node('ul');
      const topics={work:'Работа',education:'Учёба',travel:'Путешествия',meetings:'Встречи',entertainment:'Развлечения',food:'Еда',health:'Здоровье',family:'Семья',technology:'Технологии',daily_life:'Повседневность',other:'Другое'};
      row.candidates.forEach((candidate,index)=>{
        const item=node('li',`${topics[candidate.topic] || candidate.topic} · сообщений: ${comparisonNumber(candidate.message_count)}`);
        addComparisonEvidence(item,result,id,result.row_index,index,runId,candidate.evidence);
        list.append(item);
      });
      panel.append(list);
    }
  }else if(row){
    panel.append(renderQuantitativeComparison(
      {id:result.id,rules:{min_count:result.min_count}},id,{rows:[row]},()=> 'Открытый чат',
      {focused:true,rowIndex:result.row_index},
    ));
  }
  if(result.reason || !row)panel.append(node('p',comparisonReasons[result.reason] || 'Для этого чата нет результата сравнения.','hint'));
  const button=node('button','Открыть сравнение всех чатов');
  button.addEventListener('click',async()=>{
    button.disabled=true;
    try{
      const data=await post('/api/comparison/open',{id:result.id});
      if(data.error)showError(data.error);
      else{
        renderComparison(data.snapshot,data.titles);
        $('comparison-result').scrollIntoView({block:'start'});
      }
    }catch{showError('Не удалось открыть сохранённое сравнение.');}
    finally{button.disabled=false;}
  });
  panel.append(button);
}

function renderComparison(snapshot,titles={}){
  const box=$('comparison-result');
  box.replaceChildren();
  if(!snapshot){box.append(node('p','Снимок недоступен.','empty'));return;}
  const cohort=snapshot.cohort || [];
  const exclusions=snapshot.exclusions || [];
  const nameByRun=new Map([...cohort,...exclusions].map(item=>[item.run_id,item.title || null]));
  function runName(id){
    const selected=comparisonSelection.get(id);
    const chat=cohort.find(item=>item.run_id===id);
    return nameByRun.get(id) || titles[id] || selected?.title || `Чат ${chat?.chat_id || id?.slice(0,8) || 'без названия'}`;
  }
  const heading=node('div',undefined,'comparison-heading');
  const observed=snapshot.scope==='observed';
  heading.append(node('p',observed?'Предварительное сравнение наблюдаемой переписки':'Сравнение с подтверждённым покрытием','badge'));
  heading.append(
    node('strong',`Сопоставимых чатов: ${snapshot.cohort_size ?? cohort.length} из ${cohort.length + exclusions.length}`),
    node('p',[comparisonDate(snapshot.created_at,true),snapshot.rules?.min_responses ? `Минимум ответов: ${snapshot.rules.min_responses}` : null].filter(Boolean).join(' · '),'hint'),
  );
  if(observed)heading.append(node('p','Оценки и места в рейтингах зависят от полноты каждого архива. Границы наблюдений вычислены по доступным сообщениям.','notice'));
  if(cohort.length){
    const members=node('details');
    const list=node('ul',undefined,'comparison-exclusions');
    members.append(node('summary','Список сопоставимых чатов'),list);
    showComparisonPages(members,cohort,item=>{
      const row=node('li');
      row.append(node('strong',runName(item.run_id)));
      if(observed){
        const bounds=item.observed_bounds;
        const coverage=item.coverage_complete===true?'Покрытие подтверждено':'Покрытие не подтверждено';
        const interval=bounds?.start && bounds?.end
          ? `Наблюдаемые границы: ${bounds.start} — ${bounds.end}`
          : 'Наблюдаемые границы неизвестны';
        const counts=item.coverage;
        const dates=Number.isFinite(counts?.dated_messages)
          ? `С датой: ${comparisonNumber(counts.dated_messages)} · без даты: ${comparisonNumber(counts.undated_messages)}`
          : '';
        row.append(node('p',[coverage,interval,dates].filter(Boolean).join(' · '),'hint'));
      }
      list.append(row);
    });
    heading.append(members);
  }
  box.append(heading);

  if(exclusions.length){
    const excluded=node('details',undefined,'comparison-metric');
    excluded.open=snapshot.status==='unavailable';
    excluded.append(node('summary',`Исключено расчётов: ${exclusions.length}`));
    const list=node('ul',undefined,'comparison-exclusions');
    excluded.append(list);
    showComparisonPages(excluded,exclusions,item=>{
      const row=node('li');
      row.append(node('strong',runName(item.run_id)),node('p',comparisonReasons[item.reason] || 'Расчёт исключён.','hint'));
      list.append(row);
    });
    box.append(excluded);
  }
  if(snapshot.status==='unavailable'){
    box.append(node('p','Нужны как минимум два сопоставимых расчёта. Подробности указаны в исключениях.','empty'));
  }
  for(const id of ['j1','j2','j3','j4','j5','j6','j7','e15','f4','j9','j10','j8']){
      const metric=snapshot.metrics?.[id];
      if(!metric)continue;
      if(id==='j8'){box.append(renderComparisonTopics(snapshot,metric));continue;}
      const details=node('details',undefined,'comparison-metric');
      const summary=node('summary');
      summary.append(node('span',comparisonLabels[id]),node('span',metricStatusLabels[metric.status] || 'Недоступно','badge'));
      details.append(summary);
      details.open=id==='j1' && metric.rows.length>0;
      details.append(renderQuantitativeComparison(snapshot,id,metric,runName));
      box.append(details);
  }
  const actions=node('div',undefined,'comparison-actions');
  for(const format of ['json','html']){
    const button=node('button',`Скачать ${format.toUpperCase()}`);
    button.addEventListener('click',async()=>{
      let url;
      try{
        const result=await post('/api/comparison/export',{id:snapshot.id});
        if(result.error){setComparisonMessage(result.error,true);return;}
        const content=format==='json'?JSON.stringify(result.snapshot,null,2):result.html;
        url=URL.createObjectURL(new Blob([content],{type:format==='json'?'application/json':'text/html'}));
        const link=node('a');
        link.href=url;
        link.download=`comparison-${snapshot.id}.${format}`;
        link.click();
      }catch{setComparisonMessage('Не удалось скачать сравнение.',true);}
      finally{if(url)URL.revokeObjectURL(url);}
    });
    actions.append(button);
  }
  box.append(actions);
}

function showComparisonPages(container,items,render){
  let cursor=0;
  const next=node('button');
  function appendPage(){
    const limit=Math.min(cursor+10,items.length);
    for(;cursor<limit;cursor++)render(items[cursor],cursor);
    next.hidden=cursor===items.length;
    next.textContent=`Показать ещё (${items.length-cursor})`;
  }
  appendPage();
  if(!next.hidden){
    next.addEventListener('click',appendPage);
    container.append(next);
  }
}

function comparisonTable(parent,headers,label,kind=''){
  const scroll=node('div',undefined,'comparison-table-scroll');
  if(kind==='ranking')scroll.classList.add('comparison-ranking-scroll');
  scroll.tabIndex=0;
  scroll.setAttribute('role','region');
  scroll.setAttribute('aria-label',label);
  const table=node('table',undefined,'comparison-table');
  const head=node('thead');
  const header=node('tr');
  const body=node('tbody');
  for(const title of headers){
    const cell=node('th',title);
    cell.scope='col';
    header.append(cell);
  }
  head.append(header);
  table.append(head,body);
  scroll.append(table);
  parent.append(scroll);
  return body;
}

function comparisonRow(table,values){
  const row=node('tr');
  for(const [index,value] of values.entries()){
    const cell=node(index===0?'th':'td');
    if(index===0)cell.scope='row';
    if(typeof value==='string')cell.textContent=value;
    else cell.append(value);
    row.append(cell);
  }
  table.append(row);
}

function comparisonActions(snapshot,id,rowIndex,candidateIndex,runId,refs){
  const actions=node('div',undefined,'comparison-row-actions');
  const open=node('button','Открыть расчёт');
  open.addEventListener('click',()=>openSavedRun(runId));
  actions.append(open);
  addComparisonEvidence(actions,snapshot,id,rowIndex,candidateIndex,runId,refs);
  return actions;
}

function addComparisonEvidence(parent,snapshot,id,rowIndex,candidateIndex,runId,refs){
  if(!refs || (Array.isArray(refs) && !refs.length))return;
  const button=node('button','Показать сообщение');
  const area=node('div');
  button.addEventListener('click',async()=>{
    button.disabled=true;
    try{
      const result=await post('/api/comparison/evidence',{id:snapshot.id,metric_id:id,row:rowIndex,candidate:candidateIndex,run_id:runId,offset:0});
      area.replaceChildren(result.error?node('p',result.error,'error'):evidenceMessage('Сообщение',result.message));
    }catch{area.replaceChildren(node('p','Не удалось получить сообщение.','error'));}
    finally{button.disabled=false;}
  });
  parent.append(button,area);
}

function comparisonMeasurement(id,item){
  if(!Number.isFinite(item.value))return '—';
  const units=comparisonUnits[id] || unitsLabel(item.units);
  if(id==='j2' && item.value>=60){
    const prefix=item.value>=3600 ? `${comparisonNumber(item.value/3600)} ч` : `${comparisonNumber(item.value/60)} мин`;
    return `${prefix} · ${comparisonNumber(item.value)} ${units}`;
  }
  return `${comparisonNumber(item.value)} ${units}`;
}

function comparisonDetails(id,row){
  const box=node('div',undefined,'comparison-value-details');
  if(id==='j2' && Number.isFinite(row.denominator))box.append(node('span',`Записей с известной длительностью: ${comparisonNumber(row.denominator)}`));
  if(id==='j2' && Number.isFinite(row.unknown_duration_messages))box.append(node('span',`Записей без длительности: ${comparisonNumber(row.unknown_duration_messages)}`));
  if(id==='j4' && Number.isFinite(row.fraction))box.append(node('span',`${comparisonPercent.format(row.fraction)} из ${comparisonNumber(row.denominator)} датированных`));
  if(id==='j5' && Number.isFinite(row.per_1000_messages))box.append(node('span',`${comparisonNumber(row.per_1000_messages)} на 1000 сообщений (всего ${comparisonNumber(row.rate_denominator)})`));
  if(id==='j5' && row.known_reactions_only)box.append(node('span','Учтены реакции с известным числом в снимке.'));
  if(id==='j7' && Number.isFinite(row.denominator))box.append(node('span',`В выборке: ${comparisonNumber(row.denominator)} ответов`));
  if(Number.isFinite(row.percentile))box.append(node('span',`Перцентиль: ${comparisonPercent.format(row.percentile)}`));
  if(row.reason)box.append(node('span',comparisonReasons[row.reason] || 'Данные недоступны.'));
  return box;
}

function renderQuantitativeComparison(snapshot,id,metric,runName,{focused=false,rowIndex:sourceIndex}={}){
  const panel=node('div',undefined,'comparison-panel');
  if(id==='j6')panel.append(node('p','В этом показателе суммируются отправки стикеров и GIF.','hint'));
  if(id==='j7')panel.append(node('p','Чем меньше медиана, тем выше место.','hint'));
  if(metric.reason || !metric.rows.length)panel.append(node('p',comparisonReasons[metric.reason] || 'Данных для этого показателя пока нет.','empty'));
  if(!metric.rows.length)return panel;
  const distribution=['e15','f4','j9'].includes(id);
  if(distribution || id==='j10'){
    if(distribution)panel.append(node('p',`Отношение частот рассчитано со сглаживанием. Минимум вхождений: ${snapshot.rules?.min_count ?? '—'}.`,'hint'));
    showComparisonPages(panel,metric.rows,(row,rowIndex)=>{
      const name=runName(row.run_id);
      const section=node('details',undefined,'comparison-friend');
      section.append(node('summary',focused?'Подробности по этому чату':name));
      section.open=focused;
      if(focused)rowIndex=sourceIndex;
      panel.insertBefore(section,panel.querySelector(':scope > button'));
      if(!row.candidates?.length){
        section.append(node('p','Подходящих результатов нет.','empty'));
        if(!focused)section.append(comparisonActions(snapshot,id,rowIndex,null,row.run_id,null));
        return;
      }
      const body=comparisonTable(section,distribution?[
        'Слово или реакция','В чате на 1000','В других чатах на 1000','Отношение','Действия',
      ]:['Показатель','Значение','Место','Действия'],name);
      showComparisonPages(section,row.candidates,(candidate,candidateIndex)=>{
        const actions=focused?node('div'):comparisonActions(snapshot,id,rowIndex,candidateIndex,row.run_id,candidate.evidence);
        if(focused)addComparisonEvidence(actions,snapshot,id,rowIndex,candidateIndex,row.run_id,candidate.evidence);
        if(distribution)comparisonRow(body,[
          candidate.term,
          `${comparisonNumber(candidate.per_1000)} (${candidate.count} из ${comparisonNumber(candidate.denominator)})`,
          `${comparisonNumber(candidate.other_per_1000)} (${candidate.other_count} из ${comparisonNumber(candidate.other_denominator)})`,
          `${comparisonNumber(candidate.ratio)}×`,actions,
        ]);
        else comparisonRow(body,[comparisonLabels[candidate.metric_id] || candidate.metric_id,
          comparisonMeasurement(candidate.metric_id,candidate),comparisonNumber(candidate.rank),actions]);
      });
    });
    return panel;
  }
  if(focused){
    const [row]=metric.rows;
    const details=comparisonDetails(id,row);
    if(details.childElementCount)panel.append(details);
    addComparisonEvidence(panel,snapshot,id,sourceIndex,null,row.run_id,row.evidence);
    return panel;
  }
  const body=comparisonTable(panel,['Чат','Место','Значение','Детали','Действия'],comparisonLabels[id],'ranking');
  showComparisonPages(panel,metric.rows,(row,rowIndex)=>{
    const details=comparisonDetails(id,row);
    if(row.status!=='computed')details.prepend(node('span',metricStatusLabels[row.status] || 'Недоступно'));
    comparisonRow(body,[runName(row.run_id),comparisonNumber(row.rank),comparisonMeasurement(id,row),details,
      comparisonActions(snapshot,id,rowIndex,null,row.run_id,row.evidence)]);
  });
  return panel;
}

function renderComparisonTopics(snapshot,metric){
  const id='j8';
  const details=node('details');
  details.append(node('summary',`Отличительные темы · ${metricStatusLabels[metric.status] || metric.status}`));
  if(metric.reason)details.append(node('p',metric.reason==='model_extraction_candidates_not_proof_of_absence'
    ? 'Темы предложены моделью. Их отсутствие в других чатах не доказано.' : (comparisonReasons[metric.reason] || metric.reason)));
  if(!metric.rows?.length)return details;
  const scroll=node('div',undefined,'semantic-table-scroll');
  scroll.tabIndex=0;
  scroll.setAttribute('aria-label','Таблица сравнения тем');
  const table=node('table',undefined,'semantic-comparison-table');
  const header=node('tr');
  for(const title of ['Расчёт','Тема','Сообщений','Статус','Причина','Действие'])header.append(node('th',title));
  table.append(header);
  const labels={work:'Работа',education:'Учёба',travel:'Путешествия',meetings:'Встречи',entertainment:'Развлечения',food:'Еда',health:'Здоровье',family:'Семья',technology:'Технологии',daily_life:'Повседневность',other:'Другое'};
  for(const [rowIndex,row] of (metric.rows || []).entries()){
    const candidates=row.candidates || [];
    for(const [candidateIndex,candidate] of (candidates.length?candidates:[{}]).entries()){
      const line=node('tr');
      for(const value of [candidates.length?row.run_id?.slice(0,8):row.run_id,labels[candidate.topic] || candidate.topic,
        candidate.message_count,candidates.length?(metricStatusLabels[row.status] || row.status):row.status,row.reason]){
        line.append(node('td',value==null?'—':String(value)));
      }
      const cell=node('td');
      cell.append(comparisonActions(snapshot,id,rowIndex,candidateIndex,row.run_id,candidate.evidence));
      table.append(line);
      line.append(cell);
    }
  }
  scroll.append(table);
  details.append(scroll);
  return details;
}

const comparisonMessage=$('comparison-message');
function setComparisonMessage(message='',error=false){
  comparisonMessage.textContent=message;
  comparisonMessage.className=error?'error':'hint';
  comparisonMessage.hidden=!message;
}
setComparisonMessage();
updateComparisonControls();
async function runComparisonRequest(action){
  comparisonBusy=true;
  setComparisonMessage('Загрузка сравнения…');
  updateComparisonControls();
  try{await action();}
  catch{setComparisonMessage('Не удалось загрузить сравнение.',true);}
  finally{comparisonBusy=false;updateComparisonControls();}
}
$('compare-start').addEventListener('click',()=>runComparisonRequest(async()=>{
  if(!$('compare-min-responses').reportValidity()){
    setComparisonMessage('Проверьте минимальное число ответов.',true);
    return;
  }
  const mappings=new Map();
  for(const [id,run] of comparisonSelection){
    const mapping=friendMappings.get(id);
    if(!mapping)continue;
    if(!mapping.confirmed){setComparisonMessage(`Подтвердите идентификатор собеседника для чата «${historyRunName(run)}».`,true);return;}
    mappings.set(id,mapping);
  }
  const result=await post('/api/comparison',{
    run_ids:[...comparisonSelection.keys()],friend_mappings:Object.fromEntries(mappings),
    rules:{min_responses:$('compare-min-responses').valueAsNumber},
    observed:$('comparison-observed').checked,
  });
  if(result.error){setComparisonMessage(result.error,true);return;}
  setComparisonMessage();
  renderComparison(result.snapshot);
}));
$('compare-history').addEventListener('click',()=>runComparisonRequest(async()=>{
  const response=await fetch('/api/comparisons');
  if(!response.ok)throw Error();
  const data=await response.json();
  const box=$('comparison-result');
  box.replaceChildren();
  setComparisonMessage();
  if(!data.comparisons.length){box.append(node('p','Сохранённых сравнений пока нет.','empty'));return;}
  for(const item of data.comparisons){
    const button=node('button',`Сравнение от ${comparisonDate(item.created_at,true)}`);
    button.addEventListener('click',()=>runComparisonRequest(async()=>{
      const result=await post('/api/comparison/open',{id:item.id});
      if(result.error){setComparisonMessage(result.error,true);return;}
      setComparisonMessage();
      renderComparison(result.snapshot,result.titles);
    }));
    box.append(button);
  }
}));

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
  semanticStatus.textContent=(ready.ready?'Модели готовы.':`Новый локальный анализ недоступен: ${reasons[ready.reason]||'проверьте настройки'}.`)+(state.notice?` ${state.notice}`:'');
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
    if(revision.snapshot?.kind==='annual_calendar'){
      row.append(node('strong',`${when} · Импорт DeepSeek`),
        node('p','Предложения и редакторские правки доступны в карточках метрик.','hint'));
      semanticHistory.append(row);
      continue;
    }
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
