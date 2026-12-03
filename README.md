# Del Mango CF — Clubhouse

Ready-to-deploy, read-only EA FC Pro Clubs stats website for **Del Mango CF**.
Platform setting: **PC + PS5 current generation** (`common-gen5`).
Requested region branding: **North Europe**.

## Publish it as a website (free Render tier)

1. Download and unzip this project.
2. Create a GitHub account (if you don't already have one), create a new **public repository** named `del-mango-cf`, and upload every file/folder from this ZIP.
3. Open https://render.com/ and sign in.
4. Choose **New → Blueprint** and connect the `del-mango-cf` GitHub repository. Render reads `render.yaml` and creates the website. If Blueprint isn't offered, choose **New → Web Service** and use:
   - Build command: `pip install -r requirements.txt`
   - Start command: `gunicorn app:app`
   - Plan: Free
5. Wait for deployment. Render gives you a public `*.onrender.com` address. Open it and it searches EA for `Del Mango CF`; if multiple clubs match, select the exact club.

The included Render configuration is already set up. You do not need to edit code or enter an EA password.

## EA data / club ID

The website searches EA's Clubs endpoint for the exact club name when it starts. I could not independently query EA's live endpoint from this environment, so I have not invented or hard-coded a Club ID. The website finds the club after deployment and shows matching results for you to select.

## Data limitations

EA's Pro Clubs endpoints are undocumented community-observed endpoints, not an official supported API. EA may change or block them. Search/match history may be incomplete; the public match endpoint returns a limited recent history (up to 10 per match type). The site cannot show matches EA no longer exposes. It is read-only and does not request EA login credentials.

North Europe is shown as your requested club branding; the raw EA region identifier is not presented as a verified geographic label.

## Local run (optional)

Python 3.10+:
```bash
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000

## Privacy

No EA password, API key, or personal account data is collected or stored by this app.
