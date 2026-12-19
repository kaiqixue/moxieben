"""Tests for local worksheet preprocessing (auto-crop + ink enhance) and vlm_direct OCR provider."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from image_preprocess import build_strip_collage, map_box_to_original, preprocess_worksheet


def _desk_worksheet_png(width=800, height=1000):
    """Create a synthetic worksheet photo sitting on a green desk with uneven shadow."""
    im = Image.new('RGB', (width, height), (92, 128, 102))  # green desk
    draw = ImageDraw.Draw(im)
    # Paper region: x=100..650, y=80..900 (covers ~56% of area)
    draw.rectangle([100, 80, 650, 900], fill=(215, 215, 212))
    # Simulated dark handwritten strokes
    draw.rectangle([140, 120, 260, 145], fill=(45, 45, 50))
    draw.rectangle([140, 220, 520, 240], fill=(55, 55, 60))
    buf = io.BytesIO()
    im.save(buf, format='PNG')
    return buf.getvalue()


class ImagePreprocessTests(unittest.TestCase):
    def test_auto_crop_removes_green_desk_and_maps_coordinates_back(self):
        raw = _desk_worksheet_png()
        out_png, meta = preprocess_worksheet(raw, crop_paper=True, enhance_ink=True, max_dim=1200)
        self.assertTrue(meta['cropped'], meta)
        self.assertTrue(meta['enhanced'])
        self.assertEqual(meta['orig_width'], 800)
        self.assertEqual(meta['orig_height'], 1000)
        left, top, right, bottom = meta['crop_box']
        self.assertGreater(left, 50)
        self.assertLess(right, 720)
        self.assertGreater(top, 40)
        self.assertLess(bottom, 950)
        # Verify returned PNG is valid and smaller than original full desk
        with Image.open(io.BytesIO(out_png)) as out_im:
            self.assertEqual(out_im.size, (meta['out_width'], meta['out_height']))
        mapped = map_box_to_original([0, 0, meta['out_width'], meta['out_height']], meta)
        self.assertEqual(mapped, meta['crop_box'])

    def test_full_bleed_white_scan_is_not_overcropped(self):
        im = Image.new('RGB', (600, 800), (248, 248, 248))
        buf = io.BytesIO()
        im.save(buf, format='PNG')
        _, meta = preprocess_worksheet(buf.getvalue(), crop_paper=True, enhance_ink=True)
        self.assertFalse(meta['cropped'])
        self.assertEqual(meta['crop_box'], [0, 0, 600, 800])

    def test_strip_collage_stacks_strips_and_boosts_blue_ink(self):
        strips = []
        for idx in range(2):
            im = Image.new('RGB', (600, 120), (245, 245, 245))
            draw = ImageDraw.Draw(im)
            # Simulated blue pen handwriting stroke
            draw.rectangle([80, 40, 260, 75], fill=(45, 95, 195))
            buf = io.BytesIO()
            im.save(buf, format='PNG')
            enh, _ = preprocess_worksheet(buf.getvalue(), crop_paper=False, enhance_ink=True, boost_colored_ink=True)
            strips.append(enh)
        collage = build_strip_collage(strips, gap=20, max_width=1800)
        with Image.open(io.BytesIO(collage)) as out_im:
            # 600px strips get upscaled 1.5x -> 900px wide, 180px tall each, plus 20px gap = 380px tall
            self.assertEqual(out_im.size[0], 900)
            self.assertEqual(out_im.size[1], 380)


class VlmDirectProviderTests(unittest.TestCase):
    def setUp(self):
        from app import create_app
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = create_app(dict(TESTING=True, DATA_DIR=self.tmp.name, CSRF_TOKEN='tok', GRADING_JOBS_AUTOSTART=False))
        self.client = self.app.test_client()
        self.headers = {'X-CSRF-Token': 'tok'}

    def test_vlm_direct_requires_ai_config_then_transcribes_name_and_answers(self):
        # Without AI config saved, switching OCR provider to vlm_direct is rejected cleanly
        bad = self.client.patch('/api/settings', json={'provider': 'vlm_direct'}, headers=self.headers)
        self.assertEqual(bad.status_code, 400)
        # Configure AI service
        ai_ok = self.client.patch('/api/settings/ai-review', json={
            'enabled': True, 'base_url': 'https://fake.invalid/v1', 'model': 'vlm-test', 'api_key': 'sk-test-123'
        }, headers=self.headers)
        self.assertEqual(ai_ok.status_code, 200, ai_ok.json)
        # Now switching OCR provider to vlm_direct succeeds
        ok = self.client.patch('/api/settings', json={'provider': 'vlm_direct'}, headers=self.headers)
        self.assertEqual(ok.status_code, 200, ok.json)
        self.assertEqual(ok.json['provider'], 'vlm_direct')

        img_path = Path(self.tmp.name) / 'sheet.png'
        img_path.write_bytes(_desk_worksheet_png())
        reply = '```json\n' + json.dumps({
            'student_name': '谢思琦',
            'student_code': '280110',
            'class_name': '',
            'items': [
                {'number': '1', 'answer': 'when'},
                {'number': '3', 'answer': 'is favored'},
                {'number': '4', 'answer': 'why'},
                {'number': '5', 'answer': ''},
            ],
        }, ensure_ascii=False) + '\n```'
        from settings import recognize_selected
        with self.app.app_context(), patch('settings._chat', return_value=reply) as mock_chat:
            result = recognize_selected(self.app.extensions['grading_jobs'].db, img_path, lambda p: None)
        self.assertEqual(mock_chat.call_count, 1)
        self.assertEqual(result['provider'], 'vlm_direct')
        self.assertTrue(result['cropped'])
        texts = [b['text'] for b in result['blocks']]
        self.assertEqual(texts, ['学号：280110 姓名：谢思琦', '1. when', '3. is favored', '4. why'])

    def test_auto_provider_routes_short_blanks_to_paddle_and_writing_to_vlm_direct(self):
        self.client.patch('/api/settings/ai-review', json={
            'enabled': True, 'base_url': 'https://fake.invalid/v1', 'model': 'vlm-test', 'api_key': 'sk-test-123'
        }, headers=self.headers)
        res = self.client.patch('/api/settings', json={
            'provider': 'auto', 'paddle_token': 'ptok-123',
            'paddle_url': 'https://paddleocr.aistudio-app.com/api/v2/ocr/jobs', 'paddle_model': 'PaddleOCR-VL-1.6',
        }, headers=self.headers)
        self.assertEqual(res.status_code, 200, res.json)
        self.assertEqual(res.json['provider'], 'auto')

        img_path = Path(self.tmp.name) / 'sheet2.png'
        img_path.write_bytes(_desk_worksheet_png())
        from settings import recognize_selected, task_prefers_vlm
        db_fn = self.app.extensions['grading_jobs'].db

        # Short-blank task -> routes to paddle_cloud
        with self.app.app_context(), \
             patch('paddle_cloud.recognize', return_value={'blocks': [{'id': 0, 'text': '1. when', 'box': [0, 0, 10, 10]}], 'provider': 'paddle_cloud'}) as p_mock, \
             patch('settings._chat') as v_mock:
            r_short = recognize_selected(db_fn, img_path, lambda p: None, prefer_vlm=False)
        self.assertEqual(r_short['provider'], 'paddle_cloud')
        p_mock.assert_called_once()
        v_mock.assert_not_called()

        # Essay / translation task -> routes to vlm_direct
        reply = json.dumps({'student_name': '李华', 'student_code': '', 'class_name': '', 'items': [{'number': '1', 'answer': 'Dear Sam, hello.'}]})
        with self.app.app_context(), \
             patch('paddle_cloud.recognize') as p_mock, \
             patch('settings._chat', return_value=reply) as v_mock:
            r_long = recognize_selected(db_fn, img_path, lambda p: None, prefer_vlm=True)
        self.assertEqual(r_long['provider'], 'vlm_direct')
        p_mock.assert_not_called()
        v_mock.assert_called_once()

        # Verify task_prefers_vlm classification
        t_grammar = self.client.post('/api/tasks', json={'name': 'G', 'questions': [{'number': 1, 'kind': 'grammar', 'answer': 'when', 'points': 1}]}, headers=self.headers).json['id']
        t_essay = self.client.post('/api/tasks', json={'name': 'E', 'questions': [{'number': 1, 'kind': 'essay', 'answer': '', 'points': 25}]}, headers=self.headers).json['id']
        with db_fn() as conn:
            self.assertFalse(task_prefers_vlm(conn, t_grammar))
            self.assertTrue(task_prefers_vlm(conn, t_essay))


if __name__ == '__main__':
    unittest.main()
