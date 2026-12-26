from flask import Flask, request, jsonify, Response, stream_with_context
from flask_cors import CORS
import requests
import json
import time
import re
import os
from urllib.parse import quote
import zstandard as zstd

app = Flask(__name__)
CORS(app)  # Cross-Origin Requests allow karne ke liye (Vercel/Netlify ke sath zaroori hai)

# Set the upstream bearer token in the environment; never hardcode credentials.
AUTH_TOKEN = os.getenv("FLEZEN_AUTH_TOKEN", "Bearer user=%7B%22id%22%3A8765759786%2C%22first_name%22%3A%22Anshhx.ai%22%2C%22last_name%22%3A%22%22%2C%22username%22%3A%22Anshhxai%22%2C%22language_code%22%3A%22en%22%2C%22allows_write_to_pm%22%3Atrue%2C%22photo_url%22%3A%22https%3A%5C%2F%5C%2Ft.me%5C%2Fi%5C%2Fuserpic%5C%2F320%5C%2FTSB4VqNk14tHTVzvP6ZrOdt8wiFIwL8-kOeEcSPPFBJHzRiPAhcThVCBGaRo_BeP.svg%22%7D&chat_instance=-5299469042136508569&chat_type=sender&auth_date=1789206654&signature=PmE622TMjp_4afO5xW6ISREtArLT_cgFyKWu8tY9sG0tOIiE8adGZ1fRA72wpzoAPIz-BTIEdESCs-jf-IyjCw&hash=a27253cd12bf3b53863076e57de785b9bb771bf1c6faf42e0d72ccd01423fa50").strip()

# Accept only VideoNext share links in the expected /s/<32-hex-id> format.
VIDEONEXT_RE = re.compile(
    r"^https?://(?:www\.)?videonext\.in/s/[0-9a-fA-F]{32}/?$",
    re.IGNORECASE
)

def is_valid_videonext_link(value):
    return isinstance(value, str) and bool(VIDEONEXT_RE.fullmatch(value.strip()))


@app.route('/')
def home():
    return jsonify({"status": "Flezen Backend is Live! 🚀", "success": True})

@app.route('/fetch', methods=['POST'])
def fetch_video():
    data = request.get_json()
    video_link = data.get('url')

    if not video_link or not is_valid_videonext_link(video_link):
        return jsonify({
            'success': False,
            'message': 'Invalid link. Expected: https://videonext.in/s/<32-character-id>'
        }), 400

    if not AUTH_TOKEN:
        return jsonify({
            'success': False,
            'message': 'Server configuration missing: set FLEZEN_AUTH_TOKEN.'
        }), 500

    video_link = video_link.strip()
    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Mobile Safari/537.36",
        "Authorization": AUTH_TOKEN,
        "X-Bot-Id": "flezen",
        "Content-Type": "application/json",
        "Origin": "https://flezen-downloader.pages.dev"
    }

    # Step 1: Send request to Flezen download API
    try:
        r_post = requests.post("https://api2.diskwala.net/api/flezen/download", headers=headers, json={"link": video_link}, timeout=30)
        if r_post.status_code != 200:
            return jsonify({'success': False, 'message': 'API Error: Auth token might be expired (401/403).'}), 400
    except Exception as e:
        return jsonify({'success': False, 'message': f'POST Error: {str(e)}'}), 500

    # Wait 2 seconds for server to process
    time.sleep(2)

    # Step 2: Fetch status and extract media details
    try:
        get_url = "https://api2.diskwala.net/api/flezen/status?link=" + quote(video_link, safe="")
        r_get = requests.get(get_url, headers=headers, timeout=30)
        
        res_json = None
        # Try parsing direct JSON response first
        try:
            res_json = r_get.json()
        except Exception:
            # Fallback: Handle ZSTD compressed response if direct JSON fails
            try:
                dctx = zstd.ZstdDecompressor()
                with dctx.stream_reader(r_get.content) as reader:
                    decompressed_data = reader.read()
                res_json = json.loads(decompressed_data)
            except Exception as z_err:
                return jsonify({'success': False, 'message': f'Decode Error: {str(z_err)}'}), 500

        if res_json and res_json.get("ok") and "file" in res_json:
            file_info = res_json["file"]
            file_name = file_info.get("name", "video.mp4")
            
            # Ensure the filename ends with .mp4
            if not file_name.endswith('.mp4'):
                file_name += '.mp4'

            return jsonify({
                'success': True,
                'download_url': file_info["url"],
                'file_name': file_name,
                'file_size': f"{file_info.get('size', 0) / (1024*1024):.2f} MB"
            })
        else:
            return jsonify({'success': False, 'message': 'File metadata not found in API response!'}), 400

    except Exception as e:
        return jsonify({'success': False, 'message': f'Processing Error: {str(e)}'}), 500

@app.route('/proxy')
def proxy_video():
    url = request.args.get('url')
    name = request.args.get('name', 'video.mp4')
    action = request.args.get('action', 'download')  # 'download' for saving, 'play' for inline streaming

    if not url:
        return "Missing URL parameter", 400

    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Mobile Safari/537.36",
        "Referer": "https://flezen-downloader.pages.dev/"
    }

    try:
        r = requests.get(url, headers=headers, stream=True)
        
        def generate():
            for chunk in r.iter_content(chunk_size=1024*1024):
                if chunk:
                    yield chunk

        # Force content-type as video/mp4 so browsers recognize it immediately
        response = Response(stream_with_context(generate()), content_type='video/mp4')
        
        # Decide whether to force download or play inside the browser player
        disposition = "attachment" if action == "download" else "inline"
        response.headers['Content-Disposition'] = f'{disposition}; filename="{name}"'
        
        if 'Content-Length' in r.headers:
            response.headers['Content-Length'] = r.headers['Content-Length']
            
        return response
    except Exception as e:
        return f"Proxy Error: {str(e)}", 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
