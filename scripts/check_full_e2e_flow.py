"""Run from the project with PLAYWRIGHT_MODULE set. No external services."""
import json
import os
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
from scripts.check_scoring_integration import demo_client, csrf_headers, DEMO_EMAIL, DEMO_PASSWORD


def run(folder, width):
    app = create_app(dict(TESTING=True, DATA_DIR=str(folder), TEACHER_TENANT_MODE=True,
                          GRADING_JOBS_AUTOSTART=True))
    failures = []
    @app.after_request
    def check(response):
        if response.status_code >= 500:
            failures.append(response.status_code)
        return response

    client = demo_client(app)
    response = client.patch('/api/settings', headers=csrf_headers(client),
                            json=dict(provider='paddle_cloud', paddle_token='synthetic-only'))
    assert response.status_code == 200, response.json
    book = Workbook()
    for row in [('学号','姓名'), ('001','张明华'), ('002','李文静')]:
        book.active.append(row)
    book.save(folder/'class.xlsx')
    for i in (1, 2):
        image = Image.new('RGB', (1800,3600), 'white')
        ImageDraw.Draw(image).multiline_text((50,50), f'00{i}\n1. went\n2. We went to school.', fill='black')
        image.save(folder/f'{i}.png')

    uploads = []
    def submit(url, files, **kwargs):
        with Image.open(files['file'][1]) as image:
            uploads.append(image.size)
        return Mock(status_code=200, json=lambda:dict(data=dict(jobId=str(len(uploads)))))

    def read(url, **kwargs):
        job = url.rsplit('/',1)[1]
        if not url.startswith('https://result.invalid/'):
            data = dict(state='done',resultUrl=dict(jsonUrl='https://result.invalid/'+job))
            return Mock(status_code=200, json=lambda:dict(data=data))
        corner = max(uploads[int(job)-1]) < 2000
        lines = ['?'] if corner else [
            '学号：001 姓名：张明华' if job=='1' else '未署名', '1. went', '2. We went to school.']
        blocks = [dict(block_content=line, block_bbox=[20,50+i*180,600,120+i*180])
                  for i,line in enumerate(lines)]
        page = dict(prunedResult=dict(parsing_res_list=blocks))
        raw = json.dumps(dict(result=dict(layoutParsingResults=[page]))).encode()
        return Mock(status_code=200, iter_content=lambda size:[raw])

    with patch('paddle_cloud.requests.post', submit), patch('paddle_cloud.requests.get', read), \
            patch('settings._chat', side_effect=AssertionError('Unexpected model request')), \
            patch('socket.socket.connect', side_effect=AssertionError('External connection blocked')), \
            make_server('127.0.0.1',0,app,threaded=True) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            subprocess.run(['node', 'scripts/check_full_e2e_flow.cjs', f'http://127.0.0.1:{server.server_port}',
                            str(folder), DEMO_EMAIL, DEMO_PASSWORD, str(width)], cwd=ROOT, check=True, timeout=150)
        finally:
            server.shutdown()
            thread.join()
            print('Paddle uploads',uploads)
    assert not failures and uploads.count((1600,3200)) >= 2 and any(max(size)<2000 for size in uploads)
    rows = list(load_workbook(folder/'grades.xlsx',data_only=True).active.values)
    assert all(name in str(rows) for name in ('张明华','李文静')), rows
    print(f'PASS {width}px teacher flow, signature crop, 3200px upload and Excel')


if __name__ == '__main__':
    out = ROOT/'outputs'
    out.mkdir(exist_ok=True)
    for width in (390, 1440):
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            tempfile.tempdir = os.environ['TEMP'] = os.environ['TMP'] = tmp
            run(Path(tmp), width)
