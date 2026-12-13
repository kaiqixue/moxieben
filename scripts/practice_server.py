"""Local trial UI: Mock by default; --live reuses the local test account."""
import argparse
import io
from contextlib import ExitStack, closing
import json
import os
import sqlite3
from pathlib import Path
import sys
import threading
from datetime import date
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import url2pathname

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
BASE=Path(os.environ.get('PRACTICE_TEST_DATA_DIR',ROOT/'outputs/practice-workspace-20261203/preview')).resolve()
EMAIL='test-practice@example.test'
PASSWORD='SyntheticPractice123'

def prompt_mock_open(request,**kwargs):
    """Synthetic instructions-to-rubric response; all other Mock calls stay unchanged."""
    from practice_prompt import VERSION,WRITING_VERSION
    from scripts.check_score_master import mock_open
    prompt=json.loads(request.data)['messages'][0]['content'][0]['text']
    if prompt.startswith('你是高中英语教师。结合整张图片的版面'):
        import re
        block=prompt.split('教师参考答案（按题号匹配；作为语义依据，接受合理改写，不要求逐字一致）：\n',1)[-1].split('\n如实保留学生的拼写语法错误',1)[0]
        keys={m.group(1):m.group(2).strip() for m in re.finditer(r'(?m)^\s*(\d+)[.．、:：)）-]\s*(.+)$',block)}
        if not keys:keys={'1':'Mock reference answer; workflow only.'}
        items=[]
        for number,reference in keys.items():
            items.append(dict(number=number,kind='translation',source_text='合成题：尽管天气很冷，他还是决定步行去学校。（despite）',reference_answer=reference,
                student_answer='Despite the cold weather, he decided to walk to school.',status='readable',
                grading=dict(score_unit='percent',scores=dict(semantic=100,grammar=100,completeness=100,expression=100),
                    reasons=dict(semantic='合成流程：语义完整。',grammar='合成流程：语法正确。',completeness='合成流程：指定词使用正确。',expression='合成流程：表达自然。'),
                    core_reversal=False,unreadable=False,feedback='合成流程演示，不代表真实评分质量。',priority_action='无需修改。',comments=[])))
        return io.BytesIO(json.dumps(dict(model='synthetic-image-preview',usage=dict(total_tokens=20),choices=[dict(message=dict(content=json.dumps(dict(items=items),ensure_ascii=False)),finish_reason='stop')]),ensure_ascii=False).encode())
    if prompt.startswith('你是上海高中英语教师。逐篇识别图片中的学生手写概要全文'):
        text='Many people experience post-holiday blues because vacations can be stressful or routine shifts feel hard. Healthy habits, exercise, and lighter tasks help, while sadness lasting over two weeks needs medical care.'
        grading=dict(
            status='normal',
            components=dict(
                content=dict(band_id='B',score=4.0,reason='合成图片流程：准确概括了假期综合征主旨与大部分要点。'),
                language=dict(band_id='B',score=4.0,reason='合成图片流程：能用自己的语言较连贯地转述，表达清晰。'),
            ),
            coverage=[
                dict(requirement_id='kp1',requirement='假期后情绪低落现象',verdict='met',evidence='Many people experience post-holiday blues',explanation='合成图片流程：准确涵盖主旨。'),
                dict(requirement_id='kp2',requirement='成因与缓解建议',verdict='met',evidence='vacations can be stressful or routine shifts feel hard',explanation='合成图片流程：原因与应对措施均有体现。'),
                dict(requirement_id='kp3',requirement='持续超两周需就医',verdict='met',evidence='sadness lasting over two weeks needs medical care',explanation='合成图片流程：结尾转折完整。'),
            ],
            copying_checks=[
                dict(student_quote='post-holiday blues',source_quote='post-holiday blues',classification='acceptable_term',paraphrase_suggestion='',explanation='核心主题术语，保留不扣分。'),
            ],
            faithfulness_issues=[],
            comments=[],
            feedback='合成图片演示（上海概要A–F六档）：识别清晰、主旨完整、语言连贯。',
            priority_action='可将 routine shifts feel hard 改写得更凝练书面。',
            compression_tip='',
            sample_summary='Many people feel low after holidays due to stressful breaks or routine shifts. Restoring healthy habits, exercising, and lighter tasks help, while sadness lasting over two weeks needs medical attention.',
        )
        item=dict(number='1',kind='summary',source_text='Summarize the main idea and the main point(s) of the passage in no more than 60 words.',student_answer=text,status='readable',grading=grading)
        return io.BytesIO(json.dumps(dict(model='synthetic-image-preview',usage=dict(total_tokens=20),choices=[dict(message=dict(content=json.dumps(dict(items=[item]),ensure_ascii=False)),finish_reason='stop')]),ensure_ascii=False).encode())
    if prompt.startswith('你是高中英语教师。逐篇识别图片中的作文题目和学生全文'):
        text='Dear Sam, Last Friday our class held a science fair. I built a small wind-powered car with my friends. At first it did not move, so we tested different wheels and helped one another. Finally it crossed the table. I enjoyed the activity because we learned by sharing ideas. It also taught me that teamwork needs patience and listening. Would you like to join our next fair on Thursday? I think you will find the projects interesting. Let me know if you can come. Best, Li Hua.'
        grading=dict(status='normal',components=dict(content=dict(band_id='b1',score=9.5,reason='合成流程：任务信息完整，包含活动、原因和邀请。',issues=[]),language=dict(band_id='b1',score=9,reason='合成流程：表达清楚。',issues=[]),organization=dict(band_id='b1',score=4.5,reason='合成流程：结构连贯。',issues=[])),feedback='合成流程演示，不代表真实评分质量。',priority_action='可补充更具体的活动细节。',comments=[],radar=dict(relevance=90,development=85,vocabulary=80,grammar=90,variety=80,coherence=85,structure=90))
        item=dict(number='1',kind='essay',source_text='Write an email to Sam about a school activity.',student_answer=text,status='readable',grading=grading)
        return io.BytesIO(json.dumps(dict(model='synthetic-image-preview',usage=dict(total_tokens=20),choices=[dict(message=dict(content=json.dumps(dict(items=[item]),ensure_ascii=False)),finish_reason='stop')]),ensure_ascii=False).encode())
    if prompt.startswith('按固定课堂档位评价应用文。'):
        data=json.loads(prompt.split('数据：',1)[1]);text=data['student_answer']
        value=dict(components={k:dict(band_id='complete',reason='合成流程控制：该项完整，不代表模型质量。',evidence=[text],deductions=[]) for k in ('content','language','organization')},
            coverage=[dict(requirement_id=p['requirement_id'],verdict='met',evidence=text) for p in data['key_points']],
            feedback='合成课堂档位流程控制。',priority_action='保留活动细节并核对交际目的。',comments=[],review_reason='')
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(value,ensure_ascii=False)),finish_reason='stop')])).encode())
    if prompt.startswith('你是上海高中英语教师，按以下上海高三一模概要写作课堂试行细则'):
        data=json.loads(prompt.split('数据：',1)[1]);text=data['student_answer'];points=data.get('key_points') or []
        coverage=[dict(requirement_id=p['requirement_id'],requirement=p['text'],verdict='met',evidence=text[:60],explanation='合成流程：已涵盖该要点。') for p in points] or [
            dict(requirement_id='kp1',requirement='主旨与核心问题概括',verdict='met',evidence=text[:60],explanation='合成流程：准确概括了文章主旨。'),
            dict(requirement_id='kp2',requirement='原因或影响分析',verdict='partial',evidence=text[:60],explanation='合成流程：提及部分原因，可更精炼。'),
            dict(requirement_id='kp3',requirement='建议或结论',verdict='met',evidence=text[-50:],explanation='合成流程：结尾建议已体现。'),
        ]
        value=dict(
            status='normal',
            components=dict(
                content=dict(band_id='B',score=4.0,reason='合成流程：能准确概括文章主旨大意，涵盖大部分主要信息，仅略缺个别次要要点。'),
                language=dict(band_id='B',score=4.0,reason='合成流程：能用自己的语言较连贯地转述，表达清晰，有个别局部照搬原文短语可优化。'),
            ),
            coverage=coverage,
            copying_checks=[
                dict(student_quote='post-holiday blues',source_quote='post-holiday blues',classification='acceptable_term',paraphrase_suggestion='',explanation='文章核心主题词，保留属于合理术语，不扣分。'),
                dict(student_quote=text[:30],source_quote=data.get('reading_material','')[:30],classification='partial_lifting',paraphrase_suggestion='Try condensing this phrase in your own words.',explanation='合成演示：局部表达与原文较近，建议同义改写。'),
            ],
            faithfulness_issues=[],
            comments=[],
            feedback='合成流程演示（上海概要A–F六档）：主旨明确、结构紧凑，建议进一步压缩细节并用自己的语言转述核心句。',
            priority_action='优先改写与原文相近的短语，并检查是否遗漏结尾转折要点。',
            compression_tip='可将修饰细节合并为概括性名词短语，控制在60词以内。' if data.get('word_count',0)>data.get('word_max',60) else '',
            sample_summary='Many people feel low after holidays due to travel stress, lack of upcoming breaks, or routine shifts. Restoring healthy habits, exercising, planning fun activities, and starting with lighter tasks help ease the mood, while sadness lasting over two weeks requires medical attention.',
        )
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(value,ensure_ascii=False)),finish_reason='stop')])).encode())
    if prompt.startswith('你是高中英语教师，按以下项目试行细则'):
        from test_essay_bands import reply
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(reply(),ensure_ascii=False)))])).encode())
    if prompt.startswith('你是高中英语教师，直接批改应用文'):
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(dict(deductions=[],feedback='合成模拟',priority_action='无需修改',comments=[]))))])).encode())
    if prompt.startswith('为高中英语课堂试批准备评分标准，版本：'+WRITING_VERSION):
        import re
        data=json.loads(prompt.split('题目数据：',1)[1]);definition=data['draft'];q=data['question']
        definition['score_bands']={d:[dict(id='generated_range',min_score_cents=0,max_score_cents=n,description='课堂合成细则：准确完整为满分，部分满足按证据计分，缺失错误为零，无法判断交人工复核。')] for d,n in definition['dimensions'].items()}
        if q['kind']=='summary_cloze':
            matches=list(re.finditer(r'{{([A-Za-z][A-Za-z0-9_-]*)}}',q['context']));remaining=definition['total_score_cents'];slots=[]
            for i,m in enumerate(matches):
                n=remaining//(len(matches)-i);remaining-=n
                slots.append(dict(slot_id=m[1],position=i,start=m.start(),end=m.end(),expected_answer=q['answer'] or 'worked',acceptable_answers=[],total_score_cents=n,content_cents=n//2,language_cents=n-n//2,partial_content_cents=0,partial_language_cents=0))
            definition['policy']['slots']=slots;definition['dimensions']={d:sum(s[d+'_cents'] for s in slots) for d in ('content','language')}
        value=dict(definition=definition,summary='合成写作评分细则，仅供流程验收。',conflicts=[])
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(value,ensure_ascii=False)),finish_reason='stop')])).encode())
    if '本次细则准备版本：'+VERSION not in prompt:return mock_open(request,**kwargs)
    data=json.loads(prompt.split('题目数据：',1)[1]);source=data['source_text'];points=round(data['points']*100)
    meaning=points*4//5;language=points-meaning
    value=dict(criteria=[dict(id=identity,dimension=dimension,description=description+'；合成演示，非真实评分质量证据。',
        max_points_cents=budget,allowed_levels=dict(full=budget,partial=budget//2,none=0),
        source_span=dict(start=0,end=len(source),text=source),equivalent_expressions=[],dedup_notes='同一根因不重复扣分')
        for identity,dimension,budget,description in [('meaning','semantic',meaning,'本题主要意义'),('language_control','grammar',language,'独立语言形式')]],
        summary='合成 Mock：分点规则流程演示，不代表模型已正确划分语义点。',conflicts=[])
    return io.BytesIO(json.dumps(dict(model='synthetic-preview',usage=dict(prompt_tokens=10,completion_tokens=20,total_tokens=30),
        choices=[dict(message=dict(content=json.dumps(value,ensure_ascii=False)),finish_reason='stop')]),ensure_ascii=False).encode('utf-8'))

def prepare_live_app(source, target, *, testing=False):
    """Copy only the authorized account/settings; never open classroom data for writing."""
    from app import create_app
    import settings
    source, target = Path(source).resolve(), Path(target).resolve()
    if source.is_relative_to(target) or target.is_relative_to(source.parent):
        raise ValueError('Trial data must be separate from the daily database')
    marker = target / 'local-test-account.json'
    purpose = dict(purpose='practice-local-test-account', email='test@example.test')
    if target.exists() and any(target.iterdir()) and not marker.exists():
        raise ValueError('Unmarked trial directory; refusing to open')
    if marker.exists() and json.loads(marker.read_text(encoding='utf-8')) != purpose:
        raise ValueError('Unexpected trial directory marker')
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        account = conn.execute('SELECT id,name,email,password_hash FROM users WHERE email=? AND role=? AND disabled_at IS NULL',
                               (purpose['email'], 'teacher')).fetchone()
        if account is None:
            raise ValueError('The existing local test account was not found')
        allowed = (*settings.DEFAULTS, 'ai_review')
        keys = {f'teacher:{account["id"]}:{name}': name for name in allowed}
        saved = [(keys[r['key']], r['value']) for r in conn.execute(
            f'SELECT key,value FROM settings WHERE key IN ({",".join("?" for _ in keys)})', tuple(keys))]
    target.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps(purpose), encoding='utf-8')
    app = create_app(dict(TESTING=testing, DATA_DIR=str(target), TEACHER_TENANT_MODE=True,
        SCORE_V2_ENABLED=True, PRACTICE_ENABLED=True, PRACTICE_DIRECT_ENABLED=True, PRACTICE_MOCK=False,
        SESSION_COOKIE_NAME='moxieben_practice_live', TEACHER_REGISTRATION_OPEN=False,
        GRADING_JOBS_AUTOSTART=not testing))
    with closing(sqlite3.connect(target / 'dictation.sqlite3')) as conn, conn:
        conn.execute('INSERT OR IGNORE INTO users(name,email,password_hash,role) VALUES(?,?,?,?)',
                     (account['name'], account['email'], account['password_hash'], 'teacher'))
        owner = conn.execute('SELECT id FROM users WHERE email=? AND role=? AND disabled_at IS NULL',
                             (account['email'], 'teacher')).fetchone()
        if owner is None:
            raise ValueError('The trial account is disabled')
        conn.executemany('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)',
                         [(f'teacher:{owner[0]}:{name}', value) for name, value in saved])
    return app

def open_existing_live_app(target, *, testing=False):
    """Restart an already isolated trial without reopening the daily database."""
    from app import create_app
    target=Path(target).resolve();marker=target/'local-test-account.json'
    purpose=dict(purpose='practice-local-test-account',email='test@example.test')
    database=target/'dictation.sqlite3'
    if not marker.is_file() or json.loads(marker.read_text(encoding='utf-8'))!=purpose or not database.is_file():
        raise ValueError('Existing isolated test account and database are required')
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as conn:
        if not conn.execute('SELECT 1 FROM users WHERE email=? AND role=? AND disabled_at IS NULL',(purpose['email'],'teacher')).fetchone():
            raise ValueError('The isolated test account is missing or disabled')
    return create_app(dict(TESTING=testing,DATA_DIR=str(target),TEACHER_TENANT_MODE=True,
        SCORE_V2_ENABLED=True,PRACTICE_ENABLED=True,PRACTICE_DIRECT_ENABLED=True,PRACTICE_MOCK=False,
        SESSION_COOKIE_NAME='moxieben_practice_live',TEACHER_REGISTRATION_OPEN=False,
        GRADING_JOBS_AUTOSTART=not testing))


def start_workbench():
    from backup_data import daily_backup
    target = ROOT / 'outputs/practice-workspace-20261203/workbench-5045'
    backups = ROOT / 'outputs/5045-backups/daily'
    if not all((target / name).is_file() for name in ('dictation.sqlite3', '.session-key', 'local-test-account.json')) or not (target / 'uploads').is_dir():
        raise RuntimeError('5045 工作台数据不完整，已停止启动。请检查原目录或从备份恢复。')
    snapshot = daily_backup(target, backups)
    app = open_existing_live_app(target)

    def keep_backups_current():
        last = snapshot.name
        while True:
            threading.Event().wait(900)
            if date.today().isoformat() != last:
                try:
                    last = daily_backup(target, backups).name
                except Exception:
                    app.logger.exception('自动备份未完成，将在 15 分钟后重试。')

    threading.Thread(target=keep_backups_current, daemon=True, name='workbench-backup').start()
    return app


def guard(event,args):
    if event=='sqlite3.connect' and str(args[0])!=':memory:':
        value=str(args[0]);target=Path(url2pathname(urlsplit(value).path)) if value.startswith('file:') else Path(value)
        if not target.resolve().is_relative_to(BASE):raise PermissionError('Only the isolated synthetic database is allowed')
    if event=='socket.connect':raise PermissionError('Mock preview cannot call external APIs')

def main():
    global BASE
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=5045)
    parser.add_argument('--data-dir',type=Path,default=BASE,help='Use a dedicated synthetic SQLite directory')
    parser.add_argument('--live',action='store_true',help='Reuse the existing test account and real configured services; calls require explicit UI actions')
    args=parser.parse_args()
    if not 1024<=args.port<=65535 or args.port==5000:parser.error('Use a separate local test port')
    if args.live:
        target=ROOT/'outputs/practice-workspace-20261203/live'
        if args.port == 5045:
            app = start_workbench()
        elif (target/'local-test-account.json').exists():
            app=open_existing_live_app(target)
        else:
            daily = Path((ROOT/'local-data-dir.txt').read_text(encoding='utf-8-sig').strip())
            if not daily.is_absolute():raise ValueError('Expected an absolute daily data directory')
            app = prepare_live_app(daily/'dictation.sqlite3', target)
        app.run(host='127.0.0.1',port=args.port,debug=False,use_reloader=False,threaded=True)
        return
    BASE=args.data_dir.resolve()
    marker=BASE/'synthetic-only.json'
    if BASE.exists() and any(BASE.iterdir()) and not marker.exists():raise ValueError('Unmarked data directory; refusing to open')
    BASE.mkdir(parents=True,exist_ok=True)
    purpose=dict(purpose='practice-workspace-synthetic-only')
    if marker.exists() and json.loads(marker.read_text(encoding='utf-8'))!=purpose:raise ValueError('Invalid isolation marker')
    marker.write_text(json.dumps(purpose),encoding='utf-8')
    os.environ['MOXIEBEN_TENANT_DIR']=str(BASE)
    sys.addaudithook(guard)
    from app import create_app
    import settings
    from scripts.check_score_master import mock_open
    app=create_app(dict(TESTING=True,DATA_DIR=str(BASE),TEACHER_TENANT_MODE=True,SCORE_V2_ENABLED=True,
        PRACTICE_ENABLED=True,PRACTICE_DIRECT_ENABLED=True,PRACTICE_MOCK=True,SESSION_COOKIE_NAME='moxieben_practice_mock',GRADING_JOBS_AUTOSTART=True))
    with app.test_client() as client:
        client.get('/teacher/register')
        with client.session_transaction() as session:token=session['csrf_token']
        response=client.post('/teacher/register',data=dict(csrf_token=token,name='合成测试教师',email=EMAIL,
            password=PASSWORD,confirm_password=PASSWORD))
        if response.status_code not in (303,409,400):raise RuntimeError('Synthetic teacher initialization failed')
    from werkzeug.security import generate_password_hash
    with closing(sqlite3.connect(BASE/'dictation.sqlite3')) as conn, conn:
        conn.execute(
            "INSERT OR IGNORE INTO users(name,email,password_hash,role) VALUES(?,?,?,'platform_admin')",
            ('合成平台管理员','admin-practice@example.test',generate_password_hash('SyntheticAdmin1234')),
        )
    with ExitStack() as stack:
        stack.enter_context(patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,
            enabled=True,base_url='https://mock.invalid/v1',model='synthetic-preview',api_key='mock-only')))
        stack.enter_context(patch('settings._open',side_effect=prompt_mock_open))
        stack.enter_context(patch('settings.recognize_selected',return_value=dict(blocks=[dict(
            text='SYNTHETIC QUESTION HEADER\nI enjoyed our school fair because we worked together to help others.',
            x=0,y=0,width=600,height=120)])))
        app.run(host='127.0.0.1',port=args.port,debug=False,use_reloader=False,threaded=True)

if __name__=='__main__':main()
