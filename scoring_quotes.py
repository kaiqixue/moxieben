"""Exact unique citations, optionally canonicalizing whitespace only."""
import re
from scoring_contract import anchor_quote,ContractError

def resolve_quote(quote,text,*,whitespace=False):
    if not isinstance(quote,str) or not quote.strip():raise ContractError('evidence_span_invalid')
    try:
        a,b=anchor_quote(quote,text,None,None)
        return a,b,text[a:b]
    except ContractError as error:
        if not whitespace or str(error)!='evidence_quote_mismatch':raise
    # Lookahead counts overlapping matches too. No punctuation/case/fuzzy repair.
    parts=re.split(r'(\s+)',quote.strip())
    pattern=''.join(r'\s+' if p.isspace() else re.escape(p) for p in parts)
    hits=list(re.finditer('(?=('+pattern+'))',text))
    if not hits:raise ContractError('evidence_quote_mismatch')
    if len(hits)!=1:raise ContractError('evidence_ambiguous')
    a,b=hits[0].span(1)
    return a,b,text[a:b]
