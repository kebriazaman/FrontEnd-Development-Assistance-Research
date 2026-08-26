# Runnable demo target

1. `npm install`
2. terminal A: `python mock_api.py`
3. terminal B: `npm run dev -- --host 127.0.0.1 --port 5173`
4. Initialize the analyzer for this directory with API host `127.0.0.1`.
5. Start `fda monitor` and configure a development browser/profile to use its proxy.
6. Open the Vite page. The v1 schema is stored.
7. Change `api_version.txt` from `v1` to `v2`, reload the page, and the API response changes from `customerName` to `fullName`.
8. With a real configured LLM provider, the complete workflow should propose a focused `ProfileHeader.jsx` adaptation, validate it, run the hybrid regression suite, and create `review_bundle.json`.
