from flask import Flask, jsonify, request, send_from_directory
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import os

app = Flask(__name__, static_folder="static")
BASE = "https://proclubs.ea.com/api/fc"
DEFAULT_PLATFORM = "common-gen5"

session = requests.Session()
retry = Retry(total=2, backoff_factor=0.6, status_forcelist=[429, 500, 502, 503, 504], allowed_methods=["GET"])
session.mount("https://", HTTPAdapter(max_retries=retry))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.ea.com",
    "Referer": "https://www.ea.com/",
    "Connection": "keep-alive",
    "sec-fetch-site": "same-origin",
    "sec-fetch-mode": "cors",
    "sec-fetch-dest": "empty",
}

def ea_get(endpoint, params):
    params = {**params, "platform": params.get("platform", DEFAULT_PLATFORM)}
    response = session.get(f"{BASE}/{endpoint}", params=params, headers=HEADERS, timeout=18)
    response.raise_for_status()
    return response.json()

@app.get("/")
def index():
    return send_from_directory("static", "index.html")

@app.get("/api/search")
def search_club():
    name = request.args.get("name", "Del Mango CF").strip()
    platform = request.args.get("platform", DEFAULT_PLATFORM)
    if not name:
        return jsonify({"error": "Enter a club name."}), 400
    try:
        data = ea_get("allTimeLeaderboard/search", {
            "platform": platform, "clubName": name, "maxResultCount": "50"
        })
        return jsonify({"clubs": data if isinstance(data, list) else [], "platform": platform})
    except requests.RequestException as exc:
        return jsonify({"error": "EA's Clubs data could not be reached right now. Try again later.", "detail": str(exc)}), 502
    except ValueError:
        return jsonify({"error": "EA returned data in an unexpected format."}), 502

@app.get("/api/club/<club_id>")
def club_data(club_id):
    platform = request.args.get("platform", DEFAULT_PLATFORM)
    try:
        info = ea_get("clubs/info", {"platform": platform, "clubIds": club_id})
        overall = ea_get("clubs/overallStats", {"platform": platform, "clubIds": club_id})
        members = ea_get("members/stats", {"platform": platform, "clubId": club_id})
        career = ea_get("members/career/stats", {"platform": platform, "clubId": club_id})
        matches = {}
        for match_type in ["leagueMatch", "playoffMatch", "friendlyMatch"]:
            matches[match_type] = ea_get("clubs/matches", {
                "platform": platform, "clubIds": club_id,
                "matchType": match_type, "maxResultCount": "10"
            })
        return jsonify({
            "info": info.get(str(club_id), {}) if isinstance(info, dict) else {},
            "overall": overall[0] if isinstance(overall, list) and overall else {},
            "members": members.get("members", []) if isinstance(members, dict) else [],
            "careerMembers": career.get("members", []) if isinstance(career, dict) else [],
            "matches": matches,
            "platform": platform
        })
    except requests.RequestException as exc:
        return jsonify({"error": "Could not load the club details from EA. EA's unofficial public endpoints may be temporarily unavailable.", "detail": str(exc)}), 502
    except (ValueError, TypeError, KeyError) as exc:
        return jsonify({"error": "EA returned data in an unexpected format.", "detail": str(exc)}), 502

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
