
import os
import time
import threading
from datetime import datetime, timezone

from flask import Flask, jsonify, request, send_from_directory

from fc_clubs_api import FC27API, FC27APIError

import psycopg
from psycopg.rows import dict_row


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

app = Flask(__name__, static_folder="static")

CLUB_ID = "2450330"
DEFAULT_PLATFORM = "common-gen5"

DATABASE_URL = os.environ.get("DATABASE_URL")

EA_CACHE_SECONDS = 45

api = FC27API(platform=DEFAULT_PLATFORM)

cache_lock = threading.Lock()

club_cache = {
    "data": None,
    "updated": 0
}

database_ready = False


# --------------------------------------------------
# DATABASE CONNECTION
# --------------------------------------------------

def get_db():

    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL is missing from Render environment variables."
        )

    database_url = DATABASE_URL.strip()

    # Support postgres:// URLs as well as postgresql:// URLs.
    if database_url.startswith("postgres://"):
        database_url = database_url.replace(
            "postgres://",
            "postgresql://",
            1
        )

    return psycopg.connect(
        database_url,
        row_factory=dict_row,
        connect_timeout=15,
        sslmode="require"
    )


# --------------------------------------------------
# DATABASE INITIALISATION
# --------------------------------------------------

def initialise_database():

    global database_ready

    try:

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS contracts (
                        id SERIAL PRIMARY KEY,
                        player_name VARCHAR(40) NOT NULL,
                        games INTEGER NOT NULL,
                        submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                """)

                # Ensure existing installations have the expected columns.
                cursor.execute("""
                    ALTER TABLE contracts
                    ADD COLUMN IF NOT EXISTS player_name VARCHAR(40)
                """)

                cursor.execute("""
                    ALTER TABLE contracts
                    ADD COLUMN IF NOT EXISTS games INTEGER
                """)

                cursor.execute("""
                    ALTER TABLE contracts
                    ADD COLUMN IF NOT EXISTS submitted_at
                    TIMESTAMPTZ DEFAULT NOW()
                """)

                cursor.execute("""
                    CREATE INDEX IF NOT EXISTS
                    contracts_submitted_at_idx
                    ON contracts (submitted_at DESC)
                """)

        database_ready = True

        print("Database initialised successfully.")

        return True

    except Exception as error:

        database_ready = False

        print("Database initialisation failed:", repr(error))

        return False


def ensure_database():

    global database_ready

    if not database_ready:
        if not initialise_database():
            raise RuntimeError(
                "The contracts database is unavailable. "
                "Check DATABASE_URL and the Render logs."
            )


# --------------------------------------------------
# DATA HELPERS
# --------------------------------------------------

def records_from_response(result):

    if isinstance(result, list):
        return result

    if isinstance(result, dict):

        for key in (
            "records",
            "data",
            "results",
            "items"
        ):

            value = result.get(key)

            if isinstance(value, list):
                return value

    return []


def safe_api_call(function, *args, **kwargs):

    try:

        return function(*args, **kwargs)

    except FC27APIError as error:

        print("EA API error:", error)

        raise

    except Exception as error:

        print("Unexpected EA API error:", error)

        raise


# --------------------------------------------------
# PLAYER RATING NORMALISATION
# --------------------------------------------------

def normalise_player_ratings(players):

    """
    Preserve all original EA fields.

    If EA supplies an average rating under a recognised
    field name, expose it as averageRating as well.

    No ratings are invented.
    """

    if not isinstance(players, list):
        return players

    average_keys = (
        "averageRating",
        "average_rating",
        "avgRating",
        "avg_rating",
        "ratingAverage",
        "rating_average"
    )

    for player in players:

        if not isinstance(player, dict):
            continue

        existing_average = None

        for key in average_keys:

            value = player.get(key)

            if value is not None and value != "":

                existing_average = value
                break

        if existing_average is not None:

            player["averageRating"] = existing_average

    return players


# --------------------------------------------------
# EA CLUB DATA
# --------------------------------------------------

def fetch_club_data(club_id):

    print("Fetching EA data for club:", club_id)

    errors = {}

    info = {}
    overall = {}
    members = []
    career_members = []

    # Club information
    try:

        info = safe_api_call(
            api.get_club_details,
            club_id
        ) or {}

    except Exception as error:

        errors["clubDetails"] = str(error)

    # Overall club statistics
    try:

        overall = safe_api_call(
            api.get_club_overall_stats,
            club_id
        ) or {}

    except Exception as error:

        errors["overallStats"] = str(error)

    # Current member statistics
    try:

        members = records_from_response(
            safe_api_call(
                api.get_member_stats,
                club_id
            )
        )

        members = normalise_player_ratings(members)

    except Exception as error:

        errors["memberStats"] = str(error)

    # Career member statistics
    try:

        career_members = records_from_response(
            safe_api_call(
                api.get_member_career_stats,
                club_id
            )
        )

        career_members = normalise_player_ratings(
            career_members
        )

    except Exception as error:

        errors["careerMemberStats"] = str(error)

    # Match data
    matches = {}
    match_players = {}
    match_errors = {}

    match_types = [
        "leagueMatch",
        "playoffMatch",
        "friendlyMatch"
    ]

    for match_type in match_types:

        # Get matches
        try:

            match_result = safe_api_call(
                api.get_club_matches,
                club_id,
                match_type=match_type,
                count=10,
                output="records"
            )

            matches[match_type] = records_from_response(
                match_result
            )

        except Exception as error:

            matches[match_type] = []

            match_errors[match_type] = {
                "matches": str(error)
            }

        # Get individual player records and match events
        try:

            player_result = safe_api_call(
                api.get_match_players,
                club_id,
                match_type=match_type,
                count=10,
                include_events=True,
                output="records"
            )

            match_players[match_type] = records_from_response(
                player_result
            )

        except Exception as error:

            match_players[match_type] = []

            if match_type not in match_errors:
                match_errors[match_type] = {}

            match_errors[match_type]["players"] = str(error)

    return {
        "info": info,
        "overall": overall,
        "members": members,
        "careerMembers": career_members,
        "matches": matches,
        "matchPlayers": match_players,
        "matchErrors": match_errors,
        "platform": DEFAULT_PLATFORM,
        "clubId": str(club_id),
        "cached": False,
        "lastUpdated": datetime.now(timezone.utc).isoformat()
    }


# --------------------------------------------------
# CACHED EA DATA
# --------------------------------------------------

def get_club_data(club_id):

    current_time = time.time()

    with cache_lock:

        cached_data = club_cache["data"]

        cache_age = (
            current_time - club_cache["updated"]
        )

        if (
            cached_data is not None
            and cached_data.get("clubId") == str(club_id)
            and cache_age < EA_CACHE_SECONDS
        ):

            result = dict(cached_data)

            result["cached"] = True

            return result

    fresh_data = fetch_club_data(club_id)

    with cache_lock:

        club_cache["data"] = fresh_data

        club_cache["updated"] = time.time()

    return fresh_data


# --------------------------------------------------
# WEBSITE
# --------------------------------------------------

@app.route("/")
def home():

    return send_from_directory(
        "static",
        "index.html"
    )


# --------------------------------------------------
# EA CLUB API
# --------------------------------------------------

@app.route("/api/club/<club_id>", methods=["GET"])
def club_endpoint(club_id):

    try:

        data = get_club_data(club_id)

        return jsonify(data)

    except FC27APIError as error:

        print("EA club endpoint error:", error)

        return jsonify({
            "error": "EA API request failed",
            "details": str(error)
        }), 502

    except Exception as error:

        print("Club endpoint error:", error)

        return jsonify({
            "error": "Could not load club data",
            "details": str(error)
        }), 500


# --------------------------------------------------
# CLUB SEARCH
# --------------------------------------------------

@app.route("/api/search", methods=["GET"])
def search_clubs():

    query = request.args.get(
        "name",
        ""
    ).strip()

    if not query:

        return jsonify({
            "error": "Please provide a club name."
        }), 400

    try:

        result = safe_api_call(
            api.search_clubs,
            query
        )

        return jsonify({
            "results": records_from_response(result)
        })

    except Exception as error:

        print("Club search error:", error)

        return jsonify({
            "error": "Club search failed",
            "details": str(error)
        }), 502


# --------------------------------------------------
# GET SHARED CONTRACTS
# --------------------------------------------------

@app.route("/api/contracts", methods=["GET"])
def get_contracts():

    try:

        ensure_database()

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        id,
                        player_name,
                        games,
                        submitted_at
                    FROM contracts
                    ORDER BY submitted_at DESC NULLS LAST, id DESC
                """)

                rows = cursor.fetchall()

        contracts = []

        for row in rows:

            submitted_at = row["submitted_at"]

            contracts.append({

                "id": row["id"],

                "playerName": row["player_name"],

                "games": row["games"],

                "submittedAt": (
                    submitted_at.isoformat()
                    if submitted_at
                    else None
                )

            })

        return jsonify({
            "contracts": contracts
        })

    except Exception as error:

        print("Contract loading error:", repr(error))

        return jsonify({
            "error": "Could not load contracts",
            "details": str(error)
        }), 500


# --------------------------------------------------
# SUBMIT CONTRACT
# --------------------------------------------------

@app.route("/api/contracts", methods=["POST"])
def submit_contract():

    data = request.get_json(silent=True) or {}

    name = str(
        data.get("name", "")
    ).strip()

    games = data.get("games")

    if not name:

        return jsonify({
            "error": "Player name is required."
        }), 400

    if len(name) > 40:

        return jsonify({
            "error": "Player name must be 40 characters or fewer."
        }), 400

    try:

        games = int(games)

    except (TypeError, ValueError):

        return jsonify({
            "error": "Games must be a whole number."
        }), 400

    if games < 1 or games > 100:

        return jsonify({
            "error": "Games must be between 1 and 100."
        }), 400

    try:

        ensure_database()

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute("""
                    INSERT INTO contracts (
                        player_name,
                        games
                    )
                    VALUES (%s, %s)
                    RETURNING
                        id,
                        player_name,
                        games,
                        submitted_at
                """, (name, games))

                row = cursor.fetchone()

        return jsonify({

            "success": True,

            "contract": {

                "id": row["id"],

                "playerName": row["player_name"],

                "games": row["games"],

                "submittedAt": (
                    row["submitted_at"].isoformat()
                    if row["submitted_at"]
                    else None
                )

            }

        }), 201

    except Exception as error:

        print("Contract submission error:", repr(error))

        return jsonify({
            "error": "Could not submit contract",
            "details": str(error)
        }), 500


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

@app.route("/health", methods=["GET"])
def health():

    db_connected = False
    db_error = None

    try:

        ensure_database()

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute("SELECT 1")

                cursor.fetchone()

        db_connected = True

    except Exception as error:

        db_error = str(error)

    return jsonify({

        "status": "online",

        "club": "Del Mango CF",

        "clubId": CLUB_ID,

        "platform": DEFAULT_PLATFORM,

        "databaseConfigured": bool(DATABASE_URL),

        "databaseReady": database_ready,

        "databaseConnected": db_connected,

        "databaseError": db_error

    })


# --------------------------------------------------
# STARTUP
# --------------------------------------------------

initialise_database()


if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False
    )
