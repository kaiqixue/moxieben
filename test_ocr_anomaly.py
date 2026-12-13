"""Offline checks for English short-blank transcription risk."""
import unittest
from unittest.mock import patch

import ocr_anomaly as ocr
import settings


class AnomalyTests(unittest.TestCase):
    q = dict(kind='grammar',hint='adopt',answer='have adopted',number=5)

    def test_flags_fragments_and_unrelated_tokens(self):
        for text,code in [('maxed opted','off_family_token'),('opted','off_family_token'),
                          ('ad adop','garbled_fragment'),('adop','garbled_fragment'),
                          ('x adopted','garbled_fragment'),('maxed adopted','off_family_token')]:
            with self.subTest(text=text):
                report=ocr.detect_ocr_anomaly(text,self.q)
                self.assertTrue(report['is_ood'])
                self.assertIn(code,report['reasons'])
                self.assertEqual(report['severity'],'high')

    def test_normal_forms_and_typos_are_not_automatic_outliers(self):
        for text in ['adopt','adopted','adopts','has adopted','have been adopting','adoption','adpot','adoptted']:
            with self.subTest(text=text):
                self.assertFalse(ocr.detect_ocr_anomaly(text,self.q)['is_ood'])
        for hint,form in [('bring','brought'),('write','wrote'),('write','written'),('teach','taught'),
                          ('think','thought'),('go','went'),('go','gone'),('good','better'),
                          ('good','best'),('child','children'),('go','go')]:
            q=dict(self.q,hint=hint,answer=hint)
            self.assertFalse(ocr.detect_ocr_anomaly(form,q,peer_counts={form:1})['is_ood'],form)

    def test_context_and_function_words(self):
        q=dict(self.q,hint='',context='(4) ___ (give) Western societies (5) ____ (adopt)')
        self.assertTrue(ocr.detect_ocr_anomaly('maxed opted',q)['is_ood'])
        self.assertFalse(ocr.detect_ocr_anomaly('adopts',q)['is_ood'])
        q=dict(self.q,hint='',answer='with')
        self.assertTrue(ocr.detect_ocr_anomaly('lunch',q)['is_ood'])
        self.assertFalse(ocr.detect_ocr_anomaly('between',q)['is_ood'])

    def test_characters_length_variants_and_scope(self):
        for kind in ocr.KINDS:
            q=dict(kind=kind,answer='book',variants=['a book'])
            for text in ['b00k','垃圾','a book over here','?##','book�']:
                self.assertTrue(ocr.detect_ocr_anomaly(text,q)['is_ood'],text)
            self.assertFalse(ocr.detect_ocr_anomaly('a red book',q)['is_ood'])
            self.assertFalse(ocr.detect_ocr_anomaly("isn't",q)['is_ood'])
        self.assertFalse(ocr.detect_ocr_anomaly('垃圾',dict(kind='essay'))['is_ood'])
        self.assertFalse(ocr.detect_ocr_anomaly('maxed opted',dict(self.q,variants=['maxed opted']))['is_ood'])

    def test_peer_counts_need_independent_signal(self):
        for word,count,expected in [('adpot',1,True),('adpot',2,False),('adopted',1,False),('has adopted',1,False)]:
            report=ocr.detect_ocr_anomaly(word,self.q,peer_counts={word:count})
            self.assertEqual(report['is_ood'],expected)
            if expected:self.assertEqual(report['severity'],'medium')
        self.assertFalse(ocr.detect_ocr_anomaly('adpot',dict(self.q,confirmed=True),peer_counts={'adpot':1})['is_ood'])

    def test_reread_prompt_never_receives_reference_or_ocr_guess(self):
        with patch('settings._chat',return_value='[]') as chat:
            settings.reread_page(dict(api_key='synthetic'),b'image',[5])
            page=chat.call_args.args[2]
            chat.return_value='{"status":"ambiguous","transcript":""}'
            settings.reread_handwriting(dict(api_key='synthetic'),b'image',5)
            crop=chat.call_args.args[2]
        for prompt in [page,crop]:
            self.assertNotIn('have adopted',prompt)
            self.assertNotIn('maxed opted',prompt)
            self.assertIn('5',prompt)
