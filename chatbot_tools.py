# Read-only tools Gemini can call to look up Elcy's data
# (no customer contact info, card details or staff accounts, and nothing here changes data)
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from flask import current_app
from sqlalchemy import func
from models import db, Order, OrderItem, OrderStatusEvent, Payment, Customer, MenuItem, MenuCategory
from square_service import get_square_client
from order_growth import order_growth, WEEKLY_BASELINE, GOAL_PERCENT

# Most rows a tool sends back, so answers stay quick
MAX_ROWS = 50

# Statuses that don't count as placed orders
NOT_PLACED = ['Cart', 'Cancelled']


# Turn 'YYYY-MM-DD' dates into a start time and an end time (the end date is included)
def date_range(start_date, end_date):
    start = datetime.strptime(start_date, '%Y-%m-%d')
    end = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
    return start, end


def get_sales_summary(start_date: str, end_date: str) -> dict:
    """Totals for placed orders between two dates (both included): order count, paid revenue,
    average order, orders per hour of the day, orders and paid revenue per weekday, busiest day
    (by order count), the top 5 drinks and order growth over the pre-launch baseline.

    Args:
        start_date: First day to include, as YYYY-MM-DD.
        end_date: Last day to include, as YYYY-MM-DD.
    """
    start, end = date_range(start_date, end_date)
    # Placed orders in the period and their paid payments
    orders = Order.query.filter(Order.status.notin_(NOT_PLACED),
        Order.placed_at >= start, Order.placed_at < end).all()
    order_ids = [order.order_id for order in orders]
    paid_payments = Payment.query.filter(Payment.order_id.in_(order_ids),
        Payment.status == 'Paid').all()
    revenue = sum(payment.amount for payment in paid_payments)

    # Count orders by hour and by weekday
    orders_by_hour = {}
    orders_by_weekday = {}
    for order in orders:
        hour = order.placed_at.strftime('%H:00')
        weekday = order.placed_at.strftime('%A')
        orders_by_hour[hour] = orders_by_hour.get(hour, 0) + 1
        orders_by_weekday[weekday] = orders_by_weekday.get(weekday, 0) + 1

    # Add up paid revenue by weekday
    order_days = {order.order_id: order.placed_at.strftime('%A') for order in orders}
    revenue_by_weekday = {}
    for payment in paid_payments:
        weekday = order_days[payment.order_id]
        revenue_by_weekday[weekday] = revenue_by_weekday.get(weekday, 0) + payment.amount

    # Five best-selling drinks
    top_drinks = db.session.query(OrderItem.item_name, func.sum(OrderItem.quantity)).join(
        Order, OrderItem.order_id == Order.order_id).filter(
        Order.status.notin_(NOT_PLACED), Order.placed_at >= start, Order.placed_at < end
    ).group_by(OrderItem.item_name).order_by(func.sum(OrderItem.quantity).desc()).limit(5).all()

    return {
        'date_range': f'{start_date} to {end_date}',
        'orders': len(orders),
        'paid_revenue': round(revenue, 2),
        'average_order': round(revenue / len(orders), 2) if orders else 0,
        'orders_by_hour': dict(sorted(orders_by_hour.items())),
        'orders_by_weekday': orders_by_weekday,
        'revenue_by_weekday': {day: round(amount, 2) for day, amount in revenue_by_weekday.items()},
        'busiest_day': max(orders_by_weekday, key=orders_by_weekday.get) if orders else 'No orders',
        'top_drinks': {name: int(quantity) for name, quantity in top_drinks},
        'weekly_baseline_orders': WEEKLY_BASELINE,
        'goal_growth_percent': GOAL_PERCENT,
        'order_growth': order_growth(len(orders), start.date(), end.date() - timedelta(days=1)) or 'Closed (no open days)',
    }


def get_orders(start_date: str, end_date: str, first_hour: int = 0, last_hour: int = 23,
               oldest_first: bool = True, limit: int = 20) -> list:
    """Individual placed orders between two dates (both included), optionally only within certain
    hours of the day. Each order has its number, time placed, status, total, customer name and drinks.

    Args:
        start_date: First day to include, as YYYY-MM-DD.
        end_date: Last day to include, as YYYY-MM-DD.
        first_hour: Earliest hour of the day to include, 0-23 (7 means from 7:00 AM).
        last_hour: Latest hour of the day to include, 0-23 (10 means up to 10:59 AM).
        oldest_first: True lists the earliest order first (use for "first order"); False lists the newest first.
        limit: Most orders to return (up to 50).
    """
    start, end = date_range(start_date, end_date)
    query = db.session.query(Order, Customer.cName).outerjoin(
        Customer, Order.customer_id == Customer.customer_id).filter(
        Order.status.notin_(NOT_PLACED), Order.placed_at >= start, Order.placed_at < end,
        func.strftime('%H', Order.placed_at).between(f'{first_hour:02d}', f'{last_hour:02d}'))
    order_by = Order.placed_at.asc() if oldest_first else Order.placed_at.desc()
    rows = query.order_by(order_by).limit(min(limit, MAX_ROWS)).all()

    # One entry per order, with its drinks
    orders = []
    for order, customer_name in rows:
        items = OrderItem.query.filter_by(order_id=order.order_id).all()
        orders.append({
            'order_number': f'A-{order.order_id}',
            'placed_at': order.placed_at.strftime('%A %Y-%m-%d %I:%M %p'),
            'status': order.status,
            'total': round(order.total or 0, 2),
            'customer_name': customer_name or 'Guest',
            'drinks': [f'{item.quantity} x {item.item_name}' for item in items],
        })
    return orders


def get_drink_sales(start_date: str, end_date: str, first_hour: int = 0, last_hour: int = 23) -> list:
    """How many of each drink sold between two dates (both included), optionally only within certain
    hours of the day (for example a morning rush), sorted from best seller down, with item revenue
    and the drink's menu category (for example Smoothies), so category totals can be added up.

    Args:
        start_date: First day to include, as YYYY-MM-DD.
        end_date: Last day to include, as YYYY-MM-DD.
        first_hour: Earliest hour of the day to include, 0-23.
        last_hour: Latest hour of the day to include, 0-23.
    """
    start, end = date_range(start_date, end_date)
    rows = db.session.query(OrderItem.item_name, MenuCategory.name, func.sum(OrderItem.quantity),
        func.sum(OrderItem.quantity * OrderItem.unit_price)).join(
        Order, OrderItem.order_id == Order.order_id).outerjoin(
        MenuItem, OrderItem.menu_item_id == MenuItem.menu_item_id).outerjoin(
        MenuCategory, MenuItem.category_id == MenuCategory.category_id).filter(
        Order.status.notin_(NOT_PLACED), Order.placed_at >= start, Order.placed_at < end,
        func.strftime('%H', Order.placed_at).between(f'{first_hour:02d}', f'{last_hour:02d}')
    ).group_by(OrderItem.item_name, MenuCategory.name).order_by(func.sum(OrderItem.quantity).desc()).all()
    return [{'drink': name, 'category': category or 'Unknown', 'quantity_sold': int(quantity),
             'item_revenue': round(revenue or 0, 2)} for name, category, quantity, revenue in rows]


def get_top_customers(start_date: str, end_date: str, limit: int = 5) -> list:
    """Customers who placed the most orders between two dates (both included), grouped by the name
    typed at checkout, with their order count and total spent. Names only, no contact details.

    Args:
        start_date: First day to include, as YYYY-MM-DD.
        end_date: Last day to include, as YYYY-MM-DD.
        limit: How many customers to return (up to 50).
    """
    start, end = date_range(start_date, end_date)
    rows = db.session.query(Customer.cName, func.count(Order.order_id), func.sum(Order.total)).join(
        Order, Order.customer_id == Customer.customer_id).filter(
        Order.status.notin_(NOT_PLACED), Order.placed_at >= start, Order.placed_at < end
    ).group_by(Customer.cName).order_by(func.count(Order.order_id).desc(),
        func.sum(Order.total).desc()).limit(min(limit, MAX_ROWS)).all()
    return [{'customer_name': name, 'orders': count, 'total_spent': round(spent or 0, 2)}
            for name, count, spent in rows]


def get_prep_times(start_date: str, end_date: str, first_hour: int = 0, last_hour: int = 23) -> dict:
    """How long orders took from being placed to being marked Ready by staff, between two dates
    (both included), optionally only within certain hours of the day. This includes time waiting in
    the queue. Gives the overall average and the average for orders containing each drink, in minutes,
    with how many orders each average is based on.

    Args:
        start_date: First day to include, as YYYY-MM-DD.
        end_date: Last day to include, as YYYY-MM-DD.
        first_hour: Earliest hour of the day to include, 0-23.
        last_hour: Latest hour of the day to include, 0-23.
    """
    start, end = date_range(start_date, end_date)
    # Each order's first Ready time, for orders placed in the period
    rows = db.session.query(Order.order_id, Order.placed_at, func.min(OrderStatusEvent.changed_at)).join(
        OrderStatusEvent, OrderStatusEvent.order_id == Order.order_id).filter(
        OrderStatusEvent.status == 'Ready', Order.status.notin_(NOT_PLACED),
        Order.placed_at >= start, Order.placed_at < end,
        func.strftime('%H', Order.placed_at).between(f'{first_hour:02d}', f'{last_hour:02d}')
    ).group_by(Order.order_id, Order.placed_at).all()

    # Minutes from placed to Ready, overall and for each drink in the order
    all_minutes = []
    minutes_by_drink = {}
    for order_id, placed_at, ready_at in rows:
        minutes = (ready_at - placed_at).total_seconds() / 60
        all_minutes.append(minutes)
        for item in OrderItem.query.filter_by(order_id=order_id).all():
            minutes_by_drink.setdefault(item.item_name, []).append(minutes)

    return {
        'date_range': f'{start_date} to {end_date}',
        'orders_measured': len(all_minutes),
        'average_minutes_to_ready': round(sum(all_minutes) / len(all_minutes), 1) if all_minutes else 'No orders marked Ready',
        'by_drink': {drink: {'average_minutes': round(sum(times) / len(times), 1), 'orders': len(times)}
                     for drink, times in sorted(minutes_by_drink.items())},
    }


def get_menu() -> list:
    """Every drink on the menu with its category, base price and whether it is currently available online."""
    rows = db.session.query(MenuItem, MenuCategory.name).outerjoin(
        MenuCategory, MenuItem.category_id == MenuCategory.category_id).filter(
        MenuItem.is_active.isnot(False)).order_by(MenuItem.name).all()
    return [{'drink': item.name, 'category': category or 'Unknown', 'base_price': round(item.base_price or 0, 2),
             'available_online': bool(item.is_available)} for item, category in rows]


def get_square_sales(start_date: str, end_date: str) -> dict:
    """Payments recorded in Square between two dates (both included): how many, the completed
    total, and a count by status. The completed total already includes online orders paid through this app
    plus in-store sales, so never add it to get_sales_summary revenue. In-store sales are roughly the Square
    completed total minus our online paid revenue for the same dates.

    Args:
        start_date: First day to include, as YYYY-MM-DD.
        end_date: Last day to include, as YYYY-MM-DD.
    """
    start, end = date_range(start_date, end_date)
    eastern = ZoneInfo('America/New_York')
    payments = get_square_client().payments.list(
        begin_time=start.replace(tzinfo=eastern).isoformat(),
        end_time=end.replace(tzinfo=eastern).isoformat(),
        location_id=current_app.config['SQUARE_LOCATION_ID'])

    # Count payments by status and add up the completed ones (amounts are in cents)
    count = 0
    completed_total = 0
    by_status = {}
    for payment in payments:
        count += 1
        by_status[payment.status] = by_status.get(payment.status, 0) + 1
        if payment.status == 'COMPLETED':
            completed_total += payment.amount_money.amount / 100
    return {'date_range': f'{start_date} to {end_date}', 'payments': count,
            'completed_total': round(completed_total, 2), 'by_status': by_status}


# The tools Gemini is allowed to call
TOOLS = [get_sales_summary, get_orders, get_drink_sales, get_top_customers, get_prep_times, get_menu, get_square_sales]