/** Independent client B for the local registrar profile. No imports from client A or the driver. */
import * as fs from "node:fs";
import {createHash, createPublicKey, randomBytes, verify} from "node:crypto";
import {createInterface} from "node:readline";

type Obj = Record<string, any>;
type Entry = {seq: number, type: string, author: string, ts: string, prev_hash: string | null, body: Obj, entry_hash: string};
type Journal = {spec_version: string, operation_id: string, chain: Entry[]};
function need(ok: unknown, why: string): asserts ok { if (!ok) throw new Error(why); }

// Native JSON.parse discards duplicate names. Parse the bounded integer-only fixture domain explicitly.
function strictJSON(input: string): any {
    let i = 0;
    const space = () => { while (i < input.length && /[ \t\r\n]/.test(input[i])) ++i; };
    const string = () => {
        const re = /"(?:\\["\\/bfnrt]|\\u[0-9a-fA-F]{4}|[^"\\\u0000-\u001f])*"/y;
        re.lastIndex = i;
        const m = re.exec(input);
        need(m, "invalid JSON string");
        i = re.lastIndex;
        const s = JSON.parse(m[0]);
        need(s.isWellFormed(), "invalid Unicode");
        return s;
    };
    function value(depth: number): any {
        need(depth < 100, "JSON nesting");
        space();
        const ch = input[i];
        if (ch === '"') return string();
        if (ch === "{" || ch === "[") {
            ++i; space();
            const dict = ch === "{", end = dict ? "}" : "]";
            const obj = dict ? Object.create(null) : [];
            if (input[i] !== end) {
                for (;;) {
                    if (dict) {
                        space();
                        const k = string();
                        need(!Object.hasOwn(obj,k), "duplicate JSON key");
                        need(/^[\x00-\x7f]*$/.test(k), "non-ASCII JSON key");
                        space(); need(input[i++] === ":", "missing colon");
                        obj[k] = value(depth + 1);
                    } else obj.push(value(depth + 1));
                    space();
                    if (input[i] !== ",") break;
                    ++i;
                }
            }
            need(input[i++] === end, "unclosed JSON container");
            return obj;
        }
        const re = /(?:true|false|null|-?(?:0|[1-9]\d*))/y; re.lastIndex = i;
        const m = re.exec(input); need(m, "invalid JSON value"); i = re.lastIndex;
        const v = JSON.parse(m[0]);
        need(typeof v !== "number" || Number.isSafeInteger(v), "invalid fixture integer");
        return v;
    }
    const result = value(0); space(); need(i === input.length, "trailing JSON"); return result;
}
function canonical(v: any): string {
    if (Array.isArray(v)) return "[" + v.map(canonical).join(",") + "]";
    if (v !== null && typeof v === "object")
        return "{" + Object.keys(v).sort().map(k => JSON.stringify(k) + ":" + canonical(v[k])).join(",") + "}";
    return JSON.stringify(v);
}
const hash = (v: any): string => "sha256:" + createHash("sha256").update(canonical(v)).digest("hex");
const same = (a: any, b: any): boolean => canonical(a) === canonical(b);
function exact(o: Obj, keys: string[]): void { need(same(Object.keys(o).sort(), [...keys].sort()), "unexpected fields"); }
const read = (file: string): any => strictJSON(fs.readFileSync(file, "utf8"));
if (process.argv[2] === "--check-encoding") {
    for (const vector of read(process.argv[3])) need(hash(strictJSON(vector.json)) === vector.hash,"encoding vector");
    process.exit(0);
}
const journal: Journal = read("record.json"), profile: Obj = read("profile.json");
const first = journal.chain[0], intent = first.body;
exact(journal,["spec_version","operation_id","chain"]);
exact(first,["type","seq","author","ts","prev_hash","body","entry_hash"]);
exact(intent,["spec_version","operation_id","target_id","owner_binding","action","canonical_params","intent_hash","expires_at"]);
exact(intent.canonical_params,["channel_id","duration_s","sample_rate_hz"]);
const {entry_hash: initialHead, ...preimage} = first;
need(journal.spec_version === "0.1" && first.type === "INTENT" && first.seq === 0 &&
    first.prev_hash === null && initialHead === hash(preimage) && first.author === "client-A", "invalid handoff prefix");
need(intent.spec_version === journal.spec_version && intent.operation_id === journal.operation_id &&
    /^(?:[a-f0-9]{2}){16,}$/.test(intent.operation_id), "invalid operation ID");
const {target_id, owner_binding, action, canonical_params} = intent;
need(action === "start_recording" && target_id === profile.target_id && canonical_params.channel_id === profile.channel_id &&
    owner_binding === profile.client_b_authorization.owner_binding &&
    hash({target_id,owner_binding,action,canonical_params}) === intent.intent_hash, "intent mismatch");
need(Number.isSafeInteger(canonical_params.duration_s) && canonical_params.duration_s > 0 &&
    Number.isSafeInteger(canonical_params.sample_rate_hz) && canonical_params.sample_rate_hz > 0, "intent parameters");
const key = createPublicKey({format:"jwk",key:{kty:"OKP",crv:"Ed25519",x:profile.public_key_raw_base64url}});
const resumeHead = process.env.FR_RESUME_HEAD;
for (let i=1; i<journal.chain.length; i++) {
    const {entry_hash, ...entry} = journal.chain[i];
    need(entry.seq === i && entry.prev_hash === journal.chain[i-1].entry_hash && hash(entry) === entry_hash &&
         entry.ts >= journal.chain[i-1].ts, "invalid continuation chain");
}
if (resumeHead !== undefined) {
    const tip = journal.chain.at(-1)!;
    need(resumeHead === tip.entry_hash && tip.type === "HANDOFF_VERDICT" &&
         tip.body.current_resource.verdict === "UNKNOWN" && tip.body.next_action.kind === "read_again",
         "invalid recovery checkpoint");
} else if (journal.chain.length !== 1) {
    const ack = journal.chain[1], b = ack.body, req = b.request, resp = b.response, p = resp?.payload;
    need(p && req && resp, "missing initial acknowledgement");
    exact(resp,["key_id","alg","payload","signature"]);
    exact(p,["kind","status","operation_id","owner_binding","intent_hash","request_digest","challenge",
             "target_id","channel_id","session_id","generation","observed_at"]);
    need(journal.chain.length === 2 && ack.type === "EVIDENCE" && ack.author === "client-A" &&
         b.collector === "client-A" && b.source === target_id && !Object.hasOwn(b, "verdict_ref") &&
         req.method === "start_recording" && req.target_id === target_id && req.channel_id === canonical_params.channel_id &&
         same(req.canonical_params,canonical_params) && p?.kind === "start_ack" && p.status === "active" &&
         p.target_id === target_id && p.channel_id === req.channel_id && p.challenge === req.challenge &&
         typeof req.challenge === "string" && Buffer.from(req.challenge,"base64url").length >= 16 &&
         Buffer.from(req.challenge,"base64url").toString("base64url") === req.challenge &&
         p.request_digest === hash(req) && ["operation_id","intent_hash","owner_binding"].every(k => req[k] === intent[k] && p[k] === intent[k]) &&
         typeof p.session_id === "string" && p.session_id.length > 0 && Number.isSafeInteger(p.generation) && p.generation >= 0 &&
         first.ts <= b.sent_at && b.sent_at <= p.observed_at && p.observed_at <= b.received_at && b.received_at <= ack.ts &&
         resp.key_id === profile.key_id && resp.alg === "Ed25519" &&
         Buffer.from(resp.signature,"base64url").toString("base64url") === resp.signature &&
         verify(null,Buffer.from(canonical(p)),key,Buffer.from(resp.signature,"base64url")),
         "invalid initial start receipt");
}
let now = process.env.FR_CLOCK!;
need(now >= journal.chain.at(-1)!.ts, "clock precedes handoff");
const timeoutMs = Number(process.env.FR_REPLY_TIMEOUT_MS ?? 10000);
need(Number.isInteger(timeoutMs) && timeoutMs > 0 && timeoutMs <= 60000, "invalid response timeout");
const lines = createInterface({input:process.stdin, crlfDelay:Infinity});
const incoming = lines[Symbol.asyncIterator]();
function save(next: Journal, expectedHead: string): void {
    const encoded = JSON.stringify(next,null,2) + "\n";
    const tag = randomBytes(12).toString("hex"), tmp = tag + ".tmp";
    let lock: number;
    try { lock = fs.openSync("record.lock","wx"); }
    catch (e) { fs.writeFileSync("branch-" + tag + ".json",encoded,{flag:"wx"}); throw e; }
    try {
        const current = read("record.json");
        if (!same(current, journal) || current.chain.at(-1)?.entry_hash !== expectedHead) {
            fs.writeFileSync("branch-" + tag + ".json",encoded,{flag:"wx"}); throw new Error("record conflict");
        }
        const fd = fs.openSync(tmp,"wx");
        try { fs.writeFileSync(fd,encoded); fs.fsyncSync(fd); } finally { fs.closeSync(fd); }
        // Deterministic process-loss switch for the persistence acceptance test.
        if (process.env.FR_TEST_CUT_AFTER_FSYNC === "1") process.exit(86);
        fs.renameSync(tmp,"record.json");
        if (process.platform !== "win32") {
            const dir = fs.openSync(".","r"); try { fs.fsyncSync(dir); } finally { fs.closeSync(dir); }
        }
    } finally { fs.closeSync(lock); fs.unlinkSync("record.lock"); if (fs.existsSync(tmp)) fs.unlinkSync(tmp); }
}
function append(type: string, body: Obj): Entry {
    const prev = journal.chain.at(-1)!.entry_hash;
    const raw = {seq:journal.chain.length,type,author:"client-B",ts:now,prev_hash:prev,body};
    const e: Entry = {...raw,entry_hash:hash(raw)};
    save({...journal,chain:[...journal.chain,e]}, prev);
    journal.chain.push(e); return e;
}
let serial = journal.chain.length - 1;
function request(method: string, fields: Obj = {}): Obj {
    return {request_id:"b-" + (++serial),method,target_id,channel_id:profile.channel_id,
        challenge:randomBytes(18).toString("base64url"),...fields};
}
const binding = (p: Obj) => ["operation_id","owner_binding","intent_hash"].every(k => p[k] === intent[k]);
const address = (p: Obj) => ({session_id:p.session_id,generation:p.generation});
class ReadRecoveryRequired extends Error {}

async function receiveLine(): Promise<IteratorResult<string> | undefined> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
        return await Promise.race([incoming.next(), new Promise<undefined>(resolve => {
            timer = setTimeout(() => resolve(undefined), timeoutMs);
        })]);
    } finally { clearTimeout(timer); }
}
async function exchange(req: Obj, verdict?: Entry): Promise<Entry> {
    const sent_at = now;
    const credential = req.method === "cancel_if_current" ? process.env.FR_CANCEL :
        req.method === "start_recording" ? process.env.FR_RETRY : process.env.FR_READ;
    need(credential, "missing credential");
    process.stdout.write(JSON.stringify({request:req,credential}) + "\n");
    const line = await receiveLine();
    if (!line || line.done) {
        const evidence: Obj = {source:target_id,collector:"client-B",sent_at,received_at:now,request:req,
            error:{kind:verdict ? "outcome_unknown":"read_error",code:line ? "pipe_closed" : "reply_timeout"}};
        if (verdict) evidence.verdict_ref=verdict.entry_hash;
        const failed = append("EVIDENCE",evidence);
        append("HANDOFF_VERDICT",{rules_version:profile.rules_version,trust_profile:profile.profile_id,
            profile_digest:hash(profile),evidence_refs:[failed.entry_hash],
            original_operation:fact(failed,{status:"unknown"}),current_resource:fact(failed,{verdict:"UNKNOWN",level:"L0"}),
            reason:evidence.error.code,missing_evidence:["original_operation.status","current.operation_id","current.intent_hash",
                "current.owner_binding","current.session_id","current.generation","fresh_executor_receipt"],
            next_action:{kind:"read_again"}});
        throw new ReadRecoveryRequired();
    }
    const wire = strictJSON(line.value);
    const resp = wire.response;
    const received = wire.received_at;
    need(Date.parse(received) >= Date.parse(sent_at), "clock reversal");
    now = received;
    const body: Obj = {source:target_id,collector:"client-B",sent_at,received_at:received,request:req,response:resp};
    if (verdict) body.verdict_ref = verdict.entry_hash;
    const signed = resp && ["signature","alg","key_id","payload"].some(k => Object.hasOwn(resp,k));
    const localL1 = !signed && profile.trust_local_l1 === true &&
        ["channel_snapshot","operation_history"].includes(resp?.kind);
    if (signed || localL1) {
        const p = signed ? resp.payload : resp;
        if (signed) {
            exact(resp,["key_id","alg","payload","signature"]);
            const sig = Buffer.from(resp.signature,"base64url");
            need(resp.key_id === profile.key_id && resp.alg === "Ed25519" && sig.length === 64 &&
                sig.toString("base64url") === resp.signature && verify(null,Buffer.from(canonical(p)),key,sig), "invalid receipt");
        }
        need(p.request_digest === hash(req) && p.challenge === req.challenge && p.target_id === target_id &&
            p.channel_id === req.channel_id && Date.parse(sent_at) <= Date.parse(p.observed_at) &&
            Date.parse(p.observed_at) <= Date.parse(received), "unbound response or invalid time");
        if (req.method === "cancel_if_current") {
            exact(p,["kind","target_id","channel_id","request_digest","challenge","observed_at","principal","authorization","result","reason","applied"]);
            need(p.kind === "conditional_cancel_result" && p.principal === profile.client_b_authorization.principal &&
                ["rejected","applied"].includes(p.result) && (p.result === "applied") === p.applied, "command result");
        } else if (p.kind === "registry_lookup") {
            need(signed && req.method === "read_operation" && p.status === "not_found" && p.owner_binding === owner_binding &&
                p.operation_id === req.operation_id && p.complete_through === p.observed_at &&
                Date.parse(p.complete_from) <= Date.parse(p.complete_through), "registry coverage");
        } else if (p.kind === "channel_availability") {
            need(signed && req.method === "read_channel" && p.status === "idle" && p.atomic_deduplication === true, "availability");
        } else if (p.kind === "start_ack") {
            need(signed && req.method === "start_recording" && binding(p) && p.status === "active", "retry receipt");
        } else {
            const keys = ["kind","target_id","channel_id","request_digest","challenge","observed_at","operation_id","intent_hash","session_id","generation","status","status_since"];
            if (!localL1 || Object.hasOwn(p,"owner_binding")) keys.push("owner_binding");
            exact(p,keys);
            need(typeof p.session_id === "string" && Number.isSafeInteger(p.generation) && p.generation >= 0 &&
                Date.parse(p.status_since) <= Date.parse(p.observed_at), "session receipt");
            need(req.method === "read_channel" ? p.kind === "channel_snapshot" && p.status === "active" :
                p.kind === "operation_history" && binding(p) && ["active","completed","cancelled"].includes(p.status), "wrong read view");
        }
    } else {
        exact(resp,["status"]);
        need(req.method === "read_channel" ? ["busy","idle"].includes(resp.status) :
            req.method === "read_operation" && resp.status === "not_found", "unrecognized unsigned response");
    }
    return append("EVIDENCE",body);
}
function view(e?: Entry): Obj | undefined {
    const r = e?.body.response;
    return r?.payload ?? (profile.trust_local_l1 && r?.kind ? r : undefined);
}
function fact(e: Entry, fields: Obj): Obj {
    const p = view(e);
    return {...fields,as_of:p?.observed_at ?? e.body.received_at,
        time_basis:p ? "executor_observation" : "collector_receive", evidence_ref:e.entry_hash};
}
function decide(channel: Entry, history: Entry | undefined, objective: string, after?: Entry): Entry {
    const live = view(channel), past = view(history);
    const covered = past?.kind === "registry_lookup" && Date.parse(past.complete_from) <= Date.parse(first.ts);
    const original = past?.kind === "operation_history" ? past.status : covered ? "not_started" : "unknown";
    let verdict = "UNKNOWN";
    const missing: string[] = [];
    if (original === "unknown") missing.push("original_operation.status");
    if (!live) missing.push("current.operation_id","current.intent_hash","current.owner_binding","current.session_id","current.generation","fresh_executor_receipt");
    else if (Date.parse(now)-Date.parse(live.observed_at) > profile.max_observation_age_ms_inclusive) missing.push("current.freshness");
    else if (live.kind === "channel_availability") {
        if (covered) verdict = "NOT_STARTED"; else missing.push("current.active_session");
    } else if (!Object.hasOwn(live,"owner_binding")) missing.push("current.owner_binding");
    else if (!binding(live)) verdict = "FOREIGN";
    else if (past && (past.status !== "active" || !same(address(live),address(past)))) missing.push("consistent_session_binding");
    else verdict = "CONFIRMED_OWN";
    const grant = profile.client_b_authorization;
    const authorized = grant.target_id === target_id && grant.channel_id === profile.channel_id &&
        grant.owner_binding === owner_binding && Date.parse(grant.valid_from) <= Date.parse(now) &&
        Date.parse(now) < Date.parse(grant.valid_before);
    let next: Obj = {kind:"await_human_review"};
    const eligible = Boolean(channel.body.response.payload) ||
        (profile.trust_local_l1 === true && profile.minimum_for_control === "L1");
    if (verdict === "CONFIRMED_OWN" && authorized && eligible) {
        if (objective === "cancel" && grant.permissions.includes("cancel_own_if_current") && Date.parse(now) < Date.parse(intent.expires_at)) {
            next = {kind:"send_conditional_cancel", request:request("cancel_if_current",{
                operation_id:intent.operation_id,owner_binding,intent_hash:intent.intent_hash,if_current:address(live)})};
        } else if (grant.permissions.includes("read_own_history")) next = {kind:"observe_session"};
    } else if (verdict === "NOT_STARTED" && authorized && objective === "start_if_absent" && live?.atomic_deduplication === true &&
               Date.parse(now) < Date.parse(intent.expires_at) && grant.permissions.includes("retry_same_operation")) {
        next = {kind:"retry_same_operation",request:request("start_recording",{
            operation_id:intent.operation_id,owner_binding,intent_hash:intent.intent_hash,canonical_params})};
    } else if (original === "completed" || original === "cancelled") next = {kind:"close_" + original + "_operation"};
    const refs = [after,history,channel].filter((e): e is Entry => e !== undefined).map(e => e.entry_hash);
    return append("HANDOFF_VERDICT",{rules_version:profile.rules_version,trust_profile:profile.profile_id,
        profile_digest:hash(profile),evidence_refs:refs,original_operation:fact(history ?? channel,{status:original}),
        current_resource:fact(channel,{verdict,level:channel.body.response.payload ? "L2":live ? "L1":"L0"}),reason:missing.length ? "insufficient_evidence" :
        verdict === "FOREIGN" ? "current_binding_differs" : verdict === "NOT_STARTED" ? "registry_covered_and_idle" : "active_binding_matches_intent",
        missing_evidence:missing,next_action:next});
}
async function run(): Promise<void> {
    const readChannel = () => exchange(request("read_channel"));
    const readHistory = () => exchange(request("read_operation",{operation_id:intent.operation_id}));
    // After an uncertain mutation, establish the original outcome before interpreting the current resource.
    const recoveringMutation = resumeHead && journal.chain.some(e => e.type === "EVIDENCE" && e.body.verdict_ref);
    let history = recoveringMutation ? await readHistory() : undefined;
    const channel = await readChannel();
    if (!history && view(channel)) history = await readHistory();
    let decision = decide(channel,history,resumeHead ? "observe" : process.env.FR_OBJECTIVE ?? "observe");
    if (["send_conditional_cancel","retry_same_operation"].includes(decision.body.next_action.kind)) {
        const receipt = await exchange(decision.body.next_action.request,decision);
        const freshHistory = await readHistory();
        const freshChannel = await readChannel();
        decision = decide(freshChannel,freshHistory,"observe",receipt);
    }
    const state = decision.body.original_operation.status;
    if (decision.body.next_action.kind === "close_" + state + "_operation") {
        const timeKey = state === "completed" ? "completion_observed_at":"cancellation_observed_at";
        append("RESOLUTION",{operation_id:intent.operation_id,outcome:"confirmed_" + state,
            verdict_ref:decision.entry_hash,evidence_refs:decision.body.evidence_refs,
            [timeKey]:decision.body.original_operation.as_of});
    }
    if (decision.body.next_action.kind === "observe_session") {
        const e = await readHistory(), observed = view(e);
        const currentEvidence = journal.chain.find(row => row.entry_hash === decision.body.current_resource.evidence_ref);
        need(observed && binding(observed) && observed.status === "active" &&
            same(address(observed),address(view(currentEvidence)!)), "monitored session changed");
    }
}
try { await run(); }
catch (error) {
    if (!(error instanceof ReadRecoveryRequired)) throw error;
    process.exitCode = 75;
} finally { lines.close(); process.stdin.unref?.(); }
