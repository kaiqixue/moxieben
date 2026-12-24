"""Teacher essay bands: one judgement per dimension, not per-error arithmetic."""
import json,re,hashlib
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from scoring_quotes import resolve_quote

VERSION='practice-essay-bands-v2'
PROMPT_REVISION='essay-unified-20261224-v5'
RADAR=dict(relevance='切题度',development='内容充实度',vocabulary='词汇丰富度',grammar='语法准确性',variety='句式多样性',coherence='逻辑连贯性',structure='结构清晰度')
DESCRIPTIONS={
 'content':[
  '完全跑题、有效信息极少、严重不足或可证实的全文抄录。',
  '遗漏核心要点，任务未完成；明显偏题或内容零散，无明确主线。',
  '覆盖大部分要点，遗漏次要信息；基本切题但局部偏离，内容单薄、缺少支撑或有逻辑断层。',
  '覆盖全部核心要点，仅缺极次要细节；整体切题，观点较清晰，有支撑但发展笼统，立意合理。',
  '覆盖所有必答要点，紧扣主题；内容具体、逻辑自洽，有细节支持，立意及发展服务交际目的与读者。'],
 'language':[
  '语言支离破碎，拼写错误密集，零星单词可辨，无法读懂。',
  '词汇匮乏、错误密集，简单句堆砌，无有效变化，严重影响可读性。',
  '基本表意清楚或可辨，但基础结构问题在不同句子中多处反复出现，语言控制不够稳定；或词汇句式有限、误用较多，部分句子影响理解。不能因全文仍可读就自动升入二档。',
  '词汇能较充分表意，有有效句式变化；基础结构总体稳定，问题以偶发或局部小错为主，表达基本得体。须综合准确性、可读性与表达范围，通顺或仅无硬错但句式词汇偏基础平淡者落在二档中下沿（7–7.5），不按错误条数给分。',
  '词汇准确丰富、搭配自然；恰当熟练运用高中核心句式，表达多样得体；偶发笔误不影响整体质量，不以错误次数机械定档。'],
 'organization':[
  '完全不成篇，无组织结构。',
  '无清晰结构，表意顺序混乱，逻辑严重断裂。',
  '结构混乱或分层不合理，逻辑关系不清，上下文有断层。',
  '结构较清晰、分段基本合理，衔接基本正确，局部过渡稍生硬。',
  '段落层次清晰，符合文体；因果、转折、让步、递进等关系使用恰当，上下文自然连贯，整体性强。']}
RULES=[
 '先定每维度档位，再按整体表现于档内以0.5分微调。禁止逐错累计扣分，不因错误数量机械定档。',
 '同一根因只影响一个主维度。遗漏/错译/内容不足只影响内容；语法/词汇问题只影响语言；纯衔接及篇章安排影响组织。按本次教师细则，应用文格式错误归内容，影响0.5–1分，不再扣组织。',
 '内容以题目实际必答任务为准。可选项不参与扣分。参考作文只是示例，不匹配其活动、措辞、例子或结构。',
 '要点齐全不等于内容满分。另看支撑细节、发展充分性、经历与个人反思/论点与论据的实际联系；完整但发展笼统通常比较二档，具体充分且贴合文体才比较一档。短应用文不强求心理描写、哲理升华或冗长细节。',
 '语言同时判断整体可读性、影响理解的程度和基础结构的控制稳定性，再与相邻档比较。能读懂不是进入较高档位的充分条件；区分偶发笔误与在不同句子中反复出现的基础结构问题，按分布、严重性和整体表达定档，不按错误数量倒扣或设置小错保底分。',
 '有分段不等于组织满分。分别看信息推进、段间和句间关系是否自然；结构完整但过渡较生硬比较组织二档，自然连贯才能比较一档。连接词数量、难度不是得分代理，朴素衔接可高分，堆高级连接词而关系不当不能高分。',
 '句式变化须看实际使用是否基本正确且服务表达，尝试复杂句式不能自动抵消基础错误；句式简单也不等于基础不稳，仍须独立看准确性与表达范围，不强制特定从句、倒装或高级词。重复拼写/标点不累计处罚，合理英美拼写差异不扣。',
 '夹叙夹议看叙事细节、过去时是否适合语境、经历与反思关联；应用文看交际目的、信息、语气和格式；议论文看论点、论据和层级。升华及过去时不强加给其它文体。',
 '词汇以高中学习需求为参考，四六级/雅思词仅供恰当表达判断，不自动加分。3500词库及1200L不作为已验证的测量或硬性分数门槛。',
 '字数由程序计算并从总分调整。模型分项为调整前原分，不因同一字数偏离又压语言/组织；内容本身确实不足仍按内容质量判断。',
 '本路径只有文字，不能评价字迹。不推断抄袭；没有可比对来源不能断言全文抄袭。',
 '档位半分连续化：10分维度2.5/4.5/6.5/8.5分别属于下方档位上浮；5分维度0.5/1.5/2.5/3.5同理。属于项目试行口径，待老师终审。',
 '不足80词的额外整体降档暂缓（用户已确认），仍执行明确字数调整；严重不足低于题面下限50%时内容不高于五档。']

def word_policy(q,instructions):
    """Only explicit limits are executable; unsupported numeric wording is never guessed."""
    from writing_grading import config
    cfg=config(q.get('writing_config'),'essay',q.get('points',1000));low,high=cfg['word_min'],cfg['word_max']
    if low is None and high is None:low,high=120,150
    enabled=True;unit=r'(?:words?\b|词)'
    patterns=[(r'(\d{1,4})\s*[-–—~～至到]\s*(\d{1,4})\s*'+unit,'range'),
              (r'(?:at\s+least|不少于|至少)\s*(\d{1,4})\s*'+unit,'min'),
              (r'(?:no\s+more\s+than|at\s+most|不超过|至多)\s*(\d{1,4})\s*'+unit,'max')]
    for source in (q.get('context',''),instructions):
        remaining=source;mins=set();maxs=set()
        for pattern,kind in patterns:
            for m in re.finditer(pattern,source,re.I):
                if kind in ('range','min'):mins.add(int(m[1]))
                if kind=='range':maxs.add(int(m[2]))
                if kind=='max':maxs.add(int(m[1]))
            remaining=re.sub(pattern,' ',remaining,flags=re.I)
        if re.search(r'\d+\s*'+unit,remaining,re.I):raise ValueError('词数要求尚不能可靠解释，请写明区间、至少/至多，或明确不按字数扣分；未调用模型')
        if len(mins)>1 or len(maxs)>1:raise ValueError('同一处词数要求存在冲突，请统一后评分')
        if mins or maxs:low=next(iter(mins),None);high=next(iter(maxs),None)
        waiver=r'不按字数扣分|不扣字数(?:分)?|字数不扣分|do\s+not\s+deduct\s+(?:points?\s+)?for\s+word\s+count'
        waived=bool(re.search(waiver,source,re.I));rest=re.sub(waiver,' ',source,flags=re.I)
        required=bool(re.search(r'按字数扣分|deduct\s+(?:points?\s+)?for\s+word\s+count',rest,re.I))
        if waived and required:raise ValueError('字数免扣与扣分要求冲突，请统一后评分')
        if waived:enabled=False
        elif required:enabled=True
    if (any(n is not None and not 1<=n<=10000 for n in (low,high))
        or low is not None and high is not None and low>high):raise ValueError('作文字数区间无效或冲突')
    return low,high,enabled

def configure(d,q,instructions):
    if any(n<=0 or n%50 for n in d['dimensions'].values()):raise ValueError('本作文分档标准以0.5分计分，请使用25分或可按半分划分的完整维度预算')
    d['source_metadata'].update(source_version=VERSION,notes='holistic-quality-20261208;prompt='+PROMPT_REVISION,scope='用户提供的高中作文项目试行细则，非已核实官方标准；待教师终审')
    d['policy'].update(task_prompt=q.get('context',''),special_cases=deepcopy(RULES))
    low,high,enabled=word_policy(q,instructions)
    from writing_grading import config
    if ((low,high)==(120,150) and d['dimensions']==dict(content=1000,language=1000,organization=500)
            and config(q.get('writing_config'),'essay',q.get('points',1000))['profile']=='shanghai-essay'):
        d['policy']['shanghai_essay_caps']=True
        d['policy']['special_cases'].append('程序执行上海作文限分。内容和语言合计低于15分时组织最多3分。'+
            ('少于70词时总分最多10分。' if enabled else ''))
    instruction=Path(__file__).with_name('essay_prompt_teacher_v3.md').read_text(encoding='utf8')
    d['policy'].update(word_min=low,word_max=high,word_count_penalty_enabled=enabled,
        essay_prompt_template=dict(revision=PROMPT_REVISION,text=instruction,sha256=hashlib.sha256(instruction.encode()).hexdigest()))
    for dim,n in d['dimensions'].items():
        starts=[0]+[(n*p+99)//100 for p in ((20,40,60,80) if dim=='organization' else (30,50,70,90))]+[n+1]
        d['score_bands'][dim]=[dict(id='b'+str(5-i),min_score_cents=starts[i],max_score_cents=starts[i+1]-1,description=DESCRIPTIONS[dim][i]) for i in range(5)]
    if q.get('context','').startswith('通用作文整体评分（未提供原题）'):
        d['policy']['special_cases'].append('未提供原题仍按内容、语言、组织结构三维评分。内容只评价文章自身主题、内容发展、支撑细节或论据与自洽性；不得虚构题目或必答要点，不因未提供题目而扣分或拒绝给分。不能确认跑题或反任务。')
        descriptions=['主题和有效信息难以辨认，内容极少或难以形成文章。','内容零散，主题不清，缺少明确主线和必要支撑。','主题基本可辨但发展单薄，细节或论据有限，有内容或推理断层。','主题明确，内容自洽且有一定支撑，但展开偏笼统、细节或论据不够充分。','主题明确统一，内容具体充分，细节或论据有效，自洽且适合文章文体。']
        for band,description in zip(d['score_bands']['content'],descriptions):band['description']=description
        if not re.search(r'\d+\s*(?:words?\b|词)',instructions,re.I):d['policy']['word_count_penalty_enabled']=False
    return d

def band_score_ranges(d):
    out={}
    for dim,bands in d['score_bands'].items():
        dim_ranges={}
        for b in reversed(bands):
            lo,hi=b['min_score_cents'],b['max_score_cents']
            allowed=[c/100 for c in range(0,hi+1,50) if lo<=c<=hi]
            if allowed:
                dim_ranges[b['id']]=f'{allowed[0]:g}–{allowed[-1]:g}（允许：'+'/'.join(f'{x:g}' for x in allowed)+'）'
        out[dim]=dim_ranges
    return out

def prompt(q,d,text):
    template=d['policy'].get('essay_prompt_template')
    instruction=template['text'] if template else Path(__file__).with_name('essay_prompt_teacher_v3.md').read_text(encoding='utf8')
    revision=template['revision'] if template else PROMPT_REVISION+'-legacy-unfrozen'
    from writing_grading import config,ANCHOR_RULE
    cfg=config(q.get('writing_config'),'essay',d['total_score_cents']/100)
    anchors={}
    if 'anchor_papers' in cfg:
        instruction+='\n'+ANCHOR_RULE
        anchors['anchor_papers']=cfg['anchor_papers']
    return instruction+'\n数据：'+json.dumps(dict(**anchors,question=q.get('context',''),reference=q.get('answer',''),teacher_requirements=d['policy']['requirements'],rubric_version=VERSION,prompt_revision=revision,template_binding='frozen' if template else 'legacy-unfrozen',rules=d['policy']['special_cases'],budgets={k:v/100 for k,v in d['dimensions'].items()},band_score_ranges=band_score_ranges(d),bands=d['score_bands'],word_range=[d['policy']['word_min'],d['policy']['word_max']],word_count_penalty_enabled=d['policy'].get('word_count_penalty_enabled',True),student_answer=text),ensure_ascii=False)

def check_quote(points,dim,rule,quote):
    # ponytail: 只提示明显异常的已定位扣分引文，普通拼写不猜 OCR 置信度。
    match=re.search(r'[?*]{2,}|[�□■@#|{}\x00-\x08]|[a-zA-Z]\d+[a-zA-Z]|[A-Za-z]{24,}|[a-z][A-Z][a-z]+[A-Z]',quote)
    if match:
        start=max(0,match.start()-80)
        points.append(dict(rule=rule,dimension=dim,quote=quote[start:start+240],
            reason='扣分引文可能有乱码或粘连，请核对原图中的拼写与分词。'))


def score(value,d,text):
    import practice_direct as direct
    from writing_grading import word_count
    if not isinstance(value.get('components'),dict) or set(value['components'])!=set(d['dimensions']):raise ValueError('作文分档结果缺少内容、语言或组织')
    status=value.get('status','normal')
    if status not in ('normal','off_topic','opposite','copied','unreadable','uncertain'):raise ValueError('作文特殊情形无效')
    scores={};reviews={};pending={};seen={};verified=[];task_feedback=[];comments=value.get('comments',[])
    checks=[]
    primary=dict(task_omission='content',content_error='content',development='content',format='content',grammar='language',vocabulary='language',variety='language',cohesion='organization',structure='organization')
    task=d['policy']['task_prompt']+'\n'+d['policy']['requirements']
    for dim in sorted(d['dimensions'],key=lambda k:k=='organization'):
        budget=d['dimensions'][dim]
        item=value['components'][dim]
        if not isinstance(item,dict) or not isinstance(item.get('reason'),str) or not item['reason'].strip():raise ValueError('作文分档缺少理由')
        n=item.get('score')
        if n is None and status=='uncertain':scores[dim]=None;pending[dim]=item['reason'];continue
        if type(n) not in (int,float) or not Decimal(str(n)).is_finite() or not 0<=n<=budget/100 or Decimal(str(n))*2%1:raise ValueError('作文分数必须在预算内且为0.5分单位')
        band=next((b for b in d['score_bands'][dim] if b['id']==item.get('band_id')),None)
        if not band or not band['min_score_cents']<=round(n*100)<=band['max_score_cents']:raise ValueError('作文分数与所选档位不一致')
        scores[dim]=n;issues=item.get('issues',[])
        if not isinstance(issues,list) or len(issues)>30:raise ValueError('作文维度依据无效')
        for issue in issues:
            try:
                if not isinstance(issue,dict) or issue.get('kind') not in primary or not isinstance(issue.get('explanation'),str):raise ValueError('分档依据结构无效')
                kind=issue['kind']
                if primary[kind]!=dim:raise ValueError('同一问题归属错误；遗漏和格式只影响内容，语言错误不影响组织')
                if kind=='task_omission':
                    _,_,quote=resolve_quote(issue.get('task_quote'),task,whitespace=True)
                    from essay_trial import requirement_roles,task_points
                    scope=next((p for p in task_points(task) if quote in p),quote)
                    role=requirement_roles(dict(context=task,writing_config=dict(key_points=[dict(requirement_id='p1',text=scope)])),dict(policy=dict(requirements=d['policy']['requirements'])))['p1']
                    if role!='required':raise ValueError('选答或不明确要求不能作为内容不足依据')
                    identity=('task',quote)
                elif kind in ('grammar','vocabulary'):
                    a,b,quote=resolve_quote(issue.get('quote'),text,whitespace=True);fix=issue.get('correction')
                    if kind=='vocabulary' and not fix:identity=('vocabulary_quality',quote,issue['explanation'])
                    else:
                        if not isinstance(fix,str) or not fix.strip() or fix.strip()==quote.strip():raise ValueError('语言更正未改变原文或缺失')
                        identity=('edit',text[:a]+fix+text[b:])
                else:
                    quote=issue.get('quote','')
                    if quote:a,b,quote=resolve_quote(quote,text,whitespace=True)
                    fix=issue.get('correction')
                    if quote and isinstance(fix,str) and fix.strip() and fix.strip()!=quote.strip():identity=('edit',text[:a]+fix+text[b:])
                    else:identity=(kind,quote,issue['explanation'])
                if n<budget/100 and kind!='task_omission' and quote:
                    check_quote(checks,dim,kind,quote)
                if n<budget/100 and identity in seen and seen[identity]!=dim:raise ValueError('同一更正已归属其他主维度，不能重复用于降低本维分数')
                if n<budget/100:seen[identity]=dim
                if kind in ('grammar','vocabulary') and issue.get('correction'):
                    verified.append(dict(quote=quote,explanation=issue['explanation'],suggestion=issue['correction']))
                elif kind in ('task_omission','content_error','development','format'):
                    task_feedback.append(dict(kind=kind,task_quote=issue.get('task_quote',''),quote=issue.get('quote',''),explanation=issue['explanation']))
            except (ValueError,TypeError,AttributeError) as exc:pending[dim]=str(exc)
        if issues and all(isinstance(i,dict) and i.get('kind')=='format' for i in issues) and budget/100-n not in (.5,1):pending[dim]='仅格式问题按本细则只能影响内容0.5–1分'
        reviews[dim]=dict(score_cents=None if dim in pending else round(n*100),band_id=item['band_id'],reason=pending.get(dim,item['reason']))
    # Existing direct scorer validates all optional annotations and owns the shared result shape.
    normalized=dict(scores={k:0 if n is None else n for k,n in scores.items()},reasons={k:reviews.get(k,{}).get('reason','需确认') for k in scores},feedback=value.get('feedback'),priority_action=value.get('priority_action'),comments=verified+(comments if isinstance(comments,list) else []))
    legacy=deepcopy(d);legacy['source_metadata']['source_version']=direct.NATURAL_SCORE_VERSION
    result=direct.score(normalized,legacy,text,all_comments=True)
    # Same complete edited text or exact same quote span proves two annotations
    # target the same spot. No fuzzy matching or overlap-only merging.
    edits={};spans={};unique=[];duplicates=0
    for error in result['errors']:
        edited=text[:error['start']]+error['suggestion']+text[error['end']:]
        span=(error['start'],error['end'])
        existing=edits.get(edited) or spans.get(span)
        if existing is not None:
            if not existing.get('advanced') and error.get('advanced'):
                existing['advanced']=error['advanced']
            duplicates+=1;continue
        edits[edited]=error;spans[span]=error;unique.append(error)
    result.update(errors=unique,duplicate_annotations=duplicates,task_feedback=task_feedback)
    result.update(prompt_version=VERSION,component_reviews=reviews,radar_indicators={},word_count=word_count(text),word_range=[d['policy']['word_min'],d['policy']['word_max']],total_adjustment_cents=0,total_adjustments=[],rubric_scope=d['source_metadata']['scope'])
    template=d['policy'].get('essay_prompt_template');enabled=d['policy'].get('word_count_penalty_enabled',True)
    result.update(prompt_revision=template['revision'] if template else 'legacy-unfrozen',template_binding='frozen' if template else 'legacy-unfrozen',word_count_penalty_enabled=enabled)
    radar=value.get('radar')
    if isinstance(radar,dict) and set(radar)==set(RADAR) and all(type(v) in (int,float) and 0<=v<=100 for v in radar.values()):result['radar_indicators']=radar
    compact=lambda s:' '.join(s.split()).strip()
    if status=='copied' and compact(text)!=compact(d['policy']['task_prompt']):pending['content']='没有可核对的抄袭来源，不能确认全文抄袭'
    if status in ('uncertain','unreadable'):pending['overall']=value.get('feedback') or '模型无法可靠判断'
    count=result['word_count'];low,high=result['word_range'];result['short_text_additional_downgrade_deferred']=enabled and count<80
    result['image_check_points']=checks
    if status in ('uncertain','unreadable'):
        checks.append(dict(rule=status,dimension='overall',quote=text[:120],reason='识别或判读不确定，请对照原图核实转录。'))
    if enabled and low is not None and count<low/2:
        checks.append(dict(rule='severe_short',dimension='content',quote=text[-120:],
            reason=f'{count} 词，不足最低要求 {low} 词的一半，影响内容档位，请核对漏行。'))
    if status in ('off_topic','opposite'):
        # A status tag cannot override contradictory dimension judgments. Reuse
        # content issues; locatable text supports audit, not semantic proof.
        try:
            if d['policy']['task_prompt'].startswith('通用作文整体评分（未提供原题）'):raise ValueError('未提供原题，不能判定跑题或反任务')
            # ponytail: explicit choice phrases only; unrecognized formulations
            # still require model/teacher semantic review, not a stance parser.
            if re.search(r'\b(?:for\s+or\s+against|agree\s+or\s+disagree|support\s+or\s+oppose)\b',task,re.I):
                raise ValueError('题目明确允许双向立场；当前不能可靠授权严重封顶，须由教师确认，不能把反方直接当反任务')
            content=value['components']['content']
            if 'content' in pending or content['band_id']!='b5' or scores['content'] is None or scores['content']>d['dimensions']['content']*.2/100:
                raise ValueError('严重标记与内容档位或分项依据矛盾')
            evidence=[i for i in content['issues'] if i.get('kind')=='content_error']
            if not evidence:raise ValueError('严重标记缺少明确的题面与作答依据')
            for issue in evidence:
                resolve_quote(issue.get('task_quote'),task,whitespace=True)
                resolve_quote(issue.get('quote'),text,whitespace=True)
                if not issue.get('explanation','').strip():raise ValueError('严重标记缺少解释')
        except (ValueError,TypeError,AttributeError) as exc:
            pending['overall']=f'严重跑题/反任务判断待核：{exc}；不自动清零或封顶，保留可核对分项。'
    if result['components'].get('content') is not None and 'content' not in pending and (
            (enabled and low is not None and count<low/2) or (status=='opposite' and not pending)):
        cap=d['dimensions']['content']*20//100;cap=cap//50*50
        result['components']['content']=min(result['components']['content'],cap/100)
        result['component_reviews']['content'].update(score_cents=round(result['components']['content']*100),band_id='b5',reason='按试行规则：严重字数不足或核心含义完全相反，内容归五档。'+result['component_reviews']['content']['reason'])
    shanghai=d['policy'].get('shanghai_essay_caps',False)
    parts=result['components']
    if (shanghai and not any(k in pending for k in parts) and parts['content']+parts['language']<15
            and parts['organization']>3):
        parts['organization']=3
        org=result['component_reviews']['organization']
        org.update(score_cents=300,band_id='b2',reason='内容和语言合计低于15分，组织最多3分。'+org['reason'])
    if pending:
        result.update(score=None,can_adopt=False,needs_teacher_review=True,partial_result=True,pending_dimensions=pending,review_reason='；'.join(pending.values()))
        for dim in pending:
            if dim in result['components']:result['components'][dim]=None;result['component_reviews'][dim]=dict(score_cents=None,band_id=None,reason=pending[dim])
        return result
    base=sum(round(n*100) for n in result['components'].values());net=base
    within=(low is None or count>=low) and (high is None or count<=high)
    near=(low is None or count>=max(0,low-20)) and (high is None or count<=high+30)
    penalty=0 if not enabled or within else 100 if near else 200
    if penalty:
        required=f'{low}–{high}词' if low is not None and high is not None else f'至少{low}词' if low is not None else f'至多{high}词'
        checks.append(dict(rule='word_count',dimension='overall',quote=text[-120:],
            reason=f'{count} 词，要求{required}，涉及字数扣分，请核对原图末行和分词。'))
        amount=min(net,penalty);net-=amount;result['total_adjustments'].append(dict(rule='word_count',delta_cents=-amount,reason=f'{count}词，要求{required}，字数调整'))
    if status in ('off_topic','copied','opposite'):
        cap=500 if status=='opposite' else 0
        if net>cap:result['total_adjustments'].append(dict(rule='special_cap',delta_cents=cap-net,reason='核心含义相反总分不超过5分' if cap else '完全无关或可证实的全文抄录为0分'));net=min(net,cap)
    elif shanghai and enabled and count<70 and net>1000:
        result['total_adjustments'].append(dict(rule='special_cap',delta_cents=1000-net,reason='少于70词，上海作文总分最多10分'))
        net=1000
    result.update(score=net/100,total_adjustment_cents=net-base,base_score_cents=base)
    return result
