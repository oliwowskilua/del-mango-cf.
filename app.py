
from flask import Flask, jsonify, request, send_from_directory
from fc_clubs_api import FC27API, FC27APIError
import os

app = Flask(__name__, static_folder="static")

DEFAULT_PLATFORM = "common-gen5"

api = FC27API(
    platform=DEFAULT_PLATFORM,
    timeout=25,
    timezone="Europe/Stockholm",
    output="raw"
)

@app.get("/")
def index():
    return send_from_directory("static", "index.html")


@app.get("/api/search")
def search_club():
    name = request.args.get("name", "Del Mango CF").strip()

    if not name:
        return jsonify({"error": "Enter a club name."}), 400

    try:
        clubs = api.search_club_by_name(
            name,
            max_result_count=50,
            output="raw"
        )

        return jsonify({
            "clubs": clubs if isinstance(clubs, list) else [],
            "platform": DEFAULT_PLATFORM
        })

    except FC27APIError as exc:
        return jsonify({
            "error": "EA could not provide club search data.",
            "detail": str(exc)
        }), 502

    except Exception as exc:
        return jsonify({
            "error": "Unexpected search error.",
            "detail": str(exc)
        }), 500


@app.get("/api/club/<club_id>")
def club_data(club_id):
    try:
        info = api.get_club_details(
            club_id, output="raw"
        )

        overall = api.get_club_overall_stats(
            club_id, output="raw"
        )

        members = api.get_member_stats(
            club_id, output="raw"
        )

        career = api.get_member_career_stats(
            club_id, output="raw"
        )

            matches = {}

        for match_type in [
            "leagueMatch",
            "playoffMatch",
            "friendlyMatch"
        ]:
            matches[match_type] = api.get_club_matches(
                club_id,
                match_type=match_type,
                count=10,
                output="records"
            )
    matches[match_type] = []

    for match in match_list:
        match_id = match.get("matchId")

        try:
            match["players"] = api.get_match_players(
                match_id,
                output="raw"
            )
        except Exception:
            match["players"] = []

        matches[match_type].append(match)

        return jsonify({
            "info": info.get(str(club_id), {}),
            "overall": overall[0] if isinstance(overall, list) and overall else {},
            "members": members.get("members", []) if isinstance(members, dict) else [],
            "careerMembers": career.get("members", []) if isinstance(career, dict) else [],
            "matches": matches,
            "platform": DEFAULT_PLATFORM
        })

    except FC27APIError as exc:
        return jsonify({
            "error": "EA could not provide club details.",
            "detail": str(exc)
        }), 502

    except Exception as exc:
        return jsonify({
            "error": "Unexpected club data error.",
            "detail": str(exc)
        }), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
