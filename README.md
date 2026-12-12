# EasyDm
Application pensée et créée par Dr. GUISSOU Gabryel Frederic (Travis)

## Structure
- `frontend/` : html, css, js, config.json (site statique, GitHub Pages)
- `backend/` : app.py (Flask), schema.sql (SQLite), styles.json, requirements.txt

## Lancer en local
1. `cd backend && pip install -r requirements.txt`
2. `export ANTHROPIC_API_KEY=ta_cle` puis `python app.py` (http://localhost:5000)
3. Ouvre `frontend/index.html` (ou `python -m http.server` dans `frontend/`).

## Mise en ligne
- **Frontend** : pousse `frontend/` sur GitHub, active GitHub Pages.
- **Backend** : GitHub Pages ne fait pas tourner Python. Héberge `backend/` sur Render, Railway ou ton propre serveur (`gunicorn app:app`), avec les variables de `.env.example`.
- Mets l’adresse du backend dans `frontend/config.json` (`api_url`) et ton site dans `ALLOWED_ORIGIN`.
