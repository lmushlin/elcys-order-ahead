from datetime import datetime
from zoneinfo import ZoneInfo

# Current Eastern time without timezone info, to match the times saved in the database
def eastern_now():
    return datetime.now(ZoneInfo('America/New_York')).replace(tzinfo=None)
