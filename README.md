# Lang Metric — Dog Walking Business Automation

**Built by Lang Metric, LLC**

## Overview
A Python data pipeline that automates business tracking for a dog walking 
service. Connects Google Sheets to Google Calendar, calculates monthly 
business metrics, and keeps everything in sync automatically.

## What It Does
- Reads booking data from Google Sheets
- Calculates monthly metrics (revenue, client growth, walk frequency)
- Writes a summary report to a dedicated metrics tab
- Auto-creates Google Calendar events for every booking
- Prevents duplicate calendar entries on repeat runs

## Tech Stack
- Python 3
- Google Sheets API
- Google Calendar API
- Pandas

## Setup
1. Clone this repository
2. Install dependencies:
   pip install google-auth google-auth-oauthlib google-auth-httplib2 google-api-python-   client pandas
3. Add your credentials.json from Google Cloud Console
4. Update SPREADSHEET_ID in dog_metric.py with your sheet ID
5. Run: python dog_metric.py

## Output
- Dog Metric tab: auto-populated monthly summary including total revenue, 
Rover vs direct revenue, unique clients, and pending payments
- Google Calendar: color-coded events for every booking (green = Rover, 
blue = direct)

## About Lang Metric, LLC
Lang Metric is a marketing data analytics business based in Indiana, 
helping small businesses turn their data into actionable insights.