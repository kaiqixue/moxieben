import io
from unittest import TestCase
from unittest.mock import patch

from app import create_app
import base64
import json
from pathlib import Path


class SettingsTests(TestCase):
    def test_page_reread_extracts_json_and_isolates_invalid_questions(self):
        import settings
        config={'base_url':'https://example.test/v1','model':'vision','api_key':'secret'}
        reply='结果如下：```json\n[{"number":"1","status":"readable","transcript":"receive","note":"ok"}, {"number":2,"status":"readable","transcript":"!!!"}]\n```'
        with patch('settings._chat',return_value='题号 [1, 2] '+reply+' 请核对。'):
            result=settings.reread_page(config,b'png',[1,2])
        self.assertEqual(result,[{'number':1,'status':'readable','transcript':'receive'},
                                 {'number':2,'status':'ambiguous','transcript':''}])

    def test_page_reread_requires_json_array_and_keeps_api_key_guard(self):
        import settings
        config={'base_url':'https://example.test/v1','model':'vision','api_key':'secret'}
        for reply in ('[]', '[null, 1, {}]'):
            with patch('settings._chat',return_value=reply):
                self.assertEqual(settings.reread_page(config,b'png',[1]),[])
        for reply in ('没有数组','[{"number":1,"status":"readable","transcript":"secret"}]',
                      r'[{"number":1,"status":"readable","transcript":"secr\u0065t"}]', 'secret: []'):
            with self.subTest(reply=reply), patch('settings._chat',return_value=reply):
                with self.assertRaises(settings.VisualReviewError) as caught:
                    settings.reread_page(config,b'png',[1])
                self.assertEqual(str(caught.exception),'response_format')

    def test_page_reread_only_accepts_requested_numbers_and_valid_short_text(self):
        import settings
        items=[None,{},dict(number=True),dict(number=1.0),dict(number='9'*5000),
               dict(number=99),dict(number='3.0'),dict(number='3',status='blank',transcript='guess')]
        items.extend(dict(number=n,status='readable',transcript=t)
                     for n,t in enumerate(['a'*161,'a\nb',None,'123','go '*21,'went'],4))
        with patch('settings._chat',return_value='[说明] '+json.dumps(items)+' 完毕'):
            result=settings.reread_page(dict(api_key='secret'),b'png',list(range(1,10)))
        self.assertEqual(result,[dict(number=3,status='blank',transcript='')]+[
            dict(number=n,status='ambiguous',transcript='') for n in range(4,9)]+[items[-1]])

    def test_handwriting_rejects_invalid_reading_or_secret(self):
        import settings
        for reply in ('{"status":"readable"}','{"status":"readable","transcript":"3. went"}',
                      '{"status":"readable","transcript":"went","note":"secret"}','no object'):
            with self.subTest(reply=reply),patch('settings._chat',return_value=reply):
                with self.assertRaises(ValueError) as caught:
                    settings.reread_handwriting(dict(api_key='secret'),b'png',3)
                self.assertEqual(settings.visual_error_code(caught.exception),'response_format')

    def test_handwriting_reread_tolerates_explanation_and_clears_uncertain_text(self):
        import settings
        config={'base_url':'https://example.test/v1','model':'vision','api_key':'secret'}
        for status in ('unreadable','blank','ambiguous'):
            reply=f'识别结果：```json\n{{"status":"{status}","transcript":"guess","reason":"unclear"}}\n```'
            with self.subTest(status=status), patch('settings._chat',return_value=reply):
                self.assertEqual(settings.reread_handwriting(config,b'png',3),
                                 {'status':status,'transcript':''})

    def test_deepseek_image_transcription_disables_thinking_only_on_official_endpoint(self):
        import settings
        response=__import__('unittest').mock.MagicMock()
        response.__enter__.return_value=response
        response.read.return_value=json.dumps({'choices':[{'message':{'content':'[]'},'finish_reason':'stop'}]}).encode()
        for url,raw,expected in [('https://api.deepseek.com/v1',b'png',True),('https://other.example.test/v1',b'png',False),('https://api.deepseek.com',None,False)]:
            with patch('settings._open',return_value=response) as network:
                settings._chat(dict(base_url=url,model='deepseek-flash',api_key='secret'),raw,'test',2048)
            sent=json.loads(network.call_args.args[0].data)
            self.assertEqual(sent.get('thinking'),{'type':'disabled'} if expected else None)

    def test_chat_sends_student_and_reference_images_in_one_request(self):
        import settings
        response=__import__('unittest').mock.MagicMock()
        response.__enter__.return_value=response
        response.read.return_value=json.dumps({'choices':[{'message':{'content':'{}'},'finish_reason':'stop'}]}).encode()
        with patch('settings._open',return_value=response) as network:
            settings._chat(dict(base_url='https://api.deepseek.com/v1',model='deepseek-flash',api_key='secret'),[b'student',b'answer-key'],'grade',2048)
        sent=json.loads(network.call_args.args[0].data)
        images=[part for part in sent['messages'][0]['content'] if part['type']=='image_url']
        self.assertEqual(len(images),2)
        self.assertEqual([base64.b64decode(part['image_url']['url'].split(',')[1]) for part in images],[b'student',b'answer-key'])

    def test_visual_provider_errors_keep_safe_failure_categories(self):
        import settings
        cases = [('接口返回 HTTP 400：private-key', 'request_rejected'),
                 ('接口返回 HTTP 404：private-key', 'endpoint_or_model'),
                 ('接口返回 HTTP 413：private-key', 'image_too_large'),
                 ('接口返回 HTTP 500：private-key', 'service_unavailable'),
                 ('识别内容被接口截断，请拆分照片后重试。', 'output_truncated'),
                 ('接口没有返回识别文字，请确认模型支持图片。', 'empty_response'),
                 ('请先填写并保存 API 地址、模型名和 API Key。', 'configuration')]
        for message, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(settings.visual_error_code(ValueError(message)),expected)
                self.assertNotIn('private-key',settings.visual_error_message(expected))

    def test_text_only_chat_errors_do_not_mention_photos_or_ocr(self):
        import settings
        cfg = dict(base_url='https://example.test/v1', model='text-model', api_key='sk-secret')
        for payload in (
            {'choices': [{'message': {'content': 'partial'}, 'finish_reason': 'length'}]},
            {'choices': [{'message': {'content': ''}, 'finish_reason': 'stop'}]},
        ):
            response = __import__('unittest').mock.MagicMock()
            response.__enter__.return_value = response
            response.read.return_value = json.dumps(payload).encode()
            with patch('settings._open', return_value=response):
                with self.assertRaises(settings.ModelResponseError) as ctx:
                    settings._chat(cfg, None, 'grade', 2048, scoring=True)
                self.assertNotIn('照片', str(ctx.exception))
                self.assertNotIn('识别文字', str(ctx.exception))

    def setUp(self):
        import tempfile
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.app=create_app({'TESTING':True,'DATA_DIR':self.tmp.name,'CSRF_TOKEN':'test'})
        self.client=self.app.test_client(); self.headers={'X-CSRF-Token':'test'}

    def test_settings_are_masked_and_provider_can_be_changed(self):
        response=self.client.get('/api/settings')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json['provider'],'local')
        response=self.client.patch('/api/settings',json={
            'provider':'openai_compatible','base_url':'https://example.test/v1',
            'model':'vision-model','api_key':'sk-secret-value'},headers=self.headers)
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        self.assertTrue(response.json['api_key_configured'])
        self.assertNotIn('sk-secret',response.get_data(as_text=True))
        stored=self.client.get('/api/settings').json
        self.assertEqual(stored['model'],'vision-model')
        self.assertNotIn('sk-secret',str(stored))
        self.client.patch('/api/settings',json={'model':'updated'},headers=self.headers)
        self.assertTrue(self.client.get('/api/settings').json['api_key_configured'])
        self.assertEqual(self.client.get('/api/settings').json['provider'],'openai_compatible')
        response=self.client.patch('/api/settings',json={'provider':'local','api_key':''},headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.assertFalse(self.client.get('/api/settings').json['api_key_configured'])

    @patch('settings.test_openai_compatible', return_value={'ok':True,'message':'连接成功'})
    def test_cloud_connection_test_does_not_expose_key(self, test_call):
        self.client.patch('/api/settings',json={'provider':'openai_compatible','base_url':'https://example.test/v1','model':'m','api_key':'sk-secret'},headers=self.headers)
        response=self.client.post('/api/settings/test',headers=self.headers)
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        self.assertNotIn('sk-secret',response.get_data(as_text=True))
        test_call.assert_called_once()

    def test_cloud_image_request_and_safe_errors(self):
        import settings
        from PIL import Image
        image = Path(self.tmp.name) / 'sample.png'
        Image.new('RGB', (100, 50), 'white').save(image)
        response = __import__('unittest').mock.MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps({'choices':[{'message':{'content':
            '```json\n{"blocks":[{"text":"1. recieve","box":[0,0,100,50]}]}\n```'}}]}).encode()
        with patch('settings._open', return_value=response) as network:
            result = settings.recognize_openai(image, {'base_url':'https://example.test/v1', 'model':'vision', 'api_key':'secret'})
        self.assertEqual(result['blocks'][0]['text'], '1. recieve')
        self.assertIsNone(result['blocks'][0]['confidence'])
        sent = json.loads(network.call_args.args[0].data)
        self.assertEqual(sent['model'], 'vision')
        url = sent['messages'][0]['content'][1]['image_url']['url']
        with Image.open(io.BytesIO(base64.b64decode(url.split(',')[1]))) as decoded:
            self.assertEqual(decoded.size, (100,50))
        self.assertNotIn('receive', sent['messages'][0]['content'][0]['text'])
        self.client.patch('/api/settings',json={'provider':'openai_compatible','base_url':'https://example.test/v1','model':'m','api_key':'sk-secret'},headers=self.headers)
        with patch('settings.test_openai_compatible',side_effect=RuntimeError('failed sk-secret')):
            result = self.client.post('/api/settings/test',headers=self.headers)
        self.assertNotIn('sk-secret', result.get_data(as_text=True))
        self.assertEqual(result.status_code,400)
        self.assertEqual(self.client.patch('/api/settings',json={'base_url':'file:///private','provider':'openai_compatible'},headers=self.headers).status_code,400)
        response.read.return_value=json.dumps({'choices':[{'message':{'content':'1. recieve'},'finish_reason':'length'}]}).encode()
        with patch('settings._open',return_value=response), self.assertRaisesRegex(ValueError,'截断'):
            settings.recognize_openai(image,{'base_url':'https://example.test/v1','model':'vision','api_key':'secret'})

    def test_selected_provider_routes_both_existing_and_batch_ocr(self):
        from PIL import Image
        buf=io.BytesIO(); Image.new('RGB',(100,50),'white').save(buf,'PNG')
        task=self.client.post('/api/tasks',json={'name':'test','questions':[{'number':1,'kind':'word','answer':'receive','points':1}]},headers=self.headers).json
        sid=self.client.post(f"/api/tasks/{task['id']}/submissions",json={'student_code':'001'},headers=self.headers).json['id']
        uploaded=self.client.post(f'/api/submissions/{sid}/pages',data={'image':(io.BytesIO(buf.getvalue()),'p.png')},headers=self.headers)
        uploaded.request.environ['wsgi.input'].close()
        self.client.patch('/api/settings',json={'provider':'openai_compatible','base_url':'https://example.test/v1','model':'m','api_key':'secret'},headers=self.headers)
        with patch('settings.recognize_openai',return_value={'blocks':[],'model':'cloud-test'}) as cloud, patch('app.recognize') as local:
            result=self.client.post(f"/api/pages/{uploaded.json['id']}/ocr",json={},headers=self.headers)
        self.assertEqual(result.status_code,200)
        cloud.assert_called_once(); local.assert_not_called()
