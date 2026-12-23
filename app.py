from flask import Flask, render_template, redirect, url_for, abort, request, flash, session, jsonify
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash
from datetime import datetime, timedelta, time
from eastern_time import eastern_now
import os
import secrets
from sqlalchemy import func
import pandas as pd
import plotly.express as px
from models import db, UserAccount, Order, OrderStatusEvent, MenuItem, MenuCategory, OrderItem, OrderItemModifier, \
    ModifierOption, MenuItemModifier, StoreStatus, Customer, Payment
from kitchen_service import NEXT_STATUS, PREVIOUS_STATUS, kitchen_orders
from staff_access import signed_in_staff
from authorize import role_required
from square_service import charge_card, fetch_catalog, create_square_order
from chatbot import ask_elcy_ai
from order_growth import order_growth, open_days, GOAL_PERCENT
from decimal import Decimal, ROUND_HALF_EVEN


app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-only-change-me')

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'
# Keep the customer's cart for 1 day, even if they close the browser
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=1)
db.init_app(app)

# Square and Gemini keys come from environment variables, never from the code
app.config['SQUARE_APPLICATION_ID'] = os.environ.get('SQUARE_APPLICATION_ID', '')
app.config['SQUARE_ACCESS_TOKEN'] = os.environ.get('SQUARE_ACCESS_TOKEN', '')
app.config['SQUARE_LOCATION_ID'] = os.environ.get('SQUARE_LOCATION_ID', '')
app.config['GEMINI_API_KEY'] = os.environ.get('GEMINI_API_KEY', '')

# Set ELCYS_LOCAL_HOURS_OVERRIDE=1 in a local run configuration to test after hours.
LOCAL_HOURS_OVERRIDE = os.environ.get('ELCYS_LOCAL_HOURS_OVERRIDE') == '1'
# Minutes busy mode adds to every Order Ahead estimate
BUSY_MINUTES = 15

MENU_SORT_OPTIONS = {'name_asc', 'name_desc', 'status'}


def valid_menu_sort(value):
    """Return an allowed menu sort, defaulting safely for invalid input."""
    return value if value in MENU_SORT_OPTIONS else 'name_asc'


def sort_menu_items(items, sort, now, options=False):
    """Sort menu items by name or put currently paused items first."""
    if sort == 'status':
        items.sort(key=lambda item: (
            item.paused_until is None or item.paused_until <= now,
            item.name.lower()
        ))
    else:
        items.sort(key=lambda item: item.name.lower(), reverse=sort == 'name_desc')
    if options:
        items.sort(key=lambda item: item.group_name.lower())
    return items

# Cafe hours shown to customers on the homepage and footer (online ordering uses the schedule below)
BUSINESS_HOURS = [('Mon – Fri', '6:30 AM – 3:00 PM'),
                  ('Saturday', '8:00 AM – 3:00 PM'),
                  ('Sunday', 'Closed')]


# Find when online ordering next opens, using the cafe's weekly hours.
def next_ordering_open(now):
    for days_ahead in range(1, 8):
        open_date = (now + timedelta(days=days_ahead)).date()
        weekday = open_date.weekday()
        if weekday <= 4:
            open_time = time(6, 30)
        elif weekday == 5:
            open_time = time(8, 0)
        else:
            continue
        return datetime.combine(open_date, open_time)


# Return whether ordering is within cafe hours and the next opening if closed.
def ordering_schedule(now):
    if LOCAL_HOURS_OVERRIDE:
        return True, None

    weekday = now.weekday()
    if weekday == 6:
        return False, next_ordering_open(now)

    open_time = time(8, 0) if weekday == 5 else time(6, 30)
    close_time = time(15, 0)
    if now.time() < open_time:
        return False, datetime.combine(now.date(), open_time)
    if now.time() >= close_time:
        return False, next_ordering_open(now)
    return True, None


# Find the most recent opening time, which marks the daily reset point in pause controls.
def last_ordering_open(now):
    for days_back in range(0, 8):
        open_date = (now - timedelta(days=days_back)).date()
        weekday = open_date.weekday()
        if weekday <= 4:
            open_time = time(6, 30)
        elif weekday == 5:
            open_time = time(8, 0)
        else:
            continue
        candidate = datetime.combine(open_date, open_time)
        if candidate <= now:
            return candidate
    return None


# Clear an expired or previous-day store pause the first time the app is used.
def reset_store_pause_if_due(store_status, now):
    if store_status is None or store_status.online_ordering_open:
        return False

    last_open = last_ordering_open(now)
    pause_expired = store_status.resume_at is not None and store_status.resume_at <= now
    reset_at_open = last_open is not None and (
        store_status.updated_at is None or store_status.updated_at < last_open
    )
    if not pause_expired and not reset_at_open:
        return False

    store_status.online_ordering_open = True
    store_status.pause_message = None
    store_status.resume_at = None
    store_status.updated_by_user_account_id = None
    store_status.updated_at = now
    db.session.commit()
    return True


# Check the store-wide pause after applying any due automatic reset.
def store_pause_is_active(store_status, now):
    if store_status is None:
        return False
    reset_store_pause_if_due(store_status, now)
    return not store_status.online_ordering_open


# End a pause at the next opening if an employee sets it while ordering is closed.
def pause_expiry(now, minutes=None):
    if LOCAL_HOURS_OVERRIDE:
        if minutes is not None:
            return now + timedelta(minutes=minutes)
        rest_of_day_expiry = now.replace(hour=15, minute=0, second=0, microsecond=0)
        if rest_of_day_expiry <= now:
            rest_of_day_expiry += timedelta(days=1)
        return rest_of_day_expiry

    schedule_open, next_open = ordering_schedule(now)
    if not schedule_open:
        if minutes is not None:
            requested_expiry = now + timedelta(minutes=minutes)
            return min(requested_expiry, next_open)
        return next_open
    if minutes is None:
        return now.replace(hour=15, minute=0, second=0, microsecond=0)
    requested_expiry = now + timedelta(minutes=minutes)
    closing_time = now.replace(hour=15, minute=0, second=0, microsecond=0)
    return min(requested_expiry, closing_time)


# Clear item pause records after closing, or any expired item pauses while open.
def reset_item_pauses_if_due(now):
    schedule_open, _ = ordering_schedule(now)
    query = MenuItem.query.filter(MenuItem.paused_until.isnot(None))
    if schedule_open:
        query = query.filter(MenuItem.paused_until <= now)
    paused_items = query.all()
    paused_items.extend(ModifierOption.query.filter(ModifierOption.paused_until <= now).all())
    if not paused_items:
        return
    for item in paused_items:
        item.paused_until = None
    db.session.commit()


# Cart Helper Functions (shared by the order, customize, and checkout routes)

# Read the customer's cart from their session: a list of drinks (one dict per drink), or an empty list
def get_cart():
    return session.get('cart', [])

# Save the cart back into the session, and keep it after the browser closes
def save_cart(cart):
    session['cart'] = cart
    session.permanent = True
    session.modified = True

# Take out any drink that staff switched off, paused or removed since it was added, and tell the customer
def remove_unavailable_items(cart):
    now = eastern_now()
    kept_lines = []
    for cart_line in cart:
        menu_item = MenuItem.query.filter_by(menu_item_id=cart_line['menu_item_id'], is_active=True).first()
        item_paused = menu_item is not None and menu_item.paused_until is not None and menu_item.paused_until > now
        if menu_item is not None and menu_item.is_available and not item_paused:
            kept_lines.append(cart_line)
        else:
            flash(f"{cart_line['name']} is no longer available and was removed from your order.", 'error')
    if len(kept_lines) != len(cart):
        save_cart(kept_lines)
    return kept_lines

# Look up the add-ons (name and price) for one cart line, from the ModifierOption table
def get_line_modifiers(cart_line):
    modifiers = []
    for modifier_id in cart_line['modifier_ids']:
        modifier = ModifierOption.query.filter_by(modifier_id=modifier_id).first()
        if modifier:
            modifiers.append(modifier)
    return modifiers

# Price of one cart line: (base price + its add-on prices) x quantity
def cart_line_total(cart_line):
    modifiers = get_line_modifiers(cart_line)
    return (cart_line['unit_price'] + sum(modifier.price_adjustment for modifier in modifiers)) * cart_line['quantity']

# Subtotal of the whole cart (before tax): every cart line added together
def cart_total(cart):
    return sum(cart_line_total(cart_line) for cart_line in cart)

# Calculate sales tax using the same rounding method as Square.
def calculate_tax(subtotal):
    return float(
        (Decimal(str(subtotal)) * Decimal('0.06')).quantize(
            Decimal('0.01'), rounding=ROUND_HALF_EVEN
        )
    )

# Estimate when this cart would be ready based on the kitchen queue and drink prep times
def estimate_ready_time(cart):
    now = eastern_now()

    orders_ahead = Order.query.filter(
        Order.status.in_(['Received', 'In Prep'])
    ).all()

    queue_clear_at = max(
        [order.estimated_ready_at for order in orders_ahead if order.estimated_ready_at] + [now]
    )

    prep_minutes = sum(
        MenuItem.query.filter_by(
            menu_item_id=cart_line['menu_item_id']
        ).first().prep_minutes * cart_line['quantity']
        for cart_line in cart
    )

    # Add the busy mode minutes while staff have it turned on
    extra_minutes = busy_minutes_now(StoreStatus.query.first(), now)

    return queue_clear_at + timedelta(minutes=prep_minutes + extra_minutes)

# Extra minutes from busy mode, or 0 when busy mode is off or has ended at closing
def busy_minutes_now(store_status, now):
    if store_status is None or store_status.busy_until is None or store_status.busy_until <= now:
        return 0
    return BUSY_MINUTES

# Price of one order item line: (base price + its modifier prices) x quantity
def line_total(order_item):
    modifiers = OrderItemModifier.query.filter_by(order_item_id=order_item.order_item_id).all()
    return (order_item.unit_price + sum(modifier.price_adjustment for modifier in modifiers)) * order_item.quantity

# True if online ordering is open and this drink is available and not paused right now
def can_order_item(menu_item):
    store_status = StoreStatus.query.first()
    now = eastern_now()
    schedule_open, _ = ordering_schedule(now)
    store_paused = store_pause_is_active(store_status, now)
    item_paused = menu_item.paused_until is not None and menu_item.paused_until > now
    return schedule_open and not store_paused and menu_item.is_available and not item_paused

# Read the modifier options a drink offers (cheapest first) and split them into their groups
def modifier_is_available(modifier, now):
    """Check whether a modifier can currently be ordered."""
    return modifier.is_available and (modifier.paused_until is None or modifier.paused_until <= now)


def get_modifier_groups(menu_item_id):
    modifiers = ModifierOption.query.join(MenuItemModifier, MenuItemModifier.modifier_id == ModifierOption.modifier_id) \
        .filter(MenuItemModifier.menu_item_id == menu_item_id, MenuItemModifier.is_active == True, ModifierOption.is_active == True) \
        .order_by(ModifierOption.price_adjustment, ModifierOption.modifier_id) \
        .all()
    # Keep paused options visible, and hide options switched off in Menu Management.
    modifiers = [modifier for modifier in modifiers if modifier.is_available]
    size_options = [modifier for modifier in modifiers if modifier.group_name == 'Size']
    milk_options = [modifier for modifier in modifiers if modifier.group_name in ('Milk', 'Smoothie Milk')]
    shot_options = [modifier for modifier in modifiers if modifier.group_name == 'Extra Shot']
    protein_options = [modifier for modifier in modifiers if modifier.group_name == 'Protein Powder']
    whipped_cream_options = [modifier for modifier in modifiers if modifier.group_name == 'Whipped Cream']
    temperature_options = [modifier for modifier in modifiers if modifier.group_name == 'Hot or Iced']
    flavor_options = [modifier for modifier in modifiers if modifier.group_name == 'Flavor']
    pump_options = [modifier for modifier in modifiers if modifier.group_name == 'Flavor Pumps']
    sweetener_options = [modifier for modifier in modifiers if modifier.group_name == 'Sweetener']
    packet_options = [modifier for modifier in modifiers if modifier.group_name == 'Sweetener Packets']
    bagel_options = [modifier for modifier in modifiers if modifier.group_name == 'Bagel Type']
    spread_options = [modifier for modifier in modifiers if modifier.group_name == 'Bagel Spread']
    toast_options = [modifier for modifier in modifiers if modifier.group_name == 'Toast Preference']
    toast_order = ['Toasted', 'Lightly Toasted', 'Not Toasted']
    toast_options.sort(key=lambda modifier: toast_order.index(modifier.name))
    return modifiers, size_options, milk_options, shot_options, protein_options, whipped_cream_options, temperature_options, \
        flavor_options, pump_options, sweetener_options, packet_options, bagel_options, spread_options, toast_options

# Read and check the customize form; returns (quantity, notes, chosen modifier ids), or None if anything is invalid
def read_customize_form(modifiers, size_options, bagel_options, toast_options, temperature_options):
    quantity = request.form.get('quantity', type=int)
    notes = request.form.get('notes', '').strip()[:100]

    # Pumps only count when a flavor is picked, and packets only when a sweetener is picked
    flavor = request.form.get('flavor')
    sweetener = request.form.get('sweetener')
    bagel_type = request.form.get('bagel_type')
    toast_preference = request.form.get('toast_preference')
    temperature = request.form.get('temperature')
    spreads = request.form.getlist('spreads')
    pumps = request.form.get('pumps') if flavor else None
    packets = request.form.get('packets') if sweetener else None

    # Modifier ids the customer picked; a blank choice (like no extra shots) is skipped
    chosen_ids = [request.form.get('size'), request.form.get('milk'), request.form.get('shots'),
                  request.form.get('protein'), request.form.get('whipped_cream'), temperature, flavor, pumps,
                  sweetener, packets, bagel_type, toast_preference] + spreads
    chosen_ids = [int(modifier_id) for modifier_id in chosen_ids if modifier_id and modifier_id.isdecimal()]
    now = eastern_now()
    offered_ids = [modifier.modifier_id for modifier in modifiers if modifier_is_available(modifier, now)]

    # Size picked if the drink has sizes, only modifiers this drink offers, quantity 1-10
    if (size_options and not request.form.get('size')) \
            or (bagel_options and (not bagel_type or not bagel_type.isdecimal())) \
            or (toast_options and (not toast_preference or not toast_preference.isdecimal())) \
            or (temperature_options and (not temperature or not temperature.isdecimal())) \
            or any(modifier_id not in offered_ids for modifier_id in chosen_ids) \
            or quantity is None or not 1 <= quantity <= 10:
        return None
    return quantity, notes, chosen_ids

# Drink photos (files in static/images); a drink without its own photo uses the storefront picture
DRINK_PHOTOS = {
    'Espresso': 'espresso.png',
    'Americano': 'americano.png',
    'Cappuccino': 'cappuccino.png',
    'Latte': 'latte.png',
    'Hot Coffee': 'drip_coffee.png',
    'Iced Tea': 'ice-tea.png',
    'Berry Fresh': 'smoothies.png',
    'Morning Mocha Buzz': 'smoothies.png',
    'Morning Chocolate Buzz': 'smoothies.png',
    'Go Green': 'smoothies.png',
    'Strawberry Banana': 'smoothies.png',
    'Mango Fandango': 'smoothies.png',
    'Chai Tea Latte': 'hot-chocolate.png',
    'Iced Coffee': 'iced_coffee.png',
    'Cold Brew': 'cold_brew.png',
    'Cortado': 'cortado.png',
    'Bagel + Cream Cheese, Jelly or Butter': 'bagels.jpeg',
    'Bagel + Roasted Veggie Cream Cheese': 'bagels.jpeg',
    'The Veggie': 'bagels.jpeg',
}
# Return the photo file name for a drink, or the storefront picture if it has no photo yet
def drink_photo(drink_name):
    return DRINK_PHOTOS.get(drink_name, 'storefront.png')

# A menu item's photo address: its Square photo if Sync with Square saved one, otherwise its local photo
def item_photo_url(menu_item):
    if menu_item.image_url:
        return menu_item.image_url
    return url_for('static', filename='images/' + drink_photo(menu_item.name))

# Make item_photo_url() usable in every template (the order page and the customize page both use it)
@app.context_processor
def drink_photo_context():
    return {'item_photo_url': item_photo_url}

# Make the cafe hours available to every template (homepage and footer)
@app.context_processor
def business_hours_context():
    return {'business_hours': BUSINESS_HOURS}

# Shared navigation uses the authenticated Flask-Login user.
@app.context_processor
def staff_template_context():
    """Give Jinja the signed-in staff user for shared navigation."""
    return {'staff_user': signed_in_staff()}


# Flask-Login manages staff sessions; customers continue to check out as guests.
login_manager = LoginManager()
login_manager.login_view = 'login'
login_manager.init_app(app)


# Reload the staff account using the ID saved in the login session.
@login_manager.user_loader
def load_user(user_id):
    """Load a staff account from the ID stored in the session."""
    try:
        return db.session.get(UserAccount, int(user_id))
    except (TypeError, ValueError):
        return None


def staff_landing_page(role):
    """Return the landing page assigned to a staff role."""
    if role == 'ADMIN':
        return url_for('admin_menu')
    if role == 'EMPLOYEE':
        return url_for('kitchen_queue')
    return url_for('access_denied')


# Customer/Public Routes
# Homepage (Shows the welcome page with the menu link and Order Ahead button)
@app.route('/')
def homepage():
    return render_template('homepage.html')

@app.route('/menu')
def full_menu():
    return render_template('full_menu.html')  # Full in-store menu


# Online order-ahead menu (Read: MenuItem)
@app.route('/order')
def order_ahead():
    now = eastern_now()
    reset_item_pauses_if_due(now)

    # Read the drinks that are on the online menu (admin switched them on in Menu Management)
    menu_items = MenuItem.query.filter_by(is_active=True, is_available=True) \
        .order_by(MenuItem.menu_item_id) \
        .all()

    # Read the menu categories, to show the drinks under a heading for each one
    categories = MenuCategory.query.filter_by(is_active=True).order_by(MenuCategory.category_id).all()


    # Drinks with no category, or whose category is switched off, go in an "Other" section at the bottom
    active_category_ids = []
    for category in categories:
        active_category_ids.append(category.category_id)
    other_items = []
    for item in menu_items:
        if item.category_id not in active_category_ids:
            other_items.append(item)

    # Read whether the whole store is paused for online orders
    store_status = StoreStatus.query.first()
    schedule_open, next_open = ordering_schedule(now)
    schedule_closed = not schedule_open
    store_paused = schedule_closed or store_pause_is_active(store_status, now)

    # Count the drinks and subtotal in the customer's cart (from the session) for the View Order bar
    cart = remove_unavailable_items(get_cart())
    cart_count = sum(cart_line['quantity'] for cart_line in cart)
    cart_subtotal = cart_total(cart)

    return render_template('order_ahead.html', menu_items=menu_items, categories=categories, other_items=other_items,
                           store_status=store_status, store_paused=store_paused, cart_count=cart_count,
                           cart_subtotal=cart_subtotal, now=now, schedule_closed=schedule_closed,
                           next_ordering_open=next_open)

# Customize a drink and add it to the cart (GET shows the form; POST adds it to session['cart'])
@app.route('/customize/<int:item_id>', methods=['GET', 'POST'])
def customize(item_id):
    # Find the drink; show the 404 page if it is not on the menu
    menu_item = MenuItem.query.filter_by(menu_item_id=item_id, is_active=True).first()
    if menu_item is None:
        abort(404)

    # Send the customer back to the menu if the store or this drink is paused or unavailable
    if not can_order_item(menu_item):
        flash(f'Sorry, {menu_item.name} cannot be ordered online right now.', 'error')
        return redirect(url_for('order_ahead'))

    modifiers, size_options, milk_options, shot_options, protein_options, whipped_cream_options, temperature_options, \
        flavor_options, pump_options, sweetener_options, packet_options, bagel_options, spread_options, toast_options = get_modifier_groups(item_id)

    if request.method == 'GET':
        return render_template('customize_item_id.html', menu_item=menu_item, size_options=size_options,
                               modifier_now=eastern_now(),
                               milk_options=milk_options, shot_options=shot_options,
                               protein_options=protein_options, whipped_cream_options=whipped_cream_options,
                               temperature_options=temperature_options,
                               flavor_options=flavor_options,
                               pump_options=pump_options, sweetener_options=sweetener_options,
                               packet_options=packet_options, bagel_options=bagel_options,
                               spread_options=spread_options, toast_options=toast_options, action='create')

    elif request.method == 'POST':
        form = read_customize_form(modifiers, size_options, bagel_options, toast_options, temperature_options)
        if form is None:
            flash('Please check your choices and try again.', 'error')
            return redirect(url_for('customize', item_id=item_id))
        quantity, notes, chosen_ids = form

        # Add the drink to the cart in the session, copying its name and price now (nothing is saved to the database yet)
        cart = get_cart()
        cart.append({'menu_item_id': menu_item.menu_item_id, 'name': menu_item.name, 'unit_price': menu_item.base_price,
                     'quantity': quantity, 'notes': notes, 'modifier_ids': chosen_ids})
        save_cart(cart)
        flash(f'{quantity} x {menu_item.name} added to your order.', 'success')
        return redirect(url_for('order_ahead'))

    # Address issue where unsupported HTTP request method is attempted
    flash('Invalid request. Please contact support if this problem persists.', 'error')
    return redirect(url_for('order_ahead'))

# Checkout route: reads the customer's cart from the session, calculates totals and pickup time, then displays the checkout page
@app.route('/checkout')
def checkout():
    cart = remove_unavailable_items(get_cart())

    # Look up each cart line's add-ons and price, in the same order as the cart
    line_modifiers = [get_line_modifiers(cart_line) for cart_line in cart]
    line_totals = [cart_line_total(cart_line) for cart_line in cart]

    subtotal = round(sum(line_totals), 2)
    tax = calculate_tax(subtotal)
    total = round(subtotal + tax, 2)

    estimated_ready_at = estimate_ready_time(cart)
    minutes_left = max(0, round((estimated_ready_at - eastern_now()).total_seconds() / 60))

    return render_template('checkout.html', cart=cart, line_modifiers=line_modifiers, line_totals=line_totals,
                           subtotal=subtotal, tax=tax, total=total, minutes_left=minutes_left,
                           square_application_id=app.config['SQUARE_APPLICATION_ID'],
                           square_location_id=app.config['SQUARE_LOCATION_ID'])

# Edit one drink in the cart, found by its position in the cart (GET shows the filled-in form; POST saves the changes)
@app.route('/checkout/edit/<int:index>', methods=['GET', 'POST'])
def edit_order_item(index):
    # Show the 404 page if the cart position is outside the cart's valid indexes.
    cart = get_cart()
    if index < 0 or index >= len(cart):
        abort(404)
    cart_line = cart[index]

    menu_item = MenuItem.query.filter_by(menu_item_id=cart_line['menu_item_id']).first()
    if menu_item is None:
        abort(404)

    modifiers, size_options, milk_options, shot_options, protein_options, whipped_cream_options, temperature_options, \
        flavor_options, pump_options, sweetener_options, packet_options, bagel_options, spread_options, toast_options = get_modifier_groups(menu_item.menu_item_id)

    if request.method == 'GET':
        # Pre-select the choices this drink was added with
        return render_template('customize_item_id.html', menu_item=menu_item, size_options=size_options,
                               modifier_now=eastern_now(),
                               milk_options=milk_options, shot_options=shot_options,
                               protein_options=protein_options, whipped_cream_options=whipped_cream_options,
                               temperature_options=temperature_options,
                               flavor_options=flavor_options,
                               pump_options=pump_options, sweetener_options=sweetener_options,
                               packet_options=packet_options, bagel_options=bagel_options,
                               spread_options=spread_options, toast_options=toast_options, action='update',
                               cart_line=cart_line, selected_ids=cart_line['modifier_ids'],
                               form_action=url_for('edit_order_item', index=index))

    elif request.method == 'POST':
        form = read_customize_form(modifiers, size_options, bagel_options, toast_options, temperature_options)
        if form is None:
            flash('Please check your choices and try again.', 'error')
            return redirect(url_for('edit_order_item', index=index))
        quantity, notes, chosen_ids = form

        # Change this cart line's quantity, notes and add-ons, then save the cart
        cart_line['quantity'] = quantity
        cart_line['notes'] = notes
        cart_line['modifier_ids'] = chosen_ids
        save_cart(cart)
        flash(f'{menu_item.name} updated.', 'success')
        return redirect(url_for('checkout'))

    # Address issue where unsupported HTTP request method is attempted
    flash('Invalid request. Please contact support if this problem persists.', 'error')
    return redirect(url_for('checkout'))


# Remove one drink from the cart, found by its position in the cart
@app.route('/checkout/remove/<int:index>', methods=['POST'])
def remove_order_item(index):
    # Show the 404 page if there is no drink at this position in the cart
    cart = get_cart()
    if index >= len(cart):
        abort(404)

    # Take the drink out of the list, then save the cart
    removed_line = cart.pop(index)
    save_cart(cart)

    flash(f"{removed_line['name']} removed from your order.", 'success')
    return redirect(url_for('checkout'))


# Checkout form submits here, validates customer information,
# then shows the confirmation page if the form and payment are valid
@app.route('/process-order', methods=['POST'])
def process_order():
    # Get customer information submitted from the checkout form
    name = request.form.get('name', '').strip()

    # Get the secure card token created by Square's JavaScript SDK
    source_id = request.form.get('source_id', '').strip()

    # Name is required and must be 2–80 characters
    if len(name) < 2:
        flash('Name must be at least 2 characters.', 'error')
        return redirect(url_for('checkout'))
    if len(name) > 80:
        flash('Name must be 80 characters or fewer.', 'error')
        return redirect(url_for('checkout'))

    # The cart (from the session) must have at least one drink
    cart = get_cart()

    # If a drink became unavailable while the customer was checking out, show the updated cart before charging
    available_cart = remove_unavailable_items(cart)
    if len(available_cart) != len(cart):
        return redirect(url_for('checkout'))

    if not cart:
        flash('Your cart is empty. Add a drink before placing your order.', 'error')
        return redirect(url_for('order_ahead'))

    # Do not accept a checkout submitted after staff paused online ordering.
    store_status = StoreStatus.query.first()
    now = eastern_now()
    schedule_open, _ = ordering_schedule(now)
    store_paused = not schedule_open or store_pause_is_active(store_status, now)
    if store_paused:
        return redirect(url_for('order_ahead'))

    # Square must provide a card token before payment can be processed
    if not source_id:
        flash('Please enter your card information.', 'error')
        return redirect(url_for('checkout'))

    # Recalculate the order total on the server, including 6% sales tax
    subtotal = round(cart_total(cart), 2)
    total = round(subtotal + calculate_tax(subtotal), 2)
    if total <= 0:
        flash('Your order total is invalid.', 'error')
        return redirect(url_for('checkout'))

    # Track whether Square confirms payment before saving the order
    square_payment_id = None

    try:
        # Create the guest customer from the checkout form
        customer = Customer(cName=name)
        db.session.add(customer)

        # Get the new customer ID without permanently committing yet
        db.session.flush()

        # Create the order (Create: Order), with its customer, times, and a secret tracking token
        order = Order(customer_id=customer.customer_id, status='Received', placed_at=now,
                      estimated_ready_at=estimate_ready_time(cart),
                      tracking_token=secrets.token_urlsafe(16), total=total)
        db.session.add(order)

        # Get the new order ID for Square's payment reference
        db.session.flush()

        # Save each cart line as an order item with its add-ons, copying names and prices (Create: OrderItem)
        for cart_line in cart:
            order_item = OrderItem(order_id=order.order_id,
                                   menu_item_id=cart_line['menu_item_id'],
                                   item_name=cart_line['name'],
                                   quantity=cart_line['quantity'],
                                   unit_price=cart_line['unit_price'],
                                   notes=cart_line['notes'] if cart_line['notes'] else None)
            db.session.add(order_item)

            # Get the order item ID so its selected modifiers can be saved
            db.session.flush()

            # Save the chosen modifiers without committing part of the order early
            for modifier in get_line_modifiers(cart_line):
                db.session.add(OrderItemModifier(
                    order_item_id=order_item.order_item_id,
                    modifier_id=modifier.modifier_id,
                    modifier_name=modifier.name,
                    price_adjustment=modifier.price_adjustment
                ))
        # Flush the pending order items and modifiers without committing.
        db.session.flush()

        # Retrieve the order items to send to Square.
        order_items = OrderItem.query.filter_by(
            order_id=order.order_id
        ).all()

        # Create the Square order and verify its total before charging.
        square_order_id = create_square_order(order, order_items)

        # Stop checkout if the Square order could not be created.
        if not square_order_id:
            db.session.rollback()
            flash('Your order could not be sent to Square. Your cart is still saved.', 'error')
            return redirect(url_for('checkout'))

        # Link the local order to the corresponding Square order.
        order.square_order_id = square_order_id

        # Charge the card and associate the payment with the Square order.
        square_payment_id = charge_card(
            source_id, total, order.order_id, square_order_id
        )

        # Undo pending database changes if payment is unsuccessful.
        if not square_payment_id:
            db.session.rollback()
            flash('Payment was declined or could not be completed. Your cart is still saved.', 'error')
            return redirect(url_for('checkout'))

        # Record the first status change and the real Square payment
        db.session.add(OrderStatusEvent(order_id=order.order_id,
                                        user_account_id=None,
                                        status='Received',
                                        changed_at=now))

        # Save Square's real payment ID instead of recording a sample payment
        db.session.add(Payment(order_id=order.order_id,
                               square_payment_id=square_payment_id,
                               amount=total,
                               status='Paid',
                               paid_at=eastern_now()))

        # Save the customer, order, items, status event, and payment together
        db.session.commit()

    except Exception:
        # Undo any pending database changes if checkout encounters an error
        db.session.rollback()
        app.logger.exception('Error completing Square checkout')

        # A completed Square charge cannot be undone by a database rollback
        if square_payment_id:
            flash('Payment completed, but the order could not be saved. Please contact the cafe before retrying.', 'error')
        else:
            flash('Checkout could not be completed. Please verify payment status before retrying.', 'error')

        return redirect(url_for('checkout'))

    # The order is placed, so empty the cart
    session.pop('cart', None)
    return redirect(url_for('order_confirmation', tracking_token=order.tracking_token))

# Order confirmation and tracking, looked up by the order's secret tracking token (not the order number)
@app.route('/order-confirmation/<tracking_token>')
def order_confirmation(tracking_token):
    order = Order.query.filter_by(tracking_token=tracking_token).first()
    # A draft cart has not been placed and has no kitchen ticket.
    if order is None or order.status == 'Cart':
        abort(404)

    # Read the order's drinks, their modifiers, and each line's price
    order_items = OrderItem.query.filter_by(order_id=order.order_id).all()
    modifiers_by_item = {item.order_item_id: OrderItemModifier.query.filter_by(order_item_id=item.order_item_id).all()
                         for item in order_items}
    line_totals = {item.order_item_id: line_total(item) for item in order_items}

    # Minutes left until the estimated ready time (never below zero)
    minutes_left = None
    if order.estimated_ready_at:
        minutes_left = max(0, int((order.estimated_ready_at - eastern_now()).total_seconds() // 60))

    return render_template('order_confirmation_order_id.html', order=order, order_items=order_items,
                           modifiers_by_item=modifiers_by_item, line_totals=line_totals, minutes_left=minutes_left)

# Authentication Routes
# GET = show login page; POST = submit login credentials

# Display the login form or authenticate submitted staff credentials.
@app.route('/elcys-407-k7m4-r9p2', methods=['GET', 'POST'])
def login():
    # Authenticate staff with the password hash stored in UserAccount.
    if current_user.is_authenticated:
        return redirect(staff_landing_page(current_user.role))

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        user = UserAccount.query.filter_by(email=email).first()

        if user is not None and check_password_hash(user.password_hash, password):
            login_user(user)
            flash(f'Welcome, {user.name}.', 'success')
            return redirect(staff_landing_page(user.role))

        flash('Incorrect email or password', 'error')
    return render_template('login.html')

# End the staff session and return the user to the staff login page.
@app.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    # Forget the Elcy AI conversation so the next person can't see it
    session.pop('ai_chat', None)
    flash('You have been logged out', 'success')
    return redirect(url_for('login'))


@app.route('/access-denied')
def access_denied():
    """Show the page used when a signed-in user lacks permission."""
    return render_template('access_denied.html'), 403

# Kitchen/Staff Routes

@app.route('/kitchen/queue')
@role_required(['ADMIN', 'EMPLOYEE'])
def kitchen_queue():
    """Read active orders for ADMIN or EMPLOYEE users, sort by placed time and
    ID, prepare display fields, and render three status lists without saving."""
    # Show active orders oldest first so staff can prioritize the queue.
    records = (Order.query.filter(Order.status.in_(NEXT_STATUS))
               .order_by(Order.placed_at, Order.order_id).all())
    orders_by_status = {'Received': [], 'In Prep': [], 'Ready': []}
    for order in kitchen_orders(records):
        orders_by_status[order['status']].append(order)

    # Read busy mode for the card above the lanes
    now = eastern_now()
    store_status = StoreStatus.query.first()
    return render_template('kitchen_queue.html',
                           received_orders=orders_by_status['Received'],
                           prep_orders=orders_by_status['In Prep'],
                           ready_orders=orders_by_status['Ready'],
                           store_status=store_status, busy_minutes=busy_minutes_now(store_status, now),
                           schedule_open=ordering_schedule(now)[0])

# The busy mode button on the kitchen queue submits here
@app.route('/update-busy-mode', methods=['POST'])
@role_required(['ADMIN', 'EMPLOYEE'])
def update_busy_mode():
    now = eastern_now()
    store_status = StoreStatus.query.first()
    if store_status is None:
        store_status = StoreStatus()
        db.session.add(store_status)

    # Turn busy mode off if it is on; otherwise turn it on until closing
    if busy_minutes_now(store_status, now):
        store_status.busy_until = None
        flash('Busy mode off: Order Ahead estimates are back to normal.', 'success')
    elif ordering_schedule(now)[0]:
        store_status.busy_until = pause_expiry(now)
        flash(f'Busy mode on: Order Ahead estimates are {BUSY_MINUTES} minutes longer.', 'success')
    else:
        flash('Busy mode is only available during cafe hours.', 'error')

    db.session.commit()
    return redirect(url_for('kitchen_queue'), code=303)

# Kitchen queue status buttons submit here, then return to the queue
@app.route('/update-order-status', methods=['POST'])
@role_required(['ADMIN', 'EMPLOYEE'])
def update_order_status():
    """Validate a kitchen status form, save the new status, and record the change."""
    # Read the order ID from the submitted form and reject a missing or invalid ID.
    order_id = request.form.get('order_id', type=int)
    if order_id is None or order_id <= 0 or order_id >= 2**63:
        abort(404)

    # Find the order in the database and return 404 when it does not exist.
    order = Order.query.filter_by(order_id=order_id).first()
    if order is None:
        abort(404)

    # Read the status displayed by the form and the status requested by its button.
    previous = request.form.get('previous_status')
    target = request.form.get('status')

    # Stop an old page from changing an order that another staff member already updated.
    if order.status != previous:
        abort(409, description='This order changed. Reload the kitchen queue.')

    # Only allow the next kitchen step, one step back, or a cancellation.
    next_status = NEXT_STATUS.get(previous)
    if next_status is None or not target or target not in (next_status, PREVIOUS_STATUS.get(previous), 'Cancelled'):
        abort(400, description='Invalid kitchen status change.')

    # Update the Order object using the Model.query style taught in class.
    order.status = target

    # Create a history row showing who made the status change and when.
    event = OrderStatusEvent(
        order_id=order_id,
        user_account_id=signed_in_staff().user_account_id,
        status=target,
        changed_at=eastern_now(),
    )
    db.session.add(event)

    # Save the updated order and new history row together.
    db.session.commit()

    # Return the staff member to the refreshed queue after the POST request.
    return redirect(url_for('kitchen_queue'), code=303)

# The ticket URL displays one saved order by its order ID.
@app.route('/kitchen/ticket/<order_id>')
@role_required(['ADMIN', 'EMPLOYEE'])
def kitchen(order_id):
    """Validate the URL order ID and render a non-Cart order through the same
    display helper as the queue; invalid or unavailable orders return 404."""
    try:
        ticket_id = int(order_id)
    except ValueError:
        abort(404)
    if not order_id.isdecimal() or ticket_id <= 0 or ticket_id >= 2**63:
        abort(404)
    order = Order.query.filter_by(order_id=ticket_id).first()
    if order is None or order.status == 'Cart':
        abort(404)
    return render_template('kitchen_ticket_order_id.html', order=kitchen_orders([order])[0])

@app.route('/kitchen/pause-controls')
@role_required(['ADMIN', 'EMPLOYEE'])
def kitchen_pause_controls():
    search = request.args.get('search', '').strip()
    category = request.args.get('category', 'all')
    sort = valid_menu_sort(request.args.get('sort', 'name_asc'))
    view = valid_view(request.args.get('view', 'items'))
    store_status = StoreStatus.query.first()
    now = eastern_now()
    schedule_open, _ = ordering_schedule(now)
    reset_item_pauses_if_due(now)
    store_paused = store_pause_is_active(store_status, now)
    query = MenuItem.query.filter_by(is_active=True)
    if search:
        query = query.filter(MenuItem.name.contains(search, autoescape=True))
    # Only show drinks in the chosen category (same filter as Menu Management)
    if category != 'all':
        query = query.filter(MenuItem.category_id == category)
    menu_items = sort_menu_items(query.all(), sort, now)
    categories = MenuCategory.query.filter_by(is_active=True).order_by(MenuCategory.name).all()
    modifier_options = sort_menu_items(filtered_modifier_options(search, category), sort, now, options=True)
    return render_template('kitchen_pause_controls.html', store_status=store_status,
                           store_paused=store_paused, menu_items=menu_items, now=now, search=search,
                           categories=categories, category=category, schedule_open=schedule_open,
                           modifier_options=modifier_options, sort=sort, view=view,
                           category_names={group.category_id: group.name for group in categories},
                           option_categories=option_categories(),
                           group_categories=option_categories(by_group=True))

# Pause controls submit here, then return to pause controls
@app.route('/update-pause-status', methods=['POST'])
@role_required(['ADMIN', 'EMPLOYEE'])
def update_pause_status():
    action = request.form.get('action')
    now = eastern_now()

    # Return to the tab the change came from (options for add-on pauses, items for everything else)
    view = 'options' if action in ('pause_modifier', 'resume_modifier') else 'items'

    # Do not accept new pauses outside cafe hours; resumes remain allowed.
    if action in ('pause', 'pause_item', 'pause_modifier') and not ordering_schedule(now)[0]:
        flash('New pauses are only available during cafe hours.', 'error')
        search = request.form.get('search', '').strip()
        sort = valid_menu_sort(request.form.get('sort', 'name_asc'))
        return redirect(url_for('kitchen_pause_controls', search=search, sort=sort, view=view,
                                category=request.form.get('category', 'all')), code=303)

    # Use the same duration and resume rules for drinks and modifier options.
    if action in ('pause_item', 'resume_item', 'pause_modifier', 'resume_modifier'):
        if action.endswith('_modifier'):
            model, field = ModifierOption, 'modifier_id'
        else:
            model, field = MenuItem, 'menu_item_id'
        item_id = request.form.get(field, type=int)
        if item_id is None or not 0 < item_id < 2**63:
            abort(404)

        item = model.query.filter_by(is_active=True, **{field: item_id}).first()
        if item is None:
            abort(404)

        if action.startswith('pause_'):
            duration = request.form.get('duration')
            if duration in ('15', '30', '60'):
                minutes = int(duration)
                item.paused_until = pause_expiry(now, minutes=minutes)
                requested_expiry = now + timedelta(minutes=minutes)
                if item.paused_until < requested_expiry:
                    flash(f'{item.name} pause ends at cafe closing, {item.paused_until.strftime("%I:%M %p").lstrip("0")}.', 'success')
                else:
                    flash(f'{item.name} paused for {duration} minutes.', 'success')
            elif duration == 'rest_of_day':
                item.paused_until = pause_expiry(now)
                flash(f'{item.name} paused for the rest of the day, until {item.paused_until.strftime("%I:%M %p").lstrip("0")}.', 'success')
            else:
                abort(400, description='Invalid item pause duration.')
        else:
            item.paused_until = None
            flash(f'{item.name} is available again.', 'success')

    elif action == 'pause':
        store_status = StoreStatus.query.first()
        duration = request.form.get('duration')
        if duration not in ('15', '30', '60', 'rest_of_day'):
            abort(400, description='Invalid store pause duration.')

        if store_status is None:
            store_status = StoreStatus()
            db.session.add(store_status)

        store_status.online_ordering_open = False
        store_status.pause_message = 'Kitchen is backed up! Online ordering is not available at this time.'
        if duration == 'rest_of_day':
            store_status.resume_at = pause_expiry(now)
            flash(f'Online ordering paused for the rest of the day, until {store_status.resume_at.strftime("%I:%M %p").lstrip("0")}.', 'error')
        else:
            store_status.resume_at = pause_expiry(now, minutes=int(duration))
            flash('Kitchen is backed up! Online ordering is not available at this time.', 'error')
    elif action == 'resume':
        store_status = StoreStatus.query.first()
        if store_status is None:
            sort = valid_menu_sort(request.form.get('sort', 'name_asc'))
            return redirect(url_for('kitchen_pause_controls', sort=sort), code=303)
        store_status.online_ordering_open = True
        store_status.pause_message = None
        store_status.resume_at = None
        flash('Online ordering is available again.', 'success')
    else:
        abort(400, description='Invalid pause action.')

    if action in ('pause', 'resume'):
        store_status.updated_by_user_account_id = signed_in_staff().user_account_id
        store_status.updated_at = now
    db.session.commit()
    search = request.form.get('search', '').strip()
    sort = valid_menu_sort(request.form.get('sort', 'name_asc'))
    return redirect(url_for('kitchen_pause_controls', search=search, sort=sort, view=view,
                            category=request.form.get('category', 'all')), code=303)

# Admin Routes

def filtered_modifier_options(search, category):
    """Active options for the Item Options tab, filtered by name and by the category of the items that use them."""
    query = ModifierOption.query.filter_by(is_active=True)
    # Search box: keep options whose name or group name contains the text (e.g. "bagel" finds Bagel Type options)
    if search:
        query = query.filter(db.or_(ModifierOption.name.contains(search, autoescape=True),
                                    ModifierOption.group_name.contains(search, autoescape=True)))
    # Category filter: keep options that are linked to at least one item in that category
    if category != 'all':
        query = (query.join(MenuItemModifier, MenuItemModifier.modifier_id == ModifierOption.modifier_id)
                 .join(MenuItem, MenuItem.menu_item_id == MenuItemModifier.menu_item_id)
                 .filter(MenuItem.category_id == category, MenuItemModifier.is_active.is_(True))
                 .distinct())
    return query.all()


def valid_view(value):
    """Return which tab to show: the item list or the item options list."""
    return value if value in ('items', 'options') else 'items'


def option_categories(by_group=False):
    """Map each option (or each option group) to the categories whose items use it,
    e.g. {4: 'Coffee & Espresso, Smoothies'} or {'Milk': 'Coffee & Espresso, Smoothies'}."""
    key = ModifierOption.group_name if by_group else ModifierOption.modifier_id
    rows = (db.session.query(key, MenuCategory.name)
            .select_from(ModifierOption)
            .join(MenuItemModifier, MenuItemModifier.modifier_id == ModifierOption.modifier_id)
            .join(MenuItem, MenuItem.menu_item_id == MenuItemModifier.menu_item_id)
            .join(MenuCategory, MenuCategory.category_id == MenuItem.category_id)
            .filter(ModifierOption.is_active.is_(True), MenuItemModifier.is_active.is_(True),
                    MenuItem.is_active.is_(True))
            .distinct().all())
    names = {}
    for key_value, category_name in rows:
        names.setdefault(key_value, []).append(category_name)
    return {key_value: ', '.join(sorted(category_names)) for key_value, category_names in names.items()}

@app.route('/admin/menu')
@role_required(['ADMIN'])
def admin_menu():
    """Read active menu items with search/category URL filters, join their
    categories, and render the table without changing the database."""
    search = request.args.get('search', '').strip()
    category = request.args.get('category', 'all')
    sort = valid_menu_sort(request.args.get('sort', 'name_asc'))
    view = valid_view(request.args.get('view', 'items'))
    query = (MenuItem.query.outerjoin(MenuCategory, MenuItem.category_id == MenuCategory.category_id)
             .add_entity(MenuCategory)
             .filter(MenuItem.is_active.is_(True)))
    # Combine the name and category filters before building the table rows.
    if search:
        query = query.filter(MenuItem.name.contains(search, autoescape=True))
    if category != 'all':
        query = query.filter(MenuCategory.category_id == category)
    rows = query.all()
    category_by_item_id = {item.menu_item_id: item_category for item, item_category in rows}
    now = eastern_now()
    menu_items_by_name = sort_menu_items(
        [item for item, _ in rows], sort, now
    )
    modifier_options = sort_menu_items(filtered_modifier_options(search, category), sort, now, options=True)
    menu_items = []
    for item in menu_items_by_name:
        item_category = category_by_item_id[item.menu_item_id]
        category_name = 'Uncategorized'
        if item_category and item_category.name:
            category_name = item_category.name
        menu_items.append({
            'id': item.menu_item_id,
            'name': item.name,
            'category': category_name,
            'price': f'{item.base_price or 0:.2f}',
            'prep': item.prep_minutes,
            'available': item.is_available,
        })
    categories = MenuCategory.query.filter_by(is_active=True).order_by(MenuCategory.name).all()
    return render_template('admin_menu.html', menu_items=menu_items,
        categories=categories, search=search, category=category,
                           modifier_options=modifier_options, sort=sort, view=view,
                           option_categories=option_categories(),
                           group_categories=option_categories(by_group=True))

# Save one menu item's online availability as soon as the admin flips its switch
@app.route('/admin/menu/update', methods=['POST'])
@role_required(['ADMIN'])
def admin_menu_update():
    # Read which item was switched; stop with 400 if the ID is missing or not a valid number
    item_id = request.form.get('item_id', type=int)
    if item_id is None or not 0 < item_id < 2**63:
        abort(400)

    # Find the item on the menu (404 if it does not exist or was removed)
    item = MenuItem.query.filter_by(menu_item_id=item_id, is_active=True).first_or_404()

    # A checked switch sends available=1; an unchecked switch sends nothing
    item.is_available = request.form.get('available') == '1'
    db.session.commit()

    # Show the saved message at the top of the page, like the app's other notifications
    if item.is_available:
        flash(f'Saved: {item.name} is now available online', 'success')
    else:
        flash(f'Saved: {item.name} is now unavailable online', 'success')

    # Return to the same search, category and sort view
    sort = valid_menu_sort(request.form.get('sort', 'name_asc'))
    return redirect(url_for('admin_menu', search=request.form.get('search', ''),
        category=request.form.get('category', 'all'), sort=sort), code=303)

# Save one modifier switch as soon as the admin changes it.
@app.route('/admin/menu/modifier/update', methods=['POST'])
@role_required(['ADMIN'])
def admin_modifier_update():
    modifier_id = request.form.get('modifier_id', type=int)
    if modifier_id is None or not 0 < modifier_id < 2**63:
        abort(400)
    modifier = ModifierOption.query.filter_by(modifier_id=modifier_id, is_active=True).first_or_404()
    modifier.is_available = request.form.get('available') == '1'
    db.session.commit()
    # Match the item switch's confirmation at the top of the page.
    availability = 'available' if modifier.is_available else 'unavailable'
    flash(f'Saved: {modifier.name} is now {availability} online', 'success')
    sort = valid_menu_sort(request.form.get('sort', 'name_asc'))
    return redirect(url_for('admin_menu', view='options', search=request.form.get('search', ''),
        category=request.form.get('category', 'all'), sort=sort), code=303)

# Switch every option in one group (for example all Milk options) on or off at once
@app.route('/admin/menu/modifier-group/update', methods=['POST'])
@role_required(['ADMIN'])
def admin_modifier_group_update():
    group_name = request.form.get('group_name', '')
    options = ModifierOption.query.filter_by(group_name=group_name, is_active=True).all()
    if not options:
        abort(404)
    available = request.form.get('available') == '1'
    for option in options:
        option.is_available = available
    db.session.commit()
    availability = 'available' if available else 'unavailable'
    flash(f'Saved: all {group_name} options are now {availability} online', 'success')
    sort = valid_menu_sort(request.form.get('sort', 'name_asc'))
    return redirect(url_for('admin_menu', view='options', search=request.form.get('search', ''),
        category=request.form.get('category', 'all'), sort=sort), code=303)

@app.route('/admin/menu/sync', methods=['POST'])
@role_required(['ADMIN'])
def admin_menu_sync():
    # Read the full Square catalog before updating the local database.
    try:
        categories, items = fetch_catalog()
    except Exception:
        app.logger.exception("Could not read the Square catalog")
        flash("Could not read the Square catalog. Please try again.", "error")
        return redirect(url_for('admin_menu'), code=303)

    # Match each Square category to its local row by Square ID.
    for square_category in categories:
        category = MenuCategory.query.filter_by(
            square_catalog_id=square_category["id"]
        ).first()

        # On the first sync, find an existing category with the same name.
        if category is None:
            matches = MenuCategory.query.filter_by(
                name=square_category["name"],
                square_catalog_id=None,
            ).all()

            # Link the category only if exactly one local row matches.
            if len(matches) == 1:
                category = matches[0]
                category.square_catalog_id = square_category["id"]

        # Create a local category if this Square ID is new.
        if category is None:
            category = MenuCategory(square_catalog_id=square_category["id"])
            db.session.add(category)

        # Use the current category name from Square.
        category.name = square_category["name"]
        category.is_active = True

    # Count new and existing items processed by this sync.
    added = 0
    updated = 0

    # Find the local category and item by their Square IDs.
    for square_item in items:
        category = None
        if square_item["category_id"]:
            category = MenuCategory.query.filter_by(
                square_catalog_id=square_item["category_id"]
            ).first()
        item = MenuItem.query.filter_by(
            square_catalog_id=square_item["id"]
        ).first()

        # Link by name on first sync when the name is unique in both menus.
        square_name_count = sum(1 for entry in items if entry["name"] == square_item["name"])
        if item is None and square_name_count == 1:
            matches = MenuItem.query.filter_by(
                name=square_item["name"],
                square_catalog_id=None,
                is_active=True,
            ).all()

            # Link only when exactly one local item matches.
            if len(matches) == 1:
                item = matches[0]
                item.square_catalog_id = square_item["id"]

        # New items start offline until staff enable them.
        if item is None:
            item = MenuItem(square_catalog_id=square_item["id"], prep_minutes=3, is_available=False)
            db.session.add(item)
            added += 1
        else:
            updated += 1

        # Copy the current Square values to the local menu item.
        item.name = square_item["name"]
        item.base_price = square_item["price"]
        item.category_id = category.category_id if category else None
        item.image_url = square_item.get("image_url")

    # Collect the IDs of all items returned by Square.
    square_item_ids = []
    for square_item in items:
        square_item_ids.append(square_item["id"])

    # Hide linked items that are missing from the Square catalog.
    hidden = 0
    for item in MenuItem.query.filter_by(is_active=True).all():
        if item.square_catalog_id and item.square_catalog_id not in square_item_ids:
            item.is_active = False
            hidden += 1

    # Hide missing Square categories and empty local categories left after sync.
    square_category_ids = {entry["id"] for entry in categories}
    occupied_category_ids = {
        category_id for (category_id,) in db.session.query(MenuItem.category_id).filter_by(is_active=True).distinct()
    }
    for category in MenuCategory.query.filter_by(is_active=True).all():
        if category.square_catalog_id:
            category.is_active = category.square_catalog_id in square_category_ids
        elif category.category_id not in occupied_category_ids:
            category.is_active = False

    # Save the changes together, then show the sync summary to the admin.
    db.session.commit()
    flash(f"Synced: {updated} updated, {added} added, {hidden} hidden", "success")
    return redirect(url_for('admin_menu'), code=303)

# Show analytics calculated from saved orders (admins only)
@app.route('/admin/analytics')
@role_required(['ADMIN'])
def admin_analytics():
    # Read the selected period from the GET form and default to this week.
    now = eastern_now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today_start - timedelta(days=today_start.weekday())
    date_ranges = {
        'week': ('This week', week_start),
        'today': ('Today', today_start),
        '7-days': ('Last 7 days', today_start - timedelta(days=6)),
        '30-days': ('Last 30 days', today_start - timedelta(days=29)),
    }
    date_range = request.args.get('date-range', 'week')
    if date_range not in date_ranges:
        date_range = 'week'
    period_label, period_start = date_ranges[date_range]

    # Use the selected period for the summary and charts.
    period_filters = (Order.status.notin_(['Cart', 'Cancelled']),
        Order.placed_at.between(period_start, now))
    period_orders = Order.query.filter(*period_filters).all()
    today_count = sum(order.placed_at >= today_start for order in period_orders)
    period_order_ids = [order.order_id for order in period_orders]
    paid_payments = Payment.query.filter(Payment.order_id.in_(period_order_ids),
        Payment.status == 'Paid').all()
    period_revenue = sum(payment.amount for payment in paid_payments)
    average_order = period_revenue / len(period_orders) if period_orders else 0

    # Compare the selected period's online orders to the pre-launch baseline for the same open days
    growth = order_growth(len(period_orders), period_start.date(), today_start.date())

    # Part 2: group placed orders by hour and turn the result into a Plotly chart.
    orders_by_hour = db.session.query(func.strftime('%H', Order.placed_at).label('hour'),
        func.count(Order.order_id).label('order_count')).filter(
        *period_filters
        ).group_by('hour').order_by('hour').all()
    # Average each hour over the period's open days so every range uses the same scale
    day_count = max(open_days(period_start.date(), today_start.date()), 1)
    # Format the sorted hours for display and build a chart only when there are orders.
    orders_by_hour_graph = None
    if orders_by_hour:
        # Show every hour from 6 AM (or earlier) to 2 PM (or later), with 0 for hours without orders
        hour_counts = {int(hour): count for hour, count in orders_by_hour}
        chart_hours = range(min(6, *hour_counts), max(14, *hour_counts) + 1)
        hour_data = pd.DataFrame(
            [(datetime.strptime(str(hour), '%H').strftime('%I %p').lstrip('0'),
              round(hour_counts.get(hour, 0) / day_count, 1)) for hour in chart_hours],
            columns=['hour', 'order_count'],
        )
        hour_figure = px.bar(hour_data, x='hour', y='order_count', labels={
            'hour': 'Hour', 'order_count': 'Orders' if date_range == 'today' else 'Avg orders per day'},
            color_discrete_sequence=['#F5A800'])
        # Clear background with light gray lines across the chart
        hour_figure.update_layout(margin=dict(l=30, r=15, t=15, b=30),
            plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        hour_figure.update_yaxes(gridcolor='#E5E5E5')
        orders_by_hour_graph = hour_figure.to_json()

    # Count orders by weekday and identify the busiest day.
    weekday_counts = {}
    for order in period_orders:
        weekday = order.placed_at.strftime('%A')
        weekday_counts[weekday] = weekday_counts.get(weekday, 0) + 1
    busiest_day = max(weekday_counts, key=weekday_counts.get) if weekday_counts else 'No orders yet'

    # Add item quantities together and keep the five best-selling drinks.
    top_sellers = db.session.query(OrderItem.item_name,
        func.sum(OrderItem.quantity).label('quantity_sold')).join(Order,
        OrderItem.order_id == Order.order_id).filter(
        *period_filters
    ).group_by(OrderItem.item_name).order_by(func.sum(OrderItem.quantity).desc()).limit(5).all()

    # Read the ten newest placed orders and their customer names.
    recent_orders = db.session.query(Order, Customer.cName.label('customer_name')).outerjoin(
        Customer, Order.customer_id == Customer.customer_id
    ).filter(Order.status.notin_(['Cart', 'Cancelled']), Order.placed_at <= now
    ).order_by(Order.placed_at.desc(), Order.order_id.desc()).limit(10).all()

    return render_template('admin_analytics.html', today_orders=today_count, period_orders=len(period_orders),
        period_revenue=period_revenue, average_order=average_order,
        growth=growth, goal_percent=GOAL_PERCENT,
        date_range=date_range, date_ranges=date_ranges, period_label=period_label,
        busiest_day=busiest_day, top_sellers=top_sellers,
        orders_by_hour_graph=orders_by_hour_graph, recent_orders=recent_orders)

# Number of Elcy AI messages kept in the session (the session cookie only holds about 4KB)
AI_CHAT_LIMIT = 6

# Elcy AI: the chat panel's JavaScript sends a question here and gets the answer back as JSON
@app.route('/admin/ai-chat', methods=['POST'])
@role_required(['ADMIN'])
def admin_ai_chat():
    data = request.get_json(silent=True) or {}
    question = str(data.get('question', '')).strip()
    # Reject empty or very long questions
    if not question or len(question) > 300:
        return jsonify({'reply': 'Please type a question (300 characters or less).'}), 400
    history = session.get('ai_chat', [])
    answer = ask_elcy_ai(question, history)
    # Save the question and a shortened answer, keeping only the newest messages
    history.append({'role': 'user', 'text': question})
    history.append({'role': 'ai', 'text': answer[:600]})
    session['ai_chat'] = history[-AI_CHAT_LIMIT:]
    return jsonify({'reply': answer})

# Clear the Elcy AI conversation
@app.route('/admin/ai-chat/clear', methods=['POST'])
@role_required(['ADMIN'])
def admin_ai_chat_clear():
    session.pop('ai_chat', None)
    return jsonify({'cleared': True})

# Return the first validation error for a new or edited staff account.
def staff_form_error(name, email, role, password, confirm_password, password_required):
    if not name or not email or not role or (password_required and not password):
        return 'All fields are required.' if password_required else 'Name, email and role are required.'
    if password and len(password) < 8:
        return 'Password must be at least 8 characters.'
    if password != confirm_password:
        return 'Passwords do not match.'
    if '@' not in email:
        return 'Enter a valid email address.'
    if role not in ['ADMIN', 'EMPLOYEE']:
        return 'Choose a valid role.'
    return None


# Manage staff accounts routes
# Show every staff account sorted by name
@app.route('/admin/manage-staff', methods=['GET'])
@role_required(['ADMIN'])
def admin_manage_staff():
    users = UserAccount.query.order_by(UserAccount.name).all()
    return render_template('admin_manage_staff.html', users=users)

# Save a new staff account from the add popup
@app.route('/admin/manage-staff/new', methods=['POST'])
@role_required(['ADMIN'])
def admin_manage_staff_new():
    name = request.form.get('name', '').strip()
    email = request.form.get('email', '').strip().lower()
    role = request.form.get('role', '').strip().upper()
    password = request.form.get('password', '')
    confirm_password = request.form.get('confirm_password', '')
    error = staff_form_error(name, email, role, password, confirm_password, password_required=True)
    if error:
        flash(error, 'error')
        return redirect(url_for('admin_manage_staff'))
    if UserAccount.query.filter_by(email=email).first() is not None:
        flash('An account with that email already exists.', 'error')
        return redirect(url_for('admin_manage_staff'))
    # Save the new account with a hashed password
    new_user = UserAccount(name=name, email=email, role=role,
                           password_hash=generate_password_hash(password, method='pbkdf2:sha256'))
    db.session.add(new_user)
    db.session.commit()
    flash(f'{name} added.', 'success')
    return redirect(url_for('admin_manage_staff'))

# Delete a staff account after the confirm popup
@app.route('/admin/manage-staff/delete/<int:user_id>', methods=['POST'])
@role_required(['ADMIN'])
def admin_manage_staff_delete(user_id):
    user = UserAccount.query.filter_by(user_account_id=user_id).first()
    if user is None:
        abort(404)
    # Stop admins from deleting their own account
    if user.user_account_id == current_user.user_account_id:
        flash("You can't delete your own account.", 'error')
        return redirect(url_for('admin_manage_staff'))
    # Keep order and pause history but remove the link to this person
    events = OrderStatusEvent.query.filter_by(user_account_id=user.user_account_id).all()
    for event in events:
        event.user_account_id = None
    statuses = StoreStatus.query.filter_by(updated_by_user_account_id=user.user_account_id).all()
    for status in statuses:
        status.updated_by_user_account_id = None
    # Delete the account
    name = user.name
    db.session.delete(user)
    db.session.commit()
    flash(f'{name} deleted.', 'success')
    return redirect(url_for('admin_manage_staff'))

# Update a staff account from its edit popup
@app.route('/admin/manage-staff/edit/<int:user_id>', methods=['POST'])
@role_required(['ADMIN'])
def admin_manage_staff_edit(user_id):
    user = UserAccount.query.filter_by(user_account_id=user_id).first()
    if user is None:
        abort(404)
    name = request.form.get('name', '').strip()
    email = request.form.get('email', '').strip().lower()
    role = request.form.get('role', '').strip().upper()
    password = request.form.get('password', '')
    confirm_password = request.form.get('confirm_password', '')
    error = staff_form_error(name, email, role, password, confirm_password, password_required=False)
    if error:
        flash(error, 'error')
        return redirect(url_for('admin_manage_staff'))
    # Stop admins from removing their own admin role
    if user.user_account_id == current_user.user_account_id and role != 'ADMIN':
        flash("You can't remove your own admin role.", 'error')
        return redirect(url_for('admin_manage_staff'))
    existing_user = UserAccount.query.filter_by(email=email).first()
    if existing_user is not None and existing_user.user_account_id != user.user_account_id:
        flash('Another account already uses that email.', 'error')
        return redirect(url_for('admin_manage_staff'))
    # Save the changes, and the new password only if one was typed
    user.name = name
    user.email = email
    user.role = role
    if password:
        user.password_hash = generate_password_hash(password, method='pbkdf2:sha256')
    db.session.commit()
    flash(f'{name} updated.', 'success')
    return redirect(url_for('admin_manage_staff'))

# Show the custom error page when a route cannot be found
@app.errorhandler(404)
def page_not_found(error):
    return render_template('404.html'), 404


@app.errorhandler(403)
def access_forbidden(error):
    """Render the access-denied page for users without the required role."""
    return render_template('access_denied.html'), 403

if __name__ == '__main__':
    app.run(debug=True)
