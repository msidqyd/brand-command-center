# Milestone 0 - spike (about 1 hour)

Goal: find out which platform lets us read price, original price, sold count, rating and
review count from public product pages reliably. Done when: platform chosen.

## Run it (Windows, Anaconda prompt or PowerShell)
Keep the virtual environment OUTSIDE OneDrive so it does not sync thousands of files.

    cd %USERPROFILE%\OneDrive\Documents\Automate\brand-command-center
    python -m venv %USERPROFILE%\venvs\bcc
    %USERPROFILE%\venvs\bcc\Scripts\activate
    pip install -r requirements.txt
    playwright install chromium
    python spike\test_platform.py

(PowerShell: use `$env:USERPROFILE` and `& "$env:USERPROFILE\venvs\bcc\Scripts\Activate.ps1"`.)

## Before running
1. Open spike\urls.txt and paste 10 product links per platform.
2. A Chromium window opens by itself. Do not click in it. If a page asks for login or
   verification, the script marks it BLOCKED and moves on. Do not try to get around it.

## Decide
- Pick the platform with the most fields found AND the fewest BLOCKED/TIMEOUT.
- Rule of thumb: price + sold + rating on 8 of 10 pages, and 2 or fewer blocked.
- If both are weak, send report.csv back to Claude and we pick another approach.
