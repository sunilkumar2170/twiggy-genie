-- DBA only. Run after reviewing the role name. No login or credentials created.
CREATE ROLE twiggy_runtime NOLOGIN;
GRANT USAGE ON SCHEMA twiggy TO twiggy_runtime;
DO $$
DECLARE tbl text;
BEGIN
 FOREACH tbl IN ARRAY ARRAY['restaurants','dishes','dish_embeddings','profiles','preferences','preference_history','addresses','carts','cart_items','orders','order_confirmations','order_items','order_status_history','rate_limits','conversation_sessions','chat_messages','cart_rules','group_rooms']
 LOOP
  -- Acquire the policy DDL lock before GRANT updates the table's catalogue row.
  -- Reversing these operations can deadlock with concurrent VACUUM ANALYZE.
  EXECUTE format('CREATE POLICY backend_access ON twiggy.%I TO twiggy_runtime USING (true) WITH CHECK (true)',tbl);
  EXECUTE format('GRANT SELECT ON twiggy.%I TO twiggy_runtime',tbl);
  IF tbl NOT IN ('restaurants','dishes','dish_embeddings') THEN
   EXECUTE format('GRANT INSERT ON twiggy.%I TO twiggy_runtime',tbl);
  END IF;
  IF tbl IN ('profiles','preferences','addresses','carts','cart_items','orders','order_confirmations','rate_limits','cart_rules','group_rooms') THEN
   EXECUTE format('GRANT UPDATE ON twiggy.%I TO twiggy_runtime',tbl);
  END IF;
  IF tbl IN ('cart_items','rate_limits') THEN
   EXECUTE format('GRANT DELETE ON twiggy.%I TO twiggy_runtime',tbl);
  END IF;
 END LOOP;
END $$;
-- PostgreSQL SELECT FOR SHARE needs update privileges on at least one column.
GRANT UPDATE (id) ON twiggy.restaurants, twiggy.dishes TO twiggy_runtime;
