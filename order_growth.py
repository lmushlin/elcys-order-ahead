from datetime import timedelta
from eastern_time import eastern_now

# Midpoint of Ella's estimate of 700 to 1,000 pre-launch orders per week
WEEKLY_BASELINE = 850

# Goal: 5% more orders than before online ordering
GOAL_PERCENT = 5

# Open days per week (closed Sundays)
OPEN_DAYS_PER_WEEK = 6


# Count open days (not Sundays) from first_day to last_day, stopping at today
def open_days(first_day, last_day):
    last_day = min(last_day, eastern_now().date())
    days = (last_day - first_day).days + 1
    return sum((first_day + timedelta(days=n)).weekday() != 6 for n in range(max(days, 0)))


# Compare online orders (each one an extra order) to the pre-launch baseline for the same open days
def order_growth(order_count, first_day, last_day):
    days = open_days(first_day, last_day)
    if days == 0:
        return None
    baseline = WEEKLY_BASELINE / OPEN_DAYS_PER_WEEK * days
    return {
        'growth_percent': round(order_count / baseline * 100, 1),
        'extra_orders': order_count,
        'open_days': days,
    }
