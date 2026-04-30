import pandas as pd
from datetime import datetime
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
import os

# ── SETTINGS ──────────────────────────────────────────────
SPREADSHEET_ID = 'YOUR_SPREADSHEET_ID_HERE'  # ← paste your ID
SOURCE_TAB     = 'DogWalking'                # ← your dog walking tab name
METRIC_TAB     = 'Dog Metric'                # ← your new tab name

SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/calendar'
]
# ──────────────────────────────────────────────────────────

def authenticate():
    """Log in to Google and return credentials."""
    creds = None
    if os.path.exists('token.json'):
        creds = Credentials.from_authorized_user_file('token.json', SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        with open('token.json', 'w') as token:
            token.write(creds.to_json())
    return creds

def read_dog_walking_data(service):
    """Read all rows from your dog walking sheet."""
    result = service.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID,
        range=f'{SOURCE_TAB}!A1:U200'
    ).execute()
    rows = result.get('values', [])

    # Find the first non-empty row as headers
    headers = None
    data_start = 0
    for i, row in enumerate(rows):
        if row:
            headers = row
            data_start = i + 1
            break

    if not headers:
        print("❌ Could not find headers in your sheet!")
        return pd.DataFrame()

    data = rows[data_start:]
    df = pd.DataFrame(data, columns=headers)
    return df

def clean_data(df):
    """Clean up columns so calculations work correctly."""
    # Remove $ signs and convert to numbers
    df['Total Pay']       = df['Total Pay'].str.replace('[$,]', '', regex=True)
    df['Total Pay']       = pd.to_numeric(df['Total Pay'], errors='coerce').fillna(0)
    df['Total Price ($)'] = df['Total Price ($)'].str.replace('[$,]', '', regex=True)
    df['Total Price ($)'] = pd.to_numeric(df['Total Price ($)'], errors='coerce').fillna(0)

    # Convert date column
    df['Date'] = pd.to_datetime(df['Date'], errors='coerce')
    df['Month'] = df['Date'].dt.strftime('%B %Y')  # e.g. "April 2026"

    return df

def calculate_metrics(df):
    """Summarize data by month for Dog Metric sheet."""
    metrics = []

    for month, group in df.groupby('Month', sort=False):
        completed  = group[group['Status'].str.contains('Complet', na=False)]
        rover      = group[group['Rover booking'].str.upper().isin(['Y', 'YES'])]
        direct     = group[~group['Rover booking'].str.upper().isin(['Y', 'YES'])]
        pending    = group[group['Payment Status'].str.contains('Open|Pending', na=False)]
        new_client = group.drop_duplicates(subset=['Owner First Name', 'Owner Last Name'])

        metrics.append([
            month,
            len(completed),
            f"${group['Total Pay'].sum():.2f}",
            f"${rover['Total Pay'].sum():.2f}",
            f"${direct['Total Pay'].sum():.2f}",
            group[['Owner First Name', 'Owner Last Name']].drop_duplicates().shape[0],
            len(new_client),
            f"${group['Total Pay'].mean():.2f}" if len(group) > 0 else '$0.00',
            group['Service Requested'].mode()[0] if len(group) > 0 else 'N/A',
            f"${pending['Total Pay'].sum():.2f}"
        ])

    return metrics

def write_dog_metric(service, metrics):
    """Write summary rows into the Dog Metric tab."""
    headers = [[
        'Month', 'Total Walks', 'Total Revenue', 'Rover Revenue',
        'Direct Revenue', 'Unique Clients', 'New Clients',
        'Avg Revenue Per Walk', 'Most Popular Service', 'Pending Payments'
    ]]

    # Write headers first
    service.spreadsheets().values().update(
        spreadsheetId=SPREADSHEET_ID,
        range=f'{METRIC_TAB}!A1',
        valueInputOption='RAW',
        body={'values': headers}
    ).execute()

    # Write data rows
    service.spreadsheets().values().update(
        spreadsheetId=SPREADSHEET_ID,
        range=f'{METRIC_TAB}!A2',
        valueInputOption='RAW',
        body={'values': metrics}
    ).execute()

    print(f"✅ Dog Metric updated with {len(metrics)} month(s) of data!")

def get_existing_events(creds):
    """Get all existing calendar events so we can check for duplicates."""
    service = build('calendar', 'v3', credentials=creds)
    
    existing = set()
    page_token = None
    
    while True:
        events_result = service.events().list(
            calendarId='primary',
            maxResults=500,
            pageToken=page_token,
            singleEvents=True,
            orderBy='startTime',
            timeMin='2026-01-01T00:00:00Z'
        ).execute()
        
        for event in events_result.get('items', []):
            title = event.get('summary', '')
            start = event.get('start', {}).get('dateTime', '')
            # Strip timezone offset so keys match consistently
            start_clean = start[:19] if start else ''
            existing.add(f"{title}|{start_clean}")
        
        page_token = events_result.get('nextPageToken')
        if not page_token:
            break
    
    print(f"  Found {len(existing)} existing calendar events")
    return existing

def sync_calendar(creds, df):
    """Create Google Calendar events from dog walking bookings."""
    service = build('calendar', 'v3', credentials=creds)

    # Get existing events to avoid duplicates
    print("  Checking for existing events...")
    existing_events = get_existing_events(creds)

    # Track how many events were created
    created  = 0
    skipped  = 0

    for _, row in df.iterrows():
        try:
            # Skip rows with no date or time
            if pd.isna(row['Date']) or not row['Time requested']:
                skipped += 1
                continue

            # Skip cancelled appointments
            if 'cancel' in str(row['Status']).lower():
                skipped += 1
                continue

            # Build start time from date + time requested
            date_str = row['Date'].strftime('%Y-%m-%d')
            time_str = str(row['Time requested']).strip()

            # Handle multiple time formats
            if 'AM' in time_str.upper() or 'PM' in time_str.upper():
                time_obj = datetime.strptime(time_str, '%I:%M %p')
                time_str = time_obj.strftime('%H:%M')
            elif ':' not in time_str:
                time_str = f"{time_str[:2]}:{time_str[2:]}"

            start_dt = f"{date_str}T{time_str}:00"

            # Calculate end time using walk length
            walk_mins = int(row['Walk Length (min)']) if row['Walk Length (min)'] else 30
            start_obj = pd.Timestamp(start_dt)
            end_obj   = start_obj + pd.Timedelta(minutes=walk_mins)
            end_dt    = end_obj.strftime('%Y-%m-%dT%H:%M:%S')

            # Build event title and description
            title = f"{row['Dog Name']} — {time_str}"
            

            event = {
                'summary': title,
                'start': {
                    'dateTime': start_dt,
                    'timeZone': 'America/Indiana/Indianapolis'
                },
                'end': {
                    'dateTime': end_dt,
                    'timeZone': 'America/Indiana/Indianapolis'
                },
                'colorId': '2' if 'Y' in str(row['Rover booking']).upper() else '7'
            }

            # Check for duplicate before inserting
            event_key = f"{title}|{start_dt[:19]}"
            if event_key in existing_events:
                skipped += 1
                print(f"  ⏭️  Already exists: {title} on {date_str}")
            else:
                service.events().insert(
                    calendarId='primary',
                    body=event
                ).execute()
                created += 1
                print(f"  📅 Added: {title} on {date_str}")

        except Exception as e:
            print(f"  ⚠️  Skipped a row due to error: {e}")
            skipped += 1
            continue

    print(f"\n✅ Calendar sync complete! {created} events created, {skipped} skipped.")

def delete_duplicate_events(creds):
    """Remove duplicate calendar events keeping only one of each."""
    service = build('calendar', 'v3', credentials=creds)
    
    seen = {}
    to_delete = []
    
    events_result = service.events().list(
        calendarId='primary',
        maxResults=500,
        singleEvents=True,
        orderBy='startTime',
        timeMin='2026-01-01T00:00:00Z'
    ).execute()
    
    for event in events_result.get('items', []):
        title     = event.get('summary', '')
        start     = event.get('start', {}).get('dateTime', '')
        key       = f"{title}|{start}"
        eventType = event.get('eventType', '')

        # Only process our dog walking events, skip birthdays etc.
        if eventType != 'default':
            continue
        if '—' not in title:  # our events always have a dash
            continue
        
        if key in seen:
            to_delete.append(event['id'])
        else:
            seen[key] = event['id']

    print(f"Found {len(to_delete)} duplicates to delete")
    print(f"Found {len(seen)} unique events to keep")
    
    for event_id in to_delete:
        service.events().delete(
            calendarId='primary',
            eventId=event_id
        ).execute()
    
    print(f"🗑️  Deleted {len(to_delete)} duplicate events!")

def main():
    creds   = authenticate()
    service = build('sheets', 'v4', credentials=creds)

    print("📖 Reading your dog walking data...")
    df = read_dog_walking_data(service)

    print("🧹 Cleaning data...")
    df = clean_data(df)

    print("📊 Calculating metrics...")
    metrics = calculate_metrics(df)

    print("✍️  Writing to Dog Metric tab...")
    write_dog_metric(service, metrics)

    print("📅 Syncing to Google Calendar...")
    sync_calendar(creds, df)

if __name__ == '__main__':
    main()