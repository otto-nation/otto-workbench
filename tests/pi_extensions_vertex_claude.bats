#!/usr/bin/env bats
# The google-vertex-claude provider: model ids, locations, request re-addressing, tokens.
# select-on: ai/pi/extensions/vertex-claude/*
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  EXT="$REPO_ROOT/ai/pi/extensions/vertex-claude"
}

teardown() {
  common_teardown
}

# _node <script>: runs an ES-module script.
_node() {
  node --input-type=module -e "$1"
}

@test "a dateless model with a dated sibling is served under the dated Vertex id" {
  run _node "
    const { claudeModels } = await import('$EXT/models.ts');
    const out = claudeModels([
      { id: 'claude-haiku-4-5' }, { id: 'claude-haiku-4-5-20250101' }, { id: 'claude-haiku-4-5-20251001' },
      { id: 'claude-sonnet-5-5' }, { id: 'gpt-5' },
    ]);
    console.log(out.map((m) => m.id).join(','));
  "
  [ "$status" -eq 0 ]
  [ "$output" = "claude-haiku-4-5@20251001,claude-sonnet-5-5" ]
}

@test "model compat drops allowedFallbackModels and turns strict tools off" {
  run _node "
    const { claudeModels } = await import('$EXT/models.ts');
    const [m] = claudeModels([{ id: 'claude-opus-5-5', compat: { allowedFallbackModels: ['x'], supportsStrictTools: true, keep: 1 } }]);
    console.log(JSON.stringify(m.compat));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"supportsStrictTools":false,"keep":1}' ]
}

@test "location: per-model override beats CLOUD_ML_REGION beats global" {
  run _node "
    const { resolveLocation } = await import('$EXT/location.ts');
    const env = { CLOUD_ML_REGION: 'eu', VERTEX_REGION_CLAUDE_HAIKU_4_5: 'us', VERTEX_REGION_CLAUDE_5_5_OPUS: 'us-east5' };
    console.log([
      resolveLocation('claude-haiku-4-5@20251001', env),
      resolveLocation('claude-opus-5-5', env),
      resolveLocation('claude-sonnet-5-5', env),
      resolveLocation('claude-sonnet-5-5', {}),
    ].join(','));
  "
  [ "$status" -eq 0 ]
  [ "$output" = "us,us-east5,eu,global" ]
}

@test "location: a malformed region is an error, not a fall back to global" {
  run _node "
    const { resolveLocation } = await import('$EXT/location.ts');
    resolveLocation('claude-opus-5-5', { CLOUD_ML_REGION: 'us east' });
  "
  [ "$status" -ne 0 ]
  [[ "$output" == *"CLOUD_ML_REGION"* ]]
}

@test "stream URL uses the right host for global, multi-region and regional locations" {
  run _node "
    const { streamUrl } = await import('$EXT/location.ts');
    const id = 'claude-opus-5-5';
    console.log([
      streamUrl('p', id, {}),
      streamUrl('p', id, { CLOUD_ML_REGION: 'us' }),
      streamUrl('p', id, { CLOUD_ML_REGION: 'us-east5' }),
    ].join('\n'));
  "
  [ "$status" -eq 0 ]
  [ "${lines[0]}" = "https://aiplatform.googleapis.com/v1/projects/p/locations/global/publishers/anthropic/models/claude-opus-5-5:streamRawPredict" ]
  [ "${lines[1]}" = "https://aiplatform.us.rep.googleapis.com/v1/projects/p/locations/us/publishers/anthropic/models/claude-opus-5-5:streamRawPredict" ]
  [ "${lines[2]}" = "https://us-east5-aiplatform.googleapis.com/v1/projects/p/locations/us-east5/publishers/anthropic/models/claude-opus-5-5:streamRawPredict" ]
}

@test "fetch adapter moves the model into the URL, adds the version and drops the placeholder key" {
  run _node "
    const { createVertexFetch } = await import('$EXT/fetch.ts');
    let seen;
    const f = createVertexFetch({ projectId: 'proj', fetch: async (url, init) => { seen = { url, init }; return new Response('{}'); } });
    await f('https://vertex-claude.invalid/v1/messages?beta=true', {
      method: 'POST', headers: { 'x-api-key': 'vertex', authorization: 'Bearer t' },
      body: JSON.stringify({ model: 'claude-opus-5-5', max_tokens: 1 }),
    });
    console.log(seen.url);
    console.log(seen.init.body);
    console.log(seen.init.headers.get('x-api-key') ?? 'none', seen.init.headers.get('authorization'));
  "
  [ "$status" -eq 0 ]
  [[ "${lines[0]}" == *"/projects/proj/locations/"*"/models/claude-opus-5-5:streamRawPredict" ]]
  [ "${lines[1]}" = '{"max_tokens":1,"anthropic_version":"vertex-2023-10-16"}' ]
  [ "${lines[2]}" = "none Bearer t" ]
}

@test "fetch adapter answers an unroutable request with a 400, not a throw" {
  run _node "
    const { createVertexFetch } = await import('$EXT/fetch.ts');
    const f = createVertexFetch({ projectId: 'p', fetch: async () => { throw new Error('must not send'); } });
    const wrongPath = await f('https://x.invalid/v1/other', { body: '{}' });
    const noModel = await f('https://x.invalid/v1/messages', { body: '{}' });
    console.log(wrongPath.status, noModel.status);
  "
  [ "$status" -eq 0 ]
  [ "$output" = "400 400" ]
}

@test "token source refreshes an authorized_user file once and caches the token" {
  cred="$BATS_TEST_TMPDIR/adc.json"
  printf '%s' '{"type":"authorized_user","client_id":"c","client_secret":"s","refresh_token":"r"}' > "$cred"
  run _node "
    const { createTokenSource } = await import('$EXT/auth.ts');
    let calls = 0, body;
    const fake = async (uri, init) => { calls++; body = String(init.body); return new Response(JSON.stringify({ access_token: 'tok', expires_in: 3600 })); };
    const source = createTokenSource(fake);
    const a = await source('$cred');
    const b = await source('$cred');
    console.log(a, b, calls, body);
  "
  [ "$status" -eq 0 ]
  [ "$output" = "tok tok 1 grant_type=refresh_token&client_id=c&client_secret=s&refresh_token=r" ]
}

@test "token source names the credentials type it cannot use and the fix" {
  cred="$BATS_TEST_TMPDIR/adc.json"
  printf '%s' '{"type":"external_account"}' > "$cred"
  run _node "
    const { createTokenSource } = await import('$EXT/auth.ts');
    await createTokenSource(async () => { throw new Error('must not fetch'); })('$cred');
  "
  [ "$status" -ne 0 ]
  [[ "$output" == *'"external_account"'* ]]
  [[ "$output" == *"gcloud auth application-default login"* ]]
}

@test "token source signs an RS256 assertion for a service_account file" {
  run _node "
    const { generateKeyPairSync, createVerify } = await import('node:crypto');
    const { writeFileSync } = await import('node:fs');
    const { publicKey, privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
    const cred = '$BATS_TEST_TMPDIR/sa.json';
    writeFileSync(cred, JSON.stringify({ type: 'service_account', client_email: 'sa@p.iam', private_key: privateKey.export({ type: 'pkcs8', format: 'pem' }), token_uri: 'https://tok.invalid/t' }));
    const { createTokenSource } = await import('$EXT/auth.ts');
    let uri, body;
    const fake = async (u, init) => { uri = u; body = init.body; return new Response(JSON.stringify({ access_token: 'tok' })); };
    await createTokenSource(fake)(cred);
    const [h, c, sig] = body.get('assertion').split('.');
    const claims = JSON.parse(Buffer.from(c, 'base64url'));
    const ok = createVerify('RSA-SHA256').update(h + '.' + c).verify(publicKey, Buffer.from(sig, 'base64url'));
    console.log(uri, body.get('grant_type'), claims.iss, claims.aud, claims.scope, ok);
  "
  [ "$status" -eq 0 ]
  [ "$output" = "https://tok.invalid/t urn:ietf:params:oauth:grant-type:jwt-bearer sa@p.iam https://tok.invalid/t https://www.googleapis.com/auth/cloud-platform true" ]
}

@test "fetch adapter honours a region passed through env" {
  run _node "
    const { createVertexFetch } = await import('$EXT/fetch.ts');
    let url;
    const f = createVertexFetch({ projectId: 'p', env: { CLOUD_ML_REGION: 'eu' }, fetch: async (u) => { url = u; return new Response('{}'); } });
    await f('https://x.invalid/v1/messages', { body: JSON.stringify({ model: 'claude-opus-5-5' }) });
    console.log(url.split('/')[2]);
  "
  [ "$status" -eq 0 ]
  [ "$output" = "aiplatform.eu.rep.googleapis.com" ]
}
