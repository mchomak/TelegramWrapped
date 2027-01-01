import json, tempfile, threading, shutil, wave
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from telegram_wrapped import local_ui

def main():
 with tempfile.TemporaryDirectory(prefix='tw-e2e-') as temp:
  root=Path(temp)
  for name in ('METRICS_CATALOG.md','METRICS_DEFINITIONS.md'): shutil.copy(Path.cwd()/name,root/name)
  src=root/'fixture.json'; (root/'voice').mkdir(); None
  with wave.open(str(root/'voice'/'synthetic.wav'),'wb') as audio: audio.setparams((1,2,8000,8000,'NONE','not compressed'));audio.writeframes(b'\0\0'*8000)
  src.write_text(json.dumps({'id':5,'type':'personal_chat','messages':[{'id':1,'type':'message','date':'2026-01-02T12:00:00','from':'Alice','from_id':'user1','text':'synthetic hello','media_type':'voice_message','file':'voice/synthetic.wav','local_asr':{'status':'completed','text':'synthetic voice'}},{'id':2,'type':'message','date':'2026-01-02T12:01:00','from':'Alice','from_id':'user2','text':'synthetic reply'},{'id':3,'type':'message','date':'2026-01-02T12:02:00','text':'synthetic unknown'}]}),encoding='utf-8')
  local_ui._PROJECT=root;local_ui._pick_file=lambda:str(src);local_ui._pick_folder=lambda *args:str(root)
  server=local_ui.create_server(local_ui.LocalApplication(),0);threading.Thread(target=server.serve_forever,daemon=True).start()
  try:
   with sync_playwright() as p:
    browser=p.chromium.launch(channel='chrome',headless=True);page=browser.new_page(viewport={'width':1280,'height':900});errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    page.goto('http://127.0.0.1:'+str(server.server_address[1])+'/');page.locator('#select').click();expect(page.locator('#owner')).to_contain_text('Alice (user1)');expect(page.locator('#owner')).to_contain_text('Alice (user2)');page.locator('#owner').select_option('user1')
    page.locator('#aliases input').first.fill('Псевдоним');page.locator('#aliases input').first.press('Tab');expect(page.locator('#owner')).to_contain_text('Псевдоним')
    page.locator('#select').focus();assert page.locator('#select').evaluate('(e) => e === document.activeElement')
    page.locator('#start-mode').select_option('first');assert page.locator('#period-start').is_disabled();page.locator('#start-mode').select_option('custom');assert page.locator('#period-start').is_enabled()
    page.locator('#source').screenshot(path=str(Path(tempfile.gettempdir())/'tw-synthetic-source-desktop.png'))
    page.locator('#start').click();expect(page.locator('#count')).to_have_text('134 из 134',timeout=60000)
    metric=page.locator('#metric-list details:has(.metric-id:text-is("a2"))');metric.locator('summary').first.click();expect(metric).to_contain_text('Псевдоним');expect(metric).to_contain_text('Неизвестный автор');expect(metric).to_contain_text('33,33');assert page.locator('#coverage-note:visible').count()==1
    assert page.evaluate("async () => { const card=document.querySelector('#metric-list details.metric'); await Promise.all([refresh(),refresh()]); await refresh(); return card===document.querySelector('#metric-list details.metric'); }")
    metric.screenshot(path=str(Path(tempfile.gettempdir())/'tw-synthetic-a2-desktop.png'));page.locator('#asr-quality').screenshot(path=str(Path(tempfile.gettempdir())/'tw-synthetic-asr-desktop.png'))
    evidence=page.locator('#metric-list details.metric:has(.metric-id:text-is("b2"))');evidence.locator('summary').first.click();evidence.get_by_role('button',name='Показать сообщения').click();expect(evidence).to_contain_text('synthetic hello',timeout=10000);assert evidence.locator('audio').count()==1;assert evidence.locator('audio').evaluate('(e) => new Promise((resolve, reject) => { e.onended=()=>resolve(true);e.onerror=()=>reject(e.error);e.play().catch(reject); })');expect(evidence).to_contain_text('Псевдоним')
    evidence.screenshot(path=str(Path(tempfile.gettempdir())/'tw-synthetic-b2-desktop.png'));assert 'partial' not in page.locator('#asr-quality').inner_text();page.locator('#asr-quality th button').nth(1).click();assert page.locator('#asr-quality th[aria-sort="ascending"]').count()==1
    page.screenshot(path=str(Path(tempfile.gettempdir())/'tw-synthetic-desktop.png'),full_page=False)
    page.locator('#slice-author').select_option('user1');page.locator('#slice-start').click();expect(page.locator('#slice-result')).to_contain_text('Показан срез',timeout=60000);expect(page.locator('#count')).to_have_text('134 из 134');assert page.locator('#metric-list details.metric').count()==134;assert page.locator('#metric-list button:text-is("+ Wrapped")').count()==0;expect(page.locator('#metric-list details.metric:has(.metric-id:text-is("a2"))')).to_contain_text('33,33')
    page.locator('#slice-author').select_option('user2');page.locator('#slice-start').click();expect(page.locator('#slice-result')).to_contain_text('Показан срез',timeout=60000);expect(page.locator('#count')).to_have_text('134 из 134');expect(page.locator('#metric-list details.metric:has(.metric-id:text-is("a2"))')).to_contain_text('33,33')
    page.locator('#slice-reset').click()
    card=page.locator('#metric-a1');card.locator('summary').click()
    favorite=card.get_by_role('button',name='Избранное',exact=True)
    favorite.click();expect(favorite).to_have_attribute('aria-pressed','true')
    page.locator('#favorites-only').check();expect(page.locator('#count')).to_have_text('1 из 134')
    card.get_by_role('button',name='+ Wrapped').click()
    note=page.locator('#draft-list textarea');note.fill('Подводка для карточки')
    page.get_by_role('button',name='Сохранить заметку').click()
    expect(page.locator('#draft-status')).to_have_text('Заметка сохранена.')
    page.locator('#reload-history').click();page.locator('#history-list button').first.click();expect(page.locator('#count')).to_have_text('134 из 134',timeout=10000);expect(page.locator('#slice-author')).to_contain_text('Псевдоним')
    expect(page.locator('#favorites-count')).to_have_text('1');expect(note).to_have_value('Подводка для карточки')
    evidence=page.locator('#metric-list details.metric:has(.metric-id:text-is("b2"))');evidence.locator('summary').first.click();evidence.get_by_role('button',name='Показать сообщения').click();expect(evidence).to_contain_text('synthetic hello');assert evidence.locator('audio').count()==1
    page.set_viewport_size({'width':390,'height':844});page.screenshot(path=str(Path(tempfile.gettempdir())/'tw-synthetic-mobile.png'),full_page=False);assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.locator('#source').screenshot(path=str(Path(tempfile.gettempdir())/'tw-synthetic-source-mobile.png'));page.locator('#asr-quality').screenshot(path=str(Path(tempfile.gettempdir())/'tw-synthetic-asr-mobile.png'));scroll=page.locator('#asr-quality .metric-table-scroll').first;assert scroll.evaluate('(e) => e.scrollWidth > e.clientWidth');scroll.focus();page.keyboard.press('ArrowRight');page.wait_for_timeout(250);assert scroll.evaluate('(e) => e.scrollLeft > 0');metric=page.locator('#metric-list details.metric:has(.metric-id:text-is("a2"))');metric.locator('summary').first.click();metric.screenshot(path=str(Path(tempfile.gettempdir())/'tw-synthetic-a2-mobile.png'));evidence.screenshot(path=str(Path(tempfile.gettempdir())/'tw-synthetic-b2-mobile.png'))
    assert not errors,errors
    print('Synthetic selection, aliases, slice, history, desktop/mobile: passed')
    browser.close()
  finally: server.shutdown();server.server_close()
if __name__=='__main__':main()
