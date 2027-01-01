'use strict';
(function(){
function node(tag,text,cls){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;}
// Structured presentation keeps source values intact and never interprets them as markup.
const metricLabels={count:'Количество',total:'Всего',leaders:'Лидеры',winners:'Лидеры',top:'Лидеры',dates:'Даты',date:'Дата',by_actor:'По участникам',by_type:'По типам',by_month:'По месяцам',by_hour:'По часам',by_window:'По периодам',calendar:'По датам',counts:'Количество по категориям',covered_days:'Дней покрытия',observed_days:'Дней с сообщениями',window_seconds:'Длительность окна, секунд',seconds:'Секунды',duration_seconds:'Длительность, секунд',hours:'Часы',fraction:'Доля',message_count:'Сообщений',term:'Слово',phrase:'Фраза',emoji:'Эмодзи',actor_id:'Участник',timestamp:'Время',start_at:'Начало',end_at:'Конец',text:'Текст',value:'Значение',numerator:'Числитель',denominator:'Знаменатель',coverage:'Покрытие',warnings:'Предупреждения',details:'Подробности',scope:'Область',method_version:'Версия методики',units:'Единица'};
Object.assign(metricLabels,{surface_forms:'Формы слова',per_1000_words:'На 1000 слов',by_channel:'По каналу',written:'Письменный текст',spoken:'Речь',combined:'Оба корпуса',unknown:'Неизвестно',unknown_author_count:'Неизвестный автор',max_count:'Максимум',max_seconds:'Максимум, секунд',mean_seconds:'Среднее, секунд',median_seconds:'Медиана, секунд',threshold_seconds:'Порог, секунд',gap_seconds:'Интервал, секунд',known_duration_count:'С известной длительностью',unknown_duration_count:'С неизвестной длительностью',known_duration_messages:'Сообщений с известной длительностью',duration_unknown_messages:'Сообщений с неизвестной длительностью',written_words:'Написанных слов',spoken_words:'Произнесённых слов',written_fraction:'Доля письменных слов',spoken_fraction:'Доля произнесённых слов',words:'Слов',words_per_minute:'Слов в минуту',voice_message:'Голосовые сообщения',audio:'Аудио',video_message:'Видеокружки',known_bytes:'Известный размер, байт',decimal_gigabytes:'Размер, ГБ',snapshot_total:'Всего реакций в снимке',confirmed_recent_events:'Подтверждённые недавние реакции',heuristic:'Эвристика',interpretation:'Интерпретация',complete_coverage:'Полное покрытие',incomplete_coverage:'Неполное покрытие',zero_days_included:'Нулевые дни включены',by_actor_month:'По участникам и месяцам',average:'Среднее',average_per_covered_day:'Среднее за день покрытия',token:'Слово',letter_count:'Количество букв',entity:'Упоминание',marker:'Маркер',host:'Сайт',name:'Название',rate:'Частота',observed_months:'Наблюдаемые месяцы',month:'Месяц'});
Object.assign(metricLabels,{media_files:'Медиафайлов',completed_nonempty_asr_files:'Файлов с завершённым непустым ASR',asr_coverage_fraction:'Доля файлов с завершённым непустым ASR',duration_coverage_files:'Файлов с известной длительностью',eligible_sessions:'Подходящих разговоров',incomplete_left_sessions:'Разговоров с неподтверждённым началом',incomplete_right_sessions:'Разговоров с неподтверждённым концом',unknown_author_messages:'Сообщений с неизвестным автором',unknown_author_words:'Слов неизвестного автора',conflicted_keys_excluded:'Исключено конфликтующих записей',including_spaces:'С пробелами',excluding_whitespace:'Без пробельных символов',total_pages:'Всего страниц',written_pages:'Страниц письменного текста',spoken_pages:'Страниц речи',words_per_page:'Слов на страницу',messages_per_covered_day:'Сообщений на день покрытия',messages_per_active_day:'Сообщений на активный день',unknown_type_count:'Неизвестный тип',night_count:'Сообщений ночью',morning_count:'Сообщений утром',dated_count:'Датированных сообщений',share_of_night:'Доля ночных сообщений',share_of_actor_messages:'Доля сообщений участника',local_time:'Местное время',authors:'Авторы',weekdays:'Будни',weekend:'Выходные',round_video_seconds:'Длительность кружков, секунд',by_actor_seconds:'Секунды по отправителям',speaker_identity:'Идентичность говорящего',spoken_words_with_known_duration:'Слов с известной длительностью',eligible_files:'Подходящих файлов',max_run:'Максимум подряд',actors:'Участники',observations:'Наблюдений',by_kind:'По виду',fast_count:'Быстрых ответов',eligible_count:'Подходящих наблюдений',maximum_messages:'Максимум сообщений',session_count:'Количество разговоров',incomplete_boundary_sessions:'Разговоров с неподтверждённой границей',sessions:'Разговоры',session_id:'Номер разговора',incomplete_left:'Начало не подтверждено',incomplete_right:'Конец не подтверждён',longest_streak_days:'Максимальная серия, дней',max_internal_gap_seconds:'Максимальный внутренний перерыв, секунд',longest_gap:'Самый долгий перерыв',ties:'Равные результаты',long_pauses_separate:'Длинные паузы',long_pauses:'Длинные паузы',reply_count:'Ответов на сообщения',resolved_count:'Найдено исходных сообщений',unresolved_count:'Исходное сообщение не найдено',edited_count:'Отредактированных сообщений',history_completeness:'Полнота истории',pair_count:'Пар',unique_message_count:'Уникальных сообщений',pairs:'Пары',difference_seconds:'Разница, секунд',snapshot:'Снимок реакций',snapshot_known_total:'Известное количество в снимке',by_actor_recent_events:'Известные недавние реакции по участникам',unattributed_snapshot_count:'Реакций снимка без автора',missing_snapshot_count_rows:'Записей без количества реакций',unique_count:'Уникальных',unique:'Уникальные значения',known_identity_sends:'Отправок с известной идентичностью',unknown_identity_sends:'Отправок с неизвестной идентичностью',unknown_pack_sends:'Отправок без известного набора',responses:'Ответы',total_count:'Всего',total_groups:'Всего групп маркеров',matched_forms:'Найденные формы',length:'Длина',score:'Оценка',exclamation_count:'Восклицательных знаков',emoji_cluster_count:'Групп эмодзи',caps_token_count:'Слов заглавными буквами',repeated_letter_groups:'Групп повторяющихся букв',known_size_messages:'Сообщений с известным размером',unknown_size_messages:'Сообщений с неизвестным размером',forward_count:'Пересланных сообщений',by_origin_kind:'По происхождению',total_occurrences:'Всего упоминаний',forwarded_occurrences:'Упоминаний в пересланных сообщениях',occurrences:'Упоминания',url:'Ссылка',by_mime_or_extension:'По типу или расширению',unknown_forward_files:'Пересланных файлов с неизвестной идентичностью',non_forward_files:'Непересланных файлов',overall:'Всего',examples:'Примеры',runs:'Серии',evidence:'Подтверждения'});
Object.assign(metricLabels,{active_days:'Активных дней',all_messages:'Все сообщения',audio_fraction:'Доля аудио',by_actor_words_per_minute:'Слов в минуту по отправителям',by_chat:'По чатам',by_mode:'По виду текста',candidate:'Кандидат',channel:'Канал',characters:'Символы',chars:'Символы',confirmed_english_count:'Подтверждённых английских слов',confirmed_words:'Подтверждённые слова',count_by_actor:'Количество по участникам',counts_by_actor:'Количество по участникам',covered_months:'Покрытых месяцев',custom:'Другая дата',earlier_actor:'Первый отправитель',earlier_month:'Первый месяц',earlier_rate:'Начальная частота',elapsed_seconds:'Задержка, секунд',excluded:'Исключено',explicit:'Явный ответ',implicit:'Обычная реплика',kind:'Вид',known_duration_seconds:'Известная длительность, секунд',late_exclusions:'Поздние события исключены',later_actor:'Следующий отправитель',later_months:'Последующие месяцы',later_rates:'Последующие частоты',latin_token_count:'Слов латиницей',leading_actor:'Ведущий участник',length_distribution:'Распределение длины',lookup_guidance:'Как найти сообщение',max_repeat_run:'Наибольшее число повторов',meaning:'Значение',minimum_words:'Минимум слов',mode:'Режим',morning:'Утро',multi_message_turns:'Реплики из нескольких сообщений',night:'Ночь',nonempty_written_messages:'Непустых письменных сообщений',original_text_included:'Исходный текст включён',original_text_lookup:'Поиск исходного текста',period_end:'Конец периода',period_start:'Начало периода',ranges:'Диапазоны',rate_per_1000_by_actor:'На 1000 слов по участникам',rate_ratio:'Отношение частот',reaction:'Реакция',responding_actor_id:'Ответивший участник',selected_any:'Есть выбранные записи',spoken_punctuation_is_not_reliable:'Пунктуация речи ненадёжна',spoken_questions:'Вопросы в расшифровках',total_candidates:'Всего кандидатов',turn_count:'Количество реплик',unique_lemmas:'Уникальных начальных форм',unique_normalized_forms:'Уникальных нормализованных форм',unknown_actor_count:'Неизвестных авторов',values_seconds:'Значения, секунд',video_message_fraction:'Доля видеокружков',voice_fraction:'Доля голосовых',words_by_actor:'Слов по участникам',written_questions:'Вопросы в письменном тексте'});
Object.assign(metricLabels,{
  '2':'Два слова','3':'Три слова','4':'Четыре слова','5':'Пять слов',
  reaction_id:'ID реакции',event_id:'ID ответа',source_turn_id:'ID реплики',
  responding_actor_id:'Кто ответил',length:'Длина',longest_streak_days:'Дней подряд',
  late_exclusions:'Ответы вне установленного окна',reason:'Причина',day_count:'Дней',
  start_date:'Дата начала',end_date:'Дата окончания',unique_normalized_forms:'Уникальных форм',
  chat:'Чат',by_chat:'По чатам',ties:'Равные результаты',ranges:'Отрезки',
});
Object.assign(metricLabels,{peak_windows:'Часовые окна с максимумом',active_fraction:'Доля активных дней',period_days:'Календарных дней периода',message_id:'ID сообщения',observations:'Ответов учтено',pack_id:'ID набора',unknown_pack_sends:'Отправок без данных о наборе',unknown_identity_sends:'Отправок без подтверждённой идентичности',edited_count:'Сообщений с отметкой редактирования'});
function metricLabel(key,parent){return /^(dynamic|by_actor(?:_.*)?|.+_by_actor|by_type|by_month|by_hour|by_window|by_chat|calendar|average_per_covered_day|counts|surface_forms|by_mime_or_extension|by_origin_kind)$/.test(parent)?String(key):(metricLabels[key] || 'Дополнительное поле');}
function metricPrimitive(value,key=''){if(value===null || value===undefined)return 'Нет данных';if(typeof value==='boolean')return value?'Да':'Нет';if(typeof value==='number' && Number.isFinite(value)){const fmt=n=>new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2,useGrouping:false}).format(n);if(/(?:^seconds$|_seconds$)/.test(key))return `${fmt(value/3600)} ч · ${fmt(value/60)} мин · ${fmt(value)} с`;if(/fraction$/.test(key))return `${fmt(value*100)} %`;if(key==='percent_value')return `${fmt(value)} %`;return fmt(value);}return String(value);}
function metricReferenceField(key){return /^(message_ids|message_keys|message_key|target_key|first_key|second_key|from_key|to_key|target|media_path)$/.test(key);}
function appendMetricPages(box,items,appendItem,limit=10){
  let offset=0;const button=node('button','Показать ещё');
  function next(){const end=Math.min(offset+limit,items.length);for(;offset<end;offset++)appendItem(items[offset]);if(offset>=items.length)button.hidden=true;else button.textContent=`Показать ещё ${Math.min(limit,items.length-offset)} из ${items.length-offset}`;}
  button.addEventListener('click',next);next();if(items.length>limit)box.append(button);
}
function renderMetricPart(value,key='',actorLabel=String,pageSize=10){
  const box=node('div',undefined,'metric-value-part');
  if(value===null || typeof value!=='object'){box.append(node('span',typeof value==='string' && ['authors','actors','actor_leaders'].includes(key)?actorLabel(value):metricPrimitive(value,key)));return box;}
  if(!Array.isArray(value) && Object.hasOwn(value,'message_id') && Object.hasOwn(value,'chat_id')){box.append(node('span','Ссылка на сообщение доступна в подтверждениях.'));return box;}
  if(Array.isArray(value)){
    if(!value.length){box.append(node('p','Нет элементов в доступных данных.'));return box;}
    const simple=value.every(item=>item===null || typeof item!=='object');const list=node(simple?'ul':'ol',undefined,'metric-records');box.append(list);
    appendMetricPages(box,value,item=>{const row=node('li');row.append(renderMetricPart(item,key,actorLabel,pageSize));list.append(row);},pageSize);return box;
  }
  const entries=Object.entries(value).filter(([field,item])=>!metricReferenceField(field) && !(['key','keys'].includes(field) && item && typeof item==='object'));
  if(!entries.length){box.append(node('p','Нет отображаемых данных.'));return box;}
  const table=node('table',undefined,'metric-value-table'),head=node('thead'),headers=node('tr'),body=node('tbody');let sortColumn=-1,ascending=true;
  const label=field=>/^(by_actor(?:_.*)?|.+_by_actor)$/.test(key)?actorLabel(field):key==='by_type'?mediaLabel(field):metricLabel(field,key);
  const pages=node('div');box.append(table,pages);head.append(headers);table.append(head,body);
  function draw(){body.replaceChildren();pages.replaceChildren();const ordered=entries.map((entry,index)=>({entry,index}));if(sortColumn>=0)ordered.sort((a,b)=>{let x=sortColumn===0?label(a.entry[0]):a.entry[1],y=sortColumn===0?label(b.entry[0]):b.entry[1];const missing=v=>v==null || (typeof v==='number'&&!Number.isFinite(v)) || typeof v==='object';const ux=missing(x),uy=missing(y);if(ux||uy)return ux===uy?a.index-b.index:ux?1:-1;const cmp=typeof x==='number'&&typeof y==='number'?x-y:String(x).localeCompare(String(y),'ru',{numeric:true});return (ascending?cmp:-cmp)||a.index-b.index;});
   appendMetricPages(pages,ordered,({entry:[field,item]})=>{const row=node('tr'),heading=node('th',label(field)),cell=node('td');heading.setAttribute('scope','row');cell.append(/^(actor_id|responding_actor_id|earlier_actor|later_actor|leading_actor)$/.test(field) && item!=null?node('span',actorLabel(item)):renderMetricPart(item,key==='by_actor_percent'?'percent_value':key==='by_actor_seconds'?'seconds':field==='leaders' && key==='actor_record'?'actor_leaders':field,actorLabel,pageSize));row.append(heading,cell);body.append(row);},pageSize);
   for(let i=0;i<headers.children.length;i++){headers.children[i].setAttribute('aria-sort',i===sortColumn?(ascending?'ascending':'descending'):'none');headers.children[i].children[0].textContent=(i===0?'Название':'Значение')+(i===sortColumn?(ascending?' ↑':' ↓'):'');}}
  ['Название','Значение'].forEach((title,i)=>{const th=node('th'),button=node('button',title);th.setAttribute('scope','col');button.addEventListener('click',()=>{ascending=sortColumn===i?!ascending:true;sortColumn=i;draw();});th.append(button);headers.append(th);});draw();return box;
}
// Every available L1/L2 ID selects a presentation based on its documented value shape.
const metricProfiles={};
function assignMetricProfiles(ids,type,fields=[]){for(const id of ids.split(' '))metricProfiles[id]={type,fields};}
assignMetricProfiles('a1 a3 a10','scalar');
assignMetricProfiles('a2 a7 b7 c16 d1 d2 d7 d13 d15 d17 e3 e5 g2 g9','actors',['by_actor']);
assignMetricProfiles('a4','summary',['including_spaces','excluding_whitespace']);assignMetricProfiles('a5','summary',['total_pages','written_pages','spoken_pages']);assignMetricProfiles('a6','summary',['messages_per_covered_day','messages_per_active_day']);assignMetricProfiles('a8','summary',['written_words','spoken_words','written_fraction','spoken_fraction']);assignMetricProfiles('a9','record',['leaders','words']);
assignMetricProfiles('b1','distribution',['by_hour']);assignMetricProfiles('b3 b13','distribution',['by_month']);assignMetricProfiles('b4 b5','distribution',['counts']);assignMetricProfiles('b10','distribution',['weekdays','weekend']);assignMetricProfiles('b11','distribution',['by_window']);assignMetricProfiles('b12','distribution',['calendar']);
assignMetricProfiles('b2 h13','record',['count','dates','date']);assignMetricProfiles('b8','record',['local_time','dates','authors']);assignMetricProfiles('b14','record',['count','window_seconds']);assignMetricProfiles('b6','summary',['night_count','dated_count','fraction']);assignMetricProfiles('b9','summary',['morning_count','dated_count','fraction']);
assignMetricProfiles('c1','summary',['hours','seconds','known_duration_messages','duration_unknown_messages','round_video_seconds']);assignMetricProfiles('c2','record',['leaders','by_actor_seconds','speaker_identity']);assignMetricProfiles('c3','summary',['voice_message','audio']);assignMetricProfiles('c4 c8','record',['duration_seconds','dates','date','messages']);assignMetricProfiles('c5','summary',['mean_seconds','known_duration_count']);assignMetricProfiles('c6','summary',['spoken_words','media_files','completed_nonempty_asr_files','asr_coverage_fraction']);assignMetricProfiles('c7','summary',['words_per_minute','eligible_files']);assignMetricProfiles('c10','summary',['count']);assignMetricProfiles('c11','summary',['duration_seconds','known_duration_count','unknown_duration_count']);assignMetricProfiles('c17','record',['max_run','actors','gap_seconds']);
assignMetricProfiles('d3','summary',['median_seconds','observations']);assignMetricProfiles('d4','summary',['fast_count','eligible_count','fraction','threshold_seconds']);assignMetricProfiles('d5','record',['max_seconds','winners']);assignMetricProfiles('d6','record',['maximum_messages','leaders']);assignMetricProfiles('d8','summary',['session_count','incomplete_boundary_sessions']);assignMetricProfiles('d9','record',['duration_seconds','winners']);assignMetricProfiles('d10','record',['message_count']);assignMetricProfiles('d11','record',['longest_streak_days','by_chat']);assignMetricProfiles('d12','record',['max_internal_gap_seconds','longest_gap','ties']);assignMetricProfiles('d14','summary',['reply_count','resolved_count','unresolved_count']);assignMetricProfiles('d16','record',['characters','winners']);assignMetricProfiles('d18','summary',['edited_count','by_actor']);assignMetricProfiles('d19','record',['pair_count','unique_message_count']);
assignMetricProfiles('e1 e6 e10 e12 e13 h6 h14','ranking',['top']);assignMetricProfiles('e2','summary',['snapshot_total','snapshot_known_total','confirmed_recent_events']);assignMetricProfiles('e7','summary',['total']);assignMetricProfiles('e8','summary',['unique_count','unique']);assignMetricProfiles('e9','record',['max_count']);assignMetricProfiles('e11','summary',['count']);assignMetricProfiles('e14','record',['seconds','responses']);
assignMetricProfiles('f1 f2 f3 f5 f7 f8 f9 f10 f11 f12 f15 f16 f17 f18 f20 g1 g2 g3 g4 g5 g6 g7 g8 g9 g10 g11 g12 g13 g14 g15 i9 i10','lexical');
assignMetricProfiles('g13','summary',['morning_count','night_count']);
assignMetricProfiles('h1 h2 h11','summary',['count']);assignMetricProfiles('h3','summary',['decimal_gigabytes','known_bytes','known_size_messages','unknown_size_messages']);assignMetricProfiles('h4','summary',['forward_count']);assignMetricProfiles('h5','summary',['total_occurrences','forwarded_occurrences']);assignMetricProfiles('i23','record',['timestamp','authors']);
function metricPresentationProfile(id){return metricProfiles[id];}
function calendarLabel(id,value){
  const text=String(value);
  if(id==='b4')return {'0':'Понедельник','1':'Вторник','2':'Среда','3':'Четверг','4':'Пятница','5':'Суббота','6':'Воскресенье'}[text] ?? text;
  if(id==='b5')return {winter:'Зима',spring:'Весна',summer:'Лето',autumn:'Осень'}[text] ?? text;
  if(id==='b1' && /^(?:[0-9]|1[0-9]|2[0-3])$/.test(text))return `${text.padStart(2,'0')}:00`;
  return text;
}
function calendarDisplayValue(id,value){
  if(!['b1','b4','b5'].includes(id) || !value || Array.isArray(value) || typeof value!=='object')return value;
  const result={...value};
  if(Array.isArray(value.leaders))result.leaders=value.leaders.map(item=>calendarLabel(id,item));
  for(const key of id==='b1'?['by_hour']:id==='b4'?['counts','covered_days','average_per_covered_day']:['counts','covered_days']){
    const map=value[key];if(map && !Array.isArray(map) && typeof map==='object')result[key]=Object.fromEntries(Object.entries(map).map(([label,item])=>[calendarLabel(id,label),item]));
  }
  return result;
}
function metricFieldCard(key,value,actorLabel=String,label=metricLabel(key),unit=key){
  const card=node('div',undefined,'metric-stat');
  card.append(node('span',label,'metric-stat-label'));
  if(value!==null && typeof value==='object')card.append(renderMetricPart(value,unit,actorLabel));
  else card.append(node('strong',unit==='duration' && isPlotValue(value)?durationLabel(value):metricPrimitive(value,unit)));
  return card;
}
function renderMetricRanking(value,actorLabel=String){
  if(!Array.isArray(value))return renderMetricPart(value,'',actorLabel);
  if(!value.length)return node('p','Совпадений в доступных данных не найдено.');
  const box=node('div'),button=node('button','По количеству: по убыванию'),area=node('div');let descending=true;box.append(button,area);
  function draw(){area.replaceChildren();const list=node('ol',undefined,'metric-ranking-list');area.append(list);
  const sorted=value.map((item,index)=>({item,index})).sort((a,b)=>{const x=a.item?.count,y=b.item?.count,ux=typeof x!=='number'||!Number.isFinite(x),uy=typeof y!=='number'||!Number.isFinite(y);if(ux||uy)return ux===uy?a.index-b.index:ux?1:-1;return (descending?y-x:x-y)||a.index-b.index;}).map(entry=>entry.item);
  appendMetricPages(area,sorted,item=>{const row=node('li');if(item && typeof item==='object' && !Array.isArray(item)){
    const main=['term','phrase','token','entity','marker','emoji','host','name','pack_id','key','sha256'].find(key=>item[key]!=null && typeof item[key]!=='object');
    if(main){row.append(node('strong',metricPrimitive(item[main])));for(const field of ['count','per_1000_words','letter_count','max_repeat_run','month','actor_id'])if(Object.hasOwn(item,field))row.append(node('span',` · ${metricLabel(field)}: ${field==='actor_id' && item[field]!=null?actorLabel(item[field]):metricPrimitive(item[field])}`));}
    else row.append(renderMetricPart(item,'',actorLabel));
    if(item.count_by_actor && item.rate_per_1000_by_actor){
      const counts=Object.entries(item.count_by_actor).map(([actor,count])=>[
        actorLabel(actor),plotNumber.format(count),plotNumber.format(item.rate_per_1000_by_actor[actor]),
      ]);
      row.append(breakdownTable(['Участник','Вхождений','На 1000 слов'],counts));
    }
  }else row.append(renderMetricPart(item,'',actorLabel));list.append(row);});}
  button.addEventListener('click',()=>{descending=!descending;button.textContent=`По количеству: ${descending?'по убыванию':'по возрастанию'}`;draw();});draw();return box;
}
const plotNumber=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2});
function isPlotValue(value){return Number.isFinite(value) && value>=0;}
function seriesRows(series){return series && typeof series==='object' && !Array.isArray(series) ? Object.entries(series) : [];}
function localDateIndex(label){
  if(!/^\d{4}-\d{2}-\d{2}$/.test(label))return NaN;
  const timestamp=Date.parse(label+'T00:00:00Z');
  return Number.isFinite(timestamp) && new Date(timestamp).toISOString().slice(0,10)===label ? timestamp/86400000 : NaN;
}
function monthIndex(label){
  const match=label.match(/^(\d{4})-(0[1-9]|1[0-2])$/);
  return match ? Number(match[1])*12+Number(match[2])-1 : NaN;
}
function hourlyIndex(label){
  return /^(?:[01]\d|2[0-3]):00$/.test(label) ? Number(label.slice(0,2)) : NaN;
}
function chartTooltip(host){
  const bubble=node('div',undefined,'chart-tooltip');
  bubble.hidden=true;
  bubble.setAttribute('role','status');
  let pinned=null;
  function show(target,text,event){
    bubble.textContent=text;
    bubble.hidden=false;
    const chart=host.getBoundingClientRect(), point=target.getBoundingClientRect();
    const x=(event && Number.isFinite(event.clientX)?event.clientX:point.left+point.width/2)-chart.left;
    const half=bubble.offsetWidth/2;
    bubble.style.left=`${Math.max(half, Math.min(chart.width-half,x))}px`;
    bubble.style.top=`${Math.max(0,point.top-chart.top)}px`;
  }
  function hide(){bubble.hidden=true;}
  function clear(){pinned=null;hide();}
  function preview(target,text,event){if(!pinned)show(target,text,event);}
  function select(target,text,event){
    if(pinned?.target===target && pinned?.text===text){clear();return;}
    pinned={target,text};
    show(target,text,event);
  }
  host.addEventListener('keydown',event=>{if(event.key==='Escape')clear();});
  host.addEventListener('focusout',event=>{if(!host.contains(event.relatedTarget))clear();});
  function bind(target,text,keyboard=false){
    target.setAttribute('aria-label',text);
    if(keyboard){
      target.tabIndex=0;
      target.setAttribute('role','button');
      target.addEventListener('keydown',event=>{
        if(event.key==='Enter' || event.key===' '){event.preventDefault();select(target,text);}
      });
    }
    target.addEventListener('pointerenter',event=>preview(target,text,event));
    target.addEventListener('pointerleave',()=>{if(!pinned)hide();});
    target.addEventListener('focus',()=>{if(!pinned)show(target,text);});
    target.addEventListener('click',event=>select(target,text,event.detail?event:null));
  }
  return {bubble,bind,preview,select,hide:()=>{if(!pinned)hide();}};
}
function plotColumnSeries(rows,indexOf,label,formatTick=String){
  if(!rows.length || !rows.some(([,value])=>isPlotValue(value)))return null;
  const points=rows.map(([name,value],index)=>({name,value,index:indexOf ? indexOf(name) : index})).sort((a,b)=>a.index-b.index);
  if(points.some(point=>!Number.isFinite(point.index)))return null;
  const first=points[0].index, length=points.at(-1).index-first+1;
  if(length>732)return null;
  const maximum=points.reduce((max,point)=>isPlotValue(point.value)?Math.max(max,point.value):max,0);
  const box=node('div',undefined,'metric-plot');
  const tip=chartTooltip(box);
  const graph=node('div',undefined,'metric-plot-graph');
  graph.setAttribute('role','group');
  graph.setAttribute('aria-label',`${label}. Шкала от 0 до ${plotNumber.format(maximum)}.`);
  const axis=node('div',undefined,'metric-plot-axis');
  axis.setAttribute('aria-hidden','true');
  axis.append(node('span',maximum ? plotNumber.format(maximum) : ''),node('span','0'));
  const bars=node('div',undefined,'metric-plot-bars');
  bars.style.gridTemplateColumns=`repeat(${length}, minmax(0, 1fr))`;
  for(const point of points){
    if(!isPlotValue(point.value))continue;
    const bar=node('span',undefined,'metric-plot-column');
    bar.style.gridColumnStart=String(point.index-first+1);
    bar.style.height=point.value>0 ? `${point.value/maximum*100}%` : '1px';
    tip.bind(bar,`${point.name} · ${plotNumber.format(point.value)}`,length<=40);
    bars.append(bar);
  }
  graph.append(axis,bars);
  box.append(graph);
  if(indexOf){
    const ticks=node('div',undefined,'metric-plot-ticks');
    const tickCount=Math.min(length,5);
    for(let i=0;i<tickCount;i++){
      const period=Math.round(i*(length-1)/Math.max(tickCount-1,1));
      const tick=node('span',formatTick(first+period));
      tick.style.left=`${(period+0.5)/length*100}%`;
      ticks.append(tick);
    }
    box.append(ticks);
  }else{
    const ticks=node('div',undefined,'metric-plot-category-ticks');
    ticks.style.gridTemplateColumns=`repeat(${length}, minmax(0, 1fr))`;
    for(const point of points)ticks.append(node('span',formatTick(point.name)));
    box.append(ticks);
  }
  box.append(tip.bubble);
  return box;
}
const calendarMonthFormat=new Intl.DateTimeFormat('ru-RU',{month:'short',year:'numeric',timeZone:'UTC'});
function plotCalendar(rows){
  if(!rows.length || !rows.some(([,value])=>isPlotValue(value)))return null;
  const points=rows.map(([name,value])=>[localDateIndex(name),value]).sort(([a],[b])=>a-b);
  if(points.some(([day])=>!Number.isFinite(day)))return null;
  const first=points[0][0],last=points.at(-1)[0];
  if(last-first>731)return null;
  const maximum=points.reduce((max,[,value])=>isPlotValue(value)?Math.max(max,value):max,0);
  const values=new Map(points),calendar=node('div',undefined,'metric-heatmap');
  const tip=chartTooltip(calendar);
  const firstMonth=new Date(first*86400000);
  firstMonth.setUTCDate(1);
  for(const month=new Date(firstMonth);month.getTime()/86400000<=last;month.setUTCMonth(month.getUTCMonth()+1)){
    const start=month.getTime()/86400000;
    const following=new Date(month);
    following.setUTCMonth(month.getUTCMonth()+1);
    const monthBox=node('section',undefined,'metric-heatmap-month');
    const title=calendarMonthFormat.format(month);
    monthBox.append(node('h4',title));
    const days=node('div',undefined,'metric-heatmap-days');
    days.setAttribute('role','img');
    days.setAttribute('aria-label',`Календарь за ${title}, колонки с понедельника по воскресенье`);
    for(const name of ['Пн','Вт','Ср','Чт','Пт','Сб','Вс'])days.append(node('span',name,'metric-heatmap-weekday'));
    for(let day=start;day<following.getTime()/86400000;day++){
      const date=new Date(day*86400000),value=values.get(day);
      const cell=node('span',undefined,'metric-heatmap-cell');
      if(day===start)cell.style.gridColumnStart=String((date.getUTCDay()+6)%7+1);
      if(day<first || day>last)cell.className+=' metric-heatmap-outside';
      else if(isPlotValue(value))cell.className+=` metric-heatmap-${value===0 ? 0 : Math.ceil(Math.sqrt(value/maximum)*4)}`;
      else cell.className+=' metric-heatmap-missing';
      if(day>=first && day<=last)tip.bind(cell,`${date.toISOString().slice(0,10)} · ${isPlotValue(value) ? plotNumber.format(value) : 'нет данных'}`);
      days.append(cell);
    }
    monthBox.append(days);
    calendar.append(monthBox);
  }
  calendar.append(tip.bubble);
  const legend=node('p','Яркость показывает число сообщений за день. Пунктиром отмечены дни без данных.','hint');
  const box=node('div');
  box.append(calendar,legend);
  return box;
}
function renderMetricPlot(key,series){
  const rows=seriesRows(series);
  if(key==='calendar')return plotCalendar(rows);
  if(key==='by_hour')return plotColumnSeries(rows,hourlyIndex,'Сообщения по часам',hour=>`${String(hour).padStart(2,'0')}:00`);
  if(key==='by_month')return plotColumnSeries(rows,monthIndex,'Сообщения по месяцам',month=>`${String(month%12+1).padStart(2,'0')}.${String(Math.floor(month/12)).slice(-2)}`);
  if(key==='by_window')return plotColumnSeries(rows,localDateIndex,'Сообщения за семь дней',day=>new Date(day*86400000).toISOString().slice(5,10).split('-').reverse().join('.'));
  if(key==='average_per_covered_day')return plotColumnSeries(rows,null,'Среднее число сообщений',name=>name.slice(0,2));
  return null;
}
const compositionColors=['var(--brand-2)','var(--primary)','#50c1aa','#eeb658','#a88ef2','#94a1ba'];
function renderMetricComposition(series,labelOf=String){
  const rows=seriesRows(series);
  if(!rows.length || rows.some(([,value])=>!isPlotValue(value)))return null;
  const total=rows.reduce((sum,[,value])=>sum+value,0);
  if(!Number.isFinite(total) || total<=0)return null;
  const ordered=rows.sort((a,b)=>b[1]-a[1]);
  const selected=ordered.slice(0,5).map(([key,value])=>[labelOf(key),value]);
  if(ordered.length>5)selected.push([`Остальные (${ordered.length-5})`,ordered.slice(5).reduce((sum,[,value])=>sum+value,0)]);
  const section=node('div',undefined,'metric-composition');
  const tip=chartTooltip(section);
  const diagram=node('div',undefined,'metric-composition-wheel');
  diagram.setAttribute('aria-hidden','true');
  const legend=node('ul',undefined,'metric-composition-legend');
  let start=0;
  const sectors=[];
  const stops=selected.map(([label,value],index)=>{
    const color=compositionColors[index];
    const end=index===selected.length-1 ? 100 : start+value/total*100;
    const result=`${color} ${start}% ${end}%`;
    start=end;
    const text=`${label} · ${plotNumber.format(value)} · ${plotNumber.format(value/total*100)} %`;
    sectors.push({end,text});
    const item=node('li');
    tip.bind(item,text,true);
    const marker=node('span',undefined,'metric-composition-marker');
    marker.style.backgroundColor=color;
    marker.setAttribute('aria-hidden','true');
    item.append(marker,node('span',label),node('strong',`${plotNumber.format(value/total*100)} %`),node('span',plotNumber.format(value),'metric-composition-count'));
    legend.append(item);
    return result;
  });
  diagram.style.backgroundImage=`conic-gradient(${stops.join(', ')})`;
  function sectorAt(event){
    const rect=diagram.getBoundingClientRect();
    const x=(event.clientX-rect.left)/rect.width-.5;
    const y=(event.clientY-rect.top)/rect.height-.5;
    const radius=Math.hypot(x,y);
    if(radius<.30 || radius>.50)return null;
    const angle=(Math.atan2(x,-y)*100/(2*Math.PI)+100)%100;
    return sectors.find(sector=>angle<sector.end);
  }
  diagram.addEventListener('pointermove',event=>{
    const sector=sectorAt(event);
    if(sector)tip.preview(diagram,sector.text,event);
    else tip.hide();
  });
  diagram.addEventListener('pointerleave',tip.hide);
  diagram.addEventListener('click',event=>{
    const sector=sectorAt(event);
    if(sector)tip.select(diagram,sector.text,event);
  });
  section.append(diagram,legend,tip.bubble);
  return section;
}
function plotDetails(values,key,plot,actorLabel){
  const box=node('div');
  if(plot)box.append(plot);
  const details=node('details',undefined,'metric-breakdown');
  details.append(node('summary','Точные значения'),renderMetricPart(values,key,actorLabel));
  box.append(details);
  return box;
}
function renderRatio(fraction){
  if(!isPlotValue(fraction) || fraction>1)return null;
  const box=node('div',undefined,'metric-ratio-wrap'),tip=chartTooltip(box);
  const progress=node('progress',undefined,'metric-ratio');
  progress.max=1;
  progress.value=fraction;
  tip.bind(progress,`Доля: ${plotNumber.format(fraction*100)} %`);
  box.append(progress,tip.bubble);
  return box;
}
const shareMetrics = {
  a1: {series:(value,details)=>details.by_actor,total:value=>value},
  a3: {series:(value,details)=>details.by_actor,total:value=>value,label:'Всего слов'},
  a4: {series:value=>value.by_actor,total:value=>value.including_spaces,label:'Символов с пробелами'},
  a5: {series:value=>value.by_actor,total:value=>value.total_pages,keepSummary:true},
  a9: {series:value=>value.by_actor && {...value.by_actor,...(value.unknown_author_words?{unknown:value.unknown_author_words}:{})},keepSummary:true},
  b6: {series:value=>value.by_actor,total:value=>value.night_count,keepSummary:true},
  b7: {series:value=>actorField(value.by_actor,'night_count'),label:'Всего ночных сообщений'},
  b9: {series:value=>value.by_actor,total:value=>value.morning_count,keepSummary:true},
  c1: {series:(value,details)=>details.by_actor_seconds,total:value=>value.seconds,unit:'seconds',zeroMissing:false,keepSummary:true},
  c2: {series:value=>value.by_actor_seconds,label:'Всего известной речи',unit:'seconds',zeroMissing:false},
  c3: {series:value=>actorField(value.by_actor,'voice_message'),total:value=>value.voice_message,label:'Всего голосовых'},
  c6: {series:value=>value.by_actor,total:value=>value.spoken_words,keepSummary:true},
  c10: {series:value=>value.by_actor,total:value=>value.count,label:'Всего видеокружков'},
  c11: {series:value=>value.by_actor_seconds,total:value=>value.duration_seconds,unit:'seconds',zeroMissing:false,keepSummary:true},
  d13: {series:value=>value.by_actor,label:'Всего возвращений после паузы'},
  d14: {series:value=>value.by_actor,total:value=>value.reply_count,keepSummary:true},
  g1: {series:value=>value.by_actor,total:value=>value.total_count,label:'Всего совпадений по словарю'},
  g6: {series:value=>value.by_actor,total:value=>value.total_groups,label:'Всего маркеров смеха'},
  g11: {series:value=>value.by_actor,total:value=>value.total_groups,label:'Всего маркеров благодарности'},
  g12: {series:value=>value.by_actor,total:value=>value.total_groups,label:'Всего маркеров извинений'},
  h1: {series:value=>value.by_actor,total:value=>value.count,label:'Всего фотографий'},
  h2: {series:value=>value.by_actor,total:value=>value.count,label:'Всего видео'},
  h4: {series:value=>value.by_actor,total:value=>value.forward_count,label:'Всего пересланных'},
  h5: {series:value=>value.by_actor,total:value=>value.total_occurrences,label:'Всего ссылок'},
  h11: {series:value=>value.by_actor,total:value=>value.count,label:'Всего документов'},
  d1: {series:value=>value.by_actor,total:value=>value.eligible_sessions,label:'Учтено начал разговоров'},
  d2: {series:value=>value.by_actor,total:value=>value.eligible_sessions,label:'Учтено завершений разговоров'},
  d18: {series:value=>value.by_actor,total:value=>value.edited_count,label:'Сообщений с отметкой редактирования'},
  e7: {series:value=>value.unknown_author_count?{...value.by_actor,unknown:value.unknown_author_count}:value.by_actor,total:value=>value.total,label:'Всего эмодзи в тексте'},
  e11: {series:value=>value.by_actor,total:value=>value.count,label:'Всего отправлено стикеров'},
};
function actorField(series,key){
  if(!series)return null;
  return Object.fromEntries(Object.entries(series).map(([id,value])=>[id,value?.[key]]));
}
function actorEntries(series,actorIds,missing=null){
  return [...new Set([...actorIds,...Object.keys(series)])].map(id=>[id,Object.hasOwn(series,id)?series[id]:missing]);
}
function breakdownTable(headers,rows){
  const wrapper=node('div',undefined,'metric-table-scroll');
  const table=node('table',undefined,'metric-value-table metric-actor-table');
  const head=node('thead'), labels=node('tr'), body=node('tbody');
  for(const label of headers){const th=node('th',label);th.scope='col';labels.append(th);}
  for(const [name,...values] of rows){
    const row=node('tr'),title=node('th',name);title.scope='row';row.append(title);
    for(const value of values)row.append(node('td',value));
    body.append(row);
  }
  head.append(labels);table.append(head,body);wrapper.append(table);return wrapper;
}
function renderShares(id,metric,value,actorLabel,actorIds){
  const profile=shareMetrics[id];
  const series=profile.series(value,metric.details||{});
  if(!series)return null;
  const total=profile.total?.(value) ?? Object.values(series).reduce((sum,n)=>sum+(isPlotValue(n)?n:0),0);
  if(!isPlotValue(total))return null;
  const panel=node('section',undefined,'metric-share');
  if(!['a1','a3'].includes(id) && !profile.keepSummary)panel.append(metricFieldCard('total',total,actorLabel,profile.label,profile.unit==='seconds'?'duration':undefined));
  const rows=actorEntries(series,actorIds,profile.zeroMissing===false?null:0).map(([id,count])=>[
    actorLabel(id),isPlotValue(count)?(profile.unit==='seconds'?durationLabel(count):plotNumber.format(count)):'Нет данных',
    total>0 && isPlotValue(count)?metricPrimitive(count/total,'fraction'):'—',
  ]);
  panel.append(breakdownTable(['Отправитель',profile.unit==='seconds'?'Длительность':'Количество','Доля от общего'],rows));
  if(['c1','c2','c6','c11'].includes(id))panel.append(node('p','Группировка по отправителю записи. Доля рассчитана по доступным данным.','hint'));
  if(id==='c3' && isPlotValue(value.audio))panel.append(node('p',`Аудиофайлов отдельно: ${plotNumber.format(value.audio)}`,'hint'));
  return panel;
}
function durationLabel(seconds){
  if(seconds<60)return `${plotNumber.format(seconds)} с`;
  const minutes=Math.floor(seconds/60);
  return minutes>=60?`${Math.floor(minutes/60)} ч ${minutes%60} мин`:`${minutes} мин ${Math.floor(seconds%60)} с`;
}
function renderActorCompositions(id,series,actorLabel,actorIds){
  if(!series)return null;
  const grid=node('div',undefined,'metric-actor-charts');
  for(const [actor,data] of actorEntries(series,actorIds,{})){
    const box=node('section',undefined,'activity-chart');
    const values=id==='a7'?data:{written:data.written_words,spoken:data.spoken_words};
    box.append(node('h4',actorLabel(actor)));
    const plot=renderMetricComposition(values,id==='a7'?mediaLabel:metricLabel);
    if(plot)box.append(plot);
    else box.append(node('p','Нет данных для диаграммы.','hint'));
    grid.append(box);
  }
  return grid;
}
function localDateTime(iso){
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/.test(iso)
    ? `${iso.slice(0,10).split('-').reverse().join('.')} · ${iso.slice(11,19)}`
    : 'Дата и время неизвестны';
}
function shareLabel(count,total){
  return total>0 && isPlotValue(count)?metricPrimitive(count/total,'fraction'):'—';
}
function renderReactionShares(id,value,actorLabel,actorIds){
  const series=id==='e2'?value.by_actor_recent_events:value.by_actor;
  if(!series)return null;
  const total=Object.values(series).reduce((sum,count)=>sum+count,0);
  const unknown=id==='e2'?value.unattributed_snapshot_count:value.unknown_actor_count;
  const box=node('section',undefined,'metric-share');
  const snapshot=value.snapshot_total ?? value.snapshot_known_total;
  if(id==='e2' && isPlotValue(snapshot)){
    box.append(metricFieldCard('total',snapshot,actorLabel,value.snapshot_total==null?'Известный минимум реакций':'Всего реакций в снимке'));
  }
  box.append(metricFieldCard('total',total,actorLabel,'Реакций с подтверждённым автором'),
    breakdownTable(['Участник','Реакций','Доля среди подтверждённых'],
      actorEntries(series,actorIds,0).map(([actor,count])=>[actorLabel(actor),plotNumber.format(count),shareLabel(count,total)])));
  if(unknown>0)box.append(node('p',`Реакций из снимка без подтверждённого автора: ${plotNumber.format(unknown)}. В долях участников они не учитываются.`,'hint'));
  else box.append(node('p','Доли рассчитаны по реакциям с подтверждённым автором.','hint'));
  return box;
}
function renderPeakWindows(windows){
  if(!windows?.length)return null;
  const box=node('section',undefined,'metric-peak-windows');
  box.append(node('h4',windows.length>1?'Моменты с одинаковым максимумом':'Когда это было'));
  const list=node('ul',undefined,'metric-records');
  box.append(list);
  appendMetricPages(box,windows,({start_at:start,end_at:end})=>{
    const sameDate=start.slice(0,10)===end.slice(0,10);
    const sameOffset=start.slice(19)===end.slice(19);
    const interval=sameDate && sameOffset?`${localDateTime(start)} — ${end.slice(11,19)}`:
      `${localDateTime(start)} (${start.slice(19)}) — ${localDateTime(end)} (${end.slice(19)})`;
    list.append(node('li',interval));
  });
  return box;
}
const actorTables = {
  c5:{columns:[['Средняя длительность',row=>isPlotValue(row.mean_seconds)?durationLabel(row.mean_seconds):null],['Записей с длительностью',row=>row.known_duration_count ?? 0]]},
  c16:{columns:[['Голосовых',row=>row.voice_message ?? 0],['Всего сообщений',row=>row.message_count ?? 0],
    ['Доля голосовых',row=>row.voice_fraction==null?null:metricPrimitive(row.voice_fraction,'fraction')]],
    overall:rows=>{const voices=rows.reduce((sum,row)=>sum+row.voice_message,0), total=rows.reduce((sum,row)=>sum+row.message_count,0);return {
      voice_message:voices,message_count:total,voice_fraction:total?voices/total:null,
    };}},
  d7:{columns:[['Серий из нескольких сообщений',row=>row.multi_message_turns ?? 0],['Всего реплик',row=>row.turn_count ?? 0],
    ['Доля таких серий',row=>row.fraction==null?null:metricPrimitive(row.fraction,'fraction')]],
    overall:rows=>{const count=rows.reduce((sum,row)=>sum+row.multi_message_turns,0), total=rows.reduce((sum,row)=>sum+row.turn_count,0);return {multi_message_turns:count,turn_count:total,fraction:total?count/total:null};}},
  d15:{columns:[['В письменном тексте',row=>row.written_questions ?? 0],['В расшифровках (кандидаты)',row=>row.spoken_questions ?? 0]],
    overall:rows=>({written_questions:rows.reduce((sum,row)=>sum+row.written_questions,0),spoken_questions:rows.reduce((sum,row)=>sum+row.spoken_questions,0)})},
  d17:{columns:[['Среднее по непустым текстам',row=>row.written_nonempty_mean_chars],['Среднее по всем сообщениям',row=>row.mean_chars_all_messages]],
    overall:rows=>{const sum=key=>rows.reduce((total,row)=>total+row[key],0);return {
      written_nonempty_mean_chars:sum('nonempty_written_messages')?sum('chars')/sum('nonempty_written_messages'):null,
      mean_chars_all_messages:sum('all_messages')?sum('chars')/sum('all_messages'):null,
    };}},
  e8:{columns:[['Разных эмодзи',row=>row.length ?? 0]]},
  f7:{columns:[['Письменные',row=>row.written?.unique_normalized_forms ?? 0],['Устные',row=>row.spoken?.unique_normalized_forms ?? 0],
    ['Объединённый словарь',row=>row.combined?.unique_normalized_forms ?? 0]]},
  g13:{columns:[['Доброе утро',row=>row.morning ?? 0],['Спокойной ночи',row=>row.night ?? 0]]},
  h3:{columns:[['Известный объём, ГБ',row=>row.known_bytes==null?null:(row.known_bytes>0 && row.known_bytes<1e7?'< 0,01':plotNumber.format(row.known_bytes/1e9))],
    ['Доля известного объёма',(row,value)=>shareLabel(row.known_bytes,value.known_bytes)],
    ['Вложений без размера',row=>row.unknown_size_messages ?? 0]]},
};
function renderActorTable(id,value,actorLabel,actorIds){
  const profile=actorTables[id];
  if(!profile || !value.by_actor)return null;
  const series=id==='g13'?Object.fromEntries(
    [...new Set([...Object.keys(value.by_actor.morning),...Object.keys(value.by_actor.night)])]
      .map(actor=>[actor,{morning:value.by_actor.morning[actor],night:value.by_actor.night[actor]}])
  ):value.by_actor;
  const format=item=>typeof item==='string'?item:isPlotValue(item)?plotNumber.format(item):'—';
  const cells=row=>profile.columns.map(([,read])=>format(read(row,value)));
  const rows=actorEntries(series,actorIds,{}).map(([actor,row])=>[actorLabel(actor),...cells(row)]);
  if(profile.overall)rows.unshift(['Весь чат',...cells(profile.overall(Object.values(series)))]);
  return breakdownTable(['Участник',...profile.columns.map(([label])=>label)],rows);
}
function renderActivitySplit(id,value,actorLabel,actorIds){
  const series=value.by_actor_month ?? value.by_actor;
  if(!series || !['b1','b3','b4','b5','b10','b13'].includes(id))return null;
  if(id==='b10')return breakdownTable(['Отправитель','В будни','В выходные'],actorEntries(series,actorIds,{}).map(([actor,row])=>[
    actorLabel(actor),plotNumber.format(row.weekdays ?? 0),plotNumber.format(row.weekend ?? 0),
  ]));
  const details=node('details',undefined,'metric-breakdown');
  details.append(node('summary','Графики по участникам'));
  details.addEventListener('toggle',()=>{
    if(!details.open || details.children.length>1)return;
    const grid=node('div',undefined,'metric-actor-charts');
    const kind={b1:'by_hour',b3:'by_month',b4:'average_per_covered_day',b13:'by_month'}[id];
    for(const [actor,counts] of actorEntries(series,actorIds,{})){
      const section=node('section',undefined,'activity-chart');
      const labels=Object.fromEntries(Object.entries(counts).map(([key,count])=>[calendarLabel(id,key),count]));
      const plot=id==='b5'?renderMetricComposition(labels):renderMetricPlot(kind,labels);
      section.append(node('h4',actorLabel(actor)),plot || node('p','Нет датированных сообщений.','hint'));
      grid.append(section);
    }
    details.append(grid);
  });
  return details;
}
function renderSenderRankings(series,actorLabel,actorIds){
  const grid=node('div',undefined,'metric-actor-charts');
  for(const [actor,items] of actorEntries(series,actorIds,[])){
    const part=node('section',undefined,'activity-chart');
    part.append(node('h4',actorLabel(actor)),renderMetricRanking(items,actorLabel));
    grid.append(part);
  }
  return grid;
}
function appendMetricBreakdown(box,id,value,actorLabel,actorIds){
  const activity=renderActivitySplit(id,value,actorLabel,actorIds);
  if(activity)box.append(activity);
  if(id==='b2' && value.by_date_actor){
    const records=node('div');
    appendMetricPages(records,Object.entries(value.by_date_actor),([date,counts])=>{
      records.append(node('h4',date),breakdownTable(['Отправитель','Сообщений','Доля за день'],
        actorEntries(counts,actorIds,0).map(([actor,count])=>[actorLabel(actor),plotNumber.format(count),shareLabel(count,value.count)])));
    });
    box.append(records);
  }

  if(id==='d3' && value.by_actor){
    const rows=actorEntries(value.by_actor,actorIds,{observations:0}).map(([actor,row])=>[
      actorLabel(actor),isPlotValue(row.median_seconds)?durationLabel(row.median_seconds):'Нет данных',
      plotNumber.format(row.observations),shareLabel(row.observations,value.observations),
    ]);
    box.append(breakdownTable(['Кто ответил','Медиана','Ответов','Доля всех ответов'],rows));
  }
  if(id==='d4' && value.by_actor){
    const rows=actorEntries(value.by_actor,actorIds,{fast_count:0,eligible_count:0}).map(([actor,row])=>[
      actorLabel(actor),`${plotNumber.format(row.fast_count)} из ${plotNumber.format(row.eligible_count)}`,
      shareLabel(row.fast_count,row.eligible_count),shareLabel(row.fast_count,value.fast_count),
    ]);
    box.append(breakdownTable(['Кто ответил','Быстрых ответов','Доля своих ответов','Доля всех быстрых'],rows),
      node('p','Быстрый ответ — меньше 60 секунд. В третьем столбце знаменатель свой для каждого участника.','hint'));
  }
  if(id==='d10'){
    const windows=renderPeakWindows(value.winners?.filter(row=>row.start_at && row.end_at));
    if(windows)box.append(windows);
  }
  if(id==='e9' && value.winners?.length){
    const section=node('section');
    section.append(node('h4','Сообщения с наибольшим числом эмодзи'));
    const list=node('ul',undefined,'metric-records');
    section.append(list);
    appendMetricPages(section,value.winners,row=>{
      list.append(node('li',`ID ${row.message_id} · ${localDateTime(row.timestamp)} · ${actorLabel(row.actor_id)}`));
    });
    box.append(section);
  }
  if(id==='a6' && value.by_actor){
    const format=n=>isPlotValue(n)?plotNumber.format(n):'Нет данных';
    const rows=actorEntries(value.by_actor,actorIds,{}).map(([actor,row])=>[
      actorLabel(actor),format(row.messages_per_covered_day),format(row.messages_per_active_day),
    ]);
    const title=value.covered_days===value.observed_days?'На день расчёта':'На день покрытия';
    box.append(breakdownTable(['Отправитель',title,'На активный день чата'],rows),
      node('p',`Для всех отправителей используются одни и те же знаменатели: дней расчёта — ${value.covered_days}, активных дней чата — ${value.observed_days}.`,'hint'));
  }
  if(id==='a7' || id==='a8'){
    const plots=renderActorCompositions(id,value.by_actor,actorLabel,actorIds);
    if(plots)box.append(plots);
  }
  if(id==='c7' && value.by_actor_words_per_minute){
    const rows=actorEntries(value.by_actor_words_per_minute,actorIds).map(([actor,speed])=>[
      actorLabel(actor),isPlotValue(speed)?plotNumber.format(speed):'Нет данных',
    ]);
    box.append(breakdownTable(['Отправитель','Слов в минуту'],rows),
      node('p','Сумма слов делится на суммарную длительность тех же записей с расшифровкой. Результат отнесён к отправителю записи.','hint'));
  }
  if(id==='b14'){
    const windows=renderPeakWindows(value.peak_windows);
    if(windows)box.append(windows);
  }
}
function renderMetricValue(id,metric,options={}){
  const actorLabel=options.actorLabel || String, actorIds=options.actorIds || [];
  const box=node('div',undefined,'metric-value'),value=calendarDisplayValue(id,metric.value),profile=metricPresentationProfile(id);
  if(value===null || value===undefined || typeof value!=='object'){
    let display=metricPrimitive(value,metric.units==='seconds'?'seconds':metric.units==='fraction'?'fraction':metric.units==='percent'?'percent_value':'');
    if(typeof value==='number' && Number.isFinite(value)){
      if(id==='c1' && metric.units==='hours')display=metricPrimitive(value*3600,'seconds');
      else if(['candidates','candidate_meetings','referenced_messages'].includes(metric.units))display=`${{candidates:'Кандидатов',candidate_meetings:'Предположительных встреч',referenced_messages:'Сообщений с упоминанием'}[metric.units]}: ${display}`;
      else if(metric.units && !['seconds','fraction','percent'].includes(metric.units))display+=` ${unitsLabel(metric.units)}`;
    }
    box.append(node('div',display,'metric-primary-number'));
    if(['a1','a3'].includes(id) && isPlotValue(value)){
      const shares=renderShares(id,metric,value,actorLabel,actorIds);
      if(shares)box.append(shares);
    }
    if(id==='a10' && metric.details?.period_days){
      const {period_days,period_start_date,period_last_date,active_fraction,period_complete}=metric.details;
      box.append(node('p',`Из ${period_days} календарных дней · ${metricPrimitive(active_fraction,'fraction')}`),
        node('p',`${period_start_date} — ${period_last_date} включительно.`,'hint'));
      if(metric.details.active_days_by_actor){
        const rows=actorEntries(metric.details.active_days_by_actor,actorIds,0).map(([actor,days])=>[
          actorLabel(actor),plotNumber.format(days),shareLabel(days,period_days),
        ]);
        box.append(breakdownTable(['Отправитель','Дней с сообщениями','Доля календарных дней'],rows),
          node('p','День может учитываться у обоих участников.','hint'));
      }
      if(!period_complete)box.append(node('p','Доля отражает дни с сообщениями в выгрузке. Полнота переписки за весь интервал не подтверждена.','hint'));
    }
    return box;
  }
  if(!profile){box.append(renderMetricPart(value,'',actorLabel,20));return box;}
  const shares=Object.hasOwn(shareMetrics,id)?renderShares(id,metric,value,actorLabel,actorIds):null;
  const reactions=['e2','e5'].includes(id)?renderReactionShares(id,value,actorLabel,actorIds):null;
  const actorTable=renderActorTable(id,value,actorLabel,actorIds);
  if((shares && !shareMetrics[id].keepSummary) || reactions){
    box.append(shares || reactions);
  }else if(profile.type==='distribution'){
    const section=node('section',undefined,'metric-distribution');
    if(Array.isArray(value.leaders) && value.leaders.length){
      const leaders=node('div',undefined,'metric-distribution-leaders');
      const chips=node('div');
      leaders.append(node('span','Пик','hint'),chips);
      appendMetricPages(leaders,value.leaders,leader=>chips.append(node('span',String(leader),'metric-distribution-leader')));
      section.append(leaders);
    }
    if(id==='b10'){
      for(const [field,label] of [['count','Количество сообщений'],['covered_days','Покрытых дней'],['average','Среднее за день покрытия']]){
        const values={};for(const key of profile.fields)if(value[key] && Object.hasOwn(value[key],field))values[key]=value[key][field];
        section.append(node('p',label),renderMetricPart(values,'comparison'));
      }
    }
    else for(const key of id==='b4'?['average_per_covered_day']:profile.fields){
      if(value[key]===undefined)continue;
      const plot=id==='b5'?renderMetricComposition(value[key]):renderMetricPlot(key,value[key]);
      section.append(node('p',metricLabel(key)),plot ? plotDetails(value[key],key,plot,actorLabel) : renderMetricPart(value[key],key,actorLabel));
    }
    box.append(section);
  }else if(profile.type==='lexical'){
    const content=id==='f20' && value.overall!==undefined?value.overall:value;
    const section=node('section',undefined,'metric-ranking');
    const ranks=id==='f2'?value:id==='f20'?value.by_actor:metric.details?.by_actor;
    if(id==='f2')section.append(renderSenderRankings(value,actorLabel,actorIds));
    else if(id==='f7'){
      const totals={written:value.written,spoken:value.spoken,combined:value.combined,unique_lemmas:value.unique_lemmas};
      section.append(renderMetricPart(totals,'',actorLabel));
    }else{
      section.append(Array.isArray(content)?renderMetricRanking(content,actorLabel):renderMetricPart(content,['g2','g9'].includes(id)?'by_actor':'',actorLabel));
      if(['f1','f20','g7'].includes(id) && ranks)section.append(renderSenderRankings(ranks,actorLabel,actorIds));
    }
    box.append(section);
  }else if(profile.type==='ranking'){
    const section=node('section',undefined,'metric-ranking');
    const top=value[profile.fields[0]] ?? value;
    if(['e1','e6','h6'].includes(id))section.append(node('h4','Весь чат'));
    if(['e10','e13'].includes(id) && isPlotValue(value.total)){
      section.append(metricFieldCard('total',value.total,actorLabel,id==='e10'?'Отправок стикеров в чате':'Отправок GIF в чате'));
      if(value.by_actor){
        const rows=actorEntries(value.by_actor,actorIds,{}).map(([actor,row])=>[
          actorLabel(actor),plotNumber.format(row.total ?? 0),shareLabel(row.total ?? 0,value.total),
          plotNumber.format(row.known_identity_sends ?? 0),
        ]);
        section.append(breakdownTable(['Отправитель','Отправок','Доля в чате','Файл опознан*'],rows),
          node('p','* Отправки, для которых удалось определить файл. Топ показывает до 10 позиций для каждого участника.','hint'));
      }
    }
    if(id==='e12' && !top.length){
      section.append(node('p',value.unknown_pack_sends?'В выгрузке нет ID или названий наборов. По файлам отдельных стикеров нельзя определить набор.':'В выбранном срезе нет отправленных стикеров.','hint'));
    }else if(['e10','e13'].includes(id) && !top.length){
      section.append(node('p',value.unknown_identity_sends?'Топ недоступен без оригиналов файлов или стабильных ID. Ниже доступны примеры из выгрузки.':'В выбранном срезе нет отправок.','hint'));
    }else if(!options.mediaRanked || !['e10','e13'].includes(id)){
      section.append(renderMetricRanking(top,actorLabel));
    }
    if(id==='e12' && value.unknown_pack_sends>0){
      section.append(node('p',`Отправок без данных о наборе: ${plotNumber.format(value.unknown_pack_sends)}.`,'hint'));
    }
    if(['e10','e13'].includes(id) && value.unknown_identity_sends>0){
      section.append(node('p',`Отправок без подтверждённой идентичности: ${plotNumber.format(value.unknown_identity_sends)}.`,'hint'));
    }
    if(['e1','e6','h6'].includes(id) && value.by_actor){
      if(id==='e1')section.append(node('p','Топы участников включают только реакции с подтверждённым автором.','hint'));
      section.append(renderSenderRankings(value.by_actor,actorLabel,actorIds));
    }
    box.append(section);
  }else if(profile.type==='actors'){
    const section=node('section',undefined,'metric-actors');
    const plot=id==='a2'?renderMetricComposition(value.counts,actorLabel):id==='a7'?renderMetricComposition(value.by_type,mediaLabel):null;
    const field=id==='a2'?'by_actor_percent':id==='a7'?'by_type':'by_actor';
    const values=id==='a7'?(value.by_type ?? value):(value.by_actor ?? value);
    if(id==='a7')section.append(node('h4','Весь чат'));
    if(!actorTable)section.append(plot ? plotDetails(values,field,plot,actorLabel) : renderMetricPart(values,field,actorLabel));
    box.append(section);
  }else{
    const section=node('section',undefined,profile.type==='record'?'metric-record':'metric-stats');let found=false;
    for(const key of profile.fields)if(Object.hasOwn(value,key)){found=true;section.append(metricFieldCard(key,value[key],actorLabel,metricLabel(key),id==='a9' && key==='leaders'?'actor_leaders':id==='d3' && key==='median_seconds'?'duration':key));}
    if(!found)section.append(renderMetricPart(value,'',actorLabel));
    if(id==='a8'){
      const plot=renderMetricComposition({written:value.written_words,spoken:value.spoken_words},metricLabel);
      if(plot)box.append(node('h4','Весь чат','metric-chart-title'),plot);
    }
    box.append(section);
    if(['b6','b9','c6','d4'].includes(id)){
      const ratio=renderRatio(id==='c6'?value.asr_coverage_fraction:value.fraction);
      if(ratio)box.append(ratio);
    }
  }
  if(shares && shareMetrics[id].keepSummary)box.append(shares);
  if(actorTable)box.append(actorTable);
  appendMetricBreakdown(box,id,value,actorLabel,actorIds);
  const detail=node('details',undefined,'metric-breakdown');detail.append(node('summary','Все поля результата'));let loaded=false;detail.addEventListener('toggle',()=>{if(detail.open && !loaded){loaded=true;detail.append(renderMetricPart(value,['f2','g2','g9'].includes(id)?'dynamic':['a9','c2'].includes(id)?'actor_record':'',actorLabel));}});box.append(detail);
  if(id==='i10')box.append(node('p','Упоминания мест найдены по словарю; координаты и посещения не подтверждены.','hint'));
  return box;
}
const metricStatusLabels={computed:'Рассчитано',partial:'Частично',unavailable:'Недоступно',not_applicable:'Неприменимо',deferred:'Отложено',error:'Ошибка'};
const metricWarningLabels={
  'Complete declared coverage of the configured analysis period is unknown or incomplete for one or more chats.':'Полное покрытие выбранного периода неизвестно или неполно для одного или нескольких чатов.',
  'Declared complete day coverage unavailable; covered-day rate uses observed active dates only.':'Полное покрытие дней не подтверждено; среднее рассчитано только по наблюдаемым активным датам.',
  'Month completeness is unknown; no partial month is inferred as complete.':'Полнота месяцев неизвестна; неполные месяцы не считаются полными.'
};
Object.assign(metricWarningLabels,{
  'surface forms; minimum comparison sample may be unmet':'Сравниваются формы слов; минимальный объём выборки может быть не достигнут.',
  'only supplied vocative dictionary candidates':'Обращения определяются только по предоставленному словарю.',
  'surface dictionary heuristic; contextual uses may be false positives':'Словарные совпадения могут быть ошибочными в контексте.',
  'repeated-letter runs are observable; repeated syllables are not inferred':'Учитываются повторяющиеся буквы, повтор слогов не определяется.',
  'Latin-script tokens are only language candidates unless in supplied dictionary':'Латиница не определяет язык без совпадения со словарём.',
  'only observed months are listed; incomplete month coverage remains unknown':'Показаны наблюдаемые месяцы; их полнота неизвестна.',
  'word cloud data only; no rendering':'Подготовлены данные для облака слов; изображение не создаётся.',
  'fixed whole-token phrase matcher; variants may be missed':'Поиск точных сочетаний может пропускать варианты.',
  'dictionary candidates require human context review':'Словарные кандидаты требуют проверки контекста человеком.',
  'formula is punctuation + emoji clusters + caps tokens + repeated-letter groups; not emotion':'Показатель учитывает знаки и формы текста, но не измеряет эмоции.',
  'no borrowing candidates reported without confirmed coverage':'Без подтверждённого покрытия кандидаты заимствования не выводятся.',
  'candidate sequence is not proof of borrowing':'Последовательность употреблений не доказывает заимствование.',
  'complete-month coverage applied':'Учтены только месяцы с подтверждённым полным покрытием.',
  'explicitly deferred by METRICS_DEFINITIONS.md':'Расчёт показателя отложен.',
  'text markers are not evidence of actual laughter':'Текстовые маркеры не доказывают реальный смех.',
  'dictionary/regex textual marker heuristic':'Текстовые маркеры определяются приближённо по словарю и шаблонам.',
  'textual marker only':'Учитывается только текстовый маркер.',
  'not a measure of humor':'Показатель не измеряет чувство юмора.',
  'textual marker heuristic':'Текстовые маркеры определяются приближённо.',
  'explicit dictionary match; idiomatic/context false positives are possible':'Словарные совпадения могут ошибаться из-за контекста и устойчивых выражений.',
  'dictionary matcher only; verify false positives and inflections':'Словарные совпадения и склонения требуют проверки.',
  'supplied profanity dictionary may be incomplete':'Предоставленный словарь ненормативной лексики может быть неполным.',
  'no reviewed person alias dictionary supplied':'Проверенный словарь имён и псевдонимов не предоставлен.',
  'no reviewed place alias dictionary supplied':'Проверенный словарь названий мест не предоставлен.',
  'No observed response for this sender or month.':'Для этого отправителя или месяца ответов не наблюдалось.',
  'Responses are selected from the full chat and attributed to the responding sender.':'Ответы выбираются из всего чата и относятся к ответившему отправителю.',
  'Question detection is a lexical heuristic; spoken punctuation is not reliable evidence.':'Вопросы определяются приближённо; пунктуация расшифровок ненадёжна.',
  'An absent edit marker does not prove the message was never edited.':'Отсутствие отметки не доказывает, что сообщение не редактировалось.',
  'Common emoji sequences are counted; unsupported Unicode emoji sequences may be missed or split.':'Сложные последовательности эмодзи могут быть пропущены или разделены.',
  'Reactions are export-time snapshot tallies, not a complete event history.':'Реакции отражают снимок на момент экспорта, а не полную историю.',
  'Recent identified actors are details of snapshot tallies and are not added to snapshot_count.':'Известные авторы недавних реакций входят в снимок и повторно не прибавляются.',
  'Some reaction records lack a dated, attributed event or second-level precision.':'Для некоторых реакций неизвестны автор, дата или точность до секунды.',
  'surface-normalized forms; Russian lemmatization is not bundled':'Слова нормализованы по форме, но не приведены к начальной форме.',
  'surface-normalized forms, not lemmatized':'Слова нормализованы по форме, но не приведены к начальной форме.',
  'ngrams use surface forms, not lemmata':'Сочетания используют формы слов, а не их начальные формы.',
  'unique lemmas unavailable without a morphology resource':'Начальные формы недоступны без морфологического словаря.',
  'dictionary matching only; no NER or inflection resolution':'Используется только словарь; контекст и склонения могут распознаваться неверно.',
  'No profanity lexicon was supplied; counts are unknown, not zero.':'Словарь ненормативной лексики не задан; количество неизвестно.',
  'This metric belongs to a deferred analytics level.':'Расчёт показателя отложен.',
  'No implementation is registered for this metric yet.':'Расчёт показателя пока недоступен.'
});
function renderMetricContext(metric){
 const box=node('div',undefined,'metric-context');
 const shown=new Set();for(const warning of metric.warnings||[]) {if(warning==='Complete declared coverage of the configured analysis period is unknown or incomplete for one or more chats.')continue;const missing=/^(\d+) speech media item\(s\) have no completed non-empty ASR\.$/.exec(warning);const translated=metricWarningLabels[warning] || (missing?`Записей без завершённой непустой расшифровки: ${missing[1]}.`:'Есть ограничение расчёта; подробности доступны в экспорте.');if(!shown.has(translated)){shown.add(translated);box.append(node('p',translated,'metric-value-status'));}} return box;
}

const definitions={"a1": "N физических пользовательских сообщений, без служебных; по авторам и типам.", "a2": "N автора / N всех сообщений × 100; неизвестных авторов показать отдельно.", "a3": "Число токенов W+S; по автору и каналу; правила WORD.", "a4": "Число Unicode code points письменного авторского текста включая пробелы, без ASR; отдельно без пробелов.", "a5": "a3 / 250 условных слов на страницу; отдельно W/S; не реальное издание.", "a6": "N / число покрытых календарных дней; отдельно N / a10.", "a7": "Группировка по одному основному media_type; неизвестный тип отдельный.", "a8": "W/(W+S), S/(W+S); неполное ASR — partial.", "a9": "Максимум W+S по автору; при равенстве все лидеры.", "a10": "Число локальных дат с хотя бы одним сообщением.", "b1": "Гистограмма 24 часов; максимум, все ничьи.", "b2": "Максимум N по локальной дате; ID сообщений дня.", "b3": "Максимум N по YYYY-MM; неполные месяцы помечать.", "b4": "Максимум N по дню недели; дополнительно среднее на покрытый день.", "b5": "N по календарному сезону (дек–фев, мар–май, июн–авг, сен–ноя); число покрытых дней.", "b6": "N и N/N датированных сообщений с 00:00 до 06:00, по авторам.", "b7": "Ночные N и доля автора среди ночных; отдельно доля от его N.", "b8": "Максимальное локальное время в [00:00,06:00); дата, автор, ID; не последнее по календарю.", "b9": "N и доля [06:00,12:00), по авторам.", "b10": "N будней/число покрытых будней и N выходных/число покрытых выходных.", "b11": "Максимум N на скользящем окне из 7 покрытых календарных дней.", "b12": "N для каждой даты покрытия, нули только для известных дней.", "b13": "N по календарным месяцам, по авторам; неполные месяцы явно.", "b14": "Максимум N за скользящее окно [t,t+3600s); границы и ID.", "c1": "Сумма известных duration_seconds голосовых и аудио; секунды/3600; кружки отдельно.", "c2": "c1 по отправителю; не идентификация спикера.", "c3": "N voice_message всего/по автору; audio отдельно.", "c4": "Максимум duration_seconds voice_message; автор, ID, локальный файл.", "c5": "Сумма длительностей / N голосовых с известной длительностью по автору.", "c6": "S по completed ASR; по voice/audio/video_message/video и автору; покрытие.", "c7": "60 × S / сумма длительностей тех же распознанных записей; слов/мин, не скорость артикуляции.", "c8": "Максимум c1 по дате отправки; длительность относится к дате сообщения.", "c10": "N video_message по авторам и всего.", "c11": "Сумма доступных длительностей video_message.", "c16": "Доля voice_message от N автора; дополнительно audio и кружки раздельно.", "c17": "Максимум последовательных voice_message одного автора внутри сессии, прерывается другим типом/автором.", "d1": "Первый автор сессии по SESSION; первая пограничная сессия отдельно.", "d2": "Последний автор завершённой сессии; правая граница отдельно.", "d3": "Медиана RESP по отвечающему, отдельно implicit/explicit/reaction и общий дедуп.", "d4": "RESP с задержкой <60с / все валидные RESP; точность времени обязательна.", "d5": "Максимум валидных RESP; поздние отдельно; исходный и ответный ID.", "d6": "Максимум N последовательных сообщений одного автора внутри сессии.", "d7": "Доля реплик из ≥2 сообщений по автору; дополнительно распределение длины.", "d8": "N сессий по SESSION; неполные крайние отдельно.", "d9": "Максимум last-first среди сессий, начало/конец и N.", "d10": "Максимум N сессии; время, авторы, ID.", "d11": "Максимум последовательных покрытых календарных дней с N>0.", "d12": "Максимум интервала между соседними сообщениями внутри покрытия; крайние интервалы отдельно.", "d13": "Автор первого сообщения после паузы ≥24ч; не первое сообщение выгрузки.", "d14": "N с reply_to_message_id; разрешённые ссылки отдельно от отсутствующих целей.", "d15": "Эвристика вопросительных предложений и маркеров, W/S отдельно; не считать ASR вопросительный знак надёжным.", "d16": "Максимум символов авторского W; дополнительно слов по WORD; показать оригинал.", "d17": "a4 / N собственных непустых письменных сообщений автора; отдельно длина на все сообщения.", "d18": "N с валидным edited/edited_unixtime по авторам; отсутствие поля не доказывает историю изменений.", "d19": "Пары разноавторских сообщений в интервале ≤5с; дополнительно число уникальных сообщений; seconds required.", "e1": "Топ reaction key по snapshot count на сообщениях периода; custom ID отдельно.", "e2": "Суммарный snapshot count; персонально только подтверждённые actor records, неизвестные отдельно.", "e3": "Мода reaction key среди подтверждённых реакций автора; покрытие.", "e5": "N подтверждённых реакций по автору; неизвестные не распределять.", "e6": "Топ Unicode emoji grapheme clusters в W, не reactions и не sticker_emoji.", "e7": "N распознанных emoji clusters в авторском W по авторам.", "e8": "Число различных кластеров из e7, варианты сохранять.", "e9": "Максимум e7 на сообщение; это число эмодзи, не измерение эмоций.", "e10": "Топ отправок sticker по стабильному ID/хешу байтов; emoji не идентификатор; локальный preview.", "e11": "N sticker всего/по автору.", "e12": "Топ pack ID/name если явное надёжное поле; иначе unavailable.", "e13": "Топ animation/GIF по стабильному ID или SHA256; отсутствие файла — unknown.", "e14": "Минимум неотрицательной задержки target→датированная реакция другого автора; отдельно RESP.", "e15": "Сравнить частоты reaction key по чатам, минимум наблюдений и покрытие; отложено.", "f1": "Топ лемм после стоп-слов, W/S/combined; исходные формы и примеры.", "f2": "f1 по автору; абсолютные и на 1000 слов.", "f3": "Леммы с повышенной нормированной частотой относительно второго автора, минимум употреблений; сглаживание.", "f4": "Отношение нормированной частоты леммы к другим чатам с минимумом наблюдений; отложено.", "f5": "N-граммы 2–5 токенов внутри одного предложения сообщения/канала; без склейки сообщений.", "f6": "Подборка выражений/прозвищ со свидетельствами и объяснением; автоматически не утверждать.", "f7": "Число различных нормализованных форм, отдельно лемм; W/S.", "f8": "Кандидаты: раннее употребление A, затем устойчивый рост частоты у B; не доказательство заимствования.", "f9": "Максимум длины буквенного токена, без URL/технических строк, с ID.", "f10": "Словарь/локальная не-LLM NER, нормализация склонений, неоднозначное отдельно; partial.", "f11": "Словарь имён/псевдонимов и маркеры обращения; кандидаты с контекстом, не все упоминания.", "f12": "Версионированный словарь и контекстные правила; количество/1000 W/S.", "f15": "Максимум повторов одной буквы подряд в токене W; повторяющиеся слоги отдельно.", "f16": "Латинские буквенные токены, отдельно словарно подтверждённые английские; исключить URLs/код.", "f17": "Топ нормализованных целых коротких реплик/предложений и повторов, W/S отдельно.", "f18": "f1 по YYYY-MM, N и нормированная частота; покрытие.", "f20": "Данные лемма→частота f1, общие и отдельно авторы/каналы; без UI на этапе ядра.", "g1": "Словарь лемм и аккуратные шаблоны, W/S отдельно; контекст и ложные совпадения.", "g2": "g1 по автору, абсолютные и на 1000 слов соответствующего канала.", "g3": "Топ мат-лемм/семейств с трассировкой исходных форм.", "g4": "Максимум g1 по дате отправки.", "g5": "Максимум g1 на сообщение, W/S отдельно, ID и оригинальный текст.", "g6": "Число групп текстовых маркеров смеха; W/S раздельно, не реальный смех.", "g7": "Топ групп ахах/хаха/лол и иных маркеров по словарю.", "g8": "Максимум длины непрерывной группы маркеров W, ID.", "g9": "g6 по авторам и на 1000 слов; не чувство юмора.", "g10": "Максимум g6 по календарной дате.", "g11": "Словарь явных форм спасибо/благодарю и вариантов; количество групп, W/S.", "g12": "Явные шаблоны извини/прости/извиняюсь; исключать известные ложные случаи.", "g13": "Две категории по словарю фраз; группы, по авторам W/S.", "g14": "Топ кандидатов по словарю и шаблонам явных комплиментов; контекст для проверки.", "g15": "Ранжировать по наблюдаемым капсу, повтору букв, ! и эмодзи; раздельные компоненты, W только.", "h1": "N сообщений с photo; по авторам; альбом может содержать несколько сообщений.", "h2": "N video_file/video, исключить video_message и GIF.", "h3": "Сумма известных размеров вложений по отправкам, байты/10^9; coverage, не размер архива.", "h4": "N явно forward-marked, включая собственные/чужие/unknown; по авторам.", "h5": "N URL occurrences из entities и текста, дедуп по span; авторский и пересланный отдельно.", "h6": "Топ нормализованных hostname с IDNA/нижним регистром; www отдельно нормализовать.", "h11": "N document/file, группировать по расширению/MIME, исключив выделенные media types.", "h13": "Максимум числа отправок с вложениями по дате, разбивка типов.", "h14": "Топ SHA256 доступных файлов среди forward-marked; повторные отправки без forward отдельно.", "i1": "Отложено: смысловые кластеры с частотой и ID, не лексический топ.", "i2": "Отложено: тематическое распределение по месяцам и доказательства.", "i3": "Отложено: отбор сессий с цитатами и датами, ручная проверка.", "i4": "Отложено: события с датами, подтверждением и контекстом.", "i7": "Отложено: дословные цитаты, ID, автор, дата, проверка ASR.", "i8": "Отложено: одна или несколько проверяемых цитат; пустой месяц не выдумывать.", "i9": "Не-LLM NER/словарь, количество упоминаний, разрешение псевдонимов только по карте; partial.", "i10": "Не-LLM NER/словарь геонимов, частоты и контекст, омонимия; partial.", "i14": "Отложено: редкие тематические кластеры, примеры; межчатовое сравнение L4.", "i15": "Отложено: субъективные кандидаты из реальных диалогов, проверка владельцем.", "i16": "Отложено: реальные поддерживающие высказывания, без оценки личности.", "i23": "Самое раннее валидное сообщение в окне; ID, контекст, равенства явно.", "i24": "Отложено: пять реальных цитат, без реконструкции.", "i25": "Отложено: оригинальное творческое название с объяснением на основе доказательств, не факт.", "j1": "Отложено: рейтинг a1 по сопоставимым чатам.", "j2": "Отложено: рейтинг c1, coverage и одинаковые типы.", "j3": "Отложено: рейтинг a10, одинаковое окно и coverage.", "j4": "Отложено: рейтинг b6, N и доля отдельными рядами.", "j5": "Отложено: e2, snapshot и покрытие сопоставимы.", "j6": "Отложено: e11/GIF как proxy; мемы требуют определения и L3.", "j7": "Отложено: d3 owner, минимальная выборка и одинаковая RESP методика.", "j8": "Отложено: L3 темы, сравнительная частота и доказательства.", "j9": "Отложено: нормированные лексические показатели одного owner в разных чатах.", "j10": "Отложено: сравнимые показатели, ранги/перцентили, минимум данных, ручной выбор."};
const deferred=new Set('i1 i2 i3 i4 i7 i8 i14 i15 i16 i24 i25 f6 e15 f4 j1 j2 j3 j4 j5 j6 j7 j8 j9 j10'.split(' '));
definitions.a2='Число сообщений каждого участника делится на общее число сообщений чата; неизвестные авторы показаны отдельно.';
definitions.a9='Сравниваются суммы написанных слов и слов из завершённых расшифровок для каждого отправителя; при равенстве показываются все лидеры.';
definitions.b4='Сообщения группируются по дням недели; лидируют дни с наибольшим средним числом сообщений на покрытый день.';
definitions.d4='Доля ответов с задержкой менее минуты среди всех подходящих ответов; требуется точное время.';
definitions.d11='Наибольшее число последовательных покрытых дней, в каждом из которых есть хотя бы одно сообщение.';
Object.assign(definitions,{
 b2:'Наибольшее количество сообщений за местную календарную дату; все равные даты.',
 d9:'Наибольшая длительность разговора от первого до последнего сообщения; равные результаты показаны вместе.',
 d10:'Наибольшее количество сообщений в одном разговоре, его время и участники.',
 d19:'Пары сообщений разных авторов с разницей не более пяти секунд; отдельно число уникальных сообщений.',
 e10:'Рейтинг отправленных стикеров по известной идентичности файла; одинаковый значок не доказывает идентичность.',
 e11:'Количество отправленных стикеров всего и по участникам.',
 e12:'Рейтинг наборов стикеров с известной идентичностью; неизвестные наборы учитываются отдельно.',
 e14:'Наименьшая известная задержка между сообщением и датированной реакцией другого участника.',
 f9:'Самое длинное слово по числу букв без ссылок и технических строк.',
 g5:'Наибольшее число словарных совпадений ненормативной лексики в одном сообщении.',
 g8:'Наибольшая длина непрерывной группы текстовых маркеров смеха.',
 h1:'Количество сообщений с фотографиями по авторам; альбом может состоять из нескольких сообщений.',
 h6:'Рейтинг нормализованных доменов отправленных ссылок.',
 h11:'Количество документов по типу и расширению, без отдельно выделенных типов медиа.',
 i23:'Самое раннее сообщение с известной датой в выбранном периоде; равные результаты показаны вместе.',
 a4:'Число символов письменного авторского текста; отдельно с пробелами и без пробельных символов.',
 a7:'Количество сообщений по основному типу; неизвестный тип учитывается отдельно.',
 b3:'Количество сообщений по месяцам; показаны все месяцы с максимальным числом.',
 b8:'Самое позднее местное время сообщения с полуночи до шести утра, соответствующие даты и авторы.',
 b14:'Максимум сообщений в скользящем часовом окне.',
 c1:'Сумма известных длительностей голосовых сообщений и аудио; длительность видеокружков показана отдельно.',
 c3:'Количество голосовых сообщений; аудио учитывается отдельно.',
 c4:'Наибольшая известная длительность голосового сообщения и все равные результаты.',
 c10:'Количество видеокружков всего и по отправителям.',
 c11:'Сумма известных длительностей видеокружков; записи без известной длительности показаны отдельно.',
 c16:'Доля голосовых сообщений среди сообщений каждого отправителя; аудио и видеокружки отдельно.',
 c17:'Самая длинная последовательность голосовых сообщений одного отправителя внутри разговора.',
 d14:'Количество сообщений со ссылкой на другое сообщение; найденные и отсутствующие цели учитываются отдельно.',
 d18:'Количество сообщений с отметкой редактирования по авторам; отсутствие отметки не доказывает отсутствие изменений.',
 e1:'Рейтинг видов реакций по количеству в снимке на момент экспорта.',
 e2:'Общее число реакций в снимке; известные недавние авторы показаны отдельно и не прибавляются повторно.',
 e3:'Наиболее частые виды среди известных недавних реакций каждого участника.',
 e6:'Рейтинг распознанных эмодзи в авторском письменном тексте, без реакций и стикеров.',
 e13:'Рейтинг анимаций по доступной идентичности файла; неизвестные идентичности учитываются отдельно.',
 f18:'Частоты слов по наблюдаемым месяцам и авторам; полнота месяцев может быть неизвестна.',
 h2:'Количество обычных видео, отдельно от видеокружков и анимаций.',
 h3:'Сумма известных размеров отправленных вложений в десятичных гигабайтах; неизвестные размеры показаны отдельно.',
 h4:'Количество сообщений с отметкой пересылки, включая собственные, чужие и неизвестного происхождения.',
 h5:'Количество вхождений ссылок в тексте и разметке; повторное описание одного вхождения не удваивается.',
 h14:'Рейтинг повторных отправок пересланных файлов с известным содержимым; файлы без известной идентичности отдельно.',
 i9:'Упоминания людей определяются по предоставленному словарю; результаты требуют проверки контекста.',
 i10:'Упоминания мест определяются по предоставленному словарю; результаты требуют проверки контекста.',
 c6:'Считаются слова из завершённых непустых расшифровок подходящих записей, кроме чужих и неизвестных пересылок. Доля показывает число таких записей среди всех речевых медиа; отправитель записи не обязательно говорящий.',
 c7:'Слова в подходящих завершённых расшифровках с известной длительностью делятся на суммарную длительность тех же записей и пересчитываются на минуту. Отправитель записи не обязательно говорящий.',
 d3:'Медиана задержек выбранных ответов; отдельно показаны обычные реплики, явные ответы и датированные реакции. Выбор ответа учитывает обе стороны чата.',
 d4:'Число выбранных ответов быстрее минуты делится на число всех подходящих выбранных ответов. Выбор учитывает обе стороны чата.',
 d5:'Наибольшая задержка среди выбранных подходящих ответов, включая все равные результаты; поздние исключения показаны отдельно.',
 e7:'Число распознанных эмодзи в авторском письменном тексте, отдельно по авторам и для неизвестного автора. Сложные последовательности могут распознаваться неполно.',
 f1:'Рейтинг нормализованных форм слов в выбранном текстовом канале с заданными порогом и длиной рейтинга. Начальные формы слов не определяются.',
 f2:'Рейтинги нормализованных форм слов отдельно по авторам; частота на тысячу делится на число слов соответствующего автора в выбранном канале. Начальные формы не определяются.',
 f10:'Упоминания ищутся по предоставленному словарю имён и псевдонимов; без словаря расчёт недоступен, совпадения требуют проверки.',
 f12:'Совпадения со словарём слов-паразитов в выбранном канале; частота на тысячу использует все слова этого канала. Контекст может менять смысл.',
 f16:'Отдельно подсчитываются слова с латинскими буквами и совпадения с предоставленным словарём английских слов; латиница сама по себе не определяет язык.',
 f20:'Общий рейтинг слов дополнен рейтингами по авторам и отдельно по письменному тексту и расшифровкам; начальные формы не определяются.',
 g1:'Совпадения с предоставленным словарём ненормативной лексики в выбранном канале, всего и по авторам; без словаря результат неизвестен.',
 g2:'Совпадения со словарём ненормативной лексики пересчитываются на тысячу слов каждого автора в выбранном канале; без словаря результат неизвестен.',
 g15:'Условная сумма восклицательных знаков, эмодзи, слов заглавными буквами и групп повторяющихся букв в письменном тексте; она не измеряет эмоции.'
});
function metricDefinition(id,fallback){
 if(deferred.has(id))return 'Расчёт этого показателя отложен.';
 const value=definitions[id] || fallback || 'Описание показателя недоступно.';
 return value.replace(/W\+S/g,'написанных слов и слов из завершённых расшифровок').replace(/\bW\/S\b/g,'письменный текст и расшифровки').replace(/\bW\b/g,'письменный текст').replace(/\bS\b/g,'текст завершённых расшифровок').replace(/\bN\b/g,'число сообщений').replace(/\bASR\b/g,'расшифровки').replace(/\bRESP\b/g,'наблюдаемых ответов').replace(/\bSESSION\b/g,'правилам выделения разговоров').replace(/\bWORD\b/g,'правилам подсчёта слов').replace(/\s*\/\s*/g,' по отношению к ').replace(/\s*×\s*/g,' умножить на ').replace(/≥/g,'не менее ').replace(/≤/g,'не более ').replace(/\+/g,' и ').replace(/\bpartial\b/g,'неполный результат');
}
const unitNames={messages:'сообщений',words:'слов',seconds:'секунд',fraction:'доля',percent:'%',unknown:'единица неизвестна',messages_per_day:'сообщений в день',count:'количество',bytes:'байт',days:'дней'};
Object.assign(unitNames,{candidates:'кандидатов',candidate_meetings:'предположительных встреч',referenced_messages:'сообщений с упоминанием'});
Object.assign(unitNames,{URL_occurrences:'вхождений ссылок',url_occurrences:'вхождений ссылок',active_days:'активных дней',candidate_mentions:'предположительных упоминаний',characters:'символов',characters_per_message:'символов на сообщение',confirmed_recent_reactions:'подтверждённых недавних реакций',consecutive_voice_messages:'голосовых подряд',decimal_GB:'ГБ',documents:'документов',forwarded_file_sends:'отправок пересланных файлов',forwarded_messages:'пересланных сообщений',gif_sends:'отправок GIF',groups:'групп',hours:'часов',local_time:'местное время',matches:'совпадений',matches_per_1000_words:'совпадений на 1000 слов',media_messages:'сообщений с медиа',mentions:'упоминаний',message:'сообщение',message_pairs:'пар сообщений',messages_by_date:'сообщений по датам',messages_by_hour:'сообщений по часам',messages_by_month:'сообщений по месяцам',messages_by_season:'сообщений по сезонам',messages_per_7_days:'сообщений за 7 дней',messages_per_day_type:'сообщений по типу дня',messages_per_hour:'сообщений в час',messages_per_weekday:'сообщений по дням недели',observable_style_score:'условных баллов',pages:'условных страниц',photos:'фотографий',reaction_key:'вид реакции',reaction_snapshot_count:'реакций в снимке',reactions:'реакций',replies:'ответов',returns:'возобновлений',sessions:'разговоров',sticker_pack_sends:'отправок из набора стикеров',sticker_sends:'отправок стикеров',stickers:'стикеров',text_emoji_clusters:'эмодзи в тексте',textual_marker_groups:'групп текстовых маркеров',unicode_code_points:'символов Unicode',unique_text_emoji_clusters:'различных эмодзи в тексте',video_messages:'видеокружков',videos:'видео',words_per_minute:'слов в минуту'});
function unitsLabel(value){return unitNames[value] || 'единица измерения не указана';}
const mediaNames = {
  voice_message:'Голосовое сообщение', audio:'Аудио', audio_file:'Аудиофайл',
  video_message:'Видеокружок', video:'Видео', video_file:'Видеофайл',
  photo:'Фото', sticker:'Стикер', animation:'Анимация', animated:'Анимация (animated)',
  gif:'GIF', document:'Документ', file:'Файл', custom_emoji:'Пользовательский эмодзи',
  service:'Служебное сообщение', text:'Текст', unknown:'Неизвестный тип',
};
function mediaLabel(value){
  if(Object.hasOwn(mediaNames,value))return mediaNames[value];
  return value ? `Другой тип (${value})` : 'Неизвестный тип';
}
function sortableTable(headers,rows){
 const container=node('div',undefined,'metric-table-scroll'),table=node('table',undefined,'metric-value-table'),head=node('thead'),body=node('tbody'),row=node('tr');let active=-1,ascending=true;
 const source=rows.map((cells,index)=>({cells:cells.slice(),index}));
 function draw(){let sorted=source.slice();if(active>=0)sorted.sort((a,b)=>{const x=a.cells[active]||{},y=b.cells[active]||{},u=x.value,v=y.value,missing=(cell,value)=>value===null||value===undefined||value===''||(typeof value==='number'&&!Number.isFinite(value))||((cell.type==='number'||cell.type==='duration')&&!Number.isFinite(Number(value)))||(cell.type==='date'&&!Number.isFinite(Date.parse(value))),ux=missing(x,u),uy=missing(y,v);if(ux||uy)return ux===uy?a.index-b.index:ux?1:-1;let cmp;if(x.type==='number'||x.type==='duration')cmp=Number(u)-Number(v);else if(x.type==='date')cmp=Date.parse(u)-Date.parse(v);else cmp=String(u).localeCompare(String(v),'ru',{numeric:true});return (Number.isFinite(cmp)?cmp:0)*(ascending?1:-1)||a.index-b.index;});body.replaceChildren();for(const item of sorted){const tr=node('tr');for(const cell of item.cells)tr.append(node('td',cell.text==null?metricPrimitive(cell.value):String(cell.text)));body.append(tr);}for(let i=0;i<row.children.length;i++){row.children[i].setAttribute('aria-sort',i===active?(ascending?'ascending':'descending'):'none');row.children[i].children[0].textContent=headers[i]+(i===active?(ascending?' ↑':' ↓'):'');}}
 headers.forEach((title,i)=>{const th=node('th');th.setAttribute('scope','col');const button=node('button',title);button.addEventListener('click',()=>{ascending=active===i?!ascending:true;active=i;draw();});th.append(button);row.append(th);});head.append(row);table.append(head,body);container.append(table);draw();return container;
}
window.metricPresentation={renderMetricValue,renderMetricContext,metricDefinition,metricLabel,metricPrimitive,metricStatusLabels,metricWarningLabels,unitsLabel,mediaLabel,sortableTable,renderMetricPlot,renderMetricComposition};
})();
