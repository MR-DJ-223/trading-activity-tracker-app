# Tested versions

`requirements.txt` uses ranges so `pip` can pick wheels that match whatever Python a laptop has.
This exact set was verified on 2 December 2026 (Windows 11, Python 3.12.10): 128 unit tests, the
end-to-end HTTP flow and a headless-Chrome check of every page in both themes.

| Package | Version |
|---|---|
| Python | 3.12.10 (supported 3.10+; syntax checked against 3.10) |
| Flask | 3.1.3 |
| Werkzeug | 3.1.9 |
| SQLAlchemy | 2.1.9 |
| numpy | 2.5.5 |
| pandas | 3.1.2 |
| scipy | 1.18.1 |
| requests | 2.34.2 |
| yfinance | 1.8.0 |
| python-dotenv | 1.2.4 |
| bcrypt | 5.0.0 |
| waitress | 3.0.2 |
| pyflakes (dev) | 4.1.0 |

To pin exactly this set on a Python 3.12 machine:
`pip install Flask==3.1.3 SQLAlchemy==2.1.9 numpy==2.5.5 pandas==3.1.2 scipy==1.18.1 requests==2.34.2 yfinance==1.8.0 python-dotenv==1.2.4 bcrypt==5.0.0 waitress==3.0.2`
