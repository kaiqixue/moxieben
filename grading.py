"""Strict transcription comparison: differences explain a score; they never determine partial credit."""
import re
from difflib import SequenceMatcher


SHORT_BLANK_KINDS = ('word', 'phrase', 'grammar')

# High-school English UK <-> US spelling equivalents (normalized to US canonical form for grammar matching).
_UK_TO_US_WORDS = {
    'favour': 'favor', 'favours': 'favors', 'favoured': 'favored', 'favouring': 'favoring', 'favourite': 'favorite', 'favourites': 'favorites',
    'colour': 'color', 'colours': 'colors', 'coloured': 'colored', 'colouring': 'coloring', 'colourful': 'colorful',
    'honour': 'honor', 'honours': 'honors', 'honoured': 'honored', 'honouring': 'honoring', 'honourable': 'honorable',
    'humour': 'humor', 'humours': 'humors', 'humoured': 'humored', 'humorous': 'humorous',
    'labour': 'labor', 'labours': 'labors', 'laboured': 'labored', 'labouring': 'laboring',
    'neighbour': 'neighbor', 'neighbours': 'neighbors', 'neighbourhood': 'neighborhood', 'neighbouring': 'neighboring',
    'behaviour': 'behavior', 'behaviours': 'behaviors', 'behavioural': 'behavioral',
    'flavour': 'flavor', 'flavours': 'flavors', 'flavoured': 'flavored',
    'rumour': 'rumor', 'rumours': 'rumors', 'rumoured': 'rumored',
    'realise': 'realize', 'realises': 'realizes', 'realised': 'realized', 'realising': 'realizing',
    'organise': 'organize', 'organises': 'organizes', 'organised': 'organized', 'organising': 'organizing', 'organisation': 'organization',
    'recognise': 'recognize', 'recognises': 'recognizes', 'recognised': 'recognized', 'recognising': 'recognizing',
    'apologise': 'apologize', 'apologises': 'apologizes', 'apologised': 'apologized', 'apologising': 'apologizing',
    'criticise': 'criticize', 'criticises': 'criticizes', 'criticised': 'criticized', 'criticising': 'criticizing',
    'emphasise': 'emphasize', 'emphasises': 'emphasizes', 'emphasised': 'emphasized', 'emphasising': 'emphasizing',
    'memorise': 'memorize', 'memorises': 'memorizes', 'memorised': 'memorized', 'memorising': 'memorizing',
    'summarise': 'summarize', 'summarises': 'summarizes', 'summarised': 'summarized', 'summarising': 'summarizing',
    'symbolise': 'symbolize', 'symbolises': 'symbolizes', 'symbolised': 'symbolized', 'symbolising': 'symbolizing',
    'specialise': 'specialize', 'specialises': 'specializes', 'specialised': 'specialized', 'specialising': 'specializing',
    'modernise': 'modernize', 'modernises': 'modernizes', 'modernised': 'modernized', 'modernising': 'modernizing',
    'analyse': 'analyze', 'analyses': 'analyzes', 'analysed': 'analyzed', 'analysing': 'analyzing',
    'centre': 'center', 'centres': 'centers', 'centred': 'centered', 'centring': 'centering',
    'theatre': 'theater', 'theatres': 'theaters',
    'metre': 'meter', 'metres': 'meters', 'kilometre': 'kilometer', 'kilometres': 'kilometers',
    'fibre': 'fiber', 'fibres': 'fibers', 'litre': 'liter', 'litres': 'liters',
    'travelled': 'traveled', 'travelling': 'traveling', 'traveller': 'traveler', 'travellers': 'travelers',
    'cancelled': 'canceled', 'cancelling': 'canceling',
    'labelled': 'labeled', 'labelling': 'labeling',
    'modelled': 'modeled', 'modelling': 'modeling',
    'marvelled': 'marveled', 'marvelling': 'marveling',
    'signalled': 'signaled', 'signalling': 'signaling',
    'fuelled': 'fueled', 'fuelling': 'fueling',
    'quarrelled': 'quarreled', 'quarrelling': 'quarreling',
    'defence': 'defense', 'defences': 'defenses', 'offence': 'offense', 'offences': 'offenses',
    'licence': 'license', 'licences': 'licenses', 'practise': 'practice', 'practises': 'practices', 'practised': 'practiced', 'practising': 'practicing',
    'programme': 'program', 'programmes': 'programs',
    'grey': 'gray', 'catalogue': 'catalog', 'dialogue': 'dialog',
    'judgement': 'judgment', 'ageing': 'aging', 'skilful': 'skillful',
    'fulfil': 'fulfill', 'fulfils': 'fulfills', 'enrol': 'enroll', 'enrols': 'enrolls',
    'jewellery': 'jewelry', 'cheque': 'check', 'tyre': 'tyre', 'plough': 'plow',
    'mould': 'mold', 'aeroplane': 'airplane', 'pyjamas': 'pajamas',
    'aluminium': 'aluminum', 'artefact': 'artifact', 'cosy': 'cozy', 'sceptical': 'skeptical',
}


def _canonical_grammar_spelling(text):
    def repl(match):
        word = match.group(0)
        mapped = _UK_TO_US_WORDS.get(word.lower())
        if not mapped:
            return word
        if word.isupper():
            return mapped.upper()
        if word[0].isupper():
            return mapped[0].upper() + mapped[1:]
        return mapped
    return re.sub(r'[A-Za-z]+', repl, text)


def normalize(text):
    return ' '.join(text.split())


def normalize_for_kind(text, kind=None):
    s = normalize(text or '')
    if kind in SHORT_BLANK_KINDS:
        s = re.sub(r'^[\s.,;:!?_＿·•\-—]+|[\s.,;:!?_＿·•\-—]+$', '', s)
        s = normalize(s)
    return s


def compare(actual, expected, variants, *, kind=None):
    actual = normalize_for_kind(actual, kind)
    accepted = [normalize_for_kind(expected, kind), *(normalize_for_kind(v, kind) for v in variants)]
    matched = actual in accepted
    if not matched and kind == 'grammar':
        canonical_actual = _canonical_grammar_spelling(actual)
        leading_lower = (canonical_actual[0].lower() + canonical_actual[1:]) if canonical_actual else canonical_actual
        for a in accepted:
            ca = _canonical_grammar_spelling(a)
            # Mid-sentence lowercase grammar answers tolerate leading uppercase (e.g. handwritten 'When' == 'when');
            # sentence-initial uppercase answers (e.g. 'What') and mid-word capitals (e.g. 'adopteD') stay strict.
            if ca == canonical_actual or (a == a.lower() and ca == leading_lower):
                matched = True
                break
    target = actual if matched else accepted[0]
    # Keep punctuation as separate tokens; similarity is used only to display differences.
    tokenize = lambda s: re.findall(r"\w+|[^\w\s]|\s+", s, flags=re.UNICODE)
    a, b = tokenize(target), tokenize(actual)
    diff = [{'op': op, 'expected': ''.join(a[i:j]), 'actual': ''.join(b[k:l])}
            for op, i, j, k, l in SequenceMatcher(None, a, b, autojunk=False).get_opcodes()]
    return {'matched': matched, 'diff': diff}
