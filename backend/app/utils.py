from datetime import datetime, timedelta

def get_current_date() -> str:
    """Returns the current date as a string in YYYYMMDD format."""
    return datetime.now().strftime("%Y%m%d")

def get_week_ago_date() -> str:
    """Returns the date one week ago as a string in YYYYMMDD format."""
    week_ago = datetime.now() - timedelta(days=7)
    return week_ago.strftime("%Y%m%d")