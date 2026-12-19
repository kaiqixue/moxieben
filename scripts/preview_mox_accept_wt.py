"""Loopback-only acceptance preview: synthetic accounts, controlled receipts, zero provider network."""
import argparse,io,json,os,re,sys,threading
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import url2pathname
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from test_mox_accept_wt import receipt,translation_receipt

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--port',type=int,default=54901);p.add_argument('--receipts',action='store_true');p.add_argument('--linked-receipts',action='store_true');p.add_argument('--direct',action='store_true');p.add_argument('--account-settings',action='store_true');p.add_argument('--local-ocr',action='store_true',help='Synthetic preview only: cached CPU OCR, no cloud or downloads');a=p.parse_args()
    if a.port in (5000,5045,5088) or not 1024<a.port<65536:raise ValueError('Use an independent preview port')
    data=Path(a.data).resolve();data.mkdir(parents=True,exist_ok=True)
    marker=data/'synthetic-only.json'
    if any(data.iterdir()) and not marker.exists():raise ValueError('Refusing unmarked directory')
    marker.write_text('{"purpose":"Mox-Accept-WT-01 synthetic only"}',encoding='utf-8')
    os.environ['MOXIEBEN_TENANT_DIR']=str(data)
    network={'attempts':0}
    def guard(event,args):
        if event=='sqlite3.connect' and str(args[0])!=':memory:':
            value=str(args[0]);target=Path(url2pathname(urlsplit(value).path)) if value.startswith('file:') else Path(value)
            if not target.resolve().is_relative_to(data):raise PermissionError('Synthetic database only')
        if event=='socket.connect' and args[1][0] not in ('127.0.0.1','::1'):
            network['attempts']+=1;raise PermissionError('External network disabled')
    sys.addaudithook(guard)
    from app import create_app
    from flask import jsonify,request
    import settings
    app=create_app(dict(TESTING=True,DATA_DIR=str(data),TEACHER_TENANT_MODE=True,SCORE_V2_ENABLED=True,PRACTICE_ENABLED=True,PRACTICE_MOCK=True,PRACTICE_DIRECT_ENABLED=a.direct,SESSION_COOKIE_NAME='mox_accept_wt',GRADING_JOBS_AUTOSTART=True))
    app.config['PRACTICE_LOCAL_OCR_PREVIEW']=a.local_ocr
    stats=dict(model_requests=0,rules=0,writing=0,translation=0,mode='auto',ocr_requests=0,ocr_mode='local' if a.local_ocr else 'success',local_ocr_calls=0,cloud_ocr_calls=0);lock=threading.Lock();release=threading.Event();release.set()
    @app.get('/_qa/stats')
    def status():return jsonify(dict(stats,worker_alive=bool(app.extensions['grading_jobs'].thread and app.extensions['grading_jobs'].thread.is_alive()),account_settings=a.account_settings,testing=app.testing,external_network_attempts=network['attempts'],local_ocr_enabled=a.local_ocr))
    @app.post('/_qa/mode')
    def mode():stats['mode']=request.json['mode'];return jsonify(stats)
    @app.post('/_qa/gate')
    def gate():
        if request.json.get('hold'):release.clear()
        else:release.set()
        return jsonify(held=not release.is_set())
    @app.post('/_qa/ocr')
    def ocr_mode():
        stats['ocr_mode']=request.json['mode'];stats['ocr_text']=request.json.get('text','Despite the cold weather, he chose to go to school on foot.')
        with app.extensions['grading_jobs'].db() as conn:
            uid=conn.execute('SELECT id FROM users WHERE email=?',('accept@example.test',)).fetchone()[0]
            conn.executemany('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',[(f'teacher:{uid}:provider','paddle_cloud'),(f'teacher:{uid}:paddle_token','' if stats['ocr_mode']=='unconfigured' else 'mock-only')])
        return jsonify(mode=stats['ocr_mode'])
    def recognize(_db,path,*args,**kwargs):
        stats['ocr_requests']+=1
        if stats['ocr_mode'] in ('failure','unconfigured'):raise ValueError('synthetic OCR failure')
        if stats['ocr_mode']=='unknown':raise TimeoutError('synthetic timeout')
        if a.local_ocr and stats['ocr_mode']=='local':
            from ocr_engine import recognize_offline
            stats['local_ocr_calls']+=1
            return recognize_offline(path)
        return dict(blocks=[dict(text=stats.get('ocr_text','Despite the cold weather, he chose to go to school on foot.'))])
    app.extensions['practice_endpoints']=set(app.extensions['practice_endpoints'])|{'status','mode','gate','ocr_mode'}
    def provider(req,**kwargs):
        prompt=json.loads(req.data)['messages'][0]['content'][0]['text']
        with lock:
            stats['model_requests']+=1;mode=stats['mode']
        if not release.wait(15):raise TimeoutError('Synthetic test gate was not released')
        if prompt.startswith('你是高中英语教师，按以下项目试行细则'):
            from test_essay_bands import reply
            stats['writing']+=1;raw=reply()
            if mode.startswith('stage1_'):
                text=json.loads(prompt.split('\n数据：',1)[1])['student_answer']
                quote='We was happy.'
                if mode in ('stage1_grammar','stage1_duplicate','stage1_bad_optional','stage1_bad_required'):
                    issue=dict(kind='grammar',quote='invented necessary quote' if mode=='stage1_bad_required' else quote,correction='We were happy.',explanation='硬性错误：受控主谓一致示例；不用于证明模型评分质量。')
                    raw['components']['language'].update(score=8,band_id='b2',reason='受控档位8分；有可定位语言问题，整体表意清楚。',issues=[issue])
                    if mode=='stage1_duplicate':raw['components']['organization'].update(score=3,band_id='b2',issues=[dict(issue,kind='cohesion')])
                    if mode=='stage1_bad_optional':raw['comments']=[dict(quote='invented optional quote',explanation='无效展示批注',suggestion='hidden')]
                if mode=='stage1_omission':raw['components']['content'].update(score=6,band_id='b3',issues=[dict(kind='task_omission',task_quote='invite Sam next time',explanation='受控遗漏：补充邀请；不编造不存在的学生原句。')])
                if mode=='stage1_timeout':raise TimeoutError('synthetic failure; never retry automatically')
        elif prompt.startswith('你是高中英语教师，直接批改应用文'):
            stats['writing']+=1;raw=dict(deductions=[],feedback='受控模拟：任务完成',priority_action='无需修改',comments=[])
        elif prompt.startswith('你是高中英语教师。结合整张图片'):
            from test_translation_image import reply
            stats['translation']+=1;raw=reply()
        elif prompt.startswith('你是高中英语教师，请按教师课堂候选标准直接评分'):
            d=json.loads(prompt.split('数据：',1)[1]);stats['translation']+=1
            raw=dict(score_unit='percent',scores={k:100 for k in d['budgets']},reasons={k:'合成样例评价。' for k in d['budgets']},core_reversal=False,unreadable=False,feedback='合成模拟结果。',priority_action='检查译文。',comments=[])
        elif prompt.startswith('按普通英语课堂要求直接批改'):
            d=json.loads(prompt.split('数据：',1)[1]);text=d['student_answer'];scores=d['budgets'].copy();stats['translation' if d['task_type']=='translation' else 'writing']+=1
            if a.local_ocr:stats['last_scored_text']=text
            if d['task_type']=='essay':
                if 'I liked it because' not in text:scores['content']*=.6
                if 'We was happy.' in text:scores['language']*=.8
            elif text.startswith('Because'):scores['semantic']/=3
            raw=dict(scores=scores,reasons={k:'受控回执：本维度独立评价。' for k in scores},feedback='合成文本的直接评分流程演练。',priority_action='补足任务要求，并保留准确的句子。',comments=[])
            if d.get('protocol_version')=='practice-translation-errors-v4':
                raw=dict(judgments={k:'full' for k in scores},errors=[],feedback='合成模拟回复。',priority_action='检查译文。')
                if mode=='v4_pending':
                    raw['judgments'].update(grammar='issue',expression='issue')
                    raw['errors']=[dict(category='grammar',student_quote='invented',source_quote='',correction='work',severity='minor',explanation='合成错误引文'),dict(category='expression',student_quote='to schools',source_quote='',correction='to school',severity='minor',explanation='合成独立表达错误')]
            if d['task_type']=='translation' and d.get('protocol_version') in ('practice-translation-meaning-points-v1','practice-translation-meaning-points-v2','practice-translation-meaning-points-v3'):
                raw['semantic_points']=[dict(source_quote=d['question'],max_score=d['budgets']['semantic'],score=scores['semantic'],basis_kind='equivalent' if scores['semantic']==d['budgets']['semantic'] else 'meaning_error',reason='Mock单点，仅测传输和持久化。')]
            if d.get('content_requirements'):
                required=[r['requirement_id'] for r in d['content_requirements'] if r['role']=='required']
                loss=d['budgets']['content']-scores['content']
                raw['content_assessment']=[dict(requirement_id=r['requirement_id'],verdict='partial' if loss and r['requirement_id']==required[-1] else 'met',kind='underdeveloped' if loss and r['requirement_id']==required[-1] else 'none',deduction=loss if r['requirement_id']==required[-1] else 0,evidence=text,reason='受控Mock内容依据，不是模型质量。') for r in d['content_requirements']]
                if mode in ('optional_penalty','optional_grammar','missing_content_basis'):
                    optional=next(r['requirement_id'] for r in d['content_requirements'] if r['role']=='optional')
                    raw['scores']['content']=8.5
                    raw['content_assessment']=[dict(requirement_id=r['requirement_id'],verdict='missing' if r['role']=='optional' else 'met',kind='omission' if r['role']=='optional' else 'none',deduction=1.5 if r['role']=='optional' else 0,evidence='',reason='受控选答与必答对照。') for r in d['content_requirements']]
                    raw['comments']=[dict(kind='content',requirement_id=optional,quote='I enjoy it.',explanation='选答未写。',suggestion='可自愿补充原因。')]
                    if mode=='optional_grammar':raw['scores']['language']=9
                    if mode=='missing_content_basis':raw.pop('content_assessment')
                if mode=='natural_time':
                    raw['scores']['content']=7
                    raw['content_assessment']=[dict(requirement_id=r['requirement_id'],verdict='missing' if i==1 or r['role']=='optional' else 'met',kind='omission' if i==1 else 'none',deduction=3 if i==1 else 0,evidence='',reason='受控：仅缺必答开会时间，选答和否定禁写项不作遗漏。') for i,r in enumerate(d['content_requirements'])]
            if mode.startswith('blind_'):
                from test_blind_repair import CASES,translation_response
                if mode=='blind_partial':raw=json.loads(CASES[0]['raw_response'])
                elif mode=='blind_uncertain':raw=json.loads(CASES[1]['raw_response'])
                elif mode=='blind_salutation':
                    raw.update(scores=dict(language=10,organization=4),reasons=dict(language='语言正确。',organization='明确要求称呼但未写，只扣格式。'))
                    raw['content_assessment']=[dict(requirement_id=r['requirement_id'],verdict='met',kind='none',deduction=0,evidence='',reason='构造对照：实质内容已完成；格式另评。') for r in d['content_requirements']]
                else:
                    awards,grammar={'blind_full':((.5,.5,1,1),1),'blind_reversal':((.5,.5,0,1),1),'blind_all_wrong':((0,0,0,0),1),'blind_grammar':((.5,.5,1,1),.8),'blind_both':((.5,.5,0,1),.8)}[mode]
                    raw=translation_response(awards,grammar)
            if mode.startswith('consistency_'):
                from test_scoring_consistency import CASES,labelled
                if mode in ('consistency_salutation','consistency_full_email','consistency_format_and_content'):
                    raw=json.loads(CASES[1 if mode=='consistency_full_email' else 0]['raw_response'])
                    if mode=='consistency_format_and_content':raw['content_assessment'][1].update(verdict='partial',kind='omission',deduction=2,evidence='There will be 18 students in our group.',reason='构造独立业务遗漏。')
                else:
                    raw=labelled(CASES[2 if mode=='consistency_style' else 3],'style_preference' if mode=='consistency_style' else 'grammar_only')
                    if mode=='consistency_independent':raw['semantic_points'][-1].update(basis_kind='meaning_error',score=.25,reason='构造：独立否定反译，另有独立语法错。')
            if mode.startswith('public_'):
                from test_public_protocol import CASES
                if mode=='public_illegal':
                    raw=json.loads(CASES[1]['raw_response']);raw['scores']['grammar']=-1
                elif mode=='public_tail_good':raw=CASES[1]['raw_response']+',"comments":[{"quote":"bad optional quote","explanation":"discard","suggestion":"discard"}]}'
                else:raw=next(c['raw_response'] for c in CASES if c['case_id']==int(mode.split('_')[1]))
            if mode.startswith('atomic_'):
                from test_essay_atomic import response
                raw=response(dict(policy=dict(subcriteria=d['content_requirements'])),missing=mode=='atomic_missing',grammar=mode=='atomic_grammar')
                if mode in ('atomic_fragments','atomic_bad_fragment'):
                    item=next(p for p in raw['content_assessment'] if next(r for r in d['content_requirements'] if r['requirement_id']==p['requirement_id'])['text'].lower().startswith('decline'))
                    item.update(verdict='partial',kind='omission',deduction=1,evidence=["I can't join the climb.","I'd rather stay on level ground." if mode=='atomic_fragments' else 'invented fragment'],reason='构造：拒绝可辨认，未解释原因。')
                if mode=='atomic_context':raw['content_assessment'][0].update(verdict='missing',kind='omission',deduction=1,reason='构造：没有复述情境，不应扣分。')
                if mode=='atomic_no_context':raw['content_assessment']=[p for p in raw['content_assessment'] if next(r for r in d['content_requirements'] if r['requirement_id']==p['requirement_id'])['scoring_dimension']!='context']
                if mode=='atomic_illegal':raw['scores']['language']=-1
            if mode=='bad_comment':raw['comments']=[dict(quote='invented',explanation='hidden',suggestion='hidden')]
            if mode=='ux_errors':
                raw.update(feedback='内容完整，有一处主谓一致问题。修改这一处后，可以保留其余表达。',priority_action='把“We was happy.”改为“We were happy.”，We搭配were。')
                raw['comments']=[dict(kind='language',requirement_id=None,quote='We was happy.',explanation='主语We的过去时be动词应为were。',suggestion='We were happy.')]*2
            if mode=='invalid_score':raw['scores'][next(iter(scores))]=999
            if mode=='unknown':raw=dict(status='uncertain',reason='合成：确实无法判断答案指向。')
            if mode=='timeout':raise TimeoutError('synthetic timeout')
        elif a.receipts or a.linked_receipts:
            from test_live_receipt_replay import replay_raw
            if a.linked_receipts:
                from test_linked_receipts import CASES
                kind,raw=replay_raw(prompt,CASES)
            else:kind,raw=replay_raw(prompt)
            stats[kind]+=1
        elif prompt.startswith('按固定课堂档位评价应用文。'):
            stats['writing']+=1;d=json.loads(prompt.split('数据：',1)[1]);text=d['student_answer']
            raw=receipt(text,'I liked it because' not in text,'We was happy.' in text,mode=='duplicate')
            if d.get('requirement_roles',{}).get('p2')=='optional' and mode!='optional_wrong_penalty':
                raw['components']['content'].update(band_id='complete',deductions=[])
                if mode=='optional_unknown':raw['coverage'][1].update(verdict='unknown',evidence='')
            if mode=='bad_comment':raw['comments']=[dict(quote='invented correction location',explanation='bad location',suggestion='hidden')]
            if mode=='comments_object':raw['comments']={}
            if mode=='comments_null':raw['comments']=None
            if mode=='comments_absent':raw.pop('comments')
            if mode.startswith('fake_grammar'):
                claim=dict(root_cause_id='different_missing_reason',kind='grammar',requirement_id=None,quote='I joined our school fair.')
                if mode!='fake_grammar':claim.update(error_category='subject_verb_agreement',correction=claim['quote'] if mode=='fake_grammar_unchanged' else 'I joined our school fair because I liked helping others.')
                raw['components']['language'].update(band_id='strong',deductions=[claim])
            if mode=='invalid_score':raw['components']['language']['band_id']=100000
            if mode=='unknown':raw.update(components=None,review_reason='合成：真正无法判断')
            if mode=='timeout':raise TimeoutError('synthetic timeout')
            for key,item in raw['components'].items() if raw['components'] else []:
                item['reason']={'content':'遗漏喜欢原因，按本题部分任务档给6分。' if 'I liked it because' not in text else '任务完整，活动和喜欢原因均有支持。','language':'We was happy. 主谓不一致，独立语言问题给8分。' if 'We was happy.' in text else '语言清楚准确，不因缺少内容再次扣分。','organization':'邮件组织连贯，文体得当。'}[key]
            if mode.startswith('fake_grammar'):raw['components']['language']['reason']='没写喜欢活动的原因，不应扣语法分。'
            if 'We was happy.' in text:raw['comments']=[dict(quote='We was happy.',explanation='We后的过去时be动词应为were。',suggestion='We were happy.')]
        elif prompt.startswith('你是高中英语教师的评分助手。'):
            stats['translation']+=1
            data=json.loads(prompt.split('\n数据：',1)[1])
            raw=translation_receipt(data['student_answer'])
        else:
            stats['rules']+=1;raise AssertionError('Unexpected rule preparation/provider request')
        return io.BytesIO(json.dumps(dict(model='controlled-mock',choices=[dict(message=dict(content=raw if isinstance(raw,str) else json.dumps(raw,ensure_ascii=False)),finish_reason='stop')],usage=dict(prompt_tokens=0,completion_tokens=0,total_tokens=0))).encode())
    with app.test_client() as c:
        html=c.get('/teacher/register').text;csrf=re.search('name="csrf_token" value="([^"]+)"',html)[1]
        c.post('/teacher/register',data=dict(csrf_token=csrf,name='Synthetic teacher',email='accept@example.test',password='Synthetic123',confirm_password='Synthetic123'))
    with ExitStack() as stack:
        if a.account_settings:
            # Exercise real per-teacher settings reads and production-like Flask
            # exception/queue behavior. Only the provider transport is stubbed.
            runner=app.extensions['grading_jobs']
            with runner.db() as conn:
                uid=conn.execute('SELECT id FROM users WHERE email=?',('accept@example.test',)).fetchone()[0]
                conn.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(f'teacher:{uid}:ai_review',json.dumps(dict(settings.AI_DEFAULTS,enabled=True,base_url='https://mock.invalid/v1',model='controlled-mock',api_key='mock-only'))))
            app.testing=False
        else:stack.enter_context(patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='controlled-mock',api_key='mock-only')))
        stack.enter_context(patch('settings._open',side_effect=provider))
        stack.enter_context(patch('settings.recognize_selected',side_effect=recognize))
        app.run(host='127.0.0.1',port=a.port,debug=False,use_reloader=False,threaded=True)
if __name__=='__main__':main()
