"""Read-only teaching summaries; scoring remains owned by submission_summaries."""
from datetime import datetime
from pathlib import Path
import json
import ocr_anomaly
from collections import Counter

from flask import Response, abort, jsonify, render_template, request

from grading import normalize, normalize_for_kind
from teacher_workbench import pending_identity_photos


def register(app, db, row, submission_summaries):
    @app.get('/assignments/<int:aid>/grades-print')
    def assignment_grades_print(aid):
        with db() as conn:
            conn.execute('BEGIN')
            assignment = row(conn, 'assignments', aid)
            task = row(conn, 'tasks', assignment['task_id'])
            roster = [dict(r) for r in conn.execute('''SELECT a.*, s.id AS submission_id
                FROM assignment_students a LEFT JOIN submissions s ON s.assignment_student_id=a.id
                WHERE a.assignment_id=? ORDER BY a.student_code,a.id''', (aid,))]
            summaries = submission_summaries(conn, [s['submission_id'] for s in roster if s['submission_id']])
            total = conn.execute('SELECT COALESCE(SUM(points),0) FROM questions WHERE task_id=?',
                                 (assignment['task_id'],)).fetchone()[0]
            for student in roster:
                detail = summaries.get(student['submission_id'])
                submitted = bool(detail and (detail['pages'] or detail.get('text_submission')))
                student['print_state'] = ('免交' if student['exempt'] else '未交' if not submitted
                                          else '已计分' if detail['is_final'] else '待核对')
                student['final_score'] = detail['score'] if student['print_state'] == '已计分' else None
                student['wrong_numbers'] = ', '.join(str(r['number']) for r in detail['reviews']
                    if r['graded'] and r['score'] is not None and r['score'] < r['points']) if student['print_state'] == '已计分' else ''
            scores = [s['final_score'] for s in roster if s['final_score'] is not None]
            stats = dict(expected=sum(not s['exempt'] for s in roster),
                         submitted=sum(s['print_state'] in ('已计分', '待核对') for s in roster),
                         exempt=sum(bool(s['exempt']) for s in roster),
                         average=round(sum(scores)/len(scores),2) if scores else None,
                         highest=max(scores) if scores else None, lowest=min(scores) if scores else None,
                         perfect=sum(s == total for s in scores), excellent=sum(s >= total*.85 for s in scores),
                         passed=sum(s >= total*.6 for s in scores), failed=sum(s < total*.6 for s in scores))
        return render_template('grades_print.html', assignment=assignment, task=task, students=roster,
                               total=total, stats=stats, printed_at=datetime.now().astimezone().strftime('%Y-%m-%d %H:%M'))

    def build(conn, aid):
        assignment=row(conn,'assignments',aid)
        assignment['class_archived']=bool(row(conn,'classes',assignment['class_id'])['archived'])
        assignment['task_name']=row(conn,'tasks',assignment['task_id'])['name']
        roster=[dict(r) for r in conn.execute('''SELECT a.*,s.id AS submission_id FROM assignment_students a
            LEFT JOIN submissions s ON s.assignment_student_id=a.id WHERE a.assignment_id=? ORDER BY a.student_code,a.id''',(aid,))]
        submissions=submission_summaries(conn,[s['submission_id'] for s in roster if s['submission_id']])
        questions={}
        for record in conn.execute('SELECT * FROM questions WHERE task_id=? ORDER BY number',(assignment['task_id'],)):
            q=dict(record);q['variants']=json.loads(q['variants'])
            q.update(wrong_count=0,correct_count=0,pending_count=0,mistakes=[],pending_groups=[])
            questions[q['id']]=q
        counts=dict.fromkeys(('expected','final','wrong_students','wrong_answers','pending_questions','processing','failed','ungraded','not_uploaded','exempt'),0)
        peers = {qid:Counter() for qid in questions}
        for student in roster:
            detail = submissions.get(student['submission_id'])
            if not student['exempt'] and detail and not detail.get('capture_hold') and detail['grading_state']=='final':
                for r in detail['reviews']:
                    if r['kind']=='grammar':
                        peers[r['question_id']][normalize_for_kind(r['transcript'],r['kind']).lower()] += 1
        students=[]
        for student in roster:
            detail=submissions.get(student['submission_id'])
            state=detail['recognition']['state'] if detail else 'not_uploaded'
            student.update(errors=[],pending=[],state=state)
            students.append(student)
            if student['exempt']:
                counts['exempt']+=1
                student['state']='exempt'
                continue
            counts['expected']+=1
            translation = bool(detail and any(q.get('scoring_mode') == 'translation' or q['kind'] in ('summary_cloze','summary','essay') for q in detail['reviews']))
            if not detail or detail.get('capture_hold') or state not in ('completed','uncertain','ungraded') or (
                    not detail['is_final'] and detail['grading_state'] != 'final' and not translation):
                counts[state if state in ('not_uploaded','processing','failed') else 'ungraded']+=1
                continue
            counts['ungraded']+=int(not detail['is_final'])
            counts['final']+=int(detail['is_final'])
            for review in detail['reviews']:
                q=questions[review['question_id']]
                item={k:review[k] for k in ('question_id','number','kind','context','answer','variants','points','score','transcript')}
                item['source']='教师已核对' if review['confirmed'] else '机器批改'
                item['answer_status']=('blank' if review['confirmed_blank'] else 'text' if normalize(review['transcript']) else
                                       'teacher_verdict' if review['confirmed'] else 'missing')
                if (q['kind']=='grammar' and review['confirmed'] and not review['teacher_edited']
                        and item['answer_status']=='text'
                        and ocr_anomaly.detect_ocr_anomaly(review['transcript'],q)['is_ood']):
                    item['answer_status']='teacher_verdict'
                suspect = False
                evidence = review['auto_result'] or {}
                if evidence and ocr_anomaly.machine_unmatched(review):
                    report = ocr_anomaly.detect_ocr_anomaly(review['transcript'], q,
                        peer_counts=None if evidence.get('ai_review') else peers[q['id']])
                    suspect = report['is_ood']
                if suspect or review['uncertain'] or not review['graded'] or review['score'] is None:
                    q['pending_count']+=1
                    item['reason']=(review['auto_result'] or {}).get('reason') or '尚未取得明确识别结果'
                    if suspect:
                        item.update(answer_status='illegible',score=None,ocr_anomaly_reasons=report['reasons'])
                        if not q['pending_groups']:
                            q['pending_groups'].append(dict(answer_status='illegible',text=ocr_anomaly.LABEL,count=0))
                        q['pending_groups'][0]['count']+=1
                    student['pending'].append(item)
                elif review['score']<review['points']:
                    q['wrong_count']+=1
                    student['errors'].append(item)
                    q['mistakes'].append(dict(item,submission_id=detail['id'],student_code=student['student_code'],student_name=student['name']))
                else:
                    q['correct_count']+=1
            counts['wrong_students']+=bool(student['errors'])
            counts['wrong_answers']+=len(student['errors'])
            counts['pending_questions']+=len(student['pending'])
        for q in questions.values():
            q['valid_count']=q['wrong_count']+q['correct_count']
            q['wrong_rate']=round(q['wrong_count']*100/q['valid_count'],1) if q['valid_count'] else None
            groups={}
            for mistake in q['mistakes']:
                status=mistake['answer_status']
                norm='' if status in ('blank','teacher_verdict','missing') else normalize(mistake['transcript'])
                key=(status,norm)
                group=groups.setdefault(key,{'id':len(groups),'answer_status':key[0],'text':key[1],'count':0})
                group['count']+=1
                mistake['answer_group']=group['id']
            q['common_answers']=sorted(groups.values(),key=lambda g:(-g['count'],g['answer_status'],g['text']))
        counts['identity_photos']=len(pending_identity_photos(conn,[aid]))
        eligible = [s for s in roster if not submissions.get(s['submission_id'], {}).get('capture_hold')]
        writing_analysis=build_writing_analysis(conn,eligible,questions)
        return {'assignment':assignment,'counts':counts,'students':students,
                'questions':sorted(questions.values(),key=lambda q:(-q['wrong_count'],q['number'])),
                'writing_analysis':writing_analysis,
                'generated_at':datetime.now().astimezone().isoformat(timespec='seconds'),
                'confirmed_scoring_feedback':app.extensions['scoring_confirmed_feedback'](conn,aid) if app.config.get('SCORE_V2_ENABLED') else None}

    def build_writing_analysis(conn,roster,questions):
        ai_qs=[q for q in sorted(questions.values(),key=lambda x:x['number'])
               if q.get('scoring_mode')=='translation' or q['kind'] in ('essay','summary','summary_cloze')]
        if not ai_qs:
            return None
        active_roster=[s for s in roster if not s['exempt'] and s.get('submission_id')]
        sub_ids=[s['submission_id'] for s in active_roster]
        stu_by_sub={s['submission_id']:s for s in active_roster}
        review_map={}
        if sub_ids:
            for rv in conn.execute(
                f'''SELECT submission_id,question_id,confirmed,score_override FROM reviews
                    WHERE submission_id IN ({','.join('?' for _ in sub_ids)})''',
                sub_ids,
            ):
                review_map[(rv['submission_id'],rv['question_id'])]=dict(rv)
        writing_ai_map={}
        trans_ai_map={}
        if sub_ids:
            try:
                for ev in conn.execute(
                    f'''SELECT id,submission_id,question_id,snapshot FROM review_events
                        WHERE submission_id IN ({','.join('?' for _ in sub_ids)})
                          AND json_extract(snapshot,'$.action')='writing_ai_result'
                        ORDER BY id ASC''',
                    sub_ids,
                ):
                    snap=json.loads(ev['snapshot'] or '{}')
                    if isinstance(snap.get('result'),dict):
                        writing_ai_map[(ev['submission_id'],ev['question_id'])]=snap['result']
            except Exception:
                pass
            try:
                for tr in conn.execute(
                    f'''SELECT id,submission_id,question_id,result_json FROM translation_ai_runs
                        WHERE submission_id IN ({','.join('?' for _ in sub_ids)}) AND state='succeeded' AND result_json IS NOT NULL
                        ORDER BY id ASC''',
                    sub_ids,
                ):
                    parsed=json.loads(tr['result_json'] or '{}')
                    if isinstance(parsed,dict) and parsed.get('unit_judgments'):
                        from translation_points import flag_conflicts
                        flag_conflicts(parsed)
                    if isinstance(parsed,dict):
                        if parsed.get('suggested_score') is None and parsed.get('total_score') is not None:
                            parsed['suggested_score']=parsed['total_score']
                        trans_ai_map[(tr['submission_id'],tr['question_id'])]=parsed
            except Exception:
                pass
        total_scored=0
        total_confirmed=0
        q_reports=[]
        for q in ai_qs:
            qid=q['id']
            kind='translation' if q.get('scoring_mode')=='translation' else q['kind']
            ai_scores=[]
            final_scores=[]
            comp_sums={}
            comp_counts={}
            bands={}
            coverage_stats={}
            error_groups={}
            over_word_count=0
            copying_count=0
            student_rows=[]
            for sid in sub_ids:
                stu=stu_by_sub[sid]
                rv=review_map.get((sid,qid))
                ai_res=trans_ai_map.get((sid,qid)) if kind=='translation' else writing_ai_map.get((sid,qid))
                if not ai_res and not (rv and rv.get('confirmed') and rv.get('score_override') is not None):
                    continue
                ai_cents=None
                if isinstance(ai_res,dict):
                    raw_s=ai_res.get('suggested_score') if kind=='translation' else ai_res.get('score')
                    if isinstance(raw_s,(int,float)):
                        ai_cents=round(float(raw_s)*100)
                final_cents=round(float(rv['score_override'])*100) if rv and rv.get('confirmed') and isinstance(rv.get('score_override'),(int,float)) else None
                if ai_cents is not None:
                    ai_scores.append(ai_cents/100)
                    total_scored+=1
                if final_cents is not None:
                    final_scores.append(final_cents/100)
                    total_confirmed+=1
                if isinstance(ai_res,dict):
                    if kind=='translation':
                        for dim in ('semantic','completeness','grammar','expression'):
                            val=ai_res.get(f'{dim}_score')
                            if isinstance(val,(int,float)):
                                comp_sums[dim]=comp_sums.get(dim,0.0)+float(val)
                                comp_counts[dim]=comp_counts.get(dim,0)+1
                    else:
                        for dim,val in (ai_res.get('components') or {}).items():
                            if isinstance(val,(int,float)):
                                comp_sums[dim]=comp_sums.get(dim,0.0)+float(val)
                                comp_counts[dim]=comp_counts.get(dim,0)+1
                    adj_total=sum(a.get('delta_cents',0) for a in (ai_res.get('total_adjustments') or []) if isinstance(a,dict) and isinstance(a.get('delta_cents'),(int,float)))
                    if adj_total<0:
                        over_word_count+=1
                    for dim,crev in (ai_res.get('component_reviews') or {}).items():
                        bid=crev.get('band_id') if isinstance(crev,dict) else None
                        if bid:
                            dim_bands=bands.setdefault(dim,{})
                            dim_bands[bid]=dim_bands.get(bid,0)+1
                    if kind=='summary':
                        for cov in (ai_res.get('coverage') or []):
                            req=(cov.get('requirement') or '').strip()
                            if not req:
                                continue
                            entry=coverage_stats.setdefault(req,{'requirement':req,'met':0,'partial':0,'missing':0,'unknown':0})
                            v=cov.get('verdict')
                            entry[v if v in ('met','partial','missing','unknown') else 'unknown']+=1
                        has_copy=any(c.get('classification') in ('sentence_lifting','partial_lifting')
                                     for c in (ai_res.get('copying_checks') or []) if isinstance(c,dict))
                        if has_copy:
                            copying_count+=1
                    for err in (ai_res.get('errors') or []):
                        if not isinstance(err,dict):
                            continue
                        etype=(err.get('error_type') or err.get('type') or 'expression').strip() or 'expression'
                        grp=error_groups.setdefault(etype,{'type':etype,'count':0,'examples':[]})
                        grp['count']+=1
                        if len(grp['examples'])<3:
                            quote=(err.get('quote') or err.get('student_segment') or '').strip()
                            sugg=(err.get('suggestion') or err.get('suggested_correction') or '').strip()
                            expl=(err.get('explanation') or '').strip()
                            if quote or expl:
                                grp['examples'].append({
                                    'submission_id':sid,'student_code':stu['student_code'],'student_name':stu['name'],
                                    'quote':quote[:160],'suggestion':sugg[:160],'explanation':expl[:200],
                                })
                if ai_cents is not None or final_cents is not None:
                    student_rows.append({
                        'submission_id':sid,'student_code':stu['student_code'],'student_name':stu['name'],
                        'ai_score':round(ai_cents/100,2) if ai_cents is not None else None,
                        'final_score':round(final_cents/100,2) if final_cents is not None else None,
                    })
            comp_avgs={d:round(comp_sums[d]/comp_counts[d],2) for d in comp_sums if comp_counts.get(d)}
            cov_list=sorted(coverage_stats.values(),key=lambda x:(-(x['missing']*2+x['partial']),x['requirement']))
            freq_errs=sorted(error_groups.values(),key=lambda x:(-x['count'],x['type']))[:8]
            q_reports.append({
                'question_id':qid,'number':q['number'],'kind':kind,'points':q['points'],
                'scored_count':len(ai_scores),'confirmed_count':len(final_scores),
                'avg_ai_score':round(sum(ai_scores)/len(ai_scores),2) if ai_scores else None,
                'min_ai_score':round(min(ai_scores),2) if ai_scores else None,
                'max_ai_score':round(max(ai_scores),2) if ai_scores else None,
                'avg_final_score':round(sum(final_scores)/len(final_scores),2) if final_scores else None,
                'component_averages':comp_avgs,'band_distribution':bands,
                'coverage_summary':cov_list,'over_word_limit_count':over_word_count,
                'copying_issue_count':copying_count,'frequent_errors':freq_errs,
                'students':sorted(student_rows,key=lambda r:(r['ai_score'] if r['ai_score'] is not None else 9999,r['student_code'])),
            })
        return {'questions':q_reports,'total_scored_units':total_scored,'total_confirmed_units':total_confirmed}

    @app.get('/api/assignments/<int:aid>/analysis')
    def class_analysis_json(aid):
        with db() as conn:
            conn.execute('BEGIN')
            return jsonify(build(conn,aid))

    @app.get('/assignments/<int:aid>/analysis/download')
    def class_analysis_page(aid):
        view=request.args.get('view','class')
        if view not in ('class','students'):
            abort(400,description='请选择全班讲评或学生订正。')
        selected=request.args.get('student','')
        if selected and (view!='students' or len(selected)>19 or not selected.isascii() or not selected.isdigit() or int(selected)<1):
            abort(400,description='学生编号格式错误，请从本次名单选择。')
        if selected:
            selected=str(int(selected))
        with db() as conn:
            conn.execute('BEGIN')
            report=build(conn,aid)
        if selected and not any(s['id']==int(selected) for s in report['students']):
            abort(404,description='该学生不在本次应交名单。')
        selected_students=[s for s in report['students'] if s['id']==int(selected)] if selected else [s for s in report['students'] if s['errors'] or s['pending']]
        download=request.path.endswith('/download')
        html=render_template('class_analysis.html',report=report,view=view,selected=selected,
                             selected_students=selected_students,download=download,base=request.url_root.rstrip('/'),
                             shared_css='\n'.join((Path(app.static_folder)/name).read_text(encoding='utf-8')
                                                  for name in ('theme.css','style.css')) if download else '')
        if download:
            return Response(html,mimetype='text/html',headers={'Content-Disposition':f'attachment; filename="assignment-{aid}-{view}.html"'})
        return html
