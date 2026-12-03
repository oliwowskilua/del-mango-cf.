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

app = Flask(__name__, static_folder="static")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DEFAULT_PLATFORM = "common-gen5"
DEFAULT_CLUB_ID = "2450330"
DATABASE_URL = os.environ.get("DATABASE_URL")

api = FC27API(
    platform=DEFAULT_PLATFORM,
    timeout=25,
    timezone="Europe/Stockholm",
    output="raw"
)

CACHE_SECONDS = 45
club_cache = {}
club_cache_lock = Lock()


# ----------------------------------------
# NEON POSTGRESQL DATABASE
# ----------------------------------------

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


# ----------------------------------------
# MAIN WEBSITE
# ----------------------------------------

@app.get("/")
def index():
    return send_from_directory("static", "index.html")


# ----------------------------------------
# EA CLUB SEARCH
# ----------------------------------------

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
