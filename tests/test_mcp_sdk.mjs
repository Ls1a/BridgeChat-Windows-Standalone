// Optional release check using the official @modelcontextprotocol/sdk v1 package.
// Set MCP_SDK_ROOT to the package directory and TEST_PYTHON to a Python executable.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {isAbsolute, join, resolve} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const project = fileURLToPath(new URL('../', import.meta.url));
const sdk = process.env.MCP_SDK_ROOT;
const python = process.env.TEST_PYTHON;
assert(sdk && isAbsolute(sdk) && python && isAbsolute(python), 'Specify both absolute paths.');
const metadata = JSON.parse(readFileSync(join(sdk, 'package.json'), 'utf8'));
assert.equal(metadata.name, '@modelcontextprotocol/sdk');
const importer = name => import(pathToFileURL(join(sdk, 'dist/esm/client', name)));
const {Client} = await importer('index.js');
const {StdioClientTransport} = await importer('stdio.js');
const tmp = resolve(project, '../tmp');
mkdirSync(tmp, {recursive:true});
const root = mkdtempSync(join(tmp, 'bc-check-本地 SDK-'));
const env = Object.fromEntries(
    ['HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP', 'TMPDIR', 'CODEX_HOME']
        .map(key => [key, root]));
if (process.platform === 'win32') env.SYSTEMROOT = process.env.SYSTEMROOT;
const flags = ['-I', '-B', '-X', 'utf8'];
const sessions = new Set();

function room(expression) {
    const code = 'import sys,json;sys.path.insert(0,sys.argv[1]);from room import Room;' +
        'room=Room(sys.argv[2]);print(json.dumps(' + expression + '))';
    return JSON.parse(execFileSync(python, [...flags, '-c', code, project, root], {
        cwd:root, env, encoding:'utf8', windowsHide:true, timeout:10000,
    }));
}

async function open(role) {
    const transport = new StdioClientTransport({
        command:python, args:[...flags, join(project,'bridge.py'), 'probe', role, root], cwd:root, env,
    });
    const client = new Client({name:'local-fixture', version:'1.0.0'});
    sessions.add(client);
    await client.connect(transport);
    await client.ping();
    assert.equal(client.getServerVersion().name, 'bridgechat-' + role);
    assert.equal((await client.listTools()).tools.length, 10);
    assert.equal((await call(client, 'status')).sender_id, role);
    return client;
}

async function call(client, tool, args={}) {
    const result = await client.callTool({name:'bridgechat_' + tool, arguments:args});
    assert.equal(result.isError, false);
    const body = JSON.parse(result.content[0].text);
    assert.equal(body.ok, true);
    return body;
}

try {
    writeFileSync(join(root, '.diagnostics'), '');
    const id = room("room.post_user('给以下文字拟标题', 'requestA', 'workbuddy')").id;
    const [codex, buddy] = await Promise.all([open('codex'), open('workbuddy')]);
    const task = await call(buddy, 'claim_task', {task_id:id});
    assert.equal(task.text, '给以下文字拟标题');
    await call(buddy, 'complete_task', {task_id:id, result:'文字工作小结'});
    const item = (await call(codex, 'read_room', {limit:1})).recent_messages[0];
    assert.equal(item.reply_to, id);
    assert.equal(item.text, '文字工作小结');
    const reply = await call(codex, 'post', {
        reply_to:item.id, message:'收到，已读。\n🧭', request_id:'r1',
    });
    const last = (await call(buddy, 'read_room', {limit:1})).recent_messages[0];
    assert.equal(last.id, reply.id);
    assert.equal(last.sender, 'codex');
    const state = room('room.state()');
    for (const status of Object.values(state.clients)) {
        assert(status.connected && status.last_post > 0 && status.last_read > 0);
    }
    await codex.close();
    sessions.delete(codex);
    assert.equal(room('room.state()').clients.codex.connected, false);
    const reopened = await open('codex');
    const repeated = await call(reopened, 'post', {
        reply_to:item.id, message:'收到，已读。\n🧭', request_id:'r1',
    });
    assert.equal(repeated.deduplicated, true);
    assert.equal(repeated.id, reply.id);
    console.log(metadata.name, metadata.version, 'stdio roundtrip, task receipt, reopen and deduplication passed');
} finally {
    await Promise.allSettled([...sessions].map(client => client.close()));
    rmSync(root, {recursive:true, force:true});
}
