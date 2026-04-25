# BOT IA

Objectif: This project is to create a bot AI that open google chrome and log in into facebook

Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

py -m venv .venv
.\.venv\Scripts\Activate.ps1

py -m pip install --upgrade pip
pip install playwright

py .\facebook_scraper.py
