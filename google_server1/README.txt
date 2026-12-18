Google (1997) demo server
Run:   python3 server.py        (Python 3, nothing to install)
Open:  http://localhost:8000    (or: python3 server.py 9000)
Edit index.json to add or change searchable pages.
JSON API: /api/search?searchterm=stanford&scope=web&num=10

Real Google results (optional)
  export GOOGLE_API_KEY=your_key
  export GOOGLE_CX=your_search_engine_id
  python3 server.py 8080
Without both variables it uses index.json. Google's Custom Search JSON API is closed
to new customers and shuts down on 2027-01-01, so a key only works if you already had access.
