"""One authorized SQL snapshot for guardian concepts, totals and pagination."""
from django.db import connection
from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.utils.urls import replace_query_param
from config.time_display import club_timezone,format_club_datetime,time_context
from .monthly_charges import financial_students
from .flow_environment import checkout_policy


def statement_now():return timezone.now()


def guardian_statement(request,filters):
    if 'student_id' in filters:get_object_or_404(financial_students(request.user),pk=filters['student_id'])
    now=statement_now();today=timezone.localdate(now,club_timezone());current_month=today.replace(day=1)
    page=filters.get('page',1)
    search='%'+connection.ops.prep_for_like_query(filters['search'])+'%'
    # No private reason, snapshot JSON, contact or issuer-login is selected.
    sql="""
    WITH visible_students AS (
      SELECT s.id,s.display_name FROM club_student s WHERE EXISTS (
        SELECT 1 FROM club_guardianship g WHERE g.student_id=s.id AND g.guardian_id=%s
        AND g.can_pay AND g.revoked_at IS NULL AND g.starts_at<=%s AND (g.ends_at IS NULL OR g.ends_at>%s)
      )
    ), concepts AS (
      SELECT c.id::text AS id,'monthly'::text AS kind,s.id AS student_id,s.display_name AS student_name,
        c.month AS period,c.month AS collection_month,c.amount,c.base_amount,c.covered_days,c.days_in_month,
        c.due_date,c.issued_at,'Mensualidad ordinaria'::text AS concept,
        c.snapshot->>'source' AS source,COALESCE((c.snapshot->>'late_issue')::boolean,false) AS late_issue,
        EXISTS(SELECT 1 FROM club_paymentcredit p WHERE p.monthly_charge_id=c.id) AS paid,
        EXISTS(SELECT 1 FROM club_paymentcredit p WHERE p.monthly_charge_id=c.id AND p.transfer_id IS NOT NULL) AS transferred,
        EXISTS(SELECT 1 FROM club_chargecancellation v WHERE v.monthly_charge_id=c.id) AS cancelled,
        EXISTS(SELECT 1 FROM club_paymentcredit p JOIN club_floworder o ON o.id=p.order_id WHERE p.monthly_charge_id=c.id AND o.environment='production') AS real,
        c.correction_of_id::text AS correction_of_id, c.correction_root_id::text AS correction_root_id,
        (SELECT r.id::text FROM club_monthlycharge r WHERE r.correction_of_id=c.id) AS replacement_id, false AS real_demo
      FROM club_monthlycharge c JOIN visible_students s ON s.id=c.student_id
      UNION ALL
      SELECT c.id::text,'extraordinary',s.id,s.display_name,c.period,c.collection_month,c.amount,
        NULL::integer,NULL::integer,NULL::integer,c.due_date,c.issued_at,c.concept,NULL::text,false,
        EXISTS(SELECT 1 FROM club_paymentcredit p WHERE p.extraordinary_charge_id=c.id),
        EXISTS(SELECT 1 FROM club_paymentcredit p WHERE p.extraordinary_charge_id=c.id AND p.transfer_id IS NOT NULL),
        EXISTS(SELECT 1 FROM club_chargecancellation v WHERE v.extraordinary_charge_id=c.id),
        EXISTS(SELECT 1 FROM club_paymentcredit p JOIN club_floworder o ON o.id=p.order_id WHERE p.extraordinary_charge_id=c.id AND o.environment='production'),
        c.correction_of_id::text, c.correction_root_id::text,
        (SELECT r.id::text FROM club_extraordinarycharge r WHERE r.correction_of_id=c.id), c.purpose='demo'
      FROM club_extraordinarycharge c JOIN visible_students s ON s.id=c.student_id
    ), filtered AS (
      SELECT * FROM concepts WHERE student_name ILIKE %s
        AND (%s::date IS NULL OR collection_month=%s::date)
        AND (%s::bigint IS NULL OR student_id=%s::bigint)
    )
    SELECT *,COUNT(*) OVER () AS total_count,
      COALESCE(SUM(amount) FILTER (WHERE NOT cancelled AND NOT paid AND amount>0 AND collection_month<=%s) OVER (),0) AS payable_amount,
      COALESCE(SUM(amount) FILTER (WHERE NOT cancelled AND NOT paid AND amount>0 AND collection_month<=%s AND due_date<%s) OVER (),0) AS overdue_amount,
      COALESCE(SUM(amount) FILTER (WHERE NOT cancelled AND NOT paid AND amount>0 AND collection_month>%s) OVER (),0) AS scheduled_amount
    FROM filtered
    ORDER BY CASE WHEN amount=0 THEN 2 WHEN collection_month>%s THEN 1 ELSE 0 END,
      due_date,student_name,kind,id
    LIMIT 20 OFFSET %s
    """
    month=filters.get('month');student=filters.get('student_id')
    with connection.cursor() as cursor:
        cursor.execute(sql,[request.user.pk,now,now,search,month,month,student,student,
            current_month,current_month,today,current_month,current_month,(page-1)*20])
        names=[item[0] for item in cursor.description]
        rows=[dict(zip(names,row)) for row in cursor.fetchall()]
    if not rows and page>1:raise NotFound('Página inválida.')
    total=rows[0]['total_count'] if rows else 0
    summary={key:int(rows[0][key]) if rows else 0 for key in ('payable_amount','overdue_amount','scheduled_amount')}
    results=[]
    for row in rows:
        state='cancelled' if row['cancelled'] else 'paid' if row['paid'] else 'no_charge' if row['amount']==0 else 'scheduled' if row['collection_month']>current_month else 'overdue' if row['due_date']<today else 'pending'
        label={'cancelled':'Anulada','paid':'Pagado · transferencia de prueba' if row['transferred'] else 'Pagado · Flow real' if row['real'] else 'Pagado en pruebas','no_charge':'Beca completa' if row['base_amount']==0 else 'Sin cobro por redondeo',
            'scheduled':'Programado','overdue':'Vencido','pending':'Pendiente'}[state]
        if state=='no_charge' and row['correction_of_id']:
            label='Sin cobro · corregido'
        policy=checkout_policy(row['kind'],row['id'],row['amount'],correction_root_id=row['correction_root_id'],real_demo=row['real_demo'])
        data={'id':row['id'],'kind':row['kind'],'student_id':row['student_id'],'student_name':row['student_name'],
            'month':row['collection_month'].strftime('%Y-%m'),'collection_month':row['collection_month'].strftime('%Y-%m'),
            'period':row['period'].strftime('%Y-%m'),'concept':row['concept'],'amount':row['amount'],
            'due_date':row['due_date'].isoformat(),'status':state,'status_name':label,
            'issued_at_display':format_club_datetime(row['issued_at']),'issuer_name':'Administración',
            'payable':not row['cancelled'] and not row['paid'] and row['amount']>0 and row['collection_month']<=current_month,
            **policy,
            'can_pay_online':bool(policy['flow_creation_enabled'] and
                not row['cancelled'] and not row['paid'] and row['amount']>0 and row['collection_month']<=current_month),
            'payment_is_test':row['paid'] and not row['real'],
            'correction':{'replaces_id':row['correction_of_id'],'replacement_id':row['replacement_id']} if row['correction_of_id'] or row['replacement_id'] else None,
            'payment_method':'bank_transfer' if row['transferred'] else 'flow_production' if row['real'] else 'flow_sandbox' if row['paid'] else None}
        if row['kind']=='monthly':
            data.update(base_amount=row['base_amount'],covered_days=row['covered_days'],days_in_month=row['days_in_month'],
                source=row['source'],late_issue=row['late_issue'],calculation_kind='corrected' if row['correction_of_id'] else 'legacy_prorated' if
                row['covered_days']!=row['days_in_month'] or row['amount']!=row['base_amount'] else 'ordinary')
        results.append(data)
    uri=request.build_absolute_uri()
    return Response({'count':total,'next':replace_query_param(uri,'page',page+1) if page*20<total else None,
        'previous':replace_query_param(uri,'page',page-1) if page>1 else None,'results':results,
        'can_issue':False,'consolidated':True,'summary':summary,'current_month':today.strftime('%Y-%m'),
        'default_due_day':5,'scope_label':'Cobros de esta consulta con autorización vigente',**time_context(now)})
