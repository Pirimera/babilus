-- Evaluate the current policy for each claim, including operator retries.
CREATE OR REPLACE FUNCTION delivery_allowed(jid TEXT, owner_id TEXT, destination TEXT)
RETURNS BOOLEAN LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT FROM jobs j LEFT JOIN tenant_policies p ON p.tenant_id=j.tenant_id
    WHERE j.id=jid AND j.tenant_id=owner_id AND (j.job_type <> 'capability.run' OR (
      j.callback_url=destination AND p.policy_json->>'tenant_id'=owner_id
      AND COALESCE(p.policy_json->'enabled','true')='true'::jsonb
      AND COALESCE(p.policy_json#>'{features,text}','true')='true'::jsonb
      AND COALESCE(p.policy_json#>'{features,capability.run}','true')='true'::jsonb
      AND COALESCE(p.policy_json#>'{features,capability_run}','true')='true'::jsonb
      AND p.policy_json#>'{features,capability.evidence.quote@1.0.0}'='true'::jsonb
      AND p.policy_json->'features'->('capability.callback.' ||
          encode(sha256(convert_to(destination,'UTF8')),'hex'))='true'::jsonb
    ))
  )
$$;
