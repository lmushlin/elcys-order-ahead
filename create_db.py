# Import the app, database and every table model
from app import app, db
from models import MenuCategory, MenuItem, ModifierOption, MenuItemModifier, Customer, Order, OrderItem, OrderItemModifier, Payment, UserAccount, OrderStatusEvent, StoreStatus
# Import password hashing, date math and random tokens
from werkzeug.security import generate_password_hash
from datetime import timedelta
from eastern_time import eastern_now
import secrets
import random

# Delete the old tables and create all tables fresh
with app.app_context():
    db.drop_all()
    db.create_all()

    # Create menu categories
    categories = ["Coffee & Espresso", "Teas", "Smoothies", "Bakery Items"]
    for category in categories:
        db.session.add(MenuCategory(name=category))
        db.session.commit()
        print(f"Category {category} created successfully")

    # Create menu items
    items = [
        {'category_id': 1, 'name': 'Espresso', 'description': 'Choose a double shot or quad shot.', 'base_price': 3.00, 'prep_minutes': 2, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/espresso.png'},
        {'category_id': 1, 'name': 'Americano', 'description': 'Double or Quad shot espresso with hot water.', 'base_price': 3.25, 'prep_minutes': 2, 'is_available': True, 'paused_until': None},
        {'category_id': 1, 'name': 'Cappuccino', 'description': 'Espresso with steamed milk and foam.', 'base_price': 3.50, 'prep_minutes': 3, 'is_available': True, 'paused_until': None},
        {'category_id': 1, 'name': 'Cortado', 'description': 'Espresso balanced with steamed milk.', 'base_price': 3.50, 'prep_minutes': 3, 'is_available': True, 'paused_until': None},
        {'category_id': 1, 'name': 'Latte', 'description': 'Rich espresso with steamed milk. Available iced or hot.', 'base_price': 4.00, 'prep_minutes': 4, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/latte.png'},
        {'category_id': 1, 'name': 'Hot Coffee', 'description': 'Locally roasted coffee.', 'base_price': 2.75, 'prep_minutes': 1, 'is_available': True, 'paused_until': None},
        {'category_id': 2, 'name': 'Chai Tea Latte', 'description': 'A cup of chai tea latte.', 'base_price': 4.00, 'prep_minutes': 4, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/chai-tea-latte.png'},
        {'category_id': 2, 'name': 'Iced Tea', 'description': 'Lemonade iced tea or unsweetened.', 'base_price': 2.95, 'prep_minutes': 1, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/iced-tea.png'},
        {'category_id': 3, 'name': 'Berry Fresh', 'description': 'Fresh berries, grapes, vanilla yogurt, chia seeds, almond milk.', 'base_price': 7.95, 'prep_minutes': 8, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/berry-fresh.png'},
        {'category_id': 1, 'name': 'Iced Coffee', 'description': 'Chilled coffee served over ice.', 'base_price': 3.75, 'prep_minutes': 2, 'is_available': True, 'paused_until': None},
        {'category_id': 1, 'name': 'Cold Brew', 'description': 'Cold-brewed coffee served over ice.', 'base_price': 4.00, 'prep_minutes': 1, 'is_available': True, 'paused_until': None},
        {'category_id': 3, 'name': 'Morning Mocha Buzz', 'description': '2 shots of espresso, peanut butter, banana, oatmeal, chocolate syrup, milk.', 'base_price': 8.95, 'prep_minutes': 8, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/morning-mocha-buzz.png'},
        {'category_id': 3, 'name': 'Morning Chocolate Buzz', 'description': 'Peanut butter, banana, oatmeal, chocolate syrup, milk.', 'base_price': 7.95, 'prep_minutes': 8, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/morning-chocolate-buzz.png'},
        {'category_id': 3, 'name': 'Go Green', 'description': 'Pineapple, banana, grapes, spinach, chia seeds, apple cider.', 'base_price': 7.95, 'prep_minutes': 8, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/go-green.png'},
        {'category_id': 3, 'name': 'Strawberry Banana', 'description': 'Strawberries, banana, vanilla yogurt, apple cider.', 'base_price': 7.95, 'prep_minutes': 8, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/strawberry-banana.png'},
        {'category_id': 3, 'name': 'Mango Fandango', 'description': 'Mango pulp, pineapple, banana, vanilla yogurt, almond milk.', 'base_price': 7.95, 'prep_minutes': 8, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/mango-fandango.png'},
        {'category_id': 4, 'name': 'Bagel + Cream Cheese, Jelly or Butter', 'description': 'Plain, sesame, or everything bagel with your choice of cream cheese, jelly, and/or butter.', 'base_price': 3.75, 'prep_minutes': 3, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/bagel-cream-cheese.png'},
        {'category_id': 4, 'name': 'Bagel + Roasted Veggie Cream Cheese', 'description': 'Bagel with roasted veggie cream cheese.', 'base_price': 3.95, 'prep_minutes': 3, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/bagel-roasted-veggie-cream-cheese.png'},
        {'category_id': 4, 'name': 'The Veggie', 'description': 'Veggie cream cheese, spinach, tomato, and alfalfa sprouts.', 'base_price': 5.95, 'prep_minutes': 4, 'is_available': True, 'paused_until': None, 'image_url': '/static/images/order-ahead/the-veggie.png'},
    ]
    for item in items:
        db.session.add(MenuItem(category_id=item['category_id'], name=item['name'], description=item['description'], base_price=item['base_price'], prep_minutes=item['prep_minutes'], is_available=item['is_available'], paused_until=item['paused_until'], image_url=item.get('image_url')))
        db.session.commit()
        print(f"Item {item['name']} created successfully")
    
    # Create modifier options
    modifiers = [
        {'group_name': 'Milk', 'name': 'Whole Milk', 'price_adjustment': 0.00},
        {'group_name': 'Milk', 'name': 'Almond Milk', 'price_adjustment': 1.00},
        {'group_name': 'Milk', 'name': 'Oat Milk', 'price_adjustment': 1.00},
        {'group_name': 'Extra Shot', 'name': '1 Extra Shot', 'price_adjustment': 2.00},
        {'group_name': 'Size', 'name': 'Large', 'price_adjustment': 1.00},
        {'group_name': 'Size', 'name': 'Medium', 'price_adjustment': 0.50},
        {'group_name': 'Size', 'name': 'Small', 'price_adjustment': 0.00},
        {'group_name': 'Extra Shot', 'name': '2 Extra Shots', 'price_adjustment': 4.00},
        {'group_name': 'Extra Shot', 'name': '3 Extra Shots', 'price_adjustment': 6.00},
        {'group_name': 'Protein Powder', 'name': 'Chocolate Protein Powder', 'price_adjustment': 2.00},
        {'group_name': 'Protein Powder', 'name': 'Vanilla Protein Powder', 'price_adjustment': 2.00},
        {'group_name': 'Flavor', 'name': 'Vanilla', 'price_adjustment': 0.25},
        {'group_name': 'Flavor', 'name': 'Mocha', 'price_adjustment': 0.25},
        {'group_name': 'Flavor', 'name': 'Caramel', 'price_adjustment': 0.25},
        {'group_name': 'Flavor Pumps', 'name': '1 Pump', 'price_adjustment': 0.00},
        {'group_name': 'Flavor Pumps', 'name': '2 Pumps', 'price_adjustment': 0.25},
        {'group_name': 'Flavor Pumps', 'name': '3 Pumps', 'price_adjustment': 0.50},
        {'group_name': 'Sweetener', 'name': 'Splenda', 'price_adjustment': 0.00},
        {'group_name': 'Sweetener', 'name': 'Cane Sugar', 'price_adjustment': 0.00},
        {'group_name': 'Sweetener', 'name': 'Stevia', 'price_adjustment': 0.00},
        {'group_name': 'Sweetener Packets', 'name': '1 Packet', 'price_adjustment': 0.00},
        {'group_name': 'Sweetener Packets', 'name': '2 Packets', 'price_adjustment': 0.00},
        {'group_name': 'Sweetener Packets', 'name': '3 Packets', 'price_adjustment': 0.00},
        {'group_name': 'Bagel Type', 'name': 'Plain', 'price_adjustment': 0.00},
        {'group_name': 'Bagel Type', 'name': 'Sesame', 'price_adjustment': 0.00},
        {'group_name': 'Bagel Type', 'name': 'Everything', 'price_adjustment': 0.00},
        {'group_name': 'Bagel Type', 'name': 'Gluten Free', 'price_adjustment': 1.50},
        {'group_name': 'Bagel Spread', 'name': 'Butter', 'price_adjustment': 0.00},
        {'group_name': 'Bagel Spread', 'name': 'Cream Cheese', 'price_adjustment': 0.00},
        {'group_name': 'Bagel Spread', 'name': 'Jelly', 'price_adjustment': 0.00},
        {'group_name': 'Toast Preference', 'name': 'Toasted', 'price_adjustment': 0.00},
        {'group_name': 'Toast Preference', 'name': 'Lightly Toasted', 'price_adjustment': 0.00},
        {'group_name': 'Toast Preference', 'name': 'Not Toasted', 'price_adjustment': 0.00},
        {'group_name': 'Smoothie Milk', 'name': 'Whole Milk', 'price_adjustment': 0.00},
        {'group_name': 'Smoothie Milk', 'name': 'Almond Milk', 'price_adjustment': 0.00},
        {'group_name': 'Smoothie Milk', 'name': 'Oat Milk', 'price_adjustment': 0.00},
        {'group_name': 'Whipped Cream', 'name': 'Whipped Cream', 'price_adjustment': 0.50},
        {'group_name': 'Hot or Iced', 'name': 'Hot', 'price_adjustment': 0.00},
        {'group_name': 'Hot or Iced', 'name': 'Iced', 'price_adjustment': 0.00},
    ]

    for modifier in modifiers:
        db.session.add(ModifierOption(group_name=modifier['group_name'], name=modifier['name'], price_adjustment=modifier['price_adjustment']))
        db.session.commit()
        print(f"Modifier {modifier['name']} created successfully")

    # Flavor and pumps (modifier ids 12-17) for every coffee; sweetener and packets (ids 18-23) for every coffee and tea
    flavor_ids = [12, 13, 14, 15, 16, 17]
    sweetener_ids = [18, 19, 20, 21, 22, 23]
    coffee_ids = [1, 2, 3, 4, 5, 6, 10, 11]
    tea_ids = [7, 8]
    for menu_item_id in coffee_ids:
        for modifier_id in flavor_ids + sweetener_ids:
            db.session.add(MenuItemModifier(menu_item_id=menu_item_id, modifier_id=modifier_id))
    for menu_item_id in tea_ids:
        for modifier_id in sweetener_ids:
            db.session.add(MenuItemModifier(menu_item_id=menu_item_id, modifier_id=modifier_id))
    db.session.commit()
    print("Flavor and sweetener options created successfully")

    # Create menu item modifiers
    # Modifier ids: 1-23 are drink options; 24-27 are bagel types; 28-30 are spreads; 31-33 are toast preferences; 34-36 are smoothie milks; 37 is whipped cream; 38-39 are hot or iced.
    item_modifiers = [
        {'menu_item_id': 1, 'modifier_ids': [4, 8, 9]},
        {'menu_item_id': 2, 'modifier_ids': [4, 8, 9, 5, 6, 7]},
        {'menu_item_id': 3, 'modifier_ids': [1, 2, 3, 4, 8, 9, 5, 6, 7]},
        {'menu_item_id': 4, 'modifier_ids': [1, 2, 3, 4, 8, 9]},
        {'menu_item_id': 5, 'modifier_ids': [1, 2, 3, 4, 8, 9, 5, 6, 7, 37, 38, 39]},
        {'menu_item_id': 6, 'modifier_ids': [5, 6, 7]},
        {'menu_item_id': 7, 'modifier_ids': [1, 2, 3, 5, 6, 7, 37, 38, 39]},
        {'menu_item_id': 8, 'modifier_ids': [5, 6, 7]},
        {'menu_item_id': 10, 'modifier_ids': [1, 2, 3, 5, 6, 7]},
        {'menu_item_id': 11, 'modifier_ids': [1, 2, 3, 5, 6, 7]},
        # Smoothies can choose milk at no extra cost, add protein powder, and add whipped cream.
        {'menu_item_id': 9, 'modifier_ids': [10, 11, 34, 35, 36, 37]},
        {'menu_item_id': 12, 'modifier_ids': [10, 11, 34, 35, 36, 37]},
        {'menu_item_id': 13, 'modifier_ids': [10, 11, 34, 35, 36, 37]},
        {'menu_item_id': 14, 'modifier_ids': [10, 11, 34, 35, 36, 37]},
        {'menu_item_id': 15, 'modifier_ids': [10, 11, 34, 35, 36, 37]},
        {'menu_item_id': 16, 'modifier_ids': [10, 11, 34, 35, 36, 37]},
        # All bagels require a type; the first item offers every spread, the other two offer butter or jelly.
        {'menu_item_id': 17, 'modifier_ids': [24, 25, 26, 27, 28, 29, 30, 31, 32, 33]},
        {'menu_item_id': 18, 'modifier_ids': [24, 25, 26, 27, 28, 30, 31, 32, 33]},
        {'menu_item_id': 19, 'modifier_ids': [24, 25, 26, 27, 28, 30, 31, 32, 33]},
    ]
    for item_modifier in item_modifiers:
        for modifier_id in item_modifier['modifier_ids']:
            db.session.add(MenuItemModifier(menu_item_id=item_modifier['menu_item_id'], modifier_id=modifier_id))
        db.session.commit()
        print(f"Modifiers for item {item_modifier['menu_item_id']} created successfully")

    # Create staff accounts with hashed passwords
    users = [
        {'name': 'Amy Chapman', 'email': 'amy@elcyscafe.com', 'password': 'change-me-admin', 'role': 'ADMIN'},
        {'name': 'Jordan Lee', 'email': 'jordan@elcyscafe.com', 'password': 'change-me-employee', 'role': 'EMPLOYEE'},
    ]
    for user in users:
        db.session.add(UserAccount(name=user['name'], email=user['email'], password_hash=generate_password_hash(user['password'], method='pbkdf2:sha256'), role=user['role']))
        db.session.commit()
        print(f"User {user['email']} created successfully")

    # Create the store status
    db.session.add(StoreStatus(online_ordering_open=True, pause_message='Kitchen is backed up. Back soon!', resume_at=None, updated_by_user_account_id=1, updated_at=eastern_now()))
    db.session.commit()
    print("Store status created successfully")

    # Create customers
    customers = [
        {'cName': 'Declan'},
        {'cName': 'Ella'},
        {'cName': 'Sam'},
        {'cName': 'Olivia'},
        {'cName': 'Kavin'},
        {'cName': 'Maria'},
        {'cName': 'Lily'},
        {'cName': 'Noah'},
        {'cName': 'Ava'},
        {'cName': 'Jordan'},
    ]
    for customer in customers:
        db.session.add(Customer(cName=customer['cName']))
        db.session.commit()
        print(f"Customer {customer['cName']} created successfully")

    # Create orders
    orders = [
        {'customer_id': 1, 'status': 'Received', 'minutes_ago': 2},
        {'customer_id': 2, 'status': 'Received', 'minutes_ago': 1},
        {'customer_id': 3, 'status': 'Received', 'minutes_ago': 4},
        {'customer_id': 4, 'status': 'In Prep', 'minutes_ago': 3},
        {'customer_id': 5, 'status': 'In Prep', 'minutes_ago': 9},
        {'customer_id': 6, 'status': 'In Prep', 'minutes_ago': 7},
        {'customer_id': 7, 'status': 'Ready', 'minutes_ago': 12},
        {'customer_id': 8, 'status': 'Ready', 'minutes_ago': 15},
        {'customer_id': 9, 'status': 'Completed', 'minutes_ago': 60},
        {'customer_id': 10, 'status': 'Completed', 'minutes_ago': 90},
        {'customer_id': 3, 'status': 'Cancelled', 'minutes_ago': 30},
    ]

    # Set each order's placed time to now minus minutes_ago so the kitchen queue's wait times stay realistic whenever the database is rebuilt
    for order in orders:
        placed_at = eastern_now() - timedelta(minutes=order['minutes_ago'])
        # Start the ready time at the placed time
        estimated_ready_at = placed_at
        # Create a random tracking token for the confirmation link
        tracking_token = secrets.token_urlsafe(16)
        db.session.add(Order(customer_id=order['customer_id'], placed_at=placed_at, estimated_ready_at=estimated_ready_at, status=order['status'], total=0, tracking_token=tracking_token))
        db.session.commit()
        print(f"Order with status {order['status']} created successfully")

    # Create order items and their modifiers
    order_items = [
        {'order_id': 1, 'menu_item_id': 6, 'quantity': 1, 'notes': None, 'modifier_ids': [5]},
        {'order_id': 2, 'menu_item_id': 5, 'quantity': 1, 'notes': None, 'modifier_ids': [3, 6]},
        {'order_id': 3, 'menu_item_id': 2, 'quantity': 2, 'notes': None, 'modifier_ids': [7]},
        {'order_id': 4, 'menu_item_id': 7, 'quantity': 1, 'notes': 'Extra hot, please', 'modifier_ids': [2, 6]},
        {'order_id': 5, 'menu_item_id': 5, 'quantity': 1, 'notes': None, 'modifier_ids': [3, 4, 6]},
        {'order_id': 5, 'menu_item_id': 6, 'quantity': 1, 'notes': None, 'modifier_ids': [7]},
        {'order_id': 6, 'menu_item_id': 4, 'quantity': 1, 'notes': None, 'modifier_ids': [1]},
        {'order_id': 7, 'menu_item_id': 1, 'quantity': 1, 'notes': None, 'modifier_ids': [4]},
        {'order_id': 8, 'menu_item_id': 8, 'quantity': 1, 'notes': 'Light ice', 'modifier_ids': [5]},
        {'order_id': 9, 'menu_item_id': 5, 'quantity': 2, 'notes': None, 'modifier_ids': [1, 7]},
        {'order_id': 10, 'menu_item_id': 2, 'quantity': 1, 'notes': None, 'modifier_ids': [6]},
        {'order_id': 11, 'menu_item_id': 4, 'quantity': 1, 'notes': None, 'modifier_ids': [2]},
    ]

    for order_item in order_items:
        # Copy the drink's name and price onto the order item
        menu_item = MenuItem.query.filter_by(menu_item_id=order_item['menu_item_id']).first()
        a_item = OrderItem(order_id=order_item['order_id'], menu_item_id=menu_item.menu_item_id, item_name=menu_item.name, quantity=order_item['quantity'], unit_price=menu_item.base_price, notes=order_item['notes'])
        db.session.add(a_item)
        db.session.commit()

        # Add each modifier and its price
        line_price = menu_item.base_price
        for modifier_id in order_item['modifier_ids']:
            modifier = ModifierOption.query.filter_by(modifier_id=modifier_id).first()
            db.session.add(OrderItemModifier(order_item_id=a_item.order_item_id, modifier_id=modifier.modifier_id, modifier_name=modifier.name, price_adjustment=modifier.price_adjustment))
            line_price = line_price + modifier.price_adjustment

        # Add the item's price with 6% tax to the order total
        an_order = Order.query.filter_by(order_id=order_item['order_id']).first()
        an_order.total = round(an_order.total + line_price * order_item['quantity'] * 1.06, 2)

        # Add the item's prep time to the order's ready time
        if an_order.estimated_ready_at is not None:
            an_order.estimated_ready_at = an_order.estimated_ready_at + timedelta(minutes=menu_item.prep_minutes * order_item['quantity'])
        db.session.commit()
        print(f"Order item {menu_item.name} added to order {order_item['order_id']}")


    # Create status history for every placed order
    for an_order in Order.query.all():
        # Cancelled orders go straight from Received to Cancelled
        if an_order.status == 'Cancelled':
            steps = ['Received', 'Cancelled']
        # Other orders get every step up to their current status
        else:
            all_steps = ['Received', 'In Prep', 'Ready', 'Completed']
            steps = all_steps[:all_steps.index(an_order.status) + 1]

        # Space each step 2 minutes apart, with Jordan making every change after Received
        minutes_after = 0
        for step in steps:
            if step == 'Received':
                changed_by = None
            else:
                changed_by = 2
            db.session.add(OrderStatusEvent(order_id=an_order.order_id, user_account_id=changed_by, status=step, changed_at=an_order.placed_at + timedelta(minutes=minutes_after)))
            minutes_after = minutes_after + 2
        db.session.commit()
        print(f"Status history for order {an_order.order_id} created successfully")

    # Estimate ready times for orders still being made
    now = eastern_now()
    work_ahead = timedelta(minutes=0)
    for status in ['In Prep', 'Received']:
        for an_order in Order.query.filter_by(status=status).order_by(Order.placed_at).all():
            # Get the order's own prep time
            own_prep_time = an_order.estimated_ready_at - an_order.placed_at

            if status == 'In Prep':
                # Subtract the time since the order went In Prep
                started = OrderStatusEvent.query.filter_by(order_id=an_order.order_id, status='In Prep').first()
                time_left = own_prep_time - (now - started.changed_at)
                # Don't let the time left go below 0
                if time_left < timedelta(minutes=0):
                    time_left = timedelta(minutes=0)
            else:
                time_left = own_prep_time

            work_ahead = work_ahead + time_left
            an_order.estimated_ready_at = now + work_ahead
            db.session.commit()
            print(f"Order {an_order.order_id} estimated ready time set from the queue")

    # Create payments for every placed order
    for an_order in Order.query.all():
        db.session.add(Payment(order_id=an_order.order_id, square_payment_id=None, amount=an_order.total, status='Paid', paid_at=an_order.placed_at))
        db.session.commit()
        print(f"Payment for order {an_order.order_id} created successfully")

    # Create sample past orders so Analytics and Elcy AI have data to show
    # (about 5 weeks of completed orders during cafe hours, the same on every rebuild)
    random.seed(407)

    # First names for the sample customers (guest checkout saves a name only)
    sample_names = ['Ava', 'Ben', 'Chloe', 'Daniel', 'Emma', 'Grace', 'Henry', 'Isabella', 'Jack', 'Mia',
                    'Noah', 'Olivia', 'Priya', 'Sam', 'Sofia', 'Theo', 'Zoe', 'Liam', 'Maya', 'Owen']

    # Usual number of online orders in each hour the cafe is open (busiest 7-9 AM, about 43 a week)
    orders_per_hour = {6: 0, 7: 2, 8: 2, 9: 1, 10: 1, 11: 0, 12: 1, 13: 0, 14: 0}

    # Menu item ids to pick from; popular drinks are listed more than once so they are picked more often
    popular_item_ids = [5, 5, 5, 6, 6, 6, 2, 2, 3, 3, 4, 10, 10, 11, 11, 7, 7, 8, 1, 9, 12, 14, 15, 16, 17, 17, 18, 19]

    # Go through each of the last 35 days, oldest first (today already has the kitchen queue orders above)
    today = eastern_now().replace(hour=0, minute=0, second=0, microsecond=0)
    for days_ago in range(35, 0, -1):
        day = today - timedelta(days=days_ago)

        # The cafe is closed on Sundays
        if day.weekday() == 6:
            continue

        for hour, usual_count in orders_per_hour.items():
            # Saturdays open at 8 AM
            if day.weekday() == 5 and hour < 8:
                continue

            # Vary each hour a little: up to 1 fewer or 1 more order than usual
            order_count = max(0, usual_count + random.randint(-1, 1))

            for number in range(order_count):
                # Pick a minute in this hour (weekdays open at 6:30 AM)
                if hour == 6:
                    first_minute = 30
                else:
                    first_minute = 0
                placed_at = day + timedelta(hours=hour, minutes=random.randint(first_minute, 59))

                # Create the customer (name only) and the order (Create: Customer, Order)
                customer = Customer(cName=random.choice(sample_names))
                db.session.add(customer)
                db.session.commit()
                an_order = Order(customer_id=customer.customer_id, placed_at=placed_at, estimated_ready_at=placed_at,
                                 status='Completed', total=0, tracking_token=secrets.token_urlsafe(16))
                db.session.add(an_order)
                db.session.commit()

                # Most orders have one item and some have two, copying each item's name and price (Create: OrderItem)
                subtotal = 0
                prep_minutes = 0
                for line in range(random.choice([1, 1, 1, 2])):
                    menu_item = MenuItem.query.filter_by(menu_item_id=random.choice(popular_item_ids)).first()
                    quantity = random.choice([1, 1, 1, 2])
                    db.session.add(OrderItem(order_id=an_order.order_id, menu_item_id=menu_item.menu_item_id, item_name=menu_item.name,
                                             quantity=quantity, unit_price=menu_item.base_price, notes=None))
                    subtotal = subtotal + menu_item.base_price * quantity
                    prep_minutes = prep_minutes + menu_item.prep_minutes * quantity

                # Total with 6% tax, and the ready time from the items' prep times
                an_order.total = round(subtotal * 1.06, 2)
                an_order.estimated_ready_at = placed_at + timedelta(minutes=prep_minutes)

                # Paid when placed (Create: Payment)
                db.session.add(Payment(order_id=an_order.order_id, square_payment_id=None, amount=an_order.total, status='Paid', paid_at=placed_at))

                # Status history: Received, then Jordan moves it through each step 2 minutes apart (Create: OrderStatusEvent)
                minutes_after = 0
                for step in ['Received', 'In Prep', 'Ready', 'Completed']:
                    if step == 'Received':
                        changed_by = None
                    else:
                        changed_by = 2
                    db.session.add(OrderStatusEvent(order_id=an_order.order_id, user_account_id=changed_by, status=step,
                                                    changed_at=placed_at + timedelta(minutes=minutes_after)))
                    minutes_after = minutes_after + 2
                db.session.commit()

        print(f"Sample orders for {day.strftime('%a %m/%d')} created successfully")
