"""Run from the project with PLAYWRIGHT_MODULE set. No external services."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
from unittest.mock import Mock, patch

from openpyxl import Workbook, load_workbook
from PIL import Image, ImageDraw
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import create_app
import backup_data
import teacher_auth
import settings
from scripts.check_scoring_integration import DEMO_EMAIL, DEMO_PASSWORD


def run(folder, width):
    app = create_app(dict(TESTING=True, DATA_DIR=str(folder), TEACHER_TENANT_MODE=True,
                          TEACHER_INVITATION_REQUIRED=True, GRADING_JOBS_AUTOSTART=True, SCORE_V2_ENABLED=width==1440))
    failures = []
    @app.after_request
    def check(response):
        if response.status_code >= 500:
            failures.append(response.status_code)
        return response

    with closing(sqlite3.connect(folder/'dictation.sqlite3')) as db, db:
        issuer = db.execute("INSERT INTO users(name,email,password_hash,role) VALUES('QA','issuer@example.test','!','platform_admin')").lastrowid
        invite = teacher_auth.issue_invitation(db, issuer)['code']
        second = teacher_auth.issue_invitation(db, issuer)['code'] if width==1440 else ''
    original_settings = settings.read_settings
    def offline_settings(*args, **kwargs):
        return dict(original_settings(*args, **kwargs), provider='paddle_cloud', paddle_token='synthetic-only')
    book = Workbook()
    for row in [('学号','姓名'), ('001','张明华'), ('002','李文静')]:
        book.active.append(row)
    book.save(folder/'class.xlsx')
    for i in (1, 2):
        image = Image.new('RGB', (1800,3600), 'white')
        ImageDraw.Draw(image).multiline_text((50,50), f'00{i}\n1. went\n2. We went to school.', fill='black')
        image.save(folder/f'{i}.png')

    roster = {}
    if second:
        book = Workbook()
        book.active.append(['学号','姓名'])
        for i, suffix in enumerate('春夏秋冬东西南北金木水火土风云雨雪山川河海星月明光晨曦阳林峰梅兰竹菊松柏青红白紫宁',1):
            code,name=f'{i:03}','陈晓'+suffix
            book.active.append([code,name])
            roster[i]=f'学号：{code} 姓名：{name}'
            image = Image.new('RGB', (1080,2100), 'white')
            ImageDraw.Draw(image).text((50,50), code+' 1. went', fill='black')
            image.save(folder/f'g{i}.png')
        assert len(roster)==41
        book.save(folder/'grammar.xlsx')
    uploads = []
    def submit(url, files, **kwargs):
        with Image.open(files['file'][1]) as image:
            uploads.append(image.size)
        job=str(len(uploads))
        return Mock(status_code=200, json=lambda:dict(data=dict(jobId=job)))

    def read(url, **kwargs):
        job = url.rsplit('/',1)[1]
        if not url.startswith('https://result.invalid/'):
            data = dict(state='done',resultUrl=dict(jsonUrl='https://result.invalid/'+job))
            return Mock(status_code=200, json=lambda:dict(data=data))
        corner = max(uploads[int(job)-1]) < 2000
        lines = ['?'] if corner else [
            '学号：001 姓名：张明华' if job=='1' else '未署名', '1. went', '2. We went to school.']
        if uploads[int(job)-1]==(1080,2100):
            index=uploads[:int(job)].count((1080,2100))
            lines=[roster[index], '1. went']
        blocks = [dict(block_content=line, block_bbox=[20,50+i*180,600,120+i*180])
                  for i,line in enumerate(lines)]
        page = dict(prunedResult=dict(parsing_res_list=blocks))
        raw = json.dumps(dict(result=dict(layoutParsingResults=[page]))).encode()
        return Mock(status_code=200, iter_content=lambda size:[raw])

    if second:
        from flask import request, jsonify
        posted=[]
        @app.after_request
        def lose_first_receipt(response):
            if request.method=='POST' and request.path=='/api/assignments/1/photos':
                posted.append(request.form.get('upload_id'))
                if len(posted)==1 and response.status_code==201:
                    response=jsonify(error='模拟回执中断')
                    response.status_code=502
            return response

    def essay_reply(config, raw, prompt, *args, **kwargs):
        if '得分条件' in prompt or 'language.type' in prompt:
            import test_translation_points as fixtures
            if '得分条件' in prompt:
                return json.dumps(dict(points=fixtures.rules()['points']))
            response=fixtures.reply()
            if '不要输出扣分编号' in prompt:
                for item in response['units'] + response['language']:
                    del item['root']
            return json.dumps(response)
        from test_essay_bands import reply
        assert second and raw is None and 'volunteer' in prompt and kwargs.get('scoring')
        return json.dumps(reply())

    with patch('settings.read_settings', offline_settings), \
            patch('paddle_cloud.requests.post', submit), patch('paddle_cloud.requests.get', read), \
            patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=False,base_url='https://mock.invalid/v1',model='mock',api_key='offline-only')), \
            patch('settings._chat', side_effect=essay_reply) as model, \
            patch('socket.socket.connect', side_effect=AssertionError('External connection blocked')), \
            make_server('127.0.0.1',0,app,threaded=True) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            subprocess.run(['node', 'scripts/check_full_e2e_flow.cjs', f'http://127.0.0.1:{server.server_port}',
                            str(folder), DEMO_EMAIL, DEMO_PASSWORD, str(width), invite, second], cwd=ROOT, check=True, timeout=150)
        finally:
            server.shutdown()
            thread.join()
            print('Paddle uploads',uploads)
    assert model.call_count == (4 if second else 0)
    assert failures == ([502] if second else []), failures
    assert uploads.count((1600,3200)) >= 2 and any(max(size)<2000 for size in uploads)
    rows = list(load_workbook(folder/'grades.xlsx',data_only=True).active.values)
    assert all(name in str(rows) for name in ('张明华','李文静')), rows
    if second:
        assert len(posted)==len(set(posted))==2 and all(posted)
        grades=list(load_workbook(folder/'grammar-grades.xlsx',data_only=True).active.values)[1:]
        assert len(grades)==41 and {r[2] for r in grades}=={f'{i:03}' for i in roster}
        assert len({r[6] for r in grades})==41 and all(r[7:9]==(1,1) for r in grades), grades[:2]
    with tempfile.TemporaryDirectory(dir=folder.parent) as work:
        snapshot, restored = Path(work)/'backup', Path(work)/'restored'
        backup_data.backup(folder, snapshot)
        backup_data.restore(snapshot, restored)
        with closing(sqlite3.connect(restored/'dictation.sqlite3')) as conn:
            assert conn.execute('SELECT count(*) FROM submissions').fetchone()[0] == (46 if second else 2)
            assert conn.execute('SELECT count(*) FROM teacher_invitations WHERE used_at IS NOT NULL').fetchone()[0] == (2 if second else 1)
        print('PASS isolated restore, uploads and consumed invitation')
    print(f'PASS {width}px teacher flow, signature crop, 3200px upload and Excel')


if __name__ == '__main__':
    out = ROOT/'outputs'
    out.mkdir(exist_ok=True)
    for width in (390, 1440):
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            tempfile.tempdir = os.environ['TEMP'] = os.environ['TMP'] = tmp
            run(Path(tmp), width)
