from flask import Flask, request, Response
import urllib.request
import urllib.parse
import re
import base64
import json
import time
import ssl
import threading

ctx = ssl._create_unverified_context()

app = Flask(__name__)

channel_cache = {}

# Channels pre-warmed in background for instant loading
POPULAR_CHANNELS = [
    "https://sportsonliinne.click/channels/hd/hd1.php",
    "https://sportsonliinne.click/channels/hd/hd2.php",
    "https://sportsonliinne.click/channels/hd/hd8.php",
    "https://sportsonliinne.click/channels/bra/br2.php",
    "https://sportsonliinne.click/channels/pt/eleven1.php",
    "https://sportsonliinne.click/channels/pt/sporttv1.php"
]

def decode_econfig(d):
    s31 = [2, 0, 3, 1]
    n = 4
    d += '=' * (-len(d) % 4)
    d_str = base64.b64decode(d).decode('utf-8', errors='ignore')
    part_len = len(d_str) // n
    parts = [d_str[i*part_len:(i+1)*part_len] for i in range(n)]
    a44 = [''] * 4
    for i in range(len(s31)):
        p = str(parts[i])
        p2 = p[:3] + p[4:]
        p2 += '=' * (-len(p2) % 4)
        a44[s31[i]] = base64.b64decode(p2).decode('utf-8', errors='ignore')
    joined = ''.join(a44)
    joined += '=' * (-len(joined) % 4)
    return json.loads(base64.b64decode(joined).decode('utf-8', errors='ignore'))

def scrape_stream_info(page_url):
    urls_to_try = [page_url]
    if not page_url.startswith('http'):
        m = re.search(r'([a-z0-9_]+)\.m3u8$', page_url, re.IGNORECASE)
        if m:
            ch_id = m.group(1)
            urls_to_try = [
                "https://sportsonliinne.click/channels/hd/" + ch_id + ".php",
                "https://sportsonliinne.click/channels/bra/" + ch_id + ".php",
                "https://sportsonliinne.click/channels/pt/" + ch_id + ".php",
                "https://sportsonliinne.click/channels/es/" + ch_id + ".php",
                "https://sportsonliinne.click/channels/uk/" + ch_id + ".php",
                "https://sportsonliinne.click/channels/usa/" + ch_id + ".php",
            ]

    last_err = None
    for url in urls_to_try:
        try:
            req1 = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
            html1 = urllib.request.urlopen(req1, context=ctx, timeout=8).read().decode('utf-8', errors='ignore')
            iframe_m = re.search(r'iframe\s+src="([^"]+)"', html1)
            if not iframe_m:
                continue
            iframe_url = iframe_m.group(1)

            req2 = urllib.request.Request(iframe_url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)', 'Referer': 'https://sportsonliinne.click/'})
            html2 = urllib.request.urlopen(req2, context=ctx, timeout=8).read().decode('utf-8', errors='ignore')
            m = re.search(r"window\._econfig\s*=\s*'([^']+)'", html2)
            if not m:
                continue

            config = decode_econfig(m.group(1).replace('\n', '').strip())
            stream_url = config.get('stream_url_nop2p') or config.get('stream_url')
            referer = iframe_url

            parsed_stream = urllib.parse.urlparse(stream_url)
            base_ts_url = parsed_stream.scheme + "://" + parsed_stream.netloc + "/hls/"

            res_info = {
                'time': time.time(),
                'stream_url': stream_url,
                'referer': referer,
                'base_ts_url': base_ts_url
            }
            channel_cache[page_url] = res_info
            return res_info
        except Exception as e:
            last_err = e

    raise Exception("Channel Offline or Unavailable: " + str(last_err))

def get_fresh_stream_info(page_url):
    now = time.time()
    cached = channel_cache.get(page_url)
    # 5-minute RAM cache for instant playback
    if cached and (now - cached['time']) < 300:
        return cached['stream_url'], cached['referer'], cached['base_ts_url']

    info = scrape_stream_info(page_url)
    return info['stream_url'], info['referer'], info['base_ts_url']

# Background thread pre-warms stream tokens
def background_prewarmer():
    while True:
        try:
            for url in POPULAR_CHANNELS:
                try:
                    scrape_stream_info(url)
                except Exception:
                    pass
                time.sleep(1)
        except Exception:
            pass
        time.sleep(180) # Pre-warm every 3 mins

# Start background thread
prewarm_thread = threading.Thread(target=background_prewarmer, daemon=True)
prewarm_thread.start()

@app.route('/ts')
def proxy_ts():
    ts_url = request.args.get('url')
    ref_url = request.args.get('ref')
    if not ts_url:
        return "Missing url parameter", 400

    req = urllib.request.Request(
        ts_url,
        headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
            'Referer': ref_url
        }
    )
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=12) as resp:
            data = resp.read()
            return Response(data, status=200, content_type='video/mp2t')
    except Exception as e:
        return f"TS Fetch Error: {str(e)}", 500

@app.route('/')
@app.route('/<path:path>')
def proxy_m3u8(path=''):
    path_lower = path.lower()
    if path_lower == 'test':
        return "Proxy on Render is working correctly!", 200

    target_page_url = request.args.get('url')
    if not target_page_url:
        if path_lower in ('', 'stream'):
            target_page_url = "https://sportsonliinne.click/channels/hd/hd1.php"
        else:
            clean_path = path_lower.split('?')[0].lstrip('/')
            clean_path = re.sub(r'\.m3u8$', '', clean_path, flags=re.IGNORECASE)
            parts = [p for p in clean_path.split('/') if p]
            if len(parts) >= 2:
                cat, ch = parts[-2], parts[-1]
                target_page_url = "https://sportsonliinne.click/channels/" + cat + "/" + ch + ".php"
            elif len(parts) == 1:
                ch = parts[0]
                target_page_url = ch + ".m3u8"
            else:
                target_page_url = "https://sportsonliinne.click/channels/hd/hd1.php"

    try:
        stream_url, referer, base_ts_url = get_fresh_stream_info(target_page_url)
        req = urllib.request.Request(
            stream_url,
            headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
                'Referer': referer
            }
        )
        with urllib.request.urlopen(req, context=ctx, timeout=12) as resp:
            content = resp.read().decode('utf-8', errors='ignore')
            lines = content.splitlines()
            new_lines = []
            for line in lines:
                if line.strip().endswith('.ts'):
                    ts_name = line.strip()
                    ts_target_url = urllib.parse.urljoin(base_ts_url, ts_name)
                    proxy_ts_url = "/ts?url=" + urllib.parse.quote(ts_target_url) + "&ref=" + urllib.parse.quote(referer)
                    new_lines.append(proxy_ts_url)
                else:
                    new_lines.append(line)
            modified_m3u8 = '\n'.join(new_lines)
            return Response(modified_m3u8, status=200, content_type='application/vnd.apple.mpegurl', headers={'Access-Control-Allow-Origin': '*'})
    except Exception as e:
        if target_page_url in channel_cache:
            channel_cache[target_page_url]['time'] = 0
        err_str = str(e)
        if "404" in err_str or "Offline" in err_str:
            return f"Channel Currently Offline ({target_page_url})", 404
        return f"Error: {err_str}", 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8080)
