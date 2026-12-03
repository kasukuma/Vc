from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import json
import os
import re
import socket
import ssl
import struct
import time
from urllib.parse import parse_qs, quote, unquote, urlparse, urlunparse

for _np_var in ("NO_PROXY", "no_proxy", "GLOBAL_AGENT_NO_PROXY"):
    _np_val = os.environ.get(_np_var, "")
    if _np_val:
        os.environ[_np_var] = ",".join(
            p.strip()
            for p in _np_val.split(",")
            if p.strip() and not ("::" in p or "[" in p or "]" in p)
        )

import httpx
from fastapi import APIRouter, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse

try:
    from curl_cffi.const import CurlOpt
    from curl_cffi.requests import AsyncSession as CurlAsyncSession
except Exception:
    CurlOpt = None
    CurlAsyncSession = None


def _scrub_curl_cookies(curl) -> None:
    if curl is None or CurlOpt is None:
        return
    try:
        curl.setopt(CurlOpt.COOKIELIST, "ALL")
        curl.setopt(CurlOpt.COOKIELIST, "SESS")
        if not (os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY")):
            ipresolve = getattr(CurlOpt, "IPRESOLVE", None)
            if ipresolve is not None:
                curl.setopt(ipresolve, 1)
    except Exception:
        pass


if CurlAsyncSession is not None:

    class StatelessCurlSession(CurlAsyncSession):
        async def pop_curl(self):
            curl = await super().pop_curl()
            _scrub_curl_cookies(curl)
            return curl

        def push_curl(self, curl) -> None:
            _scrub_curl_cookies(curl)
            super().push_curl(curl)

        async def request(self, method: str, url: str, *args, **kwargs):
            kwargs["discard_cookies"] = True
            try:
                self._cookies.clear()
            except Exception:
                pass
            try:
                return await super().request(method, url, *args, **kwargs)
            finally:
                try:
                    self._cookies.clear()
                except Exception:
                    pass

else:
    StatelessCurlSession = None


SERVICE_NAME = "Venice.ai"
SERVICE_ICON = "VN"
SERVICE_PATH = "/venice/"

SCRAMJET_VERSION = "2.0.67-alpha.2"
CONTROLLER_VERSION = "0.0.14"
UTILS_VERSION = "0.0.3"
LIBCURL_VERSION = "2.0.5"
EPOXY_VERSION = "3.0.1"
RUNTIME_REV = "20261202-vn2"

SCRAMJET_WISP_URL = os.getenv("SCRAMJET_WISP_URL", "").strip()

VENICE_HOME = "https://venice.ai/chat/default"
VENICE_LOGIN = "https://venice.ai/sign-in"
GOOGLE_LOGIN = "https://accounts.google.com/ServiceLogin?hl=ja"

VENICE_HOSTS = {
    "venice.ai",
    "www.venice.ai",
    "outerface.venice.ai",
    "api.venice.ai",
    "cdn.venice.ai",
    "media.venice.ai",
    "docs.venice.ai",
    "clerk.venice.ai",
    "accounts.venice.ai",
    "veniceai-status.com",
    "www.veniceai-status.com",
}

VN_PURE_IMAGE_SUFFIXES = (
    "media.venice.ai",
    "images.clerk.dev",
    "img.clerk.com",
    "assets.basehub.com",
    "googleusercontent.com",
    "lh3.googleusercontent.com",
    "cdn.discordapp.com",
)

VN_MIXED_STATIC_SUFFIXES = (
    "cdn.venice.ai",
    "venice.ai",
    "www.venice.ai",
    "fonts.gstatic.com",
    "www.gstatic.com",
    "gstatic.com",
    "fonts.googleapis.com",
)

VN_IMAGE_SUFFIXES = VN_PURE_IMAGE_SUFFIXES + VN_MIXED_STATIC_SUFFIXES

VN_VIDEO_MEDIA_SUFFIXES = (
    "media.venice.ai",
    "cdn.venice.ai",
    "venice.ai",
    "assets.basehub.com",
)

AUTH_HOSTS = {
    "clerk.venice.ai",
    "accounts.venice.ai",
    "api.clerk.com",
    "accounts.google.com",
    "accounts.youtube.com",
    "myaccount.google.com",
    "appleid.apple.com",
    "discord.com",
    "ptb.discord.com",
    "canary.discord.com",
    "login.coinbase.com",
    "www.coinbase.com",
    "verify.walletconnect.org",
    "verify.walletconnect.com",
}

router = APIRouter()

ASSET_URLS = {
    "scramjet.js": [
        f"https://cdn.jsdelivr.net/npm/@mercuryworkshop/scramjet@{SCRAMJET_VERSION}/dist/scramjet.js",
        f"https://unpkg.com/@mercuryworkshop/scramjet@{SCRAMJET_VERSION}/dist/scramjet.js",
    ],
    "scramjet.wasm": [
        f"https://cdn.jsdelivr.net/npm/@mercuryworkshop/scramjet@{SCRAMJET_VERSION}/dist/scramjet.wasm",
        f"https://unpkg.com/@mercuryworkshop/scramjet@{SCRAMJET_VERSION}/dist/scramjet.wasm",
    ],
    "scramjet-utils.js": [
        f"https://cdn.jsdelivr.net/npm/@mercuryworkshop/scramjet-utils@{UTILS_VERSION}/dist/scramjet-utils.js",
        f"https://unpkg.com/@mercuryworkshop/scramjet-utils@{UTILS_VERSION}/dist/scramjet-utils.js",
    ],
    "controller.api.js": [
        f"https://cdn.jsdelivr.net/npm/@mercuryworkshop/scramjet-controller@{CONTROLLER_VERSION}/dist/controller.api.js",
        f"https://unpkg.com/@mercuryworkshop/scramjet-controller@{CONTROLLER_VERSION}/dist/controller.api.js",
    ],
    "controller.inject.js": [
        f"https://cdn.jsdelivr.net/npm/@mercuryworkshop/scramjet-controller@{CONTROLLER_VERSION}/dist/controller.inject.js",
        f"https://unpkg.com/@mercuryworkshop/scramjet-controller@{CONTROLLER_VERSION}/dist/controller.inject.js",
    ],
    "controller.sw.js": [
        f"https://cdn.jsdelivr.net/npm/@mercuryworkshop/scramjet-controller@{CONTROLLER_VERSION}/dist/controller.sw.js",
        f"https://unpkg.com/@mercuryworkshop/scramjet-controller@{CONTROLLER_VERSION}/dist/controller.sw.js",
    ],
    "epoxy-client.js": [
        f"https://cdn.jsdelivr.net/npm/@mercuryworkshop/epoxy-transport@{EPOXY_VERSION}/dist/index.js",
        f"https://unpkg.com/@mercuryworkshop/epoxy-transport@{EPOXY_VERSION}/dist/index.js",
    ],
}

TRANSPORT_ASSET_URLS = {
    "libcurl": f"https://cdn.jsdelivr.net/npm/@mercuryworkshop/libcurl-transport@{LIBCURL_VERSION}/dist/",
    "epoxy": f"https://cdn.jsdelivr.net/npm/@mercuryworkshop/epoxy-transport@{EPOXY_VERSION}/dist/",
}

_ASSET_CACHE: dict[str, tuple[bytes, str]] = {}
_ASSET_LOCKS = {name: asyncio.Lock() for name in ASSET_URLS}
_TRANSPORT_CACHE: dict[str, tuple[bytes, str]] = {}
_TRANSPORT_LOCKS: dict[str, asyncio.Lock] = {}


def _transport_media(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".mjs") or lower.endswith(".js"):
        return "application/javascript"
    if lower.endswith(".wasm"):
        return "application/wasm"
    if lower.endswith(".map"):
        return "application/json"
    return "application/octet-stream"


async def _fetch_scramjet_asset(asset_name: str) -> Response:
    if asset_name not in ASSET_URLS:
        return Response(status_code=404)
    if asset_name in _ASSET_CACHE:
        body, media = _ASSET_CACHE[asset_name]
        return Response(
            body,
            media_type=media,
            headers={"Cache-Control": "public, max-age=86400, immutable"},
        )
    async with _ASSET_LOCKS[asset_name]:
        if asset_name in _ASSET_CACHE:
            body, media = _ASSET_CACHE[asset_name]
            return Response(
                body,
                media_type=media,
                headers={"Cache-Control": "public, max-age=86400, immutable"},
            )
        media = (
            "application/wasm"
            if asset_name.endswith(".wasm")
            else "application/javascript"
        )
        client = await _get_media_http_client()
        for source in ASSET_URLS[asset_name]:
            try:
                response = await client.get(
                    source, headers={"User-Agent": "Mozilla/5.0"}
                )
                response.raise_for_status()
                body = response.content
                if not body:
                    continue
                if asset_name.endswith(".js") and b"<!doctype html" in body[:1024].lower():
                    continue
                _ASSET_CACHE[asset_name] = (body, media)
                return Response(
                    body,
                    media_type=media,
                    headers={"Cache-Control": "public, max-age=86400, immutable"},
                )
            except Exception:
                continue
        return Response(status_code=502, content=f"asset unavailable: {asset_name}")


@router.get("/scramjet/{asset_name}", include_in_schema=False)
async def scramjet_asset(asset_name: str):
    return await _fetch_scramjet_asset(asset_name)


@router.get("/scramjet/{transport}/{asset_path:path}", include_in_schema=False)
async def scramjet_transport_asset(transport: str, asset_path: str):
    base = TRANSPORT_ASSET_URLS.get(transport)
    if (
        not base
        or not asset_path
        or asset_path.startswith(".")
        or ".." in asset_path.split("/")
    ):
        return Response(status_code=404)
    cache_key = f"{transport}/{asset_path}"
    if cache_key in _TRANSPORT_CACHE:
        body, media = _TRANSPORT_CACHE[cache_key]
        return Response(
            body,
            media_type=media,
            headers={"Cache-Control": "public, max-age=86400, immutable"},
        )
    lock = _TRANSPORT_LOCKS.setdefault(cache_key, asyncio.Lock())
    async with lock:
        if cache_key in _TRANSPORT_CACHE:
            body, media = _TRANSPORT_CACHE[cache_key]
            return Response(
                body,
                media_type=media,
                headers={"Cache-Control": "public, max-age=86400, immutable"},
            )
        try:
            client = await _get_media_http_client()
            upstream = await client.get(
                base + quote(asset_path, safe="/._-"),
                headers={"User-Agent": "Mozilla/5.0"},
            )
            upstream.raise_for_status()
            body = upstream.content
            if not body:
                raise RuntimeError("empty transport asset")
            media = _transport_media(asset_path)
            _TRANSPORT_CACHE[cache_key] = (body, media)
            return Response(
                body,
                media_type=media,
                headers={"Cache-Control": "public, max-age=86400, immutable"},
            )
        except Exception:
            return Response(
                status_code=502, content=f"transport asset unavailable: {cache_key}"
            )


def _patch_controller_api(source: bytes) -> bytes:
    text = source.decode("utf-8")
    if "__vn_buffered_body" in text:
        return source

    old_idb = (
        'function g(){return p||(p=new Promise((e,t)=>{let r=indexedDB.open("__scramjet_controller",1);'
        "r.onupgradeneeded=()=>{let e=r.result;e.objectStoreNames.contains(h)||e.createObjectStore(h)},"
        'r.onsuccess=()=>e(r.result),r.onerror=()=>t(r.error??Error("Failed to open cookie database"))}))}'
        'async function w(){try{let e=(await g()).transaction(h,"readonly"),t=e.objectStore(h),r=await y(t.get(f));'
        'return await m(e),u(r)}catch(e){return console.error("Failed to read persisted controller cookies:",e),null}}'
        'async function k(e,t){try{let r=(await g()).transaction(h,"readwrite"),o=r.objectStore(h),'
        "s=u(await y(o.get(f))),i=Math.max(Date.now(),t+1,(s?.updatedAt??0)+1);"
        'return o.put({updatedAt:i,cookies:e},f),await m(r),i}catch(e){return console.error("Failed to persist controller cookies:",e),t}}'
    )
    new_idb = (
        'try{indexedDB.deleteDatabase("__scramjet_controller")}catch(_){}'
        'const _vnVaultKey="__vn_cookie_vault";'
        "function g(){return Promise.resolve(null)}"
        "function _readVaultRaw(){let a=null,b=null;try{let s=localStorage.getItem(_vnVaultKey);if(s)a=u(JSON.parse(s))}catch(_){}try{let s=sessionStorage.getItem(_vnVaultKey);if(s)b=u(JSON.parse(s))}catch(_){}if(a&&b){try{let ca=JSON.parse(a.cookies||'{}'),cb=JSON.parse(b.cookies||'{}'),m=a.updatedAt>=b.updatedAt?{...cb,...ca}:{...ca,...cb};return{updatedAt:Math.max(a.updatedAt||0,b.updatedAt||0),cookies:JSON.stringify(m)}}catch(_){return a.updatedAt>=b.updatedAt?a:b}}return a||b||null}"
        "async function w(){return _readVaultRaw()}"
        "async function k(e,t){try{let s=_readVaultRaw(),i=Math.max(Date.now(),t+1,(s?.updatedAt??0)+1),merged=e;try{let prev=JSON.parse(s?.cookies||'{}'),curr=JSON.parse(e||'{}');if(Object.keys(curr).length===0&&Object.keys(prev).length>0){merged=s.cookies}else{merged=JSON.stringify({...prev,...curr})}}catch(_){}let payload=JSON.stringify({updatedAt:i,cookies:merged});try{localStorage.setItem(_vnVaultKey,payload)}catch(_){}try{sessionStorage.setItem(_vnVaultKey,payload)}catch(_){}return i}catch(e){return t}}"
    )
    text = text.replace(old_idb, new_idb, 1)
    text = text.replace(
        'new BroadcastChannel("__scramjet_controller_channel")',
        "({postMessage(){},addEventListener(){},close(){}})",
        1,
    )
    text = text.replace(
        "let t=e.data.$controller$setCookie;t.options?.clear&&this.cookieJar.clear(),this.applyCookieSyncEntries(t.cookies),",
        'let t=e.data.$controller$setCookie;if(t.cid&&t.cid!==this.id){"string"==typeof t.id&&(navigator.serviceWorker.controller||this.serviceWorkerController)?.postMessage({$sw$setCookieDone:{id:t.id}});return}t.options?.clear&&this.cookieJar.clear(),this.applyCookieSyncEntries(t.cookies),this.persistCookies().catch(()=>{}),',
        1,
    )
    text = text.replace(
        "async sendSetCookie(t,r){await e.persistCookies(),await e.propagateCookieSync(t.map(({url:e,cookie:t})=>({url:e.href,cookie:t})),r)}",
        "async sendSetCookie(t,r){let n=t.map(({url:e,cookie:t})=>({url:e.href,cookie:t}));e.applyCookieSyncEntries(n),await e.persistCookies(),await e.propagateCookieSync(n,r)}",
        1,
    )

    text = text.replace("guardServiceWorkerRevive=!0;", "guardServiceWorkerRevive=!1;")
    text = text.replace(
        "setTimeout(()=>{this.guardServiceWorkerRevive=!1},5e3)",
        "this.guardServiceWorkerRevive=!1",
    )
    text = text.replace(
        "this.serviceWorkerController.postMessage",
        "(navigator.serviceWorker.controller||this.serviceWorkerController).postMessage",
    )
    text = text.replace(
        "sendSetCookie:async({cookies:e,options:t})=>{await this.loadSavedCookies(!0),",
        "sendSetCookie:async({cookies:e,options:t})=>{",
        1,
    )
    text = text.replace(
        "await this.loadSavedCookies(!0);",
        "await Promise.race([this.loadSavedCookies(!0),new Promise(r=>setTimeout(r,1200))]).catch(()=>{});",
    )

    old_remote = (
        "let s=await this.transport.request(new URL(e),t,r,o,void 0);return[s,[s.body]]"
    )
    new_remote = (
        "let s=await this.transport.request(new URL(e),t,r,o,void 0);"
        "if(s.body instanceof ReadableStream){"
        "let _isSse=Array.isArray(s.headers)&&s.headers.some(([hk,hv])=>String(hk||'').toLowerCase()==='content-type'&&/(?:text\\/event-stream|application\\/x-ndjson)/i.test(String(hv||'')));"
        "if(_isSse){"
        "let _mc=new MessageChannel(),_rd=s.body.getReader();"
        "(async()=>{try{while(!0){let{done,value}=await _rd.read();if(done){_vnPortPM.call(_mc.port1,{d:1});try{_mc.port1.close()}catch(_){}break}if(value&&value.byteLength){let _ab=value.buffer.slice(value.byteOffset,value.byteOffset+value.byteLength);_vnPortPM.call(_mc.port1,{c:_ab},[_ab])}}}catch(_err){try{_vnPortPM.call(_mc.port1,{e:String(_err&&_err.message||_err||'stream error')});_mc.port1.close()}catch(_){}}})();"
        "return[{body:null,status:s.status,statusText:s.statusText,headers:s.headers,streamPort:_mc.port2},[_mc.port2]];"
        "}"
        "s.body=await new Response(s.body).arrayBuffer();"
        "}"
        "return[s,s.body instanceof ArrayBuffer?[s.body]:[]]"
    )
    text = text.replace(old_remote, new_remote)

    text = text.replace(
        'e=>{s({result:"failure",error:e})}',
        'e=>{s({result:"failure",error:e instanceof Error?e.message:String(e??"ws error")})}',
    )

    text = (
        'const _vnPortPM=MessagePort.prototype.postMessage,'
        '_vnPortOMSet=Object.getOwnPropertyDescriptor(MessagePort.prototype,"onmessage")?.set,'
        '_vnPortOMESet=Object.getOwnPropertyDescriptor(MessagePort.prototype,"onmessageerror")?.set,'
        '_vnSetOM=(p,f)=>{_vnPortOMSet?_vnPortOMSet.call(p,f):(p.onmessage=f)},'
        '_vnSetOME=(p,f)=>{_vnPortOMESet?_vnPortOMESet.call(p,f):(p.onmessageerror=f)};'
        + text
    )
    text = text.replace(
        'o.postMessage({type:"data",data:e},e instanceof ArrayBuffer?[e]:[])',
        '_vnPortPM.call(o,{type:"data",data:e},e instanceof ArrayBuffer?[e]:[])',
        1,
    )
    text = text.replace(
        'o.postMessage({type:"close",code:e,reason:t})',
        '_vnPortPM.call(o,{type:"close",code:e,reason:t})',
        1,
    )
    text = text.replace(
        'return o.onmessageerror=e=>{console.error("Transport port messageerror (this should never happen!)",e)},'
        'o.onmessage=({data:e})=>{"data"===e.type?n(e.data):"close"===e.type&&a(e.code,e.reason)},[await i,[]]',
        'return _vnSetOME(o,e=>{console.error("Transport port messageerror (this should never happen!)",e)}),'
        '_vnSetOM(o,({data:e})=>{"data"===e.type?n(e.data):"close"===e.type&&a(e.code,e.reason)}),[await i,[]]',
        1,
    )
    text = text.replace(
        '"transport",(e,r)=>t.postMessage(e,r));'
        't.onmessageerror=e=>{console.error("Transport port messageerror (this should never happen!)",e)},'
        't.onmessage=e=>{r.recieve(e.data)}',
        '"transport",(e,r)=>_vnPortPM.call(t,e,r));'
        '_vnSetOME(t,e=>{console.error("Transport port messageerror (this should never happen!)",e)}),'
        '_vnSetOM(t,e=>{r.recieve(e.data)})',
        1,
    )

    old_worker_client = (
        "\t\t\t\t\t\tconst client = new ScramjetClient(globalThis, {\n"
        "\t\t\t\t\t\t\tcontext,\n"
        "\t\t\t\t\t\t\ttransport: null,\n"
        "\t\t\t\t\t\t});"
    )
    new_worker_client = (
        '\t\t\t\t\t\tconst _NWS = globalThis.WebSocket, _NF = globalThis.fetch;\n'
        '\t\t\t\t\t\tconst _wTr = {\n'
        '\t\t\t\t\t\t\tready: true,\n'
        '\t\t\t\t\t\t\tasync init() {},\n'
        '\t\t\t\t\t\t\tasync request(remote, method, body, headers, signal) {\n'
        '\t\t\t\t\t\t\t\tconst m = String(method || "GET").toUpperCase();\n'
        '\t\t\t\t\t\t\t\tconst u = remote instanceof URL ? remote.href : String(remote || "");\n'
        '\t\t\t\t\t\t\t\tconst hl = Array.isArray(headers) ? headers.map(([k,v]) => [String(k), String(v)]) : (headers && typeof headers === "object" ? Object.entries(headers).map(([k,v]) => [String(k), String(v)]) : []);\n'
        '\t\t\t\t\t\t\t\tlet bb = new Uint8Array(0);\n'
        '\t\t\t\t\t\t\t\tif (body instanceof Uint8Array) bb = body;\n'
        '\t\t\t\t\t\t\t\telse if (body instanceof ArrayBuffer) bb = new Uint8Array(body);\n'
        '\t\t\t\t\t\t\t\telse if (ArrayBuffer.isView(body)) bb = new Uint8Array(body.buffer, body.byteOffset, body.byteLength);\n'
        '\t\t\t\t\t\t\t\telse if (typeof body === "string") bb = new TextEncoder().encode(body);\n'
        '\t\t\t\t\t\t\t\telse if (body instanceof Blob) bb = new Uint8Array(await body.arrayBuffer());\n'
        '\t\t\t\t\t\t\t\telse if (body instanceof ReadableStream) bb = new Uint8Array(await new Response(body).arrayBuffer());\n'
        '\t\t\t\t\t\t\t\tconst mb = new TextEncoder().encode(JSON.stringify({ url: u, method: m, headers: hl }));\n'
        '\t\t\t\t\t\t\t\tconst fb = new Uint8Array(4 + mb.byteLength + bb.byteLength);\n'
        '\t\t\t\t\t\t\t\tnew DataView(fb.buffer).setUint32(0, mb.byteLength, false);\n'
        '\t\t\t\t\t\t\t\tfb.set(mb, 4); fb.set(bb, 4 + mb.byteLength);\n'
        '\t\t\t\t\t\t\t\tconst r = await _NF(location.origin + "/venice/runtime/http-relay", { method: "POST", credentials: "omit", cache: "no-store", headers: { "content-type": "application/octet-stream" }, body: fb, signal });\n'
        '\t\t\t\t\t\t\t\tif (!r.ok) throw new Error("Worker HTTP relay " + r.status);\n'
        '\t\t\t\t\t\t\t\tconst rb = await r.arrayBuffer();\n'
        '\t\t\t\t\t\t\t\tconst ml = new DataView(rb).getUint32(0, false);\n'
        '\t\t\t\t\t\t\t\tconst meta = JSON.parse(new TextDecoder().decode(new Uint8Array(rb, 4, ml)));\n'
        '\t\t\t\t\t\t\t\tconst pb = new Uint8Array(rb, 4 + ml);\n'
        '\t\t\t\t\t\t\t\tconst out = (m === "HEAD" || meta.status === 204 || meta.status === 304) ? new ArrayBuffer(0) : pb.buffer.slice(pb.byteOffset, pb.byteOffset + pb.byteLength);\n'
        '\t\t\t\t\t\t\t\treturn { body: out, headers: Array.isArray(meta.headers) ? meta.headers : [], status: Number(meta.status || 200), statusText: String(meta.statusText || "OK") };\n'
        '\t\t\t\t\t\t\t},\n'
        '\t\t\t\t\t\t\tconnect(url, protocols, requestHeaders, onopen, onmessage, onclose, onerror) {\n'
        '\t\t\t\t\t\t\t\tconst u = url instanceof URL ? url.href : String(url || "");\n'
        '\t\t\t\t\t\t\t\tconst pl = Array.isArray(protocols) ? protocols.map(String) : (protocols ? [String(protocols)] : []);\n'
        '\t\t\t\t\t\t\t\tconst hl = (Array.isArray(requestHeaders) ? requestHeaders : []).filter(([k,v]) => k && !(String(k).toLowerCase() === "cookie" && !String(v || "").trim())).map(([k,v]) => [String(k), String(v)]);\n'
        '\t\t\t\t\t\t\t\tconst wsProto = location.protocol === "https:" ? "wss://" : "ws://";\n'
        '\t\t\t\t\t\t\t\tconst sock = new _NWS(wsProto + location.host + "/venice/runtime/ws-relay");\n'
        '\t\t\t\t\t\t\t\tsock.binaryType = "arraybuffer";\n'
        '\t\t\t\t\t\t\t\tlet opened = false, closed = false; const q = [];\n'
        '\t\t\t\t\t\t\t\tconst sendFn = (d) => { if (closed || !opened || sock.readyState !== 1) { q.push(d); return; } if (typeof d === "string") sock.send(JSON.stringify({ __vn_ws_ctrl: "text", data: d })); else sock.send(d); };\n'
        '\t\t\t\t\t\t\t\tconst closeFn = (c, r) => { closed = true; try { if (sock.readyState === 1) sock.send(JSON.stringify({ __vn_ws_ctrl: "close", code: c ?? 1000, reason: String(r ?? "") })); } catch (_) {} try { sock.close(); } catch (_) {} };\n'
        '\t\t\t\t\t\t\t\tsock.onopen = () => { sock.send(JSON.stringify({ url: u, protocols: pl, headers: hl })); };\n'
        '\t\t\t\t\t\t\t\tsock.onmessage = (ev) => {\n'
        '\t\t\t\t\t\t\t\t\tif (typeof ev.data === "string") {\n'
        '\t\t\t\t\t\t\t\t\t\ttry {\n'
        '\t\t\t\t\t\t\t\t\t\t\tconst p = JSON.parse(ev.data);\n'
        '\t\t\t\t\t\t\t\t\t\t\tif (p.type === "open") { opened = true; try { onopen?.(p.protocol || "", p.extensions || ""); } catch (_) {} while (q.length && !closed) sendFn(q.shift()); return; }\n'
        '\t\t\t\t\t\t\t\t\t\t\tif (p.type === "text") { try { onmessage?.(p.data); } catch (_) {} return; }\n'
        '\t\t\t\t\t\t\t\t\t\t\tif (p.type === "close") { closed = true; try { onclose?.(p.code ?? 1000, p.reason ?? ""); } catch (_) {} try { sock.close(); } catch (_) {} return; }\n'
        '\t\t\t\t\t\t\t\t\t\t\tif (p.type === "error") { try { onerror?.(String(p.error || "ws relay error")); } catch (_) {} return; }\n'
        '\t\t\t\t\t\t\t\t\t\t} catch (_) {} return;\n'
        '\t\t\t\t\t\t\t\t\t}\n'
        '\t\t\t\t\t\t\t\t\ttry { onmessage?.(ev.data); } catch (_) {}\n'
        '\t\t\t\t\t\t\t\t};\n'
        '\t\t\t\t\t\t\t\tsock.onerror = () => { if (!opened) { try { onerror?.("ws relay error"); } catch (_) {} } };\n'
        '\t\t\t\t\t\t\t\tsock.onclose = (ev) => { if (!closed) { closed = true; try { onclose?.(ev.code || 1006, ev.reason || ""); } catch (_) {} } };\n'
        '\t\t\t\t\t\t\t\treturn [sendFn, closeFn];\n'
        '\t\t\t\t\t\t\t}\n'
        '\t\t\t\t\t\t};\n'
        '\t\t\t\t\t\tconst client = new ScramjetClient(globalThis, {\n'
        '\t\t\t\t\t\t\tcontext,\n'
        '\t\t\t\t\t\t\ttransport: _wTr,\n'
        '\t\t\t\t\t\t});'
    )
    text = text.replace(old_worker_client, new_worker_client, 1)

    transfer_re = re.compile(
        r"(?P<var>[A-Za-z_$][\w$]*)\.body\s*instanceof\s*ReadableStream\s*"
        r"\|\|\s*(?P=var)\.body\s*instanceof\s*ArrayBuffer\s*"
        r"\?\s*\[\s*(?P=var)\.body\s*\]\s*:\s*\[\s*\]"
    )
    m = transfer_re.search(text)
    if not m:
        return text.encode("utf-8")
    var_name = m.group("var")
    returns = list(re.finditer(r"return\s*\[", text[: m.start()]))
    if not returns:
        return text.encode("utf-8")
    return_pos = returns[-1].start()
    body_match = re.search(
        rf"body\s*:\s*{re.escape(var_name)}\.body", text[return_pos : m.start()]
    )
    if not body_match:
        return text.encode("utf-8")
    body_start = return_pos + body_match.start()
    body_end = return_pos + body_match.end()
    body_name = "__vn_buffered_body"

    inject = (
        f"const _vnIsStream={var_name}.body instanceof ReadableStream&&/(?:text\\/event-stream|application\\/x-ndjson)/i.test(String({var_name}.headers.get('content-type')||''));\n"
        f"if(_vnIsStream){{let _mc=new MessageChannel(),_rd={var_name}.body.getReader();(async()=>{{try{{while(!0){{let{{done,value}}=await _rd.read();if(done){{_vnPortPM.call(_mc.port1,{{d:1}});try{{_mc.port1.close()}}catch(_){{}}break}}if(value&&value.byteLength){{let _ab=value.buffer.slice(value.byteOffset,value.byteOffset+value.byteLength);_vnPortPM.call(_mc.port1,{{c:_ab}},[_ab])}}}}}}catch(_err){{try{{_vnPortPM.call(_mc.port1,{{e:String(_err&&_err.message||_err||'stream error')}});_mc.port1.close()}}catch(_){{}}}}}})();return[{{body:null,status:{var_name}.status,statusText:{var_name}.statusText,headers:{var_name}.headers.toRawHeaders(),streamPort:_mc.port2}},[_mc.port2]];}}\n"
        f"const {body_name} = {var_name}.body instanceof ReadableStream ? "
        f"await new Response({var_name}.body).arrayBuffer() : {var_name}.body;\n"
    )
    s2 = text[:return_pos] + inject + text[return_pos:]
    shift = len(inject)
    s2 = s2[: body_start + shift] + "body: " + body_name + s2[body_end + shift :]
    tm = re.compile(
        rf"{re.escape(var_name)}\.body\s*instanceof\s*ReadableStream\s*"
        rf"\|\|\s*{re.escape(var_name)}\.body\s*instanceof\s*ArrayBuffer\s*"
        rf"\?\s*\[\s*{re.escape(var_name)}\.body\s*\]\s*:\s*\[\s*\]"
    ).search(s2, body_start + shift)
    if not tm:
        return text.encode("utf-8")
    replacement = f"{body_name} instanceof ArrayBuffer ? [{body_name}] : []"
    s2 = s2[: tm.start()] + replacement + s2[tm.end() :]
    return s2.encode("utf-8")


def _patch_controller_sw(source: bytes) -> bytes:
    text = source.decode("utf-8")
    if "_vnBodyVal" in text:
        return source

    text = text.replace(
        "a.postMessage({$controller$setCookie:{cookies:e,options:r,id:o}})",
        "a.postMessage({$controller$setCookie:{cookies:e,options:r,id:o,cid:this.id,pfx:this.prefix}})",
        1,
    )

    old_init_rt = (
        'if(e.data.$sw$initRemoteTransport&&"object"==typeof e.data.$sw$initRemoteTransport)'
        "{let{port:t,prefix:r}=e.data.$sw$initRemoteTransport,"
        "o=i.find(e=>new URL(r).pathname.startsWith(e.prefix));"
        'if(!o)return void console.error("No relevant controller found for transport init");'
        'o.rpc.call("initRemoteTransport",t,[t])}'
    )
    new_init_rt = (
        'if(e.data.$sw$initRemoteTransport&&"object"==typeof e.data.$sw$initRemoteTransport)'
        "{let{port:t,prefix:r}=e.data.$sw$initRemoteTransport;"
        "_waitCtrl(new URL(r).pathname).then(o=>{"
        'if(!o)return void console.error("No relevant controller found for transport init");'
        'o.rpc.call("initRemoteTransport",t,[t])});return}'
    )
    text = text.replace(old_init_rt, new_init_rt, 1)

    old_route = (
        "let i=[];"
        "function n(e){let t=new URL(e.request.url);return void 0!==i.find(e=>t.pathname.startsWith(e.prefix))}"
        "async function a(e){try{let t=new URL(e.request.url),r=i.find(e=>t.pathname.startsWith(e.prefix)),"
    )
    new_route = (
        "let i=[];"
        "async function _waitCtrl(p){"
        "let c=i.find(e=>p.startsWith(e.prefix));if(c)return c;"
        "try{for(let e of await self.clients.matchAll())e.postMessage({$controller$swrevive:{}})}catch(_){}"
        "for(let k=0;k<80;k++){await new Promise(r=>setTimeout(r,50));"
        "c=i.find(e=>p.startsWith(e.prefix));if(c)return c;"
        "if(k===20||k===40){try{for(let e of await self.clients.matchAll())e.postMessage({$controller$swrevive:{}})}catch(_){}}}"
        "return i[0]}"
        "function n(e){let t=new URL(e.request.url);return t.pathname.includes('/~/sj/')||void 0!==i.find(e=>t.pathname.startsWith(e.prefix))}"
        "async function a(e){try{let t=new URL(e.request.url),r=await _waitCtrl(t.pathname);if(!r)throw Error('Controller unavailable');"
        "let "
    )
    text = text.replace(old_route, new_route, 1)

    old_call = "s=[...e.request.headers],n=await r.rpc.call("
    new_call = (
        "s=[...e.request.headers],"
        '_vnBody=(e.request.method!=="GET"&&e.request.method!=="HEAD")'
        "?await e.request.arrayBuffer().catch(()=>null):null,"
        "_vnBodyVal=(_vnBody&&_vnBody.byteLength>0)?_vnBody:null,"
        "n=await r.rpc.call("
    )
    if old_call in text:
        text = text.replace(old_call, new_call, 1)
        text = text.replace("body:e.request.body,", "body:_vnBodyVal,", 1)
        text = text.replace(
            "e.request.body instanceof ReadableStream||e.request.body instanceof ArrayBuffer?[e.request.body]:void 0",
            "_vnBodyVal instanceof ArrayBuffer?[_vnBodyVal]:void 0",
            1,
        )
        text = text.replace(
            "return new Response(n.body,{status:n.status,statusText:n.statusText,headers:n.headers})",
            (
                "if(n&&n.streamPort){let _sp=n.streamPort;n.body=new ReadableStream({start(ctrl){"
                "_sp.onmessage=ev=>{let m=ev.data;if(!m)return;if(m.c)ctrl.enqueue(new Uint8Array(m.c));"
                "else if(m.d){try{ctrl.close()}catch(_){}try{_sp.close()}catch(_){}}"
                "else if(m.e){try{ctrl.error(Error(m.e))}catch(_){}try{_sp.close()}catch(_){}}};_sp.start?.()},"
                "cancel(){try{_sp.close()}catch(_){}}});}"
                "return new Response(n.body,{status:n.status,statusText:n.statusText,headers:n.headers})"
            ),
            1,
        )

    old_timer = (
        'setTimeout(async()=>{for(let e of(console.log("service worker activated, notifying clients to revive"),'
        "await clients.matchAll()))e.postMessage({$controller$swrevive:{}})},100)"
    )
    new_timer = (
        "setTimeout(async()=>{if(i.length===0){for(let e of await clients.matchAll())"
        "e.postMessage({$controller$swrevive:{}})}},100)"
    )
    text = text.replace(old_timer, new_timer, 1)
    return text.encode("utf-8")


def _patch_controller_inject(source: bytes) -> bytes:
    text = source.decode("utf-8")
    if "__vn_controller" in text:
        return source
    text = text.replace(
        "let c=navigator.serviceWorker.controller;",
        (
            "let c=navigator.serviceWorker?.controller;"
            "const _getShellCtrl=()=>{try{if(window.top?.__vn_controller)return window.top.__vn_controller}catch(_){}"
            "try{if(window.opener?.top?.__vn_controller)return window.opener.top.__vn_controller}catch(_){}"
            "try{if(window.opener?.__vn_controller)return window.opener.__vn_controller}catch(_){}"
            "return null};"
        ),
        1,
    )
    text = text.replace(
        "if(i.pX in globalThis)return void globalThis[i.pX].syncDocumentInit({initHeaders:e.initHeaders,history:e.history,cookies:e.cookies});",
        "if(i.pX in globalThis)return void globalThis[i.pX].syncDocumentInit({initHeaders:e.initHeaders,history:e.history,cookies:(()=>{try{return _getShellCtrl()?.cookieJar?void 0:e.cookies}catch(_){return e.cookies}})()});",
        1,
    )
    text = text.replace(
        "this.cookieJar=new i.cP,this.cookieJar.load(this.init.cookies),",
        'this.cookieJar=(()=>{try{return _getShellCtrl()?.cookieJar}catch(_){return null}})()||(new i.cP),(()=>{try{if(this.cookieJar!==_getShellCtrl()?.cookieJar){this.cookieJar.load(this.init.cookies)}else if("string"==typeof this.init.cookies&&this.init.cookies.length>2&&(!this.cookieJar.cookies||0===Object.keys(this.cookieJar.cookies).length)){this.cookieJar.load(this.init.cookies)}}catch(_){this.cookieJar.load(this.init.cookies)}})(),',
        1,
    )
    text = text.replace(
        "let t=e.data.$controller$setCookie;if(t.options?.clear&&this.cookieJar.clear(),",
        'let t=e.data.$controller$setCookie;if(t.pfx&&!this.init.prefix?.pathname?.startsWith(t.pfx)){if("string"==typeof t.id){let e=navigator.serviceWorker?.controller??c;e?.postMessage({$sw$setCookieDone:{id:t.id}})}return}if(t.options?.clear&&this.cookieJar.clear(),',
        1,
    )
    text = text.replace(
        "sendSetCookie:async(e,t)=>{await this.transport.sendSetCookie(e,t)}",
        "sendSetCookie:async(e,t)=>{try{await _getShellCtrl()?.persistCookies?.()}catch(_){}await this.transport.sendSetCookie(e,t)}",
        1,
    )
    old_req = 'async request(e,t,o,r,i){return await this.rpc.call("request",{remote:e.href,method:t,body:o,headers:r})}'
    new_req = (
        "async request(e,t,o,r,i){"
        "if(o instanceof ReadableStream||o instanceof Blob){o=await new Response(o).arrayBuffer()}"
        'else if("undefined"!=typeof URLSearchParams&&o instanceof URLSearchParams){o=o.toString()}'
        'let _res=await this.rpc.call("request",{remote:e.href,method:t,body:o,headers:r});'
        "if(_res&&_res.streamPort){"
        "let _sp=_res.streamPort;"
        "_res.body=new ReadableStream({"
        "start(ctrl){_vnSetOM(_sp,ev=>{let m=ev.data;if(!m)return;"
        "if(m.c)ctrl.enqueue(new Uint8Array(m.c));"
        "else if(m.d){try{ctrl.close()}catch(_){}try{_sp.close()}catch(_){}}"
        "else if(m.e){try{ctrl.error(Error(m.e))}catch(_){}try{_sp.close()}catch(_){}}"
        "});_sp.start?.()},"
        "cancel(){try{_sp.close()}catch(_){}}"
        "});"
        "delete _res.streamPort;"
        "}"
        "return _res}"
    )
    text = text.replace(old_req, new_req, 1)
    text = text.replace(
        "let s=MessagePort.prototype.postMessage,n=(e,t,o)=>{s.call(e,t,o)};",
        (
            "let s=MessagePort.prototype.postMessage,n=(e,t,o)=>{s.call(e,t,o)},"
            '_vnOMSet=Object.getOwnPropertyDescriptor(MessagePort.prototype,"onmessage")?.set,'
            '_vnOMESet=Object.getOwnPropertyDescriptor(MessagePort.prototype,"onmessageerror")?.set,'
            "_vnSetOM=(p,f)=>{_vnOMSet?_vnOMSet.call(p,f):(p.onmessage=f)},"
            "_vnSetOME=(p,f)=>{_vnOMESet?_vnOMESet.call(p,f):(p.onmessageerror=f)};"
        ),
        1,
    )
    text = text.replace(
        't.onmessageerror=e=>{console.error("onmessageerror (this should never happen!)",e)},'
        "t.onmessage=e=>{this.rpc.recieve(e.data)},t.start()",
        '_vnSetOME(t,e=>{console.error("onmessageerror (this should never happen!)",e)}),'
        "_vnSetOM(t,e=>{this.rpc.recieve(e.data)}),t.start()",
        1,
    )
    old_ws_connect = (
        'connect(e,t,o,r,i,s,a){let c=new MessageChannel,l=c.port1;'
        'return console.warn("connecting"),this.rpc.call("connect",{url:e.href,protocols:t,requestHeaders:o,port:c.port2},[c.port2])'
        '.then(e=>{console.log(e),"success"===e.result?r(e.protocol,e.extensions):a(e.error)}),'
        'l.onmessage=e=>{let t=e.data;"data"===t.type?i(t.data):"close"===t.type&&s(t.code,t.reason)},'
        'l.onmessageerror=e=>{console.error("onmessageerror (this should never happen!)",e),a("Message error in transport port")},'
        '[e=>{n(l,{type:"data",data:e},e instanceof ArrayBuffer?[e]:[])},e=>{n(l,{type:"close",code:e})}]}'
    )
    new_ws_connect = (
        'connect(e,t,o,r,i,s,a){let c=new MessageChannel,l=c.port1,_opened=!1,_failed=!1,_q=[];'
        'const _drain=()=>{while(_q.length>0){let t=_q.shift();"data"===t.type?i(t.data):"close"===t.type&&s(t.code,t.reason)}};'
        'return this.rpc.call("connect",{url:e.href,protocols:t,requestHeaders:o,port:c.port2},[c.port2])'
        '.then(e=>{if("success"===e.result){_opened=!0;try{r(e.protocol,e.extensions)}finally{_drain()}}'
        'else{_failed=!0;_q.length=0;a(e.error)}})'
        '.catch(e=>{_failed=!0;_q.length=0;a(String(e&&e.message||e||"ws connect failed"))}),'
        '_vnSetOM(l,e=>{if(_failed)return;let t=e.data;if(!_opened){_q.push(t);return}"data"===t.type?i(t.data):"close"===t.type&&s(t.code,t.reason)}),'
        '_vnSetOME(l,e=>{console.error("onmessageerror (this should never happen!)",e),a("Message error in transport port")}),'
        '[e=>{n(l,{type:"data",data:e},e instanceof ArrayBuffer?[e]:[])},(e,t)=>{n(l,{type:"close",code:e,reason:t})}]}'
    )
    text = text.replace(old_ws_connect, new_ws_connect, 1)
    old_post = "c?.postMessage({$sw$initRemoteTransport:{port:o.port2,prefix:this.init.prefix.href}},[o.port2])"
    new_post = (
        "(()=>{try{const _sc=_getShellCtrl();if(_sc?.methods?.initRemoteTransport)"
        "{_sc.methods.initRemoteTransport(o.port2);return}}catch(_){}"
        "(navigator.serviceWorker?.controller||c)?.postMessage({$sw$initRemoteTransport:{port:o.port2,prefix:this.init.prefix.href}},[o.port2])})()"
    )
    text = text.replace(old_post, new_post, 1)
    return text.encode("utf-8")


def _patch_scramjet_js(source: bytes) -> bytes:
    text = source.decode("utf-8")
    if "__vn_smaps" in text:
        return source

    text = text.replace("(?i:url)", "(?:[uU][rR][lL])")

    old_code = "let r=e.box.histories.get(t.this),s=(0,n.Qf)(t.args[2]);"
    new_code = "let r=e.box.histories.get(t.this),s=null!=t.args[2]?(0,n.Qf)(t.args[2]):null;"
    if old_code in text:
        text = text.replace(old_code, new_code, 1)

    old_storage_mod = (
        'function n(e,t){let r={get(t,r){switch(r){'
        'case"getItem":return r=>t.getItem(e.url.host+"@"+r);'
        'case"setItem":return(r,i)=>t.setItem(e.url.host+"@"+r,i);'
        'case"removeItem":return r=>t.removeItem(e.url.host+"@"+r);'
        'case"clear":return()=>{for(let r in(0,i.BR)(t))r.startsWith(e.url.host)&&t.removeItem(r)};'
        'case"key":return r=>{let n=(0,i.BR)(t).filter(t=>t.startsWith(e.url.host));return t.getItem(n[r])};'
        'case"length":return(0,i.BR)(t).filter(t=>t.startsWith(e.url.host)).length;'
        'default:if(r in Object.prototype||"symbol"==typeof r)return(0,i.rF)(t,r);return t.getItem(e.url.host+"@"+r)}},'
        'set:(t,r,i)=>(t.setItem(e.url.host+"@"+r,i),!0),'
        'has:(t,r)=>null!==t.getItem(e.url.host+"@"+r),'
        'ownKeys:t=>(0,i.lK)(t).filter(t=>"string"==typeof t&&t.startsWith(e.url.host)).map(t=>"string"==typeof t?t.substring(e.url.host.length+1):t),'
        'getOwnPropertyDescriptor(t,r){if(null!==t.getItem(e.url.host+"@"+r))return{value:t.getItem(e.url.host+"@"+r),enumerable:!0,configurable:!0,writable:!0}},'
        'defineProperty:(t,r,i)=>(t.setItem(e.url.host+"@"+r,i.value),!0)},'
        "n=new Proxy(t.localStorage,r),s=new Proxy(t.sessionStorage,r);"
        "delete t.localStorage,delete t.sessionStorage,t.localStorage=n,t.sessionStorage=s}"
    )
    new_storage_mod = (
        'function n(e,t){const _pfx=()=>"vn:"+e.url.host+"@";let r={get(t,r){switch(r){'
        'case"getItem":return r=>t.getItem(_pfx()+r);'
        'case"setItem":return(r,i)=>t.setItem(_pfx()+r,i);'
        'case"removeItem":return r=>t.removeItem(_pfx()+r);'
        'case"clear":return()=>{for(let r in(0,i.BR)(t))r.startsWith(_pfx())&&t.removeItem(r)};'
        'case"key":return r=>{let n=(0,i.BR)(t).filter(t=>t.startsWith(_pfx()));return n[r]?n[r].substring(_pfx().length):null};'
        'case"length":return(0,i.BR)(t).filter(t=>t.startsWith(_pfx())).length;'
        'default:if(r in Object.prototype||"symbol"==typeof r)return(0,i.rF)(t,r);return t.getItem(_pfx()+r)}},'
        'set:(t,r,i)=>(t.setItem(_pfx()+r,i),!0),'
        'has:(t,r)=>null!==t.getItem(_pfx()+r),'
        'ownKeys:t=>(0,i.lK)(t).filter(t=>"string"==typeof t&&t.startsWith(_pfx())).map(t=>"string"==typeof t?t.substring(_pfx().length):t),'
        'getOwnPropertyDescriptor(t,r){if(null!==t.getItem(_pfx()+r))return{value:t.getItem(_pfx()+r),enumerable:!0,configurable:!0,writable:!0}},'
        'defineProperty:(t,r,i)=>(t.setItem(_pfx()+r,i.value),!0),'
        'deleteProperty:(t,r)=>(t.removeItem(_pfx()+r),!0)},'
        "n=new Proxy(t.localStorage,r),s=new Proxy(t.sessionStorage,r);"
        "delete t.localStorage,delete t.sessionStorage,"
        'Object.defineProperty(t,"localStorage",{get:()=>n,set:()=>{},configurable:!1,enumerable:!0}),'
        'Object.defineProperty(t,"sessionStorage",{get:()=>s,set:()=>{},configurable:!1,enumerable:!0})}'
    )
    if old_storage_mod in text:
        text = text.replace(old_storage_mod, new_storage_mod, 1)

    old_caches_mod = (
        'e.Proxy("CacheStorage.prototype.delete",{apply(t){t.args[0]=`${e.url.origin}@${t.args[0]}`}})'
    )
    new_caches_mod = (
        'e.Proxy("CacheStorage.prototype.delete",{apply(t){t.args[0]=`${e.url.origin}@${t.args[0]}`}}),'
        'e.Proxy("CacheStorage.prototype.keys",{apply(t){const _p=`${e.url.origin}@`;return t.return(t.call().then(ks=>Array.isArray(ks)?ks.filter(k=>k.startsWith(_p)).map(k=>k.slice(_p.length)):[]))}})'
    )
    if old_caches_mod in text:
        text = text.replace(old_caches_mod, new_caches_mod, 1)

    old_fedcm_delete = 'i.iswindow&&(Reflect.deleteProperty(Navigator.prototype,"serviceWorker"),'
    new_fedcm_delete = (
        'i.iswindow&&(Reflect.deleteProperty(Navigator.prototype,"serviceWorker"),'
        'r("IdentityCredential"),r("FederatedCredential"),'
        '(()=>{try{t.CredentialsContainer&&e.Proxy("CredentialsContainer.prototype.get",{apply(t){try{const o=t.args[0];if(o&&("identity"in o||"federated"in o))return t.return(Promise.reject(new DOMException("FedCM disabled in proxied context","NotAllowedError")))}catch(_){}}})}catch(_){}})(),'
    )
    if old_fedcm_delete in text:
        text = text.replace(old_fedcm_delete, new_fedcm_delete, 1)

    old_win_open = (
        'let r=t.call();return r?(i.p in r||e.init.hookSubcontext(r),r):t.return(r)}}),'
        'e.Trap("window.frameElement",{get(e){let t=e.get();return t?t.ownerDocument.defaultView[i.p]?t:null:t}})'
    )
    new_win_open = (
        'let r=t.call();'
        'if(!r&&t.args[0]){try{r=window.top?.__vn_openModalPopup?.(t.args[0],t.args[1],e.global)}catch(_){}}'
        'return r?(i.p in r||e.init.hookSubcontext(r),t.return(r)):t.return(r)}}),'
        'e.Trap("window.frameElement",{get(e){let t=e.get();return t?(t.__vn_modal_opener?null:(t.ownerDocument.defaultView[i.p]?t:null)):t}}),'
        'e.Trap("window.opener",{get(r){let o=r.get();if(o)return o;try{const fe=e.descriptors.get("window.frameElement",e.global);if(fe&&fe.__vn_modal_opener)return fe.__vn_modal_opener}catch(_){}return o}}),'
        'e.Proxy("window.close",{apply(r){try{const fe=e.descriptors.get("window.frameElement",e.global);if(fe&&fe.__vn_modal_close){fe.__vn_modal_close();return r.return(void 0)}}catch(_){}}})'
    )
    if old_win_open in text:
        text = text.replace(old_win_open, new_win_open, 1)

    old_parent_top_exact = (
        '(0,o.pS)(t.Object.prototype,e.config.globals.wrappropertybase+"parent",'
        '{get:function(){return e.wrapfn(this.parent,!1)},set(e){this.parent=e},configurable:!1,enumerable:!1}),'
        '(0,o.pS)(t.Object.prototype,e.config.globals.wrappropertybase+"top",'
        '{get:function(){return e.wrapfn(this.top,!1)},set(e){this.top=e},configurable:!1,enumerable:!1})'
    )
    new_parent_top_exact = (
        '(()=>{try{'
        'e.Proxy(["Object.getOwnPropertyNames","Reflect.ownKeys"],{apply(t){let r=t.call();return t.return(Array.isArray(r)?r.filter(k=>"string"!=typeof k||(!k.startsWith("$scram")&&!k.startsWith("__vn_"))):r)}});'
        'const _np=t.Navigator&&t.Navigator.prototype;if(_np&&t.navigator){'
        'if(t.navigator.webdriver){const _wd=Object.getOwnPropertyDescriptor(_np,"webdriver");if(_wd&&_wd.get){const _wg=new Proxy(_wd.get,{apply:()=>!1});e.box.unproxy.set(_wg,_wd.get);Object.defineProperty(_np,"webdriver",{..._wd,get:_wg})}}'
        'const _u=String(t.navigator.userAgent||"");if(_u.includes("HeadlessChrome/")){'
        'const _c=_u.replace(/HeadlessChrome\\//g,"Chrome/"),_av=_c.replace(/^Mozilla\\//,"");'
        'const _ud=Object.getOwnPropertyDescriptor(_np,"userAgent");if(_ud&&_ud.get){const _ug=new Proxy(_ud.get,{apply:()=>_c});e.box.unproxy.set(_ug,_ud.get);Object.defineProperty(_np,"userAgent",{..._ud,get:_ug})}'
        'const _ad=Object.getOwnPropertyDescriptor(_np,"appVersion");if(_ad&&_ad.get){const _ag=new Proxy(_ad.get,{apply:()=>_av});e.box.unproxy.set(_ag,_ad.get);Object.defineProperty(_np,"appVersion",{..._ad,get:_ag})}'
        '}}'
        '}catch(_){}})(),'
        '(0,o.pS)(t.Object.prototype,e.config.globals.wrappropertybase+"parent",'
        '{get:function(){return this===t||this===t.globalThis||this&&this.window===this?e.wrapfn(this.parent,!1):this.parent},set(e){this.parent=e},configurable:!1,enumerable:!1}),'
        '(0,o.pS)(t.Object.prototype,e.config.globals.wrappropertybase+"top",'
        '{get:function(){return this===t||this===t.globalThis||this&&this.window===this?e.wrapfn(this.top,!1):this.top},set(e){this.top=e},configurable:!1,enumerable:!1})'
    )
    if old_parent_top_exact in text:
        text = text.replace(old_parent_top_exact, new_parent_top_exact, 1)

    old_wrappm = (
        "(0,s.pS)(t,e.config.globals.wrappostmessagefn,"
        '{value:function(e){return e&&"function"==typeof e.postMessage?{postMessage:e.postMessage.bind(e)}:e},'
        "configurable:!1,writable:!1,enumerable:!1})"
    )
    new_wrappm = (
        "(0,s.pS)(t,e.config.globals.wrappostmessagefn,"
        '{value:function(r){return r&&"function"==typeof r.postMessage?{postMessage:function(...a){const u=this&&o.POLLUTANT in this?this[o.POLLUTANT]:t;try{(0,s.pS)(r,o.POLLUTANT,{value:u,writable:!0,configurable:!0,enumerable:!1})}catch(_){}try{return r.postMessage(...a)}finally{try{delete r[o.POLLUTANT]}catch(_){}}}}:r},'
        "configurable:!1,writable:!1,enumerable:!1})"
    )
    if old_wrappm in text:
        text = text.replace(old_wrappm, new_wrappm, 1)

    old_smap_push = (
        '!function(e,t,r){let i=Uint8Array.from(t),n=new DataView(i.buffer),s=new TextDecoder("utf-8"),o=[],a=n.getUint32(0,!0),A=4;'
        'for(let e=0;e<a;e++){let e=n.getUint32(A,!0);A+=4;let t=n.getUint32(A,!0);A+=4;let r=n.getUint8(A);'
        'if(A+=1,0==r)o.push({type:r,start:e,size:t});else if(1==r){let a=e+t,l=n.getUint32(A,!0);A+=4;let c=s.decode(i.subarray(A,A+l));o.push({type:r,start:e,end:a,str:c}),A+=l}}'
        "e.box.sourcemaps[r]=o}(e,t,r)"
    )
    new_smap_push = (
        "(()=>{const o=Uint8Array.from(t);"
        "try{(top.__vn_smaps||(top.__vn_smaps={}))[r]=o}catch(_){}"
        "(globalThis.__vn_smaps||(globalThis.__vn_smaps={}))[r]=e.box.sourcemaps[r]=o})()"
    )
    if old_smap_push in text:
        text = text.replace(old_smap_push, new_smap_push, 1)

    old_ftostr_tag = 'if(-1===r)throw n.error("unreachable",e,t,r),new i.$D("unreachable");let o=e.substring(t+2,r).split(" ");if(3!==o.length||"scramtag"!==o[0]||!(0,i.Aw)(+o[1]))throw n.error("invalid tag",e,t,r,o),new i.$D("invalid tag");'
    new_ftostr_tag = 'if(-1===r)return null;let o=e.substring(t+2,r).split(" ");if(3!==o.length||"scramtag"!==o[0]||!(0,i.Aw)(+o[1]))return null;'
    if old_ftostr_tag in text:
        text = text.replace(old_ftostr_tag, new_ftostr_tag, 1)

    old_ftostr = 'u=e.box.sourcemaps[a];if(!u)return n.warn("failed to get rewrites for tag",a),t.return(r);'
    new_ftostr = (
        'u=e.box.sourcemaps[a]||globalThis.__vn_smaps?.[a]||(()=>{try{return top.__vn_smaps?.[a]}catch(_){return null}})();'
        'if(!u)return t.return(r.replace(/\\/\\*scramtag [^*]*\\*\\//g,""));'
        "if(u instanceof Uint8Array||ArrayBuffer.isView(u)){"
        'let _i=new Uint8Array(u.buffer,u.byteOffset,u.byteLength),_n=new DataView(_i.buffer,_i.byteOffset,_i.byteLength),_s=new TextDecoder("utf-8"),_o=[],_a=_n.getUint32(0,!0),_A=4;'
        "for(let _e=0;_e<_a;_e++){let _st=_n.getUint32(_A,!0);_A+=4;let _sz=_n.getUint32(_A,!0);_A+=4;let _tp=_n.getUint8(_A);_A+=1;"
        "if(0==_tp)_o.push({type:_tp,start:_st,size:_sz});else if(1==_tp){let _ed=_st+_sz,_ln=_n.getUint32(_A,!0);_A+=4;let _tx=_s.decode(_i.subarray(_A,_A+_ln));_o.push({type:_tp,start:_st,end:_ed,str:_tx}),_A+=_ln}}"
        "u=e.box.sourcemaps[a]=(globalThis.__vn_smaps||(globalThis.__vn_smaps={}))[a]=_o;try{(top.__vn_smaps||(top.__vn_smaps={}))[a]=_o}catch(_){}}"
    )
    if old_ftostr in text:
        text = text.replace(old_ftostr, new_ftostr, 1)

    old_ftostr_end = 'f+=r.slice(m),f=f.replace(`${s}${l} ${a}*/`,""),t.return(f)'
    new_ftostr_end = 'f+=r.slice(m),f=f.replace(`${s}${l} ${a}*/`,"").replace(/\\/\\*scramtag [^*]*\\*\\//g,""),t.return(f)'
    if old_ftostr_end in text:
        text = text.replace(old_ftostr_end, new_ftostr_end, 1)

    old_msg_null = 'origin(){return i.iswindow?"object"==typeof this.data&&"$scramjet$origin"in this.data?this.data.$scramjet$origin:e.url.origin:""},data(){return"object"==typeof this.data&&"$scramjet$data"in this.data?this.data.$scramjet$data:this.data}'
    new_msg_null = 'origin(){return i.iswindow?"object"==typeof this.data&&null!==this.data&&"$scramjet$origin"in this.data?this.data.$scramjet$origin:e.url.origin:""},data(){return"object"==typeof this.data&&null!==this.data&&"$scramjet$data"in this.data?this.data.$scramjet$data:this.data}'
    if old_msg_null in text:
        text = text.replace(old_msg_null, new_msg_null, 1)

    old_smap = "let e=globalThis[r.config.globals.pushsourcemapfn];"
    new_smap = "let e=(n?.base?.defaultView||globalThis)[r.config.globals.pushsourcemapfn]||globalThis[r.config.globals.pushsourcemapfn];"
    if old_smap in text:
        text = text.replace(old_smap, new_smap, 1)

    old_stack = 'let r=(t,r)=>{let n=t.stack;for(let t=0;t<r.length;t++){let s=r[t].getFileName();try{if(e.config.maskedfiles.some(e=>s.endsWith(e))){let e=n.split("\\n"),t=e.find(e=>e.includes(s));e.splice(t,1),n=e.join("\\n");continue}}catch{}try{n=n.replaceAll(s,(0,i.v2)(s,e.context))}catch{}}return n};e.Trap("Error.prepareStackTrace",{get:e=>r,set(e){}})'
    new_stack = 'let _inSt=!1,_usrSt=null,r=(t,a)=>{if(_inSt)return String(t);_inSt=!0;try{if("function"==typeof _usrSt)return _usrSt(t,a);let n=[String(t)];for(let o=0;o<a.length;o++){let c=a[o],s=String(c),f="";try{f=c.getFileName()||""}catch{}try{const _fc=f.split("?")[0];if(f&&(_fc.includes("/venice/runtime/")||_fc.endsWith("scramjet.js")||_fc.endsWith("scramjet.wasm.js")||_fc.endsWith("controller.inject.js")||e.config.maskedfiles.some(m=>_fc.endsWith(m))))continue}catch{}try{s=s.replace(/https?:\\/\\/[^\\s)]+\\/venice\\/~\\/sj\\/(?:[^/]+\\/){0,2}(https?(?:%3A|:)[^\\s):]+)/gi,(_,u)=>{try{return decodeURIComponent(u).split("?")[0]}catch{return _}})}catch{}n.push("    at "+s)}return n.join("\\n")}finally{_inSt=!1}};try{Error.prepareStackTrace=r}catch{}e.Trap("Error.prepareStackTrace",{get:()=>_usrSt||r,set(v){_usrSt="function"==typeof v?v:null;try{Error.prepareStackTrace=r}catch{}}})'
    if old_stack in text:
        text = text.replace(old_stack, new_stack, 1)

    old_unrew = 'if(!r.href.startsWith(t.prefix.href))return o.error("unrewriteurl: unexpected url",e),e;'
    new_unrew = (
        'if(!r.href.startsWith(t.prefix.href)){'
        'try{const _k=r.searchParams?.get("k");if(_k){let _b=_k.replace(/-/g,"+").replace(/_/g,"/");while(_b.length%4)_b+="=";return decodeURIComponent(atob(_b).split("").reverse().join(""))}}catch(_){}'
        'return r.searchParams?.get("url")||e;'
        "}"
    )
    if old_unrew in text:
        text = text.replace(old_unrew, new_unrew, 1)

    old_srcset = 'function x(e,t,r){return e.split(/ .*,/).map'
    new_srcset = 'function x(e,t,r){return e.split(",").map'
    if old_srcset in text:
        text = text.replace(old_srcset, new_srcset, 1)

    old_srcset_prop = "credentialless:[t.HTMLIFrameElement],src:[t.HTMLImageElement,"
    new_srcset_prop = "credentialless:[t.HTMLIFrameElement],srcset:[t.HTMLImageElement,t.HTMLSourceElement],src:[t.HTMLImageElement,"
    if old_srcset_prop in text:
        text = text.replace(old_srcset_prop, new_srcset_prop, 1)

    old_blob = 'if(e.startsWith("blob:"))return t.prefix.href+e;'
    new_blob = 'if(e.startsWith("blob:"))return l(e,t,r);'
    if old_blob in text:
        text = text.replace(old_blob, new_blob, 1)

    text = text.replace(
        'e.Trap("Node.prototype.baseURI",',
        'e.Trap(["HTMLImageElement.prototype.currentSrc","HTMLMediaElement.prototype.currentSrc"],{get:t=>(0,l.v2)(t.get(),e.context)}),e.Trap("Node.prototype.baseURI",',
        1,
    )

    old_rew = 'let l=t.interface.codecEncode(A.hash.slice(1));A.hash="";'
    new_rew = (
        "try{"
        'if((A.pathname==="/venice/runtime/image-relay"||A.pathname==="/venice/runtime/media-relay")&&(A.searchParams.has("k")||A.searchParams.has("url")))return A.href;'
        'const _h=A.hostname.toLowerCase(),_p=A.pathname||"";'
        'const _isPureImg=(_h==="media.venice.ai"||_h.endsWith(".media.venice.ai")||_h==="images.clerk.dev"||_h==="img.clerk.com"||_h==="assets.basehub.com"||_h==="googleusercontent.com"||_h.endsWith(".googleusercontent.com")||_h==="cdn.discordapp.com");'
        'const _isMixedImg=(_h==="cdn.venice.ai"||_h==="venice.ai"||_h==="www.venice.ai"||_h.endsWith(".gstatic.com")||_h.endsWith(".googleapis.com"))&&(/\\.(png|jpe?g|gif|webp|svg|ico|avif|bmp|heic|heif|woff2?|ttf|otf)(\\?|$)/i.test(_p)||_p==="/_next/image");'
        'if((_isPureImg||_isMixedImg)&&!/\\/(?:captcha|challenge|cdn-cgi)(\\/|$)/i.test(_p)&&!/\\.(js|mjs|cjs|json|lottie|css|html|wasm|m3u8|mpd|mp4|m4v|m4s|m4a|webm|mov|ts|aac|mp3|ogg|wav|flac)(\\?|$)/i.test(_p)&&!o?.isModule&&!o?.isIframe&&!o?.topFrame&&!o?.parentFrame&&o?.destination!=="document"&&o?.destination!=="iframe"&&o?.destination!=="frame"&&o?.destination!=="object"&&o?.destination!=="embed"&&o?.destination!=="script"&&o?.destination!=="worker"&&o?.destination!=="sharedworker"&&o?.destination!=="style"&&o?.destination!=="video"&&o?.destination!=="audio"){'
        'return t.prefix.origin+"/venice/runtime/image-relay?k="+btoa(encodeURIComponent(A.href).split("").reverse().join("")).replace(/\\+/g,"-").replace(/\\//g,"_").replace(/=+$/,"");'
        "}"
        "}catch(_){}"
        'let l=t.interface.codecEncode(A.hash.slice(1));A.hash="";'
    )
    if old_rew in text:
        text = text.replace(old_rew, new_rew, 1)

    old_fn_ctor = 'e.RawProxy(i.prototype,"constructor",r)'
    new_fn_ctor = 'Object.defineProperty(i.prototype,"constructor",{value:t.Function,writable:!0,enumerable:!1,configurable:!0})'
    if old_fn_ctor in text:
        text = text.replace(old_fn_ctor, new_fn_ctor, 1)

    old_nonce_rule = '{fn:()=>null,nonce:"*",csp:["iframe"],credentialless:["iframe"]}'
    new_nonce_rule = '{fn:()=>null,csp:["iframe"],credentialless:["iframe"]}'
    if old_nonce_rule in text:
        text = text.replace(old_nonce_rule, new_nonce_rule, 1)

    old_attr_iter = '"getNamedItemNS"===n?(e,t)=>r[`${e}:${t}`]:'
    new_attr_iter = '"getNamedItemNS"===n?(e,t)=>r[`${e}:${t}`]:"item"===n?e=>r[e]:n===Symbol.iterator?function*(){const _ks=(0,i.BR)(r);for(let _k=0;_k<_ks.length;_k++)yield t[_ks[_k]]}:'
    if old_attr_iter in text:
        text = text.replace(old_attr_iter, new_attr_iter, 1)

    old_perf = 'e.Trap("PerformanceEntry.prototype.name",{get(t){let r=(0,i.Qf)(t.get());return r&&r.startsWith(e.context.prefix.href)?e.unrewriteUrl(r):r}}),e.Proxy(["Performance.prototype.getEntries","Performance.prototype.getEntriesByType","Performance.prototype.getEntriesByName","PerformanceObserverEntryList.prototype.getEntries","PerformanceObserverEntryList.prototype.getEntriesByType","PerformanceObserverEntryList.prototype.getEntriesByName"],{apply(t){let r=t.call();return t.return(r.filter(t=>{for(let r of e.config.maskedfiles)if((0,i.Qf)(e.descriptors.get("PerformanceEntry.prototype.name",t)).endsWith(r))return!1;return!0}))}})'
    new_perf = 'e.Trap("PerformanceEntry.prototype.name",{get(t){let r=(0,i.Qf)(t.get());return r&&(r.startsWith(e.context.prefix.href)||r.includes("/venice/runtime/image-relay")||r.includes("/venice/runtime/media-relay"))?e.unrewriteUrl(r):r}}),e.Proxy(["Performance.prototype.getEntries","Performance.prototype.getEntriesByType","Performance.prototype.getEntriesByName","PerformanceObserverEntryList.prototype.getEntries","PerformanceObserverEntryList.prototype.getEntriesByType","PerformanceObserverEntryList.prototype.getEntriesByName"],{apply(t){let r=t.call();return t.return(r.filter(t=>{const _nm=(0,i.Qf)(e.descriptors.get("PerformanceEntry.prototype.name",t))||"",_nc=_nm.split("?")[0];if(_nc.includes("/venice/runtime/scramjet")||_nc.includes("/venice/runtime/controller")||_nc.endsWith("scramjet.wasm.js"))return!1;for(let r of e.config.maskedfiles)if(_nc.endsWith(r))return!1;return!0}))}})'
    if old_perf in text:
        text = text.replace(old_perf, new_perf, 1)

    old_wasm_init = "(0,n.QR)({module:new WebAssembly.Module(i)});"
    new_wasm_init = "0===c.length&&(0,n.QR)({module:new WebAssembly.Module(i)});"
    if old_wasm_init in text:
        text = text.replace(old_wasm_init, new_wasm_init, 1)

    old_loc_ret = "return o.toString=new Proxy(t.location.toString,{apply:()=>e.url.href}),"
    new_loc_ret = (
        'if(n.iswindow){(0,s.pS)(o,"ancestorOrigins",{configurable:!1,enumerable:!0,get(){'
        'const a=[];try{let w=t;const pfx=e.context?.prefix?.pathname||"/venice/~/sj/";'
        'while(w&&w.parent&&w.parent!==w){w=w.parent;let h="";try{h=String(w.location.href||"")}catch(_){}'
        'if(!h||!h.includes(pfx))break;try{const u=e.unrewriteUrl(h);if(u)a.push(new s.xP(u).origin)}catch(_){break}}'
        '}catch(_){}'
        'try{a.item=function(i){return i>=0&&i<this.length?this[i]:null};a.contains=function(v){return this.includes(String(v))}}catch(_){}'
        'return a}})}'
        "return o.toString=new Proxy(t.location.toString,{apply:()=>e.url.href}),"
    )
    if old_loc_ret in text:
        text = text.replace(old_loc_ret, new_loc_ret, 1)

    old_ws_open = 'A.addEventListener("open",()=>{c(new Event("open"))})'
    new_ws_open = 'A.addEventListener("open",()=>{l.protocol=A.protocol||"";l.extensions=A.extensions||"";c(new Event("open"))})'
    if old_ws_open in text:
        text = text.replace(old_ws_open, new_ws_open, 1)

    old_ws_ext = 'e.Trap("WebSocket.prototype.extensions",{get(e){let t=r.get(e.this);return t?t.extensions:e.get()}})'
    new_ws_ext = 'e.Trap("WebSocket.prototype.extensions",{get(e){let t=r.get(e.this);return t?(t.barews?.extensions||t.extensions):e.get()}})'
    if old_ws_ext in text:
        text = text.replace(old_ws_ext, new_ws_ext, 1)

    old_ws_proto = 'e.Trap("WebSocket.prototype.protocol",{get(e){let t=r.get(e.this);return t?t.protocol:e.get()}})'
    new_ws_proto = 'e.Trap("WebSocket.prototype.protocol",{get(e){let t=r.get(e.this);return t?(t.barews?.protocol||t.protocol):e.get()}})'
    if old_ws_proto in text:
        text = text.replace(old_ws_proto, new_ws_proto, 1)

    old_barews_close = 'let[i,l]=r.connect(new URL(e),t,n,s,o,a,A);this._data=i,this._close=l})()'
    new_barews_close = 'let[i,l]=r.connect(new URL(e),t,n,s,o,a,A);this._data=i,this._close=l,this._vnClosed&&this._close?.(this._vnClosed[0],this._vnClosed[1])})()'
    if old_barews_close in text:
        text = text.replace(old_barews_close, new_barews_close, 1)
    text = text.replace('close(e,t){this._close(e,t)}', 'close(e,t){this._close?this._close(e,t):(this._vnClosed=[e,t])}', 1)

    preamble = (
        'try{if(typeof navigator!=="undefined"){'
        'const _np=typeof Navigator!=="undefined"&&Navigator.prototype?Navigator.prototype:Object.getPrototypeOf(navigator);'
        'if(navigator.webdriver&&_np){Object.defineProperty(_np,"webdriver",{get:()=>false,enumerable:true,configurable:true});}'
        'if(String(navigator.userAgent||"").includes("HeadlessChrome/")&&_np){'
        'const _ua=navigator.userAgent.replace(/HeadlessChrome\\//g,"Chrome/");'
        'Object.defineProperty(_np,"userAgent",{get:()=>_ua,enumerable:true,configurable:true});'
        'Object.defineProperty(_np,"appVersion",{get:()=>_ua.replace(/^Mozilla\\//,""),enumerable:true,configurable:true});'
        '}}}catch(_){}\n'
    )
    if not text.startswith("try{if(typeof navigator"):
        text = preamble + text
    return text.encode("utf-8")


@router.get("/venice/runtime/scramjet.js", include_in_schema=False)
async def venice_scramjet_js():
    resp = await _fetch_scramjet_asset("scramjet.js")
    if getattr(resp, "status_code", 500) != 200 or not getattr(resp, "body", b""):
        return resp
    patched = _patch_scramjet_js(bytes(resp.body))
    return Response(
        patched,
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get("/venice/runtime/controller.api.js", include_in_schema=False)
async def venice_controller_api():
    resp = await _fetch_scramjet_asset("controller.api.js")
    if getattr(resp, "status_code", 500) != 200 or not getattr(resp, "body", b""):
        return resp
    patched = _patch_controller_api(bytes(resp.body))
    return Response(
        patched,
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get("/venice/runtime/controller.sw.js", include_in_schema=False)
async def venice_controller_sw():
    resp = await _fetch_scramjet_asset("controller.sw.js")
    if getattr(resp, "status_code", 500) != 200 or not getattr(resp, "body", b""):
        return resp
    patched = _patch_controller_sw(bytes(resp.body))
    return Response(
        patched,
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get("/venice/runtime/controller.inject.js", include_in_schema=False)
async def venice_controller_inject():
    resp = await _fetch_scramjet_asset("controller.inject.js")
    if getattr(resp, "status_code", 500) != 200 or not getattr(resp, "body", b""):
        return resp
    patched = _patch_controller_inject(bytes(resp.body))
    return Response(
        patched,
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=3600"},
    )


_SW_TEMPLATE = r"""
importScripts('/venice/runtime/controller.sw.js?v=__RUNTIME_REV__');
const VN_MEDIA_CACHE = 'vn-media-v1';
const VN_PURE_IMAGE_SUFFIXES = [
  'media.venice.ai','images.clerk.dev','img.clerk.com','assets.basehub.com',
  'googleusercontent.com','lh3.googleusercontent.com','cdn.discordapp.com'
];
const VN_MIXED_STATIC_SUFFIXES = [
  'cdn.venice.ai','venice.ai','www.venice.ai',
  'fonts.gstatic.com','www.gstatic.com','gstatic.com','fonts.googleapis.com'
];
const VN_IMAGE_SUFFIXES = VN_PURE_IMAGE_SUFFIXES.concat(VN_MIXED_STATIC_SUFFIXES);
const VN_VIDEO_MEDIA_SUFFIXES = [
  'media.venice.ai','cdn.venice.ai','venice.ai','assets.basehub.com'
];

function encodeMediaKey(urlStr) {
  try {
    const rev = encodeURIComponent(String(urlStr)).split('').reverse().join('');
    return btoa(rev).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  } catch {
    return '';
  }
}
function decodeMediaKey(k) {
  try {
    let b = String(k || '').replace(/-/g, '+').replace(/_/g, '/');
    while (b.length % 4) b += '=';
    return decodeURIComponent(atob(b).split('').reverse().join(''));
  } catch {
    return '';
  }
}
function matchSuffixList(host, suffixes) {
  const h = String(host || '').toLowerCase().replace(/\.$/, '');
  return suffixes.some(x => h === x || h.endsWith('.' + x));
}
function isAllowedVideoMediaTarget(target, destination = '') {
  if (!target || !matchSuffixList(target.hostname, VN_VIDEO_MEDIA_SUFFIXES)) return false;
  const p = String(target.pathname || '');
  if (/\/(?:captcha|challenge|cdn-cgi)(\/|$)/i.test(p)) return false;
  if (/\.(m3u8|mpd|js|mjs|cjs|json|lottie|css|html|wasm|svg|png|jpe?g|webp|gif|avif|ico|woff2?|ttf|otf)(\?|$)/i.test(p)) return false;
  if (/\.(mp4|m4v|m4s|m4a|webm|mov|mp3|ogg|oga|wav|flac|aac)(\?|$)/i.test(p)) return true;
  if (destination === 'video' || destination === 'audio') return true;
  return false;
}
function isAllowedImageTarget(target) {
  if (!target || !matchSuffixList(target.hostname, VN_IMAGE_SUFFIXES)) return false;
  const h = String(target.hostname || '').toLowerCase().replace(/\.$/, '');
  const p = String(target.pathname || '');
  if (/\/(?:captcha|challenge|cdn-cgi)(\/|$)/i.test(p)) return false;
  if (/\.(js|mjs|cjs|json|lottie|css|html|wasm|m3u8|mpd|mp4|m4v|m4s|m4a|webm|mov|ts|aac|mp3|ogg|oga|wav|flac)(\?|$)/i.test(p)) return false;
  if (matchSuffixList(h, VN_PURE_IMAGE_SUFFIXES)) return true;
  if ((h === 'venice.ai' || h === 'www.venice.ai' || h === 'cdn.venice.ai') && p === '/_next/image') return true;
  return /\.(png|jpe?g|gif|webp|svg|ico|avif|bmp|heic|heif|woff2?|ttf|otf)(\?|$)/i.test(p);
}
function decodeRepeated(value) {
  let out = String(value || '');
  for (let i = 0; i < 5; i++) {
    try { const next = decodeURIComponent(out); if (next === out) break; out = next; } catch { break; }
  }
  return out;
}
function stripScramjetParams(target) {
  try {
    for (const k of [...target.searchParams.keys()]) {
      if (k.startsWith('$')) target.searchParams.delete(k);
    }
  } catch {}
  return target;
}
function extractAnyVirtualUrl(url) {
  try {
    const u = new URL(url);
    if (u.pathname === '/venice/runtime/image-relay' || u.pathname === '/venice/runtime/media-relay') {
      const kv = u.searchParams.get('k');
      const uv = kv ? decodeMediaKey(kv) : u.searchParams.get('url');
      if (uv) return stripScramjetParams(new URL(uv));
    }
    const marker = '/venice/~/sj/';
    const i = u.pathname.indexOf(marker);
    if (i < 0) return null;
    const rawAfter = u.pathname.slice(i + marker.length);
    const directMatch = rawAfter.match(/(?:^|\/)(https?(?:%3A|:)(?:%2F|\/){2}.*)$/i);
    if (directMatch && directMatch[1]) {
      try {
        const decoded = decodeRepeated(directMatch[1]);
        const target = new URL(decoded);
        if (u.search) {
          const extra = new URLSearchParams(u.search);
          for (const [k, v] of extra.entries()) {
            if (!k.startsWith('$') && !target.searchParams.has(k)) target.searchParams.set(k, v);
          }
        }
        stripScramjetParams(target);
        target.hash = '';
        return target;
      } catch {}
    }
    const tail = decodeRepeated(rawAfter);
    const bits = tail.split('/');
    for (let n = Math.min(3, bits.length); n >= 0; n--) {
      const candidate = decodeRepeated(bits.slice(n).join('/'));
      try {
        const target = stripScramjetParams(new URL(candidate));
        target.hash = '';
        return target;
      } catch {}
    }
  } catch {}
  return null;
}
function checkShortCircuit(target, rawReqUrl = '') {
  if (!target) return null;
  const h = String(target.hostname || '').toLowerCase().replace(/\.$/, '');
  if (
    h.endsWith('doubleclick.net') || h.endsWith('googlesyndication.com') ||
    h.endsWith('googleadservices.com') || h.includes('adservice.google') ||
    h.endsWith('google-analytics.com') ||
    h === 'play.google.com' || h.endsWith('.play.google.com') ||
    h === 'static.cloudflareinsights.com'
  ) {
    const p = String(target.pathname || '').toLowerCase();
    const u = String(rawReqUrl || '');
    if (p.endsWith('.js') || p.endsWith('.mjs') || u.includes('%24module=module') || u.includes('$module=module')) {
      return new Response('export {};\n', {
        status: 200,
        headers: {'Content-Type': 'application/javascript; charset=utf-8', 'Access-Control-Allow-Origin': '*'},
      });
    }
    return new Response('{}', {
      status: 200,
      headers: {'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*'},
    });
  }
  return null;
}

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  try {
    const reqUrlObj = new URL(event.request.url);
    const sjIdx = reqUrlObj.pathname.indexOf('/venice/~/sj/');
    if (sjIdx >= 0 && !reqUrlObj.searchParams.has('$fakedataurl')) {
      const afterSj = decodeRepeated(reqUrlObj.pathname.slice(sjIdx + 13));
      const blobM = afterSj.match(/(?:^|\/)(blob:https?:\/\/[^?#]+)/i);
      if (blobM && blobM[1]) {
        let localBlob = blobM[1];
        try {
          const bu = new URL(blobM[1].slice(5));
          localBlob = 'blob:' + self.location.origin + bu.pathname;
        } catch {}
        event.respondWith(
          fetch(localBlob)
            .catch(() => fetch(blobM[1]))
            .catch(() => new Response(null, {status: 204}))
        );
        return;
      }
    }
    const anyTarget = extractAnyVirtualUrl(event.request.url);
    if (anyTarget) {
      const sc = checkShortCircuit(anyTarget, event.request.url);
      if (sc) {
        event.respondWith(sc);
        return;
      }
    }
    if (event.request.method === 'GET' || event.request.method === 'HEAD') {
      const asSynthetic = (r, m) => new Response((m === 'HEAD' || [101, 204, 205, 304].includes(r.status)) ? null : r.body, {
        status: r.status,
        statusText: r.statusText,
        headers: r.headers,
      });
      if (
        anyTarget &&
        isAllowedVideoMediaTarget(anyTarget, event.request.destination) &&
        event.request.mode !== 'navigate' &&
        event.request.destination !== 'document' &&
        event.request.destination !== 'iframe'
      ) {
        const mediaRelay = new URL('/venice/runtime/media-relay', self.location.origin);
        mediaRelay.searchParams.set('k', encodeMediaKey(anyTarget.href));
        const fwdHeaders = {};
        const rng = event.request.headers.get('range');
        if (rng) fwdHeaders['Range'] = rng;
        const acc = event.request.headers.get('accept');
        if (acc) fwdHeaders['Accept'] = acc;
        event.respondWith(
          fetch(mediaRelay.href, {
            method: event.request.method,
            headers: fwdHeaders,
            credentials: 'omit',
          })
        );
        return;
      }
      if (
        anyTarget &&
        isAllowedImageTarget(anyTarget) &&
        event.request.mode !== 'navigate' &&
        event.request.destination !== 'document' &&
        event.request.destination !== 'iframe' &&
        event.request.destination !== 'frame' &&
        event.request.destination !== 'object' &&
        event.request.destination !== 'embed' &&
        event.request.destination !== 'script' &&
        event.request.destination !== 'worker' &&
        event.request.destination !== 'sharedworker' &&
        event.request.destination !== 'style' &&
        event.request.destination !== 'video' &&
        event.request.destination !== 'audio' &&
        !event.request.url.includes('%24module=module') &&
        !event.request.url.includes('$module=module')
      ) {
        const relay = new URL('/venice/runtime/image-relay', self.location.origin);
        relay.searchParams.set('k', encodeMediaKey(anyTarget.href));
        const method = event.request.method;
        const acc = event.request.headers.get('accept');
        event.respondWith((async () => {
          if (method === 'GET' && typeof caches !== 'undefined') {
            try {
              const cache = await caches.open(VN_MEDIA_CACHE);
              const hit = await cache.match(relay.href);
              if (hit) return asSynthetic(hit, method);
              const resp = await fetch(relay.href, {
                method: 'GET',
                headers: acc ? {'Accept': acc} : {},
                credentials: 'omit',
              });
              if (resp && resp.status === 200) {
                try { await cache.put(relay.href, resp.clone()); } catch {}
              }
              return asSynthetic(resp, method);
            } catch {}
          }
          const resp = await fetch(relay.href, {
            method,
            headers: acc ? {'Accept': acc} : {},
            credentials: 'omit',
          });
          return asSynthetic(resp, method);
        })());
        return;
      }
    }
    if (typeof $scramjetController !== 'undefined' && $scramjetController.shouldRoute(event)) {
      event.respondWith($scramjetController.route(event));
      return;
    }
  } catch (error) {
    console.error('[Venice SW]', error);
    event.respondWith(new Response('Internal Service Worker Error: ' + (error?.message || error), {status: 500}));
  }
});
self.addEventListener('message', event => {
  if (event.data === 'keepalive') return;
  if (event.data === 'claim') {
    try { event.waitUntil(self.clients.claim()); } catch {}
    return;
  }
});
"""


@router.api_route("/venice/sw.js", methods=["GET", "HEAD"], include_in_schema=False)
async def venice_sw(request: Request) -> Response:
    code = _SW_TEMPLATE.replace("__RUNTIME_REV__", RUNTIME_REV)
    return Response(
        code,
        media_type="application/javascript",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Service-Worker-Allowed": "/venice/",
        },
    )


_CURL_SESSION: StatelessCurlSession | None = None
_CURL_SESSION_LOCK = asyncio.Lock()
_MEDIA_HTTP_CLIENT: httpx.AsyncClient | None = None
_MEDIA_HTTP_CLIENT_LOCK = asyncio.Lock()
_STREAM_HTTP_CLIENT: httpx.AsyncClient | None = None
_STREAM_HTTP_CLIENT_LOCK = asyncio.Lock()
_IMAGE_CACHE: dict[str, tuple[float, int, str, bytes, str]] = {}
_IMAGE_CACHE_TTL = 3600.0
_IMAGE_CACHE_MAX_ITEMS = 512
_IMAGE_CACHE_MAX_BYTES = 1024 * 1024
_STATIC_ASSET_CACHE: dict[str, tuple[float, int, str, list[list[str]], bytes]] = {}
_STATIC_ASSET_TTL = 1800.0
_STATIC_ASSET_MAX_ITEMS = 1024
_STATIC_ASSET_MAX_BYTES = 6 * 1024 * 1024

_RELAY_STRIP_REQ_HEADERS = {
    "host",
    "connection",
    "keep-alive",
    "proxy-connection",
    "transfer-encoding",
    "upgrade",
    "content-length",
    "accept-encoding",
}

_RELAY_STRIP_RESP_HEADERS = {
    "content-encoding",
    "transfer-encoding",
    "content-length",
    "connection",
    "keep-alive",
    "alt-svc",
    "strict-transport-security",
    "content-security-policy",
    "content-security-policy-report-only",
    "x-frame-options",
    "cross-origin-opener-policy",
    "cross-origin-embedder-policy",
    "cross-origin-resource-policy",
}

_DESKTOP_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


async def _get_curl_session():
    global _CURL_SESSION
    if StatelessCurlSession is None:
        return None
    if _CURL_SESSION is not None:
        return _CURL_SESSION
    async with _CURL_SESSION_LOCK:
        if _CURL_SESSION is None:
            _CURL_SESSION = StatelessCurlSession(
                impersonate="chrome131",
                allow_redirects=False,
                timeout=30,
                max_clients=64,
            )
    return _CURL_SESSION


async def _get_media_http_client() -> httpx.AsyncClient:
    global _MEDIA_HTTP_CLIENT
    if _MEDIA_HTTP_CLIENT is not None and not _MEDIA_HTTP_CLIENT.is_closed:
        return _MEDIA_HTTP_CLIENT
    async with _MEDIA_HTTP_CLIENT_LOCK:
        if _MEDIA_HTTP_CLIENT is None or _MEDIA_HTTP_CLIENT.is_closed:
            limits = httpx.Limits(
                max_connections=300, max_keepalive_connections=150, keepalive_expiry=60.0
            )
            timeout = httpx.Timeout(connect=5.0, read=45.0, write=10.0, pool=10.0)
            if not (os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY")):
                transport = httpx.AsyncHTTPTransport(
                    local_address="0.0.0.0",
                    retries=2,
                    limits=limits,
                )
                _MEDIA_HTTP_CLIENT = httpx.AsyncClient(
                    transport=transport,
                    follow_redirects=True,
                    timeout=timeout,
                )
            else:
                _MEDIA_HTTP_CLIENT = httpx.AsyncClient(
                    follow_redirects=True,
                    limits=limits,
                    timeout=timeout,
                )
    return _MEDIA_HTTP_CLIENT


async def _get_stream_http_client() -> httpx.AsyncClient:
    global _STREAM_HTTP_CLIENT
    if _STREAM_HTTP_CLIENT is not None and not _STREAM_HTTP_CLIENT.is_closed:
        return _STREAM_HTTP_CLIENT
    async with _STREAM_HTTP_CLIENT_LOCK:
        if _STREAM_HTTP_CLIENT is None or _STREAM_HTTP_CLIENT.is_closed:
            limits = httpx.Limits(
                max_connections=128, max_keepalive_connections=64, keepalive_expiry=60.0
            )
            timeout = httpx.Timeout(connect=10.0, read=180.0, write=15.0, pool=10.0)
            if not (os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY")):
                transport = httpx.AsyncHTTPTransport(
                    local_address="0.0.0.0",
                    retries=1,
                    limits=limits,
                )
                _STREAM_HTTP_CLIENT = httpx.AsyncClient(
                    transport=transport,
                    follow_redirects=False,
                    timeout=timeout,
                )
            else:
                _STREAM_HTTP_CLIENT = httpx.AsyncClient(
                    follow_redirects=False,
                    limits=limits,
                    timeout=timeout,
                )
    return _STREAM_HTTP_CLIENT


def _strip_dollar_query(raw_url: str) -> str:
    if "?" not in raw_url:
        return raw_url
    try:
        p = urlparse(raw_url)
        if not p.query:
            return raw_url
        clean_parts = [
            part
            for part in p.query.split("&")
            if part and not unquote(part.split("=", 1)[0]).startswith("$")
        ]
        return urlunparse(
            (p.scheme, p.netloc, p.path, p.params, "&".join(clean_parts), "")
        )
    except Exception:
        return raw_url


def _encode_media_key(url: str) -> str:
    rev = quote(url, safe="-_.!~*'()")[::-1].encode("ascii")
    return base64.urlsafe_b64encode(rev).rstrip(b"=").decode("ascii")


def _decode_media_key(k: str) -> str:
    if not k:
        return ""
    try:
        s = k.strip()
        pad = (-len(s)) % 4
        if pad:
            s += "=" * pad
        raw = base64.urlsafe_b64decode(s.encode("ascii")).decode("ascii")
        return unquote(raw[::-1])
    except Exception:
        return ""


def _is_host_in_suffixes(host: str, suffixes: tuple[str, ...]) -> bool:
    h = (host or "").lower().rstrip(".")
    return any(h == s or h.endswith("." + s) for s in suffixes)


def _is_allowed_video_media_target(host: str, path: str) -> bool:
    h = (host or "").lower().rstrip(".")
    if not _is_host_in_suffixes(h, VN_VIDEO_MEDIA_SUFFIXES):
        return False
    p = (path or "").lower()
    if any(seg in p for seg in ("/captcha/", "/challenge/", "/cdn-cgi/")) or p.endswith(
        ("/captcha", "/challenge")
    ):
        return False
    if re.search(
        r"\.(m3u8|mpd|js|mjs|cjs|json|lottie|css|html|wasm|svg|png|jpe?g|webp|gif|avif|ico|woff2?|ttf|otf)(\?|$)",
        p,
    ):
        return False
    return bool(
        re.search(
            r"\.(mp4|m4v|m4s|m4a|webm|mov|mp3|ogg|oga|wav|flac|aac)(\?|$)", p
        )
    )


def _is_allowed_image_target(host: str, path: str) -> bool:
    h = (host or "").lower().rstrip(".")
    if not _is_host_in_suffixes(h, VN_IMAGE_SUFFIXES):
        return False
    p = (path or "").lower()
    if any(seg in p for seg in ("/captcha/", "/challenge/", "/cdn-cgi/")) or p.endswith(
        ("/captcha", "/challenge")
    ):
        return False
    if re.search(
        r"\.(js|mjs|cjs|json|lottie|css|html|wasm|m3u8|mpd|mp4|m4v|m4s|m4a|webm|mov|ts|aac|mp3|ogg|oga|wav|flac)(\?|$)",
        p,
    ):
        return False
    if _is_host_in_suffixes(h, VN_PURE_IMAGE_SUFFIXES):
        return True
    if h in ("venice.ai", "www.venice.ai", "cdn.venice.ai") and p == "/_next/image":
        return True
    return bool(
        re.search(
            r"\.(png|jpe?g|gif|webp|svg|ico|avif|bmp|heic|heif|woff2?|ttf|otf)(\?|$)",
            p,
        )
    )


async def _serve_venice_image_url(
    raw_url: str, method: str, accept_header: str = ""
) -> Response:
    if not raw_url:
        return Response(b"missing url", status_code=400)
    try:
        for _ in range(3):
            p_check = urlparse(raw_url)
            if p_check.path == "/venice/runtime/image-relay":
                qs = parse_qs(p_check.query)
                k_nested = (qs.get("k") or [""])[0]
                nested = (
                    _decode_media_key(k_nested)
                    if k_nested
                    else (qs.get("url") or [""])[0]
                )
                if nested:
                    raw_url = nested
                    continue
            break
        raw_url = _strip_dollar_query(raw_url)
        parsed = urlparse(raw_url)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            parsed.scheme not in ("http", "https")
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 80, 443)
            or not _is_allowed_image_target(host, parsed.path or "")
        ):
            return Response(b"disallowed image host", status_code=403)
    except Exception:
        return Response(b"bad image url", status_code=400)

    now = time.time()
    cached = _IMAGE_CACHE.get(raw_url)
    if cached and (now - cached[0]) < _IMAGE_CACHE_TTL:
        _, c_status, c_media_type, c_body, c_cc = cached
        body_out = b"" if method == "HEAD" else c_body
        return Response(
            body_out,
            status_code=c_status,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Cross-Origin-Resource-Policy": "cross-origin",
                "Cache-Control": c_cc,
                "Content-Length": str(len(body_out)),
            },
            media_type=c_media_type,
        )

    req_headers = {
        "User-Agent": _DESKTOP_CHROME_UA,
        "Accept": accept_header
        or "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
        "Accept-Encoding": "identity",
        "Referer": "https://venice.ai/",
    }
    try:
        client = await _get_media_http_client()
        resp = await client.request(method, raw_url, headers=req_headers)
        media_type = resp.headers.get("content-type") or "image/png"
        body = b"" if method == "HEAD" else bytes(resp.content or b"")
        cc = resp.headers.get("cache-control") or "public, max-age=86400"
        if (
            method == "GET"
            and resp.status_code == 200
            and 0 < len(body) <= _IMAGE_CACHE_MAX_BYTES
        ):
            if len(_IMAGE_CACHE) >= _IMAGE_CACHE_MAX_ITEMS:
                oldest_k = next(iter(_IMAGE_CACHE))
                _IMAGE_CACHE.pop(oldest_k, None)
            _IMAGE_CACHE[raw_url] = (now, resp.status_code, media_type, body, cc)
        out_headers = {
            "Access-Control-Allow-Origin": "*",
            "Cross-Origin-Resource-Policy": "cross-origin",
            "Cache-Control": cc,
            "Content-Length": str(len(body)),
        }
        return Response(
            body,
            status_code=resp.status_code,
            headers=out_headers,
            media_type=media_type,
        )
    except Exception as exc:
        return Response(
            f"image error: {exc}".encode("utf-8", "ignore"), status_code=502
        )


@router.api_route(
    "/venice/runtime/image-relay",
    methods=["GET", "HEAD"],
    include_in_schema=False,
)
async def venice_runtime_image_relay(request: Request):
    k_val = (request.query_params.get("k") or "").strip()
    raw_url = (
        _decode_media_key(k_val)
        if k_val
        else (request.query_params.get("url") or "").strip()
    )
    return await _serve_venice_image_url(
        raw_url, request.method, request.headers.get("accept") or ""
    )


async def _serve_venice_media_url(
    raw_url: str, method: str, client_range: str = ""
) -> Response:
    if not raw_url:
        return Response(b"missing url", status_code=400)
    try:
        raw_url = _strip_dollar_query(raw_url)
        parsed = urlparse(raw_url)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            parsed.scheme not in ("http", "https")
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 80, 443)
            or not _is_host_in_suffixes(host, VN_VIDEO_MEDIA_SUFFIXES)
        ):
            return Response(b"disallowed media host", status_code=403)
    except Exception:
        return Response(b"bad media url", status_code=400)

    req_headers = {
        "User-Agent": _DESKTOP_CHROME_UA,
        "Accept": "*/*",
        "Accept-Encoding": "identity",
        "Referer": "https://venice.ai/",
    }
    if client_range:
        req_headers["Range"] = client_range

    try:
        client = await _get_media_http_client()
        req = client.build_request(method, raw_url, headers=req_headers)
        resp = await client.send(req, stream=True)
        out_headers = {
            "Accept-Ranges": resp.headers.get("accept-ranges") or "bytes",
            "Cache-Control": resp.headers.get("cache-control")
            or "public, max-age=3600",
            "Access-Control-Allow-Origin": "*",
            "Cross-Origin-Resource-Policy": "cross-origin",
        }
        for h_name in ("content-range", "content-length", "last-modified", "etag"):
            val = resp.headers.get(h_name)
            if val:
                out_headers[h_name.title()] = val
        media_type = resp.headers.get("content-type") or "video/mp4"
        if method == "HEAD":
            await resp.aclose()
            return Response(
                b"",
                status_code=resp.status_code,
                headers=out_headers,
                media_type=media_type,
            )

        async def _stream_body(upstream_resp=resp):
            try:
                async for chunk in upstream_resp.aiter_bytes(64 * 1024):
                    if chunk:
                        yield chunk
            except Exception:
                pass
            finally:
                try:
                    await upstream_resp.aclose()
                except Exception:
                    pass

        return StreamingResponse(
            _stream_body(),
            status_code=resp.status_code,
            headers=out_headers,
            media_type=media_type,
        )
    except Exception as exc:
        return Response(
            f"media error: {exc}".encode("utf-8", "ignore"), status_code=502
        )


@router.api_route(
    "/venice/runtime/media-relay",
    methods=["GET", "HEAD"],
    include_in_schema=False,
)
async def venice_runtime_media_relay(request: Request):
    k_val = (request.query_params.get("k") or "").strip()
    raw_url = (
        _decode_media_key(k_val)
        if k_val
        else (request.query_params.get("url") or "").strip()
    )
    return await _serve_venice_media_url(
        raw_url,
        request.method,
        request.headers.get("range") or "",
    )


_PUBLIC_HOST_CACHE: dict[tuple[str, int], float] = {}


async def _ensure_public_host(hostname: str, port: int) -> None:
    host = (hostname or "").strip().lower().rstrip(".")
    if (
        not host
        or host in ("localhost", "localhost.localdomain")
        or host.endswith((".local", ".internal", ".localhost"))
    ):
        raise PermissionError(f"blocked host {host}")
    try:
        ip_lit = ipaddress.ip_address(host)
        if (
            ip_lit.is_private
            or ip_lit.is_loopback
            or ip_lit.is_link_local
            or ip_lit.is_reserved
            or ip_lit.is_multicast
        ):
            raise PermissionError(f"non-public literal address {host}")
        return
    except ValueError:
        pass
    if "." not in host:
        raise PermissionError(f"blocked single-label host {host}")

    key = (host, port)
    now = time.time()
    cached = _PUBLIC_HOST_CACHE.get(key)
    if cached and (now - cached) < 300.0:
        return
    _trusted_suffixes = (
        "venice.ai",
        "veniceai-status.com",
        "veniceai.featurebase.app",
        "clerk.com",
        "clerk.dev",
        "clerk-telemetry.com",
        "clerkstage.dev",
        "lclclerk.com",
        "basehub.com",
        "composio.dev",
        "walletconnect.org",
        "walletconnect.com",
        "reown.com",
        "coinbase.com",
        "discord.com",
        "discordapp.com",
        "discord.gg",
        "hcaptcha.com",
        "challenges.cloudflare.com",
        "cloudflareinsights.com",
        "recaptcha.net",
        "google.com",
        "gstatic.com",
        "googleapis.com",
        "googleusercontent.com",
        "apple.com",
        "cdn-apple.com",
        "posthog.com",
        "sentry.io",
        "stripe.com",
        "braintreegateway.com",
        "braintree-api.com",
        "paypal.com",
        "paypalobjects.com",
        "jsdelivr.net",
        "unpkg.com",
        "gvt1.com",
        "gvt2.com",
        "1e100.net",
    )
    if any(host == sfx or host.endswith("." + sfx) for sfx in _trusted_suffixes):
        _PUBLIC_HOST_CACHE[key] = now
        return
    if not (os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY")):
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.run_in_executor(
                None,
                lambda: socket.getaddrinfo(
                    host, port, socket.AF_INET, socket.SOCK_STREAM
                ),
            )
        except Exception:
            infos = await loop.run_in_executor(
                None, lambda: socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
            )
        for _, _, _, _, sockaddr in infos:
            ip_text = sockaddr[0]
            try:
                ip = ipaddress.ip_address(ip_text)
            except ValueError:
                continue
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
            ):
                raise PermissionError(f"non-public address {ip_text}")
    _PUBLIC_HOST_CACHE[key] = now


def _is_cacheable_static_asset(method: str, url: str) -> bool:
    if method != "GET":
        return False
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        path = parsed.path or ""
        if host in ("venice.ai", "www.venice.ai", "cdn.venice.ai") and (
            path.startswith("/_next/static/")
            or path.startswith("/assets/")
            or path.startswith("/fonts/")
        ) and path.endswith(
            (
                ".js",
                ".mjs",
                ".css",
                ".wasm",
                ".woff2",
                ".woff",
                ".otf",
                ".ttf",
                ".svg",
                ".png",
                ".jpg",
                ".webp",
            )
        ):
            return True
        if host in ("fonts.gstatic.com", "www.gstatic.com", "fonts.googleapis.com") and (
            path.endswith((".woff2", ".woff", ".ttf", ".otf", ".svg", ".png", ".css", ".js"))
            or path.startswith("/s/i/")
        ):
            return True
    except Exception:
        pass
    return False


def _pack_relay_meta(
    status: int, status_text: str, headers_list: list[list[str]]
) -> bytes:
    meta_bytes = json.dumps(
        {
            "status": status,
            "statusText": status_text,
            "headers": headers_list,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    return struct.pack(">I", len(meta_bytes)) + meta_bytes


def _pack_relay_response(
    status: int, status_text: str, headers_list: list[list[str]], body: bytes
) -> Response:
    payload = _pack_relay_meta(status, status_text, headers_list) + body
    return Response(
        payload,
        media_type="application/octet-stream",
        headers={
            "Cache-Control": "private, no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "Vary": "*",
        },
    )


def _decode_repeated_str(val: str) -> str:
    out = val or ""
    for _ in range(5):
        nxt = unquote(out)
        if nxt == out:
            break
        out = nxt
    return out


def _extract_sj_virtual_url(raw_rest: str, query_str: str) -> str:
    decoded_rest = _decode_repeated_str(raw_rest)
    m = re.search(r"(https?://.*)$", decoded_rest, re.I)
    if not m:
        return ""
    base = m.group(1)
    if query_str:
        qs_parts = [
            p
            for p in query_str.split("&")
            if p and not unquote(p.split("=", 1)[0]).startswith("$")
        ]
        if qs_parts:
            sep = "&" if "?" in base else "?"
            base = base + sep + "&".join(qs_parts)
    return _strip_dollar_query(base)


_WASM_JS_CACHE: bytes = b""


async def _serve_virtual_wasm_js() -> Response:
    global _WASM_JS_CACHE
    if not _WASM_JS_CACHE:
        try:
            resp = await _fetch_scramjet_asset("scramjet.wasm")
            raw_wasm = bytes(getattr(resp, "body", b"") or b"")
            if raw_wasm:
                b64 = base64.b64encode(raw_wasm).decode("ascii")
                _WASM_JS_CACHE = f"self.WASM = '{b64}';".encode("ascii")
        except Exception:
            pass
    return Response(
        _WASM_JS_CACHE or b"",
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.api_route(
    "/venice/~/sj/{rest:path}",
    methods=["GET", "HEAD", "POST", "OPTIONS"],
    include_in_schema=False,
)
async def venice_sj_direct_fallback(rest: str, request: Request):
    if request.method == "OPTIONS":
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, HEAD, POST, OPTIONS",
                "Access-Control-Allow-Headers": "*",
            },
        )
    if request.method == "POST":
        virtual_post_url = _extract_sj_virtual_url(rest, request.url.query)
        if virtual_post_url:
            try:
                p_post = urlparse(virtual_post_url)
                h_post = (p_post.hostname or "").lower().rstrip(".")
                if h_post == "play.google.com" or h_post in AUTH_HOSTS:
                    post_body = await request.body()
                    session = await _get_curl_session()
                    if session is not None:
                        await session.request(
                            method="POST",
                            url=virtual_post_url,
                            headers={
                                "User-Agent": request.headers.get("user-agent")
                                or _DESKTOP_CHROME_UA,
                                "Content-Type": request.headers.get("content-type")
                                or "application/x-www-form-urlencoded;charset=UTF-8",
                            },
                            data=post_body if post_body else None,
                            allow_redirects=False,
                            timeout=6,
                        )
            except Exception:
                pass
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, HEAD, POST, OPTIONS",
                "Access-Control-Allow-Headers": "*",
            },
        )
    if rest.endswith("scramjet.wasm.js"):
        return await _serve_virtual_wasm_js()
    decoded_rest = _decode_repeated_str(rest)
    m_data = re.search(
        r"(data:([A-Za-z0-9.+/-]+)(?:;\s*charset=[^;,]+)?;base64,([A-Za-z0-9+/=]+))",
        decoded_rest,
        re.I,
    )
    if m_data:
        try:
            raw_bytes = base64.b64decode(m_data.group(3))
            return Response(
                b"" if request.method == "HEAD" else raw_bytes,
                media_type=m_data.group(2),
                headers={
                    "Access-Control-Allow-Origin": "*",
                    "Cache-Control": "public, max-age=86400",
                },
            )
        except Exception:
            pass
    virtual_url = _extract_sj_virtual_url(rest, request.url.query)
    if not virtual_url:
        return Response(b"invalid virtual url", status_code=404)
    try:
        parsed = urlparse(virtual_url)
        if parsed.path == "/venice/runtime/image-relay":
            qs = parse_qs(parsed.query)
            k_nested = (qs.get("k") or [""])[0]
            nested = (
                _decode_media_key(k_nested)
                if k_nested
                else (qs.get("url") or [""])[0]
            )
            if nested:
                return await _serve_venice_image_url(
                    nested, request.method, request.headers.get("accept") or ""
                )
        if parsed.path == "/venice/runtime/media-relay":
            qs = parse_qs(parsed.query)
            k_nested = (qs.get("k") or [""])[0]
            nested = (
                _decode_media_key(k_nested)
                if k_nested
                else (qs.get("url") or [""])[0]
            )
            if nested:
                return await _serve_venice_media_url(
                    nested, request.method, request.headers.get("range") or ""
                )
        host = (parsed.hostname or "").lower().rstrip(".")
        if _is_allowed_video_media_target(host, parsed.path or ""):
            return await _serve_venice_media_url(
                virtual_url, request.method, request.headers.get("range") or ""
            )
        if _is_allowed_image_target(host, parsed.path or ""):
            return await _serve_venice_image_url(
                virtual_url, request.method, request.headers.get("accept") or ""
            )
    except Exception:
        return Response(b"bad virtual url", status_code=400)
    return Response(b"Service Worker route required", status_code=404)


_VN_AUTH_COOKIE_MARKERS = ("__session", "__client", "__clerk_db_jwt", "__cf_bm", "cf_clearance=")
_GOOGLE_AUTH_COOKIE_MARKERS = (
    "SID=",
    "HSID=",
    "SSID=",
    "APISID=",
    "SAPISID=",
    "__Secure-1PSID=",
    "__Secure-3PSID=",
    "__Secure-1PAPISID=",
    "__Secure-3PAPISID=",
    "LOGIN_INFO=",
    "__Host-GAPS=",
)

_SET_COOKIE_DOMAIN_RE = re.compile(
    r"(;\s*domain=)(venice\.ai|clerk\.venice\.ai|accounts\.venice\.ai|clerk\.com|google\.com|recaptcha\.net|apple\.com|discord\.com|discordapp\.com|coinbase\.com)\b",
    re.IGNORECASE,
)


def _normalize_set_cookie_header(value: str) -> str:
    if value.lstrip().lower().startswith("__host-"):
        return value
    return _SET_COOKIE_DOMAIN_RE.sub(
        lambda m: f"{m.group(1)}.{m.group(2).lower()}", value
    )


def _rewrite_proxy_leak_header(
    val: str, target_origin: str, request: Request, fallback_origin: str = ""
) -> str:
    if not val or not target_origin:
        return val
    try:
        proxy_host = (request.url.hostname or "").lower()
        p = urlparse(val)
        h = (p.hostname or "").lower()
        if h in ("localhost", "127.0.0.1", "0.0.0.0", proxy_host):
            if p.path.startswith("/venice/~/sj/"):
                inner = _extract_sj_virtual_url(
                    p.path.split("/venice/~/sj/", 1)[1], p.query
                )
                if inner:
                    ip = urlparse(inner)
                    if val == f"{p.scheme}://{p.netloc}":
                        return f"{ip.scheme}://{ip.netloc}"
                    return inner
            return fallback_origin or target_origin
    except Exception:
        pass
    return val


def _maybe_patch_venice_payload(
    parsed_url, headers_list: list[list[str]], resp_body: bytes
) -> bytes:
    host = (parsed_url.hostname or "").lower().rstrip(".")
    if (
        host not in VENICE_HOSTS
        and host not in (
            "hcaptcha.com",
            "challenges.cloudflare.com",
            "recaptcha.net",
        )
        and not host.endswith(
            (
                ".venice.ai",
                ".clerk.com",
                ".hcaptcha.com",
                ".challenges.cloudflare.com",
                ".recaptcha.net",
            )
        )
    ):
        return resp_body
    ctype = ""
    for k, v in headers_list:
        if k.lower() == "content-type":
            ctype = v.lower()
            break
    if "html" not in ctype:
        return resp_body
    try:
        text = resp_body.decode("utf-8")
    except Exception:
        return resp_body
    cleaned = re.sub(
        r'<meta[^>]+http-equiv=["\']Content-Security-Policy(?:-Report-Only)?["\'][^>]*>',
        "",
        text,
        flags=re.IGNORECASE,
    )
    if cleaned != text:
        return cleaned.encode("utf-8")
    return resp_body


def _prepare_relay_context(meta: dict, request: Request) -> dict:
    url = str(meta.get("url") or "").strip()
    method = str(meta.get("method") or "GET").upper().strip()
    raw_headers = meta.get("headers") or []

    parsed = urlparse(url)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError("unsupported url")

    url = _strip_dollar_query(url)
    parsed = urlparse(url)
    host = parsed.hostname.lower().rstrip(".")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port not in (80, 443):
        raise PermissionError("unsupported port")

    req_headers: list[tuple[str, str]] = []
    seen_ua = False
    seen_al = False
    if isinstance(raw_headers, list):
        items = raw_headers
    elif isinstance(raw_headers, dict):
        items = list(raw_headers.items())
    else:
        items = []

    _STRIP_CH_HEADERS = {
        "sec-ch-ua",
        "sec-ch-ua-mobile",
        "sec-ch-ua-platform",
        "sec-ch-ua-platform-version",
        "sec-ch-ua-full-version",
        "sec-ch-ua-full-version-list",
        "sec-ch-ua-arch",
        "sec-ch-ua-bitness",
        "sec-ch-ua-model",
        "sec-ch-ua-wow64",
        "sec-ch-ua-form-factors",
    }

    is_vn_host = (
        host in VENICE_HOSTS
        or host.endswith(".venice.ai")
    )
    is_captcha_host = (
        host in ("hcaptcha.com", "challenges.cloudflare.com", "recaptcha.net")
        or host.endswith(
            (".hcaptcha.com", ".challenges.cloudflare.com", ".recaptcha.net")
        )
    )
    is_auth_req = (
        not is_vn_host
        and (
            host in AUTH_HOSTS
            or host == "recaptcha.net"
            or host.endswith(".google.com")
            or host.endswith(".gstatic.com")
            or host.endswith(".recaptcha.net")
            or host.endswith(".apple.com")
            or host.endswith(".cdn-apple.com")
            or host.endswith(".discord.com")
            or host.endswith(".discordapp.com")
            or host.endswith(".coinbase.com")
            or host.endswith(".clerk.com")
            or host.endswith(".clerk.dev")
        )
    )

    client_ua = ""
    client_ch_ua = ""
    client_ch_mobile = ""
    client_ch_platform = ""
    for item in items:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            ik = str(item[0]).strip().lower()
            iv = str(item[1]).strip()
            if ik == "user-agent":
                client_ua = iv.replace("HeadlessChrome/", "Chrome/")
            elif ik == "sec-ch-ua":
                client_ch_ua = iv
            elif ik == "sec-ch-ua-mobile":
                client_ch_mobile = iv
            elif ik == "sec-ch-ua-platform":
                client_ch_platform = iv

    is_safari_ua = (
        bool(client_ua)
        and "Safari/" in client_ua
        and "Chrome/" not in client_ua
        and "Chromium/" not in client_ua
        and "CriOS/" not in client_ua
        and "Edg/" not in client_ua
    )

    effective_ua = (
        client_ua
        if ((is_auth_req or is_captcha_host) and len(client_ua) >= 20)
        else _DESKTOP_CHROME_UA
    )
    target_origin = f"{parsed.scheme}://{parsed.netloc}"
    leak_fallback_origin = "https://venice.ai" if is_vn_host else target_origin

    for item in items:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        k = str(item[0]).strip()
        v = str(item[1]).strip()
        kl = k.lower()
        if (
            not k
            or kl in _RELAY_STRIP_REQ_HEADERS
            or kl in _STRIP_CH_HEADERS
            or kl.startswith(":")
        ):
            continue
        if kl == "user-agent":
            seen_ua = True
            v = effective_ua
        elif kl == "accept-language":
            seen_al = True
        elif kl in ("origin", "referer"):
            v = _rewrite_proxy_leak_header(v, target_origin, request, leak_fallback_origin)
        req_headers.append((k, v))

    if not seen_ua:
        req_headers.append(("User-Agent", effective_ua))
    if not seen_al:
        req_headers.append(("Accept-Language", "ja,en-US;q=0.9,en;q=0.8"))
    if not ((is_auth_req or is_captcha_host) and is_safari_ua):
        if is_auth_req or is_captcha_host:
            m_ver = re.search(r"(?:Chrome|Chromium)/(\d+)", effective_ua)
            c_ver = m_ver.group(1) if m_ver else "131"
            ch_ua = (
                client_ch_ua
                or f'"Google Chrome";v="{c_ver}", "Chromium";v="{c_ver}", "Not_A Brand";v="24"'
            )
            ch_mob = client_ch_mobile or (
                "?1"
                if ("Mobile" in effective_ua and "iPad" not in effective_ua)
                else "?0"
            )
            if client_ch_platform:
                ch_plat = client_ch_platform
            elif "Android" in effective_ua:
                ch_plat = '"Android"'
            elif "CrOS" in effective_ua:
                ch_plat = '"Chrome OS"'
            elif "Macintosh" in effective_ua or "Mac OS X" in effective_ua:
                ch_plat = '"macOS"'
            elif "Linux" in effective_ua:
                ch_plat = '"Linux"'
            else:
                ch_plat = '"Windows"'
            req_headers.extend(
                [
                    ("sec-ch-ua", ch_ua),
                    ("sec-ch-ua-mobile", ch_mob),
                    ("sec-ch-ua-platform", ch_plat),
                ]
            )
        else:
            req_headers.extend(
                [
                    (
                        "sec-ch-ua",
                        '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
                    ),
                    ("sec-ch-ua-mobile", "?0"),
                    ("sec-ch-ua-platform", '"Windows"'),
                ]
            )

    header_dict: dict[str, str] = {}
    cookie_parts: list[str] = []
    for k, v in req_headers:
        if k.lower() == "cookie":
            cookie_parts.append(v)
        else:
            header_dict[k] = v
    if cookie_parts:
        header_dict["Cookie"] = "; ".join(cookie_parts)

    existing_cookie_str = header_dict.get("Cookie") or ""
    has_user_auth_cookie = any(
        m in existing_cookie_str
        for m in (_VN_AUTH_COOKIE_MARKERS + _GOOGLE_AUTH_COOKIE_MARKERS)
    )
    is_vn_auth_path = is_vn_host and (
        "/v1/" in (parsed.path or "")
        or "/sign-in" in (parsed.path or "")
        or "/sign-up" in (parsed.path or "")
        or "/oauth" in (parsed.path or "")
        or "/api/user/" in (parsed.path or "")
    )
    has_non_vn_auth_hdr = (
        not is_vn_host
        and any(k.lower() in ("authorization", "x-goog-authuser") for k in header_dict)
    )
    use_ephemeral_session = (
        is_auth_req
        or is_captcha_host
        or is_vn_auth_path
        or has_non_vn_auth_hdr
    )

    return {
        "url": url,
        "parsed": parsed,
        "host": host,
        "port": port,
        "method": method,
        "header_dict": header_dict,
        "cookie_parts": cookie_parts,
        "has_user_auth_cookie": has_user_auth_cookie,
        "is_vn_host": is_vn_host,
        "is_auth_req": is_auth_req,
        "is_captcha_host": is_captcha_host,
        "is_safari_ua": is_safari_ua,
        "client_ua": client_ua,
        "use_ephemeral_session": use_ephemeral_session,
    }


@router.post("/venice/runtime/http-relay", include_in_schema=False)
async def venice_http_relay(request: Request):
    raw = await request.body()
    if len(raw) < 4:
        return Response(b"invalid frame", status_code=400)
    meta_len = struct.unpack(">I", raw[:4])[0]
    if len(raw) < 4 + meta_len:
        return Response(b"truncated frame", status_code=400)
    try:
        meta = json.loads(raw[4 : 4 + meta_len].decode("utf-8"))
    except Exception:
        return Response(b"bad json", status_code=400)

    req_body = raw[4 + meta_len :]
    try:
        ctx = _prepare_relay_context(meta, request)
    except PermissionError:
        return Response(b"unsupported port", status_code=403)
    except Exception:
        return Response(b"bad url", status_code=400)

    url = ctx["url"]
    method = ctx["method"]
    parsed = ctx["parsed"]
    host = ctx["host"]
    port = ctx["port"]
    header_dict = ctx["header_dict"]

    try:
        await _ensure_public_host(host, port)
    except Exception:
        return Response(b"blocked host", status_code=403)

    cacheable = _is_cacheable_static_asset(method, url)
    if cacheable:
        cached = _STATIC_ASSET_CACHE.get(url)
        if cached and (time.time() - cached[0]) < _STATIC_ASSET_TTL:
            _, c_status, c_text, c_headers, c_body = cached
            return _pack_relay_response(c_status, c_text, c_headers, c_body)

    ephemeral_session: StatelessCurlSession | None = None
    try:
        if StatelessCurlSession is not None:
            if ctx["use_ephemeral_session"]:
                tls_imp = "chrome131"
                if (ctx["is_auth_req"] or ctx["is_captcha_host"]) and ctx["is_safari_ua"]:
                    cua = ctx["client_ua"]
                    tls_imp = (
                        "safari18_0_ios"
                        if ("iPad" in cua or "iPhone" in cua or "Mobile" in cua)
                        else "safari18_0"
                    )
                ephemeral_session = StatelessCurlSession(
                    impersonate=tls_imp,
                    allow_redirects=False,
                    timeout=30,
                    max_clients=4,
                )
                session = ephemeral_session
            else:
                session = await _get_curl_session()
        else:
            session = None

        if session is not None:
            upstream = await session.request(
                method=method,
                url=url,
                headers=header_dict,
                data=req_body if req_body else None,
                allow_redirects=False,
                timeout=30,
            )
            status = int(upstream.status_code)
            status_text = str(getattr(upstream, "reason", "") or "OK")
            resp_body = bytes(upstream.content or b"")
            raw_multi = upstream.headers.multi_items()
        else:
            client = await _get_media_http_client()
            upstream = await client.request(
                method=method,
                url=url,
                headers=header_dict,
                content=req_body if req_body else None,
                follow_redirects=False,
            )
            status = int(upstream.status_code)
            status_text = str(upstream.reason_phrase or "OK")
            resp_body = bytes(upstream.content or b"")
            raw_multi = list(upstream.headers.multi_items())
    except Exception as exc:
        err_msg = f"upstream error: {exc}".encode("utf-8", "ignore")
        return _pack_relay_response(
            502,
            "Bad Gateway",
            [["content-type", "text/plain; charset=utf-8"]],
            err_msg,
        )
    finally:
        if ephemeral_session is not None:
            try:
                await ephemeral_session.close()
            except Exception:
                pass

    out_headers: list[list[str]] = []
    has_set_cookie = False
    for k, v in raw_multi:
        kl = k.lower()
        if kl in _RELAY_STRIP_RESP_HEADERS or kl.startswith(":"):
            continue
        if kl == "set-cookie":
            has_set_cookie = True
            v = _normalize_set_cookie_header(v)
        out_headers.append([k, v])

    if (ctx["is_vn_host"] or ctx["is_auth_req"] or ctx["is_captcha_host"]) and status == 200 and resp_body:
        resp_body = _maybe_patch_venice_payload(parsed, out_headers, resp_body)

    if (
        cacheable
        and not has_set_cookie
        and not ctx["cookie_parts"]
        and not ctx["has_user_auth_cookie"]
        and not ctx["use_ephemeral_session"]
        and status == 200
        and 0 < len(resp_body) <= _STATIC_ASSET_MAX_BYTES
    ):
        if len(_STATIC_ASSET_CACHE) >= _STATIC_ASSET_MAX_ITEMS:
            oldest_key = next(iter(_STATIC_ASSET_CACHE))
            _STATIC_ASSET_CACHE.pop(oldest_key, None)
        _STATIC_ASSET_CACHE[url] = (
            time.time(),
            status,
            status_text,
            out_headers,
            resp_body,
        )

    return _pack_relay_response(status, status_text, out_headers, resp_body)


@router.post("/venice/runtime/http-stream-relay", include_in_schema=False)
async def venice_http_stream_relay(request: Request):
    raw = await request.body()
    if len(raw) < 4:
        return Response(b"invalid frame", status_code=400)
    meta_len = struct.unpack(">I", raw[:4])[0]
    if len(raw) < 4 + meta_len:
        return Response(b"truncated frame", status_code=400)
    try:
        meta = json.loads(raw[4 : 4 + meta_len].decode("utf-8"))
    except Exception:
        return Response(b"bad json", status_code=400)

    req_body = raw[4 + meta_len :]
    try:
        ctx = _prepare_relay_context(meta, request)
    except PermissionError:
        return Response(b"unsupported port", status_code=403)
    except Exception:
        return Response(b"bad url", status_code=400)

    url = ctx["url"]
    method = ctx["method"]
    host = ctx["host"]
    port = ctx["port"]
    header_dict = dict(ctx["header_dict"])
    header_dict["Accept-Encoding"] = "identity"

    try:
        await _ensure_public_host(host, port)
    except Exception:
        return Response(b"blocked host", status_code=403)

    def _build_out_headers(raw_multi):
        out_headers: list[list[str]] = []
        for k, v in raw_multi:
            kl = k.lower()
            if kl in _RELAY_STRIP_RESP_HEADERS or kl.startswith(":"):
                continue
            if kl == "set-cookie":
                v = _normalize_set_cookie_header(v)
            out_headers.append([k, v])
        return out_headers

    async def _stream_generator():
        sent_meta = False
        ephemeral_session: StatelessCurlSession | None = None
        try:
            session = None
            if StatelessCurlSession is not None and hasattr(StatelessCurlSession, "stream"):
                if ctx["use_ephemeral_session"]:
                    ephemeral_session = StatelessCurlSession(
                        impersonate="chrome131",
                        allow_redirects=False,
                        timeout=180,
                        max_clients=4,
                    )
                    session = ephemeral_session
                else:
                    session = await _get_curl_session()

            if session is not None and hasattr(session, "stream"):
                async with session.stream(
                    method=method,
                    url=url,
                    headers=header_dict,
                    data=req_body if req_body else None,
                    allow_redirects=False,
                    timeout=180,
                ) as upstream:
                    status = int(upstream.status_code)
                    status_text = str(getattr(upstream, "reason", "") or "OK")
                    out_headers = _build_out_headers(upstream.headers.multi_items())
                    yield _pack_relay_meta(status, status_text, out_headers)
                    sent_meta = True
                    aiter = getattr(upstream, "aiter_content", None) or getattr(upstream, "aiter_chunks", None)
                    if aiter is not None:
                        async for chunk in aiter():
                            if chunk:
                                yield chunk
                    else:
                        data = await upstream.acontent()
                        if data:
                            yield bytes(data)
            else:
                client = await _get_stream_http_client()
                async with client.stream(
                    method=method,
                    url=url,
                    headers=header_dict,
                    content=req_body if req_body else None,
                ) as upstream:
                    status = int(upstream.status_code)
                    status_text = str(upstream.reason_phrase or "OK")
                    out_headers = _build_out_headers(list(upstream.headers.multi_items()))
                    yield _pack_relay_meta(status, status_text, out_headers)
                    sent_meta = True
                    async for chunk in upstream.aiter_raw(4096):
                        if chunk:
                            yield chunk
        except Exception as exc:
            if not sent_meta:
                err_msg = f"stream upstream error: {exc}".encode("utf-8", "ignore")
                yield _pack_relay_meta(
                    502, "Bad Gateway", [["content-type", "text/plain; charset=utf-8"]]
                ) + err_msg
        finally:
            if ephemeral_session is not None:
                try:
                    await ephemeral_session.close()
                except Exception:
                    pass

    return StreamingResponse(
        _stream_generator(),
        media_type="application/octet-stream",
        headers={
            "Cache-Control": "private, no-store, no-cache, must-revalidate",
            "X-Accel-Buffering": "no",
            "Vary": "*",
        },
    )


WISP_BUFFER = 4096
WISP_REPLENISH = 2048
WISP_MAX_STREAMS = 128
WISP_CONNECT_TIMEOUT = 12.0
WISP_IDLE_TIMEOUT = 900.0


def _wisp_packet(kind: int, stream_id: int, payload: bytes = b"") -> bytes:
    return struct.pack("<BI", kind, stream_id) + payload


def _wisp_info() -> bytes:
    return _wisp_packet(0x05, 0, bytes((2, 1)))


def _wisp_continue(stream_id: int, remaining_packets: int) -> bytes:
    return _wisp_packet(0x03, stream_id, struct.pack("<I", max(1, remaining_packets)))


def _wisp_close(stream_id: int, reason: int) -> bytes:
    return _wisp_packet(0x04, stream_id, bytes((reason & 0xFF,)))


def _wisp_extensions(payload: bytes) -> set[int]:
    extensions: set[int] = set()
    if len(payload) < 2:
        return extensions
    pos = 2
    while pos + 5 <= len(payload):
        ext_id = payload[pos]
        size = struct.unpack_from("<I", payload, pos + 1)[0]
        pos += 5
        if size > len(payload) - pos:
            break
        extensions.add(ext_id)
        pos += size
    return extensions


async def _public_tcp(hostname: str, port: int, use_tls: bool = False):
    await _ensure_public_host(hostname, port)
    loop = asyncio.get_running_loop()
    infos = await loop.run_in_executor(
        None, lambda: socket.getaddrinfo(hostname, port, 0, socket.SOCK_STREAM)
    )
    infos.sort(key=lambda item: 0 if item[0] == socket.AF_INET else 1)
    seen = set()
    last_error = None
    ssl_ctx = ssl.create_default_context() if use_tls else None
    for family, _, proto, _, sockaddr in infos:
        ip_text = sockaddr[0]
        key = (family, ip_text, sockaddr[1])
        if key in seen:
            continue
        seen.add(key)
        try:
            ip = ipaddress.ip_address(ip_text)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_multicast
            ):
                continue
        except ValueError:
            continue
        try:
            conn_kwargs = {"family": family, "proto": proto}
            if use_tls:
                conn_kwargs["ssl"] = ssl_ctx
                conn_kwargs["server_hostname"] = hostname
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(ip_text, sockaddr[1], **conn_kwargs),
                WISP_CONNECT_TIMEOUT,
            )
            try:
                sock = writer.get_extra_info("socket")
                if sock is not None:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            except Exception:
                pass
            return reader, writer
        except Exception as exc:
            last_error = exc
    raise last_error or OSError("no public destination")


async def _venice_wisp_endpoint(websocket: WebSocket):
    requested = list(websocket.scope.get("subprotocols", []) or [])
    v2 = bool(requested)
    try:
        await websocket.accept(subprotocol=requested[0] if requested else None)
    except Exception:
        return

    streams: dict[int, asyncio.StreamWriter] = {}
    tasks: dict[int, asyncio.Task] = {}
    pending_queues: dict[int, list[bytes]] = {}
    extensions: set[int] = set()
    alive = True

    async def send_packet(data: bytes) -> bool:
        nonlocal alive
        if not alive:
            return False
        try:
            await websocket.send_bytes(data)
            return True
        except Exception:
            alive = False
            return False

    async def close_stream(stream_id: int, reason: int = 2, notify: bool = True):
        pending_queues.pop(stream_id, None)
        writer = streams.pop(stream_id, None)
        task = tasks.pop(stream_id, None)
        if task and task is not asyncio.current_task():
            task.cancel()
        if writer:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
        if notify:
            await send_packet(_wisp_close(stream_id, reason))

    async def pump(stream_id: int, reader: asyncio.StreamReader):
        try:
            while alive:
                data = await asyncio.wait_for(reader.read(64 * 1024), WISP_IDLE_TIMEOUT)
                if not data:
                    await send_packet(_wisp_close(stream_id, 2))
                    break
                if not await send_packet(_wisp_packet(0x02, stream_id, data)):
                    break
        except Exception:
            await send_packet(_wisp_close(stream_id, 0x03))
        finally:
            pending_queues.pop(stream_id, None)
            writer = streams.pop(stream_id, None)
            tasks.pop(stream_id, None)
            if writer:
                try:
                    writer.close()
                    await writer.wait_closed()
                except Exception:
                    pass

    try:
        if v2:
            await send_packet(_wisp_info())
            while True:
                message = await websocket.receive()
                if message.get("type") == "websocket.disconnect":
                    return
                raw = message.get("bytes") or b""
                if len(raw) < 5:
                    continue
                kind = raw[0]
                stream_id = struct.unpack_from("<I", raw, 1)[0]
                payload = raw[5:]
                if stream_id != 0:
                    await send_packet(_wisp_close(stream_id, 0x41))
                    continue
                if kind == 0x05:
                    if len(payload) < 2 or payload[0] != 2:
                        await send_packet(_wisp_close(0, 0x04))
                        return
                    extensions = _wisp_extensions(payload)
                    break
                if kind == 0x03:
                    v2 = False
                    break
                if kind == 0x04:
                    return
                await send_packet(_wisp_close(0, 0x04))
                return

        await send_packet(_wisp_continue(0, WISP_BUFFER))
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            raw = message.get("bytes")
            if not raw or len(raw) < 5:
                continue
            kind = raw[0]
            stream_id = struct.unpack_from("<I", raw, 1)[0]
            payload = raw[5:]
            if kind == 0x01:
                if (
                    stream_id == 0
                    or stream_id in streams
                    or stream_id in pending_queues
                    or len(streams) + len(pending_queues) >= WISP_MAX_STREAMS
                    or len(payload) < 3
                ):
                    await send_packet(_wisp_close(stream_id, 0x41))
                    continue
                stream_type = payload[0]
                port = struct.unpack_from("<H", payload, 1)[0]
                try:
                    host = (
                        payload[3:]
                        .decode("utf-8", "strict")
                        .strip()
                        .rstrip(".")
                        .lower()
                    )
                except UnicodeDecodeError:
                    await send_packet(_wisp_close(stream_id, 0x41))
                    continue
                if (
                    stream_type != 1
                    or not host
                    or len(host) > 253
                    or not (1 <= port <= 65535)
                    or any(c.isspace() for c in host)
                ):
                    await send_packet(_wisp_close(stream_id, 0x41))
                    continue

                pending_queues[stream_id] = []

                async def open_one(sid=stream_id, hostname=host, dst_port=port):
                    try:
                        reader, writer = await _public_tcp(hostname, dst_port)
                        buf = pending_queues.pop(sid, None)
                        if buf is None:
                            writer.close()
                            try:
                                await writer.wait_closed()
                            except Exception:
                                pass
                            return
                        streams[sid] = writer
                        if v2 and 0x05 in extensions:
                            await send_packet(_wisp_continue(sid, WISP_BUFFER))
                        if buf:
                            for chunk in buf:
                                writer.write(chunk)
                            await writer.drain()
                            await send_packet(_wisp_continue(sid, WISP_REPLENISH))
                        tasks[sid] = asyncio.create_task(pump(sid, reader))
                    except Exception:
                        pending_queues.pop(sid, None)
                        await send_packet(_wisp_close(sid, 0x03))

                tasks[stream_id] = asyncio.create_task(open_one())
            elif kind == 0x02:
                writer = streams.get(stream_id)
                if writer is not None:
                    try:
                        if payload:
                            writer.write(payload)
                            await writer.drain()
                            await send_packet(_wisp_continue(stream_id, WISP_REPLENISH))
                    except Exception:
                        await close_stream(stream_id, 0x03)
                elif stream_id in pending_queues:
                    if payload:
                        pending_queues[stream_id].append(payload)
            elif kind == 0x04:
                await close_stream(stream_id, 0x02)
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    finally:
        pending_queues.clear()
        for task in list(tasks.values()):
            if task is not asyncio.current_task():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks.values(), return_exceptions=True)
        for writer in list(streams.values()):
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
        try:
            await websocket.close()
        except Exception:
            pass


def _ws_build_client_frame(opcode: int, payload: bytes) -> bytes:
    mask_key = os.urandom(4)
    length = len(payload)
    header = bytearray([0x80 | (opcode & 0x0F)])
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    header.extend(mask_key)
    masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
    return bytes(header) + masked


async def _ws_read_server_frame(
    reader: asyncio.StreamReader,
) -> tuple[bool, int, bytes]:
    hdr = await asyncio.wait_for(reader.readexactly(2), WISP_IDLE_TIMEOUT)
    fin = bool(hdr[0] & 0x80)
    opcode = hdr[0] & 0x0F
    masked = bool(hdr[1] & 0x80)
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    if length > 32 * 1024 * 1024:
        raise ValueError("ws frame too large")
    mask_key = await reader.readexactly(4) if masked else b""
    data = await reader.readexactly(length) if length else b""
    if masked:
        data = bytes(b ^ mask_key[i & 3] for i, b in enumerate(data))
    return fin, opcode, data


@router.websocket("/venice/runtime/ws-relay")
async def venice_ws_relay(websocket: WebSocket):
    try:
        await websocket.accept()
    except Exception:
        return

    up_writer: asyncio.StreamWriter | None = None
    pump_task: asyncio.Task | None = None
    bridge_task: asyncio.Task | None = None
    try:
        init_msg = await asyncio.wait_for(websocket.receive(), 15.0)
        if init_msg.get("type") == "websocket.disconnect":
            return
        init_raw = init_msg.get("text") or ""
        if not init_raw:
            return
        cfg = json.loads(init_raw)
        raw_url = str(cfg.get("url") or "").strip()
        protocols = cfg.get("protocols") or []
        req_headers = cfg.get("headers") or []

        parsed = urlparse(raw_url)
        if (
            parsed.scheme not in ("ws", "wss")
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            await websocket.send_text(
                json.dumps({"type": "error", "error": "invalid ws url"})
            )
            return
        use_tls = parsed.scheme == "wss"
        host = parsed.hostname.lower().rstrip(".")
        port = parsed.port or (443 if use_tls else 80)
        if port not in (80, 443):
            await websocket.send_text(
                json.dumps({"type": "error", "error": "unsupported ws port"})
            )
            return

        up_reader, up_writer = await _public_tcp(host, port, use_tls=use_tls)

        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        expected_accept = base64.b64encode(
            hashlib.sha1(
                (ws_key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")
            ).digest()
        ).decode("ascii")

        path_q = parsed.path or "/"
        if parsed.query:
            path_q += "?" + parsed.query
        if "\r" in path_q or "\n" in path_q or "\r" in host or "\n" in host:
            await websocket.send_text(
                json.dumps({"type": "error", "error": "invalid ws path"})
            )
            return
        host_hdr = host if port in (80, 443) else f"{host}:{port}"
        lines = [
            f"GET {path_q} HTTP/1.1",
            f"Host: {host_hdr}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {ws_key}",
            "Sec-WebSocket-Version: 13",
        ]
        if isinstance(protocols, list) and protocols:
            clean_p = [
                str(p).strip()
                for p in protocols
                if str(p).strip() and "\r" not in str(p) and "\n" not in str(p)
            ]
            if clean_p:
                lines.append("Sec-WebSocket-Protocol: " + ", ".join(clean_p))

        has_origin = False
        has_ua = False
        for item in req_headers if isinstance(req_headers, list) else []:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            hk = str(item[0]).strip()
            hv = str(item[1]).strip()
            hkl = hk.lower()
            if (
                not hk
                or not hv
                or "\r" in hk
                or "\n" in hk
                or "\r" in hv
                or "\n" in hv
                or hkl
                in (
                    "host",
                    "connection",
                    "upgrade",
                    "sec-websocket-key",
                    "sec-websocket-version",
                    "sec-websocket-extensions",
                    "sec-websocket-protocol",
                    "content-length",
                )
            ):
                continue
            if hkl == "origin":
                has_origin = True
                if hv.lower() == "null":
                    hv = "https://venice.ai"
            elif hkl == "user-agent":
                has_ua = True
            lines.append(f"{hk}: {hv}")
        if not has_origin:
            lines.append("Origin: https://venice.ai")
        if not has_ua:
            lines.append(f"User-Agent: {_DESKTOP_CHROME_UA}")
        lines.extend(["", ""])

        up_writer.write("\r\n".join(lines).encode("latin-1"))
        await up_writer.drain()

        raw_http = b""
        while b"\r\n\r\n" not in raw_http:
            chunk = await asyncio.wait_for(up_reader.read(4096), 12.0)
            if not chunk:
                raise ConnectionError("upstream closed during ws handshake")
            raw_http += chunk
            if len(raw_http) > 65536:
                raise ValueError("ws handshake header too large")

        hdr_blob, leftover = raw_http.split(b"\r\n\r\n", 1)
        hdr_lines = hdr_blob.decode("latin-1").split("\r\n")
        status_line = hdr_lines[0] if hdr_lines else ""
        if " 101 " not in status_line:
            await websocket.send_text(
                json.dumps({"type": "error", "error": f"ws status {status_line}"})
            )
            return
        resp_hdrs: dict[str, str] = {}
        for hl in hdr_lines[1:]:
            if ":" in hl:
                rk, rv = hl.split(":", 1)
                resp_hdrs[rk.strip().lower()] = rv.strip()
        if resp_hdrs.get("sec-websocket-accept", "") != expected_accept:
            await websocket.send_text(
                json.dumps({"type": "error", "error": "invalid ws accept"})
            )
            return

        if leftover:
            buf_reader = asyncio.StreamReader()
            buf_reader.feed_data(leftover)

            async def _bridge_reader():
                try:
                    while True:
                        d = await up_reader.read(64 * 1024)
                        if not d:
                            buf_reader.feed_eof()
                            break
                        buf_reader.feed_data(d)
                except Exception:
                    buf_reader.feed_eof()

            bridge_task = asyncio.create_task(_bridge_reader())
            frame_reader = buf_reader
        else:
            frame_reader = up_reader

        await websocket.send_text(
            json.dumps(
                {
                    "type": "open",
                    "protocol": resp_hdrs.get("sec-websocket-protocol", ""),
                    "extensions": resp_hdrs.get("sec-websocket-extensions", ""),
                }
            )
        )

        async def pump_upstream():
            frag_opcode = 0
            frag_chunks: list[bytes] = []
            try:
                while True:
                    fin, opcode, data = await _ws_read_server_frame(frame_reader)
                    if opcode == 0x8:
                        code = 1000
                        reason = ""
                        if len(data) >= 2:
                            code = struct.unpack("!H", data[:2])[0]
                            reason = data[2:].decode("utf-8", "ignore")
                        await websocket.send_text(
                            json.dumps({"type": "close", "code": code, "reason": reason})
                        )
                        break
                    if opcode == 0x9:
                        up_writer.write(_ws_build_client_frame(0xA, data))
                        await up_writer.drain()
                        continue
                    if opcode == 0xA:
                        continue
                    if opcode in (0x1, 0x2):
                        if fin and not frag_chunks:
                            if opcode == 0x1:
                                await websocket.send_text(
                                    json.dumps(
                                        {
                                            "type": "text",
                                            "data": data.decode("utf-8", "replace"),
                                        }
                                    )
                                )
                            else:
                                await websocket.send_bytes(data)
                        else:
                            frag_opcode = opcode
                            frag_chunks = [data]
                    elif opcode == 0x0:
                        frag_chunks.append(data)
                        if fin:
                            full = b"".join(frag_chunks)
                            op = frag_opcode
                            frag_chunks = []
                            if op == 0x1:
                                await websocket.send_text(
                                    json.dumps(
                                        {
                                            "type": "text",
                                            "data": full.decode("utf-8", "replace"),
                                        }
                                    )
                                )
                            else:
                                await websocket.send_bytes(full)
            except Exception:
                try:
                    await websocket.send_text(
                        json.dumps(
                            {"type": "close", "code": 1006, "reason": "upstream closed"}
                        )
                    )
                except Exception:
                    pass

        pump_task = asyncio.create_task(pump_upstream())

        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                up_writer.write(_ws_build_client_frame(0x2, msg["bytes"]))
                await up_writer.drain()
            elif msg.get("text") is not None:
                t_raw = msg["text"]
                try:
                    ctrl = json.loads(t_raw)
                    if isinstance(ctrl, dict) and ctrl.get("__vn_ws_ctrl") == "close":
                        c_code = int(ctrl.get("code") or 1000)
                        c_reason = str(ctrl.get("reason") or "").encode("utf-8")[:123]
                        up_writer.write(
                            _ws_build_client_frame(
                                0x8, struct.pack("!H", c_code) + c_reason
                            )
                        )
                        await up_writer.drain()
                        break
                    if isinstance(ctrl, dict) and ctrl.get("__vn_ws_ctrl") == "text":
                        up_writer.write(
                            _ws_build_client_frame(
                                0x1, str(ctrl.get("data") or "").encode("utf-8")
                            )
                        )
                        await up_writer.drain()
                        continue
                except Exception:
                    pass
                up_writer.write(_ws_build_client_frame(0x1, t_raw.encode("utf-8")))
                await up_writer.drain()
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    except Exception as exc:
        try:
            await websocket.send_text(json.dumps({"type": "error", "error": str(exc)}))
        except Exception:
            pass
    finally:
        if bridge_task is not None and not bridge_task.done():
            bridge_task.cancel()
        if pump_task is not None and not pump_task.done():
            pump_task.cancel()
        if up_writer is not None:
            try:
                up_writer.close()
                await up_writer.wait_closed()
            except Exception:
                pass
        try:
            await websocket.close()
        except Exception:
            pass


@router.websocket("/wisp-venice/")
async def wisp_venice_route(websocket: WebSocket):
    await _venice_wisp_endpoint(websocket)


@router.websocket("/venice/wisp/")
async def venice_wisp_route(websocket: WebSocket):
    await _venice_wisp_endpoint(websocket)


@router.get("/venice/google-login", include_in_schema=False)
async def venice_google_login(request: Request):
    target = request.query_params.get("url", GOOGLE_LOGIN)
    try:
        parsed = urlparse(target)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            host not in {"accounts.google.com", "google.com", "www.google.com"}
            and not host.endswith(".google.com")
        ):
            return Response("invalid google auth target", status_code=400)
        clean = urlunparse(
            (
                parsed.scheme or "https",
                parsed.netloc,
                parsed.path or "/",
                "",
                parsed.query,
                "",
            )
        )
        return RedirectResponse(
            "/venice/?q=" + quote(clean, safe=""),
            status_code=302,
            headers={"Cache-Control": "no-store"},
        )
    except Exception:
        return Response("invalid google auth target", status_code=400)


def _hostname(value: str) -> str:
    try:
        return (urlparse(value).hostname or "").lower().rstrip(".")
    except Exception:
        return ""


def _is_official_venice_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except Exception:
        return False
    h = _hostname(value)
    return (
        parsed.scheme == "https"
        and parsed.port in (None, 443)
        and not parsed.username
        and not parsed.password
        and (h in VENICE_HOSTS or h.endswith(".venice.ai"))
    )


def _is_auth_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except Exception:
        return False
    return (
        parsed.scheme == "https"
        and parsed.port in (None, 443)
        and not parsed.username
        and not parsed.password
        and _hostname(value) in AUTH_HOSTS
    )


def _canonical_official_url(value: str) -> str:
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port
    netloc = host
    if port is not None:
        netloc += f":{port}"
    return urlunparse(
        (
            "https",
            netloc,
            parsed.path or "/",
            parsed.params,
            parsed.query,
            parsed.fragment,
        )
    )


def _target_from_input(raw: str) -> str:
    value = (raw or "").strip()
    if len(value) > 2048:
        value = value[:2048]
    if not value:
        return VENICE_HOME

    candidate = value
    lower = candidate.lower()
    if lower.startswith(
        (
            "http://venice.ai/",
            "http://www.venice.ai/",
            "http://outerface.venice.ai/",
            "http://clerk.venice.ai/",
            "http://accounts.venice.ai/",
            "http://docs.venice.ai/",
            "http://accounts.google.com/",
            "http://appleid.apple.com/",
            "http://discord.com/",
        )
    ):
        candidate = "https://" + candidate[7:]
    if lower.startswith(
        (
            "venice.ai",
            "www.venice.ai",
            "outerface.venice.ai",
            "clerk.venice.ai",
            "accounts.venice.ai",
            "docs.venice.ai",
            "accounts.google.com",
            "appleid.apple.com",
            "discord.com",
        )
    ):
        candidate = "https://" + candidate
    elif candidate.startswith("/"):
        candidate = "https://venice.ai" + candidate

    if _is_official_venice_url(candidate) or _is_auth_url(candidate):
        return _canonical_official_url(candidate)

    return VENICE_HOME


def _js_literal(value: str) -> str:
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


_SHELL_HTML_TEMPLATE = r"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="theme-color" content="#0d0d0d">
<meta name="color-scheme" content="dark">
<title>Venice.ai</title>
<style>
:root{--bg:#0d0d0d;--surface:#18181b;--border:#27272a;--text:#f4f4f5;--muted:#a1a1aa}
*{box-sizing:border-box;touch-action:manipulation}
html,body{margin:0;width:100%;height:100%;overflow:hidden;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;touch-action:manipulation}
.stage{position:fixed;inset:0;width:100%;height:100%;background:var(--bg);touch-action:manipulation}
#frame{position:fixed;inset:0;display:block;width:100%;height:100%;border:0;background:var(--bg);touch-action:manipulation}
.hidden{display:none}
.cover{position:fixed;inset:0;z-index:5;display:grid;place-items:center;padding:32px;background:var(--bg);color:var(--muted);font-size:13px;text-align:center}
.cover.hidden{display:none}
.help{position:fixed;z-index:80;left:10px;right:10px;bottom:10px;display:none;padding:10px 12px;border:1px solid var(--border);border-radius:8px;background:var(--surface);color:var(--text);font-size:12px;box-shadow:0 12px 34px rgba(0,0,0,.5)}
.help.show{display:block}
.auth-modal{position:fixed;inset:0;z-index:60;display:none;align-items:center;justify-content:center;background:rgba(0,0,0,.72);padding:16px}
.auth-modal.open{display:flex}
.auth-sheet{width:min(520px,100%);height:min(700px,92vh);display:flex;flex-direction:column;background:var(--surface);border:1px solid var(--border);border-radius:14px;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,.65)}
.auth-bar{height:44px;display:flex;align-items:center;justify-content:space-between;padding:0 14px;border-bottom:1px solid var(--border);font-size:12px;color:var(--muted)}
.auth-close{background:#27272a;color:var(--text);border:1px solid var(--border);border-radius:6px;padding:4px 10px;font-size:12px;cursor:pointer}
.auth-frame{flex:1;width:100%;border:0;background:#fff}
</style>
</head>
<body>
<main class="stage">
  <div class="cover" id="cover">Venice.aiを読み込んでいます…</div>
  <iframe id="frame" title="Venice.ai"
    allow="autoplay; camera; microphone; display-capture; clipboard-read; clipboard-write; encrypted-media; fullscreen; picture-in-picture"
    referrerpolicy="strict-origin-when-cross-origin"></iframe>
</main>
<div class="auth-modal" id="authModal" aria-hidden="true">
  <div class="auth-sheet">
    <div class="auth-bar">
      <span id="authOrigin">認証ウィンドウ</span>
      <button class="auth-close" id="authClose" type="button">閉じる</button>
    </div>
    <iframe class="auth-frame" id="authFrame" title="Auth"></iframe>
  </div>
</div>
<div class="help" id="help"></div>

<script src="/venice/runtime/scramjet.js?v=__RUNTIME_REV__"></script>
<script src="/venice/runtime/controller.api.js?v=__RUNTIME_REV__"></script>
<script src="/scramjet/scramjet-utils.js?v=__UTILS_VERSION__"></script>
<script>
(() => {
  "use strict";

  const HOME = __HOME_JS__;
  const LOGIN = __LOGIN_JS__;
  const INITIAL = __INITIAL_JS__;
  const WISP_OVERRIDE = __WISP_OVERRIDE_JS__;
  const SW = "/venice/sw.js?v=__RUNTIME_REV__";
  const SW_SCOPE = "/venice/";
  const PREFIX = "/venice/~/sj/";
  const WISP_PATH = "/wisp-venice/";
  const WS_RELAY_PATH = "/venice/runtime/ws-relay";
  const RELAY_ENDPOINT = "/venice/runtime/http-relay";
  const STREAM_RELAY_ENDPOINT = "/venice/runtime/http-stream-relay";
  const IMAGE_RELAY_ENDPOINT = "/venice/runtime/image-relay";
  const STATIC_CACHE_NAME = "vn-static-v1";
  const MEDIA_CACHE_NAME = "vn-media-v1";
  const VENICE_HOSTS = new Set([
    "venice.ai","www.venice.ai","outerface.venice.ai","api.venice.ai",
    "cdn.venice.ai","media.venice.ai","docs.venice.ai",
    "clerk.venice.ai","accounts.venice.ai","veniceai-status.com","www.veniceai-status.com"
  ]);
  const AUTH_HOSTS = new Set([
    "clerk.venice.ai","accounts.venice.ai","api.clerk.com",
    "accounts.google.com","accounts.youtube.com","myaccount.google.com","appleid.apple.com",
    "discord.com","ptb.discord.com","canary.discord.com",
    "login.coinbase.com","www.coinbase.com","verify.walletconnect.org","verify.walletconnect.com"
  ]);
  const VN_PURE_IMAGE_SUFFIXES = [
    "media.venice.ai","images.clerk.dev","img.clerk.com","assets.basehub.com",
    "googleusercontent.com","lh3.googleusercontent.com","cdn.discordapp.com"
  ];
  const VN_MIXED_STATIC_SUFFIXES = [
    "cdn.venice.ai","venice.ai","www.venice.ai",
    "fonts.gstatic.com","www.gstatic.com","gstatic.com","fonts.googleapis.com"
  ];
  const VN_IMAGE_SUFFIXES = VN_PURE_IMAGE_SUFFIXES.concat(VN_MIXED_STATIC_SUFFIXES);
  const SESSION_KEY = "vn.target.v1";
  const SW_GUARD = "vn.sw-reload.v1";
  const MAX_RECOVERY = 3;
  const CONTROL_WAIT = 12000;
  const HEALTH_DELAY = 25000;
  const DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";

  let controller = null;
  let frame = null;
  let transport = null;
  let transportName = "";
  let registration = null;
  let recovery = 0;
  let healthTimer = 0;
  let recoveryTimer = 0;
  let keepaliveTimer = 0;
  let pollTimer = 0;
  let ready = false;
  let navigationToken = 0;
  let lastUrl = INITIAL;
  let lastTitle = "";

  const $ = (id) => document.getElementById(id);
  const cover = $("cover");
  const help = $("help");
  const frameEl = $("frame");
  const authModal = $("authModal");
  const authFrame = $("authFrame");
  const authOrigin = $("authOrigin");
  const authClose = $("authClose");

  function closeAuthModal() {
    if (!authModal) return;
    authModal.classList.remove("open");
    authModal.setAttribute("aria-hidden", "true");
    if (authFrame) {
      try { authFrame.__vn_modal_opener = null; } catch (_) {}
      try { authFrame.__vn_modal_close = null; } catch (_) {}
      authFrame.src = "about:blank";
    }
  }
  if (authClose) authClose.addEventListener("click", closeAuthModal);

  window.__vn_openModalPopup = (urlStr, _name, openerWin) => {
    try {
      if (!authModal || !authFrame) return null;
      const targetStr = String(urlStr || "");
      let label = "認証ウィンドウ";
      try {
        const u = new URL(targetStr, location.origin);
        const m = u.pathname.match(/\/venice\/~\/sj\/(?:[^/]+\/)*(https?(?:%3A|:).*)$/i);
        const real = m ? new URL(decodeURIComponent(m[1])) : u;
        label = real.hostname || label;
      } catch (_) {}
      if (authOrigin) authOrigin.textContent = label;
      authFrame.__vn_modal_opener = openerWin || frameEl.contentWindow;
      authFrame.__vn_modal_close = closeAuthModal;
      authModal.classList.add("open");
      authModal.setAttribute("aria-hidden", "false");
      authFrame.src = targetStr;
      return authFrame.contentWindow;
    } catch (_) {
      return null;
    }
  };

  function fail(msg, error) {
    console.error("[Venice]", msg, error);
  }

  async function withTimeout(promise, ms, label) {
    let timer = 0;
    try {
      return await Promise.race([
        Promise.resolve(promise),
        new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error(label + " timed out after " + ms + "ms")), ms);
        }),
      ]);
    } finally {
      clearTimeout(timer);
    }
  }

  function notify(text, ms = 8500) {
    if (!help) return;
    help.textContent = String(text);
    help.classList.add("show");
    clearTimeout(notify.timer);
    notify.timer = setTimeout(() => help.classList.remove("show"), ms);
  }

  function wispUrl() {
    if (WISP_OVERRIDE) {
      try {
        const u = new URL(WISP_OVERRIDE, location.href);
        if (u.protocol === "ws:" || u.protocol === "wss:") return u.href;
      } catch (error) {
        console.warn("[Venice] invalid SCRAMJET_WISP_URL override", error);
      }
    }
    return (location.protocol === "https:" ? "wss://" : "ws://") + location.host + WISP_PATH;
  }

  function wsRelayUrl() {
    return (location.protocol === "https:" ? "wss://" : "ws://") + location.host + WS_RELAY_PATH;
  }

  function remember(url) {
    if (!url) return;
    const s = String(url);
    lastUrl = s;
    if (isExternalAuthTarget(s)) return;
    try { sessionStorage.setItem(SESSION_KEY, s); } catch (error) { console.debug("[Venice] sessionStorage write", error); }
    try { localStorage.setItem(SESSION_KEY, s); } catch (error) { console.debug("[Venice] localStorage write", error); }
  }

  function restore() {
    try {
      const params = new URLSearchParams(location.search);
      if (params.get("q")) return INITIAL;
      const saved = sessionStorage.getItem(SESSION_KEY) || localStorage.getItem(SESSION_KEY);
      if (saved && !isExternalAuthTarget(saved)) return saved;
      return INITIAL;
    } catch (error) {
      console.debug("[Venice] storage read", error);
      return INITIAL;
    }
  }

  function normalize(raw) {
    let value = String(raw || "").trim();
    if (value.length > 2048) value = value.slice(0, 2048);
    if (!value) return HOME;

    let candidate = value;
    const bareOfficial = /^(?:venice\.ai|www\.venice\.ai|outerface\.venice\.ai|clerk\.venice\.ai|accounts\.venice\.ai|docs\.venice\.ai|accounts\.google\.com|appleid\.apple\.com|discord\.com)(?:\/|$)/i;
    if (bareOfficial.test(candidate)) candidate = "https://" + candidate;
    else if (candidate.startsWith("/")) candidate = "https://venice.ai" + candidate;

    try {
      const u = new URL(candidate);
      const host = (u.hostname || "").toLowerCase().replace(/\.$/, "");
      const allowed =
        VENICE_HOSTS.has(host) ||
        AUTH_HOSTS.has(host) ||
        host.endsWith(".venice.ai");
      if (allowed && (u.protocol === "http:" || u.protocol === "https:")) {
        if (u.username || u.password || (u.port && u.port !== "443")) throw new Error("unsafe URL authority");
        u.protocol = "https:";
        return u.href;
      }
    } catch (_) {}
    return HOME;
  }

  function cleanTargetUrl(rawUrl) {
    if (!rawUrl || typeof rawUrl !== "string") return "";
    try {
      const u = new URL(rawUrl);
      if (u.protocol !== "http:" && u.protocol !== "https:") return "";
      for (const k of [...u.searchParams.keys()]) {
        if (k.startsWith("$")) u.searchParams.delete(k);
      }
      return u.href;
    } catch (_) {
      return "";
    }
  }

  function observeUrl(url) {
    const cleaned = cleanTargetUrl(url);
    if (!cleaned) return;
    if (cleaned !== lastUrl) {
      lastUrl = cleaned;
      remember(cleaned);
      ensureVnExperience();
    }
  }

  function isExternalAuthTarget(urlStr) {
    if (!urlStr) return false;
    try {
      const h = new URL(urlStr).hostname.toLowerCase().replace(/\.$/, "");
      if (VENICE_HOSTS.has(h) || h.endsWith(".venice.ai")) {
        return false;
      }
      return (
        AUTH_HOSTS.has(h) || h.endsWith(".google.com") || h.endsWith(".gstatic.com") ||
        h === "recaptcha.net" || h.endsWith(".recaptcha.net") ||
        h === "hcaptcha.com" || h.endsWith(".hcaptcha.com") ||
        h === "challenges.cloudflare.com" || h.endsWith(".challenges.cloudflare.com") ||
        h.endsWith(".apple.com") || h.endsWith(".cdn-apple.com") ||
        h.endsWith(".discord.com") || h.endsWith(".discordapp.com") ||
        h.endsWith(".coinbase.com") || h.endsWith(".clerk.com") || h.endsWith(".clerk.dev")
      );
    } catch (_) {
      return false;
    }
  }

  function matchSuffixList(host, suffixes) {
    const h = String(host || "").toLowerCase().replace(/\.$/, "");
    return suffixes.some(x => h === x || h.endsWith("." + x));
  }

  function isAllowedImageTarget(u) {
    if (!u || !matchSuffixList(u.hostname, VN_IMAGE_SUFFIXES)) return false;
    const h = String(u.hostname || "").toLowerCase().replace(/\.$/, "");
    const p = String(u.pathname || "");
    if (/\/(?:captcha|challenge|cdn-cgi)(\/|$)/i.test(p)) return false;
    if (/\.(js|mjs|cjs|json|lottie|css|html|wasm|m3u8|mpd|mp4|m4v|m4s|m4a|webm|mov|ts|aac|mp3|ogg|oga|wav|flac)(\?|$)/i.test(p)) return false;
    if (matchSuffixList(h, VN_PURE_IMAGE_SUFFIXES)) return true;
    if ((h === "venice.ai" || h === "www.venice.ai" || h === "cdn.venice.ai") && p === "/_next/image") return true;
    return /\.(png|jpe?g|gif|webp|svg|ico|avif|bmp|heic|heif|woff2?|ttf|otf)(\?|$)/i.test(p);
  }

  function isClientCacheableAsset(method, urlStr) {
    if (method !== "GET") return false;
    try {
      const u = new URL(urlStr);
      const h = u.hostname.toLowerCase().replace(/\.$/, "");
      const p = u.pathname || "";
      if (
        (h === "venice.ai" || h === "www.venice.ai" || h === "cdn.venice.ai") &&
        (p.startsWith("/_next/static/") || p.startsWith("/assets/") || p.startsWith("/fonts/")) &&
        /\.(js|mjs|css|wasm|woff2|woff|otf|ttf|svg|png|jpg|webp)$/i.test(p)
      ) return true;
      if ((h === "fonts.gstatic.com" || h === "www.gstatic.com" || h === "fonts.googleapis.com") && (p.startsWith("/s/i/") || /\.(woff2|woff|ttf|otf|svg|png|css|js)$/i.test(p))) return true;
    } catch (_) {}
    return false;
  }

  function checkTransportShortCircuit(urlStr) {
    try {
      const u = new URL(urlStr);
      const h = u.hostname.toLowerCase().replace(/\.$/, "");
      if (
        h.endsWith("doubleclick.net") || h.endsWith("googlesyndication.com") ||
        h.endsWith("googleadservices.com") || h.includes("adservice.google") ||
        h.endsWith("google-analytics.com") ||
        h === "play.google.com" || h.endsWith(".play.google.com") ||
        h === "static.cloudflareinsights.com"
      ) {
        const p = (u.pathname || "").toLowerCase();
        if (p.endsWith(".js") || p.endsWith(".mjs") || urlStr.includes("$module=module")) {
          const b = new TextEncoder().encode("export {};\n").buffer;
          return {
            body: b,
            headers: [["content-type", "application/javascript; charset=utf-8"], ["access-control-allow-origin", "*"]],
            status: 200,
            statusText: "OK",
          };
        }
        const b = new TextEncoder().encode("{}").buffer;
        return {
          body: b,
          headers: [["content-type", "application/json"], ["access-control-allow-origin", "*"]],
          status: 200,
          statusText: "OK",
        };
      }
    } catch (_) {}
    return null;
  }

  function normalizeHeadersList(headers, targetUrl = "") {
    const rawBrowserUa = String(navigator.userAgent || "").replace(/HeadlessChrome\//g, "Chrome/");
    const isAuthTarget = isExternalAuthTarget(targetUrl);
    const effectiveUa = (isAuthTarget && rawBrowserUa.length >= 20)
      ? rawBrowserUa
      : DEFAULT_UA;
    const list = Array.isArray(headers)
      ? headers.map(([k, v]) => [String(k), String(v)])
      : (headers && typeof headers === "object" ? Object.entries(headers).map(([k, v]) => [String(k), String(v)]) : []);
    const has = (name) => list.some(([k]) => k.toLowerCase() === name.toLowerCase());
    if (!has("user-agent")) {
      list.push(["User-Agent", effectiveUa]);
    } else {
      for (let i = 0; i < list.length; i++) {
        if (list[i][0].toLowerCase() === "user-agent") {
          list[i][1] = effectiveUa;
        }
      }
    }
    if (isAuthTarget && navigator.userAgentData && Array.isArray(navigator.userAgentData.brands)) {
      try {
        const chUa = navigator.userAgentData.brands
          .map((b) => `"${String(b.brand || "").replace(/"/g, '\\"')}";v="${String(b.version || "")}"`)
          .join(", ");
        if (chUa && !has("sec-ch-ua")) list.push(["sec-ch-ua", chUa]);
        if (!has("sec-ch-ua-mobile")) list.push(["sec-ch-ua-mobile", navigator.userAgentData.mobile ? "?1" : "?0"]);
        if (navigator.userAgentData.platform && !has("sec-ch-ua-platform")) {
          list.push(["sec-ch-ua-platform", `"${String(navigator.userAgentData.platform)}"`]);
        }
      } catch (_) {}
    }
    if (!has("accept-language")) {
      list.push(["Accept-Language", "ja,en-US;q=0.9,en;q=0.8"]);
    }
    return list;
  }

  function normalizeWsHeadersList(headers, targetUrl = "") {
    const rawList = normalizeHeadersList(headers, targetUrl);
    const list = [];
    let targetHost = "";
    try { targetHost = new URL(targetUrl).hostname.toLowerCase(); } catch (_) {}
    let hasOrigin = false;
    for (let i = 0; i < rawList.length; i++) {
      const k = String(rawList[i][0] || "");
      const kl = k.toLowerCase();
      let v = String(rawList[i][1] || "");
      if (kl === "cookie" && !v.trim()) continue;
      if (kl === "origin") {
        hasOrigin = true;
        if (!v || v === "null" || v.startsWith(location.origin)) {
          v = "https://venice.ai";
        }
      }
      list.push([k, v]);
    }
    if (
      !hasOrigin &&
      (targetHost === "venice.ai" || targetHost.endsWith(".venice.ai"))
    ) {
      list.push(["Origin", "https://venice.ai"]);
    }
    return list;
  }

  async function serializeRequestBody(body) {
    if (!body) return new Uint8Array(0);
    if (body instanceof Uint8Array) return body;
    if (body instanceof ArrayBuffer) return new Uint8Array(body);
    if (ArrayBuffer.isView(body)) return new Uint8Array(body.buffer, body.byteOffset, body.byteLength);
    if (typeof body === "string") return new TextEncoder().encode(body);
    if (body instanceof Blob) return new Uint8Array(await body.arrayBuffer());
    if (body instanceof ReadableStream) return new Uint8Array(await new Response(body).arrayBuffer());
    return new TextEncoder().encode(String(body));
  }

  async function syncResponseCookies(respHeaders, urlStr) {
    if (!controller) return;
    try {
      const setCookieEntries = [];
      for (const [k, v] of respHeaders) {
        if (String(k || "").toLowerCase() === "set-cookie" && v) {
          let scStr = String(v);
          if (!/^__host-/i.test(scStr.trimStart())) {
            scStr = scStr.replace(/;\s*domain=(venice\.ai|clerk\.venice\.ai|accounts\.venice\.ai|clerk\.com|google\.com|recaptcha\.net|apple\.com|discord\.com|discordapp\.com|coinbase\.com)\b/gi, (_, p, d) => p + "." + d.toLowerCase());
          }
          setCookieEntries.push({ url: urlStr, cookie: scStr });
        }
      }
      if (setCookieEntries.length > 0) {
        controller.applyCookieSyncEntries?.(setCookieEntries);
        await controller.persistCookies?.();
        await controller.propagateCookieSync?.(setCookieEntries, {});
      }
    } catch (_) {}
  }

  function decorateTransportClient(client) {
    if (!client) return client;
    if (typeof client.request === "function") {
      const origRequest = client.request.bind(client);
      client.request = async (remote, method, body, headers, signal) => {
        const urlStr = remote instanceof URL ? remote.href : String(remote || "");
        const list = normalizeHeadersList(headers, urlStr);
        return await origRequest(remote, method, body, list, signal);
      };
    }
    if (typeof client.connect === "function") {
      const origConnect = client.connect.bind(client);
      client.connect = (url, protocols, requestHeaders, onopen, onmessage, onclose, onerror) => {
        const urlStr = url instanceof URL ? url.href : String(url || "");
        const list = normalizeWsHeadersList(requestHeaders, urlStr);
        const pList = Array.isArray(protocols) ? protocols.map(String) : (protocols ? [String(protocols)] : []);
        return origConnect(url, pList, list, onopen, onmessage, onclose, onerror);
      };
    }
    return client;
  }

  async function loadTransportCtor(kind) {
    const path = kind === "libcurl"
      ? "/scramjet/libcurl/index.mjs?v=" + "__LIBCURL_VERSION__"
      : "/scramjet/epoxy/index.mjs?v=" + "__EPOXY_VERSION__";
    const mod = await import(path);
    const Ctor = mod.default ||
      mod.LibcurlClient || mod.EpoxyClient ||
      mod.LibcurlTransport?.LibcurlClient ||
      mod.EpoxyTransport?.EpoxyClient;
    if (typeof Ctor !== "function") {
      throw new Error(kind + " transport constructor not exported by " + path);
    }
    return Ctor;
  }

  class HybridTransport {
    constructor() {
      this.wispClient = null;
      this.wispPromise = null;
    }
    async init() {
      return;
    }
    async ensureWispClient() {
      if (this.wispClient) return this.wispClient;
      if (this.wispPromise) return await this.wispPromise;
      this.wispPromise = (async () => {
        for (const kind of ["libcurl", "epoxy"]) {
          try {
            const Ctor = await loadTransportCtor(kind);
            const c = decorateTransportClient(new Ctor({ wisp: wispUrl() }));
            if (typeof c.init === "function") {
              await withTimeout(Promise.resolve().then(() => c.init()), 9000, kind + " init");
            }
            this.wispClient = c;
            return c;
          } catch (e) {
            console.warn("[Venice] wisp transport init failed", kind, e);
          }
        }
        throw new Error("All Wisp transports failed");
      })();
      try {
        return await this.wispPromise;
      } finally {
        this.wispPromise = null;
      }
    }
    async request(remote, method, body, headers, signal) {
      const urlStr = remote instanceof URL ? remote.href : String(remote || "");
      const m = String(method || "GET").toUpperCase();
      const sc = checkTransportShortCircuit(urlStr);
      if (sc) return sc;
      const list = normalizeHeadersList(headers, urlStr);
      const acceptVal = (list.find(([k]) => k.toLowerCase() === "accept")?.[1] || "").toLowerCase();
      const fetchDest = (list.find(([k]) => k.toLowerCase() === "sec-fetch-dest")?.[1] || "").toLowerCase();
      const nonImageRequest = acceptVal.includes("text/html") || acceptVal.includes("application/xhtml") ||
        ["document", "iframe", "frame", "object", "embed", "script", "style", "worker", "sharedworker"].includes(fetchDest);
      if ((m === "GET" || m === "HEAD") && !nonImageRequest) {
        try {
          let u = new URL(urlStr);
          if (u.pathname === "/venice/runtime/image-relay") {
            const kv = u.searchParams.get("k");
            const uv = kv ? decodeMediaKey(kv) : u.searchParams.get("url");
            if (uv) u = new URL(uv);
          }
          if (isAllowedImageTarget(u)) {
            const relayUrl = IMAGE_RELAY_ENDPOINT + "?k=" + encodeMediaKey(u.href);
            if (m === "GET" && typeof caches !== "undefined") {
              try {
                const cache = await caches.open(MEDIA_CACHE_NAME);
                const hit = await cache.match(relayUrl);
                if (hit) {
                  return {
                    body: await hit.arrayBuffer(),
                    headers: [...hit.headers.entries()],
                    status: hit.status,
                    statusText: hit.statusText || "OK",
                  };
                }
                const r = await fetch(relayUrl, { method: "GET", credentials: "omit", signal });
                if (r.status === 200) {
                  try { await cache.put(relayUrl, r.clone()); } catch (_) {}
                }
                return {
                  body: await r.arrayBuffer(),
                  headers: [...r.headers.entries()],
                  status: r.status,
                  statusText: r.statusText || "OK",
                };
              } catch (_) {}
            }
            const r = await fetch(relayUrl, { method: m, credentials: "omit", signal });
            return {
              body: m === "HEAD" ? new ArrayBuffer(0) : await r.arrayBuffer(),
              headers: [...r.headers.entries()],
              status: r.status,
              statusText: r.statusText || "OK",
            };
          }
        } catch (_) {}
      }

      const hasCookie = list.some(([k]) => k.toLowerCase() === "cookie");
      const canClientCache = !hasCookie && isClientCacheableAsset(m, urlStr);
      if (canClientCache && typeof caches !== "undefined") {
        try {
          const cache = await caches.open(STATIC_CACHE_NAME);
          const hit = await cache.match(urlStr);
          if (hit) {
            return {
              body: await hit.arrayBuffer(),
              headers: [...hit.headers.entries()],
              status: hit.status || 200,
              statusText: "OK",
            };
          }
        } catch (_) {}
      }

      let urlPath = "";
      try { urlPath = new URL(urlStr).pathname || ""; } catch (_) {}
      const wantsStream =
        acceptVal.includes("text/event-stream") ||
        acceptVal.includes("application/x-ndjson") ||
        /\/api\/inference\/(?:chat(?:\/|$)|image_prompt_enhance_streaming|support-bot)/i.test(urlPath);

      try {
        const bodyBytes = await serializeRequestBody(body);
        const metaBytes = new TextEncoder().encode(JSON.stringify({
          url: urlStr,
          method: m,
          headers: list,
        }));
        const frameBuf = new Uint8Array(4 + metaBytes.byteLength + bodyBytes.byteLength);
        new DataView(frameBuf.buffer).setUint32(0, metaBytes.byteLength, false);
        frameBuf.set(metaBytes, 4);
        frameBuf.set(bodyBytes, 4 + metaBytes.byteLength);

        if (wantsStream) {
          const resp = await fetch(STREAM_RELAY_ENDPOINT, {
            method: "POST",
            credentials: "omit",
            cache: "no-store",
            headers: { "content-type": "application/octet-stream" },
            body: frameBuf,
            signal,
          });
          if (!resp.ok) throw new Error("HTTP stream relay status " + resp.status);
          if (resp.body && typeof resp.body.getReader === "function") {
            const reader = resp.body.getReader();
            let headBuf = new Uint8Array(0);
            let metaLen = -1;
            const appendBuf = (a, b) => {
              const out = new Uint8Array(a.byteLength + b.byteLength);
              out.set(a, 0);
              out.set(b, a.byteLength);
              return out;
            };
            while (true) {
              if (headBuf.byteLength >= 4 && metaLen < 0) {
                metaLen = new DataView(headBuf.buffer, headBuf.byteOffset, headBuf.byteLength).getUint32(0, false);
              }
              if (metaLen >= 0 && headBuf.byteLength >= 4 + metaLen) {
                break;
              }
              const { done, value } = await reader.read();
              if (done) throw new Error("HTTP stream relay truncated meta");
              if (value && value.byteLength > 0) {
                headBuf = appendBuf(headBuf, value);
              }
            }
            const metaJson = new TextDecoder().decode(headBuf.subarray(4, 4 + metaLen));
            const meta = JSON.parse(metaJson);
            const leftover = headBuf.subarray(4 + metaLen);
            const respHeaders = Array.isArray(meta.headers) ? meta.headers : [];
            const statusNum = Number(meta.status || 200);
            await syncResponseCookies(respHeaders, urlStr);
            const ct = String((respHeaders.find(([k]) => String(k || "").toLowerCase() === "content-type") || [])[1] || "").toLowerCase();
            if ((ct.includes("text/event-stream") || ct.includes("application/x-ndjson")) && m !== "HEAD" && statusNum !== 204 && statusNum !== 304) {
              let sentLeftover = false;
              const streamBody = new ReadableStream({
                start(ctrl) {
                  if (!sentLeftover && leftover.byteLength > 0) {
                    sentLeftover = true;
                    ctrl.enqueue(new Uint8Array(leftover));
                  }
                },
                async pull(ctrl) {
                  try {
                    const { done, value } = await reader.read();
                    if (done) {
                      try { ctrl.close(); } catch (_) {}
                      return;
                    }
                    if (value && value.byteLength > 0) {
                      ctrl.enqueue(value);
                    }
                  } catch (e) {
                    try { ctrl.error(e); } catch (_) {}
                  }
                },
                cancel() {
                  try { reader.cancel(); } catch (_) {}
                },
              });
              return {
                body: streamBody,
                headers: respHeaders,
                status: statusNum,
                statusText: String(meta.statusText || "OK"),
              };
            }
            const parts = leftover.byteLength > 0 ? [leftover] : [];
            let total = leftover.byteLength;
            while (true) {
              const { done, value } = await reader.read();
              if (done) break;
              if (value && value.byteLength > 0) {
                parts.push(value);
                total += value.byteLength;
              }
            }
            const merged = new Uint8Array(total);
            let off = 0;
            for (const p of parts) {
              merged.set(p, off);
              off += p.byteLength;
            }
            const outBuf = (m === "HEAD" || statusNum === 204 || statusNum === 304) ? new ArrayBuffer(0) : merged.buffer;
            return {
              body: outBuf,
              headers: respHeaders,
              status: statusNum,
              statusText: String(meta.statusText || "OK"),
            };
          }
        }

        const resp = await fetch(RELAY_ENDPOINT, {
          method: "POST",
          credentials: "omit",
          cache: "no-store",
          headers: { "content-type": "application/octet-stream" },
          body: frameBuf,
          signal,
        });
        if (!resp.ok) throw new Error("HTTP relay status " + resp.status);
        const rawBuf = await resp.arrayBuffer();
        if (rawBuf.byteLength < 4) throw new Error("HTTP relay short buffer");
        const metaLen = new DataView(rawBuf).getUint32(0, false);
        if (rawBuf.byteLength < 4 + metaLen) throw new Error("HTTP relay truncated meta");
        const metaJson = new TextDecoder().decode(new Uint8Array(rawBuf, 4, metaLen));
        const meta = JSON.parse(metaJson);
        const payloadBytes = new Uint8Array(rawBuf, 4 + metaLen);
        const respBody = (m === "HEAD" || meta.status === 204 || meta.status === 304)
          ? new ArrayBuffer(0)
          : payloadBytes.buffer.slice(payloadBytes.byteOffset, payloadBytes.byteOffset + payloadBytes.byteLength);
        const respHeaders = Array.isArray(meta.headers) ? meta.headers : [];
        await syncResponseCookies(respHeaders, urlStr);
        const statusNum = Number(meta.status || 200);
        if (canClientCache && statusNum === 200 && respBody.byteLength > 0 && typeof caches !== "undefined") {
          try {
            const hObj = new Headers();
            for (const [k, v] of respHeaders) {
              if (k && k.toLowerCase() !== "set-cookie") {
                try { hObj.append(k, v); } catch (_) {}
              }
            }
            const cache = await caches.open(STATIC_CACHE_NAME);
            await cache.put(urlStr, new Response(respBody.slice(0), { status: 200, headers: hObj }));
          } catch (_) {}
        }
        return {
          body: respBody,
          headers: respHeaders,
          status: statusNum,
          statusText: String(meta.statusText || "OK"),
        };
      } catch (relayError) {
        console.warn("[Venice] relay fallback to wisp for", urlStr, relayError);
        const wisp = await this.ensureWispClient();
        return await wisp.request(remote, method, body, list, signal);
      }
    }
    connect(url, protocols, requestHeaders, onopen, onmessage, onclose, onerror) {
      const urlStr = url instanceof URL ? url.href : String(url || "");
      const protoList = Array.isArray(protocols) ? protocols.map(String) : (protocols ? [String(protocols)] : []);
      const normHeaders = normalizeWsHeadersList(requestHeaders, urlStr);
      let realSend = null;
      let realClose = null;
      let closedEarly = false;
      let closeArgs = null;
      let openedAny = false;
      let finished = false;
      let fallbackUsed = false;
      const pendingMsgs = [];

      const safeErrStr = (err, fallbackMsg = "ws connection failed") => {
        if (typeof err === "string" && err.trim()) return err;
        if (err && typeof err.message === "string" && err.message.trim()) return err.message;
        return fallbackMsg;
      };

      const forwardData = (data) => {
        if (data instanceof Blob) {
          data.arrayBuffer().then((buf) => { try { onmessage?.(buf); } catch (_) {} }).catch(() => {});
          return;
        }
        if (ArrayBuffer.isView(data)) {
          try { onmessage?.(data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength)); } catch (_) {}
          return;
        }
        try { onmessage?.(data); } catch (_) {}
      };

      const startRelay = (allowFallbackToWisp) => {
        if (closedEarly || finished) {
          if (!finished) {
            finished = true;
            try { onclose?.(closeArgs?.[0] ?? 1000, closeArgs?.[1] ?? ""); } catch (_) {}
          }
          return;
        }
        let opened = false;
        let closed = false;
        let active = true;
        const sock = new WebSocket(wsRelayUrl());
        sock.binaryType = "arraybuffer";
        const triggerFallback = (errMsg) => {
          if (!active) return false;
          active = false;
          closed = true;
          try { sock.close(); } catch (_) {}
          if (allowFallbackToWisp && !fallbackUsed && !openedAny && !closedEarly && !finished) {
            fallbackUsed = true;
            console.warn("[Venice] ws-relay failed before open, falling back to Wisp:", urlStr, errMsg);
            startWisp(false);
            return true;
          }
          return false;
        };

        realSend = (data) => {
          if (!opened || closed || sock.readyState !== WebSocket.OPEN) {
            pendingMsgs.push(data);
            return;
          }
          if (typeof data === "string") {
            sock.send(JSON.stringify({ __vn_ws_ctrl: "text", data }));
          } else {
            sock.send(data);
          }
        };
        realClose = (code, reason) => {
          closed = true;
          active = false;
          try {
            if (sock.readyState === WebSocket.OPEN) {
              sock.send(JSON.stringify({ __vn_ws_ctrl: "close", code: code ?? 1000, reason: String(reason ?? "") }));
            }
          } catch (_) {}
          try { sock.close(); } catch (_) {}
        };
        sock.onopen = () => {
          if (!active || closedEarly) {
            realClose(closeArgs?.[0], closeArgs?.[1]);
            return;
          }
          sock.send(JSON.stringify({ url: urlStr, protocols: protoList, headers: normHeaders }));
        };
        sock.onmessage = (ev) => {
          if (!active) return;
          if (typeof ev.data === "string") {
            try {
              const pkt = JSON.parse(ev.data);
              if (pkt.type === "open") {
                opened = true;
                openedAny = true;
                try { onopen?.(pkt.protocol || "", pkt.extensions || ""); } catch (_) {}
                while (pendingMsgs.length > 0 && !closed && !closedEarly) {
                  realSend(pendingMsgs.shift());
                }
                if (closedEarly) realClose(closeArgs?.[0], closeArgs?.[1]);
                return;
              }
              if (pkt.type === "text") {
                try { onmessage?.(pkt.data); } catch (_) {}
                return;
              }
              if (pkt.type === "close") {
                if (!opened && triggerFallback(pkt.reason || "ws relay closed before open")) return;
                closed = true;
                active = false;
                if (!finished) {
                  finished = true;
                  try { onclose?.(pkt.code ?? 1000, pkt.reason ?? ""); } catch (_) {}
                }
                try { sock.close(); } catch (_) {}
                return;
              }
              if (pkt.type === "error") {
                const msg = safeErrStr(pkt.error, "ws relay error");
                if (!opened && triggerFallback(msg)) return;
                if (!finished) {
                  finished = true;
                  try { onerror?.(msg); } catch (_) {}
                }
                try { sock.close(); } catch (_) {}
                return;
              }
            } catch (_) {}
            return;
          }
          forwardData(ev.data);
        };
        sock.onerror = () => {
          if (!active) return;
          if (!opened && triggerFallback("ws relay socket error")) return;
          if (!opened && !finished) {
            finished = true;
            try { onerror?.("ws relay connection failed"); } catch (_) {}
          }
        };
        sock.onclose = (ev) => {
          if (!active) return;
          if (!opened && triggerFallback(ev.reason || "ws relay closed")) return;
          if (!closed) {
            closed = true;
            active = false;
            if (!finished) {
              finished = true;
              try { onclose?.(ev.code || 1006, ev.reason || ""); } catch (_) {}
            }
          }
        };
      };

      const startWisp = (allowFallbackToRelay) => {
        let wispAttemptActive = true;
        let wispOpened = false;
        let wispTimer = 0;
        let wispCloseFn = null;
        const triggerRelayFallback = (reason) => {
          if (!wispAttemptActive) return false;
          wispAttemptActive = false;
          if (wispTimer) { clearTimeout(wispTimer); wispTimer = 0; }
          try { wispCloseFn?.(1000, "fallback"); } catch (_) {}
          if (allowFallbackToRelay && !fallbackUsed && !openedAny && !closedEarly && !finished) {
            fallbackUsed = true;
            console.warn("[Venice] Wisp WS failed before open, switching to ws-relay:", urlStr, reason);
            startRelay(false);
            return true;
          }
          return false;
        };

        if (allowFallbackToRelay) {
          wispTimer = setTimeout(() => {
            triggerRelayFallback("wisp open timeout");
          }, 6000);
        }

        this.ensureWispClient()
          .then((wisp) => {
            if (!wispAttemptActive) return;
            if (closedEarly || finished) {
              if (wispTimer) { clearTimeout(wispTimer); wispTimer = 0; }
              if (!finished) {
                finished = true;
                try { onclose?.(closeArgs?.[0] ?? 1000, closeArgs?.[1] ?? ""); } catch (_) {}
              }
              return;
            }
            const targetObj = url instanceof URL ? url : new URL(urlStr);
            const pair = wisp.connect(
              targetObj,
              protoList,
              normHeaders,
              (proto, ext) => {
                if (!wispAttemptActive) return;
                if (wispTimer) { clearTimeout(wispTimer); wispTimer = 0; }
                wispOpened = true;
                openedAny = true;
                try { onopen?.(proto || "", ext || ""); } catch (_) {}
                while (pendingMsgs.length > 0 && !closedEarly) {
                  const msg = pendingMsgs.shift();
                  try { realSend?.(msg); } catch (_) {}
                }
                if (closedEarly) {
                  try { realClose?.(closeArgs?.[0] ?? 1000, closeArgs?.[1] ?? ""); } catch (_) {}
                }
              },
              (data) => {
                if (!wispAttemptActive) return;
                forwardData(data);
              },
              (code, reason) => {
                if (!wispAttemptActive) return;
                if (!wispOpened && triggerRelayFallback(reason || "wisp closed before open")) return;
                wispAttemptActive = false;
                if (wispTimer) { clearTimeout(wispTimer); wispTimer = 0; }
                if (!finished) {
                  finished = true;
                  try { onclose?.(code ?? 1000, reason ?? ""); } catch (_) {}
                }
              },
              (err) => {
                if (!wispAttemptActive) return;
                const msg = safeErrStr(err, "wisp error");
                if (!wispOpened && triggerRelayFallback(msg)) return;
                wispAttemptActive = false;
                if (wispTimer) { clearTimeout(wispTimer); wispTimer = 0; }
                if (!finished) {
                  finished = true;
                  try { onerror?.(msg); } catch (_) {}
                }
              }
            );
            if (!Array.isArray(pair)) {
              throw new Error("Wisp connect did not return [send, close]");
            }
            if (!wispAttemptActive) {
              try { pair[1]?.(1000, "cancelled"); } catch (_) {}
              return;
            }
            realSend = pair[0];
            wispCloseFn = pair[1];
            realClose = pair[1];
          })
          .catch((err) => {
            const msg = safeErrStr(err, "wisp init failed");
            if (triggerRelayFallback(msg)) return;
            if (!finished) {
              finished = true;
              try { onerror?.(msg); } catch (_) {}
            }
          });
      };

      if (WISP_OVERRIDE) {
        startWisp(true);
      } else {
        startRelay(true);
      }

      return [
        (data) => {
          if (closedEarly || finished) return;
          if (realSend && openedAny) {
            try { realSend(data); } catch (_) {}
          } else {
            pendingMsgs.push(data);
          }
        },
        (code, reason) => {
          closedEarly = true;
          closeArgs = [code ?? 1000, reason ?? ""];
          if (realClose) {
            try { realClose(closeArgs[0], closeArgs[1]); } catch (_) {}
          }
        },
      ];
    }
    destroy() {
      try { this.wispClient?.destroy?.(); } catch (_) {}
    }
    close() {
      try { this.wispClient?.close?.(); } catch (_) {}
    }
  }

  async function getTransport(kind) {
    if (kind === "hybrid") {
      const hybrid = new HybridTransport();
      await hybrid.init();
      return hybrid;
    }
    const Ctor = await loadTransportCtor(kind);
    const client = decorateTransportClient(new Ctor({ wisp: wispUrl() }));
    try {
      if (typeof client.init === "function") {
        await withTimeout(
          Promise.resolve().then(() => client.init()),
          9000,
          kind + " transport init"
        );
      }
      return client;
    } catch (error) {
      try { client.destroy?.(); } catch (_) {}
      try { client.close?.(); } catch (_) {}
      throw error;
    }
  }

  function buildPlugins() {
    const U = globalThis.ScramjetUtils || globalThis.$scramjetUtils || {};
    const result = [];
    if (typeof U.HttpCachePlugin === "function") {
      try { result.push(new U.HttpCachePlugin()); } catch (e) { console.debug("HttpCachePlugin", e); }
    }
    if (typeof U.UrlWatcherPlugin === "function") {
      try {
        result.push(new U.UrlWatcherPlugin((url) => observeUrl(String(url))));
      } catch (e) { console.debug("UrlWatcherPlugin", e); }
    }
    if (typeof U.CatchEscapedLinksPlugin === "function") {
      try { result.push(new U.CatchEscapedLinksPlugin(() => new URL(location.href))); } catch (e) { console.debug("CatchEscapedLinksPlugin", e); }
    }
    return result;
  }

  function readFrameTarget() {
    try {
      let href = "";
      try { href = frameEl.contentWindow?.location?.href || ""; } catch (_) {}
      if (!href || href === "about:blank") {
        try { href = frameEl.contentDocument?.location?.href || ""; } catch (_) {}
      }
      if (!href || href === "about:blank") return "";

      if (href.startsWith("http://") || href.startsWith("https://")) {
        try {
          const u = new URL(href);
          if (VENICE_HOSTS.has(u.hostname.toLowerCase())) {
            const cleaned = cleanTargetUrl(href);
            if (cleaned) return cleaned;
          }
        } catch (_) {}
      }

      const fPrefix = frame?.prefix || "/venice/~/sj/";
      try {
        const hrefUrl = new URL(href);
        const idx = hrefUrl.pathname.indexOf(fPrefix);
        if (idx >= 0) {
          let rawTail = hrefUrl.pathname.slice(idx + fPrefix.length);
          for (let k = 0; k < 3; k++) {
            try {
              const n = decodeURIComponent(rawTail);
              if (n === rawTail) break;
              rawTail = n;
            } catch (_) { break; }
          }
          if (hrefUrl.search) {
            try {
              const tu = new URL(rawTail);
              const extra = new URLSearchParams(hrefUrl.search);
              for (const [k, v] of extra.entries()) {
                if (!k.startsWith("$") && !tu.searchParams.has(k)) tu.searchParams.set(k, v);
              }
              rawTail = tu.href;
            } catch (_) {}
          }
          const cleaned = cleanTargetUrl(rawTail);
          if (cleaned) return cleaned;
        }
      } catch (_) {}
      const m = href.match(/\/venice\/~\/sj\/(?:[^/]+\/[^/]+\/)?(https?(?:%3A|:).*)$/i);
      if (m && m[1]) {
        let rawPart = m[1];
        for (let k = 0; k < 3; k++) {
          try {
            const n = decodeURIComponent(rawPart);
            if (n === rawPart) break;
            rawPart = n;
          } catch (_) { break; }
        }
        const cleaned = cleanTargetUrl(rawPart);
        if (cleaned) return cleaned;
      }
      return "";
    } catch (error) {
      console.debug("[Venice] frame URL unavailable", error);
      return "";
    }
  }

  function encodeMediaKey(urlStr) {
    try {
      const rev = encodeURIComponent(String(urlStr)).split("").reverse().join("");
      return btoa(rev).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    } catch (_) {
      return "";
    }
  }
  function decodeMediaKey(k) {
    try {
      let b = String(k || "").replace(/-/g, "+").replace(/_/g, "/");
      while (b.length % 4) b += "=";
      return decodeURIComponent(atob(b).split("").reverse().join(""));
    } catch (_) {
      return "";
    }
  }
  function extractVirtualMediaFromAttr(rawVal) {
    if (!rawVal || typeof rawVal !== "string") return null;
    try {
      const u = new URL(rawVal, location.origin);
      if (u.pathname === "/venice/runtime/image-relay") {
        if (u.searchParams.has("k")) return null;
        if (u.searchParams.has("url")) {
          const t = new URL(u.searchParams.get("url"));
          if (isAllowedImageTarget(t)) return t;
        }
        return null;
      }
      const marker = "/venice/~/sj/";
      const idx = u.pathname.indexOf(marker);
      let candidate = "";
      if (idx >= 0) {
        const rawAfter = u.pathname.slice(idx + marker.length);
        const m = rawAfter.match(/(?:^|\/)(https?(?:%3A|:)(?:%2F|\/){2}.*)$/i);
        if (m && m[1]) {
          let out = m[1];
          for (let k = 0; k < 4; k++) {
            try { const n = decodeURIComponent(out); if (n === out) break; out = n; } catch (_) { break; }
          }
          candidate = out;
        }
      } else if (u.origin !== location.origin && (u.protocol === "https:" || u.protocol === "http:")) {
        candidate = u.href;
      }
      if (!candidate) return null;
      const target = new URL(candidate);
      for (const k of [...target.searchParams.keys()]) {
        if (k.startsWith("$")) target.searchParams.delete(k);
      }
      if (isAllowedImageTarget(target)) return target;
    } catch (_) {}
    return null;
  }

  function ensureVnExperience() {
    try {
      const doc = frameEl.contentDocument;
      if (!doc || !doc.body) return;
      const rawSetAttr = window.Element.prototype.setAttribute;
      const rawGetAttr = window.Element.prototype.getAttribute;
      const rawRemoveAttr = window.Element.prototype.removeAttribute;
      const allImgs = doc.querySelectorAll("img");
      for (let i = 0; i < allImgs.length; i++) {
        const img = allImgs[i];
        const actualSrc = rawGetAttr.call(img, "src") || "";
        const origSrc = rawGetAttr.call(img, "scramjet-attr-src") || "";
        if ((actualSrc || origSrc) && !actualSrc.includes("/venice/runtime/image-relay?k=")) {
          const target = extractVirtualMediaFromAttr(actualSrc) || extractVirtualMediaFromAttr(origSrc);
          if (target) {
            const directUrl = location.origin + "/venice/runtime/image-relay?k=" + encodeMediaKey(target.href);
            rawSetAttr.call(img, "src", directUrl);
            if (rawGetAttr.call(img, "srcset")) rawRemoveAttr.call(img, "srcset");
            if (rawGetAttr.call(img, "scramjet-attr-srcset")) rawRemoveAttr.call(img, "scramjet-attr-srcset");
          }
        }
      }
    } catch (err) {
      console.debug("[Venice] ensureVnExperience error", err);
    }
  }

  function currentDocumentHealthy() {
    try {
      const win = frameEl.contentWindow;
      const href = String(win?.location?.href || "");
      const doc = frameEl.contentDocument;
      if (!doc || href === "about:blank") {
        return { healthy: false, loading: false, title: "", textLength: 0, children: 0 };
      }
      const body = doc.body;
      const title = String(doc.title || "").trim();
      const text = String(body?.innerText || "").replace(/\s+/g, " ").trim();
      const children = Number(body?.children?.length || 0);
      const hasVnApp = Boolean(
        doc.querySelector("main, [role='main'], textarea, input, form, #identifierId, [data-clerk-component]")
      );
      const isProxied = href.includes(PREFIX);
      const loading = isProxied && (doc.readyState === "loading" || doc.readyState === "interactive");
      const healthy = Boolean(
        isProxied && (
          hasVnApp ||
          title.length > 0 ||
          text.length > 16 ||
          children >= 1
        )
      );
      return {
        healthy,
        loading,
        title,
        textLength: text.length,
        children,
      };
    } catch (_) {
      return { healthy: false, loading: false, title: "", textLength: 0, children: 0 };
    }
  }

  function showHealthy(url = "") {
    clearTimeout(healthTimer);
    clearTimeout(recoveryTimer);
    recoveryTimer = 0;
    recovery = 0;
    cover.classList.add("hidden");
    const detected = url || readFrameTarget();
    if (detected) observeUrl(detected);
    ensureVnExperience();
    const snap = currentDocumentHealthy();
    if (snap.title) lastTitle = snap.title;
  }

  function armHealthCheck(token, waitMs = HEALTH_DELAY) {
    clearTimeout(healthTimer);
    healthTimer = setTimeout(() => {
      if (!frame || token !== navigationToken) return;
      const snap = currentDocumentHealthy();
      if (snap.healthy) {
        showHealthy();
        return;
      }
      if (snap.loading) {
        armHealthCheck(token, 8000);
        return;
      }
      recover("blank-or-unhydrated");
    }, waitMs);
  }

  async function createController(kind) {
    const C = globalThis.$scramjetController?.Controller;
    if (typeof C !== "function") throw new Error("Scramjet Controller not found");
    const client = await getTransport(kind);
    const sj = globalThis.$scramjet;
    const scramjetConfig = {
      flags: {
        ...(sj?.defaultConfig?.flags || {}),
        allowInvalidJs: true,
        allowFailedIntercepts: true,
        encapsulateWorkers: true,
      },
    };

    let instance = null;
    try {
      instance = new C({
        serviceworker: navigator.serviceWorker.controller,
        transport: client,
        config: {
          prefix: PREFIX,
          scramjetPath: "/venice/runtime/scramjet.js?v=__RUNTIME_REV__",
          injectPath: "/venice/runtime/controller.inject.js?v=__RUNTIME_REV__",
          wasmPath: "/scramjet/scramjet.wasm",
          virtualWasmPath: "scramjet.wasm.js",
          codec: {
            encode: (value) => value ? encodeURIComponent(value) : value,
            decode: (value) => value ? decodeURIComponent(value) : value,
          },
        },
        scramjetConfig,
      });
      await withTimeout(instance.wait(), 20000, "Scramjet Controller");
      return { instance, client };
    } catch (error) {
      try { client?.destroy?.(); } catch (_) {}
      try { client?.close?.(); } catch (_) {}
      throw error;
    }
  }

  async function switchTransport(kind) {
    if (!controller || transportName === kind) return true;
    try {
      const next = await getTransport(kind);
      if (typeof controller.setTransport !== "function") return false;
      const old = transport;
      controller.setTransport(next);
      transport = next;
      transportName = kind;
      try { old?.destroy?.(); } catch (_) {}
      try { old?.close?.(); } catch (_) {}
      return true;
    } catch (e) {
      console.warn("[Venice] transport switch failed", kind, e);
      return false;
    }
  }

  const isOurSw = (c) => Boolean(c && String(c.scriptURL || "").includes("/venice/sw.js"));

  async function waitForWorkerControl(reg) {
    if (isOurSw(navigator.serviceWorker.controller)) {
      try { sessionStorage.removeItem(SW_GUARD); } catch (_) {}
      return;
    }
    try { reg?.active?.postMessage("claim"); } catch (_) {}
    const pendingSw = reg?.installing || reg?.waiting;
    if (pendingSw) {
      await new Promise((resolve) => {
        let done = false;
        const finish = () => {
          if (done) return;
          done = true;
          clearTimeout(t);
          navigator.serviceWorker.removeEventListener("controllerchange", finish);
          resolve();
        };
        navigator.serviceWorker.addEventListener("controllerchange", finish);
        pendingSw.addEventListener("statechange", () => {
          if (pendingSw.state === "activated") {
            try { pendingSw.postMessage("claim"); } catch (_) {}
            if (isOurSw(navigator.serviceWorker.controller)) finish();
          } else if (pendingSw.state === "redundant") {
            finish();
          }
        });
        const t = setTimeout(finish, 3500);
      });
    }
    if (isOurSw(navigator.serviceWorker.controller)) {
      try { sessionStorage.removeItem(SW_GUARD); } catch (_) {}
      return;
    }
    try { reg?.active?.postMessage("claim"); } catch (_) {}
    let settled = false;
    let timer = 0;
    let onChange = null;
    const waitForChange = new Promise(resolve => {
      onChange = () => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        navigator.serviceWorker.removeEventListener("controllerchange", onChange);
        resolve();
      };
      navigator.serviceWorker.addEventListener("controllerchange", onChange);
      timer = setTimeout(() => {
        if (settled) return;
        settled = true;
        navigator.serviceWorker.removeEventListener("controllerchange", onChange);
        resolve();
      }, CONTROL_WAIT);
    });
    await waitForChange;
    if (isOurSw(navigator.serviceWorker.controller)) {
      try { sessionStorage.removeItem(SW_GUARD); } catch (_) {}
      return;
    }
    let reloaded = false;
    try { reloaded = sessionStorage.getItem(SW_GUARD) === "1"; } catch (_) {}
    if (!reloaded) {
      try { sessionStorage.setItem(SW_GUARD, "1"); } catch (_) {}
      location.reload();
      throw new Error("Service Worker control reload scheduled");
    }
    throw new Error("Service Worker did not take control");
  }

  async function recover(reason) {
    if (!frame || recoveryTimer) return;
    const snap = currentDocumentHealthy();
    if (snap.healthy) {
      showHealthy();
      return;
    }
    if (recovery >= MAX_RECOVERY) {
      cover.classList.remove("hidden");
      cover.textContent = "Venice.aiを安定して読み込めませんでした。ページを再読み込みしてください。";
      fail("自動復旧を終了 (" + reason + ")", reason);
      notify("Scramjet/Venice.ai側で復旧できない状態です。手動再読み込みで再試行できます。", 12000);
      return;
    }

    recovery += 1;
    const attempt = recovery;
    clearTimeout(healthTimer);
    navigationToken += 1;
    const recoveryToken = navigationToken;
    cover.classList.remove("hidden");
    cover.textContent = "Venice.aiを復旧中… (" + attempt + "/" + MAX_RECOVERY + ")";

    recoveryTimer = setTimeout(async () => {
      recoveryTimer = 0;
      try {
        try { controller?.setupMessagePort?.(); } catch (_) {}
        if (attempt === 2 && transportName === "hybrid") await switchTransport("libcurl");
        else if (attempt === 3) await switchTransport("hybrid");
        const target = readFrameTarget() || lastUrl || HOME;
        lastUrl = target;
        remember(target);
        frame.go(target);
        armHealthCheck(recoveryToken, HEALTH_DELAY);
      } catch (e) {
        console.warn("[Venice] recovery failed", reason, e);
      }
    }, attempt === 1 ? 1000 : attempt === 2 ? 1500 : 2000);
  }

  function startFrameMonitor() {
    clearInterval(pollTimer);
    pollTimer = setInterval(() => {
      if (!ready || !frame) return;
      const snap = currentDocumentHealthy();
      if (snap.healthy) {
        const target = readFrameTarget();
        if (!cover.classList.contains("hidden")) {
          showHealthy(target);
        } else {
          if (target && target !== lastUrl) observeUrl(target);
          ensureVnExperience();
          if (snap.title && snap.title !== lastTitle) {
            lastTitle = snap.title;
          }
        }
      }
    }, 650);
  }

  function bindFrame() {
    frameEl.addEventListener("load", () => {
      const token = navigationToken;
      const snap = currentDocumentHealthy();
      if (snap.healthy) {
        showHealthy();
      } else {
        setTimeout(() => {
          const s2 = currentDocumentHealthy();
          if (s2.healthy) showHealthy();
        }, 1000);
        armHealthCheck(token, 12000);
      }
    });
    frameEl.addEventListener("error", () => {
      recover("iframe-error");
    });
    startFrameMonitor();
  }

  async function navigate(raw) {
    if (!frame) throw new Error("frame not ready");
    const target = normalize(raw);
    navigationToken += 1;
    recovery = 0;
    lastUrl = target;
    remember(target);
    cover.classList.remove("hidden");
    cover.textContent = "Venice.aiを読み込んでいます…";
    clearTimeout(healthTimer);
    frame.go(target);
    armHealthCheck(navigationToken, HEALTH_DELAY);
  }

  function keepalive() {
    clearInterval(keepaliveTimer);
    const ping = () => {
      try { navigator.serviceWorker.controller?.postMessage("keepalive"); } catch (_) {}
    };
    ping();
    keepaliveTimer = setInterval(ping, 15000);
  }

  async function boot() {
    try {
      if (localStorage.getItem("vn:rev") !== "__RUNTIME_REV__") {
        localStorage.setItem("vn:rev", "__RUNTIME_REV__");
        if (typeof caches !== "undefined") {
          const keys = await caches.keys();
          await Promise.all(keys.filter(k => k.startsWith("vn-") && k !== STATIC_CACHE_NAME && k !== MEDIA_CACHE_NAME).map(k => caches.delete(k)));
        }
      }
    } catch (_) {}
    if (!("serviceWorker" in navigator)) throw new Error("Service Worker unavailable");
    if (isOurSw(navigator.serviceWorker.controller) && String(navigator.serviceWorker.controller?.scriptURL || "").includes("__RUNTIME_REV__")) {
      try { sessionStorage.removeItem(SW_GUARD); } catch (_) {}
      navigator.serviceWorker.getRegistration(SW_SCOPE).then((r) => { if (r) registration = r; }).catch(() => {});
    } else {
      registration = await withTimeout(
        navigator.serviceWorker.register(SW, { scope: SW_SCOPE, updateViaCache: "none", type: "classic" }),
        4500,
        "SW register"
      ).catch(async () => await navigator.serviceWorker.getRegistration(SW_SCOPE));
      await waitForWorkerControl(registration);
    }
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      try { controller?.setupMessagePort?.(); } catch (_) {}
    });
    keepalive();
    let created;
    try {
      created = await createController("hybrid");
      transportName = "hybrid";
    } catch (_) {
      try {
        created = await createController("libcurl");
        transportName = "libcurl";
      } catch (e) {
        created = await createController("epoxy");
        transportName = "epoxy";
      }
    }

    controller = created.instance;
    window.__vn_controller = controller;
    transport = created.client;
    frame = controller.createFrame(frameEl, { plugins: buildPlugins() });
    bindFrame();
    ready = true;

    const stored = restore();
    await navigate(stored);
  }

  window.addEventListener("online", () => {
    if (!ready || !frame) return;
    try { frame.reload(); } catch (_) {}
    armHealthCheck(++navigationToken, HEALTH_DELAY);
  });

  window.addEventListener("beforeunload", () => {
    try { controller?.persistCookies?.(); } catch (_) {}
    clearInterval(keepaliveTimer);
    clearInterval(pollTimer);
  });

  boot().catch((error) => {
    fail("boot failed", error);
    console.error("[Venice] boot failed", error);
    cover.classList.remove("hidden");
    cover.textContent = "Venice.aiを起動できませんでした。ページを再読み込みしてください。";
    notify("Service Worker / Scramjet / Wispの初期化に失敗しました。ページを再読み込みしてください。", 12000);
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") {
      try { controller?.persistCookies?.(); } catch (error) { console.warn("[Venice] cookie persist", error); }
    } else if (document.visibilityState === "visible") {
      if (ready && frame) armHealthCheck(navigationToken, 8000);
    }
  });
})();
</script>
</body>
</html>"""


def _shell_html(initial_target: str) -> str:
    return (
        _SHELL_HTML_TEMPLATE.replace("__HOME_JS__", _js_literal(VENICE_HOME))
        .replace("__LOGIN_JS__", _js_literal(GOOGLE_LOGIN))
        .replace("__INITIAL_JS__", _js_literal(initial_target))
        .replace("__WISP_OVERRIDE_JS__", _js_literal(SCRAMJET_WISP_URL))
        .replace("__RUNTIME_REV__", RUNTIME_REV)
        .replace("__UTILS_VERSION__", UTILS_VERSION)
        .replace("__LIBCURL_VERSION__", LIBCURL_VERSION)
        .replace("__EPOXY_VERSION__", EPOXY_VERSION)
    )


@router.get("/venice", include_in_schema=False)
async def venice_redirect():
    return RedirectResponse("/venice/", status_code=307)


@router.get("/venice/", response_class=HTMLResponse, include_in_schema=False)
async def venice_home(q: str = ""):
    target = _target_from_input(q)
    response = HTMLResponse(_shell_html(target))
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self' data: blob:; "
        "base-uri 'self'; object-src 'none'; form-action 'self'; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' data: blob:; "
        "style-src 'self' 'unsafe-inline' data: blob:; "
        "img-src 'self' data: blob: https:; font-src 'self' data: blob: https:; "
        "connect-src 'self' data: blob: ws: wss: https:; "
        "frame-src 'self' data: blob: https:; "
        "worker-src 'self' data: blob:; "
        "media-src 'self' data: blob: https:; "
        "child-src 'self' data: blob: https:; "
        "frame-ancestors 'self'"
    )
    return response


@router.get("/", include_in_schema=False)
async def root_redirect():
    return RedirectResponse("/venice/", status_code=307)


@router.get("/healthz", include_in_schema=False)
async def healthz():
    return {"ok": True, "service": SERVICE_NAME, "scramjet": SCRAMJET_VERSION}


@router.get("/venice/health", include_in_schema=False)
async def venice_health():
    return {
        "ok": True,
        "service": SERVICE_NAME,
        "router_path": SERVICE_PATH,
        "scramjet": SCRAMJET_VERSION,
        "controller": CONTROLLER_VERSION,
        "utils": UTILS_VERSION,
        "libcurl": LIBCURL_VERSION,
        "epoxy": EPOXY_VERSION,
        "service_worker": "/venice/sw.js",
        "wisp": SCRAMJET_WISP_URL or "/wisp-venice/",
        "wisp_mode": "official-override" if SCRAMJET_WISP_URL else "builtin",
        "ws_relay_fallback": "/venice/runtime/ws-relay",
        "http_relay": "/venice/runtime/http-relay",
        "http_stream_relay": "/venice/runtime/http-stream-relay",
        "virtual_prefix": "/venice/~/sj/",
        "transports": ["hybrid", "libcurl", "epoxy"],
        "features": [
            "venice-nextjs-rsc-hydration",
            "venice-sse-token-streaming",
            "venice-inference-chat-and-agents",
            "venice-image-and-video-media-proxy",
            "venice-conversation-websocket",
            "clerk-auth-oauth-passkey-turnstile-ready",
            "google-apple-discord-coinbase-auth-ready",
            "back",
            "forward",
            "reload",
            "spa-url-watch",
            "escaped-link-capture",
            "cookie-persistence",
            "cross-popup-cookie-sync",
            "cache-storage-isolation",
            "bounded-auto-recovery",
            "visibility-recovery",
            "wisp-stream-packet-buffer",
            "ws-relay-fallback",
            "webkit-stream-transfer-compat",
            "webkit-sw-post-body-compat",
            "http2-chrome-tls-relay",
        ],
    }


app = FastAPI()
app.include_router(router)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
