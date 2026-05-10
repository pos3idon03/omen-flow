-- Ensure every workflow has at least one Chat trigger for liaison routing / builder UX
INSERT INTO public.nodes (id, workflow_id, node_type, name, description, config, created_at)
SELECT gen_random_uuid(),
       w.id,
       'trigger',
       'Chat',
       'Routes requests from in-app chat (workflows liaison)',
       '{"trigger_service": "chat"}'::jsonb,
       now()
FROM public.workflows w
WHERE NOT EXISTS (
    SELECT 1
    FROM public.nodes n
    WHERE n.workflow_id = w.id
      AND n.node_type = 'trigger'
      AND COALESCE(n.config->>'trigger_service', '') = 'chat'
);

NOTIFY pgrst, 'reload schema';
