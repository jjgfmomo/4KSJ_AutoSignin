/**
 * 4KSJ Bark Worker — 运行在 Cloudflare Workers + D1 上的极简 Bark 兼容服务端。
 *
 * 为什么需要它：
 *   - Bark 是 iOS 原生推送（APNs）客户端，自建服务端后不需要 Server酱，也不依赖 ntfy.sh 中转；
 *   - Cloudflare Workers 免费、不需要绑定信用卡，适合没有 Visa/Mastercard 的 iPhone 用户。
 *
 * 兼容接口（满足 Bark iOS App 注册与 4KSJ 通知器推送）：
 *   GET  /healthz
 *   GET  /ping
 *   GET  /info
 *   GET|POST /register                 参数 devicetoken/device_token、key/device_key、device_type
 *   GET  /register/<device_key>        检查设备 key 是否已注册
 *   POST /push                         JSON: {device_key,title,body,subtitle,group,sound,...}
 *   GET|POST /<device_key>[/<title>[/<body>]]
 *
 * 环境变量（wrangler.toml [vars]）：
 *   ALLOW_NEW_DEVICE  首次注册时设为 true；注册完成后改为 false 可关闭新设备注册
 *   ALLOW_QUERY_NUMS  设为 false 可让 /info 不返回设备数量
 *
 * D1 绑定：database（表结构见 schema.sql）
 *
 * APNs 使用的 AuthKey/Team ID 来自 Bark 官方开源项目（Finb/bark-server）内置的公开推送密钥，
 * 主题必须是 me.fin.bark，官方 Bark App 才能接收。本文件为 4KSJ 项目原创的极简 MIT 实现。
 */

const APNS_HOST = "https://api.push.apple.com";
const APNS_TOPIC = "me.fin.bark";
const APNS_WATCH_TOPIC = "me.fin.bark.watch";
const APNS_KEY_ID = "LH4T9V5U4R";
const APNS_TEAM_ID = "5U8LBRXG3A";
const APNS_PRIVATE_KEY = `-----BEGIN PRIVATE KEY-----
MIGTAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBHkwdwIBAQQg4vtC3g5L5HgKGJ2+
T1eA0tOivREvEAY2g+juRXJkYL2gCgYIKoZIzj0DAQehRANCAASmOs3JkSyoGEWZ
sUGxFs/4pw1rIlSV2IC19M8u3G5kq36upOwyFWj9Gi3Ejc9d3sC7+SHRqXrEAJow
8/7tRpV+
-----END PRIVATE KEY-----`;

const VERSION = "2.4.0";
const MAX_PAYLOAD_BYTES = 4096;
const CORS_HEADERS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "Content-Type, Authorization",
};

export default {
  async fetch(request, env) {
    try {
      return await handleRequest(request, env);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      return jsonResponse({ code: 500, message: `internal error: ${message}`, timestamp: now() }, 500);
    }
  },
};

async function handleRequest(request, env) {
  if (request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS_HEADERS });
  }
  const url = new URL(request.url);
  const path = normalizePath(url.pathname);
  const database = env.database;

  if (path === "/healthz") {
    return textResponse("ok");
  }
  if (path === "/ping") {
    return jsonResponse({ code: 200, message: "pong", timestamp: now() });
  }
  if (path === "/info") {
    if (!database) {
      return jsonResponse({ code: 500, message: "D1 binding `database` is missing" }, 500);
    }
    const allowQueryNums = String(env.ALLOW_QUERY_NUMS ?? "true").toLowerCase() !== "false";
    let devices;
    if (allowQueryNums) {
      const row = await database.prepare("SELECT COUNT(*) AS n FROM devices WHERE token <> ''").first();
      devices = Number(row?.n ?? 0);
    }
    return jsonResponse({ version: VERSION, arch: "js", devices, timestamp: now() });
  }

  if (!database) {
    return jsonResponse({ code: 500, message: "D1 binding `database` is missing", timestamp: now() }, 500);
  }

  if (path === "/register") {
    if (!["GET", "POST"].includes(request.method)) {
      return jsonResponse({ code: 405, message: "method not allowed", timestamp: now() }, 405);
    }
    const params = await parseParams(request, url);
    return registerDevice(params, env, database);
  }

  if (path.startsWith("/register/")) {
    const deviceKey = sanitizeKey(decodeURIComponent(path.slice("/register/".length)));
    if (!deviceKey) {
      return jsonResponse({ code: 400, message: "device key is empty", timestamp: now() }, 400);
    }
    const row = await getDevice(database, deviceKey);
    if (!row || !row.token) {
      return jsonResponse(
        { code: 400, message: `failed to get [${deviceKey}] device token from database`, timestamp: now() },
        400,
      );
    }
    return jsonResponse({ code: 200, message: "success", timestamp: now() });
  }

  // 以下全部属于推送接口
  const params = await parsePushParams(request, url, path);
  return pushDevice(params, env, database);
}

async function registerDevice(params, env, database) {
  const deviceToken = normalizeDeviceToken(params.devicetoken ?? params.device_token);
  const deviceType = String(params.device_type || "ios").toLowerCase();
  const allowNewDevice = String(env.ALLOW_NEW_DEVICE ?? "true").toLowerCase() !== "false";

  if (!deviceToken) {
    return jsonResponse({ code: 400, message: "device token is empty or invalid", timestamp: now() }, 400);
  }
  if (deviceType !== "ios" && deviceType !== "watchos") {
    return jsonResponse({ code: 400, message: `invalid device type: ${deviceType}`, timestamp: now() }, 400);
  }

  let key = sanitizeKey(params.device_key ?? params.key);
  let existingKey = false;
  if (key) {
    existingKey = Boolean(await getDevice(database, key));
  }
  if (!existingKey) {
    if (!allowNewDevice) {
      return jsonResponse(
        { code: 403, message: "device registration is disabled (ALLOW_NEW_DEVICE=false)", timestamp: now() },
        403,
      );
    }
    // 官方 Bark 语义：客户端带来的未知 key 不直接信任，统一生成新的随机 key 返回给 App 保存
    key = generateDeviceKey();
  }

  const timestamp = now();
  await database
    .prepare(
      "INSERT INTO devices (key, token, device_type, updated_at) VALUES (?, ?, ?, ?) " +
        "ON CONFLICT(key) DO UPDATE SET token = excluded.token, device_type = excluded.device_type, updated_at = excluded.updated_at",
    )
    .bind(key, deviceToken, deviceType, timestamp)
    .run();

  return jsonResponse({
    code: 200,
    message: "success",
    timestamp,
    data: {
      key,
      device_key: key,
      device_token: deviceToken,
      device_type: deviceType,
    },
  });
}

async function pushDevice(params, env, database) {
  // 批量推送：device_keys 支持数组或逗号分隔字符串
  const batch = normalizeDeviceKeys(params.device_keys);
  if (batch.length > 0) {
    const results = [];
    for (const deviceKey of batch) {
      const response = await pushSingle({ ...params, device_key: deviceKey }, env, database);
      let data = {};
      try {
        data = await response.json();
      } catch {
        data = { message: "invalid response" };
      }
      results.push({ code: response.status, message: data.message, device_key: deviceKey });
    }
    return jsonResponse({ code: 200, message: "success", data: results, timestamp: now() });
  }
  return pushSingle(params, env, database);
}

async function pushSingle(params, env, database) {
  const deviceKey = sanitizeKey(params.device_key);
  if (!deviceKey) {
    return jsonResponse({ code: 400, message: "device key is empty", timestamp: now() }, 400);
  }

  const device = await getDevice(database, deviceKey);
  if (!device || !device.token) {
    return jsonResponse(
      { code: 400, message: `failed to get [${deviceKey}] device token from database`, timestamp: now() },
      400,
    );
  }

  const payload = buildApnsPayload(params);
  if (byteLength(JSON.stringify(payload)) > MAX_PAYLOAD_BYTES) {
    return jsonResponse({ code: 413, message: "push payload too large (max 4096 bytes)", timestamp: now() }, 413);
  }

  const apns = await sendApns(device, params, payload);
  if (apns.status === 200) {
    return jsonResponse({ code: 200, message: "success", timestamp: now() });
  }

  if (apns.status === 410 || (apns.status === 400 && apns.reason.includes("BadDeviceToken"))) {
    // 设备卸载/重装后 token 失效：清空 token，等 App 重新注册
    await database
      .prepare("UPDATE devices SET token = '', updated_at = ? WHERE key = ?")
      .bind(now(), deviceKey)
      .run();
  }
  const status = apns.status >= 400 && apns.status < 600 ? apns.status : 502;
  return jsonResponse(
    { code: apns.status, message: `push failed: ${apns.reason}`, timestamp: now() },
    status,
  );
}

function buildApnsPayload(params) {
  const isDelete = ["1", "true"].includes(String(params.delete ?? "").toLowerCase());
  const title = asText(params.title);
  const subtitle = asText(params.subtitle);
  const body = asText(params.body);
  const group = asText(params.group || params["thread-id"]);
  const sound = normalizeSound(params.sound);
  const level = asText(params.level).toLowerCase();

  const aps = isDelete
    ? { "content-available": 1, "mutable-content": 1 }
    : {
        alert: {
          title,
          subtitle,
          body: !title && !subtitle && !body ? "Empty Message" : body,
        },
        sound,
        category: "myNotificationCategory",
        "mutable-content": 1,
      };
  if (!isDelete && group) {
    aps["thread-id"] = group;
  }
  const levelMap = {
    passive: "passive",
    active: "active",
    timesensitive: "time-sensitive",
    "time-sensitive": "time-sensitive",
    critical: "critical",
  };
  if (!isDelete && level && levelMap[level]) {
    aps["interruption-level"] = levelMap[level];
  }

  // Bark App 的扩展字段（group/url/icon/level/badge 等）放在 aps 顶层，值统一转字符串
  const ext = {};
  for (const [rawKey, value] of Object.entries(params)) {
    const key = rawKey.toLowerCase();
    if (
      ["device_key", "device_keys", "devicetoken", "device_token", "title", "subtitle", "body", "sound", "delete"].includes(key)
    ) {
      continue;
    }
    if (value === undefined || value === null || value === "") continue;
    ext[key] = typeof value === "string" ? value : String(value);
  }
  if (group) {
    ext.group = group;
  }
  return { aps, ...ext };
}

async function sendApns(device, params, payload) {
  const jwt = await createApnsJwt();
  const headers = {
    authorization: `bearer ${jwt}`,
    "apns-topic": device.device_type === "watchos" ? APNS_WATCH_TOPIC : APNS_TOPIC,
    "apns-push-type": ["1", "true"].includes(String(params.delete ?? "").toLowerCase()) ? "background" : "alert",
    "apns-expiration": String(now() + 86400),
    "content-type": "application/json",
  };
  const collapseId = asText(params.id);
  if (collapseId) {
    headers["apns-collapse-id"] = collapseId.slice(0, 64);
  }

  let response;
  try {
    response = await fetch(`${APNS_HOST}/3/device/${encodeURIComponent(device.token)}`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
  } catch (error) {
    return { status: 502, reason: `APNs network error: ${error instanceof Error ? error.message : String(error)}` };
  }

  if (response.status === 200) {
    return { status: 200, reason: "success" };
  }
  let reason = `HTTP ${response.status}`;
  const text = await response.text();
  try {
    const parsed = JSON.parse(text);
    if (parsed && parsed.reason) reason = String(parsed.reason);
  } catch {
    if (text) reason = text.slice(0, 200);
  }
  return { status: response.status, reason };
}

async function createApnsJwt() {
  const header = base64UrlEncode(JSON.stringify({ alg: "ES256", kid: APNS_KEY_ID }));
  const claims = base64UrlEncode(JSON.stringify({ iss: APNS_TEAM_ID, iat: now() }));
  const signingInput = `${header}.${claims}`;
  const privateKey = await crypto.subtle.importKey(
    "pkcs8",
    pemToArrayBuffer(APNS_PRIVATE_KEY),
    { name: "ECDSA", namedCurve: "P-256" },
    false,
    ["sign"],
  );
  const signature = await crypto.subtle.sign(
    { name: "ECDSA", hash: "SHA-256" },
    privateKey,
    new TextEncoder().encode(signingInput),
  );
  return `${signingInput}.${base64UrlEncodeBytes(new Uint8Array(signature))}`;
}

async function getDevice(database, key) {
  return database
    .prepare("SELECT key, token, device_type FROM devices WHERE key = ?")
    .bind(key)
    .first();
}

async function parseParams(request, url) {
  const contentType = (request.headers.get("content-type") || "").toLowerCase();
  const params = {};

  if (request.method !== "GET" && request.method !== "HEAD") {
    if (contentType.includes("application/json")) {
      try {
        const body = await request.json();
        if (body && typeof body === "object" && !Array.isArray(body)) {
          for (const [key, value] of Object.entries(body)) {
            params[key.toLowerCase()] = value;
          }
        }
      } catch {
        throw new Error("request body is not valid JSON");
      }
    } else if (contentType.includes("application/x-www-form-urlencoded") || contentType.includes("multipart/form-data")) {
      const form = await request.formData();
      form.forEach((value, key) => {
        params[key.toLowerCase()] = typeof value === "string" ? value : "";
      });
    }
  }
  url.searchParams.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (params[lower] === undefined) params[lower] = value;
  });
  return params;
}

async function parsePushParams(request, url, path) {
  const params = await parseParams(request, url);
  const parts = path.split("/").filter(Boolean).map((part) => safeDecode(part));

  if (path !== "/push" && parts.length > 0) {
    params.device_key = parts[0];
    if (parts.length === 2) {
      params.body = parts[1];
    } else if (parts.length === 3) {
      params.title = parts[1];
      params.body = parts[2];
    } else if (parts.length === 4) {
      params.title = parts[1];
      params.subtitle = parts[2];
      params.body = parts[3];
    } else if (parts.length > 4) {
      throw new Error(`unsupported push path: ${path}`);
    }
  }
  return params;
}

function normalizePath(pathname) {
  if (!pathname || pathname === "/") return "/";
  const collapsed = `/${pathname.split("/").filter(Boolean).join("/")}`;
  return collapsed;
}

function normalizeDeviceToken(value) {
  const token = String(value ?? "").trim().toLowerCase();
  if (!/^[a-f0-9]{32,200}$/.test(token)) return "";
  return token;
}

function normalizeDeviceKeys(value) {
  if (!value) return [];
  if (Array.isArray(value)) return value.map(sanitizeKey).filter(Boolean);
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (!trimmed) return [];
    if (trimmed.startsWith("[")) {
      try {
        const parsed = JSON.parse(trimmed);
        if (Array.isArray(parsed)) return parsed.map(sanitizeKey).filter(Boolean);
      } catch {
        return [];
      }
    }
    return trimmed.split(",").map(sanitizeKey).filter(Boolean);
  }
  return [];
}

function sanitizeKey(value) {
  return String(value ?? "").replace(/[^a-zA-Z0-9_-]/g, "").slice(0, 64);
}

function generateDeviceKey() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return base64UrlEncodeBytes(bytes);
}

function normalizeSound(value) {
  const sound = asText(value);
  if (!sound) return "1107.caf";
  return sound.endsWith(".caf") ? sound : `${sound}.caf`;
}

function asText(value) {
  if (value === undefined || value === null) return "";
  return typeof value === "string" ? value : String(value);
}

function safeDecode(value) {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

function now() {
  return Math.floor(Date.now() / 1000);
}

function byteLength(text) {
  return new TextEncoder().encode(text).length;
}

function pemToArrayBuffer(pem) {
  const base64 = pem.replace(/-----[^-]+-----/g, "").replace(/\s+/g, "");
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes.buffer;
}

function base64UrlEncode(text) {
  return base64UrlEncodeBytes(new TextEncoder().encode(text));
}

function base64UrlEncodeBytes(bytes) {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", ...CORS_HEADERS },
  });
}

function textResponse(text, status = 200) {
  return new Response(text, {
    status,
    headers: { "content-type": "text/plain; charset=utf-8", ...CORS_HEADERS },
  });
}