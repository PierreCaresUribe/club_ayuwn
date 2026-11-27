from django.db import migrations


CREATE_FUNCTION = """
CREATE FUNCTION public.club_guard_group_period_close()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
SET search_path = pg_catalog AS $function$
BEGIN
    -- Schema owners keep explicit maintenance/migration authority. The web
    -- login owns no relation and inherits no other role.
    IF pg_catalog.pg_has_role(current_user,
        (SELECT relowner FROM pg_catalog.pg_class WHERE oid=TG_RELID), 'USAGE') THEN
        RETURN NEW;
    END IF;
    IF OLD.ends_at IS NOT NULL OR NEW.ends_at IS NULL OR NEW.closed_by_id IS NULL
       OR NULLIF(pg_catalog.btrim(NEW.end_reason), '') IS NULL
       OR (pg_catalog.to_jsonb(NEW) - ARRAY['ends_at','closed_by_id','end_reason'])
          IS DISTINCT FROM
          (pg_catalog.to_jsonb(OLD) - ARRAY['ends_at','closed_by_id','end_reason']) THEN
        RAISE EXCEPTION USING ERRCODE='42501',
            MESSAGE='A group period only permits its first complete closure';
    END IF;
    RETURN NEW;
END
$function$;
"""

CREATE_TRIGGER = """
CREATE TRIGGER club_group_period_close_only
BEFORE UPDATE ON public.club_studentgroupperiod
FOR EACH ROW EXECUTE FUNCTION public.club_guard_group_period_close();
"""


class Migration(migrations.Migration):
    dependencies = [('club', '0030_notice_reads')]
    operations = [
        migrations.RunSQL(CREATE_FUNCTION, 'DROP FUNCTION public.club_guard_group_period_close();'),
        migrations.RunSQL(CREATE_TRIGGER,
            'DROP TRIGGER club_group_period_close_only ON public.club_studentgroupperiod;'),
    ]
