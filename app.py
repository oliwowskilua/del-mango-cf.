
from flask import Flask, jsonify, request, send_from_directory
from fc_clubs_api import FC27API, FC27APIError
import os
import logging
import sqlite3
import json
import time
from datetime import datetime, timezone
from threading import Lock

app = Flask(__name__, static_folder="static")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DEFAULT_PLATFORM = "common-gen5"
DEFAULT_CLUB_ID = "2450330"

# On Render, set DATABASE_PATH=/var/data/del_mango.db
DATABASE_PATH = os.environ.get("DATABASE_PATH", "del_mango.db")

api = FC27API(
    platform=DEFAULT_PLATFORM,
    timeout=25,
    timezone="Europe/Stockholm",
    output="raw"
)

# EA data cache
CACHE_SECONDS = 45
club_cache = {}
club_cache_lock = Lock()

# Database setup
def get_db():
    folder = os.path.dirname(os.path.abspath(DATABASE_PATH))
    os.makedirs(folder, exist_ok=True)

    connection = sqlite3.connect(DATABASE_PATH, timeout=20)
    connection.row_factory = sqlite3.Row
    return connection


def initialise_database():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS contracts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player_name TEXT,
                contract_data TEXT NOT NULL,
                submitted_at TEXT NOT NULL
            )
        """)
        db.commit()


initialise_database()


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
    now = time.time()

    with club_cache_lock:
        cached = club_cache.get(club_id)

        if cached and now - cached["time"] < CACHE_SECONDS:
            response = dict(cached["data"])
            response["cached"] = True
            return jsonify(response)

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

            result = {
                "info": club_info,
                "overall": overall_stats,
                "members": member_list,
                "careerMembers": career_list,
                "matches": matches,
                "matchPlayers": match_players,
                "matchErrors": match_errors,
                "platform": DEFAULT_PLATFORM,
                "clubId": club_id,
                "cached": False,
                "lastUpdated": datetime.now(
                    timezone.utc
                ).isoformat()
            }

            club_cache[club_id] = {
                "time": time.time(),
                "data": result
            }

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


# ----------------------------------------
# SHARED CONTRACTS
# ----------------------------------------

@app.get("/api/contracts")
def get_contracts():
    try:
        with get_db() as db:
            rows = db.execute("""
                SELECT id, player_name, contract_data, submitted_at
                FROM contracts
                ORDER BY id DESC
            """).fetchall()

        contracts = []

        for row in rows:
            try:
                contract_data = json.loads(row["contract_data"])
            except (TypeError, json.JSONDecodeError):
                contract_data = {}

            contracts.append({
                **contract_data,
                "id": row["id"],
                "playerName": row["player_name"],
                "submittedAt": row["submitted_at"]
            })

        return jsonify({"contracts": contracts})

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

    # Accept several possible name field formats.
    player_name = (
        data.get("playerName")
        or data.get("player_name")
        or data.get("name")
        or data.get("username")
        or ""
    )

    player_name = str(player_name).strip()

    if not player_name:
        return jsonify({
            "error": "A player name is required."
        }), 400

    submitted_at = datetime.now(timezone.utc).isoformat()

    try:
        with get_db() as db:
            cursor = db.execute("""
                INSERT INTO contracts (
                    player_name,
                    contract_data,
                    submitted_at
                )
                VALUES (?, ?, ?)
            """, (
                player_name,
                json.dumps(data),
                submitted_at
            ))

            contract_id = cursor.lastrowid
            db.commit()

        return jsonify({
            "success": True,
            "message": "Contract submitted successfully.",
            "contract": {
                **data,
                "id": contract_id,
                "playerName": player_name,
                "submittedAt": submitted_at
            }
        }), 201

    except Exception as exc:
        logger.exception("Could not save contract")
        return jsonify({
            "error": "Could not save contract.",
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
