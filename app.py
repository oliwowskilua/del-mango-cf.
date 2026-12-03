
from flask import Flask, jsonify, request, send_from_directory
from fc_clubs_api import FC27API, FC27APIError
import os
import logging

app = Flask(__name__, static_folder="static")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DEFAULT_PLATFORM = "common-gen5"
DEFAULT_CLUB_ID = "2450330"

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
        return jsonify({
            "error": "Enter a club name."
        }), 400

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
        logger.exception("EA club search error")

        return jsonify({
            "error": "EA could not provide club search data.",
            "detail": str(exc)
        }), 502

    except Exception as exc:
        logger.exception("Unexpected search error")

        return jsonify({
            "error": "Unexpected search error.",
            "detail": str(exc)
        }), 500


@app.get("/api/club/<club_id>")
def club_data(club_id):

    try:
        # CLUB INFORMATION
        info = api.get_club_details(
            club_id,
            output="raw"
        )

        # OVERALL CLUB STATISTICS
        overall = api.get_club_overall_stats(
            club_id,
            output="raw"
        )

        # CURRENT MEMBER STATISTICS
        members = api.get_member_stats(
            club_id,
            output="raw"
        )

        # CAREER MEMBER STATISTICS
        career = api.get_member_career_stats(
            club_id,
            output="raw"
        )

        # MATCHES AND MATCH PLAYER DATA
        matches = {}
        match_players = {}
        match_errors = {}

        match_types = [
            "leagueMatch",
            "playoffMatch",
            "friendlyMatch"
        ]

        for match_type in match_types:

            # Get the actual match results and scores
            try:
                matches[match_type] = api.get_club_matches(
                    club_id,
                    match_type=match_type,
                    count=10,
                    output="records"
                )

            except Exception as exc:
                logger.exception(
                    "Could not retrieve %s matches",
                    match_type
                )

                matches[match_type] = []
                match_errors[match_type] = {
                    "matches": str(exc)
                }

            # Get player statistics and available match events
            try:
                match_players[match_type] = api.get_match_players(
                    club_id,
                    match_type=match_type,
                    count=10,
                    include_events=True,
                    output="records"
                )

            except Exception as exc:
                logger.exception(
                    "Could not retrieve %s match players",
                    match_type
                )

                match_players[match_type] = []

                if match_type not in match_errors:
                    match_errors[match_type] = {}

                match_errors[match_type]["players"] = str(exc)

        # PREPARE RESPONSE
        club_info = (
            info.get(str(club_id), {})
            if isinstance(info, dict)
            else {}
        )

        overall_stats = (
            overall[0]
            if isinstance(overall, list) and overall
            else {}
        )

        member_list = (
            members.get("members", [])
            if isinstance(members, dict)
            else []
        )

        career_list = (
            career.get("members", [])
            if isinstance(career, dict)
            else []
        )

        return jsonify({
            "info": club_info,
            "overall": overall_stats,
            "members": member_list,
            "careerMembers": career_list,
            "matches": matches,
            "matchPlayers": match_players,
            "matchErrors": match_errors,
            "platform": DEFAULT_PLATFORM,
            "clubId": club_id
        })

    except FC27APIError as exc:
        logger.exception("EA club data error")

        return jsonify({
            "error": "EA could not provide club details.",
            "detail": str(exc)
        }), 502

    except Exception as exc:
        logger.exception("Unexpected club data error")

        return jsonify({
            "error": "Unexpected club data error.",
            "detail": str(exc)
        }), 500


@app.get("/health")
def health():
    return jsonify({
        "status": "online",
        "club": "Del Mango CF",
        "clubId": DEFAULT_CLUB_ID,
        "platform": DEFAULT_PLATFORM
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))

    app.run(
        host="0.0.0.0",
        port=port,
        debug=False
    )
