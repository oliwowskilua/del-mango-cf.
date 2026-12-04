
from flask import Flask, jsonify, request, send_from_directory
from fc_clubs_api import FC27API, FC27APIError
import os
import logging
import json
import time
from datetime import datetime, timezone
from threading import Lock

import psycopg
from psycopg.rows import dict_row


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

app = Flask(__name__, static_folder="static")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DEFAULT_PLATFORM = "common-gen5"
DEFAULT_CLUB_ID = "2450330"
DEFAULT_CLUB_NAME = "Del Mango CF"

DATABASE_URL = os.environ.get("DATABASE_URL")

CACHE_SECONDS = 45

api = FC27API(
    platform=DEFAULT_PLATFORM,
    timeout=25,
    timezone="Europe/Stockholm",
    output="raw"
)

club_cache = {}
club_cache_lock = Lock()


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

def get_db():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL environment variable is missing.")

    return psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row,
        connect_timeout=15
    )


def initialise_database():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS contracts (
                id BIGSERIAL PRIMARY KEY,
                player_name TEXT NOT NULL,
                contract_data JSONB NOT NULL,
                submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)


initialise_database()


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def safe_dict(data):
    return data if isinstance(data, dict) else {}


def extract_club_info(info, club_id):
    if not isinstance(info, dict):
        return {}

    club_id = str(club_id)

    if club_id in info:
        return safe_dict(info[club_id])

    if isinstance(info.get("club"), dict):
        return info["club"]

    return info


def find_leaderboard_club(results, club_id):
    if not isinstance(results, list):
        return {}

    for club in results:
        if not isinstance(club, dict):
            continue

        if str(club.get("clubId", "")) == str(club_id):
            return club

    return {}


def get_division_data(club_id, club_name):
    """
    Retrieve current and best division from EA's
    all-time leaderboard endpoint.
    """

    try:
        results = api.search_club_by_name(
            club_name,
            max_result_count=50,
            output="raw"
        )

        leaderboard_club = find_leaderboard_club(
            results,
            club_id
        )

        if not leaderboard_club:
            logger.warning(
                "Club %s not found in EA leaderboard response.",
                club_id
            )

            return {}

        current_division = leaderboard_club.get(
            "currentDivision"
        )

        best_division = leaderboard_club.get(
            "bestDivision"
        )

        logger.info(
            "EA DIVISIONS: Current=%s Best=%s",
            current_division,
            best_division
        )

        return {
            "currentDivision": current_division,
            "bestDivision": best_division
        }

    except Exception:
        logger.exception("Could not retrieve EA division information")
        return {}


def get_cached_response(club_id):
    with club_cache_lock:
        cached = club_cache.get(str(club_id))

        if cached and time.time() - cached["time"] < CACHE_SECONDS:
            return cached["data"]

    return None


def save_cache(club_id, data):
    with club_cache_lock:
        club_cache[str(club_id)] = {
            "time": time.time(),
            "data": data
        }


# --------------------------------------------------
# MAIN WEBSITE
# --------------------------------------------------

@app.get("/")
def index():
    return send_from_directory("static", "index.html")


# --------------------------------------------------
# CLUB SEARCH
# --------------------------------------------------

@app.get("/api/search")
def search_club():

    name = request.args.get(
        "name",
        DEFAULT_CLUB_NAME
    ).strip()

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


# --------------------------------------------------
# EA CLUB DATA
# --------------------------------------------------

@app.get("/api/club/<club_id>")
def club_data(club_id):

    refresh = request.args.get("refresh") == "1"

    # CACHE
    if not refresh:
        cached = get_cached_response(club_id)

        if cached:
            response = dict(cached)
            response["cached"] = True
            return jsonify(response)

    try:

        # ------------------------------------------
        # CLUB DETAILS
        # ------------------------------------------

        info = api.get_club_details(
            club_id,
            output="raw"
        )

        # ------------------------------------------
        # OVERALL STATISTICS
        # ------------------------------------------

        overall = api.get_club_overall_stats(
            club_id,
            output="raw"
        )

        # ------------------------------------------
        # DIVISION INFORMATION
        # ------------------------------------------

        club_info = extract_club_info(
            info,
            club_id
        )

        division_data = get_division_data(
            club_id,
            club_info.get("name", DEFAULT_CLUB_NAME)
        )

        # Put division fields into club info too.
        # This supports frontends reading info.currentDivision.

        if division_data:
            club_info.update(division_data)

        # ------------------------------------------
        # MEMBER STATISTICS
        # ------------------------------------------

        members = api.get_member_stats(
            club_id,
            output="raw"
        )

        career = api.get_member_career_stats(
            club_id,
            output="raw"
        )

        # ------------------------------------------
        # MATCHES AND PLAYER DATA
        # ------------------------------------------

        matches = {}
        match_players = {}
        match_errors = {}

        match_types = [
            "leagueMatch",
            "playoffMatch",
            "friendlyMatch"
        ]

        for match_type in match_types:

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

        # ------------------------------------------
        # OVERALL DATA
        # ------------------------------------------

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

        # ------------------------------------------
        # DIVISION FALLBACK
        # ------------------------------------------

        if not division_data and isinstance(overall_stats, dict):
            best = overall_stats.get("bestDivision")

            if best is not None:
                division_data["bestDivision"] = best

                club_info["bestDivision"] = best

        # ------------------------------------------
        # FINAL RESPONSE
        # ------------------------------------------

        result = {
            "info": club_info,

            "overall": overall_stats,

            "members": member_list,
            "careerMembers": career_list,

            "matches": matches,
            "matchPlayers": match_players,
            "matchErrors": match_errors,

            "division": division_data,
            "divisionDebug": division_data,

            "platform": DEFAULT_PLATFORM,
            "clubId": club_id,

            "cached": False,

            "lastUpdated": datetime.now(
                timezone.utc
            ).isoformat()
        }

        logger.info(
            "CLUB DATA UPDATED: %s | Division: %s | Best: %s",
            club_id,
            division_data.get("currentDivision"),
            division_data.get("bestDivision")
        )

        save_cache(club_id, result)

        return jsonify(result)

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


# --------------------------------------------------
# SHARED CONTRACTS
# --------------------------------------------------

@app.get("/api/contracts")
def get_contracts():

    try:
        with get_db() as db:
            rows = db.execute("""
                SELECT
                    id,
                    player_name,
                    contract_data,
                    submitted_at
                FROM contracts
                ORDER BY id DESC
            """).fetchall()

        contracts = []

        for row in rows:

            contract_data = row["contract_data"]

            if isinstance(contract_data, str):
                try:
                    contract_data = json.loads(contract_data)
                except (TypeError, json.JSONDecodeError):
                    contract_data = {}

            if not isinstance(contract_data, dict):
                contract_data = {}

            contracts.append({
                **contract_data,
                "id": row["id"],
                "playerName": row["player_name"],
                "submittedAt": row["submitted_at"].isoformat()
            })

        return jsonify({
            "contracts": contracts
        })

    except Exception as exc:
        logger.exception("Could not retrieve contracts")

        return jsonify({
            "error": "Could not retrieve contracts.",
            "detail": str(exc)
        }), 500


@app.post("/api/contracts")
def submit_contract():

    data = request.get_json(silent=True)

    if not isinstance(data, dict) or not data:
        return jsonify({
            "error": "Please submit valid contract information."
        }), 400

    player_name = (
        data.get("playerName")
        or data.get("player_name")
        or data.get("name")
        or data.get("username")
        or ""
    )

    player_name = str(player_name).strip()

    if not player_name or len(player_name) > 40:
        return jsonify({
            "error": "Enter a player name between 1 and 40 characters."
        }), 400

    try:

        with get_db() as db:

            row = db.execute("""
                INSERT INTO contracts (
                    player_name,
                    contract_data
                )
                VALUES (%s, %s::jsonb)
                RETURNING id, submitted_at
            """, (
                player_name,
                json.dumps(data)
            )).fetchone()

        return jsonify({
            "success": True,
            "message": "Contract submitted successfully.",

            "contract": {
                **data,
                "id": row["id"],
                "playerName": player_name,
                "submittedAt": row["submitted_at"].isoformat()
            }
        }), 201

    except Exception as exc:
        logger.exception("Could not save contract")

        return jsonify({
            "error": "Could not save contract.",
            "detail": str(exc)
        }), 500


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

@app.get("/health")
def health():

    return jsonify({
        "status": "online",
        "club": DEFAULT_CLUB_NAME,
        "clubId": DEFAULT_CLUB_ID,
        "platform": DEFAULT_PLATFORM
    })


# --------------------------------------------------
# RUN
# --------------------------------------------------

if __name__ == "__main__":

    port = int(os.environ.get("PORT", "5000"))

    app.run(
        host="0.0.0.0",
        port=port,
        debug=False
    )
