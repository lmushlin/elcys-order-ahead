# Import the database tool and the login helper for staff accounts
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin

# Database object shared by all models and routes
db = SQLAlchemy()

# One kind of drink category (coffee, latte, etc.)
class MenuCategory(db.Model):
    __tablename__ = 'menu_category'

    category_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50))
    # Matching ID in Square, will befilled in once Square is connected
    square_catalog_id = db.Column(db.String(100))
    # False hides the category without deleting it
    is_active = db.Column(db.Boolean, default=True)

# One drink on the menu
class MenuItem(db.Model):
    __tablename__ = 'menu_item'

    menu_item_id = db.Column(db.Integer, primary_key=True)
    category_id = db.Column(db.Integer, db.ForeignKey('menu_category.category_id'))
    name = db.Column(db.String(80))
    description = db.Column(db.String(255))
    base_price = db.Column(db.Float)
    # Minutes to make one, used for ready time estimates
    prep_minutes = db.Column(db.Integer)
    # False means sold out for the day
    is_available = db.Column(db.Boolean, default=True)
    # Paused online until this time, then available again
    paused_until = db.Column(db.DateTime)
    square_catalog_id = db.Column(db.String(100))
    is_active = db.Column(db.Boolean, default=True)
    # Web address of the item's photo in Square, saved by Sync with Square (empty if it has none)
    image_url = db.Column(db.String(500))

# Drink modifiers (milk, shots, etc.)
class ModifierOption(db.Model):
    __tablename__ = 'modifier_option'

    modifier_id = db.Column(db.Integer, primary_key=True)
    # Which dropdown it belongs to, like Milk or Size
    group_name = db.Column(db.String(80))
    name = db.Column(db.String(80))
    # Amount added to the drink's price
    price_adjustment = db.Column(db.Float)
    square_catalog_id = db.Column(db.String(100))
    is_active = db.Column(db.Boolean, default=True)
    # Permanent online availability and temporary kitchen pause.
    is_available = db.Column(db.Boolean, nullable=False, default=True, server_default='1')
    paused_until = db.Column(db.DateTime)


# Menu item modifier relationships
class MenuItemModifier(db.Model):
    __tablename__ = 'menu_item_modifier'

    # Both IDs together are the key, so each drink lists each modifier once
    menu_item_id = db.Column(db.Integer, db.ForeignKey('menu_item.menu_item_id'), primary_key=True)
    modifier_id = db.Column(db.Integer, db.ForeignKey('modifier_option.modifier_id'), primary_key=True)
    is_active = db.Column(db.Boolean, default=True)

# A customer who placed an online order (guest checkout, no login)
class Customer(db.Model):
    __tablename__ = 'customer'

    customer_id = db.Column(db.Integer, primary_key=True)
    cName = db.Column(db.String(80))

# One placed order; saved when the customer clicks Place Order (the cart before that lives in the session)
class Order(db.Model):
    __tablename__ = 'orders'

    order_id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.customer_id'))
    placed_at = db.Column(db.DateTime)
    estimated_ready_at = db.Column(db.DateTime)
    # Received, In Prep, Ready, Completed or Cancelled
    status = db.Column(db.String(20), default='Received')
    total = db.Column(db.Float)
    square_order_id = db.Column(db.String(100))
    # Random code in the customer's confirmation link
    tracking_token = db.Column(db.String(64), unique=True)

# One drink line in an order, with its name and price copied at checkout
class OrderItem(db.Model):
    __tablename__ = 'order_item'

    order_item_id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('orders.order_id'))
    menu_item_id = db.Column(db.Integer, db.ForeignKey('menu_item.menu_item_id'))
    item_name = db.Column(db.String(80))
    quantity = db.Column(db.Integer, default=1)
    unit_price = db.Column(db.Float)
    notes = db.Column(db.String(100))

# Modifiers chosen for one order item, with name and price copied at checkout
class OrderItemModifier(db.Model):
    __tablename__ = 'order_item_modifier'

    order_item_id = db.Column(db.Integer, db.ForeignKey('order_item.order_item_id'), primary_key=True)
    modifier_id = db.Column(db.Integer, db.ForeignKey('modifier_option.modifier_id'), primary_key=True)
    modifier_name = db.Column(db.String(80))
    price_adjustment = db.Column(db.Float)

# Payment for an order, processed through Square
class Payment(db.Model):
    __tablename__ = 'payment'

    payment_id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('orders.order_id'))
    square_payment_id = db.Column(db.String(100))
    amount = db.Column(db.Float)
    status = db.Column(db.String(20))
    paid_at = db.Column(db.DateTime)

# Employee or administrator login account
class UserAccount(UserMixin, db.Model):
    __tablename__ = 'user_account'

    user_account_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80))
    email = db.Column(db.String(100), unique=True)
    password_hash = db.Column(db.String(255))
    role = db.Column(db.String(20))

    # Flask-Login uses this to know which user is logged in
    def get_id(self):
        return str(self.user_account_id)

# A record of each status change on an order and who made it
class OrderStatusEvent(db.Model):
    __tablename__ = 'order_status_event'

    event_id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('orders.order_id'))
    user_account_id = db.Column(db.Integer, db.ForeignKey('user_account.user_account_id'))
    status = db.Column(db.String(20))
    changed_at = db.Column(db.DateTime)

# Whether online ordering is open or paused for the whole store
class StoreStatus(db.Model):
    __tablename__ = 'store_status'

    store_status_id = db.Column(db.Integer, primary_key=True)
    online_ordering_open = db.Column(db.Boolean, default=True)
    pause_message = db.Column(db.String(120))
    resume_at = db.Column(db.DateTime)
    updated_by_user_account_id = db.Column(db.Integer, db.ForeignKey('user_account.user_account_id'))
    updated_at = db.Column(db.DateTime)
    # Busy mode: Order Ahead estimates get 15 extra minutes until this time
    busy_until = db.Column(db.DateTime)
