const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
test('presentation module exposes localized primitives',()=>{
  assert.equal(api.metricPrimitive(1.2345), '1,23');
  assert.equal(api.metricPrimitive(null), 'Нет данных');
});

class Element {
  constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.attributes={};this.style={};this.listeners={};this._text='';}
  set textContent(value){this._text=String(value);this.children=[];}
  get textContent(){return this._text+this.children.map(x=>x.textContent).join('');}
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=[];this._text='';this.append(...children);}
  setAttribute(name,value){this.attributes[name]=String(value);}
  addEventListener(name,fn){this.listeners[name]=fn;}
  click(){this.listeners.click?.();}
}
global.window={};global.document={createElement:tag=>new Element(tag)};
delete require.cache[require.resolve('../src/telegram_wrapped/ui/metric-presentation.js')];
require('../src/telegram_wrapped/ui/metric-presentation.js');
const api=window.metricPresentation;
const all=e=>[e,...e.children.flatMap(all)];
const render=(id,value,status='computed')=>api.renderMetricValue(id,{value,status});

test('actor shares include the unknown sender and record labels use display names',()=>{
  const options={actorLabel:id=>({user1:'Анна',user2:'Дима',unknown:'Неизвестный автор'})[id],actorIds:['user1','user2']};
  const shares=api.renderMetricValue('h2',{value:{count:8,by_actor:{user1:4,user2:3,unknown:1}}},options);
  assert.match(shares.textContent,/Анна450 %/);
  assert.match(shares.textContent,/Дима337,5 %/);
  assert.match(shares.textContent,/Неизвестный автор112,5 %/);
  for(const [id,field] of [['b8','authors'],['c17','actors']]){
    const record=api.renderMetricValue(id,{value:{[field]:['user2']}},options);
    assert.match(record.textContent,/Дима/);
    assert.doesNotMatch(record.textContent,/user2/);
  }
});

test('record, distribution and rankings preserve distinct views and page long results',()=>{
  const record=render('b14',{count:37,window_seconds:3600,message_ids:['synthetic-secret']});
  assert.match(record.textContent,/37/);assert.doesNotMatch(record.textContent,/synthetic-secret/);
  assert.ok(all(record).some(e=>e.className==='metric-record'));
  const chart=render('b1',{leaders:[9],by_hour:{9:12}});
  assert.match(chart.textContent,/09:00/);assert.ok(all(chart).some(e=>e.className==='metric-distribution'));
  const ranking=render('f1',Array.from({length:25},(_,i)=>({term:`term-${i}`,count:i})));
  assert.match(ranking.textContent,/term-24/);assert.doesNotMatch(ranking.textContent,/term-0/);
  const more=all(ranking).find(e=>e.tagName==='BUTTON' && e.textContent.startsWith('Показать ещё'));
  assert.equal(all(ranking).filter(e=>e.tagName==='LI').length,10);
  more.click();assert.equal(all(ranking).filter(e=>e.tagName==='LI').length,20);assert.doesNotMatch(ranking.textContent,/term-0/);
  more.click();assert.match(ranking.textContent,/term-0/);
  all(ranking).find(e=>e.tagName==='BUTTON' && e.textContent.startsWith('По количеству')).click();assert.match(ranking.textContent,/по возрастанию/);assert.match(ranking.textContent,/term-0/);
});
test('partial and missing results are distinct; text is not interpreted as markup',()=>{
  assert.match(render('a1',null,'unavailable').textContent,/Нет данных/);
  assert.match(render('a1',17,'partial').textContent,/17/);
  assert.match(render('b13',{by_month:{'<synthetic>':9}}).textContent,/<synthetic>/);
});
test('weekday and weekend summaries retain denominators and unknown values',()=>{
  const value={weekdays:{count:20,covered_days:10,average:2},weekend:{count:0,covered_days:0,average:null}};
  const text=render('b10',value).textContent;
  assert.match(text,/Покрытых дней/);assert.match(text,/Среднее за день покрытия/);assert.match(text,/Нет данных/);
  assert.equal(value.weekend.average,null);
});
test('sorting is numeric, immutable and leaves unknown values last in both directions',()=>{
  const rows=[[{value:10}],[{value:null}],[{value:2}]];for(const row of rows)row[0].type='number';
  const table=api.sortableTable(['Количество'],rows),button=all(table).find(e=>e.tagName==='BUTTON');
  button.click();let body=all(table).find(e=>e.tagName==='TBODY');assert.deepEqual(body.children.map(e=>e.textContent),['2','10','Нет данных']);
  button.click();assert.deepEqual(body.children.map(e=>e.textContent),['10','2','Нет данных']);
  assert.deepEqual(rows.map(row=>row[0].value),[10,null,2]);
});
test('context hides global warning and technical section',()=>{
  const globalWarning='Complete declared coverage of the configured analysis period is unknown or incomplete for one or more chats.';
  const result=api.renderMetricContext({warnings:[globalWarning,'synthetic limitation']});
  assert.doesNotMatch(result.textContent,/Complete declared|Методология/);assert.match(result.textContent,/ограничение/);
  const emoji=api.renderMetricContext({warnings:['Common emoji sequences are counted; unsupported Unicode emoji sequences may be missed or split.','2 speech media item(s) have no completed non-empty ASR.']});
  assert.match(emoji.textContent,/эмодзи/);assert.match(emoji.textContent,/расшифровки: 2/);assert.doesNotMatch(emoji.textContent,/unsupported|speech media/);
});
test('all catalog entries have a readable explanation and deferred entries say so',()=>{
  const catalog=fs.readFileSync(path.join(__dirname,'../METRICS_CATALOG.md'),'utf8');
  const ids=Array.from(catalog.matchAll(/^\|\s*([a-j]\d+)\s*\|/gm),m=>m[1]);
  assert.equal(ids.length,134);
  for(const id of ids){const text=api.metricDefinition(id);assert.ok(text,id);assert.doesNotMatch(text,/[×+*/=<>≥≤]|\b(?:N|W|S)\b|[a-z_]{2,}/i,id);}
  assert.match(api.metricDefinition('j1'),/отложен/);
  assert.match(api.metricDefinition('a2'),/общее число сообщений/);
  assert.match(api.metricDefinition('b4'),/средним числом/);
  assert.match(api.metricDefinition('c6'),/не обязательно говорящий/);
  assert.match(api.metricDefinition('c7'),/длительность тех же записей/);
  assert.match(api.metricDefinition('d3'),/обе стороны чата/);
  assert.match(api.metricDefinition('d4'),/всех подходящих выбранных ответов/);
  assert.match(api.metricDefinition('e7'),/письменном тексте/);
  assert.match(api.metricDefinition('g2'),/каждого автора/);
});
test('duration, percentages, units and common fields are localized',()=>{
  assert.equal(api.metricPrimitive(32400,'seconds'),'9 ч · 540 мин · 32400 с');
  assert.equal(api.metricPrimitive(0.125,'fraction'),'12,5 %');
  assert.equal(api.unitsLabel('words_per_minute'),'слов в минуту');
  assert.equal(api.mediaLabel('video_message'),'Видеокружок');
  const media=['gif','animation','file','document','service','video','video_file','unknown'];
  assert.equal(new Set(media.map(api.mediaLabel)).size,media.length);
  for(const key of ['written_questions','spoken_questions','known_duration_seconds','unknown_duration_count','responding_actor_id'])assert.notEqual(api.metricLabel(key),'Дополнительное поле',key);
  assert.equal(api.metricLabel('unrecognized_field'),'Дополнительное поле');
});
test('scalar results show units and hours slices show durations without changing the value',()=>{
  assert.match(api.renderMetricValue('a1',{value:42,units:'messages',status:'computed'}).textContent,/42 сообщений/);
  const metric={value:9,units:'hours',status:'computed'};
  assert.match(api.renderMetricValue('c1',metric).textContent,/9 ч · 540 мин · 32400 с/);
  assert.equal(metric.value,9);
  assert.doesNotMatch(api.renderMetricValue('a1',{value:null,units:'messages',status:'unavailable'}).textContent,/сообщений/);
});
test('actor names are applied to distributions without changing source',()=>{
  const value={by_actor:{'synthetic-a':2,'synthetic-b':3}};
  const root=api.renderMetricValue('a2',{value,status:'computed'},{actorLabel:id=>({'synthetic-a':'Анна','synthetic-b':'Борис'}[id]||id)});
  assert.match(root.textContent,/Анна/);assert.match(root.textContent,/Борис/);assert.match(root.textContent,/2 %/);assert.equal(value.by_actor['synthetic-a'],2);
});
test('metric distribution sorts its actual rows without mutating input',()=>{
  const value={by_month:{'2026-01':10,'2026-02':2,'2026-03':null}};
  const root=render('b13',value),table=all(root).find(e=>e.tagName==='TABLE'),body=table.children.find(e=>e.tagName==='TBODY');
  const button=all(table).find(e=>e.tagName==='BUTTON' && e.textContent==='Значение');
  button.click();assert.match(body.children[0].textContent,/2026-02/);assert.match(body.children[2].textContent,/Нет данных/);
  button.click();assert.match(body.children[0].textContent,/2026-01/);assert.match(body.children[2].textContent,/Нет данных/);
  assert.deepEqual(value.by_month,{'2026-01':10,'2026-02':2,'2026-03':null});
});
test('calendar figures distinguish unknown dates from observed zeroes',()=>{
  const months=api.renderMetricPlot('by_month',{'2026-01':4,'2026-03':8});
  const bars=all(months).filter(e=>e.className==='metric-plot-column');
  assert.deepEqual(bars.map(e=>e.style.gridColumnStart),['1','3']);
  const days=api.renderMetricPlot('calendar',{'2026-01-01':0,'2026-01-03':2});
  const cells=all(days).filter(e=>e.className?.startsWith('metric-heatmap-cell'));
  assert.deepEqual(cells.slice(0,3).map(e=>e.className.split(' ').at(-1)),[
    'metric-heatmap-0','metric-heatmap-missing','metric-heatmap-4'
  ]);
});
test('composition percentages retain the denominator of small categories',()=>{
  const series={a:5,b:1,c:1,d:1,e:1,f:1};
  const chart=api.renderMetricComposition(series);
  assert.match(chart.textContent,/a50 %5/);
  assert.match(chart.textContent,/Остальные \(1\)10 %1/);
  assert.deepEqual(Object.keys(series),['a','b','c','d','e','f']);
  assert.equal(api.renderMetricComposition({a:5,b:null}),null);
});
test('dates and Russian text sort by value; unknown dates stay last',()=>{
  const rows=[[{value:'2026-12-01',type:'date'},{value:'Яна'}],[{value:null,type:'date'},{value:'Борис'}],[{value:'2026-01-01',type:'date'},{value:'Анна'}]];
  const root=api.sortableTable(['Дата','Имя'],rows),buttons=all(root).filter(e=>e.tagName==='BUTTON'),body=all(root).find(e=>e.tagName==='TBODY');
  buttons[0].click();assert.match(body.children[0].textContent,/2026-01-01/);assert.match(body.children[2].textContent,/Нет данных/);
  buttons[0].click();assert.match(body.children[0].textContent,/2026-12-01/);assert.match(body.children[2].textContent,/Нет данных/);
  buttons[1].click();assert.match(body.children[0].textContent,/Анна/);assert.match(body.children[2].textContent,/Яна/);
});

test('reply and reaction cards label the populations used for participant shares',()=>{
  const options={actorIds:['A','B'],actorLabel:id=>id};
  const reactions=api.renderMetricValue('e2',{value:{
    snapshot_total:20,by_actor_recent_events:{A:2,B:6},unattributed_snapshot_count:12,
  }},options);
  assert.match(reactions.textContent,/Всего реакций в снимке20/);
  assert.match(reactions.textContent,/Доля среди подтверждённыхA225 %B675 %/);
  assert.match(reactions.textContent,/без подтверждённого автора: 12/);
  const fast=api.renderMetricValue('d4',{value:{
    fast_count:6,eligible_count:16,fraction:6/16,threshold_seconds:60,
    by_actor:{A:{fast_count:3,eligible_count:4},B:{fast_count:3,eligible_count:12}},
  }},options);
  assert.match(fast.textContent,/A3 из 475 %50 %B3 из 1225 %50 %/);
});
