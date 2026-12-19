import io
import re
import unittest
from unittest.mock import patch

from docx import Document
import test_practice_workspace as base


class PracticeDocumentTests(unittest.TestCase):
    setUp = base.PracticeTests.setUp

    def upload(self, raw, filename='answer.docx'):
        token = re.search('name="csrf-token" content="([^"]+)"', self.a.get('/').text)[1]
        return self.a.post('/api/practice/import-document', data={'file': (io.BytesIO(raw), filename)}, headers={'X-CSRF-Token': token})

    def test_document_preserves_student_errors_without_scoring_or_creating_trials(self):
        document = Document()
        document.add_paragraph('We was happy. We did not leave.')
        document.add_paragraph('Only by try can we learn.')
        stream = io.BytesIO()
        document.save(stream)
        with patch('settings._open') as provider:
            result = self.upload(stream.getvalue())
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json['text'], 'We was happy. We did not leave.\nOnly by try can we learn.')
            self.assertEqual(self.a.get('/api/practice').json['sessions'], [])
            provider.assert_not_called()

    def test_invalid_empty_large_and_unauthenticated_documents_are_rejected(self):
        self.assertEqual(self.upload(b'invalid').status_code, 400)
        self.assertEqual(self.upload(b'old Word', 'answer.doc').status_code, 400)
        self.assertEqual(self.upload(b'x'*(5*1024*1024+1)).status_code, 400)
        document = Document()
        stream = io.BytesIO()
        document.save(stream)
        self.assertEqual(self.upload(stream.getvalue()).status_code, 400)
        anonymous = self.app.test_client()
        self.assertIn(anonymous.post('/api/practice/import-document').status_code, (302, 303, 401, 403))


if __name__ == '__main__':
    unittest.main()
